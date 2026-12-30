import { useState, useEffect, useRef, Fragment, type DragEvent } from 'react'
import { Plus, Trash2, Palette, ChevronDown, Pencil } from 'lucide-react'
import { Button, Input, Modal, Badge } from '@/components/ui'
import { DATA_SUBTYPE_GROUPS, DATA_SUBTYPE_LABELS } from '@/config/dataSubtypes'
import annotationService, { errMsg, type AnnotationTagGroup } from '@/services/annotationService'
import useToast from '@/hooks/useToast'

// 预设主题色：兼顾色盲友好与语义（健康/信息/警告/危险/品种区分）
const GROUP_COLORS = [
  '#22c55e', '#16a34a', '#3b82f6', '#06b6d4', '#f59e0b',
  '#ef4444', '#ec4899', '#8b5cf6', '#6366f1', '#64748b'
]

/**
 * 标签组管理：新建/编辑标签组（名称、主题色、单选/多选、适用子类型），
 * 组下新建/删除标签与拖拽排序。被引用的标签删除时自动转为停用。
 * 传入 groups 时由父级下发数据（嵌入右栏使用），不传时自行加载。
 */
const LabelSchemaManager = ({
  groups,
  embedded = false,
  onGroupsChanged
}: {
  groups?: AnnotationTagGroup[];
  /** 嵌入右栏时的紧凑模式：不显示长说明文字 */
  embedded?: boolean;
  onGroupsChanged?: () => void;
}) => {
  const { success: showSuccess, error: showError } = useToast()
  const controlled = groups !== undefined
  const [ownGroups, setOwnGroups] = useState<AnnotationTagGroup[]>([])
  const [loading, setLoading] = useState(false)
  const data = controlled ? groups : ownGroups

  // 新建/编辑组表单（editingGroupId 为 null 表示新建）
  const [showGroupModal, setShowGroupModal] = useState(false)
  const [editingGroupId, setEditingGroupId] = useState<string | null>(null)
  const [groupForm, setGroupForm] = useState({
    name: '',
    color: GROUP_COLORS[0],
    scope_subtypes: [] as string[],
    selection_mode: 'single' as 'single' | 'multi'
  })
  const [savingGroup, setSavingGroup] = useState(false)

  const openCreateGroup = () => {
    setEditingGroupId(null)
    setGroupForm({ name: '', color: GROUP_COLORS[0], scope_subtypes: [], selection_mode: 'single' })
    setShowGroupModal(true)
  }

  const openEditGroup = (group: AnnotationTagGroup) => {
    setEditingGroupId(group.id)
    setGroupForm({
      name: group.name,
      color: group.color || GROUP_COLORS[0],
      scope_subtypes: [...group.scope_subtypes],
      selection_mode: group.selection_mode === 'multi' ? 'multi' : 'single'
    })
    setShowGroupModal(true)
  }

  // 子类型多选下拉
  const [scopeOpen, setScopeOpen] = useState(false)
  const scopeRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!scopeOpen) return
    const onDocClick = (e: MouseEvent) => {
      if (scopeRef.current && !scopeRef.current.contains(e.target as Node)) {
        setScopeOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [scopeOpen])

  const toggleScopeSubtype = (value: string) => {
    setGroupForm((prev) => ({
      ...prev,
      scope_subtypes: prev.scope_subtypes.includes(value)
        ? prev.scope_subtypes.filter((v) => v !== value)
        : [...prev.scope_subtypes, value]
    }))
  }

  // 组内新建标签
  const [tagDrafts, setTagDrafts] = useState<Record<string, string>>({})

  const loadGroups = async () => {
    if (controlled) {
      // 数据由父级下发：只通知父级刷新
      onGroupsChanged?.()
      return
    }
    setLoading(true)
    try {
      setOwnGroups(await annotationService.getTagGroups())
      onGroupsChanged?.()
    } catch (err) {
      showError(`加载标签组失败：${errMsg(err)}`)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadGroups()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleSaveGroup = async () => {
    if (!groupForm.name.trim()) return
    setSavingGroup(true)
    try {
      const payload = {
        name: groupForm.name.trim(),
        color: groupForm.color,
        scope_subtypes: groupForm.scope_subtypes,
        selection_mode: groupForm.selection_mode
      }
      if (editingGroupId) {
        await annotationService.updateTagGroup(editingGroupId, payload)
        showSuccess('标签组已更新')
      } else {
        await annotationService.createTagGroup(payload)
        showSuccess('标签组已创建')
      }
      setShowGroupModal(false)
      setEditingGroupId(null)
      setGroupForm({ name: '', color: GROUP_COLORS[0], scope_subtypes: [], selection_mode: 'single' })
      loadGroups()
    } catch (err) {
      showError(`保存失败：${errMsg(err)}`)
    } finally {
      setSavingGroup(false)
    }
  }

  const handleAddTag = async (groupId: string) => {
    const label = (tagDrafts[groupId] || '').trim()
    if (!label) return
    try {
      // 不传 sort_order：后端自动追加到组尾（步长 10）
      await annotationService.createTag({ group_id: groupId, label })
      setTagDrafts((prev) => ({ ...prev, [groupId]: '' }))
      loadGroups()
    } catch (err) {
      showError(`添加标签失败：${errMsg(err)}`)
    }
  }

  // ============ 标签拖拽排序 ============
  const dragTagId = useRef<string | null>(null)
  const [draggingId, setDraggingId] = useState<string | null>(null)
  // 拖拽悬停时计算的插入位置：{ 组ID, 插入下标（0..tags.length） }
  const [dropTarget, setDropTarget] = useState<{ groupId: string; insertAt: number } | null>(null)

  // 展示顺序即时更新，并把 sort_order 物理写入数据库；失败回滚
  const commitOrder = async (groupId: string, reordered: AnnotationTagGroup['tags']) => {
    const snapshot = data
    if (!controlled) {
      setOwnGroups((prev) => prev.map((g) => (g.id === groupId ? { ...g, tags: reordered } : g)))
    }
    try {
      await annotationService.reorderTags(groupId, reordered.map((t) => t.id))
      // 通知父级刷新，工作台右栏也按新顺序展示
      onGroupsChanged?.()
    } catch (err) {
      if (!controlled) setOwnGroups(snapshot)
      showError(`排序失败：${errMsg(err)}`)
    }
  }

  const handleDragStart = (e: DragEvent<HTMLSpanElement>, tagId: string) => {
    dragTagId.current = tagId
    setDraggingId(tagId)
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', tagId)
  }

  const handleDragOver = (e: DragEvent<HTMLSpanElement>, groupId: string, index: number) => {
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
    // 鼠标位于 chip 左半边 → 插到它前面，右半边 → 插到它后面
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
    const before = e.clientX < rect.left + rect.width / 2
    setDropTarget({ groupId, insertAt: before ? index : index + 1 })
  }

  const handleDrop = (groupId: string) => {
    const group = data.find((g) => g.id === groupId)
    const tagId = dragTagId.current
    dragTagId.current = null
    setDraggingId(null)
    setDropTarget(null)
    if (!group || !tagId || !dropTarget || dropTarget.groupId !== groupId) return
    const from = group.tags.findIndex((t) => t.id === tagId)
    // 原位（含紧邻自身两侧）不提交
    if (from === dropTarget.insertAt || from + 1 === dropTarget.insertAt) return
    const reordered = [...group.tags]
    const [moved] = reordered.splice(from, 1)
    const insertAt = from < dropTarget.insertAt ? dropTarget.insertAt - 1 : dropTarget.insertAt
    reordered.splice(insertAt, 0, moved)
    commitOrder(groupId, reordered)
  }

  const handleDragEnd = () => {
    dragTagId.current = null
    setDraggingId(null)
    setDropTarget(null)
  }

  const handleDeleteTag = async (tagId: string) => {
    try {
      const result = await annotationService.deleteTag(tagId)
      if (result?.deactivated) {
        showSuccess(result.reason || '标签已被引用，已停用')
      } else {
        showSuccess('标签已删除')
      }
      loadGroups()
    } catch (err) {
      showError(`删除失败：${errMsg(err)}`)
    }
  }

  const handleDeleteGroup = async (groupId: string, name: string) => {
    if (!window.confirm(`删除标签组「${name}」将同时删除组下所有标签与相关标注，确定？`)) return
    try {
      await annotationService.deleteTagGroup(groupId)
      showSuccess('标签组已删除')
      loadGroups()
    } catch (err) {
      showError(`删除失败：${errMsg(err)}`)
    }
  }

  return (
    <div className={`label-schema ${embedded ? 'label-schema--embedded' : ''}`}>
      <div className="label-schema-toolbar">
        <Button
          variant={embedded ? 'outline' : 'primary'}
          icon={Plus}
          onClick={openCreateGroup}
        >
          新建标签组
        </Button>
        {!embedded && (
          <span className="label-schema-hint">
            例如：温度标签组（过高/高/中/低/过低）、叶绿素荧光组（特征明显/一般/不明显）——组内标签互相排斥
          </span>
        )}
      </div>

      {loading ? (
        <div className="label-schema-loading">加载中...</div>
      ) : data.length === 0 ? (
        <div className="label-schema-empty">
          还没有标签组。先创建标签组，再在组下添加标签，之后就能在标注工作里启用它们。
        </div>
      ) : (
        <div className="label-schema-list">
          {data.map((group) => (
            <div key={group.id} className="label-schema-group">
              <div className="label-schema-group-header">
                <span className="label-schema-dot" style={{ background: group.color || '#22c55e' }} />
                <h4>{group.name}</h4>
                <span className="label-schema-meta">
                  {group.selection_mode === 'multi' ? '多选' : '单选'}
                  {group.scope_subtypes.length > 0 &&
                    ` · 适用: ${group.scope_subtypes.map((v) => DATA_SUBTYPE_LABELS[v] || v).join('、')}`}
                </span>
                <span className="label-schema-actions">
                  <button
                    className="label-schema-edit"
                    onClick={() => openEditGroup(group)}
                    aria-label={`编辑标签组 ${group.name}`}
                    title="编辑（名称/主题色/生效范围）"
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    className="label-schema-remove"
                    onClick={() => handleDeleteGroup(group.id, group.name)}
                    aria-label={`删除标签组 ${group.name}`}
                    title="删除标签组"
                  >
                    <Trash2 size={14} />
                  </button>
                </span>
              </div>
              <div className="label-schema-tags">
                {group.tags.map((tag, index) => (
                  <Fragment key={tag.id}>
                    {/* 拖拽插入位置指示线 */}
                    {dropTarget?.groupId === group.id && dropTarget.insertAt === index && (
                      <span className="label-schema-drop-line" />
                    )}
                    <span
                      className={`label-schema-tag-wrap ${draggingId === tag.id ? 'label-schema-tag-wrap--dragging' : ''}`}
                      title={`顺序 ${index + 1} / ${group.tags.length}，可拖拽调整`}
                      draggable
                      onDragStart={(e) => handleDragStart(e, tag.id)}
                      onDragOver={(e) => handleDragOver(e, group.id, index)}
                      onDrop={(e) => {
                        e.preventDefault()
                        handleDrop(group.id)
                      }}
                      onDragEnd={handleDragEnd}
                    >
                      <Badge
                        size="small"
                        className="label-schema-badge"
                        variant="default"
                      >
                        <span
                          className={`label-schema-badge-text ${tag.enabled ? '' : 'label-schema-tag--disabled'}`}
                          style={
                            tag.color
                              ? { background: `${tag.color}26`, color: tag.color }
                              : undefined
                          }
                        >
                          {tag.label}
                          <button
                            type="button"
                            className="label-schema-tag-remove"
                            onClick={() => handleDeleteTag(tag.id)}
                            aria-label={`删除标签 ${tag.label}`}
                          >
                            ×
                          </button>
                        </span>
                      </Badge>
                    </span>
                  </Fragment>
                ))}
                {dropTarget?.groupId === group.id && dropTarget.insertAt === group.tags.length && (
                  <span className="label-schema-drop-line" />
                )}
                <div className="label-schema-tag-add">
                  <input
                    value={tagDrafts[group.id] || ''}
                    placeholder="新标签"
                    onChange={(e) =>
                      setTagDrafts((prev) => ({ ...prev, [group.id]: e.target.value }))
                    }
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleAddTag(group.id)
                    }}
                  />
                  <button onClick={() => handleAddTag(group.id)} aria-label="添加标签">
                    <Plus size={12} />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        isOpen={showGroupModal}
        onClose={() => setShowGroupModal(false)}
        title={editingGroupId ? '编辑标签组' : '新建标签组'}
        size="small"
        footer={
          <>
            <Button variant="ghost" onClick={() => setShowGroupModal(false)}>取消</Button>
            <Button
              variant="primary"
              onClick={handleSaveGroup}
              loading={savingGroup}
              disabled={!groupForm.name.trim()}
            >
              {editingGroupId ? '保存' : '创建'}
            </Button>
          </>
        }
      >
        <div className="label-schema-form">
          <Input
            label="组名称"
            value={groupForm.name}
            onChange={(e: { target: { value: any } }) => setGroupForm((prev) => ({ ...prev, name: e.target.value }))}
            placeholder="如：温度标签组"
          />
          <div className="label-schema-form-row">
            <label>组内标签的选择方式</label>
            <div className="label-schema-mode">
              <button
                type="button"
                className={`label-schema-mode-btn ${groupForm.selection_mode === 'single' ? 'label-schema-mode-btn--active' : ''}`}
                onClick={() => setGroupForm((prev) => ({ ...prev, selection_mode: 'single' }))}
              >
                单选（互斥）
              </button>
              <button
                type="button"
                className={`label-schema-mode-btn ${groupForm.selection_mode === 'multi' ? 'label-schema-mode-btn--active' : ''}`}
                onClick={() => setGroupForm((prev) => ({ ...prev, selection_mode: 'multi' }))}
              >
                多选（可叠加）
              </button>
            </div>
          </div>
          <div className="label-schema-multiselect" ref={scopeRef}>
            <label>适用的数据子类型（可多选，留空表示全部）</label>
            <button
              type="button"
              className="label-schema-multiselect-trigger"
              onClick={() => setScopeOpen((v) => !v)}
            >
              <span className="label-schema-multiselect-value">
                {groupForm.scope_subtypes.length === 0
                  ? '全部子类型（不限）'
                  : groupForm.scope_subtypes.map((v) => DATA_SUBTYPE_LABELS[v] || v).join('、')}
              </span>
              <ChevronDown size={14} />
            </button>
            {scopeOpen && (
              <div className="label-schema-multiselect-menu">
                {DATA_SUBTYPE_GROUPS.map((group) => (
                  <div key={group.type} className="label-schema-multiselect-group">
                    <div className="label-schema-multiselect-group-label">{group.label}</div>
                    {group.subtypes.map((opt) => (
                      <label key={opt.value} className="label-schema-multiselect-option">
                        <input
                          type="checkbox"
                          checked={groupForm.scope_subtypes.includes(opt.value)}
                          onChange={() => toggleScopeSubtype(opt.value)}
                        />
                        {opt.label}
                      </label>
                    ))}
                  </div>
                ))}
                <div className="label-schema-multiselect-footer">
                  <button
                    type="button"
                    className="label-schema-multiselect-clear"
                    onClick={() => setGroupForm((prev) => ({ ...prev, scope_subtypes: [] }))}
                  >
                    清空（不限子类型）
                  </button>
                </div>
              </div>
            )}
          </div>
          <div className="label-schema-form-colors">
            <label>主题色</label>
            <div className="label-schema-color-row">
              {GROUP_COLORS.map((color) => (
                <button
                  key={color}
                  type="button"
                  className={`label-schema-color ${groupForm.color === color ? 'label-schema-color--active' : ''}`}
                  style={{ background: color }}
                  onClick={() => setGroupForm((prev) => ({ ...prev, color }))}
                  aria-label={`选择颜色 ${color}`}
                >
                  {groupForm.color === color && <Palette size={12} color="#fff" />}
                </button>
              ))}
              {/* 自定义取色板：当前颜色不在预设中时高亮 */}
              <label
                className={`label-schema-color-picker ${!GROUP_COLORS.includes(groupForm.color) ? 'label-schema-color--active' : ''}`}
                title="自定义颜色"
                style={{ background: GROUP_COLORS.includes(groupForm.color) ? undefined : groupForm.color }}
              >
                <Palette size={12} color={GROUP_COLORS.includes(groupForm.color) ? 'currentColor' : '#fff'} />
                <input
                  type="color"
                  value={groupForm.color}
                  onChange={(e) => setGroupForm((prev) => ({ ...prev, color: e.target.value }))}
                />
              </label>
            </div>
          </div>
        </div>
      </Modal>
    </div>
  )
}

export default LabelSchemaManager
