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
}

export interface BundleDetail extends BundleListItem {
  co_data: RawDataBrief[];
  annotations: {
    id: string;
    bundle_id: string;
    group_id: string;
    tag_id: string;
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

/** 统一解包 {code, data} 响应 */
const unwrap = (resp: { data: { code?: number; data?: unknown; message?: string } }) => {
  const body = resp.data;
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 200) throw new Error(body.message || '请求失败');
    return body.data;
  }
  return body;
};

/** 从 catch 参数（unknown）提取可读错误信息 */
export const errMsg = (e: unknown): string =>
  e instanceof Error
    ? e.message
    : typeof e === 'object' && e !== null && 'message' in e
      ? String((e as { message: unknown }).message)
      : '请稍后再试';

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
  async updateTag(tagId: string, payload: Record<string, unknown>) {
    return unwrap(await api.put(`/api/annotation/tags/${tagId}`, payload));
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
  async getBundles(jobId: string, params?: { status?: string; page?: number; page_size?: number }): Promise<{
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
};

export default annotationService;
