import threading
from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from endfield_essence_recognizer.core.layout.base import (
    Point,
    Region,
    ResolutionProfile,
)
from endfield_essence_recognizer.core.recognition import (
    AbandonStatusLabel,
    AttributeLevelRecognizer,
    LockStatusLabel,
    RarityLabel,
    SkipMarkerDetector,
    SkipMarkerLabel,
)
from endfield_essence_recognizer.core.recognition.tasks.ui import UISceneLabel
from endfield_essence_recognizer.core.recognition.template_recognizer import (
    TemplateRecognizer,
)
from endfield_essence_recognizer.core.scanner import engine as scanner_engine_module
from endfield_essence_recognizer.core.scanner.context import ScannerContext
from endfield_essence_recognizer.core.scanner.engine import (
    DraggableScannerEngine,
    ScannerEngine,
)
from endfield_essence_recognizer.core.scanner.models import (
    EssenceData,
    EssenceQuality,
    EvaluationResult,
)
from endfield_essence_recognizer.core.window.spec import WindowContentKind
from endfield_essence_recognizer.schemas.user_setting import (
    EssenceStats,
    UserSetting,
)
from endfield_essence_recognizer.services.user_setting_manager import UserSettingManager


class MockImageSource:
    def __init__(self, width: int = 1920, height: int = 1080):
        self.width = width
        self.height = height

    def get_client_size(self) -> tuple[int, int]:
        return self.width, self.height

    def screenshot(self, relative_region: Region | None = None) -> np.ndarray:
        # Return a dummy black image
        if relative_region is not None:
            w = relative_region.x1 - relative_region.x0
            h = relative_region.y1 - relative_region.y0
        else:
            w, h = self.width, self.height
        return np.zeros((h, w, 3), dtype=np.uint8)


class MockWindowActions:
    def __init__(self):
        self._target_exists = True
        self._target_is_active = True
        self.click_calls = []
        self.wait_calls: list[float] = []

    @property
    def target_exists(self) -> bool:
        return self._target_exists

    @property
    def target_is_active(self) -> bool:
        return self._target_is_active

    def restore(self) -> bool:
        return True

    def activate(self) -> bool:
        return True

    def show(self) -> bool:
        return True

    def click(self, relative_x: int, relative_y: int) -> None:
        self.click_calls.append((relative_x, relative_y))

    def wait(self, seconds: float) -> None:
        self.wait_calls.append(seconds)


class _StopDuringWaitActions(MockWindowActions):
    """第一次 wait 时设置停止事件，模拟等待期间用户按停止。"""

    def __init__(self, stop_event: threading.Event):
        super().__init__()
        self._stop_event = stop_event

    def wait(self, seconds: float) -> None:
        super().wait(seconds)
        self._stop_event.set()


@pytest.fixture
def mock_scanner_context():
    # Mock recognizers
    ui_scene_recognizer = MagicMock(spec=TemplateRecognizer)
    ui_scene_recognizer.recognize_roi_fallback.return_value = (
        UISceneLabel.ESSENCE_UI,
        1.0,
    )

    attr_recognizer = MagicMock(spec=TemplateRecognizer)
    attr_recognizer.recognize_roi.return_value = ("atk", 0.9)  # Dummy attribute

    attr_level_recognizer = MagicMock(spec=AttributeLevelRecognizer)
    attr_level_recognizer.recognize_levels.return_value = [10, 10, 10]

    abandon_status_recognizer = MagicMock(spec=TemplateRecognizer)
    abandon_status_recognizer.recognize_roi_fallback.return_value = (
        AbandonStatusLabel.NOT_ABANDONED,
        0.9,
    )

    lock_status_recognizer = MagicMock(spec=TemplateRecognizer)
    lock_status_recognizer.recognize_roi_fallback.return_value = (
        LockStatusLabel.NOT_LOCKED,
        0.9,
    )

    rarity_recognizer = MagicMock(spec=TemplateRecognizer)
    rarity_recognizer.recognize_roi_fallback.return_value = (
        RarityLabel.OTHER,
        0.9,
    )

    skip_marker_detector = MagicMock(spec=SkipMarkerDetector)
    skip_marker_detector.loaded = True
    skip_marker_detector.loaded_labels = {
        SkipMarkerLabel.LOCKED,
        SkipMarkerLabel.DEPRECATED,
    }
    skip_marker_detector.find_marked_cells.return_value = {}

    static_game_data = MagicMock()
    # Mock return value for get_stat to avoid errors when formatting logs
    static_game_data.get_stat.return_value = MagicMock(name="TestStat")
    # Mock list_weapons to return empty list (no real weapon data needed for engine tests)
    static_game_data.list_weapons.return_value = []
    # Mock get_weapon to return None (no weapon found)
    static_game_data.get_weapon.return_value = None

    return ScannerContext(
        attr_recognizer=attr_recognizer,
        attr_level_recognizer=attr_level_recognizer,
        abandon_status_recognizer=abandon_status_recognizer,
        lock_status_recognizer=lock_status_recognizer,
        skip_marker_detector=skip_marker_detector,
        rarity_recognizer=rarity_recognizer,
        ui_scene_recognizer=ui_scene_recognizer,
        static_game_data=static_game_data,
    )


@pytest.fixture
def mock_user_setting_manager():
    manager = MagicMock(spec=UserSettingManager)
    manager.get_user_setting.return_value = UserSetting()
    return manager


@pytest.fixture
def mock_profile():
    profile = MagicMock(spec=ResolutionProfile)
    profile.RESOLUTION = (1920, 1080)
    # Use real Region/Point so InMemoryImageSource.screenshot(roi) crops correctly
    profile.ESSENCE_UI_ROI = Region(Point(38, 66), Point(143, 106))
    profile.STATS_0_ROI = Region(Point(1508, 358), Point(1700, 390))
    profile.STATS_1_ROI = Region(Point(1508, 416), Point(1700, 448))
    profile.STATS_2_ROI = Region(Point(1508, 468), Point(1700, 500))
    profile.DEPRECATE_BUTTON_ROI = Region(Point(1790, 270), Point(1823, 302))
    profile.LOCK_BUTTON_ROI = Region(Point(1825, 270), Point(1857, 302))
    profile.LOCK_BUTTON_POS = Point(1839, 286)
    profile.DEPRECATE_BUTTON_POS = Point(1807, 284)

    # Mock just one essence icon for simplicity
    profile.essence_icon_x_list = [100]
    profile.essence_icon_y_list = [200]
    return profile


@pytest.mark.skip_in_ci(reason="Skip scanner engine tests in CI environment")
def test_scanner_engine_execution(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    image_source = MockImageSource()
    window_actions = MockWindowActions()

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    stop_event = threading.Event()

    # Run execute
    engine.execute(stop_event)

    # Check if click was called
    assert len(window_actions.click_calls) >= 1
    assert window_actions.click_calls[0] == (100, 200)

    # Check if recognition happened
    mock_scanner_context.attr_recognizer.recognize_roi.assert_called()


@pytest.mark.parametrize(
    ("window_content_kind", "delay_field", "delay_ms", "expected_seconds"),
    [
        (WindowContentKind.CLIENT, "scan_click_delay_ms_windows", 0, 0.0),
        (WindowContentKind.CLIENT, "scan_click_delay_ms_windows", 1234, 1.234),
        (WindowContentKind.CLIENT, "scan_click_delay_ms_windows", 5000, 5.0),
        (WindowContentKind.BROWSER_VIEWPORT, "scan_click_delay_ms_cloud", 0, 0.0),
        (WindowContentKind.BROWSER_VIEWPORT, "scan_click_delay_ms_cloud", 1234, 1.234),
        (WindowContentKind.BROWSER_VIEWPORT, "scan_click_delay_ms_cloud", 5000, 5.0),
    ],
)
def test_scanner_engine_uses_configured_click_delay(
    mock_scanner_context,
    mock_user_setting_manager,
    mock_profile,
    window_content_kind,
    delay_field,
    delay_ms,
    expected_seconds,
):
    """点击延迟按窗口来源取值，覆盖 0/中间值/上限。"""
    setting = UserSetting(
        scan_click_delay_ms_windows=300,
        scan_click_delay_ms_cloud=300,
    )
    setattr(setting, delay_field, delay_ms)
    mock_user_setting_manager.get_user_setting.return_value = setting

    class _NoWindowWaitActions(MockWindowActions):
        """窗口已在目标状态，不产生激活/显示等待，只统计点击基质后的等待。"""

        def restore(self) -> bool:
            return False

        def activate(self) -> bool:
            return False

        def show(self) -> bool:
            return False

    window_actions = _NoWindowWaitActions()
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        window_content_kind=window_content_kind,
    )

    engine.execute(threading.Event())

    assert window_actions.click_calls == [(100, 200)]
    assert sum(window_actions.wait_calls) == pytest.approx(expected_seconds)
    if expected_seconds == 0:
        assert window_actions.wait_calls == []
    else:
        assert window_actions.wait_calls
        assert all(0 < seconds <= 0.1 + 1e-9 for seconds in window_actions.wait_calls)


def test_scan_current_page_stops_when_stop_requested_during_click_wait(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """等待期间按停止后不再识别，且不必等满配置的 5 秒。"""
    stop_event = threading.Event()
    window_actions = _StopDuringWaitActions(stop_event)
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    recognized = []
    monkeypatch.setattr(
        scanner_engine_module,
        "recognize_essence",
        lambda *_args: recognized.append(True),
    )

    engine._scan_current_page(
        stop_event,
        UserSetting(scan_click_delay_ms_windows=5000),
        [100],
        [200],
        start_row_index=0,
    )

    assert stop_event.is_set()
    assert window_actions.click_calls == [(100, 200)]
    assert window_actions.wait_calls == [pytest.approx(0.1)]
    assert recognized == []


def test_scanner_engine_stop_event(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    image_source = MockImageSource()
    window_actions = MockWindowActions()

    # Increase grid to ensure we can catch it stopping
    mock_profile.essence_icon_x_list = [100, 200]
    mock_profile.essence_icon_y_list = [200]

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    stop_event = threading.Event()
    stop_event.set()  # Set stop immediately

    engine.execute(stop_event)

    # If stopped immediately, it should loop but see stop_event.is_set() and break before clicking
    assert len(window_actions.click_calls) == 0


def test_recognize_essence_screenshot_calls(mock_scanner_context, mock_profile):
    from endfield_essence_recognizer.core.scanner.engine import recognize_essence

    image_source = MagicMock()
    # Mock screenshot to return a dummy image based on the profile resolution
    image_source.screenshot.return_value = np.zeros(
        (mock_profile.RESOLUTION[1], mock_profile.RESOLUTION[0], 3), dtype=np.uint8
    )
    image_source.get_client_size.return_value = mock_profile.RESOLUTION

    recognize_essence(image_source, mock_scanner_context, mock_profile)

    # It should only be called ONCE inside recognize_essence (by cache_from)
    assert image_source.screenshot.call_count == 1


def test_duplicate_stat_types_note():
    """识别日志里的同类型词条标注：只在同类型出现多次时追加。"""
    from endfield_essence_recognizer.core.scanner.engine import (
        _duplicate_stat_types_note,
    )
    from endfield_essence_recognizer.game_data.models.v2 import StatType

    assert (
        _duplicate_stat_types_note(
            [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY]
        )
        == "，同类型词条：<yellow>附加×2</>"
    )
    assert (
        _duplicate_stat_types_note(
            [StatType.SECONDARY, StatType.SECONDARY, StatType.SECONDARY]
        )
        == "，同类型词条：<yellow>附加×3</>"
    )
    # 类型齐备（含未识别行）时不追加任何内容
    assert (
        _duplicate_stat_types_note(
            [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL]
        )
        == ""
    )
    assert _duplicate_stat_types_note([StatType.ATTRIBUTE, None, None]) == ""
    # 未识别行不参与计数
    assert (
        _duplicate_stat_types_note([StatType.SKILL, StatType.SKILL, None])
        == "，同类型词条：<yellow>技能×2</>"
    )


def test_recognize_essence_logs_duplicate_stat_types(
    mock_scanner_context, mock_profile
):
    """接线测试：同类型词条的标注真的出现在 recognize_essence 的识别日志里。"""
    from types import SimpleNamespace

    from endfield_essence_recognizer.core.scanner.engine import recognize_essence
    from endfield_essence_recognizer.game_data.models.v2 import StatType

    # 三行属性都识别出来，其中两行是同一语义类型（未用预刻券时的真实情况）
    types_by_stat = {
        "atk": StatType.ATTRIBUTE,
        "def": StatType.SECONDARY,
        "hp": StatType.SECONDARY,
    }
    mock_scanner_context.attr_recognizer.recognize_roi.side_effect = [
        ("atk", 0.9),
        ("def", 0.9),
        ("hp", 0.9),
    ]
    mock_scanner_context.static_game_data.get_stat.side_effect = lambda stat_id: (
        SimpleNamespace(name=f"属性{stat_id}", type=types_by_stat[stat_id])
    )
    mock_scanner_context.attr_level_recognizer.recognize_levels.return_value = [6, 6, 3]

    image_source = MagicMock()
    image_source.screenshot.return_value = np.zeros(
        (mock_profile.RESOLUTION[1], mock_profile.RESOLUTION[0], 3), dtype=np.uint8
    )
    image_source.get_client_size.return_value = mock_profile.RESOLUTION

    messages = _capture_loguru_messages(
        lambda: recognize_essence(image_source, mock_scanner_context, mock_profile)
    )

    recognized_logs = [m for m in messages if "已识别当前基质" in m]
    assert recognized_logs, messages
    assert "同类型词条：附加×2" in recognized_logs[0], recognized_logs[0]


def test_recognize_essence_log_has_no_duplicate_note_when_types_complete(
    mock_scanner_context, mock_profile
):
    """类型齐备时识别日志不应出现同类型标注（避免日志噪音）。"""
    from types import SimpleNamespace

    from endfield_essence_recognizer.core.scanner.engine import recognize_essence
    from endfield_essence_recognizer.game_data.models.v2 import StatType

    types_by_stat = {
        "atk": StatType.ATTRIBUTE,
        "def": StatType.SECONDARY,
        "hp": StatType.SKILL,
    }
    mock_scanner_context.attr_recognizer.recognize_roi.side_effect = [
        ("atk", 0.9),
        ("def", 0.9),
        ("hp", 0.9),
    ]
    mock_scanner_context.static_game_data.get_stat.side_effect = lambda stat_id: (
        SimpleNamespace(name=f"属性{stat_id}", type=types_by_stat[stat_id])
    )
    mock_scanner_context.attr_level_recognizer.recognize_levels.return_value = [6, 6, 3]

    image_source = MagicMock()
    image_source.screenshot.return_value = np.zeros(
        (mock_profile.RESOLUTION[1], mock_profile.RESOLUTION[0], 3), dtype=np.uint8
    )
    image_source.get_client_size.return_value = mock_profile.RESOLUTION

    messages = _capture_loguru_messages(
        lambda: recognize_essence(image_source, mock_scanner_context, mock_profile)
    )

    recognized_logs = [m for m in messages if "已识别当前基质" in m]
    assert recognized_logs, messages
    assert "同类型词条" not in recognized_logs[0], recognized_logs[0]


def test_recognize_once_screenshot_calls(mock_scanner_context, mock_profile):
    from endfield_essence_recognizer.core.scanner.engine import recognize_once

    image_source = MagicMock()
    image_source.screenshot.return_value = np.zeros(
        (mock_profile.RESOLUTION[1], mock_profile.RESOLUTION[0], 3), dtype=np.uint8
    )
    image_source.get_client_size.return_value = mock_profile.RESOLUTION

    recognize_once(image_source, mock_scanner_context, UserSetting(), mock_profile)

    # It should only be called ONCE inside recognize_once
    assert image_source.screenshot.call_count == 1


def test_scanner_engine_screenshot_count(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    image_source = MagicMock()
    image_source.screenshot.return_value = np.zeros(
        (mock_profile.RESOLUTION[1], mock_profile.RESOLUTION[0], 3), dtype=np.uint8
    )
    image_source.get_client_size.return_value = mock_profile.RESOLUTION

    window_actions = MockWindowActions()

    # Only 1 icon to scan
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200]

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    stop_event = threading.Event()
    engine.execute(stop_event)

    # check_scene + 每页卡片占用检测 + recognize_essence；单行网格无法校准暗带，不额外截图
    assert image_source.screenshot.call_count == 3


def test_draggable_scan_passes_snapshot_to_page_scans(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """翻页扫描调用单行/整页扫描时传入的是扫描开始时的同一配置快照。"""
    setting = UserSetting(auto_page_flip=True, scan_click_delay_ms_windows=777)
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    scan_page = MagicMock()
    scan_row = MagicMock(return_value=False)
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", scan_row)
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    assert mock_user_setting_manager.get_user_setting.call_count == 1
    assert scan_page.called
    assert scan_row.called
    for call in scan_page.call_args_list:
        assert call.args[1] is setting
    for call in scan_row.call_args_list:
        assert call.args[2] is setting


@pytest.mark.parametrize(
    ("enabled", "expected_calls"),
    [
        (True, 1),
        (False, 0),
    ],
)
def test_draggable_scanner_row_alignment_setting(
    mock_scanner_context,
    mock_user_setting_manager,
    mock_profile,
    monkeypatch,
    enabled,
    expected_calls,
):
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = enabled
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    align_mock = MagicMock()
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    monkeypatch.setattr(engine, "_scan_current_page", MagicMock())
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", align_mock)
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    assert align_mock.call_count == expected_calls


@pytest.mark.parametrize(
    ("enabled", "expected_calls"),
    [
        (True, 1),
        (False, 0),
    ],
)
def test_draggable_scanner_overscroll_setting(
    mock_scanner_context,
    mock_user_setting_manager,
    mock_profile,
    monkeypatch,
    enabled,
    expected_calls,
):
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = False
    setting.fix_page_flip_overscroll = enabled
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    correct_mock = MagicMock()
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    monkeypatch.setattr(engine, "_scan_current_page", MagicMock())
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=True))
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(engine, "_correct_overscroll", correct_mock)
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    assert correct_mock.call_count == expected_calls


def test_exact_level_skip_isolated_by_level(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    weapon = SimpleNamespace(
        name="TestWeapon", stat1_id="attr", stat2_id="secondary", stat3_id="skill"
    )
    mock_scanner_context.static_game_data.get_weapon.return_value = weapon
    engine._sort_weapons_by_priority = lambda _ids: ["w1", "w2"]

    engine._weapon_essence_levels = {"w1": (1, 1, 1)}
    engine._assign_essence_to_weapon({"w1", "w2"}, [1, 1, 1])
    assert engine.get_weapon_essence_counts() == {}

    engine._weapon_essence_levels = {"w1": (1, 1, 1), "w2": (2, 1, 1)}
    engine._assign_essence_to_weapon({"w1", "w2"}, [2, 1, 1])

    assert engine.get_weapon_essence_counts() == {}


def test_sort_weapons_by_priority_deterministic_tie_break(
    monkeypatch,
    mock_scanner_context,
    mock_user_setting_manager,
    mock_profile,
):
    """同稀有度武器按 ID 升序排序，分配顺序确定可复现。"""
    from endfield_essence_recognizer.api.routes import profiles as profiles_routes

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    profile_manager = MagicMock()
    profile_manager.get_active_profile.return_value = SimpleNamespace(
        treasure_matrix=[], weapon_priorities={}
    )
    monkeypatch.setattr(profiles_routes, "get_profile_manager", lambda: profile_manager)

    def fake_get_weapon(weapon_id):
        if weapon_id in ("wpn_b", "wpn_a", "wpn_c", "wpn_low"):
            rarity = 5 if weapon_id == "wpn_low" else 6
            return SimpleNamespace(name=weapon_id, rarity=rarity)
        return None

    mock_scanner_context.static_game_data.get_weapon.side_effect = fake_get_weapon

    # 同稀有度：按武器 ID 升序
    assert engine._sort_weapons_by_priority({"wpn_b", "wpn_a", "wpn_c"}) == [
        "wpn_a",
        "wpn_b",
        "wpn_c",
    ]
    # 不同稀有度：稀有度降序优先
    assert engine._sort_weapons_by_priority({"wpn_low", "wpn_a"}) == [
        "wpn_a",
        "wpn_low",
    ]


def test_downgrade_blocked_essence_is_not_fallback_counted(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    weapon = SimpleNamespace(
        name="TestWeapon", stat1_id="attr", stat2_id="secondary", stat3_id="skill"
    )
    mock_scanner_context.static_game_data.get_weapon.return_value = weapon
    engine._sort_weapons_by_priority = lambda _ids: ["w1"]
    engine._weapon_essence_levels = {"w1": (3, 3, 2)}

    engine._assign_essence_to_weapon({"w1"}, [2, 3, 1])

    assert engine.get_weapon_essence_counts() == {}


def test_get_weapon_essence_counts_group_aggregation(
    monkeypatch, mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """组扫描计数存在时，组内每把武器（孪生）都显示该属性组合的组总数。"""
    from endfield_essence_recognizer.core.scanner.claimer import ClaimContext

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    # 创建 ClaimContext 并设置组扫描计数
    claim_ctx = ClaimContext([], UserSetting())
    claim_ctx.group_scanned = {("A", "B", "C"): 3}
    engine._claim_context = claim_ctx

    mock_scanner_context.static_game_data.find_weapons_by_stats.side_effect = (
        lambda attr, sec, skill: (
            ["wpn_a", "wpn_b"] if (attr, sec, skill) == ("A", "B", "C") else []
        )
    )
    engine._weapon_essence_counts = {"wpn_a": 1}

    assert engine.get_weapon_essence_counts() == {"wpn_a": 3, "wpn_b": 3}
    assert engine.get_weapon_essence_data().counts == {"wpn_a": 3, "wpn_b": 3}


def test_get_weapon_essence_counts_fallback_without_group_counts(
    monkeypatch, mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """无组扫描计数时回退为逐武器认领计数。"""
    from endfield_essence_recognizer.core.scanner.claimer import ClaimContext

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    # 创建 ClaimContext 但不设置组扫描计数（空）
    claim_ctx = ClaimContext([], UserSetting())
    engine._claim_context = claim_ctx

    engine._weapon_essence_counts = {"wpn_a": 2}

    assert engine.get_weapon_essence_counts() == {"wpn_a": 2}


def _make_screenshot_with_gaps(
    width: int,
    height: int,
    gap_y_centers: list[int],
    gap_thickness: int = 9,
    card_brightness: int = 150,
    gap_brightness: int = 20,
) -> np.ndarray:
    """生成带有指定暗带位置的模拟截图，用于间隙检测测试。"""
    img = np.full((height, width, 3), card_brightness, dtype=np.uint8)
    half = gap_thickness // 2
    for gap_center in gap_y_centers:
        top = max(0, gap_center - half)
        bottom = min(height, gap_center + half + 1)
        img[top:bottom, :, :] = gap_brightness
    return img


class GapDetectImageSource:
    """用于测试间隙检测的模拟图像源，返回预设暗带位置的截图。"""

    def __init__(self, screenshot_img: np.ndarray):
        self._img = screenshot_img

    def get_client_size(self) -> tuple[int, int]:
        return self._img.shape[1], self._img.shape[0]

    def screenshot(self, relative_region: Region | None = None) -> np.ndarray:
        if relative_region is None:
            return self._img.copy()
        return self._img[
            relative_region.y0 : relative_region.y1,
            relative_region.x0 : relative_region.x1,
            :,
        ].copy()


def test_gap_detection_returns_correct_offset(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """当截图中的暗带相对于期望位置有固定偏移时，检测应返回该偏移量。"""
    icon_y_list = [200, 355, 510, 665, 820]
    row_height = 155
    card_half = row_height // 2

    # 期望间隙中心：(200+72 + 355-72)/2 = 277, 432, 587, 742
    expected_gaps = []
    for i in range(len(icon_y_list) - 1):
        expected_gaps.append(
            (icon_y_list[i] + card_half + icon_y_list[i + 1] - card_half) // 2
        )

    # 实际暗带偏移 +10px
    offset = 10
    actual_gaps = [g + offset for g in expected_gaps]

    img = _make_screenshot_with_gaps(1920, 1049, actual_gaps)
    image_source = GapDetectImageSource(img)

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    result = engine._detect_grid_row_offset([100, 500], icon_y_list, row_height)
    assert result is not None
    # 允许 ±1px 的量化误差
    assert abs(result - offset) <= 1


def test_gap_detection_returns_none_for_no_gaps(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """截图中没有暗带时，应返回 None。"""
    img = np.full((1049, 1920, 3), 150, dtype=np.uint8)
    image_source = GapDetectImageSource(img)

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    result = engine._detect_grid_row_offset([100, 500], [200, 355, 510], 155)
    assert result is None


def test_gap_detection_handles_negative_offset(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """暗带位于期望位置上方（负偏移）时，应正确检测。"""
    icon_y_list = [200, 355, 510]
    row_height = 155
    card_half = row_height // 2

    expected_gaps = []
    for i in range(len(icon_y_list) - 1):
        expected_gaps.append(
            (icon_y_list[i] + card_half + icon_y_list[i + 1] - card_half) // 2
        )

    offset = -15
    actual_gaps = [g + offset for g in expected_gaps]

    img = _make_screenshot_with_gaps(1920, 1049, actual_gaps)
    image_source = GapDetectImageSource(img)

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    result = engine._detect_grid_row_offset([100, 500], icon_y_list, row_height)
    assert result is not None
    assert abs(result - offset) <= 1


def test_gap_detection_large_offset_with_spacing(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """偏移量超过旧容差（30px）时，通过相对间距匹配仍应正确检测。"""
    icon_y_list = [200, 355, 510, 665, 820]
    row_height = 155
    card_half = row_height // 2

    expected_gaps = []
    for i in range(len(icon_y_list) - 1):
        expected_gaps.append(
            (icon_y_list[i] + card_half + icon_y_list[i + 1] - card_half) // 2
        )

    # 大偏移 +50px，超过旧的 30px 容差
    offset = 50
    actual_gaps = [g + offset for g in expected_gaps]

    img = _make_screenshot_with_gaps(1920, 1049, actual_gaps)
    image_source = GapDetectImageSource(img)

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    result = engine._detect_grid_row_offset([100, 500], icon_y_list, row_height)
    assert result is not None
    assert abs(result - offset) <= 1


def test_gap_detection_filters_noise_by_spacing(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """噪声暗带（间距不等于 row_height）应被过滤，不影响偏移计算。"""
    icon_y_list = [200, 355, 510, 665, 820]
    row_height = 155
    card_half = row_height // 2

    expected_gaps = []
    for i in range(len(icon_y_list) - 1):
        expected_gaps.append(
            (icon_y_list[i] + card_half + icon_y_list[i + 1] - card_half) // 2
        )

    # 正确间隙偏移 +10px，但在前面加一条噪声暗带
    offset = 10
    actual_gaps = [g + offset for g in expected_gaps]
    noise_gap = actual_gaps[0] - 80  # 间距 80px，不等于 row_height
    all_gaps = [noise_gap] + actual_gaps

    img = _make_screenshot_with_gaps(1920, 1049, all_gaps)
    image_source = GapDetectImageSource(img)

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    result = engine._detect_grid_row_offset([100, 500], icon_y_list, row_height)
    assert result is not None
    # 噪声暗带被过滤，偏移仍由有效暗带决定
    assert abs(result - offset) <= 1


def _make_same_type_engine(
    mock_scanner_context, mock_user_setting_manager, mock_profile, treasure_matrix
):
    """构造已注入 mock profile 数据的 ScannerEngine。"""
    from endfield_essence_recognizer.core.scanner.engine import ScannerEngine

    profile_manager = MagicMock()
    profile_manager.get_active_profile.return_value = SimpleNamespace(
        treasure_matrix=treasure_matrix
    )

    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    return engine, profile_manager


def test_init_same_type_levels_counts_existing_entries(
    monkeypatch, mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """初始化同类型状态：存量条数计入限额名额（总保有量语义）。"""
    from endfield_essence_recognizer.core.scanner.claimer import ClaimContext
    from endfield_essence_recognizer.schemas.profile import TreasureMatrixEntry

    entries = [
        TreasureMatrixEntry(
            weapon_id="wpn_sword_0001",
            weapon_name="测试武器",
            affix1_level=3,
            affix2_level=3,
            affix3_level=3,
        ),
        TreasureMatrixEntry(
            weapon_id="wpn_sword_0001",
            weapon_name="测试武器",
            affix1_level=3,
            affix2_level=3,
            affix3_level=3,
        ),
        TreasureMatrixEntry(
            weapon_id="wpn_lance_0001",
            weapon_name="测试长枪",
            affix1_level=2,
            affix2_level=2,
            affix3_level=1,
        ),
    ]

    user_setting = UserSetting()
    ctx = ClaimContext(entries, user_setting, mock_scanner_context.static_game_data)

    # 每把武器：计数 = 存量条数，最佳等级 = 组内最高，相等跳过名额 = 等于最佳的数量
    assert ctx.treasure_counts["wpn_sword_0001"] == 2
    assert ctx.best_levels["wpn_sword_0001"] == (3, 3, 3)
    assert ctx.equal_skips["wpn_sword_0001"] == 2
    assert ctx.treasure_counts["wpn_lance_0001"] == 1
    assert ctx.best_levels["wpn_lance_0001"] == (2, 2, 1)
    assert ctx.equal_skips["wpn_lance_0001"] == 1


def test_init_same_type_levels_custom_entries_feed_stat_key_counts(
    monkeypatch, mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """自定义基质条目的存量按配置属性组合计入 stat_key 计数（BY_STAT 总保有量）。"""
    from endfield_essence_recognizer.core.scanner.claimer import ClaimContext
    from endfield_essence_recognizer.schemas.profile import TreasureMatrixEntry

    entries = [
        TreasureMatrixEntry(
            weapon_id="custom:abc",
            weapon_name="自定义X",
            affix1_level=2,
            affix2_level=1,
            affix3_level=1,
        )
    ]

    user_setting = UserSetting()
    user_setting.treasure_essence_stats = [
        EssenceStats(id="abc", name="自定义X", attribute="A", secondary="B", skill="C")
    ]
    ctx = ClaimContext(entries, user_setting, mock_scanner_context.static_game_data)

    # 自定义条目既计入自身 weapon_id，也按配置的属性组合计入 stat_key
    assert ctx.treasure_counts["custom:abc"] == 1
    assert ctx.treasure_counts[("A", "B", "C")] == 1
    assert ctx.best_levels[("A", "B", "C")] == (2, 1, 1)


# ---------------------------------------------------------------------------
# 扫描前跳过已处理过的基质（skip_locked_essence / skip_deprecated_essence）
# ---------------------------------------------------------------------------


def _enable_skip_marked(mock_user_setting_manager, **flags) -> None:
    """打开"扫描前跳过已处理过的基质"开关（默认两类都开）。

    ``flags`` 用于只打开其中一类，例如
    ``_enable_skip_marked(manager, skip_locked_essence=True)``。
    """
    settings = {"skip_locked_essence": True, "skip_deprecated_essence": True}
    settings.update(flags)
    mock_user_setting_manager.get_user_setting.return_value = UserSetting(**settings)


def _build_scanner_engine(ctx, user_setting_manager, profile) -> ScannerEngine:
    return ScannerEngine(
        ctx=ctx,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=user_setting_manager,
        profile=profile,
    )


def test_skip_marked_detector_not_used_when_disabled(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """开关关闭时不做任何检测，扫描行为与改动前一致。"""
    window_actions = MockWindowActions()
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    engine.execute(threading.Event())

    mock_scanner_context.skip_marker_detector.find_marked_cells.assert_not_called()
    assert window_actions.click_calls == [(100, 200)]


def test_skip_marked_locked_cell_is_not_clicked_nor_recognized(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """开关打开且该格被标记（锁定 / 弃用）时，不点击也不做整屏识别。"""
    _enable_skip_marked(mock_user_setting_manager)
    mock_scanner_context.skip_marker_detector.find_marked_cells.return_value = {
        (0, 0): SkipMarkerLabel.LOCKED
    }

    window_actions = MockWindowActions()
    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )
    engine._window_actions = window_actions

    engine.execute(threading.Event())

    assert window_actions.click_calls == []
    mock_scanner_context.attr_recognizer.recognize_roi.assert_not_called()


def test_skip_marked_only_locked_cells_are_skipped(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """同一页里只有被判定为已处理过的格子被跳过，其余照常扫描。"""
    _enable_skip_marked(mock_user_setting_manager)
    mock_profile.essence_icon_x_list = [100, 200]
    mock_profile.essence_icon_y_list = [200, 300]
    mock_scanner_context.skip_marker_detector.find_marked_cells.return_value = {
        (0, 1): SkipMarkerLabel.LOCKED,
        (1, 0): SkipMarkerLabel.DEPRECATED,
    }

    window_actions = MockWindowActions()
    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )
    engine._window_actions = window_actions

    engine.execute(threading.Event())

    assert window_actions.click_calls == [(100, 200), (200, 300)]


def test_skip_marked_falls_back_when_template_not_loaded(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """模板未加载时安全降级：不检测、不跳过，全部照常扫描。"""
    _enable_skip_marked(mock_user_setting_manager)
    mock_scanner_context.skip_marker_detector.loaded = False
    mock_scanner_context.skip_marker_detector.loaded_labels = set()

    window_actions = MockWindowActions()
    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )
    engine._window_actions = window_actions

    engine.execute(threading.Event())

    mock_scanner_context.skip_marker_detector.find_marked_cells.assert_not_called()
    assert window_actions.click_calls == [(100, 200)]


@pytest.mark.parametrize(
    ("flags", "expected_clicks"),
    [
        ({"skip_locked_essence": True, "skip_deprecated_essence": False}, [(200, 200)]),
        ({"skip_locked_essence": False, "skip_deprecated_essence": True}, [(100, 200)]),
        ({"skip_locked_essence": True, "skip_deprecated_essence": True}, []),
        (
            {"skip_locked_essence": False, "skip_deprecated_essence": False},
            [(100, 200), (200, 200)],
        ),
    ],
)
def test_skip_marked_switches_are_independent(
    mock_scanner_context,
    mock_user_setting_manager,
    mock_profile,
    flags,
    expected_clicks,
):
    """锁定与弃用由各自开关独立控制，关闭的那类照常点击识别。"""
    mock_profile.essence_icon_x_list = [100, 200]
    mock_profile.essence_icon_y_list = [200]

    # 第 1 列锁定、第 2 列弃用
    mock_scanner_context.skip_marker_detector.find_marked_cells.return_value = {
        (0, 0): SkipMarkerLabel.LOCKED,
        (0, 1): SkipMarkerLabel.DEPRECATED,
    }

    if not any(flags.values()):
        mock_user_setting_manager.get_user_setting.return_value = UserSetting(**flags)
    else:
        _enable_skip_marked(mock_user_setting_manager, **flags)

    window_actions = MockWindowActions()
    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )
    engine._window_actions = window_actions

    engine.execute(threading.Event())

    assert window_actions.click_calls == expected_clicks


def test_skip_marked_ignores_label_whose_template_is_missing(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """只启用弃用、但弃用模板缺失时：不跳过任何格子，也不误用锁定模板。"""
    _enable_skip_marked(
        mock_user_setting_manager,
        skip_locked_essence=False,
        skip_deprecated_essence=True,
    )
    mock_scanner_context.skip_marker_detector.loaded_labels = {SkipMarkerLabel.LOCKED}
    mock_scanner_context.skip_marker_detector.find_marked_cells.return_value = {
        (0, 0): SkipMarkerLabel.LOCKED,
    }

    window_actions = MockWindowActions()
    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )
    engine._window_actions = window_actions

    engine.execute(threading.Event())

    # 检测到了锁定标记，但用户没开锁定开关 → 仍要点击
    assert window_actions.click_calls == [(100, 200)]


def _capture_loguru_messages(action) -> list[str]:
    """捕获 loguru 日志消息。

    本项目用 loguru（``utils.log``），pytest 的 ``caplog`` 只能抓标准 logging，
    所以这里临时挂一个 sink。
    """
    from loguru import logger as loguru_logger

    messages: list[str] = []
    sink_id = loguru_logger.add(
        lambda message: messages.append(message.record["message"]), level="DEBUG"
    )
    try:
        action()
    finally:
        loguru_logger.remove(sink_id)
    return messages


def test_skip_marked_log_separates_locked_and_deprecated(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """扫描日志里要把已锁定与已弃用的数量分开显示。"""
    _enable_skip_marked(mock_user_setting_manager)
    mock_profile.essence_icon_x_list = [100, 200, 300]
    mock_profile.essence_icon_y_list = [200]
    mock_scanner_context.skip_marker_detector.find_marked_cells.return_value = {
        (0, 0): SkipMarkerLabel.LOCKED,
        (0, 1): SkipMarkerLabel.DEPRECATED,
        (0, 2): SkipMarkerLabel.DEPRECATED,
    }

    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )

    messages = _capture_loguru_messages(lambda: engine.execute(threading.Event()))

    summary = [m for m in messages if "将跳过这些格子的点击与识别" in m]
    assert summary, "未输出跳过汇总日志"
    assert "1 个已锁定" in summary[0], summary[0]
    assert "2 个已弃用" in summary[0], summary[0]
    # 顺序固定为"已锁定、已弃用"，不随 set 迭代顺序变化
    assert summary[0].index("已锁定") < summary[0].index("已弃用"), summary[0]

    assert "第 1 行第 1 列的基质已锁定，跳过。" in messages
    assert "第 1 行第 2 列的基质已弃用，跳过。" in messages
    assert "第 1 行第 3 列的基质已弃用，跳过。" in messages


def test_scan_summary_reports_rarity_quality_and_skipped(
    monkeypatch, mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """扫描收尾四行汇总：总数、稀有度分布、宝藏/养成材料的稀有度分布、按角标拆分的跳过数。"""
    _enable_skip_marked(mock_user_setting_manager)
    mock_profile.essence_icon_x_list = [100, 200, 300]
    mock_profile.essence_icon_y_list = [200, 300]
    # 第 1 行：锁定、弃用、弃用，全部跳过；第 2 行：无瑕、高纯、无瑕，正常识别
    mock_scanner_context.skip_marker_detector.find_marked_cells.return_value = {
        (0, 0): SkipMarkerLabel.LOCKED,
        (0, 1): SkipMarkerLabel.DEPRECATED,
        (0, 2): SkipMarkerLabel.DEPRECATED,
    }
    mock_scanner_context.rarity_recognizer.recognize_roi_fallback.side_effect = [
        (RarityLabel.FIVE, 0.9),
        (RarityLabel.FOUR, 0.9),
        (RarityLabel.FIVE, 0.9),
    ]
    # 第 2 行第 1 枚判为宝藏，其余为养成材料
    qualities = iter(
        [EssenceQuality.TREASURE, EssenceQuality.TRASH, EssenceQuality.TRASH]
    )
    monkeypatch.setattr(
        scanner_engine_module,
        "build_evaluation_result",
        lambda *_args, **_kwargs: EvaluationResult(
            quality=next(qualities), log_message=""
        ),
    )

    engine = _build_scanner_engine(
        mock_scanner_context, mock_user_setting_manager, mock_profile
    )

    messages = _capture_loguru_messages(lambda: engine.execute(threading.Event()))

    assert "共扫描了 3 个基质。" in messages
    assert "无瑕基质 2 个，高纯基质 1 个。" in messages
    assert "宝藏基质 1/0 个、养成材料 1/1 个。" in messages
    assert "跳过 3 个基质（已锁定 1、已弃用 2）。" in messages


def test_skip_marked_scan_single_row_skips_locked_columns(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """``_scan_single_row`` 跳过已标记的列，且跳过的格子不计入"全部重复"判定。"""
    _enable_skip_marked(mock_user_setting_manager)
    mock_profile.essence_icon_x_list = [100, 200]
    mock_profile.essence_icon_y_list = [200]

    window_actions = MockWindowActions()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    recognized: list[int] = []

    # _scan_single_row 依赖 _execute_grid_scan 初始化的运行时状态
    engine._scanned_essence_hashes = set()
    from endfield_essence_recognizer.core.scanner.claimer import ClaimContext

    engine._claim_context = ClaimContext(
        [],
        mock_user_setting_manager.get_user_setting(),
        mock_scanner_context.static_game_data,
    )

    def fake_recognize_essence(image_source, ctx, profile):
        recognized.append(len(recognized))
        from endfield_essence_recognizer.core.scanner.models import EssenceData

        return EssenceData(
            stats=[None, None, None],
            stat_types=[None, None, None],
            levels=[None, None, None],
            rarity=RarityLabel.OTHER,
            abandon_label=AbandonStatusLabel.NOT_ABANDONED,
            lock_label=LockStatusLabel.NOT_LOCKED,
        )

    monkeypatch.setattr(
        scanner_engine_module, "recognize_essence", fake_recognize_essence
    )

    setting = UserSetting(scan_click_delay_ms_windows=432)
    result = engine._scan_single_row(
        0,
        threading.Event(),
        setting,
        mock_profile.essence_icon_x_list,
        mock_profile.essence_icon_y_list,
        {(0, 0): SkipMarkerLabel.LOCKED},
    )

    # 只点击并识别了未锁定的第 2 列
    assert window_actions.click_calls == [(200, 200)]
    assert sum(window_actions.wait_calls) == pytest.approx(0.432)
    assert all(0 < seconds <= 0.1 + 1e-9 for seconds in window_actions.wait_calls)
    assert len(recognized) == 1
    # 跳过的格子不参与重复判定
    assert result is False


def test_skip_marked_draggable_detects_once_per_page_and_after_overscroll(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """自动翻页时每页检测一次；过冲微调后内容位置改变，必须重新检测。"""
    setting = UserSetting(
        auto_page_flip=True,
        skip_locked_essence=True,
        skip_deprecated_essence=True,
    )
    setting.fix_page_flip_overscroll = True
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    monkeypatch.setattr(engine, "_scan_current_page", MagicMock())
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=True))
    monkeypatch.setattr(engine, "_correct_overscroll", MagicMock())
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    detector = mock_scanner_context.skip_marker_detector
    # 第 1 页 1 次 + 第 2 页 1 次 + 过冲微调后重测 1 次 + 第 3 页（末页）1 次
    assert detector.find_marked_cells.call_count == 4


def test_recognize_essence_emits_debug_payload(mock_scanner_context, mock_profile):
    """启用调试回调时会带出属性/稀有度/按钮分数与区域，且不增加截图次数。"""
    from endfield_essence_recognizer.core.scanner.engine import recognize_essence

    mock_profile.RARITY_ROI = Region(Point(1468, 78), Point(1472, 82))
    image_source = MagicMock()
    image_source.screenshot.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
    image_source.get_client_size.return_value = mock_profile.RESOLUTION

    calls = []

    def emit(kind, data, frame):
        calls.append((kind, data, frame))

    def fake_recognize_levels(image, profile, debug_out=None):
        if debug_out is not None:
            debug_out.append(
                {
                    "slot": 0,
                    "level": 1,
                    "active_count": 1,
                    "row_max": 253.3,
                    "threshold": 202.6,
                    "points": [
                        {
                            "index": 0,
                            "nominal": {"x": 2143, "y": 399},
                            "sampled": {"x": 2143, "y": 401},
                            "brightness": 253.3,
                            "active": True,
                            "counted": True,
                        }
                    ],
                }
            )
        return [1, 2, 3]

    mock_scanner_context.attr_level_recognizer.recognize_levels.side_effect = (
        fake_recognize_levels
    )

    result = recognize_essence(
        image_source,
        mock_scanner_context,
        mock_profile,
        debug_emit=emit,
    )

    assert len(calls) == 1
    kind, payload, frame = calls[0]
    assert kind == "recognition"
    assert frame.shape == (1080, 1920, 3)
    assert payload["essence"] == result
    assert [attr["stat_id"] for attr in payload["attributes"]] == ["atk"] * 3
    assert payload["attributes"][0]["roi"] == {
        "x0": 1508,
        "y0": 358,
        "x1": 1700,
        "y1": 390,
    }
    assert payload["attributes"][0]["score"] == 0.9
    assert payload["attributes"][0]["level"] == 1
    assert payload["level_detection"]["rows"][0]["slot"] == 0
    assert payload["level_detection"]["rows"][0]["points"][0] == {
        "index": 0,
        "nominal": {"x": 2143, "y": 399},
        "sampled": {"x": 2143, "y": 401},
        "brightness": 253.3,
        "active": True,
        "counted": True,
    }
    assert payload["rarity_result"]["label"] == "other"
    assert payload["rarity_result"]["score"] == 0.9
    assert payload["rarity_result"]["roi"] == {
        "x0": 1468,
        "y0": 78,
        "x1": 1472,
        "y1": 82,
    }
    assert payload["lock_result"]["label"] == "未锁定"
    assert payload["abandon_result"]["label"] == "未弃用"
    assert image_source.screenshot.call_count == 1


def test_draggable_engine_emits_debug_events(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """自动翻页时，调试接收器能看到页面、翻页与末页跳过行事件。"""

    class Sink:
        def __init__(self):
            self.events = []

        def emit(self, kind, data=None, frame=None):
            self.events.append((kind, data or {}, frame))

    setting = UserSetting(
        auto_page_flip=True,
        fix_grid_row_offset_after_page_flip=False,
    )
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = Sink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    monkeypatch.setattr(engine, "_scan_current_page", MagicMock())
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    kinds = [kind for kind, _data, _frame in sink.events]
    assert kinds[0] == "scan_start"
    assert kinds[-1] == "scan_end"
    assert kinds.count("page_start") == 3
    assert kinds.count("scroll_start") == 2
    assert kinds.count("scroll_after") == 2
    assert kinds.count("row_alignment") == 1
    assert kinds.count("first_row_check") == 1
    assert kinds.count("last_page_skip_rows") == 1

    page_starts = [data for kind, data, _frame in sink.events if kind == "page_start"]
    assert [data["page"] for data in page_starts] == [1, 2, 3]
    assert [data["is_last_page"] for data in page_starts] == [False, False, True]
    for kind, _data, frame in sink.events:
        if kind == "page_start":
            assert frame is not None
            assert frame.shape == (1080, 1920, 3)

    scroll_after = [
        data for kind, data, _frame in sink.events if kind == "scroll_after"
    ]
    assert [data["page"] for data in scroll_after] == [2, 3]
    assert [data["is_last_page"] for data in scroll_after] == [False, True]
    assert all(
        data["reason"] == "disabled_by_setting"
        for kind, data, _frame in sink.events
        if kind == "row_alignment"
    )


def test_progressive_drag_captures_frame_before_extra_scroll(
    mock_scanner_context, mock_profile
):
    """额外滚动前要留下中间帧，供区分原始拖动与额外拖动各造成了多少位移。"""

    class Sink:
        def __init__(self):
            self.events = []

        def emit(self, kind, data=None, frame=None):
            self.events.append((kind, data or {}, frame))

    class FakeWindowActions:
        def __init__(self):
            self.calls = 0

        def progressive_drag(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return 153, True
            return kwargs.get("max_drag", 0), False

        def wait(self, _seconds):
            pass

    sink = Sink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(1920, 1080),
        window_actions=FakeWindowActions(),
        user_setting_manager=MagicMock(),
        profile=mock_profile,
        debug_sink=sink,
    )

    distance, is_last_page = engine._progressive_drag(
        Point(750, 870),
        Point(750, 50),
        None,
        threading.Event(),
        step=50,
        max_drag=820,
        row_height=155,
        page=5,
    )

    # 原始拖动 153px + 触底额外拖动两行（2 × 155 = 310px）。
    assert distance == 463
    assert is_last_page is True
    assert engine._last_scroll_extra_drag == 310
    extra = [
        (kind, data, frame)
        for kind, data, frame in sink.events
        if kind == "scroll_extra_row"
    ]
    assert len(extra) == 1
    _kind, data, frame = extra[0]
    assert data["page"] == 5
    assert data["raw_distance"] == 153
    assert data["extra_drag"] == 310
    assert frame is not None
    assert frame.shape == (1080, 1920, 3)
    assert engine._last_scroll_pre_extra_frame is frame

    kinds = [kind for kind, _data, _frame in sink.events]
    assert kinds.index("scroll_extra_row") < kinds.index("scroll_end")


def test_progressive_drag_captures_pre_extra_frame_without_debug_sink(
    mock_scanner_context, mock_profile
):
    """正式扫描没有调试接收器时，也要保留额外滚动前的帧供额外段实测。"""

    class FakeWindowActions:
        def __init__(self):
            self.calls = 0

        def progressive_drag(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return 153, True
            return kwargs.get("max_drag", 0), False

        def wait(self, _seconds):
            pass

    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(1920, 1080),
        window_actions=FakeWindowActions(),
        user_setting_manager=MagicMock(),
        profile=mock_profile,
    )

    distance, is_last_page = engine._progressive_drag(
        Point(750, 870),
        Point(750, 50),
        None,
        threading.Event(),
        step=50,
        max_drag=820,
        row_height=155,
        page=5,
    )

    assert distance == 463
    assert is_last_page is True
    assert engine._last_scroll_pre_extra_frame is not None
    assert engine._last_scroll_pre_extra_frame.shape == (1080, 1920, 3)
    assert engine._last_scroll_tail_measurement is None


def _make_dark_band_frame(
    icon_y_list: list[int],
    icon_x_list: list[int],
    *,
    offset: int,
    width: int = 1920,
    height: int = 1080,
) -> np.ndarray:
    """生成带卡片亮背景与偏移暗带的整帧，用于网格校准整链路测试。"""
    expected_gaps = [
        (icon_y_list[index] + icon_y_list[index + 1]) / 2.0
        for index in range(len(icon_y_list) - 1)
    ]
    actual_gaps = [int(round(gap + offset)) for gap in expected_gaps]
    return _make_screenshot_with_gaps(width, height, actual_gaps)


class _EventSink:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object], object | None]] = []

    def emit(self, kind: str, data=None, frame=None) -> None:
        self.events.append((kind, data or {}, frame))


def test_grid_calibration_applies_effective_grid_to_base_scan(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """首屏暗带偏移 +20px 时，单页扫描的点击与搜索窗都应按有效网格执行。"""
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300, 400]
    image_source = GapDetectImageSource(
        _make_dark_band_frame([200, 300, 400], [100], offset=20)
    )
    window_actions = MockWindowActions()
    sink = _EventSink()
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    engine.execute(threading.Event())

    assert window_actions.click_calls == [(100, 220), (100, 320), (100, 420)]
    calibration = next(
        data for kind, data, _frame in sink.events if kind == "grid_calibration"
    )
    assert calibration["offset"] == 20
    assert calibration["raw_offset"] == 20
    assert calibration["source"] == "dark_bands"
    assert calibration["reason"] == "applied"
    assert calibration["trigger"] == "page_start"
    page_start = next(
        data for kind, data, _frame in sink.events if kind == "page_start"
    )
    assert page_start["grid_row_offset"] == 20
    assert page_start["single_page"] is True


def test_grid_calibration_falls_back_when_offset_out_of_range(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """超过 ±50% 行高的暗带偏移不可信，应回退配置网格并保留原始值供排查。"""
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300, 400]
    image_source = GapDetectImageSource(
        _make_dark_band_frame([200, 300, 400], [100], offset=80)
    )
    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    calibration = engine._calibrate_page_grid(
        1,
        [100],
        [200, 300, 400],
        enabled=True,
        trigger="page_start",
    )

    assert calibration.offset == 0
    assert calibration.raw_offset == 80
    assert calibration.source == "config_fallback"
    assert calibration.reason == "offset_out_of_range"
    assert calibration.max_offset == 50
    assert engine._page_grid_offsets == {1: 0}
    event = next(
        data for kind, data, _frame in sink.events if kind == "grid_calibration"
    )
    assert event["offset"] == 0
    assert event["raw_offset"] == 80
    assert event["source"] == "config_fallback"
    assert event["reason"] == "offset_out_of_range"


@pytest.mark.parametrize(
    ("previous_offset", "displacement", "row_height", "expected"),
    [
        (18, 256, 155, 72),
        (4, 256, 155, 58),
        (51, 308, 155, 53),
        # 1920×1080 的 171357：第 1 页 +54、真正触底约 447 → 触底页 +72；
        # 只补一行时实测 410 → +109（末行 y≈930，比触底低 36px）。
        (54, 447, 155, 72),
        (54, 410, 155, 109),
        (18, 200, 155, 128),
        (18, 236, 155, 92),
        (18, 310, 155, 18),
        (18, 0, 155, 18),
        (18, 256, 0, 18),
    ],
)
def test_expected_grid_offset_after_scroll_keeps_row_alignment(
    previous_offset, displacement, row_height, expected
):
    """由上一页偏移与实测净位移推导的锚点应保持行索引连续，不被半行取模绕回。"""
    assert (
        scanner_engine_module._expected_grid_offset_after_scroll(
            previous_offset, displacement, row_height
        )
        == expected
    )


@pytest.mark.parametrize(
    ("previous_offset", "current_offset", "raw_drag", "tail", "expected"),
    [
        # 180029：整页翻出，原始 614 + 额外段 191 = 753（4.86 行），总位移 753。
        (16, 38, 614, 191, (562, 753)),
        # 175953：原始 665 + 额外段 176 = 790（5.10 行），总位移 790。
        (52, 37, 665, 176, (614, 790)),
        # 171357（旧单行额外滚动）：原始 358 + 额外段 103 = 411，总位移 411。
        (54, 108, 358, 103, (308, 411)),
        # 161221：原始 205 + 额外段 103 = 308，但内容只移动 256（末尾对齐）。
        (18, 72, 205, 103, (153, 256)),
        # 原始拖动几乎没推动内容（142414 型）：原始段 0，额外段 101。
        (6, 60, 153, 101, (0, 101)),
    ],
)
def test_estimate_displacement_from_tail_reconstructs_total_displacement(
    previous_offset, current_offset, raw_drag, tail, expected
):
    """整帧无重叠时，用页偏移同余关系与额外段实测拼出原始段和总位移。"""
    assert (
        scanner_engine_module._estimate_displacement_from_tail(
            previous_offset, current_offset, raw_drag, tail, 155
        )
        == expected
    )


def test_estimate_displacement_from_tail_rejects_invalid_inputs():
    """行高非法或同余解为负时不应编造位移，调用方应继续走纯指令回退。"""
    assert (
        scanner_engine_module._estimate_displacement_from_tail(16, 38, 614, 191, 0)
        is None
    )
    assert (
        scanner_engine_module._estimate_displacement_from_tail(16, 38, 0, 191, 155)
        is None
    )


def test_grid_calibration_accepts_offset_above_old_45_percent_cap(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """欠滚动到 47% 行高（73/155px）仍属正常相位，不应被旧 45% 上限拒绝。"""
    icon_y_list = [200, 355, 510, 665, 820]
    image_source = GapDetectImageSource(
        _make_dark_band_frame(icon_y_list, [100], offset=73)
    )
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    calibration = engine._calibrate_page_grid(
        2,
        [100],
        icon_y_list,
        enabled=True,
        trigger="page_start",
    )

    assert calibration.raw_offset is not None
    assert abs(calibration.raw_offset - 73) <= 1
    assert abs(calibration.offset - 73) <= 1
    assert calibration.offset > 70
    assert calibration.expected_offset is None
    assert calibration.source == "dark_bands"
    assert calibration.reason == "applied"
    assert calibration.max_offset == 78


def test_grid_calibration_aligns_wrapped_dark_band_to_measured_anchor(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """实测锚点 128px 时，暗带同余结果 -27px 应对齐到 128px 而不是保留负值。"""
    icon_y_list = [200, 355, 510, 665, 820]
    image_source = GapDetectImageSource(
        _make_dark_band_frame(icon_y_list, [100], offset=-27)
    )
    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    calibration = engine._calibrate_page_grid(
        2,
        [100],
        icon_y_list,
        enabled=True,
        trigger="page_start",
        expected_offset=128,
    )

    assert calibration.raw_offset is not None
    assert calibration.raw_offset < 0
    assert calibration.raw_aligned_offset is not None
    assert abs(calibration.offset - 128) <= 2
    assert calibration.offset > calibration.max_offset
    assert calibration.expected_offset == 128
    assert calibration.source == "measured_shift"
    assert calibration.reason == "applied"
    event = next(
        data for kind, data, _frame in sink.events if kind == "grid_calibration"
    )
    assert event["expected_offset"] == 128
    assert event["raw_aligned_offset"] == calibration.raw_aligned_offset
    assert event["source"] == "measured_shift"


def test_grid_calibration_uses_measured_anchor_when_dark_bands_unavailable(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """暗带检测失败时，末页仍用实测锚点定位网格并记录原因。"""
    icon_y_list = [200, 355, 510, 665, 820]
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    monkeypatch.setattr(engine, "_detect_grid_row_offset", MagicMock(return_value=None))

    calibration = engine._calibrate_page_grid(
        2,
        [100],
        icon_y_list,
        enabled=True,
        trigger="page_start",
        expected_offset=72,
    )

    assert calibration.offset == 72
    assert calibration.raw_offset is None
    assert calibration.raw_aligned_offset is None
    assert calibration.expected_offset == 72
    assert calibration.source == "measured_shift"
    assert calibration.reason == "dark_bands_unavailable"


def test_grid_calibration_disabled_skips_dark_band_detection(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """关闭行对齐开关时不应截图检测暗带，直接使用配置网格。"""
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 300, 400]
    image_source = MagicMock()
    image_source.get_client_size.return_value = (1920, 1080)
    sink = _EventSink()
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=image_source,
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    calibration = engine._calibrate_page_grid(
        1,
        [100],
        [200, 300, 400],
        enabled=False,
        trigger="page_start",
    )

    assert calibration.offset == 0
    assert calibration.raw_offset is None
    assert calibration.source == "config"
    assert calibration.reason == "disabled_by_setting"
    image_source.screenshot.assert_not_called()
    kinds = [kind for kind, _data, _frame in sink.events]
    assert kinds == ["grid_calibration"]


def test_draggable_engine_calibrates_each_page_and_scans_effective_rows(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """每页都按暗带校准，并把有效行坐标传给首行/整页扫描。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = False
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    scan_row = MagicMock(return_value=False)
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", scan_row)
    monkeypatch.setattr(
        engine,
        "_detect_grid_row_offset",
        MagicMock(side_effect=[50, 6, 53]),
    )
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    page_starts = [data for kind, data, _frame in sink.events if kind == "page_start"]
    assert [data["grid_row_offset"] for data in page_starts] == [50, 6, 53]
    assert [data["is_last_page"] for data in page_starts] == [False, False, True]
    assert engine._page_grid_offsets == {1: 50, 2: 6, 3: 53}

    # 第 1 页整页；第 2 页先扫首行再扫剩余行；第 3 页（末页）从 start_row=2 开始。
    assert [call.kwargs["start_row_index"] for call in scan_page.call_args_list] == [
        0,
        1,
        2,
    ]
    assert [call.args[3] for call in scan_page.call_args_list] == [
        [250, 405, 560],
        [206, 361, 516],
        [253, 408, 563],
    ]
    assert scan_row.call_args.args[4] == [206, 361, 516]


def test_draggable_engine_recalibrates_after_overscroll_correction(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """过冲 3/4 行校正改变了页面位置，重检角标与重扫首行都要用新校准偏移。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = True
    mock_user_setting_manager.get_user_setting.return_value = setting

    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    scan_row = MagicMock(side_effect=[True, False])
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", scan_row)
    monkeypatch.setattr(
        engine,
        "_detect_grid_row_offset",
        MagicMock(side_effect=[50, 20, 5, 53]),
    )
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(800, False), (100, True)]),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(engine, "_correct_overscroll", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    calibrations = [
        data for kind, data, _frame in sink.events if kind == "grid_calibration"
    ]
    assert [data["offset"] for data in calibrations] == [50, 20, 5, 53]
    assert [data["trigger"] for data in calibrations] == [
        "page_start",
        "page_start",
        "overscroll_correction",
        "page_start",
    ]
    recheck = next(
        data for kind, data, _frame in sink.events if kind == "skip_markers_recheck"
    )
    assert recheck["grid_row_offset"] == 5
    # 第 2 页校正前首行用 +20，校正后重扫首行用 +5；随后剩余行也用 +5。
    assert [call.args[4] for call in scan_row.call_args_list] == [
        [220, 375, 530],
        [205, 360, 515],
    ]
    page2_remaining = scan_page.call_args_list[1]
    assert page2_remaining.kwargs["start_row_index"] == 1
    assert page2_remaining.args[3] == [205, 360, 515]


def _occupancy_stub(
    occupied: set[tuple[int, int]],
    *,
    end_of_list: bool,
    available: bool = True,
):
    """构造只含引擎所需字段的占位结果，用于隔离页面循环逻辑。"""
    from endfield_essence_recognizer.core.scanner.page_occupancy import PageOccupancy

    return PageOccupancy(
        available=available,
        end_of_list=end_of_list,
        cells=[],
        occupied_cells=frozenset(occupied),
        content_rows=1 if end_of_list else 5,
        first_empty=(0, 2) if end_of_list else None,
        reason="ok" if available else "no_cards_detected",
        warnings=[],
    )


def test_inspect_page_occupancy_detects_trailing_empty_and_emits_event(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """整页占用检测应找出末尾空位，并把单元格与采样窗口写入调试事件。"""
    icon_x_list = [100, 300, 500]
    icon_y_list = [207, 407]
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    for col in range(2):
        center_x = icon_x_list[col]
        center_y = icon_y_list[0]
        frame[center_y - 80 : center_y + 80, center_x - 80 : center_x + 80] = 240

    class _FrameSource:
        def get_client_size(self):
            return 1920, 1080

        def screenshot(self, relative_region=None):
            if relative_region is None:
                return frame.copy()
            return frame[
                relative_region.y0 : relative_region.y1,
                relative_region.x0 : relative_region.x1,
            ].copy()

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=_FrameSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )

    occupancy = engine._inspect_page_occupancy(
        1,
        icon_x_list,
        icon_y_list,
        row_height=200,
        grid_row_offset=7,
    )

    assert occupancy.available is True
    assert occupancy.end_of_list is True
    assert occupancy.occupied_cells == frozenset({(0, 0), (0, 1)})
    assert occupancy.content_rows == 1
    assert occupancy.first_empty == (0, 2)

    event = next(data for kind, data, _frame in sink.events if kind == "page_occupancy")
    assert event["page"] == 1
    assert event["trigger"] == "page_start"
    assert event["grid_row_offset"] == 7
    assert event["available"] is True
    assert event["end_of_list"] is True
    assert event["first_empty"] == [0, 2]
    assert event["occupied_count"] == 2
    assert event["content_rows"] == 1
    assert [cell["state"] for cell in event["cells"][:4]] == [
        "occupied",
        "occupied",
        "empty",
        "empty",
    ]
    first_frame = next(
        frame for kind, _data, frame in sink.events if kind == "page_occupancy"
    )
    assert first_frame is not None
    assert first_frame.shape == (1080, 1920, 3)


def test_base_engine_skips_cells_outside_occupied_prefix(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """单页扫描只点击占用前缀；末尾空位不点击、不识别。"""
    mock_profile.essence_icon_x_list = [100, 200, 300]
    mock_profile.essence_icon_y_list = [200, 355, 510]
    engine = ScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    monkeypatch.setattr(
        engine,
        "_inspect_page_occupancy",
        MagicMock(return_value=_occupancy_stub({(0, 0), (0, 1)}, end_of_list=True)),
    )
    recognized: list[int] = []

    def fake_recognize_essence(image_source, ctx, profile):
        recognized.append(len(recognized))
        return EssenceData(
            stats=[None, None, None],
            stat_types=[None, None, None],
            levels=[None, None, None],
            rarity=RarityLabel.OTHER,
            abandon_label=AbandonStatusLabel.NOT_ABANDONED,
            lock_label=LockStatusLabel.NOT_LOCKED,
        )

    monkeypatch.setattr(
        scanner_engine_module, "recognize_essence", fake_recognize_essence
    )

    engine.execute(threading.Event())

    assert engine._window_actions.click_calls == [(100, 200), (200, 200)]
    assert len(recognized) == 2


def test_draggable_engine_stops_after_occupancy_end_of_list(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """检测到末尾空位时本页即列表末尾，不再执行翻页拖动。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100, 200, 300]
    mock_profile.essence_icon_y_list = [200, 355, 510]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(
        engine,
        "_inspect_page_occupancy",
        MagicMock(return_value=_occupancy_stub({(0, 0), (0, 1)}, end_of_list=True)),
    )
    progressive_drag = MagicMock()
    monkeypatch.setattr(engine, "_progressive_drag", progressive_drag)

    engine.execute(threading.Event())

    progressive_drag.assert_not_called()
    page_start = next(
        data for kind, data, _frame in sink.events if kind == "page_start"
    )
    assert page_start["is_last_page"] is True
    assert page_start["end_of_list"] is True
    assert page_start["occupied_count"] == 2
    assert scan_page.call_args.kwargs["occupied_cells"] == frozenset({(0, 0), (0, 1)})


def test_scan_current_page_skips_empty_tail_cells(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """传入占用前缀后，整页扫描在首个非占用格处停止本行与后续行。"""
    mock_profile.essence_icon_x_list = [100, 200, 300]
    mock_profile.essence_icon_y_list = [200, 355]
    window_actions = MockWindowActions()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )
    engine._scanned_essence_hashes = set()
    engine._skipped_marker_counts = Counter()
    engine._cleanup_active = False
    engine._cleanup_page_index = 1
    engine._total_essence_count = 0
    engine._quality_rarity_counts = Counter()
    from endfield_essence_recognizer.core.scanner.claimer import ClaimContext

    engine._claim_context = ClaimContext(
        [],
        mock_user_setting_manager.get_user_setting(),
        mock_scanner_context.static_game_data,
    )

    def fake_recognize_essence(image_source, ctx, profile):
        return EssenceData(
            stats=[None, None, None],
            stat_types=[None, None, None],
            levels=[None, None, None],
            rarity=RarityLabel.OTHER,
            abandon_label=AbandonStatusLabel.NOT_ABANDONED,
            lock_label=LockStatusLabel.NOT_LOCKED,
        )

    monkeypatch.setattr(
        scanner_engine_module, "recognize_essence", fake_recognize_essence
    )

    setting = UserSetting(scan_click_delay_ms_windows=876)
    engine._scan_current_page(
        threading.Event(),
        setting,
        [100, 200, 300],
        [200, 355],
        start_row_index=0,
        occupied_cells={(0, 0), (0, 1)},
    )

    assert window_actions.click_calls == [(100, 200), (200, 200)]
    assert sum(window_actions.wait_calls) == pytest.approx(1.752)
    assert all(0 < seconds <= 0.1 + 1e-9 for seconds in window_actions.wait_calls)


def test_occupancy_recomputed_after_overscroll_correction(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """过冲校正后应重新检测占用；新结果判定末尾空位时本页扫完即停。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = True
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    scan_row = MagicMock(side_effect=[True, False])
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", scan_row)
    monkeypatch.setattr(
        engine, "_detect_grid_row_offset", MagicMock(side_effect=[50, 20, 5])
    )
    occupancy_mock = MagicMock(
        side_effect=[
            _occupancy_stub({(0, 0), (0, 1)}, end_of_list=False),
            _occupancy_stub({(0, 0), (0, 1)}, end_of_list=False),
            _occupancy_stub({(0, 0), (0, 1)}, end_of_list=True),
        ]
    )
    monkeypatch.setattr(engine, "_inspect_page_occupancy", occupancy_mock)
    progressive_drag = MagicMock(return_value=(800, False))
    monkeypatch.setattr(engine, "_progressive_drag", progressive_drag)
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(engine, "_correct_overscroll", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    engine.execute(threading.Event())

    assert occupancy_mock.call_count == 3
    assert (
        occupancy_mock.call_args_list[-1].kwargs["trigger"] == "overscroll_correction"
    )
    progressive_drag.assert_called_once()
    recheck = next(
        data for kind, data, _frame in sink.events if kind == "skip_markers_recheck"
    )
    assert recheck["end_of_list"] is True
    assert recheck["occupied_count"] == 2
    page2_remaining = scan_page.call_args_list[1]
    assert page2_remaining.kwargs["occupied_cells"] == frozenset({(0, 0), (0, 1)})


def _scroll_measurement_stub(
    *,
    valid: bool,
    displacement: int | None,
    reason: str = "ok",
):
    from endfield_essence_recognizer.core.scanner.scroll_measurement import (
        ScrollDisplacement,
    )

    return ScrollDisplacement(
        valid=valid,
        displacement=displacement,
        reason=reason,
        support=19 if valid else 1,
        peak_score=0.999 if valid else 0.5,
        total_score=18.9 if valid else 0.5,
        candidate_count=19 if valid else 1,
        expected_min=90,
        expected_max=399,
        clusters=[],
    )


def test_calculate_skip_rows_prefers_measured_displacement(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """有实测位移时按 ceil(实测/行高) 计算且不减 1；回退路径夹到 [0, total_rows]。"""
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    # 实测位移：256 / 155 -> 2 行；308 / 155 -> 2 行；775 / 155 -> 5 行。
    assert engine._calculate_skip_rows(360, 155, 5, measured_displacement=256) == 3
    assert engine._calculate_skip_rows(360, 155, 5, measured_displacement=308) == 3
    assert engine._calculate_skip_rows(975, 155, 5, measured_displacement=775) == 0

    # 回退路径：触发停止步已计入指令距离；375 指令 -> ceil(375/155)-1=2 -> skip 3。
    assert engine._calculate_skip_rows(360, 155, 5) == 3
    # 整页拖动到边界时滚动行数超过总行数，必须夹住，不能返回负跳过行数。
    assert engine._calculate_skip_rows(975, 155, 5) == 0
    assert engine._calculate_skip_rows(0, 155, 5) == 0


def test_calculate_skip_rows_fallback_deducts_extra_drag(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """回退口径知道额外滚动距离时，按额外滚动之前的原始拖动距离估算滚动行数。"""
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    # 总指令 668 = 原始 358 + 额外 310；原始 358 / 155 -> 3 行，跳过 2 行。
    assert engine._calculate_skip_rows(668, 155, 5, extra_drag=310) == 2
    # 旧式单行额外滚动（155）同样只按原始 358 估算。
    assert engine._calculate_skip_rows(513, 155, 5, extra_drag=155) == 2
    # 原始 665 / 155 -> 5 行，夹住后跳过 0 行。
    assert engine._calculate_skip_rows(975, 155, 5, extra_drag=310) == 0
    # 未提供额外滚动距离时保留旧口径：ceil(668/155)-1=4，跳过 1 行。
    assert engine._calculate_skip_rows(668, 155, 5) == 1


def test_last_page_skip_rows_uses_measured_displacement(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """末页跳行应使用翻页前后帧实测位移，并在事件中记录测量细节。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(820, False), (360, True)]),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )
    measure_mock = MagicMock(
        return_value=_scroll_measurement_stub(valid=True, displacement=256)
    )
    monkeypatch.setattr(engine, "_measure_scroll_displacement", measure_mock)

    engine.execute(threading.Event())

    # 只有真正到达末页的那次翻页需要测量；预期区间由指令距离 360 / 行高 155 推导。
    assert measure_mock.call_count == 1
    assert measure_mock.call_args.kwargs == {}
    call = measure_mock.call_args.args
    assert call[1].shape == (1080, 1920, 3)
    assert call[2] == [100]
    assert call[3] == [200, 355, 510, 665, 820]
    assert call[4] == 155
    assert call[5] == 360
    assert measure_mock.call_args.kwargs == {}

    scroll_after = [
        data for kind, data, _frame in sink.events if kind == "scroll_after"
    ]
    assert [data["measured_displacement"] for data in scroll_after] == [None, 256]
    assert scroll_after[0]["measurement"] is None
    assert scroll_after[1]["measurement"]["valid"] is True
    assert scroll_after[1]["measurement"]["displacement"] == 256

    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["page"] == 3
    assert skip_event["measured_displacement"] == 256
    assert skip_event["scrolled_rows"] == 2
    assert skip_event["skip_rows"] == 3
    assert skip_event["start_row"] == 3
    assert skip_event["calculation"] == "measured"
    assert skip_event["fallback"] is False
    assert skip_event["fallback_reason"] is None
    assert skip_event["measurement_conflict"] is False
    assert skip_event["measurement"]["displacement"] == 256
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 3


def test_last_page_skip_rows_uses_tail_measurement_when_pages_do_not_overlap(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """整页翻出导致整帧实测失败时，用额外段实测拼出 753px，末页应从第 1 行开始扫。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine, "_detect_grid_row_offset", MagicMock(side_effect=[16, 38])
    )
    monkeypatch.setattr(
        engine,
        "_inspect_page_occupancy",
        MagicMock(
            side_effect=[
                _occupancy_stub(set(), end_of_list=False),
                _occupancy_stub({(row, 0) for row in range(5)}, end_of_list=True),
            ]
        ),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    pre_extra_frame = np.full((1080, 1920, 3), 7, dtype=np.uint8)

    def _fake_progressive_drag(*_args, **_kwargs):
        engine._last_scroll_pre_extra_frame = pre_extra_frame
        engine._last_scroll_extra_drag = 310
        return 924, True

    monkeypatch.setattr(engine, "_progressive_drag", _fake_progressive_drag)
    measure_mock = MagicMock(
        side_effect=[
            _scroll_measurement_stub(
                valid=False, displacement=None, reason="low_confidence"
            ),
            _scroll_measurement_stub(valid=True, displacement=191),
        ]
    )
    monkeypatch.setattr(engine, "_measure_scroll_displacement", measure_mock)

    engine.execute(threading.Event())

    # 第一次是翻页前后整帧配准（无重叠，失败）；第二次是额外滚动段配准（成功）。
    assert measure_mock.call_count == 2
    full_call = measure_mock.call_args_list[0].args
    tail_call = measure_mock.call_args_list[1].args
    assert full_call[5] == 924
    assert tail_call[0] is pre_extra_frame
    assert tail_call[5] == 310

    scroll_after = [
        data for kind, data, _frame in sink.events if kind == "scroll_after"
    ]
    assert scroll_after[-1]["measured_displacement"] is None
    assert scroll_after[-1]["tail_measurement"]["valid"] is True
    assert scroll_after[-1]["tail_measurement"]["displacement"] == 191

    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["extra_drag"] == 310
    assert skip_event["raw_drag"] == 614
    assert skip_event["measured_displacement"] == 753
    assert skip_event["scrolled_rows"] == 5
    assert skip_event["skip_rows"] == 0
    assert skip_event["start_row"] == 0
    assert skip_event["calculation"] == "measured_tail"
    assert skip_event["fallback"] is False
    assert skip_event["fallback_reason"] == "low_confidence"
    assert skip_event["measurement_conflict"] is False
    assert skip_event["tail_measurement"]["displacement"] == 191
    assert skip_event["tail_estimate"] == {
        "previous_offset": 16,
        "current_offset": 38,
        "raw_drag": 614,
        "pre_extra_displacement": 562,
        "tail_displacement": 191,
        "total_displacement": 753,
    }
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 0


def test_last_page_skip_rows_prefers_tail_when_full_measurement_hits_row_alias(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """整帧误匹配到差 3 行的行周期伪位移 276px 时，用额外段补测 742px 从第 1 行扫。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine, "_detect_grid_row_offset", MagicMock(side_effect=[4, 37])
    )
    monkeypatch.setattr(
        engine,
        "_inspect_page_occupancy",
        MagicMock(
            side_effect=[
                _occupancy_stub(set(), end_of_list=False),
                _occupancy_stub({(row, 0) for row in range(5)}, end_of_list=True),
            ]
        ),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    pre_extra_frame = np.full((1080, 1920, 3), 7, dtype=np.uint8)

    def _fake_progressive_drag(*_args, **_kwargs):
        engine._last_scroll_pre_extra_frame = pre_extra_frame
        engine._last_scroll_extra_drag = 310
        return 924, True

    monkeypatch.setattr(engine, "_progressive_drag", _fake_progressive_drag)
    measure_mock = MagicMock(
        side_effect=[
            _scroll_measurement_stub(valid=True, displacement=276),
            _scroll_measurement_stub(valid=True, displacement=178),
        ]
    )
    monkeypatch.setattr(engine, "_measure_scroll_displacement", measure_mock)

    engine.execute(threading.Event())

    # 整帧实测与额外段实测都会执行；即使整帧有效也要用补测校验行数。
    assert measure_mock.call_count == 2
    assert measure_mock.call_args_list[0].args[5] == 924
    assert measure_mock.call_args_list[1].args[0] is pre_extra_frame
    assert measure_mock.call_args_list[1].args[5] == 310

    scroll_after = [
        data for kind, data, _frame in sink.events if kind == "scroll_after"
    ]
    assert scroll_after[-1]["measured_displacement"] == 276
    assert scroll_after[-1]["tail_measurement"]["valid"] is True
    assert scroll_after[-1]["tail_measurement"]["displacement"] == 178

    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["actual_drag"] == 924
    assert skip_event["extra_drag"] == 310
    assert skip_event["raw_drag"] == 614
    assert skip_event["measurement"]["valid"] is True
    assert skip_event["measurement"]["displacement"] == 276
    assert skip_event["measurement_conflict"] is True
    assert skip_event["measured_displacement"] == 742
    assert skip_event["scrolled_rows"] == 5
    assert skip_event["skip_rows"] == 0
    assert skip_event["start_row"] == 0
    assert skip_event["calculation"] == "measured_tail"
    assert skip_event["fallback"] is False
    assert skip_event["fallback_reason"] is None
    assert skip_event["tail_measurement"]["displacement"] == 178
    assert skip_event["tail_estimate"] == {
        "previous_offset": 4,
        "current_offset": 37,
        "raw_drag": 614,
        "pre_extra_displacement": 564,
        "tail_displacement": 178,
        "total_displacement": 742,
    }
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 0


def test_last_page_skip_rows_keeps_full_measurement_when_tail_agrees(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """整帧 410px 与额外段补测 411px 只差 1px 且同为 3 行时，仍采用整帧实测。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine, "_detect_grid_row_offset", MagicMock(side_effect=[54, 108])
    )
    monkeypatch.setattr(
        engine,
        "_inspect_page_occupancy",
        MagicMock(
            side_effect=[
                _occupancy_stub(set(), end_of_list=False),
                _occupancy_stub({(row, 0) for row in range(5)}, end_of_list=True),
            ]
        ),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    pre_extra_frame = np.full((1080, 1920, 3), 7, dtype=np.uint8)

    def _fake_progressive_drag(*_args, **_kwargs):
        engine._last_scroll_pre_extra_frame = pre_extra_frame
        engine._last_scroll_extra_drag = 155
        return 513, True

    monkeypatch.setattr(engine, "_progressive_drag", _fake_progressive_drag)
    measure_mock = MagicMock(
        side_effect=[
            _scroll_measurement_stub(valid=True, displacement=410),
            _scroll_measurement_stub(valid=True, displacement=103),
        ]
    )
    monkeypatch.setattr(engine, "_measure_scroll_displacement", measure_mock)

    engine.execute(threading.Event())

    assert measure_mock.call_count == 2
    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["raw_drag"] == 358
    assert skip_event["measurement_conflict"] is False
    assert skip_event["measured_displacement"] == 410
    assert skip_event["scrolled_rows"] == 3
    assert skip_event["skip_rows"] == 2
    assert skip_event["start_row"] == 2
    assert skip_event["calculation"] == "measured"
    assert skip_event["fallback"] is False
    assert skip_event["fallback_reason"] is None
    assert skip_event["tail_measurement"]["displacement"] == 103
    assert skip_event["tail_estimate"] is None
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 2


def test_last_page_skip_rows_falls_back_when_tail_measurement_invalid(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """整帧与额外段都测不到位移时，仍按原始拖动指令回退并记录测量原因。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine, "_detect_grid_row_offset", MagicMock(side_effect=[16, 38])
    )
    monkeypatch.setattr(
        engine,
        "_inspect_page_occupancy",
        MagicMock(
            side_effect=[
                _occupancy_stub(set(), end_of_list=False),
                _occupancy_stub({(row, 0) for row in range(5)}, end_of_list=True),
            ]
        ),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )

    def _fake_progressive_drag(*_args, **_kwargs):
        engine._last_scroll_pre_extra_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        engine._last_scroll_extra_drag = 310
        return 924, True

    monkeypatch.setattr(engine, "_progressive_drag", _fake_progressive_drag)
    monkeypatch.setattr(
        engine,
        "_measure_scroll_displacement",
        MagicMock(
            return_value=_scroll_measurement_stub(
                valid=False, displacement=None, reason="low_confidence"
            )
        ),
    )

    engine.execute(threading.Event())

    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["measured_displacement"] is None
    assert skip_event["scrolled_rows"] == 4
    assert skip_event["skip_rows"] == 1
    assert skip_event["start_row"] == 1
    assert skip_event["calculation"] == "command_fallback"
    assert skip_event["fallback"] is True
    assert skip_event["fallback_reason"] == "low_confidence"
    assert skip_event["measurement_conflict"] is False
    assert skip_event["tail_measurement"]["valid"] is False
    assert skip_event["tail_estimate"] is None
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 1


def test_last_page_under_scroll_anchors_grid_to_measured_displacement(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """末页欠滚动（实测 256 / 整页 310）时，用实测锚点把有效网格放到 73px 并识别末尾空位。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = True
    setting.fix_page_flip_overscroll = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine, "_detect_grid_row_offset", MagicMock(side_effect=[18, 73])
    )
    page2_occupied = {(row, col) for row in range(4) for col in range(13)} | {
        (4, col) for col in range(7)
    }
    inspect_occupancy = MagicMock(
        side_effect=[
            _occupancy_stub(set(), end_of_list=False),
            _occupancy_stub(page2_occupied, end_of_list=True),
        ]
    )
    monkeypatch.setattr(engine, "_inspect_page_occupancy", inspect_occupancy)
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(return_value=(360, True)),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )
    monkeypatch.setattr(
        engine,
        "_measure_scroll_displacement",
        MagicMock(return_value=_scroll_measurement_stub(valid=True, displacement=256)),
    )

    engine.execute(threading.Event())

    calibrations = [
        data for kind, data, _frame in sink.events if kind == "grid_calibration"
    ]
    assert [data["offset"] for data in calibrations] == [18, 73]
    assert [data["raw_offset"] for data in calibrations] == [18, 73]
    assert [data["expected_offset"] for data in calibrations] == [None, 72]
    assert [data["source"] for data in calibrations] == [
        "dark_bands",
        "measured_shift",
    ]
    assert [data["reason"] for data in calibrations] == ["applied", "applied"]
    assert engine._page_grid_offsets == {1: 18, 2: 73}

    page_starts = [data for kind, data, _frame in sink.events if kind == "page_start"]
    assert [data["grid_row_offset"] for data in page_starts] == [18, 73]
    assert [data["is_last_page"] for data in page_starts] == [False, True]
    assert [data["end_of_list"] for data in page_starts] == [False, True]
    assert [data["occupied_count"] for data in page_starts] == [0, 59]

    # 占用检测与点击都使用校准后的有效行：第 1 页 +18，末页 +73。
    assert inspect_occupancy.call_args_list[1].args[2] == [273, 428, 583, 738, 893]
    assert scan_page.call_count == 2
    assert scan_page.call_args_list[0].kwargs["start_row_index"] == 0
    assert scan_page.call_args_list[0].args[3] == [218, 373, 528, 683, 838]
    last_call = scan_page.call_args_list[1]
    assert last_call.kwargs["start_row_index"] == 3
    assert last_call.args[3] == [273, 428, 583, 738, 893]
    assert last_call.kwargs["occupied_cells"] == page2_occupied


def test_last_page_skip_rows_falls_back_to_command_distance(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """实测位移无效时回退指令距离，并记录回退原因；旧 trace 逻辑仍可工作。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))
    monkeypatch.setattr(
        engine,
        "_progressive_drag",
        MagicMock(side_effect=[(820, False), (360, True)]),
    )
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )
    measure_mock = MagicMock(
        return_value=_scroll_measurement_stub(
            valid=False, displacement=None, reason="low_confidence"
        )
    )
    monkeypatch.setattr(engine, "_measure_scroll_displacement", measure_mock)

    engine.execute(threading.Event())

    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["measured_displacement"] is None
    assert skip_event["scrolled_rows"] == 2
    assert skip_event["skip_rows"] == 3
    assert skip_event["start_row"] == 3
    assert skip_event["calculation"] == "command_fallback"
    assert skip_event["fallback"] is True
    assert skip_event["fallback_reason"] == "low_confidence"
    assert skip_event["measurement"]["valid"] is False
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 3


def test_last_page_skip_rows_fallback_uses_raw_drag_when_extra_known(
    mock_scanner_context, mock_user_setting_manager, mock_profile, monkeypatch
):
    """回退路径扣除末页额外滚动：总指令 668 = 原始 358 + 额外 310，按 358 估算。"""
    setting = UserSetting(auto_page_flip=True)
    setting.fix_grid_row_offset_after_page_flip = False
    mock_user_setting_manager.get_user_setting.return_value = setting
    mock_profile.essence_icon_x_list = [100]
    mock_profile.essence_icon_y_list = [200, 355, 510, 665, 820]
    mock_profile.DRAG_START_POS = Point(100, 900)
    mock_profile.DRAG_END_POS = Point(100, 100)
    mock_profile.SCROLLBAR_CHECK_POS = None

    sink = _EventSink()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=MockImageSource(),
        window_actions=MockWindowActions(),
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
        debug_sink=sink,
    )
    monkeypatch.setattr(scanner_engine_module, "check_scene", lambda *_args: True)
    scan_page = MagicMock()
    monkeypatch.setattr(engine, "_scan_current_page", scan_page)
    monkeypatch.setattr(engine, "_scan_single_row", MagicMock(return_value=False))

    drag_calls = {"count": 0}

    def _fake_progressive_drag(*_args, **_kwargs):
        drag_calls["count"] += 1
        if drag_calls["count"] == 1:
            engine._last_scroll_extra_drag = 0
            return 820, False
        engine._last_scroll_extra_drag = 310
        return 668, True

    monkeypatch.setattr(engine, "_progressive_drag", _fake_progressive_drag)
    monkeypatch.setattr(engine, "_align_grid_rows_after_drag", MagicMock())
    monkeypatch.setattr(
        engine, "_check_scrollbar_at_bottom", MagicMock(return_value=False)
    )
    monkeypatch.setattr(
        engine,
        "_measure_scroll_displacement",
        MagicMock(
            return_value=_scroll_measurement_stub(
                valid=False, displacement=None, reason="low_confidence"
            )
        ),
    )

    engine.execute(threading.Event())

    skip_event = next(
        data for kind, data, _frame in sink.events if kind == "last_page_skip_rows"
    )
    assert skip_event["actual_drag"] == 668
    assert skip_event["extra_drag"] == 310
    assert skip_event["raw_drag"] == 358
    assert skip_event["scrolled_rows"] == 3
    assert skip_event["skip_rows"] == 2
    assert skip_event["start_row"] == 2
    assert skip_event["calculation"] == "command_fallback"
    assert scan_page.call_args_list[-1].kwargs["start_row_index"] == 2


def test_capture_settled_scroll_frame_waits_for_stability(
    mock_scanner_context, mock_user_setting_manager, mock_profile
):
    """连续抓帧直到相邻两帧稳定，避免用回弹中的瞬时位置测量。"""
    stable = np.full((100, 100, 3), 50, dtype=np.uint8)
    moving_a = np.full((100, 100, 3), 110, dtype=np.uint8)
    moving_b = np.full((100, 100, 3), 190, dtype=np.uint8)
    frames = [moving_a, moving_b, stable, stable]

    class _FrameSource:
        def __init__(self):
            self.index = 0

        def get_client_size(self):
            return 100, 100

        def screenshot(self, relative_region=None):
            frame = frames[min(self.index, len(frames) - 1)]
            self.index += 1
            return frame.copy()

    class _RecordingWindowActions(MockWindowActions):
        def __init__(self):
            super().__init__()
            self.wait_calls = 0

        def wait(self, seconds: float) -> None:
            self.wait_calls += 1

    window_actions = _RecordingWindowActions()
    engine = DraggableScannerEngine(
        ctx=mock_scanner_context,
        image_source=_FrameSource(),
        window_actions=window_actions,
        user_setting_manager=mock_user_setting_manager,
        profile=mock_profile,
    )

    settled = engine._capture_settled_scroll_frame()

    assert settled is not None
    assert settled.shape == stable.shape
    assert np.array_equal(settled, stable)
    # moving_a -> moving_b -> stable -> stable：稳定需要 3 次等待、4 次抓帧。
    assert window_actions.wait_calls == 3
