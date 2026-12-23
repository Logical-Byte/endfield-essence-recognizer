from functools import lru_cache

from fastapi import Depends

from endfield_essence_recognizer.core.webui import get_webview_title
from endfield_essence_recognizer.core.window import (
    GAME_WINDOW_SPECS,
    WindowManager,
)
from endfield_essence_recognizer.exceptions import (
    WindowNotActiveError,
    WindowNotFoundError,
)
from endfield_essence_recognizer.utils.log import logger


def get_game_window_manager() -> WindowManager:
    """
    Get a WindowManager for the game window.

    This is intentionally not cached globally: FastAPI caches dependencies within
    one request, so every new task resolves the current topmost game window
    again, while a running scan keeps its own manager instance.
    """
    return WindowManager(GAME_WINDOW_SPECS)


def prepare_game_window_manager(
    window_manager: WindowManager = Depends(get_game_window_manager),
) -> WindowManager:
    """在任务开始前准备游戏窗口（云浏览器视口调整为 1280×720）。"""
    window_manager.prepare_for_automation()
    return window_manager


@lru_cache
def get_webview_window_manager() -> WindowManager:
    """
    Get the singleton WindowManager instance for the webview window.
    """
    # Only contain the single webview title
    return WindowManager([get_webview_title()])


def require_game_window_exists(
    window_manager: WindowManager = Depends(get_game_window_manager),
) -> None:
    """
    确保终末地游戏窗口存在，否则抛出异常。

    Raises:
        WindowNotFoundError: 如果游戏窗口不存在。
    """
    if not window_manager.target_exists:
        logger.error("未检测到终末地或云·终末地窗口，无法执行操作。")
        raise WindowNotFoundError(
            window_manager.supported_titles,
            "未检测到终末地或云·终末地窗口，无法执行操作。",
        )


def require_game_or_webview_is_active(
    window_manager: WindowManager = Depends(get_game_window_manager),
    webview_window_manager: WindowManager = Depends(get_webview_window_manager),
) -> None:
    """
    确保终末地游戏窗口或 WebView 窗口在前台，否则抛出异常。

    Raises:
        WindowNotActiveError: 如果游戏窗口或 WebView 窗口不在前台。
    """
    if window_manager.target_is_active:
        logger.debug("终末地窗口在前台，允许操作。")
        return
    elif webview_window_manager.target_is_active:
        logger.debug("WebView 窗口在前台，允许操作。")
        return
    else:
        logger.error("前台窗口不是终末地（含云·终末地）或 WebView，无法执行操作。")
        raise WindowNotActiveError(
            window_manager.supported_titles + webview_window_manager.supported_titles,
            "前台窗口不是终末地（含云·终末地）或 WebView，无法执行操作。",
        )
