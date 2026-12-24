import itertools
import math
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from endfield_essence_recognizer.core.interfaces import ImageSource, WindowActions
from endfield_essence_recognizer.core.layout.base import (
    Point,
    Region,
    ResolutionProfile,
)
from endfield_essence_recognizer.core.recognition import (
    AbandonStatusLabel,
    LockStatusLabel,
    RarityLabel,
    SkipMarkerLabel,
)
from endfield_essence_recognizer.core.recognition.tasks.skip_marker import (
    _HIGH_THRESHOLD,
    _MARKER_TOP_LEFT_DX,
    _MARKER_TOP_LEFT_DY,
    SkipMarkerDetector,
    marker_search_window,
)
from endfield_essence_recognizer.core.recognition.tasks.ui import UISceneLabel
from endfield_essence_recognizer.core.scanner.action_logic import (
    ActionType,
    decide_actions,
)
from endfield_essence_recognizer.core.scanner.claimer import (
    ClaimContext,
)
from endfield_essence_recognizer.core.scanner.classifier import classify_essence
from endfield_essence_recognizer.core.scanner.context import (
    ScannerContext,
)
from endfield_essence_recognizer.core.scanner.debug_trace import ScannerDebugSink
from endfield_essence_recognizer.core.scanner.evaluate import (
    _group_stat_key,
    _normalize_by_stat_type,
)
from endfield_essence_recognizer.core.scanner.log_builder import build_evaluation_result
from endfield_essence_recognizer.core.scanner.models import (
    ClaimKind,
    EssenceData,
    EssenceQuality,
    EvaluationResult,
)
from endfield_essence_recognizer.core.scanner.page_occupancy import (
    PageOccupancy,
    detect_page_occupancy,
    occupancy_debug_payload,
)
from endfield_essence_recognizer.core.scanner.scroll_measurement import (
    CLUSTER_TOLERANCE_RATIO,
    MIN_CLUSTER_TOLERANCE,
    ScrollDisplacement,
    measure_scroll_displacement,
)
from endfield_essence_recognizer.core.window.adapter import InMemoryImageSource
from endfield_essence_recognizer.core.window.spec import WindowContentKind
from endfield_essence_recognizer.game_data.models.v2 import StatType, WeaponId
from endfield_essence_recognizer.schemas.user_setting import (
    CleanupTriggerMode,
    SameTypeGroupMode,
    UserSetting,
)
from endfield_essence_recognizer.services.user_setting_manager import UserSettingManager
from endfield_essence_recognizer.utils.log import logger

#: 冗余清理回页首手势的拖动距离（像素）。不随分辨率缩放：
#: 过小的拖动可能无法被游戏识别。
_SCROLL_TOP_DRAG_PX = 16

#: 滚动条亮点检测框的水平半宽（逻辑像素）。滚动条亮区宽度经标定约为
#: 6 物理像素，横向留出容差以吸收标定误差（如 2560×1600 实测亮区与
#: 1080p 标定值相差约 3 逻辑像素）；该横向范围位于网格卡片右缘与右侧
#: 面板之间的空档，放宽不会引入额外误报。
_SCROLLBAR_SEARCH_HALF_WIDTH = 4

#: 滚动条亮点检测框的垂直半高（逻辑像素）。纵向放宽会侵入卡片内容区，
#: 故保持 1080p 标定时的紧致范围。
_SCROLLBAR_SEARCH_HALF_HEIGHT = 2

#: 调试可视化里整帧实测角标的搜索范围：在配置网格左右各外扩的像素数，
#: 用于覆盖首/末列以及部分露出的上一行角标。
_ACTUAL_MARKER_SEARCH_MARGIN = 100

#: 实测角标反推的卡片中心与配置网格中心允许的最大偏差（占行高/列距的比例）。
#: 超过半行/半列就无法判断属于哪一格，这类角标只叠加显示、不参与偏移统计。
_ACTUAL_MARKER_MATCH_RATIO = 0.45

#: 末页翻页后等待回弹/惯性稳定的轮询间隔（秒）与最大轮询次数。
_SCROLL_SETTLE_POLL_SECONDS = 0.2
_SCROLL_SETTLE_MAX_ATTEMPTS = 5

#: 相邻两张帧的抽样平均像素差不超过该值即视为画面已稳定。
_SCROLL_STABLE_DIFF_THRESHOLD = 1.5

#: 触底后额外拖动覆盖的行数。滚动条亮点检测框（`SCROLLBAR_CHECK_POS` 及
#: 半高 2）会在滑块真正到达轨道底端前几像素就触发；只多拖一行时，实测净
#: 位移可能仍差约 1/3 行（如 1920×1080 末页只到 410px，真正触底需约 447px），
#: 导致末行卡片下半部与状态角标被底部操作栏遮住。额外拖两行以越过这段余量，
#: 多出的部分由游戏 clamp/回弹吸收，不影响实测口径。
_LAST_PAGE_EXTRA_ROWS = 2

#: 点击基质后的等待按片切分，片间检查停止事件，避免最长 5s 的等待让停止失效。
_CLICK_WAIT_SLICE_SECONDS = 0.1


@dataclass
class _CleanupRecord:
    """冗余清理（实验性）：单枚宝藏基质的物理记录。

    仅记录本轮扫描判定为宝藏的基质；位置使用逻辑索引（页、行、列），
    回访时结合本次会话的 ResolutionProfile 反查点击坐标。
    """

    page: int
    row: int
    col: int
    levels: tuple[int, int, int]
    fingerprint: str
    owner: str
    """最终归属武器 ID（级联可转移）。"""


@dataclass(frozen=True)
class _GridCalibration:
    """单页网格行偏移的校准结果（仅 Y 方向）。

    ``offset`` 是要加到配置网格 Y 坐标上的有效偏移量；``raw_offset`` 是暗带
    检测的原始结果（即使因超限被回退也会保留，供调试排查）。末页有实测净位移
    时，``expected_offset`` 是按“上一页有效偏移 + 实测净位移”推导出的行对齐
    锚点（可超过半行）；``raw_aligned_offset`` 是把暗带结果对齐到该锚点同一
    行相位后的值。``source`` 为 ``dark_bands`` / ``measured_shift`` /
    ``config_fallback`` / ``config``。
    """

    page: int
    trigger: str
    enabled: bool
    row_height: int
    offset: int
    raw_offset: int | None
    source: str
    reason: str
    max_offset: int
    expected_offset: int | None = None
    raw_aligned_offset: int | None = None


def _shift_icon_y_list(icon_y_list: list[int], offset: int) -> list[int]:
    """把配置网格行坐标整体平移为当前页的有效点击坐标。"""
    return [int(icon_y) + offset for icon_y in icon_y_list]


def _expected_grid_offset_after_scroll(
    previous_offset: int,
    displacement: int,
    row_height: int,
) -> int:
    """由上一页有效偏移与实测净位移推导本页行对齐的有效网格偏移。

    翻页后内容整体上移 ``displacement``；为了让本页网格行索引与上一页连续
    （``start_row = total_rows - ceil(displacement / row_height)`` 对应的行
    正好是新的内容行），取满足同余关系的、落在
    ``[previous_offset, previous_offset + row_height)`` 内的代表值。

    该代表值可以超过半行高：例如行高 155、上一页偏移 18、实测位移 200 时，
    期望偏移是 128（而不是等价的 -27），否则网格窗口会错一行、漏掉底部新行。

    Args:
        previous_offset: 上一页实际采用的有效网格 Y 偏移。
        displacement: 翻页前后帧实测的净位移（内容上移像素，正数）。
        row_height: 相邻行中心间距。

    Returns:
        本页期望的有效网格 Y 偏移；行高无效时原样返回 ``previous_offset``。
    """
    if row_height <= 0:
        return previous_offset
    displacement = max(0, int(displacement))
    scrolled_rows = math.ceil(displacement / row_height)
    return previous_offset - displacement + scrolled_rows * row_height


def _estimate_displacement_from_tail(
    previous_offset: int,
    current_offset: int,
    raw_drag: int,
    tail_displacement: int,
    row_height: int,
) -> tuple[int, int] | None:
    """整帧配准失败或与额外段行数冲突时，用额外滚动段实测拼出末页总净位移。

    末页拖动分两段：原始渐进拖动（指令 ``raw_drag``）与触底后的额外滚动
    （指令 ``extra_drag``）。当两页内容几乎没有重叠时，``before → after``
    整帧配准可能失败，也可能在重复卡片行上匹配到差整行的伪位移；但
    “额外滚动开始前 → 稳定后”这一对帧仍有足够的重叠行，可以测得额外段位移
    ``tail_displacement``。原始段结束时的画面位移记为 ``pre_extra``，
    整页位移为 ``pre_extra + tail_displacement``。

    页首网格偏移给出同余关系（内容每上移一行，偏移在模 ``row_height`` 下
    反向变化）::

        current_offset ≡ previous_offset - (pre_extra + tail_displacement)  (mod row_height)

    原始段结束时的内容位移与 ``raw_drag`` 的差（拖动死区/惯性滞后）不足一行，
    因此取 ``(raw_drag - row_height, raw_drag]`` 内唯一的同余解作为 ``pre_extra``。

    Args:
        previous_offset: 翻页前那页的有效网格 Y 偏移。
        current_offset: 末页的有效网格 Y 偏移（来自暗带校准）。
        raw_drag: 额外滚动之前的原始拖动指令距离。
        tail_displacement: 额外滚动段实测净位移（正数）。
        row_height: 行高。

    Returns:
        ``(pre_extra, total)``：原始段位移与整页总位移；无法给出合法解时为
        ``None``，调用方应继续回退到纯指令距离。
    """
    if row_height <= 0 or raw_drag < 0 or tail_displacement < 0:
        return None
    residue = (previous_offset - current_offset - tail_displacement) % row_height
    pre_extra = raw_drag - ((raw_drag - residue) % row_height)
    if pre_extra < 0:
        return None
    return pre_extra, pre_extra + tail_displacement


def check_scene(
    image_source: ImageSource, ctx: ScannerContext, profile: ResolutionProfile
) -> bool:
    width, height = image_source.get_client_size()
    if (width, height) != profile.RESOLUTION:
        # 运行过程中窗口被调整了大小（这应该比较少见）
        logger.debug(
            "Current window size: {}, profile expects: {}",
            (width, height),
            profile.RESOLUTION,
        )
        logger.warning(
            f"当前终末地窗口分辨率为 {width}x{height}，"
            f"与预期的 {profile.RESOLUTION[0]}x{profile.RESOLUTION[1]} 不一致；"
            f"请避免在运行时调整窗口大小。"
        )
        return False

    screenshot = image_source.screenshot(profile.ESSENCE_UI_ROI)
    scene_label, _max_val = ctx.ui_scene_recognizer.recognize_roi_fallback(
        screenshot, fallback_label=UISceneLabel.UNKNOWN
    )
    if scene_label != UISceneLabel.ESSENCE_UI:
        logger.warning(
            '当前界面不是基质界面。请按 "N" 键打开贵重品库后切换到武器基质页面。'
        )
        return False
    return True


def _collect_actual_marker_debug(
    frame: np.ndarray,
    detector: SkipMarkerDetector,
    profile: ResolutionProfile,
    *,
    grid_row_offset: int = 0,
) -> tuple[list[dict[str, object]], dict[str, object] | None]:
    """整帧定位实测角标，映射回有效网格并汇总偏移（仅调试可视化）。

    角标左上角相对卡片中心的实测偏移是固定值；据此反推角标所属的卡片中心，
    再找最近的有效网格行列。有效网格是配置网格按本页校准出的 Y 偏移平移后的
    结果；只有行、列都在容差内的角标才参与偏移统计；顶部残留行等网格外角标
    仍会返回，供查看器叠加显示。

    Args:
        frame: 当前页整帧截图。
        detector: 角标检测器。
        profile: 配置布局（列不变，行按 ``grid_row_offset`` 平移）。
        grid_row_offset: 本页有效网格的 Y 偏移。
    """
    icon_xs = [int(value) for value in profile.essence_icon_x_list]
    icon_ys = _shift_icon_y_list(
        [int(value) for value in profile.essence_icon_y_list], grid_row_offset
    )
    if not icon_xs or not icon_ys:
        return [], None

    frame_height, frame_width = frame.shape[:2]
    search_left = max(0, min(icon_xs) - _ACTUAL_MARKER_SEARCH_MARGIN)
    search_right = min(frame_width, max(icon_xs) + _ACTUAL_MARKER_SEARCH_MARGIN)
    located = detector.locate_markers(
        frame, region=(search_left, 0, search_right, frame_height)
    )

    row_height = icon_ys[1] - icon_ys[0] if len(icon_ys) > 1 else 155
    col_step = icon_xs[1] - icon_xs[0] if len(icon_xs) > 1 else row_height
    row_tolerance = max(1, round(row_height * _ACTUAL_MARKER_MATCH_RATIO))
    col_tolerance = max(1, round(col_step * _ACTUAL_MARKER_MATCH_RATIO))

    actual_markers: list[dict[str, object]] = []
    offsets: list[tuple[int, int]] = []
    for location in located:
        # 角标模板左上角 = 卡片中心 + 实测固定偏移；反推卡片中心。
        center_x = location.x - _MARKER_TOP_LEFT_DX
        center_y = location.y - _MARKER_TOP_LEFT_DY
        nearest_col = min(
            range(len(icon_xs)), key=lambda index: abs(icon_xs[index] - center_x)
        )
        nearest_row = min(
            range(len(icon_ys)), key=lambda index: abs(icon_ys[index] - center_y)
        )
        offset_x = center_x - icon_xs[nearest_col]
        offset_y = center_y - icon_ys[nearest_row]
        in_grid = abs(offset_x) <= col_tolerance and abs(offset_y) <= row_tolerance
        if in_grid:
            offsets.append((offset_x, offset_y))
        actual_markers.append(
            {
                "label": location.label.value,
                "score": round(float(location.score), 4),
                "bbox": {
                    "x0": location.x,
                    "y0": location.y,
                    "x1": location.x + location.width,
                    "y1": location.y + location.height,
                },
                "inferred_center": {"x": center_x, "y": center_y},
                "row": nearest_row if in_grid else None,
                "col": nearest_col if in_grid else None,
                "offset": {"x": offset_x, "y": offset_y} if in_grid else None,
            }
        )

    marker_grid_offset: dict[str, object] | None = None
    if offsets:
        x_values = sorted(offset[0] for offset in offsets)
        y_values = sorted(offset[1] for offset in offsets)
        # 与 row_alignment 一样取上中位数，避免偶数样本时引入 .5 取整歧义。
        marker_grid_offset = {
            "x": x_values[len(x_values) // 2],
            "y": y_values[len(y_values) // 2],
            "samples": len(offsets),
            "x_min": x_values[0],
            "x_max": x_values[-1],
            "y_min": y_values[0],
            "y_max": y_values[-1],
        }
    return actual_markers, marker_grid_offset


def _essence_click_wait_seconds(
    user_setting: UserSetting, window_content_kind: WindowContentKind
) -> float:
    """按当前窗口来源返回点击基质卡片后等待界面加载的秒数。"""
    if window_content_kind is WindowContentKind.BROWSER_VIEWPORT:
        delay_ms = user_setting.scan_click_delay_ms_cloud
    else:
        delay_ms = user_setting.scan_click_delay_ms_windows
    return delay_ms / 1000.0


def _wait_essence_click_delay(
    window_actions: WindowActions,
    seconds: float,
    stop_event: threading.Event,
) -> bool:
    """等待点击基质后的界面刷新，并在分片之间响应停止事件。

    Returns:
        True 表示等待完成且未收到停止请求；False 表示等待期间收到停止请求。
    """
    remaining = seconds
    while remaining > 1e-9:
        if stop_event.is_set():
            return False
        slice_seconds = min(remaining, _CLICK_WAIT_SLICE_SECONDS)
        window_actions.wait(slice_seconds)
        remaining = max(0.0, remaining - slice_seconds)
    return not stop_event.is_set()


def detect_skipped_cells(
    image_source: ImageSource,
    ctx: ScannerContext,
    profile: ResolutionProfile,
    user_setting: UserSetting,
    *,
    debug_emit: Callable[[str, dict[str, object], object | None], None] | None = None,
    page: int | None = None,
    reason: str = "page_start",
    grid_row_offset: int = 0,
) -> dict[tuple[int, int], SkipMarkerLabel]:
    """整页扫描前检测哪些格子要跳过，以及跳过的原因（0 起算的 ``(row, col)``）。

    用户已处理过的卡片会在未点开时带有状态角标：锁定（= 保留）或弃用
    （= 作为养成材料）。两者渲染在卡片的同一位置，可以整页截图后一次性识别，
    从而跳过这些格子的"点击 → 整屏识别"流程。

    锁定与弃用分别由 ``user_setting.skip_locked_essence`` /
    ``skip_deprecated_essence`` 控制，两个开关都关闭时不截图、不检测。

    检测不确定的格子（分数处于模糊区间、区域越界、模板未加载）一律按未标记
    处理，由调用方回退到点击后识别 —— 即本函数只可能少跳过，不会错跳过。

    Args:
        image_source: 截图来源。
        ctx: 扫描上下文（使用其中的 ``skip_marker_detector``）。
        profile: 当前分辨率布局。
        user_setting: 用户设置（skip_locked_essence / skip_deprecated_essence）。
        debug_emit: 仅开发调试使用；传入时会额外发出 ``skip_marker_scan`` 事件，
            包含每格的搜索窗、两种模板分数与是否跳过，以及整帧实测角标和
            它们相对配置网格的偏移。
        page: 调试事件使用的页号。
        reason: 本次检测的触发原因（``page_start`` / ``overscroll_correction``）。
        grid_row_offset: 本页有效网格相对配置网格的 Y 偏移（来自暗带校准）；
            搜索窗、整帧实测角标映射和 ``find_marked_cells`` 都使用平移后的行坐标。
    """
    enabled_labels: set[SkipMarkerLabel] = set()
    if user_setting.skip_locked_essence:
        enabled_labels.add(SkipMarkerLabel.LOCKED)
    if user_setting.skip_deprecated_essence:
        enabled_labels.add(SkipMarkerLabel.DEPRECATED)
    if not enabled_labels:
        return {}

    icon_y_list = _shift_icon_y_list(
        [int(value) for value in profile.essence_icon_y_list], grid_row_offset
    )
    detector = ctx.skip_marker_detector
    usable_labels = detector.loaded_labels & enabled_labels
    if not usable_labels:
        logger.warning("卡片状态标记模板未加载，本次扫描不会跳过已锁定或已弃用的基质。")
        return {}
    if usable_labels != enabled_labels:
        missing = "、".join(
            label.value for label in sorted(enabled_labels - usable_labels)
        )
        logger.warning(f"{missing} 的标记模板未加载，本次扫描不会跳过该类基质。")

    if debug_emit is not None:
        # 调试路径需要每格的两类模板分数，故逐格调用 score_cell_by_label；
        # 正式路径仍走 find_marked_cells，不增加额外模板匹配开销。
        frame = image_source.screenshot()
        marked_cells: dict[tuple[int, int], SkipMarkerLabel] = {}
        marker_cells: list[dict[str, object]] = []
        for row, icon_y in enumerate(icon_y_list):
            for col, icon_x in enumerate(profile.essence_icon_x_list):
                center = Point(icon_x, icon_y)
                lock_label, lock_score = detector.score_cell_by_label(
                    frame, center, SkipMarkerLabel.LOCKED
                )
                deprecated_label, deprecated_score = detector.score_cell_by_label(
                    frame, center, SkipMarkerLabel.DEPRECATED
                )
                best_label: SkipMarkerLabel | None = None
                best_score = float("-inf")
                for candidate_label, candidate_score in (
                    (lock_label, lock_score),
                    (deprecated_label, deprecated_score),
                ):
                    if candidate_label is not None and candidate_score > best_score:
                        best_label = candidate_label
                        best_score = candidate_score
                skip_label = (
                    best_label
                    if best_label is not None
                    and best_label in usable_labels
                    and best_score >= _HIGH_THRESHOLD
                    else None
                )
                if skip_label is not None:
                    marked_cells[(row, col)] = skip_label
                x0, y0, x1, y1 = marker_search_window(center)
                marker_cells.append(
                    {
                        "row": row,
                        "col": col,
                        "center": {"x": icon_x, "y": icon_y},
                        "window": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                        "lock_score": round(float(lock_score), 4),
                        "deprecated_score": round(float(deprecated_score), 4),
                        "skipped": skip_label is not None,
                        "label": (skip_label.value if skip_label is not None else None),
                    }
                )
        try:
            actual_markers, marker_grid_offset = _collect_actual_marker_debug(
                frame,
                detector,
                profile,
                grid_row_offset=grid_row_offset,
            )
        except Exception as exc:
            logger.warning("角标实测定位失败（仅调试信息，不影响扫描）: {}", exc)
            actual_markers, marker_grid_offset = [], None
        debug_emit(
            "skip_marker_scan",
            {
                "page": page,
                "reason": reason,
                "threshold": _HIGH_THRESHOLD,
                "enabled_labels": [
                    label.value
                    for label in (SkipMarkerLabel.LOCKED, SkipMarkerLabel.DEPRECATED)
                    if label in enabled_labels
                ],
                "usable_labels": [
                    label.value
                    for label in (SkipMarkerLabel.LOCKED, SkipMarkerLabel.DEPRECATED)
                    if label in usable_labels
                ],
                "marked_count": len(marked_cells),
                "grid_row_offset": grid_row_offset,
                "actual_marker_count": len(actual_markers),
                "marker_grid_offset": marker_grid_offset,
                "actual_markers": actual_markers,
                "cells": marker_cells,
            },
            frame,
        )
    else:
        marked_cells = detector.find_marked_cells(
            image_source.screenshot(),
            profile.essence_icon_x_list,
            icon_y_list,
        )
    skipped_cells = {
        cell: label for cell, label in marked_cells.items() if label in usable_labels
    }
    if skipped_cells:
        counts = {
            label: sum(1 for value in skipped_cells.values() if value is label)
            for label in usable_labels
        }
        # 固定按"已锁定、已弃用"的顺序输出，不随 set 迭代顺序变化
        summary = "、".join(
            f"{counts[label]} 个{label.value}"
            for label in (SkipMarkerLabel.LOCKED, SkipMarkerLabel.DEPRECATED)
            if counts.get(label)
        )
        logger.info(f"检测到 {summary}的基质，将跳过这些格子的点击与识别。")
    return skipped_cells


#: 词条语义类型的中文短名，用于识别日志里标注同类型词条重复。
_STAT_TYPE_LABELS: dict[StatType, str] = {
    StatType.ATTRIBUTE: "基础",
    StatType.SECONDARY: "附加",
    StatType.SKILL: "技能",
}


def _duplicate_stat_types_note(stat_types: list[StatType | None]) -> str:
    """返回"同类型词条重复"的日志片段，没有重复时返回空串。

    未使用预刻券时，基质本身就可能出现两个及以上的同类型词条，并不是识别
    错误。把情况写进识别日志，便于排查「仅」模式下同一类型多个词条的达标
    口径，以及「和」模式为何判为养成材料（它要求三个类型齐备）。
    """
    counts = Counter(stat_type for stat_type in stat_types if stat_type is not None)
    repeated = [
        f"{_STAT_TYPE_LABELS.get(stat_type, str(stat_type))}×{count}"
        for stat_type, count in counts.items()
        if count > 1
    ]
    if not repeated:
        return ""
    return f"，同类型词条：<yellow>{'、'.join(repeated)}</>"


def _debug_region(region: Region) -> dict[str, int]:
    """把布局区域转换为调试事件里的矩形坐标。"""
    return {"x0": region.x0, "y0": region.y0, "x1": region.x1, "y1": region.y1}


def recognize_essence(
    image_source: ImageSource,
    ctx: ScannerContext,
    profile: ResolutionProfile,
    debug_emit: Callable[[str, dict[str, object], object | None], None] | None = None,
) -> EssenceData:
    stats: list[str | None] = []
    debug_attributes: list[dict[str, object]] = []

    # 截取客户区全局截图用于等级检测和子区域裁剪
    mem_source = InMemoryImageSource.cache_from(image_source)
    full_screenshot = mem_source.screenshot()

    rois = [profile.STATS_0_ROI, profile.STATS_1_ROI, profile.STATS_2_ROI]

    # 三行等级共用同一份亮度图（等级亮点只占面板右侧一条窄带），一次算完再逐行判定
    level_debug: list[dict[str, object]] | None = None
    if debug_emit is not None:
        level_debug = []
        levels = ctx.attr_level_recognizer.recognize_levels(
            full_screenshot, profile, debug_out=level_debug
        )
    else:
        levels = ctx.attr_level_recognizer.recognize_levels(full_screenshot, profile)

    for k, roi in enumerate(rois):
        screenshot_image = mem_source.screenshot(roi)
        attr, max_val = ctx.attr_recognizer.recognize_roi(screenshot_image)
        stats.append(attr)
        stat_display = attr
        if attr is not None:
            stat_info = ctx.static_game_data.get_stat(attr)
            if stat_info is not None:
                stat_display = f"{stat_info.name}({attr})"
        logger.debug(f"属性 {k} 识别结果: {stat_display} (分数: {max_val:.3f})")

        level_value = levels[k]
        if level_value is not None:
            logger.debug(f"属性 {k} 等级识别结果: +{level_value}")
        else:
            logger.debug(f"属性 {k} 等级识别结果: 无法识别")

        if debug_emit is not None:
            stat_info = (
                ctx.static_game_data.get_stat(attr) if attr is not None else None
            )
            debug_attributes.append(
                {
                    "slot": k,
                    "roi": _debug_region(roi),
                    "stat_id": attr,
                    "stat_name": stat_info.name if stat_info is not None else None,
                    "level": level_value,
                    "score": max_val,
                }
            )

    # 识别稀有度（通过检测颜色）
    rarity_screenshot = mem_source.screenshot(profile.RARITY_ROI)
    rarity_label, score = ctx.rarity_recognizer.recognize_roi_fallback(
        rarity_screenshot, fallback_label=RarityLabel.OTHER
    )
    rarity_score = score
    logger.debug(f"稀有度识别结果: {rarity_label.value} (分数: {score:.3f})")

    screenshot_image = mem_source.screenshot(profile.DEPRECATE_BUTTON_ROI)
    abandon_label, max_val = ctx.abandon_status_recognizer.recognize_roi_fallback(
        screenshot_image,
        fallback_label=AbandonStatusLabel.MAYBE_ABANDONED,
    )
    abandon_score = max_val
    logger.debug(f"弃用按钮识别结果: {abandon_label.value} (分数: {max_val:.3f})")

    screenshot_image = mem_source.screenshot(profile.LOCK_BUTTON_ROI)
    locked_label, max_val = ctx.lock_status_recognizer.recognize_roi_fallback(
        screenshot_image,
        fallback_label=LockStatusLabel.MAYBE_LOCKED,
    )
    lock_score = max_val
    logger.debug(f"锁定按钮识别结果: {locked_label.value} (分数: {max_val:.3f})")

    # 根据识别出的 stat_id 查询每个位置的语义类型（ATTRIBUTE / SECONDARY / SKILL）
    stat_types: list[StatType | None] = []
    for stat in stats:
        if stat is None:
            stat_types.append(None)
        else:
            stat_info = ctx.static_game_data.get_stat(stat)
            if stat_info is not None:
                stat_types.append(stat_info.type)
            else:
                stat_types.append(None)
                logger.warning(f"无法在静态数据中找到基质 ID: {stat} 的类型")

    stats_name_parts = []
    for i, stat in enumerate(stats):
        if stat is None:
            stats_name_parts.append("无")
        else:
            gem = ctx.static_game_data.get_stat(stat)
            if gem is not None:
                stat_name = gem.name
            else:
                # this should not happen
                logger.warning(f"无法在静态数据中找到基质 ID: {stat} 的名称")
                stat_name = stat
            if i < len(levels) and levels[i] is not None:
                stats_name_parts.append(f"{stat_name}+{levels[i]}")
            else:
                stats_name_parts.append(stat_name)
    stats_name = "、".join(stats_name_parts)

    rarity_text = {
        RarityLabel.FIVE: "<yellow>无瑕</>",
        RarityLabel.FOUR: "<magenta>高纯</>",
        RarityLabel.OTHER: "其他",
    }.get(rarity_label, "未知")

    logger.opt(colors=True).info(
        f"已识别当前基质，属性: <magenta>{stats_name}</>, 稀有度: {rarity_text}, "
        f"<magenta>{abandon_label.value}</>, <magenta>{locked_label.value}</>"
        f"{_duplicate_stat_types_note(stat_types)}"
    )

    result = EssenceData(
        stats, stat_types, levels, rarity_label, abandon_label, locked_label
    )
    if debug_emit is not None:
        try:
            debug_emit(
                "recognition",
                {
                    "essence": result,
                    "attributes": debug_attributes,
                    "level_detection": {"rows": level_debug or []},
                    "rarity_result": {
                        "label": rarity_label.value,
                        "score": rarity_score,
                        "roi": _debug_region(profile.RARITY_ROI),
                    },
                    "abandon_result": {
                        "label": abandon_label.value,
                        "score": abandon_score,
                        "roi": _debug_region(profile.DEPRECATE_BUTTON_ROI),
                    },
                    "lock_result": {
                        "label": locked_label.value,
                        "score": lock_score,
                        "roi": _debug_region(profile.LOCK_BUTTON_ROI),
                    },
                },
                full_screenshot,
            )
        except Exception:
            logger.opt(exception=True).debug("调试识别事件写入失败")
    return result


def recognize_once(
    image_source: ImageSource,
    ctx: ScannerContext,
    user_setting: UserSetting,
    profile: ResolutionProfile,
) -> None:
    mem_source = InMemoryImageSource.cache_from(image_source)

    check_scene_result = check_scene(mem_source, ctx, profile)
    if not check_scene_result:
        return

    data = recognize_essence(
        mem_source,
        ctx,
        profile,
    )

    if (
        data.abandon_label == AbandonStatusLabel.MAYBE_ABANDONED
        or data.lock_label == LockStatusLabel.MAYBE_LOCKED
    ):
        return

    # 单次识别：仅分类和日志，不认领
    classification = classify_essence(data, user_setting, ctx.static_game_data)
    from endfield_essence_recognizer.core.scanner.claimer import ClaimResult

    evaluation = build_evaluation_result(
        classification,
        ClaimResult(),
        ctx.static_game_data,
        user_setting,
    )
    # all logs use success for simplicity
    logger.opt(colors=True).success(evaluation.log_message)


class OneTimeRecognitionEngine:
    """
    单次基质识别引擎。

    此引擎执行一次性识别流程，包括窗口激活、场景检查、基质信息识别与评估；不会执行点击操作。
    """

    def __init__(
        self,
        ctx: ScannerContext,
        image_source: ImageSource,
        window_actions: WindowActions,
        user_setting_manager: UserSettingManager,
        profile: ResolutionProfile,
    ) -> None:
        self.ctx: ScannerContext = ctx
        self._image_source = image_source
        self._window_actions = window_actions
        self._user_setting_manager: UserSettingManager = user_setting_manager
        self._profile: ResolutionProfile = profile

    def execute(self, stop_event: threading.Event) -> None:
        """
        执行单次识别流程。
        """
        if not self._window_actions.target_exists:
            logger.info("未找到终末地窗口，停止单次识别。")
            return

        if not self._window_actions.target_is_active:
            logger.debug("终末地窗口不在前台，尝试切换到前台以进行识别基质操作。")
            if self._window_actions.activate():
                self._window_actions.wait(0.3)
            if self._window_actions.show():
                # make sure the window is visible
                self._window_actions.wait(0.3)

        if stop_event.is_set():
            return

        user_setting = self._user_setting_manager.get_user_setting()
        recognize_once(
            self._image_source,
            self.ctx,
            user_setting,
            self._profile,
        )


class ScannerEngine:
    """
    基质图标扫描器引擎。

    此引擎负责自动遍历游戏界面中的 45 个基质图标位置，
    对每个位置执行"点击 -> 截图 -> 识别"的流程。
    """

    def __init__(
        self,
        ctx: ScannerContext,
        image_source: ImageSource,
        window_actions: WindowActions,
        user_setting_manager: UserSettingManager,
        profile: ResolutionProfile,
        debug_sink: ScannerDebugSink | None = None,
        window_content_kind: WindowContentKind = WindowContentKind.CLIENT,
    ) -> None:
        self.ctx: ScannerContext = ctx
        self._image_source = image_source
        self._window_actions = window_actions
        self._user_setting_manager: UserSettingManager = user_setting_manager
        self._profile: ResolutionProfile = profile
        self._debug_sink = debug_sink
        self._window_content_kind = window_content_kind

        # 以下字段是 ScannerEngine 维护的运行时状态
        self._weapon_essence_counts: dict[WeaponId, int] = {}
        self._weapon_essence_levels: dict[WeaponId, tuple[int, int, int]] = {}
        self._total_essence_count: int = 0
        # 按（品质, 稀有度）统计计入总数的基质，供扫描收尾汇总
        self._quality_rarity_counts: Counter[tuple[EssenceQuality, RarityLabel]] = (
            Counter()
        )
        # 按角标类型统计扫描前直接跳过的格子数
        self._skipped_marker_counts: Counter[SkipMarkerLabel] = Counter()
        # 跟踪每个属性组合已跳过的同等级基质次数
        self._skip_exact_level_counts: dict[tuple, int] = {}

        # 冗余清理（实验性）运行时状态
        self._cleanup_active = False
        self._cleanup_records: list[_CleanupRecord] = []
        self._cleanup_designated: dict[str, list[_CleanupRecord]] = {}
        self._cleanup_page_index = 1
        self._cleanup_flipped_pages = False
        self._cleanup_corrected_pages: set[int] = set()
        self._cleanup_max_page = 1
        # 每页暗带校准得到的有效网格 Y 偏移；清理回访按页复用以保持点击坐标一致
        self._page_grid_offsets: dict[int, int] = {}
        # 上一次翻页（末页）的实测净位移；供下一次循环的末页跳行使用
        self._last_scroll_measurement: ScrollDisplacement | None = None
        # 上一次翻页的额外滚动段实测净位移；整帧配准失败或与额外段行数冲突时，
        # 用“原始段 + 额外段”拼出末页总位移
        self._last_scroll_tail_measurement: ScrollDisplacement | None = None
        # 额外滚动开始前的画面；仅在末页拖动期间保留，供额外段实测使用
        self._last_scroll_pre_extra_frame: np.ndarray | None = None
        # 上一次翻页的额外滚动指令距离；供末页跳行回退口径扣除额外滚动
        self._last_scroll_extra_drag: int | None = None
        # 每页有效网格偏移的来源（dark_bands / measured_shift / ...），用来判断
        # 能否把页偏移当作末页位移锚点
        self._page_grid_sources: dict[int, str] = {}

        from endfield_essence_recognizer.utils.log import str_properties_and_attrs

        logger.opt(lazy=True).debug(
            "Scanner profile configuration: {}",
            lambda: str_properties_and_attrs(profile),
        )

    def _debug_emit(
        self,
        kind: str,
        data: dict[str, object] | None = None,
        frame: object | None = None,
    ) -> None:
        """向开发期调试接收器发送事件；未启用调试时为无操作。"""
        sink = getattr(self, "_debug_sink", None)
        if sink is None:
            return
        try:
            sink.emit(kind, data or {}, frame)
        except Exception:
            logger.opt(exception=True).debug("调试追踪事件写入失败")

    def _debug_callback(
        self,
    ) -> Callable[[str, dict[str, object], object | None], None] | None:
        """返回需要显式传入的调试回调；未启用调试时返回 None，避免误入调试分支。"""
        if getattr(self, "_debug_sink", None) is None:
            return None
        return self._debug_emit

    def _debug_capture_frame(self) -> object | None:
        """调试模式下抓取一张当前逻辑坐标全帧；未启用调试时不截图。"""
        if getattr(self, "_debug_sink", None) is None:
            return None
        try:
            return self._image_source.screenshot()
        except Exception:
            logger.opt(exception=True).debug("调试截图失败")
            return None

    def _debug_recognition_emitter(
        self, page: int, row: int, col: int
    ) -> Callable[[str, dict[str, object], object | None], None] | None:
        """构造带当前格子信息的识别调试回调；未启用调试时返回 None。"""
        if getattr(self, "_debug_sink", None) is None:
            return None

        def _emit(kind: str, data: dict[str, object], frame: object | None) -> None:
            payload = dict(data)
            payload.update({"page": page, "row": row, "col": col})
            self._debug_emit(kind, payload, frame)

        return _emit

    def _recognize_essence_with_debug(
        self, page: int, row: int, col: int
    ) -> EssenceData:
        """调用正式识别；只有启用调试时才传入调试回调。"""
        emitter = self._debug_recognition_emitter(page, row, col)
        if emitter is None:
            return recognize_essence(self._image_source, self.ctx, self._profile)
        return recognize_essence(
            self._image_source,
            self.ctx,
            self._profile,
            debug_emit=emitter,
        )

    def _debug_page_start(
        self,
        page: int,
        skipped_cells: dict[tuple[int, int], SkipMarkerLabel],
        **extra: object,
    ) -> None:
        """记录一页开始时的画面与整页跳过标记。"""
        if getattr(self, "_debug_sink", None) is None:
            return
        payload: dict[str, object] = {
            "page": page,
            "skipped_cells": [
                {"row": row, "col": col, "label": label.value}
                for (row, col), label in sorted(skipped_cells.items())
            ],
        }
        payload.update(extra)
        self._debug_emit("page_start", payload, self._debug_capture_frame())

    def _debug_cell_decision(
        self,
        page: int,
        row: int,
        col: int,
        classification: object,
        claim_result: object,
        evaluation: object,
        actions: object,
        *,
        fingerprint: str | None = None,
        is_duplicate: bool | None = None,
    ) -> None:
        """记录一格的分类、认领、判定和拟执行动作。"""
        payload: dict[str, object] = {
            "page": page,
            "row": row,
            "col": col,
            "classification": classification,
            "claim": claim_result,
            "evaluation": evaluation,
            "actions": actions,
        }
        if fingerprint is not None:
            payload["fingerprint"] = fingerprint
        if is_duplicate is not None:
            payload["is_duplicate"] = is_duplicate
        self._debug_emit("cell_decision", payload)

    def execute(self, stop_event: threading.Event) -> None:
        """
        Run the 9*5 grid scanning process with start/end logging.
        """
        logger.debug("ScannerEngine started execution.")
        self._debug_emit("scan_start", {"engine": type(self).__name__})
        status = "completed"
        error: str | None = None
        try:
            self._execute_grid_scan(stop_event)
            if stop_event.is_set():
                status = "interrupted"
        except BaseException as exc:
            status = "error"
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            end_payload: dict[str, object] = {
                "engine": type(self).__name__,
                "status": status,
            }
            if error is not None:
                end_payload["error"] = error
            self._debug_emit("scan_end", end_payload)
        logger.debug("ScannerEngine finished execution.")

    def get_weapon_essence_counts(self) -> dict[WeaponId, int]:
        """
        Get the weapon essence counts from the last scan.

        Returns:
            A dictionary mapping weapon IDs to essence counts.
        """
        return self._get_display_essence_counts()

    def get_weapon_essence_data(self):
        """
        获取完整的武器基质数据（包括等级）。

        Returns:
            WeaponEssenceData 对象，包含计数和等级信息。
        """
        from endfield_essence_recognizer.schemas.scanner import WeaponEssenceData

        return WeaponEssenceData(
            counts=self._get_display_essence_counts(),
            levels=self._weapon_essence_levels.copy(),
        )

    def _get_display_essence_counts(self) -> dict[WeaponId, int]:
        """按属性组合聚合的武器基质数量（同组显示组总数，孪生武器共享）。

        组内每把武器显示该属性组合扫描到的匹配基质总枚数（含被非降级/留大弃小
        拒绝的）；无组计数时回退为逐武器认领计数。纯自定义匹配不产生组计数。
        """
        if not hasattr(self, "_claim_context") or self._claim_context is None:
            return self._weapon_essence_counts.copy()
        group_counts = self._claim_context.get_group_scanned_counts()
        if not group_counts:
            return self._weapon_essence_counts.copy()
        result: dict[WeaponId, int] = {}
        for stat_key, count in group_counts.items():
            for weapon_id in self.ctx.static_game_data.find_weapons_by_stats(*stat_key):
                result[weapon_id] = count
        return result

    # ── 冗余清理（实验性）──

    def _log_scan_summary(self) -> None:
        """输出扫描收尾的四行汇总。

        依次为：计入总数的基质数、按稀有度的分布、宝藏与养成材料各自的
        稀有度分布（无瑕 / 高纯，配色与识别日志一致）、按角标类型拆分的跳过数。
        """
        counts = self._quality_rarity_counts

        def rarity_total(rarity: RarityLabel) -> int:
            return sum(
                count for (_quality, label), count in counts.items() if label == rarity
            )

        def colored_pair(quality: EssenceQuality) -> str:
            five_star = counts[(quality, RarityLabel.FIVE)]
            four_star = counts[(quality, RarityLabel.FOUR)]
            return f"<yellow>{five_star}</>/<magenta>{four_star}</>"

        logger.info(f"共扫描了 {self._total_essence_count} 个基质。")
        logger.info(
            f"无瑕基质 {rarity_total(RarityLabel.FIVE)} 个，"
            f"高纯基质 {rarity_total(RarityLabel.FOUR)} 个。"
        )
        logger.opt(colors=True).info(
            f"宝藏基质 {colored_pair(EssenceQuality.TREASURE)} 个、"
            f"养成材料 {colored_pair(EssenceQuality.TRASH)} 个。"
        )
        skipped_counts = self._skipped_marker_counts
        breakdown = "、".join(
            f"{label.value} {skipped_counts[label]}"
            for label in (SkipMarkerLabel.LOCKED, SkipMarkerLabel.DEPRECATED)
            if skipped_counts[label]
        )
        suffix = f"（{breakdown}）" if breakdown else ""
        logger.info(f"跳过 {sum(skipped_counts.values())} 个基质{suffix}。")

    def _init_cleanup_state(self, user_setting: UserSetting) -> None:
        """按用户设置初始化本轮扫描的冗余清理状态（无副作用）。"""
        self._cleanup_records = []
        self._cleanup_designated = {}
        self._cleanup_page_index = 1
        self._cleanup_flipped_pages = False
        self._cleanup_corrected_pages = set()
        self._cleanup_max_page = 1
        self._cleanup_active = (
            user_setting.redundant_cleanup_enabled
            and user_setting.same_type_treasure_limit_enabled
            and user_setting.same_type_group_mode == SameTypeGroupMode.BY_WEAPON
        )
        if user_setting.redundant_cleanup_enabled and not self._cleanup_active:
            logger.warning(
                "冗余清理已开启，但当前配置暂不支持（需启用数量上限且按武器划分），本次跳过。"
            )

    def _get_essence_hash(self, data: EssenceData) -> str:
        """
        生成基质指纹用于去重检测。

        使用稀有度、属性类型和属性等级作为指纹。
        """
        stats_str = "_".join(str(s) if s is not None else "?" for s in data.stats)
        levels_str = "_".join(str(lv) if lv is not None else "?" for lv in data.levels)
        return f"{data.rarity.value}_{stats_str}_{levels_str}"

    def _record_cleanup_claim(
        self,
        claim_result,
        data: EssenceData,
        page: int,
        row: int,
        col: int,
    ) -> None:
        """按认领路径把一枚宝藏基质记入冗余清理的名额账本。

        账本语义与 ClaimContext 的名额状态机一致：
        - 新增名额 / 仅计数 / 存量跳过 → 追加为当前持有者；
        - 升级替换 → 释放旧最优持有者，级联则把释放记录转移归属。
        """
        kind = claim_result.claim_kind
        if kind not in (
            ClaimKind.NEW_SLOT,
            ClaimKind.UPGRADE,
            ClaimKind.SKIP_EXISTING,
            ClaimKind.COUNT_ONLY,
        ):
            return
        owner = claim_result.owner_key
        if not isinstance(owner, str) or not owner:
            return

        # 记录语义顺序（属性、副属性、技能）的等级，与 claimer 的
        # released_levels / best_levels 对齐；识别位置顺序不保证等于语义顺序
        _stat_key, _ordered_types, current_levels = _normalize_by_stat_type(
            data.stats, data.stat_types, data.levels
        )
        record = _CleanupRecord(
            page=page,
            row=row,
            col=col,
            levels=current_levels,
            fingerprint=self._get_essence_hash(data),
            owner=owner,
        )
        self._cleanup_records.append(record)
        self._cleanup_designated.setdefault(owner, []).append(record)

        if kind == ClaimKind.UPGRADE:
            released = self._release_cleanup_holder(owner, claim_result.released_levels)
            if released is not None and claim_result.cascade_updated:
                # 级联：释放的旧等级转移给目标武器（_cascade_freed 每次至多一个目标）
                for target_weapon in claim_result.cascade_updated:
                    released.owner = target_weapon
                    self._cleanup_designated.setdefault(target_weapon, []).append(
                        released
                    )
                    break

    def _release_cleanup_holder(
        self, owner: str, released_levels: tuple[int, int, int] | None
    ) -> _CleanupRecord | None:
        """释放 owner 当前最优持有者（最近追加的同等级记录）；找不到则返回 None。"""
        if released_levels is None:
            return None
        records = self._cleanup_designated.get(owner)
        if not records:
            return None
        for index in range(len(records) - 1, -1, -1):
            if records[index].levels == released_levels:
                return records.pop(index)
        return None

    def _cleanup_records_snapshot(self) -> int:
        """返回当前账本记录数，供翻页过冲检测首行 pass 的回滚使用。"""
        return len(self._cleanup_records)

    def _cleanup_records_rollback(self, snapshot: int) -> None:
        """回滚自快照以来新增的账本记录。

        翻页过冲检测时，首行扫到的是上一页的重复基质，其位置记录会随
        3/4 行校正失效；回滚后这些基质仍由上一页的正确位置记录覆盖。
        designated 中残留的引用无副作用：判定只遍历 _cleanup_records。
        """
        del self._cleanup_records[snapshot:]

    def _maybe_run_cleanup(
        self,
        scan_completed_naturally: bool,
        stop_event: threading.Event,
        user_setting: UserSetting,
    ) -> None:
        """按触发模式决定是否执行冗余清理。

        手动停止或 `STOP` 中断触发的清理会先清除停止事件（清理过程中用户可
        再次按停止取消），清理结束后恢复清理前的停止状态。
        """
        if not self._cleanup_active:
            return
        if not scan_completed_naturally and (
            user_setting.redundant_cleanup_trigger != CleanupTriggerMode.ALWAYS
        ):
            return
        # 清理需要未被置位的停止事件才能继续，但清理结束后要恢复清理前的
        # 停止状态，避免 ScannerService 把手动停止/STOP 中断误判为自然完成，
        # 在停止音之后又播放完成音。
        was_stopped = stop_event.is_set()
        if not scan_completed_naturally:
            stop_event.clear()
        try:
            self._run_cleanup(stop_event, user_setting)
        except Exception:
            logger.exception("冗余清理执行失败，已跳过。")
        finally:
            if was_stopped:
                stop_event.set()

    def _run_cleanup(
        self, stop_event: threading.Event, user_setting: UserSetting
    ) -> None:
        """执行冗余清理：判定冗余 → 回第一页 → 逐页回访 → 按规则操作。"""
        kept_ids = {
            id(record)
            for records in self._cleanup_designated.values()
            for record in records
        }
        redundant = [
            record for record in self._cleanup_records if id(record) not in kept_ids
        ]
        if not redundant:
            logger.info("冗余清理：本轮扫描没有冗余基质。")
            return

        logger.info(f"冗余清理：发现 {len(redundant)} 枚冗余基质，开始清理。")
        self._cleanup_max_page = max((record.page for record in redundant), default=1)
        if not self._reset_to_first_page(stop_event):
            # 放弃原因已由 _reset_to_first_page 记录；停止事件则补一条中断日志
            if stop_event.is_set():
                logger.info("冗余清理被中断。")
            return
        current_page = 1

        by_page: dict[int, list[_CleanupRecord]] = {}
        for record in redundant:
            by_page.setdefault(record.page, []).append(record)

        for page in sorted(by_page):
            if not self._window_actions.target_is_active:
                logger.warning("终末地窗口不在前台，中止冗余清理。")
                return
            if stop_event.is_set():
                logger.info("冗余清理被中断。")
                return
            if not self._advance_to_page(current_page, page, stop_event, user_setting):
                logger.warning("冗余清理：翻页失败，放弃本次清理。")
                return
            current_page = page
            outcome = self._visit_cleanup_records(
                by_page[page], stop_event, user_setting
            )
            if outcome == "page_mismatch":
                logger.warning("冗余清理：整页指纹均不匹配，放弃本次清理。")
                return
            if outcome == "aborted":
                return
        logger.info("冗余清理：清理完成。")

    def _visit_cleanup_records(
        self,
        page_records: list[_CleanupRecord],
        stop_event: threading.Event,
        user_setting: UserSetting,
    ) -> str:
        """回访一页内的冗余基质并按「对于冗余基质」规则操作。

        Returns:
            "done" 至少一枚指纹匹配 / "page_mismatch" 全部不匹配 /
            "aborted" 窗口失焦或用户停止。
        """
        matched_any = False
        for record in page_records:
            if not self._window_actions.target_is_active:
                logger.warning("终末地窗口不在前台，中止冗余清理。")
                return "aborted"
            if stop_event.is_set():
                logger.info("冗余清理被中断。")
                return "aborted"

            position = f"第{record.page}页第{record.row + 1}行第{record.col + 1}列"
            page_row_offset = self._page_grid_offsets.get(record.page, 0)
            self._window_actions.click(
                self._profile.essence_icon_x_list[record.col],
                self._profile.essence_icon_y_list[record.row] + page_row_offset,
            )
            if not _wait_essence_click_delay(
                self._window_actions,
                _essence_click_wait_seconds(user_setting, self._window_content_kind),
                stop_event,
            ):
                logger.info("冗余清理被中断。")
                return "aborted"

            data = recognize_essence(self._image_source, self.ctx, self._profile)
            if (
                data.abandon_label == AbandonStatusLabel.MAYBE_ABANDONED
                or data.lock_label == LockStatusLabel.MAYBE_LOCKED
            ):
                logger.warning(f"[冗余清理] {position} 识别不确定，跳过。")
                continue
            if self._get_essence_hash(data) != record.fingerprint:
                logger.warning(f"[冗余清理] {position} 指纹不匹配，跳过。")
                continue

            matched_any = True
            levels_text = "/".join(str(level) for level in record.levels)
            evaluation = EvaluationResult(
                quality=EssenceQuality.TRASH,
                log_message="",
            )
            actions = decide_actions(
                data,
                evaluation,
                user_setting,
                target_action=user_setting.redundant_action,
            )
            if not actions:
                logger.info(
                    f"[冗余清理] {position} 等级 {levels_text} 已符合目标状态，无需操作。"
                )
                continue

            for action in actions:
                if action.type == ActionType.CLICK_LOCK:
                    pos = self._profile.LOCK_BUTTON_POS
                    self._window_actions.click(pos.x, pos.y)
                elif action.type == ActionType.CLICK_ABANDON:
                    pos = self._profile.DEPRECATE_BUTTON_POS
                    self._window_actions.click(pos.x, pos.y)
                self._window_actions.wait(0.3)
            logger.opt(colors=True).success(
                f"[冗余清理] {position} 基质等级 <magenta>{levels_text}</> "
                "已按「对于冗余基质」规则处理。"
            )
        return "done" if matched_any else "page_mismatch"

    def _reset_to_first_page(self, stop_event: threading.Event) -> bool:
        """回到第一页。基类无翻页：当前页即第一页。"""
        return True

    def _advance_to_page(
        self,
        current_page: int,
        target_page: int,
        stop_event: threading.Event,
        user_setting: UserSetting,
    ) -> bool:
        """从当前页前进到目标页。基类无翻页：直接成功。"""
        return True

    def _sort_weapons_by_priority(self, weapon_ids: set[str]) -> list[str]:
        """按优先级排序武器ID（高优先级在前）。

        排序规则：
        1. 用户设置的 priority（正数）优先于默认值
        2. 默认值按稀有度降序排列
        3. 同优先级按武器 ID 升序，保证分配顺序确定可复现
        """
        priority_map: dict[str, int] = {}
        try:
            from endfield_essence_recognizer.api.routes.profiles import (
                get_profile_manager,
            )

            profile_manager = get_profile_manager()
            profile = profile_manager.get_active_profile()
            for weapon_id, priority in profile.weapon_priorities.items():
                if weapon_id in weapon_ids:
                    priority_map[weapon_id] = priority or 0
            for entry in profile.treasure_matrix:
                if entry.weapon_id in weapon_ids:
                    priority_map.setdefault(entry.weapon_id, entry.priority or 0)
        except Exception as exc:
            logger.debug("未能加载武器优先级配置，使用默认排序: {}", exc)

        def get_priority(weapon_id: str) -> int:
            user_priority = priority_map.get(weapon_id, 0)
            if user_priority > 0:
                return user_priority
            weapon = self.ctx.static_game_data.get_weapon(weapon_id)
            return weapon.rarity if weapon else 0

        # 同优先级按武器 ID 升序（元组第二键），避免集合迭代顺序导致的不确定性
        return sorted(weapon_ids, key=lambda wid: (-get_priority(wid), wid))

    def _resolve_weapon_id(self, weapon_id_or_name: str) -> str:
        """将武器名称归一化为武器 ID；已是合法 ID 则原样返回。"""
        if self.ctx.static_game_data.get_weapon(weapon_id_or_name) is not None:
            return weapon_id_or_name
        # 按名称查找
        for w in self.ctx.static_game_data.list_weapons():
            if w.name == weapon_id_or_name:
                return w.weapon_id
        return weapon_id_or_name

    def _get_stat_tuple(self, weapon_ids: set[str]) -> tuple:
        """获取一组武器的属性组合作为 hashable key。"""
        return _group_stat_key(weapon_ids, self.ctx.static_game_data)

    def _weapon_display(self, weapon_id: str) -> str:
        """返回 "武器名称(武器ID)" 格式，便于日志排查。"""
        weapon = self.ctx.static_game_data.get_weapon(weapon_id)
        if weapon:
            return f"{weapon.name}({weapon_id})"
        return weapon_id

    def _init_weapon_levels_from_profile(self) -> None:
        """从 profile 的宝藏基质配置中初始化已有武器等级。"""
        try:
            from endfield_essence_recognizer.api.routes.profiles import (
                get_profile_manager,
            )

            profile = get_profile_manager().get_active_profile()
            for entry in profile.treasure_matrix:
                weapon_id = self._resolve_weapon_id(entry.weapon_id)
                self._weapon_essence_levels[weapon_id] = (
                    entry.affix1_level,
                    entry.affix2_level,
                    entry.affix3_level,
                )
        except Exception as exc:
            logger.debug("未能从账号配置初始化武器等级: {}", exc)

    def _assign_essence_to_weapon(
        self,
        matched_weapon_ids: set[str],
        levels: list[int | None],
    ) -> None:
        """将一个基质按优先级分配给单把武器。

        规则：
        1. 只分配给一把武器（优先级最高的可接受武器）
        2. 非降级原则：基质各维度等级必须 >= 武器当前等级才可更新
        3. 同属性组中已有 N 把武器的当前等级与基质等级完全相同时，
           前 N 次跳过（归属不确定），后续可分配给下一把武器
        """
        if not matched_weapon_ids:
            return

        sorted_weapons = self._sort_weapons_by_priority(matched_weapon_ids)

        current_levels = (
            levels[0] or 1,
            levels[1] or 1,
            levels[2] or 1,
        )

        # 统计组内已有多少把武器的等级与当前基质完全相同
        exact_match_count = sum(
            1
            for wid in sorted_weapons
            if self._weapon_essence_levels.get(wid) == current_levels
        )

        # 同等级跳过：已有 N 把武器拥有相同等级，前 N 次跳过
        if exact_match_count > 0:
            stat_key = self._get_stat_tuple(matched_weapon_ids)
            skip_key = (stat_key, current_levels)
            skip_count = self._skip_exact_level_counts.get(skip_key, 0)
            if skip_count < exact_match_count:
                self._skip_exact_level_counts[skip_key] = skip_count + 1
                logger.debug(
                    f"基质等级{current_levels}与{exact_match_count}把同属性武器相同，"
                    f"已跳过{skip_count + 1}/{exact_match_count}次（归属不确定）"
                )
                return
            # 已跳过足够次数，后续可分配

        # 非降级原则检查：所有维度 >= 武器当前等级
        def can_upgrade(weapon_id: str) -> bool:
            existing = self._weapon_essence_levels.get(weapon_id)
            if existing is None:
                return True
            return (
                current_levels[0] >= existing[0]
                and current_levels[1] >= existing[1]
                and current_levels[2] >= existing[2]
            )

        # 找到第一个可接受该基质的高优先级武器
        blocked_by_downgrade = False
        for weapon_id in sorted_weapons:
            existing_levels = self._weapon_essence_levels.get(weapon_id)

            # 已拥有相同等级的武器跳过（已在上面的 exact_match_count 中处理）
            if existing_levels == current_levels:
                continue

            # 非降级检查
            if not can_upgrade(weapon_id):
                blocked_by_downgrade = True
                logger.debug(
                    f"武器 {self._weapon_display(weapon_id)} 当前等级 {existing_levels}，"
                    f"基质等级 {current_levels}，不满足非降级原则，跳过"
                )
                continue

            # 分配基质
            self._weapon_essence_counts[weapon_id] = (
                self._weapon_essence_counts.get(weapon_id, 0) + 1
            )

            # 更新等级
            if existing_levels:
                self._weapon_essence_levels[weapon_id] = (
                    max(existing_levels[0], current_levels[0]),
                    max(existing_levels[1], current_levels[1]),
                    max(existing_levels[2], current_levels[2]),
                )
            else:
                self._weapon_essence_levels[weapon_id] = current_levels

            return  # 只分配给一把武器

        if blocked_by_downgrade:
            logger.debug(
                f"基质等级 {current_levels} 对所有可选武器均不满足非降级原则，已忽略"
            )
            return

        # 没有可分配的武器，分配给最高优先级的（仅计数）
        if sorted_weapons:
            weapon_id = sorted_weapons[0]
            self._weapon_essence_counts[weapon_id] = (
                self._weapon_essence_counts.get(weapon_id, 0) + 1
            )

    # 暗带检测阈值：间隙行的平均亮度远低于卡片区域（间隙 < 25，卡片 > 50）
    _GAP_BRIGHTNESS_THRESHOLD: float = 40.0
    # 连续暗行归为同一条暗带的最大间距（像素）
    _GAP_BAND_GROUP_DISTANCE: int = 5
    # 暗带间距与期望行高匹配时的最大偏差（像素），用于过滤噪声暗带
    _GAP_SPACING_TOLERANCE: int = 25

    def _expected_grid_offset_for_page(
        self,
        page: int,
        row_height: int,
        scroll_last_page: bool,
        user_setting: UserSetting,
    ) -> int | None:
        """末页有有效实测净位移时，推导与上一页行索引连续的有效网格偏移。

        只有滚动条已判到底（``scroll_last_page``）、上一页有有效网格偏移且
        本次翻页测得了有效净位移时才返回锚点；其余情况返回 None，让
        :meth:`_calibrate_page_grid` 走原有暗带判定。
        """
        if not scroll_last_page or page <= 1 or row_height <= 0:
            return None
        if not user_setting.fix_grid_row_offset_after_page_flip:
            return None
        measurement = self._last_scroll_measurement
        if (
            measurement is None
            or not measurement.valid
            or measurement.displacement is None
        ):
            return None
        previous_offset = self._page_grid_offsets.get(page - 1, 0)
        return _expected_grid_offset_after_scroll(
            previous_offset,
            measurement.displacement,
            row_height,
        )

    def _calibrate_page_grid(
        self,
        page: int,
        icon_x_list: list[int],
        icon_y_list: list[int],
        *,
        enabled: bool,
        trigger: str,
        expected_offset: int | None = None,
    ) -> _GridCalibration:
        """通过当前页暗带估算有效网格的 Y 偏移（仅调试与扫描使用）。

        有效网格 = 配置网格 + 本页校准偏移。偏移会应用于点击坐标、角标搜索窗、
        整帧实测角标映射。

        暗带检测的原始偏移以半行高为相位边界：``|raw_offset| > 50%`` 行高时
        回退配置网格。末页有实测净位移时，改为以 ``expected_offset`` 锚定行
        对齐（末页触底可能欠滚动任意相位，期望偏移可超过半行高），暗带结果
        只用于同相位确认/微调；暗带缺失或与锚点不一致时直接采用锚点。

        Args:
            page: 1 起算的页号。
            icon_x_list: 配置网格列坐标。
            icon_y_list: 配置网格行坐标。
            enabled: 是否启用网格校准（沿用 ``fix_grid_row_offset_after_page_flip``）。
            trigger: 触发原因（``page_start`` / ``overscroll_correction``）。
            expected_offset: 末页由实测净位移推导的期望偏移；为 None 时走
                暗带原始偏移的 ±50% 行高判定。``page_start`` 只在末页传入。

        Returns:
            本页校准结果；同时写入 ``_page_grid_offsets`` 供清理回访复用。
        """
        row_height = icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0
        max_offset = round(row_height * 0.5) if row_height > 0 else 0
        phase_tolerance = max(10, round(row_height * 0.08)) if row_height > 0 else 0
        raw_offset: int | None = None
        raw_aligned_offset: int | None = None

        if not enabled:
            offset = 0
            source = "config"
            reason = "disabled_by_setting"
        elif not icon_x_list or row_height <= 0:
            offset = 0
            source = "config_fallback"
            reason = "invalid_grid"
        else:
            raw_offset = self._detect_grid_row_offset(
                icon_x_list, icon_y_list, row_height
            )
            if expected_offset is not None:
                if raw_offset is not None:
                    # 暗带相位与期望偏移同余；把它对齐到期望所在的行窗口，
                    # 避免用 -27 代替 128 这类错一行的代表值。
                    raw_aligned_offset = (
                        raw_offset
                        + round((expected_offset - raw_offset) / row_height)
                        * row_height
                    )
                if (
                    raw_aligned_offset is not None
                    and abs(raw_aligned_offset - expected_offset) <= phase_tolerance
                ):
                    offset = raw_aligned_offset
                    source = "measured_shift"
                    reason = "applied"
                else:
                    offset = expected_offset
                    source = "measured_shift"
                    reason = (
                        "dark_bands_unavailable"
                        if raw_offset is None
                        else "dark_bands_mismatch"
                    )
                    if raw_offset is not None:
                        logger.warning(
                            "第 {} 页暗带偏移 {}px 与实测锚点 {}px 不一致"
                            "（同相位对齐后 {}px，容差 {}px），采用实测锚点",
                            page,
                            raw_offset,
                            expected_offset,
                            raw_aligned_offset,
                            phase_tolerance,
                        )
            elif raw_offset is None:
                offset = 0
                source = "config_fallback"
                reason = "detection_failed"
            elif abs(raw_offset) > max_offset:
                offset = 0
                source = "config_fallback"
                reason = "offset_out_of_range"
            else:
                offset = raw_offset
                source = "dark_bands"
                reason = "applied"

        calibration = _GridCalibration(
            page=page,
            trigger=trigger,
            enabled=enabled,
            row_height=row_height,
            offset=offset,
            raw_offset=raw_offset,
            source=source,
            reason=reason,
            max_offset=max_offset,
            expected_offset=expected_offset,
            raw_aligned_offset=raw_aligned_offset,
        )
        self._page_grid_offsets[page] = offset
        self._page_grid_sources[page] = source
        self._debug_emit(
            "grid_calibration",
            {
                "page": page,
                "trigger": trigger,
                "enabled": enabled,
                "row_height": row_height,
                "offset": offset,
                "raw_offset": raw_offset,
                "raw_aligned_offset": raw_aligned_offset,
                "expected_offset": expected_offset,
                "source": source,
                "reason": reason,
                "max_offset": max_offset,
            },
        )
        if offset:
            logger.debug(
                "第 {} 页网格校准：有效 Y 偏移 {}px（{}）", page, offset, source
            )
        elif source == "config_fallback":
            logger.debug(
                "第 {} 页网格校准失败，回退配置网格：{}（原始偏移={}）",
                page,
                reason,
                raw_offset,
            )
        elif source == "measured_shift":
            logger.debug(
                "第 {} 页网格校准：实测锚点偏移 {}px（暗带 {}px，同相位对齐 {}px，{}）",
                page,
                offset,
                raw_offset,
                raw_aligned_offset,
                reason,
            )
        return calibration

    def _inspect_page_occupancy(
        self,
        page: int,
        icon_x_list: list[int],
        effective_y_list: list[int],
        row_height: int,
        grid_row_offset: int,
        *,
        trigger: str = "page_start",
    ) -> PageOccupancy:
        """截图并检测当前页的卡片占用，发出 ``page_occupancy`` 调试事件。

        使用本页有效网格坐标；检测失败或低置信时模块自身返回保守的全占用
        结果，引擎按“不截断空位”处理，避免漏掉真实卡片。

        Args:
            page: 1 起算的页号。
            icon_x_list: 有效网格列坐标。
            effective_y_list: 有效网格行坐标（已叠加校准偏移）。
            row_height: 行高；不足两行时传 0，占用检测会返回不可用并回退全点。
            grid_row_offset: 本页有效网格 Y 偏移，写入调试事件。
            trigger: 触发原因（``page_start`` / ``overscroll_correction``）。

        Returns:
            占用检测结果；无论成功与否都会返回可安全回退的 ``PageOccupancy``。
        """
        frame: object | None = None
        try:
            frame = self._image_source.screenshot()
        except Exception as exc:
            logger.warning("页面占用检测截图失败，本页将按全部格子扫描: {}", exc)
            occupancy = detect_page_occupancy(
                np.empty((0, 0, 3), dtype=np.uint8),
                icon_x_list,
                effective_y_list,
                row_height,
            )
        else:
            occupancy = detect_page_occupancy(
                frame, icon_x_list, effective_y_list, row_height
            )

        if occupancy.available and occupancy.end_of_list:
            first = occupancy.first_empty
            first_text = f"R{first[0] + 1}C{first[1] + 1}" if first else "未知"
            logger.info(
                "第 {} 页检测到末尾空位（首个空位 {}），仅扫描前 {} 行共 {} 格；"
                "本页即列表末尾，不再翻页。",
                page,
                first_text,
                occupancy.content_rows,
                len(occupancy.occupied_cells),
            )
        elif not occupancy.available:
            logger.debug(
                "第 {} 页卡片占用检测不可用（{}），保守按全部格子扫描。",
                page,
                occupancy.reason,
            )
        for warning in occupancy.warnings:
            logger.warning("第 {} 页卡片占用异常：{}", page, warning)

        payload = occupancy_debug_payload(page, occupancy)
        payload["grid_row_offset"] = grid_row_offset
        payload["trigger"] = trigger
        self._debug_emit("page_occupancy", payload, frame)
        return occupancy

    def _capture_scroll_frame(self) -> np.ndarray | None:
        """抓取一张用于翻页位移测量/调试的整帧；失败时返回 None。"""
        try:
            return self._image_source.screenshot()
        except Exception:
            logger.opt(exception=True).debug("翻页位移测量截图失败")
            return None

    def _scroll_frames_are_stable(
        self, previous: np.ndarray, current: np.ndarray
    ) -> bool:
        """判断两张帧是否已稳定（抽样平均绝对差低于阈值）。"""
        if previous.shape != current.shape:
            return False
        previous_sample = previous[::4, ::4, :3].astype(np.int16)
        current_sample = current[::4, ::4, :3].astype(np.int16)
        return (
            float(np.abs(previous_sample - current_sample).mean())
            <= _SCROLL_STABLE_DIFF_THRESHOLD
        )

    def _capture_settled_scroll_frame(self) -> np.ndarray | None:
        """等待回弹/惯性稳定后抓取翻页后帧。

        触底额外滚动后页面可能回弹；直接用松开鼠标瞬间的帧测量会读到瞬时
        过冲。这里按固定间隔连续抓帧，直到相邻两帧差异足够小，最多等待
        ``_SCROLL_SETTLE_MAX_ATTEMPTS × _SCROLL_SETTLE_POLL_SECONDS`` 秒。
        """
        previous = self._capture_scroll_frame()
        if previous is None:
            return None
        for _attempt in range(_SCROLL_SETTLE_MAX_ATTEMPTS):
            self._window_actions.wait(_SCROLL_SETTLE_POLL_SECONDS)
            current = self._capture_scroll_frame()
            if current is None:
                return previous
            if self._scroll_frames_are_stable(previous, current):
                return current
            previous = current
        logger.debug("翻页后画面在等待上限内未完全稳定，使用最后一帧测量")
        return previous

    def _measure_scroll_displacement(
        self,
        before_frame: np.ndarray,
        after_frame: np.ndarray,
        icon_x_list: list[int],
        icon_y_list: list[int],
        row_height: int,
        final_distance: int,
    ) -> ScrollDisplacement:
        """按本次指令距离给出预期区间，测量翻页前后帧的净位移。

        实际位移不会超过总拖动指令（含额外滚动），也不会小于其约四分之一
        （若指令很小，下限为 0）；区间用于过滤整页翻出时的固定 UI/巧合纹理伪匹配。
        """
        expected_min = max(0, round(final_distance * 0.25))
        expected_max = final_distance + max(16, round(row_height * 0.25))
        return measure_scroll_displacement(
            before_frame,
            after_frame,
            icon_x_list,
            icon_y_list,
            row_height,
            min_displacement=expected_min,
            max_displacement=expected_max,
        )

    def _detect_grid_row_offset(
        self,
        icon_x_list: list[int],
        icon_y_list: list[int],
        row_height: int,
    ) -> int | None:
        """通过检测卡片行之间的暗带（间隙）来估算网格行偏移量。

        原理：游戏界面中，相邻卡片行之间存在约 9px 厚的纯黑暗带（亮度 < 25），
        间距恒定等于 row_height。通过定位暗带的实际 Y 坐标并与期望位置比较，
        即可精确计算出翻页后的行偏移。

        Args:
            icon_x_list: 基质图标列坐标列表（用于确定截图水平范围）。
            icon_y_list: 基质图标行坐标列表（用于计算期望间隙位置）。
            row_height: 相邻行中心的间距（像素）。

        Returns:
            检测到的偏移量（像素），未检测到时返回 None。
        """
        card_half = row_height // 2
        # 期望间隙中心：相邻两行之间，上行底部与下行顶部的中点
        expected_gap_centers: list[float] = []
        for gap_index in range(len(icon_y_list) - 1):
            gap_center = (
                icon_y_list[gap_index]
                + card_half
                + icon_y_list[gap_index + 1]
                - card_half
            ) / 2.0
            expected_gap_centers.append(gap_center)

        if not expected_gap_centers:
            self._debug_emit(
                "gap_detection",
                {
                    "reason": "insufficient_rows",
                    "row_height": row_height,
                    "expected_gap_centers": [],
                },
            )
            logger.debug("跳过间隙检测：不足 2 行")
            return None

        # 截取网格区域（避开左右边缘 UI 干扰，取卡片列跨度内侧）
        x_min = max(0, min(icon_x_list) - 20)
        x_max = max(icon_x_list) + 20 + 1
        client_width, client_height = self._image_source.get_client_size()
        x_max = min(client_width, x_max)

        # 垂直范围：从首行上方到末行下方，留出 margin
        margin = row_height
        y_min = max(0, min(icon_y_list) - margin)
        y_max = min(client_height, max(icon_y_list) + margin + 1)

        if x_max <= x_min or y_max <= y_min:
            self._debug_emit(
                "gap_detection",
                {
                    "reason": "invalid_roi",
                    "row_height": row_height,
                    "expected_gap_centers": [round(c, 1) for c in expected_gap_centers],
                },
            )
            return None

        try:
            screenshot = self._image_source.screenshot(
                Region(Point(x_min, y_min), Point(x_max, y_max))
            )
        except Exception as exc:
            self._debug_emit(
                "gap_detection",
                {
                    "reason": "screenshot_failed",
                    "row_height": row_height,
                    "expected_gap_centers": [round(c, 1) for c in expected_gap_centers],
                    "error": str(exc),
                },
            )
            logger.debug("间隙检测截图失败：{}", exc)
            return None

        if screenshot.size == 0:
            self._debug_emit(
                "gap_detection",
                {
                    "reason": "empty_screenshot",
                    "row_height": row_height,
                    "expected_gap_centers": [round(c, 1) for c in expected_gap_centers],
                },
            )
            return None

        # 计算每行的平均亮度（取 RGB 三通道均值）
        gray = screenshot[:, :, :3].astype(np.float32).mean(axis=(1, 2))

        # 找出亮度低于阈值的暗行
        dark_rows: list[int] = []
        for row_index in range(len(gray)):
            if gray[row_index] < self._GAP_BRIGHTNESS_THRESHOLD:
                dark_rows.append(row_index)

        if not dark_rows:
            self._debug_emit(
                "gap_detection",
                {
                    "reason": "no_dark_rows",
                    "row_height": row_height,
                    "expected_gap_centers": [round(c, 1) for c in expected_gap_centers],
                },
            )
            logger.debug(
                "间隙检测：未找到暗行（阈值={}）", self._GAP_BRIGHTNESS_THRESHOLD
            )
            return None

        # 将连续暗行分组为暗带（间隙），间距超过阈值则断开
        gap_bands: list[tuple[int, int]] = []
        band_start = dark_rows[0]
        band_prev = dark_rows[0]
        for row_index in dark_rows[1:]:
            if row_index - band_prev > self._GAP_BAND_GROUP_DISTANCE:
                gap_bands.append((band_start, band_prev))
                band_start = row_index
            band_prev = row_index
        gap_bands.append((band_start, band_prev))

        # 取每条暗带的中心 Y（转换为截图全局坐标）
        actual_gap_centers = [
            (band_top + band_bottom) / 2.0 + y_min
            for band_top, band_bottom in gap_bands
        ]

        logger.debug(
            "间隙检测：找到 {} 条暗带，y={}，期望 {} 个间隙",
            len(gap_bands),
            [round(c) for c in actual_gap_centers],
            len(expected_gap_centers),
        )

        # 用相对间距过滤噪声暗带：相邻暗带间距应约等于 row_height
        # 这样即使整体偏移很大，只要间距正确就能识别出真正的行间隙
        spacing_tol = self._GAP_SPACING_TOLERANCE
        valid_centers: list[float] = []
        for i in range(len(gap_bands)):
            band_top, band_bottom = gap_bands[i]
            band_center = (band_top + band_bottom) / 2.0 + y_min
            # 检查与前后暗带的间距是否约等于 row_height
            has_valid_neighbor = False
            if i > 0:
                prev_top, prev_bottom = gap_bands[i - 1]
                prev_center = (prev_top + prev_bottom) / 2.0 + y_min
                if abs((band_center - prev_center) - row_height) <= spacing_tol:
                    has_valid_neighbor = True
            if i < len(gap_bands) - 1:
                next_top, next_bottom = gap_bands[i + 1]
                next_center = (next_top + next_bottom) / 2.0 + y_min
                if abs((next_center - band_center) - row_height) <= spacing_tol:
                    has_valid_neighbor = True
            if has_valid_neighbor:
                valid_centers.append(band_center)

        logger.debug(
            "间隙检测：{} 条暗带，y={}，期望 {} 个间隙，{} 条间距有效",
            len(gap_bands),
            [round((t + b) / 2.0 + y_min) for t, b in gap_bands],
            len(expected_gap_centers),
            len(valid_centers),
        )

        if not valid_centers:
            self._debug_emit(
                "gap_detection",
                {
                    "reason": "no_valid_spacing",
                    "row_height": row_height,
                    "expected_gap_centers": [round(c, 1) for c in expected_gap_centers],
                    "actual_gap_centers": [round(c, 1) for c in actual_gap_centers],
                },
            )
            logger.debug(
                "间隙检测：无暗带间距匹配行高（±{}px）",
                spacing_tol,
            )
            return None

        # 对每条有效暗带，找最近的期望间隙，计算偏移量
        offsets: list[float] = []
        for actual_center in valid_centers:
            best_distance = float("inf")
            best_offset = 0.0
            for expected_center in expected_gap_centers:
                distance = abs(actual_center - expected_center)
                if distance < best_distance:
                    best_distance = distance
                    best_offset = actual_center - expected_center
            offsets.append(best_offset)

        if not offsets:
            return None

        # 取中位数作为最终偏移量（抵抗个别异常值）
        offsets.sort()
        median_offset = offsets[len(offsets) // 2]
        result = round(median_offset)

        logger.debug(
            "间隙检测：偏移列表={}，中位数={:.1f}，结果={}",
            [round(o) for o in offsets],
            median_offset,
            result,
        )
        self._debug_emit(
            "gap_detection",
            {
                "reason": "ok",
                "row_height": row_height,
                "expected_gap_centers": [round(c, 1) for c in expected_gap_centers],
                "actual_gap_centers": [round(c, 1) for c in actual_gap_centers],
                "valid_centers": [round(c, 1) for c in valid_centers],
                "offsets": [round(o, 1) for o in offsets],
                "median_offset": round(median_offset, 1),
                "result": result,
            },
        )
        return result

    def _execute_grid_scan(self, stop_event: threading.Event) -> None:
        """
        Actual execution logic for a 9*5 grid pass.
        """
        if not self._window_actions.target_exists:
            logger.info("未找到终末地窗口，停止基质扫描。")
            return

        if self._window_actions.restore():
            self._window_actions.wait(0.5)

        if self._window_actions.activate():
            self._window_actions.wait(0.5)

        if self._window_actions.show():
            # make the window visible in the beginning
            self._window_actions.wait(0.5)

        logger.debug("Made the window visible and active.")

        check_scene_result = check_scene(self._image_source, self.ctx, self._profile)
        if not check_scene_result:
            return

        # 获取当前用户设置的快照，用于接下来的判断
        user_setting = self._user_setting_manager.get_user_setting()

        # 重置武器基质数量统计
        self._weapon_essence_counts = {}
        self._weapon_essence_levels = {}
        self._total_essence_count = 0
        self._quality_rarity_counts = Counter()
        self._skipped_marker_counts = Counter()
        self._skip_exact_level_counts = {}
        self._page_grid_offsets = {}
        self._page_grid_sources = {}
        self._last_scroll_measurement = None
        self._last_scroll_tail_measurement = None
        self._last_scroll_pre_extra_frame = None

        # 初始化冗余清理（实验性）状态
        self._init_cleanup_state(user_setting)

        # 从 profile 初始化已有武器等级，用于同等级跳过判断
        self._init_weapon_levels_from_profile()

        # 创建 ClaimContext（从 profile 初始化最佳等级/计数/相等跳过名额）
        try:
            from endfield_essence_recognizer.api.routes.profiles import (
                get_profile_manager,
            )

            profile = get_profile_manager().get_active_profile()
            self._claim_context = ClaimContext(
                profile.treasure_matrix, user_setting, self.ctx.static_game_data
            )
        except Exception as exc:
            logger.debug("未能创建 ClaimContext: {}", exc)
            self._claim_context = ClaimContext(
                [], user_setting, self.ctx.static_game_data
            )

        icon_x_list = self._profile.essence_icon_x_list
        icon_y_list = self._profile.essence_icon_y_list

        # 单页模式也在扫描前用暗带校准一次 Y 偏移：首屏同样可能因滚动位置
        # 而整体偏上/偏下，直接按配置网格点击会点偏。
        grid_calibration = self._calibrate_page_grid(
            1,
            icon_x_list,
            icon_y_list,
            enabled=user_setting.fix_grid_row_offset_after_page_flip,
            trigger="page_start",
        )
        grid_row_offset = grid_calibration.offset
        effective_y_list = _shift_icon_y_list(icon_y_list, grid_row_offset)
        row_height = icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0

        # 单页模式也先判断末尾空位，避免点击空白格；低置信时按全部占用回退。
        page_occupancy = self._inspect_page_occupancy(
            1,
            icon_x_list,
            effective_y_list,
            row_height,
            grid_row_offset,
        )
        occupied_cells = (
            page_occupancy.occupied_cells
            if page_occupancy.available and page_occupancy.end_of_list
            else None
        )

        # 扫描前检测已锁定基质（开关关闭时为空集）
        skipped_cells = detect_skipped_cells(
            self._image_source,
            self.ctx,
            self._profile,
            user_setting,
            debug_emit=self._debug_callback(),
            page=1,
            reason="page_start",
            grid_row_offset=grid_row_offset,
        )
        self._debug_page_start(
            1,
            skipped_cells,
            single_page=True,
            grid_row_offset=grid_row_offset,
            end_of_list=page_occupancy.end_of_list,
            occupied_count=len(page_occupancy.occupied_cells),
        )

        # 是否自然完成（未被打断）；冗余清理按此区分触发模式
        scan_completed_naturally = False

        for (i, relative_y), (j, relative_x) in itertools.product(
            enumerate(effective_y_list), enumerate(icon_x_list)
        ):
            if not self._window_actions.target_is_active:
                logger.info("终末地窗口不在前台，停止基质扫描。")
                break

            if stop_event.is_set():
                logger.info("基质扫描被中断。")
                break

            if occupied_cells is not None and (i, j) not in occupied_cells:
                # 末尾空位：不点击、不识别、不计数；行优先前缀之后均为空位。
                continue

            marker_label = skipped_cells.get((i, j))
            if marker_label is not None:
                self._skipped_marker_counts[marker_label] += 1
                logger.debug(
                    f"第 {i + 1} 行第 {j + 1} 列的基质{marker_label.value}，跳过。"
                )
                continue

            logger.info(f"正在扫描第 {i + 1} 行第 {j + 1} 列的基质...")

            # 点击基质图标位置
            self._window_actions.click(relative_x, relative_y)
            self._debug_emit(
                "cell_click",
                {"page": 1, "row": i, "col": j, "x": relative_x, "y": relative_y},
            )

            # 等待信息面板加载完成后再识别（时长可由设置调整）
            if not _wait_essence_click_delay(
                self._window_actions,
                _essence_click_wait_seconds(user_setting, self._window_content_kind),
                stop_event,
            ):
                logger.info("基质扫描被中断。")
                break

            # 识别基质信息
            data = self._recognize_essence_with_debug(1, i, j)

            if (
                data.abandon_label == AbandonStatusLabel.MAYBE_ABANDONED
                or data.lock_label == LockStatusLabel.MAYBE_LOCKED
            ):
                self._debug_emit(
                    "cell_uncertain",
                    {
                        "page": 1,
                        "row": i,
                        "col": j,
                        "reason": "锁定或弃用状态无法确定",
                        "abandon_label": data.abandon_label.value,
                        "lock_label": data.lock_label.value,
                    },
                )
                # early continue on uncertain recognition
                continue

            # 预先获取所有武器的优先级排序，传递给 claim 函数
            all_weapon_ids = set(self._weapon_essence_counts.keys()) | set(
                self._weapon_essence_levels.keys()
            )
            for w in self.ctx.static_game_data.list_weapons():
                all_weapon_ids.add(w.weapon_id)
            weapon_priority_order = self._sort_weapons_by_priority(all_weapon_ids)

            # Layer 1: 分类
            classification = classify_essence(
                data, user_setting, self.ctx.static_game_data
            )

            # Layer 2: 认领
            claim_result = self._claim_context.claim(
                classification,
                data,
                user_setting,
                weapon_essence_levels=self._weapon_essence_levels,
                weapon_priority_order=weapon_priority_order,
                static_game_data=self.ctx.static_game_data,
            )

            # Layer 3: 组装 log_message
            evaluation = build_evaluation_result(
                classification,
                claim_result,
                self.ctx.static_game_data,
                user_setting,
                weapon_priority_order=weapon_priority_order,
            )
            actions = decide_actions(data, evaluation, user_setting)
            self._debug_cell_decision(
                1, i, j, classification, claim_result, evaluation, actions
            )

            # 统计基质总数（跳过 SKIP 的基质）
            if evaluation.quality != EssenceQuality.SKIP:
                self._total_essence_count += 1
                self._quality_rarity_counts[(evaluation.quality, data.rarity)] += 1

            # 冗余清理（实验性）：记录本轮判为宝藏的基质
            if self._cleanup_active and evaluation.quality == EssenceQuality.TREASURE:
                self._record_cleanup_claim(claim_result, data, page=1, row=i, col=j)

            # 同步认领结果到引擎
            for weapon_id, levels in claim_result.updated_levels.items():
                self._weapon_essence_levels[weapon_id] = levels
                count = self._claim_context.treasure_counts.get(weapon_id, 0)
                if count > 0:
                    self._weapon_essence_counts[weapon_id] = count

            for weapon_id, levels in claim_result.cascade_updated.items():
                self._weapon_essence_levels[weapon_id] = levels
                count = self._claim_context.treasure_counts.get(weapon_id, 0)
                if count > 0:
                    self._weapon_essence_counts[weapon_id] = count

            # Log the result
            if (
                evaluation.quality == EssenceQuality.TRASH
                and evaluation.matched_weapons
            ):
                logger.opt(colors=True).warning(evaluation.log_message)
            else:
                logger.opt(colors=True).success(evaluation.log_message)

            if evaluation.stop_scan:
                logger.info("已根据设置结束本次基质扫描。")
                stop_event.set()
                break

            # Execute actions
            for action in actions:
                if action.type == ActionType.CLICK_LOCK:
                    pos = self._profile.LOCK_BUTTON_POS
                    self._window_actions.click(pos.x, pos.y)
                elif action.type == ActionType.CLICK_ABANDON:
                    pos = self._profile.DEPRECATE_BUTTON_POS
                    self._window_actions.click(pos.x, pos.y)

                self._window_actions.wait(0.3)
                logger.opt(colors=True).success(
                    f"<LIGHT-YELLOW><bold>{action.log_message}</></>"
                )

        else:
            # 扫描完成
            logger.info("基质扫描完成")
            scan_completed_naturally = True

        # 冗余清理（实验性）：按触发模式执行
        self._maybe_run_cleanup(scan_completed_naturally, stop_event, user_setting)

        # 输出武器基质数量统计
        self._log_scan_summary()
        display_counts = self._get_display_essence_counts()
        if display_counts:
            # 按 稀有度降序 武器ID 排序
            def sort_key(item: tuple[WeaponId, int]) -> tuple[int, WeaponId]:
                weapon_id, _ = item
                weapon = self.ctx.static_game_data.get_weapon(weapon_id)
                # 负数使稀有度按降序排序
                rarity = -weapon.rarity if weapon else 0
                return (rarity, weapon_id)

            sorted_counts = sorted(display_counts.items(), key=sort_key)

            logger.info("武器基质数量统计：")
            for weapon_id, count in sorted_counts:
                weapon = self.ctx.static_game_data.get_weapon(weapon_id)
                if weapon:
                    weapon_type = self.ctx.static_game_data.get_weapon_type(
                        weapon.weapon_type
                    )
                    type_name = weapon_type.name if weapon_type else "未知类型"
                    rarity_color = self.ctx.static_game_data.get_rarity_color(
                        weapon.rarity
                    )
                    logger.opt(colors=True).info(
                        f"  <fg {rarity_color}><bold>{weapon.name}（{weapon.rarity}★ {type_name}）</></>: {count} 个基质"
                    )
                else:
                    logger.opt(colors=True).info(
                        f"  <bold>{weapon_id}</>: {count} 个基质"
                    )
        elif self._total_essence_count > 0:
            # 扫描了基质但没有匹配到任何武器
            logger.info("没有匹配到任何非垃圾武器。")


class DraggableScannerEngine(ScannerEngine):
    """
    支持拖拽翻页的基质扫描器引擎。

    继承自 ScannerEngine，添加了自动翻页功能：
    - 通过拖拽操作实现翻页
    - 检测滚动条位置判断是否到达底部
    - 支持翻页前后去重（避免重复扫描）
    """

    def _execute_grid_scan(self, stop_event: threading.Event) -> None:
        """
        执行带拖拽翻页的网格扫描。
        """
        if not self._window_actions.target_exists:
            logger.info("未找到终末地窗口，停止基质扫描。")
            return

        if self._window_actions.restore():
            self._window_actions.wait(0.5)

        if self._window_actions.activate():
            self._window_actions.wait(0.5)

        if self._window_actions.show():
            self._window_actions.wait(0.5)

        logger.debug("Made the window visible and active.")

        check_scene_result = check_scene(self._image_source, self.ctx, self._profile)
        if not check_scene_result:
            return

        # 获取当前用户设置的快照
        user_setting = self._user_setting_manager.get_user_setting()

        # 重置武器基质数量统计
        self._weapon_essence_counts = {}
        self._weapon_essence_levels = {}
        self._total_essence_count = 0
        self._quality_rarity_counts = Counter()
        self._skipped_marker_counts = Counter()
        self._skip_exact_level_counts = {}
        self._page_grid_offsets = {}
        self._page_grid_sources = {}
        self._last_scroll_measurement = None
        self._last_scroll_tail_measurement = None
        self._last_scroll_pre_extra_frame = None
        # 重置已扫描基质指纹集合（用于翻页去重检测）
        self._scanned_essence_hashes: set[str] = set()

        # 初始化冗余清理（实验性）状态
        self._init_cleanup_state(user_setting)

        # 从 profile 初始化已有武器等级，用于同等级跳过判断
        self._init_weapon_levels_from_profile()

        # 创建 ClaimContext（从 profile 初始化最佳等级/计数/相等跳过名额）
        try:
            from endfield_essence_recognizer.api.routes.profiles import (
                get_profile_manager,
            )

            profile = get_profile_manager().get_active_profile()
            self._claim_context = ClaimContext(
                profile.treasure_matrix, user_setting, self.ctx.static_game_data
            )
        except Exception as exc:
            logger.debug("未能创建 ClaimContext: {}", exc)
            self._claim_context = ClaimContext(
                [], user_setting, self.ctx.static_game_data
            )

        # 检查是否启用自动翻页
        auto_page_flip = user_setting.auto_page_flip
        if not auto_page_flip:
            logger.info("自动翻页已关闭，将只扫描当前页。")
            # 调用父类的单页扫描逻辑
            super()._execute_grid_scan(stop_event)
            return

        icon_x_list = self._profile.essence_icon_x_list
        icon_y_list = self._profile.essence_icon_y_list

        # 获取拖动配置
        drag_start = self._profile.DRAG_START_POS
        drag_end = self._profile.DRAG_END_POS

        # 获取滚动条检测配置
        scrollbar_pos = self._profile.SCROLLBAR_CHECK_POS

        page_count = 0
        is_last_page = False
        max_pages = 100  # 最大页数限制，防止无限循环

        # 是否自然完成（扫到最后一页）；冗余清理按此区分触发模式
        scan_completed_naturally = False

        # 初始化渐进拖动相关变量
        progressive_drag_distance = 0
        max_drag_distance = (
            int((drag_end.x - drag_start.x) ** 2 + (drag_end.y - drag_start.y) ** 2)
            ** 0.5
        )
        total_rows = len(icon_y_list)

        while not stop_event.is_set() and page_count < max_pages:
            page_count += 1
            logger.info(f"开始扫描第 {page_count} 页基质...")
            self._cleanup_page_index = page_count
            if page_count > 1:
                self._cleanup_flipped_pages = True
            scroll_last_page = is_last_page
            row_height = icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0

            # 翻页/行对齐完成后，以当前页暗带重新校准有效网格 Y；首屏也校准，
            # 因为初始滚动位置同样可能让整页相对配置网格偏移。末页触底可能
            # 欠滚动任意相位，若有有效实测净位移，则用它锚定行对齐的偏移。
            expected_grid_offset = self._expected_grid_offset_for_page(
                page_count,
                row_height,
                scroll_last_page,
                user_setting,
            )
            grid_calibration = self._calibrate_page_grid(
                page_count,
                icon_x_list,
                icon_y_list,
                enabled=user_setting.fix_grid_row_offset_after_page_flip,
                trigger="page_start",
                expected_offset=expected_grid_offset,
            )
            grid_row_offset = grid_calibration.offset
            effective_y_list = _shift_icon_y_list(icon_y_list, grid_row_offset)

            # 页面内容稳定后判断卡片占用；末尾空位不点击，并视为列表末尾。
            page_occupancy = self._inspect_page_occupancy(
                page_count,
                icon_x_list,
                effective_y_list,
                row_height,
                grid_row_offset,
            )
            occupied_cells = (
                page_occupancy.occupied_cells
                if page_occupancy.available and page_occupancy.end_of_list
                else None
            )
            page_is_last = scroll_last_page or page_occupancy.end_of_list

            # 本页开始扫描前检测已锁定基质（翻页拖动已完成，页面内容已稳定）
            skipped_cells = detect_skipped_cells(
                self._image_source,
                self.ctx,
                self._profile,
                user_setting,
                debug_emit=self._debug_callback(),
                page=page_count,
                reason="page_start",
                grid_row_offset=grid_row_offset,
            )
            self._debug_page_start(
                page_count,
                skipped_cells,
                is_last_page=page_is_last,
                grid_row_offset=grid_row_offset,
                end_of_list=page_occupancy.end_of_list,
                occupied_count=len(page_occupancy.occupied_cells),
            )

            if scroll_last_page and page_count > 1:
                # 最后一页：整帧实测与额外滚动段补测同时校验。两页无重叠时整帧
                # 可能测不到，也可能在卡片行高度周期下匹配到差整行的伪位移；
                # 整帧无效或与补测给出的滚动行数冲突时采用补测，都不可用才回退
                # 指令距离。
                row_height = (
                    icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0
                )
                last_measurement = self._last_scroll_measurement
                full_displacement: int | None = None
                if last_measurement is not None and last_measurement.valid:
                    full_displacement = last_measurement.displacement
                tail_measurement = self._last_scroll_tail_measurement
                extra_drag = self._last_scroll_extra_drag
                raw_drag = max(
                    0,
                    progressive_drag_distance
                    - (extra_drag if extra_drag is not None else 0),
                )

                # 先算额外段补测候选：整帧无效或行数冲突时采用，否则仅用于校验。
                tail_estimate_candidate: dict[str, int] | None = None
                previous_offset = self._page_grid_offsets.get(page_count - 1)
                previous_source = self._page_grid_sources.get(page_count - 1)
                if (
                    row_height > 0
                    and tail_measurement is not None
                    and tail_measurement.valid
                    and tail_measurement.displacement is not None
                    and previous_offset is not None
                    and previous_source in ("dark_bands", "measured_shift")
                    and grid_calibration.source in ("dark_bands", "measured_shift")
                ):
                    estimate = _estimate_displacement_from_tail(
                        previous_offset,
                        grid_row_offset,
                        raw_drag,
                        tail_measurement.displacement,
                        row_height,
                    )
                    if estimate is not None:
                        pre_extra, total_displacement = estimate
                        tail_estimate_candidate = {
                            "previous_offset": previous_offset,
                            "current_offset": grid_row_offset,
                            "raw_drag": raw_drag,
                            "pre_extra_displacement": pre_extra,
                            "tail_displacement": tail_measurement.displacement,
                            "total_displacement": total_displacement,
                        }

                measured_displacement: int | None = full_displacement
                tail_estimate: dict[str, int] | None = None
                fallback_reason: str | None = None
                measurement_conflict = False
                if full_displacement is not None:
                    # 整帧与补测给出的滚动行数不一致时优先采用补测值；两者只差
                    # 1~2px 的取整误差不视为冲突，避免恰好落在行高整数倍附近时误判。
                    row_count_conflict = False
                    if tail_estimate_candidate is not None:
                        agreement_tolerance = max(
                            MIN_CLUSTER_TOLERANCE,
                            round(CLUSTER_TOLERANCE_RATIO * row_height),
                        )
                        row_count_conflict = abs(
                            full_displacement
                            - tail_estimate_candidate["total_displacement"]
                        ) > agreement_tolerance and math.ceil(
                            full_displacement / row_height
                        ) != math.ceil(
                            tail_estimate_candidate["total_displacement"] / row_height
                        )
                    if row_count_conflict and tail_estimate_candidate is not None:
                        measured_displacement = tail_estimate_candidate[
                            "total_displacement"
                        ]
                        tail_estimate = tail_estimate_candidate
                        calculation = "measured_tail"
                        measurement_conflict = True
                    else:
                        calculation = "measured"
                else:
                    fallback_reason = (
                        last_measurement.reason
                        if last_measurement is not None
                        else "measurement_not_available"
                    )
                    if tail_estimate_candidate is not None:
                        measured_displacement = tail_estimate_candidate[
                            "total_displacement"
                        ]
                        tail_estimate = tail_estimate_candidate
                        calculation = "measured_tail"
                    else:
                        calculation = "command_fallback"
                skip_rows = self._calculate_skip_rows(
                    progressive_drag_distance,
                    row_height,
                    total_rows,
                    measured_displacement=measured_displacement,
                    extra_drag=extra_drag,
                )
                scrolled_rows = max(0, total_rows - skip_rows)
                start_row = max(0, min(skip_rows, total_rows - 1))
                if calculation == "measured":
                    logger.info(
                        "最后一页：实测净位移 {}px（滚动 {} 行），跳过前 {} 行已扫描基质"
                        "（指令距离 {}px，完整页 {:.0f}px）",
                        measured_displacement,
                        scrolled_rows,
                        start_row,
                        progressive_drag_distance,
                        max_drag_distance,
                    )
                elif (
                    measurement_conflict
                    and full_displacement is not None
                    and tail_estimate is not None
                ):
                    logger.info(
                        "最后一页：整帧实测 {}px（{} 行）与额外段补测 {}px（{} 行）"
                        "冲突，采用补测值，跳过前 {} 行已扫描基质"
                        "（指令距离 {}px，完整页 {:.0f}px）",
                        full_displacement,
                        math.ceil(full_displacement / row_height),
                        tail_estimate["total_displacement"],
                        math.ceil(tail_estimate["total_displacement"] / row_height),
                        start_row,
                        progressive_drag_distance,
                        max_drag_distance,
                    )
                elif tail_estimate is not None:
                    logger.info(
                        "最后一页：整帧实测不可用（{}），额外滚动段实测 {}px、"
                        "原始拖动 {}px，估计净位移 {}px（滚动 {} 行），"
                        "跳过前 {} 行已扫描基质（完整页 {:.0f}px）",
                        fallback_reason,
                        tail_estimate["tail_displacement"],
                        raw_drag,
                        measured_displacement,
                        scrolled_rows,
                        start_row,
                        max_drag_distance,
                    )
                else:
                    logger.info(
                        "最后一页：实测位移不可用（{}），按指令距离 {}px 估算，"
                        "跳过前 {} 行已扫描基质（完整页 {:.0f}px）",
                        fallback_reason,
                        progressive_drag_distance,
                        start_row,
                        max_drag_distance,
                    )
                self._debug_emit(
                    "last_page_skip_rows",
                    {
                        "page": page_count,
                        "actual_drag": progressive_drag_distance,
                        "extra_drag": extra_drag,
                        "raw_drag": raw_drag,
                        "row_height": row_height,
                        "total_rows": total_rows,
                        "skip_rows": skip_rows,
                        "start_row": start_row,
                        "grid_row_offset": grid_row_offset,
                        "measured_displacement": measured_displacement,
                        "scrolled_rows": scrolled_rows,
                        "calculation": calculation,
                        "fallback": calculation == "command_fallback",
                        "fallback_reason": fallback_reason,
                        "measurement_conflict": measurement_conflict,
                        "measurement": (
                            last_measurement.to_debug_dict()
                            if last_measurement is not None
                            else None
                        ),
                        "tail_measurement": (
                            tail_measurement.to_debug_dict()
                            if tail_measurement is not None
                            else None
                        ),
                        "tail_estimate": tail_estimate,
                    },
                )
                self._scan_current_page(
                    stop_event,
                    user_setting,
                    icon_x_list,
                    effective_y_list,
                    start_row_index=start_row,
                    skipped_cells=skipped_cells,
                    occupied_cells=occupied_cells,
                )
            elif page_count > 1:
                # 非首页：先扫描第一行（含操作），检测是否全部重复。
                # 冗余清理：过冲检测首行先不入账——若确认过冲并执行 3/4 行
                # 校正，该 pass 的位置记录作废，回滚账本；该页校正后的网格
                # 偏移记入 _cleanup_corrected_pages，清理导航时重放校正。
                cleanup_snapshot = self._cleanup_records_snapshot()
                all_dup = self._scan_single_row(
                    0,
                    stop_event,
                    user_setting,
                    icon_x_list,
                    effective_y_list,
                    skipped_cells,
                    occupied_cells=occupied_cells,
                )
                self._debug_emit(
                    "first_row_check",
                    {
                        "page": page_count,
                        "all_duplicate": all_dup,
                        "overscroll_correction_enabled": user_setting.fix_page_flip_overscroll,
                    },
                )
                if all_dup and user_setting.fix_page_flip_overscroll:
                    self._cleanup_records_rollback(cleanup_snapshot)
                    self._cleanup_corrected_pages.add(page_count)
                    row_height = (
                        icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0
                    )
                    adjust_distance = round(row_height * 3 / 4)
                    self._correct_overscroll(drag_start, adjust_distance)
                    logger.info(
                        "检测到第一行为重复基质，已向上微调 3/4 行，重新扫描第一行"
                    )
                    self._debug_emit(
                        "overscroll_correction",
                        {
                            "page": page_count,
                            "reason": "duplicate_first_row",
                            "row_height": row_height,
                            "adjust_distance": adjust_distance,
                        },
                        self._debug_capture_frame(),
                    )
                    # 3/4 行微调改变了页面内容位置，需重新校准有效网格
                    grid_calibration = self._calibrate_page_grid(
                        page_count,
                        icon_x_list,
                        icon_y_list,
                        enabled=user_setting.fix_grid_row_offset_after_page_flip,
                        trigger="overscroll_correction",
                    )
                    grid_row_offset = grid_calibration.offset
                    effective_y_list = _shift_icon_y_list(icon_y_list, grid_row_offset)
                    page_occupancy = self._inspect_page_occupancy(
                        page_count,
                        icon_x_list,
                        effective_y_list,
                        row_height,
                        grid_row_offset,
                        trigger="overscroll_correction",
                    )
                    occupied_cells = (
                        page_occupancy.occupied_cells
                        if page_occupancy.available and page_occupancy.end_of_list
                        else None
                    )
                    page_is_last = scroll_last_page or page_occupancy.end_of_list
                    # 微调改变了页面内容位置，锁定角标随之移动，必须重新检测
                    skipped_cells = detect_skipped_cells(
                        self._image_source,
                        self.ctx,
                        self._profile,
                        user_setting,
                        debug_emit=self._debug_callback(),
                        page=page_count,
                        reason="overscroll_correction",
                        grid_row_offset=grid_row_offset,
                    )
                    self._debug_emit(
                        "skip_markers_recheck",
                        {
                            "page": page_count,
                            "skipped_cells": [
                                {"row": row, "col": col, "label": label.value}
                                for (row, col), label in sorted(skipped_cells.items())
                            ],
                            "reason": "overscroll_correction",
                            "grid_row_offset": grid_row_offset,
                            "end_of_list": page_occupancy.end_of_list,
                            "occupied_count": len(page_occupancy.occupied_cells),
                        },
                        self._debug_capture_frame(),
                    )
                    self._scan_single_row(
                        0,
                        stop_event,
                        user_setting,
                        icon_x_list,
                        effective_y_list,
                        skipped_cells,
                        occupied_cells=occupied_cells,
                    )
                elif all_dup:
                    logger.debug(
                        "Skip page flip overscroll correction: disabled by user setting"
                    )
                # 扫描剩余行（第 2-5 行）
                self._scan_current_page(
                    stop_event,
                    user_setting,
                    icon_x_list,
                    effective_y_list,
                    start_row_index=1,
                    skipped_cells=skipped_cells,
                    occupied_cells=occupied_cells,
                )
            else:
                # 首页：从第一行开始扫描
                self._scan_current_page(
                    stop_event,
                    user_setting,
                    icon_x_list,
                    effective_y_list,
                    start_row_index=0,
                    skipped_cells=skipped_cells,
                    occupied_cells=occupied_cells,
                )

            # 如果已经扫描完最后一页，停止扫描
            if page_is_last:
                if scroll_last_page:
                    logger.info("已扫描完最后一页，基质扫描完成。")
                else:
                    logger.info("检测到末尾空位，本页即列表末尾，基质扫描完成。")
                scan_completed_naturally = True
                break

            # 检查停止事件
            if stop_event.is_set():
                logger.info("基质扫描被中断，停止翻页操作。")
                break

            # 执行渐进式拖动翻页
            logger.info("开始渐进式拖动翻页...")
            row_height = icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0
            # 翻页前稳定帧：既用于调试，也用于末页时测量实际净位移。
            before_scroll_frame = (
                self._capture_scroll_frame()
                if (row_height > 0 or getattr(self, "_debug_sink", None) is not None)
                else None
            )
            if getattr(self, "_debug_sink", None) is not None:
                self._debug_emit(
                    "scroll_start",
                    {
                        "page": page_count,
                        "drag_start": {"x": drag_start.x, "y": drag_start.y},
                        "drag_end": {"x": drag_end.x, "y": drag_end.y},
                        "step": 50,
                        "max_drag": max_drag_distance,
                        "row_height": row_height,
                        "scrollbar_check_pos": (
                            {"x": scrollbar_pos.x, "y": scrollbar_pos.y}
                            if scrollbar_pos is not None
                            else None
                        ),
                        "row_alignment_enabled": user_setting.fix_grid_row_offset_after_page_flip,
                        "grid_row_offset": grid_row_offset,
                    },
                    before_scroll_frame,
                )
            self._last_scroll_measurement = None
            self._last_scroll_tail_measurement = None
            self._last_scroll_pre_extra_frame = None
            progressive_drag_distance, is_last_page = self._progressive_drag(
                drag_start,
                drag_end,
                scrollbar_pos,
                stop_event,
                step=50,  # 每次拖动50像素
                max_drag=max_drag_distance,
                row_height=row_height,
                page=page_count,
            )
            tail_measurement: ScrollDisplacement | None = None
            if is_last_page:
                # 触底后页面可能回弹；等画面稳定后再抓帧测量与展示。
                after_scroll_frame = (
                    self._capture_settled_scroll_frame()
                    if (
                        row_height > 0 or getattr(self, "_debug_sink", None) is not None
                    )
                    else None
                )
                if (
                    row_height > 0
                    and before_scroll_frame is not None
                    and after_scroll_frame is not None
                ):
                    self._last_scroll_measurement = self._measure_scroll_displacement(
                        before_scroll_frame,
                        after_scroll_frame,
                        icon_x_list,
                        icon_y_list,
                        row_height,
                        progressive_drag_distance,
                    )
                    if self._last_scroll_measurement.valid:
                        logger.info(
                            "翻页净位移实测 {}px（{} 条带支持，最高分 {:.3f}）；指令距离 {}px",
                            self._last_scroll_measurement.displacement,
                            self._last_scroll_measurement.support,
                            self._last_scroll_measurement.peak_score,
                            progressive_drag_distance,
                        )
                    else:
                        logger.info(
                            "翻页净位移测量不可用（{}），尝试用额外滚动段实测补全",
                            self._last_scroll_measurement.reason,
                        )
                elif row_height > 0:
                    logger.info("翻页净位移缺少前/后帧，尝试用额外滚动段实测补全")

                # 额外滚动段前后仍有重叠行，可单独实测这段位移：整页翻出时整帧
                # 配准可能失败，也可能在卡片行高度周期下匹配到差整行的伪位移，
                # 因此末页总是同时测额外段，供跳行前补测与行数校验。
                # 总位移由“原始段 + 额外段”拼出，原始段位移由页偏移同余关系确定
                # （见 _estimate_displacement_from_tail）。
                full_valid = (
                    self._last_scroll_measurement is not None
                    and self._last_scroll_measurement.valid
                )
                pre_extra_frame = self._last_scroll_pre_extra_frame
                extra_drag = self._last_scroll_extra_drag
                if (
                    row_height > 0
                    and pre_extra_frame is not None
                    and after_scroll_frame is not None
                    and extra_drag
                ):
                    tail_measurement = self._measure_scroll_displacement(
                        pre_extra_frame,
                        after_scroll_frame,
                        icon_x_list,
                        icon_y_list,
                        row_height,
                        extra_drag,
                    )
                    self._last_scroll_tail_measurement = tail_measurement
                    if tail_measurement.valid:
                        logger.info(
                            "额外滚动段实测 {}px（{} 条带支持，最高分 {:.3f}）；额外滚动指令 {}px",
                            tail_measurement.displacement,
                            tail_measurement.support,
                            tail_measurement.peak_score,
                            extra_drag,
                        )
                    elif full_valid:
                        logger.info(
                            "额外滚动段净位移测量不可用（{}）；末页跳行将校验后使用整帧实测结果",
                            tail_measurement.reason,
                        )
                    else:
                        logger.info(
                            "额外滚动段净位移测量也不可用（{}），末页跳行将回退指令距离",
                            tail_measurement.reason,
                        )
                # 额外滚动前的帧只在本次测量中使用，避免长期占用内存
                self._last_scroll_pre_extra_frame = None
            else:
                after_scroll_frame = self._debug_capture_frame()

            measured_displacement: int | None = None
            if (
                self._last_scroll_measurement is not None
                and self._last_scroll_measurement.valid
            ):
                measured_displacement = self._last_scroll_measurement.displacement
            measurement_payload = (
                self._last_scroll_measurement.to_debug_dict()
                if self._last_scroll_measurement is not None
                else None
            )
            tail_measurement_payload = (
                tail_measurement.to_debug_dict()
                if tail_measurement is not None
                else None
            )
            self._debug_emit(
                "scroll_after",
                {
                    "page": page_count + 1,
                    "from_page": page_count,
                    "actual_distance": progressive_drag_distance,
                    "is_last_page": is_last_page,
                    "stop_requested": stop_event.is_set(),
                    "row_alignment_enabled": user_setting.fix_grid_row_offset_after_page_flip,
                    "measured_displacement": measured_displacement,
                    "measurement": measurement_payload,
                    "tail_measurement": tail_measurement_payload,
                },
                after_scroll_frame,
            )

            if is_last_page:
                logger.info(
                    f"检测到滚动条到底，已渐进滚动 {progressive_drag_distance}px，下一页将是最后一页。"
                )
            else:
                if user_setting.fix_grid_row_offset_after_page_flip:
                    self._align_grid_rows_after_drag(
                        drag_start, icon_x_list, icon_y_list
                    )
                else:
                    self._debug_emit(
                        "row_alignment",
                        {"offset": None, "applied": 0, "reason": "disabled_by_setting"},
                    )
                    logger.debug(
                        "Skip row alignment after page drag: disabled by user setting"
                    )
                if scrollbar_pos and self._check_scrollbar_at_bottom(scrollbar_pos):
                    is_last_page = True
                    logger.info("行对齐微调后检测到滚动条到底，下一页将作为最后一页。")

        if page_count >= max_pages:
            logger.info(f"已达到最大页数限制 ({max_pages})，扫描停止。")

        # 冗余清理（实验性）：按触发模式执行
        self._maybe_run_cleanup(scan_completed_naturally, stop_event, user_setting)

        logger.info("基质扫描完成。")

        # 输出武器基质数量统计
        self._log_scan_summary()
        display_counts = self._get_display_essence_counts()
        if display_counts:
            # 按 稀有度降序 武器ID 排序
            def sort_key(item: tuple[WeaponId, int]) -> tuple[int, WeaponId]:
                weapon_id, _ = item
                weapon = self.ctx.static_game_data.get_weapon(weapon_id)
                # 负数使稀有度按降序排序
                rarity = -weapon.rarity if weapon else 0
                return (rarity, weapon_id)

            sorted_counts = sorted(display_counts.items(), key=sort_key)

            logger.info("武器基质数量统计：")
            for weapon_id, count in sorted_counts:
                weapon = self.ctx.static_game_data.get_weapon(weapon_id)
                if weapon:
                    weapon_type = self.ctx.static_game_data.get_weapon_type(
                        weapon.weapon_type
                    )
                    type_name = weapon_type.name if weapon_type else "未知类型"
                    rarity_color = self.ctx.static_game_data.get_rarity_color(
                        weapon.rarity
                    )
                    logger.opt(colors=True).info(
                        f"  <fg {rarity_color}><bold>{weapon.name}（{weapon.rarity}★ {type_name}）</></>: {count} 个基质"
                    )
                else:
                    logger.opt(colors=True).info(
                        f"  <bold>{weapon_id}</>: {count} 个基质"
                    )
        elif self._total_essence_count > 0:
            # 扫描了基质但没有匹配到任何武器
            logger.info("没有匹配到任何非垃圾武器。")

    def _scan_current_page(
        self,
        stop_event: threading.Event,
        user_setting: UserSetting,
        icon_x_list: list[int],
        icon_y_list: list[int],
        start_row_index: int = 0,
        skipped_cells: dict[tuple[int, int], SkipMarkerLabel] | None = None,
        *,
        occupied_cells: frozenset[tuple[int, int]] | set[tuple[int, int]] | None = None,
    ) -> None:
        """
        扫描当前页的所有基质。

        Args:
            start_row_index: 开始扫描的行索引（0表示从第一行开始）
            skipped_cells: 本页要跳过的格子及其标记类型
                （0 起算的 ``(row, col)`` -> ``SkipMarkerLabel``），
                这些格子直接跳过点击与识别。
            occupied_cells: 本页按卡片占用检测得到的可点击格集合；为 ``None``
                时不做空位过滤（低置信回退）。集合是行优先前缀，遇到集合外的
                格子即停止该行剩余格与后续行。
        """
        skipped_cells = skipped_cells or {}
        page = getattr(self, "_cleanup_page_index", 1)

        # 从指定行开始扫描
        rows_to_scan = list(enumerate(icon_y_list))[start_row_index:]

        for i, relative_y in rows_to_scan:
            for j, relative_x in enumerate(icon_x_list):
                if not self._window_actions.target_is_active:
                    logger.info("终末地窗口不在前台，停止基质扫描。")
                    return

                if stop_event.is_set():
                    logger.info("基质扫描被中断。")
                    return

                if occupied_cells is not None and (i, j) not in occupied_cells:
                    # 行优先前缀之后均为末尾空位，本行剩余格与后续行都不点击。
                    break

                marker_label = skipped_cells.get((i, j))
                if marker_label is not None:
                    self._skipped_marker_counts[marker_label] += 1
                    logger.debug(
                        f"第 {i + 1} 行第 {j + 1} 列的基质{marker_label.value}，跳过。"
                    )
                    continue

                logger.info(f"正在扫描第 {i + 1} 行第 {j + 1} 列的基质...")

                # 点击基质图标位置
                self._window_actions.click(relative_x, relative_y)
                self._debug_emit(
                    "cell_click",
                    {
                        "page": page,
                        "row": i,
                        "col": j,
                        "x": relative_x,
                        "y": relative_y,
                    },
                )
                if not _wait_essence_click_delay(
                    self._window_actions,
                    _essence_click_wait_seconds(
                        user_setting, self._window_content_kind
                    ),
                    stop_event,
                ):
                    logger.info("基质扫描被中断。")
                    return

                # 识别基质信息
                data = self._recognize_essence_with_debug(page, i, j)

                if (
                    data.abandon_label == AbandonStatusLabel.MAYBE_ABANDONED
                    or data.lock_label == LockStatusLabel.MAYBE_LOCKED
                ):
                    self._debug_emit(
                        "cell_uncertain",
                        {
                            "page": page,
                            "row": i,
                            "col": j,
                            "reason": "锁定或弃用状态无法确定",
                            "abandon_label": data.abandon_label.value,
                            "lock_label": data.lock_label.value,
                        },
                    )
                    continue

                # 记录基质指纹用于翻页去重检测
                fingerprint = self._get_essence_hash(data)
                self._scanned_essence_hashes.add(fingerprint)

                # 预先获取所有武器的优先级排序，传递给 evaluate 函数
                all_weapon_ids = set(self._weapon_essence_counts.keys()) | set(
                    self._weapon_essence_levels.keys()
                )
                for w in self.ctx.static_game_data.list_weapons():
                    all_weapon_ids.add(w.weapon_id)
                weapon_priority_order = self._sort_weapons_by_priority(all_weapon_ids)

                # Layer 1: 分类
                classification = classify_essence(
                    data, user_setting, self.ctx.static_game_data
                )

                # Layer 2: 认领
                claim_result = self._claim_context.claim(
                    classification,
                    data,
                    user_setting,
                    weapon_essence_levels=self._weapon_essence_levels,
                    weapon_priority_order=weapon_priority_order,
                    static_game_data=self.ctx.static_game_data,
                )

                # Layer 3: 组装 log_message
                evaluation = build_evaluation_result(
                    classification,
                    claim_result,
                    self.ctx.static_game_data,
                    user_setting,
                    weapon_priority_order=weapon_priority_order,
                )
                actions = decide_actions(data, evaluation, user_setting)
                self._debug_cell_decision(
                    page,
                    i,
                    j,
                    classification,
                    claim_result,
                    evaluation,
                    actions,
                    fingerprint=fingerprint,
                )

                # 统计基质总数（跳过 SKIP 的基质）
                if evaluation.quality != EssenceQuality.SKIP:
                    self._total_essence_count += 1
                    self._quality_rarity_counts[(evaluation.quality, data.rarity)] += 1

                # 冗余清理（实验性）：记录本轮判为宝藏的基质
                if (
                    self._cleanup_active
                    and evaluation.quality == EssenceQuality.TREASURE
                ):
                    self._record_cleanup_claim(
                        claim_result,
                        data,
                        page=self._cleanup_page_index,
                        row=i,
                        col=j,
                    )

                # 同步认领结果到引擎
                for weapon_id, levels in claim_result.updated_levels.items():
                    self._weapon_essence_levels[weapon_id] = levels
                    count = self._claim_context.treasure_counts.get(weapon_id, 0)
                    if count > 0:
                        self._weapon_essence_counts[weapon_id] = count

                for weapon_id, levels in claim_result.cascade_updated.items():
                    self._weapon_essence_levels[weapon_id] = levels
                    count = self._claim_context.treasure_counts.get(weapon_id, 0)
                    if count > 0:
                        self._weapon_essence_counts[weapon_id] = count

                if (
                    evaluation.quality == EssenceQuality.TRASH
                    and evaluation.matched_weapons
                ):
                    logger.opt(colors=True).warning(evaluation.log_message)
                else:
                    logger.opt(colors=True).success(evaluation.log_message)

                if evaluation.stop_scan:
                    logger.info("已根据设置结束本次基质扫描。")
                    stop_event.set()
                    return

                for action in actions:
                    if action.type == ActionType.CLICK_LOCK:
                        pos = self._profile.LOCK_BUTTON_POS
                        self._window_actions.click(pos.x, pos.y)
                    elif action.type == ActionType.CLICK_ABANDON:
                        pos = self._profile.DEPRECATE_BUTTON_POS
                        self._window_actions.click(pos.x, pos.y)

                    self._window_actions.wait(0.3)
                    logger.opt(colors=True).success(
                        f"<LIGHT-YELLOW><bold>{action.log_message}</></>"
                    )

    def _scrollbar_check_roi(self, check_pos: Point) -> Region:
        """构造滚动条亮点的检测区域。

        横向半宽与纵向半高见 ``_SCROLLBAR_SEARCH_HALF_WIDTH`` /
        ``_SCROLLBAR_SEARCH_HALF_HEIGHT`` 的说明。

        Args:
            check_pos: 检测位置（逻辑像素坐标）

        Returns:
            待截图的检测区域
        """
        return Region(
            Point(
                check_pos.x - _SCROLLBAR_SEARCH_HALF_WIDTH,
                check_pos.y - _SCROLLBAR_SEARCH_HALF_HEIGHT,
            ),
            Point(
                check_pos.x + _SCROLLBAR_SEARCH_HALF_WIDTH + 1,
                check_pos.y + _SCROLLBAR_SEARCH_HALF_HEIGHT + 1,
            ),
        )

    def _check_scrollbar_at_bottom(self, check_pos: Point) -> bool:
        """
        检测滚动条是否已到达底部。

        在像素区域内检测是否有亮点（RGB 都高于 100），
        如果检测到亮点则认为是滚动条，表明已到达底部。

        Args:
            check_pos: 检测位置（像素坐标）

        Returns:
            True 如果检测到滚动条（已到达底部），False 否则
        """
        try:
            screenshot = self._image_source.screenshot(
                self._scrollbar_check_roi(check_pos)
            )

            # 在区域内查找是否有亮点（BGR 三通道都高于 100）
            has_bright = bool(np.any(np.all(screenshot[:, :, :3] > 100, axis=2)))
            if has_bright:
                logger.info(f"检测到滚动条亮点 at ({check_pos.x}, {check_pos.y})")
                return True

            logger.debug(f"未检测到滚动条亮点 at ({check_pos.x}, {check_pos.y})")
            return False

        except Exception as e:
            logger.warning(f"滚动条检测失败: {e}")
            return False

    def _check_scrollbar_at_top(self) -> bool:
        """检测滚动条是否已回到顶部（冗余清理回页首用）。

        与 _check_scrollbar_at_bottom 对称：检测 SCROLLBAR_TOP_CHECK_POS
        附近是否有亮点（滑块顶端），有则说明已滚动到第一页。
        """
        check_pos = self._profile.SCROLLBAR_TOP_CHECK_POS
        try:
            screenshot = self._image_source.screenshot(
                self._scrollbar_check_roi(check_pos)
            )

            has_bright = bool(np.any(np.all(screenshot[:, :, :3] > 100, axis=2)))
            if has_bright:
                logger.debug(f"检测到滚动条顶部亮点 at ({check_pos.x}, {check_pos.y})")
                return True

            logger.debug(f"未检测到滚动条顶部亮点 at ({check_pos.x}, {check_pos.y})")
            return False

        except Exception as e:
            logger.warning(f"滚动条顶部检测失败: {e}")
            return False

    def _reset_to_first_page(self, stop_event: threading.Event) -> bool:
        """冗余清理：滚动条顶端 16px 上拖，配合顶部亮点检测回到第一页。

        拖动距离恒定 16px（不随分辨率缩放，过小可能无法被游戏识别）；
        起点随分辨率缩放。本轮从未翻页时无需确认（物理上就在第一页）；
        翻过页但 3 次尝试仍未确认回到顶部时放弃清理——不能按假定页码
        继续，指纹校验无法区分相同内容的基质。
        """
        if not self._cleanup_flipped_pages:
            logger.debug("冗余清理：本轮未翻页，直接按第一页处理。")
            return True

        top = self._profile.SCROLLBAR_TOP_CHECK_POS
        start = Point(top.x, top.y + _SCROLL_TOP_DRAG_PX)

        if self._check_scrollbar_at_top():
            logger.debug("冗余清理：已在第一页。")
            return True

        for attempt in range(1, 4):
            if stop_event.is_set():
                return False
            self._window_actions.progressive_drag(
                start.x,
                start.y,
                top.x,
                top.y,
                step=8,
                max_drag=_SCROLL_TOP_DRAG_PX,
            )
            self._window_actions.wait(0.5)
            if self._check_scrollbar_at_top():
                logger.info(f"冗余清理：已回到第一页（第 {attempt} 次尝试）。")
                return True

        logger.warning("冗余清理：3 次尝试未确认回到第一页，放弃本次清理。")
        return False

    def _advance_to_page(
        self,
        current_page: int,
        target_page: int,
        stop_event: threading.Event,
        user_setting: UserSetting,
    ) -> bool:
        """冗余清理：从当前页向前翻页到目标页，完全复用扫描时的翻页机件。

        与扫描翻页保持同一路径（渐进拖动 + 行末检测 + 暗带对齐），保证
        回访页的网格行偏移与扫描时一致；到达扫描期执行过过冲校正的页时
        重放同参数的 3/4 行校正。提前检测到列表底部时，仅当目标页就是
        最后扫描页（_cleanup_max_page）才视为到达，否则翻页序列已发散，
        放弃本次清理。
        """
        drag_start = self._profile.DRAG_START_POS
        drag_end = self._profile.DRAG_END_POS
        scrollbar_pos = self._profile.SCROLLBAR_CHECK_POS
        icon_x_list = self._profile.essence_icon_x_list
        icon_y_list = self._profile.essence_icon_y_list

        row_height = icon_y_list[1] - icon_y_list[0] if len(icon_y_list) > 1 else 0
        max_drag_distance = (
            int((drag_end.x - drag_start.x) ** 2 + (drag_end.y - drag_start.y) ** 2)
            ** 0.5
        )

        pages_remaining = target_page - current_page
        for _ in range(pages_remaining):
            if stop_event.is_set() or not self._window_actions.target_is_active:
                logger.warning("冗余清理：翻页中止。")
                return False
            logger.debug("冗余清理：向前翻页。")
            _distance, is_last_page = self._progressive_drag(
                drag_start,
                drag_end,
                scrollbar_pos,
                stop_event,
                step=50,
                max_drag=max_drag_distance,
                row_height=row_height,
                page=current_page,
            )
            if is_last_page:
                # 提前到底：物理位置即最后扫描页，仅当目标页就是它时视为到达
                if target_page != self._cleanup_max_page:
                    logger.warning(
                        f"冗余清理：翻页提前到达列表底部，但目标为第 {target_page} 页"
                        f"（最后扫描页为第 {self._cleanup_max_page} 页），放弃本次清理。"
                    )
                    return False
                break
            if user_setting.fix_grid_row_offset_after_page_flip:
                self._align_grid_rows_after_drag(drag_start, icon_x_list, icon_y_list)
            if self._check_scrollbar_at_bottom(scrollbar_pos):
                # 同提前到底处理：翻页后检测到底部
                if target_page != self._cleanup_max_page:
                    logger.warning(
                        f"冗余清理：翻页后到达列表底部，但目标为第 {target_page} 页"
                        f"（最后扫描页为第 {self._cleanup_max_page} 页），放弃本次清理。"
                    )
                    return False
                break

        # 重放扫描期对该页执行的过冲校正（3/4 行），保证与记录时的网格布局一致
        if target_page in self._cleanup_corrected_pages:
            if row_height > 0:
                self._correct_overscroll(drag_start, round(row_height * 3 / 4))
                logger.debug(f"冗余清理：回放第 {target_page} 页的过冲校正。")
        return True

    def _progressive_drag(
        self,
        drag_start: Point,
        drag_end: Point,
        scrollbar_pos: Point | None,
        stop_event: threading.Event,
        step: int = 50,
        max_drag: int = 800,
        row_height: int = 0,
        page: int | None = None,
    ) -> tuple[int, bool]:
        """
        渐进式拖动，使用 WindowActions 接口执行拖动并检测滚动条。

        Args:
            drag_start: 拖动起始位置
            drag_end: 拖动终止位置（目标位置）
            scrollbar_pos: 滚动条检测位置
            stop_event: 停止事件
            step: 每次拖动的像素数
            max_drag: 最大拖动距离
            row_height: 行高（用于计算触底后额外滚动多少行，确保真正滚到列表底端）
            page: 当前页号；仅用于给调试帧带上页上下文

        Returns:
            (actual_drag_distance, is_last_page) 实际拖动距离和是否是最后一页
        """
        # 本次拖动重新开始；额外段帧与测量结果只在末页拖动期间有效
        self._last_scroll_pre_extra_frame = None
        self._last_scroll_tail_measurement = None
        self._last_scroll_extra_drag = 0

        # 定义滚动条检测回调
        def on_step(step_index: int, screen_x: int, screen_y: int) -> bool:
            """每步回调：检测滚动条是否到底"""
            if stop_event.is_set():
                return True
            if scrollbar_pos and self._check_scrollbar_at_bottom(scrollbar_pos):
                logger.info(f"步 {step_index + 1}: 检测到滚动条到底")
                return True
            return False

        # 使用 WindowActions 执行渐进式拖动
        actual_distance, stopped_early = self._window_actions.progressive_drag(
            drag_start.x,
            drag_start.y,
            drag_end.x,
            drag_end.y,
            step=step,
            max_drag=max_drag,
            on_step=on_step,
        )

        # 如果提前停止，说明检测到滚动条到底
        is_last_page = stopped_early
        raw_distance = actual_distance
        extra_drag = 0

        if is_last_page:
            logger.info(f"检测到滚动条到底，已拖动 {actual_distance}px")

            # 检测到滚动条到底时，再多拖两行。亮点检测框会在滑块真正到轨道
            # 底端前几像素就触发，只补一行时末页仍可能差约 1/3 行，底部操作栏
            # 会遮住最后一行卡片的状态角标；补两行越过余量，由游戏 clamp/回弹吸收。
            if row_height > 0:
                scrolled_rows = actual_distance / row_height
                extra_drag = row_height * _LAST_PAGE_EXTRA_ROWS
                self._last_scroll_extra_drag = extra_drag
                logger.info(
                    f"已滚动 {scrolled_rows:.3f} 行，额外滚动 {_LAST_PAGE_EXTRA_ROWS} 行"
                    f"（{extra_drag}px）确保真正触底"
                )
                # 等待惯性滚动停止；这里抓的帧是“原始拖动结束、额外滚动开始前”
                # 的画面，用来区分第一段渐进拖动与额外那一下各自造成了多少位移。
                self._window_actions.wait(0.5)
                pre_extra_frame = (
                    self._capture_scroll_frame()
                    if (
                        row_height > 0 or getattr(self, "_debug_sink", None) is not None
                    )
                    else None
                )
                self._last_scroll_pre_extra_frame = pre_extra_frame
                self._debug_emit(
                    "scroll_extra_row",
                    {
                        "page": page,
                        "reason": "last_page_extra_row",
                        "raw_distance": raw_distance,
                        "extra_drag": extra_drag,
                        "row_height": row_height,
                    },
                    pre_extra_frame,
                )
                # 使用 _correct_overscroll 相同的方式执行额外滚动
                self._correct_overscroll(drag_start, extra_drag)
                actual_distance += extra_drag
                logger.info(f"额外滚动完成，总计拖动 {actual_distance}px")
        else:
            # 拖动完成后再次检测滚动条
            if scrollbar_pos and self._check_scrollbar_at_bottom(scrollbar_pos):
                is_last_page = True
                logger.info(f"拖动完成后检测到滚动条到底，总计拖动 {actual_distance}px")

        self._debug_emit(
            "scroll_end",
            {
                "raw_distance": raw_distance,
                "extra_drag": extra_drag,
                "final_distance": actual_distance,
                "stopped_early": stopped_early,
                "is_last_page": is_last_page,
                "row_height": row_height,
                "step": step,
                "max_drag": max_drag,
            },
        )
        return actual_distance, is_last_page

    def _calculate_skip_rows(
        self,
        actual_drag: int,
        row_height: int,
        total_rows: int,
        *,
        measured_displacement: int | None = None,
        extra_drag: int | None = None,
    ) -> int:
        """
        计算末页需要跳过的行数：优先使用实测画面净位移，失败时回退指令距离。

        实测位移已经包含触底额外滚动被 clamp/弹回后的净效果，因此
        ``scrolled_rows = ceil(measured_displacement / row_height)``，不再减 1；
        回退路径若知道本次额外滚动距离，则先用 ``actual_drag - extra_drag``
        还原额外滚动前的原始拖动距离再估算滚动行数；未知时才沿用旧的
        ``ceil(actual_drag / row_height) - 1`` 近似。两种情况都把滚动行数夹到
        ``[0, total_rows]``，避免返回负的跳过行数。

        Args:
            actual_drag: 本次翻页的指令距离（已含触发停止步与额外滚动）
            row_height: 行高
            total_rows: 当前页总行数
            measured_displacement: 翻页前后帧配准得到的实际净位移；为 None 时
                走指令距离回退。
            extra_drag: 本次翻页的额外滚动指令距离；为 None 表示调用方未提供
                （旧调用/旧 trace），回退时按旧的减一行口径估算。

        Returns:
            需要跳过的行数（``0..total_rows``）
        """
        if row_height <= 0:
            return 0

        if measured_displacement is not None:
            scrolled_rows = math.ceil(measured_displacement / row_height)
            scrolled_rows = max(0, min(total_rows, scrolled_rows))
            skip_rows = total_rows - scrolled_rows
            logger.info(
                "计算跳过行数（实测位移）: 实测={}px，行高={}px，"
                "滚动行数={}→{}，跳过={}行",
                measured_displacement,
                row_height,
                measured_displacement / row_height,
                scrolled_rows,
                skip_rows,
            )
            return skip_rows

        if actual_drag <= 0:
            return 0
        if extra_drag is not None:
            # 额外滚动只负责把末页真正拉到底，不参与“翻了几行”的估算。
            # 用额外滚动之前的原始拖动距离估算，避免多拖的两行把滚动行数
            # 抬高、进而漏掉末页的新行。
            raw_drag = max(0, actual_drag - max(0, extra_drag))
            scrolled_rows = math.ceil(raw_drag / row_height) if raw_drag > 0 else 0
            scrolled_rows = min(total_rows, scrolled_rows)
            skip_rows = total_rows - scrolled_rows
            logger.info(
                "计算跳过行数（指令距离回退）: 总指令={}px，额外滚动={}px，"
                "原始拖动={}px，行高={}px，滚动行数={:.3f}→{}，跳过={}行",
                actual_drag,
                extra_drag,
                raw_drag,
                row_height,
                raw_drag / row_height,
                scrolled_rows,
                skip_rows,
            )
            return skip_rows

        # 兼容路径：调用方未提供额外滚动距离时，仍按旧口径减 1 行。
        # 触发停止步已计入指令距离（见 progressive_drag_on_window）。
        scrolled_rows = max(0, math.ceil(actual_drag / row_height) - 1)
        scrolled_rows = min(total_rows, scrolled_rows)
        skip_rows = total_rows - scrolled_rows

        logger.info(
            "计算跳过行数（指令距离回退）: 指令距离={}px，行高={}px，"
            "滚动行数={:.3f}→{}，跳过={}行",
            actual_drag,
            row_height,
            actual_drag / row_height,
            scrolled_rows,
            skip_rows,
        )

        return skip_rows

    def _align_grid_rows_after_drag(
        self,
        drag_start: Point,
        icon_x_list: list[int],
        icon_y_list: list[int],
    ) -> None:
        """翻页拖动后检测网格行偏移并执行微调修正。"""
        if len(icon_y_list) < 2 or not icon_x_list:
            self._debug_emit(
                "row_alignment",
                {"offset": None, "applied": 0, "reason": "insufficient_grid"},
            )
            logger.debug("跳过行对齐：网格坐标不足")
            return

        row_height = icon_y_list[1] - icon_y_list[0]
        if row_height <= 0:
            self._debug_emit(
                "row_alignment",
                {"offset": None, "applied": 0, "reason": "invalid_row_height"},
            )
            logger.debug("跳过行对齐：无效行高={}", row_height)
            return

        offset = self._detect_grid_row_offset(icon_x_list, icon_y_list, row_height)
        if offset is None:
            self._debug_emit(
                "row_alignment",
                {
                    "row_height": row_height,
                    "offset": None,
                    "applied": 0,
                    "reason": "detection_failed",
                },
            )
            return

        # 偏移量太小则忽略，避免视觉抖动
        min_adjust = max(10, round(row_height * 0.08))
        if abs(offset) < min_adjust:
            self._debug_emit(
                "row_alignment",
                {
                    "row_height": row_height,
                    "offset": offset,
                    "min_adjust": min_adjust,
                    "applied": 0,
                    "reason": "below_min_adjust",
                },
            )
            logger.debug("行对齐偏移={}px，无需修正", offset)
            return

        max_adjust = round(row_height * 0.45)
        adjust = max(-max_adjust, min(max_adjust, offset))
        if adjust != offset:
            logger.debug(
                "行对齐修正已限制：原始偏移={}px，实际修正={}px",
                offset,
                adjust,
            )

        # offset > 0 表示暗带实际位置比期望低，内容下移，需向上拖动修正
        # 因此拖动方向为 Y - adjust（向上为负方向）
        logger.info(
            "翻页后行对齐修正：偏移={}px，修正={}px（向上拖动）",
            offset,
            adjust,
        )
        # 使用小步长分多步拖动，确保游戏窗口能正确识别为拖动而非点击
        # step 必须小于 adjust，否则 progressive_drag 只会执行 1 步
        self._window_actions.progressive_drag(
            drag_start.x,
            drag_start.y,
            drag_start.x,
            drag_start.y - adjust,
            step=max(3, abs(adjust) // 5),
            max_drag=abs(adjust),
        )
        self._window_actions.wait(0.25)
        self._debug_emit(
            "row_alignment",
            {
                "row_height": row_height,
                "offset": offset,
                "min_adjust": min_adjust,
                "max_adjust": max_adjust,
                "adjust": adjust,
                "applied": adjust,
                "clamped": adjust != offset,
                "reason": "applied",
            },
        )

    def _scan_single_row(
        self,
        row_index: int,
        stop_event: threading.Event,
        user_setting: UserSetting,
        icon_x_list: list[int],
        icon_y_list: list[int],
        skipped_cells: dict[tuple[int, int], SkipMarkerLabel] | None = None,
        *,
        occupied_cells: frozenset[tuple[int, int]] | set[tuple[int, int]] | None = None,
    ) -> bool:
        """
        扫描指定的单行基质（含识别、评估、操作），并返回是否全部是已扫描过的基质。

        Args:
            row_index: 行索引
            stop_event: 停止事件
            user_setting: 用户设置
            icon_x_list: 列 X 坐标列表
            icon_y_list: 行 Y 坐标列表
            skipped_cells: 本页要跳过的格子及其标记类型
                （0 起算的 ``(row, col)`` -> ``SkipMarkerLabel``）。
                被跳过的格子不参与"是否全部重复"的判定。
            occupied_cells: 本页可点击格集合；为 ``None`` 时不做空位过滤。

        Returns:
            True 如果该行所有可识别基质都是已扫描过的（全部重复），False 否则
        """
        skipped_cells = skipped_cells or {}
        page = getattr(self, "_cleanup_page_index", 1)

        y = icon_y_list[row_index]
        found_any = False
        all_duplicates = True

        for j, relative_x in enumerate(icon_x_list):
            if not self._window_actions.target_is_active:
                logger.info("终末地窗口不在前台，停止基质扫描。")
                return False

            if stop_event.is_set():
                logger.info("基质扫描被中断。")
                return False

            if occupied_cells is not None and (row_index, j) not in occupied_cells:
                break

            marker_label = skipped_cells.get((row_index, j))
            if marker_label is not None:
                self._skipped_marker_counts[marker_label] += 1
                logger.debug(
                    f"第 {row_index + 1} 行第 {j + 1} 列的基质{marker_label.value}，跳过。"
                )
                continue

            logger.info(f"正在扫描第 {row_index + 1} 行第 {j + 1} 列的基质...")

            self._window_actions.click(relative_x, y)
            self._debug_emit(
                "cell_click",
                {
                    "page": page,
                    "row": row_index,
                    "col": j,
                    "x": relative_x,
                    "y": y,
                },
            )
            if not _wait_essence_click_delay(
                self._window_actions,
                _essence_click_wait_seconds(user_setting, self._window_content_kind),
                stop_event,
            ):
                logger.info("基质扫描被中断。")
                return False

            data = self._recognize_essence_with_debug(page, row_index, j)

            if (
                data.abandon_label == AbandonStatusLabel.MAYBE_ABANDONED
                or data.lock_label == LockStatusLabel.MAYBE_LOCKED
            ):
                self._debug_emit(
                    "cell_uncertain",
                    {
                        "page": page,
                        "row": row_index,
                        "col": j,
                        "reason": "锁定或弃用状态无法确定",
                        "abandon_label": data.abandon_label.value,
                        "lock_label": data.lock_label.value,
                    },
                )
                continue

            found_any = True
            fingerprint = self._get_essence_hash(data)
            is_dup = fingerprint in self._scanned_essence_hashes
            self._scanned_essence_hashes.add(fingerprint)

            if not is_dup:
                all_duplicates = False

            # 预先获取所有武器的优先级排序，传递给 evaluate 函数
            all_weapon_ids = set(self._weapon_essence_counts.keys()) | set(
                self._weapon_essence_levels.keys()
            )
            for w in self.ctx.static_game_data.list_weapons():
                all_weapon_ids.add(w.weapon_id)
            weapon_priority_order = self._sort_weapons_by_priority(all_weapon_ids)

            # Layer 1: 分类
            classification = classify_essence(
                data, user_setting, self.ctx.static_game_data
            )

            # Layer 2: 认领
            claim_result = self._claim_context.claim(
                classification,
                data,
                user_setting,
                weapon_essence_levels=self._weapon_essence_levels,
                weapon_priority_order=weapon_priority_order,
                static_game_data=self.ctx.static_game_data,
            )

            # Layer 3: 组装 log_message
            evaluation = build_evaluation_result(
                classification,
                claim_result,
                self.ctx.static_game_data,
                user_setting,
                weapon_priority_order=weapon_priority_order,
            )
            actions = decide_actions(data, evaluation, user_setting)
            self._debug_cell_decision(
                page,
                row_index,
                j,
                classification,
                claim_result,
                evaluation,
                actions,
                fingerprint=fingerprint,
                is_duplicate=is_dup,
            )

            if evaluation.quality != EssenceQuality.SKIP:
                self._total_essence_count += 1
                self._quality_rarity_counts[(evaluation.quality, data.rarity)] += 1

            # 冗余清理（实验性）：记录本轮判为宝藏的基质
            if self._cleanup_active and evaluation.quality == EssenceQuality.TREASURE:
                self._record_cleanup_claim(
                    claim_result,
                    data,
                    page=self._cleanup_page_index,
                    row=row_index,
                    col=j,
                )

            # 同步认领结果到引擎
            for weapon_id, levels in claim_result.updated_levels.items():
                self._weapon_essence_levels[weapon_id] = levels
                count = self._claim_context.treasure_counts.get(weapon_id, 0)
                if count > 0:
                    self._weapon_essence_counts[weapon_id] = count

            for weapon_id, levels in claim_result.cascade_updated.items():
                self._weapon_essence_levels[weapon_id] = levels
                count = self._claim_context.treasure_counts.get(weapon_id, 0)
                if count > 0:
                    self._weapon_essence_counts[weapon_id] = count

            if (
                evaluation.quality == EssenceQuality.TRASH
                and evaluation.matched_weapons
            ):
                logger.opt(colors=True).warning(evaluation.log_message)
            else:
                logger.opt(colors=True).success(evaluation.log_message)

            if evaluation.stop_scan:
                logger.info("已根据设置结束本次基质扫描。")
                stop_event.set()
                return False

            for action in actions:
                if action.type == ActionType.CLICK_LOCK:
                    pos = self._profile.LOCK_BUTTON_POS
                    self._window_actions.click(pos.x, pos.y)
                elif action.type == ActionType.CLICK_ABANDON:
                    pos = self._profile.DEPRECATE_BUTTON_POS
                    self._window_actions.click(pos.x, pos.y)

                self._window_actions.wait(0.3)
                logger.opt(colors=True).success(
                    f"<LIGHT-YELLOW><bold>{action.log_message}</></>"
                )

        # 有可识别基质且全部重复时返回 True
        return found_any and all_duplicates

    def _correct_overscroll(
        self,
        drag_start: Point,
        adjust_distance: int,
    ) -> None:
        """
        向上微调指定距离，修正翻页过量。

        与翻页方向相同（从下往上拖），使内容再向下滚动。

        Args:
            drag_start: 拖动起始位置（与翻页相同）
            adjust_distance: 微调距离（像素）
        """
        logger.info(f"执行微调拖动：向上 {adjust_distance}px")
        self._window_actions.progressive_drag(
            drag_start.x,
            drag_start.y,
            drag_start.x,
            drag_start.y - adjust_distance,
            step=50,
            max_drag=adjust_distance,
        )
        self._window_actions.wait(0.5)
