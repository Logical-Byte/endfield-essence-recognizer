from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from endfield_essence_recognizer.core.scanner.engine import ScannerEngine
from endfield_essence_recognizer.dependencies import (
    get_delivery_claimer_engine_factory_dep,
    get_game_window_manager,
    get_one_time_recognition_engine_factory_dep,
    get_scanner_context_dep,
    get_scanner_engine_factory_dep,
    get_scanner_service,
    get_user_setting_manager_dep,
    require_game_or_webview_is_active,
    require_game_window_exists,
)
from endfield_essence_recognizer.server import app
from endfield_essence_recognizer.services.scanner_service import ScannerService


@pytest.fixture
def mock_scanner_service():
    """Mock ScannerService to avoid starting real threads."""
    service = ScannerService()
    service.start_scan = MagicMock()
    service.stop_scan = MagicMock()
    service.toggle_scan = MagicMock()
    service.is_running = MagicMock(return_value=False)
    return service


@pytest.fixture
def client(mock_scanner_service):
    """FastAPI TestClient with overridden dependencies."""
    app.dependency_overrides[get_scanner_service] = lambda: mock_scanner_service
    # Mock engines to avoid real initialization
    # use explicit lambdas to avoid fastapi caching MagicMock instance
    app.dependency_overrides[get_scanner_engine_factory_dep] = lambda: (
        lambda: MagicMock()
    )
    app.dependency_overrides[get_one_time_recognition_engine_factory_dep] = lambda: (
        lambda: MagicMock()
    )
    app.dependency_overrides[get_delivery_claimer_engine_factory_dep] = lambda: (
        lambda: MagicMock()
    )

    # Bypass window checks
    app.dependency_overrides[require_game_window_exists] = lambda: None
    app.dependency_overrides[require_game_or_webview_is_active] = lambda: None

    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_recognize_once_endpoint(client, mock_scanner_service):
    """Test POST /api/recognize_once."""
    response = client.post("/api/recognize_once")
    assert response.status_code == 200
    assert mock_scanner_service.start_scan.called


def test_start_scanning_endpoint(client, mock_scanner_service):
    """Test POST /api/start_scanning."""
    response = client.post("/api/start_scanning")
    # This is the original endpoint used by the frontend
    assert response.status_code == 200
    assert mock_scanner_service.toggle_scan.called


def test_toggle_scanning_essence(client, mock_scanner_service):
    """Test POST /api/toggle_scanning for essence."""
    response = client.post("/api/toggle_scanning", json={"task_type": "essence"})
    assert response.status_code == 200
    assert mock_scanner_service.toggle_scan.called


def test_toggle_scanning_delivery(client, mock_scanner_service):
    """Test POST /api/toggle_scanning for delivery_claim."""
    response = client.post("/api/toggle_scanning", json={"task_type": "delivery_claim"})
    assert response.status_code == 200
    assert mock_scanner_service.toggle_scan.called


def test_toggle_scanning_invalid(client):
    """Test POST /api/toggle_scanning with invalid task type."""
    response = client.post("/api/toggle_scanning", json={"task_type": "invalid"})
    assert response.status_code == 422


@pytest.fixture
def deferred_prepare_client():
    """保留真实引擎工厂，只替换叶子依赖，用于验证准备时机。"""
    service = MagicMock()
    manager = MagicMock()
    manager.source_label = "云·终末地浏览器窗口"
    manager.get_client_size.return_value = (1280, 720)
    setting_manager = MagicMock()
    setting_manager.get_user_setting.return_value = SimpleNamespace(
        auto_page_flip=False
    )

    app.dependency_overrides[get_scanner_service] = lambda: service
    app.dependency_overrides[get_game_window_manager] = lambda: manager
    app.dependency_overrides[get_scanner_context_dep] = lambda: MagicMock()
    app.dependency_overrides[get_user_setting_manager_dep] = lambda: setting_manager
    # 自动抢单工厂与 essence 工厂一样依赖窗口；此处只验证 essence 路径。
    app.dependency_overrides[get_delivery_claimer_engine_factory_dep] = lambda: (
        lambda: MagicMock()
    )
    app.dependency_overrides[require_game_window_exists] = lambda: None
    app.dependency_overrides[require_game_or_webview_is_active] = lambda: None

    try:
        with TestClient(app) as client:
            yield client, service, manager
    finally:
        app.dependency_overrides.clear()


def test_start_scanning_defers_preparation_until_factory_invoked(
    deferred_prepare_client,
):
    client, service, manager = deferred_prepare_client

    response = client.post("/api/start_scanning")

    assert response.status_code == 200
    service.toggle_scan.assert_called_once()
    factory = service.toggle_scan.call_args.args[0]
    manager.prepare_for_automation.assert_not_called()

    engine = factory()

    manager.prepare_for_automation.assert_called_once()
    assert isinstance(engine, ScannerEngine)


def test_recognize_once_does_not_prepare_while_start_is_skipped(
    deferred_prepare_client,
):
    client, service, manager = deferred_prepare_client

    response = client.post("/api/recognize_once")

    assert response.status_code == 200
    service.start_scan.assert_called_once()
    manager.prepare_for_automation.assert_not_called()


def test_toggle_scanning_stop_path_does_not_prepare(deferred_prepare_client):
    client, service, manager = deferred_prepare_client

    response = client.post("/api/toggle_scanning", json={"task_type": "essence"})

    assert response.status_code == 200
    service.toggle_scan.assert_called_once()
    manager.prepare_for_automation.assert_not_called()
