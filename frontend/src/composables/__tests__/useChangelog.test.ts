import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { __resetChangelogForTests, useChangelog } from '../useChangelog'

function mockResponse(body: unknown, ok = true, status = 200): Response {
  return {
    ok,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response
}

const entries = [
  {
    version: null,
    date: null,
    unreleased: true,
    sections: [{ title: '新增', items: ['未发布内容'] }],
  },
  {
    version: '1.6.0',
    date: '2026-12-23',
    unreleased: false,
    sections: [{ title: '新增', items: ['新功能'] }],
  },
  {
    version: '1.5.0',
    date: '2026-11-21',
    unreleased: false,
    sections: [{ title: '修复', items: ['修复'] }],
  },
]

describe('useChangelog', () => {
  const fetchMock = vi.fn()
  let storage: Map<string, string>

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    storage = new Map()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => {
        storage.set(key, value)
      },
      removeItem: (key: string) => {
        storage.delete(key)
      },
    })
    __resetChangelogForTests()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  function mockApi(version = '1.6.0'): void {
    fetchMock.mockImplementation((url: string) => {
      if (url === '/api/changelog') return Promise.resolve(mockResponse({ entries }))
      if (url === '/api/version') return Promise.resolve(mockResponse(version))
      return Promise.reject(new Error(`unexpected url: ${url}`))
    })
  }

  it('没有已读记录时只提示当前版本，关闭后记录已读版本', async () => {
    mockApi()
    const {
      checkForChangelogUpdate,
      changelogDialogOpen,
      changelogDialogEntries,
      closeChangelogDialog,
    } = useChangelog()

    await checkForChangelogUpdate()

    expect(changelogDialogOpen.value).toBe(true)
    expect(changelogDialogEntries.value.map((entry) => entry.version)).toEqual(['1.6.0'])

    closeChangelogDialog()
    expect(storage.get('changelogLastSeenVersion')).toBe('"1.6.0"')
  })

  it('升级后弹出新增版本内容，关闭后记录已读版本', async () => {
    storage.set('changelogLastSeenVersion', JSON.stringify('1.5.0'))
    mockApi()
    const {
      checkForChangelogUpdate,
      changelogDialogOpen,
      changelogDialogEntries,
      closeChangelogDialog,
    } = useChangelog()

    await checkForChangelogUpdate()

    expect(changelogDialogOpen.value).toBe(true)
    expect(changelogDialogEntries.value.map((entry) => entry.version)).toEqual(['1.6.0'])

    closeChangelogDialog()
    expect(changelogDialogOpen.value).toBe(false)
    expect(storage.get('changelogLastSeenVersion')).toBe('"1.6.0"')
  })

  it('已记录的当前版本不重复弹窗', async () => {
    storage.set('changelogLastSeenVersion', JSON.stringify('1.6.0'))
    mockApi()
    const { checkForChangelogUpdate, changelogDialogOpen } = useChangelog()

    await checkForChangelogUpdate()

    expect(changelogDialogOpen.value).toBe(false)
  })

  it('版本变化但更新日志缺少当前版本时记录警告', async () => {
    storage.set('changelogLastSeenVersion', JSON.stringify('1.5.0'))
    mockApi('1.7.0')
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const { checkForChangelogUpdate, changelogDialogOpen } = useChangelog()

    await checkForChangelogUpdate()

    expect(changelogDialogOpen.value).toBe(false)
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('1.7.0'))
  })

  it('手动打开历史后启动检查不再覆盖弹窗', async () => {
    mockApi()
    const {
      checkForChangelogUpdate,
      openChangelogHistory,
      changelogDialogMode,
      changelogDialogEntries,
    } = useChangelog()

    const startup = checkForChangelogUpdate()
    await openChangelogHistory()
    await startup

    expect(changelogDialogMode.value).toBe('history')
    expect(changelogDialogEntries.value.map((entry) => entry.version)).toEqual(['1.6.0', '1.5.0'])
  })

  it.each(['null', '123', '{}'])(
    '已读版本为非字符串 JSON（%s）时按未记录处理',
    async (storedValue) => {
      storage.set('changelogLastSeenVersion', storedValue)
      mockApi()
      const { checkForChangelogUpdate, changelogDialogOpen } = useChangelog()

      await expect(checkForChangelogUpdate()).resolves.toBeUndefined()

      expect(changelogDialogOpen.value).toBe(true)
    },
  )

  it('日志接口失败时不弹窗也不记录版本', async () => {
    storage.set('changelogLastSeenVersion', JSON.stringify('1.5.0'))
    fetchMock.mockRejectedValueOnce(new Error('backend unavailable'))
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const { checkForChangelogUpdate, changelogDialogOpen } = useChangelog()

    await checkForChangelogUpdate()

    expect(changelogDialogOpen.value).toBe(false)
    expect(storage.get('changelogLastSeenVersion')).toBe('"1.5.0"')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('日志接口超时会结束等待并进入错误态', async () => {
    vi.useFakeTimers()
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
        }),
    )
    const { fetchChangelog, changelogError } = useChangelog()

    const pending = fetchChangelog()
    await vi.advanceTimersByTimeAsync(10_000)

    await expect(pending).resolves.toBe(false)
    expect(changelogError.value).toBe('读取更新日志失败，请重试')
  })

  it('版本接口超时时启动检查结束且不弹窗', async () => {
    vi.useFakeTimers()
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    fetchMock.mockImplementation((url: string, init?: RequestInit) => {
      if (url === '/api/changelog') return Promise.resolve(mockResponse({ entries }))
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
      })
    })
    const { checkForChangelogUpdate, changelogDialogOpen } = useChangelog()

    const pending = checkForChangelogUpdate()
    await vi.advanceTimersByTimeAsync(10_000)

    await expect(pending).resolves.toBeUndefined()
    expect(changelogDialogOpen.value).toBe(false)
  })

  it('打开历史时加载失败显示错误态且可重试', async () => {
    fetchMock
      .mockRejectedValueOnce(new Error('backend unavailable'))
      .mockImplementation((url: string) => {
        if (url === '/api/changelog') return Promise.resolve(mockResponse({ entries }))
        return Promise.reject(new Error(`unexpected url: ${url}`))
      })
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const { openChangelogHistory, changelogDialogOpen, changelogDialogEntries, changelogError } =
      useChangelog()

    await openChangelogHistory()

    expect(changelogDialogOpen.value).toBe(true)
    expect(changelogDialogEntries.value).toEqual([])
    expect(changelogError.value).toBeTruthy()

    await openChangelogHistory()

    expect(changelogError.value).toBeNull()
    expect(changelogDialogEntries.value).toHaveLength(2)
  })

  it('重试加载期间关闭弹窗后不会再次打开', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    fetchMock.mockRejectedValueOnce(new Error('backend unavailable'))
    let resolveRetry: (response: Response) => void = () => {}

    const { openChangelogHistory, closeChangelogDialog, changelogDialogOpen } = useChangelog()

    await openChangelogHistory()
    expect(changelogDialogOpen.value).toBe(true)

    fetchMock.mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          resolveRetry = resolve
        }),
    )
    const retry = openChangelogHistory()
    closeChangelogDialog()
    resolveRetry(mockResponse({ entries }))
    await retry

    expect(changelogDialogOpen.value).toBe(false)
  })

  it('打开历史日志时展示全部条目，且不改动已读版本', async () => {
    storage.set('changelogLastSeenVersion', JSON.stringify('1.5.0'))
    mockApi()
    const {
      openChangelogHistory,
      changelogDialogOpen,
      changelogDialogEntries,
      closeChangelogDialog,
    } = useChangelog()

    await openChangelogHistory()
    closeChangelogDialog()

    expect(changelogDialogOpen.value).toBe(false)
    expect(changelogDialogEntries.value).toHaveLength(2)
    expect(storage.get('changelogLastSeenVersion')).toBe('"1.5.0"')
  })
})
