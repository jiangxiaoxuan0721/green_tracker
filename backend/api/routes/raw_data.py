"""
原始数据API路由
提供原始数据的增删改查功能

注意：每个用户有独立的数据库，不需要 user_id 验证
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile, File, Form, Header
from fastapi.responses import JSONResponse
from typing import Optional
from datetime import datetime
from sqlalchemy.orm import Session
import logging
import uuid
import io
logger = logging.getLogger(__name__)
from PIL import Image

from ..routes.auth import (
    get_current_user,
    get_current_user_from_api_key,
    AuthPrincipal,
    require_data_read,
    require_data_upload
)

from database.db_models.meta_model import User
from database.db_models.user_models import RawData, CollectionSession, Field, Device
from database.user_db_manager import get_user_db, get_current_user_db
from database.main_db import get_meta_db
from sqlalchemy import desc
from database.db_services.raw_data_service import (
    create_raw_data,
    get_raw_data_by_id,
    get_raw_data_list_for_frontend,
    update_processing_status,
    update_ai_status,
    merge_file_meta,
    mark_ai_analyzed,
    get_raw_data_tags,
    add_raw_data_tag,
    get_session_data_types,
    get_raw_data_statistics,
    get_overview_statistics,
    get_timeseries_data
)
from database.db_services import raw_data_tag_service
from database.db_services.log_service import create_log
from database.db_services.raw_data_integrity_service import (
    collect_integrity_targets,
    delete_raw_data_records,
    get_object_keys_by_ids,
    scan_object_key_integrity
)
from ..schemas.raw_data import (
    RawDataRequest,
    RawDataTagRequest,
    ProcessingStatusRequest,
    AIStatusRequest,
    IntegrityCleanupRequest
)
from ..schemas.raw_data_upload import (
    DataType,
    DataSubType,
    UploadDataRequest,
    UploadFileResponse,
    UploadDataResponse,
    InferenceReportRequest,
    SUBTYPE_UNIT_MAP
)
from storage.storage_manager import get_storage_manager
from utils.image_processor import get_image_processor

router = APIRouter(prefix="/raw-data", tags=["原始数据"])


def _apply_upload_tags(db: Session, data_id: str, tag_ids=None, tags=None) -> dict:
    """
    上传数据时写入随附的标签

    tag_ids 为标签组体系中的标签（不存在的会被忽略），tags 为自由文本标签。
    写入失败不影响数据本身已创建的事实，只把失败原因带回响应。
    """
    result = {"tags_applied": 0, "tags_skipped": [], "tags_error": None}
    try:
        applied, skipped = raw_data_tag_service.set_tags(db, data_id, tag_ids or [])
        free_applied, free_skipped = raw_data_tag_service.set_free_tags(db, data_id, tags or [])
        db.commit()
        result["tags_applied"] = len(applied) + free_applied
        result["tags_skipped"] = skipped + free_skipped
    except Exception as e:
        db.rollback()
        result["tags_error"] = f"标签写入失败: {e}"
        logger.warning(f"[上传数据] 标签写入失败 data_id={data_id}: {e}")
    return result


def _parse_form_json(raw: Optional[str], expected_type):
    """解析 multipart 表单里的 JSON 字段；为空或格式不符时返回空列表，不影响上传本身"""
    if not raw or not str(raw).strip():
        return []
    import json
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, expected_type) else []


@router.post("/", summary="添加原始数据")
async def create_new_raw_data(
    request: RawDataRequest,
    current_user: User = Depends(get_current_user)
):
    """
    添加原始数据

    支持三种数据大类：
    - 环境数据：data_type=environmental，data_value为测量值
      data_subtype: temperature/humidity/co2/light/pressure
    - 土壤数据：data_type=soil，data_value为测量值
      data_subtype: moisture/ph/ec/temperature_soil
    - 文件数据：data_type=file，data_value为MinIO存储路径
      data_subtype: rgb/nir/red_edge/multispectral/thermal/video
    """
    db = None
    try:
        # 获取用户的数据库会话
        db = get_user_db(str(current_user.userid))
        
        # 添加原始数据
        data_id = create_raw_data(
            db=db,
            session_id=request.session_id,
            data_type=request.data_type,
            data_value=request.data_value,
            capture_time=request.capture_time or datetime.now(),
            data_subtype=request.data_subtype,
            data_unit=request.data_unit,
            data_format=request.data_format,
            bucket_name=request.bucket_name,
            object_key=request.object_key,
            location_geom=request.location_geom,
            altitude_m=request.altitude_m,
            heading=request.heading,
            sensor_meta=request.sensor_meta,
            file_meta=request.file_meta,
            acquisition_meta=request.acquisition_meta,
            quality_score=request.quality_score,
            quality_flags=request.quality_flags,
            checksum=request.checksum,
            is_valid=request.is_valid,
            validation_notes=request.validation_notes
        )

        if not data_id:
            raise HTTPException(status_code=500, detail="添加原始数据失败")

        # 上传时携带的标签（一条数据可挂多个标签）
        tag_result = _apply_upload_tags(db, data_id, request.tag_ids, request.tags)

        # 记录操作日志
        try:
            create_log(db, "info", "data.create",
                       f"用户 {current_user.username} 添加原始数据: {request.data_type}/{request.data_subtype}",
                       related_id=data_id, related_type="raw_data")
        except Exception:
            pass

        return {"code": 200, "message": "success", "data": {"id": data_id, **tag_result}}
        
    except Exception as e:
        print(f"[API] 原始数据创建失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"创建原始数据失败: {str(e)}")
    finally:
        if db:
            db.close()

@router.get("/session/{session_id}/data-types", summary="获取会话的数据类型")
async def get_session_data_types_endpoint(
    session_id: str,
    principal: AuthPrincipal = Depends(require_data_read),
    data_type: Optional[str] = Query(None, description="数据类型过滤，用于过滤子类型")
):
    """
    获取指定会话中可用的数据类型和子类型
    用于前端动态生成筛选选项

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）
    """
    # 连接到用户数据库
    db = principal.open_user_db()
    try:
        result = get_session_data_types(db, session_id, data_type)
        return {"code": 200, "message": "success", "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取会话数据类型失败: {str(e)}")
    finally:
        db.close()


@router.get("/statistics", summary="获取数据统计信息")
async def get_raw_data_statistics_endpoint(
    principal: AuthPrincipal = Depends(require_data_read),
    session_ids: Optional[str] = Query(None, description="会话ID列表，用逗号分隔"),
    data_type: Optional[str] = Query(None, description="数据类型过滤"),
    data_subtype: Optional[str] = Query(None, description="数据子类型过滤"),
    start_time: Optional[str] = Query(None, description="开始时间（ISO格式）"),
    end_time: Optional[str] = Query(None, description="结束时间（ISO格式）"),
    tag_ids: Optional[str] = Query(None, description="按标签筛选：标签ID，逗号分隔"),
    tag_match: Optional[str] = Query("any", description="多个标签之间：any=满足任一 / all=全部满足"),
    free_tags: Optional[str] = Query(None, description="按自由文本标签筛选：\"类别:值\"，逗号分隔")
):
    """
    获取原始数据的统计信息，用于数据分析页面

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）

    该接口直接在数据库层面进行聚合统计，不需要分页限制，
    返回统计数据而非数据列表，性能更好。

    返回数据包括：
    - total_records: 总记录数
    - data_types: 各数据类型的数量统计
    - average_values: 各数据类型的平均值
    - min_values: 各数据类型的最小值
    - max_values: 各数据类型的最大值
    - session_count: 涉及的会话数量
    """
    # 连接到用户数据库
    db = principal.open_user_db()
    try:
        # 处理会话ID列表
        session_id_list = None
        if session_ids:
            session_id_list = [s.strip() for s in session_ids.split(',') if s.strip()]

        # 处理时间参数
        from datetime import datetime
        parsed_start_time = None
        parsed_end_time = None
        if start_time:
            try:
                parsed_start_time = datetime.fromisoformat(start_time)
            except ValueError:
                pass
        if end_time:
            try:
                parsed_end_time = datetime.fromisoformat(end_time)
            except ValueError:
                pass

        # 获取统计信息
        result = get_raw_data_statistics(
            db=db,
            session_ids=session_id_list,
            data_type=data_type,
            data_subtype=data_subtype,
            start_time=parsed_start_time,
            end_time=parsed_end_time,
            **raw_data_tag_service.parse_tag_params(tag_ids, free_tags, tag_match)
        )

        return {"code": 200, "message": "success", "data": result}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取数据统计失败: {str(e)}")
    finally:
        db.close()


@router.get("/timeseries", summary="获取时序数据（折线图）")
async def get_timeseries_data_endpoint(
    principal: AuthPrincipal = Depends(require_data_read),
    session_ids: Optional[str] = Query(None, description="会话ID列表，用逗号分隔"),
    data_subtypes: Optional[str] = Query(None, description="数据子类型列表，用逗号分隔，如 temperature,humidity"),
    start_time: Optional[str] = Query(None, description="开始时间（ISO格式）"),
    end_time: Optional[str] = Query(None, description="结束时间（ISO格式）"),
    limit: int = Query(200, ge=10, le=1000, description="每个子类型最多返回的数据点数"),
    tag_ids: Optional[str] = Query(None, description="按标签筛选：标签ID，逗号分隔"),
    tag_match: Optional[str] = Query("any", description="多个标签之间：any=满足任一 / all=全部满足"),
    free_tags: Optional[str] = Query(None, description="按自由文本标签筛选：\"类别:值\"，逗号分隔")
):
    """
    获取时序数据，用于前端折线图展示

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）

    按 data_subtype 分组返回时间-数值对，支持按会话、子类型、时间范围过滤。
    专为温度、湿度、CO2、光照等数值型数据的折线图优化。
    """
    db = principal.open_user_db()
    try:
        session_id_list = None
        if session_ids:
            session_id_list = [s.strip() for s in session_ids.split(',') if s.strip()]

        subtype_list = None
        if data_subtypes:
            subtype_list = [s.strip() for s in data_subtypes.split(',') if s.strip()]

        parsed_start_time = None
        parsed_end_time = None
        if start_time:
            try:
                parsed_start_time = datetime.fromisoformat(start_time)
            except ValueError:
                pass
        if end_time:
            try:
                parsed_end_time = datetime.fromisoformat(end_time)
            except ValueError:
                pass

        result = get_timeseries_data(
            db=db,
            session_ids=session_id_list,
            data_subtypes=subtype_list,
            start_time=parsed_start_time,
            end_time=parsed_end_time,
            limit=limit,
            **raw_data_tag_service.parse_tag_params(tag_ids, free_tags, tag_match)
        )

        return {"code": 200, "message": "success", "data": result}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取时序数据失败: {str(e)}")
    finally:
        db.close()


@router.get("/tags/options", summary="获取标签筛选选项")
async def get_tag_options_endpoint(principal: AuthPrincipal = Depends(require_data_read)):
    """
    数据管理 / 数据分析的标签筛选下拉选项

    返回标签组列表，每组含标签与使用次数；自由文本标签（边缘推理上报、设备上传）
    归入 id 为 "__free__" 的「其他标签」一组，其标签 id 形如 "类别:值"。
    """
    db = principal.open_user_db()
    try:
        return {"code": 200, "message": "success", "data": {"groups": raw_data_tag_service.get_tag_options(db)}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取标签选项失败: {str(e)}")
    finally:
        db.close()


@router.get("/tags/stats", summary="标签统计分析")
async def get_tag_stats_endpoint(
    principal: AuthPrincipal = Depends(require_data_read),
    session_ids: Optional[str] = Query(None, description="会话ID列表，用逗号分隔"),
    data_type: Optional[str] = Query(None, description="数据类型过滤"),
    data_subtype: Optional[str] = Query(None, description="数据子类型过滤"),
    start_time: Optional[str] = Query(None, description="开始时间（ISO格式）"),
    end_time: Optional[str] = Query(None, description="结束时间（ISO格式）"),
    tag_ids: Optional[str] = Query(None, description="按标签筛选：标签ID，逗号分隔"),
    tag_match: Optional[str] = Query("any", description="多个标签之间：any=满足任一 / all=全部满足"),
    free_tags: Optional[str] = Query(None, description="按自由文本标签筛选：\"类别:值\"，逗号分隔"),
    group_id: Optional[str] = Query(None, description="只统计指定标签组的分布 / 趋势 / 交叉表")
):
    """
    数据分析页的标签分析数据

    统计范围是满足任务 / 类型 / 时间 / 标签筛选的全部数据，返回：
    - total_records / tagged_records / untagged_records：总数、已标注数、未标注数
    - by_tag：每个标签的使用次数与来源构成
    - by_group：每个标签组覆盖的数据数
    - by_source：人工 / AI / 已复核 的标签数
    - cross_subtype：标签 × 数据子类型
    - trend：标签 × 日期（只含用量前 12 的标签）
    """
    db = principal.open_user_db()
    try:
        session_id_list = [s.strip() for s in session_ids.split(',') if s.strip()] if session_ids else None
        parsed_start_time = None
        parsed_end_time = None
        if start_time:
            try:
                parsed_start_time = datetime.fromisoformat(start_time)
            except ValueError:
                pass
        if end_time:
            try:
                parsed_end_time = datetime.fromisoformat(end_time)
            except ValueError:
                pass

        result = raw_data_tag_service.get_tag_stats(
            db,
            session_ids=session_id_list,
            data_type=data_type,
            data_subtype=data_subtype,
            start_time=parsed_start_time,
            end_time=parsed_end_time,
            group_id=group_id,
            **raw_data_tag_service.parse_tag_params(tag_ids, free_tags, tag_match)
        )
        return {"code": 200, "message": "success", "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"标签统计失败: {str(e)}")
    finally:
        db.close()


@router.get("/list", summary="获取原始数据列表")
async def get_raw_data_list(
    principal: AuthPrincipal = Depends(require_data_read),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    session_id: Optional[str] = Query(None, description="会话ID过滤"),
    data_type: Optional[str] = Query(None, description="数据类型过滤"),
    data_subtype: Optional[str] = Query(None, description="数据子类型过滤"),
    start_time: Optional[str] = Query(None, description="采集开始时间（ISO格式，本地时间无时区）"),
    end_time: Optional[str] = Query(None, description="采集结束时间（ISO格式，本地时间无时区）"),
    tag_ids: Optional[str] = Query(None, description="按标签筛选：标签ID，逗号分隔"),
    tag_match: Optional[str] = Query("any", description="多个标签之间：any=满足任一 / all=全部满足"),
    free_tags: Optional[str] = Query(None, description="按自由文本标签筛选：\"类别:值\"，逗号分隔")
):
    """
    获取原始数据列表

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）

    前端列表显示，返回以下字段：
    - 任务名称
    - 采集时间 / 数据类型 (data_type)
    - 数据值 (data_value) - 图像显示缩略图，数值显示单位
    - 数据格式 / 质量评分
    - tags: 该条数据的全部标签（一条数据可挂多个标签）
    """
    # 与 /statistics 保持同样的时间解析方式：naive datetime 与库内 capture_time 一致
    parsed_start_time = None
    parsed_end_time = None
    if start_time:
        try:
            parsed_start_time = datetime.fromisoformat(start_time)
        except ValueError:
            pass
    if end_time:
        try:
            parsed_end_time = datetime.fromisoformat(end_time)
        except ValueError:
            pass

    # 连接到用户数据库
    db = principal.open_user_db()
    try:
        result = get_raw_data_list_for_frontend(
            db=db,
            page=page,
            page_size=page_size,
            session_id=session_id,
            data_type=data_type,
            data_subtype=data_subtype,
            start_time=parsed_start_time,
            end_time=parsed_end_time,
            **raw_data_tag_service.parse_tag_params(tag_ids, free_tags, tag_match)
        )
    finally:
        db.close()

    return {"code": 200, "message": "success", "data": result}


@router.get("/overview", summary="获取概览统计数据")
async def get_overview_statistics_endpoint(
    principal: AuthPrincipal = Depends(require_data_read)
):
    """
    获取概览页面的统计数据

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）

    返回数据包括：
    - total_devices: 设备总数
    - active_devices: 在线设备数
    - today_sessions: 今日任务数
    - total_data_records: 总数据记录数
    - recent_activities: 最近活动记录
    - system_status: 系统状态
    """
    db = None
    try:
        print(f"[概览API] 收到请求, 调用方={principal.describe()}")
        
        # 连接到用户数据库
        db = principal.open_user_db()
        print(f"[概览API] 数据库连接成功")

        # 获取概览统计信息
        result = get_overview_statistics(db)

        # 用真实在线数覆盖静态字段：仅统计本用户的设备，
        # 与设备列表页/详情的 online 字段同源，保证在线数不会超过设备总数
        try:
            from database.db_services.device_service import count_devices_online_status
            total, online, _ = count_devices_online_status(db)
            result["total_devices"] = total
            result["active_devices"] = online
        except Exception:
            pass  # 统计失败时保留 get_overview_statistics 的静态值

        print(f"[概览API] 统计结果: total_devices={result.get('total_devices')}, active_devices={result.get('active_devices')}, total_data_records={result.get('total_data_records')}")

        return {
            "code": 200,
            "message": "success",
            "data": result
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[获取概览统计] 失败: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取概览统计失败: {str(e)}")
    finally:
        if db:
            try:
                db.close()
            except:
                pass


# ============ 数据导出接口 ============

@router.get("/export", summary="导出原始数据")
async def export_raw_data(
    principal: AuthPrincipal = Depends(require_data_read),
    format: str = Query('csv', description="导出格式: csv/json/zip"),
    session_id: Optional[str] = Query(None, description="会话ID过滤"),
    data_type: Optional[str] = Query(None, description="数据类型过滤"),
    data_subtype: Optional[str] = Query(None, description="数据子类型过滤"),
    start_time: Optional[str] = Query(None, description="采集开始时间（ISO格式）"),
    end_time: Optional[str] = Query(None, description="采集结束时间（ISO格式）"),
    tag_ids: Optional[str] = Query(None, description="按标签筛选：标签ID，逗号分隔"),
    tag_match: Optional[str] = Query("any", description="多个标签之间：any=满足任一 / all=全部满足"),
    free_tags: Optional[str] = Query(None, description="按自由文本标签筛选：\"类别:值\"，逗号分隔")
):
    """
    导出原始数据

    认证：JWT（Web）或 X-API-Key（需 data_read 权限），导出范围固定为调用者名下数据

    支持三种格式：
    - csv: 数值数据CSV表格，适合Excel分析
    - json: 完整数据JSON格式，包含所有字段
    - zip: 文件数据打包，包含原始文件和CSV元数据

    三种格式均带「标签」：CSV / ZIP 为「组名:标签名」以分号分隔，JSON 为结构化列表。
    筛选条件与数据管理页一致（含按标签筛选）。

    返回二进制数据流，自动设置正确的Content-Type和Content-Disposition
    """
    import csv
    import io
    import zipfile
    import json
    from typing import Dict, Any, List

    logger.info(f"[导出数据] 开始导出，调用方: {principal.describe()}, 格式: {format}")
    logger.info(f"[导出数据] 过滤条件: session_id={session_id}, data_type={data_type}, data_subtype={data_subtype}")

    # 连接到用户数据库
    try:
        db = principal.open_user_db()
        logger.info(f"[导出数据] 数据库连接成功")
    except Exception as e:
        logger.error(f"[导出数据] 数据库连接失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"数据库连接失败: {str(e)}")

    try:
        # 构建查询
        query = db.query(RawData)

        if session_id:
            query = query.filter(RawData.session_id == session_id)
        if data_type:
            query = query.filter(RawData.data_type == data_type)
        if data_subtype:
            query = query.filter(RawData.data_subtype == data_subtype)
        if start_time:
            try:
                query = query.filter(RawData.capture_time >= datetime.fromisoformat(start_time))
            except ValueError:
                pass
        if end_time:
            try:
                query = query.filter(RawData.capture_time <= datetime.fromisoformat(end_time))
            except ValueError:
                pass
        tag_clause = raw_data_tag_service.tag_filter_clause(
            **raw_data_tag_service.parse_tag_params(tag_ids, free_tags, tag_match)
        )
        if tag_clause is not None:
            query = query.filter(tag_clause)

        # 按时间倒序
        query = query.order_by(desc(RawData.capture_time))
        raw_data_list = query.all()

        # 一次性取出全部标签，供三种格式输出
        tags_map = raw_data_tag_service.attach_tags(db, [item.id for item in raw_data_list])

        def tags_text(item) -> str:
            """「组名:标签名;…」；没有标签时留空"""
            return ';'.join(
                f"{t['tag_category']}:{t['tag_value']}" for t in tags_map.get(str(item.id), [])
            )

        logger.info(f"[导出数据] 共获取 {len(raw_data_list)} 条数据，格式: {format}")

        # 记录操作日志
        try:
            create_log(db, "info", "data.export",
                       f"{principal.describe()} 导出数据: {format} 格式, {len(raw_data_list)} 条",
                       detail=f"过滤条件: session_id={session_id}, data_type={data_type}, data_subtype={data_subtype}")
        except Exception:
            pass

        if format == 'csv':
            # 导出CSV格式
            output = io.StringIO()
            writer = csv.writer(output)

            # 写入表头
            writer.writerow([
                '数据ID', '采集时间', '任务名称', '地块名称', '设备名称',
                '数据类型', '数据子类型', '数据值', '数据单位', '数据格式',
                '质量评分', '位置', '高度(m)', '朝向(°)',
                '处理状态', 'AI状态', '是否有效', '标签'
            ])

            # 写入数据行
            for item in raw_data_list:
                # 获取关联信息
                session = db.query(CollectionSession).filter(
                    CollectionSession.id == item.session_id
                ).first() if item.session_id else None

                field = None
                device = None
                if session:
                    field = db.query(Field).filter(Field.id == session.field_id).first() if session.field_id else None
                    device = db.query(Device).filter(Device.id == session.device_id).first() if session.device_id else None

                writer.writerow([
                    item.id,
                    item.capture_time.strftime('%Y-%m-%d %H:%M:%S') if item.capture_time else '',
                    session.mission_name if session else '',
                    field.name if field else '',
                    device.name if device else '',
                    item.data_type,
                    item.data_subtype or '',
                    item.data_value or '',
                    item.data_unit or '',
                    item.data_format or '',
                    f'{item.quality_score:.2f}' if item.quality_score else '',
                    item.location_geom if item.location_geom else '',
                    item.altitude_m if item.altitude_m else '',
                    item.heading if item.heading else '',
                    item.processing_status or '',
                    item.ai_status or '',
                    '是' if item.is_valid else '否',
                    tags_text(item)
                ])

            csv_content = output.getvalue()
            output.close()

            # 生成文件名
            filename = f"raw_data_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

            return Response(
                content=csv_content,
                media_type='text/csv; charset=utf-8-sig',
                headers={
                    'Content-Disposition': f'attachment; filename*=UTF-8\'\'{filename}',
                    'Content-Type': 'text/csv; charset=utf-8-sig'
                }
            )

        elif format == 'json':
            # 导出JSON格式
            export_data = []

            # 安全序列化函数（放在循环外部复用）
            def safe_isoformat(val):
                if val is None:
                    return None
                try:
                    if hasattr(val, 'isoformat'):
                        return val.isoformat()
                    return str(val)
                except Exception:
                    return str(val)

            def safe_value(val):
                if val is None:
                    return None
                try:
                    if isinstance(val, (str, int, float, bool)):
                        return val
                    if hasattr(val, 'isoformat'):  # datetime
                        return val.isoformat()
                    if isinstance(val, dict):
                        return {k: safe_value(v) for k, v in val.items()}
                    if isinstance(val, (list, tuple)):
                        return [safe_value(v) for v in val]
                    return str(val)
                except Exception:
                    return str(val)

            for item in raw_data_list:
                try:
                    # 获取关联信息
                    session = db.query(CollectionSession).filter(
                        CollectionSession.id == item.session_id
                    ).first() if item.session_id else None

                    field = None
                    device = None
                    if session:
                        field = db.query(Field).filter(Field.id == session.field_id).first() if session.field_id else None
                        device = db.query(Device).filter(Device.id == session.device_id).first() if session.device_id else None

                    export_data.append({
                        'id': str(item.id) if item.id else None,
                        'capture_time': safe_isoformat(item.capture_time),
                        'session': {
                            'id': str(session.id) if session else None,
                            'mission_name': session.mission_name if session else None,
                            'mission_type': session.mission_type if session else None
                        },
                        'field': {
                            'id': str(field.id) if field else None,
                            'name': field.name if field else None
                        },
                        'device': {
                            'id': str(device.id) if device else None,
                            'name': device.name if device else None,
                            'type': device.device_type if device else None
                        },
                        'data_type': str(item.data_type) if item.data_type else None,
                        'data_subtype': str(item.data_subtype) if item.data_subtype else None,
                        'data_value': str(item.data_value) if item.data_value else None,
                        'data_unit': str(item.data_unit) if item.data_unit else None,
                        'data_format': str(item.data_format) if item.data_format else None,
                        'bucket_name': str(item.bucket_name) if item.bucket_name else None,
                        'object_key': str(item.object_key) if item.object_key else None,
                        'location': {
                            'geom': str(item.location_geom) if item.location_geom else None,
                            'altitude_m': float(item.altitude_m) if item.altitude_m else None,
                            'heading': float(item.heading) if item.heading else None
                        },
                        'metadata': {
                            'sensor_meta': safe_value(item.sensor_meta),
                            'file_meta': safe_value(item.file_meta),
                            'acquisition_meta': safe_value(item.acquisition_meta)
                        },
                        'quality': {
                            'score': float(item.quality_score) if item.quality_score else None,
                            'flags': safe_value(item.quality_flags),
                            'is_valid': bool(item.is_valid) if item.is_valid is not None else None,
                            'validation_notes': str(item.validation_notes) if item.validation_notes else None
                        },
                        'status': {
                            'processing': str(item.processing_status) if item.processing_status else None,
                            'ai': str(item.ai_status) if item.ai_status else None
                        },
                        'tags': tags_map.get(str(item.id), []),
                        'created_at': safe_isoformat(item.created_at)
                    })
                except Exception as e:
                    logger.warning(f"[导出JSON] 处理单条数据失败: {e}, item_id={item.id}")
                    continue  # 跳过有问题的记录

            json_content = json.dumps({
                'export_time': datetime.now().isoformat(),
                'total_count': len(export_data),
                'filters': {
                    'session_id': session_id,
                    'data_type': data_type,
                    'data_subtype': data_subtype
                },
                'data': export_data
            }, ensure_ascii=False, indent=2)

            filename = f"raw_data_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

            return Response(
                content=json_content,
                media_type='application/json; charset=utf-8',
                headers={
                    'Content-Disposition': f'attachment; filename*=UTF-8\'\'{filename}',
                    'Content-Type': 'application/json; charset=utf-8'
                }
            )

        elif format == 'zip':
            # 导出ZIP格式（包含文件数据+元数据）
            output = io.BytesIO()

            with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                # 1. 写入元数据CSV
                csv_output = io.StringIO()
                writer = csv.writer(csv_output)
                writer.writerow([
                    '数据ID', '文件名', '采集时间', '任务名称', '数据类型', '数据子类型',
                    '质量评分', '原始路径', '新文件名', '标签'
                ])

                files_written = 0
                for item in raw_data_list:
                    session = db.query(CollectionSession).filter(
                        CollectionSession.id == item.session_id
                    ).first() if item.session_id else None

                    # 如果有文件，下载并添加到ZIP
                    if item.object_key and item.bucket_name:
                        try:
                            from storage.storage_manager import get_storage_manager
                            storage = get_storage_manager()

                            # 获取文件内容
                            file_result = storage._get_file_bytes_direct(item.object_key)
                            if file_result and file_result.get('success'):
                                # 生成新文件名
                                original_name = item.object_key.split('/')[-1] if item.object_key else f'{item.id}'
                                ext = item.data_format or original_name.split('.')[-1] if '.' in original_name else 'bin'
                                new_name = f"files/{item.data_subtype or item.data_type}_{files_written + 1}.{ext}"

                                # 写入ZIP
                                zip_file.writestr(new_name, file_result['data'])
                                files_written += 1

                                writer.writerow([
                                    item.id,
                                    original_name,
                                    item.capture_time.strftime('%Y-%m-%d %H:%M:%S') if item.capture_time else '',
                                    session.mission_name if session else '',
                                    item.data_type,
                                    item.data_subtype or '',
                                    f'{item.quality_score:.2f}' if item.quality_score else '',
                                    item.object_key,
                                    new_name,
                                    tags_text(item)
                                ])
                        except Exception as e:
                            logger.warning(f"[导出ZIP] 下载文件失败 {item.object_key}: {e}")
                            writer.writerow([
                                item.id,
                                item.object_key.split('/')[-1] if item.object_key else '',
                                item.capture_time.strftime('%Y-%m-%d %H:%M:%S') if item.capture_time else '',
                                session.mission_name if session else '',
                                item.data_type,
                                item.data_subtype or '',
                                f'{item.quality_score:.2f}' if item.quality_score else '',
                                item.object_key,
                                '[文件下载失败]',
                                tags_text(item)
                            ])

                # 将CSV写入ZIP
                zip_file.writestr('metadata.csv', csv_output.getvalue())
                csv_output.close()

                # 2. 写入摘要JSON
                summary = {
                    'export_time': datetime.now().isoformat(),
                    'total_records': len(raw_data_list),
                    'files_included': files_written,
                    'filters': {
                        'session_id': session_id,
                        'data_type': data_type,
                        'data_subtype': data_subtype
                    },
                    'data_types': {},
                    'data_subtypes': {}
                }

                for item in raw_data_list:
                    dt = item.data_type or 'unknown'
                    dst = item.data_subtype or 'unknown'
                    summary['data_types'][dt] = summary['data_types'].get(dt, 0) + 1
                    summary['data_subtypes'][dst] = summary['data_subtypes'].get(dst, 0) + 1

                zip_file.writestr('summary.json', json.dumps(summary, ensure_ascii=False, indent=2))

            zip_content = output.getvalue()
            output.close()

            filename = f"raw_data_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"

            return Response(
                content=zip_content,
                media_type='application/zip',
                headers={
                    'Content-Disposition': f'attachment; filename*=UTF-8\'\'{filename}',
                    'Content-Type': 'application/zip'
                }
            )

        else:
            raise HTTPException(status_code=400, detail=f"不支持的导出格式: {format}，支持的格式: csv/json/zip")

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[导出数据] 失败: {str(e)}")
        import traceback
        traceback.print_exc()
        error_detail = f"导出数据失败: {str(e)}"
        return JSONResponse(
            status_code=500,
            content={"detail": error_detail}
        )
    finally:
        if db:
            try:
                db.close()
            except:
                pass


@router.get("/{raw_data_id}", summary="获取原始数据详情")
async def get_raw_data_detail(
    raw_data_id: str,
    principal: AuthPrincipal = Depends(require_data_read)
):
    """
    获取原始数据详情

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）

    返回完整的数据信息，包括：
    - 基本信息：数据ID、采集时间、采集位置
    - 设备信息：设备ID、设备名称、传感器参数
    - 地块信息：地块ID、地块名称、位置信息
    - 数据详情：数据类型、数据值、数据单位、数据格式
    - 元数据：传感器元数据、采集参数、文件元数据
    - 质量信息：质量评分、质量标记、验证备注
    - 处理状态：处理状态、AI分析状态
    - 标签：该条数据的全部标签（含来源与置信度）
    """
    db = principal.open_user_db()
    try:
        # 获取原始数据详情
        raw_data = get_raw_data_by_id(db, raw_data_id)

        if not raw_data:
            raise HTTPException(status_code=404, detail="原始数据不存在")

        # 获取标签（统一走标签服务，带标签组颜色）
        tags = raw_data_tag_service.get_tags_for_raw_data(db, raw_data_id)

        return {
            "code": 200,
            "message": "success",
            "data": {
                **raw_data,
                "tags": tags
            }
        }
    finally:
        db.close()


@router.put("/{raw_data_id}/processing-status", summary="更新处理状态")
async def update_processing_status_by_id(
    raw_data_id: str,
    request: ProcessingStatusRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_current_user_db)
):
    """更新原始数据处理状态"""
    success = update_processing_status(db, raw_data_id, request.processing_status)

    if not success:
        raise HTTPException(status_code=500, detail="更新处理状态失败")

    return {"code": 200, "message": "success", "data": None}


@router.put("/{raw_data_id}/ai-status", summary="更新AI分析状态")
async def update_ai_status_by_id(
    raw_data_id: str,
    request: AIStatusRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_current_user_db)
):
    """更新原始数据AI分析状态"""
    success = update_ai_status(db, raw_data_id, request.ai_status)

    if not success:
        raise HTTPException(status_code=500, detail="更新AI分析状态失败")

    return {"code": 200, "message": "success", "data": None}


@router.post("/{raw_data_id}/tags", summary="添加原始数据标签")
async def add_tag_to_raw_data(
    raw_data_id: str,
    request: RawDataTagRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_current_user_db)
):
    """为原始数据添加标签"""
    tag_id = add_raw_data_tag(
        db=db,
        raw_data_id=raw_data_id,
        tag_category=request.tag_category,
        tag_value=request.tag_value,
        confidence=request.confidence,
        source=request.source if request.source else "manual"
    )

    if not tag_id:
        raise HTTPException(status_code=500, detail="添加标签失败")

    return {"code": 200, "message": "success", "data": {"tag_id": tag_id}}


@router.get("/{raw_data_id}/tags", summary="获取原始数据标签")
async def get_tags_for_raw_data(
    raw_data_id: str,
    principal: AuthPrincipal = Depends(require_data_read)
):
    """获取原始数据的所有标签（需 data_read 权限）"""
    db = principal.open_user_db()
    try:
        tags = get_raw_data_tags(db, raw_data_id)
        return {"code": 200, "message": "success", "data": {"tags": tags}}
    finally:
        db.close()


@router.post("/{raw_data_id}/inference", summary="上报边缘推理结果")
async def report_inference(
    raw_data_id: str,
    request: InferenceReportRequest,
    principal: AuthPrincipal = Depends(require_data_upload)
):
    """
    接收边缘设备推理结果并落库（契约 C4，任务书 A 任务 5）

    认证：JWT 或 X-API-Key（需 data_upload 权限），与 upload-file 一致。

    处理顺序：
    1. file_meta 合并写入 inference 键（请求体去掉 image 字段）
    2. ai_status=completed 且 ai_analyzed_at=当前时间
    3. 写「病虫害」标签（label_zh 为空回落 label），source=ai
    4. alert.triggered=true 时额外写一条「告警」标签，source=ai
    """
    db = principal.open_user_db()
    try:
        raw = get_raw_data_by_id(db, raw_data_id)
        if not raw:
            raise HTTPException(status_code=404, detail="原始数据不存在")

        # 1. file_meta 合并 inference（请求体去掉 image）
        payload = request.model_dump(exclude={"image"})
        ok = merge_file_meta(db, raw_data_id, {"inference": payload})
        if not ok:
            raise HTTPException(status_code=500, detail="写入推理结果失败")

        # 2. AI 状态置完成
        if not mark_ai_analyzed(db, raw_data_id):
            raise HTTPException(status_code=500, detail="更新AI状态失败")

        # 3. 病虫害标签（label_zh 为空回落 label）
        tag_value = request.result.label_zh or request.result.label
        tag_id = add_raw_data_tag(
            db=db,
            raw_data_id=raw_data_id,
            tag_category="病虫害",
            tag_value=tag_value,
            confidence=request.result.confidence,
            source="ai",
        )
        if not tag_id:
            raise HTTPException(status_code=500, detail="写入AI标签失败")

        # 4. 本地告警触发时补一条告警标签
        if request.alert and request.alert.triggered:
            add_raw_data_tag(
                db=db,
                raw_data_id=raw_data_id,
                tag_category="告警",
                tag_value=tag_value,
                confidence=request.result.confidence,
                source="ai",
            )

        try:
            create_log(db, "info", "data.inference",
                       f"{principal.describe()} 上报推理结果: {request.result.label} "
                       f"({request.model.arch}/{request.model.precision}), 告警={bool(request.alert and request.alert.triggered)}",
                       related_id=raw_data_id, related_type="raw_data")
        except Exception:
            pass

        return {
            "code": 200,
            "message": "success",
            "data": {
                "raw_data_id": raw_data_id,
                "tag_id": tag_id,
                "ai_status": "completed",
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[推理上报] 失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"推理结果上报失败: {str(e)}")
    finally:
        db.close()


@router.get("/{raw_data_id}/thumbnail", summary="获取图像缩略图")
async def get_raw_data_thumbnail(
    raw_data_id: str,
    principal: AuthPrincipal = Depends(require_data_read),
    size: int = Query(150, description="缩略图尺寸", ge=50, le=500)
):
    """
    获取原始数据的缩略图

    认证：JWT（Web）或 X-API-Key（需 data_read 权限）
    
    特性：
    - 真正的缩略图处理（不是原图压缩）
    - 多级缓存策略
    - 性能优化
    - 错误处理
    
    Args:
        raw_data_id: 原始数据ID
        user_id: 用户ID
        size: 缩略图尺寸（正方形，默认150px）
    """
    logger.info(f"[缩略图接口] 请求: data_id={raw_data_id}, user_id={user_id}, size={size}")
    
    # 连接到用户数据库
    db = get_user_db(user_id)
    
    try:
        # 获取原始数据
        raw_data = get_raw_data_by_id(db, raw_data_id)
        
        if not raw_data:
            logger.warning(f"[缩略图接口] 数据不存在: {raw_data_id}")
            raise HTTPException(status_code=404, detail="数据不存在")
        
        # 检查是否为图像类型
        if raw_data.get("data_type") != "image":
            raise HTTPException(status_code=400, detail="该数据不是图像类型")
        
        # 权限检查：数据来自调用者自身的用户库，天然隔离（已由 require_data_read 完成认证）
        
        # 生成缩略图缓存键
        cache_key = f"thumb:{raw_data_id}:{size}:v1"
        
        # 尝试从缓存获取缩略图
        cache_manager = None
        try:
            from utils.cache_manager import get_cache_manager
            cache_manager = get_cache_manager()
            cached_thumb = cache_manager.get(cache_key)
            if cached_thumb:
                logger.info(f"[缩略图接口] 缓存命中: {cache_key}")
                content_type = cached_thumb.get('content_type', 'image/jpeg')
                return Response(
                    content=cached_thumb['data'],
                    media_type=content_type,
                    headers={
                        "Cache-Control": "public, max-age=86400",  # 24小时缓存
                        "Access-Control-Allow-Origin": "*",
                        "X-Cache": "HIT"
                    }
                )
        except ImportError:
            logger.debug("[缩略图接口] 缓存模块不可用，跳过缓存")
        
        # 获取原始图像数据
        image_data = None
        original_format = None
        
        if raw_data.get("object_key"):
            logger.info(f"[缩略图接口] 从MinIO获取原图: {raw_data.get('object_key')}")
            try:
                from storage.storage_manager import get_storage_manager
                storage_manager = get_storage_manager()
                object_path = raw_data["object_key"]
                
                result = storage_manager._get_file_bytes_direct(object_path)
                
                if result and result.get('success') and result.get('data'):
                    image_data = result['data']
                    # 从文件扩展名推断格式
                    if raw_data.get("data_format"):
                        original_format = raw_data["data_format"].lower()
                    else:
                        # 从object_key推断
                        ext = object_path.split('.')[-1].lower() if '.' in object_path else 'jpg'
                        original_format = ext
                else:
                    logger.error(f"[缩略图接口] MinIO返回无效数据: {result}")
                    
            except Exception as e:
                logger.error(f"[缩略图接口] 从MinIO获取图像失败: {str(e)}")
                import traceback
                traceback.print_exc()
        
        # 如果MinIO失败，尝试data_value中的URL
        elif raw_data.get("data_value") and raw_data["data_value"].startswith("http"):
            logger.info(f"[缩略图接口] 从外部URL获取图像: {raw_data['data_value']}")
            try:
                import requests
                response = requests.get(raw_data["data_value"], timeout=10)
                if response.status_code == 200:
                    image_data = response.content
                    original_format = 'jpeg'  # 默认格式
                else:
                    logger.error(f"[缩略图接口] 外部URL请求失败: {response.status_code}")
            except Exception as e:
                logger.error(f"[缩略图接口] 获取外部URL图像失败: {str(e)}")
        
        if not image_data:
            logger.warning(f"[缩略图接口] 无法获取图像数据: {raw_data_id}")
            raise HTTPException(status_code=404, detail="图像数据不可用")
        
        # 生成缩略图
        try:
            # 确保original_format是字符串
            original_format_str = original_format if original_format else 'jpeg'
            thumbnail_data, thumbnail_format = generate_thumbnail(
                image_data, 
                size, 
                original_format_str
            )
            
            # 缓存缩略图
            try:
                if cache_manager:
                    cache_data = {
                        'data': thumbnail_data,
                        'content_type': f'image/{thumbnail_format}',
                        'size': size,
                        'original_format': original_format_str
                    }
                    cache_manager.set(cache_key, cache_data, ttl=3600)  # 1小时缓存
                logger.info(f"[缩略图接口] 缩略图已缓存: {cache_key}")
            except:
                logger.debug("[缩略图接口] 缓存保存失败，继续返回")
            
            content_type = f'image/{thumbnail_format}'
            return Response(
                content=thumbnail_data,
                media_type=content_type,
                headers={
                    "Cache-Control": "public, max-age=3600",
                    "Access-Control-Allow-Origin": "*",
                    "X-Cache": "MISS"
                }
            )
            
        except Exception as e:
            logger.error(f"[缩略图接口] 生成缩略图失败: {str(e)}")
            import traceback
            traceback.print_exc()
            
            # 缩略图生成失败，返回原图（如果不太大）
            if len(image_data) < 5 * 1024 * 1024:  # 5MB以下
                logger.info(f"[缩略图接口] 返回原图作为fallback")
                content_type = 'image/jpeg'  # 默认
                if original_format:
                    if original_format == 'png':
                        content_type = 'image/png'
                    elif original_format == 'gif':
                        content_type = 'image/gif'
                    elif original_format == 'webp':
                        content_type = 'image/webp'
                    elif original_format == 'bmp':
                        content_type = 'image/bmp'
                
                return Response(
                    content=image_data,
                    media_type=content_type,
                    headers={
                        "Cache-Control": "public, max-age=1800",
                        "Access-Control-Allow-Origin": "*",
                        "X-Fallback": "original-image"
                    }
                )
            
            raise HTTPException(status_code=500, detail="无法生成缩略图")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[缩略图接口] 处理请求失败: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="内部服务器错误")
    finally:
        db.close()


def generate_thumbnail(image_data: bytes, size: int, original_format: str = 'jpeg') -> tuple[bytes, str]:
    """
    生成图像缩略图
    
    Args:
        image_data: 原始图像数据
        size: 缩略图尺寸（正方形）
        original_format: 原始图像格式
    
    Returns:
        (缩略图数据, 输出格式)
    """
    try:
        # 创建图像对象
        image = Image.open(io.BytesIO(image_data))
        
        # 转换为RGB（处理RGBA等格式）
        if image.mode in ('RGBA', 'LA', 'P'):
            # 对于PNG等有透明度的图像，创建白色背景
            background = Image.new('RGB', image.size, (255, 255, 255))
            if image.mode == 'P':
                image = image.convert('RGBA')
            if image.mode == 'RGBA':
                background.paste(image, mask=image.split()[-1])  # 使用alpha通道作为mask
                image = background
            else:
                image = image.convert('RGB')
        elif image.mode != 'RGB':
            image = image.convert('RGB')
        
        # 计算缩略图尺寸（保持宽高比）
        original_width, original_height = image.size
        aspect_ratio = original_width / original_height
        
        if aspect_ratio > 1:
            # 宽图
            new_width = size
            new_height = int(size / aspect_ratio)
        else:
            # 高图或正方形
            new_height = size
            new_width = int(size * aspect_ratio)
        
        # 生成缩略图（高质量）
        image.thumbnail((new_width, new_height), Image.Resampling.LANCZOS)
        
        # 创建正方形画布，居中放置缩略图
        thumbnail = Image.new('RGB', (size, size), (240, 240, 240))  # 浅灰色背景
        
        # 计算居中位置
        x_offset = (size - image.size[0]) // 2
        y_offset = (size - image.size[1]) // 2
        
        # 粘贴缩略图
        thumbnail.paste(image, (x_offset, y_offset))
        
        # 保存为JPEG格式以获得更好的压缩
        output = io.BytesIO()
        thumbnail.save(output, format='JPEG', quality=85, optimize=True)
        thumbnail_data = output.getvalue()
        output.close()
        
        logger.info(f"[缩略图] 生成成功: {original_width}x{original_height} -> {size}x{size}, {len(thumbnail_data)} bytes")
        
        return thumbnail_data, 'jpeg'

    except ImportError:
        # PIL不可用，尝试其他方案
        logger.warning("PIL不可用，尝试其他缩略图方案")
        # 这里可以添加其他图像处理库的fallback
        # 暂时返回原图
        return image_data, original_format or 'jpeg'
    except Exception as e:
        logger.error(f"生成缩略图失败: {str(e)}")
        raise


# ============ 新的数据上传接口 ============

@router.post("/upload-data", summary="上传数字数据")
async def upload_numeric_data(
    request: UploadDataRequest,
    principal: AuthPrincipal = Depends(require_data_upload)
):
    """
    上传数字类型数据（环境数据、土壤数据等）

    认证方式（按优先级排序）：
    1. JWT令牌认证（推荐，主要用于Web应用）
       - Header: Authorization: Bearer <jwt_token>
    2. API密钥认证（用于远程设备与第三方集成，密钥须持有 data_upload 权限）
       - Header: X-API-Key: <api_key>

    数据值说明：
    - environmental/soil 类型：data_value 为数值字符串
    - 单位通过 data_subtype 推断，不需要单独上传单位字段
    """
    current_user = principal.user

    try:
        logger.info(f"[上传数据] 认证成功: {principal.describe()}")

        # 连接到调用者对应的业务数据库
        db: Session | None = principal.open_user_db()

        # 验证数据类型和子类型的匹配
        if request.data_type == DataType.ENVIRONMENTAL:
            valid_subtypes = [DataSubType.TEMPERATURE, DataSubType.HUMIDITY, DataSubType.CO2,
                           DataSubType.LIGHT, DataSubType.PRESSURE]
        elif request.data_type == DataType.SOIL:
            valid_subtypes = [DataSubType.MOISTURE, DataSubType.PH, DataSubType.EC,
                           DataSubType.TEMPERATURE_SOIL]
        elif request.data_type == DataType.FILE:
            # FILE 类型数据应使用 /upload-file 接口上传
            raise HTTPException(
                status_code=400,
                detail="文件类型数据请使用 /api/raw-data/upload-file 接口上传"
            )
        else:
            raise HTTPException(status_code=400, detail=f"不支持的数据类型: {request.data_type}")

        if request.data_subtype not in valid_subtypes:
            raise HTTPException(
                status_code=400,
                detail=f"数据类型 {request.data_type} 不支持子类型 {request.data_subtype}"
            )

        # 根据 data_subtype 自动推断单位
        data_unit = SUBTYPE_UNIT_MAP.get(request.data_subtype)
        if data_unit:
            data_unit = data_unit.value

        # 创建数据记录
        data_id = create_raw_data(
            db=db,
            session_id=request.session_id,
            data_type=request.data_type.value,
            data_subtype=request.data_subtype.value,
            data_value=request.data_value,
            data_unit=data_unit,  # 自动添加单位
            capture_time=request.capture_time or datetime.now(),
            location_geom=request.location_geom,
            altitude_m=request.altitude_m,
            heading=request.heading,
            sensor_meta=request.sensor_meta,
            quality_score=request.quality_score,
            is_valid=request.is_valid,
            validation_notes=request.validation_notes
        )

        if not data_id:
            raise HTTPException(
                status_code=400,
                detail="数据上传失败：会话不存在或状态不允许上传数据"
            )

        # 上传时携带的标签（一条数据可挂多个标签）
        tag_result = _apply_upload_tags(db, data_id, request.tag_ids, request.tags)

        # 记录操作日志
        try:
            create_log(db, "info", "data.upload",
                       f"用户 {current_user.username} 上传数据: {request.data_type.value}/{request.data_subtype.value}",
                       related_id=data_id, related_type="raw_data")
        except Exception:
            pass

        return {
            "code": 200,
            "message": "success",
            "data": UploadDataResponse(
                data_id=data_id,
                data_type=request.data_type,
                data_subtype=request.data_subtype,
                data_value=request.data_value,
                upload_time=datetime.now().isoformat(),
                **tag_result
            ).model_dump()
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[上传数据] 失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"数据上传失败: {str(e)}")
    finally:
        if db is not None:  # pyright: ignore[reportPossiblyUnboundVariable]
            db.close()  # pyright: ignore[reportPossiblyUnboundVariable]


@router.post("/upload-file", summary="上传文件数据")
async def upload_file_data(
    file: UploadFile = File(..., description="文件数据"),
    session_id: str = Form(..., description="采集会话ID"),
    data_subtype: str = Form(..., description="数据子类型"),
    description: Optional[str] = Form(None, description="文件描述"),
    location_geom: Optional[str] = Form(None, description="位置几何信息（WKT格式）"),
    altitude_m: Optional[float] = Form(None, description="采集高度（米）"),
    heading: Optional[float] = Form(None, description="朝向（度）"),
    tag_ids: Optional[str] = Form(None, description="随附标签：标签ID组成的 JSON 数组字符串，如 [\"id1\",\"id2\"]"),
    tags: Optional[str] = Form(None, description="随附自由文本标签：JSON 数组字符串，如 [{\"tag_category\":\"病虫害\",\"tag_value\":\"蚜虫\"}]"),
    principal: AuthPrincipal = Depends(require_data_upload)
):
    """
    上传文件类型数据（图像、视频等存储在MinIO中的文件）

    认证方式（按优先级排序）：
    1. JWT令牌认证（推荐，主要用于Web应用）
       - Header: Authorization: Bearer <jwt_token>
    2. API密钥认证（用于远程设备与第三方集成，密钥须持有 data_upload 权限）
       - Header: X-API-Key: <api_key>

    支持的数据子类型：
    - rgb: RGB图像
    - nir: 近红外图像
    - red_edge: 红边图像
    - thermal: 热成像
    - multispectral: 多光谱图像
    - video: 视频文件
    """
    current_user = principal.user

    try:
        logger.info(f"[上传文件] 认证成功: {principal.describe()}")

        # 连接到调用者对应的业务数据库
        db: Session | None = principal.open_user_db()

        # 验证数据子类型（使用统一枚举，仅允许 file 类型的子类型）
        file_subtypes = [
            DataSubType.RGB, DataSubType.NIR, DataSubType.RED_EDGE,
            DataSubType.THERMAL, DataSubType.MULTISPECTRAL, DataSubType.VIDEO
        ]
        try:
            subtype_enum = DataSubType(data_subtype)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的数据子类型: {data_subtype}，支持的类型: {', '.join(s.value for s in file_subtypes)}"
            )
        if subtype_enum not in file_subtypes:
            raise HTTPException(
                status_code=400,
                detail=f"数据子类型 {data_subtype} 不属于文件类型，请使用 /upload-data 接口"
            )

        # 读取文件数据
        file_data = await file.read()

        # 如果是图像，进行格式检测和验证
        data_format = None
        if file.content_type and file.content_type.startswith('image/'):
            image_processor = get_image_processor()
            format_info = image_processor.detect_image_format(file_data, file.filename)
            data_format = format_info['extension']

            # 验证图像文件
            validation_result = image_processor.validate_image_file(file_data)
            if not validation_result['is_valid']:
                raise HTTPException(
                    status_code=400,
                    detail=f"图像验证失败: {'; '.join(validation_result['errors'])}"
                )
        elif file.content_type and file.content_type.startswith('video/'):
            # 视频文件格式
            ext_map = {
                'video/mp4': 'mp4',
                'video/quicktime': 'mov',
                'video/x-msvideo': 'avi',
                'video/x-matroska': 'mkv'
            }
            data_format = ext_map.get(file.content_type, file.filename.split('.')[-1] if file.filename and '.' in file.filename else 'mp4')
        else:
            data_format = file.filename.split('.')[-1] if file.filename and '.' in file.filename else 'bin'

        # 生成唯一文件名
        unique_filename = f"{uuid.uuid4().hex}_{int(datetime.now().timestamp())}.{data_format}"

        # 上传文件到MinIO (路径规范: user_{userid}/data/session_{session_id}/)
        try:
            storage_manager = get_storage_manager()
        except Exception as e:
            logger.error(f"[上传文件] 对象存储不可用: {str(e)}")
            raise HTTPException(status_code=503, detail=f"对象存储服务不可用: {str(e)}")

        upload_result = storage_manager.upload_bytes(
            user_id=str(current_user.userid),
            data=file_data,
            filename=unique_filename,
            session_id=session_id,
            content_type=file.content_type or 'application/octet-stream'
        )

        if not upload_result['success']:
            raise HTTPException(status_code=503, detail=f"文件写入对象存储失败: {upload_result['message']}")

        # 计算文件校验和
        checksum = None
        if file.content_type and file.content_type.startswith('image/'):
            image_processor = get_image_processor()
            checksum = image_processor.calculate_checksum(file_data)

        # 创建数据库记录
        data_id = create_raw_data(
            db=db,
            session_id=session_id,
            data_type=DataType.FILE.value,
            data_subtype=data_subtype,
            data_value=upload_result['url'],  # MinIO存储地址
            data_format=data_format,
            bucket_name=upload_result['bucket'],
            object_key=upload_result['path'],
            capture_time=datetime.now(),
            location_geom=location_geom,
            altitude_m=altitude_m,
            heading=heading,
            file_meta={
                "original_filename": file.filename,
                "stored_filename": unique_filename,
                "file_size_bytes": len(file_data),
                "content_type": file.content_type,
                "description": description
            },
            acquisition_meta={
                "upload_time": datetime.now().isoformat(),
                "upload_method": principal.auth_method
            },
            quality_score=1.0,
            checksum=checksum,
            is_valid=True
        )

        if not data_id:
            raise HTTPException(
                status_code=400,
                detail="文件上传失败：会话不存在或状态不允许上传数据"
            )

        # 上传时携带的标签（multipart 下为 JSON 字符串）
        tag_result = _apply_upload_tags(
            db, data_id, _parse_form_json(tag_ids, list), _parse_form_json(tags, list)
        )

        # 记录操作日志
        try:
            create_log(db, "info", "data.upload_file",
                       f"用户 {current_user.username} 上传文件: {file.filename} ({data_subtype})",
                       related_id=data_id, related_type="raw_data")
        except Exception:
            pass

        return {
            "code": 200,
            "message": "success",
            "data": UploadFileResponse(
                data_id=data_id,
                object_key=upload_result['path'],
                access_url=upload_result['url'],
                data_type=DataType.FILE,
                data_subtype=subtype_enum,
                file_size_bytes=len(file_data),
                file_size_mb=round(len(file_data) / (1024 * 1024), 2),
                data_format=data_format,
                upload_time=datetime.now().isoformat(),
                **tag_result
            ).model_dump()
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[上传文件] 失败: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"文件上传失败: {str(e)}")
    finally:
        if db is not None:
            db.close()


def _load_user_storage_snapshot(user_id: str):
    """
    取该用户的对象存储句柄，以及该用户前缀下的全部对象路径

    返回 `(storage, object_keys)`：调用方既要用路径集合做存在性比对，
    也要用同一个句柄做后续的批量删除。
    """
    storage = get_storage_manager()
    prefix = f"user_{user_id}/"
    return storage, set(storage.list_object_keys(prefix))


@router.get("/integrity/object-keys", summary="巡检原始数据与对象存储的一致性")
async def check_object_key_integrity(
    sample_limit: int = Query(20, ge=1, le=200, description="报告中返回的问题样例条数"),
    scan_limit: int = Query(5000, ge=1, le=50000, description="最多扫描多少条记录"),
    current_user: User = Depends(get_current_user)
):
    """
    检查「库里有 object_key、但 MinIO 里没有对应对象」的悬空记录

    典型来源：早期上传使用 user_{id}/raw/images/ 路径，后期统一为
    user_{id}/data/session_{sid}/，旧路径文件清理后库里的记录就成了悬空记录，
    前端表现为图片打不开。

    报告字段：
    - orphan_rows：会话已不存在的孤儿记录（可直接清理）
    - missing_in_session：会话仍在但文件缺失（需人工确认）
    - truncated：为 true 表示被 scan_limit 截断，计数只是已扫描部分的统计
    """
    db = get_user_db(str(current_user.userid))
    try:
        try:
            storage, object_keys = _load_user_storage_snapshot(str(current_user.userid))
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"无法访问对象存储: {str(e)}")

        report = scan_object_key_integrity(
            db, object_keys, sample_limit=sample_limit, scan_limit=scan_limit
        )
        report["bucket"] = storage.BUCKET_NAME
        report["objects_in_bucket"] = len(object_keys)
        return report
    finally:
        db.close()


@router.post("/integrity/object-keys/cleanup", summary="清理悬空的原始数据记录")
async def cleanup_object_key_integrity(
    payload: IntegrityCleanupRequest,
    current_user: User = Depends(get_current_user)
):
    """
    清理体检发现的问题记录

    - 默认只清理「会话已不存在」的孤儿记录：界面上看不到，其文件也无引用，
      文件若仍在对象存储中会一并删除
    - include_missing_in_session=true 时才清理「会话仍在但对象缺失」的记录
    - dry_run=true（默认）只返回将要删除的内容，不实际删除
    """
    db = get_user_db(str(current_user.userid))
    try:
        try:
            storage, object_keys = _load_user_storage_snapshot(str(current_user.userid))
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"无法访问对象存储: {str(e)}")

        targets = collect_integrity_targets(
            db,
            object_keys,
            include_missing_in_session=payload.include_missing_in_session,
            limit=payload.limit
        )
        target_ids = [item["id"] for item in targets]

        # 孤儿记录里仍存在的对象：文件已无人引用，随记录一起清掉
        stale_object_keys = [
            key for key in get_object_keys_by_ids(db, target_ids)
            if key in object_keys
        ]

        if payload.dry_run:
            return {
                "dry_run": True,
                "deleted_rows": 0,
                "deleted_objects": 0,
                "candidate_rows": len(target_ids),
                "candidate_objects": len(stale_object_keys),
                "samples": targets[:20],
                "sample_objects": stale_object_keys[:20]
            }

        deleted_rows = delete_raw_data_records(db, target_ids)

        deleted_objects = 0
        if stale_object_keys:
            result = storage.delete_objects(stale_object_keys)
            deleted_objects = result.get("deleted", 0) or 0

        try:
            create_log(db, "warning", "data.integrity_cleanup",
                       f"用户 {current_user.username} 清理悬空数据记录 {deleted_rows} 条、对象 {deleted_objects} 个",
                       related_type="raw_data")
        except Exception:
            pass

        return {
            "dry_run": False,
            "deleted_rows": deleted_rows,
            "deleted_objects": deleted_objects,
            "candidate_rows": len(target_ids),
            "candidate_objects": len(stale_object_keys),
            "samples": targets[:20]
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"[悬空数据清理] 失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"清理悬空数据失败: {str(e)}")
    finally:
        db.close()

