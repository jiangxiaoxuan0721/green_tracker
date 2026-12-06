"""
迁移：在元数据库新增算法边缘部署包表 algorithm_edge_packages

背景：
    边缘部署链路（任务书 A）：成员 B 打包上传「架构 × 精度」zip，
    平台存 MinIO + 元数据库记录，通过 manifest 下发给边缘设备（成员 C）。
    表位于元数据库（algorithms 同库），与 20261120 迁移脚本（用户模板库）不同。

唯一约束：(algorithm_id, arch, precision) —— 同算法同架构同精度只保留一条。

用法：
    cd backend && python database/migrations/20261210_add_edge_packages.py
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
# ★ 与 20261120 迁移的不同点：本表在元数据库，不在用户模板库
META_DB_NAME = os.getenv("META_DB_NAME", "green_tracker_meta")


def main() -> None:
    url = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{META_DB_NAME}"
    engine = create_engine(url)
    try:
        from database.db_models.meta_model import AlgorithmEdgePackage

        AlgorithmEdgePackage.__table__.create(bind=engine, checkfirst=True)
        print(f"[元数据库] {META_DB_NAME}: ensured algorithm_edge_packages")
    except Exception as e:
        print(f"[元数据库] {META_DB_NAME}: error: {e}")
        sys.exit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
