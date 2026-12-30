"""
云端算法打标 - 用算法广场中运行中的算法对标注工作的数据包逐个推理

流程：创建任务 → 后台逐个数据包调用算法容器 → 按置信度分流：
- 置信度 ≥ 阈值：写入标注（source='ai'）并写透到数据标签；开启自动完成时数据包置为 done
- 置信度 < 阈值：不写标签，候选记在数据包 extra_meta.ai，标记待人工复核

任务进度持久化在 auto_tag_tasks 表；执行中的任务另记在进程内的 _ACTIVE_TASKS 中，
用于取消与识别「服务重启后中断」的任务。
"""

import asyncio
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from database.db_models.user_models import (
    Annotation, AnnotationBundle, AnnotationJob, AnnotationTag, AnnotationTagGroup, AutoTagTask,
)
from database.db_services import raw_data_tag_service
from database.db_services.annotation_service import _refresh_job_progress

logger = logging.getLogger(__name__)

# 进程内正在执行的任务 id → 取消标记
_ACTIVE_TASKS: Dict[str, Dict[str, Any]] = {}

# 结果中可能表示类别名 / 置信度的字段名（各算法返回结构不统一，按顺序取第一个出现的）
LABEL_KEYS = ("label", "label_zh", "class", "class_name", "predicted_class", "category", "name", "disease", "tag")
CONFIDENCE_KEYS = ("confidence", "score", "prob", "probability", "confidence_score")
CANDIDATE_KEYS = ("top3", "top_k", "topk", "predictions", "candidates", "classes")
# 候选列表里出现多个类别时，最多保留多少个写进待复核建议
MAX_SUGGESTIONS = 5


# ---------------------------------------------------------------------------
# 结果解析（纯函数，便于单测）
# ---------------------------------------------------------------------------

def _to_confidence(value: Any) -> Optional[float]:
    """把置信度统一到 0-1；无法识别时返回 None"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        conf = float(value)
        return conf / 100.0 if conf > 1.0 else conf
    if isinstance(value, str):
        try:
            return _to_confidence(float(value))
        except ValueError:
            return None
    return None


def _first_key(source: Dict[str, Any], keys) -> Any:
    lowered = {str(k).lower(): v for k, v in source.items()}
    for key in keys:
        if key in lowered and lowered[key] is not None:
            return lowered[key]
    return None


def _pick_container(payload: Any) -> Dict[str, Any]:
    """算法可能把结果直接放在根上，也可能包在 result / prediction / data 里"""
    if not isinstance(payload, dict):
        return {}
    for wrapper in ("result", "prediction", "predictions", "data", "output"):
        inner = payload.get(wrapper)
        if isinstance(inner, dict):
            merged = dict(payload)
            merged.update(inner)
            return merged
    return payload


def _parse_candidates(raw: Any) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    if isinstance(raw, dict):
        # 可能是 {类别: 置信度} 的映射
        for label, conf in raw.items():
            confidence = _to_confidence(conf)
            if isinstance(conf, (int, float, str)) and confidence is not None:
                candidates.append({"label": str(label), "confidence": confidence})
        raw = [c for c in raw.values() if isinstance(c, dict)]
    if not isinstance(raw, list):
        return candidates
    for item in raw:
        if isinstance(item, dict):
            label = _first_key(item, LABEL_KEYS)
            confidence = _to_confidence(_first_key(item, CONFIDENCE_KEYS))
            if label is not None:
                candidates.append({"label": str(label), "confidence": confidence})
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            # [类别, 置信度] 形式
            candidates.append({"label": str(item[0]), "confidence": _to_confidence(item[1])})
        else:
            candidates.append({"label": str(item), "confidence": None})
    # 去重（同一类别只保留置信度最高的一条）并按置信度降序
    best: Dict[str, Dict[str, Any]] = {}
    for c in candidates:
        existing = best.get(c["label"])
        if existing is None or (c["confidence"] or 0) > (existing["confidence"] or 0):
            best[c["label"]] = c
    return sorted(best.values(), key=lambda c: -(c["confidence"] or 0))


def parse_prediction(payload: Any) -> Dict[str, Any]:
    """
    解析算法容器的返回，统一为 {label, confidence, candidates}

    label 为算法给出的首选类别名（找不到时为 None）；confidence 为 0-1 或 None；
    candidates 为按置信度降序的去重候选列表（含首选）。
    """
    source = _pick_container(payload)
    label = _first_key(source, LABEL_KEYS)
    confidence = _to_confidence(_first_key(source, CONFIDENCE_KEYS))

    candidates = _parse_candidates(_first_key(source, CANDIDATE_KEYS))
    if label is not None and not any(c["label"] == str(label) for c in candidates):
        candidates.insert(0, {"label": str(label), "confidence": confidence})
    if not candidates and label is None:
        # 嵌套一层再试一次：{结果: {类别: 置信度}}
        for value in source.values():
            nested = _parse_candidates(value)
            if nested:
                candidates = nested
                break
    if label is None and candidates:
        label = candidates[0]["label"]
        confidence = confidence if confidence is not None else candidates[0]["confidence"]
    return {"label": str(label) if label is not None else None, "confidence": confidence, "candidates": candidates}


def normalize_class_name(value: Any) -> str:
    """类别名归一化：去空白、转小写、下划线与空格互视为相同"""
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def build_mapping(classes: List[str], class_names_zh: Dict[str, str], tags: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    把算法类别自动配对到标签组中的标签

    配对依据：类别名（英文）或中文名与标签名归一化后相等。返回
    {mapping: {类别名: tag_id}, unmatched_classes: [...], unmatched_tags: [...]}。
    """
    by_name: Dict[str, Dict[str, Any]] = {}
    for tag in tags:
        by_name.setdefault(normalize_class_name(tag.get("label")), tag)
    mapping: Dict[str, str] = {}
    unmatched_classes: List[str] = []
    for class_name in classes:
        name = str(class_name)
        candidates = [name, str((class_names_zh or {}).get(name) or "")]
        tag = next((by_name[normalize_class_name(c)] for c in candidates if c and normalize_class_name(c) in by_name), None)
        if tag:
            mapping[name] = tag["id"]
        else:
            unmatched_classes.append(name)
    mapped_tag_ids = set(mapping.values())
    unmatched_tags = [t["label"] for t in tags if t["id"] not in mapped_tag_ids]
    return {"mapping": mapping, "unmatched_classes": unmatched_classes, "unmatched_tags": unmatched_tags}


# ---------------------------------------------------------------------------
# 任务序列化
# ---------------------------------------------------------------------------

def serialize_task(task: AutoTagTask) -> Dict[str, Any]:
    return {
        "id": task.id,
        "algorithm_id": task.algorithm_id,
        "algorithm_name": task.algorithm_name,
        "tag_group_id": task.tag_group_id,
        "threshold": task.threshold,
        "auto_accept": task.auto_accept,
        "scope": task.scope or {},
        "mapping": task.mapping or {},
        "status": task.status,
        "total": task.total,
        "done": task.done,
        "auto_tagged": task.auto_tagged,
        "need_review": task.need_review,
        "failed": task.failed,
        "error": task.error,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
    }


def _mark_interrupted(db: Session, task: AutoTagTask) -> None:
    """服务重启后，库里仍是 running 但进程内没有的任务：标记为失败并写明原因"""
    if task.status == "running" and task.id not in _ACTIVE_TASKS:
        task.status = "failed"
        task.error = "服务重启导致任务中断，未处理的数据包可重新发起"
        task.finished_at = datetime.utcnow()
        db.commit()


def count_tasks(db: Session, job_id: Optional[str] = None) -> int:
    query = db.query(AutoTagTask)
    if job_id:
        query = query.filter(AutoTagTask.scope['job_id'].astext == job_id)
    return query.count()


def list_tasks(
    db: Session,
    job_id: Optional[str] = None,
    limit: int = 20,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    query = db.query(AutoTagTask).order_by(AutoTagTask.created_at.desc(), AutoTagTask.id.desc())
    if job_id:
        query = query.filter(AutoTagTask.scope['job_id'].astext == job_id)
    tasks = query.offset(max(0, offset)).limit(max(1, min(limit, 100))).all()
    for task in tasks:
        _mark_interrupted(db, task)
    return [serialize_task(t) for t in tasks]


def get_task(db: Session, task_id: str) -> Optional[Dict[str, Any]]:
    task = db.query(AutoTagTask).filter(AutoTagTask.id == task_id).first()
    if not task:
        return None
    _mark_interrupted(db, task)
    return serialize_task(task)


def cancel_task(db: Session, task_id: str) -> Optional[Dict[str, Any]]:
    task = db.query(AutoTagTask).filter(AutoTagTask.id == task_id).first()
    if not task:
        return None
    if task.id in _ACTIVE_TASKS:
        _ACTIVE_TASKS[task_id]["cancel"] = True
        task.status = "cancelled"
        task.finished_at = datetime.utcnow()
        db.commit()
    elif task.status in ("pending", "running"):
        _mark_interrupted(db, task)
    return serialize_task(task)


# ---------------------------------------------------------------------------
# 创建与执行
# ---------------------------------------------------------------------------

# 任务 id → 用户 id：后台执行时据此打开对应的用户库
_TASK_USER_IDS: Dict[str, str] = {}


def _target_bundles(db: Session, scope: Dict[str, Any]) -> List[AnnotationBundle]:
    """任务范围内的数据包；支持精确 bundle_ids，默认只处理未完成的数据包。"""
    from database.db_models.user_models import RawData

    scope = scope or {}
    job_id = scope.get("job_id")
    if not job_id:
        raise ValueError("请选择要打标的标注工作")

    bundle_ids = [str(x) for x in (scope.get("bundle_ids") or []) if x]
    only_pending = scope.get("only_pending")
    if only_pending is None:
        # 精确选包时用户意图优先；未精确选包时保持旧的「只处理未完成」行为
        only_pending = not bool(bundle_ids)

    query = db.query(AnnotationBundle).filter(AnnotationBundle.job_id == job_id)
    if bundle_ids:
        query = query.filter(AnnotationBundle.id.in_(bundle_ids))
    if only_pending:
        query = query.filter(AnnotationBundle.status == 'pending')
    session_ids = scope.get("session_ids") or []
    if session_ids:
        query = query.filter(AnnotationBundle.session_id.in_(session_ids))
    bundles = query.order_by(
        AnnotationBundle.capture_time.asc().nulls_last(),
        AnnotationBundle.id.asc(),
    ).all()

    subtypes = scope.get("subject_subtypes") or []
    if subtypes and bundles:
        subject_ids = [b.subject_raw_data_id for b in bundles if b.subject_raw_data_id]
        subtype_by_id = dict(
            db.query(RawData.id, RawData.data_subtype).filter(RawData.id.in_(subject_ids)).all()
        )
        bundles = [b for b in bundles if subtype_by_id.get(b.subject_raw_data_id) in subtypes]
    return bundles


def create_task(
    db: Session,
    payload: Dict[str, Any],
    user_id: str,
    algorithm: Any,
) -> Dict[str, Any]:
    """
    创建算法打标任务并开始后台执行

    payload: {algorithm_id, tag_group_id, threshold, auto_accept, scope, mapping}
    algorithm: 平台算法记录（需要 name 与 container_port）
    """
    scope = payload.get("scope") or {}
    if not scope.get("job_id"):
        raise ValueError("请选择要打标的标注工作")
    job = db.query(AnnotationJob).filter(AnnotationJob.id == scope["job_id"]).first()
    if not job:
        raise ValueError("标注工作不存在")
    group = db.query(AnnotationTagGroup).filter(AnnotationTagGroup.id == payload.get("tag_group_id")).first()
    if not group:
        raise ValueError("标签组不存在")
    if group.id not in (job.group_ids or []):
        raise ValueError("标签组尚未加入当前标注工作，请先把它加入工作")

    threshold = float(payload.get("threshold", 0.8))
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("置信度阈值必须在 0 到 1 之间")

    bundle_ids = [str(x) for x in (scope.get("bundle_ids") or []) if x]
    if bundle_ids:
        found = {
            row.id for row in db.query(AnnotationBundle.id).filter(
                AnnotationBundle.id.in_(bundle_ids),
                AnnotationBundle.job_id == job.id,
            ).all()
        }
        missing = [bid for bid in bundle_ids if bid not in found]
        if missing:
            raise ValueError(f"数据包不存在或不属于当前工作: {', '.join(missing[:10])}")

    mapping = {str(k): str(v) for k, v in (payload.get("mapping") or {}).items() if k and v}
    valid_tag_ids = {
        t.id for t in db.query(AnnotationTag).filter(
            AnnotationTag.group_id == group.id,
            AnnotationTag.enabled == True,  # noqa: E712
        ).all()
    }
    mapping = {k: v for k, v in mapping.items() if v in valid_tag_ids}
    if not mapping:
        raise ValueError("请至少把一个算法类别对应到标签")

    bundles = _target_bundles(db, scope)
    if not bundles:
        raise ValueError("所选范围内没有待标注的数据包")

    stored_scope = dict(scope)
    stored_scope["only_pending"] = (
        scope.get("only_pending") if scope.get("only_pending") is not None else not bool(bundle_ids)
    )
    task = AutoTagTask(
        algorithm_id=str(payload.get("algorithm_id")),
        algorithm_name=getattr(algorithm, "name", None),
        tag_group_id=group.id,
        threshold=threshold,
        auto_accept=bool(payload.get("auto_accept", True)),
        scope=stored_scope,
        mapping=mapping,
        status="pending",
        total=len(bundles),
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    _TASK_USER_IDS[task.id] = str(user_id)
    asyncio.get_event_loop().create_task(_run_task(task.id, algorithm))
    return serialize_task(task)


async def _read_subject_file(object_key: str) -> Dict[str, Any]:
    """从对象存储读取主题数据文件（线程池中执行，避免阻塞事件循环）"""
    from storage.storage_manager import get_storage_manager

    return await asyncio.to_thread(get_storage_manager()._get_file_bytes_direct, object_key)


async def _process_bundle(
    db: Session,
    bundle: AnnotationBundle,
    task: AutoTagTask,
    algorithm: Any,
    tag_by_id: Dict[str, Any],
    threshold: float,
) -> str:
    """
    处理单个数据包，返回计入的进度字段名：auto_tagged / need_review

    任何无法完成推理的情况直接抛异常，由调用方计入 failed。
    """
    from database.db_models.user_models import RawData
    from storage.algorithm_predict import call_algorithm_predict

    subject = db.query(RawData).filter(RawData.id == bundle.subject_raw_data_id).first() if bundle.subject_raw_data_id else None
    if subject is None or not subject.object_key:
        raise ValueError("数据包没有可用于推理的文件")
    file_result = await _read_subject_file(subject.object_key)
    if not file_result or not file_result.get("success") or not file_result.get("data"):
        raise ValueError("读取数据文件失败")
    image_bytes = file_result["data"]

    result = await call_algorithm_predict(
        algorithm, image_bytes, subject.object_key.split("/")[-1], file_result.get("content_type")
    )
    parsed = parse_prediction(result)
    mapping = task.mapping or {}
    candidates = [
        {"label": c["label"], "tag_id": mapping.get(c["label"]), "confidence": c["confidence"]}
        for c in parsed["candidates"][:MAX_SUGGESTIONS]
    ]
    confidence = parsed["confidence"]
    mapped_tag = mapping.get(parsed["label"]) if parsed["label"] else None
    group_id = task.tag_group_id
    ai_meta = {
        "task_id": task.id,
        "algorithm_id": task.algorithm_id,
        "algorithm_name": task.algorithm_name,
        "group_id": group_id,
        "label": parsed["label"],
        "confidence": confidence,
        "suggestions": candidates,
    }

    if mapped_tag and confidence is not None and confidence >= threshold:
        # 达到阈值：写入标签。只替换该组此前由算法写入的标注，不动人工标注
        db.query(Annotation).filter(
            Annotation.bundle_id == bundle.id,
            Annotation.group_id == group_id,
            Annotation.source == 'ai',
        ).delete(synchronize_session=False)
        db.add(Annotation(
            bundle_id=bundle.id, group_id=group_id, tag_id=mapped_tag,
            source='ai', confidence=confidence,
        ))
        ai_meta["accepted"] = True
        ai_meta["needs_review"] = False
        bundle.extra_meta = {**(bundle.extra_meta or {}), "ai": ai_meta}
        if task.auto_accept:
            bundle.status = 'done'
        raw_data_tag_service.sync_tags_from_annotations(db, bundle)
        return "auto_tagged"

    # 低于阈值，或算法给出的类别没有对应标签：不写标签，留给人工评价
    ai_meta["accepted"] = False
    ai_meta["needs_review"] = True
    bundle.extra_meta = {**(bundle.extra_meta or {}), "ai": ai_meta}
    return "need_review"


async def _run_task(task_id: str, algorithm: Any) -> None:
    """后台执行：逐个数据包推理并按阈值分流；进度逐条落库，可在页面查看、可取消"""
    from database.user_db_manager import get_user_db

    user_id = _TASK_USER_IDS.get(task_id)
    if not user_id:
        return
    marker = _ACTIVE_TASKS.setdefault(task_id, {"cancel": False})
    db: Optional[Session] = None
    try:
        db = get_user_db(user_id)
        task = db.query(AutoTagTask).filter(AutoTagTask.id == task_id).first()
        if not task:
            return
        task.status = "running"
        db.commit()
        bundles = _target_bundles(db, task.scope or {})
        threshold = float(task.threshold or 0.8)
        job_ids = set()

        for index, bundle in enumerate(bundles, start=1):
            if marker.get("cancel"):
                break
            try:
                outcome = await _process_bundle(db, bundle, task, algorithm, {}, threshold)
                setattr(task, outcome, getattr(task, outcome) + 1)
                job_ids.add(bundle.job_id)
            except Exception as e:  # 单条失败不影响整体，记下原因继续
                logger.warning(f"[算法打标] 数据包 {bundle.id} 处理失败: {e}")
                db.rollback()
                task = db.query(AutoTagTask).filter(AutoTagTask.id == task_id).first()
                task.failed += 1
            task.done = index
            db.commit()

        for job_id in job_ids:
            _refresh_job_progress(db, job_id)
        task.status = "cancelled" if marker.get("cancel") else "completed"
        task.finished_at = datetime.utcnow()
        db.commit()
    except Exception as e:
        logger.error(f"[算法打标] 任务 {task_id} 执行失败: {e}")
        if db is not None:
            db.rollback()
            task = db.query(AutoTagTask).filter(AutoTagTask.id == task_id).first()
            if task:
                task.status = "failed"
                task.error = f"任务执行失败: {e}"
                task.finished_at = datetime.utcnow()
                db.commit()
    finally:
        _ACTIVE_TASKS.pop(task_id, None)
        _TASK_USER_IDS.pop(task_id, None)
        if db is not None:
            db.close()
