"""
算法容器调用 - 把图片发给算法广场中运行中的算法容器并返回推理结果

算法容器由平台在上传后自动构建并常驻运行，对外提供 POST /predict（multipart 字段 file）。
在线推理接口与云端算法打标都经由这里调用，保证超时与错误口径一致。
"""

import logging
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)

# 与算法开发约定一致：单次推理最长 60 秒
PREDICT_TIMEOUT_SECONDS = 60.0


class PredictError(Exception):
    """调用算法容器失败；status_code 为应返回给调用方的 HTTP 状态码"""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def container_predict_url(algorithm) -> Optional[str]:
    """算法容器的 /predict 地址；未部署或未分配端口时返回 None"""
    port = getattr(algorithm, "container_port", None)
    if not port:
        return None
    return f"http://localhost:{port}/predict"


async def call_algorithm_predict(
    algorithm,
    image_bytes: bytes,
    filename: Optional[str] = None,
    content_type: Optional[str] = None,
) -> Dict[str, Any]:
    """
    向算法容器发送一张图片，返回容器给出的 JSON 结果（结构由各算法自定义，平台不解释）

    Raises:
        PredictError: 容器地址未配置（500）、无法连接（503）、超时或中断（504）、
                      容器返回非 200（透传状态码）
    """
    url = container_predict_url(algorithm)
    if not url:
        raise PredictError(500, "算法容器端口未配置")

    files = {'file': (filename or "image", image_bytes, content_type or "application/octet-stream")}
    try:
        async with httpx.AsyncClient(timeout=PREDICT_TIMEOUT_SECONDS) as client:
            response = await client.post(url, files=files)
    except httpx.ConnectError as e:
        logger.error(f"[算法容器] 无法连接 {url}: {e}")
        raise PredictError(503, f"无法连接到算法服务，请检查算法是否正常运行。容器地址: {url}")
    except (httpx.TimeoutException, httpx.ReadError) as e:
        logger.error(f"[算法容器] 响应超时/中断 {url}: {e}")
        raise PredictError(504, "算法服务响应超时，可能正在处理中，请稍后重试。")

    if response.status_code != 200:
        logger.error(f"算法容器返回错误: {response.status_code} - {response.text}")
        raise PredictError(response.status_code, f"算法推理失败: {response.text}")

    try:
        return response.json()
    except ValueError as e:
        raise PredictError(502, f"算法返回的内容不是合法 JSON: {e}")
