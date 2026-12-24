"""云浏览器窗口自动调整到 1280×720 网页视口的单元测试。"""

from unittest.mock import MagicMock

import pytest

pytest.importorskip("win32gui")
pytest.importorskip("win32ui")
pytest.importorskip("win32api")
pytest.importorskip("pygetwindow")
pytest.importorskip("pyautogui")

from endfield_essence_recognizer.core.layout.base import Point, Region
from endfield_essence_recognizer.core.window import browser
from endfield_essence_recognizer.core.window.windows_utils import BrowserViewport
from endfield_essence_recognizer.exceptions import (
    UnsupportedResolutionError,
    WindowContentNotFoundError,
)


def test_prepare_browser_viewport_resizes_to_target(monkeypatch):
    hwnd = 100
    state = {"client": [1000, 721]}
    window = MagicMock()
    frame_measurements = []
    restore_calls: list[int] = []
    exit_calls: list[int] = []
    move_calls: list[int] = []
    sleeps: list[float] = []

    def set_client_size(actual_hwnd: int, width: int, height: int) -> None:
        frame_measurements.append((actual_hwnd, width, height))
        state["client"] = [width, height]

    def fake_viewport(_window) -> BrowserViewport:
        client_width, client_height = state["client"]
        return BrowserViewport(
            hwnd=101,
            region=Region(Point(0, 121), Point(client_width, client_height)),
        )

    monkeypatch.setattr(browser, "_get_window_hwnd", lambda _window: hwnd)
    monkeypatch.setattr(browser, "_client_size", lambda _hwnd: tuple(state["client"]))
    monkeypatch.setattr(browser, "get_browser_viewport", fake_viewport)
    monkeypatch.setattr(browser, "_set_client_size", set_client_size)
    monkeypatch.setattr(browser, "_restore_to_normal", restore_calls.append)
    monkeypatch.setattr(browser, "_exit_fullscreen", exit_calls.append)
    monkeypatch.setattr(browser, "_move_into_work_area", move_calls.append)
    monkeypatch.setattr(browser, "_SIZE_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(browser.time, "sleep", sleeps.append)

    result = browser.prepare_browser_viewport(window)

    assert result.region == Region(Point(0, 121), Point(1280, 841))
    assert frame_measurements == [(hwnd, 1280, 841)]
    assert restore_calls == [hwnd, hwnd]
    assert exit_calls == [hwnd]
    assert move_calls == [hwnd]
    assert sleeps[-1] == browser._CONTENT_SETTLE_SECONDS


def test_prepare_browser_viewport_keeps_target_size(monkeypatch):
    hwnd = 100
    window = MagicMock()
    resize_calls: list[tuple[int, int, int]] = []
    sleeps: list[float] = []

    monkeypatch.setattr(browser, "_get_window_hwnd", lambda _window: hwnd)
    monkeypatch.setattr(browser, "_client_size", lambda _hwnd: (1280, 841))
    monkeypatch.setattr(
        browser,
        "get_browser_viewport",
        lambda _window: BrowserViewport(
            hwnd=101,
            region=Region(Point(0, 121), Point(1280, 841)),
        ),
    )
    monkeypatch.setattr(
        browser,
        "_set_client_size",
        lambda hwnd_arg, width, height: resize_calls.append((hwnd_arg, width, height)),
    )
    monkeypatch.setattr(browser, "_restore_to_normal", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_exit_fullscreen", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_move_into_work_area", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_SIZE_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(browser.time, "sleep", sleeps.append)

    result = browser.prepare_browser_viewport(window)

    assert result.region == Region(Point(0, 121), Point(1280, 841))
    assert resize_calls == []
    assert browser._CONTENT_SETTLE_SECONDS not in sleeps


def test_prepare_browser_viewport_missing_viewport_raises(monkeypatch):
    window = MagicMock()
    monkeypatch.setattr(browser, "_get_window_hwnd", lambda _window: 100)
    monkeypatch.setattr(browser, "_restore_to_normal", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_exit_fullscreen", lambda _hwnd: None)

    def missing(_window):
        raise WindowContentNotFoundError("no viewport")

    monkeypatch.setattr(browser, "get_browser_viewport", missing)

    with pytest.raises(UnsupportedResolutionError, match="无法定位浏览器网页视口"):
        browser.prepare_browser_viewport(window)


def test_prepare_browser_viewport_timeout_raises(monkeypatch):
    window = MagicMock()
    monkeypatch.setattr(browser, "_get_window_hwnd", lambda _window: 100)
    monkeypatch.setattr(browser, "_restore_to_normal", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_exit_fullscreen", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_PREPARE_TIMEOUT_SECONDS", 0.0)

    with pytest.raises(UnsupportedResolutionError, match="未能.*稳定"):
        browser.prepare_browser_viewport(window)


def test_restore_to_normal_unminimizes_then_unmaximizes(monkeypatch):
    state = {"minimized": True, "maximized": True}
    show_calls: list[tuple[int, int]] = []

    def show_window(hwnd: int, command: int) -> None:
        show_calls.append((hwnd, command))
        if state["minimized"]:
            state["minimized"] = False
        elif state["maximized"]:
            state["maximized"] = False

    monkeypatch.setattr(browser, "_is_minimized", lambda _hwnd: state["minimized"])
    monkeypatch.setattr(browser, "_is_maximized", lambda _hwnd: state["maximized"])
    monkeypatch.setattr(browser.win32gui, "ShowWindow", show_window)

    assert browser._restore_to_normal(100) is True

    assert show_calls == [(100, browser.win32con.SW_RESTORE)] * 2
    assert state == {"minimized": False, "maximized": False}


def test_restore_to_normal_unmaximizes_maximized_window(monkeypatch):
    state = {"minimized": False, "maximized": True}
    show_calls: list[tuple[int, int]] = []

    def show_window(hwnd: int, command: int) -> None:
        show_calls.append((hwnd, command))
        state["maximized"] = False

    monkeypatch.setattr(browser, "_is_minimized", lambda _hwnd: state["minimized"])
    monkeypatch.setattr(browser, "_is_maximized", lambda _hwnd: state["maximized"])
    monkeypatch.setattr(browser.win32gui, "ShowWindow", show_window)

    assert browser._restore_to_normal(100) is True

    assert show_calls == [(100, browser.win32con.SW_RESTORE)]
    assert state == {"minimized": False, "maximized": False}


def test_restore_to_normal_times_out_when_window_stays_minimized(monkeypatch):
    ticks = iter([0.0, 1.0, 2.0])
    show_calls: list[tuple[int, int]] = []
    monkeypatch.setattr(browser, "_is_minimized", lambda _hwnd: True)
    monkeypatch.setattr(browser, "_is_maximized", lambda _hwnd: False)
    monkeypatch.setattr(
        browser.win32gui,
        "ShowWindow",
        lambda hwnd, command: show_calls.append((hwnd, command)),
    )
    monkeypatch.setattr(browser.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(browser.time, "sleep", lambda _seconds: None)

    with pytest.raises(UnsupportedResolutionError, match="恢复云·终末地浏览器窗口超时"):
        browser._restore_to_normal(100)

    assert show_calls == [(100, browser.win32con.SW_RESTORE)]


def test_set_client_size_uses_measured_frame(monkeypatch):
    calls = []
    monkeypatch.setattr(
        browser.win32gui, "GetWindowRect", lambda _hwnd: (10, 20, 130, 920)
    )
    monkeypatch.setattr(browser, "_client_size", lambda _hwnd: (100, 800))
    monkeypatch.setattr(
        browser.win32gui,
        "SetWindowPos",
        lambda *args: calls.append(args),
    )

    browser._set_client_size(100, 200, 300)

    assert calls == [
        (
            100,
            0,
            10,
            20,
            220,
            400,
            browser.win32con.SWP_NOZORDER | browser.win32con.SWP_NOACTIVATE,
        )
    ]


def test_move_into_work_area_clamps_position(monkeypatch):
    calls = []
    monkeypatch.setattr(
        browser.win32gui, "GetWindowRect", lambda _hwnd: (1200, 100, 2500, 900)
    )
    monkeypatch.setattr(browser.win32api, "MonitorFromWindow", lambda *_args: 1)
    monkeypatch.setattr(
        browser.win32api,
        "GetMonitorInfo",
        lambda _monitor: {"Work": (0, 0, 1920, 1040)},
    )
    monkeypatch.setattr(
        browser.win32gui,
        "SetWindowPos",
        lambda *args: calls.append(args),
    )

    browser._move_into_work_area(100)

    assert calls == [
        (
            100,
            0,
            620,
            100,
            0,
            0,
            browser.win32con.SWP_NOSIZE
            | browser.win32con.SWP_NOZORDER
            | browser.win32con.SWP_NOACTIVATE,
        )
    ]


def test_move_into_work_area_raises_when_window_larger_than_work_area(monkeypatch):
    monkeypatch.setattr(
        browser.win32gui, "GetWindowRect", lambda _hwnd: (0, 0, 1400, 900)
    )
    monkeypatch.setattr(browser.win32api, "MonitorFromWindow", lambda *_args: 1)
    monkeypatch.setattr(
        browser.win32api,
        "GetMonitorInfo",
        lambda _monitor: {"Work": (0, 0, 1366, 768)},
    )

    with pytest.raises(UnsupportedResolutionError, match="超出显示器工作区"):
        browser._move_into_work_area(100)


def test_is_fullscreen_detects_popup_caption_and_f11_geometry(monkeypatch):
    monkeypatch.setattr(
        browser.win32gui,
        "GetWindowLong",
        lambda _hwnd, _index: browser.win32con.WS_POPUP,
    )
    assert browser._is_fullscreen(100) is True

    monkeypatch.setattr(
        browser.win32gui,
        "GetWindowLong",
        lambda _hwnd, _index: browser.win32con.WS_CAPTION,
    )
    assert browser._is_fullscreen(100) is False

    monkeypatch.setattr(browser.win32gui, "GetWindowLong", lambda _hwnd, _index: 0)
    monkeypatch.setattr(
        browser.win32gui, "GetWindowRect", lambda _hwnd: (0, 0, 1920, 1080)
    )
    monkeypatch.setattr(browser.win32api, "MonitorFromWindow", lambda *_args: 1)
    monkeypatch.setattr(
        browser.win32api,
        "GetMonitorInfo",
        lambda _monitor: {"Monitor": (0, 0, 1920, 1080)},
    )
    assert browser._is_fullscreen(100) is True

    monkeypatch.setattr(
        browser.win32gui, "GetWindowRect", lambda _hwnd: (0, 0, 1920, 1000)
    )
    assert browser._is_fullscreen(100) is False


def test_exit_fullscreen_skips_when_windowed(monkeypatch):
    monkeypatch.setattr(browser, "_is_fullscreen", lambda _hwnd: False)
    activate_calls = []
    hold_calls = []
    monkeypatch.setattr(browser, "_activate_window", activate_calls.append)
    monkeypatch.setattr(browser, "_hold_escape", hold_calls.append)

    assert browser._exit_fullscreen(100) is False

    assert activate_calls == []
    assert hold_calls == []


def test_exit_fullscreen_holds_escape(monkeypatch):
    states = iter([True, False])
    monkeypatch.setattr(browser, "_is_fullscreen", lambda _hwnd: next(states))
    activate_calls = []
    hold_calls = []
    monkeypatch.setattr(browser, "_activate_window", activate_calls.append)
    monkeypatch.setattr(browser, "_hold_escape", hold_calls.append)
    monkeypatch.setattr(browser.time, "sleep", lambda _seconds: None)

    assert browser._exit_fullscreen(100) is True

    assert activate_calls == [100]
    assert hold_calls == [browser._FULLSCREEN_EXIT_HOLD_SECONDS]


def test_exit_fullscreen_failure_reports_manual_instruction(monkeypatch):
    ticks = iter([0.0, 1.0, 2.0])
    monkeypatch.setattr(browser, "_is_fullscreen", lambda _hwnd: True)
    monkeypatch.setattr(browser, "_activate_window", lambda _hwnd: None)
    monkeypatch.setattr(browser, "_hold_escape", lambda _seconds: None)
    monkeypatch.setattr(browser.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(browser.time, "sleep", lambda _seconds: None)

    with pytest.raises(UnsupportedResolutionError, match="无法退出云·终末地浏览器全屏"):
        browser._exit_fullscreen(100)


def test_hold_escape_uses_scan_code_and_releases(monkeypatch):
    events = []
    monkeypatch.setattr(browser.win32api, "MapVirtualKey", lambda *_args: 1)
    monkeypatch.setattr(
        browser.win32api,
        "keybd_event",
        lambda vk, scan, flags, extra: events.append((vk, scan, flags, extra)),
    )
    monkeypatch.setattr(browser.time, "sleep", lambda _seconds: None)

    browser._hold_escape(3.0)

    assert events == [
        (browser._VK_ESCAPE, 1, 0, 0),
        (browser._VK_ESCAPE, 1, browser._KEYEVENTF_KEYUP, 0),
    ]
