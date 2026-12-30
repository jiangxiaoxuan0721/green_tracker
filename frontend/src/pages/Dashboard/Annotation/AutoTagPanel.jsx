import { useCallback, useEffect, useMemo, useState } from 'react'
import { Wand2, Loader2, Bot, RefreshCw, XCircle, Sparkles } from 'lucide-react'
import { Button, Select, Input, Checkbox } from '@/components/ui'
import annotationService, { errMsg } from '@/services/annotationService'
import useToast from '@/hooks/useToast'

/** 映射行下拉的三个特殊取值：未选择 / 明确跳过 */
const UNRESOLVED = ''
const SKIP = '__skip__'

/** 算法打标任务状态 → 中文 */
const TASK_STATUS_LABELS = {
  pending: '待开始',
  running: '运行中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消'
}

/** 运行中的任务轮询间隔 */
const TASK_POLL_MS = 3000

/** 自动建组时使用的默认颜色（与标签组管理的预设色一致） */
const DEFAULT_GROUP_COLOR = '#3b82f6'

/**
 * 算法打标面板（嵌入工作台右栏「算法」页签）：
 * 选择运行中的算法 → 选择「按类别自动创建标签组」或「使用已有标签组」→
 * 预览类别与标签的对应关系 → 设置阈值 → 对当前标注工作发起算法打标，并就地显示任务进度。
 */
const AutoTagPanel = ({
  jobId,
  tagGroups,
  onSchemaChanged,
  onGroupCreated,
  onJumpToReview
}) => {
  const { success: showSuccess, error: showError } = useToast()

  const [algorithms, setAlgorithms] = useState([])
  const [loadingAlgorithms, setLoadingAlgorithms] = useState(false)

  const [algorithmId, setAlgorithmId] = useState('')
  // auto=按算法类别自动创建标签组；existing=使用已有标签组
  const [targetMode, setTargetMode] = useState('auto')
  const [tagGroupId, setTagGroupId] = useState('')
  const [groupName, setGroupName] = useState('')
  const [selectionMode, setSelectionMode] = useState('single')
  const [threshold, setThreshold] = useState(0.8)
  const [onlyPending, setOnlyPending] = useState(true)
  const [autoAccept, setAutoAccept] = useState(true)

  // 自动建组模式：算法类别清单与被排除的类别
  const [classesInfo, setClassesInfo] = useState(null)
  const [excluded, setExcluded] = useState([])
  // 已有标签组模式：自动配对结果与用户修正后的映射（类别名 → 标签ID，SKIP 表示明确跳过）
  const [options, setOptions] = useState(null)
  const [mapping, setMapping] = useState({})

  const [loadingClasses, setLoadingClasses] = useState(false)
  const [classesError, setClassesError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [progress, setProgress] = useState('')
  const [submitError, setSubmitError] = useState('')

  // 任务列表
  const [tasks, setTasks] = useState([])
  const [cancelling, setCancelling] = useState('')

  const enabledGroups = useMemo(() => (tagGroups || []).filter((g) => g.enabled), [tagGroups])
  const selectedAlgorithm = useMemo(
    () => algorithms.find((a) => a.id === algorithmId) || null,
    [algorithms, algorithmId]
  )

  // 运行中的算法列表
  useEffect(() => {
    let cancelled = false
    setLoadingAlgorithms(true)
    annotationService.getRunningAlgorithms()
      .then((list) => { if (!cancelled) setAlgorithms(list) })
      .catch((err) => { if (!cancelled) showError(`加载算法列表失败：${errMsg(err)}`) })
      .finally(() => { if (!cancelled) setLoadingAlgorithms(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 选定算法后拉取类别（自动建组模式）
  useEffect(() => {
    setClassesInfo(null)
    setExcluded([])
    setOptions(null)
    setMapping({})
    setClassesError('')
    if (!algorithmId) return
    let cancelled = false
    setLoadingClasses(true)
    const request = targetMode === 'auto'
      ? annotationService.getAlgorithmClasses(algorithmId).then((info) => {
        if (cancelled) return
        setClassesInfo(info)
      })
      : (tagGroupId
        ? annotationService.getAutoTagOptions(algorithmId, tagGroupId).then((result) => {
          if (cancelled) return
          setOptions(result)
          const next = {}
          for (const cls of result.classes || []) {
            next[cls] = result.mapping?.[cls] || UNRESOLVED
          }
          setMapping(next)
        })
        : Promise.resolve())
    request
      .catch((err) => { if (!cancelled) setClassesError(errMsg(err)) })
      .finally(() => { if (!cancelled) setLoadingClasses(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [algorithmId, targetMode, tagGroupId])

  // 任务列表：按当前工作过滤，有运行中任务时轮询
  const loadTasks = useCallback(async () => {
    try {
      setTasks(await annotationService.getAutoTagTasks(jobId || undefined))
    } catch (err) {
      console.error('加载算法打标任务失败:', err)
    }
  }, [jobId])

  useEffect(() => {
    loadTasks()
  }, [loadTasks])

  const hasActiveTask = tasks.some((t) => t.status === 'pending' || t.status === 'running')
  useEffect(() => {
    if (!hasActiveTask) return undefined
    const timer = window.setInterval(loadTasks, TASK_POLL_MS)
    return () => window.clearInterval(timer)
  }, [hasActiveTask, loadTasks])

  const handleCancelTask = async (taskId) => {
    setCancelling(taskId)
    try {
      await annotationService.cancelAutoTag(taskId)
      await loadTasks()
    } catch (err) {
      showError(`取消任务失败：${errMsg(err)}`)
    } finally {
      setCancelling('')
    }
  }

  const autoClasses = classesInfo?.classes || []
  const includedClasses = autoClasses.filter((cls) => !excluded.includes(cls))
  const existingClasses = options?.classes || []
  const unresolvedCount = existingClasses.filter((c) => mapping[c] === UNRESOLVED).length
  const mappedCount = existingClasses.filter((c) => mapping[c] && mapping[c] !== SKIP).length

  const canSubmit = Boolean(algorithmId && jobId && !submitting)
    && (targetMode === 'auto'
      ? includedClasses.length > 0
      : Boolean(tagGroupId && options) && unresolvedCount === 0 && mappedCount > 0)

  const toggleExcluded = (cls) => {
    setSubmitError('')
    setExcluded((prev) => (prev.includes(cls) ? prev.filter((c) => c !== cls) : [...prev, cls]))
  }

  const handleSubmit = async () => {
    if (!canSubmit) return
    setSubmitting(true)
    setSubmitError('')
    setProgress('')
    try {
      let groupId = tagGroupId
      let finalMapping = {}
      if (targetMode === 'auto') {
        // 先按类别建组建标签，再把「类别 → 标签」映射交给打标任务
        const name = (groupName || '').trim() || `${selectedAlgorithm?.name || '算法'} 识别结果`
        setProgress('正在创建标签组与标签...')
        const created = await annotationService.createGroupFromClasses({
          name,
          color: DEFAULT_GROUP_COLOR,
          selection_mode: selectionMode,
          classes: includedClasses,
          class_names_zh: classesInfo?.class_names_zh,
          job_id: jobId,
          onProgress: (done, total) => setProgress(`正在创建标签 ${done} / ${total}`)
        })
        groupId = created.group.id
        finalMapping = created.mapping
        onGroupCreated?.(created.group.id)
        onSchemaChanged?.()
        showSuccess(`已创建标签组「${created.group.name}」，共 ${created.group.tags.length} 个标签`)
      } else {
        for (const cls of existingClasses) {
          if (mapping[cls] && mapping[cls] !== SKIP) finalMapping[cls] = mapping[cls]
        }
      }
      await annotationService.createAutoTag({
        algorithm_id: algorithmId,
        tag_group_id: groupId,
        threshold,
        auto_accept: autoAccept,
        scope: { job_id: jobId, only_pending: onlyPending },
        mapping: finalMapping
      })
      showSuccess('算法打标任务已发起，可在下方查看进度')
      await loadTasks()
    } catch (err) {
      setSubmitError(errMsg(err))
      showError(`发起算法打标失败：${errMsg(err)}`)
    } finally {
      setSubmitting(false)
      setProgress('')
    }
  }

  const renderTargetSection = () => {
    if (targetMode === 'auto') {
      return (
        <div className="atp-target">
          <div className="atp-row">
            <Input
              label="新标签组名称"
              value={groupName}
              onChange={(e) => setGroupName(e.target.value)}
              placeholder={selectedAlgorithm ? `${selectedAlgorithm.name} 识别结果` : '默认用算法名'}
            />
          </div>
          <div className="atp-mode">
            <span className="atp-mode-label">组内选择方式</span>
            <button
              type="button"
              className={`atp-mode-btn ${selectionMode === 'single' ? 'atp-mode-btn--active' : ''}`}
              onClick={() => setSelectionMode('single')}
            >
              单选
            </button>
            <button
              type="button"
              className={`atp-mode-btn ${selectionMode === 'multi' ? 'atp-mode-btn--active' : ''}`}
              onClick={() => setSelectionMode('multi')}
            >
              多选
            </button>
          </div>
          {renderClassList()}
        </div>
      )
    }
    return (
      <div className="atp-target">
        <Select
          label="目标标签组"
          value={tagGroupId}
          onChange={(e) => setTagGroupId(e.target.value)}
          options={[
            { value: '', label: enabledGroups.length ? '请选择标签组' : '没有启用的标签组' },
            ...enabledGroups.map((g) => ({ value: g.id, label: g.name }))
          ]}
        />
        {renderMappingRows()}
      </div>
    )
  }

  /** 自动建组模式：类别清单（勾选即创建为标签） */
  const renderClassList = () => {
    if (!algorithmId) return <div className="atd-hint">请先选择算法。</div>
    if (loadingClasses) {
      return <div className="atd-loading"><Loader2 size={16} className="atd-spin" /> 正在获取算法类别...</div>
    }
    if (classesError) return <div className="atd-error">{classesError}</div>
    if (autoClasses.length === 0) {
      return <div className="atd-hint">该算法没有可用的类别信息，无法自动创建标签组。</div>
    }
    return (
      <>
        <div className="atd-mapping-head">
          <span>算法类别 → 新标签</span>
          <span className="atd-mapping-summary">将创建 {includedClasses.length} 个标签</span>
        </div>
        <div className="atd-mapping-list">
          {autoClasses.map((cls) => {
            const zh = classesInfo?.class_names_zh?.[cls]
            const checked = !excluded.includes(cls)
            return (
              <label key={cls} className={`atd-mapping-row ${checked ? '' : 'atd-mapping-row--skipped'}`}>
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleExcluded(cls)}
                  aria-label={`是否创建类别 ${cls} 的标签`}
                />
                <span className="atd-mapping-class">
                  {cls}
                  {zh && <span className="atd-mapping-class-zh">{zh}</span>}
                </span>
                <span className="atp-arrow">→</span>
                <span className="atp-new-tag">{zh || cls}</span>
              </label>
            )
          })}
        </div>
        {includedClasses.length === 0 && (
          <div className="atd-warning">至少保留一个类别，否则无法创建标签组。</div>
        )}
      </>
    )
  }

  /** 已有标签组模式：类别 → 标签 的映射表 */
  const renderMappingRows = () => {
    if (!algorithmId || !tagGroupId) {
      return <div className="atd-hint">请先选择算法与目标标签组，系统会按名称自动配对类别与标签。</div>
    }
    if (loadingClasses) {
      return <div className="atd-loading"><Loader2 size={16} className="atd-spin" /> 正在获取算法类别...</div>
    }
    if (classesError) return <div className="atd-error">{classesError}</div>
    if (!options) return null
    if (existingClasses.length === 0) {
      return <div className="atd-hint">该算法没有可用的类别信息。</div>
    }
    const tagOptions = [
      { value: UNRESOLVED, label: '请选择标签…' },
      ...(options.tags || []).map((t) => ({ value: t.id, label: t.label })),
      { value: SKIP, label: '跳过（不写入标签，归入待复核）' }
    ]
    return (
      <>
        <div className="atd-mapping-head">
          <span>算法类别 → 标签</span>
          <span className="atd-mapping-summary">
            已映射 {mappedCount} · 跳过 {existingClasses.length - mappedCount - unresolvedCount}
            {unresolvedCount > 0 && ` · 待处理 ${unresolvedCount}`}
          </span>
        </div>
        <div className="atd-mapping-list">
          {existingClasses.map((cls) => {
            const value = mapping[cls] ?? UNRESOLVED
            const zh = options.class_names_zh?.[cls]
            const autoPaired = Boolean(options.mapping?.[cls])
            const unresolved = value === UNRESOLVED
            return (
              <div
                key={cls}
                className={`atd-mapping-row ${unresolved ? 'atd-mapping-row--unresolved' : ''} ${
                  value === SKIP ? 'atd-mapping-row--skipped' : ''
                }`}
              >
                <span className="atd-mapping-class">
                  {cls}
                  {zh && <span className="atd-mapping-class-zh">{zh}</span>}
                  {!autoPaired && <span className="atd-mapping-unmatched">未自动配对</span>}
                </span>
                <select
                  className="atd-mapping-select"
                  value={value}
                  aria-label={`类别 ${cls} 映射的标签`}
                  onChange={(e) => {
                    setSubmitError('')
                    setMapping((prev) => ({ ...prev, [cls]: e.target.value }))
                  }}
                >
                  {tagOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </div>
            )
          })}
        </div>
        {unresolvedCount > 0 && (
          <div className="atd-warning">
            还有 {unresolvedCount} 个类别未处理：请为其选择标签，或明确选择「跳过」（跳过的类别在打标时归入待复核）。
          </div>
        )}
      </>
    )
  }

  const renderTask = (task) => {
    const percent = task.total > 0 ? Math.round((task.done / task.total) * 100) : 0
    const taskGroupName = (tagGroups || []).find((g) => g.id === task.tag_group_id)?.name || '已删除的标签组'
    const active = task.status === 'pending' || task.status === 'running'
    return (
      <div key={task.id} className={`annotation-task annotation-task--${task.status}`}>
        <div className="annotation-task-main">
          <div className="annotation-task-title">
            <Bot size={14} />
            <span className="annotation-task-name">{task.algorithm_name}</span>
            <span className="annotation-task-meta">→ {taskGroupName} · 阈值 {task.threshold}</span>
            <span className={`annotation-task-status annotation-task-status--${task.status}`}>
              {TASK_STATUS_LABELS[task.status] || task.status}
            </span>
          </div>
          <div className="annotation-task-progress">
            <div className="annotation-task-progress-bar">
              <span style={{ width: `${percent}%` }} />
            </div>
            <span className="annotation-task-progress-text">{task.done} / {task.total}</span>
          </div>
          <div className="annotation-task-stats">
            <span>已自动标注 <b>{task.auto_tagged ?? 0}</b></span>
            <button
              type="button"
              className="atp-review-link"
              onClick={() => onJumpToReview?.()}
              title="把队列筛选切到「待复核」"
            >
              待复核 <b>{task.need_review ?? 0}</b>
            </button>
            <span>失败 <b className={task.failed > 0 ? 'is-failed' : ''}>{task.failed ?? 0}</b></span>
          </div>
          {task.error && <div className="annotation-task-error">{task.error}</div>}
        </div>
        {active && (
          <Button
            variant="ghost"
            icon={XCircle}
            size="small"
            loading={cancelling === task.id}
            onClick={() => handleCancelTask(task.id)}
          >
            取消
          </Button>
        )}
      </div>
    )
  }

  return (
    <div className="atp">
      {!jobId && (
        <div className="atd-warning">还没有选择标注工作：请先在页头选择工作，或新建一个标注工作。</div>
      )}

      <Select
        label="算法（仅运行中）"
        value={algorithmId}
        disabled={loadingAlgorithms}
        onChange={(e) => setAlgorithmId(e.target.value)}
        options={[
          { value: '', label: loadingAlgorithms ? '加载中...' : algorithms.length ? '请选择算法' : '没有运行中的算法' },
          ...algorithms.map((a) => ({ value: a.id, label: a.name }))
        ]}
      />

      <div className="atp-target-switch">
        <button
          type="button"
          className={`atp-switch-btn ${targetMode === 'auto' ? 'atp-switch-btn--active' : ''}`}
          onClick={() => setTargetMode('auto')}
        >
          <Sparkles size={13} />
          按类别自动创建标签组
        </button>
        <button
          type="button"
          className={`atp-switch-btn ${targetMode === 'existing' ? 'atp-switch-btn--active' : ''}`}
          onClick={() => setTargetMode('existing')}
        >
          使用已有标签组
        </button>
      </div>

      {renderTargetSection()}

      <div className="atd-threshold">
        <label htmlFor="atp-threshold">置信度阈值（≥ 阈值写入标签，低于阈值的留在「待复核」）</label>
        <div className="atd-threshold-controls">
          <input
            id="atp-threshold"
            type="range"
            min="0"
            max="1"
            step="0.05"
            value={threshold}
            onChange={(e) => setThreshold(Number(e.target.value))}
          />
          <Input
            type="number"
            min="0"
            max="1"
            step="0.05"
            value={threshold}
            aria-label="置信度阈值数值"
            onChange={(e) => {
              const v = Number(e.target.value)
              setThreshold(Number.isNaN(v) ? 0 : Math.min(1, Math.max(0, v)))
            }}
          />
        </div>
      </div>

      <div className="atd-scope">
        <Checkbox
          id="atp-only-pending"
          checked={onlyPending}
          onChange={(e) => setOnlyPending(e.target.checked)}
          label="只处理未标注的数据包"
        />
        <Checkbox
          id="atp-auto-accept"
          checked={autoAccept}
          onChange={(e) => setAutoAccept(e.target.checked)}
          label="达到阈值的数据包自动标记为已完成"
        />
      </div>

      {progress && <div className="atd-loading">{progress}</div>}
      {submitError && <div className="atd-error">{submitError}</div>}

      <Button
        variant="primary"
        icon={Wand2}
        onClick={handleSubmit}
        loading={submitting}
        disabled={!canSubmit}
      >
        {targetMode === 'auto' ? '创建标签组并发起打标' : '发起算法打标'}
      </Button>

      <div className="atp-tasks">
        <div className="atp-tasks-head">
          <span>算法打标任务{jobId ? '' : '（未选择工作，显示全部）'}</span>
          <Button variant="ghost" size="small" icon={RefreshCw} onClick={loadTasks}>刷新</Button>
        </div>
        {tasks.length === 0 ? (
          <div className="atd-hint">当前工作还没有算法打标任务。</div>
        ) : (
          tasks.map(renderTask)
        )}
      </div>
    </div>
  )
}

export default AutoTagPanel
