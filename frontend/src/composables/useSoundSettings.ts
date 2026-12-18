import { ref } from 'vue'
import { useToast } from './useToast'

/**
 * 提示音总开关的全局共享状态。
 *
 * 顶栏按钮与设置页必须共用同一份状态：设置页会自动整份回写配置，如果它自己
 * 保留一份加载时的旧值，顶栏切换后只需在设置页改任意一项就会把总开关覆盖回去。
 */
const soundEnabled = ref(true)
const soundSettingLoaded = ref(false)
const soundTogglePending = ref(false)
let fetchPromise: Promise<void> | null = null

async function fetchSoundEnabled(): Promise<void> {
  if (soundSettingLoaded.value) return
  if (fetchPromise) return fetchPromise
  fetchPromise = (async () => {
    try {
      const response = await fetch('/api/config')
      if (!response.ok) return
      const result = await response.json()
      soundEnabled.value = result.sound_enabled !== false
    } catch (error) {
      console.error('Failed to fetch sound setting:', error)
    } finally {
      soundSettingLoaded.value = true
      fetchPromise = null
    }
  })()
  return fetchPromise
}

/** 用配置加载结果同步共享状态，不触发额外的请求。 */
function syncSoundEnabled(value: boolean): void {
  if (soundTogglePending.value) return
  soundEnabled.value = value
  soundSettingLoaded.value = true
}

async function updateSoundEnabled(next: boolean): Promise<void> {
  if (soundTogglePending.value) return
  const previous = soundEnabled.value
  soundEnabled.value = next
  soundTogglePending.value = true
  try {
    const response = await fetch('/api/audio/sound_enabled', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ enabled: next }),
    })
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }
    const result = await response.json()
    soundEnabled.value = result.sound_enabled !== false
  } catch (error: unknown) {
    soundEnabled.value = previous
    useToast().reportError('切换提示音', error)
  } finally {
    soundTogglePending.value = false
  }
}

async function toggleSoundEnabled(): Promise<void> {
  if (!soundSettingLoaded.value || soundTogglePending.value) return
  await updateSoundEnabled(!soundEnabled.value)
}

export function useSoundSettings() {
  return {
    soundEnabled,
    soundSettingLoaded,
    soundTogglePending,
    fetchSoundEnabled,
    syncSoundEnabled,
    updateSoundEnabled,
    toggleSoundEnabled,
  }
}
