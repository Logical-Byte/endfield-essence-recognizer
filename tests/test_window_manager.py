from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from endfield_essence_recognizer.core.layout.base import Point, Region
from endfield_essence_recognizer.core.window import (
    GameWindowSpec,
    WindowContentKind,
    WindowTitleMatch,
)
from endfield_essence_recognizer.core.window.manager import WindowManager
from endfield_essence_recognizer.core.window.windows_utils import (
    BrowserViewport,
    WindowBinding,
)
from endfield_essence_recognizer.exceptions import (
    UnsupportedResolutionError,
    WindowContentNotFoundError,
    WindowNotFoundError,
)

TITLE = "Test Window"
SPEC = GameWindowSpec(title=TITLE, label="Test Window")
CLOUD_SPEC = GameWindowSpec(
    title="云·终末地",
    label="Cloud Window",
    title_match=WindowTitleMatch.CONTAINS,
    content_kind=WindowContentKind.BROWSER_VIEWPORT,
)
CLOUD_TITLE = "云·终末地 - Google Chrome"


def make_window(title: str = TITLE) -> MagicMock:
    """构造一个只包含 WindowManager 所需属性的假窗口。"""
    window = MagicMock()
    window.title = title
    window.isActive = True
    window.isMinimized = False
    window.isMaximized = False
    window.visible = True
    return window


@pytest.fixture
def window():
    return make_window()


@pytest.fixture
def bound_manager(window):
    """返回已绑定假窗口的管理器，并暴露查找函数的 mock。"""
    manager = WindowManager([SPEC])
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_supported_window",
        return_value=WindowBinding(window=window, spec=SPEC),
    ) as mock_find:
        yield manager, window, mock_find


@pytest.fixture
def bound_cloud_manager():
    """返回绑定云浏览器窗口的管理器。"""
    cloud_window = make_window(CLOUD_TITLE)
    manager = WindowManager([CLOUD_SPEC])
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_supported_window",
        return_value=WindowBinding(window=cloud_window, spec=CLOUD_SPEC),
    ) as mock_find:
        yield manager, cloud_window, mock_find


def test_window_target_exists(bound_manager):
    manager, _window, mock_find = bound_manager
    assert manager.target_exists is True
    assert manager.target_exists is True
    mock_find.assert_called_once_with([SPEC])


def test_content_kind_reports_native_window_source(bound_manager):
    """Windows 原生客户端来源报告为整个客户区。"""
    manager, _window, _mock_find = bound_manager
    assert manager.content_kind is WindowContentKind.CLIENT


def test_content_kind_reports_cloud_window_source(bound_cloud_manager):
    """云浏览器来源报告为网页视口。"""
    manager, _window, _mock_find = bound_cloud_manager
    assert manager.content_kind is WindowContentKind.BROWSER_VIEWPORT


def test_content_kind_is_none_without_bound_window():
    manager = WindowManager([SPEC])
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_supported_window",
        return_value=None,
    ):
        assert manager.content_kind is None


def test_window_lookup_retries_until_bound(window):
    manager = WindowManager([SPEC])
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_supported_window",
        side_effect=[None, WindowBinding(window=window, spec=SPEC)],
    ) as mock_find:
        assert manager.target_exists is False
        # 尚未绑定成功时可以重试；绑定成功后才会固定来源。
        assert manager.target_exists is True
        assert mock_find.call_count == 2


def test_window_target_is_active(bound_manager):
    manager, window, _mock_find = bound_manager
    window.isActive = True
    assert manager.target_is_active is True
    window.isActive = False
    assert manager.target_is_active is False


def test_window_is_not_active_no_window():
    manager = WindowManager([SPEC])
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_supported_window",
        return_value=None,
    ):
        assert manager.target_is_active is False


def test_restore(bound_manager):
    manager, window, _mock_find = bound_manager

    window.isMinimized = False
    window.isMaximized = False
    assert manager.restore() is False
    window.restore.assert_not_called()

    window.isMinimized = True
    assert manager.restore() is True
    window.restore.assert_called_once()
    window.restore.reset_mock()

    window.isMinimized = False
    window.isMaximized = True
    assert manager.restore() is True
    window.restore.assert_called_once()


def test_restore_does_not_unmaximize_cloud_window(bound_cloud_manager):
    """云浏览器窗口保持最大化，避免任务中途改变网页视口尺寸。"""
    manager, window, _mock_find = bound_cloud_manager
    window.isMinimized = False
    window.isMaximized = True

    assert manager.restore() is False
    window.restore.assert_not_called()


def test_show(bound_manager):
    manager, window, _mock_find = bound_manager

    window.visible = True
    assert manager.show() is False
    window.show.assert_not_called()

    window.visible = False
    assert manager.show() is True
    window.show.assert_called_once()


def test_activate(bound_manager):
    manager, window, _mock_find = bound_manager

    window.isActive = True
    assert manager.activate() is False
    window.activate.assert_not_called()

    window.isActive = False
    assert manager.activate() is True
    window.activate.assert_called_once()


def test_clear(bound_manager):
    manager, _window, mock_find = bound_manager

    assert manager.target_exists is True
    mock_find.assert_called_once()

    manager.clear()
    assert manager.target_exists is True
    assert mock_find.call_count == 2


def test_prepare_for_automation_resizes_cloud_viewport(bound_cloud_manager):
    manager, window, _mock_find = bound_cloud_manager
    with patch(
        "endfield_essence_recognizer.core.window.manager.prepare_browser_viewport"
    ) as mock_prepare:
        manager.prepare_for_automation()
    mock_prepare.assert_called_once_with(window, 1280, 720)


def test_prepare_for_automation_keeps_native_window(bound_manager):
    manager, _window, _mock_find = bound_manager
    with patch(
        "endfield_essence_recognizer.core.window.manager.prepare_browser_viewport"
    ) as mock_prepare:
        manager.prepare_for_automation()
    mock_prepare.assert_not_called()


def test_prepare_for_automation_reports_failure(bound_cloud_manager):
    manager, _window, _mock_find = bound_cloud_manager
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.prepare_browser_viewport",
            side_effect=UnsupportedResolutionError("无法调整"),
        ),
        pytest.raises(UnsupportedResolutionError, match="无法调整"),
    ):
        manager.prepare_for_automation()


def test_binding_does_not_switch_when_title_changes(bound_manager):
    """任务进行中窗口标题变化时直接报告不可用，不切换到其他游戏窗口。"""
    manager, window, mock_find = bound_manager

    assert manager.target_exists is True
    window.title = "Another Window"
    assert manager.target_exists is False
    mock_find.assert_called_once()

    window.title = TITLE
    assert manager.target_exists is True
    mock_find.assert_called_once()


def test_binding_does_not_switch_to_another_window(bound_manager):
    """当前窗口失效时，即使另一个匹配窗口置顶，也不重新选择来源。"""
    manager, window, mock_find = bound_manager

    assert manager.target_exists is True
    window.title = "Another Window"
    mock_find.return_value = WindowBinding(window=make_window(TITLE), spec=SPEC)

    assert manager.target_exists is False
    mock_find.assert_called_once()


def test_get_client_size(bound_manager):
    manager, window, _mock_find = bound_manager
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_client_size",
        return_value=(1920, 1080),
    ) as mock_get_size:
        assert manager.get_client_size() == (1920, 1080)
        mock_get_size.assert_called_once_with(window)


def test_get_client_size_cloud_viewport(bound_cloud_manager):
    manager, _window, _mock_find = bound_cloud_manager
    viewport = BrowserViewport(
        hwnd=101,
        region=Region(Point(0, 121), Point(1280, 841)),
    )
    with patch(
        "endfield_essence_recognizer.core.window.manager.get_browser_viewport",
        return_value=viewport,
    ):
        assert manager.get_client_size() == (1280, 720)


def test_get_client_size_translates_missing_browser_viewport(bound_cloud_manager):
    manager, _window, _mock_find = bound_cloud_manager
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_browser_viewport",
            side_effect=WindowContentNotFoundError("no viewport"),
        ),
        pytest.raises(WindowNotFoundError, match="no viewport"),
    ):
        manager.get_client_size()


def test_get_client_size_no_window():
    manager = WindowManager([SPEC])
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_supported_window",
            return_value=None,
        ),
        pytest.raises(WindowNotFoundError, match="Target window not found"),
    ):
        manager.get_client_size()


def test_screenshot(bound_manager):
    manager, window, _mock_find = bound_manager
    mock_image = np.zeros((100, 100, 3), dtype=np.uint8)

    with patch(
        "endfield_essence_recognizer.core.window.manager.screenshot_window",
        return_value=mock_image,
    ) as mock_screenshot:
        assert manager.screenshot() is mock_image
        mock_screenshot.assert_called_with(window, None)

        roi = Region(Point(0, 0), Point(10, 10))
        assert manager.screenshot(roi) is mock_image
        mock_screenshot.assert_called_with(window, roi)


def test_screenshot_cloud_crops_relative_to_viewport(bound_cloud_manager):
    manager, _window, _mock_find = bound_cloud_manager
    full_image = np.arange(8 * 10 * 3, dtype=np.uint8).reshape(8, 10, 3)
    viewport = BrowserViewport(
        hwnd=101,
        region=Region(Point(0, 121), Point(1280, 841)),
    )
    roi = Region(Point(2, 1), Point(5, 4))

    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_browser_viewport",
            return_value=viewport,
        ),
        patch(
            "endfield_essence_recognizer.core.window.manager.screenshot_hwnd_print",
            return_value=full_image,
        ) as mock_capture,
    ):
        result = manager.screenshot(roi)

    mock_capture.assert_called_once_with(101)
    assert result.shape == (3, 3, 3)
    assert np.array_equal(result, full_image[1:4, 2:5])


def test_screenshot_cloud_without_region(bound_cloud_manager):
    manager, _window, _mock_find = bound_cloud_manager
    full_image = np.zeros((720, 1280, 3), dtype=np.uint8)
    viewport = BrowserViewport(
        hwnd=101,
        region=Region(Point(0, 121), Point(1280, 841)),
    )
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_browser_viewport",
            return_value=viewport,
        ),
        patch(
            "endfield_essence_recognizer.core.window.manager.screenshot_hwnd_print",
            return_value=full_image,
        ),
    ):
        assert manager.screenshot() is full_image


def test_screenshot_no_window():
    manager = WindowManager([SPEC])
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_supported_window",
            return_value=None,
        ),
        pytest.raises(WindowNotFoundError, match="Target window not found"),
    ):
        manager.screenshot()


def test_click(bound_manager):
    manager, window, _mock_find = bound_manager
    with patch(
        "endfield_essence_recognizer.core.window.manager.click_on_window"
    ) as mock_click:
        manager.click(100, 200)
    mock_click.assert_called_once_with(window, 100, 200)


def test_click_cloud_adds_viewport_offset(bound_cloud_manager):
    manager, window, _mock_find = bound_cloud_manager
    viewport = BrowserViewport(
        hwnd=101,
        region=Region(Point(15, 121), Point(1295, 841)),
    )
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_browser_viewport",
            return_value=viewport,
        ),
        patch(
            "endfield_essence_recognizer.core.window.manager.click_on_window"
        ) as mock_click,
    ):
        manager.click(100, 200)
    mock_click.assert_called_once_with(window, 115, 321)


def test_click_no_window():
    manager = WindowManager([SPEC])
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_supported_window",
            return_value=None,
        ),
        pytest.raises(WindowNotFoundError, match="Target window not found"),
    ):
        manager.click(100, 200)


def test_progressive_drag_cloud_adds_viewport_offset(bound_cloud_manager):
    manager, window, _mock_find = bound_cloud_manager
    viewport = BrowserViewport(
        hwnd=101,
        region=Region(Point(15, 121), Point(1295, 841)),
    )
    with (
        patch(
            "endfield_essence_recognizer.core.window.manager.get_browser_viewport",
            return_value=viewport,
        ),
        patch(
            "endfield_essence_recognizer.core.window.manager.progressive_drag_on_window",
            return_value=(50, False),
        ) as mock_drag,
    ):
        result = manager.progressive_drag(10, 20, 30, 40, step=5, max_drag=100)

    assert result == (50, False)
    mock_drag.assert_called_once_with(window, 25, 141, 45, 161, 5, 100, None)
