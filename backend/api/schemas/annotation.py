"""
数据标注模块 - Pydantic 请求/响应模型
"""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


# ============ 标签组 / 标签 ============

class TagGroupCreate(BaseModel):
    name: str = Field(..., description="标签组名称")
    color: Optional[str] = Field(None, description="主题色")
    scope_subtypes: Optional[List[str]] = Field(
        None, description="适用的数据子类型列表，空/None 表示全部"
    )
    selection_mode: str = Field('single', description="组内选择模式：single/multi")


class TagGroupUpdate(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None
    scope_subtypes: Optional[List[str]] = None
    selection_mode: Optional[str] = None
    enabled: Optional[bool] = None


class TagCreate(BaseModel):
    group_id: str = Field(..., description="所属标签组ID")
    label: str = Field(..., description="标签值")
    color: Optional[str] = None
    hotkey: Optional[str] = Field(None, max_length=4, description="快捷键（1-9）")
    sort_order: int = Field(0, description="排序序号")


class TagUpdate(BaseModel):
    label: Optional[str] = None
    color: Optional[str] = None
    hotkey: Optional[str] = None
    sort_order: Optional[int] = None
    enabled: Optional[bool] = None


class TagsReorder(BaseModel):
    """按给定顺序重排某个标签组下的全部标签（物理写入 sort_order）"""
    tag_ids: List[str] = Field(..., description="该组全部标签ID，按期望的展示顺序排列")


# ============ 标注工作 ============

class JobCreate(BaseModel):
    name: str = Field(..., description="工作名称")
    filter_config: Dict[str, Any] = Field(
        ...,
        description=(
            "数据源筛选条件：{session_ids:[], start_time, end_time, "
            "subject_subtypes:[], co_subtypes:[]}"
        )
    )
    group_ids: List[str] = Field(..., description="启用的标签组ID列表")
    bundle_window_sec: int = Field(300, description="多模态聚簇时间窗（秒）")
    mode: str = Field('bundle', description="队列模式：bundle/single")


class JobStatusUpdate(BaseModel):
    status: str = Field(..., description="active/completed/archived")


# ============ 标注保存 ============

class AnnotationItem(BaseModel):
    group_id: str = Field(..., description="标签组ID")
    tag_ids: List[str] = Field(..., description="该组下选中的标签ID列表（空=清除该组）")


class BundleAnnotationsUpdate(BaseModel):
    items: List[AnnotationItem] = Field(..., description="按标签组提交的标注")


# ============ AI 预处理（P2 预留，表与接口骨架先行） ============

class AiPreprocessCreate(BaseModel):
    job_id: str = Field(..., description="标注工作ID")
    script: str = Field(..., description="预处理脚本（Python 源码）")
    dry_run: bool = Field(True, description="是否试运行（不落库）")
