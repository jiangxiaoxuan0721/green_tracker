"""
迁移：数据标签统一存储 + 云端算法打标任务

背景：
    数据管理 / 数据分析开始直接读取 raw_data_tags，一条数据可挂多个标签。
    1. raw_data_tags 增加 tag_id / group_id 两列（关联标签组体系）与部分唯一索引
    2. 新增 auto_tag_tasks 表（云端算法打标任务）
    3. 回填：把存量标注记录（annotations）经数据包主题数据写入 raw_data_tags

用法：
    cd backend && python database/migrations/20261222_add_tag_refs_and_auto_tag_tasks.py

脚本可重复执行：已存在的列、约束、索引与表会跳过，回填按 (raw_data_id, tag_id) 去重。
"""

import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

# 本文件位于 backend/database/migrations/，向上三级才是 backend 目录
project_root = Path(__file__).parent.parent.parent.parent
load_dotenv(os.path.join(project_root, '.env'))

sys.path.insert(0, str(project_root / 'backend'))

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_USER = os.getenv("DB_USER", "green_tracker")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
TEMPLATE_DB_NAME = os.getenv("TEMPLATE_DB_NAME", "green_tracker_template")

NEW_COLUMNS = [
    ('tag_id', 'VARCHAR(36)'),
    ('group_id', 'VARCHAR(36)'),
]

# 约束名与 SQLAlchemy 新建库时的默认命名保持一致
NEW_CONSTRAINTS = [
    ('raw_data_tags_tag_id_fkey', 'tag_id', 'annotation_tags'),
    ('raw_data_tags_group_id_fkey', 'group_id', 'annotation_tag_groups'),
]

BACKFILL_SQL = text("""
    SELECT a.source, a.confidence, a.created_at, a.tag_id, a.group_id,
           b.subject_raw_data_id AS raw_data_id,
           g.name AS tag_category, t.label AS tag_value
    FROM annotations a
    JOIN annotation_bundles b ON b.id = a.bundle_id
    JOIN annotation_tags t ON t.id = a.tag_id
    JOIN annotation_tag_groups g ON g.id = a.group_id
    WHERE b.subject_raw_data_id IS NOT NULL
""")


def _migrate(db_name: str, host: str, port: str) -> str:
    """对单个库执行迁移，返回执行摘要"""
    url = f"postgresql://{DB_USER}:{DB_PASSWORD}@{host}:{port}/{db_name}"
    engine = create_engine(url)
    notes = []
    try:
        with engine.begin() as conn:
            for column, ddl in NEW_COLUMNS:
                conn.execute(text(
                    f"ALTER TABLE raw_data_tags ADD COLUMN IF NOT EXISTS {column} {ddl}"
                ))
            for name, column, ref_table in NEW_CONSTRAINTS:
                # 约束不存在时才创建；已存在时报 duplicate_object，直接忽略
                conn.execute(text(f"""
                    DO $$
                    BEGIN
                        ALTER TABLE raw_data_tags
                            ADD CONSTRAINT {name} FOREIGN KEY ({column})
                            REFERENCES {ref_table}(id) ON DELETE CASCADE;
                    EXCEPTION WHEN duplicate_object THEN NULL;
                    END $$
                """))
        notes.append("columns+constraints")

        import database.db_models.user_models as m
        # 逐个建索引（已存在则跳过）：含 tag_id 的索引与部分唯一索引
        # 「同一条数据上同一个标签只保留一行」，定义取自模型，避免两处不一致
        for idx in m.RawDataTag.__table__.indexes:
            idx.create(bind=engine, checkfirst=True)
        m.AutoTagTask.__table__.create(bind=engine, checkfirst=True)
        # 标注模块的表在更早的迁移中引入；存量库若仍缺失，这里一并补齐
        for cls_name in ('AnnotationTagGroup', 'AnnotationTag'):
            getattr(m, cls_name).__table__.create(bind=engine, checkfirst=True)
        notes.append("index+auto_tag_tasks")

        # 回填存量标注
        backfilled = 0
        with engine.begin() as conn:
            rows = conn.execute(BACKFILL_SQL).fetchall()
            for row in rows:
                inserted = conn.execute(text("""
                    INSERT INTO raw_data_tags
                        (id, raw_data_id, tag_category, tag_value, confidence,
                         source, tag_id, group_id, created_at)
                    VALUES
                        (:id, :raw_data_id, :tag_category, :tag_value, :confidence,
                         :source, :tag_id, :group_id, :created_at)
                    ON CONFLICT (raw_data_id, tag_id) WHERE tag_id IS NOT NULL DO NOTHING
                """), {
                    'id': str(uuid.uuid4()),
                    'raw_data_id': row.raw_data_id,
                    'tag_category': row.tag_category,
                    'tag_value': row.tag_value,
                    'confidence': row.confidence,
                    'source': row.source or 'manual',
                    'tag_id': row.tag_id,
                    'group_id': row.group_id,
                    'created_at': row.created_at,
                })
                backfilled += inserted.rowcount or 0
        notes.append(f"backfilled {backfilled} tags")
        return "; ".join(notes)
    except Exception as e:
        return f"error: {e}"
    finally:
        engine.dispose()


def main() -> None:
    print(f"[模板库] {TEMPLATE_DB_NAME}: {_migrate(TEMPLATE_DB_NAME, DB_HOST, DB_PORT)}")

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
        print(f"[用户库] {name}: {_migrate(name, host, port)}")

    print(f"处理完成，共 {len(targets) + 1} 个库")


if __name__ == "__main__":
    main()
