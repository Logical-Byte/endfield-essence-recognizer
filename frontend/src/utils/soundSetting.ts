/** 完成提示音默认关闭；只有配置显式为 true 才开启。 */
export const DEFAULT_COMPLETE_SOUND_ENABLED = false

/** 将配置中的完成提示音开关归一化为布尔值，避免字符串或空值被当成开启。 */
export function resolveCompleteSoundEnabled(value: unknown): boolean {
  return value === true
}
