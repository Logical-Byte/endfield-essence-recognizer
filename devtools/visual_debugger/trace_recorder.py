"""开发期扫描 trace 记录器与 JSON 序列化工具。

本模块只被 ``devtools`` 下的工具使用；正式扫描不导入它。
"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime
from enum import Enum, StrEnum
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from endfield_essence_recognizer.core.layout.base import Point, Region

TRACE_FORMAT_VERSION = "eer-visual-trace/v1"
"""trace 数据格式版本。格式变化时递增，查看器按需兼容。"""

_LAYOUT_FIELDS = (
    "RESOLUTION",
    "essence_icon_x_list",
    "essence_icon_y_list",
    "ESSENCE_UI_ROI",
    "AREA",
    "STATS_0_ROI",
    "STATS_1_ROI",
    "STATS_2_ROI",
    "STATS_LEVEL_ICON_POINTS",
    "RARITY_ROI",
    "DEPRECATE_BUTTON_ROI",
    "LOCK_BUTTON_ROI",
    "DEPRECATE_BUTTON_POS",
    "LOCK_BUTTON_POS",
    "DRAG_START_POS",
    "DRAG_END_POS",
    "SCROLLBAR_CHECK_POS",
    "SCROLLBAR_TOP_CHECK_POS",
)


def to_jsonable(value: Any) -> Any:
    """把内部对象递归转换为可 JSON 序列化的结构。

    支持 dataclass、Pydantic model、Enum、set、NamedTuple、Path 与 numpy 标量。
    无法识别的对象回退为字符串，保证记录器不会中断扫描。
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Enum):
        if isinstance(value, StrEnum):
            return value.value
        return value.name
    if isinstance(value, Point):
        return {"x": value.x, "y": value.y}
    if isinstance(value, Region):
        return {
            "x0": value.x0,
            "y0": value.y0,
            "x1": value.x1,
            "y1": value.y1,
        }
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: to_jsonable(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(to_jsonable(key)): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        converted = [to_jsonable(item) for item in value]
        return sorted(
            converted,
            key=lambda item: json.dumps(item, ensure_ascii=False, default=str),
        )
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return to_jsonable(model_dump(mode="json"))
        except TypeError:
            return to_jsonable(model_dump())
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return {"__ndarray__": list(value.shape)}
    return str(value)


def build_layout_meta(profile: Any) -> dict[str, Any]:
    """从分辨率布局配置提取调试查看器需要的几何信息。"""
    layout: dict[str, Any] = {}
    for name in _LAYOUT_FIELDS:
        try:
            value = getattr(profile, name)
        except Exception:
            continue
        try:
            layout[name] = to_jsonable(value)
        except Exception:
            continue
    return layout


def _timestamp_for_file() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")


class TraceRecorder:
    """把扫描事件与截图写入本地目录，供离线查看器回放。

    ``emit`` 与正式扫描的 ``ScannerDebugSink`` 接口一致。记录失败只打印警告，
    绝不向扫描流程抛异常。
    """

    def __init__(self, trace_dir: Path, meta: dict[str, Any]) -> None:
        self.trace_dir = Path(trace_dir)
        self.frames_dir = self.trace_dir / "frames"
        if (self.trace_dir / "meta.json").exists() or (
            self.trace_dir / "events.jsonl"
        ).exists():
            raise FileExistsError(f"trace 目录已有记录，拒绝覆盖：{self.trace_dir}")
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self._seq = 0
        self._lock = threading.Lock()
        self._last_frame_by_cell: dict[tuple[int, int, int], str] = {}
        self._last_recognition_seq_by_cell: dict[tuple[int, int, int], int] = {}
        self._closed = False
        self._events_file = open(
            self.trace_dir / "events.jsonl",
            "a",
            encoding="utf-8",
            newline="\n",
        )

        meta_payload = dict(meta)
        meta_payload.setdefault("format", TRACE_FORMAT_VERSION)
        meta_payload.setdefault("created_at", datetime.now(UTC).isoformat())
        try:
            (self.trace_dir / "meta.json").write_text(
                json.dumps(to_jsonable(meta_payload), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            self._events_file.close()
            raise

    def emit(
        self,
        kind: str,
        data: dict[str, Any] | None = None,
        frame: Any | None = None,
    ) -> None:
        """写入一个事件；frame 为可选的 BGR 图像。"""
        with self._lock:
            if self._closed:
                return
            try:
                self._emit_locked(kind, data or {}, frame)
            except Exception as exc:
                print(f"[trace_recorder] 写入事件失败 {kind}: {exc}", file=sys.stderr)

    def _emit_locked(self, kind: str, data: dict[str, Any], frame: Any | None) -> None:
        self._seq += 1
        seq = self._seq
        payload = dict(data)
        page = payload.get("page") if isinstance(payload.get("page"), int) else None
        row = payload.get("row") if isinstance(payload.get("row"), int) else None
        col = payload.get("col") if isinstance(payload.get("col"), int) else None
        cell_key = (
            (page, row, col)
            if page is not None and row is not None and col is not None
            else None
        )

        frame_rel = None
        if frame is not None:
            frame_rel = self._save_frame(seq, kind, page, row, col, frame)

        if cell_key is not None:
            if kind == "recognition":
                self._last_recognition_seq_by_cell[cell_key] = seq
                if frame_rel is not None:
                    self._last_frame_by_cell[cell_key] = frame_rel
            elif kind in ("cell_decision", "cell_uncertain"):
                recognition_seq = self._last_recognition_seq_by_cell.get(cell_key)
                if recognition_seq is not None:
                    payload["recognition_seq"] = recognition_seq
                if frame_rel is None:
                    cached_frame = self._last_frame_by_cell.get(cell_key)
                    if cached_frame is not None:
                        frame_rel = cached_frame

        event = {
            "seq": seq,
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "kind": kind,
            "page": page,
            "cell": (
                {"row": row, "col": col}
                if row is not None and col is not None
                else None
            ),
            "frame": frame_rel,
            "data": to_jsonable(payload),
        }
        self._events_file.write(json.dumps(event, ensure_ascii=False) + "\n")
        self._events_file.flush()

    def _save_frame(
        self,
        seq: int,
        kind: str,
        page: int | None,
        row: int | None,
        col: int | None,
        frame: Any,
    ) -> str | None:
        try:
            image = np.asarray(frame)
            if image.size == 0:
                return None
            parts = [f"{seq:06d}", kind]
            if page is not None:
                parts.append(f"p{page}")
            if row is not None and col is not None:
                parts.append(f"r{row}c{col}")
            filename = "_".join(parts) + ".png"
            path = self.frames_dir / filename
            ok = cv2.imwrite(str(path), image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            if not ok:
                print(f"[trace_recorder] 保存帧失败：{path}", file=sys.stderr)
                return None
            return f"frames/{filename}"
        except Exception as exc:
            print(f"[trace_recorder] 保存帧异常：{exc}", file=sys.stderr)
            return None

    def close(self) -> None:
        """关闭事件文件。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._events_file.close()
            except Exception:
                pass


def default_trace_dir(root: Path) -> Path:
    """返回默认 trace 输出目录（logs 已在 .gitignore 中忽略）。"""
    return root / "logs" / "debug_traces" / f"scan_{_timestamp_for_file()}"
