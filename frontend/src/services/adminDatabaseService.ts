/**
 * 数据库管理服务
 * 对应后端 /api/admin/database 下的管理员接口
 */

import api from './api';

export interface DatabaseInfo {
    user_id: string;
    username?: string | null;
    email?: string | null;
    database_name: string;
    database_host: string;
    database_port: number;
    is_active: boolean;
    created_at: string;
    /** 以下容量指标由后端在用户库内实时采集 */
    storage_size_bytes?: number | null;
    storage_size_mb?: number | null;
    table_count?: number | null;
    record_count?: number | null;
    metrics_error?: string | null;
    metrics_collected_at?: string | null;
}

export interface DatabaseCreateRequest {
    user_id: string;
    database_host?: string;
    database_port?: number;
}

export interface DatabasePoolInfo {
    user_id: string;
    pool_size: number;
    checked_out: number;
    checked_in: number;
    overflow: number;
}

export interface DatabaseStats {
    total_users: number;
    users: DatabasePoolInfo[];
}

export interface SchemaVersion {
    version: string;
    applied_at: string;
    migration_file?: string | null;
    description?: string | null;
}

export interface SchemaVersionPayload {
    version: string;
    migration_file?: string;
    description?: string;
}

export interface DatabaseMutationResult {
    message: string;
    database?: Record<string, unknown>;
}

export interface ConnectionSyncResult {
    message: string;
    active_connections: number;
    target_connections: number;
    removed_connections: number;
    pending_connections: number;
}

type ApiErrorShape = { response?: { data?: { detail?: string } } };

const toMessage = (error: unknown, fallback: string): string => {
    const detail = (error as ApiErrorShape)?.response?.data?.detail;
    return detail || fallback;
};

const adminDatabaseService = {
    async listDatabases(): Promise<DatabaseInfo[]> {
        try {
            const response = await api.get('/api/admin/database/list');
            return response.data;
        } catch (error) {
            console.error('获取用户数据库列表失败:', error);
            throw new Error(toMessage(error, '获取用户数据库列表失败'));
        }
    },

    async getDatabaseInfo(userId: string): Promise<DatabaseInfo> {
        try {
            const response = await api.get(`/api/admin/database/info/${encodeURIComponent(userId)}`);
            return response.data;
        } catch (error) {
            console.error('获取数据库详情失败:', error);
            throw new Error(toMessage(error, '获取数据库详情失败'));
        }
    },

    async createDatabase(payload: DatabaseCreateRequest): Promise<DatabaseMutationResult> {
        try {
            const response = await api.post('/api/admin/database/create', payload);
            return response.data;
        } catch (error) {
            console.error('创建用户数据库失败:', error);
            throw new Error(toMessage(error, '创建用户数据库失败'));
        }
    },

    async deleteDatabase(userId: string): Promise<DatabaseMutationResult> {
        try {
            const response = await api.delete(`/api/admin/database/${encodeURIComponent(userId)}`);
            return response.data;
        } catch (error) {
            console.error('删除用户数据库失败:', error);
            throw new Error(toMessage(error, '删除用户数据库失败'));
        }
    },

    async recreateDatabase(userId: string): Promise<DatabaseMutationResult> {
        try {
            const response = await api.post(`/api/admin/database/recreate/${encodeURIComponent(userId)}`);
            return response.data;
        } catch (error) {
            console.error('重建用户数据库失败:', error);
            throw new Error(toMessage(error, '重建用户数据库失败'));
        }
    },

    async getStats(): Promise<DatabaseStats> {
        try {
            const response = await api.get('/api/admin/database/stats');
            return response.data;
        } catch (error) {
            console.error('获取数据库连接统计失败:', error);
            throw new Error(toMessage(error, '获取数据库连接统计失败'));
        }
    },

    async syncConnections(): Promise<ConnectionSyncResult> {
        try {
            const response = await api.post('/api/admin/database/sync-connections');
            return response.data;
        } catch (error) {
            console.error('同步数据库连接失败:', error);
            throw new Error(toMessage(error, '同步数据库连接失败'));
        }
    },

    async getSchemaVersions(userId: string): Promise<SchemaVersion[]> {
        try {
            const response = await api.get(
                `/api/admin/database/schema-versions/${encodeURIComponent(userId)}`
            );
            return response.data?.versions || [];
        } catch (error) {
            console.error('获取 Schema 版本失败:', error);
            throw new Error(toMessage(error, '获取 Schema 版本失败'));
        }
    },

    async addSchemaVersion(
        userId: string,
        payload: SchemaVersionPayload
    ): Promise<DatabaseMutationResult> {
        try {
            const response = await api.post(
                `/api/admin/database/schema-version/${encodeURIComponent(userId)}`,
                null,
                { params: payload }
            );
            return response.data;
        } catch (error) {
            console.error('添加 Schema 版本失败:', error);
            throw new Error(toMessage(error, '添加 Schema 版本失败'));
        }
    },
};

export default adminDatabaseService;
