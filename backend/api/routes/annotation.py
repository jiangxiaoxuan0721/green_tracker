"""
数据标注模块 API 路由
标签组/标签 CRUD、标注工作队列、数据包查询与标注保存。

所有数据位于当前用户库，天然按用户隔离。
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from database.user_db_manager import get_user_db
from database.main_db import get_meta_db
from database.db_models.meta_model import User, Algorithm, AlgorithmEdgePackage
from api.routes.auth import get_current_user, AuthPrincipal, require_data_read, require_authenticated
from api.schemas.annotation import (
    TagGroupCreate, TagGroupUpdate, TagCreate, TagUpdate, TagsReorder,
    JobCreate, JobPreviewRequest, JobGroupsUpdate, JobStatusUpdate,
    BundleAnnotationsUpdate, BatchAnnotationsUpdate, AiSuggestionResolve,
    AiPreprocessCreate, AutoTagCreate, TagGroupFromClassesCreate
)
from database.db_services import annotation_service, auto_tag_service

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


@router.post("/tag-groups/from-classes", summary="按算法类别批量创建标签组与标签")
async def create_tag_group_from_classes_endpoint(
    payload: TagGroupFromClassesCreate,
    principal: AuthPrincipal = Depends(require_authenticated)
):
    db = principal.open_user_db()
    try:
        if payload.job_id and not annotation_service.get_job(db, payload.job_id):
            raise HTTPException(status_code=404, detail="标注工作不存在")
        try:
            result = annotation_service.create_tag_group_from_classes(db, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"code": 200, "message": "success", "data": result}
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

@router.post("/jobs/preview", summary="预览标注工作的数据范围与预计数据包数量")
async def preview_job_endpoint(
    payload: JobPreviewRequest,
    principal: AuthPrincipal = Depends(require_data_read)
):
    db = principal.open_user_db()
    try:
        try:
            result = annotation_service.preview_job(db, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"code": 200, "message": "success", "data": result}
    finally:
        db.close()


@router.post("/jobs", summary="新建标注工作并构建数据包队列")
async def create_job_endpoint(
    payload: JobCreate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        try:
            job = annotation_service.create_job(db, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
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


@router.put("/jobs/{job_id}/groups", summary="更新标注工作启用的标签组")
async def update_job_groups_endpoint(
    job_id: str,
    payload: JobGroupsUpdate,
    principal: AuthPrincipal = Depends(require_authenticated)
):
    db = principal.open_user_db()
    try:
        try:
            job = annotation_service.update_job_groups(db, job_id, payload.group_ids)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not job:
            raise HTTPException(status_code=404, detail="标注工作不存在")
        return {"code": 200, "message": "success", "data": job}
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
        try:
            job = annotation_service.update_job_status(db, job_id, payload.status)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not job:
            raise HTTPException(status_code=404, detail="标注工作不存在")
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
    needs_review: Optional[bool] = Query(None, description="true=只看算法打标后待人工复核的数据包，false=排除它们"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        result = annotation_service.list_bundles(
            db, job_id, status=status, page=page, page_size=page_size, needs_review=needs_review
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
        try:
            detail = annotation_service.save_annotations(db, bundle_id, [i.model_dump() for i in payload.items])
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not detail:
            raise HTTPException(status_code=404, detail="数据包不存在")
        return {"code": 200, "message": "success", "data": detail}
    finally:
        db.close()


@router.post("/jobs/{job_id}/bundles/batch", summary="队列批量打标（多个数据包应用同一组标签）")
async def batch_save_annotations_endpoint(
    job_id: str,
    payload: BatchAnnotationsUpdate,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        try:
            result = annotation_service.save_annotations_batch(
                db, job_id, payload.bundle_ids, [i.model_dump() for i in payload.items],
                only_pending=payload.only_pending,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"code": 200, "message": "success", "data": result}
    finally:
        db.close()


@router.post("/bundles/{bundle_id}/ai-suggestion", summary="采纳或忽略算法打标的待复核建议")
async def resolve_ai_suggestion_endpoint(
    bundle_id: str,
    payload: AiSuggestionResolve,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        try:
            detail = annotation_service.resolve_ai_suggestion(db, bundle_id, payload.action, payload.tag_ids)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not detail:
            raise HTTPException(status_code=404, detail="数据包不存在")
        return {"code": 200, "message": "success", "data": detail}
    finally:
        db.close()


# ============ 云端算法打标 ============

def _load_algorithm(meta_db: Session, algorithm_id: str) -> Algorithm:
    algorithm = meta_db.query(Algorithm).filter(Algorithm.id == algorithm_id).first()
    if not algorithm:
        raise HTTPException(status_code=404, detail="算法不存在")
    return algorithm


def _parse_json_text(raw: Optional[str], fallback):
    if not raw:
        return fallback
    import json
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


@router.get("/auto-tag/options", summary="发起算法打标前的选项：算法类别与自动配对结果")
async def auto_tag_options_endpoint(
    algorithm_id: str = Query(..., description="算法ID"),
    tag_group_id: Optional[str] = Query(None, description="目标标签组ID；不传时只返回算法类别"),
    current_user: User = Depends(get_current_user),
    meta_db: Session = Depends(get_meta_db)
):
    """
    返回算法的类别列表（取自边缘包的 classes / class_names_zh），
    以及按名称与目标标签组标签的自动配对结果，供前端确认或调整后再发起任务。
    """
    db = get_user_db(str(current_user.userid))
    try:
        algorithm = _load_algorithm(meta_db, algorithm_id)
        packages = meta_db.query(AlgorithmEdgePackage).filter(
            AlgorithmEdgePackage.algorithm_id == algorithm_id
        ).all()
        # 与算法边缘包清单保持一致：优先使用已部署变体，没有时合并全部变体
        deployed_packages = [p for p in packages if p.is_deployed]
        source_packages = deployed_packages or packages
        classes: list = []
        class_names_zh: dict = {}
        for package in source_packages:
            for name in _parse_json_text(package.classes, []) or []:
                if name not in classes:
                    classes.append(name)
            class_names_zh.update(_parse_json_text(package.class_names_zh, {}) or {})

        if tag_group_id:
            groups = annotation_service.list_tag_groups(db, include_disabled=True)
            target = next((g for g in groups if g["id"] == tag_group_id), None)
            if not target:
                raise HTTPException(status_code=404, detail="标签组不存在")
            tags = [t for t in target["tags"] if t.get("enabled", True)]
            match = auto_tag_service.build_mapping(classes, class_names_zh, tags)
        else:
            tags = []
            match = {
                "mapping": {},
                "unmatched_classes": list(classes),
                "unmatched_tags": [],
            }
        return {
            "code": 200,
            "message": "success",
            "data": {
                "algorithm": {
                    "id": algorithm.id,
                    "name": algorithm.name,
                    "status": algorithm.status,
                    "deployed": algorithm.status == "running" and bool(algorithm.container_port),
                },
                "classes": classes,
                "class_names_zh": class_names_zh,
                "tags": tags,
                **match,
            },
        }
    finally:
        db.close()


@router.post("/auto-tag", summary="发起云端算法打标任务")
async def create_auto_tag_endpoint(
    payload: AutoTagCreate,
    current_user: User = Depends(get_current_user),
    meta_db: Session = Depends(get_meta_db)
):
    db = get_user_db(str(current_user.userid))
    try:
        algorithm = _load_algorithm(meta_db, payload.algorithm_id)
        if algorithm.status != "running" or not algorithm.container_port:
            raise HTTPException(
                status_code=400,
                detail=f"算法当前状态为 {algorithm.status}，请等待部署完成后再发起算法打标"
            )
        try:
            task = auto_tag_service.create_task(db, payload.model_dump(), str(current_user.userid), algorithm)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"code": 200, "message": "success", "data": task}
    finally:
        db.close()


@router.get("/auto-tag", summary="算法打标任务列表")
async def list_auto_tag_endpoint(
    response: Response,
    job_id: Optional[str] = Query(None, description="只看某个标注工作的任务"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        response.headers["X-Total-Count"] = str(auto_tag_service.count_tasks(db, job_id=job_id))
        return {
            "code": 200,
            "message": "success",
            "data": auto_tag_service.list_tasks(db, job_id=job_id, limit=limit, offset=offset),
        }
    finally:
        db.close()


@router.get("/auto-tag/{task_id}", summary="算法打标任务进度")
async def get_auto_tag_endpoint(
    task_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        task = auto_tag_service.get_task(db, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="任务不存在")
        return {"code": 200, "message": "success", "data": task}
    finally:
        db.close()


@router.post("/auto-tag/{task_id}/cancel", summary="取消算法打标任务")
async def cancel_auto_tag_endpoint(
    task_id: str,
    current_user: User = Depends(get_current_user)
):
    db = get_user_db(str(current_user.userid))
    try:
        task = auto_tag_service.cancel_task(db, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="任务不存在")
        return {"code": 200, "message": "success", "data": task}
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
