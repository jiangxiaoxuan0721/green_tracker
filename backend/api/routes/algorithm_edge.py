"""
算法边缘部署包接口（任务书 A 任务 2/3）

契约依据：《契约约定.md》
- C2  上传 POST /{algorithm_id}/edge/packages（JWT），MinIO 路径
      {algorithm.uuid}/edge/{arch}/{precision}/model.zip
- C2  下载 GET /{algorithm_id}/edge/packages/{arch}/{precision}/download（公开）
- C1  manifest GET /{algorithm_id}/edge/manifest（公开，裸 JSON 不套信封）
"""

import hashlib
import io
import json
import logging
import tempfile
import zipfile
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from api.routes.auth import get_current_user
from database.db_models.meta_model import Algorithm, User
from database.db_services import algorithm_edge_service
from database.db_services import algorithm_service
from database.db_services.log_service import create_log
from database.main_db import get_meta_db
from database.user_db_manager import get_user_db
from storage.minio_client import MinioClient, minio_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/algorithms", tags=["algorithms"])

# 边缘包大小上限：沿用算法包的 1 GB 应用层兜底
MAX_EDGE_PACKAGE_SIZE = 1024 * 1024 * 1024

SHA256_CHUNK = 1024 * 1024  # 流式哈希分块大小（1 MB）

# 多精度包：zip 根目录的内嵌清单文件名（区分多精度模式与单精度模式）
INNER_MANIFEST_NAME = "edge-manifest.json"

# 变体可选的评测指标字段（edge-manifest.json variants[] 内）
METRIC_KEYS = ("params_m", "flops_g", "top1", "macro_f1", "latency_ms_ref")


def _resolve_upload_size(file: UploadFile) -> int:
    """取上传文件字节数，不把内容读入内存（与 algorithm.py 同款实现）"""
    size = getattr(file, "size", None)
    if isinstance(size, int) and size >= 0:
        return size
    spooled = file.file
    pos = spooled.tell()
    spooled.seek(0, 2)  # SEEK_END
    size = spooled.tell()
    spooled.seek(pos)
    return size


def _compute_sha256(fileobj) -> str:
    """流式分块计算 SHA-256，不整体载入内存；结束后复位读取位置"""
    fileobj.seek(0)
    digest = hashlib.sha256()
    while True:
        chunk = fileobj.read(SHA256_CHUNK)
        if not chunk:
            break
        digest.update(chunk)
    fileobj.seek(0)
    return digest.hexdigest()


def _parse_json_form(value: str, field: str, expect_list: bool):
    """解析上传表单中的 JSON 字符串字段，失败返回 400"""
    try:
        parsed = json.loads(value)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field} 不是合法的 JSON 字符串",
        )
    if expect_list and not isinstance(parsed, list):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{field} 必须是 JSON 数组")
    if not expect_list and not isinstance(parsed, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{field} 必须是 JSON 对象")
    return parsed


def _get_algorithm_or_404(db: Session, algorithm_id: str) -> Algorithm:
    algorithm = algorithm_service.get_algorithm_by_id(db, algorithm_id)
    if not algorithm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="算法不存在")
    return algorithm


def _record_log(current_user: User, message: str, algorithm_id: str, action: str):
    """操作日志写用户库，失败不影响主流程"""
    try:
        user_db = get_user_db(str(current_user.userid))
        try:
            create_log(user_db, "info", action, message,
                       related_id=algorithm_id, related_type="algorithm")
        finally:
            user_db.close()
    except Exception as e:
        logger.warning(f"记录边缘包日志失败: {e}")


# ============ 多精度包（zip 内嵌 edge-manifest.json）============

def _read_inner_manifest(zfile: zipfile.ZipFile) -> Optional[dict]:
    """读取包内 edge-manifest.json；不存在返回 None（走单精度表单模式）"""
    if INNER_MANIFEST_NAME not in set(zfile.namelist()):
        return None
    try:
        data = json.loads(zfile.read(INNER_MANIFEST_NAME).decode("utf-8"))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{INNER_MANIFEST_NAME} 解析失败: {e}",
        )
    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{INNER_MANIFEST_NAME} 必须是 JSON 对象",
        )
    return data


def _build_variant_zip(zfile: zipfile.ZipFile, prefix: str, config: dict) -> bytes:
    """
    从多精度包抽取单个变体，输出自包含 zip：变体目录下全部条目（去掉前缀）
    + 根目录 config.json（该变体完整元数据，设备解压即知如何加载）。
    """
    entries = [n for n in zfile.namelist() if n.startswith(prefix) and not n.endswith("/")]
    if not entries:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"变体目录 {prefix} 下没有任何文件，请检查 edge-manifest.json 的 prefix",
        )
    with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as out:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as vzip:
            for name in entries:
                vzip.writestr(name[len(prefix):], zfile.read(name))
            vzip.writestr("config.json", json.dumps(config, ensure_ascii=False, indent=2))
        out.seek(0)
        return out.read()


def _split_multi_variant(zfile: zipfile.ZipFile, inner: dict):
    """
    解析内嵌清单，抽取全部变体。

    包内清单结构（成员 B 打包约定）：
    {
      "arch": "resnet50",
      "classes": [...], "class_names_zh": {...}, "input": {...},
      "variants": [
        {"precision": "fp32", "format": "onnx", "backend": "cpu",
         "prefix": "fp32/", "params_m": 25.6, "top1": 0.98, ...},
        {"precision": "int8", "format": "onnx", "prefix": "int8/", ...}
      ]
    }

    返回 (arch, classes, zh_map, input_obj, [变体 dict])，
    每个 dict 含 precision/format/backend/metrics/data(变体zip字节)/sha256。
    """
    arch = inner.get("arch")
    if not arch or not isinstance(arch, str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{INNER_MANIFEST_NAME} 缺少 arch 字段",
        )
    variants = inner.get("variants")
    if not isinstance(variants, list) or not variants:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{INNER_MANIFEST_NAME} 缺少 variants 数组或为空",
        )
    classes = inner.get("classes")
    input_obj = inner.get("input")
    zh_map = inner.get("class_names_zh")
    if not isinstance(classes, list) or not isinstance(input_obj, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{INNER_MANIFEST_NAME} 需要 classes（JSON 数组）与 input（JSON 对象）字段",
        )
    if zh_map is not None and not isinstance(zh_map, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{INNER_MANIFEST_NAME} class_names_zh 必须是 JSON 对象",
        )

    seen: set = set()
    results = []
    for v in variants:
        if not isinstance(v, dict) or not v.get("precision"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="variants[] 每项都需要 precision 字段",
            )
        vp = str(v["precision"])
        if vp in seen:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"variants[] 中 precision 重复: {vp}",
            )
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
        })
    return arch, classes, zh_map, input_obj, results


@router.post("/{algorithm_id}/edge/packages", summary="上传边缘部署包（支持单 zip 多精度）")
async def upload_edge_package(
    algorithm_id: str,
    file: UploadFile = File(...),
    arch: Optional[str] = Form(None),
    precision: Optional[str] = Form(None),
    format: Optional[str] = Form(None),
    backend: str = Form("cpu"),
    params_m: Optional[float] = Form(None),
    flops_g: Optional[float] = Form(None),
    top1: Optional[float] = Form(None),
    macro_f1: Optional[float] = Form(None),
    latency_ms_ref: Optional[float] = Form(None),
    classes: Optional[str] = Form(None),
    class_names_zh: Optional[str] = Form(None),
    input: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_meta_db),
):
    """
    上传边缘部署包，两种模式（按 zip 内容自动识别）：

    多精度模式（推荐）：zip 根目录含 edge-manifest.json，一个包内 N 个精度变体
    （fp32/fp16/int8…），平台拆分逐个入库（每个变体独立可下载），
    并自动把「精度最高」的变体标记为云端部署版本（fp32 > bf16 > fp16 > int8）。

    单精度模式（兼容旧流程）：无 edge-manifest.json，沿用表单字段
    arch/precision/format/classes/input 等。

    共同规则：
    - file_size / sha256 由服务端计算，不信任客户端
    - 同 (arch, precision) 已存在：覆盖写（先删 MinIO 旧对象）
    """
    _get_algorithm_or_404(db, algorithm_id)

    filename = file.filename or ""
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="仅支持 ZIP 格式的边缘包")

    file_size = _resolve_upload_size(file)
    if file_size == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="上传文件为空")
    if file_size > MAX_EDGE_PACKAGE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"边缘包大小 {file_size / (1024 * 1024):.1f} MB 超过上限 1024 MB（1 GB）",
        )

    algorithm = algorithm_service.get_algorithm_by_id(db, algorithm_id)

    file.file.seek(0)
    try:
        zfile = zipfile.ZipFile(file.file)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的 ZIP 文件")

    inner = await run_in_threadpool(_read_inner_manifest, zfile)

    if inner is not None:
        # ============ 多精度模式 ============
        arch_inner, classes_list, zh_map, input_obj, variants = await run_in_threadpool(
            _split_multi_variant, zfile, inner
        )

        registered = []
        for item in variants:
            object_key = f"{algorithm.uuid}/edge/{arch_inner}/{item['precision']}/model.zip"
            old = algorithm_edge_service.get_edge_package(
                db, algorithm_id, arch_inner, item["precision"]
            )
            if old is not None:
                # 覆盖写：先删旧对象（DB 记录由 upsert 同事务替换）
                try:
                    minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, old.object_key)
                except Exception as e:
                    logger.warning(f"删除旧边缘包对象失败（继续覆盖）: {e}")

            await run_in_threadpool(
                minio_client.upload_file,
                MinioClient.ALGORITHMS_BUCKET,
                object_key,
                item["data"],
                "application/zip",
                len(item["data"]),
            )

            record = algorithm_edge_service.upsert_edge_package(
                db,
                algorithm_id,
                arch=arch_inner,
                precision=item["precision"],
                format=item["format"],
                backend=item["backend"],
                object_key=object_key,
                file_size=len(item["data"]),
                sha256=item["sha256"],
                params_m=item.get("params_m"),
                flops_g=item.get("flops_g"),
                top1=item.get("top1"),
                macro_f1=item.get("macro_f1"),
                latency_ms_ref=item.get("latency_ms_ref"),
                classes=json.dumps(classes_list, ensure_ascii=False),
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

        # 新变体集合之外的旧变体清理（同 arch 多精度覆盖上传）
        stale_keys = algorithm_edge_service.delete_edge_packages_except(
            db, algorithm_id, arch_inner, {v["precision"] for v in variants}
        )
        for key in stale_keys:
            try:
                minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, key)
            except Exception as e:
                logger.warning(f"删除旧变体对象失败: {e}")

        # 自动部署精度最高的变体
        deployed = algorithm_edge_service.auto_deploy_highest(db, algorithm_id)

        _record_log(
            current_user,
            f"用户 {current_user.username} 上传多精度边缘包: {arch_inner} "
            f"{[v['precision'] for v in variants]}（{len(variants)} 个变体，"
            f"整包 {file_size / (1024 * 1024):.1f} MB），"
            f"自动部署 {deployed.precision if deployed else '无'}",
            algorithm_id,
            "algorithm.edge_upload",
        )

        return {
            "message": f"多精度边缘包上传成功（{len(registered)} 个变体），已自动部署精度最高版本",
            "arch": arch_inner,
            "variants": registered,
            "deployed": (
                {"arch": deployed.arch, "precision": deployed.precision}
                if deployed else None
            ),
        }

    # ============ 单精度模式（无内嵌清单，沿用表单字段）============
    missing = [
        name for name, value in (
            ("arch", arch), ("precision", precision), ("format", format),
            ("classes", classes), ("input", input),
        ) if not value
    ]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"缺少表单字段: {', '.join(missing)}"
                   f"（多精度包请在 zip 根目录放置 {INNER_MANIFEST_NAME}）",
        )

    classes_list = _parse_json_form(classes, "classes", expect_list=True)
    input_obj = _parse_json_form(input, "input", expect_list=False)
    zh_map = None
    if class_names_zh:
        zh_map = _parse_json_form(class_names_zh, "class_names_zh", expect_list=False)

    # 流式计算哈希（读完复位），随后 MinIO 上传共用同一个 spooled 文件
    sha256 = await run_in_threadpool(_compute_sha256, file.file)

    object_key = f"{algorithm.uuid}/edge/{arch}/{precision}/model.zip"

    old = algorithm_edge_service.get_edge_package(db, algorithm_id, arch, precision)
    if old is not None:
        # 覆盖写：先删旧对象（DB 记录由 upsert 同事务替换）
        try:
            minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, old.object_key)
        except Exception as e:
            logger.warning(f"删除旧边缘包对象失败（继续覆盖）: {e}")

    def _upload() -> None:
        minio_client.upload_file(
            bucket=MinioClient.ALGORITHMS_BUCKET,
            object_name=object_key,
            data=file.file,
            content_type="application/zip",
            length=file_size,
        )

    await run_in_threadpool(_upload)

    record = algorithm_edge_service.upsert_edge_package(
        db,
        algorithm_id,
        arch=arch,
        precision=precision,
        format=format,
        backend=backend,
        object_key=object_key,
        file_size=file_size,
        sha256=sha256,
        params_m=params_m,
        flops_g=flops_g,
        top1=top1,
        macro_f1=macro_f1,
        latency_ms_ref=latency_ms_ref,
        classes=json.dumps(classes_list, ensure_ascii=False),
        class_names_zh=json.dumps(zh_map, ensure_ascii=False) if zh_map else None,
        input=json.dumps(input_obj, ensure_ascii=False),
    )

    # 单精度包即当前唯一版本，自动部署
    deployed = algorithm_edge_service.auto_deploy_highest(db, algorithm_id)

    _record_log(
        current_user,
        f"用户 {current_user.username} 上传边缘包: {arch}/{precision} "
        f"({file_size / (1024 * 1024):.1f} MB, sha256={sha256[:12]}…)",
        algorithm_id,
        "algorithm.edge_upload",
    )

    return {
        "message": "边缘包上传成功，已自动部署",
        "arch": record.arch,
        "precision": record.precision,
        "object_key": record.object_key,
        "file_size": record.file_size,
        "sha256": record.sha256,
        "deployed": (
            {"arch": deployed.arch, "precision": deployed.precision}
            if deployed else None
        ),
    }


@router.get("/{algorithm_id}/edge/packages/{arch}/{precision}/download", summary="下载边缘部署包")
async def download_edge_package(
    algorithm_id: str,
    arch: str,
    precision: str,
    db: Session = Depends(get_meta_db),
):
    """
    下载边缘部署包（契约 C2，公开访问，与现有算法下载一致）

    流式返回 zip；stat 失败时降级为无 Content-Length 流；不存在返回 404。
    """
    _get_algorithm_or_404(db, algorithm_id)
    record = algorithm_edge_service.get_edge_package(db, algorithm_id, arch, precision)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="边缘包不存在")

    try:
        chunks = minio_client.iter_object(MinioClient.ALGORITHMS_BUCKET, record.object_key)

        async def file_streamer():
            try:
                for chunk in chunks:
                    yield chunk
            finally:
                chunks.close()

        size = minio_client.stat_object_size(MinioClient.ALGORITHMS_BUCKET, record.object_key)
        headers = {
            "Content-Disposition": f'attachment; filename="{arch}_{precision}.zip"',
            "Content-Type": "application/zip",
        }
        if size is not None:
            headers["Content-Length"] = str(size)

        return StreamingResponse(file_streamer(), media_type="application/zip", headers=headers)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"边缘包下载失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"边缘包下载失败: {e}",
        )


@router.delete("/{algorithm_id}/edge/packages/{arch}/{precision}", summary="删除边缘部署包")
async def delete_edge_package(
    algorithm_id: str,
    arch: str,
    precision: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_meta_db),
):
    """删除边缘部署包：MinIO 对象 + 数据库记录"""
    _get_algorithm_or_404(db, algorithm_id)
    record = algorithm_edge_service.get_edge_package(db, algorithm_id, arch, precision)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="边缘包不存在")

    try:
        minio_client.remove_object(MinioClient.ALGORITHMS_BUCKET, record.object_key)
    except Exception as e:
        logger.warning(f"删除边缘包对象失败（继续删除记录）: {e}")

    algorithm_edge_service.delete_edge_package(db, algorithm_id, arch, precision)

    _record_log(
        current_user,
        f"用户 {current_user.username} 删除边缘包: {arch}/{precision}",
        algorithm_id,
        "algorithm.edge_delete",
    )
    return {"message": "边缘包已删除", "arch": arch, "precision": precision}


class EdgeDeployRequest(BaseModel):
    """切换云端部署版本请求体"""
    arch: str
    precision: str


@router.put("/{algorithm_id}/edge/deploy", summary="切换云端部署的边缘包")
async def set_deployed_edge_package(
    algorithm_id: str,
    request: EdgeDeployRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_meta_db),
):
    """
    手动切换云端部署版本（默认上传时自动部署精度最高的变体）。

    部署版本会体现在 manifest 顶层 deployed_model 与各 model 的 deployed 字段，
    边缘设备以此作为默认加载目标；也可继续用 load_model 指令临时加载其他版本。
    """
    _get_algorithm_or_404(db, algorithm_id)
    record = algorithm_edge_service.get_edge_package(
        db, algorithm_id, request.arch, request.precision
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"边缘包不存在: {request.arch}/{request.precision}",
        )

    algorithm_edge_service.set_deployed(db, algorithm_id, record)

    _record_log(
        current_user,
        f"用户 {current_user.username} 切换云端部署版本: {request.arch}/{request.precision}",
        algorithm_id,
        "algorithm.edge_deploy",
    )
    return {
        "message": "云端部署版本已切换",
        "deployed": {
            "arch": record.arch,
            "precision": record.precision,
            "download_url": f"/api/algorithms/{algorithm_id}/edge/packages/{record.arch}/{record.precision}/download",
        },
    }


@router.get("/{algorithm_id}/edge/manifest", summary="获取边缘模型清单（manifest）")
async def get_edge_manifest(
    algorithm_id: str,
    db: Session = Depends(get_meta_db),
):
    """
    下发边缘模型清单（契约 C1，公开访问，裸 JSON 不套信封）

    - models[] 按 list_edge_packages 记录拼装，arch+precision 唯一
    - deployed_model 为云端当前部署版本（默认精度最高的变体，
      可经 PUT /{id}/edge/deploy 手动切换）；各 model 的 deployed 布尔同步
    - updated_at 取所有边缘包中最大的 created_at；无包时取当前时间
    - name 取 algorithms.name，task 固定 classification
    """
    algorithm = _get_algorithm_or_404(db, algorithm_id)

    records = algorithm_edge_service.list_edge_packages(db, algorithm_id)
    deployed = algorithm_edge_service.get_deployed(db, algorithm_id)

    models = []
    max_created = None
    for r in records:
        if max_created is None or (r.created_at and r.created_at > max_created):
            max_created = r.created_at
        models.append({
            "arch": r.arch,
            "precision": r.precision,
            "format": r.format,
            "backend": r.backend,
            "object_key": r.object_key,
            "download_url": f"/api/algorithms/{algorithm_id}/edge/packages/{r.arch}/{r.precision}/download",
            "file_size": r.file_size,
            "sha256": r.sha256,
            "params_m": r.params_m,
            "flops_g": r.flops_g,
            "top1": r.top1,
            "macro_f1": r.macro_f1,
            "latency_ms_ref": r.latency_ms_ref,
            "classes": json.loads(r.classes) if r.classes else [],
            "class_names_zh": json.loads(r.class_names_zh) if r.class_names_zh else None,
            "input": json.loads(r.input) if r.input else {},
            "deployed": bool(r.is_deployed),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })

    updated_at = (max_created or datetime.now(timezone.utc)).isoformat()

    return {
        "schema_version": "1.0",
        "algorithm_id": algorithm_id,
        "algorithm_uuid": algorithm.uuid,
        "name": algorithm.name,
        "task": "classification",
        "updated_at": updated_at,
        "deployed_model": (
            {
                "arch": deployed.arch,
                "precision": deployed.precision,
                "download_url": f"/api/algorithms/{algorithm_id}/edge/packages/{deployed.arch}/{deployed.precision}/download",
            }
            if deployed else None
        ),
        "models": models,
    }
