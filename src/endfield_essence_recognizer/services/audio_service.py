"""
Loads and plays audio resources for notifications.

This is an easy single-file implementation using the `winsound` module.
Volume is implemented by scaling PCM samples into a cached temporary WAV,
so no extra audio dependency is required.
"""

from __future__ import annotations

import array
import ctypes
import hashlib
import importlib.resources
import importlib.resources.abc as importlib_abc
import os
import sys
import tempfile
import threading
import time
import wave
import winsound
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from endfield_essence_recognizer.schemas.user_setting import UserSetting
from endfield_essence_recognizer.utils.log import logger

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


class SoundEvent(StrEnum):
    """可自定义的提示音事件。"""

    START = "start"
    STOP = "stop"
    COMPLETE = "complete"


BUILTIN_SOUND_IDS: tuple[str, ...] = (
    "enable",
    "disable",
    *(f"audio{index}" for index in range(1, 7)),
)

_SUPPORTED_SAMPLE_WIDTHS = (1, 2, 3, 4)
_SCALE_CHUNK_FRAMES = 8192
_MAX_CACHE_FILES = 32
_MAX_CACHE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class SoundResource:
    """Describes a sound resource."""

    path: Path | importlib_abc.Traversable


@dataclass(frozen=True)
class AudioServiceProfile:
    """Configuration profile for AudioService."""

    legacy_enable_sound: SoundResource
    builtin_sounds: Mapping[str, SoundResource]


def build_audio_service_profile() -> AudioServiceProfile:
    """Builds the default AudioServiceProfile with hardcoded paths."""
    sounds_dir = importlib.resources.files("endfield_essence_recognizer") / "sounds"
    builtin_sounds = {
        sound_id: SoundResource(sounds_dir / f"{sound_id}.wav")
        for sound_id in BUILTIN_SOUND_IDS
    }
    return AudioServiceProfile(
        legacy_enable_sound=builtin_sounds["enable"],
        builtin_sounds=builtin_sounds,
    )


def validate_wav_file(path: Path) -> str | None:
    """检查 WAV 是否为可缩放的未压缩 PCM 格式。

    Returns:
        格式不受支持时的错误说明；受支持时返回 None。
    """
    try:
        with wave.open(str(path), "rb") as reader:
            if reader.getcomptype() != "NONE":
                return "仅支持未压缩的 PCM WAV 文件"
            if reader.getsampwidth() not in _SUPPORTED_SAMPLE_WIDTHS:
                return f"不支持的 WAV 采样位宽: {reader.getsampwidth()}"
    except Exception:
        return "无法读取 WAV 文件"
    return None


def resolve_custom_sound_path(sound: str) -> tuple[Path | None, str]:
    """校验自定义提示音路径，返回 (路径, 错误信息)。

    只接受本地磁盘上扩展名为 .wav 的未压缩 PCM WAV 文件；在任何
    文件系统访问前先拒绝 UNC、设备路径和网络映射盘。
    """
    try:
        path = Path(sound)
    except (TypeError, ValueError):
        return None, "无效的音频路径"
    if not path.is_absolute():
        return None, "请选择本地 WAV 文件"
    if not _is_local_drive_path(path):
        return None, "仅支持本地磁盘上的 WAV 文件"
    if path.suffix.lower() != ".wav":
        return None, "仅支持 .wav 文件"
    try:
        if not path.is_file():
            return None, "音频文件不存在"
    except OSError:
        return None, "无法访问音频文件"
    error = validate_wav_file(path)
    if error is not None:
        return None, error
    return path, ""


def _is_local_drive_path(path: Path) -> bool:
    """只接受本地盘符路径，拒绝 UNC、设备路径等网络路径。"""
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return False
    drive = path.drive
    if len(drive) != 2 or not drive[0].isalpha() or drive[1] != ":":
        return False
    if os.name == "nt":
        try:
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\")
        except Exception:
            return False
        # DRIVE_REMOTE = 4：拒绝映射的网络驱动器。
        if drive_type == 4:
            return False
    return True


def _scale_wav_file(source: Path, target: Path, volume: int) -> None:
    """把 WAV 的 PCM 采样按音量缩放后原子写入目标文件。

    Args:
        source: 源 WAV 文件。
        target: 目标 WAV 文件。
        volume: 音量百分比（0~100）。

    Raises:
        wave.Error: 源文件不是可解析的 PCM WAV。
        ValueError: 采样位宽不受支持。
    """
    factor = max(0, min(100, volume)) / 100.0
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        with wave.open(str(source), "rb") as reader:
            if reader.getcomptype() != "NONE":
                raise ValueError("仅支持未压缩的 PCM WAV")
            sample_width = reader.getsampwidth()
            if sample_width not in _SUPPORTED_SAMPLE_WIDTHS:
                raise ValueError(f"不支持的 WAV 采样位宽: {sample_width}")
            with wave.open(str(tmp_path), "wb") as writer:
                writer.setnchannels(reader.getnchannels())
                writer.setsampwidth(sample_width)
                writer.setframerate(reader.getframerate())
                while True:
                    chunk = reader.readframes(_SCALE_CHUNK_FRAMES)
                    if not chunk:
                        break
                    writer.writeframes(_scale_pcm_bytes(chunk, sample_width, factor))
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _scale_pcm_bytes(frames: bytes, sample_width: int, factor: float) -> bytes:
    """按采样位宽缩放一段 PCM 数据。"""
    if sample_width == 1:
        # 8-bit PCM 是无符号的，以 128 为中点缩放。
        return bytes(
            max(0, min(255, int((sample - 128) * factor + 128))) for sample in frames
        )
    if sample_width == 2:
        samples = array.array("h")
        samples.frombytes(frames)
        if sys.byteorder == "big":
            samples.byteswap()
        scaled = array.array(
            "h",
            (max(-32768, min(32767, int(value * factor))) for value in samples),
        )
        if sys.byteorder == "big":
            scaled.byteswap()
        return scaled.tobytes()
    if sample_width == 3:
        result = bytearray(len(frames))
        for offset in range(0, len(frames), 3):
            raw = frames[offset : offset + 3]
            value = int.from_bytes(raw, byteorder="little", signed=True)
            value = max(-8388608, min(8388607, int(value * factor)))
            result[offset : offset + 3] = value.to_bytes(
                3, byteorder="little", signed=True
            )
        return bytes(result)
    if sample_width == 4:
        samples = array.array("i")
        samples.frombytes(frames)
        if sys.byteorder == "big":
            samples.byteswap()
        scaled = array.array(
            "i",
            (
                max(-2147483648, min(2147483647, int(value * factor)))
                for value in samples
            ),
        )
        if sys.byteorder == "big":
            scaled.byteswap()
        return scaled.tobytes()
    raise ValueError(f"不支持的 WAV 采样位宽: {sample_width}")


class AudioService:
    """
    Service for handling audio playback.

    所有播放都会读取当前的 UserSetting：总开关关闭时一律静音，音量对所有
    提示音生效；开始/停止/完成提示音另外受各自的事件开关与音频选择控制。
    抢单成功沿用 `play_enable`（固定播放原有 enable 音效），不在设置中提供
    自定义选项，但仍然受总开关与音量控制。
    """

    def __init__(
        self,
        profile: AudioServiceProfile,
        get_setting: Callable[[], UserSetting] | None = None,
    ) -> None:
        self._profile = profile
        self._get_setting = get_setting or UserSetting
        self._cache_dir = Path(tempfile.gettempdir()) / "eer_sound_cache"
        self._cache_lock = threading.Lock()
        self._play_lock = threading.Lock()

    def play_enable(self) -> None:
        """播放抢单成功沿用的固定开始音效（只受总开关与音量控制）。"""
        try:
            setting = self._get_setting()
            if not setting.sound_enabled:
                return
            logger.debug("Playing legacy enable sound")
            self._play_resource(self._profile.legacy_enable_sound, setting.sound_volume)
        except Exception as e:
            logger.error("Failed to play legacy enable sound: {}", e)

    def play_start(self) -> None:
        """播放任务开始提示音。"""
        self._play_event(SoundEvent.START)

    def play_stop(self) -> None:
        """播放手动停止提示音。"""
        self._play_event(SoundEvent.STOP)

    def play_complete(self) -> None:
        """播放基质扫描自然完成提示音。"""
        self._play_event(SoundEvent.COMPLETE)

    def stop(self) -> bool:
        """立即停止当前正在播放的提示音。

        Returns:
            是否成功发出停止请求；失败时记录日志并返回 False。
        """
        try:
            with self._play_lock:
                winsound.PlaySound(None, 0)
            return True
        except Exception as e:
            logger.error("Failed to stop sound: {}", e)
            return False

    def preview(
        self, event: SoundEvent, sound: str | None = None
    ) -> tuple[bool, str, int | None]:
        """播放试音，遵循总开关、事件开关与当前音量。

        Args:
            event: 要试听的事件类型。
            sound: 指定要试听的音频；为空时使用当前配置的音频。

        Returns:
            (是否成功播放, 失败原因, 音频时长毫秒数)。时长无法读取时为 None，
            前端可据此在试听自然结束后恢复按钮状态。
        """
        try:
            setting = self._get_setting()
            if not setting.sound_enabled:
                return False, "提示音总开关已关闭", None
            if not self._event_enabled(setting, event):
                return False, f"{_event_label(event)}已关闭", None
            if setting.sound_volume <= 0:
                return False, "音量为 0", None
            selected = sound or self._event_sound(setting, event)
            resource = self._resolve_resource(selected)
            if resource is None:
                return False, "音频文件不存在或格式不受支持", None
            if not self._play_resource(resource, setting.sound_volume):
                return False, "播放失败，请检查音频文件", None
            return True, "", self._resource_duration_ms(resource)
        except Exception as e:
            logger.error("Failed to preview sound: {}", e)
            return False, "试音失败", None

    def _resource_duration_ms(self, resource: SoundResource) -> int | None:
        """读取音源时长（毫秒），失败时返回 None。"""
        try:
            with importlib.resources.as_file(resource.path) as file_path:
                with wave.open(str(file_path), "rb") as reader:
                    frame_rate = reader.getframerate()
                    if frame_rate <= 0:
                        logger.warning(
                            "Invalid sound frame rate {}: {}", frame_rate, resource.path
                        )
                        return None
                    return max(1, round(reader.getnframes() * 1000 / frame_rate))
        except Exception as e:
            logger.warning("Failed to read sound duration {}: {}", resource.path, e)
            return None

    def _play_event(self, event: SoundEvent) -> None:
        try:
            setting = self._get_setting()
            if not setting.sound_enabled or not self._event_enabled(setting, event):
                return
            selected = self._event_sound(setting, event)
            resource = self._resolve_resource(selected)
            if resource is None:
                logger.warning("提示音资源不可用: {} ({})", selected, event.value)
                return
            logger.debug("Playing {} sound: {}", event.value, selected)
            self._play_resource(resource, setting.sound_volume)
        except Exception as e:
            logger.error("Failed to play {} sound: {}", event.value, e)

    @staticmethod
    def _event_enabled(setting: UserSetting, event: SoundEvent) -> bool:
        match event:
            case SoundEvent.START:
                return setting.start_sound_enabled
            case SoundEvent.STOP:
                return setting.stop_sound_enabled
            case SoundEvent.COMPLETE:
                return setting.complete_sound_enabled

    @staticmethod
    def _event_sound(setting: UserSetting, event: SoundEvent) -> str:
        match event:
            case SoundEvent.START:
                return setting.start_sound
            case SoundEvent.STOP:
                return setting.stop_sound
            case SoundEvent.COMPLETE:
                return setting.complete_sound

    def _resolve_resource(self, sound: str) -> SoundResource | None:
        """解析内置音频 id 或自定义 WAV 绝对路径。"""
        builtin = self._profile.builtin_sounds.get(sound)
        if builtin is not None:
            return builtin
        path, _error = resolve_custom_sound_path(sound)
        if path is None:
            return None
        return SoundResource(path)

    def _play_resource(self, resource: SoundResource, volume: int) -> bool:
        """播放指定音源，成功进入异步播放时返回 True。"""
        if volume <= 0:
            return False
        try:
            with importlib.resources.as_file(resource.path) as file_path:
                if not file_path.exists():
                    logger.warning("Cannot play sound, file not found: {}", file_path)
                    return False
                play_path = file_path
                if volume < 100:
                    play_path = self._scaled_wav(file_path, volume)
                    if play_path is None:
                        return False
                with self._play_lock:
                    if not self._get_setting().sound_enabled:
                        return False
                    winsound.PlaySound(
                        str(play_path), winsound.SND_FILENAME | winsound.SND_ASYNC
                    )
                return True
        except Exception as e:
            logger.error("Failed to play sound: {}", e)
            return False

    def _scaled_wav(self, source: Path, volume: int) -> Path | None:
        """生成并按缓存复用缩放后的 WAV 文件。"""
        try:
            stat = source.stat()
            cache_key = hashlib.sha1(
                f"{source.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{volume}".encode()
            ).hexdigest()
            target = self._cache_dir / f"{cache_key}.wav"
            with self._cache_lock:
                if not target.exists() or validate_wav_file(target) is not None:
                    _scale_wav_file(source, target, volume)
                self._prune_cache(keep=target)
            return target
        except Exception as e:
            logger.warning(
                "Failed to scale sound {} to volume {}: {}", source, volume, e
            )
            return None

    def _prune_cache(self, keep: Path) -> None:
        """限制缩放缓存的数量与总大小，避免临时目录无限增长。"""
        try:
            entries: list[tuple[float, int, Path]] = []
            for path in self._cache_dir.glob("*.wav"):
                try:
                    stat = path.stat()
                except OSError:
                    continue
                entries.append((stat.st_mtime, stat.st_size, path))
            entries.sort(key=lambda item: item[0], reverse=True)
            ordered = [entry for entry in entries if entry[2] == keep] + [
                entry for entry in entries if entry[2] != keep
            ]
            total_bytes = 0
            kept = 0
            for _mtime, size, path in ordered:
                if kept >= _MAX_CACHE_FILES or (
                    kept > 0 and total_bytes + size > _MAX_CACHE_BYTES
                ):
                    path.unlink(missing_ok=True)
                else:
                    total_bytes += size
                    kept += 1
            deadline = time.time() - 24 * 60 * 60
            for tmp_path in self._cache_dir.glob(".*.tmp"):
                try:
                    if tmp_path.stat().st_mtime < deadline:
                        tmp_path.unlink(missing_ok=True)
                except OSError:
                    continue
        except OSError as e:
            logger.debug("Failed to prune sound cache: {}", e)


def _event_label(event: SoundEvent) -> str:
    """返回事件对应的用户可见名称。"""
    match event:
        case SoundEvent.START:
            return "开始提示音"
        case SoundEvent.STOP:
            return "停止提示音"
        case SoundEvent.COMPLETE:
            return "任务完成提示音"
