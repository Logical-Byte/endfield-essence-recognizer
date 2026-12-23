/** 更新日志条目，与后端 /api/changelog 返回结构一致。 */
export interface ChangelogSection {
  title: string
  items: string[]
}

export interface ChangelogEntry {
  version: string | null
  date: string | null
  unreleased: boolean
  sections: ChangelogSection[]
}

export const CHANGELOG_LAST_SEEN_STORAGE_KEY = 'changelogLastSeenVersion'

/** 去掉版本号前可能出现的 v 前缀。 */
export function normalizeVersion(version: string): string {
  return version.trim().replace(/^[vV]/, '')
}

/**
 * 从按版本倒序排列的更新日志中选出升级后需要提示的条目。
 *
 * 返回「上次看到的版本之后、当前版本之前（含当前版本）」的条目；
 * 没有已读版本或已读版本不在日志中时只返回当前版本条目；
 * 已是最新、降级或当前版本没有日志时返回空数组。
 */
export function selectUpdateEntries(
  entries: ChangelogEntry[],
  currentVersion: string,
  lastSeenVersion: string,
): ChangelogEntry[] {
  const current = normalizeVersion(currentVersion)
  const lastSeen = normalizeVersion(lastSeenVersion)
  const currentIndex = entries.findIndex((entry) => entry.version === current)
  if (currentIndex === -1) return []
  const currentEntry = entries[currentIndex]
  if (!currentEntry) return []
  if (!lastSeen) return [currentEntry]

  const lastSeenIndex = entries.findIndex((entry) => entry.version === lastSeen)
  if (lastSeenIndex === -1) return [currentEntry]
  if (lastSeenIndex <= currentIndex) return []
  return entries.slice(currentIndex, lastSeenIndex)
}
