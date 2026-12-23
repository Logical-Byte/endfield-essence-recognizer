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
const changelogDialogOpen = ref(false)
const changelogDialogMode = ref<ChangelogDialogMode>('history')
const changelogDialogEntries = ref<ChangelogEntry[]>([])
let fetchPromise: Promise<void> | null = null
let pendingSeenVersion: string | null = null

async function fetchChangelog(): Promise<void> {
  if (changelogLoaded.value) return
  if (fetchPromise) return fetchPromise
  fetchPromise = (async () => {
    try {
      const response = await fetch('/api/changelog')
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }
      const result = await response.json()
      changelogEntries.value = Array.isArray(result.entries) ? result.entries : []
      changelogLoaded.value = true
    } catch (error) {
      console.warn('读取更新日志失败', error)
    } finally {
      fetchPromise = null
    }
  })()
  return fetchPromise
}

async function fetchCurrentVersion(): Promise<string | null> {
  try {
    const response = await fetch('/api/version')
    if (!response.ok) return null
    const version = await response.json()
    return typeof version === 'string' && version ? version : null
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
  await fetchChangelog()
  if (!changelogLoaded.value) return

  const currentVersion = await fetchCurrentVersion()
  if (!currentVersion) return

  const current = normalizeVersion(currentVersion)
  const lastSeen = normalizeVersion(safeLoadJson<string>(CHANGELOG_LAST_SEEN_STORAGE_KEY, ''))
  if (!lastSeen) {
    // 全新安装不展示历史更新内容，只记录当前版本作为基线。
    safeSetJson(CHANGELOG_LAST_SEEN_STORAGE_KEY, current)
    return
  }
  if (lastSeen === current) return

  const entries = selectUpdateEntries(changelogEntries.value, current, lastSeen)
  if (entries.length === 0) return

  changelogDialogEntries.value = entries
  changelogDialogMode.value = 'update'
  pendingSeenVersion = current
  changelogDialogOpen.value = true
}

async function openChangelogHistory(): Promise<void> {
  await fetchChangelog()
  changelogDialogEntries.value = changelogEntries.value.filter((entry) => entry.version !== null)
  changelogDialogMode.value = 'history'
  pendingSeenVersion = null
  changelogDialogOpen.value = true
}

function closeChangelogDialog(): void {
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
  changelogDialogOpen.value = false
  changelogDialogMode.value = 'history'
  changelogDialogEntries.value = []
  fetchPromise = null
  pendingSeenVersion = null
}

export function useChangelog() {
  return {
    changelogLoaded,
    changelogDialogOpen,
    changelogDialogMode,
    changelogDialogEntries,
    fetchChangelog,
    checkForChangelogUpdate,
    openChangelogHistory,
    closeChangelogDialog,
  }
}
