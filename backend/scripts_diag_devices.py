"""
只读诊断脚本：对比所有用户库 devices 表与 broker passwd 的差异。
输出每台设备的归属用户、创建时间、最后在线时间，并标注是否已注册到 broker。
"""
import sys
sys.path.insert(0, '.')

from datetime import datetime
from sqlalchemy import text as sql_text
from database.main_db import SessionLocal
from database.db_models.meta_model import UserDatabase
from database.user_db_manager import db_manager

# broker passwd 中已有的用户（MQTT 用户名 = 设备 ID）
PASSWD_USERS = {'admin', 'd6fc209d-c2bf-49a2-be9e-75c048f68745', 'a2a2986e-2d11-461c-b911-18f25fcf8149'}

meta_db = SessionLocal()
records = meta_db.query(UserDatabase).filter(UserDatabase.is_active == True).all()  # noqa: E712

print(f"{'用户库':<38} {'设备ID(前12)':<14} {'创建时间':<20} {'最后在线':<20} {'在passwd?'}")
print('-' * 100)

for rec in records:
    try:
        db = db_manager.get_engine(rec.user_id).connect()
        rows = db.execute(sql_text(
            "SELECT id, name, created_at, last_seen_at, is_active FROM devices ORDER BY created_at"
        )).fetchall()
        for r in rows:
            device_id, name, created_at, last_seen_at, is_active = r
            marked = 'YES' if device_id in PASSWD_USERS else '*** 缺失 ***'
            cs = created_at.strftime('%m-%d %H:%M') if created_at else '-'
            ls = last_seen_at.strftime('%m-%d %H:%M') if last_seen_at else '-'
            print(f"{rec.user_id[:34]:<36} {device_id[:12]:<14} {cs:<20} {ls:<20} {marked}  {name}")
        db.close()
    except Exception as e:
        print(f"{rec.user_id}: 查询失败 {e}")

meta_db.close()
