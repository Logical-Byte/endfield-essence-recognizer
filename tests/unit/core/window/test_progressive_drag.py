"""渐进拖动的距离记账测试（触发停止的那一步也计入指令距离）。"""

import pytest

pytest.importorskip("win32gui")
pytest.importorskip("win32ui")
pytest.importorskip("pygetwindow")
pytest.importorskip("pyautogui")

from endfield_essence_recognizer.core.layout.base import Point, Region
from endfield_essence_recognizer.core.window import windows_utils


def _patch_drag_env(monkeypatch):
    """隔离 Win32 窗口与真实鼠标/等待，让渐进拖动逻辑可测。"""
    monkeypatch.setattr(
        windows_utils,
        "_get_client_rect",
        lambda _window: Region(Point(0, 0), Point(1920, 1080)),
    )
    monkeypatch.setattr(windows_utils.pyautogui, "moveTo", lambda *_args, **_kw: None)
    monkeypatch.setattr(windows_utils.pyautogui, "mouseDown", lambda: None)
    monkeypatch.setattr(windows_utils.pyautogui, "mouseUp", lambda: None)
    monkeypatch.setattr(windows_utils.time, "sleep", lambda _seconds: None)


def test_progressive_drag_counts_triggering_step(monkeypatch):
    """回调在第 4 步触发停止时，第 4 步距离也必须计入指令距离。"""
    _patch_drag_env(monkeypatch)
    calls: list[int] = []

    def on_step(step_index: int, _x: int, _y: int) -> bool:
        calls.append(step_index)
        return step_index == 3

    distance, stopped_early = windows_utils.progressive_drag_on_window(
        None,
        750,
        870,
        750,
        50,
        step=50,
        max_drag=820,
        on_step=on_step,
    )

    # 820 / 50 -> 16 步，每步 51.25px；第 4 步触发时累计 205px（旧口径会漏成 153）。
    assert calls == [0, 1, 2, 3]
    assert stopped_early is True
    assert distance == 205


def test_progressive_drag_without_trigger_counts_full_distance(monkeypatch):
    """未触发提前停止时，所有步的距离都计入。"""
    _patch_drag_env(monkeypatch)
    calls: list[int] = []

    distance, stopped_early = windows_utils.progressive_drag_on_window(
        None,
        750,
        870,
        750,
        50,
        step=50,
        max_drag=820,
        on_step=lambda step_index, _x, _y: calls.append(step_index) or False,
    )

    assert len(calls) == 16
    assert stopped_early is False
    assert distance == 820


def test_progressive_drag_trigger_on_first_step_counts_one_step(monkeypatch):
    """第 1 步就触发停止时，也应计入这一步。"""
    _patch_drag_env(monkeypatch)

    distance, stopped_early = windows_utils.progressive_drag_on_window(
        None,
        750,
        870,
        750,
        50,
        step=50,
        max_drag=820,
        on_step=lambda step_index, _x, _y: True,
    )

    assert stopped_early is True
    assert distance == int(820 / 16)
