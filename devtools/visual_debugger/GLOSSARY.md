# 可视化调试器术语表（GLOSSARY v0）

> 范围：`devtools/visual_debugger/` 的开发期采集、trace 文件格式、事件类型与离线查看器。
> 基质、识别、分类、翻页算法等领域术语以后端术语表为准：[后端术语表](../../src/endfield_essence_recognizer/GLOSSARY.md)。本表不重复推导这些规则，只解释它们在调试 trace 里如何出现。
> 核对基准：2026-12-20 的本目录代码与 `core/scanner/engine.py` 的调试事件。

## 1. 最常搞混的三件事

| 说法 | 含义 | 不要误读为 |
| --- | --- | --- |
| **trace** | 一次扫描记录：`meta.json` + `events.jsonl` + `frames/` | 不是连续录屏，也不是持久化用户数据 |
| **event（事件）** | 扫描流程在某个关键节点写入的结构化记录，如一次识别、一次翻页、一次行对齐 | 不是日志文本行；每个事件有 `seq`、`kind`、`data` |
| **frame（帧）** | 某个事件对应的游戏窗口截图（逻辑坐标，与识别器输入一致） | 不是每帧都存；拖拽过程默认不逐帧存图 |

**不是所有事件都有帧。** `recognition`、`page_start`、`cell_decision`、`scroll_extra_row`（额外滚动开始前）等有帧；`row_alignment`、`gap_detection`、`scroll_end` 等通常没有。查看器会为无帧事件选择“最近的前一张帧”，并把当前事件的数值叠加/展示在详情面板里。

## 2. 采集模式与回放

| 术语 | 含义 |
| --- | --- |
| **事件触发抓帧** | 只在程序真正做事时保存截图：每次识别、翻页前、原始拖动结束/额外滚动开始前、翻页后、对齐/过冲等关键步骤；空闲不截，不连续录屏 |
| **识别帧** | `recognize_essence` 实际使用的整帧截图（BGR，逻辑缩放后），即程序当时“看到”的内容 |
| **页面帧（page_start）** | 每页开始扫描前保存的整页画面，用于观察整页卡片布局、跳过标记与漏点击 |
| **离线只读回放** | 读取已保存的 trace，在浏览器中按事件逐帧查看，不重新打开游戏、不重新跑识别 |
| **重算回放（后续可选）** | 用保存的原图重新运行识别代码，对比新旧输出做回归；第一版不包含自动重算 |
| **安全模式** | `capture_scan` 默认模式：强制 `treasure_action`/`trash_action`/`redundant_action` 为 KEEP，并默认关闭冗余清理；不改变物品状态 |
| **真实动作模式** | 传 `--apply-actions`，使用当前配置的真实动作并保留冗余清理；会改变物品状态 |
| **本次临时覆盖** | `--no-row-align` / `--overscroll` 只影响本次记录使用的设置快照，不写回配置文件 |

安全模式只改了动作相关字段与默认关闭清理；识别、分类、认领、分页与对齐逻辑与正式扫描相同（除非传了本次临时覆盖）。

## 3. trace 文件与顶层字段

```text
<trace_dir>/
  meta.json      # 静态元数据：引擎、物理/逻辑尺寸、缩放、布局几何、设置快照
  events.jsonl   # 追加写入的事件流，每行一个 JSON
  frames/        # PNG 帧文件，events 中的 frame 字段是相对此目录的路径
```

`meta.json` 关键字段：

- `format`：当前为 `eer-visual-trace/v1`。格式变化时递增；查看器按版本兼容。
- `engine`：创建扫描的引擎类名（当前为 `DraggableScannerEngine`）。
- `safe_mode` / `apply_actions`：本次是否为安全模式、是否真实执行动作。
- `physical_size` / `logical_size` / `scale_factor`：物理窗口到识别逻辑坐标的缩放信息。
- `layout`：当前分辨率布局几何（`essence_icon_x_list`、`essence_icon_y_list`、各 ROI、`STATS_LEVEL_ICON_POINTS`、拖动起点/终点、滚动条检测点等），全部为逻辑坐标。
- `settings`：本次使用的 `UserSetting` 快照。

每个事件顶层的固定字段：

| 字段 | 含义 |
| --- | --- |
| `seq` | 记录器生成的事件序号，从 1 递增；也是 `?event=<seq>` 使用的值 |
| `ts` | 事件时间（ISO 时间戳） |
| `kind` | 事件类型，见第 4 节 |
| `page` | 1 起的页号；与动作无关的事件可能为 `null` |
| `cell` | `{"row": r, "col": c}`，均为 **0 起算**；查看器显示时 +1。无格子上下文时为 `null` |
| `frame` | 相对 trace 目录的帧路径，如 `frames/000004_recognition_p1_r1c3.png`；可能为 `null` |
| `data` | 事件自己的结构化数据，详见第 4 节 |

> `row`/`col` 在 trace 数据里是 0 起算（代码中的网格索引），而界面日常说“第几行第几列”是 1 起算。查看器的标题与详情已转换为 1 起算，原始 JSON 仍是 0 起算。

## 4. 事件类型

### 4.1 扫描与页面

| kind | 含义 | 关键 data 字段 | 帧 |
| --- | --- | --- | --- |
| `scan_start` | 开始执行扫描 | `engine` | 无 |
| `scan_end` | 扫描结束 | `engine`、`status`（`completed`/`interrupted`/`error`）、`error`（错误时） | 无 |
| `grid_calibration` | 每页（或过冲校正后）校准有效网格 Y 偏移；末页触底欠滚动时用实测净位移锚定行对齐 | `page`、`trigger`（`page_start`/`overscroll_correction`）、`enabled`、`row_height`、`offset`（实际采用）、`raw_offset`（暗带原始值）、`expected_offset`（末页实测锚点，可超过半行；否则 `null`）、`raw_aligned_offset`（暗带结果对齐到锚点同相位后的值）、`source`（`dark_bands`/`measured_shift`/`config_fallback`/`config`）、`reason`（`applied`/`dark_bands_unavailable`/`dark_bands_mismatch`/`disabled_by_setting`/`detection_failed`/`offset_out_of_range`/`invalid_grid`）、`max_offset`（暗带原始偏移判定上限，默认半行高） | 无 |
| `page_occupancy` | 每页（或过冲校正后）截整帧检测每格是否有卡片，推导末尾空位 | `page`、`trigger`、`grid_row_offset`、`available`、`end_of_list`、`reason`、`content_rows`、`first_empty`（`[row, col]` 或 `null`）、`warnings`、`occupied_count`、`cells`（每格 `row`/`col`/`center`/`window`/`white_ratio`/`mean_brightness`/`state`/`used_as_occupied`） | 有（检测使用的整页截图） |
| `skip_marker_scan` | 一次整页角标检测（锁定/弃用）的逐格明细；发生在 `page_start` 之前，或过冲后重检时 | `page`、`reason`、`threshold`、`enabled_labels`、`usable_labels`、`marked_count`、`grid_row_offset`、`cells`（每格含 `row`/`col`/`center`/`window`/`lock_score`/`deprecated_score`/`skipped`/`label`；分数可能是低对比度高通回退值）、`actual_marker_count`、`actual_markers`、`marker_grid_offset`（后三项仅新 trace 有） | 有（检测实际使用的整页截图） |
| `page_start` | 开始扫描一页（在跳过标记检测之后） | `page`、`skipped_cells`、`is_last_page`、`single_page`（仅无翻页路径）、`grid_row_offset`（有效网格 Y 偏移）、`end_of_list`、`occupied_count` | 有 |
| `skip_markers_recheck` | 过冲修正改变页面后，重新检测卡片跳过标记 | `page`、`skipped_cells`、`reason`、`grid_row_offset`、`end_of_list`、`occupied_count` | 有 |
| `first_row_check` | 翻页后扫描首行，判断是否全部重复 | `page`、`all_duplicate`、`overscroll_correction_enabled` | 无 |
| `overscroll_correction` | 因首行全部重复而执行过冲微调 | `page`、`reason`、`row_height`、`adjust_distance` | 有（修正后补帧） |
| `last_page_skip_rows` | 末页根据实测净位移计算要跳过前面几行；整帧失败或与额外段补测的滚动行数冲突时采用补测，都不可用才回退指令距离 | `page`、`actual_drag`（总指令距离，含额外滚动）、`extra_drag`（触底额外滚动指令；旧 trace 无）、`raw_drag`（原始拖动指令；旧 trace 无）、`measured_displacement`、`row_height`、`total_rows`、`scrolled_rows`、`skip_rows`、`start_row`、`calculation`（`measured`/`measured_tail`/`command_fallback`）、`fallback`（仅 `command_fallback` 为真）、`fallback_reason`（整帧实测失败原因；行数冲突时为 `null`）、`measurement_conflict`（整帧有效但与补测滚动行数冲突且差值超过聚类容差时为真）、`measurement`、`tail_measurement`（末页总是同时测额外段）、`tail_estimate`（采用补测时才有：`previous_offset`/`current_offset`/`raw_drag`/`pre_extra_displacement`/`tail_displacement`/`total_displacement`）、`grid_row_offset` | 无 |

`page_start.is_last_page` 表示**当前开始扫描的页就是最后一页**（滚动条判到底，或占用检测发现末尾空位）。`scroll_after.is_last_page` 表示该次翻页到达的**目标页是最后一页**；`scroll_end.is_last_page` 表示按本次翻页结果，**接下来要扫描的是最后一页**（具体语义由它所在的事件阶段决定）。

`grid_calibration` 的来源：`dark_bands` 为无实测锚点时暗带原始偏移在 ±50% 行高内直接采用；`measured_shift` 为末页用实测净位移推导锚点 `expected_offset`，暗带同相位确认（`raw_aligned_offset`）或直接采用锚点；`config_fallback` 为暗带失败/超限回退配置网格；`config` 为关闭校准。末页锚点允许超过 `max_offset`，`max_offset` 只约束无锚点的暗带判定。

`page_occupancy` 记录“每格有没有卡片”的检测过程：`state` 是对该格中心 patch 的原始观测（`occupied`/`empty`/`uncertain`），`used_as_occupied` 是应用行优先前缀与保守回退后的最终结果；引擎只点击 `used_as_occupied=true` 的格子。`available=false` 表示整页无占用或占用不连续，已回退为全网格占用；`end_of_list=true` 表示本页检测到末尾空位并会停止翻页。`first_empty` 是观测到的第一个高置信空位，即使回退为全点也会保留。

`skip_marker_scan.cells` 的分数是最终判定分数：普通灰度匹配低于 0.45 时，可能来自高通滤波后的颜色/灰度回退（弃用取灰度/红/饱和度，锁定取灰度/红，回退阈值 0.50）。末页最后一行常被底部渐变遮住角标下半部，普通匹配只有 0.33~0.42，回退后可恢复命中。因此 `marked_count` 可能大于 `actual_markers` 中能映射到网格的数量；正式跳过结果看 `cells[].skipped` 与 `page_start.skipped_cells`，不要用 `actual_markers` 数量反推是否漏跳。`actual_markers` 的整帧定位仍使用普通灰度阈值 0.80，可能不包含被底部渐变遮住的角标。

`skip_marker_scan` 是调试专用的“检测过程”事件：正式流程仍以 `page_start.skipped_cells` / `skip_markers_recheck.skipped_cells` 为最终跳过结果。`skip_marker_scan.cells` 为 5 行 × 列数（当前 13 列）的**本页有效网格**逐格结果；有效网格 = 配置网格 + `grid_row_offset`（未校准时为 0），所以窗口坐标已包含校准偏移。

`skip_marker_scan` 的实测角标字段（新 trace 才有；仅调试可视化，不参与正式跳过）：

- `actual_markers`：在网格左右外扩的整帧区域里做模板匹配定位到的全部角标，含有效网格之外的角标。每项含 `label`、`score`、`bbox`、`inferred_center`、`row`/`col`、`offset`。`inferred_center` 是“角标左上角减去实测固定偏移”反推的卡片中心；`row`/`col` 是最近的有效网格，偏差超过约 0.45 行高/列距时记为 `null`（网格外）。
- `actual_marker_count`：实测角标数量（含网格外角标）。
- `marker_grid_offset`：可映射角标的 `offset` 中位数，含 `x`/`y`、`samples`、`x_min`/`x_max`、`y_min`/`y_max`；没有可映射样本时为 `null`。偏移按“实测卡片中心 − 有效网格中心”计算：`y>0` 表示实测更靠下，`x>0` 表示更靠右。它只是调试汇总，剩余偏差应接近 0；扫描器实际采用的是 `grid_calibration.offset` / `grid_row_offset`。
- 整帧定位使用比逐格搜索窗更高的匹配阈值（0.80），避免把错位时的噪声峰（约 0.71）当成实测角标；真角标实测为 0.89~0.97。

### 4.2 逐格识别与判定

| kind | 含义 | 关键 data 字段 | 帧 |
| --- | --- | --- | --- |
| `cell_click` | 点击一个基质卡片 | `page`、`row`、`col`、`x`、`y` | 无（查看器会用同格下一次识别的帧） |
| `recognition` | 一次 `recognize_essence` 的输出 | `essence`、`attributes`、`rarity_result`、`abandon_result`、`lock_result` | 有（识别实际使用的整帧） |
| `cell_decision` | 识别后的分类/认领/最终评估/动作 | `classification`、`claim`、`evaluation`、`actions`、`fingerprint`、`is_duplicate`、`recognition_seq` | 复用同格识别帧 |
| `cell_uncertain` | 锁定/弃用按钮状态识别不确定，流程跳过该格判定 | `reason`、`abandon_label`、`lock_label`、`recognition_seq` | 复用同格识别帧 |

关键区别：

- **`recognition` 只是识别阶段**：它给出属性、等级、稀有度、锁定/弃用状态与分数，**不做宝藏/养成材料判定**。
- **`cell_decision` 才包含分类、认领、最终评估与动作**。查看器会把同一格最近的 `recognition` 与 `cell_decision` 合并展示，并通过 `recognition_seq` 关联。
- `cell_uncertain` 不是“识别失败”，而是“锁定/弃用按钮状态无法确定”，因此该格不会继续生成 `cell_decision`。
- `recognition.data.attributes[i].roi` 等矩形为逻辑坐标；`frame` 也是逻辑图像；查看器直接在同坐标系叠加。
- `cell_decision.actions` 是 `decide_actions` 的**拟执行结果**（元素含 `type` 与 `log_message`）。安全模式下动作为空（被强制 KEEP）；真实动作模式或 `--allow-cleanup` 下才可能非空。查看器不逐次记录点击是否成功。

`recognition.data` 中的常用字段：

- `essence`：`EssenceData` 的序列化：`stats`、`stat_types`、`levels`、`rarity`、`abandon_label`、`lock_label`。
- `attributes`：每个属性槽一个对象，含 `slot`、`roi`、`stat_id`、`stat_name`、`level`、`score`。
- `level_detection`：等级亮点调试明细；`rows` 每行对应一个属性槽，含 `level`、`active_count`、`row_max`、`threshold`、`search_dx`/`search_dy`、`sample_radius` 与 `points`。每个点含 `nominal`（标称点）、`sampled`（实际最亮采样点）、`search_region`、`brightness`、`active`（亮度是否超过阈值）与 `counted`（是否计入连续亮点等级）。旧 trace 可能没有该字段。
- `rarity_result` / `abandon_result` / `lock_result`：`label`、`score`、`roi`。
- 分数是识别置信度（匹配分数/颜色判定分数），不是“是否正确”的概率；阈值判定由后端术语表解释。

### 4.3 翻页、行对齐与暗带

| kind | 含义 | 关键 data 字段 | 帧 |
| --- | --- | --- | --- |
| `scroll_start` | 开始一次渐进拖动翻页前 | `page`、`drag_start`、`drag_end`、`step`、`max_drag`、`row_height`、`scrollbar_check_pos`、`row_alignment_enabled`、`grid_row_offset`（当前页有效网格偏移） | 有（翻页前） |
| `scroll_end` | `_progressive_drag` 结束 | `raw_distance`、`extra_drag`、`final_distance`、`stopped_early`、`is_last_page`、`row_height`、`step`、`max_drag`（均为指针指令距离；触发停止步已计入） | 无 |
| `scroll_extra_row` | 检测到滚动条到底后、执行额外滚动两行**之前** | `page`、`reason`、`raw_distance`、`extra_drag`（正常为 `2 × row_height`）、`row_height` | 有（额外滚动开始前，惯性等待之后） |
| `scroll_after` | 翻页稳定后、行对齐之前 | `page`、`from_page`、`actual_distance`（指令距离）、`is_last_page`、`stop_requested`、`row_alignment_enabled`、`measured_displacement`、`measurement`、`tail_measurement`（末页测量时才有；末页总是同时测额外段，供整帧失败时补测或整帧有效时的行数校验） | 有（翻页后；末页为回弹稳定后的帧） |
| `gap_detection` | 暗带检测尝试（含失败原因） | `reason`、`row_height`、`expected_gap_centers`、`actual_gap_centers`、`valid_centers`、`offsets`、`median_offset`、`result` | 无 |
| `row_alignment` | 行对齐决策与应用结果 | `row_height`、`offset`、`min_adjust`、`max_adjust`、`adjust`、`applied`、`clamped`、`reason` | 无 |

`gap_detection.reason` 的常见值：

- `ok`：检测成功；`result` 是最终取整后的偏移。
- `no_dark_rows` / `no_valid_spacing`：未找到暗带，或暗带间距与行高不匹配。
- `insufficient_rows`、`invalid_roi`、`screenshot_failed`、`empty_screenshot`：前置条件/截图失败。

`row_alignment.reason` 的常见值：

- `applied`：执行了修正（`adjust` 是计划修正，`applied` 是实际使用的修正；`clamped=true` 表示原始偏移超过 ±45% 行高被截断）。这里描述的是翻页后的物理行对齐，不是页首网格校准的 ±50% 判定。
- `below_min_adjust`：偏移小于忽略阈值，不修正。
- `detection_failed`：暗带检测没有给出偏移。
- `insufficient_grid` / `invalid_row_height`：网格坐标不足或行高非法。
- `disabled_by_setting`：本次关闭了翻页后行对齐。

`first_row_check` 的 `all_duplicate` 为 true 且开启了 `fix_page_flip_overscroll` 时，才会出现 `overscroll_correction` 与 `skip_markers_recheck` 的完整序列。

`scroll_extra_row` 的帧是**原始拖动结束、额外滚动开始前**的画面。要判断“第一段渐进拖动有没有推动画面、是不是靠额外拖动才翻过去”，应比较 `scroll_start`（拖动前）→ `scroll_extra_row`（额外滚动前）→ `scroll_after`（额外滚动后）三帧；只看 `scroll_start` 与 `scroll_after` 无法区分两段拖动各自的贡献。触底时额外滚动两行（`_LAST_PAGE_EXTRA_ROWS = 2`），因为滚动条亮点检测会在滑块真正到轨道底端前几像素触发；只补一行时末页可能还差约 1/3 行，末行会被底部操作栏遮住。额外滚动前的帧现在在正式扫描中也会抓取（不再只在调试模式），用于整页翻出、整帧配准失败或行周期伪匹配时补测/校验额外滚动段位移。

`scroll_end` 的 `raw_distance` / `final_distance` 是指针移动指令（含触发停止的那一步与额外滚动），不是画面实际位移；`scroll_after.actual_distance` 同义。末页实测净位移在 `scroll_after.measured_displacement` 与 `measurement` 中：

- `measurement` 是 `measure_scroll_displacement` 的结果：`valid`、`displacement`（内容上移像素，正数）、`reason`、`support`（支持该位移的高置信条带数）、`peak_score`、`candidate_count`、`expected_min`/`expected_max`、`clusters`（候选位移簇）。`valid=false` 时 `displacement=null`；末页总是抓额外滚动前帧并测 `tail_measurement`（即使整帧 `valid=true`），用于整帧失败时补测与整帧有效时的行数校验。两者给出的滚动行数不一致且位移差超过聚类容差时，`last_page_skip_rows` 记 `measurement_conflict=true`，改用 `tail_estimate`（`calculation=measured_tail`）；一致时保留整帧实测；额外段也失败且整帧无效时才回退指令距离并记 `fallback_reason`。
- 旧 trace 没有这些字段；查看器按旧逻辑显示。`scroll_after` 的目标页此时尚未做暗带校准，网格层在过渡帧上暂时按配置网格绘制。末页实测位移小于整页行高有两种情况：列表末尾按内容底端对齐（如 256px vs 310px，正常终态），或滚动条提前触发后额外滚动不够（如 `171357` 实测 410px、真正触底约 447px，末行被底部操作栏遮住）。两者都会体现在下一事件的 `grid_calibration`（`source=measured_shift`、`expected_offset`）与 `last_page_skip_rows`；后者用 `extra_drag`/`raw_drag` 区分总指令与原始拖动。整页翻出时 `before → after` 两页无重叠，整帧 `measurement` 可能失败（如 `180029`），也可能在重复卡片行上匹配到差整行的伪位移（如 `182315`：整帧 276px、真值 742px）；两种情况下额外段仍可测（191px / 178px），按偏移拼出总位移 753px / 742px、跳过 0 行；详见后端术语表 6.6 与 `tail_estimate`。

## 5. 查看器术语

| 术语 | 含义 |
| --- | --- |
| **事件时间线** | 左侧按钮列表；每个按钮对应一个 `events.jsonl` 事件，可用筛选与翻页跳转 |
| **有效帧 / 最近帧** | 当前事件自身没有 `frame` 时，查看器按规则回退：`cell_click` 优先找同格下一次识别帧；其余事件找最近的前一条带帧事件 |
| **网格层** | 按 `meta.layout` 的 `essence_icon_x_list`/`essence_icon_y_list` 再加上当前事件所属页的有效 `grid_row_offset` 画卡片格子；悬停显示该格到当前事件为止的识别/判定摘要 |
| **角标检测层** | 画最近一次 `skip_marker_scan` 每格的 43×41 搜索窗；命中格高亮；同时叠加整帧实测角标（绿框，网格外为虚线框）；悬停显示锁定/弃用分、阈值、是否跳过，以及实测角标分数、推断卡片中心、最近网格与偏移 |
| **卡片占用层** | 画最近一次 `page_occupancy` 的每格占用：占用格绿色细框，高置信空位红色虚线框，不确定黄色虚线框；悬停显示观测状态、最终是否按占用、白占比、平均亮度与采样 patch |
| **网格诊断条** | 事件标题下方；显示当前页最近一次 `grid_calibration` 的有效 Y 偏移、来源/回退原因；旧 trace 或尚未校准的翻页帧隐藏 |
| **角标诊断条** | 事件标题下方；显示当前页有效网格偏移、实测角标数量、`marker_grid_offset` 残余偏移与错位警告；停在状态切换帧或旧 trace 时隐藏 |
| **疑似未切换** | 连续两次点击的 `cell_decision.fingerprint` 相同（同一页、不同格）；对应 `recognition`/`cell_decision` 在时间线和详情里显示黄色警告。它只是启发式，不等于确认点到空位 |
| **识别区域层** | 画 `recognition` 中的属性/稀有度/锁定/弃用 ROI 框与标签；悬停看分数和区域 |
| **等级亮点层** | 画 `recognition.data.level_detection` 中每个等级亮点的标称点（十字）、搜索窗与采样点（圆点）；悬停显示亮度/阈值/是否计入等级 |
| **跳过标记层** | 画 `page_start`/`skip_markers_recheck` 中扫描前跳过的格子（已锁定/已弃用） |
| **判定层** | 高亮当前选中事件对应的格子，并按 `cell_decision` 的判定结果着色；数据面板给出分类/认领/动作详情 |
| **翻页/对齐层** | 画拖动箭头、滚动条检测点、期望间隙（蓝虚线）、实际暗带（橙实线）与修正箭头；`row_alignment` 会复用前一条 `gap_detection` 的线 |
| **控制台/详情面板** | 右侧区域；显示识别/等级亮点表格、网格校准、卡片占用明细、角标检测分数、实测角标/残余偏移、判定字段与“疑似未切换”警告、翻页/对齐字段、末页净位移测量与候选簇、完整原始 JSON |
| **`?event=<seq>`** | 查看器 URL 参数；直接打开指定 `seq` 的事件，便于分享/复现 |

在 `scroll_extra_row`、`scroll_after`、`overscroll_correction`、`row_alignment` 之后，画面已不再对应页首的角标/跳过/占用检测状态；查看器会隐藏上一状态的角标检测层、跳过标记层、卡片占用层和角标诊断条，避免把旧搜索窗套到已滚动的画面上。网格层仍按当前页已知的有效偏移绘制；`scroll_after` 的目标页此时尚未校准（下一个 `grid_calibration`/`page_start` 才给出），因此该过渡帧暂时按配置网格绘制；旧 trace 没有 `grid_row_offset` 时也是配置网格。

## 6. AI 容易误解的地方

1. **把 `recognition` 当成最终判定**：识别只读字段。宝藏/养成材料/跳过是 `cell_decision` 的 `evaluation.quality`（分类阶段也有 `classification.quality`，但最终以评估链结果为准）。
2. **把“跳过标记”当成分类 `SKIP`**：`page_start.skipped_cells` 是用户预留在卡片上的锁定/弃用角标，扫描器不点击、不识别；`EssenceQuality.SKIP` 是识别后分类得出的质量。两者来源、阶段、含义都不同。
3. **把 `cell_uncertain` 当成识别错误**：它只表示锁定/弃用按钮状态不确定，流程提前跳过。
4. **行/列号差 1**：trace 的 `row`/`col` 是 0 起算，界面口语“第 1 行”是 1 起算。
5. **把 `frame` 当物理分辨率截图**：帧是逻辑坐标（与识别输入一致）；物理到逻辑的比例在 `meta.scale_factor` 与 `meta.logical_size`/`physical_size` 中。
6. **以为 `scroll_after` 已经完成行对齐**：`scroll_after` 是翻页稳定后、`_align_grid_rows_after_drag` 之前的画面；对齐后的状态会在下一个 `page_start` 出现，`row_alignment` 只记数值、不单独存对齐后帧。
7. **把 `gap_detection.result` 当实际修正量**：`result` 是暗带检测给出的原始偏移；还有阈值忽略/±45% 截断，实际修正看 `row_alignment.applied` 与 `adjust`。
8. **以为 `scroll_start` 的 `drag_end` 就是实际滚动量**：`scroll_start` 记录的是目标拖动区间；实际距离、是否提前停止和额外滚动在 `scroll_end`/`scroll_extra_row`/`scroll_after`。
9. **把安全模式当“没扫描”**：安全模式只是不改变物品状态，识别、翻页、对齐与判定照常进行；动作被强制 KEEP。
10. **把 `page` 字段套到所有事件**：`gap_detection`、`row_alignment`、`scroll_end` 等没有页上下文的 `page` 可能为 `null`；查看器用有效帧或上下文估计网格。
11. **把 `seq` 当数组下标**：`seq` 从 1 开始，通常等于事件在文件中的顺序，但直接查数组要用“seq-1”或映射；`?event=` 查的是 `seq`。
12. **把 `row_alignment` 的 `applied` 当绝对方向**：`applied` 的符号表示修正方向（`adjust > 0` 向上拖，`adjust < 0` 向下拖），不是“恒定向上的距离”。
13. **把 `skip_marker_scan.cells[].skipped` 当最终判定**：它是本次角标检测的逐格结果；最终跳过格子以 `page_start.skipped_cells` / `skip_markers_recheck.skipped_cells` 为准。`skipped=false` 只表示继续点击识别，并不表示该格一定干净。
14. **把 `level_detection.points[].active` 当成已计入等级**：`active` 是单点亮暗（亮度是否超过阈值），`counted` 才是“连续亮点并计入等级”。遇到第一个暗点后，后面的点即使亮也不会再计入。
15. **把 `level_detection` 的 `nominal` 当实际采样点**：`nominal` 是布局标称坐标；`sampled` 是搜索窗内找到的最亮采样中心；`search_region` 是标称点周围的搜索范围。
16. **把 `scroll_extra_row` 的帧当额外滚动后**：它的帧是额外滚动**之前**（原始拖动结束、惯性等待之后）；额外滚动后的画面看 `scroll_after` 或下一页 `page_start`。
17. **把 `actual_markers` 与 `cells[].skipped` 混为一谈**：`cells` 是配置搜索窗逐格打分，`actual_markers` 是整帧模板匹配的位置；网格错位时两者会矛盾，这正是诊断目标。`actual_markers[].row=null` 表示角标在配置网格之外（如顶部残留行），不是没检测到角标。
18. **把 `marker_grid_offset` 当成校准偏移本身，或以为校准同时修 X/Y**：正式采用的是 `grid_calibration.offset` / `grid_row_offset`（仅 Y，来自暗带或末页实测锚定，用于点击与角标搜索窗）；`marker_grid_offset` 是相对有效网格的残余偏差，仅供调试对照。x 方向常见 -1/-2px 的列漂移，本轮不校准 X。`scroll_after` 帧的目标页尚未校准，网格层暂时按配置网格绘制。
19. **以为实测角标也参与跳过**：不参与。正式跳过只看 `cells[].skipped` 与最终 `skipped_cells`；实测角标只供调试对照。
20. **把“疑似未切换”当已确认的空位点击**：它只表示连续两次点击的判定指纹相同；也可能两张卡确实属性相同，需要结合画面和点击位置确认。
21. **在 `scroll_extra_row` 之后仍期待旧角标层/跳过层**：这些帧上画面已滚动，查看器会隐藏上一状态的角标、跳过与诊断，只保留配置网格等仍有效的覆盖层。
22. **把 `page_occupancy.available=false` 当成“整页没卡、什么都不点”**：这是保守回退，`occupied_cells` 为全网格、`used_as_occupied=true`，引擎会照常点击；真正的空位截断只发生在 `available=true` 且 `end_of_list=true` 时。
23. **把占用层当识别结果**：`page_occupancy` 只看卡片亮白底板，不做任何基质识别/分类；占用格仍要点击后走识别流程，空位截断依据是行优先前缀，不是固定行数或坐标。
24. **把 `scroll_end.final_distance` / `scroll_after.actual_distance` 当成实际位移**：它们是指针指令距离（触发停止步与额外滚动两行均计入）；触底后游戏 clamp/回弹的部分不会成为净位移。看实际位移用 `scroll_after.measured_displacement` / `tail_measurement` 与 `last_page_skip_rows.measured_displacement`；整帧测量无效或与补测冲突时，先看 `calculation=measured_tail`、`measurement_conflict` 与 `tail_estimate`，再失败才看 `calculation=command_fallback` 与 `fallback_reason`；回退口径会用 `actual_drag - extra_drag` 还原原始拖动距离，不要再按“总指令 − 一行”估算。
25. **把 `measurement.valid=false` 当成扫描失败，或直接等同于 `command_fallback`**：它只是整帧净位移测量不可信，扫描继续；整页翻出时 `no_candidate_in_range` / `low_confidence` 属于预期。新代码会先用额外滚动段实测和两页有效偏移同余关系补出总位移（`calculation=measured_tail`、`fallback=false`；整帧无效时 `fallback_reason` 记录失败原因，行数冲突时 `measurement_conflict=true`、`fallback_reason=null`），只有额外段也无效或页偏移来源不可靠时才回退指令距离（`calculation=command_fallback`、`fallback=true`、`tail_estimate=null`）。
26. **把末页“实测小于整页行高”都当成拖动失败或都当成正常，或把暗带相位绕回负值**：要区分两类。列表末尾按内容底端对齐时，最后一行不必落在行边界（如 256px vs 310px），这是正常终态，`grid_calibration.expected_offset` 可能超过半行（如 +72px），暗带原始相位可能是等价的负值（如 -27）或接近半行的 +73；正式偏移必须采用与行索引连续的代表值。另一类是滚动条亮点检测提前触发、额外滚动不够：末页会真的少滚一段（`171357` 的 410px vs 447px，偏移 +108 vs 触底约 +72，末行 y≈930 vs ≈894），末行被底栏遮住；新代码靠额外拖两行越过余量。判断是否触底看 `grid_calibration.offset` 与末行 y（1080p 约 +72 / y≈894），不要只看“检测到了滚动条到底”。若仍按旧 ±45% 上限或“取最近 0 的相位”，会回退配置网格或错一行，表现为点击落暗带、占用误判整页全满、末行空位漏检。
27. **把末行被底部渐变遮住的角标当成“没有锁定/弃用标记”，或以为只要角标回退就能兜住所有情况**：真正触底后最后一行停在 y≈894 的渐变区，角标下半部被暗色盖住，普通灰度匹配分数会掉到 0.33~0.42；这不是没有角标，`skip_marker_scan.cells[].skipped` / `page_start.skipped_cells` 会走低对比度回退。但若末行还在 y≈930（`171357` 的偏移 +108），角标完全落在底部操作栏下方（搜索窗 y≈966~1007），回退也无能为力——这是没到真正底端，要先靠额外拖两行解决。排查时先看网格偏移/末行 y，再看角标分数；`actual_markers` 整帧定位仍是普通阈值 0.80，可能看不到被渐变压暗的角标，不要据此判断漏跳。
28. **把 `last_page_skip_rows.fallback=false` 当成“整帧 `measurement.valid=true`”**：`fallback` 只表示是否退回指令距离；`calculation=measured_tail` 时整帧 `measurement` 可能是 `valid=false`（整页翻出、两页无重叠），也可能 `valid=true` 但为行周期伪位移（`measurement_conflict=true`），实际采用 `tail_estimate.total_displacement`，由 `tail_measurement`（额外滚动段配准）与两页有效偏移同余关系拼出。`180029` 的 `measurement` 为 `low_confidence`、`tail_measurement=191`、`tail_estimate` 给出 `pre_extra_displacement=562` 与 `total_displacement=753` ⇒ `skip_rows=0`；只看 `measurement` 或只按 `raw_drag=614` 会误判为跳过 1 行、漏掉末页首行。
29. **把整帧 `measurement.valid=true` 当成末页一定按它跳行**：整帧在两页无重叠时仍可能靠重复卡片行纹理得到 support≥3 的伪位移；`182315` 的整帧实测为 276px（候选 121/276/431/586 相差整行），真值 742px，`ceil(276/155)=2` 会跳过 3 行、漏掉末页 row0 的 9 张。此时 `last_page_skip_rows.measurement.valid=true`，但 `measurement_conflict=true`、`calculation=measured_tail`，实际采用 `tail_estimate.total_displacement=742`；必须同时看 `measurement`、`tail_measurement`、`measurement_conflict` 与 `tail_estimate`。

## 7. 代码入口

| 文件 | 作用 |
| --- | --- |
| `capture_scan.py` | 开发期扫描入口：加载设置/账号，构造正式扫描引擎并注入 `TraceRecorder` |
| `trace_recorder.py` | `TraceRecorder`、JSON 序列化、布局元数据提取 |
| `serve.py` | 本地查看器 HTTP 服务（仅回环地址） |
| `viewer/index.html`、`viewer/app.js`、`viewer/styles.css` | 离线查看器 |
| `../../src/endfield_essence_recognizer/core/scanner/debug_trace.py` | 正式扫描侧的可选调试接收器协议（`ScannerDebugSink`） |
| `../../src/endfield_essence_recognizer/core/scanner/engine.py` | 各调试事件的产生点；只在显式传入 `debug_sink` 时工作；网格校准、占用检测接线、实测角标→有效网格映射与偏移汇总也在调试分支 |
| `../../src/endfield_essence_recognizer/core/scanner/page_occupancy.py` | 每页卡片占用检测（白底板占比/平均亮度 → 占用/空位/不确定）与行优先前缀截断/保守回退 |
| `../../src/endfield_essence_recognizer/core/scanner/scroll_measurement.py` | 翻页前后帧的纵向净位移测量（双相位条带模板匹配、置信门与预期区间过滤） |
| `../../src/endfield_essence_recognizer/core/recognition/tasks/skip_marker.py` | 角标模板块、搜索窗定义 `marker_search_window`、逐格打分与整帧定位 `locate_markers` |
| `../../src/endfield_essence_recognizer/core/recognition/tasks/attribute_level.py` | 等级亮点识别；调试模式下通过 `debug_out` 返回采样点/亮度明细 |

## 8. 维护约定

- 新增事件类型或字段时，同步更新本表与查看器；事件字段是开放扩展的，但已发布字段的含义不要静默改变。
- 修改事件采集点前先读本表和后端术语表，确保“识别/判定/跳过/对齐”的口径没有混用。
- 调试器只收集开发期数据，不写用户配置、不进入用户分发包；相关变更仍需保证正式扫描在无调试接收器时行为不变。
- 记录失败不得中断扫描；记录器异常只输出警告，不让扫描流程依赖调试路径成功。
