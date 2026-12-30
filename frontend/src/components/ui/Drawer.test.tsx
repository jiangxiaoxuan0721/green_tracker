import { render, screen, fireEvent } from '@testing-library/react'
import { Drawer } from '@/components/ui'

describe('<Drawer />', () => {
  const setup = (props = {}) => {
    const onClose = vi.fn()
    const utils = render(
      <Drawer isOpen onClose={onClose} title="算法详情" {...props}>
        <p>抽屉内容</p>
      </Drawer>,
    )
    const panel = utils.getByRole('dialog')
    const overlay = utils.container.querySelector('.drawer-overlay') as HTMLElement
    return { onClose, panel, overlay, ...utils }
  }

  it('renders title and content when open', () => {
    setup()
    expect(screen.getByText('算法详情')).toBeInTheDocument()
    expect(screen.getByText('抽屉内容')).toBeInTheDocument()
  })

  it('closes on overlay mousedown (点击抽屉外收回)', () => {
    const { onClose, overlay } = setup()
    fireEvent.mouseDown(overlay)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('does not close when mousedown originates inside the panel', () => {
    const { onClose, panel } = setup()
    fireEvent.mouseDown(panel)
    expect(onClose).not.toHaveBeenCalled()
  })

  it('closes on Escape key', () => {
    const { onClose } = setup()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('closeOnMouseLeave: first mouseleave after entering closes the drawer', () => {
    const { onClose, panel } = setup({ closeOnMouseLeave: true })
    // 未进入过就离开：不收回
    fireEvent.mouseLeave(panel)
    expect(onClose).not.toHaveBeenCalled()
    // 进入后首次离开：收回
    fireEvent.mouseEnter(panel)
    fireEvent.mouseLeave(panel)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('without closeOnMouseLeave, mouseleave does not close', () => {
    const { onClose, panel } = setup()
    fireEvent.mouseEnter(panel)
    fireEvent.mouseLeave(panel)
    expect(onClose).not.toHaveBeenCalled()
  })
})
