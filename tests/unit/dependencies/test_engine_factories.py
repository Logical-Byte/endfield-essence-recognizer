"""任务引擎工厂：窗口准备只发生在真正构造引擎时。"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from endfield_essence_recognizer.core.delivery_claimer.engine import (
    DeliveryClaimerEngine,
)
from endfield_essence_recognizer.core.scanner.engine import (
    DraggableScannerEngine,
    OneTimeRecognitionEngine,
    ScannerEngine,
)
from endfield_essence_recognizer.core.window.spec import WindowContentKind
from endfield_essence_recognizer.dependencies.core import (
    get_delivery_claimer_engine_factory_dep,
    get_one_time_recognition_engine_factory_dep,
    get_scanner_engine_factory_dep,
)
from endfield_essence_recognizer.exceptions import WindowNotFoundError


def _make_window_manager() -> tuple[MagicMock, list[bool]]:
    """构造记录“读取尺寸前是否已准备窗口”的假窗口管理器。"""
    window_manager = MagicMock()
    window_manager.source_label = "云·终末地浏览器窗口"
    window_manager.content_kind = WindowContentKind.BROWSER_VIEWPORT
    prepared = [False]

    def prepare_for_automation() -> None:
        prepared[0] = True

    sizes_after_prepare: list[bool] = []

    def get_client_size() -> tuple[int, int]:
        sizes_after_prepare.append(prepared[0])
        return 1280, 720

    window_manager.prepare_for_automation.side_effect = prepare_for_automation
    window_manager.get_client_size.side_effect = get_client_size
    return window_manager, sizes_after_prepare


def _make_setting_manager(*, auto_page_flip: bool) -> MagicMock:
    setting_manager = MagicMock()
    setting_manager.get_user_setting.return_value = SimpleNamespace(
        auto_page_flip=auto_page_flip
    )
    return setting_manager


@pytest.mark.parametrize(
    ("auto_page_flip", "expected_type"),
    [
        (False, ScannerEngine),
        (True, DraggableScannerEngine),
    ],
)
def test_scanner_engine_factory_prepares_before_building(
    auto_page_flip: bool, expected_type: type[ScannerEngine]
):
    window_manager, sizes_after_prepare = _make_window_manager()
    factory = get_scanner_engine_factory_dep(
        ctx=MagicMock(),
        window_manager=window_manager,
        user_setting_manager=_make_setting_manager(auto_page_flip=auto_page_flip),
    )

    window_manager.prepare_for_automation.assert_not_called()

    engine = factory()

    assert isinstance(engine, expected_type)
    assert engine._window_content_kind is WindowContentKind.BROWSER_VIEWPORT
    window_manager.prepare_for_automation.assert_called_once()
    assert sizes_after_prepare and all(sizes_after_prepare)


def test_scanner_engine_factory_rejects_window_lost_after_prepare():
    """窗口在准备后消失时中止构造，避免按错误的窗口来源读取点击延迟。"""
    window_manager, _sizes_after_prepare = _make_window_manager()
    window_manager.content_kind = None
    factory = get_scanner_engine_factory_dep(
        ctx=MagicMock(),
        window_manager=window_manager,
        user_setting_manager=_make_setting_manager(auto_page_flip=False),
    )

    with pytest.raises(WindowNotFoundError):
        factory()


def test_one_time_recognition_engine_factory_prepares_before_building():
    window_manager, sizes_after_prepare = _make_window_manager()
    factory = get_one_time_recognition_engine_factory_dep(
        ctx=MagicMock(),
        window_manager=window_manager,
        user_setting_manager=_make_setting_manager(auto_page_flip=False),
    )

    window_manager.prepare_for_automation.assert_not_called()

    engine = factory()

    assert isinstance(engine, OneTimeRecognitionEngine)
    window_manager.prepare_for_automation.assert_called_once()
    assert sizes_after_prepare and all(sizes_after_prepare)


def test_delivery_claimer_engine_factory_prepares_before_building():
    window_manager, sizes_after_prepare = _make_window_manager()
    factory = get_delivery_claimer_engine_factory_dep(
        window_manager=window_manager,
        delivery_scene_recognizer=MagicMock(),
        delivery_job_reward_recognizer=MagicMock(),
        audio_service=MagicMock(),
    )

    window_manager.prepare_for_automation.assert_not_called()

    engine = factory()

    assert isinstance(engine, DeliveryClaimerEngine)
    window_manager.prepare_for_automation.assert_called_once()
    assert sizes_after_prepare and all(sizes_after_prepare)
