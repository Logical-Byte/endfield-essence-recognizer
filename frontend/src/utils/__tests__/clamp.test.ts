import { describe, expect, it } from 'vitest'
import { clampNumber } from '@/utils/clamp'

describe('clampNumber', () => {
  it('保留合法的 0 值', () => {
    expect(clampNumber(0, 0, 177, 12)).toBe(0)
    expect(clampNumber('0', 0, 2240, 180)).toBe(0)
  })

  it('空字符串与非有限数值回退默认值', () => {
    expect(clampNumber('', 0, 177, 12)).toBe(12)
    expect(clampNumber(Number.NaN, 0, 177, 12)).toBe(12)
    expect(clampNumber(Number.POSITIVE_INFINITY, 0, 177, 12)).toBe(12)
    expect(clampNumber('not-a-number', 0, 177, 12)).toBe(12)
  })

  it('按后端可达范围收敛上下界', () => {
    expect(clampNumber(180, 0, 177, 12)).toBe(177)
    expect(clampNumber(-1, 0, 177, 12)).toBe(0)
    expect(clampNumber(2300, 0, 2240, 180)).toBe(2240)
    expect(clampNumber('12', 0, 177, 12)).toBe(12)
  })
})
