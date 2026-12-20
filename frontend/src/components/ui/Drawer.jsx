import { useEffect, useRef } from 'react'
import { Copy, X } from 'lucide-react'
import './Drawer.css'

const Drawer = ({
  isOpen,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width = 480,
  /** 鼠标进入抽屉区域后，首次离开即收回（用于悬停预览类交互） */
  closeOnMouseLeave = false,
}) => {
  // 是否已有鼠标进入过抽屉：只有进入过，离开才触发收回（"首次离开"语义）
  const mouseEnteredRef = useRef(false)

  useEffect(() => {
    if (isOpen) mouseEnteredRef.current = false
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return undefined

    const handleEscape = (event) => {
      if (event.key === 'Escape') onClose()
    }
    const previousOverflow = document.body.style.overflow

    document.addEventListener('keydown', handleEscape)
    document.body.style.overflow = 'hidden'

    return () => {
      document.removeEventListener('keydown', handleEscape)
      document.body.style.overflow = previousOverflow
    }
  }, [isOpen, onClose])

  if (!isOpen) return null

  const handlePanelMouseEnter = () => {
    mouseEnteredRef.current = true
  }

  const handlePanelMouseLeave = () => {
    if (closeOnMouseLeave && mouseEnteredRef.current) onClose()
  }

  return (
    <div
      className="drawer-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <aside
        className="drawer-panel"
        style={{ maxWidth: width }}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : undefined}
        onMouseEnter={handlePanelMouseEnter}
        onMouseLeave={handlePanelMouseLeave}
      >
        <div className="drawer-header">
          <div className="drawer-heading">
            <h3 className="drawer-title">{title}</h3>
            {subtitle && <p className="drawer-subtitle">{subtitle}</p>}
          </div>
          <button type="button" className="drawer-close" onClick={onClose} aria-label="关闭抽屉">
            <X size={18} />
          </button>
        </div>
        <div className="drawer-body">{children}</div>
        {footer && <div className="drawer-footer">{footer}</div>}
      </aside>
    </div>
  )
}

export const DrawerSection = ({ title, children }) => (
  <section className="drawer-section">
    <h4 className="drawer-section-title">{title}</h4>
    {children}
  </section>
)

export const DrawerField = ({
  label,
  value,
  copyable = false,
  emptyText = '-',
  onCopied,
  onCopyError,
}) => {
  const isEmpty = value === null || value === undefined || value === ''
  const text = isEmpty ? emptyText : String(value)

  const handleCopy = async () => {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard unavailable')
      }
      await navigator.clipboard.writeText(text)
      onCopied?.()
    } catch (error) {
      onCopyError?.(error)
    }
  }

  return (
    <div className={`drawer-field ${copyable ? 'is-copyable' : ''}`.trim()}>
      <span className="drawer-field-label">{label}</span>
      <span className={`drawer-field-value ${isEmpty ? 'is-empty' : ''}`.trim()}>{text}</span>
      {copyable && !isEmpty && (
        <button
          type="button"
          className="drawer-field-copy"
          onClick={handleCopy}
          title="复制"
          aria-label={`复制${label}`}
        >
          <Copy size={14} />
        </button>
      )}
    </div>
  )
}

export default Drawer
