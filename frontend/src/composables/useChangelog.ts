import { ref } from 'vue'
import {
  CHANGELOG_LAST_SEEN_STORAGE_KEY,
  type ChangelogEntry,
  normalizeVersion,
  selectUpdateEntries,
} from '@/utils/changelog'
import { safeLoadJson, safeSetJson } from '@/utils/safeStorage'

export type ChangelogDialogMode = 'update' | 'history'

const changelogEntries = ref<ChangelogEntry[]>([])
const changelogLoaded = ref(false)
const changelogError = ref<string | null>(null)
const changelogDialogOpen = ref(false)
const changelogDialogMode = ref<ChangelogDialogMode>('history')
const changelogDialogEntries = ref<ChangelogEntry[]>([])
let fetchPromise: Promise<boolean> | null = null
let pendingSeenVersion: string | null = null
let dialogRequestToken = 0

const API_REQUEST_TIMEOUT_MS = 10_000

async function fetchJsonWithTimeout(url: string): Promise<{ response: Response; data: unknown }> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), API_REQUEST_TIMEOUT_MS)
  try {
    const response = await fetch(url, { signal: controller.signal })
    const data: unknown = await response.json()
    return { response, data }
  } finally {
    clearTimeout(timeoutId)
  }
}

async function fetchChangelog(): Promise<boolean> {
  if (changelogLoaded.value) return true
  if (fetchPromise) return fetchPromise
  fetchPromise = (async () => {
    try {
      const { response, data } = await fetchJsonWithTimeout('/api/changelog')
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }
      const result = data as { entries?: unknown } | null
      const entries = result?.entries
      changelogEntries.value = Array.isArray(entries) ? (entries as ChangelogEntry[]) : []
      changelogLoaded.value = true
      changelogError.value = null
      return true
    } catch (error) {
      console.warn('读取更新日志失败', error)
      changelogError.value = '读取更新日志失败，请重试'
      return false
    } finally {
      fetchPromise = null
    }
  })()
  return fetchPromise
}

async function fetchCurrentVersion(): Promise<string | null> {
  try {
    const { response, data } = await fetchJsonWithTimeout('/api/version')
    if (!response.ok) return null
    return typeof data === 'string' && data ? data : null
  } catch (error) {
    console.warn('读取当前版本失败', error)
    return null
  }
}

/**
 * 启动时检查本地更新日志；仅当当前版本与上次记录不同，且日志中
 * 有对应版本条目时弹出一次更新内容。
 */
async function checkForChangelogUpdate(): Promise<void> {
  const requestToken = ++dialogRequestToken
  const loaded = await fetchChangelog()
  if (!loaded) return

  const currentVersion = await fetchCurrentVersion()
  if (requestToken !== dialogRequestToken) return
  if (!currentVersion) return

  const current = normalizeVersion(currentVersion)
  const storedLastSeen = safeLoadJson<unknown>(CHANGELOG_LAST_SEEN_STORAGE_KEY, '')
  const lastSeen = typeof storedLastSeen === 'string' ? normalizeVersion(storedLastSeen) : ''
  if (lastSeen === current) return

  const entries = selectUpdateEntries(changelogEntries.value, current, lastSeen)
  if (entries.length === 0) {
    if (!changelogEntries.value.some((entry) => entry.version === current)) {
      // 版本已变化但日志里没有对应条目，常见原因是更新包漏带 CHANGELOG.md。
      console.warn(`更新日志中缺少当前版本 ${current} 的条目`)
    }
    return
  }

  changelogDialogEntries.value = entries
  changelogDialogMode.value = 'update'
  pendingSeenVersion = current
  changelogDialogOpen.value = true
}

async function openChangelogHistory(): Promise<void> {
  const requestToken = ++dialogRequestToken
  const loaded = await fetchChangelog()
  if (requestToken !== dialogRequestToken) return
  changelogDialogEntries.value = loaded
    ? changelogEntries.value.filter((entry) => entry.version !== null)
    : []
  changelogDialogMode.value = 'history'
  pendingSeenVersion = null
  changelogDialogOpen.value = true
}

function closeChangelogDialog(): void {
  dialogRequestToken += 1
  changelogDialogOpen.value = false
  if (pendingSeenVersion) {
    safeSetJson(CHANGELOG_LAST_SEEN_STORAGE_KEY, pendingSeenVersion)
    pendingSeenVersion = null
  }
}

/** 仅供测试重置模块级单例状态。 */
export function __resetChangelogForTests(): void {
  changelogEntries.value = []
  changelogLoaded.value = false
  changelogError.value = null
  changelogDialogOpen.value = false
  changelogDialogMode.value = 'history'
  changelogDialogEntries.value = []
  fetchPromise = null
  pendingSeenVersion = null
  dialogRequestToken = 0
}

export function useChangelog() {
  return {
    changelogLoaded,
    changelogError,
    changelogDialogOpen,
    changelogDialogMode,
    changelogDialogEntries,
    fetchChangelog,
    checkForChangelogUpdate,
    openChangelogHistory,
    closeChangelogDialog,
  }
}
