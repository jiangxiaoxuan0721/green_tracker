"""
观察脚本：用某台设备的凭证订阅 green-tracker/# 30 秒，
确认设备心跳是否真的通过 MQTT broker 传输。
"""
import sys

sys.path.insert(0, '.')

import subprocess

from sqlalchemy import text as sql_text

from database.main_db import SessionLocal
from database.db_models.meta_model import UserDatabase
from database.user_db_manager import db_manager

TARGET_PREFIX = sys.argv[1] if len(sys.argv) > 1 else 'af01c85b'  # 默认观察梁铭杰设备

meta_db = SessionLocal()
records = meta_db.query(UserDatabase).filter(UserDatabase.is_active == True).all()  # noqa: E712

secret = None
target_id = None
for rec in records:
    with db_manager.get_engine(rec.user_id).connect() as db:
        rows = db.execute(sql_text("SELECT id, mqtt_secret FROM devices")).fetchall()
    for did, s in rows:
        if str(did).startswith(TARGET_PREFIX):
            secret = s
            target_id = str(did)
            print(f"观察对象: {did} (用户 {rec.user_id[:8]})")
meta_db.close()

if not secret:
    print("未找到目标设备")
    sys.exit(1)

result = subprocess.run(
    [
        "docker", "run", "--rm", "--network", "host",
        "eclipse-mosquitto:2.0",
        "mosquitto_sub", "-h", "127.0.0.1", "-p", "1883",
        "-u", target_id, "-P", secret,
        "-t", f"green-tracker/device/{target_id}/#", "-v", "-W", "30",
    ],
    capture_output=True, text=True, timeout=45,
)
print(f"30 秒内收到的 MQTT 消息:")
if result.stderr.strip():
    print(f"stderr: {result.stderr.strip()[:300]}")
if result.returncode != 0:
    print(f"returncode: {result.returncode}")
lines = [l for l in result.stdout.strip().splitlines() if l]
print(f"共 {len(lines)} 条，前 10 条:")
for l in lines[:10]:
    print(" ", l[:120])
if not lines:
    print("  （无 —— 该设备没有通过 MQTT 发送任何消息）")
