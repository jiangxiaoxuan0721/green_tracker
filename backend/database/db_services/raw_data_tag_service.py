"""
原始数据标签服务 - 数据标签的统一读写入口

数据管理 / 数据分析 / 导出统一读取 raw_data_tags；一条数据可挂多个标签。
写入来源有三类，都经过这里：
- 标签组体系（标注工作台、批量打标、算法打标、上传）：按 tag_id 写入
- 自由文本（边缘推理上报、设备上传）：按 (tag_category, tag_value) 写入
- 存量标注回填：sync_tags_from_annotations

约定：本模块的函数只 add / delete，不 commit，由调用方决定事务边界。
"""

from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from datetime import datetime

from sqlalchemy import func, distinct, or_, and_, select
from sqlalchemy.orm import Session

from database.db_models.user_models import (
    Annotation,
    AnnotationTag,
    AnnotationTagGroup,
    RawData,
    RawDataTag,
)

TAG_MATCH_ANY = "any"
TAG_MATCH_ALL = "all"


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------

def _color_of(tag: Optional[AnnotationTag], group: Optional[AnnotationTagGroup]) -> Optional[str]:
    """标签颜色优先取标签自身，其次取所属标签组"""
    return (tag.color if tag and tag.color else None) or (group.color if group else None)


def serialize_tag(
    row: RawDataTag,
    tag: Optional[AnnotationTag] = None,
    group: Optional[AnnotationTagGroup] = None,
) -> Dict[str, Any]:
    """把一条标签记录转为前端展示结构"""
    if tag is None and row.tag_id:
        tag = row.tag
    if group is None and row.group_id:
        group = row.group
    return {
        "id": str(row.id),
        "raw_data_id": str(row.raw_data_id),
        "tag_id": row.tag_id,
        "group_id": row.group_id,
        "tag_category": row.tag_category,
        "tag_value": row.tag_value,
        "color": _color_of(tag, group),
        "source": row.source or "manual",
        "confidence": row.confidence,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _load_tag_lookup(db: Session, tag_ids: Iterable[str]) -> Dict[str, Tuple[AnnotationTag, Optional[AnnotationTagGroup]]]:
    """批量加载标签及其标签组，返回 tag_id -> (tag, group)"""
    ids = [t for t in {str(t) for t in tag_ids if t} ]
    if not ids:
        return {}
    tags = db.query(AnnotationTag).filter(AnnotationTag.id.in_(ids)).all()
    group_ids = {t.group_id for t in tags if t.group_id}
    groups = {}
    if group_ids:
        groups = {g.id: g for g in db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id.in_(group_ids)).all()}
    return {t.id: (t, groups.get(t.group_id)) for t in tags}


def attach_tags(db: Session, raw_ids: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
    """
    批量取多条数据的标签（一次 IN 查询）

    Returns:
        {raw_data_id: [tag, ...]}，没有标签的数据不在结果中
    """
    ids = [str(r) for r in raw_ids if r]
    if not ids:
        return {}
    rows = (
        db.query(RawDataTag)
        .filter(RawDataTag.raw_data_id.in_(ids))
        .order_by(RawDataTag.created_at.asc())
        .all()
    )
    lookup = _load_tag_lookup(db, [r.tag_id for r in rows])
    result: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        tag, group = lookup.get(row.tag_id, (None, None)) if row.tag_id else (None, None)
        result.setdefault(str(row.raw_data_id), []).append(serialize_tag(row, tag, group))
    return result


def get_tags_for_raw_data(db: Session, raw_data_id: str) -> List[Dict[str, Any]]:
    """取单条数据的全部标签"""
    return attach_tags(db, [raw_data_id]).get(str(raw_data_id), [])


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------

def set_tags(
    db: Session,
    raw_data_id: str,
    tag_ids: Sequence[str],
    source: str = "manual",
    confidence: Optional[float] = None,
) -> Tuple[List[str], List[str]]:
    """
    给一条数据追加标签组体系中的标签；已挂过的标签不重复写入

    Returns:
        (已写入的 tag_id 列表, 被忽略的 tag_id 列表——不存在于当前用户库或已挂上)
    """
    requested = [str(t) for t in tag_ids if t]
    if not requested:
        return [], []
    lookup = _load_tag_lookup(db, requested)
    existing = {
        r.tag_id for r in db.query(RawDataTag.tag_id).filter(
            RawDataTag.raw_data_id == str(raw_data_id),
            RawDataTag.tag_id.in_(requested),
        ).all()
    }
    applied: List[str] = []
    skipped: List[str] = []
    for tag_id in dict.fromkeys(requested):  # 去重并保持顺序
        if tag_id in existing or tag_id not in lookup:
            skipped.append(tag_id)
            continue
        tag, group = lookup[tag_id]
        db.add(RawDataTag(
            raw_data_id=str(raw_data_id),
            tag_category=group.name if group else "",
            tag_value=tag.label,
            tag_id=tag.id,
            group_id=tag.group_id,
            source=source,
            confidence=confidence,
        ))
        applied.append(tag_id)
    return applied, skipped


def set_free_tags(
    db: Session,
    raw_data_id: str,
    tags: Sequence[Dict[str, Any]],
    source: str = "manual",
) -> Tuple[int, List[str]]:
    """
    给一条数据追加自由文本标签 [{tag_category, tag_value, confidence?}]

    同一条数据上 (类别, 值, 来源) 相同的标签只保留一条。

    Returns:
        (写入条数, 被忽略的 "类别:值" 列表)
    """
    applied = 0
    skipped: List[str] = []
    seen: Set[Tuple[str, str]] = set()
    for item in tags or []:
        category = str((item or {}).get("tag_category") or "").strip()
        value = str((item or {}).get("tag_value") or "").strip()
        if not category or not value:
            continue
        key = (category, value)
        if key in seen:
            continue
        seen.add(key)
        exists = db.query(RawDataTag.id).filter(
            RawDataTag.raw_data_id == str(raw_data_id),
            RawDataTag.tag_category == category,
            RawDataTag.tag_value == value,
            RawDataTag.source == source,
            RawDataTag.tag_id.is_(None),
        ).first()
        if exists:
            skipped.append(f"{category}:{value}")
            continue
        confidence = (item or {}).get("confidence")
        db.add(RawDataTag(
            raw_data_id=str(raw_data_id),
            tag_category=category,
            tag_value=value,
            source=source,
            confidence=float(confidence) if confidence is not None else None,
        ))
        applied += 1
    return applied, skipped


def sync_tags_from_annotations(db: Session, bundle, commit: bool = False) -> None:
    """
    数据包标注保存后，把主题数据上「来自标签组体系」的标签替换为当前标注

    自由文本标签不受影响。仍被选中的同一标签保留原记录（人工确认过的 AI 标签
    仍是 reviewed）；其余按最新标注的来源与置信度写入。
    """
    raw_id = getattr(bundle, "subject_raw_data_id", None)
    if not raw_id:
        return
    current = db.query(Annotation).filter(Annotation.bundle_id == bundle.id).all()
    current_by_tag = {a.tag_id: a for a in current}
    rows = db.query(RawDataTag).filter(
        RawDataTag.raw_data_id == str(raw_id),
        RawDataTag.tag_id.isnot(None),
    ).all()
    keep: Set[str] = set()
    for row in rows:
        ann = current_by_tag.get(row.tag_id)
        if ann is None:
            db.delete(row)
            continue
        keep.add(row.tag_id)
        # 标注记录被人工重打时，来源以最新标注为准；同一标签被再次选中则保留 reviewed
        if row.source != "reviewed" or ann.source != "manual":
            row.source = ann.source or "manual"
            row.confidence = ann.confidence
    lookup = _load_tag_lookup(db, [a.tag_id for a in current])
    for ann in current:
        if ann.tag_id in keep:
            continue
        tag, group = lookup.get(ann.tag_id, (None, None))
        db.add(RawDataTag(
            raw_data_id=str(raw_id),
            tag_category=group.name if group else "",
            tag_value=tag.label if tag else "",
            tag_id=ann.tag_id,
            group_id=ann.group_id,
            source=ann.source or "manual",
            confidence=ann.confidence,
        ))
    if commit:
        db.commit()


def rename_tag_refs(db: Session, tag_id: str, new_label: str, commit: bool = False) -> int:
    """标签改名后，同步更新冗余的 tag_value"""
    count = db.query(RawDataTag).filter(RawDataTag.tag_id == str(tag_id)).update(
        {RawDataTag.tag_value: new_label}, synchronize_session=False
    )
    if commit:
        db.commit()
    return count


def rename_group_refs(db: Session, group_id: str, new_name: str, commit: bool = False) -> int:
    """标签组改名后，同步更新冗余的 tag_category"""
    count = db.query(RawDataTag).filter(RawDataTag.group_id == str(group_id)).update(
        {RawDataTag.tag_category: new_name}, synchronize_session=False
    )
    if commit:
        db.commit()
    return count


# ---------------------------------------------------------------------------
# 筛选
# ---------------------------------------------------------------------------

def _free_tag_conditions(free_tags: Sequence[str]):
    """把 ["类别:值", ...] 解析为等值条件列表"""
    conditions = []
    for item in free_tags or []:
        text = str(item)
        if ":" not in text:
            continue
        category, value = text.split(":", 1)
        conditions.append((RawDataTag.tag_category == category) & (RawDataTag.tag_value == value))
    return conditions


def tag_filter_clause(tag_ids: Optional[Sequence[str]] = None,
                      tag_match: str = TAG_MATCH_ANY,
                      free_tags: Optional[Sequence[str]] = None):
    """
    生成「按标签筛选原始数据」的条件，用于 query.filter(...)

    tag_ids：标签组体系中的标签；free_tags：["类别:值", ...] 自由文本标签。
    tag_match='any' 时两者合并后满足任一；'all' 时合并后的每个标签都必须命中。
    没有任何有效标签时返回 None（调用方不加条件）。
    """
    ids = list(dict.fromkeys(str(t) for t in (tag_ids or []) if t))
    free_conditions = _free_tag_conditions(free_tags or [])
    if not ids and not free_conditions:
        return None

    match = str(tag_match).lower()
    if match == TAG_MATCH_ALL:
        required: List[Any] = []
        if ids:
            tag_cond = RawDataTag.tag_id.in_(ids)
            if len(ids) > 1:
                required.append(
                    RawData.id.in_(
                        select(RawDataTag.raw_data_id)
                        .where(tag_cond)
                        .group_by(RawDataTag.raw_data_id)
                        .having(func.count(distinct(RawDataTag.tag_id)) == len(ids))
                    )
                )
            else:
                required.append(RawData.id.in_(select(RawDataTag.raw_data_id).where(tag_cond)))
        # 自由文本标签也参与「全部满足」，每个条件单独要求命中
        for condition in free_conditions:
            required.append(RawData.id.in_(select(RawDataTag.raw_data_id).where(condition)))
        return and_(*required) if len(required) > 1 else required[0]

    conditions: List[Any] = []
    if ids:
        conditions.append(RawDataTag.tag_id.in_(ids))
    conditions.extend(free_conditions)
    return RawData.id.in_(select(RawDataTag.raw_data_id).where(or_(*conditions)))


def parse_tag_params(tag_ids: Optional[str], free_tags: Optional[str], tag_match: Optional[str]) -> Dict[str, Any]:
    """
    解析路由层的标签筛选参数（逗号分隔字符串），返回可直接传给 service 的关键字参数
    """
    def split(value: Optional[str]) -> List[str]:
        return [s.strip() for s in str(value).split(",") if s.strip()] if value else []

    match = str(tag_match).lower() if tag_match else TAG_MATCH_ANY
    if match not in (TAG_MATCH_ANY, TAG_MATCH_ALL):
        match = TAG_MATCH_ANY
    return {
        "tag_ids": split(tag_ids),
        "tag_match": match,
        "free_tags": split(free_tags),
    }


# ---------------------------------------------------------------------------
# 筛选选项与统计
# ---------------------------------------------------------------------------

def get_tag_options(db: Session) -> List[Dict[str, Any]]:
    """
    筛选下拉的选项：启用的标签组及其标签与使用次数，另加一组「其他标签」收纳自由文本标签
    """
    usage = dict(
        db.query(RawDataTag.tag_id, func.count(RawDataTag.id))
        .filter(RawDataTag.tag_id.isnot(None))
        .group_by(RawDataTag.tag_id)
        .all()
    )
    groups = (
        db.query(AnnotationTagGroup)
        .filter(AnnotationTagGroup.enabled == True)  # noqa: E712
        .order_by(AnnotationTagGroup.created_at.asc())
        .all()
    )
    tag_rows = (
        db.query(AnnotationTag)
        .filter(AnnotationTag.group_id.in_([g.id for g in groups]))
        .order_by(AnnotationTag.sort_order.asc(), AnnotationTag.created_at.asc())
        .all() if groups else []
    )
    tags_by_group: Dict[str, List[AnnotationTag]] = {}
    for tag in tag_rows:
        tags_by_group.setdefault(tag.group_id, []).append(tag)

    options = []
    for group in groups:
        options.append({
            "id": group.id,
            "name": group.name,
            "color": group.color,
            "tags": [
                {
                    "id": tag.id,
                    "label": tag.label,
                    "color": tag.color or group.color,
                    "enabled": bool(tag.enabled),
                    "count": usage.get(tag.id, 0),
                }
                for tag in tags_by_group.get(group.id, [])
            ],
        })

    free_rows = (
        db.query(RawDataTag.tag_category, RawDataTag.tag_value, func.count(RawDataTag.id))
        .filter(RawDataTag.tag_id.is_(None))
        .group_by(RawDataTag.tag_category, RawDataTag.tag_value)
        .order_by(RawDataTag.tag_category.asc(), RawDataTag.tag_value.asc())
        .all()
    )
    if free_rows:
        options.append({
            "id": "__free__",
            "name": "其他标签",
            "color": None,
            "free": True,
            "tags": [
                {"id": f"{category}:{value}", "label": f"{category}：{value}", "color": None, "count": count}
                for category, value, count in free_rows
            ],
        })
    return options


def _base_raw_data_filter(
    db: Session,
    session_ids: Optional[List[str]] = None,
    data_type: Optional[str] = None,
    data_subtype: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    tag_ids: Optional[List[str]] = None,
    tag_match: str = TAG_MATCH_ANY,
    free_tags: Optional[List[str]] = None,
):
    """数据分析各接口共用的原始数据筛选条件"""
    query = db.query(RawData.id)
    if session_ids:
        query = query.filter(RawData.session_id.in_(session_ids))
    if data_type:
        query = query.filter(RawData.data_type == data_type)
    if data_subtype:
        query = query.filter(RawData.data_subtype == data_subtype)
    if start_time:
        query = query.filter(RawData.capture_time >= start_time)
    if end_time:
        query = query.filter(RawData.capture_time <= end_time)
    tag_clause = tag_filter_clause(tag_ids, tag_match, free_tags)
    if tag_clause is not None:
        query = query.filter(tag_clause)
    return query


def get_tag_stats(
    db: Session,
    session_ids: Optional[List[str]] = None,
    data_type: Optional[str] = None,
    data_subtype: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    tag_ids: Optional[List[str]] = None,
    tag_match: str = TAG_MATCH_ANY,
    free_tags: Optional[List[str]] = None,
    group_id: Optional[str] = None,
    trend_days: int = 90,
) -> Dict[str, Any]:
    """
    标签统计分析

    统计范围：满足基础筛选（任务 / 类型 / 时间 / 标签筛选）的全部数据上的标签。
    group_id 不为空时，分布、趋势与交叉表只统计该标签组。
    """
    base = _base_raw_data_filter(
        db, session_ids, data_type, data_subtype, start_time, end_time,
        tag_ids, tag_match, free_tags,
    ).subquery()
    scoped = db.query(RawData).join(base, RawData.id == base.c.id)

    total_records = scoped.count()
    tagged_count = (
        db.query(func.count(distinct(RawDataTag.raw_data_id)))
        .join(base, RawDataTag.raw_data_id == base.c.id)
        .scalar()
    ) or 0

    def tag_rows(grouped_by_tag: bool):
        """标签记录查询（限定在统计范围内的数据上）"""
        q = db.query(RawData, RawDataTag).join(
            RawDataTag, RawDataTag.raw_data_id == RawData.id
        ).join(base, RawData.id == base.c.id)
        if group_id:
            q = q.filter(RawDataTag.group_id == str(group_id))
        return q

    # 按标签计数
    tag_counts = (
        tag_rows(True)
        .with_entities(
            RawDataTag.tag_id, RawDataTag.group_id, RawDataTag.tag_category,
            RawDataTag.tag_value, RawDataTag.source, func.count(RawDataTag.id),
        )
        .group_by(
            RawDataTag.tag_id, RawDataTag.group_id, RawDataTag.tag_category,
            RawDataTag.tag_value, RawDataTag.source,
        )
        .all()
    )
    lookup = _load_tag_lookup(db, [r.tag_id for r in tag_counts if r.tag_id])
    merged: Dict[Any, Dict[str, Any]] = {}
    for tag_id, grp_id, category, value, source, count in tag_counts:
        key = tag_id or f"{category}:{value}"
        item = merged.setdefault(key, {
            "tag_id": tag_id,
            "group_id": grp_id,
            "tag_category": category,
            "tag_value": value,
            "color": None,
            "count": 0,
            "sources": {"manual": 0, "ai": 0, "reviewed": 0},
        })
        tag, group = lookup.get(tag_id, (None, None)) if tag_id else (None, None)
        item["color"] = _color_of(tag, group) or item["color"]
        item["count"] += count
        item["sources"][source if source in item["sources"] else "manual"] += count
    by_tag = sorted(merged.values(), key=lambda x: (-x["count"], x["tag_category"], x["tag_value"]))

    # 按标签组计数（按数据去重：一条数据在同一组内有多个标签只算一次）
    group_counts = (
        tag_rows(True)
        .with_entities(RawDataTag.group_id, RawDataTag.tag_category, func.count(distinct(RawData.id)))
        .group_by(RawDataTag.group_id, RawDataTag.tag_category)
        .all()
    )
    by_group = [
        {"group_id": gid, "tag_category": category, "count": count}
        for gid, category, count in sorted(group_counts, key=lambda r: -r[2])
    ]

    # 按来源
    source_counts = (
        tag_rows(True)
        .with_entities(RawDataTag.source, func.count(RawDataTag.id))
        .group_by(RawDataTag.source)
        .all()
    )
    by_source = {source or "manual": count for source, count in source_counts}

    # 标签 × 数据子类型
    subtype_counts = (
        tag_rows(True)
        .with_entities(
            RawDataTag.tag_id, RawDataTag.tag_category, RawDataTag.tag_value,
            RawData.data_subtype, func.count(RawDataTag.id),
        )
        .group_by(
            RawDataTag.tag_id, RawDataTag.tag_category, RawDataTag.tag_value, RawData.data_subtype
        )
        .all()
    )
    cross_subtype: Dict[Any, Dict[str, Any]] = {}
    for tag_id, category, value, subtype, count in subtype_counts:
        key = tag_id or f"{category}:{value}"
        entry = cross_subtype.setdefault(key, {
            "tag_id": tag_id, "tag_category": category, "tag_value": value, "subtypes": {},
        })
        entry["subtypes"][subtype or "unknown"] = count

    # 标签 × 日期（趋势）：只取用量最多的前若干个标签，避免序列过多
    top_keys = [t["tag_id"] or f"{t['tag_category']}:{t['tag_value']}" for t in by_tag[:12]]
    day = func.date(RawData.capture_time)
    trend_counts = (
        tag_rows(True)
        .with_entities(
            RawDataTag.tag_id, RawDataTag.tag_category, RawDataTag.tag_value, day, func.count(RawDataTag.id)
        )
        .group_by(RawDataTag.tag_id, RawDataTag.tag_category, RawDataTag.tag_value, day)
        .all()
    )
    trend: Dict[str, Dict[str, int]] = {}
    for tag_id, category, value, day_value, count in trend_counts:
        key = tag_id or f"{category}:{value}"
        if key not in top_keys:
            continue
        trend.setdefault(str(day_value), {})[key] = count

    return {
        "total_records": total_records,
        "tagged_records": tagged_count,
        "untagged_records": max(total_records - tagged_count, 0),
        "by_tag": by_tag,
        "by_group": by_group,
        "by_source": by_source,
        "cross_subtype": list(cross_subtype.values()),
        "trend": [
            {"date": date, "counts": counts} for date, counts in sorted(trend.items())
        ][-trend_days:],
    }
