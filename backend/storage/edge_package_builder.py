"""
算法包与边缘部署包统一登记。

开发人员上传的算法 zip 既是云端容器包，也是边缘部署包（同一份文件在不同
平台部署，不区分两套产物）。上传接口统一为 POST /api/algorithms/upload
（分片上传 /upload/chunk + /upload/complete 属于同一逻辑入口）。

平台对上传包按以下优先级登记边缘部署包：
1. 根目录存在 edge-manifest.json：按其声明拆分多个精度变体（可选）
2. 根目录精度目录（fp32/bf16/fp16/int8）与根级 config.json+权重可同时存在：
   两者合并登记，同精度以精度目录为准（可选）
3. 根目录存在 config.json + 权重文件：单精度边缘元数据（可选）
4. 否则整个上传 zip 本身作为边缘部署包（复用同一 MinIO 对象），
   arch/precision/format/classes/input 从包内信息尽力推断，缺失给默认值。
"""

import hashlib
import json
import logging
import os
import re
import tempfile
import zipfile
from typing import Optional

import yaml

from database.db_services import algorithm_edge_service
from storage.minio_client import MinioClient, minio_client

logger = logging.getLogger(__name__)

INNER_MANIFEST_NAME = "edge-manifest.json"

# 变体可选的评测指标字段（edge-manifest.json variants[] 内）
METRIC_KEYS = ("params_m", "flops_g", "top1", "macro_f1", "latency_ms_ref")

PRECISION_DIRS = ("fp32", "bf16", "fp16", "int8")

# 预处理字段平台统一补齐的默认值（新契约：mean/std 等参数可省略，不作为部署前置条件）
DEFAULT_INPUT = {
    "width": 224,
    "height": 224,
    "mean": [0, 0, 0],
    "std": [1, 1, 1],
    "layout": "NCHW",
    "dtype": "float32",
    "color": "RGB",
}


def normalize_input(input_obj: Optional[dict]) -> dict:
    """补齐 input 默认值，保证 manifest / config.json 始终包含完整预处理字段。"""
    result = {
        **DEFAULT_INPUT,
        "mean": list(DEFAULT_INPUT["mean"]),
        "std": list(DEFAULT_INPUT["std"]),
    }
    if isinstance(input_obj, dict):
        for key, value in input_obj.items():
            if value is None or value == "" or value == [] or value == {}:
                continue
            result[key] = value
    return result

# 单精度边缘包允许保留的根级文件（其余视为容器代码，不进入边缘包）
_SINGLE_EDGE_FILES = (
    "config.json",
    "labels.txt",
    "model.onnx",
    "model.rknn",
    "model.pth",
    "model_def.py",
    "quant.json",
)


def _read_inner_manifest(zfile: zipfile.ZipFile) -> Optional[dict]:
    """读取根目录 edge-manifest.json；不存在返回 None。"""
    if INNER_MANIFEST_NAME not in set(zfile.namelist()):
        return None
    try:
        data = json.loads(zfile.read(INNER_MANIFEST_NAME).decode("utf-8"))
    except Exception as e:
        raise ValueError(f"{INNER_MANIFEST_NAME} 解析失败: {e}")
    if not isinstance(data, dict):
        raise ValueError(f"{INNER_MANIFEST_NAME} 必须是 JSON 对象")
    return data


def _build_variant_zip(zfile: zipfile.ZipFile, prefix: str, config: dict) -> bytes:
    """
    从多精度包抽取单个变体，输出自包含 zip：
    变体目录下全部条目（去掉前缀）+ 根目录 config.json。

    变体目录自带的 config.json 一律跳过：根级 config.json 由 edge-manifest.json
    确定性生成、写在最后——ZIP 允许重名条目，但 Python zipfile 读重名时
    后写入者覆盖前者，这里把该隐式行为变成确定语义，避免产出资重的坏包。
    """
    entries = [n for n in zfile.namelist() if n.startswith(prefix) and not n.endswith("/")]
    if not entries:
        raise ValueError(f"变体目录 {prefix} 下没有任何文件，请检查 edge-manifest.json 的 prefix")
    with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as out:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as vzip:
            written: set = set()
            for name in entries:
                stripped = name[len(prefix):]
                if stripped == "config.json":
                    continue
                if stripped in written:
                    logger.warning(f"变体 {prefix} 目标名重复，保留先写入条目并跳过: {stripped}")
                    continue
                written.add(stripped)
                vzip.writestr(stripped, zfile.read(name))
            vzip.writestr("config.json", json.dumps(config, ensure_ascii=False, indent=2))
        out.seek(0)
        return out.read()


def _split_multi_variant(zfile: zipfile.ZipFile, inner: dict):
    """解析多精度清单，抽取全部变体。"""
    arch = inner.get("arch")
    if not arch or not isinstance(arch, str):
        raise ValueError(f"{INNER_MANIFEST_NAME} 缺少 arch 字段")
    variants = inner.get("variants")
    if not isinstance(variants, list) or not variants:
        raise ValueError(f"{INNER_MANIFEST_NAME} 缺少 variants 数组或为空")
    classes = inner.get("classes")
    input_obj = normalize_input(inner.get("input"))
    zh_map = inner.get("class_names_zh")
    if not isinstance(classes, list):
        raise ValueError(f"{INNER_MANIFEST_NAME} 需要 classes（JSON 数组）字段")
    if zh_map is not None and not isinstance(zh_map, dict):
        raise ValueError(f"{INNER_MANIFEST_NAME} class_names_zh 必须是 JSON 对象")

    seen = set()
    results = []
    for v in variants:
        if not isinstance(v, dict) or not v.get("precision"):
            raise ValueError("variants[] 每项都需要 precision 字段")
        vp = str(v["precision"])
        if vp in seen:
            raise ValueError(f"variants[] 中 precision 重复: {vp}")
        seen.add(vp)
        prefix = str(v.get("prefix") or f"{vp}/")
        config = {
            "arch": arch,
            "precision": vp,
            "format": str(v.get("format") or "onnx"),
            "backend": str(v.get("backend") or "cpu"),
            "classes": classes,
            "class_names_zh": zh_map,
            "input": input_obj,
        }
        for k in METRIC_KEYS:
            if v.get(k) is not None:
                config[k] = v[k]
        data = _build_variant_zip(zfile, prefix, config)
        results.append({
            "precision": vp,
            "format": config["format"],
            "backend": config["backend"],
            **{k: v.get(k) for k in METRIC_KEYS},
            "data": data,
            "sha256": hashlib.sha256(data).hexdigest(),
            "file_size": len(data),
        })
    return arch, classes, zh_map, input_obj, results


def _extract_root_config_package(zfile: zipfile.ZipFile):
    """根目录 config.json + 权重文件的单精度边缘包。"""
    names = set(zfile.namelist())
    if "config.json" not in names:
        return None
    has_weight = any(n in names for n in ("model.onnx", "model.rknn", "model.pth"))
    if not has_weight:
        return None
    try:
        config = json.loads(zfile.read("config.json").decode("utf-8"))
    except Exception:
        return None
    if not isinstance(config, dict):
        return None
    arch = config.get("arch")
    precision = config.get("precision")
    classes = config.get("classes")
    if not arch or not precision or not isinstance(classes, list):
        return None
    input_obj = normalize_input(config.get("input"))

    kept = [n for n in zfile.namelist() if n in _SINGLE_EDGE_FILES and not n.endswith("/")]
    with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as out:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as ez:
            for name in kept:
                ez.writestr(name, zfile.read(name))
        out.seek(0)
        data = out.read()
    format_value = str(config.get("format") or "onnx")
    backend = str(config.get("backend") or "cpu")
    zh_map = config.get("class_names_zh")
    variant = {
        "precision": str(precision),
        "format": format_value,
        "backend": backend,
        **{k: config.get(k) for k in METRIC_KEYS},
        "data": data,
        "sha256": hashlib.sha256(data).hexdigest(),
        "file_size": len(data),
    }
    return str(arch), classes, zh_map, input_obj, [variant]


# ============ 同一算法包本身作为边缘包（默认路径） ============

def _stream_digest(file_obj) -> tuple:
    """流式计算文件大小与 sha256，不整体读入内存，结束后复位。"""
    file_obj.seek(0, os.SEEK_END)
    size = file_obj.tell()
    file_obj.seek(0)
    digest = hashlib.sha256()
    while True:
        chunk = file_obj.read(1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
    file_obj.seek(0)
    return size, digest.hexdigest()


def _read_algorithm_yaml(zfile: zipfile.ZipFile) -> dict:
    for candidate in ("algorithm.yaml", "algorithm.yml"):
        if candidate in zfile.namelist():
            try:
                data = yaml.safe_load(zfile.read(candidate).decode("utf-8"))
            except Exception:
                return {}
            if isinstance(data, dict):
                return data
    return {}


def _normalize_arch(explicit: Optional[str], *texts: str) -> str:
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().lower().replace("-", "_").replace(" ", "_")
    combined = " ".join(t for t in texts if isinstance(t, str)).lower()
    if re.search(r"vit[_\s-]?(?:b[_\s-]?16|base|patch16)", combined) or "vit_b16" in combined:
        return "vit_b16"
    if re.search(r"resnet[_\s-]?50", combined) or "resnet50" in combined:
        return "resnet50"
    return "generic"


def _normalize_precision(explicit: Optional[str], *texts: str) -> str:
    allowed = ("fp32", "bf16", "fp16", "int8")
    if isinstance(explicit, str) and explicit.strip().lower() in allowed:
        return explicit.strip().lower()
    combined = " ".join(t for t in texts if isinstance(t, str)).lower()
    for key in allowed:
        if re.search(rf"(?<![a-z0-9]){key}(?![a-z0-9])", combined):
            return key
    return "fp32"


def _infer_format(names, explicit: Optional[str] = None) -> str:
    if isinstance(explicit, str) and explicit.strip().lower() in ("onnx", "rknn", "pth"):
        return explicit.strip().lower()
    lower = {n.lower() for n in names}
    if any(n.endswith(".onnx") for n in lower):
        return "onnx"
    if any(n.endswith(".rknn") for n in lower):
        return "rknn"
    if any(n.endswith((".pth", ".pt")) for n in lower):
        return "pth"
    return "pth"


def _extract_metadata_hints(zfile: zipfile.ZipFile, names) -> tuple:
    """从包内 config.json / labels.json / algorithm.yaml 提取类别与预处理提示。"""
    classes, zh_map, input_obj = [], None, {}
    if "config.json" in names:
        try:
            cfg = json.loads(zfile.read("config.json").decode("utf-8"))
            if isinstance(cfg, dict):
                if isinstance(cfg.get("classes"), list):
                    classes = [str(c) for c in cfg["classes"]]
                if isinstance(cfg.get("class_names_zh"), dict):
                    zh_map = cfg["class_names_zh"]
                if isinstance(cfg.get("input"), dict):
                    input_obj.update(cfg["input"])
        except Exception:
            pass

    for candidate in ("labels.json", "src/labels.json", "classes.json", "src/classes.json"):
        if candidate not in names:
            continue
        try:
            data = json.loads(zfile.read(candidate).decode("utf-8"))
        except Exception:
            continue
        if isinstance(data, list):
            if not classes:
                classes = [str(x) for x in data if isinstance(x, (str, int))]
        elif isinstance(data, dict):
            raw_classes = data.get("class_names") or data.get("classes") or data.get("labels")
            if isinstance(raw_classes, list) and not classes:
                classes = [str(x) for x in raw_classes if isinstance(x, (str, int))]
            raw_zh = data.get("chinese_names") or data.get("class_names_zh")
            if isinstance(raw_zh, dict) and not zh_map:
                zh_map = raw_zh
            size = data.get("image_size") or data.get("width")
            if isinstance(size, (int, float)):
                input_obj.setdefault("width", int(size))
                input_obj.setdefault("height", int(data.get("height") or size))
            for key in ("mean", "std", "layout", "dtype", "color"):
                if key in data and key not in input_obj:
                    input_obj[key] = data[key]
        break

    return classes, zh_map, normalize_input(input_obj)


def _meta_variants(zfile: zipfile.ZipFile, algo_meta: dict, filename: str) -> dict:
    """提取元数据，为无显式边缘结构的算法包生成边缘包描述。"""
    names = set(zfile.namelist())
    hint_classes, zh_map, input_obj = _extract_metadata_hints(zfile, names)
    combined_meta = " ".join(str(v) for v in algo_meta.values() if isinstance(v, (str, int, float)))
    arch = _normalize_arch(
        algo_meta.get("arch"),
        str(algo_meta.get("model") or ""),
        combined_meta,
        filename or "",
    )
    precision = _normalize_precision(
        algo_meta.get("precision"),
        filename or "",
        combined_meta,
    )
    format_value = _infer_format(names, algo_meta.get("format"))
    return {
        "arch": arch,
        "precision": precision,
        "format": format_value,
        "backend": str(algo_meta.get("backend") or "cpu"),
        "classes": hint_classes,
        "class_names_zh": zh_map,
        "input": input_obj,
    }


def _discover_precision_dirs(zfile: zipfile.ZipFile, names) -> dict:
    """根目录 fp32/bf16/fp16/int8 精度目录（不依赖 edge-manifest.json）。"""
    found = {}
    for name in names:
        if name.endswith("/"):
            continue
        parts = name.split("/")
        if len(parts) >= 2 and parts[0].lower() in PRECISION_DIRS:
            found.setdefault(parts[0].lower(), []).append(name)
    return found


def _build_discovered_variants(zfile: zipfile.ZipFile, algo_meta: dict, filename: str,
                               precision_dirs: dict, root_parsed=None) -> dict:
    """自动发现精度目录并生成自包含变体 zip；根级 config+权重 也合并登记。"""
    names = set(zfile.namelist())
    if root_parsed is not None:
        arch, hint_classes, zh_map, input_obj, root_variants = root_parsed
        input_obj = normalize_input(input_obj)
    else:
        hint_classes, zh_map, input_obj = _extract_metadata_hints(zfile, names)
        combined_meta = " ".join(
            str(v) for v in algo_meta.values() if isinstance(v, (str, int, float))
        )
        arch = _normalize_arch(algo_meta.get("arch"), str(algo_meta.get("model") or ""),
                               combined_meta, filename or "")
        root_variants = []
    variants = []
    for prec in PRECISION_DIRS:
        files = precision_dirs.get(prec)
        if not files:
            continue
        stripped_names = [n[len(prec) + 1:] for n in files]
        format_value = _infer_format(stripped_names)
        config = {
            "arch": arch,
            "precision": prec,
            "format": format_value,
            "backend": str(algo_meta.get("backend") or "cpu"),
            "classes": hint_classes,
            "class_names_zh": zh_map,
            "input": input_obj,
        }
        with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as out:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as ez:
                written: set = set()
                for name, stripped in zip(files, stripped_names):
                    # 通用防重守卫：源包内重名条目去前缀后可能撞名，先写入者保留
                    if stripped in written:
                        logger.warning(f"精度目录 {prec}/ 目标名重复，跳过: {stripped}")
                        continue
                    written.add(stripped)
                    ez.writestr(stripped, zfile.read(name))
                if "config.json" not in written:
                    ez.writestr("config.json", json.dumps(config, ensure_ascii=False, indent=2))
            out.seek(0)
            data = out.read()
        variants.append({
            "precision": prec,
            "format": format_value,
            "backend": config["backend"],
            **{k: None for k in METRIC_KEYS},
            "data": data,
            "sha256": hashlib.sha256(data).hexdigest(),
            "file_size": len(data),
        })
    # 根级 config+权重 的精度目录未覆盖时也保留；同精度以精度目录版本为准
    dir_precisions = {v["precision"] for v in variants}
    for rv in root_variants:
        if rv["precision"] not in dir_precisions:
            variants.append(rv)
    return {
        "arch": arch,
        "classes": hint_classes,
        "class_names_zh": zh_map,
        "input": input_obj,
        "variants": variants,
    }


def extract_edge_packages(file_obj, filename: str = "") -> Optional[dict]:
    """
    从待上传的算法包流中生成边缘部署包描述，不消耗/不关闭原始流。

    任何合法算法 zip 都会返回边缘部署包：有显式边缘清单/配置按声明拆分，
    否则自动识别精度目录或直接复用整个算法包。非法 zip 返回 None。
    """
    try:
        file_obj.seek(0)
        zfile = zipfile.ZipFile(file_obj)
    except Exception:
        return None
    try:
        names = set(zfile.namelist())
        inner = _read_inner_manifest(zfile)
        if inner is not None:
            arch, classes, zh_map, input_obj, variants = _split_multi_variant(zfile, inner)
            return {
                "arch": arch,
                "classes": classes,
                "class_names_zh": zh_map,
                "input": normalize_input(input_obj),
                "variants": variants,
            }

        precision_dirs = _discover_precision_dirs(zfile, names)
        root_parsed = _extract_root_config_package(zfile)
        if precision_dirs:
            algo_meta = _read_algorithm_yaml(zfile)
            metadata = (
                algo_meta.get("metadata")
                if isinstance(algo_meta.get("metadata"), dict) else algo_meta
            )
            return _build_discovered_variants(
                zfile, metadata, filename, precision_dirs, root_parsed=root_parsed
            )
        if root_parsed is not None:
            arch, classes, zh_map, input_obj, variants = root_parsed
            return {
                "arch": arch,
                "classes": classes,
                "class_names_zh": zh_map,
                "input": normalize_input(input_obj),
                "variants": variants,
            }

        # 默认路径：整个上传 zip 本身就是边缘部署包（复用容器算法包对象）
        algo_meta = _read_algorithm_yaml(zfile)
        metadata = algo_meta.get("metadata") if isinstance(algo_meta.get("metadata"), dict) else algo_meta
        info = _meta_variants(zfile, metadata, filename)
        size, sha256 = _stream_digest(file_obj)
        return {
            "arch": info["arch"],
            "classes": info["classes"],
            "class_names_zh": info["class_names_zh"],
            "input": normalize_input(info["input"]),
            "variants": [{
                "precision": info["precision"],
                "format": info["format"],
                "backend": info["backend"],
                **{k: None for k in METRIC_KEYS},
                "use_source": True,
                "sha256": sha256,
                "file_size": size,
            }],
        }
    finally:
        zfile.close()
        try:
            file_obj.seek(0)
        except Exception:
            pass


def register_edge_packages(db, algorithm, extracted: dict) -> dict:
    """
    将提取出的边缘变体写入数据库并自动部署精度最高的变体。
    - use_source 变体复用上传的算法包 MinIO 对象，不重复上传
    - 其它变体把拆分后的 zip 写入 {algorithm_uuid}/edge/{arch}/{precision}/model.zip
    """
    algorithm_id = str(algorithm.id)
    arch = extracted["arch"]
    classes = extracted["classes"]
    zh_map = extracted.get("class_names_zh")
    input_obj = normalize_input(extracted["input"])
    variants = extracted["variants"]
    source_object_key = getattr(algorithm, "minio_path", None)

    registered = []
    for item in variants:
        precision = item["precision"]
        if item.get("use_source"):
            object_key = source_object_key
            file_size = item["file_size"]
            sha256 = item["sha256"]
        else:
            object_key = f"{algorithm.uuid}/edge/{arch}/{precision}/model.zip"
            file_size = item["file_size"]
            sha256 = item["sha256"]

        old = algorithm_edge_service.get_edge_package(db, algorithm_id, arch, precision)
        if old is not None and old.object_key != object_key:
            try:
                minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, old.object_key)
            except Exception as e:
                logger.warning(f"删除旧边缘包对象失败（继续覆盖）: {e}")

        if not item.get("use_source"):
            minio_client.upload_file(
                bucket=MinioClient.ALGORITHMS_BUCKET,
                object_name=object_key,
                data=item["data"],
                content_type="application/zip",
                length=file_size,
            )

        record = algorithm_edge_service.upsert_edge_package(
            db,
            algorithm_id,
            arch=arch,
            precision=precision,
            format=item["format"],
            backend=item["backend"],
            object_key=object_key,
            file_size=file_size,
            sha256=sha256,
            params_m=item.get("params_m"),
            flops_g=item.get("flops_g"),
            top1=item.get("top1"),
            macro_f1=item.get("macro_f1"),
            latency_ms_ref=item.get("latency_ms_ref"),
            classes=json.dumps(classes, ensure_ascii=False),
            class_names_zh=json.dumps(zh_map, ensure_ascii=False) if zh_map else None,
            input=json.dumps(input_obj, ensure_ascii=False),
        )
        registered.append({
            "arch": record.arch,
            "precision": record.precision,
            "object_key": record.object_key,
            "file_size": record.file_size,
            "sha256": record.sha256,
        })

    stale_keys = algorithm_edge_service.delete_edge_packages_except(
        db, algorithm_id, arch, {v["precision"] for v in variants}
    )
    for key in stale_keys:
        if key == source_object_key:
            continue
        try:
            minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, key)
        except Exception as e:
            logger.warning(f"删除旧变体对象失败: {e}")

    deployed = algorithm_edge_service.auto_deploy_highest(db, algorithm_id)
    return {
        "arch": arch,
        "variants": registered,
        "deployed": (
            {"arch": deployed.arch, "precision": deployed.precision}
            if deployed else None
        ),
    }
