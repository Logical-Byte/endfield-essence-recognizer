from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from endfield_essence_recognizer.dependencies import (
    get_audio_service,
    get_user_setting_manager_dep,
)
from endfield_essence_recognizer.server import app
from endfield_essence_recognizer.services.audio_service import SoundEvent


@pytest.fixture
def mock_audio_service():
    service = MagicMock()
    service.preview.return_value = (True, "")
    return service


@pytest.fixture
def mock_setting_manager():
    return MagicMock()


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
    assert {"enable", "disable", "audio1", "audio6"} <= set(ids)


def test_preview_sound(client, mock_audio_service):
    response = client.post(
        "/api/audio/preview", json={"event": "start", "sound": "audio1"}
    )
    assert response.status_code == 200
    assert response.json() == {"played": True, "message": ""}
    mock_audio_service.preview.assert_called_once_with(SoundEvent.START, "audio1")


def test_preview_reports_muted(client, mock_audio_service):
    mock_audio_service.preview.return_value = (False, "提示音总开关已关闭")
    response = client.post(
        "/api/audio/preview", json={"event": "complete", "sound": "audio2"}
    )
    assert response.status_code == 200
    assert response.json()["played"] is False
    assert response.json()["message"] == "提示音总开关已关闭"


def test_set_sound_enabled(client, mock_setting_manager):
    response = client.post("/api/audio/sound_enabled", json={"enabled": False})
    assert response.status_code == 200
    assert response.json() == {"sound_enabled": False}
    mock_setting_manager.update_sound_enabled.assert_called_once_with(False)


def test_select_sound_file(client):
    with patch(
        "endfield_essence_recognizer.api.routes.audio._pick_wav_file",
        return_value=r"C:\sounds\custom.wav",
    ):
        response = client.post("/api/audio/select_file")
    assert response.status_code == 200
    assert response.json() == {"path": r"C:\sounds\custom.wav"}
