"""云浏览器窗口匹配、网页视口定位与 PrintWindow 捕获的单元测试。"""

from unittest.mock import MagicMock

import pytest

pytest.importorskip("win32gui")
pytest.importorskip("win32ui")
pytest.importorskip("pygetwindow")
pytest.importorskip("pyautogui")

from endfield_essence_recognizer.core.layout.base import Point, Region
from endfield_essence_recognizer.core.window import (
    CLOUD_GAME_WINDOW_SPEC,
    NATIVE_GAME_WINDOW_SPEC,
    windows_utils,
)
from endfield_essence_recognizer.exceptions import WindowContentNotFoundError


def _fake_window(hwnd: int, title: str) -> MagicMock:
    window = MagicMock()
    window._hWnd = hwnd
    window.title = title
    return window


def test_window_matches_spec_title_and_class(monkeypatch):
    class_names = {1: "UnityWndClass", 2: "Chrome_WidgetWin_1", 3: "Chrome_WidgetWin_1"}
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClassName",
        lambda hwnd: class_names[hwnd],
    )

    native = _fake_window(1, "Endfield")
    cloud = _fake_window(2, "云·终末地 - Google Chrome")

    assert windows_utils.window_matches_spec(native, NATIVE_GAME_WINDOW_SPEC)
    assert windows_utils.window_matches_spec(cloud, CLOUD_GAME_WINDOW_SPEC)
    assert not windows_utils.window_matches_spec(
        _fake_window(1, "Endfield - Extra"), NATIVE_GAME_WINDOW_SPEC
    )
    assert not windows_utils.window_matches_spec(native, CLOUD_GAME_WINDOW_SPEC)
    # 云游戏入口页面标题本身含「官方网站」，必须仍能识别为云游戏窗口。
    assert windows_utils.window_matches_spec(
        _fake_window(3, "《云·终末地》官方网站 - Google Chrome"),
        CLOUD_GAME_WINDOW_SPEC,
    )


def test_get_supported_window_prefers_topmost_window(monkeypatch):
    cloud = _fake_window(2, "云·终末地 - Google Chrome")
    native = _fake_window(1, "Endfield")
    monkeypatch.setattr(
        windows_utils.pygetwindow,
        "getAllWindows",
        lambda: [cloud, native],
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClassName",
        lambda hwnd: "Chrome_WidgetWin_1" if hwnd == 2 else "UnityWndClass",
    )

    binding = windows_utils.get_supported_window(
        [NATIVE_GAME_WINDOW_SPEC, CLOUD_GAME_WINDOW_SPEC]
    )

    assert binding is not None
    assert binding.window is cloud
    assert binding.spec is CLOUD_GAME_WINDOW_SPEC


def test_get_supported_window_uses_native_when_it_is_topmost(monkeypatch):
    native = _fake_window(1, "Endfield")
    cloud = _fake_window(2, "云·终末地 - Google Chrome")
    monkeypatch.setattr(
        windows_utils.pygetwindow,
        "getAllWindows",
        lambda: [native, cloud],
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClassName",
        lambda hwnd: "Chrome_WidgetWin_1" if hwnd == 2 else "UnityWndClass",
    )

    binding = windows_utils.get_supported_window(
        [NATIVE_GAME_WINDOW_SPEC, CLOUD_GAME_WINDOW_SPEC]
    )

    assert binding is not None
    assert binding.window is native
    assert binding.spec is NATIVE_GAME_WINDOW_SPEC


def _patch_viewport_geometry(monkeypatch, client_rects, origins):
    monkeypatch.setattr(
        windows_utils.win32gui,
        "EnumChildWindows",
        lambda _parent, callback, extra: (
            callback(200, extra),
            callback(201, extra),
        ),
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "IsWindowVisible",
        lambda _hwnd: True,
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClassName",
        lambda _hwnd: "Chrome_RenderWidgetHostHWND",
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClientRect",
        lambda hwnd: client_rects[hwnd],
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "ClientToScreen",
        lambda hwnd, _point: origins[hwnd],
    )


def test_get_browser_viewport_uses_largest_render_widget(monkeypatch):
    window = _fake_window(100, "云·终末地 - Google Chrome")
    _patch_viewport_geometry(
        monkeypatch,
        client_rects={
            100: (0, 0, 1280, 841),
            200: (0, 0, 1280, 720),
            201: (0, 0, 100, 100),
        },
        origins={
            100: (1147, 99),
            200: (1147, 220),
            201: (1147, 99),
        },
    )

    viewport = windows_utils.get_browser_viewport(window)

    assert viewport.hwnd == 200
    assert viewport.region == Region(Point(0, 121), Point(1280, 841))


def test_get_browser_viewport_clamps_to_client_area(monkeypatch):
    window = _fake_window(100, "云·终末地 - Google Chrome")
    # 让 201 比 200 大，确保选中的子窗口是 201，并测试视口左/上越界时的裁剪。
    _patch_viewport_geometry(
        monkeypatch,
        client_rects={
            100: (0, 0, 1280, 841),
            200: (0, 0, 10, 10),
            201: (0, 0, 100, 100),
        },
        origins={
            100: (1147, 99),
            200: (1147, 99),
            201: (1100, 200),
        },
    )

    viewport = windows_utils.get_browser_viewport(window)

    assert viewport.hwnd == 201
    assert viewport.region == Region(Point(0, 101), Point(53, 201))


def test_get_browser_viewport_missing_render_widget_raises(monkeypatch):
    window = _fake_window(100, "云·终末地 - Google Chrome")
    monkeypatch.setattr(
        windows_utils.win32gui,
        "EnumChildWindows",
        lambda _parent, _callback, _extra: None,
    )

    with pytest.raises(WindowContentNotFoundError):
        windows_utils.get_browser_viewport(window)


def test_get_browser_viewport_outside_client_raises(monkeypatch):
    window = _fake_window(100, "《云·终末地》官方网站 - Google Chrome")
    monkeypatch.setattr(
        windows_utils.win32gui,
        "EnumChildWindows",
        lambda _parent, callback, extra: callback(200, extra),
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "IsWindowVisible",
        lambda _hwnd: True,
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClassName",
        lambda _hwnd: "Chrome_RenderWidgetHostHWND",
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "GetClientRect",
        lambda hwnd: {100: (0, 0, 1280, 841), 200: (0, 0, 100, 100)}[hwnd],
    )
    monkeypatch.setattr(
        windows_utils.win32gui,
        "ClientToScreen",
        lambda hwnd, _point: {100: (1147, 99), 200: (900, 50)}[hwnd],
    )

    with pytest.raises(WindowContentNotFoundError):
        windows_utils.get_browser_viewport(window)


def test_screenshot_hwnd_print_returns_bgr(monkeypatch):
    hwnd = 200
    image_dc = MagicMock()
    mem_dc = MagicMock()
    mem_dc.GetSafeHdc.return_value = 222
    bitmap = MagicMock()
    bitmap.GetInfo.return_value = {"bmBitsPixel": 32}
    bitmap.GetBitmapBits.return_value = bytes([1, 2, 3, 4, 5, 6, 7, 8])
    bitmap.GetHandle.return_value = 999

    fake_win32gui = MagicMock()
    fake_win32gui.GetClientRect.return_value = (0, 0, 2, 1)
    fake_win32gui.GetDC.return_value = 111
    fake_win32ui = MagicMock()
    fake_win32ui.CreateDCFromHandle.return_value = image_dc
    image_dc.CreateCompatibleDC.return_value = mem_dc
    fake_win32ui.CreateBitmap.return_value = bitmap
    fake_ctypes = MagicMock()
    fake_ctypes.windll.user32.PrintWindow.return_value = 1

    monkeypatch.setattr(windows_utils, "win32gui", fake_win32gui)
    monkeypatch.setattr(windows_utils, "win32ui", fake_win32ui)
    monkeypatch.setattr(windows_utils, "ctypes", fake_ctypes)

    image = windows_utils.screenshot_hwnd_print(hwnd)

    assert image.shape == (1, 2, 3)
    assert image.tolist() == [[[1, 2, 3], [5, 6, 7]]]
    fake_ctypes.windll.user32.PrintWindow.assert_called_once_with(hwnd, 222, 3)
    fake_win32gui.ReleaseDC.assert_called_once_with(hwnd, 111)
    mem_dc.DeleteDC.assert_called_once()
    image_dc.DeleteDC.assert_called_once()
    fake_win32gui.DeleteObject.assert_called_once_with(999)


def test_screenshot_hwnd_print_failure_releases_gdi_objects(monkeypatch):
    hwnd = 200
    image_dc = MagicMock()
    mem_dc = MagicMock()
    mem_dc.GetSafeHdc.return_value = 222
    bitmap = MagicMock()
    bitmap.GetHandle.return_value = 999

    fake_win32gui = MagicMock()
    fake_win32gui.GetClientRect.return_value = (0, 0, 2, 1)
    fake_win32gui.GetDC.return_value = 111
    fake_win32ui = MagicMock()
    fake_win32ui.CreateDCFromHandle.return_value = image_dc
    image_dc.CreateCompatibleDC.return_value = mem_dc
    fake_win32ui.CreateBitmap.return_value = bitmap
    fake_ctypes = MagicMock()
    fake_ctypes.windll.user32.PrintWindow.return_value = 0

    monkeypatch.setattr(windows_utils, "win32gui", fake_win32gui)
    monkeypatch.setattr(windows_utils, "win32ui", fake_win32ui)
    monkeypatch.setattr(windows_utils, "ctypes", fake_ctypes)

    with pytest.raises(RuntimeError, match="PrintWindow"):
        windows_utils.screenshot_hwnd_print(hwnd)

    mem_dc.DeleteDC.assert_called_once()
    image_dc.DeleteDC.assert_called_once()
    fake_win32gui.ReleaseDC.assert_called_once_with(hwnd, 111)
    fake_win32gui.DeleteObject.assert_called_once_with(999)
