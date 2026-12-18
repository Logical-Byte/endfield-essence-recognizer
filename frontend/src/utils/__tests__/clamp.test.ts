import { describe, expect, it } from 'vitest'
import { clampNumber } from '@/utils/clamp'

describe('clampNumber', () => {
  it('保留合法的 0 值', () => {
    expect(clampNumber(0, 0, 216, 12)).toBe(0)
    expect(clampNumber('0', 0, 2730, 180)).toBe(0)
  })

  it('空字符串与非有限数值回退默认值', () => {
    expect(clampNumber('', 0, 216, 12)).toBe(12)
    expect(clampNumber(Number.NaN, 0, 216, 12)).toBe(12)
    expect(clampNumber(Number.POSITIVE_INFINITY, 0, 216, 12)).toBe(12)
    expect(clampNumber('not-a-number', 0, 216, 12)).toBe(12)
  })

  it('按后端可达范围收敛上下界', () => {
    expect(clampNumber(220, 0, 216, 12)).toBe(216)
    expect(clampNumber(-1, 0, 216, 12)).toBe(0)
    expect(clampNumber(2800, 0, 2730, 180)).toBe(2730)
    expect(clampNumber('12', 0, 216, 12)).toBe(12)
  })

  it('小数四舍五入为后端要求的整数', () => {
    expect(clampNumber(12.5, 0, 216, 12)).toBe(13)
    expect(clampNumber('176.4', 0, 216, 12)).toBe(176)
    expect(clampNumber(216.6, 0, 216, 12)).toBe(216)
  })
})
