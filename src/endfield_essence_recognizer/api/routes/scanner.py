import asyncio
from collections.abc import Callable

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from endfield_essence_recognizer.core.interfaces import AutomationEngine
from endfield_essence_recognizer.core.scanner.engine import (
    OneTimeRecognitionEngine,
    ScannerEngine,
)
from endfield_essence_recognizer.dependencies import (
    get_delivery_claimer_engine_factory_dep,
    get_one_time_recognition_engine_factory_dep,
    get_scanner_engine_factory_dep,
    get_scanner_service,
    require_game_or_webview_is_active,
    require_game_window_exists,
)
from endfield_essence_recognizer.schemas.scanner import (
    TaskType,
    WeaponEssenceCounts,
    WeaponEssenceData,
)
from endfield_essence_recognizer.services.scanner_service import ScannerService

router = APIRouter(prefix="", tags=["scanner"])


class ToggleScanningRequest(BaseModel):
    task_type: TaskType


@router.post(
    "/recognize_once",
    dependencies=[
        Depends(require_game_or_webview_is_active),
        Depends(require_game_window_exists),
    ],
)
async def recognize_once(
    engine_factory: Callable[[], OneTimeRecognitionEngine] = Depends(
        get_one_time_recognition_engine_factory_dep
    ),
    scanner_service: ScannerService = Depends(get_scanner_service),
) -> None:
    await asyncio.to_thread(scanner_service.start_scan, engine_factory)


@router.post(
    "/start_scanning",
    dependencies=[
        Depends(require_game_or_webview_is_active),
        Depends(require_game_window_exists),
    ],
)
async def start_scanning(
    scanner_factory: Callable[[], ScannerEngine] = Depends(
        get_scanner_engine_factory_dep
    ),
    scanner_service: ScannerService = Depends(get_scanner_service),
) -> None:
    await asyncio.to_thread(scanner_service.toggle_scan, scanner_factory)


@router.post(
    "/toggle_scanning",
    dependencies=[
        Depends(require_game_or_webview_is_active),
        Depends(require_game_window_exists),
    ],
)
async def toggle_scanning(
    request: ToggleScanningRequest,
    scanner_service: ScannerService = Depends(get_scanner_service),
    essence_factory: Callable[[], ScannerEngine] = Depends(
        get_scanner_engine_factory_dep
    ),
    delivery_factory: Callable[[], AutomationEngine] = Depends(
        get_delivery_claimer_engine_factory_dep
    ),
) -> None:
    def get_engine_factory() -> Callable[[], AutomationEngine]:
        match request.task_type:
            case TaskType.ESSENCE:
                return essence_factory
            case TaskType.DELIVERY_CLAIM:
                return delivery_factory
            case _:
                raise ValueError(f"Unsupported task type: {request.task_type}")

    await asyncio.to_thread(scanner_service.toggle_scan, get_engine_factory())


@router.get("/weapon_essence_counts")
async def get_weapon_essence_counts(
    scanner_service: ScannerService = Depends(get_scanner_service),
) -> WeaponEssenceCounts:
    """
    获取扫描的武器基质数量统计

    -> WeaponEssenceCounts(counts: dict[武器ID, 数量])
    """
    return WeaponEssenceCounts(counts=scanner_service.get_weapon_essence_counts())


@router.get("/weapon_essence_data")
async def get_weapon_essence_data(
    scanner_service: ScannerService = Depends(get_scanner_service),
) -> WeaponEssenceData:
    """
    获取武器基质完整数据（包括等级）

    -> WeaponEssenceData(counts: dict[武器ID, 数量], levels: dict[武器ID, (等级1, 等级2, 等级3)])
    """
    return scanner_service.get_weapon_essence_data()


@router.get("/scanning_status")
async def get_scanning_status(
    scanner_service: ScannerService = Depends(get_scanner_service),
) -> dict[str, bool]:
    return {"is_running": scanner_service.is_running()}
