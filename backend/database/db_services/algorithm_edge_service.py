"""
算法边缘部署包服务层

对应任务书 A 任务 1：algorithm_edge_packages 表（元数据库）的增删查，
以及「同 arch+precision 覆盖写」的事务保证。

契约依据：《契约约定.md》C1/C2 —— models[] 按 arch + precision 唯一，
同组合重复上传时取最新记录（平台侧覆盖写保证库内天然唯一）。
"""

import logging
from typing import Optional

from sqlalchemy.orm import Session

from database.db_models.meta_model import AlgorithmEdgePackage

logger = logging.getLogger(__name__)

# 精度档位高低排序（数值越大越"精确"），未知档位排最低。
# 用于上传后自动选择云端部署版本：fp32 > bf16 > fp16 > int8
PRECISION_RANK = {"fp32": 4, "bf16": 3, "fp16": 2, "int8": 1}


def precision_rank(precision: str) -> int:
    """精度档位排序值；未知名排 0"""
    return PRECISION_RANK.get((precision or "").lower(), 0)


def list_edge_packages(db: Session, algorithm_id: str) -> list:
    """列出某算法的全部边缘包（含各精度档位），按创建时间升序"""
    return (
        db.query(AlgorithmEdgePackage)
        .filter(AlgorithmEdgePackage.algorithm_id == str(algorithm_id))
        .order_by(AlgorithmEdgePackage.created_at)
        .all()
    )


def get_edge_package(
    db: Session, algorithm_id: str, arch: str, precision: str
) -> Optional[AlgorithmEdgePackage]:
    """按 (算法, 架构, 精度) 取唯一记录"""
    return (
        db.query(AlgorithmEdgePackage)
        .filter(
            AlgorithmEdgePackage.algorithm_id == str(algorithm_id),
            AlgorithmEdgePackage.arch == arch,
            AlgorithmEdgePackage.precision == precision,
        )
        .first()
    )


def upsert_edge_package(db: Session, algorithm_id: str, **fields) -> AlgorithmEdgePackage:
    """
    覆盖写边缘包记录

    同 (algorithm_id, arch, precision) 已存在时：同事务内删除旧记录再插入新记录，
    返回新记录。调用方负责先删除 MinIO 旧对象（避免数据库回滚后对象丢失）。
    """
    existing = get_edge_package(db, algorithm_id, fields["arch"], fields["precision"])
    if existing is not None:
        db.delete(existing)
        db.flush()  # 同事务内先删后插，保证唯一约束不冲突

    record = AlgorithmEdgePackage(algorithm_id=str(algorithm_id), **fields)
    db.add(record)
    db.commit()
    db.refresh(record)
    logger.info(
        f"边缘包已{'覆盖' if existing else '写入'}: algorithm={algorithm_id} "
        f"{fields['arch']}/{fields['precision']} ({fields.get('file_size')} bytes)"
    )
    return record


def delete_edge_package(db: Session, algorithm_id: str, arch: str, precision: str) -> bool:
    """删除指定组合的边缘包记录，记录不存在返回 False"""
    record = get_edge_package(db, algorithm_id, arch, precision)
    if record is None:
        return False
    db.delete(record)
    db.commit()
    return True


# ============ 云端部署标记 ============

def get_deployed(db: Session, algorithm_id: str) -> Optional[AlgorithmEdgePackage]:
    """取该算法当前云端部署的边缘包，未部署返回 None"""
    return (
        db.query(AlgorithmEdgePackage)
        .filter(
            AlgorithmEdgePackage.algorithm_id == str(algorithm_id),
            AlgorithmEdgePackage.is_deployed == True,  # noqa: E712
        )
        .first()
    )


def set_deployed(db: Session, algorithm_id: str, record: Optional[AlgorithmEdgePackage]) -> None:
    """
    设置云端部署版本：清空该算法全部标记后指向 record（None 即取消部署）。
    单事务完成，保证每算法至多一条 is_deployed=true。
    """
    db.query(AlgorithmEdgePackage).filter(
        AlgorithmEdgePackage.algorithm_id == str(algorithm_id)
    ).update({"is_deployed": False})
    if record is not None:
        record.is_deployed = True
        db.add(record)
    db.commit()
    if record is not None:
        logger.info(f"云端部署版本: algorithm={algorithm_id} {record.arch}/{record.precision}")


def auto_deploy_highest(db: Session, algorithm_id: str) -> Optional[AlgorithmEdgePackage]:
    """
    自动部署精度最高的变体（fp32 > bf16 > fp16 > int8 > 未知名；
    同分取最早创建的）。无包时取消部署标记。

    上传（单变体或多变体）成功后调用，实现"上传即部署精度最高的版本"。
    """
    records = list_edge_packages(db, algorithm_id)
    if not records:
        set_deployed(db, algorithm_id, None)
        return None
    best = max(records, key=lambda r: (precision_rank(r.precision), -_ts(r)))
    set_deployed(db, algorithm_id, best)
    return best


def _ts(record: AlgorithmEdgePackage) -> float:
    """created_at 转秒级时间戳（None 视为最早）"""
    if record.created_at is None:
        return 0.0
    return record.created_at.timestamp()


def delete_edge_packages_except(
    db: Session, algorithm_id: str, arch: str, keep_precisions: set
) -> list:
    """
    删除同 arch 下不在 keep_precisions 集合内的旧变体记录（多精度包覆盖上传时清理）。

    返回被删记录的 object_key 列表，调用方负责删除对应 MinIO 对象。
    """
    stale = (
        db.query(AlgorithmEdgePackage)
        .filter(
            AlgorithmEdgePackage.algorithm_id == str(algorithm_id),
            AlgorithmEdgePackage.arch == arch,
            ~AlgorithmEdgePackage.precision.in_(keep_precisions),
        )
        .all()
    )
    keys = [r.object_key for r in stale]
    for r in stale:
        db.delete(r)
    if stale:
        db.commit()
        logger.info(
            f"清理旧变体: algorithm={algorithm_id} arch={arch} "
            f"precisions={[r.precision for r in stale]}"
        )
    return keys
