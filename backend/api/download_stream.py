"""MinIO 对象流式下载响应（支持 HTTP Range / 206 / 断点续传）。"""

from typing import Dict, Optional

from fastapi.responses import Response, StreamingResponse

from storage.minio_client import MinioClient, minio_client


def parse_range_header(range_header: Optional[str], total_size: int):
    """
    解析单段 Range 头（bytes=start-end / bytes=start- / bytes=-suffix）。

    返回 (start, end) 闭区间；无 Range 返回 None；不合法/越界抛 ValueError。
    """
    if not range_header:
        return None
    if total_size <= 0:
        raise ValueError("empty object")
    value = range_header.strip()
    if not value.lower().startswith("bytes="):
        raise ValueError("unsupported range unit")
    spec = value[6:].strip()
    if not spec or "," in spec:
        raise ValueError("multiple or empty range")
    if spec.startswith("-"):
        suffix = int(spec[1:])
        if suffix <= 0:
            raise ValueError("invalid suffix range")
        start = max(0, total_size - suffix)
        end = total_size - 1
    else:
        parts = spec.split("-", 1)
        if len(parts) != 2 or not parts[0]:
            raise ValueError("invalid range")
        start = int(parts[0])
        end = int(parts[1]) if parts[1] else total_size - 1
        if start < 0 or start >= total_size:
            raise ValueError("range start out of bounds")
        end = min(end, total_size - 1)
        if end < start:
            raise ValueError("range end before start")
    return start, end


def _streaming_response(object_key: str, headers: Dict[str, str], offset: int = 0,
                        length: int = 0, status_code: int = 200) -> StreamingResponse:
    chunks = minio_client.iter_object(
        MinioClient.ALGORITHMS_BUCKET, object_key, offset=offset, length=length
    )

    # 同步生成器：Starlette 会在线程池中逐块拉取，避免 MinIO 阻塞读取卡住事件循环
    def file_streamer():
        try:
            for chunk in chunks:
                yield chunk
        finally:
            chunks.close()

    return StreamingResponse(
        file_streamer(),
        status_code=status_code,
        media_type="application/zip",
        headers=headers,
    )


def streaming_object_response(object_key: str, base_headers: Dict[str, str],
                              range_header: Optional[str] = None) -> Response:
    """
    构造公开下载响应：
    - 无 Range：200 + Content-Length + Accept-Ranges: bytes
    - 合法 Range：206 + Content-Range + 分段 Content-Length
    - Range 越界/非法：416 + Content-Range: bytes */total
    - 取不到对象大小时降级为无 Content-Length 的 200 流
    """
    headers = dict(base_headers)
    headers["Accept-Ranges"] = "bytes"
    size = minio_client.stat_object_size(MinioClient.ALGORITHMS_BUCKET, object_key)
    if size is None:
        return _streaming_response(object_key, headers)

    try:
        byte_range = parse_range_header(range_header, size)
    except ValueError:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )

    if byte_range is None:
        headers["Content-Length"] = str(size)
        return _streaming_response(object_key, headers)

    start, end = byte_range
    length = end - start + 1
    headers["Content-Length"] = str(length)
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return _streaming_response(
        object_key, headers, offset=start, length=length, status_code=206
    )
