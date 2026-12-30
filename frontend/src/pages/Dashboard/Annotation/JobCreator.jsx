import { useCallback, useEffect, useMemo, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, Sparkles, ChevronDown, ChevronRight } from 'lucide-react'
import { useAuth } from '@/hooks/auth/useAuth'
import { Button, Input, Select } from '@/components/ui'
import { DataTable, FilterPanel, FilterInput, FilterSelect, FilterMultiSelect } from '@/components/business'
import ImageThumbnail from '@/components/ui/ImageThumbnail'
import { rawDataService } from '@/services/rawDataService'
import { collectionSessionService } from '@/services/collectionSessionService'
import { DATA_SUBTYPE_LABELS } from '@/config/dataSubtypes'
import annotationService, { errMsg } from '@/services/annotationService'
import useToast from '@/hooks/useToast'
import { TagBadge } from '../DataView/DataDetailDrawer'

const PAGE_SIZE = 20

const DATA_TYPE_LABELS = {
  environmental: '环境数据',
  soil: '土壤数据',
  file: '文件数据',
  image: '图像',
  video: '视频'
}

const DEFAULT_SUBTYPES = {
  file: ['rgb', 'nir', 'red_edge', 'multispectral', 'thermal', 'video'],
  environmental: ['temperature', 'humidity', 'pressure', 'co2', 'light'],
  soil: ['ph', 'moisture', 'ec', 'temperature_soil']
}

const INITIAL_FILTERS = {
  sessionIds: [],
  dataType: 'all',
  dataSubtype: 'all',
  startTime: '',
  endTime: ''
}

const formatTime = (value) => (value ? new Date(value).toLocaleString('zh-CN') : '未记录采集时间')

const translateType = (type) => DATA_TYPE_LABELS[type] || type || '未知类型'
const translateSubtype = (subtype) => DATA_SUBTYPE_LABELS[subtype] || subtype

/**
 * 新建标注工作的数据选择器：先筛选并勾选要处理的数据，再命名创建。
 * 两步：① 选数据（筛选 + 表格勾选 + 全选 / 全不选） ② 确认范围、命名与启用标签组。
 */
const JobCreator = ({ tagGroups = [], onCreated, onOpenAlgorithm }) => {
  const { user } = useAuth()
  const { success: showSuccess, error: showError } = useToast()

  const [step, setStep] = useState('select')
  const [filters, setFilters] = useState(INITIAL_FILTERS)
  const [page, setPage] = useState(1)
  const [data, setData] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [querying, setQuerying] = useState(false)

  const [sessions, setSessions] = useState([])
  const [typeOptions, setTypeOptions] = useState([])
  const [subtypeOptions, setSubtypeOptions] = useState([])

  // 选择状态：selectAll=true 表示「按当前筛选全选」，excluded 为其中排除的 id；
  // selectAll=false 时 ids 为显式勾选的 id
  const [selectAll, setSelectAll] = useState(false)
  const [ids, setIds] = useState(() => new Set())
  const [excluded, setExcluded] = useState(() => new Set())

  // 第二步表单
  const [form, setForm] = useState({
    name: '',
    mode: 'bundle',
    subjectText: '',
    windowSec: 300,
    groupIds: []
  })
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [creating, setCreating] = useState(false)
  const [formError, setFormError] = useState('')
  const [preview, setPreview] = useState(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState('')

  const sessionOptions = useMemo(
    () => sessions.map((s) => ({
      value: s.id,
      label: s.mission_name || s.mission_type || '未命名任务'
    })),
    [sessions]
  )

  // 采集任务选项
  useEffect(() => {
    collectionSessionService.getSessions({ limit: 100 })
      .then((list) => setSessions(list || []))
      .catch(() => setSessions([]))
  }, [])

  // 数据类型选项：只选了一个任务时按该任务实际类型，否则用默认大类
  useEffect(() => {
    const single = filters.sessionIds.length === 1 ? filters.sessionIds[0] : null
    if (!single) {
      setTypeOptions(Object.keys(DEFAULT_SUBTYPES).map((value) => ({ value, label: translateType(value) })))
      return
    }
    let cancelled = false
    rawDataService.getSessionDataTypes(single)
      .then((response) => {
        if (cancelled) return
        const list = response.data?.dataTypes || []
        setTypeOptions(list.length > 0
          ? list.map((item) => ({ value: item.value, label: translateType(item.value) }))
          : Object.keys(DEFAULT_SUBTYPES).map((value) => ({ value, label: translateType(value) })))
      })
      .catch(() => {
        if (!cancelled) {
          setTypeOptions(Object.keys(DEFAULT_SUBTYPES).map((value) => ({ value, label: translateType(value) })))
        }
      })
    return () => { cancelled = true }
  }, [filters.sessionIds])

  // 子类型选项：默认清单 + 任务内实际子类型
  useEffect(() => {
    if (filters.dataType === 'all') {
      setSubtypeOptions([])
      return
    }
    const defaults = (DEFAULT_SUBTYPES[filters.dataType] || []).map((value) => ({
      value,
      label: translateSubtype(value)
    }))
    const single = filters.sessionIds.length === 1 ? filters.sessionIds[0] : null
    if (!single) {
      setSubtypeOptions(defaults)
      return
    }
    let cancelled = false
    rawDataService.getSessionDataTypes(single, filters.dataType)
      .then((response) => {
        if (cancelled) return
        const actual = (response.data?.dataSubtypes || []).map((item) => {
          const value = typeof item === 'string' ? item : item.value
          return { value, label: translateSubtype(value) }
        })
        const merged = [...defaults]
        actual.forEach((opt) => {
          if (!merged.some((d) => d.value === opt.value)) merged.push(opt)
        })
        setSubtypeOptions(merged)
      })
      .catch(() => { if (!cancelled) setSubtypeOptions(defaults) })
    return () => { cancelled = true }
  }, [filters.dataType, filters.sessionIds])

  const buildParams = useCallback((targetPage) => {
    return {
      page: targetPage,
      page_size: PAGE_SIZE,
      session_id: filters.sessionIds.length ? filters.sessionIds.join(',') : undefined,
      data_type: filters.dataType !== 'all' ? filters.dataType : undefined,
      data_subtype: filters.dataSubtype !== 'all' ? filters.dataSubtype : undefined,
      start_time: filters.startTime || undefined,
      end_time: filters.endTime || undefined,
      user_id: user?.id
    }
  }, [filters, user?.id])

  const fetchData = useCallback(async (targetPage) => {
    if (!user?.id) return
    setLoading(true)
    try {
      const response = await rawDataService.getRawDataList(buildParams(targetPage))
      if (response.code === 200) {
        setData(response.data.items || [])
        setTotal(response.data.pagination?.total_count || 0)
      }
    } catch (err) {
      showError(`加载数据失败：${errMsg(err)}`)
    } finally {
      setLoading(false)
      setQuerying(false)
    }
  }, [buildParams, user?.id, showError])

  useEffect(() => {
    fetchData(1)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id])

  // 筛选变化：回到第一页重新查询，并清空选择（避免勾选范围与筛选条件不一致）
  const applyFilters = (patch) => {
    setFilters((prev) => {
      const next = { ...prev, ...patch }
      if (patch.sessionIds) {
        next.dataType = 'all'
        next.dataSubtype = 'all'
      }
      if (patch.dataType) next.dataSubtype = 'all'
      return next
    })
    setPage(1)
    setQuerying(true)
    setSelectAll(false)
    setIds(new Set())
    setExcluded(new Set())
  }

  useEffect(() => {
    if (!querying) return
    fetchData(1)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters])

  const handlePageChange = (nextPage) => {
    setPage(nextPage)
    fetchData(nextPage)
  }

  const isRowChecked = (id) => (selectAll ? !excluded.has(id) : ids.has(id))

  const toggleRow = (id) => {
    if (selectAll) {
      setExcluded((prev) => {
        const next = new Set(prev)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
    } else {
      setIds((prev) => {
        const next = new Set(prev)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
    }
  }

  const selectCurrentPage = () => {
    if (selectAll) return
    setIds((prev) => {
      const next = new Set(prev)
      data.forEach((row) => next.add(row.id))
      return next
    })
  }

  const selectAllMatching = () => {
    setSelectAll(true)
    setIds(new Set())
    setExcluded(new Set())
  }

  const clearSelection = () => {
    setSelectAll(false)
    setIds(new Set())
    setExcluded(new Set())
  }

  const selectedCount = selectAll ? Math.max(total - excluded.size, 0) : ids.size
  const pageAllChecked = data.length > 0 && data.every((row) => isRowChecked(row.id))

  const columns = [
    {
      title: '选择',
      dataIndex: 'id',
      render: (id, record) => (
        <input
          type="checkbox"
          className="ajc-check"
          checked={isRowChecked(record.id)}
          onClick={(e) => e.stopPropagation()}
          onChange={() => toggleRow(record.id)}
          aria-label={`选择数据 ${record.id}`}
        />
      )
    },
    {
      title: '采集时间',
      dataIndex: 'capture_time',
      render: (value) => formatTime(value)
    },
    {
      title: '采集任务',
      dataIndex: ['session', 'mission_name'],
      render: (_, record) => record.session?.mission_name || record.session?.mission_type || '未关联任务'
    },
    {
      title: '数据类型',
      dataIndex: 'data_type',
      render: (type, record) => {
        const subtype = record.data_subtype ? translateSubtype(record.data_subtype) : ''
        return subtype ? `${translateType(type)} / ${subtype}` : translateType(type)
      }
    },
    {
      title: '数据',
      dataIndex: 'data_value',
      render: (value, record) => {
        const isFile = ['image', 'file', 'video'].includes(record.data_type) && record.object_key
        if (isFile) {
          return (
            <span onClick={(e) => e.stopPropagation()}>
              <ImageThumbnail record={record} userId={user?.id} />
            </span>
          )
        }
        return value || '未记录数值'
      }
    },
    {
      title: '标签',
      dataIndex: 'tags',
      render: (tags) => {
        const list = tags || []
        if (list.length === 0) return <span className="ajc-no-tag">暂无标签</span>
        return (
          <span className="ajc-tags">
            {list.slice(0, 3).map((tag) => <TagBadge key={tag.id} tag={tag} />)}
            {list.length > 3 && <span className="ajc-tag-more">+{list.length - 3}</span>}
          </span>
        )
      }
    }
  ]

  const subjectSubtypes = useMemo(() => {
    if (form.mode === 'bundle') {
      return form.subjectText.split(/[,，\s]+/).filter(Boolean)
    }
    return filters.dataSubtype !== 'all' ? [filters.dataSubtype] : []
  }, [form.mode, form.subjectText, filters.dataSubtype])

  const buildFilterConfig = useCallback(() => {
    const filterConfig = {
      session_ids: filters.sessionIds,
      start_time: filters.startTime || undefined,
      end_time: filters.endTime || undefined,
      subject_subtypes: subjectSubtypes,
      data_types: filters.dataType !== 'all' ? [filters.dataType] : undefined
    }
    if (!selectAll && ids.size > 0) {
      filterConfig.raw_data_ids = [...ids]
    } else if (selectAll && excluded.size > 0) {
      filterConfig.exclude_raw_data_ids = [...excluded]
    }
    return filterConfig
  }, [filters, subjectSubtypes, selectAll, ids, excluded])

  // 进入确认步或调整打包方式后，拉取只读预览；失败不阻断创建
  useEffect(() => {
    if (step !== 'confirm') return undefined
    let cancelled = false
    setPreviewLoading(true)
    setPreviewError('')
    annotationService.previewJob({
      filter_config: buildFilterConfig(),
      mode: form.mode,
      bundle_window_sec: Number(form.windowSec) || 300
    })
      .then((result) => { if (!cancelled) setPreview(result) })
      .catch((err) => {
        if (!cancelled) {
          setPreview(null)
          setPreviewError(errMsg(err))
        }
      })
      .finally(() => { if (!cancelled) setPreviewLoading(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, form.mode, form.windowSec, buildFilterConfig])

  const handleCreate = async () => {
    if (!form.name.trim()) {
      setFormError('请填写工作名称')
      return
    }
    if (selectedCount === 0) {
      setFormError('请先在上一步勾选要处理的数据')
      return
    }
    setCreating(true)
    setFormError('')
    try {
      const created = await annotationService.createJob({
        name: form.name.trim(),
        filter_config: buildFilterConfig(),
        group_ids: form.groupIds,
        bundle_window_sec: Number(form.windowSec) || 300,
        mode: form.mode
      })
      showSuccess(`标注工作已创建，生成数据包 ${created.queue_size ?? 0} 个`)
      onCreated?.(created)
    } catch (err) {
      setFormError(errMsg(err))
      showError(`创建标注工作失败：${errMsg(err)}`)
    } finally {
      setCreating(false)
    }
  }

  const toggleGroup = (groupId) => {
    setForm((prev) => ({
      ...prev,
      groupIds: prev.groupIds.includes(groupId)
        ? prev.groupIds.filter((id) => id !== groupId)
        : [...prev.groupIds, groupId]
    }))
  }

  return (
    <div className="ajc">
      <div className="ajc-head">
        <div className="ajc-steps">
          <span className={`ajc-step ${step === 'select' ? 'ajc-step--active' : 'ajc-step--done'}`}>
            1 选择数据
          </span>
          <span className="ajc-step-sep">›</span>
          <span className={`ajc-step ${step === 'confirm' ? 'ajc-step--active' : ''}`}>
            2 确认并创建
          </span>
        </div>
      </div>

      {step === 'select' ? (
        <div className="ajc-body">
          <FilterPanel onReset={() => applyFilters(INITIAL_FILTERS)}>
            <FilterMultiSelect
              label="采集任务"
              value={filters.sessionIds}
              options={sessionOptions}
              onChange={(next) => applyFilters({ sessionIds: next })}
            />
            <FilterSelect
              name="dataType"
              label="数据类型"
              value={filters.dataType}
              onChange={(e) => applyFilters({ dataType: e.target.value })}
              options={[{ value: 'all', label: '全部类型' }, ...typeOptions]}
            />
            <FilterSelect
              name="dataSubtype"
              label="数据子类型"
              value={filters.dataSubtype}
              disabled={filters.dataType === 'all'}
              onChange={(e) => applyFilters({ dataSubtype: e.target.value })}
              options={[
                { value: 'all', label: filters.dataType === 'all' ? '先选择数据类型' : '全部子类型' },
                ...subtypeOptions
              ]}
            />
            <FilterInput
              name="startTime"
              label="开始时间"
              type="datetime-local"
              value={filters.startTime}
              onChange={(e) => applyFilters({ startTime: e.target.value })}
            />
            <FilterInput
              name="endTime"
              label="结束时间"
              type="datetime-local"
              value={filters.endTime}
              onChange={(e) => applyFilters({ endTime: e.target.value })}
            />
          </FilterPanel>

          <div className="ajc-toolbar">
            <div className="ajc-counts">
              已选 <b>{selectedCount}</b> 条 / 匹配 <b>{total}</b> 条
              {selectAll && <span className="ajc-count-note">（按当前筛选全选）</span>}
            </div>
            <div className="ajc-toolbar-actions">
              <Button variant="outline" size="small" onClick={selectCurrentPage} disabled={selectAll || data.length === 0}>
                全选本页
              </Button>
              <Button variant="outline" size="small" onClick={selectAllMatching} disabled={total === 0}>
                全选当前筛选
              </Button>
              <Button variant="ghost" size="small" onClick={clearSelection} disabled={selectedCount === 0}>
                全不选
              </Button>
            </div>
          </div>

          <div className="ajc-table">
            <DataTable
              columns={columns}
              data={data}
              loading={loading}
              querying={querying}
              emptyMessage="没有符合筛选条件的数据，请调整筛选条件"
              onRowClick={(record) => toggleRow(record.id)}
              pagination={{
                total,
                currentPage: page,
                pageSize: PAGE_SIZE,
                onPageChange: handlePageChange
              }}
            />
          </div>

          <div className="ajc-foot">
            <span className="ajc-foot-note">
              {pageAllChecked ? '本页已全选' : '点击行或勾选框选择要处理的数据'}
            </span>
            <Button
              variant="primary"
              onClick={() => setStep('confirm')}
              disabled={selectedCount === 0}
            >
              下一步：确认范围 <ArrowRight size={14} />
            </Button>
          </div>
        </div>
      ) : (
        <div className="ajc-body">
          <div className="ajc-summary">
            <div className="ajc-summary-title">已选范围</div>
            <div className="ajc-summary-items">
              <span>数据 <b>{selectedCount}</b> 条{selectAll ? '（按筛选全选）' : '（逐条勾选）'}</span>
              <span>采集任务 <b>{filters.sessionIds.length || '全部'}</b></span>
              <span>数据类型 <b>{filters.dataType === 'all' ? '全部' : translateType(filters.dataType)}</b></span>
              <span>子类型 <b>{filters.dataSubtype === 'all' ? '全部' : translateSubtype(filters.dataSubtype)}</b></span>
              <span>时间 <b>{filters.startTime || '不限'} ~ {filters.endTime || '不限'}</b></span>
              <span>
                预计数据包{' '}
                {previewLoading ? (
                  <b>计算中...</b>
                ) : preview ? (
                  <b>{preview.bundle_count}</b>
                ) : (
                  <b>暂未获取</b>
                )}
              </span>
            </div>
            <Button variant="ghost" size="small" icon={ArrowLeft} onClick={() => setStep('select')}>
              返回修改选择
            </Button>
          </div>

          {previewError && (
            <div className="ajc-notice">范围预览失败：{previewError}。仍可创建，数据包数量以创建结果为准。</div>
          )}
          {preview && preview.unmatched_raw_data_ids?.length > 0 && (
            <div className="ajc-notice">
              有 {preview.unmatched_raw_data_ids.length} 条已选数据不存在或被其他筛选条件排除，创建时请确认。
            </div>
          )}

          <div className="ajc-form">
            <Input
              label="工作名称"
              value={form.name}
              onChange={(e) => setForm((prev) => ({ ...prev, name: e.target.value }))}
              placeholder="如：叶片枯萎-雨天 标注"
            />

            <div className="ajc-advanced">
              <button
                type="button"
                className="ajc-advanced-toggle"
                onClick={() => setShowAdvanced((v) => !v)}
              >
                {showAdvanced ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                高级设置（打包方式）
              </button>
              {showAdvanced && (
                <div className="ajc-advanced-body">
                  <Select
                    label="队列模式"
                    value={form.mode}
                    onChange={(e) => setForm((prev) => ({ ...prev, mode: e.target.value }))}
                    options={[
                      { value: 'bundle', label: '多模态打包（照片 + 共生数据）' },
                      { value: 'single', label: '单维度（每条数据一个包）' }
                    ]}
                  />
                  {form.mode === 'bundle' && (
                    <>
                      <Input
                        label="锚点子类型（逗号分隔，留空 = 文件类数据）"
                        value={form.subjectText}
                        onChange={(e) => setForm((prev) => ({ ...prev, subjectText: e.target.value }))}
                        placeholder="如：rgb；时间窗内的其他数据作为共生数据"
                      />
                      <Input
                        label="聚簇时间窗（秒）"
                        type="number"
                        value={form.windowSec}
                        onChange={(e) => setForm((prev) => ({ ...prev, windowSec: Number(e.target.value) || 300 }))}
                      />
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="ajc-groups">
              <div className="ajc-groups-head">
                <span>启用标签组（可留空，创建后可在右侧面板添加）</span>
                <button type="button" className="ajc-algo-link" onClick={() => onOpenAlgorithm?.()}>
                  <Sparkles size={13} /> 按算法类别自动创建标签组
                </button>
              </div>
              {tagGroups.length === 0 ? (
                <div className="ajc-hint">还没有标签组。可以先创建工作，再到右侧面板的「标签」页签里新建。</div>
              ) : (
                <div className="ajc-group-list">
                  {tagGroups.map((g) => (
                    <label key={g.id} className="ajc-group-item">
                      <input
                        type="checkbox"
                        checked={form.groupIds.includes(g.id)}
                        onChange={() => toggleGroup(g.id)}
                      />
                      <span className="label-schema-dot" style={{ background: g.color || '#22c55e' }} />
                      <span className="ajc-group-name">{g.name}</span>
                      <span className="ajc-group-meta">
                        {g.tags.length} 个标签 · {g.selection_mode === 'multi' ? '多选' : '单选'}
                        {!g.enabled && ' · 已停用'}
                      </span>
                    </label>
                  ))}
                </div>
              )}
            </div>

            {formError && <div className="atd-error">{formError}</div>}
          </div>

          <div className="ajc-foot">
            <Button variant="ghost" icon={ArrowLeft} onClick={() => setStep('select')}>上一步</Button>
            <Button
              variant="primary"
              icon={Check}
              loading={creating}
              disabled={!form.name.trim() || selectedCount === 0}
              onClick={handleCreate}
            >
              创建并生成队列
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}

export default JobCreator
