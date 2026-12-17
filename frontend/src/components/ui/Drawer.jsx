import { useEffect } from 'react'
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
}) => {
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
