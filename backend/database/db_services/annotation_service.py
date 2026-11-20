"""
数据标注服务模块
提供标签组/标签 CRUD、标注工作队列构建、数据包查询与标注保存。

核心概念：
- AnnotationBundle 是标注的最小单位：主题数据(subject) + 共生数据(co_data)。
- 单维度数据 = co_data 为空的数据包，与多模态共用同一套流程。
- 标注保存按「标签组」整组替换，保存后数据包标记为 done，工作进度随之更新。
"""

from sqlalchemy import func, and_
from sqlalchemy.orm import Session
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta

from database.db_models.user_models import (
    RawData, AnnotationTagGroup, AnnotationTag, AnnotationJob,
    AnnotationBundle, Annotation, AiPreprocessTask
)

# 可作为多模态锚点的文件类数据
FILE_LIKE_TYPES = ('file', 'image', 'video')


def _parse_time(value) -> Optional[datetime]:
    """把 ISO 字符串解析为 naive datetime，与库内 capture_time 一致"""
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


# ============ 序列化 ============

def serialize_tag_group(group: AnnotationTagGroup) -> Dict[str, Any]:
    return {
        "id": group.id,
        "name": group.name,
        "color": group.color,
        "scope_subtypes": group.scope_subtypes or [],
        "selection_mode": group.selection_mode,
        "enabled": group.enabled,
        "created_at": group.created_at.isoformat() if group.created_at else None,
    }


def serialize_tag(tag: AnnotationTag) -> Dict[str, Any]:
    return {
        "id": tag.id,
        "group_id": tag.group_id,
        "label": tag.label,
        "color": tag.color,
        "hotkey": tag.hotkey,
        "sort_order": tag.sort_order,
        "enabled": tag.enabled,
    }


def serialize_job(job: AnnotationJob) -> Dict[str, Any]:
    return {
        "id": job.id,
        "name": job.name,
        "filter_config": job.filter_config,
        "group_ids": job.group_ids or [],
        "bundle_window_sec": job.bundle_window_sec,
        "mode": job.mode,
        "status": job.status,
        "progress_total": job.progress_total,
        "progress_done": job.progress_done,
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }


def serialize_raw_brief(r: RawData) -> Dict[str, Any]:
    """数据包成员的简要信息，预览所需的最小字段集"""
    return {
        "id": r.id,
        "session_id": r.session_id,
        "data_type": r.data_type,
        "data_subtype": r.data_subtype,
        "data_value": r.data_value,
        "data_unit": r.data_unit,
        "data_format": r.data_format,
        "capture_time": r.capture_time.isoformat() if r.capture_time else None,
        "bucket_name": r.bucket_name,
        "object_key": r.object_key,
        "quality_score": r.quality_score,
    }


def serialize_bundle(bundle: AnnotationBundle) -> Dict[str, Any]:
    return {
        "id": bundle.id,
        "job_id": bundle.job_id,
        "subject_raw_data_id": bundle.subject_raw_data_id,
        "session_id": bundle.session_id,
        "capture_time": bundle.capture_time.isoformat() if bundle.capture_time else None,
        "co_data_ids": bundle.co_data_ids or [],
        "status": bundle.status,
    }


def serialize_annotation(a: Annotation) -> Dict[str, Any]:
    return {
        "id": a.id,
        "bundle_id": a.bundle_id,
        "group_id": a.group_id,
        "tag_id": a.tag_id,
        "source": a.source,
        "confidence": a.confidence,
    }


# ============ 标签组 / 标签 ============

def list_tag_groups(db: Session, include_disabled: bool = False) -> List[Dict[str, Any]]:
    query = db.query(AnnotationTagGroup).order_by(AnnotationTagGroup.created_at)
    if not include_disabled:
        query = query.filter(AnnotationTagGroup.enabled == True)  # noqa: E712
    groups = query.all()
    # 相同 sort_order 时以创建时间兜底，保证展示顺序稳定可复现
    tags = db.query(AnnotationTag).order_by(
        AnnotationTag.sort_order, AnnotationTag.created_at
    ).all()
    tags_by_group: Dict[str, List[Dict[str, Any]]] = {}
    for t in tags:
        tags_by_group.setdefault(t.group_id, []).append(serialize_tag(t))
    result = []
    for g in groups:
        item = serialize_tag_group(g)
        item["tags"] = tags_by_group.get(g.id, [])
        result.append(item)
    return result


def create_tag_group(db: Session, payload) -> Dict[str, Any]:
    group = AnnotationTagGroup(
        name=payload.name.strip(),
        color=payload.color,
        scope_subtypes=payload.scope_subtypes or [],
        selection_mode=payload.selection_mode if payload.selection_mode in ('single', 'multi') else 'single',
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    item = serialize_tag_group(group)
    item["tags"] = []
    return item


def update_tag_group(db: Session, group_id: str, payload) -> Optional[Dict[str, Any]]:
    group = db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == group_id).first()
    if not group:
        return None
    for field in ('name', 'color', 'scope_subtypes', 'selection_mode', 'enabled'):
        value = getattr(payload, field, None)
        if value is not None:
            setattr(group, field, value)
    db.commit()
    db.refresh(group)
    return serialize_tag_group(group)


def delete_tag_group(db: Session, group_id: str) -> bool:
    group = db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == group_id).first()
    if not group:
        return False
    db.delete(group)  # 级联删除组下标签与标注记录
    db.commit()
    return True


def create_tag(db: Session, payload) -> Dict[str, Any]:
    # 未显式指定顺序时自动追加到组尾（步长 10 便于后续插入），
    # 避免全部标签 sort_order=0 导致展示顺序不稳定
    requested = payload.sort_order or 0
    if requested <= 0:
        current_max = db.query(func.max(AnnotationTag.sort_order)).filter(
            AnnotationTag.group_id == payload.group_id
        ).scalar() or 0
        requested = current_max + 10
    tag = AnnotationTag(
        group_id=payload.group_id,
        label=payload.label.strip(),
        color=payload.color,
        hotkey=payload.hotkey,
        sort_order=requested,
    )
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return serialize_tag(tag)


def reorder_tags(db: Session, group_id: str, tag_ids: List[str]) -> Optional[List[Dict[str, Any]]]:
    """按给定顺序物理更新组内标签的 sort_order。

    tag_ids 必须恰好是该组下全部标签（含停用标签），防止漏项导致排序错乱。
    步长 10 留出后续插入空间。
    """
    if not db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == group_id).first():
        return None
    tags = db.query(AnnotationTag).filter(AnnotationTag.group_id == group_id).all()
    existing_ids = {t.id for t in tags}
    if len(tag_ids) != len(existing_ids) or set(tag_ids) != existing_ids or len(set(tag_ids)) != len(tag_ids):
        raise ValueError("tag_ids 必须包含该标签组下全部标签且不重复")
    by_id = {t.id: t for t in tags}
    for idx, tag_id in enumerate(tag_ids):
        by_id[tag_id].sort_order = (idx + 1) * 10
    db.commit()
    return [serialize_tag(by_id[tid]) for tid in tag_ids]


def update_tag(db: Session, tag_id: str, payload) -> Optional[Dict[str, Any]]:
    tag = db.query(AnnotationTag).filter(AnnotationTag.id == tag_id).first()
    if not tag:
        return None
    for field in ('label', 'color', 'hotkey', 'sort_order', 'enabled'):
        value = getattr(payload, field, None)
        if value is not None:
            setattr(tag, field, value)
    db.commit()
    db.refresh(tag)
    return serialize_tag(tag)


def delete_tag(db: Session, tag_id: str) -> Dict[str, Any]:
    """被标注引用的标签只停用，未引用的直接删除"""
    tag = db.query(AnnotationTag).filter(AnnotationTag.id == tag_id).first()
    if not tag:
        return {"ok": False, "reason": "not_found"}
    referenced = db.query(Annotation).filter(Annotation.tag_id == tag_id).count()
    if referenced > 0:
        tag.enabled = False
        db.commit()
        return {"ok": True, "deactivated": True, "reason": f"已被 {referenced} 条标注引用，已停用"}
    db.delete(tag)
    db.commit()
    return {"ok": True, "deactivated": False}


# ============ 标注工作与队列 ============

def _collect_candidates(db: Session, fc: Dict[str, Any]) -> List[RawData]:
    query = db.query(RawData)
    session_ids = fc.get('session_ids') or []
    if session_ids:
        query = query.filter(RawData.session_id.in_(session_ids))
    start_time = _parse_time(fc.get('start_time'))
    end_time = _parse_time(fc.get('end_time'))
    if start_time:
        query = query.filter(RawData.capture_time >= start_time)
    if end_time:
        query = query.filter(RawData.capture_time <= end_time)
    return query.order_by(RawData.capture_time.asc()).all()


def build_job_queue(db: Session, job: AnnotationJob, rebuild: bool = False) -> int:
    """
    按工作配置构建数据包队列，返回包数量。
    mode=bundle：以锚点（文件类或 subject_subtypes 指定）聚簇窗口内共生数据；
                无锚点可用时自动退化为逐条成包（单维度）。
    mode=single：每条数据自成数据包。
    rebuild=True 时先清空已有队列与标注（重建队列是破坏性操作）。
    """
    if rebuild:
        db.query(Annotation).filter(
            Annotation.bundle_id.in_(db.query(AnnotationBundle.id).filter(AnnotationBundle.job_id == job.id))
        ).delete(synchronize_session=False)
        db.query(AnnotationBundle).filter(AnnotationBundle.job_id == job.id).delete(synchronize_session=False)

    fc = job.filter_config or {}
    candidates = _collect_candidates(db, fc)
    subject_subtypes = fc.get('subject_subtypes') or []
    co_subtypes = fc.get('co_subtypes') or []
    window = timedelta(seconds=max(1, job.bundle_window_sec or 300))

    if job.mode == 'single':
        subjects = [c for c in candidates if not subject_subtypes or c.data_subtype in subject_subtypes]
        bundles_spec = [(s, []) for s in subjects]
    else:
        subjects = [
            c for c in candidates
            if (c.data_subtype in subject_subtypes if subject_subtypes else c.data_type in FILE_LIKE_TYPES)
        ]
        if not subjects:
            # 无文件类锚点：退化为单维度逐条成包，保证队列非空
            bundles_spec = [(c, []) for c in candidates]
        else:
            bundles_spec = []
            for s in subjects:
                co = []
                if s.capture_time and s.session_id:
                    for c in candidates:
                        if c.id == s.id or c.session_id != s.session_id or not c.capture_time:
                            continue
                        if co_subtypes and c.data_subtype not in co_subtypes:
                            continue
                        if abs((c.capture_time - s.capture_time).total_seconds()) <= window:
                            co.append(c)
                bundles_spec.append((s, [c.id for c in co]))

    for subject, co_ids in bundles_spec:
        db.add(AnnotationBundle(
            job_id=job.id,
            subject_raw_data_id=subject.id,
            session_id=subject.session_id,
            capture_time=subject.capture_time,
            co_data_ids=co_ids,
            status='pending',
        ))

    job.progress_total = len(bundles_spec)
    job.progress_done = 0
    db.commit()
    return len(bundles_spec)


def create_job(db: Session, payload) -> Dict[str, Any]:
    job = AnnotationJob(
        name=payload.name.strip(),
        filter_config=payload.filter_config,
        group_ids=payload.group_ids,
        bundle_window_sec=payload.bundle_window_sec,
        mode=payload.mode if payload.mode in ('bundle', 'single') else 'bundle',
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    total = build_job_queue(db, job)
    item = serialize_job(job)
    item["queue_size"] = total
    return item


def list_jobs(db: Session, status: Optional[str] = None) -> List[Dict[str, Any]]:
    query = db.query(AnnotationJob).order_by(AnnotationJob.created_at.desc())
    if status:
        query = query.filter(AnnotationJob.status == status)
    return [serialize_job(j) for j in query.all()]


def get_job(db: Session, job_id: str) -> Optional[AnnotationJob]:
    return db.query(AnnotationJob).filter(AnnotationJob.id == job_id).first()


def update_job_status(db: Session, job_id: str, status: str) -> Optional[Dict[str, Any]]:
    job = get_job(db, job_id)
    if not job or status not in ('active', 'completed', 'archived'):
        return None
    job.status = status
    db.commit()
    db.refresh(job)
    return serialize_job(job)


def delete_job(db: Session, job_id: str) -> bool:
    job = get_job(db, job_id)
    if not job:
        return False
    db.delete(job)  # 级联删除队列/标注/AI任务
    db.commit()
    return True


def _refresh_job_progress(db: Session, job_id: str) -> None:
    total = db.query(AnnotationBundle).filter(AnnotationBundle.job_id == job_id).count()
    done = db.query(AnnotationBundle).filter(
        AnnotationBundle.job_id == job_id, AnnotationBundle.status == 'done'
    ).count()
    job = get_job(db, job_id)
    if job:
        job.progress_total = total
        job.progress_done = done


def list_bundles(
    db: Session,
    job_id: str,
    status: Optional[str] = None,
    page: int = 1,
    page_size: int = 50
) -> Dict[str, Any]:
    query = db.query(AnnotationBundle).filter(AnnotationBundle.job_id == job_id)
    if status:
        query = query.filter(AnnotationBundle.status == status)
    total_count = query.count()
    bundles = (
        query.order_by(AnnotationBundle.capture_time.asc().nullslast())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = []
    for b in bundles:
        item = serialize_bundle(b)
        if b.subject_raw_data_id:
            subject = db.query(RawData).filter(RawData.id == b.subject_raw_data_id).first()
            if subject:
                item["subject"] = serialize_raw_brief(subject)
        item["annotation_count"] = db.query(Annotation).filter(
            Annotation.bundle_id == b.id
        ).count()
        items.append(item)
    return {"items": items, "pagination": {"page": page, "page_size": page_size, "total_count": total_count}}


def get_bundle_detail(db: Session, bundle_id: str) -> Optional[Dict[str, Any]]:
    bundle = db.query(AnnotationBundle).filter(AnnotationBundle.id == bundle_id).first()
    if not bundle:
        return None
    detail = serialize_bundle(bundle)
    if bundle.subject_raw_data_id:
        subject = db.query(RawData).filter(RawData.id == bundle.subject_raw_data_id).first()
        detail["subject"] = serialize_raw_brief(subject) if subject else None
    co_ids = bundle.co_data_ids or []
    co_items = []
    for rid in co_ids:
        r = db.query(RawData).filter(RawData.id == rid).first()
        if r:
            co_items.append(serialize_raw_brief(r))
    detail["co_data"] = co_items
    detail["annotations"] = [
        serialize_annotation(a) for a in
        db.query(Annotation).filter(Annotation.bundle_id == bundle_id).all()
    ]
    return detail


def save_annotations(db: Session, bundle_id: str, items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """按标签组整组替换标注；任意组有标签则数据包标记 done"""
    bundle = db.query(AnnotationBundle).filter(AnnotationBundle.id == bundle_id).first()
    if not bundle:
        return None

    for item in items:
        group_id = item.get('group_id')
        tag_ids = item.get('tag_ids') or []
        if not group_id:
            continue
        db.query(Annotation).filter(
            Annotation.bundle_id == bundle_id,
            Annotation.group_id == group_id,
        ).delete(synchronize_session=False)
        for tag_id in tag_ids:
            db.add(Annotation(bundle_id=bundle_id, group_id=group_id, tag_id=tag_id, source='manual'))

    has_any = db.query(Annotation).filter(Annotation.bundle_id == bundle_id).count() > 0
    bundle.status = 'done' if has_any else 'pending'
    db.commit()
    _refresh_job_progress(db, bundle.job_id)
    db.commit()
    return get_bundle_detail(db, bundle_id)


def create_ai_task(db: Session, payload) -> Dict[str, Any]:
    """P2 骨架：仅落任务记录，执行器待沙箱方案落地后接入"""
    task = AiPreprocessTask(job_id=payload.job_id, script=payload.script, dry_run=payload.dry_run)
    db.add(task)
    db.commit()
    db.refresh(task)
    return {
        "id": task.id,
        "job_id": task.job_id,
        "dry_run": task.dry_run,
        "status": task.status,
    }


def get_ai_task(db: Session, task_id: str) -> Optional[Dict[str, Any]]:
    task = db.query(AiPreprocessTask).filter(AiPreprocessTask.id == task_id).first()
    if not task:
        return None
    return {
        "id": task.id,
        "job_id": task.job_id,
        "dry_run": task.dry_run,
        "status": task.status,
        "stats": task.stats,
        "error": task.error,
    }
