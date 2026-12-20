/**
 * 全局管理"算法部署任务"的 zustand store。
 *
 * 关键设计：
 * - submit() / upload() 立即返回 task；后台 fire-and-forget 订阅 NDJSON 流
 * - sessionStorage 持久化（页面刷新不丢失；不跨浏览器）
 * - transient 字段（AbortController / progress）不持久化
 * - logLines 写入时限制 200 行，避免撑爆 sessionStorage
 * - 任务行 id（taskId）与后端 task_id（backendTaskId）解耦：
 *   upload 阶段只有 taskId；upload 完成后才填入 backendTaskId，并用它订阅 build/stream
 */
import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'
import axios from 'axios'
import { parseNDJSON } from '@/utils/ndjsonStream'

export type DeployStatus =
  | 'uploading' | 'queued' | 'building' | 'starting' | 'running'
  | 'failed' | 'cancelled' | 'lost'

export interface DeployTask {
  /** 本地行 id（crypto.randomUUID），也是 store key */
  taskId: string
  /** 算法 ID：后端主键是 UUID 字符串，兼容旧数字 ID */
  algorithmId: number | string
  algorithmName: string
  status: DeployStatus
  logLines: string[]
  result?: { port: number; image: string; containerId: string }
  error?: string
  startedAt: number
  finishedAt?: number
  /** 上传进度 0-100；仅 uploading 阶段有意义；transient，不持久化 */
  progress?: number
  /** 后端真实 task_id；upload 完成前没有；用于拼 stream URL */
  backendTaskId?: string
  /** transient —— 不持久化；既给 axios.signal 也给 stream fetch.signal 复用 */
  controller?: AbortController
  /**
   * transient —— 不持久化；原始上传表单与请求头。
   * 仅上传类任务持有，供「重新上传」重建通道（新 uploadId + 新连接）使用
   */
  uploadInput?: { formData: FormData; headers: Record<string, string> }
}

interface DeployTasksState {
  tasks: Record<string, DeployTask>
  collapsed: boolean
  submit: (
    algorithmId: number | string,
    algorithmName: string,
    headers: Record<string, string>,
  ) => Promise<DeployTask>
  /**
   * 上传算法包（multipart/form-data）。立刻返回本地 taskId，
   * 弹窗提交后可立即关闭。上传动作 fire-and-forget：
   *   - 进度写入 store（节流）
   *   - 成功后自动转 'building' 并订阅 stream
   *   - 失败 / 取消分别落到 failed / cancelled
   */
  upload: (
    formData: FormData,
    algorithmName: string,
    headers: Record<string, string>,
  ) => string
  /**
   * 复用后端已经创建好的 task（典型场景：上传接口自动触发了构建，
   * 此时直接订阅 /build/stream 不再 POST /build）。返回新创建的 task。
   */
  attachExisting: (
    taskId: string,
    algorithmId: number | string,
    algorithmName: string,
    headers: Record<string, string>,
  ) => DeployTask
  cancelStream: (taskId: string) => void
  removeTask: (taskId: string) => void
  /**
   * 重新上传：对失败 / 取消 / 丢失的上传任务，用保存的原始表单
   * 发起一次全新上传（全新 uploadId、AbortController、HTTP 连接——
   * 即“重新建立通道”），原任务行移除，便于链路停滞后的快速重试。
   * 无 uploadInput（如页面刷新降级的 lost 任务）时为空操作。
   */
  retryUpload: (taskId: string) => void
  /** 清掉所有已出终态的任务行（全部跑完后自动收起整条任务栏） */
  clearFinished: () => void
  toggleCollapsed: () => void
  _markFinished: (
    taskId: string,
    status: DeployStatus,
    result?: DeployTask['result'],
    error?: string,
  ) => void
  _appendLog: (taskId: string, line: string) => void
  _setProgress: (taskId: string, progress: number) => void
}

const STORAGE_KEY = 'deploy_tasks_v1'
const MAX_LOG_LINES_IN_MEMORY = 500
const MAX_LOG_LINES_PERSISTED = 200
const PROGRESS_THROTTLE_MS = 200
/** 上传超过该时长没有任何进度事件则主动中止并整任务失败，
 * 让用户立即用「重新上传」重建通道，避免请求永远悬挂且无反馈 */
const UPLOAD_STALL_TIMEOUT_MS = 30 * 1000
/** 分片大小：16MB（与后端 MAX_UPLOAD_CHUNK_SIZE 对齐）。分片越大，
 * 单请求的 multipart/HTTP 开销占比越低，高带宽高 RTT 链路吞吐越高；
 * 遇到链路重置时仍只需重试当前分片，重试代价可接受 */
const UPLOAD_CHUNK_SIZE = 16 * 1024 * 1024
/** 并行分片数：HTTP/1.1 下浏览器同域允许 6 条并发连接，全部用满；
 * 每条分片独占一条 TCP 连接，无共享流控窗口 */
const UPLOAD_CHUNK_CONCURRENCY = 6
/** 单个分片遇到网络错误/5xx 时的最大重试次数 */
const UPLOAD_CHUNK_MAX_RETRIES = 5

export const useDeployTasksStore = create<DeployTasksState>()(
  persist(
    (set, get) => ({
      tasks: {},
      collapsed: false,

      submit: async (algorithmId, algorithmName, headers) => {
        const r = await fetch(`/api/algorithms/${algorithmId}/build`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...headers },
        })
        if (r.status === 409) {
          const d = await r.json().catch(() => ({}))
          throw new Error(d.detail || '该算法正在构建中')
        }
        if (!r.ok) {
          throw new Error(`提交失败 HTTP ${r.status}`)
        }
        const { task_id, stream_url } = await r.json() as { task_id: string; stream_url: string }

        const task: DeployTask = {
          taskId: task_id,
          backendTaskId: task_id,
          algorithmId,
          algorithmName,
          status: 'queued',
          logLines: [],
          startedAt: Date.now(),
          controller: new AbortController(),
        }
        set((s) => ({ tasks: { ...s.tasks, [task_id]: task } }))
        // 后台订阅流（fire-and-forget）
        subscribeStream(task_id, task_id, headers, get, stream_url).catch((e) =>
          console.error('[deploy] stream error', e),
        )
        return task
      },

      upload: (formData, algorithmName, headers) => {
        const taskId = crypto.randomUUID()
        const controller = new AbortController()
        const task: DeployTask = {
          taskId,
          algorithmId: 0,
          algorithmName,
          status: 'uploading',
          progress: 0,
          logLines: [],
          startedAt: Date.now(),
          controller,
          uploadInput: { formData, headers },
        }
        set((s) => ({ tasks: { ...s.tasks, [taskId]: task } }))

        // 进度节流：onUploadProgress 每个 chunk 都触发，
        // 1% 变化 且 ≥200ms 才写一次（避免 FAB 重渲染 + sessionStorage 高频序列化）
        let lastPct = -1
        let lastTs = 0
        const setProgressPct = (rawPct: number) => {
          const pct = Math.max(0, Math.min(100, rawPct))
          const now = Date.now()
          if (pct !== 100 && now - lastTs < PROGRESS_THROTTLE_MS) return
          if (pct === lastPct) return
          lastPct = pct
          lastTs = now
          useDeployTasksStore.getState()._setProgress(taskId, pct)
        }

        let stalled = false
        let stallTimer: ReturnType<typeof setTimeout> | null = null
        const clearStallTimer = () => {
          if (stallTimer !== null) {
            clearTimeout(stallTimer)
            stallTimer = null
          }
        }
        const resetStallTimer = () => {
          clearStallTimer()
          stallTimer = setTimeout(() => {
            stalled = true
            controller.abort()
          }, UPLOAD_STALL_TIMEOUT_MS)
        }
        resetStallTimer()

        type UploadResult = {
          task_id?: string
          stream_url?: string
          algorithm?: { id: number | string; name?: string }
        }
        const getFormField = (key: string): string => {
          const value = formData.get(key)
          return typeof value === 'string' ? value : ''
        }
        const parseTags = (): string[] => {
          try {
            const parsed = JSON.parse(getFormField('tags') || '[]')
            return Array.isArray(parsed) ? parsed.map(String) : []
          } catch {
            return []
          }
        }

        const uploadChunked = async (file: File): Promise<UploadResult> => {
          const totalSize = file.size
          const totalChunks = Math.ceil(totalSize / UPLOAD_CHUNK_SIZE)
          const uploadId = crypto.randomUUID()
          const filename = file.name || `${algorithmName}.zip`

          // 并行分片会乱序完成，进度必须按“每个分片已上传字节”聚合，
          // 不能再用 start + 当前请求 loaded（否则并行时会互相覆盖、进度回退）。
          const loadedByChunk = new Map<number, number>()
          const updateChunkProgress = (index: number, loaded: number, chunkSize: number) => {
            loadedByChunk.set(index, Math.max(0, Math.min(loaded, chunkSize)))
            let uploaded = 0
            loadedByChunk.forEach((value) => { uploaded += value })
            setProgressPct(Math.round((uploaded * 100) / totalSize))
          }

          const uploadOneChunk = async (index: number): Promise<void> => {
            const start = index * UPLOAD_CHUNK_SIZE
            const end = Math.min(totalSize, start + UPLOAD_CHUNK_SIZE)
            const blob = file.slice(start, end)

            let attempt = 0
            for (;;) {
              try {
                resetStallTimer()
                const chunkForm = new FormData()
                chunkForm.append('upload_id', uploadId)
                chunkForm.append('chunk_index', String(index))
                chunkForm.append('total_chunks', String(totalChunks))
                chunkForm.append('total_size', String(totalSize))
                chunkForm.append('filename', filename)
                chunkForm.append('chunk', blob, filename)

                await axios.post('/api/algorithms/upload/chunk', chunkForm, {
                  headers,
                  signal: controller.signal,
                  onUploadProgress: (evt) => {
                    resetStallTimer()
                    if (typeof evt.loaded !== 'number') return
                    updateChunkProgress(index, evt.loaded, blob.size)
                  },
                })
                updateChunkProgress(index, blob.size, blob.size)
                return
              } catch (err: unknown) {
                if (controller.signal.aborted) throw err
                const status = (err as { response?: { status?: number } })?.response?.status
                const retryable = !status || status >= 500 || status === 408 || status === 429
                if (!retryable || attempt >= UPLOAD_CHUNK_MAX_RETRIES) throw err
                attempt += 1
                useDeployTasksStore.getState()._appendLog(
                  taskId,
                  `分片 ${index + 1}/${totalChunks} 上传失败` +
                    `${status ? `（HTTP ${status}）` : '（网络中断）'}，` +
                    `正在第 ${attempt} 次重试...`,
                )
                // 指数退避：400ms/800ms/1.6s/3.2s/6.4s，避免链路抖动时立刻重试再次失败
                await new Promise((resolve) => setTimeout(resolve, 400 * 2 ** (attempt - 1)))
                if (controller.signal.aborted) throw err
              }
            }
          }

          // 固定 worker 池：同一浏览器连接上 HTTP/2 多路复用并行上传，
          // 不为每个分片新建 Promise（避免大文件时一次性打出几百个请求）。
          let nextChunkIndex = 0
          const uploadWorker = async (): Promise<void> => {
            while (!controller.signal.aborted) {
              const index = nextChunkIndex
              nextChunkIndex += 1
              if (index >= totalChunks) return
              try {
                await uploadOneChunk(index)
              } catch (err) {
                controller.abort()
                throw err
              }
            }
          }
          const workerCount = Math.min(UPLOAD_CHUNK_CONCURRENCY, totalChunks)
          await Promise.all(Array.from({ length: workerCount }, () => uploadWorker()))
          setProgressPct(100)

          // 服务端合并登记阶段：complete 请求是纯 JSON 小请求、没有任何上传进度
          // 事件，但服务端要扫描 zip / 全量上传 MinIO / 拆分登记变体，大包需要
          // 1~2 分钟——停滞看门狗（30s 无进度即 abort）在这里是误杀，必须停掉，
          // 让请求自然完成；真正的网络断连会走 catch 的网络错误分支
          clearStallTimer()
          useDeployTasksStore.getState()._appendLog(
            taskId,
            '[upload] 分片上传完毕，服务端正在合并与登记边缘包（大包约需 1~2 分钟）...',
          )
          const resp = await axios.post<UploadResult>(
            '/api/algorithms/upload/complete',
            {
              upload_id: uploadId,
              filename,
              total_chunks: totalChunks,
              total_size: totalSize,
              name: getFormField('name') || algorithmName,
              description: getFormField('description') || null,
              category: getFormField('category') || null,
              tags: parseTags(),
              version: getFormField('version') || '1.0.0',
              framework: getFormField('framework') || null,
              input_type: getFormField('input_type') || 'image',
              output_type: getFormField('output_type') || 'json',
            },
            { headers, signal: controller.signal },
          )
          return resp.data
        }

        const performUpload = async (): Promise<UploadResult> => {
          const rawFile = formData.get('file')
          // 是浏览器 File 时走分片上传；空 FormData（单测）或旧调用回退单次整包 POST
          if (typeof File !== 'undefined' && rawFile instanceof File && rawFile.size > 0) {
            return uploadChunked(rawFile)
          }
          const resp = await axios.post<UploadResult>('/api/algorithms/upload', formData, {
            // axios 看到 FormData 会自动设 Content-Type + boundary；这里不要手动覆盖
            headers,
            signal: controller.signal,
            onUploadProgress: (evt) => {
              resetStallTimer()
              if (!evt.total) return
              setProgressPct(Math.round((evt.loaded * 100) / evt.total))
            },
          })
          return resp.data
        }

        performUpload()
          .then((data) => {
            clearStallTimer()
            const backendTaskId = data?.task_id
            // 算法主键是 UUID 字符串——绝不能 Number() 强转（会变 NaN→0，
            // 曾导致流订阅打到 /api/algorithms/0/... 404，任务被误标"已丢失"）
            const algoId = data?.algorithm?.id ?? 0
            const algoName = data?.algorithm?.name || algorithmName
            if (!backendTaskId) {
              useDeployTasksStore.getState()._markFinished(
                taskId,
                'failed',
                undefined,
                '后端未返回 task_id',
              )
              return
            }
            // 写 backendTaskId + algorithmId，状态切到 building，清掉 progress
            set((s) => {
              const t = s.tasks[taskId]
              if (!t) return s
              return {
                tasks: {
                  ...s.tasks,
                  [taskId]: {
                    ...t,
                    algorithmId: algoId,
                    algorithmName: algoName,
                    backendTaskId,
                    status: 'building',
                    progress: undefined,
                  },
                },
              }
            })
            // 优先用后端返回的 stream_url（路径已含真实算法 ID），避免前端拼错
            subscribeStream(taskId, backendTaskId, headers, get, data?.stream_url).catch((e) =>
              console.error('[deploy] stream error', e),
            )
          })
          .catch((err) => {
            clearStallTimer()
            if (stalled) {
              useDeployTasksStore.getState()._markFinished(
                taskId,
                'failed',
                undefined,
                '上传长时间无进展（网络连接停滞），已中止，请检查网络后重试',
              )
              return
            }
            // axios 取消有两种命名：CanceledError（新） / ERR_CANCELED（旧）
            if (err?.code === 'ERR_CANCELED' || err?.name === 'CanceledError') {
              useDeployTasksStore.getState()._markFinished(
                taskId,
                'cancelled',
                undefined,
                '上传已取消',
              )
            } else {
              const status = err?.response?.status
              let msg: string =
                err?.response?.data?.detail || err?.message || '上传失败'
              if (status === 408) {
                msg = '上传超时（网关等待请求体超时），请检查网络后重试'
              } else if (status === 413) {
                msg = msg || '文件超过上传大小限制'
              } else if (status === 401) {
                msg = '登录已过期或未登录，请重新登录后重试'
              } else if (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error') {
                msg = '网络连接被中断（可能被网关/代理重置），分片重试后仍失败，请检查网络后重试'
              }
              useDeployTasksStore.getState()._markFinished(taskId, 'failed', undefined, msg)
            }
          })

        return taskId
      },

      attachExisting: (taskId, algorithmId, algorithmName, headers) => {
        const task: DeployTask = {
          taskId,
          backendTaskId: taskId,
          algorithmId,
          algorithmName,
          status: 'building',
          logLines: [],
          startedAt: Date.now(),
          controller: new AbortController(),
        }
        set((s) => ({ tasks: { ...s.tasks, [taskId]: task } }))
        // 订阅现有任务流（fire-and-forget）
        subscribeStream(taskId, taskId, headers, get).catch((e) =>
          console.error('[deploy] stream error', e),
        )
        return task
      },

      cancelStream: (taskId) => {
        const t = get().tasks[taskId]
        if (t?.controller) t.controller.abort()
      },

      removeTask: (taskId) => {
        get().cancelStream(taskId)
        set((s) => {
          const next = { ...s.tasks }
          delete next[taskId]
          return { tasks: next }
        })
      },

      retryUpload: (taskId) => {
        const t = get().tasks[taskId]
        if (!t?.uploadInput) return
        // 原行移除（连带 abort 残留的 controller），再发起全新上传：
        // upload() 内部会生成新 taskId / uploadId / AbortController，
        // 分片请求走全新 HTTP 连接，等效于“重新建立通道”
        get().removeTask(taskId)
        get().upload(t.uploadInput.formData, t.algorithmName, t.uploadInput.headers)
      },

      clearFinished: () =>
        set((s) => ({
          tasks: Object.fromEntries(
            Object.entries(s.tasks).filter(([, t]) => !t.finishedAt),
          ),
        })),

      toggleCollapsed: () => set((s) => ({ collapsed: !s.collapsed })),

      _markFinished: (taskId, status, result, error) => {
        set((s) => {
          const t = s.tasks[taskId]
          if (!t) return s
          return {
            tasks: {
              ...s.tasks,
              [taskId]: {
                ...t,
                status,
                result: result ?? t.result,
                error: error ?? t.error,
                progress: undefined,
                finishedAt: ['running', 'failed', 'cancelled', 'lost'].includes(status)
                  ? Date.now()
                  : t.finishedAt,
              },
            },
          }
        })
      },

      _appendLog: (taskId, line) => {
        set((s) => {
          const t = s.tasks[taskId]
          if (!t) return s
          const next = [...t.logLines, line]
          if (next.length > MAX_LOG_LINES_IN_MEMORY) {
            next.splice(0, next.length - MAX_LOG_LINES_IN_MEMORY)
          }
          return { tasks: { ...s.tasks, [taskId]: { ...t, logLines: next } } }
        })
      },

      _setProgress: (taskId, progress) => {
        set((s) => {
          const t = s.tasks[taskId]
          if (!t) return s
          return {
            tasks: {
              ...s.tasks,
              [taskId]: { ...t, progress },
            },
          }
        })
      },
    }),
    {
      name: STORAGE_KEY,
      storage: createJSONStorage(() => sessionStorage),
      partialize: (state) => ({
        tasks: Object.fromEntries(
          Object.entries(state.tasks).map(([k, t]) => [
            k,
            {
              ...t,
              controller: undefined,
              // 进度是 transient，不持久化；上传是 fire-and-forget，刷新即降级为 lost
              progress: undefined,
              // 原始表单（含 File/FormData）无法且不应持久化；刷新后重试需重选文件
              uploadInput: undefined,
              logLines: t.logLines.slice(-MAX_LOG_LINES_PERSISTED),
            },
          ]),
        ),
      }),
      onRehydrateStorage: () => () => {
        // 方案 A 的诚实边界：页面刷新会销毁 XHR，
        // sessionStorage 残留的 'uploading' 任务永远到不了 building。
        // 降级为 lost，让用户知道需要重新上传。
        const { tasks } = useDeployTasksStore.getState()
        const next: Record<string, DeployTask> = {}
        let mutated = false
        for (const [k, t] of Object.entries(tasks)) {
          if (t.status === 'uploading') {
            next[k] = {
              ...t,
              status: 'lost',
              error: '页面刷新导致上传中断，请重新上传',
              finishedAt: Date.now(),
            }
            mutated = true
          } else {
            next[k] = t
          }
        }
        if (mutated) useDeployTasksStore.setState({ tasks: next })
      },
    },
  ),
)

/** 会写 finishedAt 的终态；其余状态只更新显示 */
const TERMINAL_STATUSES: DeployStatus[] = ['running', 'failed', 'cancelled', 'lost']

async function subscribeStream(
  taskId: string,
  backendTaskId: string,
  headers: Record<string, string>,
  get: () => DeployTasksState,
  /** 后端返回的完整流地址（/api/algorithms/{id}/build/stream?task_id=...）；
   * 优先使用，避免前端用 algorithmId 重拼路径出错 */
  streamUrl?: string,
): Promise<void> {
  const state = get()
  const task = state.tasks[taskId]
  if (!task) return
  const url = streamUrl || `/api/algorithms/${task.algorithmId}/build/stream?task_id=${backendTaskId}`
  let resp: Response
  try {
    resp = await fetch(url, { headers, signal: task.controller?.signal })
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    state._markFinished(taskId, 'lost', undefined, '流订阅失败')
    return
  }
  if (resp.status === 404) {
    state._markFinished(taskId, 'lost', undefined, '后端已丢失此任务')
    return
  }
  if (!resp.ok || !resp.body) {
    state._markFinished(taskId, 'failed', undefined, `HTTP ${resp.status}`)
    return
  }
  let settled = false
  try {
    for await (const evt of parseNDJSON<any>(resp, task.controller?.signal)) {
      if (evt.type === 'log' && typeof evt.line === 'string') {
        state._appendLog(taskId, evt.line)
      } else if (evt.type === 'status' && typeof evt.status === 'string') {
        const s = evt.status as DeployStatus
        if (TERMINAL_STATUSES.includes(s)) settled = true
        state._markFinished(taskId, s, evt.result, evt.error)
      }
    }
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    state._markFinished(taskId, 'failed', undefined, '流解析异常')
    return
  }
  // 流读完了却没等到终态帧（连接被掐断 / 后端进程被回收 / 网关超时）：
  // 回查一次真实终态，不让任务永远卡在"进行中"
  if (!settled) await settleFromBackend(taskId, backendTaskId, headers, state)
}

/** 用一次性查询接口补齐终态（GET /{algorithmId}/build?task_id=） */
async function settleFromBackend(
  taskId: string,
  backendTaskId: string,
  headers: Record<string, string>,
  state: DeployTasksState,
): Promise<void> {
  const t = state.tasks[taskId]
  if (!t || t.finishedAt) return
  if (!t.algorithmId) {
    state._markFinished(taskId, 'lost', undefined, '流已断开，且缺少算法 ID 无法回查')
    return
  }
  try {
    const r = await fetch(
      `/api/algorithms/${t.algorithmId}/build?task_id=${encodeURIComponent(backendTaskId)}`,
      { headers, signal: t.controller?.signal },
    )
    if (!r.ok) {
      state._markFinished(
        taskId,
        r.status === 404 ? 'lost' : 'failed',
        undefined,
        r.status === 404 ? '后端已丢失此任务' : `回查失败 HTTP ${r.status}`,
      )
      return
    }
    const d = (await r.json()) as { status?: string; result?: DeployTask['result']; error?: string }
    if (d.status && TERMINAL_STATUSES.includes(d.status as DeployStatus)) {
      state._markFinished(taskId, d.status as DeployStatus, d.result, d.error)
    } else {
      state._markFinished(taskId, 'lost', undefined, '任务被中断，未拿到终态')
    }
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    state._markFinished(taskId, 'lost', undefined, '流已断开且回查失败')
  }
}