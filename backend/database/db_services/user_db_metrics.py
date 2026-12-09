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
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# 单条统计语句超时，避免大表 COUNT(*) 拖垮管理端接口
STATEMENT_TIMEOUT_MS = 5000

TABLES_SQL = (
    "SELECT table_name FROM information_schema.tables "
    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
    "ORDER BY table_name"
)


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

    _scalar(session, f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")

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


def collect_metrics_for_user(user_id: str) -> Dict[str, Any]:
    """按 user_id 打开用户库会话并采集指标；连接失败时返回带错误信息的空指标"""
    from database.user_db_manager import get_user_db

    session: Optional[Session] = None
    try:
        session = get_user_db(str(user_id))
        return collect_user_db_metrics(session)
    except Exception as exc:  # noqa: BLE001
        logger.warning("用户库 %s 指标采集失败: %s", user_id, exc)
        return {
            "storage_size_bytes": None,
            "storage_size_mb": None,
            "table_count": None,
            "record_count": None,
            "metrics_error": f"无法连接用户数据库：{exc}",
            "metrics_collected_at": datetime.now(timezone.utc),
        }
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
