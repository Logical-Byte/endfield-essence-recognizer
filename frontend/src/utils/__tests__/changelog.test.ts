import { describe, expect, it } from 'vitest'
import { type ChangelogEntry, normalizeVersion, selectUpdateEntries } from '../changelog'

function entry(version: string | null): ChangelogEntry {
  return { version, date: null, unreleased: version === null, sections: [] }
}

describe('selectUpdateEntries', () => {
  const entries = [entry(null), entry('2.0.0'), entry('1.6.0'), entry('1.5.0'), entry('1.4.0')]

  it('展示上次看到版本之后、当前版本之前的条目', () => {
    const selected = selectUpdateEntries(entries, '1.6.0', '1.4.0')

    expect(selected.map((item) => item.version)).toEqual(['1.6.0', '1.5.0'])
  })

  it('当前版本没有日志条目时不展示', () => {
    expect(selectUpdateEntries(entries, '1.7.0', '1.4.0')).toEqual([])
  })

  it('已是最新或降级时不展示', () => {
    expect(selectUpdateEntries(entries, '1.5.0', '1.5.0')).toEqual([])
    expect(selectUpdateEntries(entries, '1.4.0', '1.6.0')).toEqual([])
  })

  it('上次版本不在日志中时只展示当前版本', () => {
    const selected = selectUpdateEntries(entries, '1.6.0', '0.9.0')

    expect(selected.map((item) => item.version)).toEqual(['1.6.0'])
  })

  it('没有已读版本时只展示当前版本', () => {
    const selected = selectUpdateEntries(entries, '1.6.0', '')

    expect(selected.map((item) => item.version)).toEqual(['1.6.0'])
  })

  it('比较版本号时忽略 v 前缀', () => {
    expect(selectUpdateEntries(entries, 'v1.6.0', 'v1.4.0')).toHaveLength(2)
    expect(normalizeVersion(' V1.2.3 ')).toBe('1.2.3')
  })

  it('条目顺序错乱时仍按版本倒序选择', () => {
    const shuffled = [entry('1.4.0'), entry('1.6.0'), entry(null), entry('1.5.0')]

    const selected = selectUpdateEntries(shuffled, '1.6.0', '1.4.0')

    expect(selected.map((item) => item.version)).toEqual(['1.6.0', '1.5.0'])
  })
})
