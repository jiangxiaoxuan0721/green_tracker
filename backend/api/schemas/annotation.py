"""
数据标注模块 - Pydantic 请求/响应模型
"""
from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, Field


# ============ 标签组 / 标签 ============

class TagGroupCreate(BaseModel):
    name: str = Field(..., description="标签组名称")
    color: Optional[str] = Field(None, description="主题色")
    scope_subtypes: Optional[List[str]] = Field(
        None, description="适用的数据子类型列表，空/None 表示全部"
    )
    selection_mode: Literal['single', 'multi'] = Field('single', description="组内选择模式：single/multi")


class TagGroupUpdate(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None
    scope_subtypes: Optional[List[str]] = None
    selection_mode: Optional[Literal['single', 'multi']] = None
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

class JobFilterConfig(BaseModel):
    """建工作的数据范围；与原始数据列表使用同一套筛选语义。"""
    session_ids: List[str] = Field(default_factory=list, description="采集任务ID列表，空=不限")
    start_time: Optional[str] = Field(None, description="采集时间下界（ISO，含边界）")
    end_time: Optional[str] = Field(None, description="采集时间上界（ISO，含边界）")
    subject_subtypes: List[str] = Field(default_factory=list, description="bundle 模式的锚点子类型；single 模式下作为候选过滤")
    co_subtypes: List[str] = Field(default_factory=list, description="bundle 模式的共生数据子类型，空=不限")

    raw_data_ids: List[str] = Field(default_factory=list, description="显式选中的原始数据ID；非空时为硬性候选限制")
    exclude_raw_data_ids: List[str] = Field(default_factory=list, description="需要排除的原始数据ID（全选筛选时用）")
    data_types: List[str] = Field(default_factory=list, description="数据类型大类，空=不限")
    tag_ids: List[str] = Field(default_factory=list, description="标签组体系中的标签ID")
    free_tags: List[str] = Field(default_factory=list, description="自由文本标签，格式为 '类别:值'")
    tag_match: Literal['any', 'all'] = Field('any', description="tag_ids 与 free_tags 合并后的匹配方式")
    only_untagged: bool = Field(False, description="只选没有任何数据标签的原始数据")


class JobCreate(BaseModel):
    name: str = Field(..., min_length=1, description="工作名称")
    filter_config: JobFilterConfig
    group_ids: List[str] = Field(default_factory=list, description="启用的标签组ID列表，可为空")
    bundle_window_sec: int = Field(300, ge=1, description="多模态聚簇时间窗（秒）")
    mode: Literal['bundle', 'single'] = Field('bundle', description="队列模式：bundle/single")


class JobPreviewRequest(BaseModel):
    """预览筛选范围与预计数据包数量，不写库。"""
    filter_config: JobFilterConfig
    mode: Literal['bundle', 'single'] = 'bundle'
    bundle_window_sec: int = Field(300, ge=1)


class JobGroupsUpdate(BaseModel):
    """完整替换一个标注工作启用的标签组。"""
    group_ids: List[str] = Field(default_factory=list)


class JobStatusUpdate(BaseModel):
    status: Literal['active', 'completed', 'archived']


# ============ 标注保存 ============

class AnnotationItem(BaseModel):
    group_id: str = Field(..., description="标签组ID")
    tag_ids: List[str] = Field(..., description="该组下选中的标签ID列表（空=清除该组）")


class BundleAnnotationsUpdate(BaseModel):
    items: List[AnnotationItem] = Field(..., description="按标签组提交的标注")


class BatchAnnotationsUpdate(BaseModel):
    """队列批量打标：把同一组标签应用到多个数据包"""
    bundle_ids: List[str] = Field(..., min_length=1, description="数据包ID列表")
    items: List[AnnotationItem] = Field(..., description="按标签组提交的标注（每个数据包按组整组替换）")
    only_pending: bool = Field(True, description="是否跳过已标注的数据包，避免覆盖人工成果")


class AiSuggestionResolve(BaseModel):
    """处理算法打标留下的待复核建议"""
    action: Literal['accept', 'reject']
    tag_ids: Optional[List[str]] = Field(None, description="采纳时指定的标签ID；不传则采纳全部候选")


# ============ 云端算法打标 ============

class AutoTagScope(BaseModel):
    """算法打标范围；bundle_ids 非空时只处理选中的数据包。"""
    job_id: str = Field(..., description="标注工作ID")
    only_pending: Optional[bool] = Field(None, description="是否只处理未完成；有 bundle_ids 时默认 False，否则默认 True")
    bundle_ids: List[str] = Field(default_factory=list, description="精确选择的数据包ID，必须属于 job_id")
    session_ids: List[str] = Field(default_factory=list)
    subject_subtypes: List[str] = Field(default_factory=list)


class AutoTagCreate(BaseModel):
    algorithm_id: str = Field(..., description="算法ID（须处于运行中）")
    tag_group_id: str = Field(..., description="结果写入的标签组")
    threshold: float = Field(0.8, ge=0.0, le=1.0, description="置信度阈值；低于阈值的数据包留给人工评价")
    auto_accept: bool = Field(True, description="达到阈值的数据包是否自动标记为已完成")
    scope: AutoTagScope
    mapping: Dict[str, str] = Field(..., description="算法类别名 → 标签ID")


class TagGroupFromClassesCreate(BaseModel):
    """按算法类别批量创建标签组与标签；可同时关联到标注工作。"""
    name: str = Field(..., min_length=1)
    color: Optional[str] = None
    scope_subtypes: Optional[List[str]] = None
    selection_mode: Literal['single', 'multi'] = 'single'
    classes: List[str] = Field(..., min_length=1)
    class_names_zh: Dict[str, str] = Field(default_factory=dict)
    job_id: Optional[str] = Field(None, description="传入时在同一个事务内把新组加入该工作")


# ============ AI 预处理（P2 预留，表与接口骨架先行） ============

class AiPreprocessCreate(BaseModel):
    job_id: str = Field(..., description="标注工作ID")
    script: str = Field(..., description="预处理脚本（Python 源码）")
    dry_run: bool = Field(True, description="是否试运行（不落库）")
