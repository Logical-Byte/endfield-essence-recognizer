import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from endfield_essence_recognizer.dependencies import (
    get_audio_service,
    get_user_setting_manager_dep,
)
from endfield_essence_recognizer.server import app
from endfield_essence_recognizer.services.audio_service import (
    BUILTIN_SOUND_IDS,
    SoundEvent,
)


@pytest.fixture
def mock_audio_service():
    service = MagicMock()
    service.preview.return_value = (True, "", 800)
    service.stop.return_value = True
    return service


@pytest.fixture
def mock_setting_manager():
    manager = MagicMock()
    manager.update_sound_enabled.return_value = True
    return manager


@pytest.fixture
def valid_wav(tmp_path: Path) -> Path:
    path = tmp_path / "custom.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 16)
    return path


@pytest.fixture
def client(mock_audio_service, mock_setting_manager):
    app.dependency_overrides[get_audio_service] = lambda: mock_audio_service
    app.dependency_overrides[get_user_setting_manager_dep] = lambda: (
        mock_setting_manager
    )
    # 不进入 lifespan：避免在 test_lifespan 之前把全局日志队列绑定到本测试的事件循环。
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_builtin_sound_ids(client):
    response = client.get("/api/audio/builtin")
    assert response.status_code == 200
    ids = response.json()["ids"]
    assert set(ids) == set(BUILTIN_SOUND_IDS)


def test_preview_sound(client, mock_audio_service):
    response = client.post(
        "/api/audio/preview", json={"event": "start", "sound": "audio1"}
    )
    assert response.status_code == 200
    assert response.json() == {"played": True, "message": "", "duration_ms": 800}
    mock_audio_service.preview.assert_called_once_with(SoundEvent.START, "audio1")


def test_preview_reports_muted(client, mock_audio_service):
    mock_audio_service.preview.return_value = (False, "提示音总开关已关闭", None)
    response = client.post(
        "/api/audio/preview", json={"event": "complete", "sound": "audio2"}
    )
    assert response.status_code == 200
    assert response.json()["played"] is False
    assert response.json()["message"] == "提示音总开关已关闭"
    assert response.json()["duration_ms"] is None


def test_stop_sound(client, mock_audio_service):
    response = client.post("/api/audio/stop")
    assert response.status_code == 200
    assert response.json() == {"stopped": True}
    mock_audio_service.stop.assert_called_once()


def test_stop_sound_reports_failure(client, mock_audio_service):
    mock_audio_service.stop.return_value = False
    response = client.post("/api/audio/stop")
    assert response.status_code == 200
    assert response.json() == {"stopped": False}
    mock_audio_service.stop.assert_called_once()


def test_set_sound_enabled(client, mock_setting_manager, mock_audio_service):
    response = client.post("/api/audio/sound_enabled", json={"enabled": False})
    assert response.status_code == 200
    assert response.json() == {"sound_enabled": False}
    mock_setting_manager.update_sound_enabled.assert_called_once_with(False)
    mock_audio_service.stop.assert_called_once()


def test_set_sound_enabled_reports_save_failure(
    client, mock_setting_manager, mock_audio_service
):
    mock_setting_manager.update_sound_enabled.return_value = False
    response = client.post("/api/audio/sound_enabled", json={"enabled": False})
    assert response.status_code == 500
    assert response.json()["detail"] == "保存提示音设置失败"
    mock_audio_service.stop.assert_not_called()


def test_select_sound_file(client, valid_wav):
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(str(valid_wav), ""),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    assert response.json() == {"path": str(valid_wav), "message": ""}


def test_select_sound_file_rejects_non_wav_content(client, tmp_path):
    invalid = tmp_path / "invalid.wav"
    invalid.write_text("not a wav file", encoding="utf-8")
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(str(invalid), ""),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    body = response.json()
    assert body["path"] is None
    assert "WAV" in body["message"]


def test_select_sound_file_rejects_malformed_chunk(client, tmp_path):
    malformed = tmp_path / "malformed.wav"
    malformed.write_bytes(
        b"RIFF"
        + (12).to_bytes(4, "little")
        + b"WAVE"
        + b"JUNK"
        + (1000).to_bytes(4, "little")
    )
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(str(malformed), ""),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    body = response.json()
    assert body["path"] is None
    assert "WAV" in body["message"]


def test_select_sound_file_cancelled(client):
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(None, ""),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    assert response.json() == {"path": None, "message": ""}


def test_select_sound_file_rejects_non_wav_extension(client, valid_wav, tmp_path):
    disguised = tmp_path / "tune.mp3"
    disguised.write_bytes(valid_wav.read_bytes())
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(str(disguised), ""),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    body = response.json()
    assert body["path"] is None
    assert ".wav" in body["message"]


def test_select_sound_file_rejects_network_path(client):
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(r"\\server\share\sound.wav", ""),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    body = response.json()
    assert body["path"] is None
    assert "本地磁盘" in body["message"]


def test_select_sound_file_reports_dialog_error(client):
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=(None, "打开文件选择框失败"),
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    assert response.json() == {"path": None, "message": "打开文件选择框失败"}
