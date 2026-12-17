"""
迁移：algorithm_edge_packages 增加 is_deployed 列（云端部署标记）

背景：
    上传语义升级——一个 zip 可内含 N 个精度变体（edge-manifest.json），
    平台拆分入库后自动把「精度最高」的变体标记为云端部署版本。
    is_deployed 每算法至多一条为 true（由服务层 set_deployed 保证）。

用法：
    cd backend && python database/migrations/20261206_add_edge_deployed.py
"""

import os
import sys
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
META_DB_NAME = os.getenv("META_DB_NAME", "green_tracker_meta")


def main() -> None:
    url = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{META_DB_NAME}"
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE algorithm_edge_packages "
                "ADD COLUMN IF NOT EXISTS is_deployed BOOLEAN NOT NULL DEFAULT FALSE"
            ))
        print(f"[元数据库] {META_DB_NAME}: ensured column algorithm_edge_packages.is_deployed")
    except Exception as e:
        print(f"[元数据库] {META_DB_NAME}: error: {e}")
        sys.exit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
