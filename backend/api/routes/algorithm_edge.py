"""
算法边缘部署包接口（任务书 A 任务 2/3）

契约依据：《契约约定.md》
- C2  上传：统一走 POST /api/algorithms/upload（算法包内嵌边缘内容，
      由 storage/edge_package_builder.py 拆分入库），不再提供独立边缘包上传接口
- C2  下载 GET /{algorithm_id}/edge/packages/{arch}/{precision}/download（公开）
- C1  manifest GET /{algorithm_id}/edge/manifest（公开，裸 JSON 不套信封）
"""

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.download_stream import streaming_object_response
from api.routes.auth import get_current_user
from database.db_models.meta_model import Algorithm, User
from database.db_services import algorithm_edge_service
from database.db_services import algorithm_service
from database.db_services.log_service import create_log
from database.main_db import get_meta_db
from database.user_db_manager import get_user_db
from storage.edge_package_builder import normalize_input
from storage.minio_client import MinioClient, minio_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/algorithms", tags=["algorithms"])


def _get_algorithm_or_404(db: Session, algorithm_id: str) -> Algorithm:
    algorithm = algorithm_service.get_algorithm_by_id(db, algorithm_id)
    if not algorithm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="算法不存在")
    return algorithm


def _record_log(current_user: User, message: str, algorithm_id: str, action: str):
    """操作日志写用户库，失败不影响主流程"""
    try:
        user_db = get_user_db(str(current_user.userid))
        try:
            create_log(user_db, "info", action, message,
                       related_id=algorithm_id, related_type="algorithm")
        finally:
            user_db.close()
    except Exception as e:
        logger.warning(f"记录边缘包日志失败: {e}")


@router.get("/{algorithm_id}/edge/packages/{arch}/{precision}/download", summary="下载边缘部署包")
async def download_edge_package(
    algorithm_id: str,
    arch: str,
    precision: str,
    range_header: Optional[str] = Header(default=None, alias="Range"),
    db: Session = Depends(get_meta_db),
):
    """
    下载边缘部署包（契约 C2，公开访问，与现有算法下载一致）

    流式返回 zip，支持 HTTP Range（断点续传/分片读取）；不存在返回 404。
    """
    _get_algorithm_or_404(db, algorithm_id)
    record = algorithm_edge_service.get_edge_package(db, algorithm_id, arch, precision)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="边缘包不存在")

    try:
        headers = {
            "Content-Disposition": f'attachment; filename="{arch}_{precision}.zip"',
            "Content-Type": "application/zip",
        }
        return streaming_object_response(record.object_key, headers, range_header)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"边缘包下载失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"边缘包下载失败: {e}",
        )


@router.delete("/{algorithm_id}/edge/packages/{arch}/{precision}", summary="删除边缘部署包")
async def delete_edge_package(
    algorithm_id: str,
    arch: str,
    precision: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_meta_db),
):
    """删除边缘部署包记录；共享对象（容器算法包 / 其它边缘记录引用）不删 MinIO 对象"""
    algorithm = _get_algorithm_or_404(db, algorithm_id)
    record = algorithm_edge_service.get_edge_package(db, algorithm_id, arch, precision)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="边缘包不存在")

    shared_with_container = record.object_key == algorithm.minio_path
    shared_with_other = any(
        other.id != record.id and other.object_key == record.object_key
        for other in algorithm_edge_service.list_edge_packages(db, algorithm_id)
    )
    if shared_with_container or shared_with_other:
        logger.info(
            f"边缘包对象与容器算法包/其它边缘记录共享，跳过删除 MinIO 对象: {record.object_key}"
        )
    else:
        try:
            minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, record.object_key)
        except Exception as e:
            logger.warning(f"删除边缘包对象失败（继续删除记录）: {e}")

    algorithm_edge_service.delete_edge_package(db, algorithm_id, arch, precision)

    _record_log(
        current_user,
        f"用户 {current_user.username} 删除边缘包: {arch}/{precision}",
        algorithm_id,
        "algorithm.edge_delete",
    )
    return {"message": "边缘包已删除", "arch": arch, "precision": precision}


class EdgeDeployRequest(BaseModel):
    """切换云端部署版本请求体"""
    arch: str
    precision: str


@router.put("/{algorithm_id}/edge/deploy", summary="切换云端部署的边缘包")
async def set_deployed_edge_package(
    algorithm_id: str,
    request: EdgeDeployRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_meta_db),
):
    """
    手动切换云端部署版本（默认上传时自动部署精度最高的变体）。

    部署版本会体现在 manifest 顶层 deployed_model 与各 model 的 deployed 字段，
    边缘设备以此作为默认加载目标；也可继续用 load_model 指令临时加载其他版本。
    """
    _get_algorithm_or_404(db, algorithm_id)
    record = algorithm_edge_service.get_edge_package(
        db, algorithm_id, request.arch, request.precision
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"边缘包不存在: {request.arch}/{request.precision}",
        )

    algorithm_edge_service.set_deployed(db, algorithm_id, record)

    _record_log(
        current_user,
        f"用户 {current_user.username} 切换云端部署版本: {request.arch}/{request.precision}",
        algorithm_id,
        "algorithm.edge_deploy",
    )
    return {
        "message": "云端部署版本已切换",
        "deployed": {
            "arch": record.arch,
            "precision": record.precision,
            "download_url": f"/api/algorithms/{algorithm_id}/edge/packages/{record.arch}/{record.precision}/download",
        },
    }


@router.get("/{algorithm_id}/edge/manifest", summary="获取边缘模型清单（manifest）")
async def get_edge_manifest(
    algorithm_id: str,
    db: Session = Depends(get_meta_db),
):
    """
    下发边缘模型清单（契约 C1，公开访问，裸 JSON 不套信封）

    - models[] 按 list_edge_packages 记录拼装，arch+precision 唯一
    - deployed_model 为云端当前部署版本（默认精度最高的变体，
      可经 PUT /{id}/edge/deploy 手动切换）；各 model 的 deployed 布尔同步
    - updated_at 取所有边缘包中最大的 created_at；无包时取当前时间
    - name 取 algorithms.name，task 固定 classification
    """
    algorithm = _get_algorithm_or_404(db, algorithm_id)

    records = algorithm_edge_service.list_edge_packages(db, algorithm_id)
    deployed = algorithm_edge_service.get_deployed(db, algorithm_id)

    models = []
    max_created = None
    for r in records:
        if max_created is None or (r.created_at and r.created_at > max_created):
            max_created = r.created_at
        models.append({
            "arch": r.arch,
            "precision": r.precision,
            "format": r.format,
            "backend": r.backend,
            "object_key": r.object_key,
            "download_url": f"/api/algorithms/{algorithm_id}/edge/packages/{r.arch}/{r.precision}/download",
            "file_size": r.file_size,
            "sha256": r.sha256,
            "params_m": r.params_m,
            "flops_g": r.flops_g,
            "top1": r.top1,
            "macro_f1": r.macro_f1,
            "latency_ms_ref": r.latency_ms_ref,
            "classes": json.loads(r.classes) if r.classes else [],
            "class_names_zh": json.loads(r.class_names_zh) if r.class_names_zh else None,
            "input": normalize_input(json.loads(r.input) if r.input else {}),
            "deployed": bool(r.is_deployed),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })

    updated_at = (max_created or datetime.now(timezone.utc)).isoformat()

    return {
        "schema_version": "1.0",
        "algorithm_id": algorithm_id,
        "algorithm_uuid": algorithm.uuid,
        "name": algorithm.name,
        "task": "classification",
        "updated_at": updated_at,
        "deployed_model": (
            {
                "arch": deployed.arch,
                "precision": deployed.precision,
                "download_url": f"/api/algorithms/{algorithm_id}/edge/packages/{deployed.arch}/{deployed.precision}/download",
            }
            if deployed else None
        ),
        "models": models,
    }
