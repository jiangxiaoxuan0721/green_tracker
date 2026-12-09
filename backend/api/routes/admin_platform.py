"""
管理员平台路由
提供平台级真实统计与用户权限管理接口
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.routes.auth import AuthPrincipal, require_admin
from database.db_services import algorithm_service
from database.db_services.admin_stats_service import (
    build_admin_users,
    build_platform_overview,
    build_usage_report,
)
from database.db_models.meta_model import Algorithm, AlgorithmEdgePackage, User
from database.main_db import get_meta_db
from storage.minio_client import MinioClient, minio_client

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin/platform",
    tags=["admin-platform"],
    dependencies=[Depends(require_admin)],
)


class RoleUpdateRequest(BaseModel):
    role: str


class StatusUpdateRequest(BaseModel):
    status: str


class UserBrief(BaseModel):
    user_id: str
    username: str
    email: Optional[str] = None
    role: str
    status: str


@router.get("/overview")
async def get_platform_overview(db: Session = Depends(get_meta_db)):
    """平台真实统计快照"""
    return build_platform_overview(db)


@router.get("/usage")
async def get_usage_report(db: Session = Depends(get_meta_db)):
    """用量管理：业务数量 + MinIO 真实存储占用"""
    return build_usage_report(db)


@router.get("/users")
async def list_admin_users(
    keyword: Optional[str] = None,
    db: Session = Depends(get_meta_db),
):
    """用户列表（管理员视角）"""
    return build_admin_users(db, keyword or "")


@router.patch("/users/{user_id}/role", response_model=UserBrief)
async def update_user_role(
    user_id: str,
    request: RoleUpdateRequest,
    db: Session = Depends(get_meta_db),
    principal: AuthPrincipal = Depends(require_admin),
):
    """提升或撤销用户管理员角色"""
    if request.role not in ("admin", "user"):
        raise HTTPException(status_code=400, detail="角色只能是 admin 或 user")

    target = db.query(User).filter(User.userid == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")

    current_role = getattr(target, "role", "user")
    if current_role == request.role:
        return UserBrief(
            user_id=str(target.userid),
            username=target.username,
            email=target.email,
            role=current_role,
            status=target.status,
        )

    if str(principal.user_id) == user_id and request.role != "admin":
        raise HTTPException(status_code=400, detail="不能移除自己的管理员角色")

    if current_role == "admin" and request.role == "user":
        admin_count = db.query(User).filter(User.role == "admin").count()
        if admin_count <= 1:
            raise HTTPException(status_code=400, detail="至少需要保留一名管理员")

    target.role = request.role
    db.commit()
    db.refresh(target)

    return UserBrief(
        user_id=str(target.userid),
        username=target.username,
        email=target.email,
        role=target.role,
        status=target.status,
    )


@router.patch("/users/{user_id}/status", response_model=UserBrief)
async def update_user_status(
    user_id: str,
    request: StatusUpdateRequest,
    db: Session = Depends(get_meta_db),
    principal: AuthPrincipal = Depends(require_admin),
):
    """启用或停用用户账号"""
    if request.status not in ("active", "suspended"):
        raise HTTPException(status_code=400, detail="状态只能是 active 或 suspended")

    target = db.query(User).filter(User.userid == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")

    if str(principal.user_id) == user_id and request.status != "active":
        raise HTTPException(status_code=400, detail="不能停用当前登录的账号")

    target.status = request.status
    db.commit()
    db.refresh(target)

    return UserBrief(
        user_id=str(target.userid),
        username=target.username,
        email=target.email,
        role=getattr(target, "role", "user"),
        status=target.status,
    )


def _algorithm_brief(algorithm: Algorithm) -> dict:
    """算法列表/详情的公共字段"""
    return {
        "id": str(algorithm.id),
        "uuid": algorithm.uuid,
        "name": algorithm.name,
        "description": algorithm.description,
        "category": algorithm.category,
        "author_name": algorithm.author_name,
        "version": algorithm.version,
        "status": algorithm.status,
        "framework": algorithm.framework,
        "file_size": algorithm.file_size,
        "downloads": algorithm.downloads,
        "calls": algorithm.calls,
        "rating": algorithm.rating,
        "minio_path": algorithm.minio_path,
        "docker_image": algorithm.docker_image,
        "created_at": algorithm.created_at,
        "updated_at": algorithm.updated_at,
    }


@router.get("/algorithms")
async def list_admin_algorithms(
    keyword: Optional[str] = None,
    status_filter: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_meta_db),
):
    """管理员算法列表（包含所有状态）"""
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    skip = (page - 1) * page_size

    items, total = algorithm_service.get_algorithm_list(
        db,
        skip=skip,
        limit=page_size,
        search=keyword,
        status=status_filter,
        include_all_statuses=True,
    )
    return {
        "items": [_algorithm_brief(item) for item in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/algorithms/{algorithm_id}")
async def get_admin_algorithm(algorithm_id: str, db: Session = Depends(get_meta_db)):
    """管理员算法详情"""
    algorithm = algorithm_service.get_algorithm_by_id(db, algorithm_id)
    if not algorithm:
        raise HTTPException(status_code=404, detail="算法不存在")

    edge_count = (
        db.query(AlgorithmEdgePackage)
        .filter(AlgorithmEdgePackage.algorithm_id == algorithm.id)
        .count()
    )
    objects = minio_client.list_object_sizes(
        MinioClient.ALGORITHMS_BUCKET, f"{algorithm.uuid}/"
    )

    return {
        **_algorithm_brief(algorithm),
        "edge_packages": edge_count,
        "minio_objects": len(objects),
        "minio_bytes": sum(obj["size"] for obj in objects),
    }


@router.delete("/algorithms/{algorithm_id}")
async def delete_admin_algorithm(
    algorithm_id: str,
    db: Session = Depends(get_meta_db),
    principal: AuthPrincipal = Depends(require_admin),
):
    """管理员删除算法：级联清理容器、镜像、MinIO 对象与数据库记录"""
    algorithm = algorithm_service.get_algorithm_by_id(db, algorithm_id)
    if not algorithm:
        raise HTTPException(status_code=404, detail="算法不存在")

    if algorithm.docker_image:
        try:
            from storage.container_manager import ContainerManager
            from storage.image_build_service import ImageBuildService

            cm = ContainerManager()
            await cm.remove_container(algorithm.uuid)
            ibs = ImageBuildService()
            image_tag = ImageBuildService.image_tag(algorithm.uuid)
            await ibs._exec(["docker", "rmi", "-f", image_tag], check=False)
        except Exception as e:
            logger.warning(f"管理员清理算法容器/镜像失败: {e}")

    objects = minio_client.list_object_sizes(
        MinioClient.ALGORITHMS_BUCKET, f"{algorithm.uuid}/"
    )
    if objects:
        failed = minio_client.remove_objects(
            MinioClient.ALGORITHMS_BUCKET, [obj["name"] for obj in objects]
        )
        if failed:
            logger.warning(f"管理员删除算法 MinIO 对象存在失败项: {failed}")
    elif algorithm.minio_path:
        try:
            minio_client.remove_object(
                MinioClient.ALGORITHMS_BUCKET, algorithm.minio_path
            )
        except Exception as e:
            logger.warning(f"管理员删除算法 MinIO 文件失败: {e}")

    algorithm_service.delete_algorithm(db, algorithm_id)
    return {
        "message": "删除成功",
        "deleted_by": principal.username,
        "algorithm_name": algorithm.name,
    }
