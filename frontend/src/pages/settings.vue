<template>
  <v-container>
    <v-expansion-panels color="primary-darken-1" :model-value="[0, 1, 2, 3, 4, 5]" multiple>
      <!-- Panel 0: 武器基质预设 -->
      <v-expansion-panel :value="0">
        <v-expansion-panel-title>武器基质预设</v-expansion-panel-title>
        <v-expansion-panel-text>
          <h2>将以下武器所对应的基质视为宝藏</h2>
          <h3>按稀有度快捷选择</h3>
          <div class="d-flex flex-row flex-wrap gc-4">
            <v-checkbox
              v-for="rarity in [6, 5, 4, 3]"
              :key="rarity"
              :color="rarityColors[rarity]"
              density="compact"
              hide-details
              :indeterminate="isRarityPartiallySelected(rarity)"
              :model-value="isRarityAllSelected(rarity)"
              @click="raritySelectAll(rarity, !isRarityAllSelected(rarity))"
            >
              <template #label>
                <span :style="{ color: rarityColors[rarity] }">{{ rarity }}★</span>
              </template>
            </v-checkbox>
          </div>
          <v-divider class="my-4" />
          <template v-for="weaponType in sortedWeaponTypes" :key="weaponType.id">
            <h3>
              <v-checkbox
                density="compact"
                hide-details
                :indeterminate="isTypePartiallySelected(weaponType.id)"
                :model-value="isTypeAllSelected(weaponType.id)"
                @click="typeSelectAll(weaponType.id, !isTypeAllSelected(weaponType.id))"
              >
                <template #prepend>
                  <img
                    :alt="weaponType.name"
                    class="group-icon me-2"
                    :src="weaponType.iconUrl"
                    :style="{
                      filter: theme.current.value.dark ? 'none' : 'invert(1)',
                    }"
                  />
                  <h3 class="ma-0">{{ weaponType.name }}</h3>
                </template>
              </v-checkbox>
            </h3>
            <div class="weapon-grid">
              <div
                v-for="weaponId in weaponType.weaponIds"
                :key="weaponId"
                class="d-flex flex-column align-center"
                :class="{
                  'weapon-disabled': !selectedWeaponIds.includes(weaponId),
                }"
              >
                <div
                  class="weapon-item"
                  @click="
                    selectedWeaponIds.includes(weaponId)
                      ? selectedWeaponIds.splice(selectedWeaponIds.indexOf(weaponId), 1)
                      : selectedWeaponIds.push(weaponId)
                  "
                >
                  <v-badge
                    v-if="weaponEssenceCounts[weaponId]"
                    color="primary"
                    :content="weaponEssenceCounts[weaponId]"
                    location="top end"
                  >
                    <item-icon :item-id="weaponId" show-item-name />
                  </v-badge>
                  <item-icon v-else :item-id="weaponId" show-item-name />
                </div>
                <v-tooltip activator="parent" location="bottom">
                  {{ getWeaponStatsDescription(weaponId) }}
                </v-tooltip>
              </div>
            </div>
          </template>
        </v-expansion-panel-text>
      </v-expansion-panel>

      <!-- Panel 1: 宝藏基质判定规则 -->
      <v-expansion-panel :value="1">
        <v-expansion-panel-title>宝藏基质判定规则</v-expansion-panel-title>
        <v-expansion-panel-text>
          <!-- 1-A: 高等级属性判定 -->
          <h2>如果基质的某个词条初始属性较高，也将其视为宝藏</h2>
          <v-row align="center" class="my-4">
            <v-col cols="12" md="4">
              <v-switch
                v-model="highLevelTreasureEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="启用高等级基质属性词条判定"
              />
              <v-radio-group
                v-model="highLevelTreasureMatchMode"
                color="primary"
                density="compact"
                hide-details
                label="满足方式"
              >
                <v-radio label="和：三项齐全且全部 ≥ 设定值" value="all" />
                <v-radio label="或：任一项 ≥ 设定值(推荐)" value="any" />
                <v-radio value="only">
                  <template #label>
                    <div>
                      <span>仅：只检查</span>
                      <v-chip
                        class="mx-1"
                        :color="highLevelTreasureOnlyCheckAttribute ? 'primary' : 'grey'"
                        size="small"
                        :variant="highLevelTreasureOnlyCheckAttribute ? 'flat' : 'outlined'"
                        @click.stop="
                          highLevelTreasureOnlyCheckAttribute = !highLevelTreasureOnlyCheckAttribute
                        "
                        >基础</v-chip
                      >
                      <v-chip
                        class="mx-1"
                        :color="highLevelTreasureOnlyCheckSecondary ? 'primary' : 'grey'"
                        size="small"
                        :variant="highLevelTreasureOnlyCheckSecondary ? 'flat' : 'outlined'"
                        @click.stop="
                          highLevelTreasureOnlyCheckSecondary = !highLevelTreasureOnlyCheckSecondary
                        "
                        >附加</v-chip
                      >
                      <v-chip
                        class="mx-1"
                        :color="highLevelTreasureOnlyCheckSkill ? 'primary' : 'grey'"
                        size="small"
                        :variant="highLevelTreasureOnlyCheckSkill ? 'flat' : 'outlined'"
                        @click.stop="
                          highLevelTreasureOnlyCheckSkill = !highLevelTreasureOnlyCheckSkill
                        "
                        >技能</v-chip
                      >
                      <span>项</span>
                      <div class="text-caption text-medium-emphasis">勾选的类型必须存在且达标</div>
                    </div>
                  </template>
                </v-radio>
                <v-radio label="三项相加：按整体水平判定" value="sum" />
              </v-radio-group>
            </v-col>
            <v-col cols="12" md="8">
              <v-slider
                v-model="highLevelTreasureAttributeThreshold"
                color="primary"
                :disabled="!highLevelTreasureEnabled"
                label="基础属性"
                :max="6"
                :min="1"
                show-ticks="always"
                :step="1"
                thumb-label
                tick-size="4"
                :ticks="{ 1: '+1', 2: '+2', 3: '+3', 4: '+4', 5: '+5', 6: '+6' }"
              >
                <template #thumb-label="{ modelValue }">+{{ modelValue }}</template>
              </v-slider>
              <v-slider
                v-model="highLevelTreasureSecondaryThreshold"
                color="primary"
                :disabled="!highLevelTreasureEnabled"
                label="附加属性"
                :max="6"
                :min="1"
                show-ticks="always"
                :step="1"
                thumb-label
                tick-size="4"
                :ticks="{ 1: '+1', 2: '+2', 3: '+3', 4: '+4', 5: '+5', 6: '+6' }"
              >
                <template #thumb-label="{ modelValue }">+{{ modelValue }}</template>
              </v-slider>
              <v-slider
                v-model="highLevelTreasureSkillThreshold"
                color="primary"
                :disabled="!highLevelTreasureEnabled"
                label="技能属性"
                :max="3"
                :min="1"
                show-ticks="always"
                :step="1"
                thumb-label
                tick-size="4"
                :ticks="{ 1: '+1', 2: '+2', 3: '+3' }"
              >
                <template #thumb-label="{ modelValue }">+{{ modelValue }}</template>
              </v-slider>
            </v-col>
          </v-row>

          <v-expand-transition>
            <div v-if="highLevelTreasureMatchMode === 'only'">
              <v-switch
                v-model="highLevelTreasureOnlyRequireAllStatTypes"
                color="primary"
                density="comfortable"
                :disabled="!highLevelTreasureEnabled"
                hide-details
                label="要求三项属性齐全（基础/附加/技能）"
              />
              <div class="text-caption text-medium-emphasis mb-2">
                关闭：只要求勾选的类型存在且达标；开启：还要求三种属性类型都存在（未勾选的类型只要求存在）。
              </div>
              <v-switch
                v-model="highLevelTreasureOnlyRequireAllEntries"
                color="primary"
                density="comfortable"
                :disabled="!highLevelTreasureEnabled"
                hide-details
                label="「仅」模式下，同类型出现多个词条时要求全部达标"
              />
              <v-alert border="start" class="mb-4" density="compact" type="info" variant="tonal">
                <div>未使用预刻券时，基质可能出现两个及以上的同类型词条。</div>
                <div>关闭此项：同一类型只要有一个词条达到阈值即通过（默认）。</div>
                <div>开启此项：同类型的每个词条都必须达到阈值。</div>
                <div class="mt-2">例：基础+6、附加+2、附加+5，勾选「附加」、阈值 3 时——</div>
                <div>关闭此项=宝藏基质（第三个词条的附加+5 达标）；</div>
                <div>开启此项=养成材料（第二个词条的附加+2 未达标）。</div>
              </v-alert>
            </div>
          </v-expand-transition>

          <v-expand-transition>
            <div v-if="highLevelTreasureMatchMode === 'any'">
              <v-switch
                v-model="highLevelTreasureAnyRequireAllStatTypes"
                color="primary"
                density="comfortable"
                :disabled="!highLevelTreasureEnabled"
                hide-details
                label="要求三项属性齐全（基础/附加/技能）"
              />
              <div class="text-caption text-medium-emphasis mb-4">
                关闭：任一项达到阈值即可；开启：三种属性类型都存在，且至少一项达到阈值。
              </div>
            </div>
          </v-expand-transition>

          <v-expand-transition>
            <div v-if="highLevelTreasureMatchMode === 'sum'">
              <v-switch
                v-model="highLevelTreasureSumRequireAllStatTypes"
                color="primary"
                density="comfortable"
                :disabled="!highLevelTreasureEnabled"
                hide-details
                label="要求三项属性齐全（基础/附加/技能）"
              />
              <div class="text-caption text-medium-emphasis mb-2">
                关闭：只累加已识别的词条；开启：三种属性类型都存在时才参与判定。
              </div>
              <div class="d-flex align-end flex-wrap ga-4">
                <v-radio-group
                  v-model="highLevelTreasureSumMode"
                  class="flex-grow-0"
                  color="primary"
                  density="compact"
                  :disabled="!highLevelTreasureEnabled"
                  hide-details
                  inline
                  label="折算方式"
                >
                  <v-radio label="按等级相加" value="level" />
                  <v-radio label="概率和值" value="weighted" />
                  <v-radio label="冷却脂消耗" value="grease" />
                </v-radio-group>
                <v-text-field
                  v-if="highLevelTreasureSumMode === 'level'"
                  v-model.number="highLevelTreasureSumThreshold"
                  density="compact"
                  :disabled="!highLevelTreasureEnabled"
                  hide-details
                  label="三项等级和 ≥"
                  :max="18"
                  :min="3"
                  style="max-width: 220px"
                  type="number"
                  variant="outlined"
                />
                <v-text-field
                  v-if="highLevelTreasureSumMode === 'weighted'"
                  v-model.number="highLevelTreasureSumWeightedThreshold"
                  density="compact"
                  :disabled="!highLevelTreasureEnabled"
                  hide-details
                  label="三项概率和值 ≥"
                  :max="216"
                  :min="0"
                  style="max-width: 220px"
                  type="number"
                  variant="outlined"
                />
                <v-text-field
                  v-if="highLevelTreasureSumMode === 'grease'"
                  v-model.number="highLevelTreasureSumGreaseThreshold"
                  density="compact"
                  :disabled="!highLevelTreasureEnabled"
                  hide-details
                  label="三项冷却脂消耗 ≥"
                  :max="2730"
                  :min="0"
                  style="max-width: 220px"
                  type="number"
                  variant="outlined"
                />
              </div>
              <v-alert
                border="start"
                class="mb-4 mt-2"
                density="compact"
                type="info"
                variant="tonal"
              >
                <div v-if="highLevelTreasureSumMode === 'level'">
                  参考：三项等级直接相加，范围 3~18（例如 +2/+2/+2 = 6、+6/+6/+6 = 18）。
                </div>
                <div v-else-if="highLevelTreasureSumMode === 'weighted'">
                  参考：+1=0、+2=1.67、+3=5.83、+4=15.01、+5=35.01、+6=72.04；技能
                  +2=9.17、+3=32.98（技能上限 +3）。三项合计 0~216。
                </div>
                <div v-else>
                  参考：+1=0、+2=30、+3=90、+4=210、+5=460、+6=910；技能 +2=120、+3=420（技能上限
                  +3）。三项合计 0~2730。
                </div>
              </v-alert>
            </div>
          </v-expand-transition>

          <v-divider class="my-4" />

          <!-- 1-B: 额外属性匹配 -->
          <div class="d-flex align-center flex-wrap ga-2">
            <h2>自定义基质 | 额外将以下属性的基质视为宝藏</h2>
            <v-spacer />
            <v-btn
              color="primary"
              prepend-icon="mdi-auto-fix"
              size="small"
              variant="tonal"
              @click="prepareFillAllCombinations"
            >
              一键补齐全部组合
              <v-tooltip activator="parent" location="bottom" max-width="360">
                按「基础 × 附加 × 技能」生成全部
                {{ totalCombinationCount }}
                种属性组合，自动跳过内置武器已覆盖的组合与列表中已有的组合。
              </v-tooltip>
            </v-btn>
            <v-btn
              v-if="treasureEssenceStats.length > 0"
              color="error"
              prepend-icon="mdi-delete-sweep"
              size="small"
              variant="tonal"
              @click="clearAllDialog = true"
            >
              清空全部
            </v-btn>
          </div>
          <v-row v-if="customStatPageCount > 1" align="center" class="mt-0">
            <v-col class="d-flex align-center flex-wrap ga-4 justify-center" cols="12">
              <v-pagination
                v-model="customStatPage"
                density="comfortable"
                :length="customStatPageCount"
                rounded="circle"
                :total-visible="7"
              />
              <span class="text-caption text-medium-emphasis">
                共 {{ treasureEssenceStats.length }} 条，每页 {{ CUSTOM_STAT_PAGE_SIZE }} 条
              </span>
            </v-col>
          </v-row>
          <v-row
            v-for="{ stat: essenceStat, index } in pagedCustomStats"
            :key="essenceStat.id"
            align="center"
          >
            <v-col cols="12" md="3" sm="6">
              <v-text-field
                v-model="essenceStat.name"
                density="comfortable"
                hide-details
                label="自定义名称"
                placeholder="可选，用于武器总览显示"
                prepend-inner-icon="mdi-diamond-stone"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" md="3" sm="6">
              <v-select
                v-model="essenceStat.attribute"
                clearable
                density="comfortable"
                hide-details
                :items="
                  allAttributeStats.map((gemTermId) => ({
                    title: getGemTagName(gemTermId),
                    value: gemTermId,
                  }))
                "
                label="基础属性"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" md="3" sm="6">
              <v-select
                v-model="essenceStat.secondary"
                clearable
                density="comfortable"
                hide-details
                :items="
                  allSecondaryStats.map((gemTermId) => ({
                    title: getGemTagName(gemTermId),
                    value: gemTermId,
                  }))
                "
                label="附加属性"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" md="3" sm="6">
              <v-select
                v-model="essenceStat.skill"
                clearable
                density="comfortable"
                hide-details
                :items="
                  allSkillStats.map((gemTermId) => ({
                    title: getGemTagName(gemTermId),
                    value: gemTermId,
                  }))
                "
                label="技能属性"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12">
              <div class="d-flex ga-1">
                <v-btn
                  color="primary"
                  icon="mdi-plus"
                  variant="text"
                  @click="treasureEssenceStats.splice(index, 0, newCustomStat())"
                />
                <v-btn
                  color="error"
                  icon="mdi-delete"
                  variant="text"
                  @click="treasureEssenceStats.splice(index, 1)"
                />
                <v-btn
                  :disabled="index === 0"
                  icon="mdi-chevron-up"
                  variant="text"
                  @click="
                    () => {
                      const stat = treasureEssenceStats.splice(index, 1)[0]!
                      treasureEssenceStats.splice(index - 1, 0, stat)
                    }
                  "
                />
                <v-btn
                  :disabled="index === treasureEssenceStats.length - 1"
                  icon="mdi-chevron-down"
                  variant="text"
                  @click="
                    () => {
                      const stat = treasureEssenceStats.splice(index, 1)[0]!
                      treasureEssenceStats.splice(index + 1, 0, stat)
                    }
                  "
                />
              </div>
            </v-col>
          </v-row>
          <v-row v-if="treasureEssenceStats.length === 0" class="my-4">
            <v-col cols="12">
              <v-btn color="primary" prepend-icon="mdi-plus" @click="appendCustomStat">
                添加自定义宝藏基质
              </v-btn>
            </v-col>
          </v-row>
          <v-row v-else>
            <v-col cols="12" md="9" sm="6" />
            <v-col cols="12" md="3" sm="6">
              <v-btn color="primary" icon="mdi-plus" variant="text" @click="appendCustomStat" />
            </v-col>
          </v-row>
        </v-expansion-panel-text>
      </v-expansion-panel>

      <!-- Panel 2: 扫描行为设置 -->
      <v-expansion-panel :value="2">
        <v-expansion-panel-title>扫描行为设置</v-expansion-panel-title>
        <v-expansion-panel-text>
          <h2>遇到非无瑕基质(紫色及以下)时，该如何操作？</h2>
          <v-radio-group v-model="nonFiveStarBehavior" color="primary" density="comfortable" inline>
            <v-radio label="当作无瑕基质并继续操作" value="process" />
            <v-radio label="跳过它并继续操作" value="skip" />
            <v-radio label="结束本次扫描" value="stop" />
            <v-radio label="仅高等级判定（只按高等级词条，不匹配武器）" value="high_level_only" />
          </v-radio-group>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            "仅高等级判定"会使用最上方"启用高等级基质属性词条判定"的设置，启用"与无瑕基质区分设置"后可单独设置。
          </v-alert>

          <!-- 非无瑕基质高等级判定设置 -->
          <v-expand-transition>
            <div v-if="nonFiveStarBehavior === 'high_level_only'">
              <v-divider class="my-4" />
              <h2>非无瑕基质(紫色及以下)高等级属性词条判定设置</h2>
              <v-switch
                v-model="nonFiveStarSeparateHighLevelSettings"
                color="primary"
                density="comfortable"
                hide-details
                label="与无瑕基质区分设置（为非无瑕基质(紫色及以下)启用独立的高等级判定阈值）"
              />
              <v-alert border="start" class="mb-4" type="info" variant="tonal">
                启用后，非无瑕基质(紫色及以下)将使用独立的高等级判定阈值；否则使用最上方"启用高等级基质属性词条判定"的设置。
              </v-alert>
              <v-expand-transition>
                <div v-if="nonFiveStarSeparateHighLevelSettings">
                  <v-row align="center" class="my-4">
                    <v-col cols="12" md="4">
                      <v-radio-group
                        v-model="nonFiveStarHighLevelMatchMode"
                        color="primary"
                        density="compact"
                        hide-details
                        label="满足方式"
                      >
                        <v-radio label="和：三项齐全且全部 ≥ 设定值" value="all" />
                        <v-radio label="或：任一项 ≥ 设定值(推荐)" value="any" />
                        <v-radio value="only">
                          <template #label>
                            <div>
                              <span>仅：只检查</span>
                              <v-chip
                                class="mx-1"
                                :color="nonFiveStarHighLevelOnlyCheckAttribute ? 'primary' : 'grey'"
                                size="small"
                                :variant="
                                  nonFiveStarHighLevelOnlyCheckAttribute ? 'flat' : 'outlined'
                                "
                                @click.stop="
                                  nonFiveStarHighLevelOnlyCheckAttribute =
                                    !nonFiveStarHighLevelOnlyCheckAttribute
                                "
                                >基础</v-chip
                              >
                              <v-chip
                                class="mx-1"
                                :color="nonFiveStarHighLevelOnlyCheckSecondary ? 'primary' : 'grey'"
                                size="small"
                                :variant="
                                  nonFiveStarHighLevelOnlyCheckSecondary ? 'flat' : 'outlined'
                                "
                                @click.stop="
                                  nonFiveStarHighLevelOnlyCheckSecondary =
                                    !nonFiveStarHighLevelOnlyCheckSecondary
                                "
                                >附加</v-chip
                              >
                              <v-chip
                                class="mx-1"
                                :color="nonFiveStarHighLevelOnlyCheckSkill ? 'primary' : 'grey'"
                                size="small"
                                :variant="nonFiveStarHighLevelOnlyCheckSkill ? 'flat' : 'outlined'"
                                @click.stop="
                                  nonFiveStarHighLevelOnlyCheckSkill =
                                    !nonFiveStarHighLevelOnlyCheckSkill
                                "
                                >技能</v-chip
                              >
                              <span>项</span>
                              <div class="text-caption text-medium-emphasis">
                                勾选的类型必须存在且达标
                              </div>
                            </div>
                          </template>
                        </v-radio>
                        <v-radio label="三项相加：按整体水平判定" value="sum" />
                      </v-radio-group>
                    </v-col>
                    <v-col cols="12" md="8">
                      <v-slider
                        v-model="nonFiveStarHighLevelAttributeThreshold"
                        color="primary"
                        label="基础属性"
                        :max="6"
                        :min="1"
                        show-ticks="always"
                        :step="1"
                        thumb-label
                        tick-size="4"
                        :ticks="{ 1: '+1', 2: '+2', 3: '+3', 4: '+4', 5: '+5', 6: '+6' }"
                      >
                        <template #thumb-label="{ modelValue }">+{{ modelValue }}</template>
                      </v-slider>
                      <v-slider
                        v-model="nonFiveStarHighLevelSecondaryThreshold"
                        color="primary"
                        label="附加属性"
                        :max="6"
                        :min="1"
                        show-ticks="always"
                        :step="1"
                        thumb-label
                        tick-size="4"
                        :ticks="{ 1: '+1', 2: '+2', 3: '+3', 4: '+4', 5: '+5', 6: '+6' }"
                      >
                        <template #thumb-label="{ modelValue }">+{{ modelValue }}</template>
                      </v-slider>
                      <v-slider
                        v-model="nonFiveStarHighLevelSkillThreshold"
                        color="primary"
                        label="技能属性"
                        :max="3"
                        :min="1"
                        show-ticks="always"
                        :step="1"
                        thumb-label
                        tick-size="4"
                        :ticks="{ 1: '+1', 2: '+2', 3: '+3' }"
                      >
                        <template #thumb-label="{ modelValue }">+{{ modelValue }}</template>
                      </v-slider>
                    </v-col>
                  </v-row>

                  <v-expand-transition>
                    <div v-if="nonFiveStarHighLevelMatchMode === 'only'">
                      <v-switch
                        v-model="nonFiveStarHighLevelOnlyRequireAllStatTypes"
                        color="primary"
                        density="comfortable"
                        hide-details
                        label="要求三项属性齐全（基础/附加/技能）"
                      />
                      <div class="text-caption text-medium-emphasis mb-2">
                        关闭：只要求勾选的类型存在且达标；开启：还要求三种属性类型都存在（未勾选的类型只要求存在）。
                      </div>
                      <v-switch
                        v-model="nonFiveStarHighLevelOnlyRequireAllEntries"
                        color="primary"
                        density="comfortable"
                        hide-details
                        label="「仅」模式下，同类型出现多个词条时要求全部达标"
                      />
                      <v-alert
                        border="start"
                        class="mb-4"
                        density="compact"
                        type="info"
                        variant="tonal"
                      >
                        未使用预刻券时，基质可能出现两个及以上的同类型词条。关闭此项：同一类型只要有一个词条达到阈值即通过；开启此项：同类型的每个词条都必须达到阈值。
                      </v-alert>
                    </div>
                  </v-expand-transition>

                  <v-expand-transition>
                    <div v-if="nonFiveStarHighLevelMatchMode === 'any'">
                      <v-switch
                        v-model="nonFiveStarHighLevelAnyRequireAllStatTypes"
                        color="primary"
                        density="comfortable"
                        hide-details
                        label="要求三项属性齐全（基础/附加/技能）"
                      />
                      <div class="text-caption text-medium-emphasis mb-4">
                        关闭：任一项达到阈值即可；开启：三种属性类型都存在，且至少一项达到阈值。
                      </div>
                    </div>
                  </v-expand-transition>

                  <v-expand-transition>
                    <div v-if="nonFiveStarHighLevelMatchMode === 'sum'">
                      <v-switch
                        v-model="nonFiveStarHighLevelSumRequireAllStatTypes"
                        color="primary"
                        density="comfortable"
                        hide-details
                        label="要求三项属性齐全（基础/附加/技能）"
                      />
                      <div class="text-caption text-medium-emphasis mb-2">
                        关闭：只累加已识别的词条；开启：三种属性类型都存在时才参与判定。
                      </div>
                      <div class="d-flex align-end flex-wrap ga-4">
                        <v-radio-group
                          v-model="nonFiveStarHighLevelSumMode"
                          class="flex-grow-0"
                          color="primary"
                          density="compact"
                          hide-details
                          inline
                          label="折算方式"
                        >
                          <v-radio label="按等级相加" value="level" />
                          <v-radio label="概率和值" value="weighted" />
                          <v-radio label="冷却脂消耗" value="grease" />
                        </v-radio-group>
                        <v-text-field
                          v-if="nonFiveStarHighLevelSumMode === 'level'"
                          v-model.number="nonFiveStarHighLevelSumThreshold"
                          density="compact"
                          hide-details
                          label="三项等级和 ≥"
                          :max="18"
                          :min="3"
                          style="max-width: 220px"
                          type="number"
                          variant="outlined"
                        />
                        <v-text-field
                          v-if="nonFiveStarHighLevelSumMode === 'weighted'"
                          v-model.number="nonFiveStarHighLevelSumWeightedThreshold"
                          density="compact"
                          hide-details
                          label="三项概率和值 ≥"
                          :max="216"
                          :min="0"
                          style="max-width: 220px"
                          type="number"
                          variant="outlined"
                        />
                        <v-text-field
                          v-if="nonFiveStarHighLevelSumMode === 'grease'"
                          v-model.number="nonFiveStarHighLevelSumGreaseThreshold"
                          density="compact"
                          hide-details
                          label="三项冷却脂消耗 ≥"
                          :max="2730"
                          :min="0"
                          style="max-width: 220px"
                          type="number"
                          variant="outlined"
                        />
                      </div>
                      <v-alert
                        border="start"
                        class="mb-4 mt-2"
                        density="compact"
                        type="info"
                        variant="tonal"
                      >
                        <div v-if="nonFiveStarHighLevelSumMode === 'level'">
                          参考：三项等级直接相加，范围 3~18（例如 +2/+2/+2 = 6、+6/+6/+6 = 18）。
                        </div>
                        <div v-else-if="nonFiveStarHighLevelSumMode === 'weighted'">
                          参考：+1=0、+2=1.67、+3=5.83、+4=15.01、+5=35.01、+6=72.04；技能
                          +2=9.17、+3=32.98（技能上限 +3）。三项合计 0~216。
                        </div>
                        <div v-else>
                          参考：+1=0、+2=30、+3=90、+4=210、+5=460、+6=910；技能
                          +2=120、+3=420（技能上限 +3）。三项合计 0~2730。
                        </div>
                      </v-alert>
                    </div>
                  </v-expand-transition>
                </div>
              </v-expand-transition>
            </div>
          </v-expand-transition>

          <v-divider class="my-4" />

          <h2>同类型宝藏基质达到指定数量后，该如何处理？</h2>
          <v-row align="center">
            <v-col cols="12" md="6">
              <v-switch
                v-model="sameTypeTreasureLimitEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="启用同类型宝藏基质数量上限"
              />
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model.number="sameTypeTreasureLimit"
                density="comfortable"
                :disabled="!sameTypeTreasureLimitEnabled"
                hide-details
                label="每类最多保留数量"
                :min="1"
                type="number"
                variant="outlined"
              />
            </v-col>
          </v-row>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            启用后，同一组基础、附加、技能的宝藏基质总保有量（含"宝藏基质"页面已保存的）达到上限后，后续同类型基质会视为"养成材料"并执行"养成材料"操作。关闭后，扫描到的宝藏基质仍会按武器分配（每把武器
            1 枚）记录到"宝藏基质"页面，多余的保留但不落盘。
          </v-alert>

          <!-- 新增：分组模式 -->
          <v-row align="center" class="mt-2">
            <v-col cols="12">
              <v-radio-group
                v-model="sameTypeGroupMode"
                color="primary"
                density="comfortable"
                :disabled="!sameTypeTreasureLimitEnabled"
                inline
                label="同类型划分方式"
              >
                <v-radio label="按武器划分（每把武器独立计数）" value="by_weapon" />
                <v-radio label="按基质划分（词条名称完全一致即为同类型）" value="by_stat" />
              </v-radio-group>
            </v-col>
          </v-row>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            "按武器划分"时建议保留数为 1
            ；"按基质划分"时的数量若超过了武器数，多余基质不保存到本地。
          </v-alert>

          <!-- 新增：非降级原则过滤（仅按武器划分时可用） -->
          <v-row align="center" class="mt-2">
            <v-col cols="12">
              <v-switch
                v-model="sameTypeNonDowngradeFilter"
                color="primary"
                density="comfortable"
                hide-details
                label="非降级原则过滤（过滤无法升级武器已有基质的矩阵）"
              />
              <v-alert border="start" class="mt-2" type="info" variant="tonal">
                启用后，每个词条都 ≥
                旧等级才会被保留。开启数量上限时，无法升级任何匹配武器的将视为养成材料；关闭数量上限时则保留但不落盘。此选项在"留大弃小"规则前生效。
              </v-alert>
            </v-col>
          </v-row>

          <!-- 新增：留大弃小 -->
          <v-row align="center" class="mt-2">
            <v-col cols="12">
              <v-switch
                v-model="sameTypeKeepBest"
                color="primary"
                density="comfortable"
                hide-details
                label="留大弃小（同类型中保留等级更高的基质）"
              />
              <v-alert border="start" class="mt-2" type="info" variant="tonal">
                启用后，如果新基质的词条等级更高，则替换旧的并同步到"宝藏基质"页面。开启数量上限时更差的视为养成材料，关闭数量上限时更差的保留但不落盘。扫描开始前会读取"宝藏基质"页面为基准。
              </v-alert>
              <v-radio-group
                v-model="sameTypeKeepBestMode"
                class="mt-2"
                color="primary"
                density="compact"
                :disabled="!sameTypeKeepBest"
                hide-details
                label="等级比较方式"
              >
                <v-radio label="依次比对（A → B → C）" value="sequential" />
                <v-radio label="和值比对（A + B + C）" value="sum" />
                <v-radio label="冷却脂消耗（按升级累计需要消耗的冷却脂排序）" value="grease" />
                <v-radio label="概率和值（按升级难度加权）" value="weighted_sum" />
              </v-radio-group>
            </v-col>
          </v-row>

          <v-divider class="my-4" />

          <h2>扫描前跳过已处理过的基质</h2>
          <v-alert border="start" class="mb-4" type="warning" variant="tonal">
            被跳过的基质不会被重新识别和判定：不占用数量上限、不参与冗余清理，
            也不会被「宝藏基质、养成材料、冗余清理」规则解锁或取消弃用。
          </v-alert>
          <v-alert border="start" class="mt-2" type="info" variant="tonal">
            首次使用本工具、或刚修改过「设置」判定、「宝藏基质」数据时，
            请先关闭这两个开关完整扫描一遍，后续再开启以加速扫描。
          </v-alert>
          <v-switch
            v-model="skipLockedEssence"
            color="primary"
            density="comfortable"
            hide-details
            label="跳过已锁定的基质"
          />
          <v-switch
            v-model="skipDeprecatedEssence"
            color="primary"
            density="comfortable"
            hide-details
            label="跳过已弃用的基质"
          />
          <v-alert border="start" class="mb-2" type="info" variant="tonal">
            启用后，每页开始扫描前会先识别基质左下角的角标，从而节省扫描时间。
          </v-alert>

          <h2>扫描时自动翻页</h2>
          <v-switch
            v-model="autoPageFlip"
            color="primary"
            density="comfortable"
            hide-details
            label="启用自动翻页扫描"
          />
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            启用后，扫描完当前页会自动拖动翻页继续扫描，直到滚动条到达底部。
          </v-alert>
          <v-expand-transition>
            <div v-if="autoPageFlip" class="mt-2">
              <v-switch
                v-model="fixGridRowOffsetAfterPageFlip"
                color="primary"
                density="comfortable"
                hide-details
                label="修复翻页后网格行偏移"
              />
              <v-alert border="start" class="mt-2" type="info" variant="tonal">
                启用后，翻页结束时会根据基质间的间隙暗带匹配，微调页面。
              </v-alert>
            </div>
          </v-expand-transition>

          <v-divider class="my-4" />

          <h2>点击基质后的等待时间</h2>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            <div>点击基质后等待信息面板加载，再截图识别。</div>
            <div>
              Windows
              客户端与云·终末地浏览器分别配置；网络不佳或电脑性能受限导致识别错位时，可适当调大。
            </div>
            <div>{{ scanClickDelayHint }}</div>
          </v-alert>

          <h3 class="text-subtitle-1 mb-2">Windows 客户端</h3>
          <v-row align="center">
            <v-col cols="12">
              <div class="d-flex align-center flex-wrap ga-2">
                <v-btn variant="tonal" @click="adjustScanClickDelayWindows(-100)">-100</v-btn>
                <v-btn variant="tonal" @click="adjustScanClickDelayWindows(-50)">-50</v-btn>
                <v-text-field
                  class="mx-2"
                  density="compact"
                  hide-details
                  label="当前值（可手动修改）"
                  :max="SCAN_CLICK_DELAY_MAX_MS"
                  :min="SCAN_CLICK_DELAY_MIN_MS"
                  :model-value="scanClickDelayWindowsInput"
                  style="max-width: 220px"
                  suffix="ms"
                  type="number"
                  variant="outlined"
                  @blur="commitScanClickDelayWindows()"
                  @update:model-value="onScanClickDelayWindowsInput"
                />
                <v-btn variant="tonal" @click="adjustScanClickDelayWindows(50)">+50</v-btn>
                <v-btn variant="tonal" @click="adjustScanClickDelayWindows(100)">+100</v-btn>
                <v-btn variant="text" @click="resetScanClickDelayWindows">恢复默认</v-btn>
              </div>
            </v-col>
          </v-row>

          <h3 class="text-subtitle-1 mt-4 mb-2">云·终末地浏览器</h3>
          <v-row align="center">
            <v-col cols="12">
              <div class="d-flex align-center flex-wrap ga-2">
                <v-btn variant="tonal" @click="adjustScanClickDelayCloud(-100)">-100</v-btn>
                <v-btn variant="tonal" @click="adjustScanClickDelayCloud(-50)">-50</v-btn>
                <v-text-field
                  class="mx-2"
                  density="compact"
                  hide-details
                  label="当前值（可手动修改）"
                  :max="SCAN_CLICK_DELAY_MAX_MS"
                  :min="SCAN_CLICK_DELAY_MIN_MS"
                  :model-value="scanClickDelayCloudInput"
                  style="max-width: 220px"
                  suffix="ms"
                  type="number"
                  variant="outlined"
                  @blur="commitScanClickDelayCloud()"
                  @update:model-value="onScanClickDelayCloudInput"
                />
                <v-btn variant="tonal" @click="adjustScanClickDelayCloud(50)">+50</v-btn>
                <v-btn variant="tonal" @click="adjustScanClickDelayCloud(100)">+100</v-btn>
                <v-btn variant="text" @click="resetScanClickDelayCloud">恢复默认</v-btn>
              </div>
            </v-col>
          </v-row>
        </v-expansion-panel-text>
      </v-expansion-panel>

      <!-- Panel 3: 基质操作规则 -->
      <v-expansion-panel :value="3">
        <v-expansion-panel-title>基质操作规则</v-expansion-panel-title>
        <v-expansion-panel-text>
          <h2>遇到宝藏基质或者养成材料时，该如何操作？</h2>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            "宝藏基质"和"养成材料"仅为分类简称，不是宝藏的基质都视为养成材料。
          </v-alert>
          <v-row>
            <v-col cols="12" md="6">
              <h3>对于<span class="text-success">宝藏基质</span>，我们</h3>
              <v-radio-group v-model="treasureAction" color="primary" density="comfortable">
                <v-radio label="不去动它" value="keep" />
                <v-radio label="把它锁上" value="lock" />
                <v-radio disabled label="把它标记为弃用" value="deprecate" />
                <v-radio label="如果锁着，则解锁" value="unlock"></v-radio>
                <v-radio label="如果已标记为弃用，则取消弃用" value="undeprecate" />
                <v-radio label="解锁且取消弃用" value="unlock_and_undeprecate"></v-radio>
                <v-radio disabled label="如果没有上锁，则弃用" value="deprecate_if_not_locked" />
                <v-radio label="如果没有弃用，则上锁" value="lock_if_not_deprecated" />
                <v-radio disabled label="如果缺少词条，则弃用" value="deprecate_if_missing_stats" />
              </v-radio-group>
            </v-col>
            <v-col cols="12" md="6">
              <h3>对于<span class="text-error">养成材料</span>，我们</h3>
              <v-radio-group v-model="trashAction" color="primary" density="comfortable">
                <v-radio label="不去动它" value="keep" />
                <v-radio label="把它锁上" value="lock" />
                <v-radio label="把它标记为弃用" value="deprecate" />
                <v-radio label="如果锁着，则解锁" value="unlock" />
                <v-radio label="如果已标记为弃用，则取消弃用" value="undeprecate" />
                <v-radio label="解锁且取消弃用" value="unlock_and_undeprecate" />
                <v-radio label="如果没有上锁，则弃用" value="deprecate_if_not_locked" />
                <v-radio label="如果没有弃用，则上锁" value="lock_if_not_deprecated" />
                <v-radio label="如果缺少词条，则弃用" value="deprecate_if_missing_stats" />
              </v-radio-group>
            </v-col>
          </v-row>

          <v-divider class="my-4" />

          <h2>对于<span class="text-warning">冗余基质</span>，我们</h2>
          <p class="text-body-2 text-medium-emphasis mb-2">
            <strong>冗余基质：</strong
            >本次扫描中，同一把武器在后面扫到了相同/更好等级，先扫到的那一枚为「冗余基质」。<br />
            <strong>启用条件：</strong
            >右侧开启「冗余清理（实验性）」，且分组为「按武器划分」并「开启数量上限」，否则不产生任何记录与操作。<br />
          </p>
          <v-row align="center">
            <v-col cols="12" md="6">
              <v-radio-group v-model="redundantAction" color="primary" density="comfortable">
                <v-radio label="不去动它" value="keep" />
                <v-radio label="把它锁上" value="lock" />
                <v-radio label="把它标记为弃用" value="deprecate" />
                <v-radio label="如果锁着，则解锁" value="unlock" />
                <v-radio label="如果已标记为弃用，则取消弃用" value="undeprecate" />
                <v-radio label="解锁且取消弃用" value="unlock_and_undeprecate" />
                <v-radio label="如果没有上锁，则弃用" value="deprecate_if_not_locked" />
                <v-radio label="如果没有弃用，则上锁" value="lock_if_not_deprecated" />
                <v-radio label="如果缺少词条，则弃用" value="deprecate_if_missing_stats" />
              </v-radio-group>
            </v-col>
            <v-col cols="12" md="6">
              <v-switch
                v-model="redundantCleanupEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="冗余清理（实验性）"
              />
              <v-alert border="start" class="mt-2 mb-4" type="info" variant="tonal">
                启用后，将在扫描结束后回到顶部，逐页清理本次扫描中的冗余基质。
              </v-alert>
              <v-radio-group
                v-model="redundantCleanupTrigger"
                color="primary"
                density="comfortable"
                :disabled="!redundantCleanupEnabled"
                label="清理时机"
              >
                <v-radio label="仅在扫描到尾页时启用" value="scan_complete" />
                <v-radio label="所有情况下均启用（含手动停止扫描）" value="always" />
              </v-radio-group>
            </v-col>
          </v-row>
        </v-expansion-panel-text>
      </v-expansion-panel>

      <!-- Panel 4: 通用与更新设置 -->
      <v-expansion-panel :value="4">
        <v-expansion-panel-title>通用与更新设置</v-expansion-panel-title>
        <v-expansion-panel-text>
          <h2>界面设置</h2>
          <v-row class="my-4">
            <v-col cols="12" md="6">
              <v-switch
                v-model="statusPollingEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="启用轮询状态更新"
                @update:model-value="onStatusPollingToggle"
              />
            </v-col>
          </v-row>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            启用后，前端会轮询更新扫描状态和基质数量。禁用可减少网络请求以避免日志膨胀。
            <!-- [TODO] uvicorn 日志改等级? 之后默认启用 -->
          </v-alert>

          <h3>窗口大小</h3>
          <v-row class="my-4">
            <v-col cols="12" md="6">
              <v-select
                v-model="windowSizeMode"
                density="comfortable"
                hide-details
                :items="windowSizeModeOptions"
                label="启动窗口大小"
                variant="outlined"
              />
            </v-col>
            <v-col v-if="windowSizeMode === 'custom'" cols="6" md="3">
              <v-text-field
                v-model.number="windowWidth"
                density="comfortable"
                hide-details
                label="宽度"
                :max="10000"
                :min="400"
                suffix="px"
                type="number"
                variant="outlined"
              />
            </v-col>
            <v-col v-if="windowSizeMode === 'custom'" cols="6" md="3">
              <v-text-field
                v-model.number="windowHeight"
                density="comfortable"
                hide-details
                label="高度"
                :max="10000"
                :min="300"
                suffix="px"
                type="number"
                variant="outlined"
              />
            </v-col>
            <v-col class="d-flex align-center" cols="12" md="6">
              <v-btn
                color="primary"
                prepend-icon="mdi-monitor-edit"
                variant="tonal"
                @click="applyWindowSize"
              >
                立即应用
              </v-btn>
            </v-col>
          </v-row>
          <v-alert
            v-if="windowSizeMode === 'remember'"
            border="start"
            class="mb-4"
            type="info"
            variant="tonal"
          >
            上次记录的尺寸：{{ windowLastWidth }}×{{ windowLastHeight }}。
          </v-alert>

          <v-divider class="my-4" />

          <h2>更新设置</h2>
          <v-row class="my-4">
            <v-col cols="12" md="6">
              <v-select
                v-model="updateFlow"
                density="comfortable"
                hide-details
                :items="flowOptions"
                label="更新流程"
                variant="outlined"
              >
                <template #append-inner>
                  <v-tooltip location="top">
                    <template #activator="{ props }">
                      <v-icon v-bind="props" size="small">mdi-information-outline</v-icon>
                    </template>
                    <span>{{ selectedFlowName }}</span>
                  </v-tooltip>
                </template>
              </v-select>
            </v-col>
            <v-col v-if="updateFlow === 'github'" cols="12" md="6">
              <v-select
                v-model="updateGithubMirror"
                density="comfortable"
                hide-details
                :items="mirrorOptions"
                label="GitHub 下载镜像"
                variant="outlined"
              >
                <template #append-inner>
                  <v-tooltip location="top">
                    <template #activator="{ props }">
                      <v-icon v-bind="props" size="small">mdi-information-outline</v-icon>
                    </template>
                    <span>{{ selectedMirrorName }}</span>
                  </v-tooltip>
                </template>
              </v-select>
            </v-col>
            <v-col cols="12" md="6">
              <div class="d-flex align-center">
                <v-text-field
                  v-model="updateProxyPort"
                  class="flex-grow-1"
                  density="comfortable"
                  :disabled="!updateProxyEnabled"
                  hide-details
                  label="代理端口"
                  :max="65535"
                  :min="1"
                  placeholder="7890"
                  type="number"
                  variant="outlined"
                />
                <v-switch
                  v-model="updateProxyEnabled"
                  class="ms-4 flex-shrink-0"
                  color="primary"
                  density="comfortable"
                  hide-details
                  label="使用代理"
                />
              </div>
            </v-col>
            <v-col v-if="updateFlow === 'cn_mirrorchyan'" cols="12" md="4">
              <v-text-field
                v-model="updateMirrorChyanResId"
                density="comfortable"
                hide-details
                label="Mirror 酱资源 ID"
                placeholder="联系 Mirror 酱获取"
                variant="outlined"
              />
            </v-col>
            <v-col v-if="updateFlow === 'cn_mirrorchyan'" cols="12" md="4">
              <v-text-field
                v-model="updateMirrorChyanCdk"
                density="comfortable"
                hide-details
                label="Mirror 酱 CDK"
                placeholder="不填写则仅检查版本"
                type="password"
                variant="outlined"
              />
            </v-col>
            <v-col v-if="updateFlow === 'cn_mirrorchyan'" cols="12" md="4">
              <v-text-field
                v-model="updateMirrorChyanUserAgent"
                density="comfortable"
                hide-details
                label="Mirror 酱来源标识"
                placeholder="EER_APP"
                variant="outlined"
              />
            </v-col>
          </v-row>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            在网络通畅时，请尽量使用"GitHub Release"中"GitHub 官方"选项，以降低一图流的cdn流量压力。
          </v-alert>
        </v-expansion-panel-text>
      </v-expansion-panel>

      <!-- Panel 5: 声音设置 -->
      <v-expansion-panel :value="5">
        <v-expansion-panel-title>声音设置</v-expansion-panel-title>
        <v-expansion-panel-text>
          <v-row class="my-4">
            <v-col cols="12" md="6">
              <v-switch
                color="primary"
                density="comfortable"
                :disabled="!soundSettingLoaded || soundTogglePending"
                hide-details
                label="启用提示音"
                :model-value="soundEnabled"
                @update:model-value="onSoundEnabledChange"
              />
            </v-col>
            <v-col cols="12" md="6">
              <div class="d-flex align-center">
                <v-icon class="mr-2">mdi-volume-high</v-icon>
                <v-slider
                  v-model="soundVolume"
                  class="flex-grow-1"
                  color="primary"
                  hide-details
                  :max="100"
                  :min="0"
                  :step="5"
                  thumb-label
                />
                <span class="ms-2 text-medium-emphasis">{{ soundVolume }}%</span>
              </div>
            </v-col>
          </v-row>
          <v-alert border="start" class="mb-4" type="info" variant="tonal">
            关闭总开关后所有提示音都会静音；试音同样遵循总开关、音量与对应事件开关。
          </v-alert>

          <h3>开始提示音</h3>
          <v-row class="my-2 align-center">
            <v-col cols="12" md="3">
              <v-switch
                v-model="startSoundEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="启用开始提示音"
              />
            </v-col>
            <v-col cols="12" md="5">
              <v-select
                v-model="startSound"
                density="comfortable"
                hide-details
                :items="buildSoundOptions(startSound)"
                label="开始提示音"
                variant="outlined"
              />
              <div v-if="isCustomSound(startSound)" class="text-caption text-medium-emphasis">
                {{ startSound }}
              </div>
            </v-col>
            <v-col class="d-flex ga-2" cols="12" md="4">
              <v-btn
                prepend-icon="mdi-folder-open"
                variant="tonal"
                @click="chooseCustomSound('start')"
              >
                自定义 WAV
              </v-btn>
              <v-btn
                :color="previewingEvent === 'start' ? 'error' : undefined"
                :disabled="previewPendingEvent !== null"
                :loading="previewPendingEvent === 'start'"
                :prepend-icon="previewingEvent === 'start' ? 'mdi-stop' : 'mdi-play'"
                variant="tonal"
                @click="togglePreview('start', startSound)"
              >
                {{ previewingEvent === 'start' ? '停止试音' : '试音' }}
              </v-btn>
            </v-col>
          </v-row>

          <h3>停止提示音</h3>
          <v-row class="my-2 align-center">
            <v-col cols="12" md="3">
              <v-switch
                v-model="stopSoundEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="启用停止提示音"
              />
            </v-col>
            <v-col cols="12" md="5">
              <v-select
                v-model="stopSound"
                density="comfortable"
                hide-details
                :items="buildSoundOptions(stopSound)"
                label="停止提示音"
                variant="outlined"
              />
              <div v-if="isCustomSound(stopSound)" class="text-caption text-medium-emphasis">
                {{ stopSound }}
              </div>
            </v-col>
            <v-col class="d-flex ga-2" cols="12" md="4">
              <v-btn
                prepend-icon="mdi-folder-open"
                variant="tonal"
                @click="chooseCustomSound('stop')"
              >
                自定义 WAV
              </v-btn>
              <v-btn
                :color="previewingEvent === 'stop' ? 'error' : undefined"
                :disabled="previewPendingEvent !== null"
                :loading="previewPendingEvent === 'stop'"
                :prepend-icon="previewingEvent === 'stop' ? 'mdi-stop' : 'mdi-play'"
                variant="tonal"
                @click="togglePreview('stop', stopSound)"
              >
                {{ previewingEvent === 'stop' ? '停止试音' : '试音' }}
              </v-btn>
            </v-col>
          </v-row>

          <h3>任务完成提示音</h3>
          <v-row class="my-2 align-center">
            <v-col cols="12" md="3">
              <v-switch
                v-model="completeSoundEnabled"
                color="primary"
                density="comfortable"
                hide-details
                label="启用完成提示音"
              />
            </v-col>
            <v-col cols="12" md="5">
              <v-select
                v-model="completeSound"
                density="comfortable"
                hide-details
                :items="buildSoundOptions(completeSound)"
                label="任务完成提示音"
                variant="outlined"
              />
              <div v-if="isCustomSound(completeSound)" class="text-caption text-medium-emphasis">
                {{ completeSound }}
              </div>
            </v-col>
            <v-col class="d-flex ga-2" cols="12" md="4">
              <v-btn
                prepend-icon="mdi-folder-open"
                variant="tonal"
                @click="chooseCustomSound('complete')"
              >
                自定义 WAV
              </v-btn>
              <v-btn
                :color="previewingEvent === 'complete' ? 'error' : undefined"
                :disabled="previewPendingEvent !== null"
                :loading="previewPendingEvent === 'complete'"
                :prepend-icon="previewingEvent === 'complete' ? 'mdi-stop' : 'mdi-play'"
                variant="tonal"
                @click="togglePreview('complete', completeSound)"
              >
                {{ previewingEvent === 'complete' ? '停止试音' : '试音' }}
              </v-btn>
            </v-col>
          </v-row>
        </v-expansion-panel-text>
      </v-expansion-panel>
    </v-expansion-panels>
    <v-card class="mt-4" variant="outlined">
      <v-card-text class="text-center text-caption text-medium-emphasis">
        配置版本: v{{ configVersion }}
      </v-card-text>
    </v-card>

    <!-- 一键补齐全部属性组合的确认弹窗 -->
    <v-dialog v-model="fillAllDialog" max-width="520">
      <v-card>
        <v-card-title class="d-flex align-center">
          <v-icon class="mr-2">mdi-auto-fix</v-icon>
          一键补齐全部属性组合
        </v-card-title>
        <v-card-text>
          <p class="mb-2">
            基础 {{ allAttributeStats.length }} × 附加 {{ allSecondaryStats.length }} × 技能
            {{ allSkillStats.length }} 共 {{ totalCombinationCount }} 种组合，其中
            {{ totalCombinationCount - pendingFullMatrix.length }}
            种已被内置武器或现有条目覆盖。
          </p>
          <p class="mb-4">
            本次将新增 <strong>{{ pendingFullMatrix.length }}</strong> 条自定义基质，名称由「基础 2
            字 + 附加 2 字 + 技能 1 字」拼成 5 个字，例如 {{ pendingFullMatrix[0]?.name }}。
          </p>
          <v-alert border="start" density="compact" type="warning" variant="tonal">
            条目数量较多会明显拖慢设置页与宝藏基质页的渲染，请确认后再继续。
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn @click="fillAllDialog = false">取消</v-btn>
          <v-btn color="primary" variant="flat" @click="confirmFillAllCombinations">确认添加</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- 清空全部自定义基质的确认弹窗 -->
    <v-dialog v-model="clearAllDialog" max-width="520">
      <v-card>
        <v-card-title class="d-flex align-center">
          <v-icon class="mr-2">mdi-delete-sweep</v-icon>
          清空全部自定义基质
        </v-card-title>
        <v-card-text>
          <p class="mb-4">
            将删除全部 <strong>{{ treasureEssenceStats.length }}</strong> 条自定义基质配置。
          </p>
          <v-alert border="start" density="compact" type="warning" variant="tonal">
            此操作不可撤销。与逐条删除一样，宝藏基质页中对应的已记录条目会一并移除。
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn @click="clearAllDialog = false">取消</v-btn>
          <v-btn color="error" variant="flat" @click="confirmClearAllCustomStats">确认清空</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </v-container>
</template>

<script lang="ts" setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useTheme } from 'vuetify'
import ItemIcon from '@/components/ItemIcon.vue'
import {
  SCAN_CLICK_DELAY_DEFAULT_MS,
  SCAN_CLICK_DELAY_MAX_MS,
  SCAN_CLICK_DELAY_MIN_MS,
  useScanClickDelay,
} from '@/composables/useScanClickDelay'
import { setScanningStatusPolling, useScanningStatus } from '@/composables/useScanningStatus'
import { type SoundEvent, useSoundPreview } from '@/composables/useSoundPreview'
import { useSoundSettings } from '@/composables/useSoundSettings'
import { useToast } from '@/composables/useToast'
import { useUpdateMirrors } from '@/composables/useUpdateMirrors'
import { clampNumber } from '@/utils/clamp'
import { useStaticData } from '@/utils/gameData/staticData'
import {
  buildFullCustomStatMatrix,
  buildStatKey,
  createCustomStatId,
  type CustomStat,
  getGemTagName,
  getStatsForWeapon,
} from '@/utils/gameData/weapon'
import { DEFAULT_COMPLETE_SOUND_ENABLED, resolveCompleteSoundEnabled } from '@/utils/soundSetting'

const theme = useTheme()
const { weaponTypes, weaponsMap, rarityColors, essencesMap } = useStaticData()
const { isScanning, pollingEnabled } = useScanningStatus()
const { mirrorOptions, flowOptions } = useUpdateMirrors()
const statusPollingEnabled = ref(pollingEnabled)
const configVersion = ref(0)
const {
  soundEnabled,
  soundSettingLoaded,
  soundTogglePending,
  syncSoundEnabled,
  updateSoundEnabled,
} = useSoundSettings()

type WindowSizeMode = 'default' | 'custom' | 'remember'

const windowSizeModeOptions = [
  { title: '默认（1600×900）', value: 'default' },
  { title: '自定义宽高', value: 'custom' },
  { title: '记住上次关闭时的大小', value: 'remember' },
]
const windowSizeMode = ref<WindowSizeMode>('remember')
const windowWidth = ref(1600)
const windowHeight = ref(900)
const windowLastWidth = ref(1600)
const windowLastHeight = ref(900)

const allAttributeStats = computed(() =>
  Array.from(essencesMap.value.values())
    .filter((e) => e.type === 'ATTRIBUTE')
    .map((e) => e.id),
)
const allSecondaryStats = computed(() =>
  Array.from(essencesMap.value.values())
    .filter((e) => e.type === 'SECONDARY')
    .map((e) => e.id),
)
const allSkillStats = computed(() =>
  Array.from(essencesMap.value.values())
    .filter((e) => e.type === 'SKILL')
    .map((e) => e.id),
)

// 自定义基质类型统一使用 CustomStat（含稳定 id），不再在本页另立一份定义

/** 新建一个自定义基质，创建时即分配稳定 ID */
function newCustomStat(): CustomStat {
  return {
    id: createCustomStatId(),
    name: '',
    attribute: null,
    secondary: null,
    skill: null,
  }
}

type TreasureMatchMode = 'only' | 'all' | 'any' | 'sum'
type SumMode = 'level' | 'weighted' | 'grease'

const {
  windows: {
    input: scanClickDelayWindowsInput,
    value: scanClickDelayWindowsMs,
    commit: commitScanClickDelayWindows,
    onInput: onScanClickDelayWindowsInput,
    adjust: adjustScanClickDelayWindows,
    reset: resetScanClickDelayWindows,
  },
  cloud: {
    input: scanClickDelayCloudInput,
    value: scanClickDelayCloudMs,
    commit: commitScanClickDelayCloud,
    onInput: onScanClickDelayCloudInput,
    adjust: adjustScanClickDelayCloud,
    reset: resetScanClickDelayCloud,
  },
  load: loadScanClickDelay,
  flushPending: flushScanClickDelay,
  hasPending: hasPendingScanClickDelay,
  dispose: disposeScanClickDelay,
} = useScanClickDelay()

const scanClickDelayHint = `默认 ${SCAN_CLICK_DELAY_DEFAULT_MS} 毫秒，范围 ${SCAN_CLICK_DELAY_MIN_MS}~${SCAN_CLICK_DELAY_MAX_MS} 毫秒，修改后从下一次扫描开始生效。`

/** 配置是否已成功加载；未加载完成时不得把默认值整份写回后端。 */
let configLoaded = false
let settingsUnmounted = false
let stopConfigWatch: (() => void) | null = null

const selectedWeaponIds = ref<string[]>([])
const treasureEssenceStats = ref<CustomStat[]>([])
const treasureAction = ref('lock')
const trashAction = ref('unlock')
const nonFiveStarBehavior = ref('process')
const autoPageFlip = ref(true)
const fixGridRowOffsetAfterPageFlip = ref(true)
const skipLockedEssence = ref(false)
const skipDeprecatedEssence = ref(false)
const highLevelTreasureEnabled = ref(false)
const highLevelTreasureAttributeThreshold = ref(3)
const highLevelTreasureSecondaryThreshold = ref(3)
const highLevelTreasureSkillThreshold = ref(3)
const highLevelTreasureMatchMode = ref<TreasureMatchMode>('any')
const highLevelTreasureSumThreshold = ref(6)
const highLevelTreasureSumMode = ref<SumMode>('level')
const highLevelTreasureSumWeightedThreshold = ref(12)
const highLevelTreasureSumGreaseThreshold = ref(180)
const highLevelTreasureOnlyCheckAttribute = ref(true)
const highLevelTreasureOnlyCheckSecondary = ref(true)
const highLevelTreasureOnlyCheckSkill = ref(true)
const highLevelTreasureOnlyRequireAllEntries = ref(false)
const highLevelTreasureOnlyRequireAllStatTypes = ref(false)
const highLevelTreasureAnyRequireAllStatTypes = ref(false)
const highLevelTreasureSumRequireAllStatTypes = ref(false)
const nonFiveStarSeparateHighLevelSettings = ref(false)
const nonFiveStarHighLevelAttributeThreshold = ref(3)
const nonFiveStarHighLevelSecondaryThreshold = ref(3)
const nonFiveStarHighLevelSkillThreshold = ref(3)
const nonFiveStarHighLevelMatchMode = ref<TreasureMatchMode>('any')
const nonFiveStarHighLevelSumThreshold = ref(6)
const nonFiveStarHighLevelSumMode = ref<SumMode>('level')
const nonFiveStarHighLevelSumWeightedThreshold = ref(12)
const nonFiveStarHighLevelSumGreaseThreshold = ref(180)
const nonFiveStarHighLevelOnlyCheckAttribute = ref(true)
const nonFiveStarHighLevelOnlyCheckSecondary = ref(true)
const nonFiveStarHighLevelOnlyCheckSkill = ref(true)
const nonFiveStarHighLevelOnlyRequireAllEntries = ref(false)
const nonFiveStarHighLevelOnlyRequireAllStatTypes = ref(false)
const nonFiveStarHighLevelAnyRequireAllStatTypes = ref(false)
const nonFiveStarHighLevelSumRequireAllStatTypes = ref(false)
const sameTypeTreasureLimitEnabled = ref(false)
const sameTypeTreasureLimit = ref(1)
const sameTypeGroupMode = ref<'by_stat' | 'by_weapon'>('by_stat')
const sameTypeKeepBest = ref(true)
const sameTypeKeepBestMode = ref<'sequential' | 'sum' | 'weighted_sum'>('sequential')
const sameTypeNonDowngradeFilter = ref(true)
const redundantCleanupEnabled = ref(false)
const redundantCleanupTrigger = ref<'scan_complete' | 'always'>('scan_complete')
const redundantAction = ref('deprecate')
const soundVolume = ref(100)
const startSoundEnabled = ref(true)
const stopSoundEnabled = ref(true)
const completeSoundEnabled = ref(DEFAULT_COMPLETE_SOUND_ENABLED)
const startSound = ref('enable')
const stopSound = ref('disable')
const completeSound = ref('audio1')
const builtinSounds = ref<string[]>([
  'enable',
  'disable',
  'audio1',
  'audio2',
  'audio3',
  'audio4',
  'audio5',
  'audio6',
])
const updateFlow = ref('github')
const updateGithubMirror = ref('github')
const updateProxyEnabled = ref(false)
const updateProxyPort = ref('7890')
const updateMirrorChyanResId = ref('')
const updateMirrorChyanCdk = ref('')
const updateMirrorChyanUserAgent = ref('EER_APP')
const weaponEssenceCounts = ref<Record<string, number>>({})

/** 自定义基质列表每页条目数：一次性渲染上百行下拉框会让设置页长时间无响应 */
const CUSTOM_STAT_PAGE_SIZE = 10
const customStatPage = ref(1)

/** 一键补齐的候选条目，用户在弹窗中确认后才写入列表 */
const pendingFullMatrix = ref<CustomStat[]>([])
const fillAllDialog = ref(false)
const clearAllDialog = ref(false)

const customStatPageCount = computed(() =>
  Math.max(1, Math.ceil(treasureEssenceStats.value.length / CUSTOM_STAT_PAGE_SIZE)),
)

/**
 * 当前页的自定义基质，附带其在完整列表中的下标。
 *
 * 增删改与上下移动都直接作用于 `treasureEssenceStats`，所以这里必须把全局下标
 * 一并带出去，否则翻到第二页后所有操作都会打到列表开头的条目上。
 */
const pagedCustomStats = computed(() => {
  const start = (customStatPage.value - 1) * CUSTOM_STAT_PAGE_SIZE
  return treasureEssenceStats.value
    .slice(start, start + CUSTOM_STAT_PAGE_SIZE)
    .map((stat, offset) => ({ stat, index: start + offset }))
})

/** 基础 × 附加 × 技能 的理论组合总数 */
const totalCombinationCount = computed(
  () =>
    allAttributeStats.value.length * allSecondaryStats.value.length * allSkillStats.value.length,
)

// 删除条目使总页数变少时，把当前页拉回有效范围，避免停在一页空白上
watch(customStatPageCount, (count) => {
  if (customStatPage.value > count) {
    customStatPage.value = count
  }
})

/**
 * 计算「一键补齐」会新增哪些条目并弹窗确认。
 *
 * 内置武器已覆盖的组合和列表中已有的组合都算作已占用，因此重复点击不会产生重复条目。
 */
function prepareFillAllCombinations() {
  const occupiedKeys = new Set<string>()
  for (const weapon of weaponsMap.value.values()) {
    occupiedKeys.add(
      buildStatKey(weapon.attributeStatId, weapon.secondaryStatId, weapon.skillStatId),
    )
  }
  for (const stat of treasureEssenceStats.value) {
    occupiedKeys.add(buildStatKey(stat.attribute, stat.secondary, stat.skill))
  }

  const generated = buildFullCustomStatMatrix(
    allAttributeStats.value,
    allSecondaryStats.value,
    allSkillStats.value,
    occupiedKeys,
  )
  if (generated.length === 0) {
    useToast().info('全部属性组合都已被内置武器或现有条目覆盖，无需补齐')
    return
  }

  pendingFullMatrix.value = generated
  fillAllDialog.value = true
}

/** 确认后把候选条目追加到列表末尾 */
function confirmFillAllCombinations() {
  fillAllDialog.value = false
  treasureEssenceStats.value = [...treasureEssenceStats.value, ...pendingFullMatrix.value]
  useToast().success(`已添加 ${pendingFullMatrix.value.length} 条自定义基质`)
}

/** 在列表末尾追加一条空白自定义基质，并翻到它所在的页 */
function appendCustomStat() {
  treasureEssenceStats.value.push(newCustomStat())
  customStatPage.value = customStatPageCount.value
}

/** 确认后清空全部自定义基质，并回到第一页 */
function confirmClearAllCustomStats() {
  const clearedCount = treasureEssenceStats.value.length
  clearAllDialog.value = false
  treasureEssenceStats.value = []
  customStatPage.value = 1
  useToast().success(`已清空 ${clearedCount} 条自定义基质`)
}

const notSelectedWeaponIds = computed(() => {
  return Array.from(weaponsMap.value.keys()).filter(
    (weaponId) => !selectedWeaponIds.value.includes(weaponId),
  )
})

// 武器组内按稀有度降序排序（6★ -> 3★）
const sortedWeaponTypes = computed(() =>
  weaponTypes.value.map((weaponType) => ({
    ...weaponType,
    weaponIds: weaponType.weaponIds.toSorted((a, b) => {
      const wa = weaponsMap.value.get(a)
      const wb = weaponsMap.value.get(b)
      if (wa && wb) return wb.rarity - wa.rarity
      return 0
    }),
  })),
)

const selectedMirrorName = computed(() => {
  const mirror = mirrorOptions.value.find((m) => m.value === updateGithubMirror.value)
  return mirror ? mirror.title : 'GitHub 官方'
})

const selectedFlowName = computed(() => {
  const flow = flowOptions.value.find((m) => m.value === updateFlow.value)
  return flow ? flow.title : 'GitHub Release'
})

function getWeaponStatsDescription(weaponId: string): string {
  const stats = getStatsForWeapon(weaponId)
  if (!stats.attribute && !stats.secondary && !stats.skill) {
    return '无基质属性'
  }
  const parts: string[] = []
  if (stats.attribute) {
    parts.push(getGemTagName(stats.attribute))
  }
  if (stats.secondary) {
    parts.push(getGemTagName(stats.secondary))
  }
  if (stats.skill) {
    parts.push(getGemTagName(stats.skill))
  }
  return parts.join('、')
}

function raritySelectAll(rarity: number, select: boolean) {
  const weaponIds = Array.from(weaponsMap.value.values())
    .filter((weapon) => weapon.rarity === rarity)
    .map((weapon) => weapon.id)
  if (select) {
    selectedWeaponIds.value = [...new Set([...selectedWeaponIds.value, ...weaponIds])]
  } else {
    selectedWeaponIds.value = selectedWeaponIds.value.filter((id) => !weaponIds.includes(id))
  }
}

function isRarityAllSelected(rarity: number): boolean {
  const weaponIds = Array.from(weaponsMap.value.values())
    .filter((weapon) => weapon.rarity === rarity)
    .map((weapon) => weapon.id)
  if (weaponIds.length === 0) return false
  return weaponIds.every((id) => selectedWeaponIds.value.includes(id))
}

function isRarityPartiallySelected(rarity: number): boolean {
  const weaponIds = Array.from(weaponsMap.value.values())
    .filter((weapon) => weapon.rarity === rarity)
    .map((weapon) => weapon.id)
  if (weaponIds.length === 0) return false
  const selectedCount = weaponIds.filter((id) => selectedWeaponIds.value.includes(id)).length
  return selectedCount > 0 && selectedCount < weaponIds.length
}

function typeSelectAll(groupId: string, select: boolean) {
  const weaponType = weaponTypes.value.find((t) => t.id === groupId)
  const weaponIds = weaponType?.weaponIds ?? []
  if (select) {
    selectedWeaponIds.value = [...new Set([...selectedWeaponIds.value, ...weaponIds])]
  } else {
    selectedWeaponIds.value = selectedWeaponIds.value.filter((id) => !weaponIds.includes(id))
  }
}

function isTypeAllSelected(groupId: string): boolean {
  const weaponType = weaponTypes.value.find((t) => t.id === groupId)
  const weaponIds = weaponType?.weaponIds ?? []
  if (weaponIds.length === 0) return false
  return weaponIds.every((id) => selectedWeaponIds.value.includes(id))
}

function isTypePartiallySelected(groupId: string): boolean {
  const weaponType = weaponTypes.value.find((t) => t.id === groupId)
  const weaponIds = weaponType?.weaponIds ?? []
  if (weaponIds.length === 0) return false
  const selectedCount = weaponIds.filter((id) => selectedWeaponIds.value.includes(id)).length
  return selectedCount > 0 && selectedCount < weaponIds.length
}

function isCustomSound(sound: string): boolean {
  return !builtinSounds.value.includes(sound)
}

function buildSoundOptions(current: string) {
  const options = builtinSounds.value.map((soundId) => ({ title: soundId, value: soundId }))
  if (current && !builtinSounds.value.includes(current)) {
    const fileName = current.split(/[\\/]/).pop() || current
    options.push({ title: `自定义：${fileName}`, value: current })
  }
  return options
}

async function loadBuiltinSounds() {
  try {
    const response = await fetch('/api/audio/builtin')
    if (!response.ok) return
    const result = await response.json()
    if (Array.isArray(result.ids)) {
      builtinSounds.value = result.ids
    }
  } catch (error) {
    console.error('Failed to fetch builtin sounds:', error)
  }
}

async function chooseCustomSound(event: SoundEvent) {
  try {
    const response = await fetch('/api/audio/select_file', { method: 'POST' })
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }
    const result = await response.json()
    if (result.message) {
      useToast().warning(result.message)
    }
    if (typeof result.path !== 'string' || !result.path) return
    applyCustomSound(event, result.path)
  } catch (error: unknown) {
    useToast().reportError('选择自定义音频', error)
  }
}

function applyCustomSound(event: SoundEvent, path: string) {
  if (event === 'start') {
    startSound.value = path
  } else if (event === 'stop') {
    stopSound.value = path
  } else {
    completeSound.value = path
  }
}

function onSoundEnabledChange(value: boolean | null) {
  if (value === null) return
  void updateSoundEnabled(value)
}

const {
  previewingEvent,
  previewPendingEvent,
  togglePreview,
  dispose: disposeSoundPreview,
} = useSoundPreview()

onUnmounted(() => {
  disposeSoundPreview()
})

const config = computed(() => {
  const proxyUrl = updateProxyEnabled.value ? `http://127.0.0.1:${updateProxyPort.value}` : ''
  return {
    version: 12,
    trash_weapon_ids: notSelectedWeaponIds.value,
    treasure_essence_stats: treasureEssenceStats.value,
    treasure_essence_match_mode: 'all' as const,
    treasure_action: treasureAction.value,
    trash_action: trashAction.value,
    non_five_star_behavior: nonFiveStarBehavior.value,
    auto_page_flip: autoPageFlip.value,
    fix_grid_row_offset_after_page_flip: fixGridRowOffsetAfterPageFlip.value,
    scan_click_delay_ms_windows: scanClickDelayWindowsMs.value,
    scan_click_delay_ms_cloud: scanClickDelayCloudMs.value,
    skip_locked_essence: skipLockedEssence.value,
    skip_deprecated_essence: skipDeprecatedEssence.value,
    // window_last_* 由程序在退出时写入，客户端不提交，避免用加载时的旧值覆盖新尺寸
    window_size_mode: windowSizeMode.value,
    window_width: clampNumber(windowWidth.value, 400, 10_000, 1600),
    window_height: clampNumber(windowHeight.value, 300, 10_000, 900),
    high_level_treasure_enabled: highLevelTreasureEnabled.value,
    high_level_treasure_attribute_threshold: highLevelTreasureAttributeThreshold.value,
    high_level_treasure_secondary_threshold: highLevelTreasureSecondaryThreshold.value,
    high_level_treasure_skill_threshold: highLevelTreasureSkillThreshold.value,
    high_level_treasure_match_mode: highLevelTreasureMatchMode.value,
    high_level_treasure_sum_threshold: clampNumber(highLevelTreasureSumThreshold.value, 3, 18, 6),
    high_level_treasure_sum_mode: highLevelTreasureSumMode.value,
    high_level_treasure_sum_weighted_threshold: clampNumber(
      highLevelTreasureSumWeightedThreshold.value,
      0,
      216,
      12,
    ),
    high_level_treasure_sum_grease_threshold: clampNumber(
      highLevelTreasureSumGreaseThreshold.value,
      0,
      2730,
      180,
    ),
    high_level_treasure_only_check_attribute: highLevelTreasureOnlyCheckAttribute.value,
    high_level_treasure_only_check_secondary: highLevelTreasureOnlyCheckSecondary.value,
    high_level_treasure_only_check_skill: highLevelTreasureOnlyCheckSkill.value,
    high_level_treasure_only_require_all_entries: highLevelTreasureOnlyRequireAllEntries.value,
    high_level_treasure_only_require_all_stat_types: highLevelTreasureOnlyRequireAllStatTypes.value,
    high_level_treasure_any_require_all_stat_types: highLevelTreasureAnyRequireAllStatTypes.value,
    high_level_treasure_sum_require_all_stat_types: highLevelTreasureSumRequireAllStatTypes.value,
    non_five_star_separate_high_level_settings: nonFiveStarSeparateHighLevelSettings.value,
    non_five_star_high_level_attribute_threshold: nonFiveStarHighLevelAttributeThreshold.value,
    non_five_star_high_level_secondary_threshold: nonFiveStarHighLevelSecondaryThreshold.value,
    non_five_star_high_level_skill_threshold: nonFiveStarHighLevelSkillThreshold.value,
    non_five_star_high_level_match_mode: nonFiveStarHighLevelMatchMode.value,
    non_five_star_high_level_sum_threshold: clampNumber(
      nonFiveStarHighLevelSumThreshold.value,
      3,
      18,
      6,
    ),
    non_five_star_high_level_sum_mode: nonFiveStarHighLevelSumMode.value,
    non_five_star_high_level_sum_weighted_threshold: clampNumber(
      nonFiveStarHighLevelSumWeightedThreshold.value,
      0,
      216,
      12,
    ),
    non_five_star_high_level_sum_grease_threshold: clampNumber(
      nonFiveStarHighLevelSumGreaseThreshold.value,
      0,
      2730,
      180,
    ),
    non_five_star_high_level_only_check_attribute: nonFiveStarHighLevelOnlyCheckAttribute.value,
    non_five_star_high_level_only_check_secondary: nonFiveStarHighLevelOnlyCheckSecondary.value,
    non_five_star_high_level_only_check_skill: nonFiveStarHighLevelOnlyCheckSkill.value,
    non_five_star_high_level_only_require_all_entries:
      nonFiveStarHighLevelOnlyRequireAllEntries.value,
    non_five_star_high_level_only_require_all_stat_types:
      nonFiveStarHighLevelOnlyRequireAllStatTypes.value,
    non_five_star_high_level_any_require_all_stat_types:
      nonFiveStarHighLevelAnyRequireAllStatTypes.value,
    non_five_star_high_level_sum_require_all_stat_types:
      nonFiveStarHighLevelSumRequireAllStatTypes.value,
    same_type_treasure_limit_enabled: sameTypeTreasureLimitEnabled.value,
    same_type_treasure_limit: Math.max(1, Number(sameTypeTreasureLimit.value) || 1),
    same_type_group_mode: sameTypeGroupMode.value,
    same_type_keep_best: sameTypeKeepBest.value,
    same_type_keep_best_mode: sameTypeKeepBestMode.value,
    same_type_non_downgrade_filter: sameTypeNonDowngradeFilter.value,
    redundant_cleanup_enabled: redundantCleanupEnabled.value,
    redundant_cleanup_trigger: redundantCleanupTrigger.value,
    redundant_action: redundantAction.value,
    sound_volume: clampNumber(soundVolume.value, 0, 100, 100),
    start_sound_enabled: startSoundEnabled.value,
    stop_sound_enabled: stopSoundEnabled.value,
    complete_sound_enabled: completeSoundEnabled.value,
    start_sound: startSound.value || 'enable',
    stop_sound: stopSound.value || 'disable',
    complete_sound: completeSound.value || 'audio1',
    update_mirror: updateGithubMirror.value,
    update_flow: updateFlow.value,
    update_github_mirror: updateGithubMirror.value,
    update_proxy: proxyUrl,
    update_mirrorchyan_res_id: updateMirrorChyanResId.value,
    update_mirrorchyan_cdk: updateMirrorChyanCdk.value,
    update_mirrorchyan_user_agent: updateMirrorChyanUserAgent.value || 'EER_APP',
  }
})

async function getConfig() {
  const response = await fetch(`/api/config`)
  const result = await response.json()
  const {
    version,
    trash_weapon_ids,
    treasure_essence_stats,
    treasure_action,
    trash_action,
    non_five_star_behavior,
    auto_page_flip,
    fix_grid_row_offset_after_page_flip,
    scan_click_delay_ms_windows,
    scan_click_delay_ms_cloud,
    skip_locked_essence,
    skip_deprecated_essence,
    window_size_mode,
    window_width,
    window_height,
    window_last_width,
    window_last_height,
    high_level_treasure_enabled,
    high_level_treasure_attribute_threshold,
    high_level_treasure_secondary_threshold,
    high_level_treasure_skill_threshold,
    high_level_treasure_match_mode,
    high_level_treasure_sum_threshold,
    high_level_treasure_sum_mode,
    high_level_treasure_sum_weighted_threshold,
    high_level_treasure_sum_grease_threshold,
    high_level_treasure_only_check_attribute,
    high_level_treasure_only_check_secondary,
    high_level_treasure_only_check_skill,
    high_level_treasure_only_require_all_entries,
    high_level_treasure_only_require_all_stat_types,
    high_level_treasure_any_require_all_stat_types,
    high_level_treasure_sum_require_all_stat_types,
    non_five_star_separate_high_level_settings,
    non_five_star_high_level_attribute_threshold,
    non_five_star_high_level_secondary_threshold,
    non_five_star_high_level_skill_threshold,
    non_five_star_high_level_match_mode,
    non_five_star_high_level_sum_threshold,
    non_five_star_high_level_sum_mode,
    non_five_star_high_level_sum_weighted_threshold,
    non_five_star_high_level_sum_grease_threshold,
    non_five_star_high_level_only_check_attribute,
    non_five_star_high_level_only_check_secondary,
    non_five_star_high_level_only_check_skill,
    non_five_star_high_level_only_require_all_entries,
    non_five_star_high_level_only_require_all_stat_types,
    non_five_star_high_level_any_require_all_stat_types,
    non_five_star_high_level_sum_require_all_stat_types,
    same_type_treasure_limit_enabled,
    same_type_treasure_limit,
    same_type_group_mode,
    same_type_keep_best,
    same_type_keep_best_mode,
    same_type_non_downgrade_filter,
    redundant_cleanup_enabled,
    redundant_cleanup_trigger,
    redundant_action,
    sound_enabled,
    sound_volume,
    start_sound_enabled,
    stop_sound_enabled,
    complete_sound_enabled,
    start_sound,
    stop_sound,
    complete_sound,
    update_flow,
    update_github_mirror,
    update_mirror,
    update_proxy,
    update_mirrorchyan_res_id,
    update_mirrorchyan_cdk,
    update_mirrorchyan_user_agent,
  } = result
  configVersion.value = version
  treasureEssenceStats.value = treasure_essence_stats
  treasureAction.value = treasure_action
  trashAction.value = trash_action
  nonFiveStarBehavior.value = non_five_star_behavior || 'process'
  autoPageFlip.value = auto_page_flip !== undefined ? auto_page_flip : true
  fixGridRowOffsetAfterPageFlip.value = fix_grid_row_offset_after_page_flip !== false
  loadScanClickDelay(scan_click_delay_ms_windows, scan_click_delay_ms_cloud)
  skipLockedEssence.value = skip_locked_essence === true
  skipDeprecatedEssence.value = skip_deprecated_essence === true
  windowSizeMode.value =
    window_size_mode === 'default' || window_size_mode === 'custom' ? window_size_mode : 'remember'
  windowWidth.value = window_width || 1600
  windowHeight.value = window_height || 900
  windowLastWidth.value = window_last_width || 1600
  windowLastHeight.value = window_last_height || 900
  highLevelTreasureEnabled.value = high_level_treasure_enabled
  highLevelTreasureAttributeThreshold.value = high_level_treasure_attribute_threshold
  highLevelTreasureSecondaryThreshold.value = high_level_treasure_secondary_threshold
  highLevelTreasureSkillThreshold.value = high_level_treasure_skill_threshold
  highLevelTreasureMatchMode.value = high_level_treasure_match_mode || 'any'
  highLevelTreasureSumThreshold.value = high_level_treasure_sum_threshold || 6
  highLevelTreasureSumMode.value = high_level_treasure_sum_mode || 'level'
  highLevelTreasureSumWeightedThreshold.value = high_level_treasure_sum_weighted_threshold ?? 12
  highLevelTreasureSumGreaseThreshold.value = high_level_treasure_sum_grease_threshold ?? 180
  highLevelTreasureOnlyCheckAttribute.value = high_level_treasure_only_check_attribute !== false
  highLevelTreasureOnlyCheckSecondary.value = high_level_treasure_only_check_secondary !== false
  highLevelTreasureOnlyCheckSkill.value = high_level_treasure_only_check_skill !== false
  highLevelTreasureOnlyRequireAllEntries.value =
    high_level_treasure_only_require_all_entries === true
  highLevelTreasureOnlyRequireAllStatTypes.value =
    high_level_treasure_only_require_all_stat_types === true
  highLevelTreasureAnyRequireAllStatTypes.value =
    high_level_treasure_any_require_all_stat_types === true
  highLevelTreasureSumRequireAllStatTypes.value =
    high_level_treasure_sum_require_all_stat_types === true
  nonFiveStarSeparateHighLevelSettings.value = non_five_star_separate_high_level_settings || false
  nonFiveStarHighLevelAttributeThreshold.value = non_five_star_high_level_attribute_threshold || 3
  nonFiveStarHighLevelSecondaryThreshold.value = non_five_star_high_level_secondary_threshold || 3
  nonFiveStarHighLevelSkillThreshold.value = non_five_star_high_level_skill_threshold || 3
  nonFiveStarHighLevelMatchMode.value = non_five_star_high_level_match_mode || 'any'
  nonFiveStarHighLevelSumThreshold.value = non_five_star_high_level_sum_threshold || 6
  nonFiveStarHighLevelSumMode.value = non_five_star_high_level_sum_mode || 'level'
  nonFiveStarHighLevelSumWeightedThreshold.value =
    non_five_star_high_level_sum_weighted_threshold ?? 12
  nonFiveStarHighLevelSumGreaseThreshold.value =
    non_five_star_high_level_sum_grease_threshold ?? 180
  nonFiveStarHighLevelOnlyCheckAttribute.value =
    non_five_star_high_level_only_check_attribute !== false
  nonFiveStarHighLevelOnlyCheckSecondary.value =
    non_five_star_high_level_only_check_secondary !== false
  nonFiveStarHighLevelOnlyCheckSkill.value = non_five_star_high_level_only_check_skill !== false
  nonFiveStarHighLevelOnlyRequireAllEntries.value =
    non_five_star_high_level_only_require_all_entries === true
  nonFiveStarHighLevelOnlyRequireAllStatTypes.value =
    non_five_star_high_level_only_require_all_stat_types === true
  nonFiveStarHighLevelAnyRequireAllStatTypes.value =
    non_five_star_high_level_any_require_all_stat_types === true
  nonFiveStarHighLevelSumRequireAllStatTypes.value =
    non_five_star_high_level_sum_require_all_stat_types === true
  sameTypeTreasureLimitEnabled.value = same_type_treasure_limit_enabled || false
  sameTypeTreasureLimit.value = same_type_treasure_limit || 1
  sameTypeGroupMode.value = same_type_group_mode || 'by_stat'
  sameTypeKeepBest.value = same_type_keep_best !== false
  sameTypeKeepBestMode.value = same_type_keep_best_mode || 'sequential'
  sameTypeNonDowngradeFilter.value = same_type_non_downgrade_filter !== false
  redundantCleanupEnabled.value = redundant_cleanup_enabled === true
  redundantCleanupTrigger.value = redundant_cleanup_trigger || 'scan_complete'
  redundantAction.value = redundant_action || 'deprecate'
  syncSoundEnabled(sound_enabled !== false)
  soundVolume.value = sound_volume ?? 100
  startSoundEnabled.value = start_sound_enabled !== false
  stopSoundEnabled.value = stop_sound_enabled !== false
  completeSoundEnabled.value = resolveCompleteSoundEnabled(complete_sound_enabled)
  startSound.value = start_sound || 'enable'
  stopSound.value = stop_sound || 'disable'
  completeSound.value = complete_sound || 'audio1'
  updateFlow.value = normalizeUpdateFlow(update_flow, update_mirror)
  updateGithubMirror.value = update_github_mirror || getLegacyGithubMirror(update_mirror)
  updateMirrorChyanResId.value = update_mirrorchyan_res_id || ''
  updateMirrorChyanCdk.value = update_mirrorchyan_cdk || ''
  updateMirrorChyanUserAgent.value = update_mirrorchyan_user_agent || 'EER_APP'

  // 解析代理配置
  if (update_proxy) {
    updateProxyEnabled.value = true
    const match = update_proxy.match(/:(\d+)$/)
    updateProxyPort.value = match ? match[1] : '7890'
  } else {
    updateProxyEnabled.value = false
    updateProxyPort.value = '7890'
  }

  selectedWeaponIds.value = Array.from(weaponsMap.value.keys()).filter(
    (weaponId) => !trash_weapon_ids.includes(weaponId),
  )
}

/** 从旧 update_mirror 字段中提取 GitHub 下载镜像。 */
function getLegacyGithubMirror(value: string | undefined): string {
  if (!value || value === 'cn' || value === 'cn_yituliu' || value === 'mirrorchyan') return 'github'
  return value
}

/** 将旧配置字段转换为新的更新流程字段。 */
function normalizeUpdateFlow(value: string | undefined, legacyMirror: string | undefined): string {
  if (value === 'cn') return 'cn_yituliu'
  if (value === 'cn_yituliu' || value === 'cn_mirrorchyan' || value === 'github') return value
  if (legacyMirror === 'cn') return 'cn_yituliu'
  return 'github'
}

async function postConfig(options?: { keepalive?: boolean }) {
  await fetch(`/api/config`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ ...config.value, sound_enabled: soundEnabled.value }),
    keepalive: options?.keepalive === true,
  })
}

function startConfigWatch() {
  stopConfigWatcher()
  stopConfigWatch = watch(
    config,
    () => {
      void postConfig()
    },
    { deep: true },
  )
}

function stopConfigWatcher() {
  stopConfigWatch?.()
  stopConfigWatch = null
}

/** 页面真正卸载（含直接关闭窗口）时用 keepalive 补提交防抖中的输入。 */
function handlePageHide() {
  if (!configLoaded || settingsUnmounted) return
  if (!hasPendingScanClickDelay()) return
  // 先停 watcher，避免 flush 修改配置后 watcher 再发一次重复的 POST。
  stopConfigWatcher()
  if (flushScanClickDelay()) {
    void postConfig({ keepalive: true })
  }
  // pagehide 可能只是进入 bfcache 而非真正卸载，恢复监听继续自动保存。
  startConfigWatch()
}

/** 按当前选择的模式把窗口调整为对应尺寸，无需重启程序。 */
async function applyWindowSize() {
  const size =
    windowSizeMode.value === 'custom'
      ? { width: config.value.window_width, height: config.value.window_height }
      : windowSizeMode.value === 'remember'
        ? { width: windowLastWidth.value, height: windowLastHeight.value }
        : { width: 1600, height: 900 }

  try {
    const response = await fetch(`/api/window/resize`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(size),
    })
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }
    useToast().success(`窗口大小已调整为 ${size.width}×${size.height}`)
  } catch (error) {
    useToast().reportError('调整窗口大小', error)
  }
}

async function fetchWeaponEssenceCounts() {
  try {
    const response = await fetch(`/api/weapon_essence_counts`)
    const result = await response.json()
    weaponEssenceCounts.value = result.counts
  } catch (error) {
    console.error('Failed to fetch weapon essence counts:', error)
  }
}

function onStatusPollingToggle(enabled: boolean | null) {
  if (enabled === null) return
  setScanningStatusPolling(enabled)
  if (enabled) {
    startPolling()
  }
}

async function startPolling() {
  // 获取一次
  await fetchWeaponEssenceCounts()

  if (!statusPollingEnabled.value) {
    // 未启用轮询
    return
  }

  const poll = async () => {
    if (!statusPollingEnabled.value) {
      // 轮询被禁用，停止
      return
    }

    if (isScanning.value) {
      // 扫描中 快速轮询并更新
      await fetchWeaponEssenceCounts()
      setTimeout(poll, 1000)
    } else {
      // 待机 只检查状态不更新数据
      setTimeout(poll, 5000)
    }
  }

  poll()
}

onMounted(() => {
  window.addEventListener('pagehide', handlePageHide)
})

onMounted(async () => {
  await Promise.all([loadBuiltinSounds(), getConfig()])
  // 卸载后才加载完成的配置不再装 watcher/轮询，避免残留监听继续保存。
  if (settingsUnmounted) return
  configLoaded = true
  // 先装 watcher，避免首轮武器数量请求等待期间改设置却不会保存
  startConfigWatch()
  await startPolling()
})

onUnmounted(() => {
  settingsUnmounted = true
  window.removeEventListener('pagehide', handlePageHide)
  stopConfigWatcher()
  if (!configLoaded) {
    // 配置未加载完成（或加载失败）时不能用默认值整份回写。
    disposeScanClickDelay()
    return
  }
  // 防抖等待期间离开页面时补提交，避免刚输入的值丢失；watcher 已停止，只保存一次。
  if (flushScanClickDelay()) {
    void postConfig()
  }
})
</script>

<style scoped lang="scss">
$weapon-icon-size: 3.5rem;

.group-icon {
  width: 2rem;
  height: 2rem;
}

.customize-button {
  height: $weapon-icon-size !important;
  width: $weapon-icon-size !important;
}

.weapon-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, $weapon-icon-size);
  gap: calc($weapon-icon-size / 10);
}

.weapon-item {
  width: $weapon-icon-size;
  height: $weapon-icon-size;
  cursor: pointer;
  transition: transform 0.15s;

  &:hover {
    transform: scale(1.05);
  }
}

.weapon-disabled {
  opacity: 0.4;
  filter: grayscale(0.8);
  transition:
    opacity 0.15s,
    filter 0.15s;
}
</style>
