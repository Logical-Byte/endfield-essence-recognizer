"""
Loads and plays audio resources for notifications.

This is an easy single-file implementation using the `winsound` module.
Volume is implemented by scaling PCM samples into a cached temporary WAV,
so no extra audio dependency is required.
"""

from __future__ import annotations

import array
import hashlib
import importlib.resources
import importlib.resources.abc as importlib_abc
import sys
import tempfile
import threading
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


def _scale_wav_file(source: Path, target: Path, volume: int) -> None:
    """把 WAV 的 PCM 采样按音量缩放后写入目标文件。

    Args:
        source: 源 WAV 文件。
        target: 目标 WAV 文件。
        volume: 音量百分比（0~100）。

    Raises:
        wave.Error: 源文件不是可解析的 PCM WAV。
        ValueError: 采样位宽不受支持。
    """
    factor = max(0, min(100, volume)) / 100.0
    with wave.open(str(source), "rb") as reader:
        if reader.getcomptype() != "NONE":
            raise ValueError("仅支持未压缩的 PCM WAV")
        channels = reader.getnchannels()
        sample_width = reader.getsampwidth()
        frame_rate = reader.getframerate()
        frames = reader.readframes(reader.getnframes())

    scaled = _scale_pcm_bytes(frames, sample_width, factor)

    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width)
        writer.setframerate(frame_rate)
        writer.writeframes(scaled)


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

    def play_enable(self) -> None:
        """播放抢单成功沿用的固定开始音效（只受总开关与音量控制）。"""
        setting = self._get_setting()
        if not setting.sound_enabled:
            return
        logger.debug("Playing legacy enable sound")
        self._play_resource(self._profile.legacy_enable_sound, setting.sound_volume)

    def play_start(self) -> None:
        """播放任务开始提示音。"""
        self._play_event(SoundEvent.START)

    def play_stop(self) -> None:
        """播放手动停止提示音。"""
        self._play_event(SoundEvent.STOP)

    def play_complete(self) -> None:
        """播放基质扫描自然完成提示音。"""
        self._play_event(SoundEvent.COMPLETE)

    def preview(self, event: SoundEvent, sound: str | None = None) -> tuple[bool, str]:
        """播放试音，遵循总开关、事件开关与当前音量。

        Args:
            event: 要试听的事件类型。
            sound: 指定要试听的音频；为空时使用当前配置的音频。

        Returns:
            (是否成功播放, 失败原因)。
        """
        setting = self._get_setting()
        if not setting.sound_enabled:
            return False, "提示音总开关已关闭"
        if not self._event_enabled(setting, event):
            return False, f"{_event_label(event)}已关闭"
        if setting.sound_volume <= 0:
            return False, "音量为 0"
        selected = sound or self._event_sound(setting, event)
        resource = self._resolve_resource(selected)
        if resource is None:
            return False, "音频文件不存在或格式不受支持"
        if not self._play_resource(resource, setting.sound_volume):
            return False, "播放失败，请检查音频文件"
        return True, ""

    def _play_event(self, event: SoundEvent) -> None:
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
        path = Path(sound)
        if not path.is_absolute():
            return None
        if path.suffix.lower() != ".wav" or not path.is_file():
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
                if not target.exists():
                    _scale_wav_file(source, target, volume)
            return target
        except Exception as e:
            logger.warning(
                "Failed to scale sound {} to volume {}: {}", source, volume, e
            )
            return None


def _event_label(event: SoundEvent) -> str:
    """返回事件对应的用户可见名称。"""
    match event:
        case SoundEvent.START:
            return "开始提示音"
        case SoundEvent.STOP:
            return "停止提示音"
        case SoundEvent.COMPLETE:
            return "任务完成提示音"
