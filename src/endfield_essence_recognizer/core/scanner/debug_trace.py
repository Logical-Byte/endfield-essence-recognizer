"""开发期扫描调试事件接口。

正式扫描不依赖任何具体实现；只有开发者显式传入接收器时才会产出事件。
接收器可以失败，但不能影响扫描流程。
"""

from __future__ import annotations

from typing import Any, Protocol

__all__ = ["ScannerDebugSink"]


class ScannerDebugSink(Protocol):
    """扫描调试事件接收器（仅开发调试使用）。"""

    def emit(
        self,
        kind: str,
        data: dict[str, Any] | None = None,
        frame: Any | None = None,
    ) -> None:
        """记录一个调试事件。

        Args:
            kind: 事件类型，如 ``recognition``、``scroll_start``。
            data: 结构化事件数据，可包含内部分类/判定对象。
            frame: 可选的截图（通常为 OpenCV BGR 数组）；实现方负责落盘。
        """
        ...
