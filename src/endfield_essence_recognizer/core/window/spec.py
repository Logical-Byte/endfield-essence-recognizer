"""游戏窗口来源的匹配条件与内容区域类型。"""

from dataclasses import dataclass
from enum import StrEnum


class WindowTitleMatch(StrEnum):
    """窗口标题的匹配方式。"""

    EXACT = "exact"
    CONTAINS = "contains"


class WindowContentKind(StrEnum):
    """窗口内真正显示游戏画面的区域。"""

    CLIENT = "client"
    """整个窗口客户区，例如 Windows 客户端。"""

    BROWSER_VIEWPORT = "browser_viewport"
    """浏览器网页视口，排除标签栏、地址栏等浏览器自身界面。"""


@dataclass(frozen=True)
class GameWindowSpec:
    """一类可以作为游戏来源的窗口。

    Args:
        title: 窗口标题；按 ``title_match`` 决定精确匹配还是包含匹配。
        label: 面向用户和日志的来源名称。
        title_match: 标题匹配方式。浏览器会改写页面标题，云游戏只能按包含匹配。
        class_name: 可选的窗口类名，用于排除标题相同但类型不同的窗口。
        content_kind: 截图和坐标映射使用的窗口内容区域。
        title_excludes: 标题中不允许出现的子串；命中任一即排除该窗口。
    """

    title: str
    label: str
    title_match: WindowTitleMatch = WindowTitleMatch.EXACT
    class_name: str | None = None
    content_kind: WindowContentKind = WindowContentKind.CLIENT
    title_excludes: tuple[str, ...] = ()


NATIVE_GAME_WINDOW_SPEC = GameWindowSpec(
    title="Endfield",
    label="终末地 Windows 客户端",
)
"""原生 Windows 客户端窗口。"""

CLOUD_GAME_WINDOW_SPEC = GameWindowSpec(
    title="云·终末地",
    label="云·终末地浏览器窗口",
    title_match=WindowTitleMatch.CONTAINS,
    class_name="Chrome_WidgetWin_1",
    content_kind=WindowContentKind.BROWSER_VIEWPORT,
    title_excludes=("官方网站",),
)
"""Chromium 浏览器中的云·终末地窗口。"""

GAME_WINDOW_SPECS = (NATIVE_GAME_WINDOW_SPEC, CLOUD_GAME_WINDOW_SPEC)
"""可识别的游戏窗口来源。具体选中哪个窗口由窗口 Z 序决定。"""
