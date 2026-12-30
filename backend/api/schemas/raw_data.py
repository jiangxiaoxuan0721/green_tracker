from pydantic import BaseModel, Field, field_validator
from typing import List, Optional, Dict, Any
from datetime import datetime

# 合法的数据大类
VALID_DATA_TYPES = {"environmental", "soil", "file"}


class FreeTagInput(BaseModel):
    """上传时携带的自由文本标签（不依赖标签组体系，适合设备端）"""
    tag_category: str = Field(..., description="标签类别，如：病虫害")
    tag_value: str = Field(..., description="标签值，如：蚜虫")
    confidence: Optional[float] = Field(None, description="置信度（0-1）")


class RawDataRequest(BaseModel):
    """原始数据请求模型"""
    session_id: str = Field(..., description="采集会话ID")
    data_type: str = Field(..., description="数据大类：environmental(环境数据)/soil(土壤数据)/file(文件数据)")
    data_value: str = Field(..., description="数据值")
    data_subtype: Optional[str] = Field(None, description="数据子类")
    data_unit: Optional[str] = Field(None, description="数据单位")
    data_format: Optional[str] = Field(None, description="数据格式")
    bucket_name: Optional[str] = Field(None, description="MinIO bucket名称")
    object_key: Optional[str] = Field(None, description="MinIO对象路径")
    location_geom: Optional[str] = Field(None, description="位置几何信息")
    altitude_m: Optional[float] = Field(None, description="采集高度")
    heading: Optional[float] = Field(None, description="朝向")
    sensor_meta: Optional[Dict[str, Any]] = Field(None, description="传感器元数据")
    file_meta: Optional[Dict[str, Any]] = Field(None, description="文件元数据")
    acquisition_meta: Optional[Dict[str, Any]] = Field(None, description="采集元数据")
    quality_score: Optional[float] = Field(None, description="质量评分")
    quality_flags: Optional[Any] = Field(None, description="质量标记")
    checksum: Optional[str] = Field(None, description="文件校验值")
    is_valid: Optional[bool] = Field(True, description="是否有效")
    validation_notes: Optional[str] = Field(None, description="验证备注")
    capture_time: Optional[datetime] = Field(None, description="采集时间")
    # 上传时直接给数据打标（一条数据可挂多个标签）；两种形式可同时使用
    tag_ids: Optional[List[str]] = Field(None, description="标签组体系中的标签ID列表")
    tags: Optional[List[FreeTagInput]] = Field(None, description="自由文本标签列表")

    @field_validator("data_type")
    @classmethod
    def validate_data_type(cls, v: str) -> str:
        if v not in VALID_DATA_TYPES:
            raise ValueError(f"无效的数据类型: {v}，仅允许 {VALID_DATA_TYPES}")
        return v

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "session_id": "550e8400-e29b-41d4-a716-446655440000",
                "data_type": "file",
                "data_subtype": "rgb",
                "data_value": "path/to/image.jpg"
            }
        }
    }


class RawDataTagRequest(BaseModel):
    """原始数据标签请求模型"""
    raw_data_id: str = Field(..., description="原始数据ID")
    tag_category: str = Field(..., description="标签类别")
    tag_value: str = Field(..., description="标签值")
    confidence: Optional[float] = Field(None, description="置信度")
    source: Optional[str] = Field("manual", description="标签来源")

    model_config = {
        "json_schema_extra": {
            "example": {
                "raw_data_id": "data-uuid",
                "tag_category": "crop",
                "tag_value": "小麦",
                "confidence": 0.95,
                "source": "ai"
            }
        }
    }


class ProcessingStatusRequest(BaseModel):
    """处理状态更新请求模型"""
    processing_status: str = Field(..., description="处理状态")

    model_config = {
        "json_schema_extra": {
            "example": {
                "processing_status": "processed"
            }
        }
    }


class AIStatusRequest(BaseModel):
    """AI状态更新请求模型"""
    ai_status: str = Field(..., description="AI分析状态")

    model_config = {
        "json_schema_extra": {
            "example": {
                "ai_status": "analyzed"
            }
        }
    }


class IntegrityCleanupRequest(BaseModel):
    """悬空数据清理请求模型"""
    include_missing_in_session: bool = Field(
        False,
        description="是否一并删除「会话仍在、但对象已缺失」的记录（默认只删会话已不存在的孤儿记录）"
    )
    dry_run: bool = Field(True, description="true 时只返回将要删除的内容，不实际删除")
    limit: int = Field(200, ge=1, le=5000, description="本次最多处理的记录数")

    model_config = {
        "json_schema_extra": {
            "example": {
                "include_missing_in_session": False,
                "dry_run": True,
                "limit": 200
            }
        }
    }


class RawDataResponse(BaseModel):
    """原始数据响应模型"""
    id: str
    session_id: str
    user_id: str
    data_type: str
    data_value: str
    device_id: Optional[str] = None
    device_display_name: Optional[str] = None
    field_id: Optional[str] = None
    field_display_name: Optional[str] = None
    data_subtype: Optional[str] = None
    data_unit: Optional[str] = None
    data_format: Optional[str] = None
    bucket_name: Optional[str] = None
    object_key: Optional[str] = None
    location_geom: Optional[str] = None
    altitude_m: Optional[float] = None
    heading: Optional[float] = None
    sensor_meta: Optional[Dict[str, Any]] = None
    file_meta: Optional[Dict[str, Any]] = None
    acquisition_meta: Optional[Dict[str, Any]] = None
    quality_score: Optional[float] = None
    quality_flags: Optional[List[str]] = None
    checksum: Optional[str] = None
    is_valid: Optional[bool] = None
    validation_notes: Optional[str] = None
    capture_time: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    processing_status: Optional[str] = None
    ai_status: Optional[str] = None

    model_config = {
        "from_attributes": True
    }


class RawDataListResponse(BaseModel):
    """原始数据列表响应模型"""
    total: int
    items: List[RawDataResponse]


__all__ = [
    "FreeTagInput",
    "RawDataRequest",
    "RawDataTagRequest",
    "ProcessingStatusRequest",
    "AIStatusRequest",
    "IntegrityCleanupRequest",
    "RawDataResponse",
    "RawDataListResponse"
]
