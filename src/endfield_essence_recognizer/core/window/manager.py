from collections.abc import Callable, Sequence

from cv2.typing import MatLike

from endfield_essence_recognizer.core.layout.base import Region
from endfield_essence_recognizer.core.window.browser import (
    CLOUD_VIEWPORT_HEIGHT,
    CLOUD_VIEWPORT_WIDTH,
    prepare_browser_viewport,
)
from endfield_essence_recognizer.core.window.spec import (
    GameWindowSpec,
    WindowContentKind,
)
from endfield_essence_recognizer.core.window.windows_utils import (
    BrowserViewport,
    WindowBinding,
    click_on_window,
    get_browser_viewport,
    get_client_size,
    get_supported_window,
    progressive_drag_on_window,
    screenshot_hwnd_print,
    screenshot_window,
    window_matches_spec,
)
from endfield_essence_recognizer.exceptions import (
    UnsupportedResolutionError,
    WindowContentNotFoundError,
    WindowNotFoundError,
)
from endfield_essence_recognizer.utils.log import logger


def _coerce_spec(spec: GameWindowSpec | str) -> GameWindowSpec:
    """把旧式精确标题参数转换为窗口来源描述。"""
    if isinstance(spec, GameWindowSpec):
        return spec
    return GameWindowSpec(title=spec, label=spec)


class WindowManager:
    """
    A proxy to interact with the target application window.

    Encapsulates all window-related operations (finding, screenshotting, clicking).
    Hides third-party library objects from the consumer.

    We cannot (and nobody can) guarantee atomicity of operations on the window, since user may move,
    resize, minimize the window at any time. For our use case, this is acceptable.

    For browser-hosted cloud games, all content operations are relative to the webpage
    viewport rather than the whole browser client area.
    """

    def __init__(self, supported_specs: Sequence[GameWindowSpec | str]):
        self._specs = [_coerce_spec(spec) for spec in supported_specs]
        self._binding: WindowBinding | None = None

    def _get_binding(self) -> WindowBinding | None:
        """返回当前绑定的窗口来源。

        第一次访问时按窗口 Z 序选择来源并固定下来。之后窗口失效（关闭、标题
        变化等）就直接报告不可用，不会在任务中途悄悄切换到另一个游戏窗口；
        需要重新选择时调用 ``clear()``。
        """
        if self._binding is not None:
            if window_matches_spec(self._binding.window, self._binding.spec):
                return self._binding
            return None

        self._binding = get_supported_window(self._specs)
        return self._binding

    def _require_binding(self) -> WindowBinding:
        """返回当前绑定的窗口来源，找不到时抛出异常。"""
        binding = self._get_binding()
        if binding is None:
            raise WindowNotFoundError(self.supported_titles)
        return binding

    def _require_browser_viewport(self, binding: WindowBinding) -> BrowserViewport:
        """返回浏览器网页视口，失败时按“窗口不可用”报告。"""
        try:
            return get_browser_viewport(binding.window)
        except WindowContentNotFoundError as exc:
            raise WindowNotFoundError(self.supported_titles, str(exc)) from exc

    def _content_offset(self, binding: WindowBinding) -> tuple[int, int]:
        """返回内容区相对窗口客户区左上角的偏移。"""
        if binding.spec.content_kind is WindowContentKind.CLIENT:
            return 0, 0
        viewport = self._require_browser_viewport(binding)
        return viewport.region.x0, viewport.region.y0

    def clear(self) -> None:
        """清空当前窗口绑定，使下一次访问重新选择来源。"""
        self._binding = None

    def prepare_for_automation(self) -> None:
        """任务开始前准备游戏窗口。

        云·终末地浏览器窗口会被调整为 1280×720 的网页视口；原生 Windows
        客户端保持用户当前设置。调整失败时抛出异常，调用方不应继续任务。
        """
        binding = self._require_binding()
        if binding.spec.content_kind is not WindowContentKind.BROWSER_VIEWPORT:
            return
        try:
            prepare_browser_viewport(
                binding.window,
                CLOUD_VIEWPORT_WIDTH,
                CLOUD_VIEWPORT_HEIGHT,
            )
        except UnsupportedResolutionError as exc:
            logger.error("准备云·终末地浏览器窗口失败: {}", exc)
            raise

    @property
    def supported_titles(self) -> list[str]:
        """Get the list of supported window titles."""
        return [spec.title for spec in self._specs]

    @property
    def source_label(self) -> str | None:
        """当前绑定的游戏窗口来源名称；未绑定时返回 ``None``。"""
        binding = self._get_binding()
        return binding.spec.label if binding is not None else None

    @property
    def content_kind(self) -> WindowContentKind | None:
        """当前绑定的窗口内容区域类型；未绑定时返回 ``None``。"""
        binding = self._get_binding()
        return binding.spec.content_kind if binding is not None else None

    @property
    def target_exists(self) -> bool:
        """Check if any supported window is currently open."""
        return self._get_binding() is not None

    @property
    def target_is_active(self) -> bool:
        """Check if the supported window is the foreground window."""
        binding = self._get_binding()
        return binding.window.isActive if binding else False

    def restore(self) -> bool:
        """
        Restore the window to normal size if it is minimized / maximized.
        Returns True if an operation was performed, False otherwise.

        For browser windows, only minimized windows are restored. Un-maximizing a
        browser would change the webpage viewport size while a scan is using it.
        """
        binding = self._get_binding()
        if binding is None:
            return False

        window = binding.window
        if window.isMinimized:
            window.restore()
            return True
        if window.isMaximized and binding.spec.content_kind is WindowContentKind.CLIENT:
            window.restore()
            return True
        return False

    def show(self) -> bool:
        """
        Show the window if it is not visible.
        Returns True if an operation was performed, False otherwise.
        """
        binding = self._get_binding()
        if binding is None:
            return False
        window = binding.window
        if not window.visible:
            window.show()
            return True
        return False

    def activate(self) -> bool:
        """
        Activate the window if it is not active.
        Returns True if an operation was performed, False otherwise.
        """
        binding = self._get_binding()
        if binding is None:
            return False
        window = binding.window
        if not window.isActive:
            window.activate()
            return True
        return False

    def get_client_size(self) -> tuple[int, int]:
        """Return the (width, height) of the game content area."""
        binding = self._require_binding()
        if binding.spec.content_kind is WindowContentKind.CLIENT:
            return get_client_size(binding.window)
        viewport = self._require_browser_viewport(binding)
        return (
            viewport.region.x1 - viewport.region.x0,
            viewport.region.y1 - viewport.region.y0,
        )

    def screenshot(self, relative_region: Region | None = None) -> MatLike:
        """
        Take a screenshot of the game content area.
        Returns a BGR numpy array compatible with OpenCV.
        """
        binding = self._require_binding()
        if binding.spec.content_kind is WindowContentKind.CLIENT:
            return screenshot_window(binding.window, relative_region)

        viewport = self._require_browser_viewport(binding)
        image = screenshot_hwnd_print(viewport.hwnd)
        if relative_region is None:
            return image
        return image[
            relative_region.y0 : relative_region.y1,
            relative_region.x0 : relative_region.x1,
        ]

    def click(self, relative_x: int, relative_y: int) -> None:
        """Perform a mouse click at the relative coordinates within the content area."""
        binding = self._require_binding()
        offset_x, offset_y = self._content_offset(binding)
        click_on_window(
            binding.window,
            offset_x + relative_x,
            offset_y + relative_y,
        )

    def progressive_drag(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        step: int = 50,
        max_drag: int = 0,
        on_step: Callable[[int, int, int], bool] | None = None,
    ) -> tuple[int, bool]:
        """
        Perform a progressive drag with step-by-step movement and optional callback.

        The mouse button is held down while moving incrementally, allowing for
        intermediate checks between steps (e.g., scrollbar detection).

        Args:
            start_x: Starting X coordinate relative to the content area.
            start_y: Starting Y coordinate relative to the content area.
            end_x: Ending X coordinate relative to the content area.
            end_y: Ending Y coordinate relative to the content area.
            step: Pixel distance per step.
            max_drag: Maximum drag distance (0 for unlimited).
            on_step: Optional callback called after each step with (step_index, x, y).
                     Return True to stop the drag early.

        Returns:
            A tuple of (actual_drag_distance, stopped_early) where:
            - actual_drag_distance: The actual distance dragged in pixels
            - stopped_early: True if the drag was stopped early by callback
        """
        binding = self._require_binding()
        offset_x, offset_y = self._content_offset(binding)
        return progressive_drag_on_window(
            binding.window,
            offset_x + start_x,
            offset_y + start_y,
            offset_x + end_x,
            offset_y + end_y,
            step,
            max_drag,
            on_step,
        )
