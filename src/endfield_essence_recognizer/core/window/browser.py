"""Chromium 浏览器窗口网页视口的尺寸调整。"""

import ctypes
import time
from collections.abc import Callable

import pygetwindow
import pywintypes
import win32api
import win32con
import win32gui

from endfield_essence_recognizer.exceptions import (
    UnsupportedResolutionError,
    WindowContentNotFoundError,
)
from endfield_essence_recognizer.utils.log import logger

from .windows_utils import (
    BrowserViewport,
    _get_window_hwnd,
    get_browser_viewport,
)

CLOUD_VIEWPORT_WIDTH = 1280
"""云·终末地任务开始前要求达到的网页视口宽度（物理像素）。"""

CLOUD_VIEWPORT_HEIGHT = 720
"""云·终末地任务开始前要求达到的网页视口高度（物理像素）。"""

_PREPARE_TIMEOUT_SECONDS = 5.0
_POLL_INTERVAL_SECONDS = 0.05
_SIZE_SETTLE_SECONDS = 0.3
_CONTENT_SETTLE_SECONDS = 0.5
_FULLSCREEN_EXIT_HOLD_SECONDS = 3.0
_KEYEVENTF_KEYUP = 0x0002
_VK_ESCAPE = 0x1B
_MAPVK_VK_TO_VSC = 0


def _wait_until(ready: Callable[[], bool], *, timeout: float, message: str) -> None:
    """轮询等待条件成立，超时后抛出可展示给用户的异常。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(_POLL_INTERVAL_SECONDS)
    raise UnsupportedResolutionError(message)


def _restore_to_normal(hwnd: int) -> bool:
    """恢复最小化或最大化的浏览器窗口，返回是否执行了恢复。"""
    if not (_is_minimized(hwnd) or _is_maximized(hwnd)):
        return False
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    _wait_until(
        lambda: not _is_minimized(hwnd),
        timeout=2.0,
        message="恢复云·终末地浏览器窗口超时。",
    )
    if _is_maximized(hwnd):
        # 最小化前处于最大化的窗口经一次 SW_RESTORE 仍会保持最大化，
        # 需要再恢复一次才会回到普通窗口尺寸。
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _wait_until(
            lambda: not _is_maximized(hwnd),
            timeout=2.0,
            message="恢复云·终末地浏览器窗口超时。",
        )
    return True


def _is_minimized(hwnd: int) -> bool:
    """窗口当前是否最小化。"""
    return bool(ctypes.windll.user32.IsIconic(hwnd))


def _is_maximized(hwnd: int) -> bool:
    """窗口当前是否最大化。"""
    return bool(ctypes.windll.user32.IsZoomed(hwnd))


def _is_fullscreen(hwnd: int) -> bool:
    """判断浏览器窗口是否处于全屏，包括 Chromium 的 F11 全屏。"""
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & 0xFFFFFFFF
    if style & win32con.WS_POPUP:
        return True
    if style & win32con.WS_CAPTION:
        return False

    monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    monitor_info = win32api.GetMonitorInfo(monitor)
    return tuple(win32gui.GetWindowRect(hwnd)) == tuple(monitor_info["Monitor"])


def _activate_window(hwnd: int) -> None:
    """激活浏览器窗口，保证退出全屏的按键发送给正确窗口。"""
    if win32gui.GetForegroundWindow() == hwnd:
        return
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOP,
            0,
            0,
            0,
            0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_SHOWWINDOW,
        )
        win32gui.SetForegroundWindow(hwnd)
    except pywintypes.error as exc:
        raise UnsupportedResolutionError(
            "无法激活云·终末地浏览器窗口，请将浏览器切到前台后重试。"
        ) from exc
    _wait_until(
        lambda: win32gui.GetForegroundWindow() == hwnd,
        timeout=2.0,
        message="等待云·终末地浏览器窗口获得前台焦点超时。",
    )


def _hold_escape(seconds: float) -> None:
    """按下并保持 Esc（带扫描码）；Chromium 用长按 Esc 退出全屏。"""
    scan_code = win32api.MapVirtualKey(_VK_ESCAPE, _MAPVK_VK_TO_VSC)
    win32api.keybd_event(_VK_ESCAPE, scan_code, 0, 0)
    try:
        time.sleep(seconds)
    finally:
        win32api.keybd_event(_VK_ESCAPE, scan_code, _KEYEVENTF_KEYUP, 0)


def _exit_fullscreen(hwnd: int) -> bool:
    """退出浏览器全屏并返回是否执行了退出。"""
    if not _is_fullscreen(hwnd):
        return False
    _activate_window(hwnd)
    logger.debug("长按 Esc 退出云·终末地浏览器全屏。")
    _hold_escape(_FULLSCREEN_EXIT_HOLD_SECONDS)
    try:
        _wait_until(
            lambda: not _is_fullscreen(hwnd),
            timeout=2.0,
            message="长按 Esc 后云·终末地浏览器窗口仍处于全屏。",
        )
    except UnsupportedResolutionError as exc:
        raise UnsupportedResolutionError(
            "无法退出云·终末地浏览器全屏，请手动退出后重试。"
        ) from exc
    return True


def _set_client_size(hwnd: int, width: int, height: int) -> None:
    """按当前外框与客户区的差值反推并设置窗口尺寸。"""
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    client_width, client_height = _client_size(hwnd)
    outer_width = right - left
    outer_height = bottom - top
    target_outer_width = width + (outer_width - client_width)
    target_outer_height = height + (outer_height - client_height)
    win32gui.SetWindowPos(
        hwnd,
        0,
        left,
        top,
        target_outer_width,
        target_outer_height,
        win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
    )


def _client_size(hwnd: int) -> tuple[int, int]:
    """读取指定窗口的客户区尺寸。"""
    _, _, width, height = win32gui.GetClientRect(hwnd)
    return width, height


def _move_into_work_area(hwnd: int) -> None:
    """在不改变尺寸的前提下，把窗口左上角移回当前显示器工作区。"""
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    width = right - left
    height = bottom - top
    monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    work = win32api.GetMonitorInfo(monitor)["Work"]
    work_left, work_top, work_right, work_bottom = work
    if width > work_right - work_left or height > work_bottom - work_top:
        raise UnsupportedResolutionError(
            f"调整后的云·终末地浏览器窗口（{width}×{height}）超出显示器工作区"
            f"（{work_right - work_left}×{work_bottom - work_top}），请提高屏幕分辨率或缩放后再试。"
        )

    target_left = min(max(left, work_left), work_right - width)
    target_top = min(max(top, work_top), work_bottom - height)
    if (target_left, target_top) == (left, top):
        return
    win32gui.SetWindowPos(
        hwnd,
        0,
        target_left,
        target_top,
        0,
        0,
        win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
    )


def prepare_browser_viewport(
    window: pygetwindow.Window,
    width: int = CLOUD_VIEWPORT_WIDTH,
    height: int = CLOUD_VIEWPORT_HEIGHT,
) -> BrowserViewport:
    """把云·终末地浏览器窗口的网页视口调整为指定尺寸。

    按实测的浏览器工具栏边距反推客户区尺寸，反复测量直到网页视口与客户区同时
    稳定。最大化/最小化窗口先恢复；全屏窗口先激活并长按 Esc 退出。调整失败时
    抛出 ``UnsupportedResolutionError``，调用方不应在错误尺寸下继续任务。

    Args:
        window: 云·终末地所在的 Chromium 顶层窗口。
        width: 目标网页视口宽度（物理像素）。
        height: 目标网页视口高度（物理像素）。

    Returns:
        调整后网页视口子窗口及区域。
    """
    if width <= 0 or height <= 0:
        raise UnsupportedResolutionError("网页视口目标尺寸必须为正数。")

    try:
        hwnd = _get_window_hwnd(window)
    except RuntimeError as exc:
        raise UnsupportedResolutionError("找不到云·终末地浏览器窗口。") from exc

    try:
        changed = _restore_to_normal(hwnd)
        changed = _exit_fullscreen(hwnd) or changed
        changed = _restore_to_normal(hwnd) or changed

        deadline = time.monotonic() + _PREPARE_TIMEOUT_SECONDS
        stable_since: float | None = None
        while time.monotonic() < deadline:
            try:
                viewport = get_browser_viewport(window)
                client_width, client_height = _client_size(hwnd)
            except WindowContentNotFoundError as exc:
                raise UnsupportedResolutionError(
                    "无法定位浏览器网页视口中的云·终末地画面。"
                ) from exc

            left_inset = viewport.region.x0
            top_inset = viewport.region.y0
            right_inset = client_width - viewport.region.x1
            bottom_inset = client_height - viewport.region.y1
            target_client_width = width + left_inset + right_inset
            target_client_height = height + top_inset + bottom_inset

            if (client_width, client_height) == (
                target_client_width,
                target_client_height,
            ):
                now = time.monotonic()
                if stable_since is None:
                    stable_since = now
                elif now - stable_since >= _SIZE_SETTLE_SECONDS:
                    break
            else:
                stable_since = None
                _set_client_size(hwnd, target_client_width, target_client_height)
                changed = True
            time.sleep(_POLL_INTERVAL_SECONDS)
        else:
            raise UnsupportedResolutionError(
                f"云·终末地浏览器窗口未能在限定时间内稳定到 {width}×{height} 网页视口。"
            )

        _move_into_work_area(hwnd)
        final_viewport = get_browser_viewport(window)
        if (
            final_viewport.region.x1 - final_viewport.region.x0,
            final_viewport.region.y1 - final_viewport.region.y0,
        ) != (width, height):
            raise UnsupportedResolutionError(
                f"云·终末地浏览器窗口尺寸调整后仍不是 {width}×{height} 网页视口。"
            )
        logger.debug(
            "已将云·终末地浏览器网页视口调整为 {}x{}。",
            width,
            height,
        )
        if changed:
            # 浏览器窗口尺寸改变后，云游戏视频流可能需要一点时间重新渲染；
            # 立即识别容易抓到旧尺寸或过渡中的画面。
            time.sleep(_CONTENT_SETTLE_SECONDS)
        return final_viewport
    except UnsupportedResolutionError:
        raise
    except WindowContentNotFoundError as exc:
        raise UnsupportedResolutionError(
            "无法定位浏览器网页视口中的云·终末地画面。"
        ) from exc
    except (pywintypes.error, OSError) as exc:
        raise UnsupportedResolutionError(
            f"调整云·终末地浏览器网页视口失败：{exc}"
        ) from exc
