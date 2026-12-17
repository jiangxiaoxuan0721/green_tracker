"""
原始数据服务模块
提供原始数据的增删改查功能

注意：每个用户有独立的数据库，因此不需要 user_id 过滤
"""

from sqlalchemy import desc, Float, func, and_, or_
from sqlalchemy.orm import Session
from database.db_models.user_models import RawData, RawDataTag, CollectionSession, Device, Field
from typing import Optional, List, Dict, Any
from datetime import datetime

def create_raw_data(
    db: Session,
    session_id: str,
    data_type: str,
    data_value: str,
    capture_time: Optional[datetime] = None,
    data_subtype: Optional[str] = None,
    data_unit: Optional[str] = None,
    data_format: Optional[str] = None,
    bucket_name: Optional[str] = None,
    object_key: Optional[str] = None,
    location_geom: Optional[str] = None,
    altitude_m: Optional[float] = None,
    heading: Optional[float] = None,
    sensor_meta: Optional[Dict[str, Any]] = None,
    file_meta: Optional[Dict[str, Any]] = None,
    acquisition_meta: Optional[Dict[str, Any]] = None,
    quality_score: Optional[float] = None,
    quality_flags: Optional[Any] = None,
    checksum: Optional[str] = None,
    is_valid: Optional[bool] = True,
    validation_notes: Optional[str] = None
) -> Optional[str]:
    """
    创建新的原始数据记录

    Args:
        db: 数据库会话
        session_id: 采集会话ID
        data_type: 数据类型
        data_value: 数据值
        capture_time: 采集时间
        data_subtype: 数据子类型
        data_unit: 数据单位
        data_format: 数据格式
        bucket_name: MinIO bucket名称
        object_key: MinIO对象路径
        location_geom: 位置几何信息
        altitude_m: 采集高度
        heading: 朝向
        sensor_meta: 传感器元数据
        file_meta: 文件元数据
        acquisition_meta: 采集元数据
        quality_score: 质量评分
        quality_flags: 质量标记
        checksum: 文件校验值
        is_valid: 是否有效
        validation_notes: 验证备注

    Returns:
        str: 创建的原始数据ID，失败返回None
    """
    print(f"[后端RawDataService] 创建原始数据: 类型={data_type}")

    # 校验数据大类，仅允许 environmental / soil / file
    VALID_DATA_TYPES = {"environmental", "soil", "file"}
    if data_type not in VALID_DATA_TYPES:
        print(f"[后端RawDataService] 无效的数据大类: {data_type}")
        return None

    try:
        # 验证会话状态 - 只有进行中的会话才能上传数据
        session_record = db.query(CollectionSession).filter(
            CollectionSession.id == session_id
        ).first()
        
        if not session_record:
            print(f"[后端RawDataService] 会话不存在: {session_id}")
            return None
            
        if session_record.status not in ['running', 'in_progress']:
            print(f"[后端RawDataService] 会话状态不允许上传数据: {session_record.status}")
            return None

        new_raw_data = RawData(
            session_id=session_id,
            data_type=data_type,
            data_value=data_value,
            capture_time=capture_time or datetime.now(),
            data_subtype=data_subtype,
            data_unit=data_unit,
            data_format=data_format,
            bucket_name=bucket_name,
            object_key=object_key,
            location_geom=location_geom,
            altitude_m=altitude_m,
            heading=heading,
            sensor_meta=sensor_meta,
            file_meta=file_meta,
            acquisition_meta=acquisition_meta,
            quality_score=quality_score,
            quality_flags=quality_flags,
            checksum=checksum,
            is_valid=is_valid,
            validation_notes=validation_notes,
            # 添加数据库表结构中存在但模型定义中缺失的字段
            processing_status='pending',  # 处理状态，必需字段
            ai_status='pending',          # AI分析状态，必需字段
        )

        db.add(new_raw_data)
        db.commit()
        db.refresh(new_raw_data)

        print(f"[后端RawDataService] 成功创建原始数据，ID={new_raw_data.id}")
        return str(new_raw_data.id)

    except Exception as e:
        print(f"[后端RawDataService] 创建原始数据失败: {str(e)}")
        db.rollback()
        return None


def get_raw_data_by_id(db: Session, raw_data_id: str) -> Optional[Dict[str, Any]]:
    """
    根据ID获取原始数据详情

    Args:
        db: 数据库会话
        raw_data_id: 原始数据ID

    Returns:
        Dict[str, Any]: 原始数据详情，如果不存在则返回None
    """
    # 添加错误处理，数据库中的ID是String类型，直接使用字符串查询
    try:
        # 直接使用字符串ID，不转换为UUID，因为数据库字段是String类型
        raw_data = db.query(RawData).filter(RawData.id == str(raw_data_id)).first()

        if not raw_data:
            return None

        return {
            "id": str(raw_data.id),
            "session_id": str(raw_data.session_id) if raw_data.session_id is not None else None,
            "data_type": raw_data.data_type,
            "data_subtype": raw_data.data_subtype,
            "data_unit": raw_data.data_unit,
            "data_value": raw_data.data_value,
            "data_format": raw_data.data_format,
            "bucket_name": raw_data.bucket_name,
            "object_key": raw_data.object_key,
            "altitude_m": raw_data.altitude_m,
            "heading": raw_data.heading,
            "sensor_meta": raw_data.sensor_meta,
            "file_meta": raw_data.file_meta,
            "acquisition_meta": raw_data.acquisition_meta,
            "quality_score": raw_data.quality_score,
            "quality_flags": raw_data.quality_flags,
            "checksum": raw_data.checksum,
            "is_valid": raw_data.is_valid,
            "validation_notes": raw_data.validation_notes,
            "processing_status": raw_data.processing_status,
            "ai_status": raw_data.ai_status,
            "capture_time": raw_data.capture_time.isoformat() if raw_data.capture_time is not None else None,
            "created_at": raw_data.created_at.isoformat() if raw_data.created_at is not None else None,
            "updated_at": raw_data.updated_at.isoformat() if raw_data.updated_at is not None else None
        }
    except Exception as e:
        print(f"[后端RawDataService] 获取原始数据详情失败: {str(e)}")
        return None


def get_raw_data_list_for_frontend(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    session_id: Optional[str] = None,
    data_type: Optional[str] = None,
    data_subtype: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None
) -> Dict[str, Any]:
    """
    获取原始数据列表（前端展示）

    Args:
        db: 数据库会话
        page: 页码
        page_size: 每页数量
        session_id: 会话ID过滤
        data_type: 数据类型过滤
        data_subtype: 数据子类型过滤
        start_time: 采集时间下界（含）
        end_time: 采集时间上界（含）

    Returns:
        Dict[str, Any]: 分页数据列表和分页信息
    """
    # 构建查询，先查询原始数据
    query = db.query(RawData)

    # 添加过滤条件
    if session_id:
        try:
            # 支持多个session_id（逗号分隔）
            if ',' in str(session_id):
                session_ids = [s.strip() for s in str(session_id).split(',') if s.strip()]
                if session_ids:
                    query = query.filter(RawData.session_id.in_(session_ids))
            else:
                # 单个session_id
                session_str = str(session_id)
                query = query.filter(RawData.session_id == session_str)
        except Exception as e:
            print(f"[后端RawDataService] 处理会话ID时出错: {session_id}, 错误: {e}")
            return {"items": [], "pagination": {"page": page, "page_size": page_size, "total_count": 0, "total_pages": 0}}

    if data_type:
        query = query.filter(RawData.data_type == data_type)

    if data_subtype:
        query = query.filter(RawData.data_subtype == data_subtype)

    if start_time:
        query = query.filter(RawData.capture_time >= start_time)

    if end_time:
        query = query.filter(RawData.capture_time <= end_time)

    # 计算总数
    total_count = query.count()

    # 分页
    offset = (page - 1) * page_size
    raw_data_list = query.order_by(desc(RawData.capture_time)).offset(offset).limit(page_size).all()

    # 批量预加载所有关联的 CollectionSession（消除 N+1 查询）
    session_ids = set()
    for item in raw_data_list:
        if item.session_id:
            session_ids.add(item.session_id)
    sessions_map = {}
    if session_ids:
        sessions = db.query(CollectionSession).filter(CollectionSession.id.in_(session_ids)).all()
        sessions_map = {s.id: s for s in sessions}

    # 构建 MinIO URL 前缀（一次性，避免每项都读取 env）
    import os as _os
    _minio_endpoint = _os.getenv('MINIO_ENDPOINT', 'localhost')
    _minio_port = _os.getenv('MINIO_PORT', '9090')
    _minio_secure = _os.getenv('MINIO_SECURE', 'false').lower() == 'true'
    _minio_bucket = _os.getenv('MINIO_BUCKET_NAME', 'green-tracker-minio')
    _minio_protocol = 'https' if _minio_secure else 'http'
    _minio_url_prefix = f"{_minio_protocol}://{_minio_endpoint}:{_minio_port}/{_minio_bucket}/"

    # 转换为前端显示格式
    items = []
    for raw_data_item in raw_data_list:
        # 从批量加载的 map 中获取会话信息
        session_item = sessions_map.get(raw_data_item.session_id)

        # 构建会话信息
        session_info = None
        if session_item:
            session_info = {
                "id": str(session_item.id),
                "mission_name": session_item.mission_name,
                "mission_type": session_item.mission_type
            }

        # 根据数据类型显示不同的值
        if raw_data_item.data_type == "image" or raw_data_item.data_type == "file":  # pyright: ignore[reportGeneralTypeIssues]
            # 图像/文件类型：直接拼接 MinIO 公开 URL（不做 HTTP HEAD 检查，避免超时）
            if raw_data_item.object_key:  # pyright: ignore[reportGeneralTypeIssues]
                display_value = f"{_minio_url_prefix}{raw_data_item.object_key}"
            elif raw_data_item.data_value and str(raw_data_item.data_value).startswith("http"):  # pyright: ignore[reportGeneralTypeIssues]
                display_value = str(raw_data_item.data_value)
            else:
                display_value = ""
        elif raw_data_item.data_value:  # pyright: ignore[reportGeneralTypeIssues]
            # 数值类型，如果有单位则添加单位
            if raw_data_item.data_unit:  # pyright: ignore[reportGeneralTypeIssues]
                display_value = f"{str(raw_data_item.data_value)} {str(raw_data_item.data_unit)}"
            else:
                display_value = str(raw_data_item.data_value)
        else:
            display_value = ""

        items.append({
            "id": str(raw_data_item.id),
            "session": session_info,
            "data_type": raw_data_item.data_type,
            "data_subtype": raw_data_item.data_subtype,
            "data_value": display_value,
            "data_format": raw_data_item.data_format,
            "quality_score": raw_data_item.quality_score,
            "capture_time": raw_data_item.capture_time.isoformat() if raw_data_item.capture_time is not None else None,
            "is_valid": raw_data_item.is_valid,
            "object_key": raw_data_item.object_key  # 添加object_key字段供前端使用
        })

    # 构建分页信息
    total_pages = (total_count + page_size - 1) // page_size

    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1
        }
    }


def update_processing_status(db: Session, raw_data_id: str, processing_status: str) -> bool:
    """
    更新原始数据处理状态

    Args:
        db: 数据库会话
        raw_data_id: 原始数据ID
        processing_status: 处理状态

    Returns:
        bool: 更新是否成功
    """
    try:
        # 直接使用字符串ID，不转换为UUID，因为数据库字段是String类型
        affected_rows = db.query(RawData).filter(
            RawData.id == str(raw_data_id)
        ).update({"processing_status": processing_status})

        db.commit()
        return affected_rows > 0
    except Exception as e:
        print(f"[后端RawDataService] 更新处理状态失败: {str(e)}")
        db.rollback()
        return False


def merge_file_meta(db: Session, raw_data_id: str, patch: Dict[str, Any]) -> bool:
    """
    合并写入 raw_data.file_meta 的指定键（不覆盖其他键）

    任务书 A 任务 5：边缘推理结果写入 file_meta["inference"]。
    现有 file_meta 可能为 None，按 dict 合并后写回。

    Args:
        db: 数据库会话
        raw_data_id: 原始数据ID
        patch: 要合并的键值对

    Returns:
        bool: 记录存在且写入成功
    """
    try:
        raw = db.query(RawData).filter(RawData.id == str(raw_data_id)).first()
        if not raw:
            return False
        current = dict(raw.file_meta) if isinstance(raw.file_meta, dict) else {}
        current.update(patch)
        # JSON 字段整体赋值触发变更追踪
        raw.file_meta = current
        db.commit()
        return True
    except Exception as e:
        print(f"[后端RawDataService] 合并file_meta失败: {str(e)}")
        db.rollback()
        return False


def mark_ai_analyzed(db: Session, raw_data_id: str) -> bool:
    """
    标记 AI 分析完成：ai_status=completed 且 ai_analyzed_at=当前时间

    任务书 A 任务 5：现有 update_ai_status 只更新状态字段，本函数一并写时间戳。

    Returns:
        bool: 记录存在且更新成功
    """
    try:
        affected_rows = db.query(RawData).filter(
            RawData.id == str(raw_data_id)
        ).update({
            "ai_status": "completed",
            "ai_analyzed_at": datetime.now(),
        })
        db.commit()
        return affected_rows > 0
    except Exception as e:
        print(f"[后端RawDataService] 标记AI分析完成失败: {str(e)}")
        db.rollback()
        return False


def update_ai_status(db: Session, raw_data_id: str, ai_status: str) -> bool:
    """
    更新原始数据AI分析状态

    Args:
        db: 数据库会话
        raw_data_id: 原始数据ID
        ai_status: AI分析状态

    Returns:
        bool: 更新是否成功
    """
    try:
        # 直接使用字符串ID，不转换为UUID，因为数据库字段是String类型
        affected_rows = db.query(RawData).filter(
            RawData.id == str(raw_data_id)
        ).update({"ai_status": ai_status})

        db.commit()
        return affected_rows > 0
    except Exception as e:
        print(f"[后端RawDataService] 更新AI状态失败: {str(e)}")
        db.rollback()
        return False


def add_raw_data_tag(
    db: Session,
    raw_data_id: str,
    tag_category: str,
    tag_value: str,
    confidence: Optional[float] = None,
    source: str = "manual"
) -> Optional[str]:
    """
    为原始数据添加标签

    Args:
        db: 数据库会话
        raw_data_id: 原始数据ID
        tag_category: 标签类别
        tag_value: 标签值
        confidence: 置信度
        source: 标签来源

    Returns:
        str: 创建的标签ID，失败返回None
    """
    try:
        # 直接使用字符串ID，不转换为UUID，因为数据库字段是String类型
        new_tag = RawDataTag(
            raw_data_id=str(raw_data_id),
            tag_category=tag_category,
            tag_value=tag_value,
            confidence=confidence,
            source=source
        )

        db.add(new_tag)
        db.commit()
        db.refresh(new_tag)

        return str(new_tag.id)
    except Exception as e:
        print(f"[后端RawDataService] 添加标签失败: {str(e)}")
        db.rollback()
        return None


def get_raw_data_tags(db: Session, raw_data_id: str) -> List[Dict[str, Any]]:
    """
    获取原始数据的所有标签

    Args:
        db: 数据库会话
        raw_data_id: 原始数据ID

    Returns:
        List[Dict[str, Any]]: 标签列表
    """
    # 直接使用字符串ID，不转换为UUID，因为数据库字段是String类型
    try:
        tags = db.query(RawDataTag).filter(
            RawDataTag.raw_data_id == str(raw_data_id)
        ).all()
    except Exception as e:
        print(f"[后端RawDataService] 获取标签失败: {str(e)}")
        return []

    return [
        {
            "id": str(tag.id),
            "tag_category": tag.tag_category,
            "tag_value": tag.tag_value,
            "confidence": tag.confidence,
            "source": tag.source,
            "created_at": tag.created_at.isoformat() if tag.created_at is not None else None
        }
        for tag in tags
    ]


def get_session_data_types(db: Session, session_id: str, data_type: Optional[str] = None) -> Dict[str, Any]:
    """
    获取指定会话中可用的数据类型和子类型

    Args:
        db: 数据库会话
        session_id: 会话ID
        data_type: 可选的数据类型过滤，用于过滤子类型

    Returns:
        Dict[str, Any]: 包含dataTypes和dataSubtypes的字典
    """
    try:
        # 确保session_id是字符串格式进行匹配
        session_str = str(session_id)

        # 查询该会话中的所有数据类型和子类型
        data_types = db.query(RawData.data_type).filter(
            RawData.session_id == session_str,
            RawData.is_valid == True
        ).distinct().all()

        # 构建子类型查询
        subtypes_query = db.query(RawData.data_subtype).filter(
            RawData.session_id == session_str,
            RawData.is_valid == True,
            RawData.data_subtype.isnot(None),
            RawData.data_subtype != ""
        )

        # 如果指定了数据类型，添加过滤条件
        if data_type and data_type != 'all':
            subtypes_query = subtypes_query.filter(RawData.data_type == data_type)

        data_subtypes = subtypes_query.distinct().all()

        # 转换为列表格式
        data_types_list = [{"value": dt[0], "label": dt[0]} for dt in data_types if dt[0]]
        data_subtypes_list = [{"value": dst[0], "label": dst[0]} for dst in data_subtypes if dst[0]]

        return {
            "dataTypes": data_types_list,
            "dataSubtypes": data_subtypes_list
        }

    except Exception as e:
        print(f"[后端RawDataService] 获取会话数据类型失败: {str(e)}")
        return {"dataTypes": [], "dataSubtypes": []}


def get_raw_data_statistics(
    db: Session,
    session_ids: Optional[List[str]] = None,
    data_type: Optional[str] = None,
    data_subtype: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None
) -> Dict[str, Any]:
    """
    获取原始数据的统计信息（用于数据分析页面）

    Args:
        db: 数据库会话
        session_ids: 会话ID列表（可选）
        data_type: 数据类型过滤（可选）
        data_subtype: 数据子类型过滤（可选）
        start_time: 开始时间（可选）
        end_time: 结束时间（可选）

    Returns:
        统计信息字典，包含：
        - total_records: 总记录数
        - data_types: 各数据类型的数量
        - average_values: 各数据类型的平均值
        - min_values: 各数据类型的最小值
        - max_values: 各数据类型的最大值
        - session_count: 涉及的会话数量
    """
    try:
        from sqlalchemy import func, and_

        query = db.query(RawData)

        # 过滤会话ID列表
        if session_ids and len(session_ids) > 0:
            query = query.filter(RawData.session_id.in_(session_ids))

        # 过滤数据类型
        if data_type:
            query = query.filter(RawData.data_type == data_type)

        # 过滤数据子类型
        if data_subtype:
            query = query.filter(RawData.data_subtype == data_subtype)

        # 过滤时间范围
        if start_time or end_time:
            time_filter = []
            if start_time:
                time_filter.append(RawData.capture_time >= start_time)
            if end_time:
                time_filter.append(RawData.capture_time <= end_time)
            if time_filter:
                query = query.filter(and_(*time_filter))

        # 统计总记录数
        total_records = query.count()

        if total_records == 0:
            return {
                "total_records": 0,
                "data_types": {},
                "average_values": {},
                "min_values": {},
                "max_values": {},
                "session_count": 0
            }

        # 按data_subtype分组统计
        # 只统计数值类型的数据（环境数据、土壤数据），过滤掉图像/视频等文件类型
        grouped_result = query.filter(
            RawData.data_type.in_(['environmental', 'soil'])
        ).with_entities(
            RawData.data_subtype,
            func.count(RawData.id).label('count'),
            func.avg(func.cast(RawData.data_value, Float)).label('avg_value'),
            func.min(func.cast(RawData.data_value, Float)).label('min_value'),
            func.max(func.cast(RawData.data_value, Float)).label('max_value')
        ).group_by(RawData.data_subtype).all()

        data_types = {}
        average_values = {}
        min_values = {}
        max_values = {}

        for row in grouped_result:
            if row.data_subtype:
                data_types[row.data_subtype] = row.count
                if row.avg_value is not None:
                    average_values[row.data_subtype] = round(row.avg_value, 2)
                if row.min_value is not None:
                    min_values[row.data_subtype] = row.min_value
                if row.max_value is not None:
                    max_values[row.data_subtype] = row.max_value

        # 统计涉及的会话数量
        session_count_query = db.query(func.count(func.distinct(RawData.session_id)))
        if session_ids and len(session_ids) > 0:
            session_count_query = session_count_query.filter(RawData.session_id.in_(session_ids))
        if data_type:
            session_count_query = session_count_query.filter(RawData.data_type == data_type)
        if data_subtype:
            session_count_query = session_count_query.filter(RawData.data_subtype == data_subtype)
        if start_time or end_time:
            time_filter = []
            if start_time:
                time_filter.append(RawData.capture_time >= start_time)
            if end_time:
                time_filter.append(RawData.capture_time <= end_time)
            if time_filter:
                session_count_query = session_count_query.filter(and_(*time_filter))

        session_count = session_count_query.scalar() or 0

        return {
            "total_records": total_records,
            "data_types": data_types,
            "average_values": average_values,
            "min_values": min_values,
            "max_values": max_values,
            "session_count": session_count
        }

    except Exception as e:
        print(f"[后端RawDataService] 获取数据统计失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return {
            "total_records": 0,
            "data_types": {},
            "average_values": {},
            "min_values": {},
            "max_values": {},
            "session_count": 0
        }


def get_overview_statistics(db: Session) -> Dict[str, Any]:
    """
    获取概览页面的统计数据

    返回数据包括：
    - total_devices: 设备总数
    - active_devices: 在线设备数（is_active=True）
    - today_sessions: 今日任务数
    - total_data_records: 总数据记录数
    - recent_activities: 最近活动记录（最近10条）
    - system_status: 系统状态（基于数据库连接和数据量）

    Args:
        db: 数据库会话

    Returns:
        Dict[str, Any]: 包含概览统计数据的字典
    """
    try:
        # 获取当前时间
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = now.replace(hour=23, minute=59, second=59, microsecond=999999)

        # 统计设备总数
        total_devices = db.query(func.count(Device.id)).scalar() or 0

        # 统计在线设备数
        active_devices = db.query(func.count(Device.id)).filter(Device.is_active == True).scalar() or 0

        # 统计今日任务数（今天还在进行中的任务）
        # 条件：任务在今天之前开始，并且尚未完成
        today_sessions = db.query(func.count(CollectionSession.id)).filter(
            CollectionSession.start_time <= now,
            or_(
                CollectionSession.end_time.is_(None),  # 还没结束
                CollectionSession.end_time > now  # 结束时间在未来
            )
        ).scalar() or 0
        
        # 调试：查询所有会话的详细信息
        all_sessions = db.query(
            CollectionSession.id, 
            CollectionSession.start_time,
            CollectionSession.end_time,
            CollectionSession.mission_name
        ).all()
        total_data_records = db.query(func.count(RawData.id)).scalar() or 0

        # 获取最近的活动记录（采集任务）
        recent_sessions = db.query(CollectionSession).order_by(
            desc(CollectionSession.start_time)
        ).limit(10).all()

        # 获取最近的数据记录
        recent_data = db.query(RawData).order_by(desc(RawData.capture_time)).limit(10).all()

        # 组合最近活动
        all_activities = []

        # 添加最近的采集任务
        for session in recent_sessions:
            field_name = "未知地块"
            try:
                field = db.query(Field).filter(Field.id == session.field_id).first()
                if field:
                    field_name = field.name
            except:
                pass

            session_start_time = session.start_time
            all_activities.append({
                "time": session_start_time.strftime("%H:%M") if session_start_time else "",
                "content": f"任务 {session.mission_type or '采集'} 在 {field_name} 开始",
                "type": "session",
                "timestamp": session_start_time.isoformat() if session_start_time else None,
                "_sort_time": session_start_time or datetime.min
            })

        # 添加最近的数据记录
        for data in recent_data:
            data_type_label = data.data_type or "数据"
            if data_type_label in ("image", "file", "video"):
                data_type_label = "图像/文件"
            elif data_type_label == "environmental":
                data_type_label = "环境数据"
            elif data_type_label == "soil":
                data_type_label = "土壤数据"
            elif data_type_label == "spectral":
                data_type_label = "光谱数据"
            elif data_type_label == "multispectral":
                data_type_label = "多光谱数据"
            elif data_type_label == "thermal":
                data_type_label = "热成像数据"

            capture_time = data.capture_time
            all_activities.append({
                "time": capture_time.strftime("%H:%M") if capture_time else "",
                "content": f"采集{data_type_label}",
                "type": "data",
                "timestamp": capture_time.isoformat() if capture_time else None,
                "_sort_time": capture_time or datetime.min
            })

        # 按时间排序并取前10条
        all_activities.sort(key=lambda x: x["_sort_time"], reverse=True)
        recent_activities = all_activities[:10]

        # 移除排序辅助字段
        for activity in recent_activities:
            if "_sort_time" in activity:
                del activity["_sort_time"]

        # 计算系统状态
        system_status = {
            "database": "正常" if total_data_records >= 0 else "异常",
            "message_queue": "正常",
            "disk_usage": "正常" if total_data_records < 100000 else "警告"
        }

        return {
            "total_devices": total_devices,
            "active_devices": active_devices,
            "today_sessions": today_sessions,
            "total_data_records": total_data_records,
            "recent_activities": recent_activities,
            "system_status": system_status
        }

    except Exception as e:
        print(f"[后端RawDataService] 获取概览统计失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return {
            "total_devices": 0,
            "active_devices": 0,
            "today_sessions": 0,
            "total_data_records": 0,
            "recent_activities": [],
            "system_status": {
                "database": "异常",
                "message_queue": "未知",
                "disk_usage": "未知"
            }
        }


def get_timeseries_data(
    db: Session,
    session_ids: Optional[List[str]] = None,
    data_subtypes: Optional[List[str]] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = 200
) -> Dict[str, Any]:
    """
    获取时序数据，用于折线图展示

    按 data_subtype 分组返回时间-数值对，专为前端图表优化。

    Args:
        db: 数据库会话
        session_ids: 会话ID列表
        data_subtypes: 数据子类型列表，如 ["temperature", "humidity"]
        start_time: 开始时间
        end_time: 结束时间
        limit: 每个子类型最多返回的数据点数

    Returns:
        {
            "series": {
                "temperature": [{"time": "2024-01-01T10:00:00", "value": 25.3}, ...],
                "humidity": [...]
            }
        }
    """
    try:
        query = db.query(
            RawData.data_subtype,
            RawData.data_value,
            RawData.capture_time
        )

        # 只查询数值类型（environmental 和 soil），排除文件类型
        query = query.filter(RawData.data_type.in_(['environmental', 'soil']))

        if session_ids:
            query = query.filter(RawData.session_id.in_(session_ids))

        if data_subtypes:
            query = query.filter(RawData.data_subtype.in_(data_subtypes))

        if start_time:
            query = query.filter(RawData.capture_time >= start_time)

        if end_time:
            query = query.filter(RawData.capture_time <= end_time)

        # 按时间升序排列，便于绘制折线图
        query = query.order_by(RawData.capture_time.asc())

        results = query.all()

        # 按 data_subtype 分组
        series: Dict[str, list] = {}
        for row in results:
            subtype = row.data_subtype or 'unknown'
            if subtype not in series:
                series[subtype] = []

            # 限制每个子类型的数据点数
            if limit and len(series[subtype]) >= limit:
                continue

            try:
                value = float(row.data_value) if row.data_value else None
            except (ValueError, TypeError):
                value = None

            if value is not None:
                series[subtype].append({
                    "time": row.capture_time.isoformat() if row.capture_time else None,
                    "value": value
                })

        return {"series": series}

    except Exception as e:
        print(f"[后端RawDataService] 获取时序数据失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return {"series": {}}
