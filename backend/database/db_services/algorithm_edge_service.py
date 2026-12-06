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
