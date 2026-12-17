import { useCallback, useEffect, useState } from 'react'
import { Ban, CheckCircle2, Eye, RefreshCw, Search, ShieldCheck, ShieldOff, UserCog } from 'lucide-react'
import { PageHeader, Button, Card, Modal, Drawer, DrawerSection, DrawerField } from '@/components/ui'
import { DataTable, FilterInput, StatsBar, StatusBadge } from '@/components/business'
import { useAuth } from '@/hooks/auth/useAuth'
import adminService from '@/services/adminService'
import useToast from '@/hooks/useToast'
import './Admin.css'

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false })
}

const UserManagement = () => {
  const { success: showSuccess, error: showError } = useToast()
  const { user: currentUser } = useAuth()

  const [users, setUsers] = useState([])
  const [keyword, setKeyword] = useState('')
  const [appliedKeyword, setAppliedKeyword] = useState('')
  const [loading, setLoading] = useState(false)
  const [dialog, setDialog] = useState(null)
  const [selected, setSelected] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  const loadUsers = useCallback(async (value = '') => {
    try {
      setLoading(true)
      const data = await adminService.getUsers(value)
      setUsers(Array.isArray(data) ? data : [])
    } catch (err) {
      showError(err?.message || '加载用户列表失败')
    } finally {
      setLoading(false)
    }
  }, [showError])

  useEffect(() => {
    loadUsers('')
  }, [loadUsers])

  const stats = [
    { key: 'total', label: '账号总数', value: users.length, icon: UserCog, tone: 'primary' },
    { key: 'admins', label: '管理员', value: users.filter((u) => u.role === 'admin').length, icon: ShieldCheck, tone: 'success' },
    { key: 'active', label: '活跃', value: users.filter((u) => u.status === 'active').length, icon: UserCog },
    { key: 'suspended', label: '停用', value: users.filter((u) => u.status === 'suspended').length, icon: ShieldOff, tone: 'warning' }
  ]

  const closeDialog = () => {
    setDialog(null)
    setSelected(null)
  }

  const copyProps = {
    onCopied: () => showSuccess('已复制'),
    onCopyError: () => showError('复制失败'),
  }

  const openDetail = (row) => {
    setSelected(row)
    setDialog('detail')
  }

  const openRoleDialog = (row) => {
    setSelected(row)
    setDialog('role')
  }

  const openStatusDialog = (row) => {
    setSelected(row)
    setDialog('status')
  }

  const handleSearch = (event) => {
    event.preventDefault()
    setAppliedKeyword(keyword.trim())
    loadUsers(keyword.trim())
  }

  const handleReset = () => {
    setKeyword('')
    setAppliedKeyword('')
    loadUsers('')
  }

  const handleRole = async () => {
    if (!selected) return
    const nextRole = selected.role === 'admin' ? 'user' : 'admin'
    try {
      setSubmitting(true)
      const updated = await adminService.updateRole(selected.user_id, nextRole)
      showSuccess(`已将 ${updated.username} 设为${updated.role === 'admin' ? '管理员' : '普通用户'}`)
      closeDialog()
      loadUsers(appliedKeyword)
    } catch (err) {
      showError(err?.message || '更新角色失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleStatus = async () => {
    if (!selected) return
    const nextStatus = selected.status === 'active' ? 'suspended' : 'active'
    try {
      setSubmitting(true)
      const updated = await adminService.updateStatus(selected.user_id, nextStatus)
      showSuccess(`已${updated.status === 'active' ? '启用' : '停用'} ${updated.username}`)
      closeDialog()
      loadUsers(appliedKeyword)
    } catch (err) {
      showError(err?.message || '更新状态失败')
    } finally {
      setSubmitting(false)
    }
  }

  const columns = [
    { title: '用户', dataIndex: 'username', render: (value) => (
      <div className="admin-user-cell">
        <strong>{value || '-'}</strong>
      </div>
    ) },
    { title: '角色', dataIndex: 'role', render: (value) => <StatusBadge status={value} /> },
    { title: '状态', dataIndex: 'status', render: (value) => <StatusBadge status={value} /> },
    { title: '操作', dataIndex: 'user_id', render: (_, row) => {
      const roleTitle = row.role === 'admin' ? '撤销管理员' : '设为管理员'
      const statusTitle = row.status === 'active' ? '停用账号' : '启用账号'
      return (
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
            variant="outline"
            icon={row.role === 'admin' ? ShieldOff : ShieldCheck}
            title={roleTitle}
            aria-label={roleTitle}
            disabled={row.user_id === currentUser?.id}
            onClick={(e) => { e.stopPropagation(); openRoleDialog(row) }}
          >
            角色
          </Button>
          <Button
            size="small"
            variant={row.status === 'active' ? 'danger' : 'primary'}
            icon={row.status === 'active' ? Ban : CheckCircle2}
            title={statusTitle}
            aria-label={statusTitle}
            disabled={row.user_id === currentUser?.id}
            onClick={(e) => { e.stopPropagation(); openStatusDialog(row) }}
          >
            {row.status === 'active' ? '停用' : '启用'}
          </Button>
        </div>
      )
    } }
  ]

  return (
    <div className="admin-page">
      <PageHeader
        icon={UserCog}
        title="用户管理"
        description="账号角色与状态管理，变更即时生效"
        actions={
          <Button variant="outline" icon={RefreshCw} onClick={() => loadUsers(appliedKeyword)} loading={loading}>
            刷新
          </Button>
        }
      />

      <StatsBar items={stats} loading={loading} />

      <Card title="用户列表" subtitle={`共 ${users.length} 个账号`}>
        <div className="admin-toolbar">
          <form onSubmit={handleSearch} className="admin-search-form">
            <FilterInput
              label="搜索"
              name="keyword"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="用户名 / 邮箱 / 用户 ID"
            />
            <Button type="submit" variant="outline" icon={Search} loading={loading}>搜索</Button>
            <Button variant="ghost" onClick={handleReset} disabled={!keyword && !appliedKeyword}>清空</Button>
          </form>
        </div>

        <DataTable
          columns={columns}
          data={users}
          loading={loading}
          rowKey="user_id"
          emptyMessage="暂无用户"
        />
      </Card>

      <Drawer
        isOpen={dialog === 'detail'}
        onClose={closeDialog}
        title={selected?.username || '用户详情'}
        subtitle={selected?.user_id}
        footer={<Button variant="outline" onClick={closeDialog}>关闭</Button>}
      >
        {selected && (
          <>
            <DrawerSection title="账号信息">
              <DrawerField label="用户名" value={selected.username} copyable {...copyProps} />
              <DrawerField label="用户 ID" value={selected.user_id} copyable {...copyProps} />
              <DrawerField label="邮箱" value={selected.email} emptyText="未填写" copyable {...copyProps} />
              <DrawerField label="角色" value={selected.role === 'admin' ? '管理员' : '普通用户'} />
              <DrawerField label="状态" value={selected.status === 'active' ? '活跃' : '停用'} />
            </DrawerSection>
            <DrawerSection title="数据库与登录">
              <DrawerField
                label="数据库"
                value={selected.database_name}
                emptyText="未分配独立数据库"
                copyable
                {...copyProps}
              />
              <DrawerField label="创建时间" value={formatDate(selected.created_at)} />
              <DrawerField
                label="最后登录"
                value={selected.last_login_at ? formatDate(selected.last_login_at) : null}
                emptyText="从未登录"
              />
            </DrawerSection>
          </>
        )}
      </Drawer>

      <Modal
        isOpen={dialog === 'role'}
        onClose={closeDialog}
        title={selected?.role === 'admin' ? '撤销管理员角色' : '设为管理员'}
        footer={
          <>
            <Button variant="outline" onClick={closeDialog}>取消</Button>
            <Button onClick={handleRole} loading={submitting}>确认</Button>
          </>
        }
      >
        {selected && (
          <p className="admin-confirm">
            确认将 <strong>{selected.username}</strong> 的角色改为
            <strong>{selected.role === 'admin' ? '普通用户' : '管理员'}</strong>？
          </p>
        )}
      </Modal>

      <Modal
        isOpen={dialog === 'status'}
        onClose={closeDialog}
        title={selected?.status === 'active' ? '停用账号' : '启用账号'}
        footer={
          <>
            <Button variant="outline" onClick={closeDialog}>取消</Button>
            <Button
              variant={selected?.status === 'active' ? 'danger' : 'primary'}
              onClick={handleStatus}
              loading={submitting}
            >
              确认
            </Button>
          </>
        }
      >
        {selected && (
          <p className="admin-confirm">
            确认将 <strong>{selected.username}</strong> 的状态改为
            <strong>{selected.status === 'active' ? '停用' : '正常'}</strong>？
          </p>
        )}
      </Modal>
    </div>
  )
}

export default UserManagement
