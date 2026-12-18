"""
算法统一上传 + 边缘部署接口自测脚本。

覆盖：
1. 单一上传入口 POST /api/algorithms/upload：同一 zip 既实例化容器算法，也拆出多精度边缘包并自动部署最高精度
2. manifest：models[] 全量精度、deployed_model 默认最高精度
3. 各精度独立下载，内容与 config.json 正确
4. 手动切换部署版本 PUT /edge/deploy
5. 旧的独立边缘包上传接口 POST /edge/packages 已移除（404）
6. 删除算法级联清理边缘包
7. 推理上报 POST /api/raw-data/{raw_data_id}/inference 正常

用法：cd backend && python3 scripts_edge_selftest.py
要求：后端已在本机 6130 端口运行（uvicorn --reload）。
"""
import io
import json
import sys
import zipfile

sys.path.insert(0, '.')

import requests

from api.routes.auth import create_access_token
from database.main_db import SessionLocal
from database.db_models.meta_model import User

BASE = "http://localhost:6130/api"

meta = SessionLocal()
user = meta.query(User).filter(User.status == "active").first()
meta.close()
if not user:
    print("FAIL 无可用用户")
    sys.exit(1)
token = create_access_token({"sub": str(user.userid)})
headers = {"Authorization": f"Bearer {token}"}
print(f"测试用户: {user.username} ({str(user.userid)[:8]})")

passed, failed = [], []


def check(name: str, ok: bool, detail: str = ""):
    (passed if ok else failed).append(name)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


# ---------- 构造一个同时含容器代码与 3 个精度变体的算法包 ----------
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("algorithm.yaml", "framework: python\nname: selftest\n")
    z.writestr("src/predict.py", "app = None\n")
    z.writestr("edge-manifest.json", json.dumps({
        "arch": "resnet50",
        "classes": ["Tomato___healthy", "Tomato___Late_blight"],
        "class_names_zh": {"Tomato___healthy": "健康"},
        "input": {
            "width": 224, "height": 224, "mean": [0.485, 0.456, 0.406],
            "std": [0.229, 0.224, 0.225], "layout": "NCHW",
            "dtype": "float32", "color": "RGB",
        },
        "variants": [
            {"precision": "fp32", "format": "onnx", "backend": "cpu", "top1": 0.9812},
            {"precision": "fp16", "format": "onnx", "backend": "cpu", "top1": 0.9801},
            {"precision": "int8", "format": "onnx", "backend": "cpu", "top1": 0.9640},
        ],
    }))
    z.writestr("fp32/model.onnx", b"FP32-PAYLOAD-" + bytes(range(256)) * 8)
    z.writestr("fp16/model.onnx", b"FP16-PAYLOAD-" + bytes(range(256)) * 8)
    z.writestr("int8/model.onnx", b"INT8-PAYLOAD-" + bytes(range(256)) * 8)
    z.writestr("int8/quant.json", b'{"scheme": "qdq"}')
package_bytes = buf.getvalue()

# ---------- 1. 统一上传 ----------
r = requests.post(
    f"{BASE}/algorithms/upload", headers=headers,
    files={"file": ("unified_selftest.zip", package_bytes, "application/zip")},
    data={"name": "unified_upload_selftest", "description": "selftest",
          "version": "1.0.0", "framework": "python"},
)
check("统一上传 200", r.status_code == 200, r.text[:200] if r.status_code != 200 else "")
body = r.json() if r.status_code == 200 else {}
algo_id = body.get("algorithm", {}).get("id")
algo_uuid = body.get("algorithm", {}).get("uuid")
edge = body.get("edge") or {}
check("上传响应返回算法记录", bool(algo_id and algo_uuid))
check("同一上传自动登记 3 个精度变体", len(edge.get("variants", [])) == 3, str(edge.get("variants")))
check("默认部署精度最高 fp32", (edge.get("deployed") or {}).get("precision") == "fp32",
      str(edge.get("deployed")))
check("边缘对象路径符合契约",
      all(v.get("object_key", "").startswith(f"{algo_uuid}/edge/resnet50/") for v in edge.get("variants", [])),
      str([v.get("object_key") for v in edge.get("variants", [])]))

# ---------- 2. manifest ----------
r = requests.get(f"{BASE}/algorithms/{algo_id}/edge/manifest")
check("manifest 200", r.status_code == 200)
m = r.json()
check("manifest 裸 JSON", "schema_version" in m and "deployed_model" in m)
models = m.get("models", [])
check("manifest 列出全部 3 个变体", sorted(x["precision"] for x in models) == ["fp16", "fp32", "int8"],
      str(sorted(x["precision"] for x in models)))
check("manifest deployed_model=fp32", (m.get("deployed_model") or {}).get("precision") == "fp32")
check("manifest deployed 布尔同步",
      {x["precision"]: x["deployed"] for x in models} == {"fp32": True, "fp16": False, "int8": False})

# ---------- 3. 各精度独立下载 ----------
for prec, payload in (("fp32", b"FP32-PAYLOAD"), ("fp16", b"FP16-PAYLOAD"), ("int8", b"INT8-PAYLOAD")):
    r = requests.get(f"{BASE}/algorithms/{algo_id}/edge/packages/resnet50/{prec}/download")
    check(f"{prec} 下载 200", r.status_code == 200)
    if r.status_code != 200:
        continue
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = set(z.namelist())
        cfg = json.loads(z.read("config.json"))
        check(f"{prec} 包内容与 config 正确",
              "model.onnx" in names and payload in z.read("model.onnx")
              and cfg.get("precision") == prec and cfg.get("arch") == "resnet50")

# ---------- 4. 切换部署版本 ----------
r = requests.put(f"{BASE}/algorithms/{algo_id}/edge/deploy", headers=headers,
                 json={"arch": "resnet50", "precision": "int8"})
check("切换部署 int8 200", r.status_code == 200)
m = requests.get(f"{BASE}/algorithms/{algo_id}/edge/manifest").json()
check("切换后 deployed_model=int8", (m.get("deployed_model") or {}).get("precision") == "int8")
requests.put(f"{BASE}/algorithms/{algo_id}/edge/deploy", headers=headers,
             json={"arch": "resnet50", "precision": "fp32"})

# ---------- 5. 旧独立上传入口已移除 ----------
r = requests.post(f"{BASE}/algorithms/{algo_id}/edge/packages", headers=headers,
                  files={"file": ("model.zip", package_bytes, "application/zip")}, data={})
check("旧 /edge/packages 上传入口已移除（404）", r.status_code == 404, str(r.status_code))

# ---------- 6. 删除算法级联清理 ----------
r = requests.delete(f"{BASE}/algorithms/{algo_id}", headers=headers)
check("删除算法 200", r.status_code == 200, r.text[:120] if r.status_code != 200 else "")
r = requests.get(f"{BASE}/algorithms/{algo_id}/edge/manifest")
check("删除后 manifest 404", r.status_code == 404, str(r.status_code))
r = requests.get(f"{BASE}/algorithms/{algo_id}/edge/packages/resnet50/fp32/download")
check("删除后边缘包下载 404", r.status_code == 404, str(r.status_code))

# ---------- 6b. 普通算法包本身即边缘包（不要求边缘专用文件） ----------
plain = io.BytesIO()
with zipfile.ZipFile(plain, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("algorithm.yaml", "framework: pytorch\nmetadata:\n  precision: FP32\n")
    z.writestr("requirements.txt", "torch\n")
    z.writestr("src/predict.py", "app = None\n")
    z.writestr("src/model.pth", b"REAL-PTH-WEIGHTS-PLACEHOLDER")
plain_bytes = plain.getvalue()
r = requests.post(
    f"{BASE}/algorithms/upload", headers=headers,
    files={"file": ("plain_algorithm.zip", plain_bytes, "application/zip")},
    data={"name": "plain_algorithm_selftest", "version": "1.0.0", "framework": "pytorch"},
)
check("普通算法包上传 200", r.status_code == 200, r.text[:200] if r.status_code != 200 else "")
plain_body = r.json() if r.status_code == 200 else {}
plain_id = plain_body.get("algorithm", {}).get("id")
plain_edge = plain_body.get("edge") or {}
check("普通算法包自动登记边缘包", len(plain_edge.get("variants", [])) == 1, str(plain_edge))
pm = requests.get(f"{BASE}/algorithms/{plain_id}/edge/manifest").json()
check("普通算法包 manifest 有可下载条目",
      len(pm.get("models", [])) == 1 and pm["models"][0]["file_size"] == len(plain_bytes),
      str(pm.get("models")))
if pm.get("models"):
    dl_path = pm["models"][0]["download_url"]
    if dl_path.startswith("/api/"):
        dl_path = dl_path[4:]
    dl = requests.get(f"{BASE}{dl_path}")
    check("整包边缘下载字节与上传算法包一致",
          dl.status_code == 200 and dl.content == plain_bytes,
          f"status={dl.status_code} len={len(dl.content)}")
    # Range 断点续传：206 + Content-Range + 分段字节一致
    rng = requests.get(f"{BASE}{dl_path}", headers={"Range": "bytes=0-63"})
    check("下载支持 Range（206/Content-Range/分段字节）",
          rng.status_code == 206
          and rng.headers.get("Content-Range") == f"bytes 0-63/{len(plain_bytes)}"
          and rng.headers.get("Accept-Ranges") == "bytes"
          and rng.content == plain_bytes[:64],
          f"status={rng.status_code} cr={rng.headers.get('Content-Range')}")
    bad_rng = requests.get(f"{BASE}{dl_path}", headers={"Range": "bytes=999999-"})
    check("越界 Range 返回 416", bad_rng.status_code == 416, str(bad_rng.status_code))
    # 删除共享边缘记录不应删除容器算法包对象
    del_edge = requests.delete(
        f"{BASE}/algorithms/{plain_id}/edge/packages/{pm['models'][0]['arch']}/fp32",
        headers=headers,
    )
    check("删除共享边缘包记录 200", del_edge.status_code == 200, del_edge.text[:120])
    still = requests.get(f"{BASE}/algorithms/{plain_id}/download")
    check("删除共享边缘记录后算法包仍可下载",
          still.status_code == 200 and still.content == plain_bytes,
          f"status={still.status_code} len={len(still.content)}")
if plain_id:
    requests.delete(f"{BASE}/algorithms/{plain_id}", headers=headers)

# ---------- 7. 推理上报（找一条 raw_data；没有则跳过） ----------
from database.user_db_manager import db_manager
from sqlalchemy import text as sql_text
from database.db_models.meta_model import UserDatabase

meta2 = SessionLocal()
raw_target = None
for rec in meta2.query(UserDatabase).filter(UserDatabase.is_active == True).all():  # noqa: E712
    try:
        with db_manager.get_engine(rec.user_id).connect() as conn:
            row = conn.execute(sql_text(
                "SELECT id FROM raw_data WHERE data_type='file' ORDER BY created_at DESC LIMIT 1"
            )).fetchone()
        if row:
            raw_target = (rec.user_id, str(row[0]))
            break
    except Exception:
        continue
meta2.close()

if raw_target:
    user_id, raw_id = raw_target
    token2 = create_access_token({"sub": user_id})
    h2 = {"Authorization": f"Bearer {token2}"}
    body = {
        "image": "selftest_20261210_080512.jpg",
        "model": {"arch": "resnet50", "precision": "fp32", "format": "onnx", "backend": "cpu"},
        "result": {
            "label": "Tomato___Late_blight", "label_zh": "晚疫病", "confidence": 0.9312,
            "top3": [{"label": "Tomato___Late_blight", "confidence": 0.9312}],
        },
        "metrics": {"preprocess_ms": 6.1, "inference_ms": 42.1, "peak_rss_mb": 412.7},
        "alert": {"triggered": True, "threshold": 0.8},
        "inferred_at": "2026-12-10T08:05:13Z",
    }
    r = requests.post(f"{BASE}/raw-data/{raw_id}/inference", headers=h2, json=body)
    check("推理上报 200", r.status_code == 200, r.text[:150] if r.status_code != 200 else "")
    data = r.json().get("data", {}) if r.status_code == 200 else {}
    check("上报响应字段", data.get("ai_status") == "completed" and data.get("raw_data_id") == raw_id
          and bool(data.get("tag_id")))
    with db_manager.get_engine(user_id).connect() as conn:
        fm = conn.execute(sql_text(
            "SELECT file_meta->'inference' FROM raw_data WHERE id=:id"), {"id": raw_id}
        ).scalar()
        tags = conn.execute(sql_text(
            "SELECT tag_category, source, confidence FROM raw_data_tags "
            "WHERE raw_data_id=:id AND source='ai' ORDER BY created_at DESC LIMIT 2"),
            {"id": raw_id}).fetchall()
        ai = conn.execute(sql_text(
            "SELECT ai_status, ai_analyzed_at IS NOT NULL FROM raw_data WHERE id=:id"),
            {"id": raw_id}).fetchone()
    check("file_meta.inference 已写入", bool(fm) and fm.get("result", {}).get("label") == "Tomato___Late_blight")
    check("ai_status=completed 且已标记时间", bool(ai) and ai[0] == "completed" and ai[1] is True)
    cats = sorted(t[0] for t in tags)
    check("source=ai 标签（病虫害+告警）", cats == ["告警", "病虫害"], str([(t[0], t[1]) for t in tags]))
else:
    print("SKIP  推理上报（库中无 raw_data 文件记录，跳过）")

print(f"\n===== 自测结果: PASS {len(passed)} / FAIL {len(failed)} =====")
if failed:
    print("失败项:", failed)
    sys.exit(1)
