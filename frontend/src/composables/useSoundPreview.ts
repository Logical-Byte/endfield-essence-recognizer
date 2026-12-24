import { ref } from 'vue'
import { useToast } from './useToast'

export type SoundEvent = 'start' | 'stop' | 'complete'

/** 后端返回音频时长后额外保留的余量，避免声音尚未播完按钮就复位。 */
const PREVIEW_RESET_MARGIN_MS = 250
/** 无法读取音频时长时的兜底复位时间，避免按钮永久停留在「停止试音」。 */
export const UNKNOWN_DURATION_FALLBACK_MS = 30_000

function isPositiveFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0
}

async function readErrorDetail(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body?.detail === 'string' && body.detail) return body.detail
  } catch {
    // 响应体不是 JSON 时保留状态码
  }
  return `HTTP ${response.status}`
}

/**
 * 设置页提示音试听的状态机。
 *
 * 同一时间只允许一个事件处于试听或请求中；点击正在试听的事件会请求停止，
 * 点击其他事件会先停止再试听。组件卸载时调用 `dispose()` 清理定时器并停止
 * 在途或正在播放的试音。
 */
export function useSoundPreview() {
  const previewingEvent = ref<SoundEvent | null>(null)
  const previewPendingEvent = ref<SoundEvent | null>(null)
  let resetTimer: ReturnType<typeof setTimeout> | null = null
  let disposed = false

  function clearResetTimer(): void {
    if (resetTimer !== null) {
      clearTimeout(resetTimer)
      resetTimer = null
    }
  }

  function requestStopSilently(): void {
    // 只用于卸载/已卸载后的清理，此时组件已不可见，不再弹错误提示。
    void fetch('/api/audio/stop', { method: 'POST' }).catch(() => {})
  }

  function scheduleReset(event: SoundEvent, delayMs: number): void {
    clearResetTimer()
    resetTimer = setTimeout(() => {
      if (previewingEvent.value === event) {
        previewingEvent.value = null
      }
      resetTimer = null
    }, delayMs)
  }

  async function stopPreview(): Promise<boolean> {
    try {
      const response = await fetch('/api/audio/stop', { method: 'POST' })
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }
      const result = await response.json()
      if (result?.stopped === false) {
        throw new Error('停止试音失败')
      }
      clearResetTimer()
      previewingEvent.value = null
      return true
    } catch (error: unknown) {
      useToast().reportError('停止试音', error)
      return false
    }
  }

  async function togglePreview(event: SoundEvent, sound: string): Promise<void> {
    if (disposed || previewPendingEvent.value !== null) return
    // 在第一个 await 之前就置位，保证 stop 阶段也不能被重复点击绕过。
    previewPendingEvent.value = event
    try {
      if (previewingEvent.value === event) {
        await stopPreview()
        return
      }
      // 同一时间只保留一个试听状态，切换事件时先停掉上一个。
      if (previewingEvent.value !== null) {
        const stopped = await stopPreview()
        if (!stopped || disposed) return
      }
      const response = await fetch('/api/audio/preview', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ event, sound }),
      })
      if (!response.ok) {
        throw new Error(await readErrorDetail(response))
      }
      const result = await response.json()
      if (disposed) {
        // 请求返回前已离开设置页；后端可能已经起播，补发一次停止。
        requestStopSilently()
        return
      }
      if (!result.played) {
        useToast().info(result.message || '无法试音')
        return
      }
      previewingEvent.value = event
      const delayMs = isPositiveFiniteNumber(result.duration_ms)
        ? result.duration_ms + PREVIEW_RESET_MARGIN_MS
        : UNKNOWN_DURATION_FALLBACK_MS
      scheduleReset(event, delayMs)
    } catch (error: unknown) {
      if (!disposed) {
        useToast().reportError('试音失败', error)
      }
    } finally {
      previewPendingEvent.value = null
    }
  }

  function dispose(): void {
    if (disposed) return
    disposed = true
    clearResetTimer()
    const wasActive = previewingEvent.value !== null || previewPendingEvent.value !== null
    previewingEvent.value = null
    previewPendingEvent.value = null
    if (wasActive) {
      // 离开设置页时停止仍在播放或在途的试音，避免声音留在后台且无法中断。
      requestStopSilently()
    }
  }

  return {
    previewingEvent,
    previewPendingEvent,
    togglePreview,
    dispose,
  }
}
