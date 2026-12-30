import { render, screen, fireEvent } from '@testing-library/react'
import axios from 'axios'
import { useDeployTasksStore } from '@/store/useDeployTasksStore'
import { DeployTasksFab } from './DeployTasksFab'

beforeEach(() => {
  useDeployTasksStore.setState({ tasks: {}, collapsed: false })
})

describe('<DeployTasksFab />', () => {
  it('renders nothing when no tasks', () => {
    const { container } = render(<DeployTasksFab />)
    expect(container.firstChild).toBeNull()
  })

  it('shows task name when present', () => {
    useDeployTasksStore.setState({
      tasks: {
        t1: {
          taskId: 't1',
          algorithmId: 1,
          algorithmName: '我的算法',
          status: 'running',
          logLines: [],
          startedAt: Date.now(),
        } as any,
      },
      collapsed: false,
    })
    render(<DeployTasksFab />)
    expect(screen.getByText('我的算法')).toBeInTheDocument()
  })

  it('toggles collapsed on header click', () => {
    useDeployTasksStore.setState({
      tasks: {
        t1: {
          taskId: 't1',
          algorithmId: 1,
          algorithmName: 'A',
          status: 'queued',
          logLines: [],
          startedAt: Date.now(),
        } as any,
      },
    })
    render(<DeployTasksFab />)
    expect(screen.getByText('A')).toBeInTheDocument()

    // 展开态 → header 是「收起」，点击后列表收起
    fireEvent.click(screen.getByRole('button', { name: '收起构建任务' }))
    expect(useDeployTasksStore.getState().collapsed).toBe(true)
    expect(screen.queryByText('A')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '展开构建任务' }))
    expect(useDeployTasksStore.getState().collapsed).toBe(false)
    expect(screen.getByText('A')).toBeInTheDocument()
  })

  it('shows retry button for failed upload task and starts a new upload on click', () => {
    ;(axios as any).post = vi.fn(() => Promise.resolve({ data: { ok: true } }))
    useDeployTasksStore.setState({
      tasks: {
        t1: {
          taskId: 't1',
          algorithmId: 0,
          algorithmName: '重试算法',
          status: 'failed',
          logLines: [],
          startedAt: Date.now(),
          error: '上传停滞',
          uploadInput: { formData: new FormData(), headers: {} },
        } as any,
      },
    })
    render(<DeployTasksFab />)
    expect(screen.getByText('重试算法')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '重新上传' }))
    const tasks = useDeployTasksStore.getState().tasks
    expect(tasks.t1).toBeUndefined()
    const ids = Object.keys(tasks)
    expect(ids).toHaveLength(1)
    expect(tasks[ids[0]].status).toBe('uploading')
    expect(tasks[ids[0]].algorithmName).toBe('重试算法')
  })

  it('hides retry button for failed task without saved uploadInput', () => {
    useDeployTasksStore.setState({
      tasks: {
        t1: {
          taskId: 't1',
          algorithmId: 1,
          algorithmName: '无表单',
          status: 'failed',
          logLines: [],
          startedAt: Date.now(),
        } as any,
      },
    })
    render(<DeployTasksFab />)
    expect(screen.queryByRole('button', { name: '重新上传' })).not.toBeInTheDocument()
  })
})
