/**
 * 算法包下载器 —— 多连接并行 Range 下载 + 停滞检测 + 自动重试。
 *
 * 为什么不用 <a href> 直链：原生下载没有任何 JS 可观测的进度/停滞信号，
 * 链路停滞时浏览器下载栏会永远卡住。这里用 fetch 手动读流：
 * - 先用 Range: bytes=0-0 探测文件大小与 Range 支持（206）
 * - 大文件拆成多个 Range 段，最多 6 条连接并行下载（单流吞吐 × 连接数）
 * - 每 30s 无字节到达判定停滞：分块下载时只作废当前段并换新连接重试该段，
 *   其余段不受影响；单流时整体重试
 * - 超大文件（> DOWNLOAD_MEMORY_LIMIT_BYTES）无法安全地在 JS 内存中缓冲，
 *   降级为原生 <a> 直链下载（由浏览器下载栏托管，无停滞自动重试）
 */

export const DOWNLOAD_STALL_TIMEOUT_MS = 30 * 1000
export const DOWNLOAD_MAX_ATTEMPTS = 3
/** 超过该大小降级为原生下载：把整个文件累积进 JS 内存不安全 */
export const DOWNLOAD_MEMORY_LIMIT_BYTES = 256 * 1024 * 1024
/** 并行 Range 段数：HTTP/1.1 下浏览器同域最多 6 条连接，全部用满 */
export const DOWNLOAD_PARALLEL_PARTS = 6
/** 小于 2 × 该值时并行分块收益太小，走单流 */
export const DOWNLOAD_MIN_PART_SIZE = 8 * 1024 * 1024

export type DownloadMode = 'streamed' | 'native'

export interface DownloadOptions {
  /** 停滞判定窗口：该时长内没有任何字节到达则判定停滞（默认 30s） */
  stallTimeoutMs?: number
  /** 探测/单流的最大尝试次数（每次都是全新连接）；并行模式下每个段独立重试同样次数 */
  maxAttempts?: number
  onProgress?: (loaded: number, total: number | null) => void
  signal?: AbortSignal
}

/** 确定性失败（如 4xx），重试无意义，直接抛给调用方 */
class NonRetryableError extends Error {}

/** 停滞：窗口期内没有任何字节到达 */
class StallError extends Error {}

/** 解析 Content-Disposition 中的文件名（优先 RFC 5987 filename*） */
export function parseDispositionFilename(disposition: string | null): string | null {
  if (!disposition) return null
  const utf8 = /filename\*=(?:utf-8|UTF-8)''([^;]+)/i.exec(disposition)
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1].trim().replace(/^"|"$/g, ''))
    } catch {
      // 非法编码时回退 ASCII filename
    }
  }
  const ascii = /filename="?([^";]+)"?/i.exec(disposition)
  return ascii ? ascii[1] : null
}

function triggerNativeDownload(url: string, filename?: string | null): void {
  const link = document.createElement('a')
  link.href = url
  if (filename) link.download = filename
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
}

function saveBlob(blob: Blob, filename: string | null): void {
  const objectUrl = URL.createObjectURL(blob)
  triggerNativeDownload(objectUrl, filename || 'algorithm.zip')
  URL.revokeObjectURL(objectUrl)
}

interface ProbeResult {
  size: number | null
  ranged: boolean
  filename: string | null
}

/** 用 Range: bytes=0-0 探测大小与 206 支持；响应体立即取消，不占连接 */
async function probe(
  url: string,
  stallTimeoutMs: number,
  signal?: AbortSignal,
): Promise<ProbeResult> {
  const ctrl = new AbortController()
  const onAbort = () => ctrl.abort()
  signal?.addEventListener('abort', onAbort)
  let stallTimer: ReturnType<typeof setTimeout> | null = null
  try {
    const resp = await Promise.race([
      fetch(url, { headers: { Range: 'bytes=0-0' }, signal: ctrl.signal }),
      new Promise<never>((_, reject) => {
        stallTimer = setTimeout(() => reject(new StallError('probe stalled')), stallTimeoutMs)
      }),
    ]).finally(() => {
      if (stallTimer !== null) clearTimeout(stallTimer)
      stallTimer = null
    })
    if (!resp.ok) throw new NonRetryableError(`HTTP ${resp.status}`)
    const contentRange = resp.headers.get('content-range')
    // 形如 bytes 0-0/12345
    const match = contentRange ? /\/(\d+)\s*$/.exec(contentRange) : null
    const size = match ? Number(match[1]) : null
    try {
      await resp.body?.cancel()
    } catch {
      // 取消失败不影响结果
    }
    return {
      size,
      ranged: resp.status === 206 && size !== null,
      filename: parseDispositionFilename(resp.headers.get('content-disposition')),
    }
  } finally {
    signal?.removeEventListener('abort', onAbort)
  }
}

/** 带停滞看门狗的单次读流：窗口内没有下一个字节 → abort 连接并抛 StallError */
async function readAllWithWatchdog(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  ctrl: AbortController,
  stallTimeoutMs: number,
  onChunk?: (chunk: Uint8Array) => void,
): Promise<Uint8Array[]> {
  const chunks: Uint8Array[] = []
  let stallTimer: ReturnType<typeof setTimeout> | null = null
  try {
    for (;;) {
      const read = reader.read()
      // 先挂上空 catch：停滞 abort 后输掉的 read() 稍后才会 reject，
      // 不挂会成为 unhandled rejection
      read.catch(() => {})
      // 每读一块重置看门狗：上一块的定时器必须清掉，否则会在 30s 后
      // 误杀一条数据仍在流动的连接
      if (stallTimer !== null) clearTimeout(stallTimer)
      const result = await Promise.race([
        read,
        new Promise<never>((_, reject) => {
          stallTimer = setTimeout(() => {
            ctrl.abort()
            reject(new StallError('download stalled'))
          }, stallTimeoutMs)
        }),
      ])
      if (result.done) break
      chunks.push(result.value)
      onChunk?.(result.value)
    }
  } finally {
    if (stallTimer !== null) clearTimeout(stallTimer)
  }
  return chunks
}

/**
 * 下载一个 Range 段（含停滞重试）：停滞只作废本段连接、重拉本段，
 * 其余并行段不受影响——与上传分片的重试语义对称。
 */
async function downloadRangeWithRetry(
  url: string,
  start: number,
  end: number,
  stallTimeoutMs: number,
  maxAttempts: number,
  onLoaded: (loaded: number) => void,
  signal?: AbortSignal,
): Promise<Uint8Array[]> {
  let lastErr: unknown = new Error(`Range ${start}-${end} 下载失败`)
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    // 每次尝试一个全新连接；停滞的旧连接直接作废
    const ctrl = new AbortController()
    const onAbort = () => ctrl.abort()
    signal?.addEventListener('abort', onAbort)
    try {
      const resp = await fetch(url, {
        headers: { Range: `bytes=${start}-${end}` },
        signal: ctrl.signal,
      })
      if (resp.status !== 206) {
        const status = resp.status
        if (status >= 500 || status === 408 || status === 429) {
          lastErr = new Error(`HTTP ${status}`)
          continue
        }
        throw new NonRetryableError(`HTTP ${status}`)
      }
      if (!resp.body) throw new NonRetryableError('浏览器不支持流式读取')
      const reader = resp.body.getReader()
      let loaded = 0
      return await readAllWithWatchdog(reader, ctrl, stallTimeoutMs, (chunk) => {
        loaded += chunk.byteLength
        onLoaded(loaded)
      })
    } catch (err) {
      lastErr = err
      // 调用方主动取消或确定性失败：立即抛出；停滞/网络/5xx 换新连接重试本段
      if (signal?.aborted || err instanceof NonRetryableError) throw err
    } finally {
      signal?.removeEventListener('abort', onAbort)
    }
  }
  throw lastErr
}

/** 单流下载（服务端不支持 Range 或文件较小时）：整体停滞重试 */
async function downloadSingleStreamWithRetry(
  url: string,
  stallTimeoutMs: number,
  maxAttempts: number,
  onLoaded: (loaded: number, total: number | null) => void,
  signal?: AbortSignal,
): Promise<Uint8Array[]> {
  let lastErr: unknown = new Error('下载失败')
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const ctrl = new AbortController()
    const onAbort = () => ctrl.abort()
    signal?.addEventListener('abort', onAbort)
    try {
      const resp = await fetch(url, { signal: ctrl.signal })
      if (!resp.ok) {
        const status = resp.status
        if (status >= 500 || status === 408 || status === 429) {
          lastErr = new Error(`HTTP ${status}`)
          continue
        }
        throw new NonRetryableError(`HTTP ${status}`)
      }
      if (!resp.body) throw new NonRetryableError('浏览器不支持流式读取')
      const totalHeader = resp.headers.get('content-length')
      const total = totalHeader ? Number(totalHeader) : null
      const reader = resp.body.getReader()
      let loaded = 0
      return await readAllWithWatchdog(reader, ctrl, stallTimeoutMs, (chunk) => {
        loaded += chunk.byteLength
        onLoaded(loaded, total)
      })
    } catch (err) {
      lastErr = err
      if (signal?.aborted || err instanceof NonRetryableError) throw err
    } finally {
      signal?.removeEventListener('abort', onAbort)
    }
  }
  throw lastErr
}

/**
 * 下载算法包。返回 'streamed'（多连接并行/单流完成并触发保存）
 * 或 'native'（超大文件降级原生直链下载）。
 */
export async function downloadAlgorithmFile(
  url: string,
  opts: DownloadOptions = {},
): Promise<DownloadMode> {
  const stallTimeoutMs = opts.stallTimeoutMs ?? DOWNLOAD_STALL_TIMEOUT_MS
  const maxAttempts = opts.maxAttempts ?? DOWNLOAD_MAX_ATTEMPTS
  const onProgress = opts.onProgress

  // 探测大小与 Range 支持（探测自身也有停滞保护）
  let probed: ProbeResult | null = null
  let lastErr: unknown = new Error('下载失败')
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      probed = await probe(url, stallTimeoutMs, opts.signal)
      break
    } catch (err) {
      lastErr = err
      if (opts.signal?.aborted || err instanceof NonRetryableError) throw err
    }
  }
  if (!probed) throw lastErr

  const { size, ranged, filename } = probed

  // 超大文件：JS 内存缓冲有风险，降级原生下载，交给浏览器下载栏
  if (size !== null && size > DOWNLOAD_MEMORY_LIMIT_BYTES) {
    triggerNativeDownload(url, filename)
    return 'native'
  }

  // 并行 Range 分块：多连接同时拉不同段，吞吐≈单流 × 连接数
  if (ranged && size !== null && size >= DOWNLOAD_MIN_PART_SIZE * 2) {
    const partCount = Math.min(DOWNLOAD_PARALLEL_PARTS, Math.ceil(size / DOWNLOAD_MIN_PART_SIZE))
    const partSize = Math.ceil(size / partCount)
    const parts: (Uint8Array[] | null)[] = new Array(partCount).fill(null)
    const loadedByPart = new Array<number>(partCount).fill(0)
    const report = () => {
      if (onProgress) onProgress(loadedByPart.reduce((a, b) => a + b, 0), size)
    }

    // 固定 worker 池：一个 worker 负责一个段（段数 ≤ 6，恰好用满浏览器连接额度）
    let nextPart = 0
    const worker = async (): Promise<void> => {
      while (!opts.signal?.aborted) {
        const index = nextPart++
        if (index >= partCount) return
        const start = index * partSize
        const end = Math.min(size, start + partSize) - 1
        parts[index] = await downloadRangeWithRetry(
          url, start, end, stallTimeoutMs, maxAttempts,
          (loaded) => { loadedByPart[index] = loaded; report() },
          opts.signal,
        )
      }
    }
    await Promise.all(Array.from({ length: partCount }, () => worker()))

    const blob = new Blob(parts.flat() as BlobPart[], { type: 'application/zip' })
    saveBlob(blob, filename)
    return 'streamed'
  }

  // 单流：服务端不支持 Range 或文件较小
  const chunks = await downloadSingleStreamWithRetry(
    url, stallTimeoutMs, maxAttempts,
    (loaded, total) => onProgress?.(loaded, total),
    opts.signal,
  )
  const blob = new Blob(chunks as BlobPart[], { type: 'application/zip' })
  saveBlob(blob, filename)
  return 'streamed'
}
