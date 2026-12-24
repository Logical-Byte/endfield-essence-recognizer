import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { UNKNOWN_DURATION_FALLBACK_MS, useSoundPreview } from '../useSoundPreview'
import { useToast } from '../useToast'

function mockResponse(body: unknown, ok = true, status = 200): Response {
  return {
    ok,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response
}

function deferredResponse() {
  let resolve: (response: Response) => void = () => {}
  const promise = new Promise<Response>((promiseResolve) => {
    resolve = promiseResolve
  })
  return { promise, resolve }
}

describe('useSoundPreview', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    vi.useFakeTimers()
    useToast().clear()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('播放成功后按音频时长自动复位', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 100 }))
    const { previewingEvent, togglePreview } = useSoundPreview()

    await togglePreview('start', 'audio1')

    expect(previewingEvent.value).toBe('start')
    await vi.advanceTimersByTimeAsync(349)
    expect(previewingEvent.value).toBe('start')
    await vi.advanceTimersByTimeAsync(1)
    expect(previewingEvent.value).toBeNull()
  })

  it('点击正在试听的事件会请求停止并复位', async () => {
    fetchMock
      .mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 1000 }))
      .mockResolvedValueOnce(mockResponse({ stopped: true }))
    const { previewingEvent, togglePreview } = useSoundPreview()
    await togglePreview('start', 'audio1')

    await togglePreview('start', 'audio1')

    expect(fetchMock).toHaveBeenLastCalledWith('/api/audio/stop', { method: 'POST' })
    expect(previewingEvent.value).toBeNull()
  })

  it('音源时长不可用时使用兜底时间复位', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: null }))
    const { previewingEvent, togglePreview } = useSoundPreview()

    await togglePreview('start', 'audio1')

    expect(previewingEvent.value).toBe('start')
    await vi.advanceTimersByTimeAsync(UNKNOWN_DURATION_FALLBACK_MS - 1)
    expect(previewingEvent.value).toBe('start')
    await vi.advanceTimersByTimeAsync(1)
    expect(previewingEvent.value).toBeNull()
  })

  it('preview 请求未返回时重复点击只发一次请求', async () => {
    const pending = deferredResponse()
    fetchMock.mockReturnValueOnce(pending.promise)
    const { previewPendingEvent, togglePreview } = useSoundPreview()

    const firstRequest = togglePreview('start', 'audio1')
    expect(previewPendingEvent.value).toBe('start')
    await togglePreview('stop', 'audio2')
    expect(fetchMock).toHaveBeenCalledTimes(1)

    pending.resolve(mockResponse({ played: true, message: '', duration_ms: 100 }))
    await firstRequest
    expect(previewPendingEvent.value).toBeNull()
  })

  it('切换事件时先停止当前试音再播放新事件', async () => {
    fetchMock
      .mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 1000 }))
      .mockResolvedValueOnce(mockResponse({ stopped: true }))
      .mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 500 }))
    const { previewingEvent, togglePreview } = useSoundPreview()
    await togglePreview('start', 'audio1')

    await togglePreview('stop', 'disable')

    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      '/api/audio/preview',
      '/api/audio/stop',
      '/api/audio/preview',
    ])
    expect(previewingEvent.value).toBe('stop')
  })

  it('停止失败时保留试听状态并提示', async () => {
    fetchMock
      .mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 1000 }))
      .mockResolvedValueOnce(mockResponse({ stopped: false }))
    const { previewingEvent, togglePreview } = useSoundPreview()
    await togglePreview('start', 'audio1')

    await togglePreview('start', 'audio1')

    expect(previewingEvent.value).toBe('start')
    expect(useToast().messages.value.at(-1)?.level).toBe('error')
  })

  it('切换事件时停止失败不再播放新事件', async () => {
    fetchMock
      .mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 1000 }))
      .mockResolvedValueOnce(mockResponse({ stopped: false }))
    const { previewingEvent, togglePreview } = useSoundPreview()
    await togglePreview('start', 'audio1')

    await togglePreview('stop', 'disable')

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(previewingEvent.value).toBe('start')
  })

  it('卸载时停止正在播放的试音', async () => {
    fetchMock
      .mockResolvedValueOnce(mockResponse({ played: true, message: '', duration_ms: 1000 }))
      .mockResolvedValueOnce(mockResponse({ stopped: true }))
    const { previewingEvent, togglePreview, dispose } = useSoundPreview()
    await togglePreview('start', 'audio1')

    dispose()

    expect(fetchMock).toHaveBeenLastCalledWith('/api/audio/stop', { method: 'POST' })
    expect(previewingEvent.value).toBeNull()
  })

  it('卸载时停止在途试音且响应回来后不再更新状态', async () => {
    const pending = deferredResponse()
    fetchMock
      .mockResolvedValue(mockResponse({ stopped: true }))
      .mockReturnValueOnce(pending.promise)
    const { previewingEvent, previewPendingEvent, togglePreview, dispose } = useSoundPreview()

    const request = togglePreview('start', 'audio1')
    dispose()

    expect(fetchMock).toHaveBeenCalledWith('/api/audio/stop', { method: 'POST' })
    expect(previewPendingEvent.value).toBeNull()
    pending.resolve(mockResponse({ played: true, message: '', duration_ms: 100 }))
    await request

    expect(fetchMock.mock.calls.filter((call) => call[0] === '/api/audio/stop')).toHaveLength(2)
    expect(previewingEvent.value).toBeNull()
    await vi.advanceTimersByTimeAsync(1000)
    expect(previewingEvent.value).toBeNull()
  })
})
