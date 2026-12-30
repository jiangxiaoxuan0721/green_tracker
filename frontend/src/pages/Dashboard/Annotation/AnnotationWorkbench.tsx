import {
  useState, useEffect, useCallback, useMemo, useRef, Fragment,
  type ChangeEvent, type CSSProperties
} from 'react'
import {
  ChevronLeft, ChevronRight, Save, CheckCircle2, Plus, Pencil, Check, X, AlertTriangle, Tags
} from 'lucide-react'
import { Button, Input, Select, PanelResizer } from '@/components/ui'
import { getMinioUrl } from '@/config/minio'
import annotationService, {
  errMsg,
  type AnnotationJob,
  type AnnotationTag,
  type AnnotationTagGroup,
  type AnnotationGroupSelection,
  type BundleListItem,
  type BundleDetail,
  type BundleAiInfo,
  type RawDataBrief
} from '@/services/annotationService'
import useToast from '@/hooks/useToast'

const isFileLike = (item?: { data_type?: string; object_key?: string } | null) =>
  Boolean(item && ['image', 'file', 'video'].includes(item.data_type || '') && item.object_key)

/** 队列筛选：全部 / 未标注 / 待复核 / 已标注（对应后端查询参数） */
type QueueFilter = 'all' | 'pending' | 'review' | 'done'
const FILTER_OPTIONS: { value: QueueFilter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'pending', label: '未标注' },
  { value: 'review', label: '待复核' },
  { value: 'done', label: '已标注' }
]
const FILTER_PARAMS: Record<QueueFilter, { status?: string; needs_review?: boolean }> = {
  all: {},
  pending: { status: 'pending' },
  review: { needs_review: true },
  done: { status: 'done' }
}

/** 三栏宽度（px）：左右栏可拖动 */
const LEFT_DEFAULT = 260
const LEFT_MIN = 180
const RIGHT_DEFAULT = 300
const RIGHT_MIN = 220
const RIGHT_MAX = 560
const CENTER_MIN = 360

/** 标签 chip 的颜色通过 CSS 自定义属性传入，选中态由类名控制 */
const tagColorStyle = (color: string) => ({ '--tag-color': color }) as CSSProperties

const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi))

/**
 * 标注工作台：左栏数据包队列（筛选 / 勾选 / 批量打标），中栏多模态预览（主题 + 共生数据缩略条）
 * 与算法建议卡片，右栏只保留打标面板（标签组管理与算法打标在页头按钮的模态框中）。
 * 没有工作或队列为空时，中栏改为「开始标注」引导区，不显示空占位。
 * 支持 ↑↓/j/k 快速切换，切换前自动暂存；左右栏宽度可拖动。
 */
const AnnotationWorkbench = ({
  jobs,
  jobId,
  tagGroups,
  active = true,
  jumpToReview = 0,
  onJobChange,
  onJobsChanged,
  onJobProgressDelta,
  onOpenCreator,
  onSchemaChanged
}: {
  jobs: AnnotationJob[];
  jobId: string;
  tagGroups: AnnotationTagGroup[];
  /** 是否为当前激活页面：模态框打开时不响应键盘快捷键 */
  active?: boolean;
  /** 大于 0 时跳转到「待复核」队列（算法打标模态框完成打标后触发） */
  jumpToReview?: number;
  onJobChange?: (jobId: string) => void;
  /** 工作列表需要重新加载（提交工作、批量打标、采纳建议后） */
  onJobsChanged?: () => void;
  /** 暂存后按状态变化修正工作进度 */
  onJobProgressDelta?: (jobId: string, delta: number) => void;
  onOpenCreator?: () => void;
  /** 标签 / 标签组有增删改时通知父级重新下发 tagGroups */
  onSchemaChanged?: () => void;
}) => {
  const { success: showSuccess, error: showError } = useToast()

  const [bundles, setBundles] = useState<BundleListItem[]>([])
  const [filter, setFilter] = useState<QueueFilter>('all')
  const [index, setIndex] = useState(0)
  const [detail, setDetail] = useState<BundleDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)

  // 本地标注选择：group_id -> tag_id[]
  const [selections, setSelections] = useState<Record<string, string[]>>({})
  const dirtyRef = useRef(false)

  // 队列勾选与批量打标
  const [checked, setChecked] = useState<Set<string>>(new Set())
  const [batchGroupId, setBatchGroupId] = useState('')
  const [batchTagIds, setBatchTagIds] = useState<string[]>([])
  const [batchOnlyPending, setBatchOnlyPending] = useState(true)
  const [batchSubmitting, setBatchSubmitting] = useState(false)

  // 算法建议：勾选要采纳的候选标签
  const [acceptIds, setAcceptIds] = useState<string[]>([])
  const [resolvingAi, setResolvingAi] = useState<'' | 'accept' | 'reject'>('')

  // 标签新建 / 编辑
  const [tagDrafts, setTagDrafts] = useState<Record<string, string>>({})
  const [editingTagId, setEditingTagId] = useState<string | null>(null)
  const [editForm, setEditForm] = useState({ label: '', color: '#22c55e', hotkey: '' })
  const [savingTag, setSavingTag] = useState(false)

  // 三栏宽度
  const awRef = useRef<HTMLDivElement>(null)
  const [containerWidth, setContainerWidth] = useState(0)
  const [leftWidth, setLeftWidth] = useState(LEFT_DEFAULT)
  const [rightWidth, setRightWidth] = useState(RIGHT_DEFAULT)
  const [resizing, setResizing] = useState(false)

  useEffect(() => {
    const el = awRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => setContainerWidth(entry?.contentRect.width || 0))
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const job = jobs.find((j) => j.id === jobId) || null
  const current = bundles[index]
  const subject = detail?.subject || current?.subject || null
  const subjectSubtype = subject?.data_subtype || ''
  const jobGroups: AnnotationTagGroup[] = useMemo(
    () => (job ? tagGroups.filter((g) => job.group_ids.includes(g.id)) : []),
    [job, tagGroups]
  )
  // 右栏只显示启用且适用于当前主题数据子类型的标签组（scope_subtypes 为空表示适用于全部）
  const visibleGroups = useMemo(
    () => jobGroups.filter(
      (g) =>
        g.enabled &&
        (!subjectSubtype || g.scope_subtypes.length === 0 || g.scope_subtypes.includes(subjectSubtype))
    ),
    [jobGroups, subjectSubtype]
  )

  /**
   * 加载队列。传入 keepId 时尽量让该数据包仍被选中（批量打标后刷新用），
   * 否则回到第一项（切换工作或筛选时）。
   */
  const loadBundles = useCallback(async (id: string, f: QueueFilter, keepId?: string) => {
    setLoading(true)
    try {
      const result = await annotationService.getBundles(id, { ...FILTER_PARAMS[f], page: 1, page_size: 200 })
      const items = result.items || []
      setBundles(items)
      const nextIndex = keepId ? items.findIndex((b) => b.id === keepId) : -1
      setIndex(nextIndex >= 0 ? nextIndex : 0)
      // 不在队列里的勾选一并清掉
      setChecked((prev) => {
        const next = new Set([...prev].filter((id) => items.some((b) => b.id === id)))
        return next.size === prev.size ? prev : next
      })
    } catch (err) {
      showError(`加载数据包队列失败：${errMsg(err)}`)
      setBundles([])
      setIndex(0)
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (jobId) loadBundles(jobId, filter)
    else setBundles([])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, filter, loadBundles])

  // 算法打标模态框完成打标后：跳转到「待复核」队列
  useEffect(() => {
    if (jumpToReview > 0) setFilter('review')
  }, [jumpToReview])
  // 从详情恢复本地选择
  const applyDetail = (d: BundleDetail) => {
    setDetail(d)
    const next: Record<string, string[]> = {}
    for (const a of d.annotations || []) {
      next[a.group_id] = [...(next[a.group_id] || []), a.tag_id]
    }
    setSelections(next)
    setAcceptIds(
      (d.ai?.suggestions || []).map((s) => s.tag_id || '').filter(Boolean)
    )
    dirtyRef.current = false
  }

  // 同步队列中的状态 / 计数；传入 prevStatus 时按状态变化修正工作进度（筛选视图下队列不是全集，用增减修正）
  const syncBundleInList = (saved: BundleDetail, prevStatus?: string) => {
    setBundles((prev) => prev.map((b) => (
      b.id === saved.id
        ? { ...b, status: saved.status, annotation_count: saved.annotations.length, needs_review: saved.needs_review ?? false }
        : b
    )))
    if (prevStatus && prevStatus !== saved.status) {
      const delta = saved.status === 'done' ? 1 : -1
      onJobProgressDelta?.(saved.job_id, delta)
    }
  }

  useEffect(() => {
    if (!bundles[index]) {
      setDetail(null)
      return
    }
    let cancelled = false
    annotationService.getBundleDetail(bundles[index].id)
      .then((d) => {
        if (!cancelled) applyDetail(d)
      })
      .catch((err) => showError(`加载数据包详情失败：${errMsg(err)}`))
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bundles, index])

  /** 暂存当前数据包；返回是否成功（无改动视为成功） */
  const saveCurrent = useCallback(async (): Promise<boolean> => {
    if (!detail || !dirtyRef.current) return true
    setSaving(true)
    try {
      const items: AnnotationGroupSelection[] = Object.entries(selections).map(
        ([group_id, tag_ids]) => ({ group_id, tag_ids })
      )
      const saved = await annotationService.saveAnnotations(detail.id, items)
      const prevStatus = detail.status
      dirtyRef.current = false
      applyDetail(saved)
      syncBundleInList(saved, prevStatus)
      return true
    } catch (err) {
      // 单选标签组多选等校验错误（400）由 errMsg 取出后端中文原因
      showError(`保存标注失败：${errMsg(err)}`)
      return false
    } finally {
      setSaving(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail, selections, filter])

  const goTo = useCallback(
    async (nextIndex: number) => {
      if (nextIndex < 0 || nextIndex >= bundles.length || nextIndex === index) return
      // 暂存失败（如单选组多选）时停留原地，避免丢失标注
      if (!(await saveCurrent())) return
      setIndex(nextIndex)
    },
    [bundles.length, index, saveCurrent]
  )

  // 按 selection_mode 切换选中：单选组互斥，多选组可同时选中多个
  const toggleTag = useCallback((group: AnnotationTagGroup, tagId: string) => {
    setSelections((prev) => {
      const currentIds = prev[group.id] || []
      if (group.selection_mode === 'single') {
        return { ...prev, [group.id]: currentIds.includes(tagId) ? [] : [tagId] }
      }
    return {
      ...prev,
      [group.id]: currentIds.includes(tagId)
        ? currentIds.filter((id) => id !== tagId)
        : [...currentIds, tagId]
      }
    })
    dirtyRef.current = true
  }, [])
  // 键盘：↑/k 上一个，↓/j 下一个；数字键 1-9 触发标签 hotkey（输入框聚焦时不触发）
  useEffect(() => {
    if (!active) return
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      const tag = target?.tagName
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag || '') || target?.isContentEditable) return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'ArrowDown' || e.key === 'j') {
        e.preventDefault()
        goTo(index + 1)
      } else if (e.key === 'ArrowUp' || e.key === 'k') {
        e.preventDefault()
        goTo(index - 1)
      } else if (/^[1-9]$/.test(e.key)) {
        for (const g of visibleGroups) {
          const hit = g.tags.find((t) => t.enabled && t.hotkey === e.key)
          if (hit) {
            toggleTag(g, hit.id)
            break
          }
        }
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, goTo, index, visibleGroups, toggleTag])

  const handleSave = async () => {
    if (await saveCurrent()) showSuccess('标注已保存')
  }

  const handleCommit = async () => {
    if (!job) return
    if (!(await saveCurrent())) return
    try {
      const updated = await annotationService.updateJobStatus(job.id, 'completed')
      onJobsChanged?.()
      showSuccess(`工作已提交：${updated.progress_done}/${updated.progress_total} 已标注`)
    } catch (err) {
      showError(`提交失败：${errMsg(err)}`)
    }
  }

  // ============ 队列勾选与批量打标 ============
  const toggleChecked = (id: string) => {
    setChecked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const toggleAllChecked = () => {
    setChecked((prev) => (prev.size === bundles.length ? new Set() : new Set(bundles.map((b) => b.id))))
  }

  const toggleBatchTag = (tagId: string) => {
    const group = jobGroups.find((g) => g.id === batchGroupId)
    if (!group) return
    setBatchTagIds((prev) => {
      if (group.selection_mode === 'single') return prev.includes(tagId) ? [] : [tagId]
      return prev.includes(tagId) ? prev.filter((id) => id !== tagId) : [...prev, tagId]
    })
  }

  const handleBatch = async () => {
    if (!job || checked.size === 0 || !batchGroupId || batchTagIds.length === 0) return
    setBatchSubmitting(true)
    try {
      // 先暂存当前数据包，避免刷新队列时丢失未保存的标注
      if (!(await saveCurrent())) return
      const result = await annotationService.batchSaveAnnotations(job.id, {
        bundle_ids: [...checked],
        items: [{ group_id: batchGroupId, tag_ids: batchTagIds }],
        only_pending: batchOnlyPending
      })
      const skipped = result?.skipped || 0
      showSuccess(`已更新 ${result?.updated ?? 0} 个数据包${skipped > 0 ? `，跳过 ${skipped} 个` : ''}`)
      setChecked(new Set())
      setBatchTagIds([])
      await loadBundles(job.id, filter, detail?.id)
      onJobsChanged?.()
    } catch (err) {
      showError(`批量打标失败：${errMsg(err)}`)
    } finally {
      setBatchSubmitting(false)
    }
  }

  // ============ 算法建议：采纳 / 忽略 ============
  const handleAiSuggestion = async (action: 'accept' | 'reject') => {
    if (!detail) return
    setResolvingAi(action)
    try {
      // 先暂存手工标注，避免采纳后被服务端状态覆盖
      if (!(await saveCurrent())) return
      const updated = await annotationService.resolveAiSuggestion(detail.id, {
        action,
        tag_ids: action === 'accept' ? acceptIds : undefined
      })
      applyDetail(updated)
      syncBundleInList(updated)
      // 采纳会改变数据包状态，重新拉取工作进度
      onJobsChanged?.()
      showSuccess(action === 'accept' ? '已采纳算法建议，标记为已复核' : '已忽略算法建议')
    } catch (err) {
      showError(`处理算法建议失败：${errMsg(err)}`)
    } finally {
      setResolvingAi('')
    }
  }

  // ============ 标签新建 / 编辑 ============
  const handleAddTag = async (groupId: string) => {
    const label = (tagDrafts[groupId] || '').trim()
    if (!label) return
    try {
      await annotationService.createTag({ group_id: groupId, label })
      setTagDrafts((prev) => ({ ...prev, [groupId]: '' }))
      onSchemaChanged?.()
    } catch (err) {
      showError(`添加标签失败：${errMsg(err)}`)
    }
  }

  const openEditTag = (tag: AnnotationTag, group: AnnotationTagGroup) => {
    setEditingTagId(tag.id)
    setEditForm({ label: tag.label, color: tag.color || group.color || '#22c55e', hotkey: tag.hotkey || '' })
  }

  const handleSaveTag = async () => {
    if (!editingTagId || !editForm.label.trim()) return
    const hotkey = editForm.hotkey.trim()
    if (hotkey && !/^[1-9]$/.test(hotkey)) {
      showError('快捷键只能是数字 1-9')
      return
    }
    // 同一个工作内各标签的快捷键不能重复
    if (hotkey && jobGroups.some((g) => g.tags.some((t) => t.id !== editingTagId && t.enabled && t.hotkey === hotkey))) {
      showError(`快捷键 ${hotkey} 已被其他标签使用`)
      return
    }
    setSavingTag(true)
    try {
      await annotationService.updateTag(editingTagId, {
        label: editForm.label.trim(),
        color: editForm.color,
        hotkey: hotkey || null
      })
      setEditingTagId(null)
      onSchemaChanged?.()
      showSuccess('标签已更新')
    } catch (err) {
      showError(`保存标签失败：${errMsg(err)}`)
    } finally {
      setSavingTag(false)
    }
  }

  // ============ 渲染辅助 ============
  const renderDataCard = (item: RawDataBrief | null | undefined, variant: 'subject' | 'thumb') => {
    if (!item) return null
    const isFile = isFileLike(item)
    const url = isFile ? getMinioUrl(item.object_key, false) : ''
    const value = item.data_value != null && item.data_value !== ''
      ? `${item.data_value}${item.data_unit ? ` ${item.data_unit}` : ''}`
      : '未记录数值'
    if (variant === 'thumb') {
      return (
        <div className="aw-co-item" title={`${item.data_subtype || item.data_type} · ${value}`}>
          {isFile ? (
            <img className="aw-co-image" src={url} alt={item.data_subtype || '共生数据'} onClick={() => window.open(url, '_blank')} />
          ) : (
            <div className="aw-co-value">{value}</div>
          )}
          <div className="aw-co-name">{item.data_subtype || item.data_type}</div>
          {item.capture_time && <div className="aw-co-time">{new Date(item.capture_time).toLocaleTimeString('zh-CN')}</div>}
        </div>
      )
    }
    return (
      <div className="aw-card aw-card--subject">
        <div className="aw-card-title">
          {item.data_subtype || item.data_type}
          <span className="aw-card-badge">主题</span>
          {item.capture_time && (
            <span className="aw-card-time">{new Date(item.capture_time).toLocaleString('zh-CN')}</span>
          )}
        </div>
        {isFile ? (
          <img
            className="aw-card-image aw-card-image--large"
            src={url}
            alt={item.data_subtype || '主题图片'}
            onClick={() => window.open(url, '_blank')}
          />
        ) : (
          <div className="aw-card-value aw-card-value--large">
            {value}
            {item.data_format && <span className="aw-card-format">{item.data_format}</span>}
          </div>
        )}
      </div>
    )
  }

  const renderSuggestionCard = (ai: BundleAiInfo) => {
    const candidates = ai.suggestions?.length
      ? ai.suggestions
      : [{ label: ai.label || '', tag_id: undefined as string | undefined, confidence: ai.confidence }]
    const acceptedCount = acceptIds.length
    return (
      <div className="aw-ai-card">
        <div className="aw-ai-head">
          <AlertTriangle size={16} />
          <span className="aw-ai-title">算法建议 · {ai.algorithm_name || '算法'}</span>
          <span className="aw-ai-meta">
            {ai.label && `判定为「${ai.label}」`}
            {ai.confidence != null && ` · 置信度 ${Math.round(ai.confidence * 100)}%`}
          </span>
          <span className="aw-ai-flag">待复核</span>
        </div>
        <div className="aw-ai-list">
          {candidates.map((s, i) => {
            const key = s.tag_id || `${s.label}-${i}`
            const pct = s.confidence != null ? Math.round(s.confidence * 100) : 0
            return (
              <label key={key} className={`aw-ai-item ${s.tag_id ? '' : 'aw-ai-item--unmapped'}`}>
                <input
                  type="checkbox"
                  checked={s.tag_id ? acceptIds.includes(s.tag_id) : false}
                  disabled={!s.tag_id}
                  onChange={() => s.tag_id && setAcceptIds((prev) => (prev.includes(s.tag_id!)
                    ? prev.filter((id) => id !== s.tag_id)
                    : [...prev, s.tag_id!]))}
                />
                <span className="aw-ai-label">{s.label}{!s.tag_id && <em>未映射标签</em>}</span>
                <span className="aw-ai-bar"><span style={{ width: `${pct}%` }} /></span>
                <span className="aw-ai-pct">{pct}%</span>
              </label>
            )
          })}
        </div>
        <div className="aw-ai-actions">
          <span className="aw-ai-hint">采纳后写入为「已复核」标签；忽略则仅关闭本次建议</span>
          <Button
            variant="primary"
            icon={Check}
            loading={resolvingAi === 'accept'}
            disabled={acceptedCount === 0}
            onClick={() => handleAiSuggestion('accept')}
          >
            采纳{acceptedCount > 0 ? `（${acceptedCount}）` : ''}
          </Button>
          <Button
            variant="outline"
            icon={X}
            loading={resolvingAi === 'reject'}
            onClick={() => handleAiSuggestion('reject')}
          >
            忽略
          </Button>
        </div>
      </div>
    )
  }

  const renderTagGroup = (group: AnnotationTagGroup) => {
    const selectedIds = selections[group.id] || []
    const draft = tagDrafts[group.id] || ''
    return (
      <div key={group.id} className="aw-tag-group">
        <div className="aw-tag-group-title">
          <span className="label-schema-dot" style={{ background: group.color || '#22c55e' }} />
          {group.name}
          <span className="aw-tag-group-mode">{group.selection_mode === 'single' ? '单选' : '多选'}</span>
        </div>
        <div className="aw-tag-chips">
          {group.tags.filter((t) => t.enabled).map((tag) => {
            const selected = selectedIds.includes(tag.id)
            const color = tag.color || group.color || '#22c55e'
            const ann = detail?.annotations?.find((a) => a.tag_id === tag.id)
            const fromAi = selected && ann?.source === 'ai'
            const reviewed = selected && ann?.source === 'reviewed'
            return (
              <span key={tag.id} className="aw-tag-chip-wrap">
                <button
                  type="button"
                  className={`aw-tag-chip ${selected ? 'aw-tag-chip--active' : ''} ${fromAi ? 'aw-tag-chip--ai' : ''}`}
                  style={tagColorStyle(color)}
                  onClick={() => toggleTag(group, tag.id)}
                  title={`${tag.label}${tag.hotkey ? `（快捷键 ${tag.hotkey}）` : ''}`}
                >
                  {tag.label}
                  {fromAi && ann?.confidence != null && <span className="aw-tag-chip-ai">AI {Math.round(ann.confidence * 100)}%</span>}
                  {reviewed && <span className="aw-tag-chip-reviewed">已复核</span>}
                  {tag.hotkey && <kbd>{tag.hotkey}</kbd>}
                </button>
                <button
                  type="button"
                  className="aw-tag-edit-btn"
                  aria-label={`编辑标签 ${tag.label}`}
                  title="编辑标签（名称 / 颜色 / 快捷键）"
                  onClick={() => (editingTagId === tag.id ? setEditingTagId(null) : openEditTag(tag, group))}
                >
                  <Pencil size={11} />
                </button>
              </span>
            )
          })}
        </div>
        {editingTagId && group.tags.some((t) => t.id === editingTagId) && (
          <div className="aw-tag-edit">
            <Input
              value={editForm.label}
              placeholder="标签名称"
              aria-label="标签名称"
              onChange={(e: ChangeEvent<HTMLInputElement>) => setEditForm((prev) => ({ ...prev, label: e.target.value }))}
              onKeyDown={(e) => { if (e.key === 'Enter') handleSaveTag() }}
            />
            <input
              type="color"
              className="aw-tag-edit-color"
              value={editForm.color}
              aria-label="标签颜色"
              onChange={(e) => setEditForm((prev) => ({ ...prev, color: e.target.value }))}
            />
            <Input
              value={editForm.hotkey}
              placeholder="快捷键 1-9"
              maxLength={1}
              aria-label="快捷键"
              onChange={(e: ChangeEvent<HTMLInputElement>) => setEditForm((prev) => ({ ...prev, hotkey: e.target.value }))}
              onKeyDown={(e) => { if (e.key === 'Enter') handleSaveTag() }}
            />
            <Button variant="ghost" icon={Check} loading={savingTag} onClick={handleSaveTag} aria-label="保存标签" />
            <Button variant="ghost" icon={X} onClick={() => setEditingTagId(null)} aria-label="取消编辑" />
          </div>
        )}
        <div className="aw-tag-add">
          <input
            value={draft}
            placeholder="+ 新建标签"
            onChange={(e) => setTagDrafts((prev) => ({ ...prev, [group.id]: e.target.value }))}
            onKeyDown={(e) => { if (e.key === 'Enter') handleAddTag(group.id) }}
          />
          <button type="button" onClick={() => handleAddTag(group.id)} aria-label="添加标签" disabled={!draft.trim()}>
            <Plus size={12} />
          </button>
        </div>
      </div>
    )
  }

  const doneCount = bundles.filter((b) => b.status === 'done').length
  const ai = detail?.needs_review && detail.ai ? detail.ai : null
  const leftResizerWidth = containerWidth - leftWidth
  // 没有工作或队列为空时不渲染三栏骨架，改显示「开始标注」引导区（不留空占位）
  const showGuide = !job || (!loading && bundles.length === 0)

  return (
    <div ref={awRef} className={`aw ${resizing ? 'aw--resizing' : ''} ${showGuide ? 'aw--guide' : ''}`}>
      {/* 左栏：数据包队列（工作选择与新建入口在页头） */}
      {!showGuide && (
      <aside className="aw-left" style={{ width: leftWidth }}>
        <div className="aw-queue-filters">
          {FILTER_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              className={`aw-queue-filter ${filter === opt.value ? 'aw-queue-filter--active' : ''} ${
                opt.value === 'review' ? 'aw-queue-filter--review' : ''
              }`}
              onClick={() => setFilter(opt.value)}
            >
              {opt.label}
            </button>
          ))}
          <label className="aw-queue-checkall" title="全选 / 取消全选">
            <input type="checkbox" checked={bundles.length > 0 && checked.size === bundles.length} onChange={toggleAllChecked} />
            全选
          </label>
        </div>

        <div className="aw-queue">
          {loading ? (
            <div className="aw-queue-empty">加载中...</div>
          ) : bundles.length === 0 ? (
            <div className="aw-queue-empty">{job ? '当前筛选下没有数据包' : '队列为空，请新建标注工作'}</div>
          ) : (
            bundles.map((b, i) => (
              <div
                key={b.id}
                className={`aw-queue-item ${i === index ? 'aw-queue-item--active' : ''} ${
                  b.status === 'done' ? 'aw-queue-item--done' : ''
                }`}
                role="button"
                tabIndex={0}
                onClick={() => goTo(i)}
                onKeyDown={(e) => { if (e.key === 'Enter') goTo(i) }}
              >
                <input
                  type="checkbox"
                  className="aw-queue-check"
                  checked={checked.has(b.id)}
                  aria-label={`选择数据包 ${i + 1}`}
                  onClick={(e) => e.stopPropagation()}
                  onChange={() => toggleChecked(b.id)}
                />
                <span className="aw-queue-body">
                  <span className="aw-queue-name">
                    {b.subject?.data_subtype || b.subject?.data_type || '数据包'} #{i + 1}
                  </span>
                  <span className="aw-queue-meta">
                    {b.capture_time ? new Date(b.capture_time).toLocaleString('zh-CN') : '—'}
                  </span>
                </span>
                <span className="aw-queue-flags">
                  {b.needs_review && <span className="aw-queue-flag aw-queue-flag--review"><AlertTriangle size={10} />待复核</span>}
                  <span className={`aw-queue-state ${b.status === 'done' ? 'is-done' : ''}`}>
                    {b.status === 'done' ? `已标 ${b.annotation_count}` : '未标注'}
                  </span>
                </span>
              </div>
            ))
          )}
        </div>

        {checked.size > 0 && job && (
          <div className="aw-batch">
            <div className="aw-batch-head">已选 {checked.size} 个数据包</div>
            <Select
              value={batchGroupId}
              onChange={(e: ChangeEvent<HTMLSelectElement>) => {
                setBatchGroupId(e.target.value)
                setBatchTagIds([])
              }}
              options={[
                { value: '', label: '选择标签组' },
                ...jobGroups.filter((g) => g.enabled).map((g) => ({
                  value: g.id,
                  label: `${g.name}（${g.selection_mode === 'single' ? '单选' : '多选'}）`
                }))
              ]}
            />
            {batchGroupId && (
              <div className="aw-batch-tags">
                {jobGroups.find((g) => g.id === batchGroupId)?.tags.filter((t) => t.enabled).map((tag) => (
                  <button
                    key={tag.id}
                    type="button"
                    className={`aw-batch-tag ${batchTagIds.includes(tag.id) ? 'aw-batch-tag--active' : ''}`}
                    style={tagColorStyle(tag.color || '#22c55e')}
                    onClick={() => toggleBatchTag(tag.id)}
                  >
                    {tag.label}
                  </button>
                ))}
              </div>
            )}
            <label className="aw-batch-option">
              <input
                type="checkbox"
                checked={batchOnlyPending}
                onChange={(e) => setBatchOnlyPending(e.target.checked)}
              />
              仅应用到未标注的数据包
            </label>
            <Button
              variant="primary"
              icon={Check}
              loading={batchSubmitting}
              disabled={!batchGroupId || batchTagIds.length === 0}
              onClick={handleBatch}
            >
              批量打标
            </Button>
          </div>
        )}
      </aside>
      )}

      {/* 左栏与右侧区域之间的拖拽条：宽度值为「中栏 + 右栏」之和，换算回左栏宽度 */}
      {!showGuide && (
      <PanelResizer
        label="调整队列宽度"
        width={leftResizerWidth}
        min={CENTER_MIN + RIGHT_MIN}
        max={Math.max(CENTER_MIN + RIGHT_MIN, containerWidth - LEFT_MIN)}
        minLeadingWidth={LEFT_MIN}
        onResize={(w: number) => setLeftWidth(clamp(containerWidth - w, LEFT_MIN, containerWidth - CENTER_MIN - RIGHT_MIN))}
        onReset={() => setLeftWidth(LEFT_DEFAULT)}
        onDragStart={() => setResizing(true)}
        onDragEnd={() => setResizing(false)}
      />
      )}

      <div className="aw-rest">
        {showGuide ? (
          <section className="aw-guide">
            <div className="aw-guide-hero">
              <div className="aw-guide-icon"><Tags size={22} /></div>
              <h3>{job ? `「${job.name}」在当前筛选下没有数据包` : '先选择要标注的数据，再开始工作'}</h3>
              <p>
                {job
                  ? '可以切换队列筛选条件，或在页头换一个标注工作。'
                  : '按采集任务、类型、时间、标签筛选数据，勾选后创建标注工作；标签组可以在页头「标签管理」中准备，也可以用「算法打标」按类别自动创建。'}
              </p>
              <div className="aw-guide-actions">
                <Button variant="primary" icon={Plus} onClick={onOpenCreator}>
                  选择数据并新建工作
                </Button>
                {job && filter !== 'all' && (
                  <Button variant="outline" onClick={() => setFilter('all')}>显示全部数据包</Button>
                )}
              </div>
            </div>
            <div className="aw-guide-cols">
              <div className="aw-guide-card">
                <h4>标注工作</h4>
                {jobs.length === 0 ? (
                  <p className="aw-guide-empty">还没有标注工作。点击上方按钮选择数据来创建第一个工作。</p>
                ) : (
                  jobs.slice(0, 6).map((j) => (
                    <button
                      key={j.id}
                      type="button"
                      className={`aw-guide-job ${j.id === jobId ? 'aw-guide-job--active' : ''}`}
                      onClick={() => onJobChange?.(j.id)}
                    >
                      <span className="aw-guide-job-name">{j.name}</span>
                      <span className="aw-guide-job-meta">
                        {j.progress_done}/{j.progress_total} 已标注 · {j.status === 'active' ? '进行中' : j.status === 'completed' ? '已提交' : '已归档'}
                      </span>
                    </button>
                  ))
                )}
              </div>
              <div className="aw-guide-card">
                <h4>现有标签组</h4>
                {tagGroups.length === 0 ? (
                  <p className="aw-guide-empty">
                    还没有标签组。可以在页头「标签管理」中新建，或用「算法打标」按类别自动创建。
                  </p>
                ) : (
                  tagGroups.map((g) => (
                    <div key={g.id} className="aw-guide-group">
                      <span className="label-schema-dot" style={{ background: g.color || '#22c55e' }} />
                      <span className="aw-guide-group-name">{g.name}</span>
                      <span className="aw-guide-group-meta">
                        {g.tags.length} 个标签 · {g.selection_mode === 'multi' ? '多选' : '单选'}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </section>
        ) : (
        /* 中栏：多模态预览 + 算法建议 + 底部切换条 */
        <section className="aw-center">
          <div className="aw-preview">
            {!current ? (
              <div className="aw-preview-empty">正在加载数据包...</div>
            ) : (
              <>
                {subject && renderDataCard(subject, 'subject')}
                {detail?.co_data?.length ? (
                  <div className="aw-co-strip">
                    <div className="aw-co-strip-title">共生数据 {detail.co_data.length} 项</div>
                    <div className="aw-co-list">
                      {detail.co_data.map((item) => <Fragment key={item.id}>{renderDataCard(item, 'thumb')}</Fragment>)}
                    </div>
                  </div>
                ) : (
                  <div className="aw-preview-note">单维度数据：无共生数据</div>
                )}
              </>
            )}
          </div>

          {ai && renderSuggestionCard(ai)}

          <div className="aw-toolbar">
            <Button
              variant="ghost"
              icon={ChevronLeft}
              onClick={() => goTo(index - 1)}
              disabled={index <= 0}
            >
              上一个
            </Button>
            <span className="aw-toolbar-progress">
              {bundles.length ? `${index + 1} / ${bundles.length}` : '0 / 0'} · 已标注 {doneCount}
            </span>
            <span className="aw-toolbar-actions">
              <Button variant="outline" icon={Save} onClick={handleSave} loading={saving} disabled={!detail}>
                暂存
              </Button>
              {job && job.status === 'active' && (
                <Button variant="primary" icon={CheckCircle2} onClick={handleCommit}>
                  提交工作
                </Button>
              )}
            </span>
            <Button
              variant="ghost"
              onClick={() => goTo(index + 1)}
              disabled={index >= bundles.length - 1}
            >
              下一个 <ChevronRight size={14} />
            </Button>
          </div>
          <div className="aw-keyboard-hint">
            快捷键：↑ / ↓ 或 J / K 切换数据包（切换前自动暂存），数字键 1-9 对应标签快捷键
          </div>
        </section>
        )}

        <PanelResizer
          label="调整标签面板宽度"
          width={rightWidth}
          min={RIGHT_MIN}
          max={RIGHT_MAX}
          minLeadingWidth={CENTER_MIN}
          onResize={(w: number) => setRightWidth(w)}
          onReset={() => setRightWidth(RIGHT_DEFAULT)}
          onDragStart={() => setResizing(true)}
          onDragEnd={() => setResizing(false)}
        />

        {/* 右栏：只保留打标面板（标签组管理与算法打标在页头按钮的模态框中） */}
        <aside className="aw-right" style={{ width: rightWidth }}>
          {!job ? (
            <div className="aw-right-empty">
              还没有选择标注工作。可以在页头「标签管理」中准备标签组，或新建一个标注工作。
            </div>
          ) : visibleGroups.length === 0 ? (
            <div className="aw-right-empty">
              {jobGroups.length === 0
                ? '该工作还没有启用标签组。可以在页头「标签管理」中新建，或用「算法打标」按类别自动创建。'
                : '没有适用于当前主题数据子类型的启用标签组。'}
            </div>
          ) : (
            visibleGroups.map(renderTagGroup)
          )}
          {job && (
            <div className="aw-right-progress">
              进度 {job.progress_done}/{job.progress_total}
              {job.status !== 'active' && ` · 状态：${job.status === 'completed' ? '已提交' : '已归档'}`}
            </div>
          )}
        </aside>
      </div>
    </div>
  )
}

export default AnnotationWorkbench
