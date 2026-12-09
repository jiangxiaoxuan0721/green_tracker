import { useCallback, useEffect, useState } from 'react'
import {
  Activity, AlertTriangle, Archive, Boxes, Eye, RefreshCw, Search, Trash2
} from 'lucide-react'
import { PageHeader, Button, Modal, Card, Drawer, DrawerSection, DrawerField } from '@/components/ui'
import { DataTable, FilterInput, StatsBar, StatusBadge } from '@/components/business'
import adminService from '@/services/adminService'
import useToast from '@/hooks/useToast'
import './Admin.css'

const PAGE_SIZE = 20

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false })
}

const formatBytes = (bytes) => {
  const value = Number(bytes || 0)
  if (!value) return '-'
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

const STATUS_LABELS = {
  pending: '待构建',
  building: '构建中',
  running: '运行中',
  error: '异常',
  archived: '已归档'
}

const countByStatus = (list, status) => list.filter((item) => item.status === status).length

const AlgorithmManagement = () => {
  const { success: showSuccess, error: showError } = useToast()

  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [keyword, setKeyword] = useState('')
  const [appliedKeyword, setAppliedKeyword] = useState('')
  const [loading, setLoading] = useState(false)
  const [dialog, setDialog] = useState(null)
  const [selected, setSelected] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailError, setDetailError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  // 请求只使用 appliedKeyword，输入框键入不再触发查询
  const loadAlgorithms = useCallback(async (nextPage = 1, kw = appliedKeyword) => {
    try {
      setLoading(true)
      const data = await adminService.getAlgorithms({
        keyword: kw.trim() || undefined,
        page: nextPage,
        page_size: PAGE_SIZE,
      })
      setItems(data?.items || [])
      setTotal(data?.total || 0)
      setPage(data?.page || nextPage)
    } catch (err) {
      showError(err?.message || '加载算法列表失败')
    } finally {
      setLoading(false)
    }
  }, [appliedKeyword, showError])

  useEffect(() => {
    loadAlgorithms(1)
  }, [loadAlgorithms])

  const closeDialog = () => {
    setDialog(null)
    setSelected(null)
    setDetail(null)
    setDetailError('')
  }

  const copyProps = {
    onCopied: () => showSuccess('已复制'),
    onCopyError: () => showError('复制失败'),
  }

  const openDetail = async (row) => {
    setSelected(row)
    setDetail(null)
    setDetailError('')
    setDialog('detail')
    try {
      const data = await adminService.getAlgorithm(row.id)
      setDetail(data)
    } catch (err) {
      setDetailError(err?.message || '加载算法详情失败')
      showError(err?.message || '加载算法详情失败')
    }
  }

  const openDelete = (row) => {
    setSelected(row)
    setDialog('delete')
  }

  const handleDelete = async () => {
    if (!selected) return
    try {
      setSubmitting(true)
      const result = await adminService.deleteAlgorithm(selected.id)
      showSuccess(result?.message || '算法已删除')
      closeDialog()
      loadAlgorithms(page)
    } catch (err) {
      showError(err?.message || '删除算法失败')
    } finally {
      setSubmitting(false)
    }
  }

  const stats = [
    { key: 'total', label: '算法总数', value: total, icon: Boxes, tone: 'primary' },
    { key: 'running', label: '本页运行中', value: countByStatus(items, 'running'), icon: Activity, tone: 'success' },
    { key: 'building', label: '本页构建中', value: countByStatus(items, 'building'), icon: RefreshCw },
    { key: 'error', label: '本页异常', value: countByStatus(items, 'error'), icon: AlertTriangle, tone: 'warning' },
    { key: 'archived', label: '本页已归档', value: countByStatus(items, 'archived'), icon: Archive }
  ]

  const columns = [
    { title: '算法', dataIndex: 'name', render: (value) => (
      <div className="admin-user-cell">
        <strong>{value}</strong>
      </div>
    ) },
    { title: '发布者', dataIndex: 'author_name', render: (value) => value || '-' },
    { title: '分类', dataIndex: 'category', render: (value) => value || '-' },
    { title: '状态', dataIndex: 'status', render: (value) => (
      <StatusBadge status={value} label={STATUS_LABELS[value] || value} />
    ) },
    { title: '版本', dataIndex: 'version', render: (value) => value || '-' },
    { title: '文件大小', dataIndex: 'file_size', render: (value) => formatBytes(value) },
    { title: '操作', dataIndex: 'id', render: (_, row) => (
      <div className="admin-actions">
        <Button
          size="small"
          variant="ghost"
          icon={Eye}
          onClick={(e) => { e.stopPropagation(); openDetail(row) }}
        >
          详情
        </Button>
        <Button
          size="small"
          variant="danger"
          icon={Trash2}
          onClick={(e) => { e.stopPropagation(); openDelete(row) }}
        >
          删除
        </Button>
      </div>
    ) }
  ]

  return (
    <div className="admin-page">
      <PageHeader
        icon={Boxes}
        title="算法管理"
        description="管理员可查看全平台算法、存储占用，并级联清理算法资源"
        actions={
          <Button variant="outline" icon={RefreshCw} onClick={() => loadAlgorithms(page)} loading={loading}>
            刷新
          </Button>
        }
      />

      <StatsBar items={stats} loading={loading} />

      <Card title="算法列表" subtitle={`共 ${total} 个算法`}>
        <div className="admin-toolbar">
          <form
            className="admin-search-form"
            onSubmit={(e) => {
              e.preventDefault()
              const next = keyword.trim()
              if (next === appliedKeyword) {
                loadAlgorithms(1)
              } else {
                setAppliedKeyword(next)
              }
            }}
          >
            <FilterInput
              label="搜索"
              name="keyword"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="算法名称 / 描述"
            />
            <Button type="submit" variant="outline" icon={Search} loading={loading}>搜索</Button>
            <Button
              variant="ghost"
              onClick={() => {
                setKeyword('')
                if (appliedKeyword) {
                  setAppliedKeyword('')
                } else {
                  loadAlgorithms(1, '')
                }
              }}
              disabled={!keyword && !appliedKeyword}
            >
              清空
            </Button>
          </form>
        </div>

        <DataTable
          columns={columns}
          data={items}
          loading={loading}
          rowKey="id"
          emptyMessage="暂无算法"
          pagination={{
            currentPage: page,
            pageSize: PAGE_SIZE,
            total,
            onPageChange: (next) => loadAlgorithms(next),
          }}
        />
      </Card>

      <Drawer
        isOpen={dialog === 'detail'}
        onClose={closeDialog}
        title={selected?.name || '算法详情'}
        subtitle={selected?.uuid}
        footer={<Button variant="outline" onClick={closeDialog}>关闭</Button>}
      >
        {selected && (
          <>
            <DrawerSection title="算法信息">
              <DrawerField label="算法名称" value={selected.name} copyable {...copyProps} />
              <DrawerField label="算法 ID" value={selected.id} copyable {...copyProps} />
              <DrawerField label="UUID" value={selected.uuid} copyable {...copyProps} />
              <DrawerField label="发布者" value={selected.author_name} emptyText="未填写" />
              <DrawerField label="分类" value={selected.category} emptyText="未设置" />
              <DrawerField label="版本" value={selected.version} emptyText="未设置" />
              <DrawerField label="状态" value={STATUS_LABELS[selected.status] || selected.status} emptyText="未知" />
              <DrawerField label="下载" value={selected.downloads ?? 0} />
              <DrawerField label="调用" value={selected.calls ?? 0} />
              <DrawerField label="创建时间" value={formatDate(selected.created_at)} />
            </DrawerSection>

            <DrawerSection title="存储与镜像">
              {detail ? (
                <>
                  <DrawerField label="边缘包数" value={detail.edge_packages ?? 0} />
                  <DrawerField label="MinIO 对象" value={detail.minio_objects ?? 0} />
                  <DrawerField label="MinIO 占用" value={formatBytes(detail.minio_bytes)} />
                  <DrawerField label="镜像" value={detail.docker_image} emptyText="未构建镜像" copyable {...copyProps} />
                </>
              ) : (
                <p className="admin-confirm">
                  {detailError || '正在加载存储信息…'}
                </p>
              )}
            </DrawerSection>

            <DrawerSection title="描述">
              <DrawerField label="描述" value={selected.description} emptyText="未填写描述" />
            </DrawerSection>
          </>
        )}
      </Drawer>

      <Modal
        isOpen={dialog === 'delete'}
        onClose={closeDialog}
        title="删除算法"
        footer={
          <>
            <Button variant="outline" onClick={closeDialog}>取消</Button>
            <Button variant="danger" onClick={handleDelete} loading={submitting}>确认删除</Button>
          </>
        }
      >
        {selected && (
          <p className="admin-confirm">
            确认删除算法 <strong>{selected.name}</strong>？这会级联清理其容器、镜像、MinIO 对象与数据库记录。
          </p>
        )}
      </Modal>
    </div>
  )
}

export default AlgorithmManagement
