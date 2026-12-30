"""
MinIO 客户端 - 专门用于算法存储
"""

import os
from pathlib import Path
from dotenv import load_dotenv
import logging
import io
from typing import BinaryIO, Iterator, Optional, Union

# 加载环境变量
project_root = Path(__file__).parent.parent.parent
load_dotenv(os.path.join(project_root, '.env'))

logger = logging.getLogger(__name__)


class MinioClient:
    """算法存储 MinIO 客户端"""

    # 存储桶名称
    ALGORITHMS_BUCKET = "algorithms"

    # MinIO 配置
    MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "localhost")
    MINIO_PORT = os.getenv("MINIO_PORT", "9100")
    # 后端内部读写优先走内网/本机地址，避免绕公网域名造成带宽自竞争与首包抖动
    MINIO_INTERNAL_ENDPOINT = os.getenv("MINIO_INTERNAL_ENDPOINT") or MINIO_ENDPOINT
    MINIO_INTERNAL_PORT = os.getenv("MINIO_INTERNAL_PORT") or MINIO_PORT
    MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY")
    MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY")
    MINIO_SECURE = os.getenv("MINIO_SECURE", "false").lower() == "true"
    # 预签名专用公网 host（不带端口/协议）：必须与浏览器实际访问的 Host 一致，
    # 即 Nginx 反代 /minio/ 时透传的 $host。缺省回退 MINIO_ENDPOINT（需为公网域名）。
    MINIO_PUBLIC_ENDPOINT = os.getenv("MINIO_PUBLIC_ENDPOINT", "")

    def __init__(self):
        """初始化 MinIO 客户端"""
        try:
            from minio import Minio

            self._client = Minio(
                f"{self.MINIO_INTERNAL_ENDPOINT}:{self.MINIO_INTERNAL_PORT}",
                access_key=self.MINIO_ACCESS_KEY,
                secret_key=self.MINIO_SECRET_KEY,
                secure=self.MINIO_SECURE
            )
            # 预签名客户端：绑定公网 host（浏览器侧地址），延迟创建
            self._presign_client = None

            # 确保算法存储桶存在
            self._ensure_bucket_exists(self.ALGORITHMS_BUCKET)

            logger.info(
                f"算法存储 MinIO 客户端初始化成功 - endpoint={self.MINIO_INTERNAL_ENDPOINT}:"
                f"{self.MINIO_INTERNAL_PORT}, 存储桶: {self.ALGORITHMS_BUCKET}"
            )

        except ImportError:
            logger.error("未安装 minio 库")
            raise
        except Exception as e:
            logger.error(f"MinIO 初始化失败: {e}")
            raise

    def _ensure_bucket_exists(self, bucket_name: str):
        """确保存储桶存在"""
        try:
            if not self._client.bucket_exists(bucket_name):
                logger.info(f"存储桶 {bucket_name} 不存在，正在创建...")
                self._client.make_bucket(bucket_name)
                logger.info(f"存储桶 {bucket_name} 创建成功")
        except Exception as e:
            logger.error(f"检查/创建存储桶失败: {e}")
            raise

    def upload_file(
        self,
        bucket: str,
        object_name: str,
        data: Union[bytes, bytearray, BinaryIO],
        content_type: str = "application/zip",
        length: Optional[int] = None,
    ) -> int:
        """
        上传文件到 MinIO（支持 bytes 与 file-like 流式对象）

        Args:
            bucket: 存储桶名称
            object_name: 对象名称
            data: 文件数据；bytes/bytearray，或实现了 read() 的 file-like 对象
            content_type: 内容类型
            length: 字节数；data 为 bytes 时可省略，file-like 时必须显式提供

        Returns:
            实际上传的字节数

        Note:
            file-like 分支不做任何整块读取，1GB 级大包不会驻留内存。
        """
        if isinstance(data, (bytes, bytearray)):
            length = len(data) if length is None else length
            stream: BinaryIO = io.BytesIO(data)
        else:
            stream = data
            if length is None:
                raise ValueError("file-like 数据必须显式提供 length")

        try:
            self._client.put_object(
                bucket_name=bucket,
                object_name=object_name,
                data=stream,
                length=length,
                content_type=content_type
            )
            logger.info(f"文件上传成功: {bucket}/{object_name} ({length} bytes)")
            return length
        except Exception as e:
            logger.error(f"文件上传失败: {e}")
            raise

    def get_object(self, bucket: str, object_name: str) -> bytes:
        """
        获取文件内容
        
        Args:
            bucket: 存储桶名称
            object_name: 对象名称
        
        Returns:
            文件二进制数据
        """
        try:
            response = self._client.get_object(bucket, object_name)
            data = response.read()
            response.close()
            response.release_conn()
            return data
        except Exception as e:
            logger.error(f"获取文件失败: {e}")
            raise

    def remove_object(self, bucket: str, object_name: str):
        """
        删除文件
        
        Args:
            bucket: 存储桶名称
            object_name: 对象名称
        """
        try:
            self._client.remove_object(bucket, object_name)
            logger.info(f"文件删除成功: {bucket}/{object_name}")
        except Exception as e:
            logger.error(f"删除文件失败: {e}")
            raise

    def get_presigned_url(self, bucket: str, object_name: str, expires: int = 3600) -> str:
        """
        生成预签名URL

        Args:
            bucket: 存储桶名称
            object_name: 对象名称
            expires: 过期时间(秒)

        Returns:
            预签名URL
        """
        try:
            from datetime import timedelta
            # 预签名 URL 给外部访问时使用对外端点；与内部端点相同时复用客户端
            signer = self._client
            if (
                self.MINIO_INTERNAL_ENDPOINT != self.MINIO_ENDPOINT
                or self.MINIO_INTERNAL_PORT != self.MINIO_PORT
            ):
                from minio import Minio
                signer = Minio(
                    f"{self.MINIO_ENDPOINT}:{self.MINIO_PORT}",
                    access_key=self.MINIO_ACCESS_KEY,
                    secret_key=self.MINIO_SECRET_KEY,
                    secure=self.MINIO_SECURE,
                )
            url = signer.presigned_get_object(
                bucket_name=bucket,
                object_name=object_name,
                expires=timedelta(seconds=expires)
            )
            return url
        except Exception as e:
            logger.error(f"生成预签名URL失败: {e}")
            raise

    def iter_object(
        self,
        bucket: str,
        object_name: str,
        # 4MB：proxy_buffering off 时 Nginx 逐块转发，块越大 syscall/事件循环
        # 调度次数越少，大文件下载吞吐越高
        chunk_size: int = 4 * 1024 * 1024,
        offset: int = 0,
        length: int = 0,
    ) -> Iterator[bytes]:
        """流式读取对象 chunk（生成器，支持 MinIO Range offset/length）。

        - `offset=0, length=0` 读取整个对象；length>0 读取从 offset 起 length 字节
        - 调用方应 `iter.close()` 或消费完退出 with 块，触发底层 response.release_conn()
        - generator 被 GC 时 finally 也会兜底释放（但不保证立即）
        """
        kwargs = {}
        if offset or length:
            kwargs["offset"] = offset
            kwargs["length"] = length
        response = self._client.get_object(bucket, object_name, **kwargs)
        try:
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                response.close()
                response.release_conn()
            except Exception:
                pass

    def stat_object_size(self, bucket: str, object_name: str) -> Optional[int]:
        """查询对象字节大小；不可用时返回 None（调用方降级到无 Content-Length 流）。"""
        try:
            return self._client.stat_object(bucket, object_name).size
        except Exception as e:
            logger.warning(f"stat_object 失败 {bucket}/{object_name}: {e}")
            return None

    def presigned_download_url(
        self, object_name: str, expires_seconds: int = 7200
    ) -> Optional[str]:
        """生成浏览器直连 MinIO 的预签名下载 URL（数据面绕过 FastAPI）。

        - 签名 Host 使用公网域名（与 Nginx proxy_set_header Host $host 一致），
          数据经 Nginx /minio/ 反代到本机 MinIO，只过一层 Nginx，不再经过 Python
        - Range 请求无需参与签名，前端的并行分块下载照常可用
        - 仅在配置了公网域名时可用（localhost/127.0.0.1 场景返回 None，调用方降级）
        - 失败返回 None，调用方降级走代理下载路径
        """
        try:
            from datetime import timedelta

            client = self._get_presign_client()
            if client is None:
                return None
            url = client.presigned_get_object(
                self.ALGORITHMS_BUCKET, object_name,
                expires=timedelta(seconds=expires_seconds),
            )
            return self._to_public_url(url)
        except Exception as e:
            logger.warning(f"生成预签名 URL 失败 {object_name}: {e}")
            return None

    def _get_presign_client(self):
        """预签名专用客户端：绑定公网 host（443/https，经 Nginx 反代）"""
        if self._presign_client is not None:
            return self._presign_client
        host = (self.MINIO_PUBLIC_ENDPOINT or self.MINIO_ENDPOINT or "").strip()
        hostname = host.split(":", 1)[0].strip().lower()
        if not host or hostname in ("localhost", "127.0.0.1", "::1"):
            logger.info("未配置 MinIO 公网域名，预签名直连下载不可用（降级代理下载）")
            return None
        from minio import Minio

        self._presign_client = Minio(
            host,
            access_key=self.MINIO_ACCESS_KEY,
            secret_key=self.MINIO_SECRET_KEY,
            secure=True,
            # 指定 region 跳过 presign 时的 GetBucketLocation 网络查询
            #（该查询打到 Nginx 会拿到 HTML 而报 XML 解析错误）；
            # MinIO 默认 region 即 us-east-1，签名校验一致
            region="us-east-1",
        )
        return self._presign_client

    def _to_public_url(self, url: str) -> str:
        """把预签名 URL 改写为走 Nginx /minio/ 反代的浏览器地址。

        签名只覆盖 MinIO 收到的路径（/桶名/对象名）与 query，
        Nginx 前缀 /minio 不参与签名，因此改写安全。
        """
        from urllib.parse import urlsplit, urlunsplit

        parts = urlsplit(url)
        return urlunsplit((parts.scheme, parts.netloc, "/minio" + parts.path, parts.query, ""))

    def list_object_sizes(self, bucket: str, prefix: str = "") -> list[dict]:
        """
        列举桶内对象的名称与字节数（只读，用于管理员用量统计）。

        Args:
            bucket: 桶名
            prefix: 对象名前缀，如 user_{user_id}/ 或 {algorithm_uuid}/

        Returns:
            [{"name": str, "size": int}, ...]；桶不存在或查询失败时返回空列表
        """
        try:
            objects = self._client.list_objects(bucket, prefix=prefix or None, recursive=True)
            return [
                {
                    "name": obj.object_name,
                    "size": int(obj.size or 0),
                }
                for obj in objects
                if getattr(obj, "object_name", None)
            ]
        except Exception as e:
            logger.warning(f"列举对象失败 {bucket}/{prefix}: {e}")
            return []

    def remove_objects(self, bucket: str, object_names: list[str]) -> list[str]:
        """批量删除对象，返回删除失败项；全部成功时返回空列表。"""
        names = [name for name in (object_names or []) if name]
        if not names:
            return []
        try:
            from minio.deleteobjects import DeleteObject

            errors = list(
                self._client.remove_objects(
                    bucket, [DeleteObject(name) for name in names]
                )
            )
            failed = [f"{err.name}: {err}" for err in errors]
            if failed:
                logger.warning(f"批量删除对象存在失败项 {bucket}: {failed}")
            return failed
        except Exception as e:
            logger.warning(f"批量删除对象失败 {bucket}: {e}")
            return [str(e)]


# 全局单例
_minio_client: Optional["MinioClient"] = None


def get_minio_client() -> "MinioClient":
    """获取 MinIO 客户端单例（懒加载：仅在首次调用时才连接 MinIO）。"""
    global _minio_client
    if _minio_client is None:
        _minio_client = MinioClient()
    return _minio_client


class _LazyMinioProxy:
    """惰性代理：访问任意属性时才真正实例化 MinioClient。

    替换原先 `minio_client = get_minio_client()` 的模块顶层副作用，
    让 `from storage.minio_client import minio_client` 不再因为 MinIO 不可达
    而导致后端启动失败。所有方法调用（包括 ._client 直访）都通过 __getattr__
    转发到底层真实实例。
    """

    def __getattr__(self, name):
        return getattr(get_minio_client(), name)


# 保留同名符号；调用方继续用 `minio_client.xxx(...)` 即可，无需改导入
minio_client = _LazyMinioProxy()