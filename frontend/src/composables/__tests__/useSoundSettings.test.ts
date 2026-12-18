import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { __resetSoundSettingsForTests, useSoundSettings } from '../useSoundSettings'
import { useToast } from '../useToast'

function mockResponse(body: unknown, ok = true, status = 200): Response {
  return {
    ok,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response
}

describe('useSoundSettings', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    __resetSoundSettingsForTests()
    useToast().clear()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('fetchSoundEnabled 同步服务端总开关', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ sound_enabled: false }))
    const { fetchSoundEnabled, soundEnabled, soundSettingLoaded } = useSoundSettings()

    await fetchSoundEnabled()

    expect(soundEnabled.value).toBe(false)
    expect(soundSettingLoaded.value).toBe(true)
  })

  it('切换失败时回滚并提示', async () => {
    fetchMock.mockResolvedValueOnce(mockResponse({ detail: 'disk full' }, false, 500))
    const { syncSoundEnabled, updateSoundEnabled, soundEnabled, soundTogglePending } =
      useSoundSettings()
    syncSoundEnabled(true)

    await updateSoundEnabled(false)

    expect(soundEnabled.value).toBe(true)
    expect(soundTogglePending.value).toBe(false)
    expect(useToast().messages.value.at(-1)?.level).toBe('error')
  })

  it('提交中的重复切换会被忽略', async () => {
    let resolveRequest: (response: Response) => void = () => {}
    fetchMock.mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        resolveRequest = resolve
      }),
    )
    const { syncSoundEnabled, updateSoundEnabled, soundEnabled, soundTogglePending } =
      useSoundSettings()
    syncSoundEnabled(true)

    const first = updateSoundEnabled(false)
    expect(soundEnabled.value).toBe(false)
    expect(soundTogglePending.value).toBe(true)
    await updateSoundEnabled(true)
    expect(soundEnabled.value).toBe(false)

    resolveRequest(mockResponse({ sound_enabled: false }))
    await first
    expect(soundTogglePending.value).toBe(false)
  })

  it('较早的配置请求不会覆盖已完成的切换', async () => {
    let resolveConfig: (response: Response) => void = () => {}
    fetchMock.mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        resolveConfig = resolve
      }),
    )
    fetchMock.mockResolvedValueOnce(mockResponse({ sound_enabled: true }))
    const { fetchSoundEnabled, updateSoundEnabled, soundEnabled } = useSoundSettings()

    const fetchPromise = fetchSoundEnabled()
    await updateSoundEnabled(true)
    resolveConfig(mockResponse({ sound_enabled: false }))
    await fetchPromise

    expect(soundEnabled.value).toBe(true)
  })
})
