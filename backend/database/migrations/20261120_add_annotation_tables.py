"""
迁移：为存量用户库与模板库补齐数据标注模块的表

背景：
    数据标注工作台新增 6 张表：
    annotation_tag_groups / annotation_tags / annotation_jobs /
    annotation_bundles / annotations / ai_preprocess_tasks

用法：
    cd backend && python database/migrations/20261120_add_annotation_tables.py
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

# 本文件位于 backend/database/migrations/，向上三级才是 backend 目录
project_root = Path(__file__).parent.parent.parent.parent
load_dotenv(os.path.join(project_root, '.env'))

# 直接执行时 sys.path[0] 是 migrations 目录，补上 backend 目录保证 database 包可导入
sys.path.insert(0, str(project_root / 'backend'))

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_USER = os.getenv("DB_USER", "green_tracker")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
TEMPLATE_DB_NAME = os.getenv("TEMPLATE_DB_NAME", "green_tracker_template")

TABLES = [
    ('AnnotationTagGroup', 'annotation_tag_groups'),
    ('AnnotationTag', 'annotation_tags'),
    ('AnnotationJob', 'annotation_jobs'),
    ('AnnotationBundle', 'annotation_bundles'),
    ('Annotation', 'annotations'),
    ('AiPreprocessTask', 'ai_preprocess_tasks'),
]


def _ensure_tables(db_name: str, host: str, port: str) -> str:
    """逐表补建（已存在则跳过），返回执行摘要"""
    url = f"postgresql://{DB_USER}:{DB_PASSWORD}@{host}:{port}/{db_name}"
    engine = create_engine(url)
    try:
        import database.db_models.user_models as m
        results = []
        for cls_name, table_name in TABLES:
            table_cls = getattr(m, cls_name)
            table_cls.__table__.create(bind=engine, checkfirst=True)
            results.append(table_name)
        return f'created/ensured: {", ".join(results)}'
    except Exception as e:
        return f'error: {e}'
    finally:
        engine.dispose()


def main() -> None:
    print(f"[模板库] {TEMPLATE_DB_NAME}: {_ensure_tables(TEMPLATE_DB_NAME, DB_HOST, DB_PORT)}")

    from database.main_db import SessionLocal
    from database.db_models.meta_model import UserDatabase

    with SessionLocal() as meta_db:
        records = meta_db.query(UserDatabase).filter(
            UserDatabase.is_active == True  # noqa: E712
        ).all()
        targets = [
            (r.database_name, r.database_host or DB_HOST, r.database_port or DB_PORT)
            for r in records
        ]

    for name, host, port in targets:
        print(f"[用户库] {name}: {_ensure_tables(name, host, port)}")

    print(f"处理完成，共 {len(targets) + 1} 个库")


if __name__ == "__main__":
    main()
