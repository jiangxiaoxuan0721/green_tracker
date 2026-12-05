"""
数据标注模块 API 路由
标签组/标签 CRUD、标注工作队列、数据包查询与标注保存。

所有数据位于当前用户库，天然按用户隔离。
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database.user_db_manager import get_user_db
from database.db_models.meta_model import User
from api.routes.auth import get_current_user
from api.schemas.annotation import (
    TagGroupCreate, TagGroupUpdate, TagCreate, TagUpdate, TagsReorder,
    JobCreate, JobStatusUpdate, BundleAnnotationsUpdate, AiPreprocessCreate
)
from database.db_services import annotation_service

router = APIRouter(prefix="/annotation", tags=["annotation"])


# ============ 标签组 / 标签 ============

@router.get("/tag-groups", summary="标签组列表（含组下标签）")
async def list_tag_groups_endpoint(
    include_disabled: bool = Query(False, description="是否包含已停用组"),
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        groups = annotation_service.list_tag_groups(db, include_disabled=include_disabled)
        return {"code": 200, "message": "success", "data": groups}
    finally:
        db.close()


@router.post("/tag-groups", summary="新建标签组")
async def create_tag_group_endpoint(
    payload: TagGroupCreate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        group = annotation_service.create_tag_group(db, payload)
        return {"code": 200, "message": "success", "data": group}
    finally:
        db.close()


@router.put("/tag-groups/{group_id}", summary="更新标签组")
async def update_tag_group_endpoint(
    group_id: str,
    payload: TagGroupUpdate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        group = annotation_service.update_tag_group(db, group_id, payload)
        if not group:
            raise HTTPException(status_code=404, detail="标签组不存在")
        return {"code": 200, "message": "success", "data": group}
    finally:
        db.close()


@router.delete("/tag-groups/{group_id}", summary="删除标签组（级联删除组下标签与标注）")
async def delete_tag_group_endpoint(
    group_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        ok = annotation_service.delete_tag_group(db, group_id)
        if not ok:
            raise HTTPException(status_code=404, detail="标签组不存在")
        return {"code": 200, "message": "success", "data": {"deleted": True}}
    finally:
        db.close()


@router.put("/tag-groups/{group_id}/tags/order", summary="重排组内标签（持久化 sort_order）")
async def reorder_tags_endpoint(
    group_id: str,
    payload: TagsReorder,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        try:
            tags = annotation_service.reorder_tags(db, group_id, payload.tag_ids)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if tags is None:
            raise HTTPException(status_code=404, detail="标签组不存在")
        return {"code": 200, "message": "success", "data": tags}
    finally:
        db.close()


@router.post("/tags", summary="新建标签")
async def create_tag_endpoint(
    payload: TagCreate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        tag = annotation_service.create_tag(db, payload)
        return {"code": 200, "message": "success", "data": tag}
    finally:
        db.close()


@router.put("/tags/{tag_id}", summary="更新标签")
async def update_tag_endpoint(
    tag_id: str,
    payload: TagUpdate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        tag = annotation_service.update_tag(db, tag_id, payload)
        if not tag:
            raise HTTPException(status_code=404, detail="标签不存在")
        return {"code": 200, "message": "success", "data": tag}
    finally:
        db.close()


@router.delete("/tags/{tag_id}", summary="删除标签（被引用时自动转为停用）")
async def delete_tag_endpoint(
    tag_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        result = annotation_service.delete_tag(db, tag_id)
        if not result.get("ok"):
            raise HTTPException(status_code=404, detail="标签不存在")
        return {"code": 200, "message": "success", "data": result}
    finally:
        db.close()


# ============ 标注工作 ============

@router.post("/jobs", summary="新建标注工作并构建数据包队列")
async def create_job_endpoint(
    payload: JobCreate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        job = annotation_service.create_job(db, payload)
        return {"code": 200, "message": "success", "data": job}
    finally:
        db.close()


@router.get("/jobs", summary="标注工作列表")
async def list_jobs_endpoint(
    status: Optional[str] = Query(None, description="active/completed/archived"),
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        jobs = annotation_service.list_jobs(db, status=status)
        return {"code": 200, "message": "success", "data": jobs}
    finally:
        db.close()


@router.post("/jobs/{job_id}/rebuild", summary="按最新配置重建数据包队列（清空已有标注）")
async def rebuild_job_queue_endpoint(
    job_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        job = annotation_service.get_job(db, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="标注工作不存在")
        total = annotation_service.build_job_queue(db, job, rebuild=True)
        return {"code": 200, "message": "success", "data": {"queue_size": total}}
    finally:
        db.close()


@router.put("/jobs/{job_id}/status", summary="更新工作状态（暂存/提交/归档）")
async def update_job_status_endpoint(
    job_id: str,
    payload: JobStatusUpdate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        job = annotation_service.update_job_status(db, job_id, payload.status)
        if not job:
            raise HTTPException(status_code=404, detail="标注工作不存在或状态非法")
        return {"code": 200, "message": "success", "data": job}
    finally:
        db.close()


@router.delete("/jobs/{job_id}", summary="删除标注工作")
async def delete_job_endpoint(
    job_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        ok = annotation_service.delete_job(db, job_id)
        if not ok:
            raise HTTPException(status_code=404, detail="标注工作不存在")
        return {"code": 200, "message": "success", "data": {"deleted": True}}
    finally:
        db.close()


# ============ 数据包与标注 ============

@router.get("/jobs/{job_id}/bundles", summary="数据包队列（分页）")
async def list_bundles_endpoint(
    job_id: str,
    status: Optional[str] = Query(None, description="pending/done"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        result = annotation_service.list_bundles(
            db, job_id, status=status, page=page, page_size=page_size
        )
        return {"code": 200, "message": "success", "data": result}
    finally:
        db.close()


@router.get("/bundles/{bundle_id}", summary="数据包详情（主题+共生数据+标注）")
async def get_bundle_endpoint(
    bundle_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        detail = annotation_service.get_bundle_detail(db, bundle_id)
        if not detail:
            raise HTTPException(status_code=404, detail="数据包不存在")
        return {"code": 200, "message": "success", "data": detail}
    finally:
        db.close()


@router.put("/bundles/{bundle_id}/annotations", summary="保存数据包标注（按标签组整组替换）")
async def save_annotations_endpoint(
    bundle_id: str,
    payload: BundleAnnotationsUpdate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        detail = annotation_service.save_annotations(db, bundle_id, [i.model_dump() for i in payload.items])
        if not detail:
            raise HTTPException(status_code=404, detail="数据包不存在")
        return {"code": 200, "message": "success", "data": detail}
    finally:
        db.close()


# ============ AI 预处理（P2 骨架：任务记录先行，执行器待沙箱方案落地） ============

@router.post("/ai/preprocess", summary="创建 AI 预处理任务（当前仅记录，不执行）")
async def create_ai_task_endpoint(
    payload: AiPreprocessCreate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        task = annotation_service.create_ai_task(db, payload)
        return {"code": 200, "message": "success", "data": task}
    finally:
        db.close()


@router.get("/ai/tasks/{task_id}", summary="查询 AI 预处理任务状态")
async def get_ai_task_endpoint(
    task_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        task = annotation_service.get_ai_task(db, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="任务不存在")
        return {"code": 200, "message": "success", "data": task}
    finally:
        db.close()
