import api from './api';

export interface AnnotationTag {
  id: string;
  group_id: string;
  label: string;
  color?: string;
  hotkey?: string;
  sort_order: number;
  enabled: boolean;
}

/** 标签可编辑字段（PUT /tags/{id}） */
export interface AnnotationTagUpdatePayload {
  label?: string;
  color?: string | null;
  hotkey?: string | null;
  sort_order?: number;
  enabled?: boolean;
}

export interface AnnotationTagGroup {
  id: string;
  name: string;
  color?: string;
  scope_subtypes: string[];
  selection_mode: 'single' | 'multi';
  enabled: boolean;
  created_at?: string;
  tags: AnnotationTag[];
}

export interface RawDataBrief {
  id: string;
  session_id?: string;
  data_type: string;
  data_subtype?: string;
  data_value?: string;
  data_unit?: string;
  data_format?: string;
  capture_time?: string;
  bucket_name?: string;
  object_key?: string;
  quality_score?: number;
}

/** 算法打标留在数据包上的建议摘要 */
export interface BundleAiInfo {
  task_id?: string;
  algorithm_id?: string;
  algorithm_name?: string;
  group_id?: string;
  label?: string;
  confidence?: number;
  accepted: boolean;
  needs_review: boolean;
  suggestions: { label: string; tag_id?: string; confidence?: number }[];
}

export interface BundleListItem {
  id: string;
  job_id: string;
  subject_raw_data_id?: string;
  session_id?: string;
  capture_time?: string;
  co_data_ids: string[];
  status: 'pending' | 'done';
  subject?: RawDataBrief | null;
  annotation_count: number;
  /** 有算法打标结果时才会返回 */
  needs_review?: boolean;
  ai?: BundleAiInfo;
}

export interface BundleDetail extends BundleListItem {
  co_data: RawDataBrief[];
  annotations: {
    id: string;
    bundle_id: string;
    group_id: string;
    tag_id: string;
    /** manual=人工 / ai=算法写入 / reviewed=人工复核算法建议 */
    source: string;
    confidence?: number;
  }[];
}

export interface AnnotationJob {
  id: string;
  name: string;
  filter_config: {
    session_ids?: string[];
    start_time?: string;
    end_time?: string;
    subject_subtypes?: string[];
    co_subtypes?: string[];
    /** 以下为「数据选择器」用到的扩展字段，后端支持后生效；未支持时会被忽略 */
    raw_data_ids?: string[];
    exclude_raw_data_ids?: string[];
    data_types?: string[];
    tag_ids?: string[];
    free_tags?: string[];
    tag_match?: string;
    only_untagged?: boolean;
  };
  group_ids: string[];
  bundle_window_sec: number;
  mode: 'bundle' | 'single';
  status: 'active' | 'completed' | 'archived';
  progress_total: number;
  progress_done: number;
  created_at?: string;
  queue_size?: number;
}

export interface AnnotationGroupSelection {
  group_id: string;
  tag_ids: string[];
}

/** 建工作前的范围预览 */
export interface JobPreviewRequest {
  filter_config: AnnotationJob['filter_config'];
  mode?: 'bundle' | 'single';
  bundle_window_sec?: number;
}

export interface JobPreviewResult {
  matched_count: number;
  bundle_count: number;
  anchor_count: number;
  standalone_count: number;
  co_data_link_count: number;
  mode: 'bundle' | 'single';
  bundle_window_sec: number;
  unmatched_raw_data_ids: string[];
}

/** 按算法类别批量建组的结果 */
export interface TagGroupFromClassesResult {
  group: AnnotationTagGroup;
  mapping: Record<string, string>;
  job?: AnnotationJob;
}

export interface BatchAnnotationsResult {
  updated: number;
  skipped: number;
}

/** 算法广场里可用于算法打标的算法（仅运行中） */
export interface AlgorithmOption {
  id: string;
  name: string;
  status: string;
}

/** 算法的类别清单（来自边缘包清单） */
export interface AlgorithmClasses {
  classes: string[];
  class_names_zh: Record<string, string>;
}

/** GET /auto-tag/options：算法类别与标签的自动配对结果 */
export interface AutoTagOptions {
  algorithm: { id: string; name: string; status: string; deployed?: boolean };
  classes: string[];
  class_names_zh: Record<string, string>;
  tags: AnnotationTag[];
  mapping: Record<string, string>;
  unmatched_classes: string[];
  unmatched_tags: string[];
}

export interface AutoTagTask {
  id: string;
  algorithm_id: string;
  algorithm_name: string;
  tag_group_id: string;
  threshold: number;
  auto_accept: boolean;
  scope: {
    job_id?: string;
    only_pending?: boolean;
    session_ids?: string[];
    subject_subtypes?: string[];
  };
  mapping: Record<string, string>;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
  total: number;
  done: number;
  auto_tagged: number;
  need_review: number;
  failed: number;
  error?: string | null;
  created_at?: string;
  finished_at?: string;
}

export interface AutoTagCreatePayload {
  algorithm_id: string;
  tag_group_id: string;
  /** 置信度阈值 0~1 */
  threshold: number;
  /** 达到阈值的数据包是否同时标记为已完成 */
  auto_accept: boolean;
  scope: NonNullable<AutoTagTask['scope']>;
  /** 算法类别名 → 标签ID（跳过的类别不写入） */
  mapping: Record<string, string>;
}

/** 统一解包 {code, data} 响应（算法广场等接口直接返回对象，原样返回） */
const unwrap = (resp: { data: { code?: number; data?: unknown; message?: string } }) => {
  const body = resp.data;
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 200) throw new Error(body.message || '请求失败');
    return body.data;
  }
  return body;
};

/** FastAPI 的 detail 可能是字符串，也可能是校验错误数组 */
const formatDetail = (detail: unknown): string | null => {
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: string } | undefined;
    return first?.msg || null;
  }
  return null;
};

/**
 * 从 catch 参数（unknown）提取可读错误信息。
 * 优先取后端 4xx/5xx 响应里的 detail（如单选标签组多选的中文原因），再退回 Error.message。
 */
export const errMsg = (e: unknown): string => {
  const detail = (e as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail;
  const formatted = formatDetail(detail);
  if (formatted) return formatted;
  if (e instanceof Error) return e.message;
  if (typeof e === 'object' && e !== null && 'message' in e) {
    return String((e as { message: unknown }).message);
  }
  return '请稍后再试';
};

const annotationService = {
  // ---- 标签组 / 标签 ----
  async getTagGroups(): Promise<AnnotationTagGroup[]> {
    return unwrap(await api.get('/api/annotation/tag-groups')) as AnnotationTagGroup[];
  },
  async createTagGroup(payload: {
    name: string;
    color?: string;
    scope_subtypes?: string[];
    selection_mode?: string;
  }): Promise<AnnotationTagGroup> {
    return unwrap(await api.post('/api/annotation/tag-groups', payload)) as AnnotationTagGroup;
  },
  async updateTagGroup(groupId: string, payload: Record<string, unknown>) {
    return unwrap(await api.put(`/api/annotation/tag-groups/${groupId}`, payload));
  },
  async deleteTagGroup(groupId: string) {
    return unwrap(await api.delete(`/api/annotation/tag-groups/${groupId}`));
  },
  async createTag(payload: {
    group_id: string;
    label: string;
    color?: string;
    hotkey?: string;
    sort_order?: number;
  }): Promise<AnnotationTag> {
    return unwrap(await api.post('/api/annotation/tags', payload)) as AnnotationTag;
  },
  /** 改名 / 改颜色 / 改快捷键 / 停用 */
  async updateTag(tagId: string, payload: AnnotationTagUpdatePayload): Promise<AnnotationTag> {
    return unwrap(await api.put(`/api/annotation/tags/${tagId}`, payload)) as AnnotationTag;
  },
  /** 按给定顺序物理重排组内标签（写 sort_order） */
  async reorderTags(groupId: string, tagIds: string[]): Promise<AnnotationTag[]> {
    return unwrap(await api.put(`/api/annotation/tag-groups/${groupId}/tags/order`, {
      tag_ids: tagIds
    })) as AnnotationTag[];
  },
  async deleteTag(tagId: string) {
    return unwrap(await api.delete(`/api/annotation/tags/${tagId}`)) as {
      ok: boolean;
      deactivated: boolean;
      reason?: string;
    };
  },

  // ---- 标注工作 ----
  async createJob(payload: {
    name: string;
    filter_config: AnnotationJob['filter_config'];
    group_ids: string[];
    bundle_window_sec?: number;
    mode?: 'bundle' | 'single';
  }): Promise<AnnotationJob> {
    return unwrap(await api.post('/api/annotation/jobs', payload)) as AnnotationJob;
  },
  /** 预览筛选范围与预计数据包数量（不写库） */
  async previewJob(payload: JobPreviewRequest): Promise<JobPreviewResult> {
    return unwrap(await api.post('/api/annotation/jobs/preview', payload)) as JobPreviewResult;
  },
  /** 完整替换一个工作启用的标签组 */
  async updateJobGroups(jobId: string, groupIds: string[]): Promise<AnnotationJob> {
    return unwrap(await api.put(`/api/annotation/jobs/${jobId}/groups`, {
      group_ids: groupIds
    })) as AnnotationJob;
  },
  async getJobs(): Promise<AnnotationJob[]> {
    return unwrap(await api.get('/api/annotation/jobs')) as AnnotationJob[];
  },
  async updateJobStatus(jobId: string, status: string): Promise<AnnotationJob> {
    return unwrap(await api.put(`/api/annotation/jobs/${jobId}/status`, { status })) as AnnotationJob;
  },
  async deleteJob(jobId: string) {
    return unwrap(await api.delete(`/api/annotation/jobs/${jobId}`));
  },

  // ---- 数据包与标注 ----
  async getBundles(
    jobId: string,
    params?: { status?: string; needs_review?: boolean; page?: number; page_size?: number }
  ): Promise<{
    items: BundleListItem[];
    pagination: { page: number; page_size: number; total_count: number };
  }> {
    return unwrap(await api.get(`/api/annotation/jobs/${jobId}/bundles`, { params })) as {
      items: BundleListItem[];
      pagination: { page: number; page_size: number; total_count: number };
    };
  },
  async getBundleDetail(bundleId: string): Promise<BundleDetail> {
    return unwrap(await api.get(`/api/annotation/bundles/${bundleId}`)) as BundleDetail;
  },
  async saveAnnotations(bundleId: string, items: AnnotationGroupSelection[]): Promise<BundleDetail> {
    return unwrap(await api.put(`/api/annotation/bundles/${bundleId}/annotations`, { items })) as BundleDetail;
  },
  /**
   * 队列批量打标：每个数据包按标签组整组替换；only_pending=true 跳过已标注的数据包。
   * 单选标签组传入多个标签时后端返回 400（detail 为中文原因）。
   */
  async batchSaveAnnotations(
    jobId: string,
    payload: { bundle_ids: string[]; items: AnnotationGroupSelection[]; only_pending: boolean }
  ): Promise<BatchAnnotationsResult> {
    return unwrap(await api.post(`/api/annotation/jobs/${jobId}/bundles/batch`, payload)) as BatchAnnotationsResult;
  },
  /**
   * 处理算法建议：accept 把候选标签写入并记为「已复核」来源（tag_ids 不传则采纳全部候选），
   * reject 仅忽略建议。
   */
  async resolveAiSuggestion(
    bundleId: string,
    payload: { action: 'accept' | 'reject'; tag_ids?: string[] }
  ): Promise<BundleDetail> {
    return unwrap(await api.post(`/api/annotation/bundles/${bundleId}/ai-suggestion`, payload)) as BundleDetail;
  },

  // ---- 算法打标 ----
  /** 可选算法：算法广场中「运行中」的算法（复用算法列表接口，前端按 status 过滤） */
  async getRunningAlgorithms(): Promise<AlgorithmOption[]> {
    const resp = await api.get('/api/algorithms', { params: { page: 1, page_size: 200 } });
    const items = unwrap(resp) as { items?: AlgorithmOption[] };
    return (items.items || []).filter((a) => a.status === 'running');
  },
  /** 发起前的选项：算法类别与目标标签组的自动配对结果；标签组可不传 */
  async getAutoTagOptions(algorithmId: string, tagGroupId?: string): Promise<AutoTagOptions> {
    return unwrap(await api.get('/api/annotation/auto-tag/options', {
      params: {
        algorithm_id: algorithmId,
        ...(tagGroupId ? { tag_group_id: tagGroupId } : {})
      }
    })) as AutoTagOptions;
  },
  /** 只按算法取类别：优先用标注模块 options，失败时回退算法边缘包清单 */
  async getAlgorithmClasses(algorithmId: string): Promise<AlgorithmClasses> {
    try {
      const options = await annotationService.getAutoTagOptions(algorithmId);
      return { classes: options.classes || [], class_names_zh: options.class_names_zh || {} };
    } catch {
      const resp = await api.get(`/api/algorithms/${algorithmId}/edge/manifest`);
      const models = (resp.data?.models || []) as Array<{
        deployed?: boolean;
        classes?: string[];
        class_names_zh?: Record<string, string> | null;
      }>;
      const deployed = models.filter((m) => m.deployed);
      const source = deployed.length > 0 ? deployed : models;
      const classes: string[] = [];
      const classNamesZh: Record<string, string> = {};
      for (const model of source) {
        for (const cls of model.classes || []) {
          if (!classes.includes(cls)) classes.push(cls);
        }
        Object.assign(classNamesZh, model.class_names_zh || {});
      }
      return { classes, class_names_zh: classNamesZh };
    }
  },
  /** 按算法类别批量创建标签组；传 job_id 时后端会在同一事务内加入该工作 */
  async createGroupFromClasses(payload: {
    name: string;
    color?: string;
    selection_mode?: 'single' | 'multi';
    scope_subtypes?: string[];
    classes: string[];
    class_names_zh?: Record<string, string>;
    job_id?: string;
    onProgress?: (done: number, total: number) => void;
  }): Promise<TagGroupFromClassesResult> {
    payload.onProgress?.(0, payload.classes.length);
    const result = unwrap(await api.post('/api/annotation/tag-groups/from-classes', {
      name: payload.name,
      color: payload.color,
      selection_mode: payload.selection_mode,
      scope_subtypes: payload.scope_subtypes,
      classes: payload.classes,
      class_names_zh: payload.class_names_zh,
      job_id: payload.job_id
    })) as TagGroupFromClassesResult;
    payload.onProgress?.(payload.classes.length, payload.classes.length);
    return result;
  },
  async createAutoTag(payload: AutoTagCreatePayload): Promise<AutoTagTask> {
    return unwrap(await api.post('/api/annotation/auto-tag', payload)) as AutoTagTask;
  },
  /** 任务列表；传 jobId 时只看该标注工作的任务 */
  async getAutoTagTasks(jobId?: string): Promise<AutoTagTask[]> {
    return unwrap(await api.get('/api/annotation/auto-tag', {
      params: jobId ? { job_id: jobId } : undefined
    })) as AutoTagTask[];
  },
  async getAutoTagTask(taskId: string): Promise<AutoTagTask> {
    return unwrap(await api.get(`/api/annotation/auto-tag/${taskId}`)) as AutoTagTask;
  },
  async cancelAutoTag(taskId: string): Promise<AutoTagTask> {
    return unwrap(await api.post(`/api/annotation/auto-tag/${taskId}/cancel`)) as AutoTagTask;
  },
};

export default annotationService;
