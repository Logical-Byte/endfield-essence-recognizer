from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from endfield_essence_recognizer.dependencies import (
    get_audio_service,
    get_user_setting_manager_dep,
)
from endfield_essence_recognizer.services.audio_service import (
    BUILTIN_SOUND_IDS,
    AudioService,
    SoundEvent,
    resolve_custom_sound_path,
)
from endfield_essence_recognizer.utils.log import logger

if TYPE_CHECKING:
    from endfield_essence_recognizer.services.user_setting_manager import (
        UserSettingManager,
    )

router = APIRouter(prefix="/audio", tags=["audio"])

_OPEN_FILE_FLAGS = 0x00000008 | 0x00000004 | 0x00000800 | 0x00001000 | 0x00080000
# OFN_NOCHANGEDIR | OFN_HIDEREADONLY | OFN_PATHMUSTEXIST |
# OFN_FILEMUSTEXIST | OFN_EXPLORER


class _OpenFileNameW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD),
        ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE),
        ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR),
        ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD),
        ("lpstrFile", wintypes.LPWSTR),
        ("nMaxFile", wintypes.DWORD),
        ("lpstrFileTitle", wintypes.LPWSTR),
        ("nMaxFileTitle", wintypes.DWORD),
        ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR),
        ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD),
        ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR),
        ("lCustData", wintypes.LPARAM),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", ctypes.c_void_p),
        ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


def _pick_wav_file() -> tuple[str | None, str]:
    """打开 Windows 原生文件选择框，返回 (路径, 错误信息)。"""
    try:
        file_buffer = ctypes.create_unicode_buffer(32768)
        filter_buffer = ctypes.create_unicode_buffer(
            "WAV 音频 (*.wav)\0*.wav\0所有文件 (*.*)\0*.*\0\0"
        )
        dialog = _OpenFileNameW()
        dialog.lStructSize = ctypes.sizeof(_OpenFileNameW)
        dialog.lpstrFilter = ctypes.cast(filter_buffer, wintypes.LPCWSTR)
        dialog.lpstrFile = ctypes.cast(file_buffer, wintypes.LPWSTR)
        dialog.nMaxFile = len(file_buffer)
        dialog.lpstrTitle = "选择提示音 WAV 文件"
        dialog.lpstrDefExt = "wav"
        dialog.Flags = _OPEN_FILE_FLAGS
        if not ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(dialog)):
            error_code = ctypes.windll.comdlg32.CommDlgExtendedError()
            if error_code:
                logger.warning("打开音频文件选择框失败，错误码: {}", error_code)
                return None, "打开文件选择框失败"
            return None, ""
        return file_buffer.value or None, ""
    except Exception as e:
        logger.warning("打开音频文件选择框失败: {}", e)
        return None, "打开文件选择框失败"


class PreviewSoundRequest(BaseModel):
    event: SoundEvent
    sound: str | None = None


class UpdateSoundEnabledRequest(BaseModel):
    enabled: bool


@router.get("/builtin")
async def get_builtin_sounds() -> dict[str, list[str]]:
    """返回内置提示音 id 列表。"""
    return {"ids": list(BUILTIN_SOUND_IDS)}


@router.post("/preview")
async def preview_sound(
    request: PreviewSoundRequest,
    audio_service: AudioService = Depends(get_audio_service),
) -> dict[str, bool | str | int | None]:
    """按当前开关和音量试听指定提示音，并返回音频时长供前端复位按钮。"""
    played, message, duration_ms = await asyncio.to_thread(
        audio_service.preview, request.event, request.sound
    )
    return {"played": played, "message": message, "duration_ms": duration_ms}


@router.post("/stop")
async def stop_sound(
    audio_service: AudioService = Depends(get_audio_service),
) -> dict[str, bool]:
    """立即停止当前正在播放的提示音（含试音）。"""
    stopped = await asyncio.to_thread(audio_service.stop)
    return {"stopped": stopped}


@router.post("/select_file")
async def select_sound_file() -> dict[str, str | None]:
    """打开本地文件选择框，返回用户选中的 WAV 路径。"""
    path, dialog_error = await asyncio.to_thread(_pick_wav_file)
    if dialog_error:
        return {"path": None, "message": dialog_error}
    if path is None:
        return {"path": None, "message": ""}
    try:
        resolved_path, error = await asyncio.to_thread(resolve_custom_sound_path, path)
    except Exception:
        logger.opt(exception=True).warning("校验所选音频失败")
        return {"path": None, "message": "校验音频文件失败"}
    if resolved_path is None:
        return {"path": None, "message": error}
    return {"path": str(resolved_path), "message": ""}


@router.post("/sound_enabled")
async def set_sound_enabled(
    request: UpdateSoundEnabledRequest,
    user_setting_manager: UserSettingManager = Depends(get_user_setting_manager_dep),
    audio_service: AudioService = Depends(get_audio_service),
) -> dict[str, bool]:
    """只更新提示音总开关，供主界面喇叭按钮使用。"""
    if not user_setting_manager.update_sound_enabled(request.enabled):
        raise HTTPException(status_code=500, detail="保存提示音设置失败")
    if not request.enabled:
        audio_service.stop()
    return {"sound_enabled": request.enabled}
