import json
import sys
from dataclasses import dataclass
from enum import Enum, StrEnum
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from devtools.visual_debugger.trace_recorder import (  # noqa: E402
    TRACE_FORMAT_VERSION,
    TraceRecorder,
    build_layout_meta,
    to_jsonable,
)
from endfield_essence_recognizer.core.layout.base import Point, Region  # noqa: E402
from endfield_essence_recognizer.core.layout.res_1080p import (  # noqa: E402
    Resolution1080p,
)
from endfield_essence_recognizer.core.recognition import (  # noqa: E402
    AbandonStatusLabel,
    LockStatusLabel,
    RarityLabel,
)
from endfield_essence_recognizer.core.scanner.action_logic import (  # noqa: E402
    ActionType,
    ScannerAction,
)
from endfield_essence_recognizer.core.scanner.models import (  # noqa: E402
    ClaimKind,
    ClaimResult,
    ClassificationResult,
    EssenceData,
    EssenceQuality,
    EvaluationResult,
)
from endfield_essence_recognizer.game_data.models.v2 import StatType  # noqa: E402


class _Mode(StrEnum):
    FAST = "fast"


class _Kind(Enum):
    CLICK = 1


@dataclass
class _Payload:
    mode: _Mode
    kind: _Kind
    tags: set[str]
    point: Point
    region: Region


def test_to_jsonable_handles_internal_types():
    payload = _Payload(
        mode=_Mode.FAST,
        kind=_Kind.CLICK,
        tags={"b", "a"},
        point=Point(3, 4),
        region=Region(Point(1, 2), Point(5, 6)),
    )

    assert to_jsonable(payload) == {
        "mode": "fast",
        "kind": "CLICK",
        "tags": ["a", "b"],
        "point": {"x": 3, "y": 4},
        "region": {"x0": 1, "y0": 2, "x1": 5, "y1": 6},
    }


def test_build_layout_meta_has_viewer_geometry():
    layout = build_layout_meta(Resolution1080p())

    assert layout["RESOLUTION"] == [1920, 1080]
    assert layout["DRAG_START_POS"] == {"x": 750, "y": 870}
    assert layout["STATS_0_ROI"] == {
        "x0": 1508,
        "y0": 357,
        "x1": 1700,
        "y1": 401,
    }
    assert len(layout["essence_icon_x_list"]) == 9
    assert len(layout["essence_icon_y_list"]) == 5
    assert len(layout["STATS_LEVEL_ICON_POINTS"]) == 3
    assert layout["STATS_LEVEL_ICON_POINTS"][0][0] == {"x": 1503, "y": 399}


def test_trace_recorder_links_decision_to_recognition_frame(tmp_path):
    trace_dir = tmp_path / "trace"
    recorder = TraceRecorder(trace_dir, {"engine": "TestEngine"})
    frame = np.zeros((8, 12, 3), dtype=np.uint8)
    frame[2:4, 3:5] = 255

    recorder.emit(
        "recognition",
        {"page": 1, "row": 0, "col": 0, "essence": {"rarity": "other"}},
        frame=frame,
    )
    recorder.emit(
        "cell_decision",
        {"page": 1, "row": 0, "col": 0, "evaluation": {"quality": "trash"}},
    )
    recorder.emit(
        "cell_uncertain",
        {"page": 1, "row": 0, "col": 0, "reason": "不确定"},
    )
    recorder.close()

    meta = json.loads((trace_dir / "meta.json").read_text(encoding="utf-8"))
    events = [
        json.loads(line)
        for line in (trace_dir / "events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]

    assert meta["format"] == TRACE_FORMAT_VERSION
    assert len(events) == 3
    recognition = events[0]
    assert recognition["kind"] == "recognition"
    assert recognition["frame"].startswith("frames/")
    saved = cv2.imread(str(trace_dir / recognition["frame"]))
    assert saved.shape == (8, 12, 3)

    for event in events[1:]:
        assert event["data"]["recognition_seq"] == recognition["seq"]
        assert event["frame"] == recognition["frame"]

    with pytest.raises(FileExistsError):
        TraceRecorder(trace_dir, {})


def test_trace_recorder_serializes_real_scanner_objects(tmp_path):
    trace_dir = tmp_path / "real-objects"
    recorder = TraceRecorder(trace_dir, {"engine": "TestEngine"})
    essence = EssenceData(
        stats=["atk", None, None],
        stat_types=[StatType.ATTRIBUTE, None, None],
        levels=[6, None, None],
        rarity=RarityLabel.FIVE,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )
    classification = ClassificationResult(
        quality=EssenceQuality.TREASURE,
        matched_weapon_ids={"wpn_a"},
        all_matched_weapon_ids={"wpn_a"},
        is_high_level=True,
        high_level_info="（含高等级属性词条：攻击提升+6）",
    )
    claim = ClaimResult(
        accepted_weapon_id="wpn_a",
        updated_levels={"wpn_a": (6, 6, 3)},
        current_count=1,
        group_stat_key=("atk", "def", "skill"),
        claim_kind=ClaimKind.NEW_SLOT,
        owner_key="wpn_a",
    )
    evaluation = EvaluationResult(
        quality=EssenceQuality.TREASURE,
        log_message="<fg #FF7100>测试日志</>",
        is_high_level=True,
    )
    actions = [ScannerAction(type=ActionType.CLICK_LOCK, log_message="锁定")]

    recorder.emit(
        "recognition",
        {"page": 1, "row": 0, "col": 0, "essence": essence},
    )
    recorder.emit(
        "cell_decision",
        {
            "page": 1,
            "row": 0,
            "col": 0,
            "classification": classification,
            "claim": claim,
            "evaluation": evaluation,
            "actions": actions,
        },
    )
    recorder.close()

    events = [
        json.loads(line)
        for line in (trace_dir / "events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    recognition_data = events[0]["data"]
    assert recognition_data["essence"]["rarity"] == "5"
    assert recognition_data["essence"]["stat_types"] == ["ATTRIBUTE", None, None]

    decision_data = events[1]["data"]
    assert decision_data["classification"]["matched_weapon_ids"] == ["wpn_a"]
    assert decision_data["claim"]["updated_levels"] == {"wpn_a": [6, 6, 3]}
    assert decision_data["evaluation"]["quality"] == "treasure"
    assert decision_data["actions"][0]["type"] == "CLICK_LOCK"
