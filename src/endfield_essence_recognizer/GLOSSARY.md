# 后端 / 识别核心术语表（GLOSSARY v0）

本表是 EER 后端“截图识别 → 分类 → 认领 → 最终评估 → 游戏内动作”链路的共享术语来源。前端页面、调试/追踪工具在解释这些概念时应引用本表的核心定义，不要各自根据枚举名或界面文案重新发明解释。

- **核对基准**：2026-12-20 的本仓库代码；当时 `schemas/user_setting.py` 中 `UserSetting._VERSION = 12`。
- **范围**：`src/endfield_essence_recognizer/` 下的识别（recognition）、扫描（scanner）、布局（layout）、窗口坐标缩放（window/scaling）、宝藏基质配置与用户设置（schemas/profile、schemas/user_setting）、扫描结果同步（services/scanner_service）。
- **不在本表范围**：前端组件与样式、更新器、派遣任务、刷取计算、调试追踪的事件格式与界面展示。调试器术语表可以引用本表，但不应把本表当作调试事件 schema。
- **写法约定**：为简洁，正文中的 `core/...`、`schemas/...`、`services/...` 相对 `src/endfield_essence_recognizer/`；`frontend/...`、`tests/...` 相对仓库根。函数/类只写符号名，不写会漂移的行号。“按代码”表示当前实现事实；“待确认”表示仅靠代码无法确定设计意图，或发现文案/实现不一致、需要维护者确认的点。**以代码为准，不以过时 docstring 或口语为准。**

## 1. 怎么读，以及最容易搞混的层级

遇到一个说法时，先问它属于哪一层：

| 层 | 负责 | 典型回答 | 代码入口 |
| --- | --- | --- | --- |
| 识别 | 从截图读出字段，不判断好坏 | “这个基质是无瑕；基础词条是攻击提升 +6；已锁定” | `core/recognition/`、`core/scanner/engine.py::recognize_essence` |
| 分类（Layer 1） | 依据稀有度、高等级规则、武器/自定义匹配，给出初始 `EssenceQuality` | “它初始是宝藏” | `core/scanner/classifier.py::classify_essence` |
| 认领（Layer 2） | 在扫描批次内决定这枚基质的等级是否被接收、归到哪个武器/属性组合名额 | “它被接收；它只是存量跳过；它达到上限被拒” | `core/scanner/claimer.py::ClaimContext.claim` |
| 最终评估 / 日志（Layer 3） | 将分类和认领合成最终 `EvaluationResult`、生成中文日志 | “它最终是养成材料，不保留” | `core/scanner/log_builder.py::build_evaluation_result` |
| 动作 | 根据最终质量和用户设置，决定点击锁定/弃用按钮 | “点一下锁定” 或 “点一下弃用” | `core/scanner/action_logic.py::decide_actions` |
| 落盘 / 同步 | 扫描结束后把认领得到的等级写回 `treasure_matrix` | “写进宝藏基质配置” | `services/scanner_service.py::_on_scan_complete`、`_sync_to_treasure_matrix` |

> **“判定”不是代码阶段名。** 代码里没有 `judge` 阶段；“判定”通常只是对“分类 / 认领 / 最终评估”的统称。尤其不要把 `core/scanner/evaluate.py` 当成主评估流程：该文件现在只保留等级比较、权重、语义重排等公共工具，真正的评估链路由 `classifier.py`、`claimer.py`、`log_builder.py`、`action_logic.py` 共同完成。

### 1.1 一次扫描的主流程

```text
每页开始（自动翻页引擎在翻页完成后）
  └─ 扫描前角标检测：卡片是否“已锁定 / 已弃用”？且对应 skip_* 开关开启？
       ├─ 是 → 不点击、不识别；只计入“角标跳过”统计
       └─ 否 → 逐格：
            点击 → 等待 → recognize_essence() → EssenceData
              ├─ 锁定/弃用状态为 MAYBE_*（识别不确定）
              │    → 直接继续；不分类、不认领、不计总数、不动作
              └─ 否则：
                   classify_essence() → ClassificationResult
                   ClaimContext.claim() → ClaimResult（非 TREASURE 直接返回空结果）
                   build_evaluation_result() → EvaluationResult（最终质量、日志、stop_scan）
                   统计总数 / 冗余清理记账
                   decide_actions() → 按最终质量与设置点击“锁定/弃用”
  扫描结束后（可选）冗余清理 → 汇总日志 → ScannerService 同步等级到 profile
```

“单次识别”是例外路径：`recognize_once` / `OneTimeRecognitionEngine` 只做场景检查、识别、分类、生成日志，**不认领、不执行动作、不统计、不应用扫描前角标跳过开关**。不要把单次识别日志当成一次完整扫描的结果。

## 2. 核心对象与三层输出

| 对象 | 产生者 | 关键字段 | 说明 |
| --- | --- | --- | --- |
| `EssenceData` | `recognize_essence` | `stats`、`stat_types`、`levels`、`rarity`、`abandon_label`、`lock_label` | 原始识别结果。`stats/stat_types/levels` 按**屏幕识别位置** 0/1/2 排列，不保证是“基础、附加、技能”的语义顺序。 |
| `ClassificationResult` | `classify_essence` | `quality`、`matched_weapon_ids`、`all_matched_weapon_ids`、`all_blocked`、`is_high_level`、`stop_scan`、`high_level_info`、`custom_treasure_name` | Layer 1 输出；`quality` 尚未经过认领拒绝/降级。 |
| `ClaimResult` | `ClaimContext.claim` | `accepted_weapon_id`、`updated_levels`、`cascade_updated`、`reject_reason`、`claim_kind`、`owner_key`、`released_levels` | Layer 2 输出；纯逻辑，不直接写 profile。`reject_reason` 仅表示认领被拒；`reject_reason is None` **不等于**一定落盘。 |
| `EvaluationResult` | `build_evaluation_result` | `quality`、`log_message`、`matched_weapons`、`matched_weapons_all_blocked`、`is_high_level`、`stop_scan` | 最终评估结果。认领被拒时 `quality` 会从 `TREASURE` 降为 `TRASH`；不保留 `reject_reason` 字段。 |
| `ClaimContext` | 引擎每次扫描开始时创建 | `best_levels`、`treasure_counts`、`equal_skips`、`group_scanned` | 扫描批次级认领状态；扫描开始时从当前 profile 的 `treasure_matrix` 初始化。 |
| `ScannerContext` | `build_scanner_context` / 依赖注入 | 各识别器、`static_game_data`、`SkipMarkerDetector` | 识别器集合；不持有用户设置。 |

> **`EvaluationResult.quality` 才是动作依据。** 分类得到 `TREASURE` 后，`ClaimContext.claim` 可能因数量上限（`LIMIT`）、留大弃小（`WORSE_LEVEL`）或非降级原则（`NON_DOWNGRADE`）拒绝，最终 `EvaluationResult.quality` 变为 `TRASH`，随后 `decide_actions` 会按 `trash_action` 处理，而不是 `treasure_action`。

## 3. 识别术语

### 3.1 识别结果、失败与“不确定”

| 说法 | 在代码中的含义 | 不是 |
| --- | --- | --- |
| 识别 | `recognize_essence` 从当前游戏界面截图读出属性、等级、稀有度、锁定/弃用按钮状态 | 不是质量判断；不做宝藏/养成材料分类 |
| 未识别 / 识别失败 | 某个字段没有产出有效值：属性返回 `None`，等级返回 `None`，稀有度走 fallback 为 `OTHER`，锁定/弃用走 fallback 为 `MAYBE_*` | 不等于“这格被跳过了”，也不等于 `EssenceQuality.SKIP` |
| 识别不确定 | 面板锁定/弃用按钮匹配分数低，fallback 为 `MAYBE_LOCKED` / `MAYBE_ABANDONED` | 不是“未锁定/未弃用”；引擎会直接跳过该格，不做分类和动作 |
| 漏识别 | 排障口语：本应读出的字段变成了 `None` 或 fallback，或本应跳过的角标没被检出 | 不是枚举/字段；没有统一的“漏识别计数” |
| 误识别 | 排障口语：读出了错误的非空值（认错词条、等级多/少一级、稀有度颜色认错、锁定与弃用角标混淆等） | 不是代码状态；代码不会对误识别做自动纠正 |
| 误判 | 排障口语：识别可能正确，但最终分类/认领/动作与用户预期不符（例如上限拒绝、武器被拦截、非降级过滤、非无瑕处理、高等级阈值、动作开关） | 不要把所有“结果不对”都归因于 OCR/模板识别 |
| 不识别 | 建议避免的说法；代码里没有这个状态 | 请改说：未点击（角标跳过 / 跳过行数）、识别失败（`None`/fallback）、不确定（`MAYBE_*`）、已识别但不处理（`SKIP`） |

几类典型后果：

- 属性识别为 `None`：`stat_types` 对应位置为 `None`，武器匹配通常匹配不到；`_is_missing_stats` 会认为缺少该类型；高等级判定的该位置不达标；三项相加只累加已识别类型的词条。
- 等级识别为 `None`：认领/落盘时按 `None → 1` 归一化；高等级判定的该行不达标；但 `DEPRECATE_IF_MISSING_STATS` 只检查词条是否存在，**不检查等级是否读出**。
- 面板锁定/弃用为 `MAYBE_*`：引擎在 `recognize_essence` 之后直接 `continue`；不计入总数、不认领、不执行动作。冗余清理回访时遇到 `MAYBE_*` 会记录“识别不确定，跳过”。
- 稀有度 fallback 为 `OTHER`：会进入“非无瑕基质”分支；因此一次稀有度漏识别可能意外触发 `non_five_star_behavior`。
- 角标检测不确定或越界：`SkipMarkerDetector` 按“未标记”处理，回退到点击后识别，**只可能少跳过，不会错跳过**。

识别器的阈值/回退（用于理解“为什么会漏 / 为什么是不确定”，分数不是概率）：

| 识别对象 | 实现 | 判定要点 | 低分回退 |
| --- | --- | --- | --- |
| 属性词条 | `TemplateRecognizer`，模板来自 `templates/generated/` | 最高分 ≥ 0.75 为高置信；≥ 0.50 但低于 0.75 仍返回最佳标签并告警；< 0.50 返回 `None` | 无 fallback（`recognize_essence` 保留 `None`） |
| 词条等级 | `AttributeLevelRecognizer` + `BrightnessDetector` | 在标称亮点附近搜索；采样亮度 > max(200, 本行最亮 × 0.8)；亮点连续亮到暗点即停 | 没有亮起 → `None`；整帧裁剪越界 → 三个 `None` |
| 稀有度 | `HueRecognizer`，取 ROI 平均色 | 饱和度 ≥ 50；色相角距离 ≤ 15° 才算命中 | `RarityLabel.OTHER` |
| 锁定状态 | `TemplateRecognizer`（`已锁定.png` / `未锁定.png`） | 高阈值 0.75、低阈值 0.50，和属性类似 | `LockStatusLabel.MAYBE_LOCKED` |
| 弃用状态 | `TemplateRecognizer`（`已弃用.png` / `未弃用.png`） | 同上 | `AbandonStatusLabel.MAYBE_ABANDONED` |
| 界面场景 | `TemplateRecognizer`（`武器基质.png`） | 高/低阈值均为 0.80 | `UISceneLabel.UNKNOWN` |
| 卡片“已操作标记” | `SkipMarkerDetector`，专用角标模板 | 两个模板取最高分，常规灰度匹配 ≥ 0.45 即命中；普通匹配不足时用高通滤波后的颜色/灰度通道回退（≥ 0.50）；搜索窗越界返回 -1.0 | 不跳过（按未标记处理） |

### 3.2 稀有度：`RarityLabel` 与中文名称

`RarityLabel` 是 `StrEnum`，**枚举值本身不是中文**；中文名称来自 `engine.recognize_essence` 的展示映射与扫描汇总。

| 枚举 | `.value` | 中文名称 | 颜色（日志/主题） | 说明 |
| --- | --- | --- | --- | --- |
| `RarityLabel.FIVE` | `"5"` | **无瑕** | 黄色（`<yellow>`；目标 BGR `(3, 186, 255)`，即 RGB `(255, 186, 3)`） | 5 星稀有度；`non_five_star_behavior` 只对 `rarity != FIVE` 生效 |
| `RarityLabel.FOUR` | `"4"` | **高纯** | 品红/紫色（`<magenta>`；目标 BGR `(250, 82, 148)`，即 RGB `(148, 82, 250)`） | 4 星稀有度；属于“非无瑕” |
| `RarityLabel.OTHER` | `"other"` | **其他** | 日志显示“其他” | 未命中前两种颜色或饱和度不足的 fallback；不等于“3 星” |

**重要核对结论：`NonFiveStarBehavior` 的 docstring 写错了。** 它写的是：

> “5-star 即高纯基质（黄色），非5-star即非高纯基质。”

当前代码事实相反：

- 5-star（`RarityLabel.FIVE`）是**无瑕**，黄色；不是高纯。
- 4-star（`RarityLabel.FOUR`）是**高纯**，紫色/品红；不是黄色。
- `classify_essence` 的分支是 `if data.rarity != RarityLabel.FIVE:`，所以“非无瑕”包括**高纯（FOUR）和其他（OTHER）**，不是“非高纯”。
- 这里的 “5-star” 指**基质稀有度**，不是武器稀有度。武器有 6★/5★/4★/3★（前端“按稀有度快捷选择”选的是武器），与基质的 `FIVE/FOUR/OTHER` 是两套体系；`NonFiveStarBehavior` 只看基质的 `RarityLabel`。

前端设置页把该选项写作“非无瑕基质(紫色及以下)”“当作无瑕基质并继续操作”，与代码的 `rarity != FIVE` 一致。**以 `RarityLabel` 和 `classify_essence` 为准；docstring 的错误说法不要写进任何文档。**

写法变体：

- **无瑕**是规范写法。后端字段、日志和本表都用“无瑕”；前端有少量“无暇”文案（`frontend/src/pages/treasure-matrix.vue`、`frontend/src/components/WeaponDetailDialog.vue`），属于笔误/写法变体；后端个别注释也写作“五无瑕”“非无暇”（`classifier.py`、`tests/unit/core/scanner/test_classifier.py`），同样是笔误，不应据此推断有另一个术语。
- **弃用**是代码与界面的规范写法（`AbandonStatusLabel.ABANDONED = "已弃用"`、`SkipMarkerLabel.DEPRECATED = "已弃用"`、`Action.DEPRECATE`、UI“标记为弃用”）。当前仓库检索不到“弃置”这个字段/标签/文案；若口语说“弃置”，应理解为“标记为弃用（作为养成材料）”，**不是销毁/删除基质**。
- `core/farming_calculator.py` 的注释仍使用“完美基质”“刻写券”，而扫描/设置/前端使用“基质”“预刻券”。代码没有定义这两组词是否同一概念的旧称（待确认），且该模块属于刷取计算而非识别核心链路；本表不把“完美基质/刻写券”作为核心术语。前端/刷取计算术语表如需收录，应标注为“疑似旧称/待确认”。

### 3.3 词条、语义类型与顺序

- **基质 / 武器基质**：被识别和装备的对象。**词条**：基质上的三条属性，如“攻击提升 +6”。
- `StatType` 是词条的**语义类型**：

| 枚举 | 数值 | 常见中文别名 | 代码中的槽位名 | 等级范围 |
| --- | --- | --- | --- | --- |
| `StatType.ATTRIBUTE` | `"ATTRIBUTE"` | 基础属性 / 主属性 | `attribute`（武器 `stat1_id`、profile `affix1`） | 1–6 |
| `StatType.SECONDARY` | `"SECONDARY"` | 附加属性 / 次属性 | `secondary`（`stat2_id`、`affix2`） | 1–6 |
| `StatType.SKILL` | `"SKILL"` | 技能属性 / 技能 | `skill`（`stat3_id`、`affix3`） | 1–3 |

引擎日志把三者简写为“基础 / 附加 / 技能”；`game_data/models/v2.py` 的 docstring 用“主属性 / 次属性 / 技能”。它们是同一组类型的不同叫法。

- **位置顺序 vs 语义顺序**：`EssenceData.stats/stat_types/levels` 的下标 0/1/2 是**面板上第几行**；武器 `stat1/2/3`、profile `affix1/2/3` 和认领用的等级元组是**语义顺序**（基础、附加、技能）。`_normalize_by_stat_type` 把识别位置顺序重排为语义顺序；未识别类型/重复类型的位置按原相对顺序补入剩余空槽；缺失等级按 1 级。认领键、清理记录等级都使用归一化后的结果。**不要把识别日志里的顺序直接当成属性/附加/技能顺序。**
- **同类型词条重复**：同一个 `StatType` 出现多次（例如两个“附加属性”）。这在不使用预刻券时可能是正常游戏结果，不是识别错误。`_duplicate_stat_types_note` 会在识别日志里标注；「和」模式要求三种语义类型齐备，不能用重复类型顶替缺失类型。
- **`LevelTuple`**：`(基础属性等级, 附加属性等级, 技能属性等级)`。`treasure_matrix` 的 `affix1_level` / `affix2_level` / `affix3_level` 与之一一对应。
- **属性组合 / stat key**：三个词条 stat ID 的元组，默认按语义顺序。用于自定义宝藏匹配、按基质分组和组扫描计数。注意“属性组合”不是“属性等级”。

### 3.4 卡片角标“已操作标记” vs 面板锁定/弃用状态

这是两种**不同来源**的状态，只是有相同的状态名称，并被不同的识别器/模板读取：

| 维度 | 卡片角标（已操作标记） | 信息面板按钮状态 |
| --- | --- | --- |
| 代码枚举 | `SkipMarkerLabel` | `LockStatusLabel`、`AbandonStatusLabel` |
| 读取时机 | 点击卡片**之前**，整页截图一次性检测 | 点击卡片、等待界面更新之后，随 `recognize_essence` 读取 |
| 位置 | 未点开的卡片左下角角标；两种角标在同一位置，共用一个搜索窗 | 右侧信息面板上的锁定/弃用按钮 ROI |
| 模板文件 | `卡片锁定标记.png`、`卡片弃用标记.png` | `已锁定.png`、`未锁定.png`、`已弃用.png`、`未弃用.png` |
| 阈值 | 0.45 | 高 0.75 / 低 0.50 |
| 可能的标签 | `LOCKED`（已锁定）、`DEPRECATED`（已弃用）；**没有未锁定/未弃用/不确定值** | `LOCKED` / `NOT_LOCKED` / `MAYBE_LOCKED`；`ABANDONED` / `NOT_ABANDONED` / `MAYBE_ABANDONED` |
| 用途 | 决定是否跳过“点击 → 整屏识别”；只省时间 | 作为 `EssenceData` 状态输入认领后的动作判定；`MAYBE_*` 会让该格不处理 |
| 开关 | `skip_locked_essence` / `skip_deprecated_essence`；默认都关闭 | 无独立开关；始终随识别读取（单次识别也读，但不认领） |
| 失败/低分 | 视为未标记，回退到点击后识别（fail-open） | 回退为 `MAYBE_*`；引擎直接跳过该格 |

要点：

- “**已操作标记**”是 `skip_marker.py` 对卡片锁定/弃用角标的统称，表示“用户已经对这张卡做过决定”。检测到任意一种即算已操作；两种角标不会同时命中同一格（取分数更高的模板）。
- 角标和面板**不会互相校验**：走角标跳过时不会再去读面板，走面板时也不会验证角标。`SkipMarkerLabel.DEPRECATED` 与 `AbandonStatusLabel.ABANDONED` 的字面值都是“已弃用”，但不是同一个变量；阅读代码/调试数据时必须带枚举名。
- **已锁定/已弃用不是质量分类**：锁定的可能是养成材料，被弃用的也可能是宝藏（用户手动操作）。它们只描述用户/界面状态；最终质量看 `EssenceQuality`，动作看 `Action`。默认设置下 `treasure_action=LOCK`、`trash_action=UNLOCK` 只是默认倾向，不是身份等同。
- “锁定”与“弃用”是两个独立按钮/状态：锁定不会自动取消弃用，取消弃用/解锁也不会互相替代。要同时清掉，需 `UNLOCK_AND_UNDEPRECATE`（或分别执行 `UNLOCK` 与 `UNDEPRECATE`）。
- `AbandonStatusLabel` / `abandon_label` / `CLICK_ABANDON` 里的 `abandon` 对应界面/文档的“弃用”，不是“放弃识别/丢弃”。`deprecated`/`deprecate` 在代码里同样指“弃用”。

## 4. 分类、认领、最终评估与动作

### 4.1 分类（Layer 1）

`classify_essence(data, setting, static_game_data)` 的判定顺序（简化）：

1. **非无瑕分支**：若 `data.rarity != RarityLabel.FIVE`，先按 `non_five_star_behavior` 处理（见 4.1.1）。`HIGH_LEVEL_ONLY` 会在此直接返回；`PROCESS` 继续往下。
2. **高等级属性词条判定**：`_evaluate_high_level_treasure`（`high_level_treasure_enabled` 控制）。命中会得到 `is_high_level=True` 和 `high_level_info`；它独立于武器匹配，能单独把基质判成宝藏。
3. **武器匹配**：按语义类型各取**第一个**识别到的 stat，组成 `(attribute, secondary, skill)`，在静态数据中精确匹配 `(stat1_id, stat2_id, stat3_id)`。缺任一语义类型或属性未识别，通常匹配不到任何武器。
4. **自定义宝藏匹配**：按 `treasure_essence_stats` 和 `treasure_essence_match_mode` 检查；命中可直接 TREASURE，并返回 `custom_treasure_name`。自定义 ID 为 `custom:{id}`；自定义命中的 `matched_weapon_ids` 可能包含自定义 ID，而不只是内置武器。
5. **无匹配武器**：若高等级命中 → TREASURE（`is_high_level=True`）；否则 TRASH。
6. **有匹配武器**：从 `matched_weapon_ids` 中减去 `trash_weapon_ids`。若还有剩余 → TREASURE；若全部被拦截 → 高等级命中则仍 TREASURE（`all_blocked=True`），否则 TRASH。

**`trash_weapon_ids` 的真实含义**：它是“用户**没有**勾选为宝藏的武器”的补集/拦截列表，不是独立的“垃圾武器分类”。前端“将以下武器所对应的基质视为宝藏”的勾选列表 = 全部武器 − `trash_weapon_ids`。默认 `trash_weapon_ids=[]`，即没有武器被拦截；此时任何武器匹配都视为宝藏（除非被上限/非降级/留大弃小拒绝）。

- `matched_weapon_ids`：文档写“已排除 `trash_weapon_ids`”；正常路径确实如此，但“所有匹配武器被拦截 + 高等级”分支会把被拦截的 ID 留在 `matched_weapon_ids` 中（同时 `all_blocked=True`）。判断是否被拦截应看 `all_blocked`，不能只看 `matched_weapon_ids` 是否非空。见第 9.2 节。
- `all_matched_weapon_ids`：匹配到的全部武器，含被拦截的；用于日志展示“虽然匹配……但均被拦截”。
- `all_blocked`：表示没有可接收的未拦截候选。通常是因为所有匹配武器都在 `trash_weapon_ids` 中；但自定义无 ID/无候选分支也可能在 `matched_weapon_ids` 为空时把它置为 `True`。若高等级命中，仍判 TREASURE，`all_blocked=True`。
- **自定义宝藏优先于“无匹配”**：即使没有任何内置武器匹配，自定义条件仍可将其判为 TREASURE。匹配只看配置中勾选的槽位和模式，**不看等级**。

#### 4.1.1 `non_five_star_behavior` 的四种取值

先明确：**触发条件都是 `data.rarity != RarityLabel.FIVE`**，即“非无瑕”= 高纯（FOUR）+ 其他（OTHER）。它不是“非高纯”。

| 取值 | 行为 | 高等级判定 | 武器/自定义匹配 | 最终分类 | 关键点 |
| --- | --- | --- | --- | --- | --- |
| `PROCESS`（默认） | 当作无瑕基质继续走正常规则 | 使用**无瑕/全局**高等级设置（`high_level_treasure_*`）；`non_five_star_separate_high_level_settings` 在这里不生效 | 执行 | 正常 TREASURE / TRASH | 非无瑕也可能因武器匹配或高等级成为宝藏 |
| `SKIP` | 立即返回 `EssenceQuality.SKIP` | 不执行 | 不执行 | SKIP | 不动作、不认领、不计总数；不停止扫描 |
| `STOP` | 立即返回 `SKIP` 且 `stop_scan=True` | 不执行 | 不执行 | SKIP + 停止扫描 | 引擎置 `stop_event` 并退出扫描；日志说明“已根据设置结束本次扫描” |
| `HIGH_LEVEL_ONLY` | 只对非无瑕基质做高等级属性判定 | 若 `non_five_star_separate_high_level_settings=True`，用 `non_five_star_high_level_*` 且**不需要** `high_level_treasure_enabled`；否则要求 `high_level_treasure_enabled` 并用全局设置 | **不执行**（不匹配武器、不检查自定义） | 命中 TREASURE，否则 TRASH | 命中时 `matched_weapon_ids` 为空，不产生 `all_blocked`；不要把它当成“匹配到了某把武器” |

补充：

- `SKIP` 与 `STOP` 只改变**当前这枚基质之后**的行为；`STOP` 才会结束整轮扫描。`skipped_cells` 角标跳过则根本不会走到分类；两者不是同一规则（见第 5 节）。
- `HIGH_LEVEL_ONLY` 的“不判定武器匹配”是代码事实；因此它的 TREASURE 没有武器归属，后续认领会落到按属性组合的空武器分支。日志里仍可能写“不匹配任何已实装武器”，这是日志文案的误导，见第 9.2 节。
- `non_five_star_behavior` 的字段 docstring 写“非高纯基质：正常处理或直接跳过”，既不符合实际触发条件，也漏了 `STOP`/`HIGH_LEVEL_ONLY`；以枚举与 `classify_essence` 为准。

#### 4.1.2 高等级属性词条判定

`high_level_treasure_enabled` 默认 `False`。命中后 `is_high_level=True`，并在 `EvaluationResult`/日志中带 `high_level_info`。高等级判定只看词条等级与阈值，不要求匹配武器；因此它可以把“无匹配武器”或“所有匹配武器被拦截”的基质提升为 TREASURE（后者日志会写“即使……均已被用户手动拦截”）。

匹配模式 `TreasureMatchMode`：

| 模式 | 高等级判定语义 |
| --- | --- |
| `ANY`（“或”，高等级默认） | 任意一个识别到且类型已知的词条达到其类型阈值即可；开启 `*_any_require_all_stat_types` 后还要求三种语义类型齐备 |
| `ALL`（“和”） | 三种语义类型必须齐备；每一行都达到各自阈值（按 `_has_all_stat_types` 额外校验，重复类型不能顶替缺失类型） |
| `ONLY`（“仅”） | 只检查 `*_only_check_*` 勾选的类型；勾选即要求存在，整行未识别/类型缺失直接不达标。同一类型有多个词条时，`*_only_require_all_entries=False` 表示任一达标，`True` 表示全部达标；开启 `*_only_require_all_stat_types` 后还要求三种语义类型齐备（未勾选的类型只要求存在） |
| `SUM`（三项相加） | 先按 `*_sum_mode` 折算，再与对应阈值比较；未识别类型（`stat_type is None`）的词条不参与；开启 `*_sum_require_all_stat_types` 后还要求三种语义类型齐备 |

“三项相加”的 `SumMode`：

- `LEVEL`（默认）：等级直接相加；缺失等级计 0；阈值 `*_sum_threshold`（默认 6，范围 3–18）。
- `WEIGHTED`：按升级难度加权；缺失等级按 1 级（权重 0）；阈值 `*_sum_weighted_threshold`（默认 12，最大 216）。
- `GREASE`：按升到该等级累计消耗的冷却脂；缺失等级按 1 级（0 分）；阈值 `*_sum_grease_threshold`（默认 180，最大 2730）。

`ONLY`、`ANY`、`SUM` 各有一个独立的类型齐全开关（`high_level_treasure_{only,any,sum}_require_all_stat_types`，默认均关闭；非无瑕独立设置下对应 `non_five_star_high_level_*` 字段）。关闭时保持原有判定；开启后先要求基础/附加/技能三种语义类型都出现（`_has_all_stat_types`），再执行原模式的判定：`ONLY` 额外要求勾选类型存在且达标，`ANY` 要求至少一项达标，`SUM` 要求累加达阈值。该口径只看类型是否出现，不要求三项等级都识别出来。

`SUM` 的两个边界：阈值 0 时，只有三行都**完整识别**（stat、类型、等级均非 None）才可能命中，避免把部分识别误当“三项全 +1”；`ONLY` 的勾选标志只对 `ONLY` 生效，`ANY/ALL/SUM` 忽略这些标志。

**匹配模式不是同一个“SUM”**：`TreasureMatchMode.SUM` 是“高等级三项相加”；`SumMode` 是相加时如何折算；`KeepBestMode.SUM` 是留大弃小时比较三等级之和。三者不要混用（详见第 8 节）。

#### 4.1.3 初始质量与“缺少词条”

- `EssenceQuality.TREASURE`（“宝藏/宝藏基质”）：初始分类满足任一条件：匹配到未拦截武器、命中自定义宝藏、命中高等级、高等级+全部武器被拦截（特殊分支）。
- `EssenceQuality.TRASH`（“养成材料”，不是“垃圾”）：初始分类未命中上述条件；或者 `HIGH_LEVEL_ONLY` 未达高等级；或者所有匹配武器被拦截且无高等级。**认领被拒后，最终评估也会把 TREASURE 降为 TRASH**，见 4.3。
- `EssenceQuality.SKIP`：当前代码中只由非无瑕的 `SKIP` / `STOP` 产生。`SKIP` 不是“养成材料”，不参与总数/动作/认领；`STOP` 额外置 `stop_scan=True`。
- **“缺少词条”**：`_is_missing_stats` 在识别到的 `(stat_id, stat_type)` 中查找每种 `StatType`，只要基础/附加/技能任一类型缺失就返回真。它**不检查等级是否识别**。该判定只用于 `Action.DEPRECATE_IF_MISSING_STATS`。

### 4.2 认领（Layer 2）

`ClaimContext.claim` 回答“这枚 TREASURE 的等级是否被接收、落到哪个名额/武器”。它不写 profile；扫描结束后由 `ScannerService` 根据引擎的 `_weapon_essence_levels` 同步。

初始化（`ClaimContext._init_from_profile`）：读取当前 `treasure_matrix` 条目，为每个 `weapon_id` 和/或属性组合 key 建 `best_levels`、`treasure_counts`、`equal_skips`。每组以最高等级为基准；`equal_skips` 是“与最佳等级完全相同的存量记录数”，用于重扫同一枚存量基质时消耗名额。扫描开始时创建；`reset_scan` 清空本轮累加状态。

主要分支（`claim`）：

1. 非 `TREASURE` → 空 `ClaimResult()`。
2. 归一化当前等级为语义顺序；记录组扫描计数（展示用）。
3. 若 `same_type_treasure_limit_enabled=False`：走 `_claim_by_weapon` 的“关闭上限”路径（`UNLIMITED_LIMIT=999`、`exhausted_policy="keep"`）；无匹配武器时返回空。
4. 若 `same_type_group_mode == BY_WEAPON` 且有匹配武器：`_claim_by_weapon`。
5. 其他（`BY_STAT`，或 `BY_WEAPON` 但无匹配武器）：`_claim_by_matrix`。

关键子机制：

- **候选顺序**：`_order_candidate_ids` 让自定义 ID 排在内置武器前；内置武器按 `weapon_priority_order`；优先级来自用户设置（>0），否则默认按武器稀有度，同优先级按 ID 升序。
- **相同等级命中**（`_claim_identical_level`）：先①消耗 `equal_skips` 做存量跳过；②按优先级给组内还没有记录的空槽（孪生武器）；③仍有配额则仅计数；④否则回退常规路径，先尝试留大弃小替换更低记录，再判上限。不能在“同名武器满额”时直接把真实存在的第二枚同级基质误判为养成材料。
- **留大弃小**（`same_type_keep_best`，默认 `True`）：`_try_keep_best` 用 `same_type_keep_best_mode` 比较；新等级更优则替换并提升最佳等级（`UPGRADE`）；完全相等且还有 `equal_skips` 则视为存量（`SKIP_EXISTING`）；更差则不再认领。
- **数量上限**（`same_type_treasure_limit`，默认 1）：`_try_claim_slot` 计数含 profile 已保存条目 + 本轮认领；达到上限则拒绝（`LIMIT`）。上限关闭时，多余/更差的基质可能“保留但不落盘”（见下）。
- **非降级原则**（`same_type_non_downgrade_filter`，默认 `True`）：当前基质三个维度等级都 ≥ 该武器已有等级才可接收；不看 `KeepBestMode`，是逐维 `>=`。在 `_claim_by_weapon` 和 `_claim_by_matrix` 匹配到武器时都会执行；所有候选都被过滤时：开上限 → `NON_DOWNGRADE`，关上限 → `ClaimResult()`（保留不落盘）。
- **级联**（`_cascade_freed` / `cascade_updated`）：某武器被升级替换后，释放的旧等级可转给下一把仍可接收的武器；转移在 cleanup 账本里也会改归属，避免旧记录被误判为冗余。
- **留大弃小的比较口径**（`same_type_keep_best_mode`，默认 `SUM`）：
  - `SEQUENTIAL`：按 A→B→C 依次比较；
  - `SUM`：三等级之和；
  - `GREASE`：按累计冷却脂消耗（+1=0、+2=30、+3=90、+4=210、+5=460、+6=910；技能 +2=120、+3=420）；
  - `WEIGHTED_SUM`：按升级难度加权（+2≈1.67、+3≈5.83、+4≈15.01、+5≈35.01、+6≈72.04；技能 +2≈9.17、+3≈32.98）。

`ClaimKind`（认领路径，供清理账本与名额释放判定）：

| 值 | 含义 |
| --- | --- |
| `NONE` | 无认领（非宝藏 / 被拒 / 保留不落盘） |
| `NEW_SLOT` | 新增名额认领 |
| `UPGRADE` | 替换已保存最优；`released_levels` 记录被释放的旧等级 |
| `SKIP_EXISTING` | 存量跳过：已有记录的同级实体被重扫，不计新名额 |
| `COUNT_ONLY` | 仅计数（同级已有记录，占用配额，但不新增/不替换最佳） |
| `VIRTUAL_SLOT` | 按属性组合分组的虚拟槽认领（无武器归属） |

`RejectReason`：`LIMIT`（达到数量上限）、`WORSE_LEVEL`（等级劣于已保存最佳，且开启留大弃小）、`NON_DOWNGRADE`（不满足非降级原则）。只有认领路径产生；分类阶段直接 TRASH 不会产生这些值。

**“无武器归属”的 TREASURE**：`HIGH_LEVEL_ONLY` 命中、或普通高等级但无匹配武器时，`matched_weapon_ids` 为空。此时若数量上限关闭，`ClaimContext.claim` 直接返回空 `ClaimResult()`；若数量上限开启，则无论 `same_type_group_mode` 是 `BY_WEAPON` 还是 `BY_STAT`，都会落入 `_claim_by_matrix` 的空武器分支，可能得到 `NEW_SLOT` / `UPGRADE` 或拒绝（空匹配分支不会走到 `VIRTUAL_SLOT`），但不会产生 `updated_levels` 写回某把武器。不要仅凭 `accepted_weapon_id` 判断是否被接受，也不要假设每个 TREASURE 都有武器归属。自定义 ID 视为候选武器，因此自定义命中通常可以按自定义 ID 认领并落盘。

**“保留/接收/落盘”的区别**：

- **落盘**：扫描结束后，`ScannerService._on_scan_complete` 把 `_weapon_essence_levels` 同步到 `profile.treasure_matrix`（新增/更新条目）。认领阶段不落盘。
- **保留但不落盘**：最终仍为 `TREASURE`（会执行 `treasure_action`、计入宝藏总数），但没有新的等级写入 profile。典型来源：数量上限关闭时，所有候选都已持有更好等级，或非降级过滤后 `exhausted_policy="keep"` 返回空 `ClaimResult()`。此时 `reject_reason is None`，但也没有 `updated_levels`。
- **认领被拒**：最终降级为 `TRASH`，执行 `trash_action`；不是“保留不落盘”。
- **仅计数 / 存量跳过**：最终仍为 TREASURE；前者增加 `treasure_counts`，后者消耗 `equal_skips`；都不新增/替换最佳等级。

**`accepted_weapon_id` 为 `None` 不等于未认领**：按基质分组的 `UPGRADE`、`NEW_SLOT`、`VIRTUAL_SLOT` 等可能没有具体武器 ID；应看 `claim_kind`、`updated_levels`、`reject_reason` 和 `owner_key`。

### 4.3 最终评估与日志（Layer 3）

`build_evaluation_result(classification, claim_result, static_game_data, setting, weapon_priority_order)`：

- `quality == SKIP` → 输出跳过日志；`classification.stop_scan` 为真时同时设 `stop_scan=True`。
- `quality == TRASH`（分类阶段直接淘汰）→ 输出养成材料日志；若 `all_matched_weapon_ids` 非空且非高等级，会说明所有匹配武器被拦截。
- `quality == TREASURE` 且 `claim_result.reject_reason is not None` → **降级为 `TRASH`**，按 `LIMIT` / `WORSE_LEVEL` / `NON_DOWNGRADE` 生成原因日志；`matched_weapons_all_blocked=True` 也被置为真（字段语义被复用，见下）。
- `quality == TREASURE` 且无拒绝 → 宝藏日志：自定义匹配、高等级、无匹配武器、全部匹配武器被拦截但高等级、正常匹配武器等分支。

注意：

- `EvaluationResult` 没有 `reject_reason` 字段。认领被拒时只能从 `quality=TRASH` 和日志文本推断；下游若需要精确拒绝原因，应在认领层或调试追踪中记录 `ClaimResult`。
- `EvaluationResult.matched_weapons_all_blocked` 并不只表示“用户拦截”：在 `LIMIT`/`WORSE_LEVEL`/`NON_DOWNGRADE` 拒绝日志、自定义无候选分支中也会被置真。不要仅凭该字段判断 `trash_weapon_ids`。
- 日志文本是面向用户的中文展示（含颜色标签）；不要把它当作稳定的机器状态。需要状态请读枚举/字段。
- `HIGH_LEVEL_ONLY` 没有做武器匹配，但失败时沿用通用 TRASH 日志“它不匹配任何已实装武器”，成功且无匹配时日志写“（但不匹配任何已实装武器）”；这是文案与分支语义的偏差（见第 9.2 节）。
- `evaluate.py` 被 `build_evaluation_result` 间接用于候选排序（`_order_candidate_ids`）；它本身不组装 `EvaluationResult`。

### 4.4 动作

`decide_actions(data, evaluation, setting, target_action=None)` 基于**最终** `evaluation.quality` 和当前 `data.lock_label` / `data.abandon_label`，返回按顺序执行的 `ScannerAction` 列表（每项只有 `ActionType.CLICK_LOCK` 或 `ActionType.CLICK_ABANDON` 和一条日志）。`SKIP` 直接返回空列表。`target_action` 非空时覆盖质量派生的动作（冗余清理用它传入 `redundant_action`）。

`Action`（`setting.treasure_action` / `trash_action` / `redundant_action`）的准确含义：

| 值 | 触发条件（简化） | 实际点击 | 备注 |
| --- | --- | --- | --- |
| `KEEP` | 不触发任何锁定/弃用动作 | 无 | “不去动它”，不是“保留不落盘” |
| `LOCK` | 当前 `NOT_LOCKED` | 点锁定 | 不会自动取消弃用 |
| `UNLOCK` | 当前 `LOCKED` | 点锁定按钮（解锁） | 不会自动取消弃用 |
| `DEPRECATE` | 当前 `NOT_ABANDONED` | 点弃用 | 前端对 TREASURE 禁用了此项，但后端支持 |
| `UNDEPRECATE` | 当前 `ABANDONED` | 点弃用按钮（取消） | 不会自动解锁 |
| `UNLOCK_AND_UNDEPRECATE` | 分别按需触发 | 可能先点锁定再点弃用，最多两个动作 | 顺序固定为锁定逻辑在前、弃用逻辑在后 |
| `LOCK_IF_NOT_DEPRECATED` | 仅当 `NOT_ABANDONED` | 若 `NOT_LOCKED` 则点锁定 | 已弃用则不动；不会先取消弃用 |
| `DEPRECATE_IF_NOT_LOCKED` | 仅当 `NOT_LOCKED` | 若 `NOT_ABANDONED` 则点弃用 | 已锁定则不动；不会先解锁 |
| `DEPRECATE_IF_MISSING_STATS` | `_is_missing_stats` 为真 | 若 `NOT_ABANDONED` 则点弃用 | 只检查词条类型缺失，不检查等级；不要求未锁定；使用特殊日志“因为缺少词条……” |

- 默认动作：`treasure_action=LOCK`、`trash_action=UNLOCK`、`redundant_action=DEPRECATE`。
- `LOCK_IF_NOT_DEPRECATED` / `DEPRECATE_IF_NOT_LOCKED` 是“条件跳过”，不是“先解除另一状态再操作”。
- 动作是**最终评估之后**才执行；角标跳过、`MAYBE_*`、`SKIP`、单次识别都不会执行动作。冗余清理回访时则用 `target_action=redundant_action`，与质量无关。
- `decide_actions` 的 docstring 提到 `evaluate_essence`，但当前仓库没有这个函数；属于过时注释。

### 4.5 几种“计数”不要混用

| 计数/统计 | 口径 | 用途 |
| --- | --- | --- |
| `_total_essence_count` | 最终 `EvaluationResult.quality != SKIP` 的已识别基质数；**不含**角标跳过、`MAYBE_*`、`SKIP` | 汇总“共扫描了 N 个基质” |
| `_quality_rarity_counts` | 同上总体，按 `(最终质量, 稀有度)` 计数 | 汇总无瑕/高纯数量、宝藏/养成材料的无瑕/高纯分布（`OTHER` 不在该行展示） |
| `_skipped_marker_counts` | 扫描前因角标被跳过的格数，按 `SkipMarkerLabel` 拆分 | 汇总“跳过 N 个基质（已锁定 x、已弃用 y）”；**不含** `SKIP` 质量、`MAYBE`、跳过行数 |
| `ClaimContext.treasure_counts` | 认领名额计数（含 profile 存量），按武器/属性组合 key | 数量上限、接受/拒绝判定；不等于“扫描到多少枚宝藏” |
| `ClaimContext.equal_skips` | 与组内最佳完全相同的存量记录数，用于重扫消耗 | 存量跳过/同等级处理 |
| `ClaimContext.group_scanned` | 按属性组合统计的“匹配到的宝藏基质枚数”（展示用；在认领前记录，包含之后被非降级/留大弃小拒绝的） | `_get_display_essence_counts`；孪生武器共享组总数；不等于落盘/保留数量 |
| `_weapon_essence_counts` | 从认领结果同步到武器的计数；若存在组扫描计数，展示时优先用组计数 | 武器基质数量统计 |
| `_cleanup_records` / `_cleanup_designated` | 冗余清理记录与最终持有者集合 | 只处理本次扫描的宝藏；不是总数 |

因此：“跳过 N 个”在收尾日志里特指**角标跳过**；“共扫描了 N 个”排除了 SKIP 和不确定；武器数量统计可能是**组扫描数**而不是最终保留数。读日志/调试数据时必须先确认是哪一种计数。

## 5. “跳过”家族与两组容易混淆的规则

### 5.1 至少六种“跳过”

| 说法/代码 | 是否点击 | 是否识别 | 是否进入分类 | 是否计入总数 | 是否动作/认领 | 入口/字段 |
| --- | --- | --- | --- | --- | --- | --- |
| 角标跳过（已锁定/已弃用） | 否 | 否 | 否 | 否 | 否 | `skip_locked_essence` / `skip_deprecated_essence`；`detect_skipped_cells` |
| 识别不确定（`MAYBE_*`） | 是 | 是（状态不确定） | 否（直接继续） | 否 | 否 | `recognize_essence` 后的 early continue |
| `EssenceQuality.SKIP`（非无瑕 `SKIP`） | 是 | 是 | 是（返回 SKIP） | 否 | 否 | `classify_essence`、`log_builder` |
| `STOP` 的 `SKIP` | 是 | 是 | 是（返回 SKIP + `stop_scan`） | 否 | 否；并结束扫描 | `non_five_star_behavior=STOP` |
| 跳过行数（末页已扫描行） | 否 | 否 | 否 | 否 | 否 | `_calculate_skip_rows`、`start_row_index` |
| 存量跳过（`ClaimKind.SKIP_EXISTING`） | 是 | 是 | 是（TREASURE） | 是 | 是；不新增名额、不新增落盘；消耗 `equal_skips` | `_claim_identical_level`、`_claim_limit_on` |

此外还有：冗余清理回访时因“识别不确定”或“指纹不匹配”跳过该条记录；清理导航因无法回到顶部/指纹整页不匹配而放弃；这些是清理内部降级，不等于上述扫描跳过。旧引擎方法 `_assign_essence_to_weapon` 中的“同等级跳过”只被旧单测调用，当前扫描主流程不调用，不要把它当作现行规则。

**收尾日志的“跳过 N 个”只统计角标跳过**（`_skipped_marker_counts`）；`SKIP` 质量、`MAYBE`、跳过行数、存量跳过都不会出现在这个数字里。

### 5.2 角标开关：`skip_locked_essence` / `skip_deprecated_essence`

- 两个开关**默认都 `False`**；只有对应开关开启的标记类型才会被用于跳过。两类都不开时，`detect_skipped_cells` 直接返回 `{}`，不会截图/检测。
- 每页开始扫描前检测；自动翻页引擎在翻页完成后检测，过冲校正后因内容位置变化会**重新检测**；基础 `ScannerEngine` 在扫描循环前检测一次。单次识别不走该检测。
- 检测依赖角标模板是否加载成功：某个模板缺失只会跳过对应类型，并告警；全部不可用时不做任何跳过。检测不确定/越界一律按未标记处理，回退到点击后识别（fail-open）。
- 末页触底时最后一行常落在底部渐变里：角标下半部被暗色遮住，普通灰度匹配会从 0.9 左右降到 0.33~0.42。此时若只按主阈值 0.45 判定，会把“已弃用/已锁定”的末行卡片误当未处理。`SkipMarkerDetector` 在普通匹配低于 0.45 时启用高通回退：弃用角标取灰度、红通道与饱和度三种高通结果的最高分，锁定角标取灰度与红通道的最高分，回退阈值 `_LOW_CONTRAST_THRESHOLD = 0.50`。真实帧中回退后弃用角标约 0.7~0.9、锁定角标约 0.7~0.9，无角标格最高约 0.39；正常亮行的分数与路径不变。`163448` 第 2 页末行 7 个已弃用角标由此恢复为命中（标记格 12 → 19）。该回退的前提是末行已滚到真正触底位置；若滚动条提前触发、末行仍被底部操作栏盖住（如 `171357` 的 y≈930），角标完全不可见，只能靠触底额外拖两行解决。
- 被跳过的格子：不点击、不识别、不进入分类、不占数量上限、不参与冗余清理、不执行解锁/取消弃用；只在 `_skipped_marker_counts` 中计数，并在收尾汇总中显示。前端提示“被跳过的基质不会被重新识别和判定”与此一致。
- 因此，开启这两个开关后，用户此前手动锁上/弃用的卡片**不会被宝藏、养成材料或冗余清理规则改动**；需要完整重扫/自动纠正时，应按前端提示先关闭这两个开关跑一轮。这是设计语义，不是 bug。

### 5.3 两组规则不是同一条

| 对比项 | 角标跳过（已锁定/已弃用） | 非无瑕 `SKIP` / `STOP` |
| --- | --- | --- |
| 触发层 | 扫描前整页角标检测 | 点击并识别后，Layer 1 分类 |
| 依据 | 卡片角标（用户是否已操作） | `rarity != FIVE` + `non_five_star_behavior` |
| 开关 | `skip_locked_essence` / `skip_deprecated_essence`（默认关） | `non_five_star_behavior`（默认 `PROCESS`） |
| 是否点击/识别 | 否 | 是 |
| 稀有度限制 | 无；无瑕/高纯/其他都可能被跳过 | 仅非无瑕（高纯 + 其他） |
| 质量结果 | 没有质量，根本不识别 | `EssenceQuality.SKIP` |
| 是否停止 | 不会 | 仅 `STOP` 停止；`SKIP` 继续 |
| 总数/统计 | 不计总数；进角标跳过汇总 | 不计总数；不进角标跳过汇总 |
| 对用户状态的影响 | 保持原样，不执行任何动作 | 不执行动作（但已点击查看） |
| 适用引擎 | 扫描引擎（自动/单页）；单次识别不适用 | 分类阶段；扫描与分类都会遇到（单次识别也走分类，但无动作） |

换言之：**“跳过已锁定/已弃用”是扫描前的省时优化；“非无瑕跳过/停止”是识别后的质量规则。** 它们可以同时开启，互不替代。

## 6. 扫描、翻页、对齐与冗余清理

### 6.1 物理坐标、逻辑坐标与 1080p 基准

- **物理坐标**：游戏内容区的像素坐标。原生 Windows 客户端取整个**客户区**（不含标题栏/边框）；云·终末地取 Chromium 的 `Chrome_RenderWidgetHostHWND` 子窗口，即当前标签页的**网页视口**（不含标签栏、地址栏和书签栏）。`WindowManager.get_client_size` 在原生模式返回客户区尺寸、在云模式返回视口尺寸；原生截图用 `win32ui` 对客户区做 BitBlt，云模式用 `PrintWindow` 直接捕获视口子窗口；点击/拖动仍由 `pyautogui` 以屏幕坐标执行，先按窗口客户区原点、再按视口偏移换算。`core/window/windows_utils.py` 负责这些。
- **游戏窗口来源与任务内绑定**：`core/window/spec.py` 定义 `Endfield`（精确标题，客户区）和 `云·终末地`（`Chrome_WidgetWin_1` 类名 + 标题包含，浏览器视口）两种来源。`WindowManager` 在每次任务首次访问时按窗口 Z 序选中当前最上层的匹配窗口并固定下来；同一任务内窗口关闭或标题变化就直接报告不可用，不会中途切到另一个游戏窗口。`get_game_window_manager` 不再全局缓存，保证每个新任务重新选择来源。
- **云·终末地任务准备**：扫描、单次识别、自动抢单的引擎工厂（`get_*_engine_factory_dep`）返回延迟构造器；只有 `ScannerService` 确认真正启动任务时才调用构造器，先调用 `WindowManager.prepare_for_automation`，再计算分辨率 profile 并构造引擎。准备会把云浏览器网页视口调整为 **1280×720**：先恢复最小化/最大化窗口，全屏时激活并长按带扫描码的 `Esc` 退出，再按实测边距循环调整客户区，并把窗口移回显示器工作区。停止扫描、重复触发、运行中的单次识别以及监控 `/screenshot` 与普通截图保存都不触发调整。调整失败抛 `UnsupportedResolutionError`，任务不会在错误尺寸下继续。`core/window/browser.py` 负责这些。
- **逻辑坐标**：缩放适配后的坐标。`ScalingImageSource` 先截物理全帧，再缩放到逻辑尺寸；所有布局 ROI、网格点击坐标、拖拽/滚动条检测位置、`ResolutionProfile.RESOLUTION` 都在逻辑坐标中。`ScalingWindowActions` 把逻辑点击/拖动换回物理坐标；`progressive_drag` 的入参与返回值在逻辑像素，内部换算物理步长，再把实际距离换回逻辑。
- **缩放公式**（`core/window/scaling.py::compute_logical_size`）：
  - 宽高比 ≥ 16:9（宽屏/标准）：按高度缩到 **1080**，逻辑宽 ≥ 1920；
  - 宽高比 < 16:9（窄屏）：按宽度缩到 **1920**，逻辑高 > 1080；
  - `scale_factor = 逻辑 / 物理`；`logical_size = round(physical * scale)`。
- **“1080p 基准”不等于固定 1920×1080 画布**：21:9 的 2560×1080 逻辑仍是 2560×1080（高度 1080、宽度保留）；16:10 的 2560×1600 会变成 1920×1200（宽度 1920、高度保留）。`Resolution1080p` 是 1920×1080 基准 profile；生产路径 `build_resolution_profile` 始终返回 `DynamicResolutionProfile`。
- `DynamicResolutionProfile` 的布局规则：
  - 左侧固定元素（场景检测 ROI、UID 遮罩等）沿用 1080p 基准；
  - 右侧面板（属性区、按钮、等级亮点、滚动条检测等）按右边距锚定；
  - 左侧网格按可用宽度/高度动态算列数和行数。1080p 基准下为 **9×5=45**，但 2560×1080 动态为 **13×5**，1920×1200 为 **9×6**，1920×1440 为 **9×7**。因此“固定 45 个位置”只适用于 1080p 基准，不要硬编码。
  - 拖动起止点 Y 按逻辑高度比例缩放；滚动条检测点用右/下/上恒定边距，不按高度比例缩放（避免窄比例下误触卡片）。
- **`Resolution1080p` 与 `DynamicResolutionProfile` 的当前差异**：`dynamic.py` 的 docstring 称“在 16:9（1920×1080）下所有坐标与 `Resolution1080p` 完全一致”，但按当前常量实际计算并非如此：`DynamicResolutionProfile(1920,1080)` 的网格首点约为 `(124, 202)`，而 `Resolution1080p` 为 `(128, 196)`，整列/整行坐标也有偏移；右侧面板与拖动等仍一致。生产使用动态 profile，因此运行时以动态计算为准。这是 docstring 与常量不同步，见第 9.2 节。
- **DPI**：当前仓库没有 DPI 感知设置、DPI 查询或 DPI 换算；上述“物理”仅指 Win32/`pyautogui` 看到的像素。Windows 显示缩放是否会改变这些坐标、以及是否影响截图/点击，**代码没有建模，属于待确认的实机事项**。
- **运行中缩放窗口**：`ScalingImageSource` 在创建时缓存物理尺寸/缩放因子，`ScalingWindowActions` 也用同一 scale；`ResolutionProfile` 同样按创建时窗口计算。`check_scene` 比较的是 `image_source.get_client_size()` 与 `profile.RESOLUTION`，前者返回缓存逻辑尺寸；因此如果 profile 与 source 在构造时就来自不同窗口尺寸，会警告“请避免在运行时调整窗口大小”并返回 `False`；但同一轮创建后再调整窗口，缓存不会自动更新，截图仍缩放到旧逻辑尺寸、点击仍按旧 scale 映射，`check_scene` 无法实时发现。请避免运行中调整窗口大小。`ScannerEngine` 启动时会 `restore/activate/show`；原生客户端最大化时会被还原，云浏览器窗口在引擎启动时只恢复最小化、不会取消最大化（任务开始前的 `prepare_for_automation` 已完成视口调整）。

### 6.2 自动翻页与扫描循环

- `auto_page_flip` 默认 `True`。依赖注入 `get_scanner_engine_factory_dep` 在真正启动时按该开关选 `DraggableScannerEngine` 或基础 `ScannerEngine`；`DraggableScannerEngine` 内部也再次读取该开关，关闭时回退到父类单页逻辑。
- 基础单页扫描：`ScannerEngine._execute_grid_scan` 先校准本页有效网格 Y（见 6.4）并检测卡片占用，再按 `essence_icon_x_list × 有效行坐标` 逐格“点击 → 等待点击延迟（按当前绑定窗口来源取 `scan_click_delay_ms_windows` 或 `scan_click_delay_ms_cloud`，默认 300ms，分片等待并响应停止事件）→ 识别 → 分类/认领/日志/动作”。只扫当前页；关闭 `fix_grid_row_offset_after_page_flip` 时退回配置网格。末尾空位不点击。
- 自动翻页：`DraggableScannerEngine` 逐页循环，`page_count` 从 1 开始，`max_pages=100` 防无限循环。每页开始检测角标；非首页先处理首行/末页；扫完当前页后如有必要执行渐进拖动翻页；到列表底部时，下一页按“最后一页”处理并结束。
- **卡片占用与末尾空位**（`core/scanner/page_occupancy.py`、`_inspect_page_occupancy`）：每页开始（有效网格校准后）截整帧，按每格中心 patch 的亮白底板占比与平均亮度把格子分为 `occupied` / `empty` / `uncertain`；行优先遇到**第一个高置信空位**后，本行剩余格与后续行都按末尾空位处理：不点击、不识别、不计数，并令 `page_is_last=True`，本页扫完即停、不再翻页。整页没有占用（含全黑/截图失败）或首个空位之后又出现占用时，`available=False` 并保守按全网格点击；过冲 3/4 行校正后重新检测。空位判定与阈值见 `page_occupancy.py` 模块 docstring。
- 自动翻页引擎的每页处理（每页开始前先校准有效网格 Y，见 6.4；`page_is_last = scroll_last_page or occupancy.end_of_list`）：
  - **第 1 页**：`_scan_current_page(start_row_index=0)`；
  - **非首页、非末页**：先 `_scan_single_row(0)`（同时用于过冲检测），再扫描第 2 行起（索引 1）；
  - **滚动判定到的最后一页**（`scroll_last_page` 且 `page_count>1`）：算出 `skip_rows`，从 `start_row` 开始扫描，跳过前面已经看过的行；不再做首行过冲检测。
  - **占用检测到的末尾空位**：即使滚动条尚未判到底，本页也按列表末尾结束（首页同样适用）；只扫描占用前缀。
  - 若 `stop_event` 在扫描中被置位（用户停止或 `STOP` 设置），循环中断；`max_pages` 到顶也会停止。
- 基础循环的收尾汇总与自动循环类似：总数、无瑕/高纯数量、宝藏/养成材料按无瑕/高纯的分布、角标跳过数；自动循环还包含翻页/清理日志。

### 6.3 翻页拖动、滚动条与“最后一页”

- **拖动**：`DRAG_START_POS` → `DRAG_END_POS`（1080p 基准为 `(750, 870)` → `(750, 50)`），从下往上拖；`_progressive_drag` 以 `step=50`（逻辑像素）分步移动，`max_drag` 为起止点欧氏距离。
- **渐进拖动**（`WindowActions.progressive_drag`）：按住鼠标逐步移动，每步先累加指针移动距离，再调用 `on_step`；回调返回 `True` 则提前停止。**触发停止的那一步也计入 `actual_distance`**。这个距离是指针移动指令，不等于画面实际位移；实际位移由翻页前后稳定帧配准测量。
- **滚动条到底检测**（`_check_scrollbar_at_bottom`）：在 `SCROLLBAR_CHECK_POS` 周围取一个很小的 ROI（逻辑半宽 4、半高 2，由 `_scrollbar_check_roi` 构造），只要其中存在 BGR 三通道都 >100 的亮点，就认为“滚动条到底”。它不是解析滚动条滑块几何位置，而是亮点检测；`SCROLLBAR_CHECK_POS` 本身由 `DynamicResolutionProfile` 右下锚定（1080p 为 `(1453, 950)`）。
- `_progressive_drag` 在两种时机判定到底：`on_step` 每步检测到亮点 → 提前停止；或拖动结束后再检测一次。任一种成立都令 `is_last_page=True`。
- **触底额外滚动两行**：检测到底后会额外执行 `row_height × 2`（`_LAST_PAGE_EXTRA_ROWS = 2`，相邻行中心距）的向上拖动，等 0.5s，并把这段距离计入 `actual_distance`。滚动条亮点检测框会在滑块真正到达轨道底端前几像素就触发；只补一行时实测净位移可能仍差约 1/3 行（1920×1080 的 `171357` 实测 410px、真正触底约 447px），末行卡片下半部与状态角标会被底部操作栏遮住。额外两行越过这段余量，多拖部分由游戏 clamp/回弹吸收；额外滚动是触底兜底，其被游戏实际吸收的部分会计入额外段实测，作为末页总位移的一部分（见 6.6）。
- **末页净位移测量**：`is_last_page=True` 时，在翻页前抓一张稳定帧，在拖动/额外滚动结束且回弹稳定后再抓一张（`_capture_settled_scroll_frame`，连续两帧抽样平均差 ≤1.5 才认为稳定，最多等 5×0.2s），用 `scroll_measurement.measure_scroll_displacement` 在卡片区域做纵向条带模板匹配，测内容上移的净像素数。末页还会在额外滚动前另抓一张帧，无论整帧测量是否有效都再测额外滚动段；整帧有效但滚动行数与补测不一致时，也可能是行周期伪位移（如 `182315` 整帧 276px、真值 742px），跳行前以补测为准。`scroll_after` 记录 `measured_displacement`、`measurement` 与 `tail_measurement`，`last_page_skip_rows` 记录采用口径、`measurement_conflict` 与回退原因。
- **额外段补测与行数校验**：整页翻出时前后两页几乎没有共同行，`before → after` 整帧配准可能失败（如 `180029`），也可能在重复的卡片行上匹配到差整行的伪位移（如 `182315` 整帧 276px，与真值 742px 差 3 行）。`_progressive_drag` 无论是否开启调试都会在额外滚动开始前抓一张帧（`scroll_extra_row` 的帧），稳定后再用这张帧与 `after` 帧单独测量额外滚动段位移；末页跳行前再用两页有效偏移与原始拖动距离按同余关系确定原始段位移并拼出总位移（`_estimate_displacement_from_tail`，见 6.6）。整帧无效，或整帧有效但与补测给出的滚动行数冲突（且差值超过聚类容差）时采用补测，`calculation=measured_tail`；两者一致时保留整帧实测 `calculation=measured`。结果写入 `scroll_after.tail_measurement` 与 `last_page_skip_rows.tail_measurement`，采用补测时写 `tail_estimate`；整帧有效但被补测取代时 `measurement_conflict=true`。
- **翻页后**：若 `is_last_page=False` 且 `fix_grid_row_offset_after_page_flip=True`，执行行对齐；对齐后再次检测滚动条，如到底则把 `is_last_page` 设为真。若 `is_last_page=True`，不执行行对齐（直接按末页处理）。
- `is_last_page` 的语义是“**翻页后/拖动后已到列表底部，接下来这页是最后一页**”，不是“当前页已经扫完”。循环会在下一轮按末页跳过行数扫描，然后结束。
- **滚动条顶部检测**（`_check_scrollbar_at_top`）：冗余清理回页首时使用 `SCROLLBAR_TOP_CHECK_POS`（1080p 为 `(1453, 130)`，右/上边距恒定）做同样的亮点检测。本轮从未翻页时直接按第一页处理；翻过页则最多 3 次上拖 16 逻辑像素（模块常量 `_SCROLL_TOP_DRAG_PX`，不随分辨率缩放）尝试确认回到顶部；失败则放弃清理，不能按假定页码继续（指纹无法区分相同内容）。

### 6.4 网格 Y 校准与翻页后行对齐：暗带间隙、期望间隙与微调

`fix_grid_row_offset_after_page_flip` 默认 `True`，同时控制**每页有效网格 Y 校准**与**翻页后行对齐**。`_detect_grid_row_offset` 通过卡片行之间的暗带估算当前网格偏移。

- **每页校准（`_calibrate_page_grid`）**：每页开始扫描前（含首屏与单页模式）、过冲 3/4 行校正后调用。原始偏移经暗带检测得到；无实测锚点时，|偏移| 超过 `round(row_height × 0.5)` 或检测失败时回退配置网格（offset=0）。末页有有效实测净位移时，先由上一页有效偏移与实测位移推导期望锚点（见 6.6），暗带结果只在同相位对齐后确认/微调，锚点可超过半行高。保留 `raw_offset`、`expected_offset`、`raw_aligned_offset` 与原因供调试。有效网格 = 配置网格 + `offset`（仅 Y；X 列坐标不变）。
- **应用范围**：点击 Y 坐标、`detect_skipped_cells` 搜索窗、`_collect_actual_marker_debug` 的实测角标映射都使用有效网格；`_page_grid_offsets` 记录每页偏移，冗余清理回访按记录页复用同一偏移。翻页后的 `_align_grid_rows_after_drag` 仍保留为物理纠偏与兜底，下一轮页首会再次校准。
- **调试**：每次校准发出 `grid_calibration` 事件（`trigger`、`offset`、`raw_offset`、`expected_offset`、`raw_aligned_offset`、`source`、`reason`、`max_offset`）；`source` 为 `dark_bands` / `measured_shift` / `config_fallback` / `config`。`page_start` / `skip_marker_scan` 带 `grid_row_offset`，实测角标偏移相对有效网格计算。

- **暗带间隙**：相邻卡片行之间的纯黑暗带（注释实测约 9px 厚）；`_detect_grid_row_offset` 对网格区域逐行求平均亮度，低于 `_GAP_BRIGHTNESS_THRESHOLD = 40.0` 的连续暗行归为一条暗带；相邻暗行间隔超过 `_GAP_BAND_GROUP_DISTANCE = 5` 就另起一条暗带。它用相对间距过滤噪声：一条暗带只有与前后某条暗带的中心距在 `row_height ± _GAP_SPACING_TOLERANCE (25)` 内才有效。
- **期望间隙**：由 `essence_icon_y_list` 相邻两行中心的中点构成（实际公式中 `card_half` 相互抵消，结果就是相邻行按钮点击 Y 的中点）。对每条有效暗带，取最近的期望间隙，计算 `actual_center − expected_center`；最后取中位数并四舍五入作为偏移。
- **偏移方向与修正（翻页后行对齐）**：`offset > 0` 表示暗带实际位置比期望低（内容偏下），需要向上拖动修正；行对齐的修正量仍限制在 `adjust = clamp(offset, ±round(row_height × 0.45))`。小于 `max(10, round(row_height × 0.08))` 的偏移忽略，避免视觉抖动。修正使用小步长 `max(3, abs(adjust)//5)` 的 `progressive_drag`，从 `drag_start` 拖到 `drag_start.y - adjust`（`adjust > 0` 向上，`adjust < 0` 向下）后等待 0.25s。
- **微调**一词在代码里至少指三件事：行对齐修正、过冲 3/4 行修正、触底额外滚两行。它们触发条件、参数和目的不同，不要混为一谈。
- 清理回访页时，`_advance_to_page` 会复用同一套翻页/行对齐机件，保证回访页的网格行偏移与扫描时一致；如目标页在扫描期做过过冲校正，会在到达后重放同参数的 3/4 行校正。

### 6.5 过冲与“首行重复”

`fix_page_flip_overscroll` 默认 `False`（实验性；前端开关已移除，迁移到 v12 时强制关闭，仅保留字段供旧配置解析与调试脚本显式开启）。处理对象是**非首页、非末页**翻页后的第一行：

1. 在常规扫描前先调用 `_scan_single_row(0)`，它除了识别/分类/动作，还返回该行是否“全部是已扫描过的重复基质”。
2. **首行重复**的判定：逐个非角标跳过的格子识别，跳过 `MAYBE_*`；把 `_get_essence_hash` 得到的指纹与本次扫描已见指纹集合 `_scanned_essence_hashes` 比较。指纹 = 稀有度 + 三个 stat + 三个等级。只有在本行**至少识别到一个**基质且全部指纹都已在集合中时，`all_dup=True`；被角标跳过的格子不计入，`MAYBE` 也不计入。
3. 若 `all_dup` 且开关开启：先回滚到首行扫描前记录的清理账本快照（`_cleanup_records_rollback`），记录 `_cleanup_corrected_pages`，执行**向上 3/4 行**的 `_correct_overscroll`（距离 `round(row_height × 3/4)`，与翻页同向，从 `drag_start` 向上拖），然后**重新检测角标**，再重扫首行；之后照常扫描第 2 行起（索引 1）。
4. 若 `all_dup` 但开关关闭：只写 debug 日志，不修正，继续扫描剩余行。
5. 清理在回访被校正过的页时，会重放同参数的 3/4 行校正。

**实现边界（重要）**：过冲校正只回滚 `_cleanup_records`；首行首遍已经发生的**总数/质量统计、认领状态更新、已执行点击/动作**并不在回滚范围内。它不是对首遍扫描的完整事务回滚。是否需要对首遍副作用做补偿或避免重扫，属于待确认的设计问题（见第 9.2 节）。

另外，指纹不含位置、锁定状态等；两枚“同稀有度、同属性、同等级”的不同实体无法区分，可能触发或错过首行重复判定。首行判定还可能把“恰好与上一页相同的真实新行”当作过冲。

### 6.6 末页跳过行数

`_calculate_skip_rows(actual_drag, row_height, total_rows, *, measured_displacement=None, extra_drag=None)` 用于**已到最后一页**的情况：

- **优先实测净位移**：`scrolled_rows = ceil(measured_displacement / row_height)`；**不再减 1**，因为额外滚动/触底回弹后的净效果已经体现在实测位移里。`skip_rows = total_rows - scrolled_rows`，并把 `scrolled_rows` 夹到 `[0, total_rows]`。
- **整帧实测失败或与额外段冲突时用额外段补测**：若 `before → after` 整帧测量无效，或整帧有效但与额外段补测给出的滚动行数冲突（差值超过聚类容差），且额外滚动段实测有效、上一页与当前页的有效偏移都来自可靠观测（`dark_bands` / `measured_shift`），用 `_estimate_displacement_from_tail(previous_offset, current_offset, raw_drag, tail_displacement, row_height)` 补出总位移：
  - 原始段结束时的画面位移记为 `pre_extra`。页偏移满足 `current_offset ≡ previous_offset − (pre_extra + tail_displacement) (mod row_height)`；原始段位移与 `raw_drag` 的差（拖动死区/惯性滞后）不足一行，因此取 `(raw_drag − row_height, raw_drag]` 内唯一同余解。
  - 总位移 `= pre_extra + tail_displacement`，仍按 `ceil(total / row_height)` 计算滚动行数。`calculation` 记为 `measured_tail`，`fallback=false`；`tail_estimate` 记录两页偏移、原始段、额外段与合计位移。整帧无效时 `fallback_reason` 保留整帧实测失败原因；整帧有效但行数冲突时 `measurement_conflict=true`、`fallback_reason=null`，`measurement` 仍保留整帧实测结果供排查。只有 1~2px 的取整误差（≤ 聚类容差）不视为冲突，仍按整帧实测。
  - 例：`180029` 原始拖动 614、额外段实测 191、偏移 +16 → +38 ⇒ `pre_extra=562`、总位移 753 ⇒ `ceil(753/155)=5` ⇒ 跳过 0 行，末页 5 行全部扫描。旧回退按原始 614 得 `ceil(614/155)=4` ⇒ 跳过 1 行，漏掉末页第一行 9 张。`175953` 原始 665、额外段 176、偏移 +52 → +37 ⇒ 总位移 790（6 行）⇒ 跳过 0 行（旧回退按 665 也恰好得 0 行）。
  - 回退失败时（额外段也测不到，或页偏移来自 `config_fallback`/`config`）：若调用方提供了本次额外滚动距离 `extra_drag`（新代码会从 `_last_scroll_extra_drag` 传入），先用 `raw_drag = actual_drag - extra_drag` 还原额外滚动前的原始拖动距离，再 `scrolled_rows = ceil(raw_drag / row_height)`；未知 `extra_drag`（旧调用/旧 trace）才沿用 `ceil(actual_drag / row_height) - 1`。两种情况都夹到 `[0, total_rows]`。`actual_drag` 是含触发停止步与额外滚动的总指令距离；用原始距离估算可避免额外多拖的行数把滚动行数抬高、漏掉末页新行。此时 `calculation=command_fallback`、`fallback=true`。
- `skip_rows = total_rows - scrolled_rows`，即滚动后前面仍有 `skip_rows` 行是上一页已看过的旧行；`start_row = min(skip_rows, total_rows - 1)`，因此至少会扫最后一行；
- 从 `start_row` 开始扫描，之前的行不点击、不识别、不计总数、不进角标跳过统计。最后一页不做首行过冲检测，依赖整帧实测/额外段补测（都失败时回退滚动距离估算）跳过行数。
- **末页网格行对齐**：`_expected_grid_offset_for_page` 用上一页有效偏移与实测净位移推导 `expected_offset = previous_offset - displacement + ceil(displacement / row_height) × row_height`；它落在 `[previous_offset, previous_offset + row_height)`，保证 `start_row` 对应的正是滚动后新露出的内容行。该锚点可以超过半行高（例如上一页 +18、实测 200 → 期望 +128）；暗带结果先对齐到同一相位（`raw_aligned_offset`）再确认/微调。若把相位绕回 -27，会错一行、漏掉底部新行。
- 末页滚动量可以是非整数行，例如 `161221` 实测净位移 256px，而滚动两行是 310px：列表末尾按内容底端对齐，最后一行停在内容底部，不一定正好落在行边界。这是正常的终态，不能按“偏移必须 < 半行高”或“指令距离 = 实际位移”推断网格。
- 但“滚动条到底”检测会在真正触底前几像素触发，**只补一行时末页可能真的少滚一段**：`171357`（1920×1080）第 2 页有效偏移 +108、末行 y≈930，末行下半部被底部操作栏（约 y≥975）遮住；按 8 行内容与 2560 基准的触底偏移 +72 推算，真正触底应约 447px，实测只有 410px（少 37px）。额外拖两行应越过余量、末行回到 y≈894，角标可被低对比度回退识别（待重扫验证）；`last_page_skip_rows` 记录 `actual_drag` / `extra_drag` / `raw_drag` 供核对。
- 实测跳行公式在旧有两条 trace 上：`125201` 实测约 256px → `ceil(256/155)=2` → 跳过 3 行（旧公式算成 4）；`135058` 实测约 308px → 跳过 3 行。
- `161221` 末页：上一页偏移 +18、实测 256px → 期望 +72，暗带原始 +73。修复前 +73 被旧 45% 上限（70px）拒绝并回退 0，导致 row3/row4 点击落在 y=667/822 的暗带、占用误判 65 格全满、末行 7 张空位漏检；修复后有效行 275/430/585/740/895，占用 59 格、`first_empty=(4,7)`、`end_of_list=True`。末行位于底部渐变中，普通灰度角标匹配只有 0.33~0.42；加入低对比度回退后，角标命中 19 格（row0 cols0–10、row3 col12、row4 cols0–6），row4 的 7 张已弃用卡不再被点击。
- `163448` 第 2 页同样验证：有效网格 +71（期望 +70），占用 59 格、`first_empty=(4,7)`、`end_of_list=True`；末行 y=893 的 7 个已弃用角标普通匹配约 0.33~0.42、高通回退约 0.7~0.9，命中后 `skip_marker_scan` 从 12 格恢复为 19 格。
- `171357`（1920×1080）是“只补一行不够”的反例：第 2 页实测 410px、偏移 +108、末行 y≈930；角标完全落在底部操作栏下面（搜索窗 y=966~1007），普通匹配与高通回退都只有 0.2~0.47，4 个真实标记（row4 的已锁定/已弃用）全部漏检，末行卡片被点击后靠面板才认出状态。该 trace 的 `scroll_after` 显示额外拖动只把滑块从约 949 推到 952（真正轨道底端约 953），少 1px 滑块就对应约 36px 内容；额外拖两行预期可达 +72 / y≈894。用 2560 的 `170417` 第 2 页（偏移 +72、末行 y≈894）复跑当前检测器，row4 的 7 个已弃用角标高通回退分数为 0.80~0.88，全部命中。
- `180029`（1920×1080）是“整页翻出、两页无重叠”的反例：第 1 页 +16、末页 +38，末页 5 行 42 格、`end_of_list=True`；原始拖动 614 + 额外 310（总指令 924），整帧实测 `low_confidence`（两页无重叠）。旧回退按 `ceil(614/155)=4` 算滚动 4 行 ⇒ 跳过 1 行，漏掉末页 row0 的 9 张（全局第 6 行）后直接结束。`000008_scroll_extra_row_p1.png` 与 `000010_scroll_after_p2.png` 实测额外段 191px，按偏移 +16 → +38 得 `pre_extra=562`、总位移 753 ⇒ `ceil(753/155)=5` ⇒ 跳过 0 行；末页从 row0 开始扫，`last_page_skip_rows` 应显示 `calculation=measured_tail`、`tail_estimate.pre_extra_displacement=562`、`total_displacement=753`、`skip_rows=0`。`175953` 同类（原始 665、额外段 176、偏移 +52 → +37）得总位移 790。
- `182315`（1920×1080）是“整帧实测有效但为行周期伪位移”的反例：第 1 页 +4、末页 +37，末页 5 行 42 格、`end_of_list=True`；原始拖动 614 + 额外 310（总指令 924）。整帧实测 276px（3 条带支持；候选 121/276/431/586 彼此相差整行），按 `ceil(276/155)=2` 会跳过 3 行；实际两页无重叠，顶部残留上一页 row4 的 9 个角标（y≈84，网格外），row0 的 9 张才是新行。额外段实测 178px，按偏移 +4 → +37 得 `pre_extra=564`、总位移 742 ⇒ `ceil(742/155)=5` ⇒ 跳过 0 行。旧逻辑只按整帧 276 从 row3 开始，row0 的 9 张未标记卡被漏掉，整个 trace 0 次 `cell_click`。修复后 `scroll_after.measurement` 仍记 276、`tail_measurement=178`；`last_page_skip_rows` 记 `measurement_conflict=true`、`calculation=measured_tail`、`tail_estimate.total_displacement=742`、`skip_rows=0`。

这里的“跳过行数”与 `skip_locked_essence` / `skip_deprecated_essence`、`EssenceQuality.SKIP` 都无关。

### 6.7 冗余清理（实验性）

- **定义**：本次扫描中被判为 TREASURE 的宝藏记录里，最终不再属于任何 `_cleanup_designated` 持有者的那部分。代码里是 `_cleanup_records` 减去 `_cleanup_designated` 中仍保留的记录（按对象身份）。主要是被 `UPGRADE` 释放的旧持有者；`SKIP_EXISTING`、`COUNT_ONLY`、`NEW_SLOT` 及被级联接手的旧记录仍算持有者。
- **启用条件**：`redundant_cleanup_enabled=True`，且 `same_type_treasure_limit_enabled=True`，且 `same_type_group_mode == BY_WEAPON`。不满足时即使总开关打开也只告警并跳过，不产生记录与操作。
- **记录**：仅在 `evaluation.quality == TREASURE` 时调用 `_record_cleanup_claim`；只登记 `NEW_SLOT`、`UPGRADE`、`SKIP_EXISTING`、`COUNT_ONLY`，且 owner 必须是字符串（武器 ID 或 `custom:{id}`），其他类型（如按基质分组的属性组合元组）忽略。记录包含页/行/列（逻辑索引）、语义顺序等级、指纹、owner。`UPGRADE` 会释放旧等级持有者；有级联时把释放记录转移给目标武器。
- **触发**：`redundant_cleanup_trigger` 默认 `SCAN_COMPLETE`（仅自然完成）；`ALWAYS` 也包含手动停止。手动停止或 `STOP` 中断触发的清理会先清除 `stop_event`，清理中可再次按停止取消；清理结束后会把清理前的停止状态恢复置位，避免 `ScannerService` 误判为自然完成而播放完成音。扫描未自然完成且不是 `ALWAYS` 时不清理。
- **执行**：回到第一页（若本轮翻过页，需顶部亮点确认；否则直接按第一页）→ 按记录页码排序 → `_advance_to_page` 逐页翻到目标页（复用渐进拖动/行对齐，重放过冲校正；提前到底时，仅当目标页等于 `_cleanup_max_page`——最后一个**有待清理记录**的页，不一定是扫描到的最后一页——才视为到达，否则放弃）→ `_visit_cleanup_records` 逐条点击、识别、校验指纹。
- **回访校验**：遇到 `MAYBE_*` 记“识别不确定，跳过”；指纹不匹配记“指纹不匹配，跳过”；整页没有任何指纹匹配则返回 `page_mismatch`，放弃本次清理；窗口失焦/用户停止则中止。指纹与首行重复使用同一个 `_get_essence_hash`（稀有度+属性+等级），所以任一字段识别变化都会导致跳过。
- **动作**：命中的记录用 `decide_actions(..., target_action=setting.redundant_action)`，并传入一个质量为 `TRASH` 的占位 `EvaluationResult` 以避开质量分支；默认 `redundant_action=DEPRECATE`。若当前状态已满足目标（无动作）会记“无需操作”。`redundant_action` 可以是 `Action` 中任一值，包括 `KEEP`。
- **“冗余”的语义边界**：它只覆盖**本次扫描中记录到的宝藏**；profile 里早已存在、但本轮没有以记录形式出现的旧基质不会进入清理。前端设置页把冗余描述为“同一把武器后面扫到了相同/更好等级，先扫到的那一枚”；按代码，只有 `UPGRADE` 释放旧持有者时才产生冗余，**精确同等级**通常走 `SKIP_EXISTING` / `COUNT_ONLY`，不会自动清理。详见第 9.2 节。
- 冗余清理独立于 `Action` 的常规宝藏/养成材料动作，也独立于角标跳过；被角标跳过的卡片不记录、不清理。清理过程中也不会重新检测角标（它按记录位置点击）。

## 7. 状态、配置开关与动作速查

### 7.1 状态枚举

| 枚举 | 值（`value`） | 用途 |
| --- | --- | --- |
| `EssenceQuality` | `treasure` / `trash` / `skip` | 分类与最终评估质量；`trash` 显示为“养成材料”；`skip` 只由非无瑕 `SKIP/STOP` 产生 |
| `RarityLabel` | `"5"` / `"4"` / `"other"` | 稀有度；中文显示为无瑕 / 高纯 / 其他 |
| `SkipMarkerLabel` | `"已锁定"` / `"已弃用"` | 卡片角标“已操作标记”；无负状态/不确定状态 |
| `LockStatusLabel` | `"已锁定"` / `"未锁定"` / `"不知道是否已锁定"` | 面板锁定状态；`MAYBE_LOCKED` 会让该格不处理 |
| `AbandonStatusLabel` | `"已弃用"` / `"未弃用"` / `"不知道是否已弃用"` | 面板弃用状态；`MAYBE_ABANDONED` 会让该格不处理 |
| `NonFiveStarBehavior` | `process` / `skip` / `stop` / `high_level_only` | 非无瑕（高纯+其他）的分类行为 |
| `Action` | `keep` / `lock` / `deprecate` / `unlock` / `undeprecate` / `unlock_and_undeprecate` / `deprecate_if_not_locked` / `lock_if_not_deprecated` / `deprecate_if_missing_stats` | 对宝藏/养成材料/冗余基质的目标动作；默认 `treasure_action=lock`、`trash_action=unlock`、`redundant_action=deprecate` |
| `ActionType` | `CLICK_LOCK` / `CLICK_ABANDON` | 实际点击类型（不是 `StrEnum`）；对应 `LOCK_BUTTON_POS` / `DEPRECATE_BUTTON_POS` |
| `ClaimKind` | `none` / `new_slot` / `upgrade` / `skip_existing` / `count_only` / `virtual_slot` | 认领路径；用于清理账本与名额释放 |
| `RejectReason` | `limit` / `worse_level` / `non_downgrade` | 认领被拒原因 |
| `TreasureMatchMode` | `only` / `all` / `any` / `sum` | 高等级/自定义匹配方式；`sum` 只在两项高等级判定中实现 |
| `KeepBestMode` | `sequential` / `sum` / `grease` / `weighted_sum` | 留大弃小比较口径 |
| `SameTypeGroupMode` | `by_weapon` / `by_stat` | “同类型”分组：按武器 / 按属性组合；默认 `by_weapon` |
| `CleanupTriggerMode` | `scan_complete` / `always` | 冗余清理触发时机；默认 `scan_complete` |
| `SumMode` | `level` / `weighted` / `grease` | 高等级“三项相加”的折算方式；默认 `level` |
| `UISceneLabel` | `"Essence UI"` / `"Unknown"` | 场景识别；`check_scene` 要求 `ESSENCE_UI` |

### 7.2 配置开关（`schemas/user_setting.py`）

| 字段 | 默认 | 准确含义 / 注意 |
| --- | --- | --- |
| `trash_weapon_ids` | `[]` | **未勾选为宝藏的武器**（拦截列表）；不是“垃圾武器”独立分类。空表示没有武器被拦截 |
| `treasure_essence_stats` | `[]` | 自定义宝藏条件列表；`id` 用于 `custom:{id}` 引用；空名称显示“未命名” |
| `treasure_essence_match_mode` | `all` | 自定义条件匹配：`only` 仅查配置槽位、`all` 三槽都配置且匹配、`any` 任一配置槽匹配；`sum` 对自定义未实现（按 `all(matches)` 处理，要求所有已配置槽位匹配，但不要求三槽都配置，不等价于求和） |
| `treasure_action` / `trash_action` | `lock` / `unlock` | 最终质量为 TREASURE / TRASH 时的动作；认领被拒后的最终 TRASH 用 `trash_action` |
| `non_five_star_behavior` | `process` | 仅对 `rarity != FIVE` 生效；四种行为见 4.1.1 |
| `high_level_treasure_enabled` | `false` | 高等级属性词条判定总开关（全局/无瑕规则）；非无瑕 `PROCESS` 也用它 |
| `high_level_treasure_match_mode` | `any` | `only`/`all`/`any`/`sum`；含义见 4.1.2 |
| `high_level_treasure_*_threshold` | 3 / 3 / 3 | 基础/附加/技能的高等级等级阈值（1–6、1–6、1–3） |
| `high_level_treasure_sum_mode` | `level` | 三项相加折算：`level`/`weighted`/`grease`；对应阈值字段分别取 `*_sum_threshold`（6）、`*_sum_weighted_threshold`（12）、`*_sum_grease_threshold`（180） |
| `high_level_treasure_only_check_*` | `true` / `true` / `true` | 仅 `ONLY` 模式生效；勾选即要求该类型存在 |
| `high_level_treasure_only_require_all_entries` | `false` | 仅 `ONLY` 模式且同类型多词条时，是否要求该类型全部达标 |
| `high_level_treasure_only_require_all_stat_types` | `false` | `ONLY` 模式是否要求三种语义类型齐全；未勾选的类型只要求存在 |
| `high_level_treasure_any_require_all_stat_types` | `false` | `ANY` 模式是否要求三种语义类型齐全；与 `SUM` 开关相互独立 |
| `high_level_treasure_sum_require_all_stat_types` | `false` | `SUM` 模式是否要求三种语义类型齐全；与 `ANY` 开关相互独立 |
| `non_five_star_separate_high_level_settings` | `false` | 为 `HIGH_LEVEL_ONLY` 启用独立的非无瑕高等级阈值/模式/开关；为真时不要求全局 `high_level_treasure_enabled` |
| `non_five_star_high_level_*` | 与全局同档默认 | 仅在独立设置开启且 `non_five_star_behavior=high_level_only` 时生效；字段完整包括阈值、模式、sum、`ONLY/ANY/SUM` 类型齐全开关、only 勾选与严格开关 |
| `same_type_treasure_limit_enabled` | `true` | 同类型数量上限总开关；关闭后仍按武器分配/留大弃小，但不因上限拒绝 |
| `same_type_treasure_limit` | `1` | 每类上限（含 profile 已保存条目）；上限开启时超过则 `LIMIT` 拒绝 |
| `same_type_group_mode` | `by_weapon` | 默认按武器；`by_stat` 按属性组合共享计数 |
| `same_type_keep_best` | `true` | 留大弃小；更优替换，更差在开上限时 `WORSE_LEVEL`、关上限时保留不落盘 |
| `same_type_keep_best_mode` | `sum` | 留大弃小比较：`sequential`/`sum`/`grease`/`weighted_sum` |
| `same_type_non_downgrade_filter` | `true` | 逐维 `>=` 过滤；开上限时全过滤 → `NON_DOWNGRADE`，关上限时保留不落盘；代码在两种分组路径都会执行 |
| `redundant_cleanup_enabled` | `false` | 冗余清理总开关；还需按武器 + 数量上限开启 |
| `redundant_cleanup_trigger` | `scan_complete` | 仅自然完成 / 所有情况（含手动停止） |
| `redundant_action` | `deprecate` | 冗余基质的动作；经 `decide_actions(target_action=redundant_action)` 执行 |
| `auto_page_flip` | `true` | 自动翻页；关闭只扫当前页，选用基础 `ScannerEngine` |
| `fix_grid_row_offset_after_page_flip` | `true` | 每页暗带校准有效网格 Y（首屏/单页也校准；无实测锚点时失败或 >±50% 行高回退配置网格；末页用实测净位移锚定行对齐）+ 翻页后行对齐；拖动已判定到底时不执行翻页后拖动对齐；清理回访复用扫描期记录的页偏移 |
| `fix_page_flip_overscroll` | `false` | 非首页/非末页首行全重复时，3/4 行微调并重扫首行；只回滚清理账本；前端开关已移除，迁移到 v12 时强制关闭 |
| `scan_click_delay_ms_windows` | `300` | Windows 原生客户端点击基质卡片后、识别前等待界面加载的时间（毫秒，0–5000）；单页扫描、自动翻页扫描、单行扫描与冗余清理回访共用；扫描开始时取配置快照，修改后下一次扫描生效；等待按片检查停止事件，等待期间按停止会中止当前格 |
| `scan_click_delay_ms_cloud` | `300` | 云·终末地浏览器窗口的点击等待（毫秒，0–5000）；与 Windows 客户端设置独立，由任务内绑定的窗口来源 `WindowContentKind.BROWSER_VIEWPORT` 选择；其余等待与停止语义同 Windows 字段 |
| `skip_locked_essence` | `false` | 扫描前跳过“已锁定”角标（不点击、不识别）；单次识别不适用 |
| `skip_deprecated_essence` | `false` | 扫描前跳过“已弃用”角标（不点击、不识别）；单次识别不适用 |

> 配置迁移、schema 稳定性与 `_VERSION` 属于配置管理范畴；本表只解释字段语义与默认值。若看的是旧配置，加载时可能经过迁移（当前版本 12）。

### 7.3 运行状态（辅助理解）

- `ScannerService` 管理后台扫描线程：`start_scan` 在运行中/停止中会拒绝；`stop_scan` 置共享 `stop_event` 并 `join` 线程（超时 5s）。
- 引擎内部用 `stop_event` 同时承接“用户手动停止”和 `STOP` 设置。`STOP` 会设置 `EvaluationResult.stop_scan`，引擎设置 `stop_event` 并退出。
- `scan_completed_naturally` 用于冗余清理触发：扫描自然走到末尾/末页时为真；手动停止或 `STOP` 打断时通常为假（具体以该变量为准）。`CleanupTriggerMode.SCAN_COMPLETE` 只在该值为真时清理。
- `ScannerService` 完成提示音只在“线程正常返回 + `stop_event` 未置位 + 引擎是 `ScannerEngine`”时播放；手动停止由 `stop_scan` 播停止音。非基质扫描引擎（如单次识别、派遣）不播放完成音。手动停止或 `STOP` 中断后若执行了 `ALWAYS` 冗余清理，清理结束会恢复 `stop_event` 的置位状态，不会因此误播完成音。
- 这些是运行生命周期状态，不是基质锁定/弃用状态；两类“状态”不要混用。

## 8. AI 容易误解的地方

1. **`evaluate.py` 不是“评估主流程”。** 它只提供等级比较（`_level_cmp` / `compare_levels`）、归一化、候选排序、分组 key 和权重表；真正的分类/认领/日志在 `classifier.py` / `claimer.py` / `log_builder.py`。不要在这里找 `evaluate_essence`（它不存在；`action_logic.py` 的 docstring 引用了旧名字）。
2. **“分类为宝藏”不等于“最终是宝藏”，也不等于“已落盘”。** 认领拒绝会把最终质量降为 `TRASH`；拒绝原因只在 `ClaimResult.reject_reason`，`EvaluationResult` 不保留。反过来，`reject_reason is None` 也可能只是“保留不落盘”或“仅计数/存量跳过”。判断落盘要看 `updated_levels`/`cascade_updated` 与扫描后的同步，不能只看质量。
3. **“宝藏基质”有三层含义**：单枚基质的质量 `TREASURE`；落盘在 profile 里的“宝藏基质配置”条目（`treasure_matrix`）；UI 的“宝藏基质”页面。扫描日志说“这个基质是宝藏”不代表它一定写入配置；扫描收尾的“宝藏基质 N 个”是最终质量计数，也不等于配置条目数。
4. **`TRASH` 的规范中文是“养成材料”，不是“垃圾”；`SKIP` 又不同于养成材料。** `TRASH` 包含不匹配、被拦截、低等级、上限拒绝、非降级拒绝等；`SKIP` 只由非无瑕 `SKIP/STOP` 产生，不计总数、不动作。`HIGH_LEVEL_ONLY` 未命中会得到 TRASH，但日志可能错误地说“不匹配任何已实装武器”。
5. **`NonFiveStarBehavior` 的 docstring 是错的，别背它。** 5-star（`RarityLabel.FIVE`）= 无瑕（黄色）；4-star（`RarityLabel.FOUR`）= 高纯（紫色/品红）。`non_five_star_behavior` 作用于 `rarity != FIVE`，即高纯 + 其他，不是“非高纯”。另外这里的 5-star 是基质稀有度，不是武器 6★/5★/4★/3★ 的星级。
6. **`RarityLabel` 的枚举值不是中文。** `.value` 是 `"5"`、`"4"`、`"other"`；日志中的“无瑕/高纯/其他”是 `engine.recognize_essence` 的展示映射。不要把 `rarity.value` 直接当中文，也不要把 `OTHER` 当“3 星”。
7. **`trash_weapon_ids` 是“没被选为宝藏的武器”的补集。** UI 勾选“视为宝藏”的武器 = 全部武器 − `trash_weapon_ids`；默认空表示全选。名字里的 trash 容易让人误以为是单独的垃圾武器列表。
8. **`matched_weapon_ids` 并非在所有分支都排除拦截武器。** 正常路径排除；但“全部匹配武器被拦截 + 高等级命中”分支把它设为全部匹配 ID（含被拦截），同时 `all_blocked=True`。判断拦截看 `all_blocked`；“所有匹配武器均已被用户手动拦截”的日志分支与后续认领行为是否一致，见第 9.2 节。
9. **`matched_weapons_all_blocked` 在 `EvaluationResult` 里被复用。** 认领因 `LIMIT`/`WORSE_LEVEL`/`NON_DOWNGRADE` 被拒时它也被置真；不是“用户拦截”的专属标志。`EvaluationResult` 还没有 `reject_reason`；需要精确原因请在上游/调试数据里取。
10. **“跳过”有六种以上，收尾日志的“跳过”只算角标跳过。** 不要用“跳过”一词同时指 `skip_*`、`EssenceQuality.SKIP`、跳过行数、`SKIP_EXISTING` 或 `MAYBE`；详见第 5 节。
11. **角标与面板是两种来源。** `SkipMarkerLabel`（已操作标记，点击前）没有未锁定/未弃用/不确定值；`LockStatusLabel`/`AbandonStatusLabel`（点击后）才有。`MAYBE_*` 不是“未锁定/未弃用”，而是“不确定，整格不处理”。角标检测失败是 fail-open（回退点击识别），面板识别失败是 fallback 到 `MAYBE_*`（整格跳过）。
12. **`same_type` 的“同类型”是分组概念，不是 `StatType`。** “同类型词条”指同一 `StatType` 重复出现；`same_type_*` 指同一把武器（默认 `by_weapon`）或同一属性组合（`by_stat`）的宝藏基质计数/比较。两者不要互相代入。默认分组是 `by_weapon`（`claimer.claim` 的“默认按基质分组”注释是旧注释）。
13. **位置顺序不是语义顺序。** 识别下标 0/1/2 是面板行号；武器 stat1/2/3、profile affix1/2/3、`LevelTuple` 是基础/附加/技能语义顺序。比较、落盘、清理前都要经过 `_normalize_by_stat_type`。`_normalize_by_stat_type` 还会把 `None` 等级按 1 级、把缺失/重复类型按原顺序补空槽。
14. **`Action.KEEP` = “不去动它”，不是“保留/不落盘”；锁定与弃用互不自动连带。** `LOCK` 不会取消弃用；`UNLOCK` 不会取消弃用；`UNDEPRECATE` 不会解锁；只有 `UNLOCK_AND_UNDEPRECATE` 两者都做。前端对宝藏禁用了若干弃用类动作，但后端 `Action` 枚举支持它们。
15. **`DEPRECATE_IF_MISSING_STATS` 的“缺少词条”只看三种语义类型的 stat 是否存在，不看等级是否识别。** 一次属性/类型漏识别可能触发弃用；风险较高的开关，默认 `trash_action` 是 `UNLOCK`，并不会自动弃用。
16. **`HIGH_LEVEL_ONLY` 不做武器/自定义匹配，命中后没有 `matched_weapon_ids`。** 不要把它和 `PROCESS` 一样理解；它的 TREASURE 通常没有武器归属；日志里“不匹配任何已实装武器”是误导性文案。开启独立设置时它甚至不要求全局 `high_level_treasure_enabled`。`PROCESS` 则始终使用全局高等级设置，`non_five_star_separate_high_level_settings` 对 `PROCESS` 不生效。
17. **“三项相加”相关的三个 SUM 不是同一个东西。** `TreasureMatchMode.SUM` 是匹配模式；`SumMode`（`level`/`weighted`/`grease`）是折算方式；`KeepBestMode.SUM` 是留大弃小的比较方式。`TreasureMatchMode.SUM` 必须配合 `*_sum_mode` 与对应阈值；`KeepBestMode.SUM` 只用于 `same_type_keep_best_mode`。自定义宝藏的 `treasure_essence_match_mode` 并未实现求和，设成 `sum` 时按 `all(matches)` 处理（不要求三槽都配置），不等价于 `TreasureMatchMode.ALL` 或求和（前端目前固定 `all`）。
18. **翻页/对齐不是“固定 45 格”的静态布局。** 生产用 `DynamicResolutionProfile`；1080p 是 9×5，2560×1080 是 13×5，1920×1200 是 9×6。`Resolution1080p` 是基准/测试 profile，不是运行时网格来源；它与动态 profile 在 1920×1080 下当前并不完全一致（见第 9.1/9.2 节）。`is_last_page` 在翻页阶段是“下一轮是最后一页”，不是“当前页扫完”；到 `page_start` 时还包含“占用检测发现末尾空位”。
19. **过冲校正不是完整回滚。** 只回滚 `_cleanup_records`；首行首遍的计数、认领、点击动作保留。首行重复用“稀有度+属性+等级”指纹，同属性同等级的不同实体不可区分；被角标跳过或 `MAYBE` 的格子不参与判定。
20. **冗余清理有严格前提，且不等于“同级重复都清”。** 必须 `by_weapon` + 上限开启 + 实验开关开启；只处理本次扫描的宝藏记录；只有被 `UPGRADE` 释放的旧持有者会成为冗余；精确同等级通常不会。前端“相同/更好”的描述与代码有偏差（见第 9.2 节）。清理回访使用 `redundant_action`，不复用 `treasure_action`/`trash_action`。
21. **不要用旧引擎方法推断现行认领规则。** `ScannerEngine._assign_essence_to_weapon` 及其 `_skip_exact_level_counts` 只在旧单元测试中调用，扫描主流程用 `ClaimContext`；其中的“同等级跳过”不是现行 `equal_skips` 机制。`_get_display_essence_counts` 的组扫描计数也不是保留/落盘计数。
22. **单次识别 ≠ 扫描。** `recognize_once` 不读角标跳过开关、不认领、不动作、不统计、不落盘；它仍会读面板状态并在 `MAYBE` 时直接返回（但不会输出分类日志）。不要把单次识别的日志当作一次完整扫描的“最终评估”。
23. **`check_scene` 不能可靠检测“运行中缩放窗口”。** 它比较的是 `ScalingImageSource` 缓存的逻辑尺寸与 `profile.RESOLUTION`；同一轮创建后再调整窗口不会更新缓存，截图/点击仍按旧尺寸和旧 scale 处理。不要因为日志里写着“运行过程中窗口被调整了大小”就以为它会实时拦截；保持窗口尺寸不变即可。
24. **末尾空位不是“分类 SKIP”，也不是“跳过行数”。** `page_occupancy` 只判断每格有没有卡片；空位不点击、不识别、不计数。占用检测不可用（整页无卡、占用不连续、截图失败等）时会保守按全网格点击，`available=False` 不等于“整页都没卡”。非连续占用也会回退全点，避免漏卡。
25. **不要把拖动指令距离当实际画面位移，也不要把“整帧实测失败”直接等同于只能回退指令距离。** `progressive_drag` 返回的 `actual_distance` 是指针移动指令（含触发停止步与触底额外滚两行），触底后超出最大滚动量的部分会被游戏 clamp/弹回；末页跳行优先用翻页前后稳定帧配准得到的 `measured_displacement`。整帧因两页无重叠而失败，或给出与补测滚动行数冲突的行周期伪位移时，用额外滚动段实测 + 两页有效偏移同余关系补出总位移（`calculation=measured_tail`、`tail_estimate`；冲突时 `measurement_conflict=true`，见 6.6）；只有额外段也测不到或页偏移来源不可靠时才回退指令距离。回退时新代码会用 `actual_drag - extra_drag` 还原原始拖动距离；未知 `extra_drag` 时才沿用减一行口径，且都会把滚动行数夹到 `[0, total_rows]`。`scroll_start`/`scroll_after` 的帧必须分别取拖动前与回弹稳定后的画面。
26. **末页“实测位移小于整页行高”要区分两种原因。** (a) 列表末尾按内容底端对齐，最后一行不必落在行边界（如 `161221` 实测 256px vs 两行 310px）——这是正常终态，跳行用 `ceil(实测/行高)` 吸收，网格行对齐必须用“上一页有效偏移 + 实测净位移”推导锚点，不要因为期望偏移超过半行（如 +73px / 155px）就判超限回退，也不要把暗带相位绕回负值（如 -27 代替 +128）。(b) 滚动条亮点检测提前触发、额外滚动不够时，末页会真的少滚一段（`171357`：410px vs 真正触底约 447px，偏移 +108 vs 触底约 +72，末行 y≈930 vs ≈894），末行被底栏遮住——现在靠 `_LAST_PAGE_EXTRA_ROWS = 2` 多拖两行越过余量；判断是否触底看 `grid_calibration.offset`/末行 y 是否已到约 +72 / y≈894，而不是只看“是否检测到滚动条到底”。
27. **末页最后一行被底部渐变遮住半截，不等于“没有锁定/弃用角标”，也不要只靠角标回退。** 若已真正触底（1080p 有效偏移约 +72、末行 y≈894），末行仍落在底部渐变里，角标下半部被暗色盖住，普通灰度匹配掉到 0.33~0.42；这时靠高通滤波后的颜色/灰度通道回退（`163448`、`170417` 均能命中）。若末行明显更低（如 `171357` 的 y≈930、偏移 +108），角标完全落在底部操作栏下方，回退也无能为力——这是滚动没到真正底端，要靠触底额外拖两行解决。排查时先看网格偏移/末行 y 是否已到触底位置，再看角标分数；`actual_markers` 整帧调试仍按普通灰度阈值，可能看不到被渐变压暗的角标，正式跳过看 `page_start.skipped_cells` / `skip_marker_scan.cells`。
28. **把 `fallback=false` 当成“整帧实测一定有效”，或把 `measurement.valid=false` 当成只能按 raw 跳行**：`last_page_skip_rows` 的 `fallback` 只表示是否退回指令距离。`calculation=measured_tail` 且 `fallback=false` 时，整帧 `measurement` 可能 `valid=false`（整页翻出、两页无重叠），也可能 `valid=true` 但为行周期伪位移（`measurement_conflict=true`），实际采用 `tail_estimate.total_displacement`；`tail_measurement` 是额外滚动段的前后帧配准结果。排查时先看 `calculation`、`measurement_conflict`、`tail_estimate` 与 `measurement.reason`，不要只看整帧 `measurement` 或只按 `raw_drag` 估算。
29. **把整帧 `measurement.valid=true` 当成末页一定按它跳行**：整帧在两页无重叠时仍可能靠重复的卡片行纹理得到 support≥3 的伪位移（`182315`：276px，候选 121/276/431/586 相差整行；真值 742px）。此时 `last_page_skip_rows.measurement.valid=true`，但 `measurement_conflict=true`、`calculation=measured_tail`，采用 `tail_estimate.total_displacement=742`。只按 `measurement.displacement=276` 会算成滚动 2 行、跳过 3 行，漏掉末页 row0 的 9 张。

## 9. 核对出的矛盾、不清晰处与“待确认”

### 9.1 明确错误或过时（以代码为准）

| 位置 | 现象 | 代码事实 / 建议 |
| --- | --- | --- |
| `schemas/user_setting.py::NonFiveStarBehavior` docstring | 写“5-star 即高纯基质（黄色），非5-star即非高纯基质” | 错误。`RarityLabel.FIVE`=无瑕(黄)，`FOUR`=高纯(紫/品红)；分支是 `rarity != FIVE`，即非无瑕=高纯+其他。以 `essence_rarity.py`、`classify_essence`、`engine.recognize_essence` 为准；docstring 待修正 |
| `UserSetting.non_five_star_behavior` docstring | 写“如何处理非高纯基质：正常处理或直接跳过” | 错误/不完整。实际作用于“非无瑕”，且有 `PROCESS/SKIP/STOP/HIGH_LEVEL_ONLY` 四种 |
| `classifier.py` docstrings | “五无瑕”“非无暇” | 用词不规范；规范是“无瑕（5★）”“非无瑕”；“非无暇”是同音笔误 |
| `core/layout/dynamic.py` docstring | 称 1920×1080 下所有坐标与 `Resolution1080p` 完全一致 | 与当前常量不符：动态网格首点约 `(124,202)`，`Resolution1080p` 为 `(128,196)`，末点也有偏移；右侧面板/拖动仍一致。生产用动态 profile，以动态为准；docstring/基准是否同步待确认 |
| `core/layout/base.py` / `ScannerEngine` 注释 | 写死“9 列 / 5 行 / 45 个位置” | 仅 1080p 基准成立；动态网格可为 13×5、9×6、9×7 等。不要按 45 硬编码 |
| `action_logic.py` docstring | 提及 `evaluate_essence` | 当前仓库不存在该函数；评估链已拆分，属于过时注释 |
| `claimer.py::claim` 注释 | “默认按基质分组” | 实际默认 `same_type_group_mode=BY_WEAPON`；该处是“无匹配武器时的回退路径”，不是默认设置 |
| `_assign_essence_to_weapon` / `_skip_exact_level_counts` | 看似现行“同等级跳过”实现 | 生产扫描主流程未调用，仅旧测试调用；现行认领用 `ClaimContext`。文档中不要把它当现行规则 |
| 前端 `treasure-matrix.vue`、`WeaponDetailDialog.vue` | 写“无暇” | 后端规范写法是无瑕；属前端文案变体 |

### 9.2 实现与文案不一致，需要确认设计意图

| 项 | 现状 | 待确认点 |
| --- | --- | --- |
| 全部武器被拦截 + 高等级分支 | `classify_essence` 返回 `TREASURE`，`matched_weapon_ids` 包含被拦截武器，`all_blocked=True`；`ClaimContext` 不再次过滤 `trash_weapon_ids`，按代码可能把该基质认领给被拦截武器并落盘 | 这是否是预期？若“拦截”应阻止落盘，则 `matched_weapon_ids` 或 claim 层需再过滤；否则应修正 `ClassificationResult` docstring 与“均已被用户手动拦截”的文案 |
| `HIGH_LEVEL_ONLY` 日志 | 未做武器匹配，但失败日志写“不匹配任何已实装武器”，成功无匹配时也写“但不匹配任何已实装武器” | 是否为文案误导？建议在该模式下单独说明“仅按高等级判定，未检查武器匹配” |
| `same_type_non_downgrade_filter` | schema/前端注释说“按武器划分时”；代码在 `_claim_by_matrix`（匹配到武器时）也执行 | 是有意让非降级在 `by_stat` 也生效，还是文档/UI 范围写窄了？需确认 |
| 冗余清理“相同/更好” | 前端文案含“相同/更好”；代码只有 `UPGRADE`（`released_levels`）会把旧记录从 holder 集合释放，精确同等级通常走 `SKIP_EXISTING`/`COUNT_ONLY` 并保留 | “相同”是否应理解为“被比较模式判为可替换（可能等价）”？是否要调整文案/实现？ |
| 过冲回滚范围 | 只回滚 `_cleanup_records`；首行首遍的 `_total_essence_count`、质量统计、认领状态、已执行动作不回滚 | 是否接受首遍副作用？若不接受，需要事务式回滚或避免先扫；当前按代码理解即可，待确认 |
| 过冲修正方向文案 | `_align_grid_rows_after_drag` 注释：offset>0 内容下移，需向上拖；`_correct_overscroll` 注释：与翻页同向（从下往上拖），“使内容再向下滚动” | 两处对“向上拖动后内容移动方向”的文字描述相反；需实机确认并统一注释 |
| 自定义 `TreasureMatchMode.SUM` | `_matches_by_mode` 对 `SUM` 落入 `all(matches)`，不是求和；前端自定义匹配固定 `all` | 是否应显式禁止该组合或补实现？当前正常 UI 不会产生；后端 API 传入时需注意 |
| `DynamicResolutionProfile` 与 `Resolution1080p` | 网格坐标不一致，docstring 称一致 | 以哪个为“1080p 基准”？测试/脚本使用 `Resolution1080p`，运行时用动态；是否更新基准或文档需确认 |
| 运行中缩放窗口 | `ScalingImageSource`/profile 缓存初始尺寸；`check_scene` 比较的也是缓存逻辑尺寸，运行中 resize 无法实时发现；日志文案却提示“运行过程中窗口被调整了大小” | 是否需要在扫描循环/识别前重新读取真实客户区并重建 profile/wrappers？当前依赖“用户不要运行中调整窗口大小”；待确认 |

### 9.3 待确认（代码不足以决定）

- **DPI / Windows 显示缩放**：代码没有 DPI 感知、查询或换算；实机上系统缩放是否影响截图和点击、是否需要额外处理，无法仅从仓库确认。
- **全部武器被拦截 + 高等级时的落盘行为**：见 9.2 第一项。
- **`same_type_non_downgrade_filter` 在 `by_stat` 下的设计意图**：见 9.2。
- **冗余清理“同等级”的预期**：见 9.2。
- **过冲校正是否应回滚首遍副作用**：见 9.2。
- **`HIGH_LEVEL_ONLY` 日志口径**：见 9.2。
- **`Resolution1080p` 与动态网格基准是否同步**：见 9.2。
- **`TreasureMatchMode.SUM` 用于自定义匹配的边界**：见 9.2。
- **运行中缩放窗口是否需要热更新**：见 9.2。

## 10. 代码入口速查

| 想查什么 | 入口（除 `tests/` 外相对 `src/endfield_essence_recognizer/`） |
| --- | --- |
| 识别字段、稀有度、等级、锁定/弃用、按序识别 | `core/scanner/engine.py::recognize_essence` |
| 场景/窗口检查 | `core/scanner/engine.py::check_scene` |
| 模板/颜色/亮度识别器与阈值 | `core/recognition/template_recognizer.py`、`hue_recognizer.py`、`brightness_detector.py`、`tasks/attribute.py`、`tasks/attribute_level.py`、`tasks/essence_rarity.py`、`tasks/abandon_lock_status.py`、`tasks/ui.py` |
| 卡片角标检测（已操作标记） | `core/recognition/tasks/skip_marker.py::SkipMarkerLabel`、`SkipMarkerDetector`；调用方 `core/scanner/engine.py::detect_skipped_cells` |
| 稀有度/状态枚举 | `core/recognition/tasks/essence_rarity.py`、`abandon_lock_status.py`、`skip_marker.py`；展示映射在 `engine.py::recognize_essence` |
| 核心数据结构与枚举 | `core/scanner/models.py`（`EssenceData`、`ClassificationResult`、`ClaimResult`、`EvaluationResult`、`EssenceQuality`、`ClaimKind`、`RejectReason`） |
| 分类、非无瑕、高等级、自定义、武器匹配 | `core/scanner/classifier.py::classify_essence`、`_evaluate_high_level_treasure`、`_evaluate_non_five_star_high_level`、`_matches_treasure_stats`、`_is_missing_stats` |
| 认领、数量上限、留大弃小、非降级、级联、存量跳过 | `core/scanner/claimer.py::ClaimContext.claim`、`_claim_by_weapon`、`_claim_by_matrix`、`_claim_identical_level`、`_claim_limit_off`、`_claim_limit_on`、`_try_keep_best`、`_try_claim_slot`、`_cascade_freed` |
| 等级比较、归一化、候选排序、权重/冷却脂 | `core/scanner/evaluate.py::compare_levels`、`_level_cmp`、`_normalize_by_stat_type`、`_order_candidate_ids`、`_group_stat_key` |
| 最终评估与日志 | `core/scanner/log_builder.py::build_evaluation_result` |
| 动作判定与点击类型 | `core/scanner/action_logic.py::decide_actions`、`ActionType`、`ScannerAction` |
| 配置字段/默认值/枚举/迁移 | `schemas/user_setting.py`（`Action`、`NonFiveStarBehavior`、`TreasureMatchMode`、`SameTypeGroupMode`、`KeepBestMode`、`SumMode`、`CleanupTriggerMode`、`UserSetting`） |
| 宝藏基质配置结构 | `schemas/profile.py`（`TreasureMatrixEntry`、`ProfileData.treasure_matrix`、`CUSTOM_ID_PREFIX`） |
| 单页扫描 / 自动翻页 / 跳过行数 / 过冲 / 行对齐 / 网格校准 | `core/scanner/engine.py`（`ScannerEngine`、`DraggableScannerEngine`、`_execute_grid_scan`、`_scan_current_page`、`_scan_single_row`、`_progressive_drag`、`_calculate_skip_rows`、`_align_grid_rows_after_drag`、`_detect_grid_row_offset`、`_calibrate_page_grid`、`_inspect_page_occupancy`、`_correct_overscroll`） |
| 卡片占用检测与末尾空位 | `core/scanner/page_occupancy.py`（`detect_page_occupancy`、`PageOccupancy`、`OccupancyCell`、`occupancy_debug_payload`）；调用方 `engine.py::_inspect_page_occupancy` / `_scan_current_page` |
| 翻页净位移测量 | `core/scanner/scroll_measurement.py`（`measure_scroll_displacement`、`ScrollDisplacement`、`ScrollCluster`）；调用方 `engine.py::_measure_scroll_displacement`、`_capture_settled_scroll_frame` |
| 滚动条检测与回页首 | `core/scanner/engine.py::_check_scrollbar_at_bottom`、`_check_scrollbar_at_top`、`_scrollbar_check_roi`、`_reset_to_first_page` |
| 冗余清理 | `core/scanner/engine.py::_init_cleanup_state`、`_maybe_run_cleanup`、`_run_cleanup`、`_visit_cleanup_records`、`_advance_to_page`、`_record_cleanup_claim`、`_release_cleanup_holder`、`_get_essence_hash` |
| 统计口径 | `core/scanner/engine.py::_log_scan_summary`、`_get_display_essence_counts`；`core/scanner/claimer.py::ClaimContext.get_group_scanned_counts` |
| 物理/逻辑坐标、缩放与适配器 | `core/window/scaling.py`（`compute_logical_size`、`ScalingImageSource`、`ScalingWindowActions`、`create_scaling_wrappers`）；`core/window/windows_utils.py`、`manager.py`、`adapter.py` |
| 1080p 基准与动态布局 | `core/layout/res_1080p.py::Resolution1080p`、`dynamic.py::DynamicResolutionProfile`、`factory.py::build_resolution_profile`、`base.py::ResolutionProfile` |
| 引擎选择（自动翻页/单次识别） | `dependencies/core.py::get_scanner_engine_factory_dep`、`get_one_time_recognition_engine_factory_dep`、`get_delivery_claimer_engine_factory_dep` |
| 扫描完成同步与线程生命周期 | `services/scanner_service.py::ScannerService`、`_on_scan_complete`、`_sync_to_treasure_matrix`；API 入口 `api/routes/scanner.py` |
| 相关测试 | `tests/unit/core/scanner/`（`test_classifier.py`、`test_claimer.py`、`test_log_builder.py`、`test_engine.py`、`test_cleanup.py`）、`tests/unit/test_skip_marker_detection.py`、`tests/unit/recognition/`、`tests/unit/core/layout/test_dynamic.py` |
