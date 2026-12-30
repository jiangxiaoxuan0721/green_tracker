"""原始数据统一查询入口。

数据管理列表/统计与标注建工作共用同一套筛选条件，避免不同入口对
任务、类型、时间、标签、显式 ID 的解释不一致。
"""
from datetime import datetime
from typing import Any, Dict, Iterable, Optional, Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from database.db_models.user_models import RawData, RawDataTag
from database.db_services import raw_data_tag_service


def normalize_string_list(values: Optional[Iterable[Any]]) -> list:
    """strip、去空、去重并保持顺序。"""
    result = []
    seen = set()
    for value in values or []:
        text = str(value).strip() if value is not None else ""
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def parse_iso_time(value: Any, field_name: str) -> Optional[datetime]:
    """ISO 字符串转 naive datetime；与 raw_data.capture_time 的存储语义一致。"""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} 不是有效的 ISO 时间格式") from exc


def normalize_job_filter(filter_config: Any) -> Dict[str, Any]:
    """把 JobFilterConfig / dict 归一化为 service 内部使用的字典。"""
    if hasattr(filter_config, "model_dump"):
        source = filter_config.model_dump()
    else:
        source = dict(filter_config or {})

    start_time = parse_iso_time(source.get("start_time"), "start_time")
    end_time = parse_iso_time(source.get("end_time"), "end_time")
    if start_time and end_time and start_time > end_time:
        raise ValueError("start_time 不能晚于 end_time")

    tag_ids = normalize_string_list(source.get("tag_ids"))
    free_tags = normalize_string_list(source.get("free_tags"))
    only_untagged = bool(source.get("only_untagged", False))
    if only_untagged and (tag_ids or free_tags):
        raise ValueError("only_untagged 不能与 tag_ids/free_tags 同时使用")

    tag_match = str(source.get("tag_match") or "any").lower()
    if tag_match not in ("any", "all"):
        raise ValueError("tag_match 仅支持 any 或 all")

    return {
        "session_ids": normalize_string_list(source.get("session_ids")),
        "start_time": start_time,
        "end_time": end_time,
        "subject_subtypes": normalize_string_list(source.get("subject_subtypes")),
        "co_subtypes": normalize_string_list(source.get("co_subtypes")),
        "raw_data_ids": normalize_string_list(source.get("raw_data_ids")),
        "exclude_raw_data_ids": normalize_string_list(source.get("exclude_raw_data_ids")),
        "data_types": normalize_string_list(source.get("data_types")),
        "tag_ids": tag_ids,
        "free_tags": free_tags,
        "tag_match": tag_match,
        "only_untagged": only_untagged,
    }


def build_raw_data_query(
    db: Session,
    *,
    session_ids: Optional[Sequence[str]] = None,
    data_types: Optional[Sequence[str]] = None,
    data_subtype: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    raw_data_ids: Optional[Sequence[str]] = None,
    exclude_raw_data_ids: Optional[Sequence[str]] = None,
    tag_ids: Optional[Sequence[str]] = None,
    tag_match: str = "any",
    free_tags: Optional[Sequence[str]] = None,
    only_untagged: bool = False,
):
    """构造原始数据查询；调用方自行排序、计数与分页。"""
    query = db.query(RawData)

    session_ids = normalize_string_list(session_ids)
    if session_ids:
        query = query.filter(RawData.session_id.in_(session_ids))

    data_types = normalize_string_list(data_types)
    if data_types:
        query = query.filter(RawData.data_type.in_(data_types))

    if data_subtype:
        query = query.filter(RawData.data_subtype == str(data_subtype))

    if start_time:
        query = query.filter(RawData.capture_time >= start_time)
    if end_time:
        query = query.filter(RawData.capture_time <= end_time)

    raw_data_ids = normalize_string_list(raw_data_ids)
    if raw_data_ids:
        query = query.filter(RawData.id.in_(raw_data_ids))

    exclude_raw_data_ids = normalize_string_list(exclude_raw_data_ids)
    if exclude_raw_data_ids:
        query = query.filter(RawData.id.notin_(exclude_raw_data_ids))

    if only_untagged:
        query = query.filter(
            ~exists(select(1).where(RawDataTag.raw_data_id == RawData.id))
        )

    clause = raw_data_tag_service.tag_filter_clause(tag_ids, tag_match, free_tags)
    if clause is not None:
        query = query.filter(clause)

    return query
