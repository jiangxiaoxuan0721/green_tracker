"""
迁移：为元数据库 users 表增加 role 字段，并初始化管理员账号

用法：
    cd backend && python database/migrations/20261209_add_user_role.py

说明：
    - role 默认 user，已有账号保持普通用户，除非用户名等于 ADMIN_USERNAME
    - 若 ADMIN_USERNAME 同名用户已存在，只提升为 admin，不覆盖其密码
    - 管理接口依赖该字段进行鉴权
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text

project_root = Path(__file__).parent.parent.parent.parent
load_dotenv(os.path.join(project_root, '.env'))
sys.path.insert(0, str(project_root / 'backend'))

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_USER = os.getenv("DB_USER", "green_tracker")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
META_DB_NAME = os.getenv("META_DB_NAME", "green_tracker_meta")

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "123456")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")


def main() -> None:
    url = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{META_DB_NAME}"
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        users_columns = {col["name"] for col in inspector.get_columns("users") or []}

        with engine.begin() as conn:
            if "role" not in users_columns:
                conn.execute(text(
                    "ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'user'"
                ))
                print(f"[元数据库] {META_DB_NAME}: added users.role")
            else:
                print(f"[元数据库] {META_DB_NAME}: users.role already exists")

            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_role ON users(role)"))

        from database.main_db import SessionLocal
        from database.db_services.user_service import ensure_admin_user

        with SessionLocal() as db:
            user, action = ensure_admin_user(
                db,
                username=ADMIN_USERNAME,
                password=ADMIN_PASSWORD,
                email=ADMIN_EMAIL or None,
            )
            print(
                f"[元数据库] {META_DB_NAME}: admin account "
                f"{user.username} ({action})"
            )
    except Exception as e:
        print(f"[元数据库] {META_DB_NAME}: error: {e}")
        sys.exit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
