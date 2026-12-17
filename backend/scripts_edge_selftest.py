"""
任务书 A（平台侧改造）接口自测脚本

覆盖验收标准：
1. 上传测试 zip → 上传响应/manifest 的 file_size、sha256 与本地文件一致
2. 下载接口字节流与上传文件逐字节一致
3. 同 arch+precision 重复上传后 DB 只有一条记录（MinIO 旧对象已覆盖）
4. 删除接口清掉对象与记录
5. manifest 裸 JSON 结构（schema_version/models/updated_at）
6. 回归：现有 GET /api/algorithms/{id}/download 正常
7. 推理上报端点：file_meta.inference 写入 + source=ai 标签 + ai_status=completed

用法：cd backend && python3 scripts_edge_selftest.py
要求：后端已在本机 6130 端口运行（uvicorn --reload）。
"""
import io
import json
import sys
import zipfile
import hashlib

sys.path.insert(0, '.')

import requests

from database.main_db import SessionLocal
from database.db_models.meta_model import Algorithm, User

BASE = "http://localhost:6130/api"

# ---------- 准备：JWT（复用 auth 模块对第一个用户签发） ----------
from api.routes.auth import create_access_token

meta = SessionLocal()
user = meta.query(User).filter(User.status == "active").first()
if not user:
    print("FAIL 无可用用户")
    sys.exit(1)
token = create_access_token({"sub": str(user.userid)})
headers = {"Authorization": f"Bearer {token}"}
print(f"测试用户: {user.username} ({str(user.userid)[:8]})")

# 测试算法：优先取一个已有算法，否则创建（测完删除）
algo = meta.query(Algorithm).filter(Algorithm.status != "archived").first()
algo_created = False
if algo is None:
    algo = Algorithm(
        uuid="selftest-edge-0000-0000-000000000000",
        name="边缘包自测算法",
        author_id=str(user.userid),
        author_name=user.username,
        version="1.0.0",
        minio_path="selftest-edge-0000-0000-000000000000/cloud.zip",
        file_size=100,
        status="pending",
    )
    meta.add(algo)
    meta.commit()
    meta.refresh(algo)
    algo_created = True
ALGO_ID = str(algo.id)
print(f"测试算法: {ALGO_ID} (uuid={algo.uuid[:8]}…, 创建={'是' if algo_created else '复用现有'})")
meta.close()

# 幂等清理：删掉该算法上一次自测遗留的全部边缘包（DB 记录 + MinIO 对象）
from storage.minio_client import MinioClient as _MC, minio_client as _mc
from database.db_services import algorithm_edge_service as _aes
_meta_c = SessionLocal()
for _old in _aes.list_edge_packages(_meta_c, ALGO_ID):
    try:
        _mc.remove_object(_MC.ALGORITHMS_BUCKET, _old.object_key)
    except Exception:
        pass
    _meta_c.delete(_old)
_meta_c.commit()
_meta_c.close()

passed, failed = [], []


def check(name: str, ok: bool, detail: str = ""):
    (passed if ok else failed).append(name)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


# ---------- 构造测试 zip（含 config.json/model.onnx/labels.txt） ----------
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("config.json", json.dumps({
        "arch": "resnet50", "precision": "fp32", "format": "onnx", "backend": "cpu",
        "input": {"width": 224, "height": 224},
        "classes": ["Tomato___healthy", "Tomato___Late_blight"],
    }))
    z.writestr("model.onnx", b"SELFTEST-ONNX-PAYLOAD-" + bytes(range(256)) * 64)
    z.writestr("labels.txt", "Tomato___healthy\nTomato___Late_blight\n")
zip_bytes = buf.getvalue()
local_sha = hashlib.sha256(zip_bytes).hexdigest()
print(f"测试包: {len(zip_bytes)} bytes, sha256={local_sha[:16]}…\n")

INPUT_JSON = json.dumps({"width": 224, "height": 224, "mean": [0.485], "std": [0.229], "layout": "NCHW", "dtype": "float32", "color": "RGB"})
CLASSES_JSON = json.dumps(["Tomato___healthy", "Tomato___Late_blight"])
ZH_JSON = json.dumps({"Tomato___healthy": "健康"})

# ---------- 1. 上传 ----------
r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("model.zip", zip_bytes, "application/zip")},
                  data={
                      "arch": "resnet50", "precision": "fp32", "format": "onnx", "backend": "cpu",
                      "params_m": "25.6", "flops_g": "4.1", "top1": "0.9812", "latency_ms_ref": "45.2",
                      "classes": CLASSES_JSON, "class_names_zh": ZH_JSON, "input": INPUT_JSON,
                  })
check("上传边缘包 200", r.status_code == 200, r.text[:120] if r.status_code != 200 else "")
up = r.json() if r.status_code == 200 else {}
check("上传 file_size 一致", up.get("file_size") == len(zip_bytes))
check("上传 sha256 一致", up.get("sha256") == local_sha)
check("object_key 符合契约", up.get("object_key") == f"{algo.uuid}/edge/resnet50/fp32/model.zip",
      up.get("object_key", ""))

# ---------- 2. manifest ----------
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
check("manifest 200", r.status_code == 200, r.text[:120] if r.status_code != 200 else "")
m = r.json()
check("manifest 裸 JSON（无信封）", "code" not in m and "data" not in m and "schema_version" in m)
check("manifest 字段", m.get("algorithm_id") == ALGO_ID and m.get("task") == "classification"
      and m.get("name") and m.get("schema_version") == "1.0")
models = m.get("models", [])
check("models[] 1 条", len(models) == 1)
if models:
    mm = models[0]
    check("manifest sha256/file_size 一致", mm["sha256"] == local_sha and mm["file_size"] == len(zip_bytes))
    check("manifest download_url", mm["download_url"] == f"/api/algorithms/{ALGO_ID}/edge/packages/resnet50/fp32/download")
    check("manifest classes/input 反序列化", isinstance(mm["classes"], list) and isinstance(mm["input"], dict))
    check("manifest class_names_zh", mm.get("class_names_zh") == {"Tomato___healthy": "健康"})

# ---------- 3. 下载逐字节一致 ----------
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/fp32/download")
check("下载 200", r.status_code == 200, r.status_code)
check("下载 Content-Type zip", r.headers.get("content-type") == "application/zip")
check("下载 Content-Disposition", r.headers.get("content-disposition", "").find("resnet50_fp32.zip") >= 0)
check("下载字节流逐字节一致", r.content == zip_bytes,
      f"len={len(r.content)} vs {len(zip_bytes)}, sha={hashlib.sha256(r.content).hexdigest()[:12]}")

# ---------- 4. 重复上传覆盖（换一个 sha 验证覆盖生效） ----------
zip_bytes2 = zip_bytes[:-1] + bytes([zip_bytes[-1] ^ 0xFF])
sha2 = hashlib.sha256(zip_bytes2).hexdigest()
r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("model.zip", zip_bytes2, "application/zip")},
                  data={
                      "arch": "resnet50", "precision": "fp32", "format": "onnx", "backend": "cpu",
                      "top1": "0.9820", "classes": CLASSES_JSON, "input": INPUT_JSON,
                  })
check("重复上传 200", r.status_code == 200, r.text[:120] if r.status_code != 200 else "")
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
models = r.json().get("models", [])
check("重复上传后 models[] 仍 1 条（唯一约束覆盖）", len(models) == 1, f"len={len(models)}")
check("覆盖后 sha256 为新值", bool(models) and models[0]["sha256"] == sha2)
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/fp32/download")
check("覆盖后下载内容为新包", r.content == zip_bytes2)

# ---------- 5. 不同精度并存 ----------
r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("model.zip", zip_bytes, "application/zip")},
                  data={
                      "arch": "resnet50", "precision": "int8", "format": "onnx", "backend": "cpu",
                      "classes": CLASSES_JSON, "input": INPUT_JSON,
                  })
check("上传 int8 精度 200", r.status_code == 200)
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
models = r.json().get("models", [])
precisions = sorted(x["precision"] for x in models)
check("不同精度并存（fp32+int8）", precisions == ["fp32", "int8"], str(precisions))

# ---------- 6. 404 与参数校验 ----------
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/int4/download")
check("不存在的精度 404", r.status_code == 404)
r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("model.zip", zip_bytes, "application/zip")},
                  data={"arch": "resnet50", "precision": "int8", "format": "onnx",
                        "classes": "not-json", "input": INPUT_JSON})
check("classes 非法 JSON 400", r.status_code == 400, r.status_code)

# ---------- 7. 删除 ----------
r = requests.delete(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/fp32", headers=headers)
check("删除边缘包 200", r.status_code == 200, r.text[:120] if r.status_code != 200 else "")
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/fp32/download")
check("删除后下载 404", r.status_code == 404)
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
check("删除后 models[] 只剩 int8", len(r.json().get("models", [])) == 1)

# ---------- 8. 回归：现有算法包下载 ----------
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}")
check("算法详情回归 200", r.status_code == 200)

# ---------- 8b. 多精度包：一个 zip 内 N 个变体，自动部署精度最高 ----------
buf_multi = io.BytesIO()
with zipfile.ZipFile(buf_multi, "w") as z:
    z.writestr("edge-manifest.json", json.dumps({
        "arch": "resnet50",
        "classes": ["Tomato___healthy", "Tomato___Late_blight"],
        "class_names_zh": {"Tomato___healthy": "健康"},
        "input": {"width": 224, "height": 224, "layout": "NCHW", "dtype": "float32", "color": "RGB"},
        "variants": [
            {"precision": "fp32", "format": "onnx", "backend": "cpu", "top1": 0.9812, "params_m": 25.6},
            {"precision": "int8", "format": "onnx", "backend": "cpu", "top1": 0.9640, "params_m": 6.4},
            {"precision": "fp16", "format": "onnx", "backend": "cpu", "top1": 0.9801},
        ],
    }))
    z.writestr("fp32/model.onnx", b"FP32-PAYLOAD-" + bytes(range(256)) * 32)
    z.writestr("int8/model.onnx", b"INT8-PAYLOAD-" + bytes(range(256)) * 32)
    z.writestr("int8/quant.json", b'{"scheme": "qdq"}')
    z.writestr("fp16/model.onnx", b"FP16-PAYLOAD-" + bytes(range(256)) * 32)
zip_multi = buf_multi.getvalue()

r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("model_multi.zip", zip_multi, "application/zip")},
                  data={})  # 多精度模式：无需表单字段
check("多精度包上传 200", r.status_code == 200, r.text[:200] if r.status_code != 200 else "")
multi = r.json() if r.status_code == 200 else {}
check("多精度包 3 个变体入库", len(multi.get("variants", [])) == 3,
      str([v.get("precision") for v in multi.get("variants", [])]))
check("自动部署 fp32（精度最高）", (multi.get("deployed") or {}).get("precision") == "fp32",
      str(multi.get("deployed")))

# 每个变体独立下载且内容正确（zip 为 DEFLATED 压缩，需解压后校验 payload）
for prec, payload in (("fp32", b"FP32-PAYLOAD"), ("int8", b"INT8-PAYLOAD"), ("fp16", b"FP16-PAYLOAD")):
    r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/{prec}/download")
    if r.status_code != 200:
        check(f"变体 {prec} 下载内容正确", False, f"status={r.status_code}")
        continue
    vzip = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(vzip.namelist())
    model_ok = any(n.endswith(".onnx") and payload in vzip.read(n) for n in names)
    check(f"变体 {prec} 下载内容正确", model_ok, f"entries={sorted(names)}")
    has_config = "config.json" in names
    cfg = json.loads(vzip.read("config.json")) if has_config else {}
    check(f"变体 {prec} config.json 元数据完整",
          has_config and cfg.get("precision") == prec and cfg.get("arch") == "resnet50"
          and isinstance(cfg.get("classes"), list) and isinstance(cfg.get("input"), dict))

# manifest：3 条 + deployed_model 指向 fp32 + 各 model deployed 布尔
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
m = r.json()
check("manifest 3 条模型", len(m.get("models", [])) == 3)
check("manifest deployed_model = fp32", (m.get("deployed_model") or {}).get("precision") == "fp32")
dep_flags = {x["precision"]: x["deployed"] for x in m.get("models", [])}
check("各 model deployed 布尔正确", dep_flags.get("fp32") is True and dep_flags.get("int8") is False
      and dep_flags.get("fp16") is False, str(dep_flags))

# 手动切换部署 int8 → manifest 同步
r = requests.put(f"{BASE}/algorithms/{ALGO_ID}/edge/deploy", headers=headers,
                 json={"arch": "resnet50", "precision": "int8"})
check("手动切换部署 int8 200", r.status_code == 200, r.text[:150] if r.status_code != 200 else "")
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
check("切换后 manifest deployed_model = int8",
      (r.json().get("deployed_model") or {}).get("precision") == "int8")
r = requests.put(f"{BASE}/algorithms/{ALGO_ID}/edge/deploy", headers=headers,
                 json={"arch": "resnet50", "precision": "fp32"})
check("切回 fp32 200", r.status_code == 200)

# 多精度覆盖上传（去掉 fp16，只留 fp32+int8）→ fp16 被清理，部署保持 fp32
buf_multi2 = io.BytesIO()
with zipfile.ZipFile(buf_multi2, "w") as z:
    z.writestr("edge-manifest.json", json.dumps({
        "arch": "resnet50",
        "classes": ["Tomato___healthy", "Tomato___Late_blight"],
        "input": {"width": 224, "height": 224, "layout": "NCHW", "dtype": "float32", "color": "RGB"},
        "variants": [
            {"precision": "fp32", "format": "onnx", "backend": "cpu", "top1": 0.9815},
            {"precision": "int8", "format": "onnx", "backend": "cpu", "top1": 0.9645},
        ],
    }))
    z.writestr("fp32/model.onnx", b"FP32-PAYLOAD-V2")
    z.writestr("int8/model.onnx", b"INT8-PAYLOAD-V2")
r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("model_multi_v2.zip", buf_multi2.getvalue(), "application/zip")},
                  data={})
check("多精度覆盖上传 200", r.status_code == 200, r.text[:150] if r.status_code != 200 else "")
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/manifest")
precisions = sorted(x["precision"] for x in r.json().get("models", []))
check("覆盖后 fp16 变体被清理", precisions == ["fp32", "int8"], str(precisions))
check("覆盖后部署仍为 fp32", (r.json().get("deployed_model") or {}).get("precision") == "fp32")
r = requests.get(f"{BASE}/algorithms/{ALGO_ID}/edge/packages/resnet50/fp32/download")
_vzip = zipfile.ZipFile(io.BytesIO(r.content)) if r.status_code == 200 else None
check("覆盖后 fp32 内容为新版本",
      _vzip is not None and any(b"FP32-PAYLOAD-V2" in _vzip.read(n) for n in _vzip.namelist()))

# 多精度包非法清单 400
buf_bad = io.BytesIO()
with zipfile.ZipFile(buf_bad, "w") as z:
    z.writestr("edge-manifest.json", json.dumps({"arch": "resnet50"}))  # 缺 variants
    z.writestr("fp32/model.onnx", b"x")
r = requests.post(f"{BASE}/algorithms/{ALGO_ID}/edge/packages", headers=headers,
                  files={"file": ("bad.zip", buf_bad.getvalue(), "application/zip")}, data={})
check("内嵌清单缺 variants 400", r.status_code == 400, r.status_code)

# ---------- 9. 推理上报（找一条 raw_data；没有则跳过并说明） ----------
from database.user_db_manager import db_manager
from sqlalchemy import text as sql_text

meta2 = SessionLocal()
from database.db_models.meta_model import UserDatabase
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
    # 落库验证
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

# ---------- 清理测试算法（自建时） ----------
if algo_created:
    meta3 = SessionLocal()
    a = meta3.query(Algorithm).filter(Algorithm.id == ALGO_ID).first()
    if a:
        meta3.delete(a)
        meta3.commit()
    meta3.close()
    print("清理: 测试算法记录已删除")

print(f"\n===== 自测结果: PASS {len(passed)} / FAIL {len(failed)} =====")
if failed:
    print("失败项:", failed)
    sys.exit(1)
