"""页面卡片占用检测（page_occupancy）的单元测试。

用合成图像覆盖 patch 几何、三态阈值边界、行优先前缀空位、无卡片/非连续
占用回退、非法输入与调试载荷结构；真实 trace 帧仅做离线验证，不进单测。
"""

import json
from collections.abc import Sequence

import numpy as np
import pytest

from endfield_essence_recognizer.core.scanner.page_occupancy import (
    EMPTY_MEAN_BRIGHTNESS_THRESHOLD,
    EMPTY_WHITE_RATIO_THRESHOLD,
    OCCUPIED_WHITE_RATIO_THRESHOLD,
    PATCH_HALF_RATIO,
    WHITE_CHANNEL_THRESHOLD,
    OccupancyCell,
    PageOccupancy,
    detect_page_occupancy,
    occupancy_debug_payload,
)

# 行为测试使用的网格：4 列 × 3 行，列步长与行高均为 100，patch 半宽/半高均为 36。
_GRID_XS: tuple[int, ...] = (60, 160, 260, 360)
_GRID_YS: tuple[int, ...] = (60, 160, 260)
_GRID_ROW_HEIGHT = 100
_FRAME_WIDTH = 420
_FRAME_HEIGHT = 340

# 单格阈值测试使用的网格：单行单列、行高 155 → patch 半宽/半高均为 56，
# 窗口为 112×112，纯色 fill 后便于精确控制白色像素个数。
_SINGLE_CELL_X = 150
_SINGLE_CELL_Y = 100
_SINGLE_CELL_ROW_HEIGHT = 155
_SINGLE_CELL_PATCH = (94, 44, 206, 156)
_SINGLE_CELL_PATCH_AREA = 112 * 112

_STATE_COLORS: dict[str, tuple[int, int, int]] = {
    "occupied": (255, 255, 255),
    "uncertain": (100, 100, 100),
    "empty": (0, 0, 0),
}


def _make_grid_frame(
    states: Sequence[Sequence[str]],
    *,
    icon_x_list: Sequence[int] = _GRID_XS,
    icon_y_list: Sequence[int] = _GRID_YS,
    row_height: int = _GRID_ROW_HEIGHT,
    width: int = _FRAME_WIDTH,
    height: int = _FRAME_HEIGHT,
) -> np.ndarray:
    """按状态矩阵生成合成整帧：occupied=亮白，uncertain=中灰，empty=纯黑。"""
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    col_step = icon_x_list[1] - icon_x_list[0] if len(icon_x_list) > 1 else row_height
    half_width = max(1, round(col_step * PATCH_HALF_RATIO))
    half_height = max(1, round(row_height * PATCH_HALF_RATIO))
    for row, center_y in enumerate(icon_y_list):
        for col, center_x in enumerate(icon_x_list):
            color = _STATE_COLORS[states[row][col]]
            x0 = max(0, center_x - half_width)
            x1 = min(width, center_x + half_width)
            y0 = max(0, center_y - half_height)
            y1 = min(height, center_y + half_height)
            frame[y0:y1, x0:x1] = color
    return frame


def _all_positions(rows: int, cols: int) -> frozenset[tuple[int, int]]:
    """返回指定行列数网格的全部 ``(row, col)``。"""
    return frozenset((row, col) for row in range(rows) for col in range(cols))


def _assert_used_consistency(occupancy: PageOccupancy) -> None:
    """断言 ``occupied_cells`` 与各格 ``used_as_occupied`` 严格一致。"""
    assert occupancy.occupied_cells == frozenset(
        (cell.row, cell.col) for cell in occupancy.cells if cell.used_as_occupied
    )


def _single_cell_frame() -> np.ndarray:
    """构造 300×300 的纯黑帧，容纳单格 112×112 patch。"""
    return np.zeros((300, 300, 3), dtype=np.uint8)


def _single_cell_occupancy(frame: np.ndarray) -> PageOccupancy:
    """在单格网格上运行占用检测。"""
    return detect_page_occupancy(
        frame,
        [_SINGLE_CELL_X],
        [_SINGLE_CELL_Y],
        _SINGLE_CELL_ROW_HEIGHT,
    )


def _paint_patch_pixels(
    frame: np.ndarray,
    count: int,
    bgr: tuple[int, int, int] = (255, 255, 255),
) -> None:
    """在单格 patch 内按行优先涂满前 ``count`` 个像素。"""
    x0, y0, x1, _ = _SINGLE_CELL_PATCH
    patch_width = x1 - x0
    full_rows, remainder = divmod(count, patch_width)
    if full_rows:
        frame[y0 : y0 + full_rows, x0:x1] = bgr
    if remainder:
        frame[y0 + full_rows, x0 : x0 + remainder] = bgr


def _sample_occupancy() -> PageOccupancy:
    """构造 3 行 4 列、末行只剩前 2 张卡的样例结果。"""
    states = [
        ["occupied", "occupied", "occupied", "occupied"],
        ["occupied", "empty", "empty", "empty"],
        ["empty", "empty", "empty", "empty"],
    ]
    return detect_page_occupancy(
        _make_grid_frame(states),
        _GRID_XS,
        _GRID_YS,
        _GRID_ROW_HEIGHT,
    )


def test_threshold_constants_match_documented_calibration():
    """锁定真实帧标定出的阈值，调阈值时需同步更新用例与文档。"""
    assert PATCH_HALF_RATIO == 0.36
    assert WHITE_CHANNEL_THRESHOLD == 150
    assert OCCUPIED_WHITE_RATIO_THRESHOLD == 0.12
    assert EMPTY_WHITE_RATIO_THRESHOLD == 0.04
    assert EMPTY_MEAN_BRIGHTNESS_THRESHOLD == 80.0


class TestPatchGeometry:
    def test_window_is_centered_and_uses_half_ratio(self):
        states = [
            ["occupied", "occupied"],
            ["occupied", "occupied"],
        ]
        frame = _make_grid_frame(
            states,
            icon_x_list=(60, 160),
            icon_y_list=(60, 160),
        )
        occupancy = detect_page_occupancy(frame, [60, 160], [60, 160], 100)

        assert [(cell.row, cell.col) for cell in occupancy.cells] == [
            (0, 0),
            (0, 1),
            (1, 0),
            (1, 1),
        ]
        # 列步长 100、行高 100 → 半宽/半高 = round(36) = 36，窗口为半开区间
        assert occupancy.cells[0].center_x == 60
        assert occupancy.cells[0].center_y == 60
        assert occupancy.cells[0].window == (24, 24, 96, 96)
        assert occupancy.cells[1].window == (124, 24, 196, 96)
        assert occupancy.cells[2].window == (24, 124, 96, 196)
        assert occupancy.cells[3].window == (124, 124, 196, 196)

    def test_column_step_uses_first_adjacent_column_gap(self):
        frame = np.zeros((400, 500, 3), dtype=np.uint8)
        occupancy = detect_page_occupancy(frame, [100, 250, 400], [100, 250], 150)

        # 列步长 150、行高 150 → 半宽/半高均为 round(54) = 54
        assert occupancy.cells[0].window == (46, 46, 154, 154)
        assert occupancy.cells[1].window == (196, 46, 304, 154)
        assert occupancy.cells[2].window == (346, 46, 454, 154)
        assert occupancy.cells[3].window == (46, 196, 154, 304)

    def test_single_column_falls_back_to_row_height_for_column_step(self):
        frame = _single_cell_frame()
        occupancy = _single_cell_occupancy(frame)

        # 单列时列步长回退为行高 155 → 半宽/半高均为 round(55.8) = 56
        assert occupancy.cells[0].window == _SINGLE_CELL_PATCH

    def test_row_height_argument_controls_patch_height(self):
        frame = np.zeros((300, 300, 3), dtype=np.uint8)
        occupancy = detect_page_occupancy(frame, [150], [100, 200], 155)

        # 行坐标间距为 100，但 patch 半高按传入的 row_height=155 计算
        assert occupancy.cells[0].window == (94, 44, 206, 156)
        assert occupancy.cells[1].window == (94, 144, 206, 256)

    def test_window_is_clipped_at_frame_edge(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        occupancy = detect_page_occupancy(frame, [10], [10], 100)

        # 半宽/半高 36，窗口裁剪到画面内（x1/y1 为开区间上界）
        assert occupancy.cells[0].window == (0, 0, 46, 46)


class TestCellClassification:
    def test_all_white_patch_is_occupied(self):
        frame = _single_cell_frame()
        _paint_patch_pixels(frame, _SINGLE_CELL_PATCH_AREA)
        occupancy = _single_cell_occupancy(frame)
        cell = occupancy.cells[0]

        assert cell.white_ratio == pytest.approx(1.0)
        assert cell.mean_brightness == pytest.approx(255.0)
        assert cell.state == "occupied"
        assert cell.used_as_occupied is True
        assert occupancy.available is True
        assert occupancy.end_of_list is False
        assert occupancy.reason == "ok"

    def test_black_patch_is_empty_and_whole_page_falls_back(self):
        occupancy = _single_cell_occupancy(_single_cell_frame())
        cell = occupancy.cells[0]

        assert cell.white_ratio == 0.0
        assert cell.mean_brightness == 0.0
        assert cell.state == "empty"
        # 整页没有任何占用 → 保守全点，但观测状态仍保留为 empty
        assert cell.used_as_occupied is True
        assert occupancy.available is False
        assert occupancy.reason == "no_cards_detected"
        assert occupancy.first_empty == (0, 0)

    def test_gray_above_empty_brightness_threshold_is_uncertain(self):
        frame = _single_cell_frame()
        frame[:, :] = (81, 81, 81)
        cell = _single_cell_occupancy(frame).cells[0]

        assert cell.white_ratio == 0.0
        assert cell.mean_brightness == pytest.approx(
            float(EMPTY_MEAN_BRIGHTNESS_THRESHOLD + 1)
        )
        assert cell.state == "uncertain"

    def test_gray_at_empty_brightness_threshold_is_empty(self):
        frame = _single_cell_frame()
        frame[:, :] = (80, 80, 80)
        cell = _single_cell_occupancy(frame).cells[0]

        assert cell.mean_brightness == pytest.approx(
            float(EMPTY_MEAN_BRIGHTNESS_THRESHOLD)
        )
        assert cell.white_ratio == 0.0
        assert cell.state == "empty"

    @pytest.mark.parametrize(
        ("white_count", "expected_state"),
        [
            (1505, "uncertain"),  # 1505/12544 ≈ 0.11998 < 0.12
            (1506, "occupied"),  # 1506/12544 ≈ 0.12006 >= 0.12
        ],
    )
    def test_occupied_white_ratio_boundary(self, white_count, expected_state):
        frame = _single_cell_frame()
        _paint_patch_pixels(frame, white_count)
        cell = _single_cell_occupancy(frame).cells[0]

        assert cell.white_ratio == pytest.approx(
            white_count / _SINGLE_CELL_PATCH_AREA, abs=1e-9
        )
        assert cell.state == expected_state

    @pytest.mark.parametrize(
        ("white_count", "expected_state"),
        [
            (501, "empty"),  # 501/12544 ≈ 0.03994 <= 0.04，mean≈10.2 <= 80
            (502, "uncertain"),  # 502/12544 ≈ 0.04002 > 0.04，mean≈10.2 仍远低于 80
        ],
    )
    def test_empty_white_ratio_boundary(self, white_count, expected_state):
        frame = _single_cell_frame()
        _paint_patch_pixels(frame, white_count)
        cell = _single_cell_occupancy(frame).cells[0]

        assert cell.mean_brightness <= EMPTY_MEAN_BRIGHTNESS_THRESHOLD
        assert cell.state == expected_state

    def test_white_pixel_requires_all_three_channels(self):
        frame = _single_cell_frame()
        frame[:, :] = (200, 200, 100)
        cell = _single_cell_occupancy(frame).cells[0]

        # 蓝色通道仅 100，不算白色像素；平均亮度 166.7 > 80 → uncertain
        assert cell.white_ratio == 0.0
        assert cell.mean_brightness == pytest.approx((200 + 200 + 100) / 3)
        assert cell.state == "uncertain"

    @pytest.mark.parametrize(
        ("bgr", "expected_state"),
        [
            ((151, 151, 151), "occupied"),  # 三通道都严格大于 150
            ((150, 150, 150), "uncertain"),  # 等于阈值不算白，均值 150 > 80
        ],
    )
    def test_white_channel_threshold_is_strictly_greater(self, bgr, expected_state):
        frame = _single_cell_frame()
        frame[:, :] = bgr
        cell = _single_cell_occupancy(frame).cells[0]

        assert cell.state == expected_state

    def test_mean_brightness_is_three_channel_mean(self):
        frame = _single_cell_frame()
        frame[:, :] = (10, 20, 30)
        cell = _single_cell_occupancy(frame).cells[0]

        assert cell.mean_brightness == pytest.approx(20.0)
        assert cell.state == "empty"

    def test_four_channel_frame_uses_first_three_channels(self):
        frame = np.zeros((_FRAME_HEIGHT, _FRAME_WIDTH, 4), dtype=np.uint8)
        frame[:, :, :3] = 255
        occupancy = detect_page_occupancy(frame, _GRID_XS, _GRID_YS, _GRID_ROW_HEIGHT)

        assert occupancy.cells[0].white_ratio == pytest.approx(1.0)
        assert occupancy.cells[0].state == "occupied"


class TestPrefixAndEndOfList:
    def test_partial_last_row_marks_trailing_cells_empty(self):
        states = [
            ["occupied", "occupied", "occupied", "occupied"],
            ["occupied", "occupied", "occupied", "occupied"],
            ["occupied", "occupied", "empty", "empty"],
        ]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )
        cells = {(cell.row, cell.col): cell for cell in occupancy.cells}

        assert occupancy.available is True
        assert occupancy.end_of_list is True
        assert occupancy.reason == "ok"
        assert occupancy.first_empty == (2, 2)
        assert occupancy.content_rows == 3
        assert occupancy.warnings == []
        assert occupancy.occupied_cells == frozenset(
            {
                (0, 0),
                (0, 1),
                (0, 2),
                (0, 3),
                (1, 0),
                (1, 1),
                (1, 2),
                (1, 3),
                (2, 0),
                (2, 1),
            }
        )
        assert cells[(2, 1)].state == "occupied"
        assert cells[(2, 1)].used_as_occupied is True
        assert cells[(2, 2)].state == "empty"
        assert cells[(2, 2)].used_as_occupied is False
        assert cells[(2, 3)].state == "empty"
        assert cells[(2, 3)].used_as_occupied is False
        _assert_used_consistency(occupancy)

    def test_first_empty_at_row_start_drops_remaining_rows(self):
        states = [
            ["occupied", "occupied", "occupied", "occupied"],
            ["occupied", "occupied", "occupied", "occupied"],
            ["empty", "empty", "empty", "empty"],
        ]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )

        assert occupancy.available is True
        assert occupancy.end_of_list is True
        assert occupancy.first_empty == (2, 0)
        assert occupancy.content_rows == 2
        assert occupancy.occupied_cells == _all_positions(2, 4)
        assert all(
            not cell.used_as_occupied for cell in occupancy.cells if cell.row == 2
        )
        _assert_used_consistency(occupancy)

    def test_uncertain_before_first_empty_counts_as_occupied(self):
        states = [["occupied", "uncertain", "empty", "empty"]]
        frame = _make_grid_frame(states, icon_y_list=(60,))
        occupancy = detect_page_occupancy(frame, _GRID_XS, [60], 100)
        cells = {(cell.row, cell.col): cell for cell in occupancy.cells}

        assert occupancy.available is True
        assert occupancy.end_of_list is True
        assert occupancy.first_empty == (0, 2)
        assert occupancy.content_rows == 1
        assert occupancy.occupied_cells == frozenset({(0, 0), (0, 1)})
        assert cells[(0, 1)].state == "uncertain"
        assert cells[(0, 1)].used_as_occupied is True
        assert cells[(0, 2)].state == "empty"
        assert cells[(0, 2)].used_as_occupied is False
        _assert_used_consistency(occupancy)

    def test_uncertain_after_first_empty_is_treated_as_trailing_empty(self):
        states = [["occupied", "empty", "uncertain", "empty"]]
        frame = _make_grid_frame(states, icon_y_list=(60,))
        occupancy = detect_page_occupancy(frame, _GRID_XS, [60], 100)
        cells = {(cell.row, cell.col): cell for cell in occupancy.cells}

        assert occupancy.available is True
        assert occupancy.end_of_list is True
        assert occupancy.first_empty == (0, 1)
        assert occupancy.content_rows == 1
        assert occupancy.occupied_cells == frozenset({(0, 0)})
        assert cells[(0, 2)].state == "uncertain"
        assert cells[(0, 2)].used_as_occupied is False
        assert occupancy.warnings == []
        _assert_used_consistency(occupancy)

    def test_no_high_confidence_empty_marks_all_cells_occupied(self):
        states = [
            ["occupied", "uncertain", "occupied", "occupied"],
            ["uncertain", "occupied", "occupied", "uncertain"],
            ["occupied", "occupied", "occupied", "occupied"],
        ]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )

        assert occupancy.available is True
        assert occupancy.end_of_list is False
        assert occupancy.reason == "ok"
        assert occupancy.first_empty is None
        assert occupancy.content_rows == 3
        assert occupancy.occupied_cells == _all_positions(3, 4)
        assert occupancy.warnings == []
        assert all(cell.used_as_occupied for cell in occupancy.cells)
        _assert_used_consistency(occupancy)

    def test_all_occupied_page_has_no_end_of_list(self):
        states = [["occupied"] * 4 for _ in range(3)]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )

        assert occupancy.available is True
        assert occupancy.end_of_list is False
        assert occupancy.first_empty is None
        assert occupancy.occupied_cells == _all_positions(3, 4)
        assert occupancy.content_rows == 3
        _assert_used_consistency(occupancy)


class TestConservativeFallbacks:
    def test_all_black_page_falls_back_to_full_grid(self):
        states = [["empty"] * 4 for _ in range(3)]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )

        assert occupancy.available is False
        assert occupancy.end_of_list is False
        assert occupancy.reason == "no_cards_detected"
        assert occupancy.first_empty == (0, 0)
        assert occupancy.content_rows == 3
        assert occupancy.occupied_cells == _all_positions(3, 4)
        assert occupancy.warnings == []
        assert all(cell.state == "empty" for cell in occupancy.cells)
        assert all(cell.used_as_occupied for cell in occupancy.cells)
        _assert_used_consistency(occupancy)

    def test_all_uncertain_page_falls_back_without_first_empty(self):
        states = [["uncertain"] * 4 for _ in range(3)]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )

        assert occupancy.available is False
        assert occupancy.end_of_list is False
        assert occupancy.reason == "no_cards_detected"
        assert occupancy.first_empty is None
        assert occupancy.content_rows == 3
        assert occupancy.occupied_cells == _all_positions(3, 4)
        assert occupancy.warnings == []
        assert all(cell.state == "uncertain" for cell in occupancy.cells)
        assert all(cell.used_as_occupied for cell in occupancy.cells)
        _assert_used_consistency(occupancy)

    def test_occupied_after_first_empty_falls_back_with_warning(self):
        states = [
            ["occupied", "empty", "occupied", "occupied"],
            ["occupied", "occupied", "occupied", "occupied"],
            ["occupied", "occupied", "occupied", "occupied"],
        ]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )
        cells = {(cell.row, cell.col): cell for cell in occupancy.cells}

        assert occupancy.available is False
        assert occupancy.end_of_list is False
        assert occupancy.reason == "non_contiguous_occupancy"
        assert occupancy.first_empty == (0, 1)
        assert occupancy.content_rows == 3
        assert occupancy.occupied_cells == _all_positions(3, 4)
        assert len(occupancy.warnings) == 1
        assert "(0, 1)" in occupancy.warnings[0]
        assert "保守" in occupancy.warnings[0]
        # 10 个后续占用格超过预览上限 8，告警应截断并给出总数
        assert "等共 10 格" in occupancy.warnings[0]
        # 观测状态保持原样，但保守回退后全部按占用处理
        assert cells[(0, 1)].state == "empty"
        assert cells[(0, 1)].used_as_occupied is True
        assert all(cell.used_as_occupied for cell in occupancy.cells)
        _assert_used_consistency(occupancy)

    def test_occupied_in_later_row_after_empty_falls_back(self):
        states = [
            ["occupied", "occupied", "occupied", "occupied"],
            ["empty", "empty", "empty", "empty"],
            ["occupied", "occupied", "occupied", "occupied"],
        ]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )

        assert occupancy.available is False
        assert occupancy.end_of_list is False
        assert occupancy.reason == "non_contiguous_occupancy"
        assert occupancy.first_empty == (1, 0)
        assert occupancy.content_rows == 3
        assert occupancy.occupied_cells == _all_positions(3, 4)
        assert len(occupancy.warnings) == 1
        assert "(1, 0)" in occupancy.warnings[0]
        _assert_used_consistency(occupancy)


class TestInvalidInput:
    @pytest.mark.parametrize(
        ("frame", "icon_x_list", "icon_y_list", "row_height", "expected_reason"),
        [
            (None, [60], [60], 100, "invalid_frame"),
            (
                np.zeros((100, 100), dtype=np.uint8),
                [60],
                [60],
                100,
                "invalid_frame",
            ),
            (
                np.zeros((0, 100, 3), dtype=np.uint8),
                [60],
                [60],
                100,
                "invalid_frame",
            ),
            (
                np.zeros((100, 100, 2), dtype=np.uint8),
                [60],
                [60],
                100,
                "invalid_frame",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [],
                [60],
                100,
                "empty_grid",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60],
                [],
                100,
                "empty_grid",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60],
                [60],
                0,
                "invalid_row_height",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60],
                [60],
                -10,
                "invalid_row_height",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60],
                [60],
                None,
                "invalid_row_height",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60, 60],
                [60],
                100,
                "invalid_grid",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [160, 60],
                [60],
                100,
                "invalid_grid",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60],
                [60, 60],
                100,
                "invalid_grid",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [300],
                [60],
                100,
                "grid_out_of_frame",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [60],
                [200],
                100,
                "grid_out_of_frame",
            ),
            (
                np.zeros((200, 200, 3), dtype=np.uint8),
                [-5],
                [60],
                100,
                "grid_out_of_frame",
            ),
        ],
    )
    def test_invalid_inputs_return_unavailable_result(
        self,
        frame,
        icon_x_list,
        icon_y_list,
        row_height,
        expected_reason,
    ):
        occupancy = detect_page_occupancy(frame, icon_x_list, icon_y_list, row_height)

        assert occupancy.available is False
        assert occupancy.end_of_list is False
        assert occupancy.cells == []
        assert occupancy.occupied_cells == frozenset()
        assert occupancy.content_rows == 0
        assert occupancy.first_empty is None
        assert occupancy.reason == expected_reason
        assert occupancy.warnings == []

    def test_non_numeric_coordinates_are_invalid_grid(self):
        frame = np.zeros((200, 200, 3), dtype=np.uint8)
        occupancy = detect_page_occupancy(frame, ["oops"], [60], 100)

        assert occupancy.available is False
        assert occupancy.reason == "invalid_grid"
        assert occupancy.cells == []
        assert occupancy.occupied_cells == frozenset()

    def test_non_numeric_row_height_is_invalid_row_height(self):
        frame = np.zeros((200, 200, 3), dtype=np.uint8)
        occupancy = detect_page_occupancy(frame, [60], [60], "tall")

        assert occupancy.available is False
        assert occupancy.reason == "invalid_row_height"


class TestDebugPayload:
    def test_payload_contains_expected_fields_and_cell_details(self):
        occupancy = _sample_occupancy()
        payload = occupancy_debug_payload(2, occupancy)

        assert set(payload) == {
            "page",
            "available",
            "end_of_list",
            "reason",
            "content_rows",
            "first_empty",
            "warnings",
            "occupied_count",
            "cells",
        }
        assert payload["page"] == 2
        assert payload["available"] is True
        assert payload["end_of_list"] is True
        assert payload["reason"] == "ok"
        assert payload["content_rows"] == 2
        assert payload["first_empty"] == [1, 1]
        assert payload["warnings"] == []
        assert payload["occupied_count"] == 5

        cells = payload["cells"]
        assert len(cells) == 12
        first = cells[0]
        assert set(first) == {
            "row",
            "col",
            "center",
            "window",
            "white_ratio",
            "mean_brightness",
            "state",
            "used_as_occupied",
        }
        assert first["row"] == 0
        assert first["col"] == 0
        assert first["center"] == {"x": _GRID_XS[0], "y": _GRID_YS[0]}
        assert first["window"] == {"x0": 24, "y0": 24, "x1": 96, "y1": 96}
        assert first["white_ratio"] == pytest.approx(1.0)
        assert first["mean_brightness"] == pytest.approx(255.0)
        assert first["state"] == "occupied"
        assert first["used_as_occupied"] is True

        first_empty_cell = next(
            cell for cell in cells if (cell["row"], cell["col"]) == (1, 1)
        )
        assert first_empty_cell["state"] == "empty"
        assert first_empty_cell["white_ratio"] == 0.0
        assert first_empty_cell["mean_brightness"] == 0.0
        assert first_empty_cell["used_as_occupied"] is False

        # 载荷必须可直接写入 JSONL 调试轨迹
        assert json.loads(json.dumps(payload, ensure_ascii=False)) == payload

    def test_payload_reports_non_contiguous_fallback(self):
        states = [
            ["occupied", "empty", "occupied", "occupied"],
            ["occupied", "occupied", "occupied", "occupied"],
            ["occupied", "occupied", "occupied", "occupied"],
        ]
        occupancy = detect_page_occupancy(
            _make_grid_frame(states),
            _GRID_XS,
            _GRID_YS,
            _GRID_ROW_HEIGHT,
        )
        payload = occupancy_debug_payload(5, occupancy)

        assert payload["page"] == 5
        assert payload["available"] is False
        assert payload["end_of_list"] is False
        assert payload["reason"] == "non_contiguous_occupancy"
        assert payload["first_empty"] == [0, 1]
        assert payload["occupied_count"] == 12
        assert payload["warnings"] == occupancy.warnings
        assert payload["warnings"] != []
        assert all(cell["used_as_occupied"] for cell in payload["cells"])
        assert payload["cells"][1]["state"] == "empty"
        assert payload["cells"][1]["used_as_occupied"] is True
        _assert_used_consistency(occupancy)

    def test_payload_for_invalid_occupancy(self):
        occupancy = detect_page_occupancy(None, [60], [60], 100)
        payload = occupancy_debug_payload(3, occupancy)

        assert payload["page"] == 3
        assert payload["available"] is False
        assert payload["end_of_list"] is False
        assert payload["reason"] == "invalid_frame"
        assert payload["content_rows"] == 0
        assert payload["first_empty"] is None
        assert payload["warnings"] == []
        assert payload["occupied_count"] == 0
        assert payload["cells"] == []


def test_public_dataclasses_expose_derived_fields():
    """锁定对外 dataclass 的字段与 ``used_as_occupied`` 一致性。"""
    occupancy = _sample_occupancy()

    assert isinstance(occupancy, PageOccupancy)
    assert isinstance(occupancy.cells[0], OccupancyCell)
    assert occupancy.content_rows == len({row for row, _ in occupancy.occupied_cells})
    assert occupancy.cells[5].state == "empty"
    assert occupancy.cells[5].used_as_occupied is False
    _assert_used_consistency(occupancy)
