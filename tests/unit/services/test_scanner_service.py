import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from endfield_essence_recognizer.core.scanner.engine import (
    OneTimeRecognitionEngine,
    ScannerEngine,
)
from endfield_essence_recognizer.services.scanner_service import ScannerService


def test_scanner_service_start_scan():
    """
    Test starting the scanner service.

    Verifies that start_scan() correctly spawns a thread and calls execute().
    """
    # Event used to signal that the worker thread has actually started executing
    execute_called = threading.Event()
    # Event used to block the worker thread so we can test the 'is_running' state
    block_execute = threading.Event()

    def mock_execute(stop_event):
        execute_called.set()  # Tell the main test thread we started
        block_execute.wait()  # Wait here until the test tells us to finish

    mock_scanner = MagicMock()
    mock_scanner.execute = mock_execute
    service = ScannerService()

    assert not service.is_running()
    service.start_scan(scanner_factory=lambda: mock_scanner)

    # Wait for the worker thread to reach the execute_called.set() line
    assert execute_called.wait(timeout=1.0)
    assert service.is_running()

    # We must unblock the mock_execute function, otherwise stop_scan()
    # will hang forever while trying to join() the thread.
    block_execute.set()
    service.stop_scan()
    assert not service.is_running()


def test_scanner_service_toggle_scan():
    """
    Test toggling the scanner service.

    Verifies that toggle_scan() switches between running and stopped states.
    """
    execute_called = threading.Event()
    block_execute = threading.Event()

    def mock_execute(stop_event):
        execute_called.set()
        block_execute.wait()

    mock_scanner = MagicMock()
    mock_scanner.execute = mock_execute
    service = ScannerService()

    # First toggle: Start the scan
    service.toggle_scan(scanner_factory=lambda: mock_scanner)
    assert execute_called.wait(timeout=1.0)
    assert service.is_running()

    # Second toggle: Stop the scan
    # We unblock the worker so the join() inside toggle_scan can complete
    block_execute.set()
    service.toggle_scan(scanner_factory=lambda: mock_scanner)
    assert not service.is_running()
    assert service._stop_event.is_set()


def test_scanner_service_already_running():
    """
    Test starting the scanner service when it's already active.

    Verifies that multiple calls to start_scan() do not spawn multiple threads.
    """
    execute_event = threading.Event()
    block_event = threading.Event()

    mock_scanner = MagicMock()

    def side_effect(stop_event):
        execute_event.set()
        block_event.wait()

    mock_scanner.execute.side_effect = side_effect

    service = ScannerService()

    # Start the first time
    service.start_scan(scanner_factory=lambda: mock_scanner)
    assert execute_event.wait(timeout=1.0)

    # Calling it again while the first one is blocked should do nothing
    service.start_scan(scanner_factory=lambda: mock_scanner)

    # Verify that mock_scanner.execute was only called once
    assert mock_scanner.execute.call_count == 1

    # Cleanup
    block_event.set()
    service.stop_scan()


def test_scanner_service_does_not_start_while_stopping():
    execute_started = threading.Event()
    allow_exit = threading.Event()
    stop_entered = threading.Event()

    first_scanner = MagicMock()
    second_scanner = MagicMock()

    def first_execute(stop_event):
        execute_started.set()
        allow_exit.wait()

    first_scanner.execute.side_effect = first_execute

    service = ScannerService()
    service.start_scan(scanner_factory=lambda: first_scanner)
    assert execute_started.wait(timeout=1.0)

    def stop_service():
        stop_entered.set()
        service.stop_scan()

    stopper = threading.Thread(target=stop_service)
    stopper.start()
    assert stop_entered.wait(timeout=1.0)
    deadline = time.monotonic() + 1.0
    while not service._stopping and time.monotonic() < deadline:
        time.sleep(0.01)
    assert service._stopping

    service.start_scan(scanner_factory=lambda: second_scanner)
    second_scanner.execute.assert_not_called()

    allow_exit.set()
    stopper.join(timeout=1.0)
    assert not stopper.is_alive()
    assert not service.is_running()


def _wait_until_not_running(service: ScannerService) -> None:
    deadline = time.monotonic() + 2.0
    while service.is_running() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not service.is_running()


def test_scanner_service_plays_start_and_complete_for_natural_finish():
    """基质扫描自然跑完：播放开始音与完成音，不播放停止音。"""
    audio_service = MagicMock()
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()

    scanner.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    _wait_until_not_running(service)

    audio_service.play_start.assert_called_once()
    audio_service.play_complete.assert_called_once()
    audio_service.play_stop.assert_not_called()


def test_scanner_service_plays_start_before_worker_executes():
    """开始提示音应先于工作线程执行。"""
    events: list[str] = []
    audio_service = MagicMock()
    audio_service.play_start.side_effect = lambda: events.append("start")
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()
        events.append("execute")

    scanner.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    _wait_until_not_running(service)

    assert events.index("start") < events.index("execute")


def test_scanner_service_manual_stop_plays_stop_instead_of_complete():
    """手动停止：只播放停止音，不播放完成音。"""
    audio_service = MagicMock()
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()
        stop_event.wait()

    scanner.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    service.stop_scan()

    audio_service.play_start.assert_called_once()
    audio_service.play_stop.assert_called_once()
    audio_service.play_complete.assert_not_called()


def test_scanner_service_plays_stop_even_if_worker_join_times_out():
    """join 超时也应播放停止音。"""
    audio_service = MagicMock()
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()
    release_worker = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()
        release_worker.wait()

    scanner.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    with patch.object(threading.Thread, "join", return_value=None):
        service.stop_scan()
    audio_service.play_stop.assert_called_once()
    release_worker.set()
    _wait_until_not_running(service)


def test_scanner_service_stop_during_completion_callback_skips_complete():
    """同步回调期间收到停止请求时，不应再播放完成音。"""
    audio_service = MagicMock()
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()

    scanner.execute.side_effect = mock_execute
    service._on_scan_complete = lambda _engine: service._stop_event.set()

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    _wait_until_not_running(service)

    audio_service.play_complete.assert_not_called()


def test_scanner_service_play_start_failure_does_not_block_scan():
    """开始音异常不应阻断扫描线程启动，也不应污染后续启动。"""
    audio_service = MagicMock()
    audio_service.play_start.side_effect = RuntimeError("boom")
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()

    scanner.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    _wait_until_not_running(service)

    second_scanner = MagicMock(spec=ScannerEngine)
    second_started = threading.Event()
    second_scanner.execute.side_effect = lambda stop_event: second_started.set()
    service.start_scan(scanner_factory=lambda: second_scanner)
    assert second_started.wait(timeout=1.0)
    _wait_until_not_running(service)


def test_scanner_service_stop_after_completion_claim_does_not_play_stop():
    """完成音已被线程认领后，再调 stop_scan 不应播放停止音。"""
    audio_service = MagicMock()
    complete_started = threading.Event()
    complete_finished = threading.Event()
    release_complete = threading.Event()

    def fake_play_complete():
        complete_started.set()
        release_complete.wait()
        complete_finished.set()

    audio_service.play_complete.side_effect = fake_play_complete
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    scanner.execute.side_effect = lambda stop_event: None

    service.start_scan(scanner_factory=lambda: scanner)
    assert complete_started.wait(timeout=1.0)
    service.stop_scan()
    audio_service.play_stop.assert_not_called()
    release_complete.set()
    assert complete_finished.wait(timeout=1.0)


def test_scanner_service_single_recognition_does_not_play_complete():
    """单次识别自然结束时不播放完成音。"""
    audio_service = MagicMock()
    service = ScannerService(audio_service=audio_service)
    engine = MagicMock(spec=OneTimeRecognitionEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()

    engine.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: engine)
    assert execute_started.wait(timeout=1.0)
    _wait_until_not_running(service)

    audio_service.play_start.assert_called_once()
    audio_service.play_complete.assert_not_called()


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_scanner_service_exception_does_not_play_complete():
    """引擎异常退出时不播放完成音。"""
    audio_service = MagicMock()
    service = ScannerService(audio_service=audio_service)
    scanner = MagicMock(spec=ScannerEngine)
    execute_started = threading.Event()

    def mock_execute(stop_event):
        execute_started.set()
        raise RuntimeError("boom")

    scanner.execute.side_effect = mock_execute

    service.start_scan(scanner_factory=lambda: scanner)
    assert execute_started.wait(timeout=1.0)
    _wait_until_not_running(service)

    audio_service.play_complete.assert_not_called()
