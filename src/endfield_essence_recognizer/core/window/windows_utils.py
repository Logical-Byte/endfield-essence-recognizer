"""
Windows OS-specific window utilities.
"""

import ctypes
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import pyautogui
import pygetwindow
import win32con
import win32gui  # ty:ignore[unresolved-import]
import win32ui  # ty:ignore[unresolved-import]
from cv2.typing import MatLike

from endfield_essence_recognizer.core.layout.base import Point, Region
from endfield_essence_recognizer.exceptions import WindowContentNotFoundError

from .spec import GameWindowSpec, WindowTitleMatch

_PW_CLIENTONLY = 0x1
_PW_RENDERFULLCONTENT = 0x2
_BROWSER_RENDER_WIDGET_CLASS = "Chrome_RenderWidgetHostHWND"


@dataclass(frozen=True)
class WindowBinding:
    """匹配到的目标窗口及其来源描述。"""

    window: pygetwindow.Window
    spec: GameWindowSpec


@dataclass(frozen=True)
class BrowserViewport:
    """浏览器网页视口子窗口及其在父窗口客户区中的区域。"""

    hwnd: int
    """网页视口子窗口的窗口句柄，用于直接捕获内容区。"""
    region: Region
    """视口在父窗口客户区坐标系中的位置与尺寸。"""


def window_matches_spec(window: pygetwindow.Window, spec: GameWindowSpec) -> bool:
    """判断窗口当前的标题与类名是否符合给定的来源描述。"""
    try:
        title = window.title
    except Exception:
        return False

    if spec.title_match is WindowTitleMatch.EXACT:
        if title != spec.title:
            return False
    elif spec.title not in title:
        return False

    if any(excluded in title for excluded in spec.title_excludes):
        return False

    if spec.class_name is not None:
        try:
            hwnd = _get_window_hwnd(window)
        except Exception:
            return False
        if win32gui.GetClassName(hwnd) != spec.class_name:
            return False
    return True


def get_supported_window(specs: Sequence[GameWindowSpec]) -> WindowBinding | None:
    """按窗口 Z 序查找第一个当前匹配的游戏窗口。

    ``pygetwindow.getAllWindows()`` 使用 ``EnumWindows``，窗口按从上到下的
    Z 序返回。因此最近激活或显示在最上层的游戏窗口会被优先选中；多个游戏
    窗口同时存在时，不需要额外配置来源。

    Args:
        specs: 可识别的窗口来源描述。

    Returns:
        匹配到的窗口及其来源描述；没有任何窗口匹配时返回 ``None``。
    """
    all_windows: list[pygetwindow.Window] = pygetwindow.getAllWindows()
    for window in all_windows:
        for spec in specs:
            if window_matches_spec(window, spec):
                return WindowBinding(window=window, spec=spec)
    return None


def _get_window_hwnd(window: pygetwindow.Window) -> int:
    """获取 `pygetwindow` 窗口对象的窗口句柄"""
    hwnd = window._hWnd
    if not hwnd:
        # 通过窗口标题查找窗口句柄
        hwnd = win32gui.FindWindow(None, window.title)
        if not hwnd:
            # 如果找不到精确匹配，遍历所有窗口查找包含关键词的
            def callback(h, extra):
                if window.title in win32gui.GetWindowText(h):
                    extra.append(h)

            hwnds = []
            win32gui.EnumWindows(callback, hwnds)
            if hwnds:
                hwnd = hwnds[0]
            else:
                raise RuntimeError(f"Cannot find hwnd of window {window}")
    return hwnd


def get_client_size(window: pygetwindow.Window) -> tuple[int, int]:
    """获取窗口客户区的尺寸（宽度和高度）"""
    hwnd = _get_window_hwnd(window)
    client_left, client_top, client_right, client_bottom = win32gui.GetClientRect(hwnd)
    width = client_right - client_left
    height = client_bottom - client_top
    return width, height


def _get_client_rect(window: pygetwindow.Window) -> Region:
    """获取窗口客户区的屏幕坐标（不包含标题栏和边框）"""

    # 获取窗口句柄
    hwnd = _get_window_hwnd(window)

    # 获取客户区矩形
    # GetClientRect 返回 (left, top, right, bottom)，客户区左上角为 (0, 0)
    client_rect = win32gui.GetClientRect(hwnd)
    client_left, client_top, client_right, client_bottom = client_rect

    # 将客户区左上角转换为屏幕坐标
    left, top = win32gui.ClientToScreen(hwnd, (client_left, client_top))
    # 将客户区右下角转换为屏幕坐标
    right, bottom = win32gui.ClientToScreen(hwnd, (client_right, client_bottom))

    return Region(Point(left, top), Point(right, bottom))


def _screenshot_by_win32ui(scope: Region) -> MatLike:
    """
    截取屏幕指定区域，返回 BGR 格式的 numpy 图像。

    Args:
        scope: 屏幕区域

    Returns:
        numpy 数组（BGR 格式，OpenCV 兼容）
    """
    left, top, right, bottom = scope.x0, scope.y0, scope.x1, scope.y1
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise ValueError(f"Try to screenshot with invalid rect: {scope}")

    # 创建设备上下文和位图
    screen_dc = win32gui.GetDC(0)
    img_dc = win32ui.CreateDCFromHandle(screen_dc)
    mem_dc = img_dc.CreateCompatibleDC()

    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(img_dc, width, height)
    mem_dc.SelectObject(bitmap)

    try:
        # 复制屏幕区域到位图
        mem_dc.BitBlt((0, 0), (width, height), img_dc, (left, top), win32con.SRCCOPY)

        # 读取位图像素数据
        bmpinfo = bitmap.GetInfo()
        bpp = bmpinfo["bmBitsPixel"] // 8  # 每像素字节数（通常为3或4）
        stride = ((width * bpp + 3) // 4) * 4  # 4字节对齐的行宽
        raw = bitmap.GetBitmapBits(True)

        # 转换为 numpy 数组
        arr = np.frombuffer(raw, dtype=np.uint8)
        arr = arr.reshape((height, stride))
        arr = arr[:, : width * bpp]  # 移除对齐填充
        arr = arr.reshape((height, width, bpp))

        # 如果是 BGRA 格式，转换为 BGR
        if bpp == 4:
            arr = arr[:, :, :3]  # 丢弃 alpha 通道

        return arr.copy()
    finally:
        mem_dc.DeleteDC()
        img_dc.DeleteDC()
        win32gui.ReleaseDC(0, screen_dc)
        win32gui.DeleteObject(bitmap.GetHandle())


def screenshot_window(
    window: pygetwindow.Window, relative_region: Region | None = None
) -> MatLike:
    """
    截取指定窗口的客户区，返回 BGR 格式的 numpy 图像。

    Args:
        window: pygetwindow 窗口对象

    Returns:
        numpy 数组（BGR 格式，OpenCV 兼容）
    """
    client_rect = _get_client_rect(window)
    if relative_region is not None:
        scope = Region(
            Point(
                client_rect.x0 + relative_region.x0, client_rect.y0 + relative_region.y0
            ),
            Point(
                client_rect.x0 + relative_region.x1, client_rect.y0 + relative_region.y1
            ),
        )
    else:
        scope = client_rect
    return _screenshot_by_win32ui(scope)


def get_browser_viewport(window: pygetwindow.Window) -> BrowserViewport:
    """定位 Chromium 浏览器窗口的网页视口。

    Chromium 会在顶层窗口内创建一个可见的 ``Chrome_RenderWidgetHostHWND``
    子窗口，其客户区就是当前标签页的网页视口。网页视口不含标签栏、地址栏
    和书签栏，是云游戏实际显示画面的区域。

    Args:
        window: 浏览器顶层窗口。

    Returns:
        网页视口子窗口句柄及其在顶层窗口客户区中的区域。

    Raises:
        WindowContentNotFoundError: 找不到可见的网页视口子窗口，或视口不在
            顶层窗口客户区内。
    """
    hwnd = _get_window_hwnd(window)
    candidates: list[tuple[int, int]] = []

    def collect(child_hwnd: int, _extra: object) -> bool:
        if not win32gui.IsWindowVisible(child_hwnd):
            return True
        if win32gui.GetClassName(child_hwnd) != _BROWSER_RENDER_WIDGET_CLASS:
            return True
        _, _, width, height = win32gui.GetClientRect(child_hwnd)
        if width > 0 and height > 0:
            candidates.append((width * height, child_hwnd))
        return True

    win32gui.EnumChildWindows(hwnd, collect, None)
    if not candidates:
        raise WindowContentNotFoundError(
            "无法定位浏览器网页视口中的云·终末地画面，请确认游戏页面已打开。"
        )

    viewport_hwnd = max(candidates)[1]
    client_left, client_top = win32gui.ClientToScreen(hwnd, (0, 0))
    viewport_left, viewport_top = win32gui.ClientToScreen(viewport_hwnd, (0, 0))
    _, _, client_width, client_height = win32gui.GetClientRect(hwnd)
    _, _, viewport_width, viewport_height = win32gui.GetClientRect(viewport_hwnd)

    raw_x0 = viewport_left - client_left
    raw_y0 = viewport_top - client_top
    x0 = max(0, raw_x0)
    y0 = max(0, raw_y0)
    x1 = min(client_width, raw_x0 + viewport_width)
    y1 = min(client_height, raw_y0 + viewport_height)
    if x0 >= x1 or y0 >= y1:
        raise WindowContentNotFoundError(
            "浏览器网页视口不在窗口客户区内，无法识别云·终末地画面。"
        )

    return BrowserViewport(
        hwnd=viewport_hwnd,
        region=Region(Point(x0, y0), Point(x1, y1)),
    )


def screenshot_hwnd_print(hwnd: int) -> MatLike:
    """使用 PrintWindow 捕获指定窗口的完整客户区。

    该方法可捕获未处于前台、但未被最小化的窗口内容，适用于由浏览器合成的
    云游戏画面。返回图像为 OpenCV 兼容的 BGR 数组。

    Args:
        hwnd: 要捕获的窗口句柄。

    Returns:
        捕获到的 BGR 图像。

    Raises:
        ValueError: 窗口客户区尺寸无效。
        RuntimeError: PrintWindow 捕获失败。
    """
    _, _, width, height = win32gui.GetClientRect(hwnd)
    if width <= 0 or height <= 0:
        raise ValueError(
            f"Try to capture a window with invalid client size: {width}x{height}"
        )

    window_dc = win32gui.GetDC(hwnd)
    img_dc = win32ui.CreateDCFromHandle(window_dc)
    mem_dc = img_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(img_dc, width, height)
    mem_dc.SelectObject(bitmap)

    try:
        result = ctypes.windll.user32.PrintWindow(
            hwnd, mem_dc.GetSafeHdc(), _PW_CLIENTONLY | _PW_RENDERFULLCONTENT
        )
        if not result:
            raise RuntimeError("PrintWindow 捕获窗口失败。")

        bmpinfo = bitmap.GetInfo()
        bpp = bmpinfo["bmBitsPixel"] // 8
        stride = ((width * bpp + 3) // 4) * 4
        raw = bitmap.GetBitmapBits(True)

        arr = np.frombuffer(raw, dtype=np.uint8)
        arr = arr.reshape((height, stride))
        arr = arr[:, : width * bpp].reshape((height, width, bpp))
        if bpp == 4:
            arr = arr[:, :, :3]
        return arr.copy()
    finally:
        mem_dc.DeleteDC()
        img_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, window_dc)
        win32gui.DeleteObject(bitmap.GetHandle())


def click_on_window(
    window: pygetwindow.Window, relative_x: int, relative_y: int
) -> None:
    """在指定窗口的客户区坐标 (x, y) 位置点击"""
    (left, top), (_right, _bottom) = _get_client_rect(window)
    screen_x = left + relative_x
    screen_y = top + relative_y
    pyautogui.click(screen_x, screen_y)


def progressive_drag_on_window(
    window: pygetwindow.Window,
    relative_start_x: int,
    relative_start_y: int,
    relative_end_x: int,
    relative_end_y: int,
    step: int = 50,
    max_drag: int = 0,
    on_step: Callable[[int, int, int], bool] | None = None,
) -> tuple[int, bool]:
    """
    在指定窗口执行渐进式拖动，支持每步回调检测。

    鼠标按住不放，逐步移动，可在每步后进行滚动条检测。

    Args:
        window: pygetwindow 窗口对象
        relative_start_x: 拖动起始 X 坐标（相对于客户区）
        relative_start_y: 拖动起始 Y 坐标（相对于客户区）
        relative_end_x: 拖动终止 X 坐标（相对于客户区）
        relative_end_y: 拖动终止 Y 坐标（相对于客户区）
        step: 每次拖动的像素数
        max_drag: 最大拖动距离（0 表示不限制）
        on_step: 每步回调函数，参数为 (step_index, screen_x, screen_y)，
                  返回 True 表示提前停止拖动

    Returns:
        (total_distance, stopped_early) 总指针移动距离（包含触发提前停止的那一步）
        和是否提前停止
    """
    (left, top), (_right, _bottom) = _get_client_rect(window)

    # 计算屏幕坐标
    screen_start_x = left + relative_start_x
    screen_start_y = top + relative_start_y
    screen_end_x = left + relative_end_x
    screen_end_y = top + relative_end_y

    # 计算总拖动距离和方向
    total_dx = screen_end_x - screen_start_x
    total_dy = screen_end_y - screen_start_y
    total_distance = int((total_dx**2 + total_dy**2) ** 0.5)

    # 限制最大拖动距离
    if max_drag > 0 and total_distance > max_drag:
        scale = max_drag / total_distance
        total_dx = int(total_dx * scale)
        total_dy = int(total_dy * scale)
        total_distance = max_drag

    # 计算步数和每步偏移
    steps = max(1, total_distance // step)
    step_distance = total_distance / steps

    # 移动到起点并按住鼠标
    pyautogui.moveTo(screen_start_x, screen_start_y)
    pyautogui.mouseDown()
    time.sleep(0.2)

    actual_distance = 0
    stopped_early = False

    try:
        for i in range(steps):
            # 计算当前步位置
            progress = (i + 1) / steps
            current_x = int(screen_start_x + total_dx * progress)
            current_y = int(screen_start_y + total_dy * progress)

            # 移动鼠标并等待游戏处理
            pyautogui.moveTo(current_x, current_y)
            time.sleep(0.05)

            # 当前步已经实际移动过鼠标，先计入指针移动距离，再回调检测滚动条。
            # 触发停止的那一步也计入：它确实产生了位移；指令距离不再用来判断
            # 实际内容位移（后者由翻页前后帧配准测量）。
            actual_distance += step_distance
            if on_step is not None:
                if on_step(i, current_x, current_y):
                    stopped_early = True
                    break

        return int(actual_distance), stopped_early

    finally:
        time.sleep(0.5)  # 防止移动后UI惯性滑动
        pyautogui.mouseUp()
