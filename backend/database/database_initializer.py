"""
数据库初始化器
统一的数据库初始化逻辑，包括元数据库和模板数据库的初始化
"""

import psycopg2
import os
from dotenv import load_dotenv
from pathlib import Path
import logging
from typing import Optional, Dict, Any

# 加载环境变量
project_root = Path(__file__).parent.parent.parent
load_dotenv(os.path.join(project_root, '.env'))

# 数据库配置
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_USER = os.getenv("DB_USER", "green_tracker")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_SUPERUSER = os.getenv("DB_SUPERUSER", "postgres")
DB_SUPERPASSWORD = os.getenv("DB_SUPERPASSWORD", "")

# 数据库名称配置
META_DB_NAME = os.getenv("META_DB_NAME", "green_tracker_meta")
TEMPLATE_DB_NAME = os.getenv("TEMPLATE_DB_NAME", "green_tracker_template")
USER_DB_PREFIX = os.getenv("USER_DB_PREFIX", "green_tracker_user_")

# 管理员账号初始化配置
ADMIN_BOOTSTRAP = os.getenv("ADMIN_BOOTSTRAP", "true").strip().lower() in ("1", "true", "yes", "on")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "123456")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")

logger = logging.getLogger(__name__)


class DatabaseInitializer:
    """数据库初始化器类"""

    @staticmethod
    def get_admin_connection():
        """
        获取管理员连接（用于创建数据库）
        优先使用超级用户，如果失败则使用普通用户

        Returns:
            psycopg2.connection: 数据库连接对象

        Raises:
            Exception: 连接失败时抛出异常
        """
        # 方式1: 使用普通用户 + TCP（因为 green_tracker 用户有 CREATE DATABASE 权限）
        try:
            conn = psycopg2.connect(
                f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/postgres",
                connect_timeout=3
            )
            logger.info("Connected using green_tracker user via TCP")
            return conn
        except Exception as e:
            logger.warning(f"green_tracker user connection failed: {e}")

        # 方式2: 使用超级用户 + TCP
        try:
            conn = psycopg2.connect(
                f"postgresql://{DB_SUPERUSER}:{DB_SUPERPASSWORD}@{DB_HOST}:{DB_PORT}/postgres",
                connect_timeout=3
            )
            logger.info("Connected using superuser via TCP")
            return conn
        except Exception as e:
            logger.warning(f"Superuser connection failed: {e}")

        logger.error(f"Failed to connect to database")
        raise Exception(f"无法连接到数据库")

    @staticmethod
    def init_meta_database():
        """
        初始化元数据库（green_tracker_meta）
        包含用户管理、用户数据库映射、Schema版本等元数据表

        Returns:
            dict: 初始化结果

        Raises:
            Exception: 初始化失败时抛出异常
        """
        logger.info("Initializing meta database...")

        conn = None
        try:
            # 1. 连接到 postgres 数据库
            conn = DatabaseInitializer.get_admin_connection()
            conn.autocommit = True

            with conn.cursor() as cursor:
                # 2. 检查并创建元数据库
                cursor.execute(f"SELECT 1 FROM pg_database WHERE datname = '{META_DB_NAME}'")
                exists = cursor.fetchone()

                if not exists:
                    logger.info(f"Creating database {META_DB_NAME}...")
                    cursor.execute(f'CREATE DATABASE "{META_DB_NAME}" OWNER {DB_USER}')
                    logger.info(f"Database {META_DB_NAME} created successfully")
                else:
                    logger.info(f"Database {META_DB_NAME} already exists")

                # 3. 授予权限
                cursor.execute(f'GRANT ALL PRIVILEGES ON DATABASE "{META_DB_NAME}" TO {DB_USER}')

            conn.close()

            # 4. 连接到元数据库创建表结构
            from database.main_db import Base, SessionLocal
            from database.db_models.meta_model import User, UserDatabase, SchemaVersion, ApiKey, Feedback, Algorithm, AlgorithmReview

            # 创建所有表（使用 checkfirst=True 避免重复创建）
            with SessionLocal() as db:
                # 检查表是否存在，如果存在则检查是否需要迁移
                from sqlalchemy import inspect
                inspector = inspect(db.bind)
                existing_tables = inspector.get_table_names() if inspector else []

                if not existing_tables:
                    Base.metadata.create_all(bind=db.bind, checkfirst=True)
                    logger.info("Meta tables created successfully")
                else:
                    logger.info(f"Meta tables already exist: {', '.join(existing_tables)}")

                    # 检查并创建 algorithms 表（如果不存在）
                    if 'algorithms' not in existing_tables:
                        logger.info("Creating algorithms table...")
                        Algorithm.__table__.create(bind=db.bind, checkfirst=True)
                        logger.info("Algorithms table created successfully")

                    # 检查并创建 algorithm_reviews 表（如果不存在）
                    if 'algorithm_reviews' not in existing_tables:
                        logger.info("Creating algorithm_reviews table...")
                        AlgorithmReview.__table__.create(bind=db.bind, checkfirst=True)
                        logger.info("Algorithm_reviews table created successfully")

                    # 迁移：为已存在的 api_keys 表补充 device_ids 列（设备控制权限使用）
                    if 'api_keys' in existing_tables and inspector:
                        from sqlalchemy import text as sa_text

                        api_key_columns = {col['name'] for col in inspector.get_columns('api_keys') or []}
                        if 'device_ids' not in api_key_columns:
                            logger.info("Migrating api_keys table: adding device_ids column...")
                            with db.bind.connect() as migration_conn:
                                migration_conn.execute(sa_text(
                                    "ALTER TABLE api_keys ADD COLUMN device_ids TEXT DEFAULT '[]'"
                                ))
                                migration_conn.commit()
                            logger.info("Added device_ids column to api_keys table")

                    # 检查 users 表是否需要迁移（添加缺失的字段）
                    if 'users' in existing_tables and inspector:
                        users_columns = {col['name'] for col in inspector.get_columns('users') or []}
                        required_columns = {
                            'userid', 'username', 'email', 'password_hash', 'status', 'role',
                            'subscription_plan', 'storage_quota_gb', 'storage_used_gb',
                            'max_databases', 'settings', 'last_login_at', 'created_at', 'updated_at',
                            'email_verified', 'verification_code', 'verification_code_expires_at'
                        }

                        missing_columns = required_columns - users_columns
                        if missing_columns:
                            logger.warning(f"Users table is missing columns: {', '.join(missing_columns)}")
                            logger.info("Migrating users table...")

                            # 使用原生 SQL 添加缺失的字段
                            conn = psycopg2.connect(
                                f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{META_DB_NAME}"
                            )
                            conn.autocommit = True
                            with conn.cursor() as cursor:
                                # 添加缺失的字段
                                if 'status' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'")
                                if 'role' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'user'")
                                if 'subscription_plan' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN subscription_plan VARCHAR(20) NOT NULL DEFAULT 'basic'")
                                if 'storage_quota_gb' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN storage_quota_gb INTEGER NOT NULL DEFAULT 10")
                                if 'storage_used_gb' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN storage_used_gb INTEGER NOT NULL DEFAULT 0")
                                if 'max_databases' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN max_databases INTEGER NOT NULL DEFAULT 1")
                                if 'settings' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN settings TEXT NOT NULL DEFAULT '{}'")
                                if 'last_login_at' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN last_login_at TIMESTAMP WITH TIME ZONE")
                                if 'email_verified' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT FALSE")
                                if 'verification_code' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN verification_code VARCHAR(6)")
                                if 'verification_code_expires_at' in missing_columns:
                                    cursor.execute("ALTER TABLE users ADD COLUMN verification_code_expires_at TIMESTAMP WITH TIME ZONE")

                                # 创建缺失的索引
                                cursor.execute("CREATE INDEX IF NOT EXISTS ix_users_email ON users(email)")
                                cursor.execute("CREATE INDEX IF NOT EXISTS ix_users_status ON users(status)")
                                cursor.execute("CREATE INDEX IF NOT EXISTS ix_users_subscription ON users(subscription_plan)")
                                cursor.execute("CREATE INDEX IF NOT EXISTS ix_users_role ON users(role)")

                                logger.info("Users table migration completed")
                            conn.close()

                # 4.1 幂等初始化管理员账号（失败不阻断服务启动）
                if ADMIN_BOOTSTRAP:
                    try:
                        from database.db_services.user_service import ensure_admin_user

                        _, action = ensure_admin_user(
                            db,
                            username=ADMIN_USERNAME,
                            password=ADMIN_PASSWORD,
                            email=ADMIN_EMAIL or None,
                        )
                        logger.info(
                            f"Admin account ready: {ADMIN_USERNAME} ({action})"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to ensure admin account: {e}")
                else:
                    logger.info("Admin bootstrap disabled by ADMIN_BOOTSTRAP")

                # 5. 验证表是否创建
                user_count = db.query(User).count()
                db_count = db.query(UserDatabase).count()
                version_count = db.query(SchemaVersion).count()

                logger.info(f"Meta database verified: {user_count} users, {db_count} databases, {version_count} versions")

            return {
                "status": "success",
                "database": META_DB_NAME,
                "message": "Meta database initialized successfully"
            }

        except Exception as e:
            logger.error(f"Failed to initialize meta database: {e}")
            if conn:
                conn.close()
            raise

    @staticmethod
    def init_template_database():
        """
        初始化模板数据库（green_tracker_template）
        模板数据库用于快速创建新用户的数据库
        包含所有用户表的预定义结构

        Returns:
            dict: 初始化结果

        Raises:
            Exception: 初始化失败时抛出异常
        """
        logger.info("Initializing template database...")

        conn = None

        try:
            # 1. 连接到 postgres 数据库
            conn = DatabaseInitializer.get_admin_connection()
            conn.autocommit = True

            with conn.cursor() as cursor:
                # 2. 检查模板数据库是否存在
                cursor.execute(f"SELECT 1 FROM pg_database WHERE datname = '{TEMPLATE_DB_NAME}'")
                exists = cursor.fetchone()

                # 3. 如果存在，先删除
                if exists:
                    logger.info(f"Template database {TEMPLATE_DB_NAME} exists, dropping it...")
                    cursor.execute(f'DROP DATABASE IF EXISTS "{TEMPLATE_DB_NAME}"')

                # 4. 创建新的模板数据库
                logger.info(f"Creating template database {TEMPLATE_DB_NAME}...")
                cursor.execute(f'CREATE DATABASE "{TEMPLATE_DB_NAME}" OWNER {DB_USER}')
                logger.info(f"Template database {TEMPLATE_DB_NAME} created successfully")

                # 5. 授予权限
                cursor.execute(f'GRANT ALL PRIVILEGES ON DATABASE "{TEMPLATE_DB_NAME}" TO {DB_USER}')

            conn.close()

            # 6. 连接到模板数据库创建表结构
            from sqlalchemy import create_engine, text

            # 创建引擎
            template_engine = create_engine(
                f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEMPLATE_DB_NAME}"
            )

            # 7. 先启用 PostGIS 扩展（必须在创建表之前）
            with template_engine.connect() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_topology"))
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\""))
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
                conn.commit()
                logger.info("PostGIS extensions enabled in template database")

            # 8. 使用 SQLAlchemy 创建所有表（但不检查索引是否存在）
            from database.db_models.user_models import (
                Field, Device, CollectionSession,
                RawData, RawDataTag, CropObject, SystemLog,
                DeviceCommand, DeviceKeyBinding, DataProcessing,
                AnnotationTagGroup, AnnotationTag, AnnotationJob,
                AnnotationBundle, Annotation, AiPreprocessTask, AutoTagTask
            )
            from sqlalchemy import inspect

            # 检查已存在的表
            inspector = inspect(template_engine)
            existing_tables = inspector.get_table_names()

            # 逐个创建表，如果创建失败（如索引已存在），跳过并继续
            for table_class, table_name in [
                (Field, 'fields'),
                (Device, 'devices'),
                (CollectionSession, 'collection_sessions'),
                (RawData, 'raw_data'),
                (CropObject, 'crop_objects'),
                (SystemLog, 'system_logs'),
                (DeviceCommand, 'device_commands'),
                (DeviceKeyBinding, 'device_key_bindings'),
                # RawData.processing 关联该表，缺表会让「删除采集任务」的级联加载直接失败
                (DataProcessing, 'data_processing'),
                # 数据标注模块（标签组/标签/工作/数据包/标注/AI预处理任务/算法打标任务）
                (AnnotationTagGroup, 'annotation_tag_groups'),
                (AnnotationTag, 'annotation_tags'),
                (AnnotationJob, 'annotation_jobs'),
                (AnnotationBundle, 'annotation_bundles'),
                (Annotation, 'annotations'),
                (AiPreprocessTask, 'ai_preprocess_tasks'),
                (AutoTagTask, 'auto_tag_tasks'),
                # 依赖 annotation_tags / annotation_tag_groups 的外键，必须排在这两张表之后
                (RawDataTag, 'raw_data_tags'),
            ]:
                if table_name not in existing_tables:
                    try:
                        table_class.__table__.create(bind=template_engine, checkfirst=True)
                        logger.info(f"Created table: {table_name}")
                    except Exception as e:
                        logger.warning(f"Failed to create table {table_name}: {e}")
                else:
                    logger.info(f"Table {table_name} already exists, skipping")

            # 迁移：为已存在的 devices 表添加 mqtt_secret 列
            if 'devices' in existing_tables and inspector:
                devices_columns = {col['name'] for col in inspector.get_columns('devices') or []}
                if 'mqtt_secret' not in devices_columns:
                    logger.info("Migrating devices table: adding mqtt_secret column...")
                    with template_engine.connect() as migration_conn:
                        migration_conn.execute(text(
                            "ALTER TABLE devices ADD COLUMN mqtt_secret VARCHAR(64)"
                        ))
                        migration_conn.commit()
                    logger.info("Added mqtt_secret column to devices table")

            logger.info("Template tables created successfully")

            template_engine.dispose()

            return {
                "status": "success",
                "database": TEMPLATE_DB_NAME,
                "message": "Template database initialized successfully"
            }

        except Exception as e:
            logger.error(f"Failed to initialize template database: {e}")
            if conn:
                conn.close()
            raise

    @staticmethod
    def migrate_user_databases():
        """
        为所有已存在的用户数据库执行迁移（如添加 mqtt_secret 列）
        读取 meta 数据库中的 user_dbs 表，逐一迁移
        """
        logger.info("Migrating user databases...")

        try:
            from database.main_db import SessionLocal
            from database.db_models.meta_model import UserDatabase
            from sqlalchemy import create_engine, inspect, text
            from sqlalchemy.exc import ProgrammingError

            # 1. 获取所有用户数据库信息
            with SessionLocal() as db:
                user_dbs = db.query(UserDatabase).all()
                logger.info(f"Found {len(user_dbs)} user database(s) to migrate")

                for user_db in user_dbs:
                    db_name = user_db.database_name
                    engine = create_engine(
                        f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{db_name}"
                    )
                    try:
                        inspector = inspect(engine)
                        existing_tables = inspector.get_table_names() or []

                        if 'devices' in existing_tables:
                            columns = {col['name'] for col in inspector.get_columns('devices') or []}
                            if 'mqtt_secret' not in columns:
                                logger.info(f"[{db_name}] Adding mqtt_secret column...")
                                with engine.connect() as conn:
                                    conn.execute(text("ALTER TABLE devices ADD COLUMN mqtt_secret VARCHAR(64)"))
                                    conn.commit()
                                logger.info(f"[{db_name}] mqtt_secret column added")

                        # 迁移：为已有用户数据库创建 system_logs 表
                        if 'system_logs' not in existing_tables:
                            logger.info(f"[{db_name}] Creating system_logs table...")
                            from database.db_models.user_models import SystemLog
                            SystemLog.__table__.create(bind=engine, checkfirst=True)
                            logger.info(f"[{db_name}] system_logs table created")

                        # 迁移：为已有用户数据库创建 device_commands 表（设备控制指令）
                        if 'device_commands' not in existing_tables:
                            logger.info(f"[{db_name}] Creating device_commands table...")
                            from database.db_models.user_models import DeviceCommand
                            DeviceCommand.__table__.create(bind=engine, checkfirst=True)
                            logger.info(f"[{db_name}] device_commands table created")

                        # 迁移：为已有用户数据库创建 device_key_bindings 表（设备 ↔ 密钥上报关联）
                        # 缺失时设备签到写关联失败，控制台会一直提示「设备尚未上报所使用的API密钥」
                        if 'device_key_bindings' not in existing_tables:
                            logger.info(f"[{db_name}] Creating device_key_bindings table...")
                            from database.db_models.user_models import DeviceKeyBinding
                            DeviceKeyBinding.__table__.create(bind=engine, checkfirst=True)
                            logger.info(f"[{db_name}] device_key_bindings table created")

                        # 迁移：为已有用户数据库创建 data_processing 表（原始数据处理记录）
                        # 缺失时删除采集任务会因 ORM 级联加载该表而报 UndefinedTable
                        if 'data_processing' not in existing_tables:
                            logger.info(f"[{db_name}] Creating data_processing table...")
                            from database.db_models.user_models import DataProcessing
                            DataProcessing.__table__.create(bind=engine, checkfirst=True)
                            logger.info(f"[{db_name}] data_processing table created")

                        # 迁移：为已有用户数据库创建数据标注模块的表
                        from database.db_models.user_models import (
                            AnnotationTagGroup, AnnotationTag, AnnotationJob,
                            AnnotationBundle, Annotation, AiPreprocessTask
                        )
                        for table_class, table_name in [
                            (AnnotationTagGroup, 'annotation_tag_groups'),
                            (AnnotationTag, 'annotation_tags'),
                            (AnnotationJob, 'annotation_jobs'),
                            (AnnotationBundle, 'annotation_bundles'),
                            (Annotation, 'annotations'),
                            (AiPreprocessTask, 'ai_preprocess_tasks')
                        ]:
                            if table_name not in existing_tables:
                                logger.info(f"[{db_name}] Creating {table_name} table...")
                                table_class.__table__.create(bind=engine, checkfirst=True)
                                logger.info(f"[{db_name}] {table_name} table created")
                    except ProgrammingError as pe:
                        logger.warning(f"[{db_name}] Migration skipped (DB may not exist): {pe}")
                    finally:
                        engine.dispose()

            logger.info("User database migration completed")

        except Exception as e:
            logger.error(f"Failed to migrate user databases: {e}")
            raise

    @staticmethod
    def verify_database(db_name: Optional[str] = None) -> Dict[str, Any]:
        """
        验证数据库是否正常工作

        Args:
            db_name: 数据库名称（可选，默认验证元数据库）

        Returns:
            dict: 验证结果

        Raises:
            Exception: 验证失败时抛出异常
        """
        logger.info(f"Verifying database: {db_name or META_DB_NAME}")

        try:
            # 连接到数据库
            conn = psycopg2.connect(
                f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{db_name or META_DB_NAME}",
                connect_timeout=5
            )

            with conn.cursor() as cursor:
                # 测试查询
                cursor.execute("SELECT version()")
                result = cursor.fetchone()
                version = result[0] if result and len(result) > 0 else "Unknown"
                logger.info(f"Database version: {version.split(',')[0] if isinstance(version, str) else version}")

                # 检查扩展
                cursor.execute("SELECT extname FROM pg_extension WHERE extname IN ('postgis', 'uuid-ossp', 'pg_trgm')")
                extensions = [row[0] for row in cursor.fetchall()]
                logger.info(f"Installed extensions: {', '.join(extensions)}")

                # 检查表
                cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                tables = [row[0] for row in cursor.fetchall()]
                logger.info(f"Tables: {', '.join(tables)}")

            conn.close()

            return {
                "status": "success",
                "database": db_name or META_DB_NAME,
                "extensions": extensions,
                "tables": tables,
                "message": "Database verified successfully"
            }

        except Exception as e:
            logger.error(f"Failed to verify database: {e}")
            raise


# 便捷函数
def init_meta() -> Dict[str, Any]:
    """初始化元数据库的便捷函数"""
    return DatabaseInitializer.init_meta_database()


def init_template() -> Dict[str, Any]:
    """初始化模板数据库的便捷函数"""
    return DatabaseInitializer.init_template_database()


def verify(db_name: Optional[str] = None) -> Dict[str, Any]:
    """验证数据库的便捷函数"""
    return DatabaseInitializer.verify_database(db_name)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python database_initializer.py <command>")
        print("Commands:")
        print("  init-meta    - Initialize meta database")
        print("  init-template - Initialize template database")
        print("  verify       - Verify database")
        sys.exit(1)

    command = sys.argv[1]

    if command == "init-meta":
        result = init_meta()
        print(f"Success: {result}")
    elif command == "init-template":
        result = init_template()
        print(f"Success: {result}")
    elif command == "verify":
        db_name = sys.argv[2] if len(sys.argv) > 2 else None
        result = verify(db_name)
        print(f"Success: {result}")
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)
