import { useState, useEffect, useCallback, useRef, SetStateAction } from 'react'
import { ChevronLeft, ChevronRight, Save, CheckCircle2, Plus } from 'lucide-react'
import { Button, Input, Select, Modal } from '@/components/ui'
import { getMinioUrl } from '@/config/minio'
import annotationService, {
  errMsg,
  type AnnotationJob,
  type AnnotationTagGroup,
  type BundleListItem,
  type BundleDetail,
  type AnnotationGroupSelection,
  type RawDataBrief
} from '@/services/annotationService'
import { collectionSessionService } from '@/services/collectionSessionService'
import useToast from '@/hooks/useToast'

const isFileLike = (item?: { data_type?: string; object_key?: string } | null) =>
  Boolean(item && ['image', 'file', 'video'].includes(item.data_type || '') && item.object_key)

/**
 * 标注工作台：左侧数据包队列，中间多模态预览（主题+共生数据），
 * 右侧标签组面板。支持上一个/下一个与 ↑↓ 快速切换，切换前自动暂存。
 */
const AnnotationWorkbench = ({ tagGroups }: {
  tagGroups: AnnotationTagGroup[]
}) => {
  const { success: showSuccess, error: showError } = useToast()

  const [jobs, setJobs] = useState<AnnotationJob[]>([])
  const [jobId, setJobId] = useState('')
  const [bundles, setBundles] = useState<BundleListItem[]>([])
  const [index, setIndex] = useState(0)
  const [detail, setDetail] = useState<BundleDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)

  // 本地标注选择：group_id -> tag_id[]
  const [selections, setSelections] = useState<Record<string, string[]>>({})
  const dirtyRef = useRef(false)

  // 新建工作向导
  const [showWizard, setShowWizard] = useState(false)
  const [sessions, setSessions] = useState<{ id: string; mission_name?: string; mission_type?: string }[]>([])
  const [wizard, setWizard] = useState({
    name: '',
    session_id: '',
    start_time: '',
    end_time: '',
    mode: 'bundle',
    subject_text: '',
    window_sec: 300,
    group_ids: [] as string[]
  })
  const [creating, setCreating] = useState(false)

  const job = jobs.find((j) => j.id === jobId) || null
  const activeGroups: AnnotationTagGroup[] = job
    ? tagGroups.filter((g) => job.group_ids.includes(g.id))
    : []

  const loadJobs = useCallback(async (preferFirst = false) => {
    try {
      const list = await annotationService.getJobs()
      setJobs(list)
      if (preferFirst && list.length > 0 && !list.some((j) => j.id === jobId)) {
        setJobId(list[0].id)
      }
    } catch (err) {
      showError(`加载标注工作失败：${errMsg(err)}`)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    loadJobs(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!showWizard) return
    collectionSessionService.getSessions({ limit: 100 })
      .then(setSessions)
      .catch(() => setSessions([]))
  }, [showWizard])

  const loadBundles = useCallback(async (id: string) => {
    setLoading(true)
    try {
      const result = await annotationService.getBundles(id, { page: 1, page_size: 200 })
      setBundles(result.items || [])
      setIndex(0)
    } catch (err) {
      showError(`加载数据包队列失败：${errMsg(err)}`)
      setBundles([])
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (jobId) loadBundles(jobId)
  }, [jobId, loadBundles])

  // 从详情恢复本地选择
  const applyDetail = (d: BundleDetail) => {
    setDetail(d)
    const next: Record<string, string[]> = {}
    for (const a of d.annotations || []) {
      next[a.group_id] = [...(next[a.group_id] || []), a.tag_id]
    }
    setSelections(next)
    dirtyRef.current = false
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

  const saveCurrent = useCallback(async () => {
    if (!detail || !dirtyRef.current) return detail
    setSaving(true)
    try {
      const items: AnnotationGroupSelection[] = Object.entries(selections).map(
        ([group_id, tag_ids]) => ({ group_id, tag_ids })
      )
      const saved = await annotationService.saveAnnotations(detail.id, items)
      dirtyRef.current = false
      // 同步队列中的状态与计数
      setBundles((prev) =>
        prev.map((b) =>
          b.id === saved.id
            ? { ...b, status: saved.status, annotation_count: saved.annotations.length }
            : b
        )
      )
      setJobs((prev) =>
        prev.map((j) =>
          j.id === saved.job_id
            ? {
                ...j,
                progress_done: bundles.filter(
                  (b) => (b.id === saved.id ? saved.status : b.status) === 'done'
                ).length
              }
            : j
        )
      )
      return saved
    } catch (err) {
      showError(`保存标注失败：${errMsg(err)}`)
      return null
    } finally {
      setSaving(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail, selections, bundles])

  const goTo = useCallback(
    async (nextIndex: number) => {
      if (nextIndex < 0 || nextIndex >= bundles.length || nextIndex === index) return
      await saveCurrent()
      setIndex(nextIndex)
    },
    [bundles.length, index, saveCurrent]
  )

  // 键盘快速切换（输入框聚焦时不触发）
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return
      if (e.key === 'ArrowDown' || e.key === 'j') goTo(index + 1)
      if (e.key === 'ArrowUp' || e.key === 'k') goTo(index - 1)
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [goTo, index])

  const toggleTag = (group: AnnotationTagGroup, tagId: string) => {
    setSelections((prev) => {
      const current = prev[group.id] || []
      let next
      if (group.selection_mode === 'single') {
        next = current.includes(tagId) ? [] : [tagId]
      } else {
        next = current.includes(tagId) ? current.filter((t) => t !== tagId) : [...current, tagId]
      }
      return { ...prev, [group.id]: next }
    })
    dirtyRef.current = true
  }

  const handleSave = async () => {
    const saved = await saveCurrent()
    if (saved) showSuccess('标注已保存')
  }

  const handleCommit = async () => {
    if (!job) return
    await saveCurrent()
    try {
      const updated = await annotationService.updateJobStatus(job.id, 'completed')
      setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)))
      showSuccess(`工作已提交：${updated.progress_done}/${updated.progress_total} 已标注`)
    } catch (err) {
      showError(`提交失败：${errMsg(err)}`)
    }
  }

  const toggleWizardGroup = (groupId: string) => {
    setWizard((prev) => ({
      ...prev,
      group_ids: prev.group_ids.includes(groupId)
        ? prev.group_ids.filter((id) => id !== groupId)
        : [...prev.group_ids, groupId]
    }))
  }

  const handleCreateJob = async () => {
    if (!wizard.name.trim() || wizard.group_ids.length === 0) return
    setCreating(true)
    try {
      const created = await annotationService.createJob({
        name: wizard.name.trim(),
        filter_config: {
          session_ids: wizard.session_id ? [wizard.session_id] : [],
          start_time: wizard.start_time || undefined,
          end_time: wizard.end_time || undefined,
          subject_subtypes: wizard.mode === 'bundle' && wizard.subject_text
            ? wizard.subject_text.split(/[,，\s]+/).filter(Boolean)
            : []
        },
        group_ids: wizard.group_ids,
        bundle_window_sec: Number(wizard.window_sec) || 300,
        mode: wizard.mode as 'bundle' | 'single'
      })
      showSuccess(`工作已创建，数据包 ${created.queue_size} 个`)
      setShowWizard(false)
      await loadJobs()
      setJobId(created.id)
    } catch (err) {
      showError(`创建失败：${errMsg(err)}`)
    } finally {
      setCreating(false)
    }
  }

  const current = bundles[index]
  const subject = detail?.subject || current?.subject || null
  const doneCount = bundles.filter((b) => b.status === 'done').length

  const renderDataCard = (item: RawDataBrief | null | undefined, isSubject: boolean) => {
    if (!item) return null
    const isFile = isFileLike(item)
    return (
      <div className={`aw-card ${isSubject ? 'aw-card--subject' : ''}`}>
        <div className="aw-card-title">
          {item.data_subtype || item.data_type}
          {isSubject && <span className="aw-card-badge">主题</span>}
        </div>
        {isFile ? (
          <img
            className="aw-card-image"
            src={getMinioUrl(item.object_key, false)}
            alt={item.data_subtype || '主题图片'}
            onClick={() => window.open(getMinioUrl(item.object_key, false), '_blank')}
          />
        ) : (
          <div className="aw-card-value">
            {item.data_value != null && item.data_value !== ''
              ? `${item.data_value}${item.data_unit ? ` ${item.data_unit}` : ''}`
              : '—'}
            <span className="aw-card-format">{item.data_format || '值'}</span>
          </div>
        )}
        {item.capture_time && (
          <div className="aw-card-time">{new Date(item.capture_time).toLocaleString('zh-CN')}</div>
        )}
      </div>
    )
  }

  return (
    <div className="aw">
      {/* 左栏：工作选择 + 数据包队列 */}
      <aside className="aw-left">
        <div className="aw-job-picker">
          <Select
            name="job"
            value={jobId}
            onChange={(e: { target: { value: SetStateAction<string> } }) => setJobId(e.target.value)}
            options={[
              { value: '', label: jobs.length ? '选择标注工作' : '暂无标注工作' },
              ...jobs.map((j) => ({
                value: j.id,
                label: `${j.name}（${j.progress_done}/${j.progress_total}）`
              }))
            ]}
          />
          <Button variant="outline" icon={Plus} onClick={() => setShowWizard(true)}>
            新建工作
          </Button>
        </div>

        <div className="aw-queue">
          {loading ? (
            <div className="aw-queue-empty">加载中...</div>
          ) : bundles.length === 0 ? (
            <div className="aw-queue-empty">队列为空，请新建标注工作</div>
          ) : (
            bundles.map((b, i) => (
              <button
                key={b.id}
                className={`aw-queue-item ${i === index ? 'aw-queue-item--active' : ''} ${
                  b.status === 'done' ? 'aw-queue-item--done' : ''
                }`}
                onClick={() => goTo(i)}
              >
                <span className="aw-queue-name">
                  {b.subject?.data_subtype || b.subject?.data_type || '数据包'} #{i + 1}
                </span>
                <span className="aw-queue-meta">
                  {b.capture_time ? new Date(b.capture_time).toLocaleString('zh-CN') : '—'}
                </span>
                <span className={`aw-queue-state ${b.status === 'done' ? 'is-done' : ''}`}>
                  {b.status === 'done' ? `已标 ${b.annotation_count}` : '未标注'}
                </span>
              </button>
            ))
          )}
        </div>
      </aside>

      {/* 中栏：切换条 + 多模态预览 */}
      <section className="aw-center">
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

        <div className="aw-preview">
          {!current ? (
            <div className="aw-preview-empty">
              {job ? '队列中没有数据包' : '请先选择或新建标注工作'}
            </div>
          ) : (
            <>
              {subject && renderDataCard(subject, true)}
              {detail?.co_data?.length ? (
                detail.co_data.map((item) => (
                  <div key={item.id}>{renderDataCard(item, false)}</div>
                ))
              ) : (
                <div className="aw-preview-note">单维度数据：无共生数据</div>
              )}
            </>
          )}
        </div>
        <div className="aw-keyboard-hint">快捷键：↑ / ↓ 或 J / K 切换数据包，切换前自动暂存</div>
      </section>

      {/* 右栏：标签组面板 */}
      <aside className="aw-right">
        {activeGroups.length === 0 ? (
          <div className="aw-right-empty">
            该工作未启用标签组。新建工作时勾选，或在「标签组管理」中先创建。
          </div>
        ) : (
          activeGroups.map((group) => (
            <div key={group.id} className="aw-tag-group">
              <div className="aw-tag-group-title">
                <span className="label-schema-dot" style={{ background: group.color || '#22c55e' }} />
                {group.name}
                <span className="aw-tag-group-mode">
                  {group.selection_mode === 'single' ? '单选' : '多选'}
                </span>
              </div>
              <div className="aw-tag-chips">
                {group.tags
                  .filter((t) => t.enabled)
                  .map((tag) => {
                    const selected = (selections[group.id] || []).includes(tag.id)
                    return (
                      <button
                        key={tag.id}
                        className={`aw-tag-chip ${selected ? 'aw-tag-chip--active' : ''}`}
                        style={
                          selected
                            ? { background: group.color || '#22c55e', borderColor: group.color }
                            : undefined
                        }
                        onClick={() => toggleTag(group, tag.id)}
                      >
                        {tag.label}
                        {tag.hotkey && <kbd>{tag.hotkey}</kbd>}
                      </button>
                    )
                  })}
              </div>
            </div>
          ))
        )}
        {job && (
          <div className="aw-right-progress">
            进度 {job.progress_done}/{job.progress_total}
            {job.status !== 'active' && ` · 状态：${job.status === 'completed' ? '已提交' : '已归档'}`}
          </div>
        )}
      </aside>

      {/* 新建工作向导 */}
      <Modal
        isOpen={showWizard}
        onClose={() => setShowWizard(false)}
        title="新建标注工作"
        size="large"
        footer={
          <>
            <Button variant="ghost" onClick={() => setShowWizard(false)}>取消</Button>
            <Button
              variant="primary"
              onClick={handleCreateJob}
              loading={creating}
              disabled={!wizard.name.trim() || wizard.group_ids.length === 0}
            >
              创建并生成队列
            </Button>
          </>
        }
      >
        <div className="aw-wizard">
          <Input
            label="工作名称"
            value={wizard.name}
            onChange={(e) => setWizard((prev) => ({ ...prev, name: e.target.value }))}
            placeholder="如：叶片枯萎-雨天 标注"
          />
          <div className="aw-wizard-row">
            <Select
              label="采集任务"
              value={wizard.session_id}
              onChange={(e) => setWizard((prev) => ({ ...prev, session_id: e.target.value }))}
              options={[
                { value: '', label: '全部任务' },
                ...sessions.map((s) => ({
                  value: s.id,
                  label: s.mission_name || s.mission_type || '未知任务'
                }))
              ]}
            />
            <Select
              label="队列模式"
              value={wizard.mode}
              onChange={(e) => setWizard((prev) => ({ ...prev, mode: e.target.value as 'bundle' | 'single' }))}
              options={[
                { value: 'bundle', label: '多模态打包（照片+共生数据）' },
                { value: 'single', label: '单维度（每条数据一个包）' }
              ]}
            />
          </div>
          <div className="aw-wizard-row">
            <Input
              label="开始时间"
              type="datetime-local"
              value={wizard.start_time}
              onChange={(e) => setWizard((prev) => ({ ...prev, start_time: e.target.value }))}
            />
            <Input
              label="结束时间"
              type="datetime-local"
              value={wizard.end_time}
              onChange={(e) => setWizard((prev) => ({ ...prev, end_time: e.target.value }))}
            />
          </div>
          {wizard.mode === 'bundle' && (
            <div className="aw-wizard-row">
              <Input
                label="锚点子类型（逗号分隔，留空=文件类数据）"
                value={wizard.subject_text}
                onChange={(e) => setWizard((prev) => ({ ...prev, subject_text: e.target.value }))}
                placeholder="如：rgb；窗口内的其他数据将作为共生数据"
              />
              <Input
                label="聚簇时间窗（秒）"
                type="number"
                value={wizard.window_sec}
                onChange={(e) => setWizard((prev) => ({ ...prev, window_sec: Number(e.target.value) || 300 }))}
              />
            </div>
          )}
          <div className="aw-wizard-groups">
            <label>启用标签组（必选）</label>
            <div className="aw-wizard-group-list">
              {tagGroups.length === 0 ? (
                <span className="aw-wizard-hint">
                  还没有标签组，请先到「标签组管理」创建
                </span>
              ) : (
                tagGroups.map((g) => (
                  <label key={g.id} className="aw-wizard-group-item">
                    <input
                      type="checkbox"
                      checked={wizard.group_ids.includes(g.id)}
                      onChange={() => toggleWizardGroup(g.id)}
                    />
                    <span
                      className="label-schema-dot"
                      style={{ background: g.color || '#22c55e' }}
                    />
                    {g.name}
                    <span className="aw-wizard-group-meta">
                      {g.tags.length} 个标签 · {g.selection_mode === 'single' ? '单选' : '多选'}
                    </span>
                  </label>
                ))
              )}
            </div>
          </div>
        </div>
      </Modal>
    </div>
  )
}

export default AnnotationWorkbench
