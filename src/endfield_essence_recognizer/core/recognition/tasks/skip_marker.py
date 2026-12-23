"""未点开卡片上的"已操作标记"检测（锁定 / 弃用）。

扫描前预判：用户已经处理过的卡片会在卡片左下角留下状态角标 —— 锁定（保留）
或弃用（作为养成材料）。两种角标出现在**同一个位置**，因此共用同一个搜索窗，
对每个标记模板分别做模板匹配。任一模板命中即认为该格已被用户决定过，
用于跳过"点击 → 整屏识别"的完整流程。它只省时间，不改变任何判定语义。

为何没有复用 ``TemplateRecognizer``
----------------------------------
1. 未命中是**常态**（一页里多数卡片没有任何标记），而 ``TemplateRecognizer``
   在分数低于阈值时会逐次 ``logger.warning``；直接复用会让每次扫描刷出上百条告警。
2. 这里的高低阈值按本场景实测标定（见 ``_HIGH_THRESHOLD``），与面板图标识别
   所用的 0.75 / 0.50 不是一个量级，沿用会全部落空。
3. 面板上的"已锁定 / 未锁定"按钮图标与卡片角标是**两种不同的渲染**
   （面板图标是深底白锁、高对比；卡片角标是亮底淡色描边、低对比），
   实测互相替代的匹配分数比噪声还低，因此必须使用从截图裁出的专用模板。

末页触底时最后一行常被底部渐变压暗，角标下半部被遮住，普通灰度匹配会从
0.9 左右掉到 0.3~0.4；此时用高通滤波后的颜色/灰度通道做低对比度回退
（见 ``_LOW_CONTRAST_THRESHOLD``），避免把已经处理过的末行卡片当成未处理。

因此本模块只做检测（返回分数），阈值判断与日志由调用方决定。
"""

from __future__ import annotations

import importlib.resources
from enum import StrEnum
from typing import TYPE_CHECKING, NamedTuple

import cv2
import numpy as np

from endfield_essence_recognizer.core.layout.base import Point
from endfield_essence_recognizer.utils.image import load_image, to_gray_image
from endfield_essence_recognizer.utils.log import logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cv2.typing import MatLike


class SkipMarkerLabel(StrEnum):
    """卡片上的"已操作标记"类型（都表示用户已经对这张卡片做出决定）。"""

    LOCKED = "已锁定"
    """锁定 = 决定保留。"""

    DEPRECATED = "已弃用"
    """弃用 = 作为养成材料。"""


class MarkerLocation(NamedTuple):
    """整帧定位到的一个角标（仅调试可视化使用）。

    ``x``/``y`` 是角标模板左上角，``width``/``height`` 是模板尺寸，均为逻辑像素。
    """

    label: SkipMarkerLabel
    score: float
    x: int
    y: int
    width: int
    height: int


#: 卡片状态标记模板（均从 2560x1080 截图裁出，20x20）。
#: 锁定与弃用角标渲染在卡片的同一位置，所以共用下面的搜索窗。
_MARKER_TEMPLATES: tuple[tuple[str, SkipMarkerLabel], ...] = (
    ("卡片锁定标记.png", SkipMarkerLabel.LOCKED),
    ("卡片弃用标记.png", SkipMarkerLabel.DEPRECATED),
)

#: 角标搜索窗相对格子点击坐标（``essence_icon_x_list`` / ``essence_icon_y_list``
#: 的元素）的偏移与尺寸。
#: 实测（2560x1080）：锁定角标左上角落在 dx∈[-70, -67]、dy∈[46, 47]；
#: 弃用角标落在 dx=-68、dy=47，即两者位置一致，跨度不超过 3px x 1px。
#: 窗口在四个方向各留约 10px 余量，用于容纳不同分辨率下网格取整与格距累积
#: 带来的漂移（2560 宽下 13 列累计约 3px）。
#: 窗口远小于 155px 的格距，不会覆盖到相邻格子的角标。
_SEARCH_OFFSET_X = -80
_SEARCH_OFFSET_Y = 36
_SEARCH_WIDTH = 43
_SEARCH_HEIGHT = 41

#: 判定阈值，对两个标记模板通用。实测噪声底与信号之间的空档：
#: - 锁定标记：已锁定格最低 0.819，未标记格最高 0.350（有锁定标记的整页）
#:   与 0.361（无标记的整页）；
#: - 弃用标记：已弃用格最低 0.902，未标记格最高 0.130，且它在已锁定格上的
#:   交叉分数最高 0.395（不会把锁定格误判为弃用）。
#: 两侧信号都远高于 0.45，阈值从 0.45 扫到 0.70 结果不变。
_HIGH_THRESHOLD = 0.45

#: 低对比度回退阈值：普通灰度匹配低于 ``_HIGH_THRESHOLD`` 时，用高通滤波后
#: 的模板再匹配一次。末页触底时最后一行常被底部渐变压暗、角标下半部被遮住，
#: 普通匹配会从 0.9 左右掉到 0.33~0.42；高通滤波去掉缓慢变化的背景后，
#: 弃用角标在饱和度/红通道上、锁定角标在灰度/红通道上可回到 0.7 以上，
#: 而无角标格最高约 0.39。取 0.50 留出余量；只在普通匹配不足时才启用，
#: 避免改变正常行的既有分数与阈值标定。
_LOW_CONTRAST_THRESHOLD = 0.50

#: 低对比度回退的高通滤波 Gaussian sigma（像素）。20x20 角标在 sigma=2 时
#: 仍保留轮廓，2px 以上的缓慢渐变与阴影被抑制。
_HIGH_PASS_SIGMA = 2.0

#: 越界格（翻页后顶部被裁切的半张卡片）的分数，即"无法判断"。
_UNDETERMINED_SCORE = -1.0

#: 角标模板左上角相对格子点击坐标的实测偏移。
#: 逐格搜索窗是围绕该位置留余量得到的；调试可视化用它把整帧定位到的角标
#: 反推回"卡片中心"，再与配置网格比较，见 ``SkipMarkerDetector.locate_markers``。
_MARKER_TOP_LEFT_DX = -68
_MARKER_TOP_LEFT_DY = 47

#: 整帧定位（仅调试可视化）的匹配阈值。实测真角标 0.89~0.97，错位时噪声峰值
#: 约 0.71；锁定角标历史最低 0.819，取 0.80 留余量。
_LOCATE_THRESHOLD = 0.80

#: 整帧定位的非极大值抑制间距。模板 20x20，邻格角标间距约 155px。
_LOCATE_NMS_DISTANCE = 25


def marker_search_window(center: Point) -> tuple[int, int, int, int]:
    """返回以格子点击坐标为准的角标搜索窗 ``(x0, y0, x1, y1)``。

    坐标为逻辑像素，右/下边界不含（与图像切片语义一致）。调用方与调试
    查看器应使用同一个窗口定义，避免两边各自维护偏移常量。
    """
    x0 = center.x + _SEARCH_OFFSET_X
    y0 = center.y + _SEARCH_OFFSET_Y
    return x0, y0, x0 + _SEARCH_WIDTH, y0 + _SEARCH_HEIGHT


def _high_pass(channel: MatLike, sigma: float = _HIGH_PASS_SIGMA) -> MatLike:
    """对单通道图做高通滤波（原图 − 高斯低通），压低缓慢变化的背景。"""
    data = channel.astype(np.float32)
    return data - cv2.GaussianBlur(data, (0, 0), sigma)


def _build_low_contrast_templates(
    label: SkipMarkerLabel,
    color_template: MatLike,
) -> dict[str, MatLike]:
    """为低对比度回退预计算各颜色通道的高通模板。

    弃用角标是粉红色，用灰度、红通道与饱和度三种高通结果的最高分；
    锁定角标是浅灰描边，饱和度没有区分度，只用灰度与红通道。
    """
    bgr = color_template[:, :, :3]
    channels = {
        "gray": _high_pass(to_gray_image(bgr)),
        "red": _high_pass(bgr[:, :, 2]),
    }
    if label is SkipMarkerLabel.DEPRECATED:
        saturation = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1]
        channels["saturation"] = _high_pass(saturation)
    return channels


class SkipMarkerDetector:
    """检测未点开卡片上的"已操作"标记（锁定 / 弃用）。"""

    def __init__(self, name: str = "SkipMarkerDetector") -> None:
        self.name = name
        self._templates: list[tuple[SkipMarkerLabel, MatLike]] = []
        self._low_contrast_templates: dict[SkipMarkerLabel, dict[str, MatLike]] = {}

    def __str__(self) -> str:
        return f"[{self.name}]"

    def load_templates(self) -> None:
        """从包资源加载全部标记模板。

        单个模板加载失败只记录错误并跳过它：本检测器在应用启动时构造，
        不能因为一张模板缺失就阻断启动。全部模板都失败时 ``loaded`` 为假，
        调用方会安全降级为"不做任何跳过"，只有部分失败时对应的那类标记
        不会被识别。
        """
        templates_dir = (
            importlib.resources.files("endfield_essence_recognizer")
            / "templates/screenshot"
        )
        loaded: list[tuple[SkipMarkerLabel, MatLike]] = []
        low_contrast: dict[SkipMarkerLabel, dict[str, MatLike]] = {}
        for filename, label in _MARKER_TEMPLATES:
            try:
                with importlib.resources.as_file(templates_dir / filename) as path:
                    image = load_image(path, cv2.IMREAD_GRAYSCALE)
                loaded.append((label, image))
            except Exception as e:
                logger.error(f"{self} 加载标记模板失败 {filename}: {e}")
                continue
            # 低对比度回退需要颜色信息；加载失败只关闭该模板的回退，
            # 不影响已经可用的普通灰度匹配。
            try:
                with importlib.resources.as_file(templates_dir / filename) as path:
                    color_image = load_image(path, cv2.IMREAD_COLOR)
                low_contrast[label] = _build_low_contrast_templates(label, color_image)
            except Exception as e:
                logger.warning(
                    f"{self} 加载低对比度回退模板失败 {filename}: {e}；"
                    "该类型仍使用普通灰度匹配"
                )
        self._templates = loaded
        self._low_contrast_templates = low_contrast

    @property
    def loaded(self) -> bool:
        """是否至少加载成功了一个标记模板。"""
        return bool(self._templates)

    @property
    def loaded_labels(self) -> set[SkipMarkerLabel]:
        """已成功加载模板的标记类型。"""
        return {label for label, _template in self._templates}

    def score_cell(
        self,
        frame: MatLike,
        center: Point,
        label: SkipMarkerLabel | None = None,
    ) -> float:
        """返回单个格子上标记模板的最高匹配分数。

        Args:
            frame: 整页截图（灰度或彩色均可）。
            center: 该格子的点击坐标（``essence_icon_*_list`` 元素）。
            label: 只比较该类型的模板；``None`` 表示比较全部模板。

        Returns:
            最高匹配分数；搜索窗越界（无法判断）时返回 ``_UNDETERMINED_SCORE``。
        """
        _label, best_score = self.score_cell_by_label(frame, center, label)
        return best_score

    def score_cell_by_label(
        self,
        frame: MatLike,
        center: Point,
        label: SkipMarkerLabel | None = None,
    ) -> tuple[SkipMarkerLabel | None, float]:
        """返回 ``(分数最高的标记类型, 该分数)``。

        Args:
            frame: 整页截图。
            center: 该格子的点击坐标。
            label: 只比较该类型的模板；``None`` 表示比较全部模板。

        Returns:
            没有任何模板可比（未加载或搜索窗越界）时返回 ``(None, _UNDETERMINED_SCORE)``。
            普通灰度匹配不足时，可能返回高通滤波回退得到的标签与分数。
        """
        x0, y0, x1, y1 = marker_search_window(center)
        # 负索引会从图像末尾反向切片，取到无关像素；必须显式拒绝越界窗口
        if x0 < 0 or y0 < 0 or x1 > frame.shape[1] or y1 > frame.shape[0]:
            return None, _UNDETERMINED_SCORE
        patch = frame[y0:y1, x0:x1]
        gray_patch = to_gray_image(patch)

        best_label: SkipMarkerLabel | None = None
        best_score = _UNDETERMINED_SCORE
        for template_label, template in self._templates:
            if label is not None and template_label is not label:
                continue
            template_height, template_width = template.shape[:2]
            if patch.shape[0] < template_height or patch.shape[1] < template_width:
                continue
            # matchTemplate 要求图像与模板 dtype 一致：模板为 uint8 灰度，这里统一。
            result = cv2.matchTemplate(gray_patch, template, cv2.TM_CCOEFF_NORMED)
            score = float(result.max())
            if score > best_score:
                best_score = score
                best_label = template_label
        if best_score >= _HIGH_THRESHOLD:
            return best_label, best_score

        # 末页最后一行会被底部渐变压暗/遮住下半角标；普通匹配失手时，
        # 用高通滤波后的颜色/灰度通道再判一次。无角标格仍低于阈值。
        fallback_label, fallback_score = self._score_low_contrast(
            patch, gray_patch, label
        )
        if fallback_score >= _LOW_CONTRAST_THRESHOLD:
            return fallback_label, fallback_score
        return best_label, best_score

    def _score_low_contrast(
        self,
        patch: MatLike,
        gray_patch: MatLike,
        label: SkipMarkerLabel | None,
    ) -> tuple[SkipMarkerLabel | None, float]:
        """在普通匹配失败时，用高通滤波后的通道分数做低对比度回退。"""
        if not self._low_contrast_templates:
            return None, _UNDETERMINED_SCORE

        hp_gray = _high_pass(gray_patch)
        if patch.ndim == 3 and patch.shape[2] >= 3:
            bgr = patch[:, :, :3]
            hp_red: MatLike | None = _high_pass(bgr[:, :, 2])
            hp_saturation: MatLike | None = _high_pass(
                cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1]
            )
        else:
            hp_red = hp_gray
            hp_saturation = None
        patch_channels: dict[str, MatLike] = {
            "gray": hp_gray,
            "red": hp_red,
        }
        if hp_saturation is not None:
            patch_channels["saturation"] = hp_saturation

        best_label: SkipMarkerLabel | None = None
        best_score = _UNDETERMINED_SCORE
        for template_label, channels in self._low_contrast_templates.items():
            if label is not None and template_label is not label:
                continue
            for channel_name, template in channels.items():
                channel = patch_channels.get(channel_name)
                if channel is None:
                    continue
                if (
                    channel.shape[0] < template.shape[0]
                    or channel.shape[1] < template.shape[1]
                ):
                    continue
                result = cv2.matchTemplate(channel, template, cv2.TM_CCOEFF_NORMED)
                score = float(result.max())
                if score > best_score:
                    best_score = score
                    best_label = template_label
        return best_label, best_score

    def find_marked_cells(
        self,
        frame: MatLike,
        icon_x_list: Sequence[int],
        icon_y_list: Sequence[int],
    ) -> dict[tuple[int, int], SkipMarkerLabel]:
        """返回整页中带有"已操作"标记的格子及其标记类型。

        Args:
            frame: 整页截图。
            icon_x_list: 各列的点击 X 坐标。
            icon_y_list: 各行的点击 Y 坐标。

        Returns:
            ``{(row, col): 标记类型}``，行列 0 起算。模板未加载或分数处于
            模糊区间时，该格不会被计入，由调用方回退到"点击后识别"。
            两种角标位于同一位置，因此一格最多只会得到一个类型
            （取分数更高的那个模板）。
        """
        if not self._templates:
            return {}

        marked: dict[tuple[int, int], SkipMarkerLabel] = {}
        for row, icon_y in enumerate(icon_y_list):
            for col, icon_x in enumerate(icon_x_list):
                label, score = self.score_cell_by_label(frame, Point(icon_x, icon_y))
                if label is not None and score >= _HIGH_THRESHOLD:
                    marked[(row, col)] = label
        return marked

    def locate_markers(
        self,
        frame: MatLike,
        *,
        region: tuple[int, int, int, int] | None = None,
        threshold: float = _LOCATE_THRESHOLD,
    ) -> list[MarkerLocation]:
        """在整帧中定位所有角标（仅用于调试可视化，不参与正式跳过判定）。

        与 :meth:`find_marked_cells` 只检查"点击坐标附近的小搜索窗"不同，这里在
        较大的区域里直接做整页模板匹配，用于和配置网格对照、暴露网格错位。
        因为模板信号（真角标 ≥0.89）与错位噪声（约 0.71）有明显空档，这里使用
        更高的阈值过滤噪声，再做一次非极大值抑制去掉同一角标的相邻峰。

        Args:
            frame: 整页截图（灰度或彩色均可）。
            region: 搜索区域 ``(x0, y0, x1, y1)``（右/下边界不含），越界部分
                会被裁剪；``None`` 表示整帧。
            threshold: 模板匹配阈值，默认 ``_LOCATE_THRESHOLD``。

        Returns:
            按 ``y`` 再按 ``x`` 升序排列的角标位置；模板未加载或区域无效时返回
            空列表。
        """
        if not self._templates:
            return []

        gray = to_gray_image(frame)
        frame_height, frame_width = gray.shape[:2]
        if region is None:
            x0, y0, x1, y1 = 0, 0, frame_width, frame_height
        else:
            x0, y0, x1, y1 = region
        x0 = max(0, x0)
        y0 = max(0, y0)
        x1 = min(frame_width, x1)
        y1 = min(frame_height, y1)
        if x1 <= x0 or y1 <= y0:
            return []
        search_area = gray[y0:y1, x0:x1]

        # (score, x, y, label, width, height)
        candidates: list[tuple[float, int, int, SkipMarkerLabel, int, int]] = []
        for label, template in self._templates:
            template_height, template_width = template.shape[:2]
            if (
                search_area.shape[0] < template_height
                or search_area.shape[1] < template_width
            ):
                continue
            result = cv2.matchTemplate(search_area, template, cv2.TM_CCOEFF_NORMED)
            match_rows, match_cols = np.where(result >= threshold)
            for row_index, col_index in zip(
                match_rows.tolist(), match_cols.tolist(), strict=True
            ):
                candidates.append(
                    (
                        float(result[row_index, col_index]),
                        x0 + col_index,
                        y0 + row_index,
                        label,
                        template_width,
                        template_height,
                    )
                )

        # 同一角标会在相邻位置产生多个高分峰；按分数从高到低保留，再做 NMS。
        candidates.sort(key=lambda item: item[0], reverse=True)
        selected: list[tuple[float, int, int, SkipMarkerLabel, int, int]] = []
        for candidate in candidates:
            _score, left, top, _label, _width, _height = candidate
            if any(
                abs(left - other_left) < _LOCATE_NMS_DISTANCE
                and abs(top - other_top) < _LOCATE_NMS_DISTANCE
                for _s, other_left, other_top, _l, _w, _h in selected
            ):
                continue
            selected.append(candidate)

        selected.sort(key=lambda item: (item[2], item[1]))
        return [
            MarkerLocation(
                label=label,
                score=score,
                x=left,
                y=top,
                width=width,
                height=height,
            )
            for score, left, top, label, width, height in selected
        ]
