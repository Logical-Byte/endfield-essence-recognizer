from collections.abc import Callable

from fastapi import Depends

from endfield_essence_recognizer.core.delivery_claimer.engine import (
    DeliveryClaimerEngine,
)
from endfield_essence_recognizer.core.interfaces import ImageSource, WindowActions
from endfield_essence_recognizer.core.layout.base import ResolutionProfile
from endfield_essence_recognizer.core.layout.factory import (
    build_resolution_profile,
)
from endfield_essence_recognizer.core.recognition import (
    AbandonStatusRecognizer,
    AttributeLevelRecognizer,
    AttributeRecognizer,
    DeliveryJobRewardRecognizer,
    DeliverySceneRecognizer,
    LockStatusRecognizer,
    RarityRecognizer,
    SkipMarkerDetector,
    UISceneRecognizer,
)
from endfield_essence_recognizer.core.scanner.context import (
    ScannerContext,
)
from endfield_essence_recognizer.core.scanner.engine import (
    DraggableScannerEngine,
    OneTimeRecognitionEngine,
    ScannerEngine,
)
from endfield_essence_recognizer.core.window import WindowManager
from endfield_essence_recognizer.core.window.adapter import WindowActionsAdapter
from endfield_essence_recognizer.core.window.scaling import (
    compute_logical_size,
    create_scaling_wrappers,
)
from endfield_essence_recognizer.exceptions import WindowNotFoundError
from endfield_essence_recognizer.game_data.static_game_data import StaticGameData
from endfield_essence_recognizer.services.audio_service import AudioService
from endfield_essence_recognizer.services.user_setting_manager import UserSettingManager
from endfield_essence_recognizer.utils.log import logger

from .recognition import (
    get_abandon_status_recognizer_dep,
    get_attribute_level_recognizer_dep,
    get_attribute_recognizer_dep,
    get_delivery_job_reward_recognizer_dep,
    get_delivery_scene_recognizer_dep,
    get_lock_status_recognizer_dep,
    get_rarity_recognizer_dep,
    get_skip_marker_detector_dep,
    get_ui_scene_recognizer_dep,
)
from .services import (
    get_audio_service,
    get_static_game_data,
)
from .settings import (
    get_user_setting_manager_dep,
)
from .window import get_game_window_manager


def _build_resolution_profile(window_manager: WindowManager) -> ResolutionProfile:
    """根据窗口当前内容区尺寸构造分辨率布局配置。"""
    w, h = window_manager.get_client_size()
    source_label = window_manager.source_label
    if source_label is not None:
        logger.info("已连接游戏窗口: {} ({}x{})", source_label, w, h)
    logical_w, logical_h, _ = compute_logical_size(w, h)
    return build_resolution_profile(logical_w, logical_h)


def get_resolution_profile_dep(
    window_manager: WindowManager = Depends(get_game_window_manager),
) -> ResolutionProfile:
    """
    FastAPI dependency: The layout configuration corresponding to the current game window resolution.

    Raises:
        WindowNotFoundError: If the target window is not found.
        ValueError: If the screen width or height is not a positive integer.
    """
    return _build_resolution_profile(window_manager)


def get_resolution_profile() -> ResolutionProfile:
    """
    A non-dependency version of get_resolution_profile_dep.
    """
    return get_resolution_profile_dep(window_manager=get_game_window_manager())


def get_scanner_context_dep(
    attr_recognizer: AttributeRecognizer = Depends(get_attribute_recognizer_dep),
    attr_level_recognizer: AttributeLevelRecognizer = Depends(
        get_attribute_level_recognizer_dep
    ),
    abandon_status_recognizer: AbandonStatusRecognizer = Depends(
        get_abandon_status_recognizer_dep
    ),
    lock_status_recognizer: LockStatusRecognizer = Depends(
        get_lock_status_recognizer_dep
    ),
    skip_marker_detector: SkipMarkerDetector = Depends(get_skip_marker_detector_dep),
    rarity_recognizer: RarityRecognizer = Depends(get_rarity_recognizer_dep),
    ui_scene_recognizer: UISceneRecognizer = Depends(get_ui_scene_recognizer_dep),
    static_data: StaticGameData = Depends(get_static_game_data),
) -> ScannerContext:
    """
    Get a ScannerContext instance.
    """
    return ScannerContext(
        attr_recognizer=attr_recognizer,
        attr_level_recognizer=attr_level_recognizer,
        abandon_status_recognizer=abandon_status_recognizer,
        lock_status_recognizer=lock_status_recognizer,
        skip_marker_detector=skip_marker_detector,
        rarity_recognizer=rarity_recognizer,
        ui_scene_recognizer=ui_scene_recognizer,
        static_game_data=static_data,
    )


def _prepare_scaling_components(
    window_manager: WindowManager,
) -> tuple[ImageSource, WindowActions, ResolutionProfile]:
    """在真正启动任务后准备窗口，并创建与该窗口绑定的一组缩放组件。"""
    window_manager.prepare_for_automation()
    profile = _build_resolution_profile(window_manager)
    adapter = WindowActionsAdapter(window_manager)
    image_source, window_actions = create_scaling_wrappers(adapter, adapter)
    return image_source, window_actions, profile


def _create_scanner_engine(
    ctx: ScannerContext,
    window_manager: WindowManager,
    user_setting_manager: UserSettingManager,
) -> ScannerEngine:
    """
    Create a ScannerEngine with scaling middleware.

    If auto_page_flip is enabled in user settings, returns a DraggableScannerEngine
    that supports automatic page flipping via drag operations.
    """
    image_source, window_actions, profile = _prepare_scaling_components(window_manager)
    window_content_kind = window_manager.content_kind
    if window_content_kind is None:
        raise WindowNotFoundError(window_manager.supported_titles, "窗口已不可用")

    # Check if auto page flip is enabled
    user_setting = user_setting_manager.get_user_setting()
    if user_setting.auto_page_flip:
        return DraggableScannerEngine(
            ctx=ctx,
            image_source=image_source,
            window_actions=window_actions,
            user_setting_manager=user_setting_manager,
            profile=profile,
            window_content_kind=window_content_kind,
        )

    return ScannerEngine(
        ctx=ctx,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=user_setting_manager,
        profile=profile,
        window_content_kind=window_content_kind,
    )


def get_scanner_engine_factory_dep(
    ctx: ScannerContext = Depends(get_scanner_context_dep),
    window_manager: WindowManager = Depends(get_game_window_manager),
    user_setting_manager: UserSettingManager = Depends(get_user_setting_manager_dep),
) -> Callable[[], ScannerEngine]:
    """返回扫描引擎工厂；只有真正启动任务时才准备窗口并构造引擎。"""

    def factory() -> ScannerEngine:
        return _create_scanner_engine(
            ctx=ctx,
            window_manager=window_manager,
            user_setting_manager=user_setting_manager,
        )

    return factory


def _create_one_time_recognition_engine(
    ctx: ScannerContext,
    window_manager: WindowManager,
    user_setting_manager: UserSettingManager,
) -> OneTimeRecognitionEngine:
    """
    Create a OneTimeRecognitionEngine with scaling middleware.
    """
    image_source, window_actions, profile = _prepare_scaling_components(window_manager)
    return OneTimeRecognitionEngine(
        ctx=ctx,
        image_source=image_source,
        window_actions=window_actions,
        user_setting_manager=user_setting_manager,
        profile=profile,
    )


def get_one_time_recognition_engine_factory_dep(
    ctx: ScannerContext = Depends(get_scanner_context_dep),
    window_manager: WindowManager = Depends(get_game_window_manager),
    user_setting_manager: UserSettingManager = Depends(get_user_setting_manager_dep),
) -> Callable[[], OneTimeRecognitionEngine]:
    """返回单次识别引擎工厂；只有真正启动任务时才准备窗口并构造引擎。"""

    def factory() -> OneTimeRecognitionEngine:
        return _create_one_time_recognition_engine(
            ctx=ctx,
            window_manager=window_manager,
            user_setting_manager=user_setting_manager,
        )

    return factory


def _create_delivery_claimer_engine(
    window_manager: WindowManager,
    delivery_scene_recognizer: DeliverySceneRecognizer,
    delivery_job_reward_recognizer: DeliveryJobRewardRecognizer,
    audio_service: AudioService,
) -> DeliveryClaimerEngine:
    """
    Create a DeliveryClaimerEngine with scaling middleware.
    """
    image_source, window_actions, profile = _prepare_scaling_components(window_manager)
    return DeliveryClaimerEngine(
        image_source=image_source,
        window_actions=window_actions,
        profile=profile,
        delivery_scene_recognizer=delivery_scene_recognizer,
        delivery_job_reward_recognizer=delivery_job_reward_recognizer,
        audio_service=audio_service,
    )


def get_delivery_claimer_engine_factory_dep(
    window_manager: WindowManager = Depends(get_game_window_manager),
    delivery_scene_recognizer: DeliverySceneRecognizer = Depends(
        get_delivery_scene_recognizer_dep
    ),
    delivery_job_reward_recognizer: DeliveryJobRewardRecognizer = Depends(
        get_delivery_job_reward_recognizer_dep
    ),
    audio_service: AudioService = Depends(get_audio_service),
) -> Callable[[], DeliveryClaimerEngine]:
    """返回自动抢单引擎工厂；只有真正启动任务时才准备窗口并构造引擎。"""

    def factory() -> DeliveryClaimerEngine:
        return _create_delivery_claimer_engine(
            window_manager=window_manager,
            delivery_scene_recognizer=delivery_scene_recognizer,
            delivery_job_reward_recognizer=delivery_job_reward_recognizer,
            audio_service=audio_service,
        )

    return factory
