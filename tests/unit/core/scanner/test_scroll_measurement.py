"""滚动净位移测量的单元测试。

用确定性合成页面构造带卡片纹理的翻页前后帧，覆盖已知位移（155/256/308/620）、
其它分辨率与列/行数、期望区间过滤、低置信、全黑无纹理与输入非法等分支。
真实 trace 帧只在开发期用临时脚本验证，不进入版本库测试。
"""

from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from endfield_essence_recognizer.core.scanner.scroll_measurement import (
    CONFIDENCE_THRESHOLD,
    MIN_CLUSTER_SUPPORT,
    ScrollCluster,
    ScrollDisplacement,
    measure_scroll_displacement,
)

# 2560x1080（21:9）目标帧的 13 列 x 5 行网格
FRAME_WIDTH = 2560
FRAME_HEIGHT = 1080
ROW_HEIGHT = 155
ICON_XS = [133, 288, 444, 599, 755, 910, 1065, 1221, 1376, 1532, 1687, 1842, 1998]
ICON_YS = [202, 357, 512, 667, 822]

# 合成页面内容需要覆盖的最大滚动位移（含 620 的四行用例）。
_MAX_TEST_SHIFT = 700
# 固定 UI 栏高度（按 1080p 基准比例随帧高缩放）：模拟不随页面滚动移动的顶部/底部栏。
_TOP_UI_BASE_HEIGHT = 90
_BOTTOM_UI_BASE_HEIGHT = 70


def _build_content(
    icon_xs: list[int],
    icon_ys: list[int],
    row_height: int,
    *,
    width: int,
    frame_height: int,
    max_shift: int,
    seed: int,
) -> np.ndarray:
    """构造比单帧更高的合成页面内容：背景噪点 + 逐格带花纹的亮色卡片。

    页面内容按 ``icon_ys[0] + k * row_height`` 逐行铺满，保证翻页前后的帧都能
    裁到连续、带纹理的卡片行；每张卡片的颜色、文字条和圆点均由固定 seed 决定，
    使前后帧同一内容在位移后仍能唯一匹配。
    """
    content_height = max(
        frame_height + max_shift,
        max(icon_ys) + max_shift + row_height + 1,
    )
    rng = np.random.default_rng(seed)

    background = np.full((content_height, width, 3), (18, 20, 28), dtype=np.int16)
    background += rng.integers(0, 12, size=background.shape, dtype=np.int16)
    content = np.clip(background, 0, 255).astype(np.uint8)

    col_step = icon_xs[1] - icon_xs[0] if len(icon_xs) > 1 else row_height
    card_half_width = max(8, round(col_step * 0.45))
    card_half_height = max(8, round(row_height * 0.45))
    row_count = (content_height - icon_ys[0]) // row_height + 1

    for row_index in range(row_count):
        center_y = icon_ys[0] + row_index * row_height
        for center_x in icon_xs:
            x0, x1 = center_x - card_half_width, center_x + card_half_width
            y0, y1 = center_y - card_half_height, center_y + card_half_height
            base_color = tuple(int(value) for value in rng.integers(155, 245, size=3))
            cv2.rectangle(content, (x0, y0), (x1, y1), base_color, -1)

            # 卡片内部画深浅不一的“文字条”和随机圆点，保证每条带纹理独特。
            card_height = y1 - y0
            for line_index in range(5):
                line_y = y0 + round(card_height * (0.12 + line_index * 0.17))
                line_x0 = x0 + 10 + int(rng.integers(0, 10))
                line_x1 = x1 - 10 - int(rng.integers(0, 12))
                line_color = tuple(
                    int(value) for value in rng.integers(20, 130, size=3)
                )
                thickness = max(3, round(card_height * 0.06))
                cv2.rectangle(
                    content,
                    (line_x0, line_y),
                    (line_x1, line_y + thickness),
                    line_color,
                    -1,
                )
            for _ in range(6):
                point_x = int(rng.integers(x0 + 8, x1 - 8))
                point_y = int(rng.integers(y0 + 8, y1 - 8))
                radius = int(rng.integers(2, 6))
                point_color = tuple(
                    int(value) for value in rng.integers(0, 255, size=3)
                )
                cv2.circle(content, (point_x, point_y), radius, point_color, -1)
    return content


def _overlay_fixed_ui(frame: np.ndarray, *, seed: int = 7) -> np.ndarray:
    """叠加不随页面滚动移动的顶部/底部 UI 栏，模拟真实画面中的固定元素。"""
    result = frame.copy()
    height, width = result.shape[:2]
    rng = np.random.default_rng(seed)
    top_height = round(height * _TOP_UI_BASE_HEIGHT / FRAME_HEIGHT)
    bottom_height = round(height * _BOTTOM_UI_BASE_HEIGHT / FRAME_HEIGHT)
    top_ui = rng.integers(30, 80, size=(top_height, width, 3), dtype=np.uint8)
    bottom_ui = rng.integers(20, 70, size=(bottom_height, width, 3), dtype=np.uint8)
    result[:top_height] = top_ui
    result[height - bottom_height :] = bottom_ui
    return result


def _make_frames(
    content: np.ndarray,
    shift: int,
    *,
    height: int,
) -> tuple[np.ndarray, np.ndarray]:
    """从页面内容裁出翻页前（位移 0）与翻页后（位移 shift）两帧。"""
    before = _overlay_fixed_ui(content[0:height])
    after = _overlay_fixed_ui(content[shift : shift + height])
    return before, after


@pytest.fixture(scope="module")
def content_2560() -> np.ndarray:
    """2560x1080 目标帧的合成页面内容（模块内复用，避免重复生成）。"""
    return _build_content(
        ICON_XS,
        ICON_YS,
        ROW_HEIGHT,
        width=FRAME_WIDTH,
        frame_height=FRAME_HEIGHT,
        max_shift=_MAX_TEST_SHIFT,
        seed=20261220,
    )


@pytest.mark.parametrize(
    ("shift", "min_displacement", "max_displacement"),
    [
        (155, 0, None),
        (256, 205, 860),
        (308, 205, 860),
        (620, 0, 900),
    ],
    ids=["one-row-155", "partial-256", "two-rows-308", "four-rows-620"],
)
def test_measures_known_displacement(
    content_2560: np.ndarray,
    shift: int,
    min_displacement: int,
    max_displacement: int | None,
) -> None:
    """已知整数位移（含奇数位移与旧内容大部分滚出的 620）应被准确测出。"""
    before, after = _make_frames(content_2560, shift, height=FRAME_HEIGHT)
    result = measure_scroll_displacement(
        before,
        after,
        ICON_XS,
        ICON_YS,
        ROW_HEIGHT,
        min_displacement=min_displacement,
        max_displacement=max_displacement,
    )

    assert isinstance(result, ScrollDisplacement)
    assert result.valid is True
    assert result.reason == "ok"
    assert result.displacement is not None
    assert abs(result.displacement - shift) <= 5
    assert result.support >= MIN_CLUSTER_SUPPORT
    assert result.peak_score >= CONFIDENCE_THRESHOLD
    assert result.expected_min == min_displacement
    assert result.expected_max == max_displacement
    assert result.clusters
    assert isinstance(result.clusters[0], ScrollCluster)
    assert result.clusters[0].selected is True
    assert result.clusters[0].in_range is True


def test_measures_on_other_resolution_and_column_count() -> None:
    """1920x1080 的 9 列网格也应能测出相同位移。"""
    width, height = 1920, 1080
    row_height = 155
    icon_xs = [124 + 155 * index for index in range(9)]
    icon_ys = [202, 357, 512, 667, 822]
    content = _build_content(
        icon_xs,
        icon_ys,
        row_height,
        width=width,
        frame_height=height,
        max_shift=400,
        seed=20261221,
    )
    before, after = _make_frames(content, 256, height=height)

    result = measure_scroll_displacement(
        before,
        after,
        icon_xs,
        icon_ys,
        row_height,
        min_displacement=205,
        max_displacement=860,
    )

    assert result.valid is True
    assert result.displacement is not None
    assert abs(result.displacement - 256) <= 5


def test_measures_on_smaller_row_height_and_grid() -> None:
    """行高与行列数变化时（1600x900、行高 100）也应正常工作。"""
    width, height = 1600, 900
    row_height = 100
    icon_xs = [80 + 100 * index for index in range(8)]
    icon_ys = [150, 250, 350, 450, 550]
    content = _build_content(
        icon_xs,
        icon_ys,
        row_height,
        width=width,
        frame_height=height,
        max_shift=400,
        seed=20261222,
    )
    before, after = _make_frames(content, 256, height=height)

    result = measure_scroll_displacement(
        before,
        after,
        icon_xs,
        icon_ys,
        row_height,
        min_displacement=200,
        max_displacement=400,
    )

    assert result.valid is True
    assert result.displacement is not None
    assert abs(result.displacement - 256) <= 5


def test_rejects_candidate_outside_expected_range(content_2560: np.ndarray) -> None:
    """真实位移落在预期区间之外时不得误报，应返回 no_candidate_in_range。"""
    before, after = _make_frames(content_2560, 60, height=FRAME_HEIGHT)
    result = measure_scroll_displacement(
        before,
        after,
        ICON_XS,
        ICON_YS,
        ROW_HEIGHT,
        min_displacement=205,
        max_displacement=860,
    )

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == "no_candidate_in_range"
    assert result.support >= MIN_CLUSTER_SUPPORT
    assert result.clusters
    assert all(cluster.in_range is False for cluster in result.clusters)
    assert all(cluster.selected is False for cluster in result.clusters)
    assert result.expected_min == 205
    assert result.expected_max == 860


def test_negative_displacement_is_rejected_with_non_negative_min(
    content_2560: np.ndarray,
) -> None:
    """内容下移（负位移）不得借默认下界容差通过，避免误报固定 UI 小位移。"""
    before, _ = _make_frames(content_2560, 0, height=FRAME_HEIGHT)
    after = np.roll(before, 8, axis=0)

    result = measure_scroll_displacement(before, after, ICON_XS, ICON_YS, ROW_HEIGHT)

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == "no_candidate_in_range"
    assert result.clusters
    assert all(cluster.in_range is False for cluster in result.clusters)


def test_low_confidence_for_unrelated_after_frame(content_2560: np.ndarray) -> None:
    """翻页后画面与翻页前完全无关时，不应产生高置信候选条带。"""
    before, _ = _make_frames(content_2560, 0, height=FRAME_HEIGHT)
    rng = np.random.default_rng(20261223)
    after = rng.integers(0, 256, size=before.shape, dtype=np.uint8)

    result = measure_scroll_displacement(
        before,
        after,
        ICON_XS,
        ICON_YS,
        ROW_HEIGHT,
        min_displacement=0,
        max_displacement=900,
    )

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == "low_confidence"
    assert result.candidate_count == 0
    assert result.strip_count > 0
    assert result.clusters == []


def test_low_support_candidate_is_rejected(content_2560: np.ndarray) -> None:
    """只剩两条带匹配（support < 3）时，即使位移在预期区间内也应判低置信。"""
    before, _ = _make_frames(content_2560, 0, height=FRAME_HEIGHT)
    _, shifted = _make_frames(content_2560, 256, height=FRAME_HEIGHT)
    rng = np.random.default_rng(20261224)
    after = rng.integers(0, 256, size=before.shape, dtype=np.uint8)
    # 只保留 after 中 [412, 520) 这一段来自真实翻页结果：恰好覆盖位移 256 的
    # 两条候选条带（y_start=669/692），其余区域为噪声，support 达不到 3。
    after[412:520] = shifted[412:520]

    result = measure_scroll_displacement(
        before,
        after,
        ICON_XS,
        ICON_YS,
        ROW_HEIGHT,
        min_displacement=205,
        max_displacement=860,
    )

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == "low_confidence"
    assert result.support == 2
    assert result.candidate_count == 2
    assert result.clusters
    assert result.clusters[0].displacement == 256
    assert result.clusters[0].in_range is True
    assert result.clusters[0].selected is False


def test_black_frames_have_no_textured_strips() -> None:
    """全黑帧没有任何带纹理条带，应返回 no_textured_strips。"""
    before = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    after = before.copy()

    result = measure_scroll_displacement(before, after, ICON_XS, ICON_YS, ROW_HEIGHT)

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == "no_textured_strips"
    assert result.strip_count == 0
    assert result.candidate_count == 0
    assert result.clusters == []


def test_frame_size_mismatch_is_invalid() -> None:
    """前后帧尺寸不一致时应直接判无效，不做任何匹配。"""
    before = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    after = np.zeros((FRAME_HEIGHT, FRAME_WIDTH - 1, 3), dtype=np.uint8)

    result = measure_scroll_displacement(before, after, ICON_XS, ICON_YS, ROW_HEIGHT)

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == "frame_size_mismatch"
    payload = result.to_debug_dict()
    json.dumps(payload, ensure_ascii=False)
    assert payload["valid"] is False
    assert payload["displacement"] is None
    assert payload["clusters"] == []


@pytest.mark.parametrize(
    ("overrides", "expected_reason"),
    [
        (
            {
                "icon_x_list": [],
                "icon_y_list": ICON_YS,
                "row_height": ROW_HEIGHT,
            },
            "empty_grid",
        ),
        (
            {"icon_x_list": ICON_XS, "icon_y_list": ICON_YS, "row_height": 0},
            "invalid_row_height",
        ),
        (
            {
                "icon_x_list": ICON_XS,
                "icon_y_list": ICON_YS,
                "row_height": ROW_HEIGHT,
                "min_displacement": 500,
                "max_displacement": 100,
            },
            "invalid_range",
        ),
        (
            {
                "icon_x_list": [FRAME_WIDTH + 1],
                "icon_y_list": ICON_YS,
                "row_height": ROW_HEIGHT,
            },
            "grid_out_of_frame",
        ),
    ],
    ids=["empty-grid", "invalid-row-height", "invalid-range", "grid-out-of-frame"],
)
def test_invalid_inputs_are_rejected(
    overrides: dict[str, object],
    expected_reason: str,
) -> None:
    """非法网格/行高/区间/越界坐标都应返回明确的无效原因。"""
    frame = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    result = measure_scroll_displacement(frame, frame.copy(), **overrides)

    assert result.valid is False
    assert result.displacement is None
    assert result.reason == expected_reason


def test_debug_dict_is_json_serializable(content_2560: np.ndarray) -> None:
    """调试字典应可直接 JSON 序列化，并保留选中簇与边界信息。"""
    before, after = _make_frames(content_2560, 256, height=FRAME_HEIGHT)
    result = measure_scroll_displacement(
        before,
        after,
        ICON_XS,
        ICON_YS,
        ROW_HEIGHT,
        min_displacement=205,
        max_displacement=860,
    )

    payload = result.to_debug_dict()
    json.dumps(payload, ensure_ascii=False)

    assert payload["valid"] is True
    assert payload["displacement"] == result.displacement
    assert payload["reason"] == "ok"
    assert payload["expected_min"] == 205
    assert payload["expected_max"] == 860
    assert payload["confidence_threshold"] == CONFIDENCE_THRESHOLD
    assert isinstance(payload["clusters"], list)
    assert payload["clusters"]
    assert payload["clusters"][0]["selected"] is True
    assert payload["clusters"][0]["in_range"] is True
