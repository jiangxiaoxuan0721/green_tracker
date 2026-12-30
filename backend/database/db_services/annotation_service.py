"""
数据标注服务模块
提供标签组/标签 CRUD、标注工作队列构建、数据包查询与标注保存。

核心概念：
- AnnotationBundle 是标注的最小单位：主题数据(subject) + 共生数据(co_data)。
- 单维度数据 = co_data 为空的数据包，与多模态共用同一套流程。
- 标注保存按「标签组」整组替换，保存后数据包标记为 done，工作进度随之更新。
"""

from sqlalchemy import func, and_, or_
from sqlalchemy.orm import Session
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass

from database.db_models.user_models import (
    RawData, AnnotationTagGroup, AnnotationTag, AnnotationJob,
    AnnotationBundle, Annotation, AiPreprocessTask
)
from database.db_services import raw_data_tag_service, raw_data_query

# 可作为多模态锚点的文件类数据
FILE_LIKE_TYPES = ('file', 'image', 'video')


@dataclass
class JobPlan:
    """纯内存队列规划结果；预览与创建共用，保证预计包数与实际写入一致。"""
    bundles_spec: List[Tuple[RawData, List[str]]]
    matched_count: int
    anchor_count: int
    standalone_count: int
    co_data_link_count: int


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


def _ai_summary(bundle: AnnotationBundle) -> Optional[Dict[str, Any]]:
    """数据包上的算法打标结果摘要（存于 extra_meta.ai）"""
    ai = (bundle.extra_meta or {}).get("ai")
    if not ai:
        return None
    return {
        "task_id": ai.get("task_id"),
        "algorithm_id": ai.get("algorithm_id"),
        "algorithm_name": ai.get("algorithm_name"),
        "group_id": ai.get("group_id"),
        "label": ai.get("label"),
        "confidence": ai.get("confidence"),
        "accepted": bool(ai.get("accepted")),
        "needs_review": bool(ai.get("needs_review")),
        "suggestions": ai.get("suggestions") or [],
    }


def serialize_bundle(bundle: AnnotationBundle) -> Dict[str, Any]:
    item = {
        "id": bundle.id,
        "job_id": bundle.job_id,
        "subject_raw_data_id": bundle.subject_raw_data_id,
        "session_id": bundle.session_id,
        "capture_time": bundle.capture_time.isoformat() if bundle.capture_time else None,
        "co_data_ids": bundle.co_data_ids or [],
        "status": bundle.status,
    }
    ai = _ai_summary(bundle)
    if ai:
        item["ai"] = ai
        item["needs_review"] = ai["needs_review"]
    return item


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


def create_tag_group_from_classes(db: Session, payload) -> Dict[str, Any]:
    """按算法类别批量创建一个标签组（一个组、每类一个标签），可选同时关联到工作。

    整个操作在一个事务内完成，避免前端逐条创建时留下半成品。
    """
    classes = raw_data_query.normalize_string_list(payload.classes)
    if not classes:
        raise ValueError("classes 至少需要一个算法类别")
    labels = []
    for cls in classes:
        label = str((payload.class_names_zh or {}).get(cls) or cls).strip()
        if not label:
            raise ValueError(f"算法类别 {cls} 对应的标签名为空")
        labels.append(label)
    if len(set(labels)) != len(labels):
        raise ValueError("算法类别对应的标签名存在重复，请检查中文类名映射")

    job = get_job(db, payload.job_id) if payload.job_id else None
    if payload.job_id and not job:
        raise ValueError("标注工作不存在")

    group = AnnotationTagGroup(
        name=payload.name.strip(),
        color=payload.color,
        scope_subtypes=payload.scope_subtypes or [],
        selection_mode=payload.selection_mode,
    )
    tags: List[AnnotationTag] = []
    try:
        db.add(group)
        db.flush()
        for index, label in enumerate(labels):
            tag = AnnotationTag(
                group_id=group.id,
                label=label,
                sort_order=(index + 1) * 10,
            )
            db.add(tag)
            tags.append(tag)
        db.flush()
        if job is not None:
            job.group_ids = list(dict.fromkeys([*(job.group_ids or []), group.id]))
        db.commit()
    except Exception:
        db.rollback()
        raise

    group_item = serialize_tag_group(group)
    group_item["tags"] = [serialize_tag(tag) for tag in tags]
    result = {
        "group": group_item,
        "mapping": {cls: tag.id for cls, tag in zip(classes, tags)},
    }
    if job is not None:
        result["job"] = serialize_job(job)
    return result


def update_tag_group(db: Session, group_id: str, payload) -> Optional[Dict[str, Any]]:
    group = db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == group_id).first()
    if not group:
        return None
    old_name = group.name
    for field in ('name', 'color', 'scope_subtypes', 'selection_mode', 'enabled'):
        value = getattr(payload, field, None)
        if value is not None:
            setattr(group, field, value)
    # 组名是数据标签上的冗余类别名，改名后同步
    if group.name != old_name:
        raw_data_tag_service.rename_group_refs(db, group.id, group.name)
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
    old_label = tag.label
    for field in ('label', 'color', 'hotkey', 'sort_order', 'enabled'):
        value = getattr(payload, field, None)
        if value is not None:
            setattr(tag, field, value)
    # 标签名是数据标签上的冗余值，改名后同步
    if tag.label != old_label:
        raw_data_tag_service.rename_tag_refs(db, tag.id, tag.label)
    db.commit()
    db.refresh(tag)
    return serialize_tag(tag)


def delete_tag(db: Session, tag_id: str) -> Dict[str, Any]:
    """被标注引用的标签只停用，未引用的直接删除"""
    tag = db.query(AnnotationTag).filter(AnnotationTag.id == tag_id).first()
    if not tag:
        return {"ok": False, "reason": "not_found"}
    referenced = db.query(Annotation).filter(Annotation.tag_id == tag_id).count()
    referenced += db.query(raw_data_tag_service.RawDataTag).filter(
        raw_data_tag_service.RawDataTag.tag_id == tag_id
    ).count()
    if referenced > 0:
        tag.enabled = False
        db.commit()
        return {"ok": True, "deactivated": True, "reason": f"已被 {referenced} 条标注引用，已停用"}
    db.delete(tag)
    db.commit()
    return {"ok": True, "deactivated": False}


# ============ 标注工作与队列 ============

def _collect_candidates(db: Session, fc: Dict[str, Any], mode: str = 'bundle') -> List[RawData]:
    """按统一筛选条件取候选数据；single 模式下 subject_subtypes 作为候选过滤。"""
    query = raw_data_query.build_raw_data_query(
        db,
        session_ids=fc.get('session_ids'),
        data_types=fc.get('data_types'),
        start_time=fc.get('start_time'),
        end_time=fc.get('end_time'),
        raw_data_ids=fc.get('raw_data_ids'),
        exclude_raw_data_ids=fc.get('exclude_raw_data_ids'),
        tag_ids=fc.get('tag_ids'),
        tag_match=fc.get('tag_match', 'any'),
        free_tags=fc.get('free_tags'),
        only_untagged=fc.get('only_untagged', False),
    )
    if mode == 'single' and fc.get('subject_subtypes'):
        query = query.filter(RawData.data_subtype.in_(fc['subject_subtypes']))
    return query.order_by(RawData.capture_time.asc(), RawData.id.asc()).all()


def _plan_job_bundles(
    candidates: List[RawData],
    fc: Dict[str, Any],
    mode: str,
    bundle_window_sec: int = 300,
) -> JobPlan:
    """纯内存规划数据包；预览与创建共用。"""
    subject_subtypes = fc.get('subject_subtypes') or []
    co_subtypes = fc.get('co_subtypes') or []
    window = timedelta(seconds=max(1, bundle_window_sec or 300))

    if mode == 'single':
        specs = [(c, []) for c in candidates]
        return JobPlan(specs, len(candidates), 0, len(specs), 0)

    anchors = [
        c for c in candidates
        if (c.data_subtype in subject_subtypes if subject_subtypes else c.data_type in FILE_LIKE_TYPES)
    ]
    if not anchors:
        # 没有文件类锚点：退化为单维度逐条成包
        specs = [(c, []) for c in candidates]
        return JobPlan(specs, len(candidates), 0, len(specs), 0)

    specs: List[Tuple[RawData, List[str]]] = []
    covered_co_ids = set()
    co_link_count = 0
    for subject in anchors:
        co_ids: List[str] = []
        if subject.capture_time and subject.session_id:
            for candidate in candidates:
                if (
                    candidate.id == subject.id
                    or candidate.session_id != subject.session_id
                    or not candidate.capture_time
                ):
                    continue
                if co_subtypes and candidate.data_subtype not in co_subtypes:
                    continue
                if abs((candidate.capture_time - subject.capture_time).total_seconds()) <= window.total_seconds():
                    co_ids.append(candidate.id)
                    covered_co_ids.add(candidate.id)
        specs.append((subject, co_ids))
        co_link_count += len(co_ids)

    # 显式选中但既不是锚点、也没被任何锚点纳为共生的数据，必须独立成包
    anchor_ids = {subject.id for subject in anchors}
    standalone = [
        c for c in candidates
        if c.id not in anchor_ids and c.id not in covered_co_ids
    ]
    specs.extend((c, []) for c in standalone)
    return JobPlan(specs, len(candidates), len(anchors), len(standalone), co_link_count)


def _filter_config_for_storage(fc: Dict[str, Any]) -> Dict[str, Any]:
    """JSON 列不能直接存 datetime，持久化时转回 ISO 字符串。"""
    stored = dict(fc)
    for key in ('start_time', 'end_time'):
        value = stored.get(key)
        stored[key] = value.isoformat() if isinstance(value, datetime) else value
    return stored


def _insert_job_bundles(db: Session, job: AnnotationJob, plan: JobPlan) -> None:
    for subject, co_ids in plan.bundles_spec:
        db.add(AnnotationBundle(
            job_id=job.id,
            subject_raw_data_id=subject.id,
            session_id=subject.session_id,
            capture_time=subject.capture_time,
            co_data_ids=co_ids,
            status='pending',
        ))
    job.progress_total = len(plan.bundles_spec)
    job.progress_done = 0


def preview_job(db: Session, payload) -> Dict[str, Any]:
    """预览筛选范围与预计包数，不写库。"""
    fc = raw_data_query.normalize_job_filter(payload.filter_config)
    candidates = _collect_candidates(db, fc, payload.mode)
    plan = _plan_job_bundles(candidates, fc, payload.mode, payload.bundle_window_sec)
    candidate_ids = {c.id for c in candidates}
    unmatched = [rid for rid in fc['raw_data_ids'] if rid not in candidate_ids]
    return {
        "matched_count": plan.matched_count,
        "bundle_count": len(plan.bundles_spec),
        "anchor_count": plan.anchor_count,
        "standalone_count": plan.standalone_count,
        "co_data_link_count": plan.co_data_link_count,
        "mode": payload.mode,
        "bundle_window_sec": payload.bundle_window_sec,
        "unmatched_raw_data_ids": unmatched,
    }


def build_job_queue(db: Session, job: AnnotationJob, rebuild: bool = False, commit: bool = True) -> int:
    """按工作配置构建数据包队列，返回包数量。"""
    fc = raw_data_query.normalize_job_filter(job.filter_config)
    candidates = _collect_candidates(db, fc, job.mode)
    plan = _plan_job_bundles(candidates, fc, job.mode, job.bundle_window_sec)

    if rebuild:
        db.query(Annotation).filter(
            Annotation.bundle_id.in_(db.query(AnnotationBundle.id).filter(AnnotationBundle.job_id == job.id))
        ).delete(synchronize_session=False)
        db.query(AnnotationBundle).filter(AnnotationBundle.job_id == job.id).delete(synchronize_session=False)

    _insert_job_bundles(db, job, plan)
    if commit:
        db.commit()
    return len(plan.bundles_spec)


def create_job(db: Session, payload) -> Dict[str, Any]:
    """校验筛选与标签组后，在同一个事务内创建工作与数据包队列。"""
    fc = raw_data_query.normalize_job_filter(payload.filter_config)
    group_ids = raw_data_query.normalize_string_list(payload.group_ids)
    if group_ids:
        existing = {
            row.id for row in db.query(AnnotationTagGroup).filter(
                AnnotationTagGroup.id.in_(group_ids)
            ).all()
        }
        missing = [gid for gid in group_ids if gid not in existing]
        if missing:
            raise ValueError(f"标签组不存在: {', '.join(missing)}")

    candidates = _collect_candidates(db, fc, payload.mode)
    if not candidates:
        raise ValueError("没有可处理的数据，请调整筛选条件")
    candidate_ids = {c.id for c in candidates}
    unmatched = [rid for rid in fc['raw_data_ids'] if rid not in candidate_ids]
    if unmatched:
        raise ValueError(f"选中的数据不存在或已被其他筛选条件排除: {', '.join(unmatched[:10])}")

    plan = _plan_job_bundles(candidates, fc, payload.mode, payload.bundle_window_sec)
    job = AnnotationJob(
        name=payload.name.strip(),
        filter_config=_filter_config_for_storage(fc),
        group_ids=group_ids,
        bundle_window_sec=payload.bundle_window_sec,
        mode=payload.mode,
    )
    try:
        db.add(job)
        db.flush()
        _insert_job_bundles(db, job, plan)
        db.commit()
        db.refresh(job)
    except Exception:
        db.rollback()
        raise

    item = serialize_job(job)
    item["queue_size"] = len(plan.bundles_spec)
    return item


def list_jobs(db: Session, status: Optional[str] = None) -> List[Dict[str, Any]]:
    query = db.query(AnnotationJob).order_by(AnnotationJob.created_at.desc())
    if status:
        query = query.filter(AnnotationJob.status == status)
    return [serialize_job(j) for j in query.all()]


def get_job(db: Session, job_id: str) -> Optional[AnnotationJob]:
    return db.query(AnnotationJob).filter(AnnotationJob.id == job_id).first()


def update_job_groups(db: Session, job_id: str, group_ids: List[str]) -> Optional[Dict[str, Any]]:
    """完整替换工作启用的标签组；不重建队列，也不删除历史标注。"""
    job = get_job(db, job_id)
    if not job:
        return None
    normalized = raw_data_query.normalize_string_list(group_ids)
    if normalized:
        existing = {
            row.id for row in db.query(AnnotationTagGroup).filter(
                AnnotationTagGroup.id.in_(normalized)
            ).all()
        }
        missing = [gid for gid in normalized if gid not in existing]
        if missing:
            raise ValueError(f"标签组不存在: {', '.join(missing)}")
    job.group_ids = normalized
    db.commit()
    db.refresh(job)
    return serialize_job(job)


def update_job_status(db: Session, job_id: str, status: str) -> Optional[Dict[str, Any]]:
    job = get_job(db, job_id)
    if not job:
        return None
    if status not in ('active', 'completed', 'archived'):
        raise ValueError("工作状态仅支持 active、completed、archived")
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
    page_size: int = 50,
    needs_review: Optional[bool] = None
) -> Dict[str, Any]:
    """
    数据包队列（分页）

    needs_review=True 只看算法打标后置信度不足、等待人工评价的数据包；
    False 则排除它们；None 不限。
    """
    query = db.query(AnnotationBundle).filter(AnnotationBundle.job_id == job_id)
    if status:
        query = query.filter(AnnotationBundle.status == status)
    if needs_review is not None:
        flagged = AnnotationBundle.extra_meta['ai']['needs_review'].astext == 'true'
        if needs_review:
            query = query.filter(flagged)
        else:
            # NULL 不等于 true，必须显式包含没有 AI 信息的数据包
            query = query.filter(or_(flagged.is_(None), flagged != 'true'))
    total_count = query.count()
    bundles = (
        query.order_by(AnnotationBundle.capture_time.asc().nulls_last(), AnnotationBundle.id.asc())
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
    total_pages = (total_count + page_size - 1) // page_size
    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1,
        },
    }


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


def _validate_annotation_items(db: Session, job: AnnotationJob, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """统一校验标注请求：组属于工作、标签属于组且启用、单选组最多一个标签。"""
    if not job:
        raise ValueError("标注工作不存在")
    allowed_group_ids = set(job.group_ids or [])
    group_ids: List[str] = []
    for item in items:
        group_id = item.get('group_id')
        if not group_id:
            continue
        if group_id in group_ids:
            raise ValueError(f"请求中重复提交标签组 {group_id}")
        group_ids.append(group_id)

    groups = {}
    if group_ids:
        groups = {
            g.id: g for g in db.query(AnnotationTagGroup).filter(
                AnnotationTagGroup.id.in_(group_ids)
            ).all()
        }
    tag_ids = list(dict.fromkeys(
        str(t) for item in items for t in (item.get('tag_ids') or []) if t
    ))
    tags = {}
    if tag_ids:
        tags = {
            t.id: t for t in db.query(AnnotationTag).filter(
                AnnotationTag.id.in_(tag_ids)
            ).all()
        }

    normalized: List[Dict[str, Any]] = []
    for item in items:
        group_id = item.get('group_id')
        if not group_id:
            continue
        group = groups.get(group_id)
        if not group:
            raise ValueError(f"标签组不存在: {group_id}")
        if group_id not in allowed_group_ids:
            raise ValueError(f"标签组「{group.name}」未加入当前标注工作")
        selected = list(dict.fromkeys(str(t) for t in (item.get('tag_ids') or []) if t))
        for tag_id in selected:
            tag = tags.get(tag_id)
            if not tag:
                raise ValueError(f"标签不存在: {tag_id}")
            if tag.group_id != group_id:
                raise ValueError(f"标签「{tag.label}」不属于标签组「{group.name}」")
            if not tag.enabled:
                raise ValueError(f"标签「{tag.label}」已停用")
        if group.selection_mode == 'single' and len(selected) > 1:
            raise ValueError(f"标签组「{group.name}」为单选，只能选择一个标签")
        normalized.append({'group_id': group_id, 'tag_ids': selected})
    return normalized


def _replace_group_annotations(db: Session, bundle_id: str, items: List[Dict[str, Any]]) -> None:
    """
    按标签组整组替换一个数据包的标注（不提交）

    单选组（selection_mode='single'）收到多个标签时抛 ValueError。
    """
    group_modes: Dict[str, Any] = {}
    for item in items:
        group_id = item.get('group_id')
        tag_ids = [t for t in (item.get('tag_ids') or []) if t]
        if not group_id:
            continue
        if group_id not in group_modes:
            group = db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == group_id).first()
            group_modes[group_id] = group
        group = group_modes[group_id]
        if group is not None and group.selection_mode == 'single' and len(set(tag_ids)) > 1:
            raise ValueError(f"标签组「{group.name}」为单选，只能选择一个标签")
        db.query(Annotation).filter(
            Annotation.bundle_id == bundle_id,
            Annotation.group_id == group_id,
        ).delete(synchronize_session=False)
        for tag_id in dict.fromkeys(tag_ids):
            db.add(Annotation(bundle_id=bundle_id, group_id=group_id, tag_id=tag_id, source='manual'))


def _apply_annotations(
    db: Session,
    bundle: AnnotationBundle,
    items: List[Dict[str, Any]],
    job: Optional[AnnotationJob] = None,
) -> None:
    """替换标注 → 刷新完成状态 → 写透到主题数据的数据标签（均不提交）"""
    if job is not None:
        items = _validate_annotation_items(db, job, items)
    _replace_group_annotations(db, bundle.id, items)
    has_any = db.query(Annotation).filter(Annotation.bundle_id == bundle.id).count() > 0
    bundle.status = 'done' if has_any else 'pending'
    # 人工保存即视为已处理完算法留下的待复核标记
    extra = dict(bundle.extra_meta or {})
    if extra.get("ai", {}).get("needs_review"):
        extra["ai"] = {**extra["ai"], "needs_review": False, "resolved_by": "manual"}
        bundle.extra_meta = extra
    raw_data_tag_service.sync_tags_from_annotations(db, bundle)


def save_annotations(db: Session, bundle_id: str, items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """按标签组整组替换标注；任意组有标签则数据包标记 done。"""
    bundle = db.query(AnnotationBundle).filter(AnnotationBundle.id == bundle_id).first()
    if not bundle:
        return None
    job = get_job(db, bundle.job_id)
    try:
        _apply_annotations(db, bundle, items, job=job)
        _refresh_job_progress(db, bundle.job_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_bundle_detail(db, bundle_id)


def save_annotations_batch(
    db: Session,
    job_id: str,
    bundle_ids: List[str],
    items: List[Dict[str, Any]],
    only_pending: bool = True,
) -> Dict[str, Any]:
    """队列批量打标：只允许修改当前工作的数据包，单事务全部成功才提交。"""
    job = get_job(db, job_id)
    if not job:
        raise ValueError("标注工作不存在")
    normalized_items = _validate_annotation_items(db, job, items)
    ids = list(dict.fromkeys(b for b in bundle_ids if b))
    if not ids:
        return {"updated": 0, "skipped": 0}

    found = db.query(AnnotationBundle).filter(
        AnnotationBundle.id.in_(ids),
        AnnotationBundle.job_id == job_id,
    ).all()
    found_ids = {b.id for b in found}
    missing = [bid for bid in ids if bid not in found_ids]
    if missing:
        raise ValueError(f"数据包不存在或不属于当前工作: {', '.join(missing[:10])}")

    targets = [b for b in found if not only_pending or b.status == 'pending']
    try:
        for bundle in targets:
            _apply_annotations(db, bundle, normalized_items, job=job)
        _refresh_job_progress(db, job_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"updated": len(targets), "skipped": len(found) - len(targets)}


def resolve_ai_suggestion(
    db: Session,
    bundle_id: str,
    action: str,
    tag_ids: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """处理算法打标留下的待复核建议；采纳时保留人工标注并避免破坏单选约束。"""
    bundle = db.query(AnnotationBundle).filter(AnnotationBundle.id == bundle_id).first()
    if not bundle:
        return None
    if action not in ('accept', 'reject'):
        raise ValueError("action 仅支持 accept 或 reject")
    job = get_job(db, bundle.job_id)
    extra = dict(bundle.extra_meta or {})
    ai = dict(extra.get("ai") or {})
    if not ai:
        raise ValueError("该数据包没有待复核的算法建议")

    try:
        if action == 'accept':
            group_id = ai.get("group_id")
            accepted = [t for t in (tag_ids or []) if t] or [
                s.get("tag_id") for s in (ai.get("suggestions") or []) if s.get("tag_id")
            ]
            if not group_id or not accepted:
                raise ValueError("算法建议中没有可采纳的标签")
            normalized = _validate_annotation_items(
                db, job, [{'group_id': group_id, 'tag_ids': accepted}]
            )
            accepted = normalized[0]['tag_ids']
            group = db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == group_id).first()
            manual = db.query(Annotation).filter(
                Annotation.bundle_id == bundle.id,
                Annotation.group_id == group_id,
                Annotation.source == 'manual',
            ).all()
            if group.selection_mode == 'single' and any(a.tag_id not in accepted for a in manual):
                raise ValueError("存在人工标注冲突，请先清除或人工保存")

            # 替换算法/旧复核标签，人工标注保留；同标签已有人工记录时不重复插入
            db.query(Annotation).filter(
                Annotation.bundle_id == bundle.id,
                Annotation.group_id == group_id,
                Annotation.source.in_(['ai', 'reviewed']),
            ).delete(synchronize_session=False)
            manual_ids = {a.tag_id for a in manual}
            suggestions = {s.get("tag_id"): s for s in (ai.get("suggestions") or [])}
            for tag_id in accepted:
                if tag_id in manual_ids:
                    continue
                db.add(Annotation(
                    bundle_id=bundle.id, group_id=group_id, tag_id=tag_id,
                    source='reviewed',
                    confidence=(suggestions.get(tag_id) or {}).get("confidence"),
                ))
            ai["accepted"] = True
            ai["needs_review"] = False
            ai["resolved_by"] = "accept"
            extra["ai"] = ai
            bundle.extra_meta = extra
            has_any = db.query(Annotation).filter(Annotation.bundle_id == bundle.id).count() > 0
            bundle.status = 'done' if has_any else 'pending'
            raw_data_tag_service.sync_tags_from_annotations(db, bundle)
        else:
            ai["needs_review"] = False
            ai["rejected"] = True
            ai["resolved_by"] = "reject"
            extra["ai"] = ai
            bundle.extra_meta = extra

        _refresh_job_progress(db, bundle.job_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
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
