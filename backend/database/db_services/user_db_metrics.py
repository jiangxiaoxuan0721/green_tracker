"""
用户数据库实时指标采集

`user_databases` 表里的 storage_size_mb / table_count / record_count 三个列从未被写入，
管理端如果直接回传就会得到一堆 "-"。这里改为在用户库会话内实时采集：

- storage_size_bytes：pg_database_size(current_database())
- table_count：public schema 下的基础表数量
- record_count：public schema 下所有基础表的 COUNT(*) 之和

采集失败时返回 None 并带上 metrics_error，由前端展示具体原因，而不是留空。
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

logger = logging.getLogger(__name__)

# 单条统计语句超时，避免大表 COUNT(*) 拖垮管理端接口
STATEMENT_TIMEOUT_MS = 5000

# 管理端指标缓存时间：避免每次打开页面都对所有用户库做全表 COUNT(*)
CACHE_TTL_SECONDS = 60

TABLES_SQL = (
    "SELECT table_name FROM information_schema.tables "
    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
    "ORDER BY table_name"
)

_METRICS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def _quote_ident(name: str) -> str:
    """安全拼接标识符"""
    return '"' + str(name).replace('"', '""') + '"'


def _scalar(session: Session, sql: str, params: Optional[Dict[str, Any]] = None) -> Optional[Any]:
    """在 SAVEPOINT 内执行标量查询，失败返回 None，不影响外层事务"""
    try:
        with session.begin_nested():
            return session.execute(text(sql), params or {}).scalar()
    except Exception as exc:  # noqa: BLE001 - 采集失败不应中断整个接口
        logger.warning("用户库指标采集失败: %s | SQL=%s", exc, sql)
        return None


def _rows(session: Session, sql: str, params: Optional[Dict[str, Any]] = None) -> Optional[List[Any]]:
    """在 SAVEPOINT 内执行多行查询；失败返回 None 以便与「空结果」区分"""
    try:
        with session.begin_nested():
            return list(session.execute(text(sql), params or {}).fetchall())
    except Exception as exc:  # noqa: BLE001
        logger.warning("用户库指标采集失败: %s | SQL=%s", exc, sql)
        return None


def _execute(session: Session, sql: str, params: Optional[Dict[str, Any]] = None) -> None:
    """执行不返回行的语句（如 SET），不能用 scalar() 读取结果"""
    try:
        with session.begin_nested():
            session.execute(text(sql), params or {})
    except Exception as exc:  # noqa: BLE001
        logger.warning("用户库指标采集失败: %s | SQL=%s", exc, sql)


def collect_user_db_metrics(session: Session) -> Dict[str, Any]:
    """在已打开的用户库会话内采集实时指标"""
    metrics: Dict[str, Any] = {
        "storage_size_bytes": None,
        "storage_size_mb": None,
        "table_count": None,
        "record_count": None,
        "metrics_error": None,
        "metrics_collected_at": datetime.now(timezone.utc),
    }
    errors: List[str] = []

    _execute(session, f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")

    size = _scalar(session, "SELECT pg_database_size(current_database())")
    if size is None:
        errors.append("库大小采集失败")
    else:
        metrics["storage_size_bytes"] = int(size)
        metrics["storage_size_mb"] = round(int(size) / 1024 / 1024, 2)

    rows = _rows(session, TABLES_SQL)
    if rows is None:
        errors.append("表清单采集失败")
    else:
        tables = [row[0] for row in rows]
        metrics["table_count"] = len(tables)

        total = 0
        failed_tables: List[str] = []
        for name in tables:
            count = _scalar(session, f'SELECT COUNT(*) FROM "public".{_quote_ident(name)}')
            if count is None:
                failed_tables.append(str(name))
                continue
            total += int(count)

        if failed_tables:
            errors.append(f"{len(failed_tables)} 张表记录数采集失败：{'、'.join(failed_tables[:5])}")
        else:
            metrics["record_count"] = total

    if errors:
        metrics["metrics_error"] = "；".join(errors)

    return metrics


def _empty_metrics(error: Optional[str] = None) -> Dict[str, Any]:
    return {
        "storage_size_bytes": None,
        "storage_size_mb": None,
        "table_count": None,
        "record_count": None,
        "metrics_error": error,
        "metrics_collected_at": datetime.now(timezone.utc),
    }


def _build_user_db_url(db_info: Dict[str, Any]) -> str:
    """按元数据库记录拼接用户库连接串（与 user_db_manager 保持一致的配置来源）"""
    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "")
    if os.getenv("USE_UNIX_SOCKET", "false").lower() == "true":
        return f"postgresql://{user}@/{db_info['database_name']}"
    return (
        f"postgresql://{user}:{password}@"
        f"{db_info['database_host']}:{db_info['database_port']}/{db_info['database_name']}"
    )


def collect_metrics_for_user(user_id: str, use_cache: bool = True) -> Dict[str, Any]:
    """
    采集指定用户库的实时指标。

    刻意不走 user_db_manager 的常驻连接池：管理端会把所有用户库都连一遍，
    用池会为每个用户库常驻 pool_size 个连接，在内存紧张的机器上很容易被 OOM 杀掉。
    这里用 NullPool 短连接，用完立即 dispose，并做 60 秒缓存。
    """
    key = str(user_id)
    if use_cache:
        cached = _METRICS_CACHE.get(key)
        if cached and (time.monotonic() - cached[0]) < CACHE_TTL_SECONDS:
            return dict(cached[1])

    from database.main_db import SessionLocal
    from database.db_models.meta_model import UserDatabase

    engine = None
    session: Optional[Session] = None
    try:
        with SessionLocal() as meta_db:
            record = (
                meta_db.query(UserDatabase)
                .filter(UserDatabase.user_id == key, UserDatabase.is_active == True)  # noqa: E712
                .first()
            )
        if not record:
            return _empty_metrics("未找到活跃的用户数据库配置")

        engine = create_engine(
            _build_user_db_url(
                {
                    "database_name": record.database_name,
                    "database_host": record.database_host,
                    "database_port": record.database_port,
                }
            ),
            poolclass=NullPool,
            pool_pre_ping=True,
            connect_args={"connect_timeout": 5},
        )
        session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
        metrics = collect_user_db_metrics(session)
    except Exception as exc:  # noqa: BLE001
        logger.warning("用户库 %s 指标采集失败: %s", key, exc)
        metrics = _empty_metrics(f"无法连接用户数据库：{exc}")
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        if engine is not None:
            try:
                engine.dispose()
            except Exception:  # noqa: BLE001
                pass

    if metrics.get("metrics_error") is None:
        _METRICS_CACHE[key] = (time.monotonic(), dict(metrics))
    return metrics
