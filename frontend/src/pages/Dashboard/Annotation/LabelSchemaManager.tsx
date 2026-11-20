import { useState, useEffect } from 'react'
import { Plus, Trash2, Palette } from 'lucide-react'
import { Button, Input, Select, Modal } from '@/components/ui'
import annotationService, { type AnnotationTagGroup } from '@/services/annotationService'
import useToast from '@/hooks/useToast'

const GROUP_COLORS = ['#22c55e', '#3b82f6', '#f59e0b', '#ef4444', '#8b5cf6', '#06b6d4']

/**
 * 标签组管理：新建/编辑标签组（名称、主题色、适用子类型、单选/多选），
 * 组下新建/删除标签。被标注引用的标签删除时自动转为停用。
 */
const LabelSchemaManager = ({ onGroupsChanged }) => {
  const { success: showSuccess, error: showError } = useToast()
  const [groups, setGroups] = useState<AnnotationTagGroup[]>([])
  const [loading, setLoading] = useState(false)

  // 新建组表单
  const [showGroupModal, setShowGroupModal] = useState(false)
  const [groupForm, setGroupForm] = useState({
    name: '',
    color: GROUP_COLORS[0],
    selection_mode: 'single',
    scope_text: ''
  })
  const [savingGroup, setSavingGroup] = useState(false)

  // 组内新建标签
  const [tagDrafts, setTagDrafts] = useState<Record<string, string>>({})

  const loadGroups = async () => {
    setLoading(true)
    try {
      setGroups(await annotationService.getTagGroups())
      onGroupsChanged?.()
    } catch (err) {
      showError(`加载标签组失败：${err?.message || '请稍后再试'}`)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadGroups()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleCreateGroup = async () => {
    if (!groupForm.name.trim()) return
    setSavingGroup(true)
    try {
      const scope = groupForm.scope_text
        .split(/[,，\s]+/)
        .map((s) => s.trim())
        .filter(Boolean)
      await annotationService.createTagGroup({
        name: groupForm.name.trim(),
        color: groupForm.color,
        selection_mode: groupForm.selection_mode,
        scope_subtypes: scope
      })
      showSuccess('标签组已创建')
      setShowGroupModal(false)
      setGroupForm({ name: '', color: GROUP_COLORS[0], selection_mode: 'single', scope_text: '' })
      loadGroups()
    } catch (err) {
      showError(`创建失败：${err?.message || '请稍后再试'}`)
    } finally {
      setSavingGroup(false)
    }
  }

  const handleAddTag = async (groupId: string) => {
    const label = (tagDrafts[groupId] || '').trim()
    if (!label) return
    try {
      const group = groups.find((g) => g.id === groupId)
      const nextOrder = group ? group.tags.length : 0
      await annotationService.createTag({ group_id: groupId, label, sort_order: nextOrder })
      setTagDrafts((prev) => ({ ...prev, [groupId]: '' }))
      loadGroups()
    } catch (err) {
      showError(`添加标签失败：${err?.message || '请稍后再试'}`)
    }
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
      showError(`删除失败：${err?.message || '请稍后再试'}`)
    }
  }

  const handleDeleteGroup = async (groupId: string, name: string) => {
    if (!window.confirm(`删除标签组「${name}」将同时删除组下所有标签与相关标注，确定？`)) return
    try {
      await annotationService.deleteTagGroup(groupId)
      showSuccess('标签组已删除')
      loadGroups()
    } catch (err) {
      showError(`删除失败：${err?.message || '请稍后再试'}`)
    }
  }

  return (
    <div className="label-schema">
      <div className="label-schema-toolbar">
        <Button
          variant="primary"
          icon={Plus}
          onClick={() => setShowGroupModal(true)}
        >
          新建标签组
        </Button>
        <span className="label-schema-hint">
          例如：温度标签组（过高/高/中/低/过低，单选）、叶绿素荧光组（特征明显/一般/不明显，多选）
        </span>
      </div>

      {loading ? (
        <div className="label-schema-loading">加载中...</div>
      ) : groups.length === 0 ? (
        <div className="label-schema-empty">
          还没有标签组。先创建标签组，再在组下添加标签，之后就能在标注工作里启用它们。
        </div>
      ) : (
        <div className="label-schema-list">
          {groups.map((group) => (
            <div key={group.id} className="label-schema-group">
              <div className="label-schema-group-header">
                <span className="label-schema-dot" style={{ background: group.color || '#22c55e' }} />
                <h4>{group.name}</h4>
                <span className="label-schema-meta">
                  {group.selection_mode === 'single' ? '单选' : '多选'}
                  {group.scope_subtypes.length > 0 && ` · 适用: ${group.scope_subtypes.join(', ')}`}
                </span>
                <button
                  className="label-schema-remove"
                  onClick={() => handleDeleteGroup(group.id, group.name)}
                  aria-label="删除标签组"
                >
                  <Trash2 size={14} />
                </button>
              </div>
              <div className="label-schema-tags">
                {group.tags.map((tag) => (
                  <span
                    key={tag.id}
                    className={`label-schema-tag ${tag.enabled ? '' : 'label-schema-tag--disabled'}`}
                    style={tag.color ? { borderColor: tag.color, color: tag.color } : undefined}
                  >
                    {tag.label}
                    <button onClick={() => handleDeleteTag(tag.id)} aria-label={`删除标签 ${tag.label}`}>
                      ×
                    </button>
                  </span>
                ))}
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
        title="新建标签组"
        size="small"
        footer={
          <>
            <Button variant="ghost" onClick={() => setShowGroupModal(false)}>取消</Button>
            <Button
              variant="primary"
              onClick={handleCreateGroup}
              loading={savingGroup}
              disabled={!groupForm.name.trim()}
            >
              创建
            </Button>
          </>
        }
      >
        <div className="label-schema-form">
          <Input
            label="组名称"
            value={groupForm.name}
            onChange={(e) => setGroupForm((prev) => ({ ...prev, name: e.target.value }))}
            placeholder="如：温度标签组"
          />
          <Select
            label="选择模式"
            value={groupForm.selection_mode}
            onChange={(e) => setGroupForm((prev) => ({ ...prev, selection_mode: e.target.value }))}
            options={[
              { value: 'single', label: '单选（互斥，如过高/高/中/低/过低）' },
              { value: 'multi', label: '多选（如特征明显/特征一般/特征不明显）' }
            ]}
          />
          <Input
            label="适用的数据子类型（可选，逗号分隔）"
            value={groupForm.scope_text}
            onChange={(e) => setGroupForm((prev) => ({ ...prev, scope_text: e.target.value }))}
            placeholder="如：temperature, temperature_soil；留空表示全部"
          />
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
            </div>
          </div>
        </div>
      </Modal>
    </div>
  )
}

export default LabelSchemaManager
