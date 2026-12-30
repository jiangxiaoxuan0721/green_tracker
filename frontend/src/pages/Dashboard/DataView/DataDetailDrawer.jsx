import { useEffect, useState } from 'react'
import { AlertCircle, Loader2, Tag as TagIcon } from 'lucide-react'
import { Drawer, DrawerField, DrawerSection } from '@/components/ui'
import ImageThumbnail from '@/components/ui/ImageThumbnail'
import { DATA_SUBTYPE_LABELS } from '@/config/dataSubtypes'
import { rawDataService } from '@/services/rawDataService'
import './DataDetailDrawer.css'

// 无颜色标签使用的中性色（与表格列保持一致）
export const NEUTRAL_TAG_COLOR = '#6b7280'

// 数据大类的中文名
const DATA_TYPE_LABELS = {
  environmental: '环境数据',
  soil: '土壤数据',
  file: '文件数据',
  image: '图像',
  video: '视频',
  spectral: '光谱数据',
  multispectral: '多光谱数据',
  thermal: '热成像数据'
}

const formatDate = (timestamp) => {
  if (!timestamp) return '未记录采集时间'
  const date = new Date(timestamp)
  return Number.isNaN(date.getTime()) ? String(timestamp) : date.toLocaleString('zh-CN')
}

/** 标签徽章：背景为标签颜色 15% 透明度，文字为标签颜色；无颜色时用中性色 */
export const TagBadge = ({ tag }) => {
  const text = tag?.tag_category ? `${tag.tag_category}:${tag.tag_value}` : (tag?.tag_value || '')
  const color = tag?.color || NEUTRAL_TAG_COLOR
  return (
    <span
      className="ddd-tag-badge"
      style={{ color, backgroundColor: `${color}26` }}
      title={text}
    >
      {text}
    </span>
  )
}

/**
 * 数据详情抽屉：展示基本信息、图片或数值以及全部标签
 *
 * @param {string} rawDataId - 当前行数据 id，为空时抽屉不渲染
 */
const DataDetailDrawer = ({ isOpen, onClose, rawDataId }) => {
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!isOpen || !rawDataId) {
      setDetail(null)
      setError('')
      return undefined
    }

    let cancelled = false
    setLoading(true)
    setError('')
    setDetail(null)

    const loadDetail = async () => {
      try {
        const response = await rawDataService.getRawDataDetail(rawDataId)
        if (cancelled) return
        setDetail(response?.data || null)
      } catch (err) {
        if (cancelled) return
        console.error('获取数据详情失败:', err)
        setError(err?.response?.data?.detail || err?.message || '请稍后再试')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    loadDetail()
    return () => { cancelled = true }
  }, [isOpen, rawDataId])

  const isFileRecord = (record) =>
    record?.data_type === 'image' || record?.data_type === 'file' || record?.data_type === 'video'

  const tags = detail?.tags || []

  const renderContent = () => {
    if (loading) {
      return (
        <div className="ddd-state">
          <Loader2 size={18} className="ddd-spinner" />
          <span>正在加载数据详情...</span>
        </div>
      )
    }

    if (error) {
      return (
        <div className="ddd-state is-error">
          <AlertCircle size={18} />
          <span>加载失败：{error}</span>
        </div>
      )
    }

    if (!detail) {
      return <div className="ddd-state">未找到该条数据</div>
    }

    return (
      <>
        <DrawerSection title="基本信息">
          <DrawerField label="采集时间" value={formatDate(detail.capture_time)} />
          <DrawerField label="任务" value={detail.session?.mission_name || detail.session?.mission_type} emptyText="未知任务" />
          <DrawerField label="数据类型" value={DATA_TYPE_LABELS[detail.data_type] || detail.data_type} />
          <DrawerField label="子类型" value={DATA_SUBTYPE_LABELS[detail.data_subtype] || detail.data_subtype} />
          <DrawerField label="数据格式" value={detail.data_format} emptyText="未记录格式" />
          <DrawerField
            label="质量评分"
            value={detail.quality_score ? `${(detail.quality_score * 100).toFixed(1)}%` : null}
            emptyText="未评分"
          />
          <DrawerField label="数据 ID" value={detail.id} copyable />
        </DrawerSection>

        <DrawerSection title="数据内容">
          {isFileRecord(detail) ? (
            <ImageThumbnail record={detail} />
          ) : (
            <DrawerField
              label="数值"
              value={detail.data_value != null && detail.data_value !== '' ? `${detail.data_value}${detail.data_unit || ''}` : null}
              emptyText="未记录数值"
            />
          )}
        </DrawerSection>

        <DrawerSection title="标签">
          {tags.length === 0 ? (
            <div className="ddd-state ddd-state-inline">
              <TagIcon size={16} />
              <span>该数据暂无标签</span>
            </div>
          ) : (
            <ul className="ddd-tag-list">
              {tags.map(tag => (
                <li key={tag.id} className="ddd-tag-item">
                  <TagBadge tag={tag} />
                </li>
              ))}
            </ul>
          )}
        </DrawerSection>
      </>
    )
  }

  return (
    <Drawer
      isOpen={Boolean(isOpen && rawDataId)}
      onClose={onClose}
      title="数据详情"
      subtitle={rawDataId}
      width={520}
    >
      {renderContent()}
    </Drawer>
  )
}

export default DataDetailDrawer
