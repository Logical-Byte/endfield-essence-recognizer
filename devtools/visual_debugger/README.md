# EER 可视化调试器（开发专用）

本目录是基质扫描的开发调试工具，用于定位**误识别、漏识别、翻页偏移与行对齐问题**。

- 只对开发者开放；不进入用户分发包，不随 `uv run eer` 启动。
- 正式代码（`src/`）不导入本目录；用户版从 `src/endfield_essence_recognizer/__main__.py` 打包，不会收集这里。
- 调试事件 / trace 的术语见 [GLOSSARY.md](GLOSSARY.md)；基质领域术语见 [后端术语表](../../src/endfield_essence_recognizer/GLOSSARY.md)。

## 工作方式

1. `capture_scan` 以开发调试模式运行一次真实扫描，把关键节点的截图与结构化事件写入一个 trace 目录。
2. `serve` 启动本地查看器，读取 trace 目录并在浏览器中离线回放；不需要重新打开游戏，也不需要重新运行识别。

采集是**按事件抓帧**，不是录屏：

- 每次识别时，保存识别器实际使用的整帧（逻辑坐标，即程序看到的缩放图）。
- 翻页前、原始拖动结束/额外滚动开始前、翻页稳定后保存画面；行对齐、过冲修正等动作后保存数据，必要时补帧。
- 拖拽过程中的每个鼠标移动默认不保存截图，只记录拖动距离/结果等数值。
- 空闲时不截图。

默认是**安全模式**：本次扫描不会执行锁定/弃用等物品操作（动作被强制为 `KEEP`，并默认关闭冗余清理），只记录过程。要观察真实动作时显式传 `--apply-actions`。

第一版覆盖正式逐页扫描；冗余清理的额外回页/回访流程与热键“单次识别”尚未完整接入（安全模式默认也不会运行冗余清理）。

## 用法

### 1. 运行扫描并记录

在仓库根目录执行：

```powershell
uv run python -m devtools.visual_debugger.capture_scan
```

使用前在游戏中打开“贵重品库 -> 武器基质”，并把列表滚动到最顶部；不要同时运行另一个扫描任务。

常用参数：

| 参数 | 说明 |
| --- | --- |
| `--out DIR` | 指定 trace 输出目录；默认 `logs/debug_traces/scan_<时间>` |
| `--countdown N` | 回车确认后再等待 N 秒开始（默认 5） |
| `--yes` | 不等待回车确认 |
| `--apply-actions` | 按当前配置真实执行锁定/弃用等操作，并保留冗余清理 |
| `--allow-cleanup` | 安全模式下仍执行冗余清理流程（仍不修改物品状态） |
| `--no-row-align` | 本次关闭翻页后行对齐（不写回配置） |
| `--overscroll` | 本次开启重复首行过冲修正（不写回配置） |

扫描期间按 `Ctrl+Shift+Q` 请求停止；鼠标移到屏幕左上角会触发 PyAutoGUI 急停。

默认输出目录位于 `logs/`，该目录已被 `.gitignore` 忽略。每次识别都会保存一张完整 PNG，trace 体积可能较大；不需要后请自行清理。

### 2. 离线查看

```powershell
uv run python -m devtools.visual_debugger.serve "logs/debug_traces/scan_20261220-014317"
```

终端会打印 `http://127.0.0.1:8765/` 之类的地址，用浏览器打开即可。

查看器功能：

- 左侧：时间线，可按事件类型筛选、跳转到某页、用“上一事件/下一事件”或键盘 `←`/`→` 逐帧查看。
- 中间：当前帧画面；可开关图层：网格、卡片占用、角标检测、识别区域、等级亮点、跳过标记、判定、翻页/对齐。
- 悬停：识别框、卡片格子、跳过标记等会显示具体内容/分数/判定。
- 右侧：当前事件详情（识别结果、分类/认领/判定、动作、网格校准、卡片占用、翻页/对齐与净位移测量数据）以及原始 JSON。
- 网格层按当前页有效网格绘制（配置网格 + `grid_row_offset`，来自暗带校准或末页实测锚定）；网格诊断条显示校准偏移、来源或回退原因。
- 卡片占用层：占用格绿色细框、高置信空位红色虚线框、不确定黄色虚线框；悬停可看白占比、平均亮度与最终是否按占用。`page_occupancy` 详情列出占用格数、内容行数、首个空位与逐格明细。
- 角标检测层：显示每格锁定/弃用角标的搜索窗、两类模板分数与命中情况，并叠加整帧模板匹配得到的**实测角标**（绿框；网格外为虚线框）；悬停可看实测角标分数、推断卡片中心、最近有效网格与残余偏移。等级亮点层：显示标称点、搜索窗、实际采样点与亮度/阈值判定。
- 事件标题下方的角标诊断条：显示当前页有效网格偏移、`skip_marker_scan` 的实测角标数量与残余 `marker_grid_offset`；残余偏移达到 8px 时提示“有效网格搜索窗与实测角标错位”。
- 连续两次点击的判定指纹相同（同一页、不同格）时，对应识别/判定事件会在时间线和详情里标出“疑似未切换”并给出上一格事件号；这只是启发式提示，可能是两张卡确实属性相同，也可能是点到了空位、右侧面板仍停留在上一张卡。
- 可用 `?event=<seq>` 直接打开某个事件，例如 `http://127.0.0.1:8765/?event=42`。

### 3. 目录结构

```text
<trace_dir>/
  meta.json          # 引擎、分辨率、缩放、布局几何、设置快照
  events.jsonl       # 按时间追加的事件（每行一个 JSON）
  frames/            # 事件截图（PNG）
    <seq>_<kind>_p<page>_r<row>c<col>.png
```

事件类型、字段与查看器图层的含义见 [GLOSSARY.md](GLOSSARY.md)。

## 文件说明

| 文件 | 作用 |
| --- | --- |
| `capture_scan.py` | 开发期扫描入口：加载设置/账号，构造正式扫描引擎并注入记录器 |
| `trace_recorder.py` | trace 记录器、JSON 序列化与布局元数据提取 |
| `serve.py` | 本地静态/数据服务，只绑定回环地址 |
| `viewer/` | 离线查看器（原生 HTML/CSS/JS，不引入用户端构建依赖） |
| `GLOSSARY.md` | 调试事件、trace 与查看器术语 |

## 开发与验证

相关单元测试：

```powershell
uv run pytest tests/unit/test_visual_debugger_trace.py tests/unit/core/scanner/test_engine.py
```

正式扫描代码只在显式传入 `debug_sink` 时才会执行调试截图/事件写入；没有调试接收器时，相关调用为空操作或只做普通扫描。请保持这一边界：新增事件写入时不要让记录失败影响扫描流程，也不要给用户版增加运行时依赖。

## 已知边界

- 第一版是离线查看，不做游戏画面上的实时叠加，也不重新模拟真实拖拽。
- `row_alignment`、`gap_detection` 等事件本身没有截图，查看器会使用最近的前一张帧展示，并在数据面板中显示对应数值。
- 角标检测与等级亮点的逐格/逐点明细是后加的调试字段：旧 trace 没有 `skip_marker_scan` 或 `recognition.data.level_detection`，对应图层不会显示内容，需要重新录制。旧 trace 也没有 `actual_markers`/`marker_grid_offset`，实测角标和诊断条不会显示，但搜索窗层仍可使用。
- 实测角标是调试专用数据：整帧模板匹配的结果只用于对照，不参与正式跳过判定；`marker_grid_offset` 是相对有效网格的残余偏差。真正调整点击坐标与搜索窗的是 `grid_calibration.offset`（仅 Y，来自暗带校准或末页实测锚定）；X 方向不做校准。
- 末页实测净位移可能小于整页行高，分两类：列表末尾按内容底端对齐（如 256px vs 310px，正常终态），或滚动条亮点检测提前触发、额外滚动不够（如 `171357` 实测 410px、真正触底约 447px，末行被底部操作栏遮住）。新代码触底后额外拖两行（`_LAST_PAGE_EXTRA_ROWS = 2`）越过余量；`grid_calibration.source=measured_shift` 用上一页有效偏移 + 实测净位移推导 `expected_offset`（可超过半行），暗带结果只做同相位确认；`max_offset` 只约束无锚点的暗带判定。判断是否真触底看 `grid_calibration.offset` 与末行 y（1080p 约 +72 / y≈894）。
- 末页最后一行常停在底部渐变中：角标下半部被暗色遮住，普通灰度匹配只有 0.33~0.42，会被低对比度高通回退识别（弃用看灰度/红/饱和度，锁定看灰度/红，回退阈值 0.50）。因此 `skip_marker_scan.marked_count` 可能大于 `actual_markers` 的数量；`actual_markers` 整帧定位仍按普通灰度阈值 0.80，可能看不到被渐变遮住的角标，判断是否漏跳看 `cells[].skipped` / `page_start.skipped_cells`。但回退的前提是末行已到真正触底位置：若末行还在 y≈930，角标完全落在底部操作栏下面（搜索窗 y≈966~1007），任何匹配都救不回来，只能靠额外拖两行解决。
- 卡片占用检测只看亮白底板，不做识别；末尾空位只在行优先前缀规则下截断，低置信/非连续占用会回退为全网格点击。过冲校正后会重新检测，查看器切换事件即可看到最新结果。
- `scroll_end` / `scroll_after.actual_distance` 是指针指令距离（含触发停止步与额外滚动两行），不是画面实际位移；末页看 `scroll_after.measured_displacement` / `tail_measurement` 与 `last_page_skip_rows` 的 `calculation`/`measurement_conflict`/`tail_estimate`/`fallback_reason`。`last_page_skip_rows` 还记录 `extra_drag` 与 `raw_drag`，回退口径按 `actual_drag - extra_drag` 还原原始拖动距离。
- 整页翻出、前后两页无重叠时，整帧 `measurement` 可能失败（`low_confidence`/`no_candidate_in_range`），也可能在重复卡片行上匹配到差整行的伪位移（`182315`：整帧 276px、真值 742px，差 3 行）。末页会同时测额外滚动段：`scroll_after.tail_measurement` 记录额外段实测，`last_page_skip_rows` 用两页有效偏移同余关系拼出总位移；整帧无效或与补测给出的滚动行数冲突（差值超过聚类容差）时采用补测（`calculation=measured_tail`、`tail_estimate`，冲突时 `measurement_conflict=true`），一致时保留整帧实测。例如 `180029` 原始 614 + 额外段 191 → 原始段 562 + 191 = 753 → 跳过 0 行；`182315` 原始 614 + 额外段 178 → 原始段 564 + 178 = 742 → 跳过 0 行（旧逻辑按 276 会跳过 3 行、漏掉末页首行 9 张）。只有额外段也测不到且整帧无效，或页偏移来源不可靠时才回退 `command_fallback`。
- 旧 trace 没有 `expected_offset`/`raw_aligned_offset` 与 `measured_shift` 来源；查看器按旧字段回退显示。`grid_calibration.offset` 超过旧 ±45% 但未超过 ±50% 行高时，新代码直接采用暗带偏移；末页有实测锚点时允许超过半行。
- “疑似未切换”只依据连续两点判定的指纹相同，无法区分“点到空位”和“两张同属性卡”；需要结合点击位置与画面确认。
- 在 `scroll_extra_row`、`scroll_after`、`overscroll_correction`、`row_alignment` 之后，画面已不再对应页首的角标/跳过/占用状态；查看器不会在这些帧上绘制上一状态的角标检测层、跳过标记层、卡片占用层和角标诊断条，避免把旧搜索窗套到新画面上。网格层仍按当前页已知的有效偏移绘制；`scroll_after` 的目标页此时尚未校准，过渡帧按配置网格绘制。
- 动作记录的是 `decide_actions` 的拟执行结果；安全模式下动作为空（被强制为 KEEP）。查看器不逐次记录点击是否成功。
- 冗余清理与热键“单次识别”的完整识别帧追踪属于后续增强。
