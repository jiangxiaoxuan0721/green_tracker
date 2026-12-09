/**
 * 管理员平台服务
 * 对应后端 /api/admin/platform 下的统计与用户管理接口
 */

import api from './api';

export interface AdminOverview {
  generated_at: string;
  users: {
    total: number;
    active: number;
    admins: number;
    suspended: number;
  };
  databases: {
    total: number;
    active: number;
    storage_bytes: number;
    storage_mb: number;
    table_count: number;
    record_count: number;
  };
  business: {
    fields: number;
    devices: number;
    sessions: number;
    raw_data: number;
    algorithms: number;
    api_keys: number;
  };
  connections: {
    cached: number;
    failed_user_dbs: number;
  };
  per_user: Array<{
    user_id: string;
    username: string;
    role: string;
    status: string;
    database_name: string | null;
    storage_size_bytes: number | null;
    storage_size_mb: number | null;
    table_count: number | null;
    record_count: number | null;
    metrics_error: string | null;
    fields: number;
    devices: number;
    sessions: number;
    raw_data: number;
  }>;
}

export interface AdminUser {
  user_id: string;
  username: string;
  email: string | null;
  role: string;
  status: string;
  created_at: string;
  last_login_at: string | null;
  database_name: string | null;
}

export interface AdminUsage {
  generated_at: string;
  business: {
    fields: number;
    devices: number;
    sessions: number;
    raw_data: number;
    algorithms: number;
    api_keys: number;
  };
  users: {
    total: number;
    active: number;
    admins: number;
    suspended: number;
  };
  minio: {
    data_bucket: string;
    algorithms_bucket: string;
    data_objects: number;
    data_bytes: number;
    algorithms_objects: number;
    algorithms_bytes: number;
    total_objects: number;
    total_bytes: number;
  };
  per_user: Array<{
    user_id: string;
    username: string;
    database_name: string | null;
    storage_size_bytes: number | null;
    storage_size_mb: number | null;
    table_count: number | null;
    record_count: number | null;
    metrics_error: string | null;
    fields: number;
    devices: number;
    sessions: number;
    raw_data: number;
    minio_objects: number;
    minio_bytes: number;
  }>;
  per_algorithm: Array<{
    id: string;
    uuid: string;
    name: string;
    author_name: string | null;
    minio_objects: number;
    minio_bytes: number;
  }>;
}

export interface AdminAlgorithm {
  id: string;
  uuid: string;
  name: string;
  description: string | null;
  category: string | null;
  author_name: string | null;
  version: string;
  status: string;
  framework: string | null;
  file_size: number | null;
  downloads: number;
  calls: number;
  rating: number | null;
  minio_path: string | null;
  docker_image: string | null;
  created_at: string;
  updated_at: string | null;
  edge_packages?: number;
  minio_objects?: number;
  minio_bytes?: number;
}

export interface AdminAlgorithmList {
  items: AdminAlgorithm[];
  total: number;
  page: number;
  page_size: number;
}

type ApiErrorShape = { response?: { data?: { detail?: string } } };

const toMessage = (error: unknown, fallback: string): string => {
  const detail = (error as ApiErrorShape)?.response?.data?.detail;
  return detail || fallback;
};

const adminService = {
  async getOverview(): Promise<AdminOverview> {
    try {
      const response = await api.get('/api/admin/platform/overview');
      return response.data;
    } catch (error) {
      console.error('获取平台统计失败:', error);
      throw new Error(toMessage(error, '获取平台统计失败'));
    }
  },

  async getUsers(keyword = ''): Promise<AdminUser[]> {
    try {
      const response = await api.get('/api/admin/platform/users', {
        params: keyword ? { keyword } : {},
      });
      return response.data;
    } catch (error) {
      console.error('获取用户列表失败:', error);
      throw new Error(toMessage(error, '获取用户列表失败'));
    }
  },

  async updateRole(userId: string, role: string): Promise<AdminUser> {
    try {
      const response = await api.patch(
        `/api/admin/platform/users/${encodeURIComponent(userId)}/role`,
        { role },
      );
      return response.data;
    } catch (error) {
      console.error('更新用户角色失败:', error);
      throw new Error(toMessage(error, '更新用户角色失败'));
    }
  },

  async updateStatus(userId: string, status: string): Promise<AdminUser> {
    try {
      const response = await api.patch(
        `/api/admin/platform/users/${encodeURIComponent(userId)}/status`,
        { status },
      );
      return response.data;
    } catch (error) {
      console.error('更新用户状态失败:', error);
      throw new Error(toMessage(error, '更新用户状态失败'));
    }
  },

  async getUsage(): Promise<AdminUsage> {
    try {
      const response = await api.get('/api/admin/platform/usage');
      return response.data;
    } catch (error) {
      console.error('获取用量统计失败:', error);
      throw new Error(toMessage(error, '获取用量统计失败'));
    }
  },

  async getAlgorithms(params: {
    keyword?: string;
    status?: string;
    page?: number;
    page_size?: number;
  } = {}): Promise<AdminAlgorithmList> {
    try {
      const response = await api.get('/api/admin/platform/algorithms', { params });
      return response.data;
    } catch (error) {
      console.error('获取算法列表失败:', error);
      throw new Error(toMessage(error, '获取算法列表失败'));
    }
  },

  async getAlgorithm(algorithmId: string): Promise<AdminAlgorithm> {
    try {
      const response = await api.get(
        `/api/admin/platform/algorithms/${encodeURIComponent(algorithmId)}`,
      );
      return response.data;
    } catch (error) {
      console.error('获取算法详情失败:', error);
      throw new Error(toMessage(error, '获取算法详情失败'));
    }
  },

  async deleteAlgorithm(algorithmId: string): Promise<{ message: string }> {
    try {
      const response = await api.delete(
        `/api/admin/platform/algorithms/${encodeURIComponent(algorithmId)}`,
      );
      return response.data;
    } catch (error) {
      console.error('删除算法失败:', error);
      throw new Error(toMessage(error, '删除算法失败'));
    }
  },
};

export default adminService;
