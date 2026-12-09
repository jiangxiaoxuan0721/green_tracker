"""
管理员平台统计服务

聚合元数据库与各用户独立数据库中的真实业务数据，避免前端按当前页估算。
"""

import os
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import text
from sqlalchemy.orm import Session

from database.db_models.meta_model import Algorithm, ApiKey, User, UserDatabase
from database.db_services.user_db_metrics import collect_user_db_metrics
from database.db_services.user_service import is_admin
from database.user_db_manager import db_manager, get_user_db
from storage.minio_client import MinioClient, minio_client

# 只读白名单，避免拼接任意表名
USER_TABLE_COUNTS = {
    "fields": "fields",
    "devices": "devices",
    "sessions": "collection_sessions",
    "raw_data": "raw_data",
}


def _safe_count(session: Session, table_name: str) -> int:
    """统计用户库中的表行数；表不存在时按 0 处理"""
    try:
        value = session.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one()
        return int(value or 0)
    except Exception:
        return 0


def build_platform_overview(db: Session) -> Dict[str, Any]:
    """构建平台级真实统计快照"""
    users = db.query(User).all()
    active_records = (
        db.query(UserDatabase)
        .filter(UserDatabase.is_active == True)  # noqa: E712
        .all()
    )
    databases_by_user = {record.user_id: record for record in active_records}

    totals = {
        "fields": 0,
        "devices": 0,
        "sessions": 0,
        "raw_data": 0,
    }
    per_user = []
    failed_user_dbs = 0
    storage_bytes_total = 0
    table_count_total = 0
    record_count_total = 0

    for user in users:
        counts = {key: 0 for key in USER_TABLE_COUNTS}
        metrics = {
            "storage_size_bytes": None,
            "storage_size_mb": None,
            "table_count": None,
            "record_count": None,
            "metrics_error": None,
        }
        user_db_record = databases_by_user.get(user.userid)

        if user_db_record:
            session = None
            try:
                session = get_user_db(str(user.userid))
                for key, table_name in USER_TABLE_COUNTS.items():
                    counts[key] = _safe_count(session, table_name)
                metrics = collect_user_db_metrics(session)
            except Exception:
                failed_user_dbs += 1
                metrics["metrics_error"] = "无法连接用户数据库"
            finally:
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass

        for key in totals:
            totals[key] += counts[key]

        storage_bytes_total += int(metrics["storage_size_bytes"] or 0)
        table_count_total += int(metrics["table_count"] or 0)
        record_count_total += int(metrics["record_count"] or 0)

        per_user.append(
            {
                "user_id": str(user.userid),
                "username": user.username,
                "role": getattr(user, "role", "user"),
                "status": user.status,
                "database_name": user_db_record.database_name if user_db_record else None,
                "storage_size_bytes": metrics["storage_size_bytes"],
                "storage_size_mb": metrics["storage_size_mb"],
                "table_count": metrics["table_count"],
                "record_count": metrics["record_count"],
                "metrics_error": metrics["metrics_error"],
                **counts,
            }
        )

    admin_count = sum(1 for user in users if is_admin(user))
    active_users = sum(1 for user in users if user.status == "active")
    pool_stats = db_manager.get_stats()

    return {
        "generated_at": datetime.now(timezone.utc),
        "users": {
            "total": len(users),
            "active": active_users,
            "admins": admin_count,
            "suspended": len(users) - active_users,
        },
        "databases": {
            "total": db.query(UserDatabase).count(),
            "active": len(active_records),
            "storage_bytes": storage_bytes_total,
            "storage_mb": round(storage_bytes_total / 1024 / 1024, 2),
            "table_count": table_count_total,
            "record_count": record_count_total,
        },
        "business": {
            **totals,
            "algorithms": db.query(Algorithm).count(),
            "api_keys": db.query(ApiKey).filter(ApiKey.is_active == True).count(),  # noqa: E712
        },
        "connections": {
            "cached": pool_stats.get("total_users", 0),
            "failed_user_dbs": failed_user_dbs,
        },
        "per_user": per_user,
    }


def build_admin_users(db: Session, keyword: str = "") -> list[Dict[str, Any]]:
    """管理员用户列表（含数据库挂载信息）"""
    query = db.query(User)
    normalized = (keyword or "").strip()
    if normalized:
        pattern = f"%{normalized}%"
        query = query.filter(
            User.username.ilike(pattern)
            | User.email.ilike(pattern)
            | User.userid.ilike(pattern)
        )

    users = query.order_by(User.created_at.desc()).all()
    databases_by_user = {
        record.user_id: record
        for record in db.query(UserDatabase).filter(UserDatabase.is_active == True).all()  # noqa: E712
    }

    return [
        {
            "user_id": str(user.userid),
            "username": user.username,
            "email": user.email,
            "role": getattr(user, "role", "user"),
            "status": user.status,
            "created_at": user.created_at,
            "last_login_at": user.last_login_at,
            "database_name": (
                databases_by_user[user.userid].database_name
                if user.userid in databases_by_user
                else None
            ),
        }
        for user in users
    ]


def build_usage_report(db: Session) -> Dict[str, Any]:
    """
    用量管理报告：业务数量 + MinIO 真实存储占用。

    MinIO key 规则：
    - 用户文件：{data_bucket}/user_{user_id}/data/session_{session_id}/...
    - 算法包：{algorithms_bucket}/{algorithm_uuid}/...
    """
    overview = build_platform_overview(db)

    data_bucket = os.getenv("MINIO_BUCKET_NAME", "green-tracker-minio")
    algorithms_bucket = MinioClient.ALGORITHMS_BUCKET

    data_objects = minio_client.list_object_sizes(data_bucket)
    algorithm_objects = minio_client.list_object_sizes(algorithms_bucket)

    def prefix_stats(objects: list[dict], prefix: str) -> tuple[int, int]:
        matched = [obj for obj in objects if obj["name"].startswith(prefix)]
        return len(matched), sum(obj["size"] for obj in matched)

    per_user = []
    for row in overview["per_user"]:
        object_count, byte_count = prefix_stats(
            data_objects, f"user_{row['user_id']}/"
        )
        per_user.append({
            **row,
            "minio_objects": object_count,
            "minio_bytes": byte_count,
        })

    per_algorithm = []
    for algorithm in db.query(Algorithm).all():
        object_count, byte_count = prefix_stats(
            algorithm_objects, f"{algorithm.uuid}/"
        )
        per_algorithm.append({
            "id": str(algorithm.id),
            "uuid": algorithm.uuid,
            "name": algorithm.name,
            "author_name": algorithm.author_name,
            "minio_objects": object_count,
            "minio_bytes": byte_count,
        })

    data_objects_count, data_bytes = prefix_stats(data_objects, "")
    algorithm_objects_count, algorithm_bytes = prefix_stats(algorithm_objects, "")

    return {
        "generated_at": overview["generated_at"],
        "business": overview["business"],
        "users": overview["users"],
        "minio": {
            "data_bucket": data_bucket,
            "algorithms_bucket": algorithms_bucket,
            "data_objects": data_objects_count,
            "data_bytes": data_bytes,
            "algorithms_objects": algorithm_objects_count,
            "algorithms_bytes": algorithm_bytes,
            "total_objects": data_objects_count + algorithm_objects_count,
            "total_bytes": data_bytes + algorithm_bytes,
        },
        "per_user": per_user,
        "per_algorithm": per_algorithm,
    }
