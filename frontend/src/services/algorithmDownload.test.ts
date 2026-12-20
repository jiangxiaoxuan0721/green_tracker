// algorithmDownload 服务测试：Range 探测 / 并行分块 / 停滞重试 / 降级策略
import {
  downloadAlgorithmFile,
  parseDispositionFilename,
  DOWNLOAD_MEMORY_LIMIT_BYTES,
  DOWNLOAD_MIN_PART_SIZE,
} from './algorithmDownload'

const PART_SIZE = DOWNLOAD_MIN_PART_SIZE // 探测 size 用 2×PART_SIZE 时恰好拆 2 段

function streamFrom(chunks: Uint8Array[], mode: 'complete' | 'hang' = 'complete') {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      if (mode === 'complete') {
        for (const c of chunks) controller.enqueue(c)
        controller.close()
      }
      // hang: 永不 enqueue / close，模拟链路停滞
    },
    cancel() {},
  })
}

function makeResponse(body: ReadableStream<Uint8Array> | null, init: {
  status?: number
  contentLength?: string
  contentRange?: string
  disposition?: string
} = {}) {
  const headers = new Headers()
  if (init.contentLength) headers.set('content-length', init.contentLength)
  if (init.contentRange) headers.set('content-range', init.contentRange)
  if (init.disposition) headers.set('content-disposition', init.disposition)
  const status = init.status ?? 200
  return { ok: status >= 200 && status < 300, status, headers, body }
}

const savedBlobs: Blob[] = []
beforeEach(() => {
  savedBlobs.length = 0
  URL.createObjectURL = vi.fn((blob: Blob) => {
    savedBlobs.push(blob)
    return 'blob:mock'
  }) as any
  URL.revokeObjectURL = vi.fn() as any
})

describe('parseDispositionFilename', () => {
  it('parses RFC 5987 filename*', () => {
    expect(parseDispositionFilename(
      "attachment; filename=\"algo.zip\"; filename*=utf-8''%E6%A8%A1%E5%9E%8B_v1.0.zip",
    )).toBe('模型_v1.0.zip')
  })

  it('falls back to ASCII filename', () => {
    expect(parseDispositionFilename('attachment; filename="algo.zip"')).toBe('algo.zip')
  })

  it('returns null for missing header', () => {
    expect(parseDispositionFilename(null)).toBeNull()
  })
})

describe('downloadAlgorithmFile', () => {
  it('falls back to single stream when server does not support Range', async () => {
    // 探测返回 200（无 content-range）→ 不支持 Range → 单流 GET
    const fetchMock = vi.fn()
      .mockImplementationOnce(async () => makeResponse(null, { contentLength: '5' }))
      .mockImplementationOnce(async () => makeResponse(
        streamFrom([new Uint8Array([1, 2, 3]), new Uint8Array([4, 5])]),
        { contentLength: '5' },
      ))
    global.fetch = fetchMock as any
    const progress: [number, number | null][] = []

    const mode = await downloadAlgorithmFile('http://test/a.zip', {
      onProgress: (l, t) => progress.push([l, t]),
    })

    expect(mode).toBe('streamed')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(progress).toEqual([[3, 5], [5, 5]])
    expect(savedBlobs[0].size).toBe(5)
  })

  it('downloads in parallel ranged parts and assembles the blob', async () => {
    const total = PART_SIZE * 2
    const fetchMock = vi.fn(async (_url: string, init: any) => {
      const range = (init?.headers as Record<string, string>)?.Range || ''
      if (range === 'bytes=0-0') {
        // 探测：206 + 总大小
        return makeResponse(null, {
          status: 206,
          contentRange: `bytes 0-0/${total}`,
        })
      }
      expect(range).toMatch(/^bytes=\d+-\d+$/)
      return makeResponse(
        streamFrom([new Uint8Array(PART_SIZE)]),
        { status: 206, contentRange: range.replace('bytes=', 'bytes ') + `/${total}` },
      )
    })
    global.fetch = fetchMock as any
    const progress: [number, number | null][] = []

    const mode = await downloadAlgorithmFile('http://test/a.zip', {
      onProgress: (l, t) => progress.push([l, t]),
    })

    expect(mode).toBe('streamed')
    // 探测 1 次 + 2 个并行段各 1 次
    expect(fetchMock).toHaveBeenCalledTimes(3)
    // 两个段恰好覆盖整个文件
    const ranges = fetchMock.mock.calls
      .map((c: any[]) => c[1]?.headers?.Range)
      .filter(Boolean)
    expect(ranges).toContain(`bytes=0-${PART_SIZE - 1}`)
    expect(ranges).toContain(`bytes=${PART_SIZE}-${total - 1}`)
    // 组装出的 blob 完整
    expect(savedBlobs[0].size).toBe(total)
    // 进度单调递增至 total
    expect(progress[progress.length - 1]).toEqual([total, total])
  })

  it('retries only the stalled part while other parts continue', async () => {
    const total = PART_SIZE * 2
    const part0Attempts: string[] = []
    const fetchMock = vi.fn(async (_url: string, init: any) => {
      const range = (init?.headers as Record<string, string>)?.Range || ''
      if (range === 'bytes=0-0') {
        return makeResponse(null, { status: 206, contentRange: `bytes 0-0/${total}` })
      }
      if (range === `bytes=0-${PART_SIZE - 1}`) {
        // 段 0：第一次挂起（停滞），第二次成功
        part0Attempts.push(range)
        const hung = part0Attempts.length === 1
        return makeResponse(
          streamFrom([new Uint8Array(PART_SIZE)], hung ? 'hang' : 'complete'),
          { status: 206, contentRange: `bytes ${range.slice(6)}/${total}` },
        )
      }
      return makeResponse(
        streamFrom([new Uint8Array(PART_SIZE)]),
        { status: 206, contentRange: `bytes ${range.slice(6)}/${total}` },
      )
    })
    global.fetch = fetchMock as any

    const mode = await downloadAlgorithmFile('http://test/a.zip', { stallTimeoutMs: 20 })

    expect(mode).toBe('streamed')
    expect(savedBlobs[0].size).toBe(total)
    // 段 0 重试了 1 次：探测 + 段0两次 + 段1一次 = 4 次调用
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })

  it('aborts single stream on stall and retries with a fresh connection', async () => {
    // 探测（不支持 Range）→ GET 挂起 → GET 重试成功
    global.fetch = vi.fn()
      .mockImplementationOnce(async () => makeResponse(null, { contentLength: '5' }))
      .mockImplementationOnce(async () => makeResponse(streamFrom([], 'hang')))
      .mockImplementationOnce(async () => makeResponse(
        streamFrom([new Uint8Array([9])]),
        { contentLength: '1' },
      )) as any

    const mode = await downloadAlgorithmFile('http://test/a.zip', { stallTimeoutMs: 20 })

    expect(mode).toBe('streamed')
    expect(global.fetch).toHaveBeenCalledTimes(3)
    expect(savedBlobs[0].size).toBe(1)
  })

  it('falls back to native download for oversized files', async () => {
    const fetchMock = vi.fn(async () => makeResponse(null, {
      status: 206,
      contentRange: `bytes 0-0/${DOWNLOAD_MEMORY_LIMIT_BYTES + 1}`,
    }))
    global.fetch = fetchMock as any

    const mode = await downloadAlgorithmFile('http://test/big.zip')

    expect(mode).toBe('native')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(URL.createObjectURL).not.toHaveBeenCalled()
  })

  it('throws immediately on deterministic 4xx without retry', async () => {
    const fetchMock = vi.fn(async () => makeResponse(null, { status: 404 }))
    global.fetch = fetchMock as any

    await expect(downloadAlgorithmFile('http://test/missing.zip', { stallTimeoutMs: 20 }))
      .rejects.toThrow('HTTP 404')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
