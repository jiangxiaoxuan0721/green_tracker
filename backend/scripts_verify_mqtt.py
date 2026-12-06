"""
验证脚本：从数据库取设备凭证，实际连接 broker 测试认证是否通过（连上即断开）。
只读数据库，不修改任何状态。
"""
import sys

sys.path.insert(0, '.')

import subprocess

from sqlalchemy import text as sql_text

from database.main_db import SessionLocal
from database.db_models.meta_model import UserDatabase
from database.user_db_manager import db_manager

meta_db = SessionLocal()
records = meta_db.query(UserDatabase).filter(UserDatabase.is_active == True).all()  # noqa: E712

for rec in records:
    with db_manager.get_engine(rec.user_id).connect() as db:
        rows = db.execute(sql_text(
            "SELECT id, name, mqtt_secret FROM devices WHERE mqtt_secret IS NOT NULL"
        )).fetchall()
    for device_id, name, secret in rows:
        result = subprocess.run(
            [
                "docker", "run", "--rm", "--network", "host",
                "eclipse-mosquitto:2.0",
                "mosquitto_pub", "-h", "127.0.0.1", "-p", "1883",
                "-u", device_id, "-P", secret,
                "-t", f"verify/{device_id}", "-m", "ping", "-q", "0",
            ],
            capture_output=True, text=True, timeout=20,
        )
        ok = result.returncode == 0
        print(f"{'PASS' if ok else 'FAIL'}  {device_id}  {name}"
              + ("" if ok else f"  ({result.stderr.strip().splitlines()[-1] if result.stderr.strip() else 'no output'})"))

meta_db.close()
