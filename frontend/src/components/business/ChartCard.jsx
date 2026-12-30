import { Card } from '@/components/ui'
import { Maximize2 } from 'lucide-react'
import './ChartCard.css'

/**
 * 通用图表卡片外壳
 *
 * 统一承载：标题 / 说明文字 / 右侧操作区 / 加载态 / 空态 / 内容区。
 * 传入 onExpand 后整张卡片可点击（含键盘 Enter / 空格）以放大查看。
 *
 * @param {string} title - 卡片标题
 * @param {string} description - 标题下方的说明文字
 * @param {string} unit - 标题右侧的单位徽标（如 °C、条）
 * @param {React.ReactNode} extra - 右侧操作区（下拉、按钮等），内部点击不会触发放大
 * @param {boolean} loading - 加载中：内容区替换为加载提示
 * @param {boolean} empty - 空态：内容区替换为 emptyText
 * @param {string} emptyText - 空态文案
 * @param {number} span - 在 4 列网格中占的列数（1 ~ 4）
 * @param {() => void} onExpand - 放大查看回调；不传则卡片不可点击
 * @param {string} className - 追加到外壳上的类名
 */
const ChartCard = ({
  title,
  description,
  unit,
  extra = null,
  loading = false,
  empty = false,
  emptyText = '暂无数据',
  span = 1,
  onExpand,
  className = '',
  children
}) => {
  const showEmpty = !loading && empty

  const handleKeyDown = (e) => {
    if (!onExpand) return
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      onExpand()
    }
  }

  return (
    <div
      className={[
        'chart-card-shell',
        `chart-card-span-${span}`,
        onExpand ? 'is-expandable' : '',
        className
      ].filter(Boolean).join(' ')}
      role={onExpand ? 'button' : undefined}
      tabIndex={onExpand ? 0 : undefined}
      aria-label={onExpand ? `放大查看${title}` : undefined}
      onClick={onExpand}
      onKeyDown={handleKeyDown}
    >
      <Card className={`chart-card ${loading ? 'is-loading' : ''}`}>
        <div className="chart-card-header">
          <div className="chart-card-heading">
            <h3>{title}</h3>
            {description && <p className="chart-card-desc">{description}</p>}
          </div>
          {unit && <span className="chart-card-unit">{unit}</span>}
          {extra && (
            <div className="chart-card-extra" onClick={(e) => e.stopPropagation()}>
              {extra}
            </div>
          )}
          {onExpand && <Maximize2 size={12} className="chart-card-expand-icon" aria-hidden="true" />}
        </div>
        <div className="chart-container">
          {loading ? (
            <div className="chart-card-loading">
              <span className="chart-card-spinner" aria-hidden="true"></span>
              <span>加载中...</span>
            </div>
          ) : showEmpty ? (
            <div className="chart-card-empty-state">
              <p>{emptyText}</p>
            </div>
          ) : children}
        </div>
      </Card>
    </div>
  )
}

export default ChartCard
