from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from endfield_essence_recognizer.dependencies import get_system_service
from endfield_essence_recognizer.schemas.changelog import (
    ChangelogEntry,
    ChangelogSection,
)
from endfield_essence_recognizer.server import app
from endfield_essence_recognizer.services.system_service import SystemService


@pytest.fixture
def mock_system_service():
    service = MagicMock(spec=SystemService)
    return service


@pytest.fixture
def client(mock_system_service):
    app.dependency_overrides[get_system_service] = lambda: mock_system_service
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_exit_endpoint(client, mock_system_service):
    """Test POST /api/exit."""
    response = client.post("/api/exit")
    assert response.status_code == 200
    assert mock_system_service.exit_application.called


def test_window_resize_endpoint(client, mock_system_service):
    """Test POST /api/window/resize."""
    response = client.post("/api/window/resize", json={"width": 1280, "height": 720})

    assert response.status_code == 200
    mock_system_service.resize_window.assert_called_once_with(1280, 720)


def test_window_resize_endpoint_rejects_invalid_size(client, mock_system_service):
    """越界尺寸由请求体校验拦下，不会传到窗口层。"""
    response = client.post("/api/window/resize", json={"width": 10, "height": 10})

    assert response.status_code == 422
    assert not mock_system_service.resize_window.called


def test_changelog_endpoint_returns_entries(client, monkeypatch):
    """更新日志接口返回本地解析结果，不触发网络请求。"""
    entries = [
        ChangelogEntry(
            version="1.2.3",
            date="2026-01-02",
            sections=[ChangelogSection(title="新增", items=["新功能"])],
        )
    ]
    monkeypatch.setattr(
        "endfield_essence_recognizer.api.routes.system.load_changelog",
        lambda: entries,
    )

    response = client.get("/api/changelog")

    assert response.status_code == 200
    assert response.json()["entries"] == [
        {
            "version": "1.2.3",
            "date": "2026-01-02",
            "unreleased": False,
            "sections": [{"title": "新增", "items": ["新功能"]}],
        }
    ]


def test_changelog_endpoint_returns_500_when_file_unreadable(client, monkeypatch):
    """更新日志读取失败时返回错误，不能伪装成空日志。"""

    def fail_to_read():
        raise OSError("CHANGELOG.md 无法读取")

    monkeypatch.setattr(
        "endfield_essence_recognizer.api.routes.system.load_changelog",
        fail_to_read,
    )

    response = client.get("/api/changelog")

    assert response.status_code == 500
    assert response.json()["detail"] == "读取更新日志失败"
