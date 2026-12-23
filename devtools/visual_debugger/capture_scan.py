"""以开发调试模式运行一次真实的基质扫描并保存可离线回放的 trace。

使用前请在游戏中打开：贵重品库 -> 武器基质，并把列表滚动到顶部。

运行方式（在仓库根目录）：
    uv run python -m devtools.visual_debugger.capture_scan

默认是安全模式：本次扫描不会执行锁定/弃用等物品操作（动作被强制为 KEEP，
并默认关闭冗余清理）；仅记录识别与翻页过程。需要观察真实操作时传
``--apply-actions``。

扫描过程中可按 Ctrl+Shift+Q 请求停止，也可把鼠标移到屏幕左上角触发
PyAutoGUI 的紧急停止机制。
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from endfield_essence_recognizer.core.path import get_root_dir
from endfield_essence_recognizer.schemas.user_setting import Action

from .trace_recorder import (
    TRACE_FORMAT_VERSION,
    TraceRecorder,
    build_layout_meta,
    default_trace_dir,
)

if TYPE_CHECKING:
    from endfield_essence_recognizer.core.interfaces import WindowActions
    from endfield_essence_recognizer.core.layout.base import ResolutionProfile
    from endfield_essence_recognizer.core.scanner.context import ScannerContext
    from endfield_essence_recognizer.core.window.scaling import ScalingImageSource
    from endfield_essence_recognizer.schemas.user_setting import UserSetting

STOP_HOTKEY = "ctrl+shift+q"


@dataclass(frozen=True)
class ReadOnlySettingManager:
    """向扫描引擎提供一份固定的设置快照，不写回配置文件。"""

    setting: UserSetting

    def get_user_setting(self) -> UserSetting:
        return self.setting


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "以开发调试模式运行正式扫描，保存每页/每次识别的截图与判定数据，"
            "供离线回放排查误识别、漏识别与翻页偏移。"
        )
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        metavar="DIR",
        help="trace 输出目录；默认 logs/debug_traces/scan_<时间>",
    )
    parser.add_argument(
        "--countdown",
        type=int,
        default=5,
        metavar="SECONDS",
        help="确认后等待多少秒再开始（默认：5）",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="不等待回车确认",
    )
    parser.add_argument(
        "--apply-actions",
        action="store_true",
        help=(
            "按当前配置真实执行锁定/弃用等物品操作，并保留冗余清理。"
            "默认不执行任何会改变物品状态的操作。"
        ),
    )
    parser.add_argument(
        "--allow-cleanup",
        action="store_true",
        help=(
            "安全模式下仍执行冗余清理流程（只移动画面、不修改物品状态）。"
            "默认安全模式会关闭冗余清理，避免额外翻页干扰主扫描 trace。"
        ),
    )
    parser.add_argument(
        "--no-row-align",
        action="store_true",
        help="本次临时关闭翻页后行对齐（不写回配置）",
    )
    parser.add_argument(
        "--overscroll",
        action="store_true",
        help="本次临时开启重复首行过冲修正（不写回配置）",
    )
    args = parser.parse_args()
    if args.countdown < 0:
        parser.error("--countdown 不能小于 0")
    return args


def _load_setting(args: argparse.Namespace) -> UserSetting:
    """加载当前配置，并按调试参数生成一份只用于本次运行的设置快照。"""
    from endfield_essence_recognizer.dependencies.settings import (
        default_user_setting_manager,
    )
    from endfield_essence_recognizer.lifespan import init_load_user_setting

    init_load_user_setting()
    base_setting = default_user_setting_manager().get_user_setting()
    updates: dict[str, object] = {}
    if args.no_row_align:
        updates["fix_grid_row_offset_after_page_flip"] = False
    if args.overscroll:
        updates["fix_page_flip_overscroll"] = True
    if not args.apply_actions:
        # 安全模式：不执行任何会改变物品状态的操作。
        updates.update(
            {
                "treasure_action": Action.KEEP,
                "trash_action": Action.KEEP,
                "redundant_action": Action.KEEP,
            }
        )
        if not args.allow_cleanup:
            updates["redundant_cleanup_enabled"] = False
    return base_setting.model_copy(deep=True, update=updates)


def _prepare_profiles() -> None:
    """加载当前账号配置，使判定与正式运行时使用同一份宝藏基质配置。"""
    from endfield_essence_recognizer.lifespan import init_load_profiles

    init_load_profiles()


def _build_runtime() -> tuple[
    ScannerContext, ScalingImageSource, WindowActions, ResolutionProfile
]:
    """创建与正式扫描相同的识别器、窗口适配与布局配置。"""
    from endfield_essence_recognizer.core.layout.factory import (
        build_resolution_profile,
    )
    from endfield_essence_recognizer.core.scanner.context import (
        build_scanner_context,
    )
    from endfield_essence_recognizer.core.window.adapter import WindowActionsAdapter
    from endfield_essence_recognizer.core.window.scaling import (
        create_scaling_wrappers,
    )
    from endfield_essence_recognizer.dependencies.services import get_static_game_data
    from endfield_essence_recognizer.dependencies.window import (
        get_game_window_manager,
    )

    window_manager = get_game_window_manager()
    if not window_manager.target_exists:
        raise RuntimeError(
            '未找到标题为 "Endfield" 的游戏窗口。请先启动游戏并打开武器基质页面。'
        )
    adapter = WindowActionsAdapter(window_manager)
    image_source, window_actions = create_scaling_wrappers(adapter, adapter)
    logical_width, logical_height = image_source.get_client_size()
    profile = build_resolution_profile(logical_width, logical_height)
    context = build_scanner_context(get_static_game_data())
    return context, image_source, window_actions, profile


def _print_countdown(seconds: int) -> None:
    for remaining in range(seconds, 0, -1):
        print(f"将在 {remaining} 秒后开始……", flush=True)
        time.sleep(1)


def _build_meta(
    *,
    setting: UserSetting,
    image_source: ScalingImageSource,
    profile: ResolutionProfile,
    args: argparse.Namespace,
    safe_mode: bool,
) -> dict[str, object]:
    physical_width, physical_height = image_source.physical_size
    logical_width, logical_height = image_source.get_client_size()
    return {
        "format": TRACE_FORMAT_VERSION,
        "tool": "devtools.visual_debugger.capture_scan",
        "engine": "DraggableScannerEngine",
        "safe_mode": safe_mode,
        "apply_actions": bool(args.apply_actions),
        "physical_size": [physical_width, physical_height],
        "logical_size": [logical_width, logical_height],
        "scale_factor": image_source.scale_factor,
        "layout": build_layout_meta(profile),
        "settings": setting.model_dump(mode="json"),
        "cli_overrides": {
            "no_row_align": bool(args.no_row_align),
            "overscroll": bool(args.overscroll),
            "allow_cleanup": bool(args.allow_cleanup),
        },
    }


def main() -> int:
    args = parse_args()

    # 延迟导入：--help 不需要初始化 Windows 自动化与识别模型。
    import keyboard
    import pyautogui

    from endfield_essence_recognizer.core.scanner.engine import (
        DraggableScannerEngine,
    )

    pyautogui.FAILSAFE = True

    print("正在加载当前设置与账号配置……", flush=True)
    try:
        setting = _load_setting(args)
        _prepare_profiles()
    except Exception as exc:
        print(f"加载配置失败：{exc}", file=sys.stderr)
        return 2

    print("请确认：")
    print("  1. 游戏已打开“贵重品库 -> 武器基质”页面；")
    print("  2. 基质列表已经滚动到最顶部；")
    print("  3. 当前没有另一个识别扫描正在运行。")
    if args.apply_actions:
        print("警告：已指定 --apply-actions，本次会按配置改变基质锁定/弃用状态。")
    else:
        print(
            "安全模式：不会改变基质状态，冗余清理默认关闭"
            + ("（本次已用 --allow-cleanup 保留）" if args.allow_cleanup else "")
            + "。"
        )
    print(f"扫描期间按 {STOP_HOTKEY.upper()} 可停止；鼠标移到屏幕左上角可急停。")
    trace_dir = (
        args.out.resolve()
        if args.out is not None
        else default_trace_dir(get_root_dir())
    )
    print(f"trace 将写入：{trace_dir}")

    if not args.yes:
        try:
            input("准备好后按 Enter；按 Ctrl+C 取消：")
        except (EOFError, KeyboardInterrupt):
            print("已取消。")
            return 130

    print("正在加载识别器……", flush=True)
    try:
        context, image_source, window_actions, profile = _build_runtime()
    except Exception as exc:
        print(f"初始化扫描引擎失败：{exc}", file=sys.stderr)
        return 2

    meta = _build_meta(
        setting=setting,
        image_source=image_source,
        profile=profile,
        args=args,
        safe_mode=not args.apply_actions,
    )
    try:
        recorder = TraceRecorder(trace_dir, meta)
    except Exception as exc:
        print(f"创建 trace 记录器失败：{exc}", file=sys.stderr)
        return 2

    engine = DraggableScannerEngine(
        ctx=context,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=ReadOnlySettingManager(setting),  # type: ignore[arg-type]
        profile=profile,
        debug_sink=recorder,
    )

    stop_event = threading.Event()
    hotkey_handle = None
    exit_code = 0
    try:
        hotkey_handle = keyboard.add_hotkey(STOP_HOTKEY, stop_event.set)
    except Exception as exc:
        print(f"警告：无法注册全局停止快捷键（{exc}）。仍可使用鼠标左上角急停。")

    try:
        _print_countdown(args.countdown)
        engine.execute(stop_event)
    except KeyboardInterrupt:
        stop_event.set()
        print("收到 Ctrl+C，测试已停止。")
        exit_code = 130
    except pyautogui.FailSafeException:
        stop_event.set()
        print("已触发鼠标左上角急停，测试已停止。")
        exit_code = 130
    except Exception as exc:
        stop_event.set()
        print(f"扫描异常：{exc}", file=sys.stderr)
        traceback.print_exc()
        exit_code = 1
    finally:
        if hotkey_handle is not None:
            try:
                keyboard.remove_hotkey(hotkey_handle)
            except Exception:
                pass
        recorder.close()

    if exit_code == 0:
        if stop_event.is_set():
            print("扫描已按请求停止。")
        else:
            print("扫描完成。")
    print(f"trace 已写入：{trace_dir}")
    print("离线查看：")
    print(f'  uv run python -m devtools.visual_debugger.serve "{trace_dir}"')
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
