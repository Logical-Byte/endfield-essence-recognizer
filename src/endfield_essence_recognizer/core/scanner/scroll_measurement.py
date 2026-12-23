"""翻页前后滚动净位移测量——用纵向条带模板匹配估算页面实际滚动量。

背景：触底后继续拖动会被游戏 clamp/弹回，指令距离不等于画面实际位移；末页
跳行需要按实测位移计算 ``scrolled_rows = ceil(displacement / row_height)``。
本模块只做纯算法：输入翻页前后两张稳定帧与有效网格，输出内容向上滚动的
像素数（正值 = 内容向上移动；负值仅可能来自固定 UI 或巧合纹理的伪匹配）。

算法（阈值由真实 trace 帧标定，见各常量注释）：

1. 转灰度，横向 ROI 取 ``[min(xs) - 0.2*col_step, max(xs) + 0.2*col_step]``，
   纵向候选条带只落在卡片区域 ``[min(ys) - 0.55*rh, max(ys) + 0.55*rh]``；
   条带高 ``0.55*rh``、步长 ``0.15*rh``，丢弃 std < 20 的低纹理条带。
2. 以 0.5 倍缩放做条带模板匹配（``TM_CCOEFF_NORMED``）。0.5 倍缩放采用精确
   2x2 盒式平均；为消除奇偶位移造成的半像素相位差，after 帧同时准备偶数行
   相位与奇数行相位两个版本，取相关分数更高者。条带锚点取缩放后条带顶行的
   2 倍原始行坐标，位移 = 锚点 - 匹配峰值对应的原始 y。
3. 每条带取最高峰，按 ``max(8, round(rh*0.06))`` 对高置信条带
   （分数 >= 0.985）做单链聚类；簇内至少 3 条带才通过置信门，且簇中位位移需
   落在 ``[min_displacement - 容差, max_displacement + 容差]`` 内；当
   ``min_displacement >= 0`` 时负位移一律视为越界（内容向上滚动语义，负位移
   只可能来自固定 UI 或巧合纹理）。
4. 在通过置信门且落在预期区间的簇中，取 support 最高、其次 total_score 最高的
   簇；``displacement = round(簇中位位移)``。否则 ``valid=False`` 并给出原因。

回退语义（调用方据此决定用实测值还是回退指令距离）：

- ``no_textured_strips``：没有任何条带通过纹理过滤（如全黑帧/纯色帧）。
- ``low_confidence``：没有分数达门限的候选条带，或所有高置信簇的 support < 3。
- ``no_candidate_in_range``：存在 support >= 3 的高置信簇，但全部在预期区间之外。
- 输入非法：``invalid_frame`` / ``frame_size_mismatch`` / ``empty_grid`` /
  ``invalid_row_height`` / ``invalid_grid`` / ``grid_out_of_frame`` /
  ``frame_too_small`` / ``invalid_range``。

已知边界：整页翻页（旧内容几乎全部滚出画面）时，残留的高分匹配通常来自固定
UI 或巧合纹理，位移接近 0 或为负；只要调用方给出合理的 ``min_displacement``
（如按末页拖动估算的最小预期位移），这些候选会被区间过滤判为无效，而不是
误报小位移。此场景下常见原因为 ``no_candidate_in_range`` 或 ``low_confidence``。

但卡片行具有高度周期性，重复纹理可能让整帧匹配在“差整行”的位移上得到
``support >= 3`` 且落在预期区间内的伪结果（如 1920×1080 的 ``182315``：真值
742px，整帧却以 276px 通过，候选 121/276/431/586 彼此相差一整行）。因此末页
不能只凭整帧 ``valid=true`` 就跳行：调用方还会用额外滚动段实测与两页有效偏移
拼出总位移，并在两者滚动行数冲突时采用补测值。
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence

# 横向 ROI 在网格左右各外扩的比例（相对列步长）：覆盖卡片边缘，同时避开右侧面板。
X_MARGIN_RATIO = 0.2

# 纵向候选条带区域的上下外扩比例（相对行高）：卡片上下各留半行余量，保证滚动后
# 仍能看到相邻行的纹理。
Y_MARGIN_RATIO = 0.55

# 条带高与步长相对行高的比例：条带高约半行可包含完整卡片局部纹理，步长 0.15 行
# 使相邻条带高度重叠，同一真实位移能积累足够 support。
STRIP_HEIGHT_RATIO = 0.55
STRIP_STEP_RATIO = 0.15

# 条带纹理过滤：原始灰度条带 std < 20 视为无纹理（纯色/全黑/低对比背景），不参与
# 匹配。真实帧卡片条带 std 约 63~94，阈值留足余量。
MIN_STRIP_STD = 20.0

# 单条带最高相关分数达到该值才视为高置信候选。真实帧正确位移的条带分数约
# 0.998~0.9995；整页翻页时固定 UI 的伪匹配也可能 >= 0.99，因此仍需区间过滤。
CONFIDENCE_THRESHOLD = 0.985

# 簇内高置信条带数下限：至少 3 条带指向同一位移才认为结果可信。
MIN_CLUSTER_SUPPORT = 3

# 聚类容差 = max(8, round(row_height * 0.06))：行高 155 时为 9 像素，覆盖 0.5 倍
# 缩放 ±2 像素的量化误差与轻微行偏移。
CLUSTER_TOLERANCE_RATIO = 0.06
MIN_CLUSTER_TOLERANCE = 8

# 调试摘要中最多保留的候选簇数量。
MAX_REPORTED_CLUSTERS = 5

# 偶数相位分数已达“近乎完美匹配”时跳过奇数相位匹配，减少一半模板匹配耗时；
# 此时两个相位对应的位移最多相差 1 像素，不影响 ±5 像素级精度。
_ODD_PHASE_SKIP_SCORE = 0.995


@dataclass
class ScrollCluster:
    """一个候选位移簇的摘要（由高置信条带按位移聚类得到）。

    Attributes:
        displacement: 簇内条带位移中位数四舍五入后的整数位移（像素）。
        support: 簇内高置信条带数量。
        peak_score: 簇内条带最高相关分数。
        total_score: 簇内条带相关分数之和。
        in_range: 该簇位移是否落在调用方给定的预期区间内（含聚类容差）。
        selected: 是否为最终选中的簇（只有 ``valid=True`` 时恰好一个为真）。
    """

    displacement: int
    support: int
    peak_score: float
    total_score: float
    in_range: bool
    selected: bool

    def to_debug_dict(self) -> dict[str, object]:
        """转换为可 JSON 序列化的调试字典。"""
        return {
            "displacement": self.displacement,
            "support": self.support,
            "peak_score": round(self.peak_score, 4),
            "total_score": round(self.total_score, 4),
            "in_range": self.in_range,
            "selected": self.selected,
        }


@dataclass
class ScrollDisplacement:
    """翻页前后滚动净位移测量结果。

    Attributes:
        valid: 是否得到可信位移；``False`` 时调用方应回退到指令距离或其它的兜底。
        displacement: 内容向上滚动的像素数（``valid=True`` 时非空；无效时为 ``None``）。
        reason: 结果原因：``ok`` / ``no_textured_strips`` / ``low_confidence`` /
            ``no_candidate_in_range``，或输入非法时的具体原因。
        support: 最佳候选簇（有效时为选中簇，无效时为 support 最高的簇）的条带数；
            没有任何候选簇时为 0。
        peak_score: 最佳候选簇内的最高相关分数；无候选簇时为 0.0。
        total_score: 最佳候选簇内的相关分数之和；无候选簇时为 0.0。
        candidate_count: 分数达到置信门限、参与聚类的条带数。
        expected_min: 调用方给定的最小预期位移。
        expected_max: 调用方给定的最大预期位移；未限制时为 ``None``。
        clusters: 按 support、total_score 排序的前 ``MAX_REPORTED_CLUSTERS`` 个候选簇
            摘要；有效时选中簇排在首位。
        strip_count: 通过纹理过滤并完成匹配的条带数。
        cluster_count: 聚类得到的候选簇总数（含未通过置信门的簇）。
        cluster_tolerance: 本次使用的聚类容差（像素）。
    """

    valid: bool
    displacement: int | None
    reason: str
    support: int
    peak_score: float
    total_score: float
    candidate_count: int
    expected_min: int
    expected_max: int | None
    clusters: list[ScrollCluster]
    strip_count: int = 0
    cluster_count: int = 0
    cluster_tolerance: int = 0

    def to_debug_dict(self) -> dict[str, object]:
        """转换为可 JSON 序列化的调试字典（供引擎调试事件/可视化使用）。"""
        return {
            "valid": self.valid,
            "displacement": self.displacement,
            "reason": self.reason,
            "support": self.support,
            "peak_score": round(self.peak_score, 4),
            "total_score": round(self.total_score, 4),
            "candidate_count": self.candidate_count,
            "strip_count": self.strip_count,
            "cluster_count": self.cluster_count,
            "expected_min": self.expected_min,
            "expected_max": self.expected_max,
            "cluster_tolerance": self.cluster_tolerance,
            "confidence_threshold": CONFIDENCE_THRESHOLD,
            "clusters": [cluster.to_debug_dict() for cluster in self.clusters],
        }


@dataclass(frozen=True)
class _ScrollGeometry:
    """匹配用的 ROI 与条带几何参数（原始像素坐标）。"""

    frame_height: int
    frame_width: int
    roi_x0: int
    roi_x1: int
    strip_height: int
    strip_step: int
    region_y0: int
    region_y1: int


@dataclass(frozen=True)
class _PhaseImages:
    """0.5 倍缩放后的偶数/奇数行相位图像。"""

    before_even: np.ndarray
    after_even: np.ndarray
    after_odd: np.ndarray


@dataclass(frozen=True)
class _StripMatch:
    """单条带的匹配结果：条带起始 y（原始像素）、最高分数与对应位移。"""

    y_start: int
    score: float
    shift: int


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


def _validate_frames(before_frame: np.ndarray, after_frame: np.ndarray) -> str | None:
    """校验两张帧的数组形态并返回不可用原因；可用时返回 None。"""
    for frame in (before_frame, after_frame):
        if not isinstance(frame, np.ndarray):
            return "invalid_frame"
        if frame.ndim not in (2, 3) or frame.size == 0:
            return "invalid_frame"
        if frame.dtype != np.uint8:
            return "invalid_frame"
        if frame.ndim == 3 and frame.shape[2] not in (1, 3, 4):
            return "invalid_frame"
    if before_frame.shape[:2] != after_frame.shape[:2]:
        return "frame_size_mismatch"
    return None


def _validate_grid(
    icon_x_list: Sequence[int] | None,
    icon_y_list: Sequence[int] | None,
    row_height: int,
    *,
    frame_width: int,
    frame_height: int,
) -> tuple[list[int], list[int], int, str | None]:
    """校验网格与行高，返回整数化后的坐标和不可用原因。"""
    icon_xs = _coerce_int_list(icon_x_list)
    icon_ys = _coerce_int_list(icon_y_list)
    if icon_xs is None or icon_ys is None:
        return [], [], 0, "invalid_grid"
    if not icon_xs or not icon_ys:
        return [], [], 0, "empty_grid"
    row_height_value = _coerce_row_height(row_height)
    if row_height_value is None:
        return [], [], 0, "invalid_row_height"
    if not _is_strictly_increasing(icon_xs) or not _is_strictly_increasing(icon_ys):
        return [], [], 0, "invalid_grid"
    if any(x < 0 or x >= frame_width for x in icon_xs) or any(
        y < 0 or y >= frame_height for y in icon_ys
    ):
        return [], [], 0, "grid_out_of_frame"
    return icon_xs, icon_ys, row_height_value, None


def _resolve_geometry(
    icon_xs: Sequence[int],
    icon_ys: Sequence[int],
    row_height: int,
    *,
    frame_height: int,
    frame_width: int,
) -> tuple[_ScrollGeometry | None, str | None]:
    """根据网格与帧尺寸计算 ROI、候选条带区域和条带步长。"""
    if frame_height < 4 or frame_width < 4:
        return None, "frame_too_small"

    col_step = icon_xs[1] - icon_xs[0] if len(icon_xs) > 1 else row_height
    roi_x0 = max(0, round(min(icon_xs) - X_MARGIN_RATIO * col_step))
    roi_x1 = min(frame_width, round(max(icon_xs) + X_MARGIN_RATIO * col_step))
    if roi_x1 - roi_x0 < 8:
        return None, "invalid_grid"

    strip_height = max(2, round(STRIP_HEIGHT_RATIO * row_height))
    strip_step = max(1, round(STRIP_STEP_RATIO * row_height))
    region_y0 = max(0, round(min(icon_ys) - Y_MARGIN_RATIO * row_height))
    region_y1 = min(frame_height, round(max(icon_ys) + Y_MARGIN_RATIO * row_height))
    if region_y1 - region_y0 < strip_height:
        return None, "invalid_grid"

    geometry = _ScrollGeometry(
        frame_height=frame_height,
        frame_width=frame_width,
        roi_x0=roi_x0,
        roi_x1=roi_x1,
        strip_height=strip_height,
        strip_step=strip_step,
        region_y0=region_y0,
        region_y1=region_y1,
    )
    return geometry, None


def _to_gray(frame: np.ndarray) -> np.ndarray:
    """把 BGR/BGRA/单通道帧转换为灰度图（2D 灰度帧原样返回）。"""
    if frame.ndim == 2:
        return frame
    channel_count = frame.shape[2]
    if channel_count == 1:
        return frame[:, :, 0]
    if channel_count == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)


def _prepare_phase_images(
    before_gray: np.ndarray,
    after_gray: np.ndarray,
    geometry: _ScrollGeometry,
) -> _PhaseImages:
    """按 0.5 倍精确 2x2 盒式平均生成偶数/奇数行相位的缩放图。

    before 只取偶数相位（原始行 0,2,4,...）；after 额外取从原始行 1 开始的奇数
    相位。原始位移为偶数时偶数相位对齐，为奇数时奇数相位对齐，因此任意整数
    位移都能得到近乎满分的相关分数。
    """
    scaled_width = (geometry.roi_x1 - geometry.roi_x0) // 2
    crop_x0 = geometry.roi_x0
    crop_x1 = crop_x0 + 2 * scaled_width
    even_height = geometry.frame_height // 2
    odd_height = (geometry.frame_height - 1) // 2

    before_even = cv2.resize(
        before_gray[0 : 2 * even_height, crop_x0:crop_x1],
        (scaled_width, even_height),
        interpolation=cv2.INTER_AREA,
    )
    after_even = cv2.resize(
        after_gray[0 : 2 * even_height, crop_x0:crop_x1],
        (scaled_width, even_height),
        interpolation=cv2.INTER_AREA,
    )
    after_odd = cv2.resize(
        after_gray[1 : 1 + 2 * odd_height, crop_x0:crop_x1],
        (scaled_width, odd_height),
        interpolation=cv2.INTER_AREA,
    )
    return _PhaseImages(
        before_even=before_even,
        after_even=after_even,
        after_odd=after_odd,
    )


def _strip_has_texture(
    before_gray: np.ndarray,
    geometry: _ScrollGeometry,
    y_start: int,
) -> bool:
    """判断原始灰度条带是否有足够纹理（std >= MIN_STRIP_STD）。"""
    strip = before_gray[
        y_start : y_start + geometry.strip_height,
        geometry.roi_x0 : geometry.roi_x1,
    ]
    return float(strip.std()) >= MIN_STRIP_STD


def _match_strip(
    phases: _PhaseImages,
    *,
    y_start: int,
    strip_height: int,
) -> _StripMatch | None:
    """在 after 的两个相位中匹配单条带，返回最高分数与对应整数位移。"""
    scaled_start = y_start // 2
    scaled_end = (y_start + strip_height) // 2
    template = phases.before_even[scaled_start:scaled_end, :]
    if template.size == 0 or template.shape[0] > phases.after_even.shape[0]:
        return None

    even_result = cv2.matchTemplate(phases.after_even, template, cv2.TM_CCOEFF_NORMED)
    _, even_score, _, even_location = cv2.minMaxLoc(even_result)
    best_score = float(even_score)
    # 偶数相位：after 原始 y = 2 * peak_y
    best_shift = 2 * (scaled_start - even_location[1])

    if (
        best_score < _ODD_PHASE_SKIP_SCORE
        and template.shape[0] <= phases.after_odd.shape[0]
    ):
        odd_result = cv2.matchTemplate(phases.after_odd, template, cv2.TM_CCOEFF_NORMED)
        _, odd_score, _, odd_location = cv2.minMaxLoc(odd_result)
        if odd_score > best_score:
            best_score = float(odd_score)
            # 奇数相位：after 原始 y = 1 + 2 * peak_y
            best_shift = 2 * (scaled_start - odd_location[1]) - 1

    return _StripMatch(y_start=y_start, score=best_score, shift=best_shift)


def _is_in_range(
    displacement: int,
    expected_min: int,
    expected_max: int | None,
    tolerance: int,
) -> bool:
    """判断候选位移是否落在预期区间内（区间两端各加聚类容差）。

    位移语义是“内容向上滚动”，负位移只可能来自固定 UI 或巧合纹理；当调用方
    给出非负下界（含默认 0）时，不允许负位移借下界容差通过，避免整页翻页时
    把 -8 像素之类的伪匹配误报成有效小位移。显式传入负的 ``min_displacement``
    时才接受负位移。
    """
    if displacement < expected_min - tolerance:
        return False
    if expected_min >= 0 and displacement < 0:
        return False
    return expected_max is None or displacement <= expected_max + tolerance


def _build_clusters(
    matches: Sequence[_StripMatch],
    tolerance: int,
    *,
    expected_min: int,
    expected_max: int | None,
) -> list[ScrollCluster]:
    """按位移对高置信条带做单链聚类，并生成候选簇摘要。"""
    ordered = sorted(matches, key=lambda match: (match.shift, match.y_start))
    groups: list[list[_StripMatch]] = []
    for match in ordered:
        if groups and match.shift - groups[-1][-1].shift <= tolerance:
            groups[-1].append(match)
        else:
            groups.append([match])

    clusters: list[ScrollCluster] = []
    for group in groups:
        median_shift = float(np.median([match.shift for match in group]))
        displacement = round(median_shift)
        clusters.append(
            ScrollCluster(
                displacement=displacement,
                support=len(group),
                peak_score=max(match.score for match in group),
                total_score=sum(match.score for match in group),
                in_range=_is_in_range(
                    displacement, expected_min, expected_max, tolerance
                ),
                selected=False,
            )
        )
    return clusters


def _invalid_result(
    reason: str,
    *,
    expected_min: int = 0,
    expected_max: int | None = None,
    strip_count: int = 0,
    candidate_count: int = 0,
    cluster_count: int = 0,
    cluster_tolerance: int = 0,
    clusters: list[ScrollCluster] | None = None,
) -> ScrollDisplacement:
    """构造无效结果；有候选簇时可带上最佳簇的 support/分数供诊断。"""
    best_cluster = clusters[0] if clusters else None
    return ScrollDisplacement(
        valid=False,
        displacement=None,
        reason=reason,
        support=best_cluster.support if best_cluster is not None else 0,
        peak_score=best_cluster.peak_score if best_cluster is not None else 0.0,
        total_score=best_cluster.total_score if best_cluster is not None else 0.0,
        candidate_count=candidate_count,
        expected_min=expected_min,
        expected_max=expected_max,
        clusters=clusters if clusters is not None else [],
        strip_count=strip_count,
        cluster_count=cluster_count,
        cluster_tolerance=cluster_tolerance,
    )


def measure_scroll_displacement(
    before_frame: np.ndarray,
    after_frame: np.ndarray,
    icon_x_list: Sequence[int],
    icon_y_list: Sequence[int],
    row_height: int,
    *,
    min_displacement: int = 0,
    max_displacement: int | None = None,
) -> ScrollDisplacement:
    """测量翻页前后页面的纵向净位移（内容向上滚动为正）。

    调用方应传入翻页前后两张**稳定帧**（拖动/回弹结束后的截图）与有效网格
    坐标；``min_displacement`` / ``max_displacement`` 用于过滤固定 UI 或巧合
    纹理造成的伪匹配，建议按本次拖动指令距离与 clamp 容差给出（例如末页拖动
    取 ``min ≈ 最小可能实际位移``、``max ≈ 最大可能实际位移``）。

    Args:
        before_frame: 翻页前整帧截图，``(H, W, 3)`` BGR uint8（也支持 BGRA、
            单通道或 2D 灰度 uint8）；与 ``after_frame`` 尺寸必须一致。
        after_frame: 翻页后整帧截图，格式要求同 ``before_frame``。
        icon_x_list: 有效网格各列的 X 坐标（逻辑像素，严格递增，须在帧内）。
        icon_y_list: 有效网格各行的 Y 坐标（逻辑像素，严格递增，须在帧内）。
        row_height: 相邻行中心的间距（像素，必须为正）；决定条带高度/步长、
            聚类容差和候选条带区域。
        min_displacement: 可接受的最小位移（像素，含聚类容差），默认 0；
            为非负数时负位移一律视为越界，显式传负值才接受负位移。
        max_displacement: 可接受的最大位移（像素，含聚类容差）；``None`` 表示
            不设上限。

    Returns:
        ScrollDisplacement：``valid=True`` 时 ``displacement`` 为整数像素位移；
        输入非法或置信不足时 ``valid=False``、``displacement=None``，并由
        ``reason`` 说明原因。本函数对非法输入不抛异常（类型错误除外）。
    """
    # 1. 预期区间：先解析，便于后续无效结果也能带上边界。
    try:
        expected_min = int(min_displacement)
        expected_max = None if max_displacement is None else int(max_displacement)
    except (TypeError, ValueError):
        return _invalid_result("invalid_range")
    if expected_max is not None and expected_max < expected_min:
        return _invalid_result(
            "invalid_range",
            expected_min=expected_min,
            expected_max=expected_max,
        )

    # 2. 帧与网格校验（全部返回无效结果，不抛异常）。
    frame_error = _validate_frames(before_frame, after_frame)
    if frame_error is not None:
        return _invalid_result(
            frame_error,
            expected_min=expected_min,
            expected_max=expected_max,
        )

    frame_height, frame_width = before_frame.shape[:2]
    icon_xs, icon_ys, row_height_value, grid_error = _validate_grid(
        icon_x_list,
        icon_y_list,
        row_height,
        frame_width=frame_width,
        frame_height=frame_height,
    )
    if grid_error is not None:
        return _invalid_result(
            grid_error,
            expected_min=expected_min,
            expected_max=expected_max,
        )

    geometry, geometry_error = _resolve_geometry(
        icon_xs,
        icon_ys,
        row_height_value,
        frame_height=frame_height,
        frame_width=frame_width,
    )
    if geometry_error is not None or geometry is None:
        return _invalid_result(
            geometry_error or "invalid_grid",
            expected_min=expected_min,
            expected_max=expected_max,
        )

    tolerance = max(
        MIN_CLUSTER_TOLERANCE, round(CLUSTER_TOLERANCE_RATIO * row_height_value)
    )
    before_gray = _to_gray(before_frame)
    after_gray = _to_gray(after_frame)
    phases = _prepare_phase_images(before_gray, after_gray, geometry)

    # 3. 逐条带：纹理过滤 -> 双相位模板匹配。
    strip_matches: list[_StripMatch] = []
    textured_count = 0
    for y_start in range(
        geometry.region_y0,
        geometry.region_y1 - geometry.strip_height + 1,
        geometry.strip_step,
    ):
        if not _strip_has_texture(before_gray, geometry, y_start):
            continue
        match = _match_strip(
            phases,
            y_start=y_start,
            strip_height=geometry.strip_height,
        )
        if match is None:
            continue
        textured_count += 1
        strip_matches.append(match)

    if textured_count == 0:
        return _invalid_result(
            "no_textured_strips",
            expected_min=expected_min,
            expected_max=expected_max,
            cluster_tolerance=tolerance,
        )

    # 4. 高置信条带聚类。分数不足门限的条带不参与 support 统计。
    confident_matches = [
        match for match in strip_matches if match.score >= CONFIDENCE_THRESHOLD
    ]
    if not confident_matches:
        return _invalid_result(
            "low_confidence",
            expected_min=expected_min,
            expected_max=expected_max,
            strip_count=textured_count,
            candidate_count=0,
            cluster_tolerance=tolerance,
        )

    clusters = _build_clusters(
        confident_matches,
        tolerance,
        expected_min=expected_min,
        expected_max=expected_max,
    )
    # 先按 support、再按总分排序；未选中时 clusters[0] 即最佳候选簇。
    clusters.sort(
        key=lambda cluster: (
            -cluster.support,
            -cluster.total_score,
            cluster.displacement,
        )
    )
    cluster_count = len(clusters)

    qualified_clusters = [
        cluster for cluster in clusters if cluster.support >= MIN_CLUSTER_SUPPORT
    ]
    in_range_clusters = [cluster for cluster in qualified_clusters if cluster.in_range]

    # 5. 未通过门槛：区分“分数/支持度不足”与“有候选但不在预期区间”。
    if not in_range_clusters:
        reason = "low_confidence" if not qualified_clusters else "no_candidate_in_range"
        return _invalid_result(
            reason,
            expected_min=expected_min,
            expected_max=expected_max,
            strip_count=textured_count,
            candidate_count=len(confident_matches),
            cluster_count=cluster_count,
            cluster_tolerance=tolerance,
            clusters=clusters[:MAX_REPORTED_CLUSTERS],
        )

    selected = in_range_clusters[0]
    selected.selected = True
    # 选中簇排到首位，保证调试摘要里能一眼看到最终采用的候选。
    selected_index = clusters.index(selected)
    clusters.insert(0, clusters.pop(selected_index))

    return ScrollDisplacement(
        valid=True,
        displacement=selected.displacement,
        reason="ok",
        support=selected.support,
        peak_score=selected.peak_score,
        total_score=selected.total_score,
        candidate_count=len(confident_matches),
        expected_min=expected_min,
        expected_max=expected_max,
        clusters=clusters[:MAX_REPORTED_CLUSTERS],
        strip_count=textured_count,
        cluster_count=cluster_count,
        cluster_tolerance=tolerance,
    )


__all__ = [
    "CLUSTER_TOLERANCE_RATIO",
    "CONFIDENCE_THRESHOLD",
    "MAX_REPORTED_CLUSTERS",
    "MIN_CLUSTER_SUPPORT",
    "MIN_CLUSTER_TOLERANCE",
    "MIN_STRIP_STD",
    "STRIP_HEIGHT_RATIO",
    "STRIP_STEP_RATIO",
    "X_MARGIN_RATIO",
    "Y_MARGIN_RATIO",
    "ScrollCluster",
    "ScrollDisplacement",
    "measure_scroll_displacement",
]
