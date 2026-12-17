import { useCallback, useEffect, useState } from 'react'
import {
  Activity, AlertTriangle, BarChart3, Database, Eye, HardDrive, KeyRound, Layers, Radio,
  RefreshCw, ShieldCheck, Users
} from 'lucide-react'
import { PageHeader, Button, Card, Alert, Drawer, DrawerField, DrawerSection } from '@/components/ui'
import { DataTable, StatsBar, StatusBadge } from '@/components/business'
import adminService from '@/services/adminService'
import useToast from '@/hooks/useToast'
import './Admin.css'

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false })
}

const formatBytes = (bytes) => {
  const value = Number(bytes)
  if (!Number.isFinite(value) || value < 0) return '-'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(2)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

const formatUserStorage = (row) => {
  const readable = formatBytes(row?.storage_size_bytes)
  if (readable === '-') return null
  return `${readable}（${Number(row.storage_size_bytes).toLocaleString('zh-CN')} 字节）`
}

const AdminOverview = () => {
  const { success: showSuccess, error: showError } = useToast()
  const [overview, setOverview] = useState(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState(null)

  const loadOverview = useCallback(async () => {
    try {
      setLoading(true)
      const data = await adminService.getOverview()
      setOverview(data)
    } catch (err) {
      showError(err?.message || '加载平台统计失败')
    } finally {
      setLoading(false)
    }
  }, [showError])

  useEffect(() => {
    loadOverview()
  }, [loadOverview])

  const perUser = overview?.per_user || []

  const accountStats = [
    { key: 'total', label: '账号总数', value: overview?.users.total ?? 0, icon: Users, tone: 'primary' },
    { key: 'active', label: '活跃账号', value: overview?.users.active ?? 0, icon: Activity, tone: 'success' },
    { key: 'admins', label: '管理员', value: overview?.users.admins ?? 0, icon: ShieldCheck },
    { key: 'suspended', label: '已停用', value: overview?.users.suspended ?? 0, icon: AlertTriangle, tone: 'warning' },
    { key: 'databases', label: '用户数据库', value: overview?.databases.active ?? 0, icon: Database },
    { key: 'storage', label: '存储占用', value: formatBytes(overview?.databases.storage_bytes ?? 0), icon: HardDrive },
    { key: 'tables', label: '表合计', value: overview?.databases.table_count ?? 0, icon: Layers },
    { key: 'records', label: '记录合计', value: overview?.databases.record_count ?? 0, icon: Database }
  ]

  const businessStats = [
    { key: 'fields', label: '地块', value: overview?.business.fields ?? 0, icon: Layers },
    { key: 'devices', label: '设备', value: overview?.business.devices ?? 0, icon: Radio },
    { key: 'sessions', label: '采集任务', value: overview?.business.sessions ?? 0, icon: Activity },
    { key: 'raw', label: '原始数据', value: overview?.business.raw_data ?? 0, icon: Database, tone: 'primary' },
    { key: 'algorithms', label: '算法', value: overview?.business.algorithms ?? 0, icon: BarChart3 },
    { key: 'keys', label: '有效密钥', value: overview?.business.api_keys ?? 0, icon: KeyRound }
  ]

  const copyProps = {
    onCopied: () => showSuccess('已复制'),
    onCopyError: () => showError('复制失败')
  }

  const columns = [
    { title: '用户', dataIndex: 'username', render: (value) => (
      <div className="admin-user-cell">
        <strong title={value}>{value}</strong>
      </div>
    ) },
    { title: '角色', dataIndex: 'role', render: (value) => <StatusBadge status={value} /> },
    { title: '状态', dataIndex: 'status', render: (value) => <StatusBadge status={value} /> },
    { title: '数据量', dataIndex: 'raw_data' },
    { title: '操作', dataIndex: 'user_id', render: (_, row) => (
      <div className="admin-actions">
        <Button
          size="small"
          variant="ghost"
          icon={Eye}
          title="详情"
          onClick={(e) => { e.stopPropagation(); setSelected(row) }}
        >
          详情
        </Button>
      </div>
    ) }
  ]

  return (
    <div className="admin-page">
      <PageHeader
        icon={Activity}
        title="平台概览"
        description={`管理员视角的实时平台统计，数据来自元数据库与各用户独立数据库；统计时间：${formatDate(overview?.generated_at)}`}
        actions={
          <Button variant="outline" icon={RefreshCw} onClick={loadOverview} loading={loading}>
            刷新统计
          </Button>
        }
      />

      {overview?.connections?.failed_user_dbs > 0 && (
        <Alert
          type="warning"
          message={`有 ${overview.connections.failed_user_dbs} 个用户数据库暂时无法连接，相关统计可能缺失。`}
        />
      )}

      <StatsBar items={accountStats} loading={loading} />
      <StatsBar items={businessStats} loading={loading} />

      <Card title="用户数据量分布" subtitle={`共 ${perUser.length} 个用户`}>
        <DataTable
          columns={columns}
          data={perUser}
          loading={loading}
          rowKey="user_id"
          emptyMessage="暂无用户数据"
        />
      </Card>

      <Drawer
        isOpen={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected?.username || '用户详情'}
        subtitle={selected?.user_id}
        footer={<Button variant="outline" onClick={() => setSelected(null)}>关闭</Button>}
      >
        {selected && (
          <>
            <DrawerSection title="账号信息">
              <DrawerField label="用户名" value={selected.username} />
              <DrawerField label="用户 ID" value={selected.user_id} copyable {...copyProps} />
              <DrawerField label="角色" value={selected.role === 'admin' ? '管理员' : '普通用户'} />
              <DrawerField label="状态" value={selected.status === 'active' ? '活跃' : '停用'} />
            </DrawerSection>

            <DrawerSection title="数据库与存储">
              <DrawerField
                label="数据库"
                value={selected.database_name}
                emptyText="未分配独立数据库"
                copyable
                {...copyProps}
              />
              <DrawerField
                label="存储占用"
                value={formatUserStorage(selected)}
                emptyText={selected.metrics_error || '暂未采集到'}
              />
              <DrawerField
                label="表数"
                value={selected.table_count}
                emptyText={selected.metrics_error || '暂未采集到'}
              />
              <DrawerField
                label="记录数"
                value={selected.record_count}
                emptyText={selected.metrics_error || '暂未采集到'}
              />
            </DrawerSection>

            <DrawerSection title="业务数据">
              <DrawerField label="地块" value={selected.fields ?? 0} />
              <DrawerField label="设备" value={selected.devices ?? 0} />
              <DrawerField label="采集任务" value={selected.sessions ?? 0} />
              <DrawerField label="原始数据" value={selected.raw_data ?? 0} />
            </DrawerSection>
          </>
        )}
      </Drawer>
    </div>
  )
}

export default AdminOverview
