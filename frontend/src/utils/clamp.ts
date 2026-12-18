/**
 * 把整数型设置收敛到 [min, max]，小数按四舍五入取整。
 *
 * 空字符串和非有限数值使用默认值；0 是合法值，不能用 `||` 回退默认值
 * （例如概率和值、冷却脂消耗的阈值允许 0）。
 */
export function clampNumber(
  value: number | string,
  min: number,
  max: number,
  fallback: number,
): number {
  const numeric = typeof value === 'number' ? value : Number(value)
  if (value === '' || !Number.isFinite(numeric)) return fallback
  return Math.round(Math.min(max, Math.max(min, numeric)))
}
