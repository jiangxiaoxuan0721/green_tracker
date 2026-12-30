"""
用户数据库模型
这些模型用于每个用户的独立数据库中
"""

from sqlalchemy import Column, String, Boolean, Integer, Float, DateTime, Text, ForeignKey, Index, JSON, ARRAY, UniqueConstraint, text
from sqlalchemy.orm import declarative_base, relationship
from geoalchemy2 import Geometry
from datetime import datetime
import uuid

from database.main_db import UserBase


class Field(UserBase):
    """
    地块表 - 存储农田/地块的基本信息和空间数据
    """
    __tablename__ = "fields"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="地块ID")
    name = Column(Text, nullable=False, comment="地块名称")
    description = Column(Text, nullable=True, comment="备注说明")
    location_geom = Column(Geometry('POLYGON', srid=4326), nullable=False, comment="农田边界（PostGIS）")
    area_m2 = Column(Float, nullable=True, comment="农田面积（平方米）")
    crop_type = Column(Text, nullable=True, index=True, comment="当前作物类型")
    soil_type = Column(Text, nullable=True, comment="土壤类型")
    irrigation_type = Column(Text, nullable=True, comment="灌溉方式")
    is_active = Column(Boolean, nullable=False, default=True, index=True, comment="是否活跃")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 关系
    collection_sessions = relationship("CollectionSession", back_populates="field", cascade="all, delete-orphan")

    __table_args__ = (
        Index('idx_fields_name', 'name'),
        # PostGIS 会为 geometry 列自动创建 gist 索引，不需要手动创建
        # Index('idx_fields_location', 'location_geom', postgresql_using='gist'),
        Index('idx_fields_crop_type', 'crop_type'),
        Index('idx_fields_soil_type', 'soil_type'),
        Index('idx_fields_active', 'is_active'),
        Index('idx_fields_created', 'created_at'),
        {'comment': '地块表'}
    )

    def __repr__(self):
        return f"<Field(id={self.id}, name={self.name})>"


class Device(UserBase):
    """
    设备表 - 存储空-天-地-具身平台设备信息
    """
    __tablename__ = "devices"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="设备ID")
    name = Column(Text, nullable=False, comment="设备名称")
    device_type = Column(String(50), nullable=False, index=True, comment="设备类型：satellite/uav/ugv/robot/sensor")
    platform_level = Column(String(50), nullable=False, index=True, comment="平台层级：天/空/地/具身")
    model = Column(String(100), nullable=True, comment="设备型号")
    manufacturer = Column(String(100), nullable=True, comment="厂商")
    sensors = Column(JSON, nullable=True, comment="传感器配置")
    actuators = Column(JSON, nullable=True, comment="执行机构配置")
    description = Column(Text, nullable=True, comment="设备说明")
    is_active = Column(Boolean, nullable=False, default=True, index=True, comment="是否在用")
    last_seen_at = Column(DateTime, nullable=True, comment="最后在线时间")
    mqtt_secret = Column(String(64), nullable=True, comment="MQTT连接密钥（物理设备认证用）")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 关系
    # 设备的原始数据现在通过 CollectionSession 间接关联

    __table_args__ = (
        Index('idx_devices_name', 'name'),
        Index('idx_devices_type', 'device_type'),
        Index('idx_devices_platform', 'platform_level'),
        Index('idx_devices_active', 'is_active'),
        Index('idx_devices_last_seen', 'last_seen_at'),
        {'comment': '设备表'}
    )

    def __repr__(self):
        return f"<Device(id={self.id}, type={self.device_type})>"


class CollectionSession(UserBase):
    """
    采集任务表 - 管理采集任务/观测会话
    """
    __tablename__ = "collection_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="任务ID")
    field_id = Column(String(36), ForeignKey('fields.id', ondelete='CASCADE'), nullable=False, index=True, comment="所属地块")
    device_id = Column(String(36), ForeignKey('devices.id', ondelete='SET NULL'), nullable=True, index=True, comment="使用设备")
    start_time = Column(DateTime, nullable=False, index=True, comment="任务开始时间")
    end_time = Column(DateTime, nullable=True, comment="任务结束时间")
    mission_type = Column(Text, nullable=False, index=True, comment="任务类型：巡检/定点/路径/应急")
    mission_name = Column(Text, nullable=True, comment="任务名称")
    description = Column(Text, nullable=True, comment="任务说明")
    weather_snapshot = Column(JSON, nullable=True, comment="环境快照")
    status = Column(Text, nullable=False, default='planned', index=True, comment="任务状态：planned/running/completed/failed")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 关系
    field = relationship("Field", back_populates="collection_sessions")
    device = relationship("Device", backref="collection_sessions")
    raw_data = relationship("RawData", back_populates="session", cascade="all, delete-orphan")

    __table_args__ = (
        Index('idx_session_field', 'field_id'),
        Index('idx_session_device', 'device_id'),
        Index('idx_session_time', 'start_time', 'end_time'),
        Index('idx_session_type', 'mission_type'),
        Index('idx_session_status', 'status'),
        Index('idx_session_field_status', 'field_id', 'status'),
        Index('idx_session_field_time', 'field_id', 'start_time'),
        Index('idx_session_type_status', 'mission_type', 'status'),
        {'comment': '采集任务表'}
    )

    def __repr__(self):
        return f"<CollectionSession(id={self.id}, type={self.mission_type})>"


class RawData(UserBase):
    """
    原始数据表 - 索引原始感知数据（PostgreSQL ↔ MinIO 桥梁）
    """
    __tablename__ = "raw_data"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="数据ID")
    session_id = Column(String(36), ForeignKey('collection_sessions.id', ondelete='CASCADE'), nullable=False, index=True, comment="所属任务")
    data_type = Column(Text, nullable=False, index=True, comment="数据大类：environmental(环境数据)/soil(土壤数据)/file(文件数据)")
    data_subtype = Column(Text, nullable=True, index=True, comment="数据子类：rgb/nir/red_edge/thermal/multispectral/video/temperature/humidity/co2/light/pressure/ph/moisture/ec/temperature_soil")
    data_unit = Column(Text, nullable=True, comment="数据单位：°C/%/ppm/lux/cm/ms/mm")
    data_value = Column(Text, nullable=True, comment="数据值（非图像数据使用）")
    data_format = Column(Text, nullable=True, comment="数据格式：jpeg/png/tiff/mp4/csv/json")
    bucket_name = Column(Text, nullable=True, comment="MinIO bucket（图像/视频数据使用，与session_id一致）")
    object_key = Column(Text, nullable=True, comment="MinIO 对象路径（图像/视频数据使用）")
    capture_time = Column(DateTime, nullable=False, index=True, comment="采集时间")
    location_geom = Column(Geometry('POINT', srid=4326), nullable=True, comment="采集点位置")
    altitude_m = Column(Float, nullable=True, comment="采集高度（米）")
    heading = Column(Float, nullable=True, comment="朝向（度）")
    sensor_meta = Column(JSON, nullable=True, comment="传感器元数据")
    file_meta = Column(JSON, nullable=True, comment="文件元数据")
    acquisition_meta = Column(JSON, nullable=True, comment="采集参数")
    quality_score = Column(Float, nullable=True, comment="质量评分（0-1）")
    quality_flags = Column(JSON, nullable=True, comment="质量标记")
    checksum = Column(Text, nullable=True, comment="文件校验值")
    is_valid = Column(Boolean, nullable=False, default=True, comment="是否有效")
    validation_notes = Column(Text, nullable=True, comment="验证备注")
    processing_status = Column(Text, nullable=False, default='pending', index=True, comment="处理状态：pending/processing/completed/failed/skipped")
    processed_at = Column(DateTime, nullable=True, comment="处理完成时间")
    ai_status = Column(Text, nullable=False, default='pending', index=True, comment="AI分析状态：pending/processing/completed/failed/skipped")
    ai_analyzed_at = Column(DateTime, nullable=True, comment="AI分析完成时间")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 关系
    session = relationship("CollectionSession", back_populates="raw_data")
    tags = relationship("RawDataTag", back_populates="raw_data", cascade="all, delete-orphan")
    processing = relationship("DataProcessing", back_populates="raw_data", cascade="all, delete-orphan")

    __table_args__ = (
        Index('idx_raw_data_session_id', 'session_id'),
        Index('idx_raw_data_data_type', 'data_type'),
        Index('idx_raw_data_data_subtype', 'data_subtype'),
        Index('idx_raw_data_capture_time', 'capture_time'),
        # PostGIS 会为 geometry 列自动创建 gist 索引，不需要手动创建
        # Index('idx_raw_data_location_geom', 'location_geom', postgresql_using='gist'),
        Index('uniq_raw_data_object', 'session_id', 'bucket_name', 'object_key'),
        Index('idx_raw_data_session_type', 'session_id', 'data_type'),
        Index('idx_raw_data_type_time', 'data_type', 'capture_time'),
        {'comment': '原始数据表'}
    )

    def __repr__(self):
        return f"<RawData(id={self.id}, type={self.data_type})>"


class RawDataTag(UserBase):
    """
    原始数据标签表 - 一条原始数据的全部标签（一条数据可挂多个标签）

    数据管理 / 数据分析 / 导出统一读这张表。两类来源：
    - 自由文本标签：只填 tag_category / tag_value（边缘推理上报、设备上传）
    - 标签组体系标签：同时填 tag_id / group_id，tag_category / tag_value 为
      「组名 / 标签名」的冗余副本，供展示、筛选与导出；标签改名时同步更新
    """
    __tablename__ = "raw_data_tags"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="标签ID")
    raw_data_id = Column(String(36), ForeignKey('raw_data.id', ondelete='CASCADE'), nullable=False, index=True, comment="关联原始数据")
    tag_category = Column(Text, nullable=False, comment="标签类别：病虫害/营养/生长阶段等")
    tag_value = Column(Text, nullable=False, comment="标签值：蚜虫/缺氮/开花期等")
    confidence = Column(Float, nullable=True, comment="置信度（0-1）")
    source = Column(Text, nullable=False, default='manual', comment="标注来源：manual/ai/reviewed")
    tag_id = Column(String(36), ForeignKey('annotation_tags.id', ondelete='CASCADE'),
                    nullable=True, index=True, comment="标签组体系中的标签ID；自由文本标签为空")
    group_id = Column(String(36), ForeignKey('annotation_tag_groups.id', ondelete='CASCADE'),
                      nullable=True, comment="所属标签组ID；自由文本标签为空")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")

    # 关系
    raw_data = relationship("RawData", back_populates="tags")
    tag = relationship("AnnotationTag", lazy="joined")
    group = relationship("AnnotationTagGroup", lazy="joined")

    __table_args__ = (
        Index('idx_raw_data_tags_raw_data_id', 'raw_data_id'),
        Index('idx_raw_data_tags_category', 'tag_category'),
        Index('idx_raw_data_tags_value', 'tag_value'),
        Index('idx_raw_data_tags_category_value', 'tag_category', 'tag_value'),
        # 同一条数据上同一个标签只保留一行；自由文本标签（tag_id 为空）不受约束
        Index('uniq_raw_data_tags_raw_tag', 'raw_data_id', 'tag_id',
              unique=True, postgresql_where=text('tag_id IS NOT NULL')),
        {'comment': '原始数据标签表'}
    )

    def __repr__(self):
        return f"<RawDataTag(id={self.id}, category={self.tag_category}, value={self.tag_value})>"


class CropObject(UserBase):
    """
    作物对象表 - 从原始感知数据中抽象出的具身作物实体
    """
    __tablename__ = "crop_objects"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="作物对象ID")
    field_id = Column(String(36), ForeignKey('fields.id', ondelete='CASCADE'), nullable=False, index=True, comment="所属农田")
    crop_type = Column(Text, nullable=False, comment="作物种类：wheat/corn/rice")
    object_level = Column(Text, nullable=False, comment="对象层级：plant/row/patch")
    object_code = Column(Text, nullable=True, comment="业务可读编号")
    geometry = Column(Geometry('GEOMETRY', srid=4326), nullable=True, comment="对象空间形态")
    growth_stage = Column(Text, nullable=True, comment="生长阶段：出苗/拔节/抽穗/成熟")
    health_status = Column(Text, nullable=True, comment="健康状态：healthy/stress/disease/unknown")
    source_raw_data_id = Column(String(36), ForeignKey('raw_data.id', ondelete='SET NULL'), nullable=True, comment="首次识别来源")
    first_seen_at = Column(DateTime, nullable=False, index=True, comment="首次观测时间")
    last_seen_at = Column(DateTime, nullable=False, index=True, comment="最近观测时间")
    attributes = Column(JSON, nullable=True, comment="属性：高度/叶面积指数/颜色指数")
    is_active = Column(Boolean, nullable=False, default=True, index=True, comment="是否仍存在")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    __table_args__ = (
        Index('uniq_crop_object_code', 'field_id', 'object_code'),
        Index('idx_crop_objects_field_id', 'field_id'),
        Index('idx_crop_objects_crop_type', 'crop_type'),
        Index('idx_crop_objects_growth_stage', 'growth_stage'),
        Index('idx_crop_objects_health_status', 'health_status'),
        Index('idx_crop_objects_first_seen', 'first_seen_at'),
        Index('idx_crop_objects_last_seen', 'last_seen_at'),
        Index('idx_crop_objects_active', 'is_active'),
        {'comment': '作物对象表'}
    )

    def __repr__(self):
        return f"<CropObject(id={self.id}, type={self.crop_type})>"


class DataProcessing(UserBase):
    """
    数据处理表 - 管理原始数据的AI/人工处理状态和结果
    """
    __tablename__ = "data_processing"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="处理记录ID")
    raw_data_id = Column(String(36), ForeignKey('raw_data.id', ondelete='CASCADE'), nullable=False, index=True, comment="关联原始数据")
    processing_type = Column(Text, nullable=False, index=True, comment="处理类型：ai_analysis/manual_review/data_validation/feature_extraction")
    processing_status = Column(Text, nullable=False, default='pending', index=True, comment="处理状态：pending/processing/completed/failed/skipped")
    processing_result = Column(JSON, nullable=True, comment="处理结果详情")
    confidence_score = Column(Float, nullable=True, comment="处理置信度（0-1）")
    processing_model = Column(Text, nullable=True, comment="使用的AI模型或算法")
    processing_version = Column(Text, nullable=True, comment="模型版本或算法版本")
    processing_parameters = Column(JSON, nullable=True, comment="处理参数配置")
    error_message = Column(Text, nullable=True, comment="错误信息")
    processing_time_seconds = Column(Float, nullable=True, comment="处理耗时（秒）")
    processed_by = Column(Text, nullable=True, comment="处理者：ai_system/user_id/automation")
    quality_metrics = Column(JSON, nullable=True, comment="质量指标")
    next_processing_step = Column(Text, nullable=True, comment="下一步处理建议")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    started_at = Column(DateTime, nullable=True, comment="开始处理时间")
    completed_at = Column(DateTime, nullable=True, comment="完成处理时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 关系
    raw_data = relationship("RawData", back_populates="processing")

    __table_args__ = (
        Index('idx_data_processing_raw_data_id', 'raw_data_id'),
        Index('idx_data_processing_type', 'processing_type'),
        Index('idx_data_processing_status', 'processing_status'),
        Index('idx_data_processing_model', 'processing_model'),
        Index('idx_data_processing_completed', 'completed_at'),
        Index('idx_data_processing_type_status', 'processing_type', 'processing_status'),
        Index('idx_data_processing_raw_type', 'raw_data_id', 'processing_type'),
        {'comment': '数据处理表'}
    )

    def __repr__(self):
        return f"<DataProcessing(id={self.id}, type={self.processing_type}, status={self.processing_status})>"


class SystemLog(UserBase):
    """
    系统日志表 - 记录用户操作和设备事件日志
    """
    __tablename__ = "system_logs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="日志ID")
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow, index=True, comment="日志时间")
    level = Column(String(20), nullable=False, index=True, comment="日志级别：error/warning/info/success")
    source = Column(Text, nullable=False, index=True, comment="日志来源：系统/设备管理/传感器数据采集/任务管理等")
    message = Column(Text, nullable=False, comment="日志消息")
    detail = Column(Text, nullable=True, comment="详细信息（可选）")
    related_id = Column(String(36), nullable=True, comment="关联对象ID（设备/任务等）")
    related_type = Column(String(50), nullable=True, comment="关联对象类型")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")

    __table_args__ = (
        Index('idx_system_logs_timestamp', 'timestamp'),
        Index('idx_system_logs_level', 'level'),
        Index('idx_system_logs_source', 'source'),
        Index('idx_system_logs_level_time', 'level', 'timestamp'),
        {'comment': '系统日志表'}
    )

    def __repr__(self):
        return f"<SystemLog(id={self.id}, level={self.level}, source={self.source})>"


class DeviceCommand(UserBase):
    """
    设备指令表 - 记录云端下发给设备的控制指令及其执行结果

    生命周期：
    pending   —— 已创建，尚未投递（MQTT 不可用，等待设备轮询）
    sent      —— 已投递到 Broker，等待设备确认
    delivered —— 设备已拉取（HTTP 轮询场景）
    acked     —— 设备执行成功并回执
    failed    —— 设备执行失败或投递失败
    cancelled —— 云端主动取消
    expired   —— 超过有效期仍未被执行

    数据归属：本表位于用户库，天然按用户隔离；api_key_id 记录下发所用的 API 密钥（位于 meta 库，不做外键约束）
    """
    __tablename__ = "device_commands"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="记录ID")
    command_id = Column(String(64), nullable=False, unique=True, index=True, comment="指令唯一标识（下发给设备使用）")
    device_id = Column(String(36), nullable=False, index=True, comment="目标设备ID")
    device_name = Column(Text, nullable=True, comment="目标设备名称（冗余，便于检索展示）")
    command = Column(String(50), nullable=False, index=True, comment="指令名称：ping/get_info/get_metrics/reboot/set_config 等")
    params = Column(JSON, nullable=True, comment="指令参数")
    status = Column(String(20), nullable=False, default='pending', index=True,
                    comment="指令状态：pending/sent/delivered/acked/failed/cancelled/expired")
    transport = Column(String(20), nullable=True, comment="投递通道：mqtt/http")
    source = Column(String(20), nullable=False, default='cloud', comment="指令来源：cloud（云端下发）")
    api_key_id = Column(String(36), nullable=True, index=True, comment="下发所用的API密钥ID（meta库 api_keys.id）")
    issued_by = Column(String(36), nullable=True, comment="下发者用户ID")
    result = Column(JSON, nullable=True, comment="设备回执的执行结果")
    error_message = Column(Text, nullable=True, comment="失败原因")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True, comment="创建时间")
    sent_at = Column(DateTime, nullable=True, comment="投递时间")
    delivered_at = Column(DateTime, nullable=True, comment="设备拉取时间")
    executed_at = Column(DateTime, nullable=True, comment="设备回执时间")
    expires_at = Column(DateTime, nullable=True, comment="指令有效期（过期后不再执行）")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    __table_args__ = (
        Index('idx_device_commands_device', 'device_id'),
        Index('idx_device_commands_status', 'status'),
        Index('idx_device_commands_device_status', 'device_id', 'status'),
        Index('idx_device_commands_created', 'created_at'),
        Index('idx_device_commands_api_key', 'api_key_id'),
        {'comment': '设备指令表'}
    )

    def __repr__(self):
        return f"<DeviceCommand(id={self.command_id}, device={self.device_id}, command={self.command}, status={self.status})>"


class DeviceKeyBinding(UserBase):
    """
    设备 → API密钥 软关联表

    设备不配置「绑定哪把密钥」，而是在启动/心跳时用自己持有的密钥上报一次，
    云端据此知道「这台设备当前用的是哪把密钥」，进而用该密钥的权限判定它能否被远程控制。

    一台设备只保留一条当前关联（device_id 唯一），重新上报即覆盖。
    api_key_id 指向 meta 库 api_keys.id，跨库不做外键约束。
    """
    __tablename__ = "device_key_bindings"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="记录ID")
    device_id = Column(String(36), nullable=False, unique=True, index=True, comment="设备ID（用户库内唯一）")
    api_key_id = Column(String(36), nullable=False, index=True, comment="设备上报使用的API密钥ID（meta库 api_keys.id）")
    api_key_name = Column(Text, nullable=True, comment="密钥名称（冗余，便于展示）")
    source = Column(String(32), nullable=False, default='report', comment="上报来源：heartbeat/pending/result/active_sessions")
    last_reported_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True, comment="最近一次上报时间")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    __table_args__ = (
        Index('idx_device_key_bindings_key', 'api_key_id'),
        {'comment': '设备与API密钥的软关联表（设备上报制）'}
    )

    def __repr__(self):
        return f"<DeviceKeyBinding(device={self.device_id}, api_key={self.api_key_id})>"


# ============ 数据标注模块（多模态数据包 + 标签组 + 标注工作） ============

class AnnotationTagGroup(UserBase):
    """
    标签组 - 标注模式层。一组语义相关的标签（如温度组：过高/高/中/低/过低）。
    scope_subtypes 为空表示适用于所有数据子类型；否则仅在对应子类型的数据上启用。
    """
    __tablename__ = "annotation_tag_groups"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="标签组ID")
    name = Column(Text, nullable=False, comment="标签组名称，如：温度标签组")
    color = Column(Text, nullable=True, default='#22c55e', comment="标签组主题色")
    scope_subtypes = Column(JSON, nullable=True, comment="适用的数据子类型列表，空=全部")
    selection_mode = Column(String(20), nullable=False, default='single',
                            comment="组内选择模式：single（互斥）/multi（可多选）")
    enabled = Column(Boolean, nullable=False, default=True, index=True, comment="是否启用")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow,
                        onupdate=datetime.utcnow, comment="更新时间")

    __table_args__ = (
        {'comment': '标注标签组表'}
    )

    def __repr__(self):
        return f"<AnnotationTagGroup(id={self.id}, name={self.name})>"


class AnnotationTag(UserBase):
    """
    标签 - 隶属某个标签组的具体取值（过高/高/中/低/过低）。
    被引用后不允许物理删除，只能停用（enabled=False）。
    """
    __tablename__ = "annotation_tags"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="标签ID")
    group_id = Column(String(36), ForeignKey('annotation_tag_groups.id', ondelete='CASCADE'),
                      nullable=False, index=True, comment="所属标签组")
    label = Column(Text, nullable=False, comment="标签值，如：过高")
    color = Column(Text, nullable=True, comment="标签颜色，覆盖组色")
    hotkey = Column(String(4), nullable=True, comment="标注台快捷键（1-9）")
    sort_order = Column(Integer, nullable=False, default=0, comment="排序序号")
    enabled = Column(Boolean, nullable=False, default=True, index=True, comment="是否启用")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")

    __table_args__ = (
        Index('idx_annotation_tags_group', 'group_id'),
        {'comment': '标注标签表'}
    )

    def __repr__(self):
        return f"<AnnotationTag(id={self.id}, label={self.label})>"


class AnnotationJob(UserBase):
    """
    标注工作 - 一次数据筛选 + 启用标签组 + 数据包队列。
    filter_config 保存数据源筛选条件（任务/时间段/子类型），复用 raw-data list 的时间参数语义。
    mode: bundle=以锚点数据聚簇成多模态数据包；single=每条数据自成数据包（单维度）。
    """
    __tablename__ = "annotation_jobs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="工作ID")
    name = Column(Text, nullable=False, comment="工作名称")
    filter_config = Column(JSON, nullable=False, comment="数据源筛选条件")
    group_ids = Column(JSON, nullable=False, default=list, comment="启用的标签组ID列表")
    bundle_window_sec = Column(Integer, nullable=False, default=300,
                               comment="多模态聚簇时间窗（秒），仅 mode=bundle 时有效")
    mode = Column(String(20), nullable=False, default='bundle', comment="队列模式：bundle/single")
    status = Column(String(20), nullable=False, default='active', index=True,
                    comment="工作状态：active/completed/archived")
    progress_total = Column(Integer, nullable=False, default=0, comment="数据包总数")
    progress_done = Column(Integer, nullable=False, default=0, comment="已完成标注的数据包数")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow,
                        onupdate=datetime.utcnow, comment="更新时间")

    __table_args__ = (
        {'comment': '标注工作表'}
    )

    def __repr__(self):
        return f"<AnnotationJob(id={self.id}, name={self.name}, status={self.status})>"


class AnnotationBundle(UserBase):
    """
    多模态数据包 - 标注的最小单位。主题数据（如照片）+ 共生数据（同任务、时间窗内的
    环境数值/曲线/元数据）；单维度数据即 co_data_ids 为空的数据包。
    """
    __tablename__ = "annotation_bundles"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="数据包ID")
    job_id = Column(String(36), ForeignKey('annotation_jobs.id', ondelete='CASCADE'),
                    nullable=False, index=True, comment="所属标注工作")
    subject_raw_data_id = Column(String(36), ForeignKey('raw_data.id', ondelete='SET NULL'),
                                 nullable=True, comment="主题数据ID（锚点）")
    session_id = Column(Text, nullable=True, index=True, comment="采集任务ID（冗余）")
    capture_time = Column(DateTime, nullable=True, index=True, comment="主题数据采集时间")
    co_data_ids = Column(JSON, nullable=False, default=list, comment="共生数据ID列表")
    extra_meta = Column(JSON, nullable=True, comment="聚簇快照/人工调整记录")
    status = Column(String(20), nullable=False, default='pending', index=True,
                    comment="标注状态：pending/done")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")

    __table_args__ = (
        Index('idx_annotation_bundles_job_status', 'job_id', 'status'),
        {'comment': '标注数据包表（多模态数据的最小标注单位）'}
    )

    def __repr__(self):
        return f"<AnnotationBundle(id={self.id}, job={self.job_id}, status={self.status})>"


class Annotation(UserBase):
    """
    标注记录 - 对某个数据包打上的 (标签组, 标签) 组合。
    source: manual=人工 / ai=AI预处理建议 / reviewed=人工复核确认过的AI建议。
    同一数据包同一标签组下标签唯一（多选组也只存一行/标签）。
    """
    __tablename__ = "annotations"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="标注ID")
    bundle_id = Column(String(36), ForeignKey('annotation_bundles.id', ondelete='CASCADE'),
                       nullable=False, index=True, comment="数据包ID")
    group_id = Column(String(36), ForeignKey('annotation_tag_groups.id', ondelete='CASCADE'),
                      nullable=False, index=True, comment="标签组ID")
    tag_id = Column(String(36), ForeignKey('annotation_tags.id', ondelete='CASCADE'),
                    nullable=False, index=True, comment="标签ID")
    source = Column(String(20), nullable=False, default='manual',
                    comment="来源：manual/ai/reviewed")
    confidence = Column(Float, nullable=True, comment="AI 置信度（0-1），人工标注为空")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")

    __table_args__ = (
        UniqueConstraint('bundle_id', 'group_id', 'tag_id', name='uniq_annotation_bundle_group_tag'),
        Index('idx_annotations_bundle_group', 'bundle_id', 'group_id'),
        {'comment': '标注记录表'}
    )

    def __repr__(self):
        return f"<Annotation(bundle={self.bundle_id}, group={self.group_id}, tag={self.tag_id})>"


class AiPreprocessTask(UserBase):
    """
    AI 预处理任务 - 保存用户/模板生成的预处理脚本与执行结果。
    AI 只产出建议标注（annotations.source='ai'），人工采纳后转 reviewed。
    """
    __tablename__ = "ai_preprocess_tasks"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="任务ID")
    job_id = Column(String(36), ForeignKey('annotation_jobs.id', ondelete='CASCADE'),
                    nullable=False, index=True, comment="所属标注工作")
    script = Column(Text, nullable=False, comment="预处理脚本（Python 源码）")
    dry_run = Column(Boolean, nullable=False, default=True, comment="是否试运行（不落库）")
    status = Column(String(20), nullable=False, default='pending', index=True,
                    comment="任务状态：pending/running/completed/failed")
    stats = Column(JSON, nullable=True, comment="执行统计：影响数据包数/建议标签分布等")
    error = Column(Text, nullable=True, comment="失败原因")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow,
                        onupdate=datetime.utcnow, comment="更新时间")

    __table_args__ = (
        {'comment': 'AI 预处理任务表'}
    )

    def __repr__(self):
        return f"<AiPreprocessTask(id={self.id}, job={self.job_id}, status={self.status})>"


class AutoTagTask(UserBase):
    """
    云端算法打标任务 - 用算法广场中运行中的算法对数据包逐个推理。

    置信度不低于阈值的写入标签（source='ai'）；低于阈值的不写标签，
    候选记在数据包 extra_meta.ai 中留给人工复核。
    """
    __tablename__ = "auto_tag_tasks"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="任务ID")
    algorithm_id = Column(String(36), nullable=False, comment="算法ID（平台 algorithms 表）")
    algorithm_name = Column(Text, nullable=True, comment="算法名称快照")
    tag_group_id = Column(String(36), ForeignKey('annotation_tag_groups.id', ondelete='CASCADE'),
                          nullable=False, comment="结果写入的标签组")
    threshold = Column(Float, nullable=False, default=0.8, comment="置信度阈值（0-1）")
    auto_accept = Column(Boolean, nullable=False, default=True, comment="达到阈值的数据包是否自动标记为已完成")
    scope = Column(JSON, nullable=False, default=dict, comment="范围：{job_id} 或 {session_ids, subject_subtypes}")
    mapping = Column(JSON, nullable=False, default=dict, comment="算法类别名 → 标签ID")
    status = Column(String(20), nullable=False, default='pending', index=True,
                    comment="任务状态：pending/running/completed/failed/cancelled")
    total = Column(Integer, nullable=False, default=0, comment="待处理数据包总数")
    done = Column(Integer, nullable=False, default=0, comment="已处理数")
    auto_tagged = Column(Integer, nullable=False, default=0, comment="达到阈值并写入标签的数量")
    need_review = Column(Integer, nullable=False, default=0, comment="低于阈值转人工复核的数量")
    failed = Column(Integer, nullable=False, default=0, comment="处理失败的数量")
    error = Column(Text, nullable=True, comment="整体失败原因")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    finished_at = Column(DateTime, nullable=True, comment="结束时间")

    __table_args__ = (
        {'comment': '云端算法打标任务表'}
    )

    def __repr__(self):
        return f"<AutoTagTask(id={self.id}, algorithm={self.algorithm_id}, status={self.status})>"
