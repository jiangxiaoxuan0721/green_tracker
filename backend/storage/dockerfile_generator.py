"""
Dockerfile 生成器 - 根据算法包自动生成 Dockerfile
"""

import os
import yaml
import logging
from typing import Dict, Any, Tuple

logger = logging.getLogger(__name__)

# 基础镜像映射
# 注意：onnx 框架不能用不存在的镜像名（曾用 "onnx/onnxruntime:latest"，
# Docker Hub 无此仓库，构建在 FROM 第一步就失败、秒级报"构建失败"）。
# 统一用 python:3.11-slim，onnxruntime 作为平台运行时依赖在构建时装入。
BASE_IMAGES = {
    "pytorch": "pytorch/pytorch:2.0.1-cuda11.7-cudnn8-runtime",
    "tensorflow": "tensorflow/tensorflow:2.13.0-gpu",
    "onnx": "python:3.11-slim",
    "opencv": "python:3.9-slim",
    "python": "python:3.9-slim"
}

# 端口范围
CONTAINER_PORT_START = 8001
CONTAINER_PORT_END = 8100


class DockerfileGenerator:
    """Dockerfile 生成器"""

    def __init__(self):
        self.port_counter = CONTAINER_PORT_START

    def reset_port_counter(self):
        """重置端口计数器"""
        self.port_counter = CONTAINER_PORT_START

    def generate_dockerfile(
        self,
        algorithm_dir: str,
        algorithm_uuid: str,
        framework: str = "python"
    ) -> Tuple[str, None]:
        """
        生成 Dockerfile 内容
        
        Args:
            algorithm_dir: 算法解压后的目录
            algorithm_uuid: 算法UUID
            framework: 框架类型
        
        Returns:
            Dockerfile 内容字符串
        """
        # 选择基础镜像
        base_image = BASE_IMAGES.get(framework, BASE_IMAGES["python"])

        # 解析 algorithm.yaml 获取依赖
        requirements = self._parse_requirements(algorithm_dir)

        # 平台保证的服务运行时依赖：基础镜像普遍不含 uvicorn/fastapi，而 CMD
        # 是 python -m uvicorn src.predict:app —— 缺失会导致容器启动即崩溃、
        # 无限重启（No module named uvicorn）。onnx 框架再代装 onnxruntime：
        # 算法包的 requirements.txt 通常只列业务依赖，predict.py 却要 import 它。
        runtime_deps = "uvicorn fastapi onnxruntime" if framework == "onnx" else "uvicorn fastapi"

        # 生成 Dockerfile
        dockerfile = f"""# 自动生成的 Dockerfile
# 算法: {algorithm_uuid}
# 框架: {framework}

FROM {base_image}

# 设置工作目录
WORKDIR /app

# 设置环境变量
ENV PYTHONUNBUFFERED=1

# 安装系统依赖
# libgl1：Debian bookworm（python:3.11-slim）已移除 libgl1-mesa-glx 旧包名，
# libgl1 在 bullseye/jammy/bookworm 均可用
RUN apt-get update && apt-get install -y \\
    curl \\
    libgl1 \\
    libglib2.0-0 \\
    && rm -rf /var/lib/apt/lists/*

# 复制算法代码
COPY . /app/

# 安装 Python 依赖
RUN pip install --no-cache-dir {runtime_deps} && \\
    if [ -f /app/requirements.txt ]; then \\
    pip install --no-cache-dir -r requirements.txt; \\
    fi

# 暴露端口
EXPOSE 8000

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \\
    CMD curl -f http://localhost:8000/health || exit 1

# 安装 curl（用于健康检查）
RUN if ! command -v curl &> /dev/null; then \\
    apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*; \\
    fi

# 启动命令 - 容器内部端口固定为8000
CMD ["python", "-m", "uvicorn", "src.predict:app", "--host", "0.0.0.0", "--port", "8000"]
"""
        logger.info(f"生成 Dockerfile，容器内部端口固定为8000")
        return dockerfile, None  # 不再返回端口，容器内部固定为8000

    def _parse_requirements(self, algorithm_dir: str) -> Dict[str, Any]:
        """解析算法目录获取依赖信息"""
        requirements = {
            "packages": [],
            "framework": "python"
        }

        # 读取 algorithm.yaml
        yaml_path = os.path.join(algorithm_dir, "algorithm.yaml")
        if os.path.exists(yaml_path):
            try:
                with open(yaml_path, 'r', encoding='utf-8') as f:
                    config = yaml.safe_load(f)
                    if config:
                        requirements['framework'] = config.get('framework', 'python')
                        requirements['input_type'] = config.get('input', {}).get('type', 'image')
                        requirements['output_type'] = config.get('output', {}).get('type', 'json')
                        requirements['name'] = config.get('name', 'Algorithm')
                        requirements['version'] = config.get('version', '1.0.0')
            except Exception as e:
                logger.warning(f"解析 algorithm.yaml 失败: {e}")

        return requirements


# 全局单例
_dockerfile_generator = None


def get_dockerfile_generator() -> DockerfileGenerator:
    """获取 Dockerfile 生成器单例"""
    global _dockerfile_generator
    if _dockerfile_generator is None:
        _dockerfile_generator = DockerfileGenerator()
    return _dockerfile_generator