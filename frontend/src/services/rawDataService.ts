import api from './api';

// 定义原始数据接口类型
export interface RawData {
  id: string;
  session_id: string;
  data_type: string;
  data_value?: string;
  data_subtype?: string;
  data_unit?: string;
  data_format?: string;
  bucket_name?: string;
  object_key?: string;
  capture_time: string;
  location_geom?: string;
  altitude_m?: number;
  heading?: number;
  sensor_meta?: Record<string, any>;
  file_meta?: Record<string, any>;
  acquisition_meta?: Record<string, any>;
  quality_score?: number;
  quality_flags?: Record<string, any>;
  checksum?: string;
  is_valid?: boolean;
  validation_notes?: string;
  created_at: string;
  updated_at?: string;
  session?: {
    id: string;
    mission_name?: string;
    mission_type: string;
    field?: {
      name: string;
    };
    device?: {
      name: string;
    };
  };
}

export interface RawDataListParams {
  user_id: string;
  page?: number;
  page_size?: number;
  session_id?: string;
  data_type?: string;
  data_subtype?: string;
  start_time?: string;
  end_time?: string;
}

export interface RawDataStatisticsParams {
  user_id?: string;
  session_ids?: string;
  data_type?: string;
  data_subtype?: string;
  start_time?: string;
  end_time?: string;
}

export interface RawDataStatistics {
  total_records: number;
  data_types: Record<string, number>;
  average_values: Record<string, number>;
  min_values: Record<string, number>;
  max_values: Record<string, number>;
  session_count: number;
}

export interface OverviewStatistics {
  total_devices: number;
  active_devices: number;
  today_sessions: number;
  total_data_records: number;
  recent_activities: Array<{
    time: string;
    content: string;
    type: string;
    timestamp: string | null;
  }>;
  system_status: {
    database: string;
    message_queue: string;
    disk_usage: string;
  };
}


export interface RawDataStatistics {
  total_records: number;
  data_types: Record<string, number>;
  average_values: Record<string, number>;
  min_values: Record<string, number>;
  max_values: Record<string, number>;
  session_count: number;
}

export interface RawDataCreate {
  session_id: string;
  data_type: string;
  data_value?: string;
  device_id?: string;
  device_display_name?: string;
  field_id?: string;
  field_display_name?: string;
  data_subtype?: string;
  data_unit?: string;
  data_format?: string;
  bucket_name?: string;
  object_key?: string;
  location_geom?: string;
  altitude_m?: number;
  heading?: number;
  sensor_meta?: Record<string, any>;
  file_meta?: Record<string, any>;
  acquisition_meta?: Record<string, any>;
  quality_score?: number;
  quality_flags?: string[];
  checksum?: string;
  is_valid?: boolean;
  validation_notes?: string;
  capture_time?: Date;
}

export interface RawDataTag {
  id: string;
  raw_data_id: string;
  tag_category: string;
  tag_value: string;
  confidence?: number;
  source: string;
  created_at: string;
}

export const rawDataService = {
  // 创建原始数据
  async createRawData(data: RawDataCreate) {
    console.log('[前端RawDataService] 发送创建原始数据请求');
    console.log('[前端RawDataService] 请求数据:', data);
    
    try {
      const response = await api.post('/api/raw-data', data);
      console.log('[前端RawDataService] 创建原始数据成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('创建原始数据失败:', error);
      throw error;
    }
  },

  // 获取原始数据列表
  async getRawDataList(params: RawDataListParams) {
    console.log('[前端RawDataService] 发送获取原始数据列表请求');
    console.log('[前端RawDataService] 请求参数:', params);
    
    try {
      const response = await api.get('/api/raw-data/list', { params });
      console.log('[前端RawDataService] 获取原始数据列表成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取原始数据列表失败:', error);
      throw error;
    }
  },

  // 获取原始数据详情
  async getRawDataDetail(rawDataId: string, userId: string) {
    console.log('[前端RawDataService] 发送获取原始数据详情请求');
    console.log('[前端RawDataService] 数据ID:', rawDataId, '用户ID:', userId);
    
    try {
      const response = await api.get(`/api/raw-data/${rawDataId}`, {
        params: { user_id: userId }
      });
      console.log('[前端RawDataService] 获取原始数据详情成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取原始数据详情失败:', error);
      throw error;
    }
  },

  // 更新处理状态
  async updateProcessingStatus(rawDataId: string, processingStatus: string, userId: string) {
    console.log('[前端RawDataService] 发送更新处理状态请求');
    console.log('[前端RawDataService] 数据ID:', rawDataId, '状态:', processingStatus, '用户ID:', userId);
    
    try {
      const response = await api.put(`/api/raw-data/${rawDataId}/processing-status`, {
        processing_status: processingStatus,
        user_id: userId
      });
      console.log('[前端RawDataService] 更新处理状态成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('更新处理状态失败:', error);
      throw error;
    }
  },

  // 更新AI分析状态
  async updateAIStatus(rawDataId: string, aiStatus: string, userId: string) {
    console.log('[前端RawDataService] 发送更新AI分析状态请求');
    console.log('[前端RawDataService] 数据ID:', rawDataId, '状态:', aiStatus, '用户ID:', userId);
    
    try {
      const response = await api.put(`/api/raw-data/${rawDataId}/ai-status`, {
        ai_status: aiStatus,
        user_id: userId
      });
      console.log('[前端RawDataService] 更新AI分析状态成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('更新AI分析状态失败:', error);
      throw error;
    }
  },

  // 添加原始数据标签
  async addRawDataTag(
    rawDataId: string, 
    tagCategory: string, 
    tagValue: string, 
    userId: string,
    confidence?: number,
    source?: string
  ) {
    console.log('[前端RawDataService] 发送添加原始数据标签请求');
    console.log('[前端RawDataService] 数据ID:', rawDataId, '标签:', tagCategory, tagValue, '用户ID:', userId);
    
    try {
      const response = await api.post(`/api/raw-data/${rawDataId}/tags`, {
        tag_category: tagCategory,
        tag_value: tagValue,
        confidence,
        source: source || 'manual',
        user_id: userId
      });
      console.log('[前端RawDataService] 添加原始数据标签成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('添加原始数据标签失败:', error);
      throw error;
    }
  },

  // 获取原始数据标签
  async getRawDataTags(rawDataId: string, userId: string) {
    console.log('[前端RawDataService] 发送获取原始数据标签请求');
    console.log('[前端RawDataService] 数据ID:', rawDataId, '用户ID:', userId);
    
    try {
      const response = await api.get(`/api/raw-data/${rawDataId}/tags`, {
        params: { user_id: userId }
      });
      console.log('[前端RawDataService] 获取原始数据标签成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取原始数据标签失败:', error);
      throw error;
    }
  },

  // 获取会话的数据类型
  async getSessionDataTypes(sessionId: string, dataType?: string) {
    console.log('[前端RawDataService] 发送获取会话数据类型请求');
    console.log('[前端RawDataService] 会话ID:', sessionId, '数据类型:', dataType);
    
    try {
      const params = dataType ? { data_type: dataType } : {};
      const response = await api.get(`/api/raw-data/session/${sessionId}/data-types`, { params });
      console.log('[前端RawDataService] 获取会话数据类型成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取会话数据类型失败:', error);
      throw error;
    }
  },

  // 获取数据统计信息
  async getRawDataStatistics(params: RawDataStatisticsParams) {
    console.log('[前端RawDataService] 发送获取数据统计请求');
    console.log('[前端RawDataService] 请求参数:', params);

    try {
      const response = await api.get('/api/raw-data/statistics', { params });
      console.log('[前端RawDataService] 获取数据统计成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取数据统计失败:', error);
      throw error;
    }
  },

  // 获取时序数据（用于折线图）
  async getTimeseriesData(params: {
    session_ids?: string;
    data_subtypes?: string;
    start_time?: string;
    end_time?: string;
    limit?: number;
  }) {
    console.log('[前端RawDataService] 发送获取时序数据请求');
    console.log('[前端RawDataService] 请求参数:', params);

    try {
      const response = await api.get('/api/raw-data/timeseries', { params });
      console.log('[前端RawDataService] 获取时序数据成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取时序数据失败:', error);
      throw error;
    }
  },

  // 获取概览统计信息
  async getOverviewStatistics() {
    console.log('[前端RawDataService] 发送获取概览统计请求');

    try {
      const response = await api.get('/api/raw-data/overview');
      console.log('[前端RawDataService] 获取概览统计成功:', response.data);
      return response.data;
    } catch (error) {
      console.error('获取概览统计失败:', error);
      throw error;
    }
  },

  // 导出原始数据
  async exportRawData(params: {
    user_id: string;
    format?: 'csv' | 'json' | 'zip';
    session_id?: string;
    data_type?: string;
    data_subtype?: string;
    start_time?: string;
    end_time?: string;
  }) {
    console.log('[前端RawDataService] 发送导出原始数据请求');
    console.log('[前端RawDataService] 导出参数:', params);

    const format = params.format || 'csv';
    const timestamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    const filenameMap = {
      csv: `数据导出_${timestamp}.csv`,
      json: `数据导出_${timestamp}.json`,
      zip: `数据导出_${timestamp}.zip`
    };

    try {
      const response = await api.get('/api/raw-data/export', {
        params,
        responseType: 'blob',
        // 自定义验证状态码：只有 2xx 算成功，其他都算失败
        validateStatus: (status) => status >= 200 && status < 300
      });

      // 对于 JSON 格式，2xx 响应直接信任（后端已设置 Content-Disposition header）
      // 对于 CSV/ZIP，通过检查 content-type 来判断是否为错误
      const contentType = response.headers['content-type'];

      // 只有 CSV 和 ZIP 格式才需要检查 content-type（JSON 格式的 content-type 就是 application/json）
      if (format !== 'json') {
        if (contentType && contentType.includes('application/json')) {
          const errorText = await response.data.text();
          try {
            const errorData = JSON.parse(errorText);
            throw new Error(errorData.detail || '导出失败');
          } catch (e) {
            if (e instanceof Error && e.message !== '导出失败') {
              throw new Error(errorText || '导出失败');
            }
            throw e;
          }
        }
      }

      // 创建下载链接
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', filenameMap[format]);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);

      console.log('[前端RawDataService] 导出原始数据成功');
      return { success: true };
    } catch (error: any) {
      console.error('导出原始数据失败:', error);
      
      // 尝试从错误响应中提取详细信息
      let errorMessage = '导出失败，请稍后再试';
      
      if (error.response?.data instanceof Blob) {
        // Blob 类型错误响应
        try {
          const errorText = await error.response.data.text();
          const errorData = JSON.parse(errorText);
          errorMessage = errorData.detail || errorMessage;
        } catch {
          // 如果解析失败，使用默认消息
        }
      } else if (error.response?.data?.detail) {
        errorMessage = error.response.data.detail;
      } else if (error.message) {
        errorMessage = error.message;
      }
      
      console.error('[前端RawDataService] 错误详情:', errorMessage);
      throw new Error(errorMessage);
    }
  }
};

// 为了向后兼容，导出单独的函数
export const createRawData = rawDataService.createRawData;
export const getRawDataList = rawDataService.getRawDataList;
export const getRawDataDetail = rawDataService.getRawDataDetail;
export const updateProcessingStatus = rawDataService.updateProcessingStatus;
export const updateAIStatus = rawDataService.updateAIStatus;
export const addRawDataTag = rawDataService.addRawDataTag;
export const getRawDataTags = rawDataService.getRawDataTags;
export const getRawDataStatistics = rawDataService.getRawDataStatistics;
export const exportRawData = rawDataService.exportRawData;