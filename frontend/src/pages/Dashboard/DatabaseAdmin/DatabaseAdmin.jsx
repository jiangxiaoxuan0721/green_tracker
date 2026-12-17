import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Database, Plus, RefreshCw, Link2, Trash2, RotateCcw, History, Server,
  ChevronDown, ChevronRight, Eye, Search
} from 'lucide-react'
import {
  Button, PageHeader, Card, Modal, Drawer, DrawerSection, DrawerField, Input, Table
} from '@/components/ui'
import { DataTable, StatsBar, FilterInput, StatusBadge } from '@/components/business'
import adminDatabaseService from '@/services/adminDatabaseService'
import useToast from '@/hooks/useToast'
import '../Admin/Admin.css'
import './DatabaseAdmin.css'

const EMPTY_CREATE_FORM = {
  user_id: '',
  database_host: '',
  database_port: '5432'
}

const EMPTY_VERSION_FORM = {
  version: '',
  migration_file: '',
  description: ''
}

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false })
}

const formatBytes = (bytes) => {
  const value = Number(bytes)
  if (!Number.isFinite(value) || value < 0) return null
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(2)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

const formatStorage = (row) => {
  const readable = formatBytes(row?.storage_size_bytes)
  if (!readable) return null
  return `${readable}（${Number(row.storage_size_bytes).toLocaleString('zh-CN')} 字节）`
}

const DatabaseAdmin = () => {
  const { success: showSuccess, error: showError } = useToast()

  const [databases, setDatabases] = useState([])
  const [stats, setStats] = useState({ total_users: 0, users: [] })
  const [keyword, setKeyword] = useState('')
  const [appliedKeyword, setAppliedKeyword] = useState('')
  const [loading, setLoading] = useState(false)
  const [loadingStats, setLoadingStats] = useState(false)
  const [dialog, setDialog] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [selected, setSelected] = useState(null)
  const [createForm, setCreateForm] = useState(EMPTY_CREATE_FORM)
  const [versions, setVersions] = useState([])
  const [versionForm, setVersionForm] = useState(EMPTY_VERSION_FORM)
  const [lastSync, setLastSync] = useState(null)
  const [poolOpen, setPoolOpen] = useState(false)

  const loadDatabases = useCallback(async () => {
    try {
      setLoading(true)
      const data = await adminDatabaseService.listDatabases()
      setDatabases(Array.isArray(data) ? data : [])
    } catch (err) {
      showError(err?.message || '加载数据库列表失败')
    } finally {
      setLoading(false)
    }
  }, [showError])

  const loadStats = useCallback(async () => {
    try {
      setLoadingStats(true)
      const data = await adminDatabaseService.getStats()
      setStats(data || { total_users: 0, users: [] })
    } catch (err) {
      showError(err?.message || '加载连接池统计失败')
    } finally {
      setLoadingStats(false)
    }
  }, [showError])

  const reloadAll = useCallback(() => {
    loadDatabases()
    loadStats()
  }, [loadDatabases, loadStats])

  useEffect(() => {
    reloadAll()
  }, [reloadAll])

  const filteredDatabases = useMemo(() => {
    const kw = appliedKeyword.trim().toLowerCase()
    if (!kw) return databases
    return databases.filter((item) => [
      item.user_id,
      item.username,
      item.email,
      item.database_name
    ].some((value) => String(value || '').toLowerCase().includes(kw)))
  }, [databases, appliedKeyword])

  const summary = useMemo(() => ({
    databases: databases.length,
    connections: stats.total_users || 0,
    storageBytes: databases.reduce((sum, item) => sum + (Number(item.storage_size_bytes) || 0), 0),
    tables: databases.reduce((sum, item) => sum + (Number(item.table_count) || 0), 0),
    records: databases.reduce((sum, item) => sum + (Number(item.record_count) || 0), 0)
  }), [databases, stats.total_users])

  const statsItems = useMemo(() => [
    { key: 'databases', label: '活跃数据库', value: summary.databases, icon: Database, tone: 'primary' },
    { key: 'connections', label: '缓存连接', value: summary.connections, icon: Link2, tone: 'success' },
    { key: 'storage', label: '存储合计', value: formatBytes(summary.storageBytes) ?? '-', icon: Server },
    { key: 'tables', label: '表合计', value: summary.tables, icon: Database },
    { key: 'records', label: '记录合计', value: summary.records, icon: Database }
  ], [summary])

  const closeDialog = () => {
    setDialog(null)
    setSelected(null)
    setCreateForm(EMPTY_CREATE_FORM)
    setVersionForm(EMPTY_VERSION_FORM)
    setVersions([])
  }

  const copyProps = {
    onCopied: () => showSuccess('已复制'),
    onCopyError: () => showError('复制失败'),
  }

  const openCreate = () => {
    setCreateForm(EMPTY_CREATE_FORM)
    setDialog('create')
  }

  const openDetail = (row) => {
    setSelected(row)
    setDialog('detail')
  }

  const openDelete = (row) => {
    setSelected(row)
    setDialog('delete')
  }

  const openRecreate = (row) => {
    setSelected(row)
    setDialog('recreate')
  }

  const loadVersions = useCallback(async (userId) => {
    try {
      const data = await adminDatabaseService.getSchemaVersions(userId)
      setVersions(Array.isArray(data) ? data : [])
    } catch (err) {
      showError(err?.message || '加载 Schema 版本失败')
    }
  }, [showError])

  const openVersions = (row) => {
    setSelected(row)
    setVersionForm(EMPTY_VERSION_FORM)
    setVersions([])
    setDialog('versions')
    loadVersions(row.user_id)
  }

  const handleSearch = (event) => {
    event.preventDefault()
    setAppliedKeyword(keyword.trim())
  }

  const handleReset = () => {
    setKeyword('')
    setAppliedKeyword('')
  }

  const handleCreate = async () => {
    if (!createForm.user_id.trim()) {
      showError('请填写用户 ID')
      return
    }
    const port = Number(createForm.database_port)
    if (!Number.isInteger(port) || port <= 0 || port > 65535) {
      showError('数据库端口必须是 1-65535 之间的整数')
      return
    }

    try {
      setSubmitting(true)
      const result = await adminDatabaseService.createDatabase({
        user_id: createForm.user_id.trim(),
        database_host: createForm.database_host.trim() || undefined,
        database_port: port
      })
      showSuccess(result?.message || '数据库创建成功')
      closeDialog()
      reloadAll()
    } catch (err) {
      showError(err?.message || '创建数据库失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleDelete = async () => {
    if (!selected) return
    try {
      setSubmitting(true)
      const result = await adminDatabaseService.deleteDatabase(selected.user_id)
      showSuccess(result?.message || '数据库删除成功')
      closeDialog()
      reloadAll()
    } catch (err) {
      showError(err?.message || '删除数据库失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleRecreate = async () => {
    if (!selected) return
    try {
      setSubmitting(true)
      const result = await adminDatabaseService.recreateDatabase(selected.user_id)
      showSuccess(result?.message || '数据库重建成功')
      closeDialog()
      reloadAll()
    } catch (err) {
      showError(err?.message || '重建数据库失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleSync = async () => {
    try {
      setSubmitting(true)
      const result = await adminDatabaseService.syncConnections()
      setLastSync(result)
      showSuccess(result?.message || '数据库连接已同步')
      loadStats()
    } catch (err) {
      showError(err?.message || '同步数据库连接失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleAddVersion = async () => {
    if (!selected || !versionForm.version.trim()) {
      showError('请填写版本号')
      return
    }
    try {
      setSubmitting(true)
      const result = await adminDatabaseService.addSchemaVersion(selected.user_id, {
        version: versionForm.version.trim(),
        migration_file: versionForm.migration_file.trim() || undefined,
        description: versionForm.description.trim() || undefined
      })
      showSuccess(result?.message || 'Schema 版本已添加')
      setVersionForm(EMPTY_VERSION_FORM)
      loadVersions(selected.user_id)
    } catch (err) {
      showError(err?.message || '添加 Schema 版本失败')
    } finally {
      setSubmitting(false)
    }
  }

  const columns = [
    {
      title: '用户',
      dataIndex: 'username',
      render: (value) => (
        <div className="admin-user-cell">
          <strong>{value || '-'}</strong>
        </div>
      )
    },
    {
      title: '数据库',
      dataIndex: 'database_name',
      render: (_, row) => (
        <div className="admin-user-cell">
          <strong>{row.database_name || '-'}</strong>
          <span className="db-admin-sub">
            {row.database_host || '-'}:{row.database_port ?? '-'}
          </span>
        </div>
      )
    },
    {
      title: '状态',
      dataIndex: 'is_active',
      render: (value) => <StatusBadge status={value ? 'active' : 'suspended'} />
    },
    {
      title: '操作',
      dataIndex: 'user_id',
      render: (_, row) => (
        <div className="admin-actions">
          <Button
            size="small"
            variant="ghost"
            icon={Eye}
            title="详情"
            aria-label="详情"
            onClick={(e) => { e.stopPropagation(); openDetail(row) }}
          >
            详情
          </Button>
          <Button
            size="small"
            variant="ghost"
            icon={History}
            title="版本"
            aria-label="版本"
            onClick={(e) => { e.stopPropagation(); openVersions(row) }}
          >
            版本
          </Button>
          <Button
            size="small"
            variant="outline"
            icon={RotateCcw}
            title="重建"
            aria-label="重建"
            onClick={(e) => { e.stopPropagation(); openRecreate(row) }}
          >
            重建
          </Button>
          <Button
            size="small"
            variant="danger"
            icon={Trash2}
            title="删除"
            aria-label="删除"
            onClick={(e) => { e.stopPropagation(); openDelete(row) }}
          >
            删除
          </Button>
        </div>
      )
    }
  ]

  const poolColumns = [
    { title: '用户 ID', dataIndex: 'user_id' },
    { title: '连接池大小', dataIndex: 'pool_size' },
    { title: '占用中', dataIndex: 'checked_out' },
    { title: '空闲', dataIndex: 'checked_in' },
    { title: '溢出', dataIndex: 'overflow' }
  ]

  return (
    <div className="admin-page">
      <PageHeader
        icon={Database}
        title="数据库管理"
        description="用户独立数据库、连接池与 Schema 版本"
        actions={
          <>
            <Button variant="outline" icon={RefreshCw} onClick={reloadAll} loading={loading}>刷新</Button>
            <Button variant="outline" icon={Link2} onClick={handleSync} loading={submitting && dialog === null}>同步连接</Button>
            <Button icon={Plus} onClick={openCreate}>新建数据库</Button>
          </>
        }
      />

      <StatsBar items={statsItems} loading={loading || loadingStats} />

      <Card title="用户数据库" subtitle={`共 ${filteredDatabases.length} 个数据库`}>
        <div className="admin-toolbar">
          <form onSubmit={handleSearch} className="admin-search-form">
            <FilterInput
              label="搜索"
              name="keyword"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="用户 ID / 用户名 / 邮箱 / 数据库名"
            />
            <Button type="submit" variant="outline" icon={Search}>搜索</Button>
            <Button variant="ghost" onClick={handleReset} disabled={!keyword && !appliedKeyword}>清空</Button>
          </form>
        </div>

        <DataTable
          columns={columns}
          data={filteredDatabases}
          loading={loading}
          rowKey="user_id"
          emptyMessage="暂无用户数据库"
        />
      </Card>

      <Card
        title="连接池状态"
        subtitle={lastSync ? `上次同步：移除 ${lastSync.removed_connections} / 待建 ${lastSync.pending_connections}` : undefined}
      >
        <div className="db-admin-pool-toggle">
          <Button
            size="small"
            variant="ghost"
            icon={poolOpen ? ChevronDown : ChevronRight}
            onClick={() => setPoolOpen((open) => !open)}
            aria-expanded={poolOpen}
          >
            {poolOpen ? '收起' : '展开'}
          </Button>
        </div>
        {poolOpen && (
          <Table
            columns={poolColumns}
            data={stats.users || []}
            loading={loadingStats}
            rowKey="user_id"
            emptyMessage="暂无活跃连接池"
          />
        )}
      </Card>

      <Modal
        isOpen={dialog === 'create'}
        onClose={closeDialog}
        title="新建用户数据库"
        footer={
          <>
            <Button variant="outline" onClick={closeDialog}>取消</Button>
            <Button onClick={handleCreate} loading={submitting}>创建</Button>
          </>
        }
      >
        <div className="db-admin-form">
          <Input
            label="用户 ID"
            name="user_id"
            required
            value={createForm.user_id}
            onChange={(e) => setCreateForm({ ...createForm, user_id: e.target.value })}
            placeholder="元数据库 users.userid"
          />
          <Input
            label="数据库主机"
            name="database_host"
            value={createForm.database_host}
            onChange={(e) => setCreateForm({ ...createForm, database_host: e.target.value })}
            placeholder="留空使用默认值"
          />
          <Input
            label="数据库端口"
            name="database_port"
            type="number"
            min="1"
            max="65535"
            value={createForm.database_port}
            onChange={(e) => setCreateForm({ ...createForm, database_port: e.target.value })}
          />
        </div>
      </Modal>

      <Drawer
        isOpen={dialog === 'detail'}
        onClose={closeDialog}
        title={selected?.database_name || '数据库详情'}
        subtitle={selected?.user_id}
        footer={<Button variant="outline" onClick={closeDialog}>关闭</Button>}
      >
        {selected && (
          <>
            <DrawerSection title="账号信息">
              <DrawerField label="用户" value={selected.username} emptyText="未填写" copyable {...copyProps} />
              <DrawerField label="用户 ID" value={selected.user_id} copyable {...copyProps} />
              <DrawerField label="邮箱" value={selected.email} emptyText="未填写" copyable {...copyProps} />
            </DrawerSection>
            <DrawerSection title="数据库">
              <DrawerField label="数据库名" value={selected.database_name} copyable {...copyProps} />
              <DrawerField
                label="地址"
                value={`${selected.database_host || '-'}:${selected.database_port || '-'}`}
                copyable
                {...copyProps}
              />
              <DrawerField label="状态" value={selected.is_active ? '活跃' : '停用'} />
            </DrawerSection>
            <DrawerSection title="容量与记录">
              <DrawerField
                label="存储占用"
                value={formatStorage(selected)}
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
              <DrawerField label="创建时间" value={formatDate(selected.created_at)} />
              <DrawerField
                label="采集时间"
                value={formatDate(selected.metrics_collected_at)}
                emptyText="尚未采集"
              />
              <DrawerField
                label="采集状态"
                value={selected.metrics_error ? null : '正常'}
                emptyText={selected.metrics_error || '未知'}
              />
            </DrawerSection>
          </>
        )}
      </Drawer>

      <Modal
        isOpen={dialog === 'delete'}
        onClose={closeDialog}
        title="删除用户数据库"
        footer={
          <>
            <Button variant="outline" onClick={closeDialog}>取消</Button>
            <Button variant="danger" onClick={handleDelete} loading={submitting}>确认删除</Button>
          </>
        }
      >
        {selected && (
          <p className="db-admin-confirm">
            确认删除用户 <strong>{selected.username || selected.user_id}</strong> 的数据库
            <strong>{selected.database_name}</strong>？此操作不可撤销。
          </p>
        )}
      </Modal>

      <Modal
        isOpen={dialog === 'recreate'}
        onClose={closeDialog}
        title="重建用户数据库"
        footer={
          <>
            <Button variant="outline" onClick={closeDialog}>取消</Button>
            <Button onClick={handleRecreate} loading={submitting}>确认重建</Button>
          </>
        }
      >
        {selected && (
          <p className="db-admin-confirm">
            将先删除 <strong>{selected.database_name}</strong>（若存在），再重新创建。该操作会清空该用户库中的数据。
          </p>
        )}
      </Modal>

      <Modal
        isOpen={dialog === 'versions'}
        onClose={closeDialog}
        title="Schema 版本"
        size="large"
        footer={<Button variant="outline" onClick={closeDialog}>关闭</Button>}
      >
        {selected && (
          <div className="db-admin-versions">
            <div className="db-admin-versions-user">用户：{selected.username || selected.user_id}</div>
            <Table
              columns={[
                { title: '版本', dataIndex: 'version' },
                { title: '迁移文件', dataIndex: 'migration_file', render: (value) => value || '-' },
                { title: '说明', dataIndex: 'description', render: (value) => value || '-' },
                { title: '应用时间', dataIndex: 'applied_at', render: (value) => formatDate(value) }
              ]}
              data={versions}
              rowKey="version"
              emptyMessage="暂无 Schema 版本记录"
            />
            <div className="db-admin-version-form">
              <Input
                label="版本号"
                name="version"
                required
                value={versionForm.version}
                onChange={(e) => setVersionForm({ ...versionForm, version: e.target.value })}
                placeholder="例如 1.2.0"
              />
              <Input
                label="迁移文件"
                name="migration_file"
                value={versionForm.migration_file}
                onChange={(e) => setVersionForm({ ...versionForm, migration_file: e.target.value })}
                placeholder="可选"
              />
              <Input
                label="说明"
                name="description"
                value={versionForm.description}
                onChange={(e) => setVersionForm({ ...versionForm, description: e.target.value })}
                placeholder="可选"
              />
              <Button icon={Plus} onClick={handleAddVersion} loading={submitting}>添加版本</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}

export default DatabaseAdmin
