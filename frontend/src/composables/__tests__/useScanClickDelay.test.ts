import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  SCAN_CLICK_DELAY_DEBOUNCE_MS,
  SCAN_CLICK_DELAY_DEFAULT_MS,
  SCAN_CLICK_DELAY_MAX_MS,
  useScanClickDelay,
} from '../useScanClickDelay'

function createField() {
  return useScanClickDelay().windows
}

describe('useScanClickDelay', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('load 保留 0、收敛越界，缺省回退默认值', () => {
    const { input, value, load } = createField()

    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    load(0)
    expect(value.value).toBe(0)
    expect(input.value).toBe(0)

    load(SCAN_CLICK_DELAY_MAX_MS + 1)
    expect(value.value).toBe(SCAN_CLICK_DELAY_MAX_MS)
    expect(input.value).toBe(SCAN_CLICK_DELAY_MAX_MS)

    load(null)
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)
    expect(input.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    load(1234)
    expect(value.value).toBe(1234)
    expect(input.value).toBe(1234)
  })

  it('手动输入防抖后提交，连续输入只提交最后一次且 0 不被吞掉', () => {
    const { input, value, onInput } = createField()

    onInput('1')
    vi.advanceTimersByTime(300)
    onInput('0')
    expect(input.value).toBe('0')
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS - 1)
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    vi.advanceTimersByTime(1)
    expect(value.value).toBe(0)
    expect(input.value).toBe(0)
  })

  it('非法输入回退到已提交值，越界收敛，小数四舍五入', () => {
    const { commit, input, onInput, value } = createField()

    commit(450)
    onInput('')
    commit()
    expect(value.value).toBe(450)
    expect(input.value).toBe(450)

    onInput('not-a-number')
    commit()
    expect(value.value).toBe(450)
    expect(input.value).toBe(450)

    onInput('12.6')
    commit()
    expect(value.value).toBe(13)

    onInput(String(SCAN_CLICK_DELAY_MAX_MS + 10))
    commit()
    expect(value.value).toBe(SCAN_CLICK_DELAY_MAX_MS)

    onInput('-1')
    commit()
    expect(value.value).toBe(0)
  })

  it('按钮按当前输入值增减，恢复默认立即提交', () => {
    const { adjust, input, onInput, reset, value } = createField()

    onInput('600')
    adjust(-50)
    expect(value.value).toBe(550)
    expect(input.value).toBe(550)

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(value.value).toBe(550)

    adjust(100)
    expect(value.value).toBe(650)

    reset()
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)
    expect(input.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    adjust(10_000)
    expect(value.value).toBe(SCAN_CLICK_DELAY_MAX_MS)
  })

  it('flushPending 提交等待中的输入并清理定时器', () => {
    const { flushPending, input, onInput, value } = createField()

    expect(flushPending()).toBe(false)

    onInput('1234')
    expect(flushPending()).toBe(true)
    expect(value.value).toBe(1234)
    expect(input.value).toBe(1234)

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(value.value).toBe(1234)
  })

  it('flushPending 对无变化的输入返回 false，并仍清理定时器', () => {
    const { flushPending, onInput, value } = createField()

    onInput('300')
    expect(flushPending()).toBe(false)
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)
  })

  it('load 丢弃此前等待中的手动输入', () => {
    const { input, load, onInput, value } = createField()

    onInput('800')
    load(1234)

    expect(value.value).toBe(1234)
    expect(input.value).toBe(1234)

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(value.value).toBe(1234)
  })

  it('dispose 丢弃等待中的输入，之后不再提交', () => {
    const { dispose, input, onInput, value } = createField()

    onInput('1200')
    dispose()

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)
    expect(input.value).toBe('1200')
  })

  it('hasPending 反映是否有等待提交的输入', () => {
    const { hasPending, onInput } = createField()

    expect(hasPending()).toBe(false)

    onInput('800')
    expect(hasPending()).toBe(true)

    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(hasPending()).toBe(false)
  })

  it('Windows 与云游戏字段独立加载和提交', () => {
    const { windows, cloud, load } = useScanClickDelay()

    load(120, 650)
    expect(windows.value.value).toBe(120)
    expect(cloud.value.value).toBe(650)

    windows.onInput('200')
    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(windows.value.value).toBe(200)
    expect(cloud.value.value).toBe(650)

    load(0, undefined)
    expect(windows.value.value).toBe(0)
    expect(cloud.value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)
  })

  it('flushPending 提交任一字段等待中的输入并返回是否有变化', () => {
    const { windows, cloud, flushPending } = useScanClickDelay()

    expect(flushPending()).toBe(false)

    cloud.onInput('900')
    expect(flushPending()).toBe(true)
    expect(cloud.value.value).toBe(900)
    expect(windows.value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)

    windows.onInput('200')
    expect(flushPending()).toBe(true)
    expect(windows.value.value).toBe(200)
    expect(cloud.value.value).toBe(900)
  })

  it('hasPending 与 dispose 覆盖两个字段', () => {
    const { windows, cloud, hasPending, dispose } = useScanClickDelay()

    windows.onInput('200')
    expect(hasPending()).toBe(true)
    dispose()
    expect(hasPending()).toBe(false)

    cloud.onInput('900')
    expect(hasPending()).toBe(true)
    dispose()
    vi.advanceTimersByTime(SCAN_CLICK_DELAY_DEBOUNCE_MS)
    expect(cloud.value.value).toBe(SCAN_CLICK_DELAY_DEFAULT_MS)
  })
})
