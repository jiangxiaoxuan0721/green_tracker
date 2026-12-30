"""数据标签与算法打标的逻辑测试。

只覆盖纯逻辑与不依赖 Postgres 的分支：用假 Session 替换数据库访问。
重点守住三条规则：
- 同一条数据上同一个标签只写一次
- 单选标签组收到多个标签时必须被拒绝
- 算法打标按置信度阈值分流：达到阈值写标签，低于阈值只留待复核建议
"""
import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from database.db_services import raw_data_tag_service as tag_svc
from database.db_services import annotation_service as ann_svc
from database.db_services import auto_tag_service as auto_svc
from database.db_models.user_models import (
    Annotation, AnnotationBundle, AnnotationTag, AnnotationTagGroup, RawData, RawDataTag,
)


class _FakeQuery:
    def __init__(self, db, model):
        self._db = db
        self._model = model

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def all(self):
        return self._db.answer(self._model, "all")

    def first(self):
        return self._db.answer(self._model, "first")

    def count(self):
        return self._db.answer(self._model, "count")

    def delete(self, **kwargs):
        self._db.deleted.append(self._model)
        return 1


class _FakeDB:
    """按模型给出应答；应答函数收到 (方法名)，返回对应结果"""

    def __init__(self, answers=None):
        self.answers = answers or {}
        self.added = []
        self.deleted = []

    def query(self, model):
        # 允许按列查询（如 RawDataTag.tag_id），按其所属模型查找应答
        key = getattr(model, "class_", None) or model
        if key not in self.answers:
            raise AssertionError(f"测试未准备模型 {key}")
        return _FakeQuery(self, key)

    def answer(self, model, method):
        value = self.answers[model]
        return value(method) if callable(value) else value

    def add(self, obj):
        self.added.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass

    def added_of(self, model):
        return [o for o in self.added if isinstance(o, model)]


def _tag(tag_id, label, group_id="g1"):
    return AnnotationTag(id=tag_id, label=label, group_id=group_id)


# ============ 标签筛选 ============

def _sql(clause):
    return str(clause.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_tag_filter_any_uses_subquery_on_raw_data_id():
    clause = tag_svc.tag_filter_clause(["t1", "t2"], "any")
    sql = _sql(clause)
    assert "raw_data.id IN" in sql
    assert "raw_data_tags.tag_id IN" in sql
    assert "HAVING" not in sql


def test_tag_filter_all_requires_every_tag():
    clause = tag_svc.tag_filter_clause(["t1", "t2"], "all")
    sql = _sql(clause)
    assert "HAVING count(DISTINCT raw_data_tags.tag_id) = 2" in sql


def test_tag_filter_single_tag_all_mode_skips_having():
    """只有一个标签时 all 与 any 等价，不需要分组统计"""
    assert "HAVING" not in _sql(tag_svc.tag_filter_clause(["t1"], "all"))


def test_tag_filter_without_tags_returns_none():
    assert tag_svc.tag_filter_clause([], "any") is None
    assert tag_svc.tag_filter_clause(None, "any", free_tags=None) is None


def test_tag_filter_free_tags_split_category_and_value():
    sql = _sql(tag_svc.tag_filter_clause([], "any", free_tags=["病虫害:蚜虫", "告警:触发"]))
    assert "raw_data_tags.tag_category = '病虫害'" in sql and "raw_data_tags.tag_value = '蚜虫'" in sql
    assert "raw_data_tags.tag_category = '告警'" in sql


def test_parse_tag_params_splits_and_normalizes_match():
    params = tag_svc.parse_tag_params(" t1, t2,,", "病虫害:蚜虫", "ALL")
    assert params == {"tag_ids": ["t1", "t2"], "tag_match": "all", "free_tags": ["病虫害:蚜虫"]}
    assert tag_svc.parse_tag_params(None, None, "bogus")["tag_match"] == "any"


# ============ 写入 ============

def test_set_tags_skips_existing_and_unknown_tags():
    tag_a, tag_b = _tag("t1", "蚜虫"), _tag("t2", "缺氮")
    group = AnnotationTagGroup(id="g1", name="病虫害")
    db = _FakeDB({
        AnnotationTag: lambda m: [tag_a, tag_b],
        AnnotationTagGroup: lambda m: [group],
        RawDataTag: lambda m: [SimpleNamespace(tag_id="t1")],  # t1 已经挂上
    })

    applied, skipped = tag_svc.set_tags(db, "r1", ["t1", "t2", "missing", "t2"])

    assert applied == ["t2"]
    assert skipped == ["t1", "missing"]   # 重复的 t2 在去重后不再出现
    assert len(db.added) == 1
    written = db.added[0]
    assert (written.tag_id, written.group_id, written.tag_category, written.tag_value) == ("t2", "g1", "病虫害", "缺氮")


def test_set_free_tags_dedupes_and_skips_existing():
    existing = _FakeDB({RawDataTag: lambda m: [SimpleNamespace(id="x")]})
    applied, skipped = tag_svc.set_free_tags(existing, "r1", [
        {"tag_category": "病虫害", "tag_value": "蚜虫"},
        {"tag_category": "病虫害", "tag_value": "蚜虫"},  # 请求内重复
        {"tag_category": "", "tag_value": "无类别"},       # 类别为空，忽略
    ])
    assert applied == 0 and skipped == ["病虫害:蚜虫"]

    empty = _FakeDB({RawDataTag: lambda m: []})
    applied, skipped = tag_svc.set_free_tags(empty, "r1", [
        {"tag_category": "病虫害", "tag_value": "蚜虫", "confidence": 0.9},
        {"tag_category": "病虫害", "tag_value": "蚜虫"},
    ])
    assert applied == 1 and skipped == []
    assert empty.added[0].confidence == 0.9


def test_sync_tags_replaces_group_tags_and_keeps_reviewed():
    bundle = AnnotationBundle(id="b1", subject_raw_data_id="r1")
    kept = RawDataTag(id="k", raw_data_id="r1", tag_id="t1", group_id="g1", source="reviewed")
    stale = RawDataTag(id="s", raw_data_id="r1", tag_id="t9", group_id="g1", source="manual")
    current = [
        Annotation(bundle_id="b1", group_id="g1", tag_id="t1", source="manual"),   # 仍被选中 → 保留 reviewed
        Annotation(bundle_id="b1", group_id="g1", tag_id="t2", source="ai", confidence=0.8),  # 新增
    ]
    group = AnnotationTagGroup(id="g1", name="病虫害")
    db = _FakeDB({
        Annotation: lambda m: current,
        RawDataTag: lambda m: [kept, stale],
        AnnotationTag: lambda m: [_tag("t1", "蚜虫"), _tag("t2", "粉虱")],
        AnnotationTagGroup: lambda m: [group],
    })

    tag_svc.sync_tags_from_annotations(db, bundle)

    assert stale in db.deleted
    assert kept.source == "reviewed"            # 人工确认过的标签不降级
    added = [o for o in db.added if isinstance(o, RawDataTag)]
    assert [(o.tag_id, o.source, o.confidence) for o in added] == [("t2", "ai", 0.8)]


# ============ 标注保存规则 ============

def test_single_selection_group_rejects_multiple_tags():
    group = AnnotationTagGroup(id="g1", name="生长期", selection_mode="single")
    db = _FakeDB({
        AnnotationTagGroup: lambda m: group,
        Annotation: lambda m: 0,
    })
    with pytest.raises(ValueError, match="生长期"):
        ann_svc._replace_group_annotations(db, "b1", [{"group_id": "g1", "tag_ids": ["t1", "t2"]}])
    assert db.added == []   # 校验失败时不应写入任何标注


def test_multi_selection_group_accepts_multiple_tags():
    group = AnnotationTagGroup(id="g1", name="病虫害", selection_mode="multi")
    db = _FakeDB({
        AnnotationTagGroup: lambda m: group,
        Annotation: lambda m: 0,
    })
    ann_svc._replace_group_annotations(db, "b1", [{"group_id": "g1", "tag_ids": ["t1", "t2", "t1"]}])
    assert Annotation in db.deleted                    # 先清掉该组旧标注
    assert [a.tag_id for a in db.added] == ["t1", "t2"]  # 重复的标签只写一次


# ============ 算法返回解析 ============

@pytest.mark.parametrize("payload, expected", [
    ({"label": "Tomato___Late_blight", "confidence": 0.93},
     ("Tomato___Late_blight", 0.93)),
    ({"result": {"class_name": "aphid", "score": 87}},
     ("aphid", 0.87)),                                   # 百分比置信度归一到 0-1
    ({"predictions": [["x", 0.7], ["y", 0.2]]},
     ("x", 0.7)),                                        # [类别, 置信度] 列表
    ({"top3": [{"label": "b", "confidence": 0.6}, {"label": "a", "confidence": 0.3}]},
     ("b", 0.6)),                                        # 没有单独的首选字段时取候选中最高的
    ({"class": "leaf_roll"}, ("leaf_roll", None)),       # 缺失置信度
    ("not-a-dict", (None, None)),
])
def test_parse_prediction_common_shapes(payload, expected):
    parsed = auto_svc.parse_prediction(payload)
    assert (parsed["label"], parsed["confidence"]) == expected


def test_parse_prediction_dedupes_candidates_by_label():
    parsed = auto_svc.parse_prediction({
        "label": "a", "confidence": 0.5,
        "top_k": [{"label": "a", "confidence": 0.5}, {"label": "b", "confidence": 0.4}, {"label": "b", "confidence": 0.9}],
    })
    assert [(c["label"], c["confidence"]) for c in parsed["candidates"]] == [("b", 0.9), ("a", 0.5)]


def test_build_mapping_matches_by_english_or_chinese_name():
    tags = [{"id": "t1", "label": "蚜虫"}, {"id": "t2", "label": "缺氮"}, {"id": "t3", "label": "Healthy"}]
    result = auto_svc.build_mapping(
        ["aphid", "nitrogen_deficiency", "healthy", "unknown"],
        {"aphid": "蚜虫", "nitrogen_deficiency": "缺氮"},
        tags,
    )
    assert result["mapping"] == {"aphid": "t1", "nitrogen_deficiency": "t2", "healthy": "t3"}
    assert result["unmatched_classes"] == ["unknown"]
    assert result["unmatched_tags"] == []


# ============ 算法打标分流 ============

def _process(monkeypatch, confidence, threshold=0.8, auto_accept=True, label="aphid"):
    """跑一遍单数据包处理，返回 (计入的进度字段, 数据包, 假数据库)"""
    subject = RawData(id="r1", object_key="user/u/data/s1/a.jpg", data_format="jpeg")
    task = SimpleNamespace(
        id="task1", algorithm_id="alg1", algorithm_name="检测", tag_group_id="g1",
        threshold=threshold, auto_accept=auto_accept, mapping={"aphid": "t1"},
    )
    bundle = AnnotationBundle(id="b1", job_id="j1", subject_raw_data_id="r1", status="pending", extra_meta=None)
    group = AnnotationTagGroup(id="g1", name="病虫害")
    db = _FakeDB({
        RawData: lambda m: subject,
        # count / all 都基于已写入的标注
        Annotation: lambda m: len(db.added_of(Annotation)) if m == "count" else db.added_of(Annotation),
        RawDataTag: lambda m: [],
        AnnotationTag: lambda m: [_tag("t1", "蚜虫")],
        AnnotationTagGroup: lambda m: [group],
    })

    async def fake_read(object_key):
        return {"success": True, "data": b"bytes", "content_type": "image/jpeg"}

    async def fake_predict(algorithm, image_bytes, filename, content_type):
        return {"label": label, "confidence": confidence}

    monkeypatch.setattr(auto_svc, "_read_subject_file", fake_read)
    monkeypatch.setattr("storage.algorithm_predict.call_algorithm_predict", fake_predict)

    outcome = asyncio.run(auto_svc._process_bundle(db, bundle, task, SimpleNamespace(), {}, threshold))
    return outcome, bundle, db


def test_auto_tag_above_threshold_writes_tag(monkeypatch):
    outcome, bundle, db = _process(monkeypatch, confidence=0.95)
    assert outcome == "auto_tagged"
    assert [(a.tag_id, a.source, a.confidence) for a in db.added_of(Annotation)] == [("t1", "ai", 0.95)]
    assert bundle.status == "done"
    assert bundle.extra_meta["ai"]["accepted"] is True
    assert bundle.extra_meta["ai"]["needs_review"] is False
    # 写透到数据标签
    assert [(t.tag_id, t.source) for t in db.added_of(RawDataTag)] == [("t1", "ai")]


def test_auto_tag_above_threshold_without_auto_accept_stays_pending(monkeypatch):
    outcome, bundle, _ = _process(monkeypatch, confidence=0.95, auto_accept=False)
    assert outcome == "auto_tagged"
    assert bundle.status == "pending"


def test_auto_tag_below_threshold_only_records_suggestion(monkeypatch):
    outcome, bundle, db = _process(monkeypatch, confidence=0.4)
    assert outcome == "need_review"
    assert db.added_of(Annotation) == []                  # 不写任何标签
    assert bundle.status == "pending"
    ai = bundle.extra_meta["ai"]
    assert ai["needs_review"] is True and ai["accepted"] is False
    assert ai["suggestions"][0]["tag_id"] == "t1"
    assert db.added_of(RawDataTag) == []


def test_auto_tag_unmapped_label_goes_to_review(monkeypatch):
    """算法给出的类别没有对应标签时，即使置信度很高也不写标签"""
    outcome, bundle, db = _process(monkeypatch, confidence=0.99, label="unknown_class")
    assert outcome == "need_review"
    assert db.added_of(Annotation) == [] and bundle.extra_meta["ai"]["needs_review"] is True


def test_auto_tag_at_exact_threshold_counts_as_accepted(monkeypatch):
    assert _process(monkeypatch, confidence=0.8)[0] == "auto_tagged"
