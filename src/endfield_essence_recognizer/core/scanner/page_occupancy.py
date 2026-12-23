"""页面卡片占用检测——按网格逐格判断是否有基质卡片。

扫描页中的基质卡片按行优先、从左到右连续排列，列表末尾的空位是纯深色背景，
而卡片有亮白底板。本模块对整帧截图的每个网格单元取中心 patch，依据白色像素
占比与平均亮度给出 ``occupied`` / ``empty`` / ``uncertain`` 三态，再按“行优先
前缀”规则推导末尾空位，供引擎只点击实际存在卡片的格子。

判定口径（阈值由真实 trace 帧 ``scan_20261220-135058`` 标定，见各常量注释）：
- patch 以有效网格中心为中心，半宽 = ``round(col_step * 0.36)``，
  半高 = ``round(row_height * 0.36)``；窗口裁剪到画面内，坐标按半开区间记录。
- 白色像素：BGR 三通道都 ``> 150``；``white_ratio`` 为其在 patch 中的占比，
  ``mean_brightness`` 为 patch 三通道均值。
- 占用：``white_ratio >= 0.12``。
- 高置信空位：``white_ratio <= 0.04`` 且 ``mean_brightness <= 80``。
- 其余记为 ``uncertain``：第一个空位之前按占用处理（保守不漏真卡），
  第一个空位之后按末尾空位处理。

回退策略（保守优先，避免漏掉真实卡片）：
- 整页没有任何 ``occupied``（含全黑/截图失败）：``available=False``、
  ``occupied_cells`` 为全网格、``reason="no_cards_detected"``。
- 第一个高置信空位之后又出现 ``occupied``（占用不连续）：
  ``available=False``、``occupied_cells`` 为全网格、
  ``reason="non_contiguous_occupancy"``，并在 ``warnings`` 中说明。
- 输入非法或网格不可用：``available=False``、``occupied_cells`` 为空集，
  ``reason`` 为 ``invalid_frame`` / ``empty_grid`` / ``invalid_row_height`` /
  ``invalid_grid`` / ``grid_out_of_frame`` 之一。
- 其余情况 ``available=True``：出现第一个高置信空位时 ``end_of_list=True``，
  否则 ``end_of_list=False``、``occupied_cells`` 为全网格，``reason="ok"``。
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Literal

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence

# patch 半宽/半高相对列步长/行高的比例：中心区域以卡片亮白底板为主，
# 同时避开卡片边缘与行间暗带，降低相邻格互相串色的概率。
PATCH_HALF_RATIO = 0.36

# 白色像素判定：BGR 三通道同时严格大于该值才算“白”。
WHITE_CHANNEL_THRESHOLD = 150

# 占用判定：真实帧上全部卡片（含已弃用角标卡）实测 white_ratio 0.363~0.402，
# 取 0.12 留出足够余量（卡片局部被角标/图案遮挡也不会掉到阈值以下）。
OCCUPIED_WHITE_RATIO_THRESHOLD = 0.12

# 高置信空位判定：真实帧末页空位实测 white_ratio=0、mean_brightness 26.0~48.4。
# 两项同时满足才判空；否则记为 uncertain，由前缀规则保守处理。
EMPTY_WHITE_RATIO_THRESHOLD = 0.04
EMPTY_MEAN_BRIGHTNESS_THRESHOLD = 80.0

# 告警里最多列出的异常格数量，避免几十格异常时日志/调试负载过大。
_STRAY_POSITION_PREVIEW_LIMIT = 8

CellState = Literal["occupied", "empty", "uncertain"]


@dataclass
class OccupancyCell:
    """单个网格单元的占用观测与最终判定。

    Attributes:
        row: 行索引（0 起算，按调用方传入的行坐标顺序）。
        col: 列索引（0 起算）。
        center_x: 有效网格中心 X（逻辑像素）。
        center_y: 有效网格中心 Y（逻辑像素，可含本页行偏移）。
        window: patch 窗口 ``(x0, y0, x1, y1)``，半开区间并已裁剪到画面内。
        white_ratio: patch 中 BGR 三通道都大于阈值的像素占比。
        mean_brightness: patch 的三通道平均亮度（0~255）。
        state: 原始观测状态：``occupied`` / ``empty`` / ``uncertain``。
        used_as_occupied: 最终是否按占用处理（供引擎点击）。
    """

    row: int
    col: int
    center_x: int
    center_y: int
    window: tuple[int, int, int, int]
    white_ratio: float
    mean_brightness: float
    state: CellState
    used_as_occupied: bool


@dataclass
class PageOccupancy:
    """整页占用检测结果。

    Attributes:
        available: 检测结果是否可信、可直接按 ``occupied_cells`` 点击。
        end_of_list: 是否在页面中段检测到列表末尾（页内后续位置为空）。
        cells: 行优先排列的全部网格单元。
        occupied_cells: 最终按占用处理的 ``(row, col)`` 集合。
        content_rows: 实际需要扫描的内容行数，即 ``occupied_cells`` 覆盖的
            行数；保守全点回退时为全部行数，输入非法时为 0。
        first_empty: 观测到的第一个高置信空位；即使因异常/无占用回退为全点
            也保留用于诊断，没有高置信空位或输入非法时为 ``None``。
        reason: 结果原因：``ok`` / ``no_cards_detected`` /
            ``non_contiguous_occupancy``，或输入非法时的具体原因。
        warnings: 需要人工留意的异常说明（目前仅占用不连续时非空）。
    """

    available: bool
    end_of_list: bool
    cells: list[OccupancyCell]
    occupied_cells: frozenset[tuple[int, int]]
    content_rows: int
    first_empty: tuple[int, int] | None
    reason: str
    warnings: list[str]


def _unavailable(reason: str) -> PageOccupancy:
    """构造输入非法/无网格时的空结果。"""
    return PageOccupancy(
        available=False,
        end_of_list=False,
        cells=[],
        occupied_cells=frozenset(),
        content_rows=0,
        first_empty=None,
        reason=reason,
        warnings=[],
    )


def _coerce_int_list(values: Sequence[int] | None) -> list[int] | None:
    """把坐标序列转换为整数列表；无法转换时返回 None。"""
    if values is None:
        return []
    try:
        return [int(value) for value in values]
    except (TypeError, ValueError):
        return None


def _coerce_row_height(row_height: int) -> int | None:
    """把行高转换为正整数；非法或非正时返回 None。"""
    try:
        value = int(row_height)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _is_strictly_increasing(values: Sequence[int]) -> bool:
    """判断坐标序列是否严格递增（重复或倒退都会破坏网格步长）。"""
    return all(left < right for left, right in pairwise(values))


def _validate_inputs(
    frame: np.ndarray,
    icon_x_list: Sequence[int] | None,
    icon_y_list: Sequence[int] | None,
    row_height: int,
) -> str | None:
    """校验输入并返回不可用原因；输入可用时返回 None。"""
    if (
        not isinstance(frame, np.ndarray)
        or frame.ndim != 3
        or frame.shape[2] < 3
        or frame.shape[0] <= 0
        or frame.shape[1] <= 0
    ):
        return "invalid_frame"

    icon_xs = _coerce_int_list(icon_x_list)
    icon_ys = _coerce_int_list(icon_y_list)
    if icon_xs is None or icon_ys is None:
        return "invalid_grid"
    if not icon_xs or not icon_ys:
        return "empty_grid"

    if _coerce_row_height(row_height) is None:
        return "invalid_row_height"
    if not _is_strictly_increasing(icon_xs) or not _is_strictly_increasing(icon_ys):
        return "invalid_grid"

    frame_height, frame_width = frame.shape[:2]
    if any(x < 0 or x >= frame_width for x in icon_xs) or any(
        y < 0 or y >= frame_height for y in icon_ys
    ):
        return "grid_out_of_frame"
    return None


def _classify_cell(white_ratio: float, mean_brightness: float) -> CellState:
    """按阈值把单格观测分为 occupied / empty / uncertain。"""
    if white_ratio >= OCCUPIED_WHITE_RATIO_THRESHOLD:
        return "occupied"
    if (
        white_ratio <= EMPTY_WHITE_RATIO_THRESHOLD
        and mean_brightness <= EMPTY_MEAN_BRIGHTNESS_THRESHOLD
    ):
        return "empty"
    return "uncertain"


def _measure_cells(
    frame: np.ndarray,
    icon_xs: list[int],
    icon_ys: list[int],
    *,
    row_height: int,
) -> list[OccupancyCell]:
    """对每个有效网格中心计算 patch 统计并给出三态观测结果。"""
    frame_height, frame_width = frame.shape[:2]
    col_step = icon_xs[1] - icon_xs[0] if len(icon_xs) > 1 else row_height
    # 极小网格下也至少取 1 像素半宽/半高，保证 patch 非空
    half_width = max(1, round(col_step * PATCH_HALF_RATIO))
    half_height = max(1, round(row_height * PATCH_HALF_RATIO))

    cells: list[OccupancyCell] = []
    for row, center_y in enumerate(icon_ys):
        for col, center_x in enumerate(icon_xs):
            x0 = max(0, center_x - half_width)
            x1 = min(frame_width, center_x + half_width)
            y0 = max(0, center_y - half_height)
            y1 = min(frame_height, center_y + half_height)
            patch = frame[y0:y1, x0:x1, :3]
            white_mask = np.all(patch > WHITE_CHANNEL_THRESHOLD, axis=2)
            white_ratio = float(np.mean(white_mask))
            mean_brightness = float(patch.astype(np.float32).mean())
            cells.append(
                OccupancyCell(
                    row=row,
                    col=col,
                    center_x=center_x,
                    center_y=center_y,
                    window=(x0, y0, x1, y1),
                    white_ratio=white_ratio,
                    mean_brightness=mean_brightness,
                    state=_classify_cell(white_ratio, mean_brightness),
                    used_as_occupied=False,
                )
            )
    return cells


def _all_positions(cells: Sequence[OccupancyCell]) -> frozenset[tuple[int, int]]:
    """返回全部格子的 ``(row, col)`` 集合。"""
    return frozenset((cell.row, cell.col) for cell in cells)


def _mark_used(
    cells: Sequence[OccupancyCell],
    used_positions: frozenset[tuple[int, int]],
) -> None:
    """按最终占用集合回填每格的 ``used_as_occupied``。"""
    for cell in cells:
        cell.used_as_occupied = (cell.row, cell.col) in used_positions


def _format_stray_warning(
    first_empty: tuple[int, int],
    stray_cells: Sequence[OccupancyCell],
) -> str:
    """生成“第一个空位之后仍有占用”的告警说明。"""
    positions = [
        f"({cell.row}, {cell.col})"
        for cell in stray_cells[:_STRAY_POSITION_PREVIEW_LIMIT]
    ]
    preview = "、".join(positions)
    if len(stray_cells) > _STRAY_POSITION_PREVIEW_LIMIT:
        preview += f" 等共 {len(stray_cells)} 格"
    return (
        f"第一个高置信空位 ({first_empty[0]}, {first_empty[1]}) 之后仍检测到"
        f"占用格：{preview}；占用分布不连续，已保守按全网格占用处理"
    )


def _decide_occupancy(
    cells: list[OccupancyCell],
    row_count: int,
) -> PageOccupancy:
    """根据每格观测结果应用行优先前缀规则与保守回退。"""
    all_positions = _all_positions(cells)
    occupied_count = sum(1 for cell in cells if cell.state == "occupied")
    first_empty_index = next(
        (index for index, cell in enumerate(cells) if cell.state == "empty"),
        None,
    )
    first_empty: tuple[int, int] | None = None
    if first_empty_index is not None:
        first_empty = (
            cells[first_empty_index].row,
            cells[first_empty_index].col,
        )

    # 整页没有任何占用格：无法区分“空页”与“截图/识别异常”，保守全点
    if occupied_count == 0:
        _mark_used(cells, all_positions)
        return PageOccupancy(
            available=False,
            end_of_list=False,
            cells=cells,
            occupied_cells=all_positions,
            content_rows=row_count,
            first_empty=first_empty,
            reason="no_cards_detected",
            warnings=[],
        )

    if first_empty_index is not None:
        first_empty_position = (
            cells[first_empty_index].row,
            cells[first_empty_index].col,
        )
        stray_cells = [
            cell for cell in cells[first_empty_index + 1 :] if cell.state == "occupied"
        ]
        # 第一个空位之后又出现占用：占用分布不连续，保守全点并告警
        if stray_cells:
            _mark_used(cells, all_positions)
            return PageOccupancy(
                available=False,
                end_of_list=False,
                cells=cells,
                occupied_cells=all_positions,
                content_rows=row_count,
                first_empty=first_empty,
                reason="non_contiguous_occupancy",
                warnings=[_format_stray_warning(first_empty_position, stray_cells)],
            )
        # 正常前缀空位：空位之前的格子（含 uncertain）按占用处理
        used_positions = frozenset(
            (cell.row, cell.col) for cell in cells[:first_empty_index]
        )
        _mark_used(cells, used_positions)
        content_rows = len({row for row, _ in used_positions})
        return PageOccupancy(
            available=True,
            end_of_list=True,
            cells=cells,
            occupied_cells=used_positions,
            content_rows=content_rows,
            first_empty=first_empty,
            reason="ok",
            warnings=[],
        )

    # 没有高置信空位：整页按占用处理，不判定为列表末尾
    _mark_used(cells, all_positions)
    return PageOccupancy(
        available=True,
        end_of_list=False,
        cells=cells,
        occupied_cells=all_positions,
        content_rows=row_count,
        first_empty=None,
        reason="ok",
        warnings=[],
    )


def detect_page_occupancy(
    frame: np.ndarray,
    icon_x_list: Sequence[int],
    icon_y_list: Sequence[int],
    row_height: int,
) -> PageOccupancy:
    """检测整页网格中每个位置是否有卡片，并推导列表末尾。

    调用方传入的 ``icon_x_list`` / ``icon_y_list`` 应为本页的**有效网格坐标**
    （例如已叠加暗带校准得到的行偏移）；``frame`` 必须是与坐标同一逻辑坐标系
    的整帧截图（H×W×3，BGR）。检测到第一个高置信空位后，本行剩余格与后续行
    都按末尾空位处理；遇到低置信或异常占用分布时保守按全网格占用，避免漏掉
    真实卡片。判定阈值与回退语义见模块 docstring。

    Args:
        frame: 整帧页面截图，形状 ``(H, W, 3)``（允许 4 通道，仅用前 3 通道）。
        icon_x_list: 有效网格各列的 X 坐标（逻辑像素，严格递增）。
        icon_y_list: 有效网格各行的 Y 坐标（逻辑像素，严格递增，可含本页偏移）。
        row_height: 相邻行中心的间距（像素，必须为正）；用于 patch 半高计算，
            单列网格时也用作列步长回退。

    Returns:
        PageOccupancy：含每格观测、最终占用集合、末尾判定与回退原因。
        输入非法时不抛出异常，返回 ``available=False`` 且带具体 ``reason``。
    """
    error_reason = _validate_inputs(frame, icon_x_list, icon_y_list, row_height)
    if error_reason is not None:
        return _unavailable(error_reason)

    icon_xs = [int(value) for value in icon_x_list]
    icon_ys = [int(value) for value in icon_y_list]
    row_height_value = int(row_height)
    cells = _measure_cells(frame, icon_xs, icon_ys, row_height=row_height_value)
    return _decide_occupancy(cells, row_count=len(icon_ys))


def occupancy_debug_payload(page: int, occupancy: PageOccupancy) -> dict[str, object]:
    """把占用检测结果转换为可 JSON 序列化的调试事件数据。

    字段与 engine 现有调试事件保持一致：中心点为 ``{"x", "y"}``，窗口为
    ``{"x0", "y0", "x1", "y1"}``（与 ``Region`` 相同的半开区间）。

    Args:
        page: 页码（从 1 开始）。
        occupancy: ``detect_page_occupancy`` 的返回值。

    Returns:
        含 ``page``、``available``、``end_of_list``、``reason``、``content_rows``、
        ``first_empty``、``warnings``、``occupied_count`` 与 ``cells`` 的字典；
        ``first_empty`` 转换为 ``[row, col]`` 列表，``cells`` 逐格包含
        ``row`` / ``col`` / ``center`` / ``window`` / ``white_ratio`` /
        ``mean_brightness`` / ``state`` / ``used_as_occupied``。
    """
    return {
        "page": page,
        "available": occupancy.available,
        "end_of_list": occupancy.end_of_list,
        "reason": occupancy.reason,
        "content_rows": occupancy.content_rows,
        "first_empty": (
            list(occupancy.first_empty) if occupancy.first_empty is not None else None
        ),
        "warnings": list(occupancy.warnings),
        "occupied_count": len(occupancy.occupied_cells),
        "cells": [
            {
                "row": cell.row,
                "col": cell.col,
                "center": {"x": cell.center_x, "y": cell.center_y},
                "window": {
                    "x0": cell.window[0],
                    "y0": cell.window[1],
                    "x1": cell.window[2],
                    "y1": cell.window[3],
                },
                "white_ratio": round(cell.white_ratio, 4),
                "mean_brightness": round(cell.mean_brightness, 2),
                "state": cell.state,
                "used_as_occupied": cell.used_as_occupied,
            }
            for cell in occupancy.cells
        ],
    }


__all__ = [
    "EMPTY_MEAN_BRIGHTNESS_THRESHOLD",
    "EMPTY_WHITE_RATIO_THRESHOLD",
    "OCCUPIED_WHITE_RATIO_THRESHOLD",
    "PATCH_HALF_RATIO",
    "WHITE_CHANNEL_THRESHOLD",
    "CellState",
    "OccupancyCell",
    "PageOccupancy",
    "detect_page_occupancy",
    "occupancy_debug_payload",
]
