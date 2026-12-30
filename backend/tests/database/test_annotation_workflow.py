"""标注工作流重构后的测试：队列规划、预览、批量建组、范围与校验。"""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from api.schemas.annotation import JobFilterConfig, JobPreviewRequest, TagGroupFromClassesCreate
from database.db_models.user_models import (
    Annotation, AnnotationBundle, AnnotationJob, AnnotationTag, AnnotationTagGroup, RawData,
)
from database.db_services import annotation_service as ann_svc
from database.db_services import auto_tag_service as auto_svc
from database.db_services import raw_data_query, raw_data_tag_service


class _FakeQuery:
    def __init__(self, db, model):
        self.db = db
        self.model = model
        self.filters = []

    def filter(self, *args, **kwargs):
        self.filters.extend(args)
        return self

    def order_by(self, *args, **kwargs):
        self.orders = args
        return self

    def offset(self, value):
        self.offset_value = value
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    def all(self):
        return self.db.answer(self.model, "all")

    def first(self):
        return self.db.answer(self.model, "first")

    def count(self):
        return self.db.answer(self.model, "count")

    def delete(self, **kwargs):
        self.db.deleted.append(self.model)
        return 1


class _FakeDB:
    def __init__(self, answers=None):
        self.answers = answers or {}
        self.added = []
        self.deleted = []
        self.commits = 0
        self.rollbacks = 0
        self.queries = []

    def query(self, model):
        key = getattr(model, "class_", None) or model
        query = _FakeQuery(self, key)
        self.queries.append(query)
        return query

    def answer(self, model, method):
        if model not in self.answers:
            raise AssertionError(f"测试未准备模型 {model}")
        value = self.answers[model]
        return value(method) if callable(value) else value

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        for index, obj in enumerate(self.added, start=1):
            if getattr(obj, "id", None) is None:
                obj.id = f"{type(obj).__name__.lower()}-{index}"

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def refresh(self, obj):
        return None

    def added_of(self, model):
        return [obj for obj in self.added if isinstance(obj, model)]


def _sql(clause):
    return str(clause.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def _raw(raw_id, data_type="image", subtype="rgb", session="s1", seconds=0):
    return RawData(
        id=raw_id,
        data_type=data_type,
        data_subtype=subtype,
        session_id=session,
        capture_time=datetime(2026, 1, 1, 12, 0, 0) + timedelta(seconds=seconds),
    )


# ============ 标签组合筛选 ============

def test_tag_filter_all_combines_grouped_and_free_tags():
    clause = raw_data_tag_service.tag_filter_clause(
        ["t1"], "all", free_tags=["病虫害:蚜虫"]
    )
    sql = _sql(clause)
    assert "raw_data_tags.tag_id IN ('t1')" in sql
    assert "raw_data_tags.tag_category = '病虫害'" in sql
    assert "raw_data_tags.tag_value = '蚜虫'" in sql
    assert " AND " in sql


def test_tag_filter_any_combines_grouped_and_free_tags_with_or():
    sql = _sql(raw_data_tag_service.tag_filter_clause(["t1"], "any", free_tags=["病虫害:蚜虫"]))
    assert "raw_data_tags.tag_id IN ('t1')" in sql
    assert "raw_data_tags.tag_category = '病虫害'" in sql
    assert " OR " in sql


# ============ 筛选归一化 ============

def test_normalize_job_filter_dedupes_and_parses_time():
    fc = raw_data_query.normalize_job_filter({
        "session_ids": [" s1 ", "s1", ""],
        "start_time": "2026-01-01T10:00:00",
        "end_time": "2026-01-01T11:00:00",
        "tag_match": "ALL",
    })
    assert fc["session_ids"] == ["s1"]
    assert fc["start_time"] == datetime(2026, 1, 1, 10)
    assert fc["tag_match"] == "all"


def test_normalize_job_filter_rejects_bad_time_and_conflicting_flags():
    with pytest.raises(ValueError, match="ISO"):
        raw_data_query.normalize_job_filter({"start_time": "not-a-time"})
    with pytest.raises(ValueError, match="不能晚于"):
        raw_data_query.normalize_job_filter({"start_time": "2026-01-02", "end_time": "2026-01-01"})
    with pytest.raises(ValueError, match="不能与"):
        raw_data_query.normalize_job_filter({"only_untagged": True, "tag_ids": ["t1"]})


# ============ 队列规划 ============

def test_plan_bundle_keeps_uncovered_selected_data_as_standalone():
    image = _raw("r1", seconds=0)
    env = _raw("r2", data_type="environmental", subtype="temperature", seconds=10)
    far = _raw("r3", data_type="environmental", subtype="humidity", seconds=600)
    plan = ann_svc._plan_job_bundles([image, env, far], {}, "bundle", 300)
    assert plan.matched_count == 3
    assert plan.anchor_count == 1
    assert plan.standalone_count == 1
    assert plan.co_data_link_count == 1
    assert plan.bundles_spec[0][0].id == "r1"
    assert plan.bundles_spec[0][1] == ["r2"]
    assert plan.bundles_spec[1][0].id == "r3"


def test_plan_single_and_no_anchor_fallback():
    candidates = [_raw("r1"), _raw("r2", data_type="environmental", subtype="temperature")]
    single = ann_svc._plan_job_bundles(candidates, {}, "single", 300)
    assert len(single.bundles_spec) == 2
    assert single.standalone_count == 2

    fallback = ann_svc._plan_job_bundles(candidates[1:], {}, "bundle", 300)
    assert len(fallback.bundles_spec) == 1
    assert fallback.anchor_count == 0
    assert fallback.standalone_count == 1


def test_preview_job_does_not_write(monkeypatch):
    candidates = [_raw("r1"), _raw("r2", data_type="environmental", subtype="temperature", seconds=5)]
    monkeypatch.setattr(ann_svc, "_collect_candidates", lambda db, fc, mode: candidates)
    db = _FakeDB()
    payload = JobPreviewRequest(
        filter_config=JobFilterConfig(raw_data_ids=["r1", "r2", "missing"]),
        mode="bundle",
        bundle_window_sec=300,
    )
    result = ann_svc.preview_job(db, payload)
    assert result["matched_count"] == 2
    assert result["bundle_count"] == 1
    assert result["unmatched_raw_data_ids"] == ["missing"]
    assert db.added == [] and db.commits == 0


# ============ 批量建组与工作关联 ============

def test_create_tag_group_from_classes_creates_one_group_and_mapping():
    job = AnnotationJob(id="j1", name="工作", group_ids=["old"])
    db = _FakeDB({AnnotationJob: lambda method: job if method == "first" else []})
    payload = TagGroupFromClassesCreate(
        name="病害",
        classes=["a", "b", "a"],
        class_names_zh={"a": "早疫病", "b": "晚疫病"},
        job_id="j1",
    )
    result = ann_svc.create_tag_group_from_classes(db, payload)
    assert len(db.added_of(AnnotationTagGroup)) == 1
    assert len(db.added_of(AnnotationTag)) == 2
    assert result["mapping"] == {"a": "annotationtag-2", "b": "annotationtag-3"}
    assert result["group"]["tags"][0]["label"] == "早疫病"
    assert result["group"]["tags"][1]["sort_order"] == 20
    assert job.group_ids == ["old", "annotationtaggroup-1"]
    assert db.commits == 1


def test_create_tag_group_from_classes_rejects_duplicate_labels():
    db = _FakeDB()
    payload = TagGroupFromClassesCreate(name="病害", classes=["a", "b"], class_names_zh={"a": "同名", "b": "同名"})
    with pytest.raises(ValueError, match="重复"):
        ann_svc.create_tag_group_from_classes(db, payload)
    assert db.added == []


def test_update_job_groups_replaces_without_rebuilding_queue():
    job = AnnotationJob(id="j1", name="工作", group_ids=["old"])
    db = _FakeDB({
        AnnotationJob: lambda method: job if method == "first" else [],
        AnnotationTagGroup: lambda method: [AnnotationTagGroup(id="g1"), AnnotationTagGroup(id="g2")],
    })
    result = ann_svc.update_job_groups(db, "j1", ["g1", "g1", "g2"])
    assert result["group_ids"] == ["g1", "g2"]
    assert job.group_ids == ["g1", "g2"]
    assert db.commits == 1
    assert db.deleted == []


# ============ 算法打标范围 ============

def test_target_bundles_accepts_bundle_ids_and_uses_nulls_last():
    bundles = [AnnotationBundle(id="b1", job_id="j1", status="done")]
    db = _FakeDB({AnnotationBundle: lambda method: bundles})
    result = auto_svc._target_bundles(db, {"job_id": "j1", "bundle_ids": ["b1"]})
    assert result == bundles
    query = db.queries[0]
    assert query.orders  # 包含 .nulls_last()，不会再触发 nullslasts AttributeError
    assert query.filters


def test_create_task_rejects_group_not_in_job(monkeypatch):
    job = AnnotationJob(id="j1", name="工作", group_ids=[])
    group = AnnotationTagGroup(id="g1", name="病害")
    db = _FakeDB({
        AnnotationJob: lambda method: job if method == "first" else [],
        AnnotationTagGroup: lambda method: group if method == "first" else [],
    })
    with pytest.raises(ValueError, match="尚未加入"):
        auto_svc.create_task(db, {
            "algorithm_id": "a1",
            "tag_group_id": "g1",
            "threshold": 0.8,
            "scope": {"job_id": "j1"},
            "mapping": {"aphid": "t1"},
        }, "u1", SimpleNamespace(name="检测"))


# ============ 保存校验 ============

def test_validate_annotation_items_checks_job_group_and_tag_ownership():
    job = AnnotationJob(id="j1", name="工作", group_ids=["g1"])
    group = AnnotationTagGroup(id="g1", name="病虫害", selection_mode="multi")
    tag = AnnotationTag(id="t1", group_id="g1", label="蚜虫", enabled=True)
    db = _FakeDB({
        AnnotationTagGroup: lambda method: [
            group,
            AnnotationTagGroup(id="g2", name="其他", selection_mode="multi"),
        ],
        AnnotationTag: lambda method: [tag, AnnotationTag(id="t2", group_id="g2", label="其他", enabled=True)],
    })
    assert ann_svc._validate_annotation_items(db, job, [{"group_id": "g1", "tag_ids": ["t1", "t1"]}]) == [
        {"group_id": "g1", "tag_ids": ["t1"]}
    ]
    with pytest.raises(ValueError, match="未加入"):
        ann_svc._validate_annotation_items(db, job, [{"group_id": "g2", "tag_ids": []}])
    with pytest.raises(ValueError, match="不属于"):
        ann_svc._validate_annotation_items(db, job, [{"group_id": "g1", "tag_ids": ["t2"]}])


# ============ 422 响应契约 ============

def test_validation_exception_handler_includes_detail():
    from fastapi.exceptions import RequestValidationError
    from main import validation_exception_handler

    exc = RequestValidationError([{
        "loc": ("body", "name"),
        "msg": "Field required",
        "type": "missing",
        "input": {},
    }])
    response = asyncio.run(validation_exception_handler(SimpleNamespace(), exc))
    import json
    body = json.loads(response.body)
    assert body["code"] == 422
    assert body["detail"][0]["msg"] == "Field required"
    assert body["details"][0]["field"] == "body -> name"
