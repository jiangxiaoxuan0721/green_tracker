"""
一次性修复脚本：把所有用户库中 mqtt_secret 非空、但尚未注册进 broker passwd
的设备重新注册，并热重载 Mosquitto。

背景：mosquitto_manager 的 passwd 路径曾指向错误目录（mqtt/mosquitto/config），
2026-09-30 之后新建设备的 MQTT 凭证从未写入 broker 实际挂载的 passwd 文件，
导致这些设备连接 MQTT 时被 Not authorised 拒绝。本脚本按数据库现存凭证补注册。

用法：python3 scripts_fix_mqtt_users.py [--dry-run]
"""
import sys

sys.path.insert(0, '.')

from sqlalchemy import text as sql_text

from database.main_db import SessionLocal
from database.db_models.meta_model import UserDatabase
from database.user_db_manager import db_manager

# mqtt/__init__.py 会拉起整套路由（循环导入），这里只按文件路径加载单模块
import importlib.util
from pathlib import Path as _P

_spec = importlib.util.spec_from_file_location(
    "mosquitto_manager", _P(__file__).parent / "mqtt" / "mosquitto_manager.py"
)
_mm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mm)
register_device = _mm.register_device
_reload_broker = _mm._reload_broker
_PASSWD_HOST_PATH = _mm._PASSWD_HOST_PATH

dry_run = '--dry-run' in sys.argv

# broker passwd 现有用户
current_users = set()
with open(_PASSWD_HOST_PATH) as f:
    for line in f:
        if ':' in line:
            current_users.add(line.split(':', 1)[0].strip())
print(f"broker passwd 现有用户 {len(current_users)} 个（含 admin）")
print(f"passwd 路径: {_PASSWD_HOST_PATH}")
print('-' * 70)

meta_db = SessionLocal()
records = meta_db.query(UserDatabase).filter(UserDatabase.is_active == True).all()  # noqa: E712

fixed, skipped, errors = [], [], []

for rec in records:
    try:
        with db_manager.get_engine(rec.user_id).connect() as db:
            rows = db.execute(sql_text(
                "SELECT id, name, mqtt_secret FROM devices"
            )).fetchall()
        for device_id, name, secret in rows:
            if device_id in current_users:
                continue  # 已注册，跳过
            if not secret:
                skipped.append((rec.user_id, device_id, name, 'mqtt_secret 为空（凭证未配置）'))
                continue
            if dry_run:
                fixed.append((rec.user_id, device_id, name, 'DRY-RUN'))
                continue
            ok = register_device(device_id, secret)
            if ok:
                current_users.add(device_id)
                fixed.append((rec.user_id, device_id, name, '已注册'))
            else:
                errors.append((rec.user_id, device_id, name))
    except Exception as e:
        errors.append((rec.user_id, '-', f'库查询失败: {e}'))

meta_db.close()

print(f"\n补注册成功 {len(fixed)} 台:")
for user_id, device_id, name, note in fixed:
    print(f"  [{user_id[:8]}] {device_id}  {name}  {note}")
if skipped:
    print(f"\n跳过 {len(skipped)} 台:")
    for user_id, device_id, name, reason in skipped:
        print(f"  [{user_id[:8]}] {device_id}  {name}  ({reason})")
if errors:
    print(f"\n失败 {len(errors)} 台:")
    for user_id, device_id, name in errors:
        print(f"  [{user_id[:8]}] {device_id}  {name}")

if not dry_run and fixed:
    print("\n发送 HUP 热重载...")
    print("重载结果:", _reload_broker())
