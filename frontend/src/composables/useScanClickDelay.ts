import { ref } from 'vue'
import { clampNumber } from '@/utils/clamp'

export const SCAN_CLICK_DELAY_DEFAULT_MS = 300
export const SCAN_CLICK_DELAY_MIN_MS = 0
export const SCAN_CLICK_DELAY_MAX_MS = 5000
export const SCAN_CLICK_DELAY_DEBOUNCE_MS = 500

/**
 * 单个「点击基质后的等待时间」输入状态。
 *
 * 输入框里的值（input）与已提交、参与整份配置自动保存的值（value）分开：
 * 手动输入按防抖提交，失焦/按钮立即提交；非法输入回退到已提交值，越界值
 * 收敛到允许范围。
 */
function createClickDelayField() {
  /** 输入框里正在编辑的值，可能尚未提交 */
  const input = ref<number | string>(SCAN_CLICK_DELAY_DEFAULT_MS)
  /** 已提交、参与自动保存的值 */
  const value = ref(SCAN_CLICK_DELAY_DEFAULT_MS)
  let commitTimer: ReturnType<typeof setTimeout> | null = null

  function clearCommitTimer(): void {
    if (commitTimer !== null) {
      clearTimeout(commitTimer)
      commitTimer = null
    }
  }

  /** 提交当前输入值；非法输入回退到已保存值，越界值收敛到允许范围。 */
  function commit(nextValue: number | string = input.value): void {
    clearCommitTimer()
    const next = clampNumber(
      nextValue,
      SCAN_CLICK_DELAY_MIN_MS,
      SCAN_CLICK_DELAY_MAX_MS,
      value.value,
    )
    input.value = next
    value.value = next
  }

  function onInput(nextValue: string | number | null): void {
    input.value = nextValue ?? ''
    clearCommitTimer()
    // 手动输入时防抖，避免每敲一位就保存一次并刷屏后端访问日志。
    commitTimer = setTimeout(() => {
      commitTimer = null
      commit()
    }, SCAN_CLICK_DELAY_DEBOUNCE_MS)
  }

  function adjust(delta: number): void {
    const current = clampNumber(
      input.value,
      SCAN_CLICK_DELAY_MIN_MS,
      SCAN_CLICK_DELAY_MAX_MS,
      value.value,
    )
    commit(current + delta)
  }

  function reset(): void {
    commit(SCAN_CLICK_DELAY_DEFAULT_MS)
  }

  /** 从后端配置加载值；0 是合法值，缺省才回退默认值。 */
  function load(raw: number | null | undefined): void {
    clearCommitTimer()
    value.value = clampNumber(
      raw ?? SCAN_CLICK_DELAY_DEFAULT_MS,
      SCAN_CLICK_DELAY_MIN_MS,
      SCAN_CLICK_DELAY_MAX_MS,
      SCAN_CLICK_DELAY_DEFAULT_MS,
    )
    input.value = value.value
  }

  /** 提交防抖中尚未落盘的值；有变化返回 true，无变化或没有等待中的输入返回 false。 */
  function flushPending(): boolean {
    if (commitTimer === null) return false
    const previous = value.value
    commit()
    return value.value !== previous
  }

  /** 是否有防抖中尚未提交的输入。 */
  function hasPending(): boolean {
    return commitTimer !== null
  }

  /** 丢弃防抖中尚未提交的输入（例如配置未加载完成就离开页面）。 */
  function dispose(): void {
    clearCommitTimer()
  }

  return {
    input,
    value,
    load,
    commit,
    onInput,
    adjust,
    reset,
    flushPending,
    hasPending,
    dispose,
  }
}

/**
 * 设置页「点击基质后的等待时间」输入状态。
 *
 * Windows 客户端与云·终末地浏览器各维护一份独立状态，保存时一起提交；
 * 离开页面或关闭窗口时任一字段有等待中的输入都需要补提交。
 */
export function useScanClickDelay() {
  const windows = createClickDelayField()
  const cloud = createClickDelayField()

  function load(windowsRaw: number | null | undefined, cloudRaw: number | null | undefined): void {
    windows.load(windowsRaw)
    cloud.load(cloudRaw)
  }

  /** 提交任一字段防抖中尚未落盘的值，有变化返回 true。 */
  function flushPending(): boolean {
    const windowsChanged = windows.flushPending()
    const cloudChanged = cloud.flushPending()
    return windowsChanged || cloudChanged
  }

  /** 任一字段是否有防抖中尚未提交的输入。 */
  function hasPending(): boolean {
    return windows.hasPending() || cloud.hasPending()
  }

  /** 丢弃任一字段防抖中尚未提交的输入。 */
  function dispose(): void {
    windows.dispose()
    cloud.dispose()
  }

  return { windows, cloud, load, flushPending, hasPending, dispose }
}
