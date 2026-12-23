(() => {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const CELL_KINDS = new Set([
    "cell_click",
    "recognition",
    "cell_decision",
    "cell_uncertain",
  ]);
  const SCROLL_KINDS = new Set([
    "scroll_start",
    "scroll_after",
    "scroll_end",
    "scroll_extra_row",
    "row_alignment",
    "gap_detection",
    "first_row_check",
    "overscroll_correction",
    "last_page_skip_rows",
    "skip_markers_recheck",
  ]);
  const SCROLL_OVERLAY_KINDS = new Set([
    "scroll_start",
    "scroll_after",
    "scroll_end",
    "scroll_extra_row",
    "row_alignment",
    "gap_detection",
    "overscroll_correction",
  ]);
  // 这些事件发生时，上一状态（页首角标检测/跳过标记）的画面已经变化：
  // 查看器不应再把旧的搜索窗/实测角标套到当前帧上。
  const VIEW_STATE_BREAK_KINDS = new Set([
    "scroll_extra_row",
    "scroll_after",
    "overscroll_correction",
    "row_alignment",
  ]);
  // 实测角标相对配置网格的偏移达到该像素数时，判定为“错位”并告警。
  // 逐格搜索窗四边只有约 10px 余量，超过 8px 已可能漏掉角标。
  const MARKER_OFFSET_WARN_PX = 8;

  const QUALITY_LABELS = {
    treasure: "宝藏基质",
    trash: "养成材料",
    skip: "跳过",
  };
  const RARITY_LABELS = {
    "5": "无瑕",
    "4": "高纯",
    other: "其他",
  };
  const ACTION_TYPE_LABELS = {
    CLICK_LOCK: "点击锁定/解锁按钮",
    CLICK_ABANDON: "点击弃用按钮",
  };

  const $ = (id) => document.getElementById(id);
  const dom = {
    traceMeta: $("traceMeta"),
    pageJump: $("pageJump"),
    filterSelect: $("filterSelect"),
    prevBtn: $("prevBtn"),
    nextBtn: $("nextBtn"),
    toggleOverlay: $("toggleOverlay"),
    layerGrid: $("layerGrid"),
    layerOccupancy: $("layerOccupancy"),
    layerMarker: $("layerMarker"),
    layerRecognition: $("layerRecognition"),
    layerLevel: $("layerLevel"),
    layerSkip: $("layerSkip"),
    layerDecision: $("layerDecision"),
    layerScroll: $("layerScroll"),
    eventCount: $("eventCount"),
    eventList: $("eventList"),
    eventTitle: $("eventTitle"),
    gridDiagnostic: $("gridDiagnostic"),
    markerDiagnostic: $("markerDiagnostic"),
    stageWrap: $("stageWrap"),
    stage: $("stage"),
    frameImage: $("frameImage"),
    overlay: $("overlay"),
    tooltip: $("tooltip"),
    noFrame: $("noFrame"),
    details: $("details"),
  };

  const state = {
    meta: null,
    events: [],
    selectedIndex: -1,
    filter: "all",
    showOverlay: true,
    layers: {
      grid: true,
      occupancy: true,
      marker: true,
      recognition: true,
      level: true,
      skip: true,
      decision: true,
      scroll: true,
    },
    currentFrameIndex: -1,
    currentFrameSrc: "",
    eventBySeq: new Map(),
    decisionByRecognitionSeq: new Map(),
    staleDecisionBySeq: new Map(),
    staleRecognitionBySeq: new Map(),
    pages: [],
    buttonByIndex: new Map(),
    visibleIndices: [],
  };

  // ---------------------------------------------------------------------------
  // 基础工具
  // ---------------------------------------------------------------------------

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => {
      switch (ch) {
        case "&":
          return "&amp;";
        case "<":
          return "&lt;";
        case ">":
          return "&gt;";
        case '"':
          return "&quot;";
        case "'":
          return "&#39;";
        default:
          return ch;
      }
    });
  }

  function stripMarkup(text) {
    return String(text ?? "").replace(/<[^>]*>/g, "");
  }

  function fmtScore(value) {
    if (typeof value === "number" && Number.isFinite(value)) {
      return value.toFixed(3);
    }
    if (value === null || value === undefined) return "—";
    return String(value);
  }

  function fmtSigned(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    return `${value > 0 ? "+" : ""}${value}`;
  }

  function yesNo(value) {
    if (value === true) return "是";
    if (value === false) return "否";
    return htmlValue(value);
  }

  function htmlValue(value) {
    if (value === null || value === undefined) {
      return '<span class="muted">—</span>';
    }
    if (typeof value === "boolean") return value ? "是" : "否";
    if (Array.isArray(value)) {
      if (!value.length) return '<span class="muted">—</span>';
      return escapeHtml(
        value
          .map((item) =>
            typeof item === "object" ? JSON.stringify(item) : String(item)
          )
          .join("、")
      );
    }
    if (typeof value === "object") {
      return `<span class="code-like">${escapeHtml(JSON.stringify(value))}</span>`;
    }
    return escapeHtml(String(value));
  }

  function fmtPoint(point) {
    if (!point) return "—";
    if (Array.isArray(point) && point.length >= 2) {
      return `(${point[0]}, ${point[1]})`;
    }
    if (typeof point === "object" && "x" in point && "y" in point) {
      return `(${point.x}, ${point.y})`;
    }
    return escapeHtml(JSON.stringify(point));
  }

  function fmtRect(rect) {
    if (!rect) return "—";
    if (typeof rect === "object" && "x0" in rect) {
      return `(${rect.x0}, ${rect.y0})–(${rect.x1}, ${rect.y1})`;
    }
    if (Array.isArray(rect) && rect.length === 2) {
      const p0 = rect[0];
      const p1 = rect[1];
      if (Array.isArray(p0) && Array.isArray(p1)) {
        return `(${p0[0]}, ${p0[1]})–(${p1[0]}, ${p1[1]})`;
      }
    }
    return escapeHtml(JSON.stringify(rect));
  }

  function fmtCenters(values, digits = 1) {
    if (!Array.isArray(values)) return "—";
    if (!values.length) return '<span class="muted">—</span>';
    return escapeHtml(
      values
        .map((value) => {
          if (typeof value === "number" && Number.isFinite(value)) {
            return value.toFixed(digits);
          }
          return String(value);
        })
        .join("、")
    );
  }

  function qualityLabel(quality) {
    if (!quality) return "未知";
    return QUALITY_LABELS[quality] || String(quality);
  }

  function rarityLabel(rarity) {
    if (rarity === null || rarity === undefined) return "未知";
    return RARITY_LABELS[String(rarity)] || String(rarity);
  }

  function actionTypeLabel(type) {
    return ACTION_TYPE_LABELS[type] || String(type ?? "未知动作");
  }

  function sectionTitle(title) {
    return `<div class="section-title">${escapeHtml(title)}</div>`;
  }

  function kvRow(label, valueHtml, codeKey) {
    return `<div class="kv"><div class="key">${escapeHtml(label)}${
      codeKey
        ? `<span class="key-code">${escapeHtml(codeKey)}</span>`
        : ""
    }</div><div class="val">${valueHtml}</div></div>`;
  }

  function kvText(label, value, codeKey) {
    return kvRow(label, htmlValue(value), codeKey);
  }

  function qualityBadge(quality) {
    const normalized = quality || "unknown";
    const cls = ["treasure", "trash", "skip"].includes(normalized)
      ? normalized
      : "unknown";
    return `<span class="badge quality-${cls}">${escapeHtml(
      qualityLabel(normalized)
    )}</span>`;
  }

  function skipBadge(label) {
    const cls = label === "已锁定" ? "kind-lock" : "kind-skip";
    return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
  }

  function sameCell(event, page, row, col) {
    return (
      event &&
      event.page === page &&
      event.cell &&
      event.cell.row === row &&
      event.cell.col === col
    );
  }

  function cellGeometry(layout, row, col, yOffset = 0) {
    const xs = Array.isArray(layout?.essence_icon_x_list)
      ? layout.essence_icon_x_list
      : [];
    const ys = Array.isArray(layout?.essence_icon_y_list)
      ? layout.essence_icon_y_list
      : [];
    if (row < 0 || col < 0 || row >= ys.length || col >= xs.length) {
      return null;
    }
    const x = xs[col];
    const y = ys[row] + yOffset;
    if (typeof x !== "number" || typeof y !== "number") return null;
    const colStep =
      xs.length > 1
        ? Math.abs(xs[1] - xs[0])
        : ys.length > 1
          ? Math.abs(ys[1] - ys[0])
          : 140;
    const rowStep =
      ys.length > 1
        ? Math.abs(ys[1] - ys[0])
        : colStep;
    return { x, y, w: Math.max(20, colStep), h: Math.max(20, rowStep) };
  }

  // ---------------------------------------------------------------------------
  // 索引与事件关系
  // ---------------------------------------------------------------------------

  function buildIndex() {
    state.eventBySeq.clear();
    state.decisionByRecognitionSeq.clear();
    state.staleDecisionBySeq.clear();
    state.staleRecognitionBySeq.clear();
    const pages = new Set();
    let pendingClick = null;
    let pendingDecision = null;
    let previousClick = null;
    let previousDecision = null;
    for (const event of state.events) {
      if (event.seq !== undefined) {
        state.eventBySeq.set(event.seq, event);
      }
      if (
        (event.kind === "cell_decision" || event.kind === "cell_uncertain") &&
        event.data &&
        event.data.recognition_seq !== undefined
      ) {
        state.decisionByRecognitionSeq.set(
          event.data.recognition_seq,
          event
        );
      }
      if (event.kind === "page_start" && typeof event.page === "number") {
        pages.add(event.page);
      }
      // 连续两次点击返回同一指纹：可能是点到空位（右侧面板仍停留在上一张卡），
      // 也可能是两张卡确实属性相同。这里只做启发式标记，最终以画面为准。
      if (event.kind === "cell_click") {
        if (pendingClick) {
          previousClick = pendingClick;
          previousDecision = pendingDecision;
        }
        pendingClick = event;
        pendingDecision = null;
      } else if (event.kind === "cell_decision") {
        pendingDecision = event;
        const fingerprint = event.data?.fingerprint;
        const previousFingerprint = previousDecision?.data?.fingerprint;
        const sameClick =
          pendingClick &&
          previousClick &&
          pendingClick.page === previousClick.page &&
          pendingClick.page === event.page;
        const differentCell =
          pendingClick?.cell &&
          previousClick?.cell &&
          (pendingClick.cell.row !== previousClick.cell.row ||
            pendingClick.cell.col !== previousClick.cell.col);
        if (
          fingerprint &&
          previousFingerprint === fingerprint &&
          sameClick &&
          differentCell
        ) {
          const info = { previous: previousDecision, fingerprint };
          state.staleDecisionBySeq.set(event.seq, info);
          if (event.data?.recognition_seq !== undefined) {
            state.staleRecognitionBySeq.set(
              event.data.recognition_seq,
              info
            );
          }
        }
      }
    }
    state.pages = [...pages].sort((a, b) => a - b);
  }

  function staleInfoForEvent(event) {
    if (!event) return null;
    if (event.kind === "cell_decision") {
      return state.staleDecisionBySeq.get(event.seq) || null;
    }
    if (event.kind === "recognition") {
      return state.staleRecognitionBySeq.get(event.seq) || null;
    }
    return null;
  }

  function isMarkerOffsetMisaligned(offset) {
    if (!offset) return false;
    return (
      Math.abs(offset.x ?? 0) >= MARKER_OFFSET_WARN_PX ||
      Math.abs(offset.y ?? 0) >= MARKER_OFFSET_WARN_PX
    );
  }

  function isScanStateCurrent(scanEvent, uptoSeq) {
    if (!scanEvent) return false;
    for (const event of state.events) {
      if (event.seq <= scanEvent.seq) continue;
      if (event.seq > uptoSeq) break;
      if (VIEW_STATE_BREAK_KINDS.has(event.kind)) return false;
    }
    return true;
  }

  function resolveDisplayFrameIndex(index) {
    const event = state.events[index];
    if (!event) return -1;
    if (event.frame) return index;
    if (event.kind === "cell_click" && event.page !== null && event.cell) {
      for (let i = index + 1; i < state.events.length; i++) {
        const next = state.events[i];
        if (next.page !== null && next.page !== event.page) break;
        if (
          next.kind === "recognition" &&
          next.frame &&
          sameCell(next, event.page, event.cell.row, event.cell.col)
        ) {
          return i;
        }
      }
    }
    for (let i = index - 1; i >= 0; i--) {
      if (state.events[i].frame) return i;
    }
    return -1;
  }

  function resolveRecognition(event) {
    if (!event) return null;
    if (event.kind === "recognition") return event;
    const data = event.data || {};
    if (data.recognition_seq !== undefined) {
      const candidate = state.eventBySeq.get(data.recognition_seq);
      if (candidate && candidate.kind === "recognition") return candidate;
    }
    if (event.page === null || !event.cell) return null;

    if (event.kind === "cell_click") {
      for (let i = event._index + 1; i < state.events.length; i++) {
        const next = state.events[i];
        if (next.page !== null && next.page !== event.page) break;
        if (
          next.kind === "recognition" &&
          sameCell(next, event.page, event.cell.row, event.cell.col)
        ) {
          return next;
        }
      }
    }
    if (event.kind === "cell_decision" || event.kind === "cell_uncertain") {
      for (let i = event._index - 1; i >= 0; i--) {
        const prev = state.events[i];
        if (prev.page !== null && prev.page !== event.page) break;
        if (
          prev.kind === "recognition" &&
          sameCell(prev, event.page, event.cell.row, event.cell.col)
        ) {
          return prev;
        }
      }
    }
    return null;
  }

  function resolveDecision(event, recognition) {
    if (!event) return null;
    if (event.kind === "cell_decision" || event.kind === "cell_uncertain") {
      return event;
    }
    if (!recognition) return null;
    const direct = state.decisionByRecognitionSeq.get(recognition.seq);
    if (direct) return direct;
    for (let i = recognition._index + 1; i < state.events.length; i++) {
      const next = state.events[i];
      if (next.page !== null && next.page !== recognition.page) break;
      if (
        (next.kind === "cell_decision" || next.kind === "cell_uncertain") &&
        sameCell(next, recognition.page, recognition.cell.row, recognition.cell.col)
      ) {
        const seq = next.data && next.data.recognition_seq;
        if (seq === undefined || seq === recognition.seq) return next;
      }
    }
    return null;
  }

  function getCellInfo(page, row, col, uptoSeq) {
    let recognition = null;
    let decision = null;
    for (const event of state.events) {
      if (event.seq > uptoSeq) break;
      if (!sameCell(event, page, row, col)) continue;
      if (event.kind === "recognition") recognition = event;
      if (event.kind === "cell_decision" || event.kind === "cell_uncertain") {
        decision = event;
      }
    }
    return { recognition, decision };
  }

  function getSkipCellsEvent(page, uptoSeq) {
    if (page === null || page === undefined) return null;
    let latest = null;
    for (const event of state.events) {
      if (event.seq > uptoSeq) break;
      if (event.page !== page) continue;
      if (
        event.kind === "page_start" ||
        event.kind === "skip_markers_recheck"
      ) {
        latest = event;
      }
    }
    return latest;
  }

  function getSkipCells(page, uptoSeq) {
    const event = getSkipCellsEvent(page, uptoSeq);
    if (!event || !isScanStateCurrent(event, uptoSeq)) return [];
    return Array.isArray(event?.data?.skipped_cells)
      ? event.data.skipped_cells
      : [];
  }

  function getLatestSkipMarkerScan(page, uptoSeq) {
    if (page === null || page === undefined) return null;
    let latest = null;
    for (const event of state.events) {
      if (event.seq > uptoSeq) break;
      if (event.page !== page) continue;
      if (event.kind === "skip_marker_scan") latest = event;
    }
    return latest;
  }

  function getLatestGridCalibration(page, uptoSeq) {
    if (page === null || page === undefined) return null;
    let latest = null;
    for (const event of state.events) {
      if (event.seq > uptoSeq) break;
      if (event.page !== page) continue;
      if (event.kind === "grid_calibration") latest = event;
    }
    return latest;
  }

  function getLatestPageOccupancy(page, uptoSeq) {
    if (page === null || page === undefined) return null;
    let latest = null;
    for (const event of state.events) {
      if (event.seq > uptoSeq) break;
      if (event.page !== page) continue;
      if (event.kind === "page_occupancy") latest = event;
    }
    return latest;
  }

  // 当前事件对应的有效网格 Y 偏移：取该页最近一次校准/带偏移事件。
  // 旧 trace 没有这些字段时返回 0，保持按配置网格绘制。
  function getGridOffset(page, uptoSeq) {
    if (page === null || page === undefined) return 0;
    let offset = 0;
    for (const event of state.events) {
      if (event.seq > uptoSeq) break;
      if (event.page !== page) continue;
      const value = event.data?.grid_row_offset;
      if (
        typeof value === "number" &&
        (event.kind === "grid_calibration" ||
          event.kind === "page_start" ||
          event.kind === "skip_marker_scan" ||
          event.kind === "skip_markers_recheck" ||
          event.kind === "last_page_skip_rows")
      ) {
        offset = value;
      }
    }
    return offset;
  }

  function findPreviousKind(kind, beforeIndex) {
    for (let i = beforeIndex - 1; i >= 0; i--) {
      if (state.events[i].kind === kind) return state.events[i];
    }
    return null;
  }

  // ---------------------------------------------------------------------------
  // 事件标签与列表
  // ---------------------------------------------------------------------------

  function eventLabel(event) {
    const data = event.data || {};
    const page = event.page ?? "?";
    const cell = event.cell
      ? `R${event.cell.row + 1}C${event.cell.col + 1}`
      : "";
    switch (event.kind) {
      case "scan_start":
        return "扫描开始";
      case "scan_end":
        return `扫描结束（${data.status ?? "unknown"}）`;
      case "page_start":
        return `第 ${page} 页开始`;
      case "grid_calibration": {
        const offset = Number(data.offset) || 0;
        if (data.enabled === false) {
          return `第 ${page} 页 网格校准：已关闭`;
        }
        if (data.source === "config_fallback") {
          return `第 ${page} 页 网格校准失败：回退配置网格`;
        }
        if (data.source === "measured_shift") {
          return `第 ${page} 页 网格校准（实测锚定）：Y ${fmtSigned(offset)}px`;
        }
        return `第 ${page} 页 网格校准：Y ${fmtSigned(offset)}px`;
      }
      case "page_occupancy":
        return `第 ${page} 页 卡片占用${
          data.end_of_list ? "（末尾空位）" : ""
        }`;
      case "skip_marker_scan": {
        const misaligned = isMarkerOffsetMisaligned(
          data.marker_grid_offset
        );
        return `第 ${page} 页 角标检测（命中 ${
          data.marked_count ?? 0
        }${misaligned ? " · 网格错位" : ""}）`;
      }
      case "cell_click":
        return `第 ${page} 页 ${cell} 点击`;
      case "recognition":
        return `第 ${page} 页 ${cell} 识别${
          staleInfoForEvent(event) ? "（疑似未切换）" : ""
        }`;
      case "cell_decision":
        return `第 ${page} 页 ${cell} 判定：${qualityLabel(
          data.evaluation?.quality ?? data.classification?.quality
        )}${staleInfoForEvent(event) ? "（疑似未切换）" : ""}`;
      case "cell_uncertain":
        return `第 ${page} 页 ${cell} 状态不确定`;
      case "scroll_start":
        return `第 ${page} 页 翻页开始`;
      case "scroll_after": {
        const measured = data.measured_displacement;
        const tail = data.tail_measurement;
        const measuredText =
          typeof measured === "number"
            ? `实测 ${measured}px`
            : tail?.valid === true && typeof tail.displacement === "number"
              ? `额外段实测 ${tail.displacement}px`
              : "";
        return `第 ${data.from_page ?? "?"} → ${page} 页 翻页后画面${
          measuredText ? `（${measuredText}）` : ""
        }`;
      }
      case "scroll_end":
        return `翻页结束：指令 ${data.final_distance ?? "?"}px`;
      case "scroll_extra_row":
        return `滚动到底（额外滚动前 ${data.extra_drag ?? "?"}px）`;
      case "row_alignment": {
        const applied = data.applied ?? 0;
        return `行对齐：${data.reason ?? "unknown"}${
          applied ? `（修正 ${applied}px）` : ""
        }`;
      }
      case "gap_detection":
        return `暗带检测：${data.reason ?? "unknown"}`;
      case "first_row_check":
        return `首行重复检查：${
          data.all_duplicate === true ? "全部重复" : "未全部重复"
        }`;
      case "overscroll_correction":
        return `过冲修正：${data.adjust_distance ?? "?"}px`;
      case "last_page_skip_rows": {
        const measured =
          data.calculation === "measured_tail"
            ? `额外段补测 ${data.measured_displacement ?? "?"}px${
                data.measurement_conflict
                  ? `（整帧 ${data.measurement?.displacement ?? "?"}px 冲突）`
                  : ""
              }`
            : typeof data.measured_displacement === "number"
              ? `实测 ${data.measured_displacement}px`
              : "回退指令距离";
        return `末页跳过前 ${data.skip_rows ?? 0} 行（${measured}）`;
      }
      case "skip_markers_recheck":
        return "过冲后重检跳过标记";
      default:
        return event.kind;
    }
  }

  function eventMetaLine(event) {
    const bits = [];
    if (event.ts) {
      const date = new Date(event.ts);
      if (!Number.isNaN(date.getTime())) {
        bits.push(
          date.toLocaleTimeString("zh-CN", {
            hour12: false,
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
          })
        );
      }
    }
    if (event.kind === "page_start") {
      const skipped = event.data?.skipped_cells?.length ?? 0;
      bits.push(`跳过 ${skipped} 格`);
      if (event.data?.is_last_page) bits.push("末页");
      if (event.data?.single_page) bits.push("单页");
      if (event.data?.end_of_list) bits.push("末尾空位");
      if (typeof event.data?.grid_row_offset === "number") {
        bits.push(`网格 Y ${fmtSigned(event.data.grid_row_offset)}px`);
      }
    }
    if (event.kind === "page_occupancy") {
      const total = Array.isArray(event.data?.cells)
        ? event.data.cells.length
        : 0;
      bits.push(
        `占用 ${event.data?.occupied_count ?? 0}/${total} 格${
          event.data?.available === false ? "（回退全点）" : ""
        }`
      );
      if (event.data?.end_of_list) bits.push("末尾空位");
    }
    if (event.kind === "grid_calibration") {
      const raw = event.data?.raw_offset;
      if (typeof raw === "number") bits.push(`原始偏移 ${fmtSigned(raw)}px`);
      if (typeof event.data?.expected_offset === "number") {
        bits.push(`实测锚点 ${fmtSigned(event.data.expected_offset)}px`);
      }
      if (typeof event.data?.raw_aligned_offset === "number") {
        bits.push(`同相位对齐 ${fmtSigned(event.data.raw_aligned_offset)}px`);
      }
      if (event.data?.reason) bits.push(event.data.reason);
    }
    if (
      event.kind === "gap_detection" &&
      Array.isArray(event.data?.actual_gap_centers)
    ) {
      bits.push(`暗带 ${event.data.actual_gap_centers.length} 条`);
    }
    if (event.kind === "row_alignment" && event.data?.reason) {
      bits.push(event.data.reason);
    }
    if (event.kind === "skip_marker_scan") {
      const total = Array.isArray(event.data?.cells)
        ? event.data.cells.length
        : 0;
      bits.push(`命中 ${event.data?.marked_count ?? 0}/${total} 格`);
      if (Array.isArray(event.data?.actual_markers)) {
        bits.push(`实测 ${event.data.actual_markers.length} 个`);
        if (typeof event.data?.grid_row_offset === "number") {
          bits.push(`有效网格 Y ${fmtSigned(event.data.grid_row_offset)}px`);
        }
        const offset = event.data?.marker_grid_offset;
        if (offset) bits.push(`残余偏移 y ${fmtSigned(offset.y)}px`);
      }
    }
    if (event.kind === "scroll_extra_row") {
      bits.push(`原始拖动 ${event.data?.raw_distance ?? "?"}px`);
    }
    if (event.kind === "scroll_after") {
      if (typeof event.data?.measured_displacement === "number") {
        bits.push(`实测位移 ${event.data.measured_displacement}px`);
      }
      if (
        event.data?.tail_measurement?.valid === true &&
        typeof event.data.tail_measurement.displacement === "number"
      ) {
        bits.push(`额外段实测 ${event.data.tail_measurement.displacement}px`);
      }
    }
    if (event.kind === "last_page_skip_rows") {
      if (event.data?.calculation === "measured_tail") {
        bits.push(`额外段补测 ${event.data?.measured_displacement ?? "?"}px`);
        if (event.data?.measurement_conflict) {
          bits.push(
            `整帧实测 ${event.data?.measurement?.displacement ?? "?"}px 行数冲突`
          );
        }
      } else if (event.data?.fallback) {
        bits.push(
          `回退指令距离${event.data?.fallback_reason ? `（${event.data.fallback_reason}）` : ""}`
        );
      } else {
        bits.push(`实测 ${event.data?.measured_displacement ?? "?"}px`);
      }
    }
    const stale = staleInfoForEvent(event);
    if (stale) bits.push(`与事件 #${stale.previous.seq} 指纹相同`);
    return bits.join(" · ");
  }

  function eventCategory(event) {
    if (CELL_KINDS.has(event.kind)) return "cell";
    if (SCROLL_KINDS.has(event.kind)) return "scroll";
    if (event.kind === "skip_marker_scan") return "marker";
    if (event.kind === "page_occupancy") return "page";
    if (event.kind === "scan_end" && event.data?.status === "error") {
      return "error";
    }
    if (
      event.kind === "scan_start" ||
      event.kind === "scan_end" ||
      event.kind === "page_start" ||
      event.kind === "grid_calibration"
    ) {
      return "page";
    }
    return "other";
  }

  function matchesFilter(event, filter) {
    if (filter === "all") return true;
    if (filter === "cells") return CELL_KINDS.has(event.kind);
    if (filter === "scroll") return SCROLL_KINDS.has(event.kind);
    if (filter === "key") return !CELL_KINDS.has(event.kind);
    return true;
  }

  function renderEventList() {
    dom.eventList.innerHTML = "";
    state.buttonByIndex.clear();
    state.visibleIndices = state.events
      .map((_, index) => index)
      .filter((index) =>
        matchesFilter(state.events[index], state.filter)
      );
    if (!state.visibleIndices.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = state.events.length
        ? "当前筛选条件下没有事件"
        : "trace 中没有事件";
      dom.eventList.appendChild(empty);
    }
    for (const index of state.visibleIndices) {
      const event = state.events[index];
      const button = document.createElement("button");
      button.type = "button";
      button.className = "event-item";
      if (staleInfoForEvent(event)) {
        button.classList.add("has-warning");
      }
      button.dataset.index = String(index);
      button.addEventListener("click", () => selectIndex(index));

      const top = document.createElement("div");
      top.className = "item-top";
      const dot = document.createElement("span");
      dot.className = `kind-dot ${eventCategory(event)}`;
      const label = document.createElement("span");
      label.className = "item-label";
      label.textContent = eventLabel(event);
      const seq = document.createElement("span");
      seq.className = "item-seq";
      seq.textContent = `#${event.seq}`;
      top.append(dot, label, seq);

      const meta = document.createElement("div");
      meta.className = "item-meta";
      meta.textContent = eventMetaLine(event);

      button.append(top, meta);
      dom.eventList.appendChild(button);
      state.buttonByIndex.set(index, button);
    }
    dom.eventCount.textContent = `${state.visibleIndices.length} / ${state.events.length}`;
    updateSelectionUi(false);
  }

  function updateSelectionUi(scrollIntoView = true) {
    for (const [index, button] of state.buttonByIndex) {
      button.classList.toggle("selected", index === state.selectedIndex);
    }
    const position = state.visibleIndices.indexOf(state.selectedIndex);
    dom.prevBtn.disabled = position <= 0;
    dom.nextBtn.disabled =
      position < 0 || position >= state.visibleIndices.length - 1;
    if (scrollIntoView) {
      const selectedButton = state.buttonByIndex.get(state.selectedIndex);
      if (selectedButton) {
        selectedButton.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function populatePageJump() {
    dom.pageJump.innerHTML = "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "跳转到页";
    dom.pageJump.appendChild(placeholder);
    for (const page of state.pages) {
      const option = document.createElement("option");
      option.value = String(page);
      option.textContent = `第 ${page} 页`;
      dom.pageJump.appendChild(option);
    }
  }

  function formatMeta(meta) {
    const bits = [];
    if (meta.engine) bits.push(meta.engine);
    if (Array.isArray(meta.logical_size)) {
      bits.push(`逻辑 ${meta.logical_size[0]}×${meta.logical_size[1]}`);
    }
    if (Array.isArray(meta.physical_size)) {
      bits.push(`物理 ${meta.physical_size[0]}×${meta.physical_size[1]}`);
    }
    if (typeof meta.scale_factor === "number") {
      bits.push(`缩放 ${meta.scale_factor.toFixed(3)}`);
    }
    if (meta.apply_actions) bits.push("真实动作");
    else if (meta.safe_mode) bits.push("安全模式（不改物品状态）");
    return bits.join(" · ");
  }

  // ---------------------------------------------------------------------------
  // 选择与画面
  // ---------------------------------------------------------------------------

  function selectIndex(index) {
    if (index < 0 || index >= state.events.length) {
      state.selectedIndex = -1;
      updateSelectionUi();
      renderCurrentEvent();
      return;
    }
    state.selectedIndex = index;
    updateSelectionUi();
    renderCurrentEvent();
  }

  function ensureSelectionVisible() {
    if (!state.events.length) {
      selectIndex(-1);
      return;
    }
    if (!state.visibleIndices.length) {
      state.selectedIndex = -1;
      updateSelectionUi();
      renderCurrentEvent();
      return;
    }
    if (!state.visibleIndices.includes(state.selectedIndex)) {
      selectIndex(state.visibleIndices[0]);
    } else {
      updateSelectionUi();
      renderCurrentEvent();
    }
  }

  function navigate(delta) {
    const visible = state.visibleIndices;
    if (!visible.length) return;
    let position = visible.indexOf(state.selectedIndex);
    if (position < 0) {
      position = delta > 0 ? -1 : visible.length;
    }
    const nextPosition = Math.min(
      visible.length - 1,
      Math.max(0, position + delta)
    );
    selectIndex(visible[nextPosition]);
  }

  function updateMarkerDiagnostic(selected, frameEvent) {
    const element = dom.markerDiagnostic;
    if (!element) return;
    element.hidden = true;
    element.textContent = "";
    element.className = "diagnostic-line";
    if (!selected || !frameEvent) return;
    const page = selected.page ?? frameEvent.page ?? null;
    if (page === null) return;
    const scan = getLatestSkipMarkerScan(page, selected.seq);
    if (!scan || !isScanStateCurrent(scan, selected.seq)) return;
    const actual = Array.isArray(scan.data?.actual_markers)
      ? scan.data.actual_markers
      : null;
    if (actual === null) return;
    const hasGridOffset = typeof scan.data?.grid_row_offset === "number";
    const gridLabel = hasGridOffset ? "有效网格" : "配置网格";
    const gridOffset = hasGridOffset ? scan.data.grid_row_offset : 0;
    const offset = scan.data?.marker_grid_offset;
    if (!offset) {
      element.textContent = `实测角标 ${actual.length} 个 · 未能映射到${gridLabel}`;
      element.hidden = false;
      return;
    }
    const misaligned = isMarkerOffsetMisaligned(offset);
    const gridPart = hasGridOffset
      ? ` · ${gridLabel} Y ${fmtSigned(gridOffset)}px`
      : "";
    element.textContent =
      `实测角标 ${actual.length} 个${gridPart} · 残余偏移 x=${fmtSigned(
        offset.x
      )}px, y=${fmtSigned(offset.y)}px（${offset.samples} 个样本）` +
      (misaligned ? ` · ${gridLabel}搜索窗与实测角标错位` : " · 对齐正常");
    element.className = `diagnostic-line ${misaligned ? "warning" : "ok"}`;
    element.hidden = false;
  }

  function updateGridDiagnostic(selected, frameEvent) {
    const element = dom.gridDiagnostic;
    if (!element) return;
    element.hidden = true;
    element.textContent = "";
    element.className = "diagnostic-line";
    if (!selected) return;
    const page = selected.page ?? frameEvent?.page ?? null;
    if (page === null || page === undefined) return;
    const calibration = getLatestGridCalibration(page, selected.seq);
    if (!calibration) return;
    const data = calibration.data || {};
    const offset = Number(data.offset) || 0;
    if (data.enabled === false) {
      element.textContent = "有效网格：网格校准已关闭，按配置网格执行";
      element.className = "diagnostic-line";
    } else if (data.source === "config_fallback") {
      element.textContent = `有效网格：暗带校准失败（${data.reason ?? "unknown"}），按配置网格执行`;
      element.className = "diagnostic-line warning";
    } else if (data.source === "measured_shift") {
      element.textContent =
        `有效网格：Y 偏移 ${fmtSigned(offset)}px` +
        `（末页实测净位移锚定，触发 ${data.trigger ?? "page_start"}）`;
      element.className = "diagnostic-line ok";
    } else {
      element.textContent =
        `有效网格：Y 偏移 ${fmtSigned(offset)}px` +
        `（暗带校准，触发 ${data.trigger ?? "page_start"}）`;
      element.className = "diagnostic-line ok";
    }
    element.hidden = false;
  }

  function renderCurrentEvent() {
    hideTooltip();
    if (state.selectedIndex < 0 || !state.events[state.selectedIndex]) {
      dom.eventTitle.textContent = "没有事件";
      dom.stage.hidden = true;
      dom.noFrame.hidden = false;
      dom.noFrame.textContent = state.events.length
        ? "当前筛选下没有选中事件"
        : "trace 中没有事件";
      dom.overlay.innerHTML = "";
      dom.details.innerHTML = "";
      state.currentFrameIndex = -1;
      state.currentFrameSrc = "";
      updateGridDiagnostic(null, null);
      updateMarkerDiagnostic(null, null);
      return;
    }

    const event = state.events[state.selectedIndex];
    dom.eventTitle.textContent = `${eventLabel(event)} · #${event.seq}`;

    try {
      dom.details.innerHTML = renderEventDetails(event);
    } catch (error) {
      console.error(error);
      dom.details.innerHTML = `<div class="error-box">渲染事件详情失败：${escapeHtml(
        error.message || error
      )}</div>`;
    }

    const frameIndex = resolveDisplayFrameIndex(state.selectedIndex);
    state.currentFrameIndex = frameIndex;
    if (frameIndex < 0) {
      dom.stage.hidden = true;
      dom.noFrame.hidden = false;
      dom.noFrame.textContent = "这个事件没有可显示的画面";
      dom.overlay.innerHTML = "";
      state.currentFrameSrc = "";
      updateGridDiagnostic(event, null);
      updateMarkerDiagnostic(event, null);
      return;
    }

    const frameEvent = state.events[frameIndex];
    updateGridDiagnostic(event, frameEvent);
    updateMarkerDiagnostic(event, frameEvent);
    const src = `/${frameEvent.frame}`;
    dom.stage.hidden = false;
    dom.noFrame.hidden = true;
    if (state.currentFrameSrc !== src) {
      state.currentFrameSrc = src;
      dom.overlay.innerHTML = "";
      dom.frameImage.src = src;
    }
    if (dom.frameImage.complete && dom.frameImage.naturalWidth > 0) {
      onFrameLoaded();
    }
  }

  function onFrameLoaded() {
    if (!state.meta || state.currentFrameIndex < 0) return;
    const frameEvent = state.events[state.currentFrameIndex];
    if (!frameEvent) return;
    if (state.currentFrameSrc !== `/${frameEvent.frame}`) return;
    const width = dom.frameImage.naturalWidth;
    const height = dom.frameImage.naturalHeight;
    if (!width || !height) return;
    dom.overlay.setAttribute("viewBox", `0 0 ${width} ${height}`);
    renderOverlay();
  }

  function onFrameError() {
    if (state.currentFrameIndex < 0) return;
    dom.stage.hidden = true;
    dom.noFrame.hidden = false;
    dom.noFrame.textContent = "画面加载失败";
    dom.overlay.innerHTML = "";
  }

  // ---------------------------------------------------------------------------
  // 详情渲染
  // ---------------------------------------------------------------------------

  function stalePanelWarningHtml(info) {
    const previous = info?.previous;
    const previousCell = previous?.cell
      ? `第 ${previous.cell.row + 1} 行第 ${previous.cell.col + 1} 列`
      : "上一格";
    return (
      '<div class="warn-box"><b>疑似未选中新卡片</b><br>' +
      `本格与上一格（${escapeHtml(previousCell)}，事件 #${
        previous?.seq ?? "?"
      }）的判定指纹完全相同。` +
      "可能是点击落在空位，右侧面板仍显示上一张卡；也可能两张卡确实属性相同。请结合点击位置与画面确认。</div>"
    );
  }

  function isMarkerMapped(marker) {
    return (
      marker &&
      Number.isInteger(marker.row) &&
      Number.isInteger(marker.col)
    );
  }

  function actualMarkersTable(markers) {
    if (!Array.isArray(markers) || !markers.length) {
      return '<div class="muted">无</div>';
    }
    const rows = markers
      .map((marker) => {
        const mapped = isMarkerMapped(marker);
        const offset = marker.offset;
        return (
          `<tr><td>${skipBadge(marker.label || "标记")}</td>` +
          `<td>${escapeHtml(fmtScore(marker.score))}</td>` +
          `<td>${escapeHtml(fmtPoint(marker.inferred_center))}</td>` +
          `<td>${
            mapped
              ? `R${Number(marker.row) + 1}C${Number(marker.col) + 1}`
              : "网格外"
          }</td>` +
          `<td>${
            mapped && offset
              ? `(${escapeHtml(fmtSigned(offset.x))}, ${escapeHtml(
                  fmtSigned(offset.y)
                )})`
              : "—"
          }</td></tr>`
        );
      })
      .join("");
    return `<table class="data-table"><thead><tr><th>角标</th><th>分数</th><th>推断卡片中心</th><th>最近网格</th><th>偏移</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function markerAlignmentHtml(data) {
    const actual = Array.isArray(data.actual_markers)
      ? data.actual_markers
      : null;
    const hasGridOffset = typeof data.grid_row_offset === "number";
    const gridLabel = hasGridOffset ? "有效网格" : "配置网格";
    const gridOffset = hasGridOffset ? data.grid_row_offset : 0;
    if (!actual) {
      return '<div class="muted">本 trace 未记录实测角标（旧版本采集）；无法校验配置网格与画面是否对齐。</div>';
    }
    const offset = data.marker_grid_offset;
    const mappedCount = actual.filter(isMarkerMapped).length;
    let html = "";
    if (hasGridOffset) {
      html += kvRow(
        "有效网格 Y 偏移",
        `${escapeHtml(fmtSigned(gridOffset))}px <span class="muted">（暗带校准；实测角标按平移后的行坐标映射）</span>`,
        "grid_row_offset"
      );
    }
    html += kvRow(
      "实测角标",
      `${actual.length} 个（可映射到${gridLabel} ${mappedCount} 个）`,
      "actual_marker_count / actual_markers"
    );
    if (offset) {
      html += kvRow(
        `${gridLabel}残余偏移`,
        `x=${escapeHtml(fmtSigned(offset.x))}px，y=${escapeHtml(
          fmtSigned(offset.y)
        )}px` +
          ` <span class="muted">样本 ${escapeHtml(offset.samples)}；x ${escapeHtml(
            offset.x_min
          )}..${escapeHtml(offset.x_max)}，y ${escapeHtml(
            offset.y_min
          )}..${escapeHtml(offset.y_max)}</span>`,
        "marker_grid_offset"
      );
      if (isMarkerOffsetMisaligned(offset)) {
        html +=
          `<div class="warn-box"><b>${gridLabel}与实测角标错位</b><br>搜索窗按${gridLabel}绘制，仍会偏离真实角标；本次 \`cells\` 的命中/漏检结果可能是错位造成的，请以实测角标和画面为准。</div>`;
      } else {
        html +=
          `<div class="muted" style="margin:6px 0">实测角标与${gridLabel}基本对齐。</div>`;
      }
    } else {
      html += kvRow(
        `${gridLabel}残余偏移`,
        `<span class="muted">未找到可映射到${gridLabel}的实测角标</span>`,
        "marker_grid_offset"
      );
    }
    html +=
      `<div class="muted" style="margin:6px 0">偏移按“实测卡片中心 − ${gridLabel}中心”计算：y&gt;0 表示实测更靠下，x&gt;0 表示更靠右。实测角标由整帧模板匹配定位，仅用于调试对照，不参与正式跳过判定；网格外角标（如顶部残留行）只叠加显示，不参与偏移统计。</div>`;
    html += `<details class="nested-details"><summary>实测角标明细（${actual.length} 个）</summary>${actualMarkersTable(
      actual
    )}</details>`;
    return html;
  }

  function renderEventDetails(event) {
    const data = event.data || {};
    const kind = event.kind;
    let html = "";

    if (CELL_KINDS.has(kind)) {
      const recognition = resolveRecognition(event);
      const decision = resolveDecision(event, recognition);
      const stale = staleInfoForEvent(event);
      if (stale) {
        html += stalePanelWarningHtml(stale);
      }
      if (kind === "cell_click") {
        html += sectionTitle("点击");
        html += kvText("页", event.page, "page");
        if (event.cell) {
          html += kvRow(
            "行/列",
            `第 ${event.cell.row + 1} 行 / 第 ${event.cell.col + 1} 列`,
            "cell"
          );
        }
        html += kvText("坐标", { x: data.x, y: data.y }, "x / y");
      }
      if (recognition) {
        html += sectionTitle("识别结果");
        html += recognitionSummaryHtml(recognition.data || {});
      }
      if (decision) {
        html += sectionTitle(
          decision.kind === "cell_uncertain" ? "判定状态" : "判定结果"
        );
        html += decisionSummaryHtml(decision.data || {}, decision.kind);
      } else if (recognition) {
        html += '<div class="muted" style="margin-top:10px">该格尚未产生判定事件。</div>';
      }
      if (!recognition && !decision && kind !== "cell_click") {
        html += '<div class="muted">没有可解析的识别/判定记录。</div>';
      }
    } else if (kind === "page_occupancy") {
      html += sectionTitle("卡片占用检测");
      html += kvText("页号", event.page, "page");
      html += kvText("触发", data.trigger, "trigger");
      html += kvRow("是否可用", yesNo(data.available), "available");
      html += kvRow("检测到末尾空位", yesNo(data.end_of_list), "end_of_list");
      html += kvText("占用格数", data.occupied_count, "occupied_count");
      html += kvText("实际内容行数", data.content_rows, "content_rows");
      html += kvRow(
        "首个高置信空位",
        fmtFirstEmpty(data.first_empty),
        "first_empty"
      );
      html += kvText("结果原因", data.reason, "reason");
      html += kvText("采集时有效网格 Y 偏移", data.grid_row_offset, "grid_row_offset");
      if (Array.isArray(data.warnings) && data.warnings.length) {
        html += `<div class="warn-box">${data.warnings
          .map((warning) => escapeHtml(warning))
          .join("<br>")}</div>`;
      }
      const cells = Array.isArray(data.cells) ? data.cells : [];
      html +=
        '<div class="muted" style="margin:6px 0">占用按每个有效网格中心的小 patch 亮度判定；某行第一个高置信空位之后视为末尾空位。低置信/异常时回退为全部格子，避免漏卡。</div>';
      html += `<details class="nested-details" open><summary>全部 ${cells.length} 格占用明细</summary>${occupancyCellsTable(
        cells
      )}</details>`;
    } else if (kind === "grid_calibration") {
      html += sectionTitle("网格 Y 校准");
      html += kvText("页号", event.page, "page");
      html += kvText("触发", data.trigger, "trigger");
      html += kvRow("是否启用", yesNo(data.enabled), "enabled");
      html += kvText("行高", data.row_height, "row_height");
      html += kvRow(
        "采用的有效 Y 偏移",
        `${escapeHtml(fmtSigned(data.offset ?? 0))}px`,
        "offset"
      );
      html += kvRow(
        "暗带原始偏移",
        typeof data.raw_offset === "number"
          ? `${escapeHtml(fmtSigned(data.raw_offset))}px`
          : "—",
        "raw_offset"
      );
      if (typeof data.expected_offset === "number") {
        html += kvRow(
          "实测锚点偏移",
          `${escapeHtml(fmtSigned(data.expected_offset))}px`,
          "expected_offset"
        );
      }
      if (typeof data.raw_aligned_offset === "number") {
        html += kvRow(
          "暗带同相位对齐",
          `${escapeHtml(fmtSigned(data.raw_aligned_offset))}px`,
          "raw_aligned_offset"
        );
      }
      html += kvText("来源", data.source, "source");
      html += kvText("结果", data.reason, "reason");
      html += kvText("暗带判定上限", data.max_offset, "max_offset");
      html +=
        '<div class="muted" style="margin:6px 0">有效网格 = 配置网格 + 采用偏移；偏移应用于点击、角标搜索窗与实测角标映射。无实测锚点时，暗带检测失败或原始偏移超过 ±50% 行高会回退配置网格；末页有有效实测净位移时，用“上一页有效偏移 + 实测净位移”推导实测锚点（可超过半行），暗带只做同相位确认。</div>';
    } else if (
      kind === "page_start" ||
      kind === "skip_markers_recheck"
    ) {
      html += sectionTitle(
        kind === "page_start" ? "页面" : "过冲后重检跳过标记"
      );
      html += kvText("页号", event.page, "page");
      if (kind === "page_start") {
        if (data.is_last_page !== undefined) {
          html += kvRow("是否末页", yesNo(data.is_last_page), "is_last_page");
        }
        if (data.single_page) {
          html += kvRow("单页模式", "是", "single_page");
        }
      }
      if (typeof data.grid_row_offset === "number") {
        html += kvRow(
          "有效网格 Y 偏移",
          `${escapeHtml(fmtSigned(data.grid_row_offset))}px`,
          "grid_row_offset"
        );
      }
      if (data.end_of_list !== undefined) {
        html += kvRow("末尾空位", yesNo(data.end_of_list), "end_of_list");
      }
      if (data.occupied_count !== undefined) {
        html += kvText("占用格数", data.occupied_count, "occupied_count");
      }
      if (data.reason) {
        html += kvText("原因", data.reason, "reason");
      }
      const skipped = Array.isArray(data.skipped_cells)
        ? data.skipped_cells
        : [];
      html += sectionTitle(`扫描前跳过标记（${skipped.length} 格）`);
      html += skipCellsTable(skipped);
    } else if (kind === "skip_marker_scan") {
      html += sectionTitle("角标检测");
      html += kvText("页号", event.page, "page");
      html += kvText("原因", data.reason, "reason");
      html += kvText("阈值", fmtScore(data.threshold), "threshold");
      html += kvRow(
        "启用类型",
        htmlValue(data.enabled_labels),
        "enabled_labels"
      );
      html += kvRow(
        "可用模板",
        htmlValue(data.usable_labels),
        "usable_labels"
      );
      html += sectionTitle("实测角标 / 网格偏移");
      html += markerAlignmentHtml(data);
      const cells = Array.isArray(data.cells) ? data.cells : [];
      const hits = cells.filter((cell) => cell.skipped === true);
      const gridLabel =
        typeof data.grid_row_offset === "number" ? "有效网格" : "配置网格";
      html += sectionTitle(
        `${gridLabel}搜索窗命中（${hits.length} / ${cells.length} 格）`
      );
      html += markerCellsTable(hits);
      html += `<details class="nested-details"><summary>全部 ${cells.length} 格分数</summary>${markerCellsTable(
        cells
      )}</details>`;
    } else if (kind === "scan_start" || kind === "scan_end") {
      html += sectionTitle("扫描");
      html += kvText("引擎", data.engine, "engine");
      if (kind === "scan_end") {
        html += kvText("状态", data.status, "status");
        if (data.error) {
          html += `<div class="error-box">${escapeHtml(data.error)}</div>`;
        }
      }
    } else if (kind === "scroll_start") {
      html += sectionTitle("翻页开始");
      html += kvText("起始页", event.page, "page");
      html += kvRow(
        "拖动",
        `${fmtPoint(data.drag_start)} → ${fmtPoint(data.drag_end)}`,
        "drag_start / drag_end"
      );
      html += kvText("步长", data.step, "step");
      html += kvText("最大拖动", data.max_drag, "max_drag");
      html += kvText("行高", data.row_height, "row_height");
      html += kvRow(
        "滚动条检测点",
        fmtPoint(data.scrollbar_check_pos),
        "scrollbar_check_pos"
      );
      html += kvRow(
        "行对齐启用",
        yesNo(data.row_alignment_enabled),
        "row_alignment_enabled"
      );
      if (typeof data.grid_row_offset === "number") {
        html += kvRow(
          "有效网格 Y 偏移",
          `${escapeHtml(fmtSigned(data.grid_row_offset))}px`,
          "grid_row_offset"
        );
      }
    } else if (kind === "scroll_end") {
      html += sectionTitle("翻页结束");
      html += kvText("原始拖动距离（指令）", data.raw_distance, "raw_distance");
      html += kvText("额外滚动（指令）", data.extra_drag, "extra_drag");
      html += kvText("最终指令距离", data.final_distance, "final_distance");
      html += kvRow("提前停止", yesNo(data.stopped_early), "stopped_early");
      html += kvRow("是否末页", yesNo(data.is_last_page), "is_last_page");
      html += kvText("行高", data.row_height, "row_height");
      html += kvText("步长", data.step, "step");
      html += kvText("最大拖动", data.max_drag, "max_drag");
    } else if (kind === "scroll_after") {
      html += sectionTitle("翻页后画面");
      html += kvRow(
        "页变化",
        `第 ${data.from_page ?? "?"} 页 → 第 ${event.page ?? "?"} 页`,
        "from_page / page"
      );
      html += kvText("指令距离", data.actual_distance, "actual_distance");
      html += kvRow("是否末页", yesNo(data.is_last_page), "is_last_page");
      html += kvRow(
        "停止请求已置位",
        yesNo(data.stop_requested),
        "stop_requested"
      );
      html += kvRow(
        "行对齐启用",
        yesNo(data.row_alignment_enabled),
        "row_alignment_enabled"
      );
      html += sectionTitle("净位移测量");
      html += scrollMeasurementHtml(data.measurement);
      if (data.tail_measurement) {
        html += sectionTitle("额外滚动段净位移测量");
        html += scrollMeasurementHtml(data.tail_measurement);
        html +=
          '<div class="muted" style="margin:6px 0">末页跳行会校验整帧实测与额外段补测的滚动行数；行数冲突时以补测为准，见 last_page_skip_rows 的 measurement_conflict。</div>';
      }
    } else if (kind === "scroll_extra_row") {
      html += sectionTitle("滚动到底（额外滚动前）");
      html += '<div class="muted" style="margin:6px 0">本事件帧为原始拖动结束、额外滚动开始前的画面；额外滚动后的画面看 scroll_after 或下一页 page_start。</div>';
      html += kvText("原因", data.reason, "reason");
      html += kvText("原始距离", data.raw_distance, "raw_distance");
      html += kvText("额外滚动", data.extra_drag, "extra_drag");
      html += kvText("行高", data.row_height, "row_height");
    } else if (kind === "row_alignment") {
      html += sectionTitle("暗带行对齐");
      html += kvText("行高", data.row_height, "row_height");
      html += kvText("检测偏移", data.offset, "offset");
      html += kvText("忽略阈值下限", data.min_adjust, "min_adjust");
      html += kvText("修正上限", data.max_adjust, "max_adjust");
      html += kvText("计划修正", data.adjust, "adjust");
      html += kvText("实际修正", data.applied, "applied");
      html += kvRow("是否截断", yesNo(data.clamped), "clamped");
      html += kvText("原因", data.reason, "reason");
    } else if (kind === "gap_detection") {
      html += sectionTitle("暗带检测");
      html += kvText("原因", data.reason, "reason");
      html += kvText("行高", data.row_height, "row_height");
      html += kvRow("期望间隙中心", fmtCenters(data.expected_gap_centers), "expected_gap_centers");
      html += kvRow("实际暗带中心", fmtCenters(data.actual_gap_centers), "actual_gap_centers");
      html += kvRow("间距有效的暗带", fmtCenters(data.valid_centers), "valid_centers");
      html += kvRow("偏移列表", fmtCenters(data.offsets), "offsets");
      html += kvText("中位偏移", data.median_offset, "median_offset");
      html += kvText("最终结果", data.result, "result");
    } else if (kind === "first_row_check") {
      html += sectionTitle("翻页后首行重复检查");
      html += kvText("页号", event.page, "page");
      html += kvRow(
        "首行全部重复",
        yesNo(data.all_duplicate),
        "all_duplicate"
      );
      html += kvRow(
        "过冲修正启用",
        yesNo(data.overscroll_correction_enabled),
        "overscroll_correction_enabled"
      );
    } else if (kind === "overscroll_correction") {
      html += sectionTitle("过冲修正");
      html += kvText("页号", event.page, "page");
      html += kvText("原因", data.reason, "reason");
      html += kvText("行高", data.row_height, "row_height");
      html += kvText("修正距离", data.adjust_distance, "adjust_distance");
    } else if (kind === "last_page_skip_rows") {
      html += sectionTitle("末页跳过行");
      html += kvText("页号", event.page, "page");
      html += kvText("总指令距离", data.actual_drag, "actual_drag");
      html += kvText("额外滚动", data.extra_drag, "extra_drag");
      html += kvText("原始拖动距离", data.raw_drag, "raw_drag");
      html += kvText(
        "实测净位移",
        typeof data.measured_displacement === "number"
          ? `${data.measured_displacement}px`
          : null,
        "measured_displacement"
      );
      html += kvText("行高", data.row_height, "row_height");
      html += kvText("总行数", data.total_rows, "total_rows");
      html += kvText("滚动行数", data.scrolled_rows, "scrolled_rows");
      html += kvText("计算跳过行数", data.skip_rows, "skip_rows");
      html += kvText("起始行", data.start_row, "start_row");
      const calculationText =
        data.calculation === "measured_tail"
          ? data.measurement_conflict
            ? "实测净位移（整帧行数冲突，采用额外段补测）"
            : "实测净位移（额外滚动段补测）"
          : data.calculation === "command_fallback" || data.fallback
            ? "指令距离回退"
            : "实测净位移";
      html += kvRow(
        "计算口径",
        calculationText,
        "calculation / fallback"
      );
      if (
        data.measurement_conflict &&
        typeof data.measurement?.displacement === "number" &&
        typeof data.tail_estimate?.total_displacement === "number"
      ) {
        const rowHeight = Number(data.row_height);
        const rowsOf = (value) =>
          rowHeight > 0 ? `${Math.ceil(value / rowHeight)} 行` : "? 行";
        html += kvRow(
          "整帧实测与补测冲突",
          `整帧 ${data.measurement.displacement}px（${rowsOf(
            data.measurement.displacement
          )}）与补测 ${data.tail_estimate.total_displacement}px（${rowsOf(
            data.tail_estimate.total_displacement
          )}）不一致，采用补测值`,
          "measurement_conflict"
        );
      }
      if (data.fallback_reason) {
        html += kvText(
          data.calculation === "measured_tail" ? "整帧实测失败原因" : "回退原因",
          data.fallback_reason,
          "fallback_reason"
        );
      }
      html += scrollMeasurementHtml(data.measurement);
      if (data.tail_measurement) {
        html += sectionTitle(
          data.calculation === "measured_tail"
            ? "额外滚动段净位移测量（用于补测）"
            : "额外滚动段净位移测量（用于校验）"
        );
        html += scrollMeasurementHtml(data.tail_measurement);
      }
      if (data.tail_estimate) {
        html += sectionTitle("额外段补测位移");
        html += kvText(
          "上一页有效偏移",
          data.tail_estimate.previous_offset,
          "tail_estimate.previous_offset"
        );
        html += kvText(
          "本页有效偏移",
          data.tail_estimate.current_offset,
          "tail_estimate.current_offset"
        );
        html += kvText(
          "原始拖动距离",
          data.tail_estimate.raw_drag,
          "tail_estimate.raw_drag"
        );
        html += kvText(
          "原始段位移",
          data.tail_estimate.pre_extra_displacement,
          "tail_estimate.pre_extra_displacement"
        );
        html += kvText(
          "额外段位移",
          data.tail_estimate.tail_displacement,
          "tail_estimate.tail_displacement"
        );
        html += kvText(
          "合计位移",
          data.tail_estimate.total_displacement,
          "tail_estimate.total_displacement"
        );
      }
    } else {
      html += sectionTitle("事件数据");
      html += genericDataHtml(data);
    }

    html += `<details class="raw"><summary>原始事件数据 JSON</summary><pre>${escapeHtml(
      JSON.stringify(data, null, 2)
    )}</pre></details>`;
    return html;
  }

  function skipCellsTable(cells) {
    if (!Array.isArray(cells) || !cells.length) {
      return '<div class="muted">无</div>';
    }
    const rows = cells
      .map(
        (cell) =>
          `<tr><td>第 ${Number(cell.row) + 1} 行</td><td>第 ${
            Number(cell.col) + 1
          } 列</td><td>${skipBadge(cell.label)}</td></tr>`
      )
      .join("");
    return `<table class="data-table"><thead><tr><th>行</th><th>列</th><th>标记</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function fmtFirstEmpty(value) {
    if (Array.isArray(value) && value.length >= 2) {
      return `R${Number(value[0]) + 1}C${Number(value[1]) + 1}`;
    }
    if (
      value &&
      typeof value === "object" &&
      Number.isInteger(value.row) &&
      Number.isInteger(value.col)
    ) {
      return `R${value.row + 1}C${value.col + 1}`;
    }
    return "—";
  }

  function occupancyStateBadge(cell) {
    const labels = {
      occupied: "占用",
      empty: "空位",
      uncertain: "不确定",
    };
    const label = labels[cell.state] || cell.state || "未知";
    const cls = cell.state === "occupied" ? "kind-lock" : "kind-skip";
    const used = cell.used_as_occupied ? "（按占用）" : "";
    return `<span class="badge ${cls}">${escapeHtml(label)}</span>${used}`;
  }

  function occupancyCellsTable(cells) {
    if (!Array.isArray(cells) || !cells.length) {
      return '<div class="muted">无</div>';
    }
    const rows = cells
      .map(
        (cell) =>
          `<tr><td>R${Number(cell.row) + 1}C${Number(cell.col) + 1}</td>` +
          `<td>${occupancyStateBadge(cell)}</td>` +
          `<td>${escapeHtml(
            typeof cell.white_ratio === "number"
              ? cell.white_ratio.toFixed(3)
              : "—"
          )}</td>` +
          `<td>${escapeHtml(
            typeof cell.mean_brightness === "number"
              ? cell.mean_brightness.toFixed(1)
              : "—"
          )}</td>` +
          `<td>${cell.used_as_occupied ? "是" : "否"}</td></tr>`
      )
      .join("");
    return `<table class="data-table"><thead><tr><th>行/列</th><th>观测</th><th>白占比</th><th>平均亮度</th><th>按占用</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function scrollMeasurementHtml(measurement) {
    if (!measurement) {
      return '<div class="muted">本事件未记录净位移测量（旧 trace、非末页或测量未执行）。</div>';
    }
    let html = "";
    html += kvRow("测量有效", yesNo(measurement.valid), "measurement.valid");
    html += kvText(
      "实测净位移",
      typeof measurement.displacement === "number"
        ? `${measurement.displacement}px`
        : null,
      "measurement.displacement"
    );
    html += kvText("原因", measurement.reason, "measurement.reason");
    html += kvText("高置信条带支持", measurement.support, "measurement.support");
    html += kvText(
      "最高相关分",
      fmtScore(measurement.peak_score),
      "measurement.peak_score"
    );
    html += kvText(
      "候选/纹理条带",
      `${measurement.candidate_count ?? "?"} / ${measurement.strip_count ?? "?"}`,
      "measurement.candidate_count / strip_count"
    );
    html += kvRow(
      "预期位移区间",
      `${escapeHtml(measurement.expected_min ?? "?")} .. ${escapeHtml(
        measurement.expected_max ?? "∞"
      )}px`,
      "measurement.expected_min / expected_max"
    );
    const clusters = Array.isArray(measurement.clusters)
      ? measurement.clusters
      : [];
    if (clusters.length) {
      const rows = clusters
        .map(
          (cluster) =>
            `<tr><td>${escapeHtml(cluster.displacement)}px${
              cluster.selected ? "（选中）" : ""
            }</td><td>${escapeHtml(cluster.support)}</td>` +
            `<td>${escapeHtml(fmtScore(cluster.peak_score))}</td>` +
            `<td>${escapeHtml(fmtScore(cluster.total_score))}</td>` +
            `<td>${cluster.in_range ? "是" : "否"}</td></tr>`
        )
        .join("");
      html += `<details class="nested-details"><summary>候选位移簇（${
        clusters.length
      } 个）</summary><table class="data-table"><thead><tr><th>位移</th><th>支持</th><th>最高分</th><th>总分</th><th>区间内</th></tr></thead><tbody>${rows}</tbody></table></details>`;
    }
    return html;
  }

  function markerCellsTable(cells) {
    if (!Array.isArray(cells) || !cells.length) {
      return '<div class="muted">无</div>';
    }
    const rows = cells
      .map(
        (cell) =>
          `<tr><td>R${Number(cell.row) + 1}C${Number(cell.col) + 1}</td>` +
          `<td>${escapeHtml(fmtMarkerScore(cell.lock_score))}</td>` +
          `<td>${escapeHtml(fmtMarkerScore(cell.deprecated_score))}</td>` +
          `<td>${
            cell.skipped === true
              ? skipBadge(cell.label || "已标记")
              : '<span class="muted">—</span>'
          }</td></tr>`
      )
      .join("");
    return `<table class="data-table"><thead><tr><th>格</th><th>锁定分</th><th>弃用分</th><th>结果</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function recognitionSummaryHtml(data) {
    const essence = data.essence || {};
    const attributes = Array.isArray(data.attributes) ? data.attributes : [];
    let html = "";

    const rarityResult = data.rarity_result || {};
    html += kvRow(
      "稀有度",
      `${escapeHtml(
        rarityLabel(rarityResult.label ?? essence.rarity)
      )}${
        rarityResult.score !== undefined
          ? ` <span class="muted">分数 ${escapeHtml(
              fmtScore(rarityResult.score)
            )}</span>`
          : ""
      }`,
      "rarity_result.label / score"
    );

    if (attributes.length) {
      const rows = attributes
        .map((attribute, index) => {
          const slot = attribute.slot ?? index;
          const name = attribute.stat_name || attribute.stat_id || "未识别";
          const id =
            attribute.stat_name && attribute.stat_id
              ? ` <span class="muted">(${escapeHtml(attribute.stat_id)})</span>`
              : "";
          const level =
            attribute.level === null || attribute.level === undefined
              ? "?"
              : `+${attribute.level}`;
          return `<tr><td>${Number(slot) + 1}</td><td>${escapeHtml(
            name
          )}${id}</td><td>${escapeHtml(level)}</td><td>${escapeHtml(
            fmtScore(attribute.score)
          )}</td></tr>`;
        })
        .join("");
      html += `<table class="data-table"><thead><tr><th>槽位</th><th>属性</th><th>等级</th><th>匹配分</th></tr></thead><tbody>${rows}</tbody></table>`;
    } else if (Array.isArray(essence.stats)) {
      html += kvRow(
        "属性 / 等级",
        `${htmlValue(essence.stats)}<br>${htmlValue(essence.levels)}`,
        "essence.stats / levels"
      );
    }

    const abandonResult = data.abandon_result || {};
    html += kvRow(
      "弃用状态",
      `${escapeHtml(
        abandonResult.label ?? essence.abandon_label ?? "—"
      )}${
        abandonResult.score !== undefined
          ? ` <span class="muted">分数 ${escapeHtml(
              fmtScore(abandonResult.score)
            )}</span>`
          : ""
      }`,
      "abandon_result"
    );
    const lockResult = data.lock_result || {};
    html += kvRow(
      "锁定状态",
      `${escapeHtml(lockResult.label ?? essence.lock_label ?? "—")}${
        lockResult.score !== undefined
          ? ` <span class="muted">分数 ${escapeHtml(
              fmtScore(lockResult.score)
            )}</span>`
          : ""
      }`,
      "lock_result"
    );
    if (data.level_detection) {
      html += levelDetectionSummaryHtml(data.level_detection);
    }
    return html;
  }

  function levelDetectionSummaryHtml(levelDetection) {
    const rows = Array.isArray(levelDetection?.rows)
      ? levelDetection.rows
      : [];
    if (!rows.length) return "";
    let html = `<details class="nested-details"><summary>等级亮点检测（${rows.length} 行）</summary>`;
    const summaryRows = rows
      .map((row) => {
        const slot = Number(row.slot ?? 0) + 1;
        return (
          `<tr><td>${slot}</td><td>${
            row.level === null || row.level === undefined
              ? "?"
              : `+${row.level}`
          }</td>` +
          `<td>${escapeHtml(row.active_count ?? "—")}</td>` +
          `<td>${escapeHtml(fmtScore(row.threshold))}</td>` +
          `<td>${escapeHtml(fmtScore(row.row_max))}</td></tr>`
        );
      })
      .join("");
    html += `<table class="data-table"><thead><tr><th>槽位</th><th>等级</th><th>连续亮点</th><th>阈值</th><th>本行最亮</th></tr></thead><tbody>${summaryRows}</tbody></table>`;
    for (const row of rows) {
      const points = Array.isArray(row.points) ? row.points : [];
      if (!points.length) continue;
      const slot = Number(row.slot ?? 0) + 1;
      const pointRows = points
        .map(
          (point, index) =>
            `<tr><td>${index + 1}</td>` +
            `<td>${escapeHtml(fmtPoint(point.nominal))}</td>` +
            `<td>${escapeHtml(fmtPoint(point.sampled))}</td>` +
            `<td>${escapeHtml(fmtScore(point.brightness))}</td>` +
            `<td>${point.active ? "亮" : "暗"}</td>` +
            `<td>${point.counted ? "是" : "否"}</td></tr>`
        )
        .join("");
      html +=
        `<details class="nested-details"><summary>等级槽 ${slot} 采样点（${points.length}）</summary>` +
        `<table class="data-table"><thead><tr><th>#</th><th>标称</th><th>采样</th><th>亮度</th><th>亮暗</th><th>计入</th></tr></thead><tbody>${pointRows}</tbody></table></details>`;
    }
    html += "</details>";
    return html;
  }

  function decisionSummaryHtml(data, kind) {
    if (kind === "cell_uncertain" || (!data.classification && data.reason)) {
      let html = "";
      html += kvText("原因", data.reason, "reason");
      html += kvText("弃用标签", data.abandon_label, "abandon_label");
      html += kvText("锁定标签", data.lock_label, "lock_label");
      return html;
    }

    const classification = data.classification || {};
    const claim = data.claim || {};
    const evaluation = data.evaluation || {};
    const actions = Array.isArray(data.actions) ? data.actions : [];
    const quality = evaluation.quality ?? classification.quality;
    let html = "";
    html += kvRow("判定", qualityBadge(quality), "evaluation.quality");
    html += kvRow(
      "匹配武器",
      htmlValue(classification.matched_weapon_ids),
      "classification.matched_weapon_ids"
    );
    html += kvRow(
      "全部匹配武器",
      htmlValue(classification.all_matched_weapon_ids),
      "classification.all_matched_weapon_ids"
    );
    html += kvRow(
      "所有匹配均被拦截",
      yesNo(classification.all_blocked),
      "classification.all_blocked"
    );
    html += kvRow(
      "含高等级词条",
      yesNo(classification.is_high_level),
      "classification.is_high_level"
    );
    if (classification.high_level_info) {
      html += kvText(
        "高等级信息",
        classification.high_level_info,
        "classification.high_level_info"
      );
    }
    if (classification.custom_treasure_name) {
      html += kvText(
        "自定义宝藏名",
        classification.custom_treasure_name,
        "classification.custom_treasure_name"
      );
    }
    html += kvText("认领武器", claim.accepted_weapon_id, "claim.accepted_weapon_id");
    html += kvText("认领类型", claim.claim_kind, "claim.claim_kind");
    html += kvText("拒绝原因", claim.reject_reason, "claim.reject_reason");
    html += kvText("当前保有量", claim.current_count, "claim.current_count");
    html += kvRow("更新等级", htmlValue(claim.updated_levels), "claim.updated_levels");
    html += kvRow(
      "级联更新",
      htmlValue(claim.cascade_updated),
      "claim.cascade_updated"
    );
    html += kvRow("释放旧等级", htmlValue(claim.released_levels), "claim.released_levels");
    html += kvRow("归属 key", htmlValue(claim.owner_key), "claim.owner_key");
    html += kvRow("分组 key", htmlValue(claim.group_stat_key), "claim.group_stat_key");
    html += kvRow("停止扫描", yesNo(evaluation.stop_scan), "evaluation.stop_scan");
    if (evaluation.log_message) {
      html += kvRow(
        "判定日志",
        escapeHtml(stripMarkup(evaluation.log_message)),
        "evaluation.log_message"
      );
    }
    if (actions.length) {
      const items = actions
        .map(
          (action) =>
            `<li><b>${escapeHtml(
              actionTypeLabel(action.type)
            )}</b>${
              action.log_message
                ? `：${escapeHtml(stripMarkup(action.log_message))}`
                : ""
            }</li>`
        )
        .join("");
      html += kvRow("拟执行动作", `<ul class="actions-list">${items}</ul>`, "actions");
    } else {
      html += kvRow("拟执行动作", "无", "actions");
    }
    if (data.is_duplicate !== undefined) {
      html += kvRow(
        "是否为重复基质",
        yesNo(data.is_duplicate),
        "is_duplicate"
      );
    }
    if (data.fingerprint) {
      html += kvRow("指纹", escapeHtml(data.fingerprint), "fingerprint");
    }
    if (data.recognition_seq !== undefined) {
      html += kvText("关联识别事件", `#${data.recognition_seq}`, "recognition_seq");
    }
    return html;
  }

  function genericDataHtml(data) {
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return `<pre class="code-like">${escapeHtml(
        JSON.stringify(data, null, 2)
      )}</pre>`;
    }
    const entries = Object.entries(data);
    if (!entries.length) return '<div class="muted">无</div>';
    let html = "";
    for (const [key, value] of entries) {
      if (value !== null && typeof value === "object" && !Array.isArray(value)) {
        html += `<details><summary>${escapeHtml(key)}</summary><pre>${escapeHtml(
          JSON.stringify(value, null, 2)
        )}</pre></details>`;
      } else {
        html += kvText(key, value, key);
      }
    }
    return html;
  }

  // ---------------------------------------------------------------------------
  // 叠加层
  // ---------------------------------------------------------------------------

  function svgEl(tag, attrs = {}) {
    const element = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value !== null && value !== undefined) {
        element.setAttribute(key, String(value));
      }
    }
    return element;
  }

  function makeInteractive(element, tooltipHtml) {
    element.classList.add("interactive");
    element.addEventListener("mouseenter", (event) => {
      showTooltip(tooltipHtml, event.clientX, event.clientY);
    });
    element.addEventListener("mousemove", (event) => {
      showTooltip(tooltipHtml, event.clientX, event.clientY);
    });
    element.addEventListener("mouseleave", hideTooltip);
  }

  function showTooltip(html, clientX, clientY) {
    dom.tooltip.innerHTML = html;
    dom.tooltip.hidden = false;
    const rect = dom.tooltip.getBoundingClientRect();
    let x = clientX + 16;
    let y = clientY + 16;
    if (x + rect.width > window.innerWidth - 8) {
      x = clientX - rect.width - 16;
    }
    if (y + rect.height > window.innerHeight - 8) {
      y = clientY - rect.height - 16;
    }
    dom.tooltip.style.left = `${Math.max(8, x)}px`;
    dom.tooltip.style.top = `${Math.max(8, y)}px`;
  }

  function hideTooltip() {
    dom.tooltip.hidden = true;
    dom.tooltip.innerHTML = "";
  }

  function addSvgLabel(text, x, y, small = false, extraClass = "") {
    const label = svgEl("text", {
      x,
      y,
      class: `overlay-label${small ? " small" : ""}${
        extraClass ? ` ${extraClass}` : ""
      }`,
    });
    label.textContent = text;
    dom.overlay.appendChild(label);
    return label;
  }

  function roiToRect(roi) {
    if (!roi) return null;
    if (
      typeof roi === "object" &&
      !Array.isArray(roi) &&
      "x0" in roi &&
      "y0" in roi &&
      "x1" in roi &&
      "y1" in roi
    ) {
      return { x0: roi.x0, y0: roi.y0, x1: roi.x1, y1: roi.y1 };
    }
    if (Array.isArray(roi) && roi.length === 2) {
      const p0 = roi[0];
      const p1 = roi[1];
      const x0 = Array.isArray(p0) ? p0[0] : p0?.x;
      const y0 = Array.isArray(p0) ? p0[1] : p0?.y;
      const x1 = Array.isArray(p1) ? p1[0] : p1?.x;
      const y1 = Array.isArray(p1) ? p1[1] : p1?.y;
      if ([x0, y0, x1, y1].every((value) => typeof value === "number")) {
        return { x0, y0, x1, y1 };
      }
    }
    return null;
  }

  function attributeTooltip(attribute, slot) {
    const statId = attribute.stat_id || "";
    return (
      `<b>属性槽 ${Number(slot) + 1}</b>` +
      `<div class="tip-row">属性：${escapeHtml(
        attribute.stat_name || "未识别"
      )}${statId ? ` <span class="muted">(${escapeHtml(statId)})</span>` : ""}</div>` +
      `<div class="tip-row">等级：${
        attribute.level === null || attribute.level === undefined
          ? "未识别"
          : `+${escapeHtml(attribute.level)}`
      }</div>` +
      `<div class="tip-row">匹配分：${escapeHtml(
        fmtScore(attribute.score)
      )}</div>` +
      `<div class="tip-row muted">ROI：${escapeHtml(fmtRect(attribute.roi))}</div>`
    );
  }

  function resultTooltip(title, result, fallbackLabel) {
    return (
      `<b>${escapeHtml(title)}</b>` +
      `<div class="tip-row">结果：${escapeHtml(
        result?.label ?? fallbackLabel ?? "—"
      )}</div>` +
      `<div class="tip-row">匹配分：${escapeHtml(
        fmtScore(result?.score)
      )}</div>` +
      `<div class="tip-row muted">ROI：${escapeHtml(fmtRect(result?.roi))}</div>`
    );
  }

  function addRoiRect(roi, className, label, tooltipHtml) {
    const rect = roiToRect(roi);
    if (!rect) return;
    let x = rect.x0;
    let y = rect.y0;
    let width = rect.x1 - rect.x0;
    let height = rect.y1 - rect.y0;
    const minSize = 22;
    if (width < minSize) {
      const centerX = x + width / 2;
      x = centerX - minSize / 2;
      width = minSize;
    }
    if (height < minSize) {
      const centerY = y + height / 2;
      y = centerY - minSize / 2;
      height = minSize;
    }
    const element = svgEl("rect", {
      x,
      y,
      width,
      height,
      rx: 4,
      class: `roi ${className}`,
    });
    makeInteractive(element, tooltipHtml);
    dom.overlay.appendChild(element);
    addSvgLabel(label, Math.max(0, x), Math.max(15, y - 6), true);
  }

  function renderOverlay() {
    hideTooltip();
    dom.overlay.innerHTML = "";
    if (
      !state.showOverlay ||
      !state.meta ||
      state.currentFrameIndex < 0 ||
      state.selectedIndex < 0
    ) {
      return;
    }
    const selected = state.events[state.selectedIndex];
    const frameEvent = state.events[state.currentFrameIndex];
    if (!selected || !frameEvent) return;
    const width = dom.frameImage.naturalWidth;
    const height = dom.frameImage.naturalHeight;
    if (!width || !height) return;
    dom.overlay.setAttribute("viewBox", `0 0 ${width} ${height}`);

    const defs = svgEl("defs");
    const marker = svgEl("marker", {
      id: "arrowHead",
      markerWidth: 8,
      markerHeight: 8,
      refX: 6,
      refY: 3,
      orient: "auto",
      markerUnits: "strokeWidth",
    });
    marker.appendChild(
      svgEl("path", { d: "M 0 0 L 7 3 L 0 6 z", fill: "#4da3ff" })
    );
    defs.appendChild(marker);
    dom.overlay.appendChild(defs);

    const layout = state.meta.layout || {};
    const recognition = resolveRecognition(selected);
    const decision = resolveDecision(selected, recognition);
    const page =
      selected.page ?? recognition?.page ?? frameEvent.page ?? null;
    const gridOffset = getGridOffset(page, selected.seq);

    if (state.layers.grid) {
      drawGrid(layout, page, selected.seq, gridOffset);
    }
    if (state.layers.marker) {
      drawMarkerScan(layout, page, selected.seq);
    }
    if (state.layers.skip) {
      drawSkips(layout, page, selected.seq, gridOffset);
    }
    if (state.layers.occupancy) {
      drawPageOccupancy(layout, page, selected.seq, gridOffset);
    }
    if (state.layers.recognition && recognition) {
      drawRecognition(recognition);
    }
    if (state.layers.level && recognition) {
      drawLevelPoints(recognition);
    }
    if (state.layers.decision) {
      drawSelectedCell(
        selected,
        recognition,
        decision,
        layout,
        page,
        selected.seq,
        gridOffset
      );
    }
    if (state.layers.scroll && SCROLL_OVERLAY_KINDS.has(selected.kind)) {
      drawScrollContext(selected, layout, width, height);
    }
  }

  function drawGrid(layout, page, uptoSeq, gridOffset = 0) {
    if (page === null || page === undefined) return;
    const xs = Array.isArray(layout.essence_icon_x_list)
      ? layout.essence_icon_x_list
      : [];
    const ys = Array.isArray(layout.essence_icon_y_list)
      ? layout.essence_icon_y_list
      : [];
    for (let row = 0; row < ys.length; row++) {
      for (let col = 0; col < xs.length; col++) {
        const geometry = cellGeometry(layout, row, col, gridOffset);
        if (!geometry) continue;
        const element = svgEl("rect", {
          x: geometry.x - geometry.w / 2,
          y: geometry.y - geometry.h / 2,
          width: geometry.w,
          height: geometry.h,
          rx: 6,
          class: "grid-cell",
        });
        makeInteractive(
          element,
          cellTooltipHtml(page, row, col, uptoSeq)
        );
        dom.overlay.appendChild(element);
      }
    }
  }

  function drawSkips(layout, page, uptoSeq, gridOffset = 0) {
    if (page === null || page === undefined) return;
    const skipEvent = getSkipCellsEvent(page, uptoSeq);
    if (!skipEvent || !isScanStateCurrent(skipEvent, uptoSeq)) return;
    const skips = Array.isArray(skipEvent.data?.skipped_cells)
      ? skipEvent.data.skipped_cells
      : [];
    for (const skip of skips) {
      const geometry = cellGeometry(layout, skip.row, skip.col, gridOffset);
      if (!geometry) continue;
      const element = svgEl("rect", {
        x: geometry.x - geometry.w / 2,
        y: geometry.y - geometry.h / 2,
        width: geometry.w,
        height: geometry.h,
        rx: 6,
        class: "skip-cell",
      });
      makeInteractive(
        element,
        `<b>扫描前跳过：${escapeHtml(skip.label)}</b>` +
          `<div class="tip-row">命中卡片状态角标，不点击、不进入识别流程。</div>` +
          `<div class="tip-row muted">第 ${Number(skip.row) + 1} 行 / 第 ${
            Number(skip.col) + 1
          } 列</div>`
      );
      dom.overlay.appendChild(element);
      addSvgLabel(
        `跳过:${skip.label}`,
        Math.max(0, geometry.x - geometry.w / 2 + 2),
        Math.max(15, geometry.y - geometry.h / 2 + 16),
        true
      );
    }
  }

  function occupancyCellTooltip(cell, data) {
    const stateLabel = {
      occupied: "占用",
      empty: "空位",
      uncertain: "不确定",
    }[cell.state] || cell.state;
    const patch = roiToRect(cell.window);
    return (
      `<b>第 ${Number(cell.row) + 1} 行第 ${Number(cell.col) + 1} 列 · 卡片占用</b>` +
      `<div class="tip-row">观测：${escapeHtml(stateLabel)} · 最终按占用：${
        cell.used_as_occupied ? "是" : "否"
      }</div>` +
      `<div class="tip-row">白占比：${escapeHtml(
        typeof cell.white_ratio === "number"
          ? cell.white_ratio.toFixed(4)
          : "—"
      )} · 平均亮度：${escapeHtml(
        typeof cell.mean_brightness === "number"
          ? cell.mean_brightness.toFixed(1)
          : "—"
      )}</div>` +
      `<div class="tip-row muted">采样 patch：${escapeHtml(
        fmtRect(cell.window)
      )}${patch ? "" : "（超出画面）"}</div>` +
      `<div class="tip-row muted">判定：${escapeHtml(
        data.reason ?? "—"
      )}${data.end_of_list ? " · 已检测到末尾空位" : ""}</div>`
    );
  }

  function drawPageOccupancy(layout, page, uptoSeq, gridOffset = 0) {
    if (page === null || page === undefined) return;
    const occupancy = getLatestPageOccupancy(page, uptoSeq);
    if (!occupancy || !isScanStateCurrent(occupancy, uptoSeq)) return;
    const cells = Array.isArray(occupancy.data?.cells)
      ? occupancy.data.cells
      : [];
    for (const cell of cells) {
      const geometry = cellGeometry(layout, cell.row, cell.col, gridOffset);
      if (!geometry) continue;
      const state = cell.state || "uncertain";
      const element = svgEl("rect", {
        x: geometry.x - geometry.w / 2,
        y: geometry.y - geometry.h / 2,
        width: geometry.w,
        height: geometry.h,
        rx: 6,
        class: `occupancy-cell occupancy-${state}${
          cell.used_as_occupied ? " occupancy-used" : ""
        }`,
      });
      makeInteractive(element, occupancyCellTooltip(cell, occupancy.data || {}));
      dom.overlay.appendChild(element);
    }
  }

  function fmtMarkerScore(score) {
    if (typeof score !== "number" || !Number.isFinite(score)) return "—";
    if (score < 0) return "越界/无法判断";
    return score.toFixed(3);
  }

  function markerCellTooltip(cell, data) {
    const row = Number(cell.row) + 1;
    const col = Number(cell.col) + 1;
    const result =
      cell.skipped === true
        ? `${skipBadge(cell.label || "已标记")} 跳过（不点击、不识别）`
        : "未跳过（继续点击识别）";
    return (
      `<b>第 ${row} 行 第 ${col} 列 · 角标搜索窗</b>` +
      `<div class="tip-row">窗口：${escapeHtml(fmtRect(cell.window))}</div>` +
      `<div class="tip-row">锁定分：${escapeHtml(
        fmtMarkerScore(cell.lock_score)
      )}</div>` +
      `<div class="tip-row">弃用分：${escapeHtml(
        fmtMarkerScore(cell.deprecated_score)
      )}</div>` +
      `<div class="tip-row">阈值：${escapeHtml(fmtScore(data.threshold))}</div>` +
      `<div class="tip-row">结果：${result}</div>`
    );
  }

  function actualMarkerTooltip(marker) {
    const mapped = isMarkerMapped(marker);
    const offset = marker.offset;
    return (
      `<b>实测角标 · ${skipBadge(marker.label || "标记")}</b>` +
      `<div class="tip-row">整帧模板匹配分数：${escapeHtml(
        fmtScore(marker.score)
      )}</div>` +
      `<div class="tip-row">角标位置：${escapeHtml(
        fmtRect(marker.bbox)
      )}</div>` +
      `<div class="tip-row">推断卡片中心：${escapeHtml(
        fmtPoint(marker.inferred_center)
      )}</div>` +
      (mapped
        ? `<div class="tip-row">最近配置网格：第 ${
            Number(marker.row) + 1
          } 行 / 第 ${Number(marker.col) + 1} 列</div>` +
          `<div class="tip-row">相对配置网格偏移：(${escapeHtml(
            fmtSigned(offset?.x)
          )}, ${escapeHtml(fmtSigned(offset?.y))})</div>`
        : '<div class="tip-row muted">在配置网格之外（不参与偏移统计）</div>')
    );
  }

  function drawMarkerScan(layout, page, uptoSeq) {
    const scan = getLatestSkipMarkerScan(page, uptoSeq);
    if (!scan || !isScanStateCurrent(scan, uptoSeq)) return;
    const cells = Array.isArray(scan.data?.cells) ? scan.data.cells : [];
    for (const cell of cells) {
      const window = roiToRect(cell.window);
      if (!window) continue;
      const hit = cell.skipped === true;
      const element = svgEl("rect", {
        x: window.x0,
        y: window.y0,
        width: Math.max(1, window.x1 - window.x0),
        height: Math.max(1, window.y1 - window.y0),
        rx: 2,
        class: `marker-window${hit ? " marker-hit" : ""}`,
      });
      makeInteractive(element, markerCellTooltip(cell, scan.data || {}));
      dom.overlay.appendChild(element);
    }
    const actualMarkers = Array.isArray(scan.data?.actual_markers)
      ? scan.data.actual_markers
      : [];
    for (const marker of actualMarkers) {
      const box = roiToRect(marker.bbox);
      if (!box) continue;
      const mapped = isMarkerMapped(marker);
      const element = svgEl("rect", {
        x: box.x0,
        y: box.y0,
        width: Math.max(1, box.x1 - box.x0),
        height: Math.max(1, box.y1 - box.y0),
        rx: 2,
        class: `actual-marker${mapped ? "" : " outside-grid"}`,
      });
      makeInteractive(element, actualMarkerTooltip(marker));
      dom.overlay.appendChild(element);
    }
  }

  function levelPointTooltip(point, row, index) {
    const slot = Number(row.slot ?? 0) + 1;
    const nominal = toPoint(point.nominal);
    const sampled = toPoint(point.sampled);
    const shiftText =
      nominal && sampled
        ? ` <span class="muted">偏移 (${sampled.x - nominal.x}, ${
            sampled.y - nominal.y
          })</span>`
        : "";
    return (
      `<b>等级槽 ${slot} · 第 ${index + 1} 个亮点</b>` +
      `<div class="tip-row">标称：${escapeHtml(
        fmtPoint(nominal)
      )} · 采样：${escapeHtml(fmtPoint(sampled))}${shiftText}</div>` +
      `<div class="tip-row">亮度：${escapeHtml(
        fmtScore(point.brightness)
      )} · 阈值：${escapeHtml(
        fmtScore(row.threshold)
      )} · 本行最亮：${escapeHtml(fmtScore(row.row_max))}</div>` +
      `<div class="tip-row">亮暗：${point.active ? "亮色" : "暗色"} · 计入等级：${
        point.counted ? "是" : "否"
      }</div>` +
      `<div class="tip-row muted">搜索窗：${escapeHtml(
        fmtRect(point.search_region)
      )} · 采样半径：${escapeHtml(row.sample_radius ?? "—")}</div>`
    );
  }

  function drawLevelPoints(recognition) {
    const rows = Array.isArray(recognition?.data?.level_detection?.rows)
      ? recognition.data.level_detection.rows
      : [];
    for (const row of rows) {
      const points = Array.isArray(row.points) ? row.points : [];
      for (let index = 0; index < points.length; index++) {
        const point = points[index];
        const tooltip = levelPointTooltip(point, row, index);
        const search = roiToRect(point.search_region);
        if (search) {
          const box = svgEl("rect", {
            x: search.x0,
            y: search.y0,
            width: Math.max(1, search.x1 - search.x0),
            height: Math.max(1, search.y1 - search.y0),
            rx: 1,
            class: `level-search${point.counted ? " active" : ""}`,
          });
          makeInteractive(box, tooltip);
          dom.overlay.appendChild(box);
        }
        const nominal = toPoint(point.nominal);
        if (nominal) {
          dom.overlay.appendChild(
            svgEl("path", {
              d:
                `M ${nominal.x - 6} ${nominal.y} L ${nominal.x + 6} ${nominal.y} ` +
                `M ${nominal.x} ${nominal.y - 6} L ${nominal.x} ${nominal.y + 6}`,
              class: "level-nominal",
            })
          );
        }
        const sampled = toPoint(point.sampled);
        if (sampled) {
          const dot = svgEl("circle", {
            cx: sampled.x,
            cy: sampled.y,
            r: 8,
            class: `level-point ${point.counted ? "active" : "inactive"}`,
          });
          makeInteractive(dot, tooltip);
          dom.overlay.appendChild(dot);
        }
      }
    }
  }

  function drawRecognition(recognition) {
    const data = recognition.data || {};
    const attributes = Array.isArray(data.attributes) ? data.attributes : [];
    for (let index = 0; index < attributes.length; index++) {
      const attribute = attributes[index];
      const slot = attribute.slot ?? index;
      const label = `属性${Number(slot) + 1} ${
        attribute.stat_name || attribute.stat_id || "未识别"
      }${
        attribute.level === null || attribute.level === undefined
          ? ""
          : ` +${attribute.level}`
      }`;
      addRoiRect(
        attribute.roi,
        "roi-attribute",
        label,
        attributeTooltip(attribute, slot)
      );
    }
    const rarity = data.rarity_result;
    if (rarity?.roi) {
      addRoiRect(
        rarity.roi,
        "roi-rarity",
        `稀有度 ${rarityLabel(rarity.label)}`,
        resultTooltip("稀有度识别", rarity)
      );
    }
    const abandon = data.abandon_result;
    if (abandon?.roi) {
      addRoiRect(
        abandon.roi,
        "roi-abandon",
        `弃用 ${abandon.label ?? "?"}`,
        resultTooltip("弃用状态识别", abandon)
      );
    }
    const lock = data.lock_result;
    if (lock?.roi) {
      addRoiRect(
        lock.roi,
        "roi-lock",
        `锁定 ${lock.label ?? "?"}`,
        resultTooltip("锁定状态识别", lock)
      );
    }
  }

  function drawSelectedCell(
    event,
    recognition,
    decision,
    layout,
    page,
    uptoSeq,
    gridOffset = 0
  ) {
    const cell = event.cell || recognition?.cell;
    if (!cell || page === null || page === undefined) return;
    const geometry = cellGeometry(layout, cell.row, cell.col, gridOffset);
    if (!geometry) return;
    const quality =
      decision?.kind === "cell_decision"
        ? decision.data?.evaluation?.quality ??
          decision.data?.classification?.quality
        : null;
    const qualityClass = ["treasure", "trash", "skip"].includes(quality)
      ? ` quality-${quality}`
      : "";
    const element = svgEl("rect", {
      x: geometry.x - geometry.w / 2,
      y: geometry.y - geometry.h / 2,
      width: geometry.w,
      height: geometry.h,
      rx: 6,
      class: `selected-cell${qualityClass}`,
    });
    makeInteractive(
      element,
      cellTooltipHtml(page, cell.row, cell.col, uptoSeq)
    );
    dom.overlay.appendChild(element);
    if (quality) {
      addSvgLabel(
        `判定：${qualityLabel(quality)}`,
        Math.max(0, geometry.x - geometry.w / 2 + 2),
        Math.max(15, geometry.y - geometry.h / 2 + 16),
        true
      );
    }
  }

  function cellTooltipHtml(page, row, col, uptoSeq) {
    const info = getCellInfo(page, row, col, uptoSeq);
    const skip = getSkipCells(page, uptoSeq).find(
      (cell) => cell.row === row && cell.col === col
    );
    let html = `<b>第 ${row + 1} 行 第 ${col + 1} 列</b>`;
    if (skip) {
      html += `<div class="tip-row">${skipBadge(
        skip.label
      )} 扫描前跳过（不点击、不识别）</div>`;
    }
    if (info.recognition) {
      const data = info.recognition.data || {};
      const essence = data.essence || {};
      const attributes = Array.isArray(data.attributes)
        ? data.attributes
        : [];
      const attrText = attributes.length
        ? attributes
            .map(
              (attribute) =>
                `${attribute.stat_name || attribute.stat_id || "未识别"}${
                  attribute.level === null || attribute.level === undefined
                    ? ""
                    : ` +${attribute.level}`
                }`
            )
            .join("、")
        : "未识别";
      html += `<div class="tip-row">稀有度：${escapeHtml(
        rarityLabel(essence.rarity)
      )}</div>`;
      html += `<div class="tip-row">属性：${escapeHtml(attrText)}</div>`;
      html += `<div class="tip-row">锁定：${escapeHtml(
        essence.lock_label ?? "—"
      )} · 弃用：${escapeHtml(essence.abandon_label ?? "—")}</div>`;
    }
    if (info.decision) {
      if (info.decision.kind === "cell_decision") {
        const data = info.decision.data || {};
        const quality =
          data.evaluation?.quality ?? data.classification?.quality;
        const actions = Array.isArray(data.actions) ? data.actions : [];
        html += `<div class="tip-row">判定：${qualityBadge(quality)}</div>`;
        if (data.evaluation?.log_message) {
          html += `<div class="tip-row">${escapeHtml(
            stripMarkup(data.evaluation.log_message)
          )}</div>`;
        }
        if (actions.length) {
          html += `<div class="tip-row muted">动作：${escapeHtml(
            actions.map((action) => actionTypeLabel(action.type)).join("、")
          )}</div>`;
        }
      } else if (info.decision.kind === "cell_uncertain") {
        html += `<div class="tip-row">状态不确定：${escapeHtml(
          info.decision.data?.reason ?? ""
        )}</div>`;
      }
    }
    if (!skip && !info.recognition && !info.decision) {
      html += '<div class="tip-row muted">尚无识别/判定记录</div>';
    }
    return html;
  }

  function drawGapLines(data, layout, width, height) {
    if (!data) return;
    const xs = Array.isArray(layout.essence_icon_x_list)
      ? layout.essence_icon_x_list
      : [];
    let x1 = xs.length ? Math.min(...xs) - 80 : 0;
    let x2 = xs.length ? Math.max(...xs) + 80 : width;
    x1 = Math.max(0, x1);
    x2 = Math.min(width, x2);
    if (x2 <= x1) return;
    const expected = Array.isArray(data.expected_gap_centers)
      ? data.expected_gap_centers
      : [];
    const actual = Array.isArray(data.actual_gap_centers)
      ? data.actual_gap_centers
      : [];
    const yValues = [...expected, ...actual].filter(
      (value) => typeof value === "number"
    );
    if (!yValues.length) return;
    const legendY = Math.max(16, Math.min(...yValues) - 10);
    addSvgLabel("期望间隙", x1 + 4, legendY, true, "gap-expected");
    addSvgLabel("实际暗带", x1 + 110, legendY, true, "gap-actual");
    for (const y of expected) {
      if (typeof y !== "number") continue;
      dom.overlay.appendChild(
        svgEl("line", {
          x1,
          y1: y,
          x2,
          y2: y,
          class: "gap-expected",
        })
      );
    }
    for (const y of actual) {
      if (typeof y !== "number") continue;
      dom.overlay.appendChild(
        svgEl("line", {
          x1,
          y1: y,
          x2,
          y2: y,
          class: "gap-actual",
        })
      );
    }
  }

  function drawDragArrow(start, end, label) {
    const startPoint = toPoint(start);
    const endPoint = toPoint(end);
    if (!startPoint || !endPoint) return;
    dom.overlay.appendChild(
      svgEl("line", {
        x1: startPoint.x,
        y1: startPoint.y,
        x2: endPoint.x,
        y2: endPoint.y,
        class: "scroll-line",
        "marker-end": "url(#arrowHead)",
      })
    );
    dom.overlay.appendChild(
      svgEl("circle", {
        cx: startPoint.x,
        cy: startPoint.y,
        r: 6,
        fill: "#4da3ff",
      })
    );
    addSvgLabel(
      label,
      (startPoint.x + endPoint.x) / 2 + 10,
      (startPoint.y + endPoint.y) / 2 - 8,
      true
    );
  }

  function toPoint(value) {
    if (!value) return null;
    if (Array.isArray(value) && value.length >= 2) {
      return { x: value[0], y: value[1] };
    }
    if (typeof value === "object" && "x" in value && "y" in value) {
      return { x: value.x, y: value.y };
    }
    return null;
  }

  function drawScrollContext(event, layout, width, height) {
    const data = event.data || {};
    let gapData = null;
    if (event.kind === "gap_detection") {
      gapData = data;
    } else if (event.kind === "row_alignment") {
      const previousGap = findPreviousKind("gap_detection", event._index);
      if (previousGap) gapData = previousGap.data;
    }
    if (gapData) {
      drawGapLines(gapData, layout, width, height);
    }

    const dragStartPos = toPoint(layout.DRAG_START_POS);
    if (event.kind === "scroll_start") {
      drawDragArrow(
        data.drag_start,
        data.drag_end,
        "翻页拖动"
      );
      const checkPos = toPoint(data.scrollbar_check_pos);
      if (checkPos) {
        dom.overlay.appendChild(
          svgEl("circle", {
            cx: checkPos.x,
            cy: checkPos.y,
            r: 12,
            class: "scroll-check",
          })
        );
        addSvgLabel("滚动条检测点", checkPos.x + 16, checkPos.y + 4, true);
      }
      return;
    }

    if (event.kind === "scroll_after" || event.kind === "scroll_end") {
      const previousStart = findPreviousKind("scroll_start", event._index);
      if (previousStart) {
        drawDragArrow(
          previousStart.data?.drag_start,
          previousStart.data?.drag_end,
          "本次翻页拖动"
        );
      }
      return;
    }

    if (event.kind === "scroll_extra_row" && dragStartPos) {
      const distance = Number(data.extra_drag) || 0;
      drawDragArrow(
        dragStartPos,
        { x: dragStartPos.x, y: dragStartPos.y - distance },
        `额外滚动 ${distance}px`
      );
      return;
    }

    if (event.kind === "overscroll_correction" && dragStartPos) {
      const distance = Number(data.adjust_distance) || 0;
      drawDragArrow(
        dragStartPos,
        { x: dragStartPos.x, y: dragStartPos.y - distance },
        `过冲修正 ${distance}px`
      );
      return;
    }

    if (event.kind === "row_alignment" && dragStartPos) {
      const distance = Number(data.applied) || 0;
      if (distance && data.reason === "applied") {
        drawDragArrow(
          dragStartPos,
          { x: dragStartPos.x, y: dragStartPos.y - distance },
          `对齐修正 ${distance}px`
        );
      }
    }
  }

  // ---------------------------------------------------------------------------
  // 初始化与事件绑定
  // ---------------------------------------------------------------------------

  function init() {
    dom.frameImage.addEventListener("load", onFrameLoaded);
    dom.frameImage.addEventListener("error", onFrameError);
    dom.prevBtn.addEventListener("click", () => navigate(-1));
    dom.nextBtn.addEventListener("click", () => navigate(1));
    dom.filterSelect.addEventListener("change", () => {
      state.filter = dom.filterSelect.value;
      renderEventList();
      ensureSelectionVisible();
    });
    dom.pageJump.addEventListener("change", () => {
      const value = dom.pageJump.value;
      if (!value) return;
      const page = Number(value);
      dom.filterSelect.value = "all";
      state.filter = "all";
      renderEventList();
      const index = state.events.findIndex(
        (event) => event.kind === "page_start" && event.page === page
      );
      if (index >= 0) selectIndex(index);
    });
    dom.toggleOverlay.addEventListener("change", () => {
      state.showOverlay = dom.toggleOverlay.checked;
      renderOverlay();
    });
    const layerBindings = [
      ["layerGrid", "grid"],
      ["layerOccupancy", "occupancy"],
      ["layerMarker", "marker"],
      ["layerRecognition", "recognition"],
      ["layerLevel", "level"],
      ["layerSkip", "skip"],
      ["layerDecision", "decision"],
      ["layerScroll", "scroll"],
    ];
    for (const [elementId, layerKey] of layerBindings) {
      $(elementId).addEventListener("change", (event) => {
        state.layers[layerKey] = event.target.checked;
        renderOverlay();
      });
    }
    window.addEventListener("keydown", (event) => {
      const target = event.target;
      const tag = target && target.tagName;
      if (
        ["INPUT", "SELECT", "TEXTAREA"].includes(tag) ||
        (target && target.isContentEditable)
      ) {
        return;
      }
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        navigate(-1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        navigate(1);
      }
    });
    loadTrace();
  }

  async function loadTrace() {
    try {
      const metaResponse = await fetch("/api/meta");
      if (!metaResponse.ok) {
        throw new Error(`meta.json 加载失败：${metaResponse.status}`);
      }
      const meta = await metaResponse.json();
      const eventsResponse = await fetch("/api/events");
      if (!eventsResponse.ok) {
        throw new Error(`events.jsonl 加载失败：${eventsResponse.status}`);
      }
      const text = await eventsResponse.text();
      const events = text
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => JSON.parse(line));
      events.sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
      events.forEach((event, index) => {
        event._index = index;
      });
      state.meta = meta;
      state.events = events;
      buildIndex();
      dom.traceMeta.textContent = formatMeta(meta);
      populatePageJump();
      renderEventList();
      const requestedSeq = new URLSearchParams(window.location.search).get(
        "event"
      );
      const requestedIndex =
        requestedSeq === null
          ? -1
          : events.findIndex((event) => String(event.seq) === requestedSeq);
      const firstFrameIndex = events.findIndex((event) => event.frame);
      if (requestedIndex >= 0) {
        selectIndex(requestedIndex);
      } else if (firstFrameIndex >= 0) {
        selectIndex(firstFrameIndex);
      } else if (events.length) {
        selectIndex(0);
      } else {
        selectIndex(-1);
      }
    } catch (error) {
      console.error(error);
      dom.traceMeta.textContent = "加载失败";
      dom.eventTitle.textContent = "无法加载 trace";
      dom.stage.hidden = true;
      dom.noFrame.hidden = false;
      dom.noFrame.textContent = "无法加载 trace";
      dom.details.innerHTML = `<div class="error-box">加载 trace 失败：\n${escapeHtml(
        error.message || error
      )}</div>`;
    }
  }

  init();
})();
