import array
import importlib.resources
import os
import sys
import time
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Mock winsound for testing on non-Windows systems or to avoid playing sound
sys.modules["winsound"] = MagicMock()

from endfield_essence_recognizer.schemas.user_setting import UserSetting  # noqa: E402
from endfield_essence_recognizer.services.audio_service import (  # noqa: E402
    BUILTIN_SOUND_IDS,
    AudioService,
    AudioServiceProfile,
    SoundEvent,
    SoundResource,
    build_audio_service_profile,
    validate_wav_file,
)

WINSOUND_PATH = "endfield_essence_recognizer.services.audio_service.winsound"


def write_test_wav(path: Path) -> None:
    """写一个很小但非静音的 16-bit 单声道 WAV。"""
    samples = array.array("h", [10000, -10000] * 400)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(samples.tobytes())


@pytest.fixture
def profile(tmp_path: Path) -> AudioServiceProfile:
    for sound_id in ("enable", "disable", "audio1"):
        write_test_wav(tmp_path / f"{sound_id}.wav")
    return AudioServiceProfile(
        legacy_enable_sound=SoundResource(tmp_path / "enable.wav"),
        builtin_sounds={
            sound_id: SoundResource(tmp_path / f"{sound_id}.wav")
            for sound_id in ("enable", "disable", "audio1")
        },
    )


def make_service(profile: AudioServiceProfile, tmp_path: Path, **setting_fields):
    setting = UserSetting(**setting_fields)
    service = AudioService(profile, get_setting=lambda: setting)
    service._cache_dir = tmp_path / "cache"
    return service, setting


def test_audio_service_profile_files_exist():
    """默认 profile 中的全部内置音频与旧音效文件都存在。"""
    profile = build_audio_service_profile()
    assert set(profile.builtin_sounds) == set(BUILTIN_SOUND_IDS)
    resolved_paths: set[Path] = set()
    for sound_id, resource in profile.builtin_sounds.items():
        with importlib.resources.as_file(resource.path) as file_path:
            assert file_path.is_file(), f"sound file does not exist: {file_path}"
            assert file_path.name == f"{sound_id}.wav"
            resolved_paths.add(file_path.resolve())
    assert len(resolved_paths) == len(profile.builtin_sounds)
    with importlib.resources.as_file(profile.legacy_enable_sound.path) as file_path:
        assert file_path.name == "enable.wav"


@patch(WINSOUND_PATH)
def test_audio_service_play_start_uses_configured_sound(
    mock_winsound, profile, tmp_path
):
    service, _setting = make_service(
        profile, tmp_path, start_sound="audio1", sound_volume=100
    )
    service.play_start()
    mock_winsound.PlaySound.assert_called_once()
    played_path = Path(mock_winsound.PlaySound.call_args.args[0])
    assert played_path == tmp_path / "audio1.wav"


@patch(WINSOUND_PATH)
def test_audio_service_play_stop_and_complete(mock_winsound, profile, tmp_path):
    service, setting = make_service(
        profile,
        tmp_path,
        stop_sound="disable",
        complete_sound="audio1",
        complete_sound_enabled=True,
        sound_volume=100,
    )
    service.play_stop()
    assert Path(mock_winsound.PlaySound.call_args.args[0]) == tmp_path / "disable.wav"

    mock_winsound.PlaySound.reset_mock()
    service.play_complete()
    assert Path(mock_winsound.PlaySound.call_args.args[0]) == tmp_path / "audio1.wav"

    mock_winsound.PlaySound.reset_mock()
    setting.complete_sound_enabled = False
    service.play_complete()
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_complete_sound_disabled_by_default(
    mock_winsound, profile, tmp_path
):
    """完成提示音默认关闭，避免升级后第一次扫描完成突然出声。"""
    service, setting = make_service(profile, tmp_path)
    assert setting.complete_sound_enabled is False

    service.play_complete()

    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_master_switch_mutes_all(mock_winsound, profile, tmp_path):
    service, _setting = make_service(profile, tmp_path, sound_enabled=False)
    service.play_start()
    service.play_stop()
    service.play_complete()
    service.play_enable()
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_event_switches(mock_winsound, profile, tmp_path):
    service, _setting = make_service(
        profile,
        tmp_path,
        start_sound_enabled=False,
        stop_sound_enabled=False,
        complete_sound_enabled=False,
    )
    service.play_start()
    service.play_stop()
    service.play_complete()
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_play_enable_keeps_legacy_sound_and_ignores_start_settings(
    mock_winsound, profile, tmp_path
):
    """抢单成功沿用固定 enable 音效，不受开始音自定义与开始开关影响。"""
    service, _setting = make_service(
        profile,
        tmp_path,
        start_sound="audio1",
        start_sound_enabled=False,
        sound_volume=100,
    )
    service.play_enable()
    mock_winsound.PlaySound.assert_called_once()
    assert Path(mock_winsound.PlaySound.call_args.args[0]) == tmp_path / "enable.wav"


@patch(WINSOUND_PATH)
def test_audio_service_volume_scales_pcm(mock_winsound, profile, tmp_path):
    service, _setting = make_service(profile, tmp_path, sound_volume=50)
    service.play_start()
    mock_winsound.PlaySound.assert_called_once()
    scaled_path = Path(mock_winsound.PlaySound.call_args.args[0])
    assert scaled_path != tmp_path / "enable.wav"
    assert scaled_path.is_file()

    with wave.open(str(tmp_path / "enable.wav"), "rb") as wav:
        original = array.array("h")
        original.frombytes(wav.readframes(wav.getnframes()))
    with wave.open(str(scaled_path), "rb") as wav:
        scaled = array.array("h")
        scaled.frombytes(wav.readframes(wav.getnframes()))
    assert max(abs(value) for value in original) == 10000
    assert max(abs(value) for value in scaled) == 5000


@patch(WINSOUND_PATH)
def test_audio_service_volume_zero_is_silent(mock_winsound, profile, tmp_path):
    service, _setting = make_service(profile, tmp_path, sound_volume=0)
    service.play_start()
    mock_winsound.PlaySound.assert_not_called()


def test_audio_service_rebuilds_corrupt_cached_wav(profile, tmp_path):
    service, _setting = make_service(profile, tmp_path, sound_volume=50)
    scaled = service._scaled_wav(tmp_path / "enable.wav", 50)
    assert scaled is not None
    scaled.write_bytes(b"corrupt cache")
    rebuilt = service._scaled_wav(tmp_path / "enable.wav", 50)
    assert rebuilt == scaled
    assert validate_wav_file(rebuilt) is None


def test_audio_service_prunes_old_cache_and_tmp_files(profile, tmp_path):
    service, _setting = make_service(profile, tmp_path)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    files: list[Path] = []
    for index in range(40):
        path = cache_dir / f"{index}.wav"
        write_test_wav(path)
        timestamp = 1000.0 + index
        os.utime(path, (timestamp, timestamp))
        files.append(path)
    stale_tmp = cache_dir / ".stale.tmp"
    stale_tmp.write_bytes(b"x")
    stale_time = time.time() - 2 * 24 * 60 * 60
    os.utime(stale_tmp, (stale_time, stale_time))

    # 故意让 keep 成为最旧文件，验证当前音效不会被数量上限裁掉。
    service._prune_cache(keep=files[0])

    remaining = list(cache_dir.glob("*.wav"))
    assert len(remaining) == 32
    assert files[0] in remaining
    assert not stale_tmp.exists()


@patch(WINSOUND_PATH)
def test_audio_service_preview_respects_switches(mock_winsound, profile, tmp_path):
    service, setting = make_service(profile, tmp_path, sound_volume=100)
    played, message, duration_ms = service.preview(SoundEvent.START, "audio1")
    assert played is True
    assert message == ""
    assert duration_ms == 100
    assert Path(mock_winsound.PlaySound.call_args.args[0]) == tmp_path / "audio1.wav"

    mock_winsound.PlaySound.reset_mock()
    setting.sound_enabled = False
    played, message, duration_ms = service.preview(SoundEvent.START, "audio1")
    assert played is False
    assert "总开关" in message
    assert duration_ms is None
    mock_winsound.PlaySound.assert_not_called()

    setting.sound_enabled = True
    setting.start_sound_enabled = False
    played, message, duration_ms = service.preview(SoundEvent.START, "audio1")
    assert played is False
    assert "开始提示音" in message
    assert duration_ms is None
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_preview_rejects_missing_custom_file(
    mock_winsound, profile, tmp_path
):
    service, _setting = make_service(profile, tmp_path)
    missing = tmp_path / "missing.wav"
    played, message, _duration_ms = service.preview(SoundEvent.START, str(missing))
    assert played is False
    assert "不存在" in message
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_rejects_network_path_before_filesystem_access(
    mock_winsound, profile, tmp_path
):
    """UNC 路径必须在任何文件系统访问前被拒绝。"""
    service, _setting = make_service(profile, tmp_path)
    unc_path = r"\\server\share\sound.wav"
    with patch.object(
        Path,
        "is_file",
        side_effect=AssertionError("UNC path must not touch the filesystem"),
    ):
        played, message, _duration_ms = service.preview(SoundEvent.START, unc_path)
    assert played is False
    assert "不存在" in message
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_rejects_invalid_wav_content(mock_winsound, profile, tmp_path):
    invalid = tmp_path / "invalid.wav"
    invalid.write_text("not a wav file", encoding="utf-8")
    service, _setting = make_service(profile, tmp_path)
    played, message, _duration_ms = service.preview(SoundEvent.START, str(invalid))
    assert played is False
    assert "不存在" in message
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_rechecks_master_switch_before_playback(
    mock_winsound, profile, tmp_path
):
    """缩放期间关闭总开关后，不应再启动播放。"""
    service, setting = make_service(profile, tmp_path, sound_volume=50)

    def mute_while_scaling(source, volume):
        setting.sound_enabled = False
        return tmp_path / "enable.wav"

    with patch.object(service, "_scaled_wav", side_effect=mute_while_scaling):
        service.play_start()
    mock_winsound.PlaySound.assert_not_called()


@patch(WINSOUND_PATH)
def test_audio_service_stop(mock_winsound, profile, tmp_path):
    service, _setting = make_service(profile, tmp_path)
    assert service.stop() is True
    mock_winsound.PlaySound.assert_called_once_with(None, 0)


@patch("endfield_essence_recognizer.services.audio_service.logger")
@patch(WINSOUND_PATH)
def test_audio_service_stop_failure_is_logged(
    mock_winsound, mock_logger, profile, tmp_path
):
    mock_winsound.PlaySound.side_effect = Exception("Audio device error")
    service, _setting = make_service(profile, tmp_path)

    assert service.stop() is False
    mock_logger.error.assert_called()
    assert "Failed to stop sound" in mock_logger.error.call_args[0][0]


@patch("endfield_essence_recognizer.services.audio_service.logger")
def test_audio_service_preview_zero_framerate_reports_unknown_duration(
    mock_logger, profile, tmp_path
):
    zero_framerate = tmp_path / "zero.wav"
    write_test_wav(zero_framerate)
    data = bytearray(zero_framerate.read_bytes())
    data[24:28] = (0).to_bytes(4, "little")
    zero_framerate.write_bytes(data)
    service, _setting = make_service(profile, tmp_path, sound_volume=100)

    with patch(WINSOUND_PATH):
        played, message, duration_ms = service.preview(
            SoundEvent.START, str(zero_framerate)
        )

    assert played is True
    assert message == ""
    assert duration_ms is None
    mock_logger.warning.assert_called()
    assert "frame rate" in mock_logger.warning.call_args[0][0]


@patch("endfield_essence_recognizer.services.audio_service.logger")
def test_audio_service_duration_read_failure_is_logged(mock_logger, profile, tmp_path):
    service, _setting = make_service(profile, tmp_path)

    with patch(
        "endfield_essence_recognizer.services.audio_service.wave.open",
        side_effect=OSError("broken wav"),
    ):
        duration_ms = service._resource_duration_ms(
            SoundResource(tmp_path / "audio1.wav")
        )

    assert duration_ms is None
    mock_logger.warning.assert_called()
    assert "Failed to read sound duration" in mock_logger.warning.call_args[0][0]


@patch("endfield_essence_recognizer.services.audio_service.logger")
@patch(WINSOUND_PATH)
def test_audio_service_play_error_is_logged(
    mock_winsound, mock_logger, profile, tmp_path
):
    mock_winsound.PlaySound.side_effect = Exception("Audio device error")
    service, _setting = make_service(profile, tmp_path)
    service.play_start()
    mock_logger.error.assert_called()
    assert "Failed to play sound" in mock_logger.error.call_args[0][0]
