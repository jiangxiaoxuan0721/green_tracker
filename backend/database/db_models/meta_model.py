"""
元数据模型 - 用于管理用户数据库映射和 Schema 版本
这些表存储在 green_tracker 元数据库中
"""

from sqlalchemy import Column, String, Boolean, Integer, DateTime, Text, Index, ForeignKey, Float, UniqueConstraint
from datetime import datetime
from sqlalchemy.sql import func
import uuid

from database.main_db import Base as MetaBase

# 用户角色
USER_ROLE = "user"
ADMIN_ROLE = "admin"


class UserDatabase(MetaBase):
    """
    用户数据库映射表
    存储每个用户的独立数据库信息
    """
    __tablename__ = "user_databases"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="记录ID")
    user_id = Column(String(36), ForeignKey('users.userid', ondelete='CASCADE'), nullable=False, unique=True, index=True, comment="用户ID")
    database_name = Column(String(100), nullable=False, unique=True, comment="数据库名称")
    database_host = Column(String(100), nullable=False, default="localhost", comment="数据库主机")
    database_port = Column(Integer, nullable=False, default=5432, comment="数据库端口")
    is_active = Column(Boolean, nullable=False, default=True, comment="是否激活")
    storage_size_mb = Column(Integer, nullable=True, comment="存储大小（MB）")
    table_count = Column(Integer, nullable=True, comment="表数量")
    record_count = Column(Integer, nullable=True, comment="记录数")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 索引
    __table_args__ = (
        Index('idx_user_databases_user_id', 'user_id'),
        Index('idx_user_databases_name', 'database_name'),
        Index('idx_user_databases_active', 'is_active'),
        {'comment': '用户数据库映射表'}
    )

    def __repr__(self):
        return f"<UserDatabase(user_id={self.user_id}, database_name={self.database_name})>"


class SchemaVersion(MetaBase):
    """
    Schema 版本管理表
    记录所有用户数据库的 Schema 版本，便于统一管理和迁移
    """
    __tablename__ = "schema_versions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="版本ID")
    user_id = Column(String(36), nullable=False, index=True, comment="用户ID")
    version = Column(String(20), nullable=False, comment="版本号（如 v2.0.0）")
    applied_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="应用时间")
    migration_file = Column(String(255), nullable=True, comment="迁移文件路径")
    description = Column(Text, nullable=True, comment="版本说明")

    # 索引
    __table_args__ = (
        Index('idx_schema_versions_version', 'version'),
        Index('idx_schema_versions_applied', 'applied_at'),
        {'comment': 'Schema版本管理表'}
    )

    def __repr__(self):
        return f"<SchemaVersion(user_id={self.user_id}, version={self.version})>"


class User(MetaBase):
    """
    用户账户信息表
    存储用户账户和认证信息
    """
    __tablename__ = "users"

    userid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="用户ID")
    username = Column(String(50), nullable=False, unique=True, index=True, comment="用户名")
    email = Column(String(100), nullable=True, index=True, comment="邮箱")
    password_hash = Column(String(255), nullable=False, comment="密码哈希（bcrypt）")
    status = Column(String(20), nullable=False, default='active', comment="用户状态：active/suspended/deleted")
    role = Column(String(20), nullable=False, default=USER_ROLE, index=True, comment="用户角色：user/admin")
    subscription_plan = Column(String(20), nullable=False, default='basic', comment="订阅计划：basic/pro/enterprise")
    storage_quota_gb = Column(Integer, nullable=False, default=10, comment="存储配额（GB）")
    storage_used_gb = Column(Integer, nullable=False, default=0, comment="已用存储（GB）")
    max_databases = Column(Integer, nullable=False, default=1, comment="最大数据库数")
    settings = Column(Text, nullable=False, default='{}', comment="用户偏好设置（JSON）")
    email_verified = Column(Boolean, nullable=False, default=False, comment="邮箱是否已验证")
    verification_code = Column(String(6), nullable=True, comment="邮箱验证码")
    verification_code_expires_at = Column(DateTime(timezone=True), nullable=True, comment="验证码过期时间")
    last_login_at = Column(DateTime(timezone=True), nullable=True, comment="最后登录时间")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), comment="更新时间")

    # 索引
    __table_args__ = (
        Index('idx_users_username', 'username'),
        Index('idx_users_email', 'email'),
        Index('idx_users_status', 'status'),
        Index('idx_users_subscription', 'subscription_plan'),
        {'comment': '用户账户信息表'}
    )

    def __repr__(self):
        return f"<User(userid={self.userid}, username={self.username})>"


class ApiKey(MetaBase):
    """
    API密钥管理表
    存储用户签发给远程设备/第三方系统的API密钥，支持无网页界面的设备调用云端接口

    权限（permissions，JSON 数组字符串）：
    - data_upload    : 上传自身采集的数据
    - data_read      : 读取云端已存储的数据（只读）
    - device_control : 控制本密钥绑定的设备（下发指令/回收结果）

    设备绑定（device_ids，JSON 数组字符串）：
    - 仅在持有 device_control 权限时有意义，限定该密钥可控制的设备范围
    """
    __tablename__ = "api_keys"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="密钥ID")
    user_id = Column(String(36), ForeignKey('users.userid', ondelete='CASCADE'), nullable=False, index=True, comment="用户ID")
    key_name = Column(String(100), nullable=False, comment="密钥名称")
    api_key = Column(String(100), nullable=False, unique=True, index=True, comment="API密钥（green-开头）")
    description = Column(Text, nullable=True, comment="密钥描述")
    permissions = Column(Text, nullable=False, default='["data_upload"]', comment="权限列表（JSON数组字符串）")
    device_ids = Column(Text, nullable=True, default='[]', comment="设备ID列表（JSON数组字符串）；密钥不与设备绑定，该字段仅作记录，不参与鉴权")
    is_active = Column(Boolean, nullable=False, default=True, comment="是否激活")
    last_used_at = Column(DateTime, nullable=True, comment="最后使用时间")
    usage_count = Column(Integer, nullable=False, default=0, comment="使用次数")
    expires_at = Column(DateTime, nullable=True, comment="过期时间（可选）")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")

    # 索引
    __table_args__ = (
        Index('idx_api_keys_user_id', 'user_id'),
        Index('idx_api_keys_key', 'api_key'),
        Index('idx_api_keys_active', 'is_active'),
        Index('idx_api_keys_last_used', 'last_used_at'),
        {'comment': 'API密钥管理表'}
    )

    def __repr__(self):
        return f"<ApiKey(id={self.id}, user_id={self.user_id}, key_name={self.key_name})>"


class Feedback(MetaBase):
    """
    系统反馈表
    存储用户反馈信息
    """
    __tablename__ = "feedback"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="反馈ID")
    user_id = Column(String(36), ForeignKey('users.userid', ondelete='SET NULL'), nullable=True, comment="用户ID")
    name = Column(String(100), nullable=True, comment="用户名")
    email = Column(String(100), nullable=True, comment="邮箱")
    subject = Column(String(200), nullable=False, comment="反馈主题")
    content = Column(Text, nullable=False, comment="反馈内容")
    status = Column(String(20), nullable=False, default='pending', comment="状态：pending/reviewed/resolved")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")

    # 索引
    __table_args__ = (
        Index('idx_feedback_user_id', 'user_id'),
        Index('idx_feedback_status', 'status'),
        {'comment': '系统反馈表'}
    )

    def __repr__(self):
        return f"<Feedback(id={self.id}, subject={self.subject})>"


class Algorithm(MetaBase):
    """
    算法表
    存储用户上传的算法元数据，支持 Replicate 模式
    """
    __tablename__ = "algorithms"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="算法ID")
    uuid = Column(String(36), unique=True, nullable=False, index=True, comment="算法唯一标识")
    name = Column(String(100), nullable=False, comment="算法名称")
    description = Column(Text, nullable=True, comment="算法描述")
    category = Column(String(50), nullable=True, comment="分类：目标检测/分类/分割")
    tags = Column(Text, nullable=True, default='[]', comment="标签JSON数组")
    author_id = Column(String(36), ForeignKey('users.userid', ondelete='CASCADE'), nullable=False, index=True, comment="发布者ID")
    author_name = Column(String(100), nullable=True, comment="发布者名称")
    version = Column(String(20), nullable=False, default='1.0.0', comment="版本号")

    # 文件信息
    minio_path = Column(String(500), nullable=True, comment="MinIO存储路径")
    file_size = Column(Integer, nullable=True, comment="文件大小(字节)")
    docker_image = Column(String(200), nullable=True, comment="生成的镜像名")
    container_port = Column(Integer, nullable=True, comment="容器端口")

    # 框架信息
    framework = Column(String(50), nullable=True, comment="框架：pytorch/tensorflow/onnx/opencv")
    input_type = Column(String(50), nullable=True, comment="输入类型：image/file")
    output_type = Column(String(50), nullable=True, comment="输出类型：json/text")

    # 统计
    downloads = Column(Integer, nullable=False, default=0, comment="下载次数")
    calls = Column(Integer, nullable=False, default=0, comment="API调用次数")
    rating = Column(Integer, nullable=True, comment="评分(1-5)")

    # 状态
    status = Column(String(20), nullable=False, default='pending', comment="状态：pending/building/running/error/archived")
    build_log = Column(Text, nullable=True, comment="构建日志")

    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), comment="更新时间")

    # 索引
    __table_args__ = (
        Index('idx_algorithms_author', 'author_id'),
        Index('idx_algorithms_category', 'category'),
        Index('idx_algorithms_status', 'status'),
        Index('idx_algorithms_name', 'name'),
        {'comment': '算法表'}
    )

    def __repr__(self):
        return f"<Algorithm(id={self.id}, name={self.name}, status={self.status})>"


class AlgorithmReview(MetaBase):
    """
    算法评论表
    存储用户对算法的评价
    """
    __tablename__ = "algorithm_reviews"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="评论ID")
    algorithm_id = Column(String(36), ForeignKey('algorithms.id', ondelete='CASCADE'), nullable=False, index=True, comment="算法ID")
    user_id = Column(String(36), ForeignKey('users.userid', ondelete='CASCADE'), nullable=False, index=True, comment="用户ID")
    rating = Column(Integer, nullable=False, comment="评分(1-5)")
    comment = Column(Text, nullable=True, comment="评论内容")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")

    # 索引
    __table_args__ = (
        Index('idx_algorithm_reviews_algorithm', 'algorithm_id'),
        Index('idx_algorithm_reviews_user', 'user_id'),
        {'comment': '算法评论表'}
    )

    def __repr__(self):
        return f"<AlgorithmReview(id={self.id}, algorithm_id={self.algorithm_id}, rating={self.rating})>"


class AlgorithmEdgePackage(MetaBase):
    """
    算法边缘部署包表
    每个「架构 × 精度」组合一条记录（唯一约束），MinIO 对象路径为
    {algorithm.uuid}/edge/{arch}/{precision}/model.zip。

    契约依据：《契约约定.md》C1/C2 —— arch/precision/format/backend 取值
    与 manifest 字段一一对应；params_m/top1 等评测字段允许为空，由成员 B
    打包时填写或后续补传。
    """
    __tablename__ = "algorithm_edge_packages"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), comment="记录ID")
    algorithm_id = Column(String(36), ForeignKey('algorithms.id', ondelete='CASCADE'), nullable=False, index=True, comment="算法ID")
    arch = Column(String(50), nullable=False, comment="架构标识，如 resnet50/vit_b16")
    precision = Column(String(20), nullable=False, comment="精度档位：fp32/fp16/int8")
    format = Column(String(20), nullable=False, comment="权重格式：onnx/rknn/pth")
    backend = Column(String(20), nullable=False, comment="推理后端：cpu/npu")
    object_key = Column(String(500), nullable=False, comment="MinIO 对象路径")
    file_size = Column(Integer, nullable=False, comment="文件字节数（服务端计算）")
    sha256 = Column(String(64), nullable=False, comment="SHA-256（服务端对上传内容计算）")
    params_m = Column(Float, nullable=True, comment="参数量（百万）")
    flops_g = Column(Float, nullable=True, comment="计算量（GFLOPs）")
    top1 = Column(Float, nullable=True, comment="测试集 Top-1")
    macro_f1 = Column(Float, nullable=True, comment="宏平均 F1")
    latency_ms_ref = Column(Float, nullable=True, comment="参考延迟（毫秒）")
    classes = Column(Text, nullable=False, comment="类别英文标识 JSON 数组字符串")
    class_names_zh = Column(Text, nullable=True, comment="中文类名映射 JSON 对象字符串")
    input = Column(Text, nullable=False, comment="预处理参数 JSON 对象字符串")
    is_deployed = Column(Boolean, nullable=False, default=False, comment="云端当前部署标记（每算法至多一条为 true）")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")

    __table_args__ = (
        # 同一算法下同架构同精度只保留一条（覆盖写）
        UniqueConstraint('algorithm_id', 'arch', 'precision', name='uq_edge_pkg_algo_arch_precision'),
        Index('idx_edge_packages_algorithm', 'algorithm_id'),
        {'comment': '算法边缘部署包表'},
    )

    def __repr__(self):
        return f"<AlgorithmEdgePackage(id={self.id}, algorithm_id={self.algorithm_id}, arch={self.arch}, precision={self.precision})>"
