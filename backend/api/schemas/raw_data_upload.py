from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import Enum

from .raw_data import FreeTagInput


class DataType(str, Enum):
    """数据类型枚举"""
    ENVIRONMENTAL = "environmental"  # 环境数据
    SOIL = "soil"  # 土壤数据
    FILE = "file"  # 文件数据（包括图像、视频等所有存储在MinIO中的文件）


class DataSubType(str, Enum):
    """数据子类型枚举"""
    # FILE 类型的子类型
    RGB = "rgb"  # RGB图像
    NIR = "nir"  # 近红外图像
    RED_EDGE = "red_edge"  # 红边图像
    THERMAL = "thermal"  # 热成像
    MULTISPECTRAL = "multispectral"  # 多光谱
    VIDEO = "video"  # 视频

    # ENVIRONMENTAL 类型的子类型
    TEMPERATURE = "temperature"  # 温度
    HUMIDITY = "humidity"  # 湿度
    CO2 = "co2"  # 二氧化碳浓度
    LIGHT = "light"  # 光照强度
    PRESSURE = "pressure"  # 气压

    # SOIL 类型的子类型
    MOISTURE = "moisture"  # 土壤湿度
    PH = "ph"  # 土壤酸碱度
    EC = "ec"  # 电导率
    TEMPERATURE_SOIL = "temperature_soil"  # 土壤温度


class DataUnit(str, Enum):
    """数据单位枚举"""
    # 温度单位
    CELSIUS = "°C"  # 摄氏度
    FAHRENHEIT = "°F"  # 华氏度

    # 湿度单位
    PERCENT = "%"  # 百分比

    # 浓度单位
    PPM = "ppm"  # 百万分比

    # 光照单位
    LUX = "lux"  # 勒克斯

    # 气压单位
    HPA = "hPa"  # 百帕
    KPA = "kPa"  # 千帕

    # 长度单位
    CM = "cm"  # 厘米
    M = "m"  # 米

    # 电导率单位
    US_CM = "μS/cm"  # 微西门子每厘米
    DS_M = "dS/m"  # 分西门子每米

    # pH值
    PH = "pH"  # pH值（无量纲）


# 数据子类型到单位的映射表
SUBTYPE_UNIT_MAP = {
    # 环境数据
    DataSubType.TEMPERATURE: DataUnit.CELSIUS,
    DataSubType.HUMIDITY: DataUnit.PERCENT,
    DataSubType.CO2: DataUnit.PPM,
    DataSubType.LIGHT: DataUnit.LUX,
    DataSubType.PRESSURE: DataUnit.HPA,
    # 土壤数据
    DataSubType.MOISTURE: DataUnit.PERCENT,
    DataSubType.PH: DataUnit.PH,
    DataSubType.EC: DataUnit.US_CM,
    DataSubType.TEMPERATURE_SOIL: DataUnit.CELSIUS,
}


class UploadDataRequest(BaseModel):
    """数字数据上传请求模型"""
    session_id: str = Field(..., description="采集会话ID")
    data_type: DataType = Field(..., description="数据类型")
    data_subtype: DataSubType = Field(..., description="数据子类型")
    data_value: str = Field(..., description="数据值（数值）")
    capture_time: Optional[datetime] = Field(None, description="采集时间")
    location_geom: Optional[str] = Field(None, description="位置几何信息（WKT格式）")
    altitude_m: Optional[float] = Field(None, description="采集高度（米）")
    heading: Optional[float] = Field(None, description="朝向（度）")
    sensor_meta: Optional[Dict[str, Any]] = Field(None, description="传感器元数据")
    quality_score: Optional[float] = Field(None, description="质量评分（0-1）")
    is_valid: Optional[bool] = Field(True, description="是否有效")
    validation_notes: Optional[str] = Field(None, description="验证备注")
    # 上传时直接给数据打标（一条数据可挂多个标签）
    tag_ids: Optional[List[str]] = Field(None, description="标签组体系中的标签ID列表")
    tags: Optional[List[FreeTagInput]] = Field(None, description="自由文本标签列表")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "session_id": "550e8400-e29b-41d4-a716-446655440000",
                "data_type": "environmental",
                "data_subtype": "temperature",
                "data_value": "25.5",
                "capture_time": "2024-01-15T10:30:00",
                "location_geom": "POINT(116.397428 39.90923)",
                "altitude_m": 100.0
            }
        }
    }


class UploadFileResponse(BaseModel):
    """文件上传响应模型"""
    data_id: str = Field(..., description="数据ID")
    object_key: str = Field(..., description="MinIO对象路径")
    access_url: str = Field(..., description="访问URL")
    data_type: DataType = Field(..., description="数据类型")
    data_subtype: DataSubType = Field(..., description="数据子类型")
    file_size_bytes: int = Field(..., description="文件大小（字节）")
    file_size_mb: float = Field(..., description="文件大小（MB）")
    data_format: str = Field(..., description="数据格式")
    upload_time: str = Field(..., description="上传时间")
    # 随附标签的写入结果
    tags_applied: int = Field(0, description="成功写入的标签数")
    tags_skipped: List[str] = Field(default_factory=list, description="被忽略的标签（不存在或已存在）")
    tags_error: Optional[str] = Field(None, description="标签写入失败的原因；成功时为空")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "data_id": "data-uuid",
                "object_key": "raw/images/uuid_timestamp.jpg",
                "access_url": "http://minio.example.com/...",
                "data_type": "file",
                "data_subtype": "rgb",
                "file_size_bytes": 1024000,
                "file_size_mb": 1.02,
                "data_format": "jpeg",
                "upload_time": "2024-01-15T10:30:00"
            }
        }
    }


# ===== 边缘推理上报（契约 C4）子模型 =====

class InferenceModelInfo(BaseModel):
    """产生推理结果的模型信息"""
    arch: str = Field(..., description="架构标识，如 vit_b16")
    precision: str = Field(..., description="精度档位，如 int8")
    format: Optional[str] = Field(None, description="权重格式 onnx/rknn/pth")
    backend: Optional[str] = Field(None, description="推理后端 cpu/npu")


class InferenceTopKItem(BaseModel):
    """Top-K 预测项"""
    label: str = Field(..., description="类别英文标识")
    confidence: float = Field(..., description="置信度")


class InferenceResult(BaseModel):
    """推理结果主体"""
    label: str = Field(..., description="预测类别英文标识")
    label_zh: Optional[str] = Field(None, description="预测类别中文名，空时上报端回落用 label")
    confidence: float = Field(..., description="置信度")
    top3: Optional[List[InferenceTopKItem]] = Field(None, description="Top-3 预测")


class InferenceMetrics(BaseModel):
    """推理耗时/资源指标"""
    preprocess_ms: Optional[float] = Field(None, description="预处理耗时（毫秒）")
    inference_ms: Optional[float] = Field(None, description="推理耗时（毫秒）")
    peak_rss_mb: Optional[float] = Field(None, description="峰值内存（MB）")


class InferenceAlert(BaseModel):
    """本地告警判定"""
    triggered: bool = Field(..., description="是否触发本地告警")
    threshold: Optional[float] = Field(None, description="告警置信度阈值")


class UploadDataResponse(BaseModel):
    """数字数据上传响应模型"""
    data_id: str = Field(..., description="数据ID")
    data_type: DataType = Field(..., description="数据类型")
    data_subtype: DataSubType = Field(..., description="数据子类型")
    data_value: str = Field(..., description="数据值")
    upload_time: str = Field(..., description="上传时间")
    # 随附标签的写入结果
    tags_applied: int = Field(0, description="成功写入的标签数")
    tags_skipped: List[str] = Field(default_factory=list, description="被忽略的标签（不存在或已存在）")
    tags_error: Optional[str] = Field(None, description="标签写入失败的原因；成功时为空")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "data_id": "data-uuid",
                "data_type": "environmental",
                "data_subtype": "temperature",
                "data_value": "25.5",
                "upload_time": "2024-01-15T10:30:00"
            }
        }
    }


class InferenceReportRequest(BaseModel):
    """
    边缘推理结果上报请求（契约 C4，任务书 A 任务 5）

    设备端本地推理完成后，经 POST /api/raw-data/{raw_data_id}/inference 上报。
    落库行为见 raw_data.py：file_meta 合并 inference 键 + AI 标签 + 状态置 completed。
    """
    image: str = Field(..., description="图片文件名（仅记录，不参与落库字段）")
    model: InferenceModelInfo
    result: InferenceResult
    metrics: Optional[InferenceMetrics] = None
    alert: Optional[InferenceAlert] = None
    inferred_at: Optional[str] = Field(None, description="推理完成时间 ISO 8601")


__all__ = [
    "DataType",
    "DataSubType",
    "DataUnit",
    "UploadDataRequest",
    "UploadFileResponse",
    "UploadDataResponse",
    "InferenceReportRequest"
]
