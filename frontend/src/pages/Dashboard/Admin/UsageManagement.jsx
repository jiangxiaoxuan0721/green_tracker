import { useCallback, useEffect, useState } from 'react'
import {
  Activity, BarChart3, Boxes, Database, Eye, HardDrive, KeyRound, Layers, Radio, RefreshCw
} from 'lucide-react'
import { PageHeader, Button, Card, Drawer, DrawerField, DrawerSection } from '@/components/ui'
import { DataTable, StatsBar } from '@/components/business'
import adminService from '@/services/adminService'
import useToast from '@/hooks/useToast'
import './Admin.css'

const formatBytes = (bytes) => {
  const value = Number(bytes || 0)
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false })
}

const formatUserStorage = (row) => {
  const value = Number(row?.storage_size_bytes)
  if (!Number.isFinite(value) || value < 0) return null
  return `${formatBytes(value)}（${value.toLocaleString('zh-CN')} 字节）`
}

const UsageManagement = () => {
  const { success: showSuccess, error: showError } = useToast()
  const [usage, setUsage] = useState(null)
  const [loading, setLoading] = useState(false)
  const [selectedUser, setSelectedUser] = useState(null)
  const [selectedAlgorithm, setSelectedAlgorithm] = useState(null)

  const loadUsage = useCallback(async () => {
    try {
      setLoading(true)
      const data = await adminService.getUsage()
      setUsage(data)
    } catch (err) {
      showError(err?.message || '加载用量统计失败')
    } finally {
      setLoading(false)
    }
  }, [showError])

  useEffect(() => {
    loadUsage()
  }, [loadUsage])

  const perUser = usage?.per_user || []
  const perAlgorithm = usage?.per_algorithm || []

  const businessStats = [
    { key: 'fields', label: '地块', value: usage?.business.fields ?? 0, icon: Layers },
    { key: 'devices', label: '设备', value: usage?.business.devices ?? 0, icon: Radio },
    { key: 'sessions', label: '采集任务', value: usage?.business.sessions ?? 0, icon: Activity },
    { key: 'raw', label: '原始数据', value: usage?.business.raw_data ?? 0, icon: Database, tone: 'primary' },
    { key: 'algorithms', label: '算法', value: usage?.business.algorithms ?? 0, icon: BarChart3 },
    { key: 'keys', label: '有效密钥', value: usage?.business.api_keys ?? 0, icon: KeyRound }
  ]

  const storageStats = [
    { key: 'data', label: '用户文件', value: formatBytes(usage?.minio.data_bytes), icon: HardDrive, tone: 'primary' },
    { key: 'algorithms', label: '算法包', value: formatBytes(usage?.minio.algorithms_bytes), icon: Boxes, tone: 'success' },
    { key: 'total', label: '合计', value: formatBytes(usage?.minio.total_bytes), icon: HardDrive },
    { key: 'objects', label: '对象数', value: usage?.minio.total_objects ?? 0, icon: Layers }
  ]

  const copyProps = {
    onCopied: () => showSuccess('已复制'),
    onCopyError: () => showError('复制失败')
  }

  const userColumns = [
    { title: '用户', dataIndex: 'username', render: (value) => (
      <div className="admin-user-cell">
        <strong title={value}>{value}</strong>
      </div>
    ) },
    { title: '任务', dataIndex: 'sessions' },
    { title: '数据', dataIndex: 'raw_data' },
    { title: '存储', dataIndex: 'minio_bytes', render: (value) => formatBytes(value) },
    { title: '操作', dataIndex: 'user_id', render: (_, row) => (
      <div className="admin-actions">
        <Button
          size="small"
          variant="ghost"
          icon={Eye}
          title="详情"
          onClick={(e) => { e.stopPropagation(); setSelectedUser(row) }}
        >
          详情
        </Button>
      </div>
    ) }
  ]

  const algorithmColumns = [
    { title: '算法', dataIndex: 'name', render: (value) => (
      <div className="admin-user-cell">
        <strong title={value}>{value}</strong>
      </div>
    ) },
    { title: '发布者', dataIndex: 'author_name', render: (value) => value || '-' },
    { title: '占用', dataIndex: 'minio_bytes', render: (value) => formatBytes(value) },
    { title: '操作', dataIndex: 'id', render: (_, row) => (
      <div className="admin-actions">
        <Button
          size="small"
          variant="ghost"
          icon={Eye}
          title="详情"
          onClick={(e) => { e.stopPropagation(); setSelectedAlgorithm(row) }}
        >
          详情
        </Button>
      </div>
    ) }
  ]

  return (
    <div className="admin-page">
      <PageHeader
        icon={BarChart3}
        title="用量管理"
        description={`地块、设备、任务与 MinIO 存储真实用量；统计时间：${formatDate(usage?.generated_at)}`}
        actions={
          <Button variant="outline" icon={RefreshCw} onClick={loadUsage} loading={loading}>
            刷新用量
          </Button>
        }
      />

      <StatsBar items={businessStats} loading={loading} />
      <StatsBar items={storageStats} loading={loading} />

      <Card title="用户用量明细" subtitle={`共 ${perUser.length} 个用户`}>
        <DataTable
          columns={userColumns}
          data={perUser}
          loading={loading}
          rowKey="user_id"
          emptyMessage="暂无用户"
        />
      </Card>

      <Card title="算法存储明细" subtitle={`共 ${perAlgorithm.length} 个算法`}>
        <DataTable
          columns={algorithmColumns}
          data={perAlgorithm}
          loading={loading}
          rowKey="id"
          emptyMessage="暂无算法"
        />
      </Card>

      <Drawer
        isOpen={Boolean(selectedUser)}
        onClose={() => setSelectedUser(null)}
        title={selectedUser?.username || '用户用量详情'}
        subtitle={selectedUser?.user_id}
        footer={<Button variant="outline" onClick={() => setSelectedUser(null)}>关闭</Button>}
      >
        {selectedUser && (
          <>
            <DrawerSection title="账号信息">
              <DrawerField label="用户名" value={selectedUser.username} />
              <DrawerField label="用户 ID" value={selectedUser.user_id} copyable {...copyProps} />
            </DrawerSection>

            <DrawerSection title="用户数据库">
              <DrawerField
                label="数据库"
                value={selectedUser.database_name}
                emptyText="未分配独立数据库"
                copyable
                {...copyProps}
              />
              <DrawerField
                label="存储占用"
                value={formatUserStorage(selectedUser)}
                emptyText={selectedUser.metrics_error || '暂未采集到'}
              />
              <DrawerField
                label="表数"
                value={selectedUser.table_count}
                emptyText={selectedUser.metrics_error || '暂未采集到'}
              />
              <DrawerField
                label="记录数"
                value={selectedUser.record_count}
                emptyText={selectedUser.metrics_error || '暂未采集到'}
              />
            </DrawerSection>

            <DrawerSection title="业务数据">
              <DrawerField label="地块" value={selectedUser.fields ?? 0} />
              <DrawerField label="设备" value={selectedUser.devices ?? 0} />
              <DrawerField label="采集任务" value={selectedUser.sessions ?? 0} />
              <DrawerField label="原始数据" value={selectedUser.raw_data ?? 0} />
            </DrawerSection>

            <DrawerSection title="MinIO 存储">
              <DrawerField label="对象数" value={selectedUser.minio_objects ?? 0} />
              <DrawerField label="占用" value={formatBytes(selectedUser.minio_bytes)} />
            </DrawerSection>
          </>
        )}
      </Drawer>

      <Drawer
        isOpen={Boolean(selectedAlgorithm)}
        onClose={() => setSelectedAlgorithm(null)}
        title={selectedAlgorithm?.name || '算法存储详情'}
        subtitle={selectedAlgorithm?.uuid}
        footer={<Button variant="outline" onClick={() => setSelectedAlgorithm(null)}>关闭</Button>}
      >
        {selectedAlgorithm && (
          <>
            <DrawerSection title="算法信息">
              <DrawerField label="算法名称" value={selectedAlgorithm.name} copyable {...copyProps} />
              <DrawerField label="算法 ID" value={selectedAlgorithm.id} copyable {...copyProps} />
              <DrawerField label="UUID" value={selectedAlgorithm.uuid} copyable {...copyProps} />
              <DrawerField label="发布者" value={selectedAlgorithm.author_name} emptyText="未填写" />
            </DrawerSection>

            <DrawerSection title="MinIO 存储">
              <DrawerField label="对象数" value={selectedAlgorithm.minio_objects ?? 0} />
              <DrawerField label="占用" value={formatBytes(selectedAlgorithm.minio_bytes)} />
            </DrawerSection>
          </>
        )}
      </Drawer>
    </div>
  )
}

export default UsageManagement
