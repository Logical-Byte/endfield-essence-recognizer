import { describe, expect, it } from 'vitest'
import { DEFAULT_COMPLETE_SOUND_ENABLED, resolveCompleteSoundEnabled } from '../soundSetting'

describe('soundSetting', () => {
  it('完成提示音默认关闭', () => {
    expect(DEFAULT_COMPLETE_SOUND_ENABLED).toBe(false)
  })

  it('只有显式 true 才开启完成提示音', () => {
    expect(resolveCompleteSoundEnabled(true)).toBe(true)
    expect(resolveCompleteSoundEnabled(false)).toBe(false)
    for (const value of [undefined, null, 0, 1, 'true', 'false', '']) {
      expect(resolveCompleteSoundEnabled(value)).toBe(false)
    }
  })
})
