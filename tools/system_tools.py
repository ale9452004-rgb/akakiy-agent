"""
Модуль системного управления Windows, мультимедиа и снимков экрана (System Tools).

Обеспечивает:
- set_volume / control_media: управление громкостью и медиаклавишами Windows;
- set_windows_theme: переключение светлой/тёмной темы Windows;
- open_windows_settings: открытие разделов параметров Windows (ms-settings:);
- get_system_status: мониторинг CPU, RAM и диска через Win32/stdlib без сторонних пакетов;
- power_control: блокировка, выключение, перезагрузка (с таймером 15 с и отменой);
- take_screenshot: снимок экрана или окна с защитой приватных окон и интеграцией с ImageContextTracker.
"""

from __future__ import annotations

import ctypes
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Dict, Optional, Tuple
import uuid
import winreg

from PIL import ImageGrab

from config import PROJECT_PATH
from tools.image_tools import get_bound_image_agent, _resolve_context_tracker, _sync_agent_legacy_cache
from tools.pc_control import _HAS_WIN32, _match_window, _visible_windows

try:
    import win32api
    import win32con
    import win32gui
except ImportError:
    win32api = None
    win32con = None
    win32gui = None

SCREENSHOTS_DIR = PROJECT_PATH / "data" / "generated" / "screenshots"

THEME_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
SETTINGS_PAGES: Dict[str, str] = {
    "main": "ms-settings:",
    "wifi": "ms-settings:network-wifi",
    "network": "ms-settings:network",
    "bluetooth": "ms-settings:bluetooth",
    "sound": "ms-settings:sound",
    "display": "ms-settings:display",
    "notifications": "ms-settings:notifications",
    "power": "ms-settings:powersleep",
    "battery": "ms-settings:batterysaver",
    "apps": "ms-settings:appsfeatures",
    "storage": "ms-settings:storagesense",
    "privacy": "ms-settings:privacy",
    "update": "ms-settings:windowsupdate",
    "personalization": "ms-settings:personalization",
}

PRIVATE_WINDOW_RE = re.compile(
    r"парол|passw|keepass|bitwarden|1password|lastpass|kaspersky password|госуслуг|gosuslugi|"
    r"банк|\bbank|сбер|тинькофф|т-банк|оплат|payment|checkout|кошел|wallet|вход\s+в|sign\s+in|log\s*in|"
    r"инкогнито|incognito|inprivate|приватн",
    re.IGNORECASE,
)

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]


def _press_vk(vk_code: int) -> None:
    if not _HAS_WIN32 or win32api is None or win32con is None:
        raise RuntimeError("Win32 API (pywin32) недоступен.")
    win32api.keybd_event(vk_code, 0, 0, 0)
    win32api.keybd_event(vk_code, 0, win32con.KEYEVENTF_KEYUP, 0)


def _set_volume_via_core_audio(level: int) -> bool:
    """Пытается установить точную громкость через Core Audio COM (comtypes), если доступно."""
    try:
        from ctypes import POINTER, cast
        import comtypes
        from comtypes import CLSCTX_ALL, CoCreateInstance, GUID, HRESULT, IUnknown
        from comtypes import COMMETHOD

        class IAudioEndpointVolume(IUnknown):
            _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
            _methods_ = [
                COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
                COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
                COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(ctypes.c_uint), "pnChannelCount")),
                COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], ctypes.c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], ctypes.c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(ctypes.c_float), "pfLevelDB")),
                COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(ctypes.c_float), "pfLevel")),
            ]

        class IMMDevice(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = [
                COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], ctypes.c_uint, "dwClsCtx"), (["in"], ctypes.c_void_p, "pActivationParams"), (["out"], POINTER(ctypes.c_void_p), "ppInterface")),
            ]

        class IMMDeviceEnumerator(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = [
                COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_uint, "dwStateMask"), (["out"], POINTER(ctypes.c_void_p), "ppDevices")),
                COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_int, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
            ]

        comtypes.CoInitialize()
        try:
            clsid = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
            enum = CoCreateInstance(clsid, interface=IMMDeviceEnumerator, clsctx=CLSCTX_ALL)
            device = enum.GetDefaultAudioEndpoint(0, 1)
            raw_iface = device.Activate(ctypes.byref(IAudioEndpointVolume._iid_), CLSCTX_ALL, None)
            ep = cast(raw_iface, POINTER(IAudioEndpointVolume))
            ep.SetMasterVolumeLevelScalar(max(0.0, min(1.0, level / 100.0)), None)
            return True
        finally:
            comtypes.CoUninitialize()
    except Exception:
        return False


def set_volume(level: int) -> Dict[str, Any]:
    """Устанавливает системную громкость от 0 до 100."""
    try:
        lvl = int(level)
    except (TypeError, ValueError):
        return {"success": False, "error": "Громкость должна быть целым числом от 0 до 100."}
    if not 0 <= lvl <= 100:
        return {"success": False, "error": "Громкость должна быть в диапазоне от 0 до 100."}

    if _set_volume_via_core_audio(lvl):
        return {"success": True, "level": lvl, "message": f"Громкость установлена на {lvl}%."}

    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API недоступен для управления громкостью."}

    # Безопасный шаговый fallback через VK_VOLUME_DOWN / VK_VOLUME_UP (50 шагов = 100%)
    for _ in range(50):
        _press_vk(VK_VOLUME_DOWN)
    steps = round(lvl / 2)
    for _ in range(steps):
        _press_vk(VK_VOLUME_UP)
    return {"success": True, "level": lvl, "message": f"Громкость установлена на ~{lvl}%."}


def control_media(action: str) -> Dict[str, Any]:
    """Управляет воспроизведением медиа и громкостью: play_pause, next, previous, mute, volume_up, volume_down."""
    act = str(action or "").strip().lower()
    mapping = {
        "play_pause": (VK_MEDIA_PLAY_PAUSE, "Воспроизведение переключено."),
        "next": (VK_MEDIA_NEXT_TRACK, "Включён следующий трек."),
        "previous": (VK_MEDIA_PREV_TRACK, "Включён предыдущий трек."),
        "mute": (VK_VOLUME_MUTE, "Звук переключён (mute/unmute)."),
        "volume_up": (VK_VOLUME_UP, "Громкость увеличена."),
        "volume_down": (VK_VOLUME_DOWN, "Громкость уменьшена."),
    }
    if act not in mapping:
        return {"success": False, "error": f"Неизвестная медиакоманда '{act}'."}
    vk, msg = mapping[act]
    try:
        repeats = 4 if act in ("volume_up", "volume_down") else 1
        for _ in range(repeats):
            _press_vk(vk)
        return {"success": True, "action": act, "message": msg}
    except Exception as exc:
        return {"success": False, "error": f"Ошибка управления медиа: {exc}"}


def set_windows_theme(theme: str) -> Dict[str, Any]:
    """Переключает светлую или тёмную тему оформления Windows (dark / light)."""
    mode = str(theme or "").strip().lower()
    if mode not in ("dark", "light"):
        return {"success": False, "error": "Укажите тему: 'dark' или 'light'."}

    light_val = 0 if mode == "dark" else 1
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, THEME_REG_KEY) as key:
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, light_val)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, light_val)
        # Уведомляем оболочку Windows об изменении темы
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, None)
        label = "тёмная" if mode == "dark" else "светлая"
        return {"success": True, "theme": mode, "message": f"Включена {label} тема Windows."}
    except Exception as exc:
        return {"success": False, "error": f"Не удалось изменить тему Windows: {exc}"}


def open_windows_settings(page: str = "main") -> Dict[str, Any]:
    """Открывает указанный раздел Параметров Windows (ms-settings:...)."""
    key = str(page or "main").strip().lower()
    aliases = {
        "вайфай": "wifi", "wi-fi": "wifi", "сеть": "network", "интернет": "network",
        "блютуз": "bluetooth", "звук": "sound", "экран": "display", "монитор": "display",
        "уведомления": "notifications", "питание": "power", "батарея": "battery",
        "приложения": "apps", "память": "storage", "диск": "storage",
        "приватность": "privacy", "конфиденциальность": "privacy",
        "обновление": "update", "обновления": "update", "персонализация": "personalization",
    }
    norm_key = aliases.get(key, key)
    uri = SETTINGS_PAGES.get(norm_key)
    if not uri:
        return {"success": False, "error": f"Неизвестный раздел настроек '{page}'. Доступны: {', '.join(sorted(SETTINGS_PAGES))}."}
    try:
        os.startfile(uri)
        return {"success": True, "page": norm_key, "uri": uri, "message": f"Открыты параметры Windows ({norm_key})."}
    except Exception as exc:
        return {"success": False, "error": f"Не удалось открыть параметры Windows: {exc}"}


def _filetime_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def get_system_status() -> Dict[str, Any]:
    """Возвращает текущую загрузку CPU, использование оперативной памяти и свободное место на диске."""
    try:
        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
        ram_total_gb = round(mem.ullTotalPhys / (1024 ** 3), 2)
        ram_used_gb = round((mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3), 2)
        ram_pct = int(mem.dwMemoryLoad)

        # Замер загрузки CPU за 150 мс
        idle1, kern1, user1 = _FILETIME(), _FILETIME(), _FILETIME()
        idle2, kern2, user2 = _FILETIME(), _FILETIME(), _FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle1), ctypes.byref(kern1), ctypes.byref(user1))
        time.sleep(0.15)
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle2), ctypes.byref(kern2), ctypes.byref(user2))
        d_idle = _filetime_to_int(idle2) - _filetime_to_int(idle1)
        d_total = (_filetime_to_int(kern2) - _filetime_to_int(kern1)) + (_filetime_to_int(user2) - _filetime_to_int(user1))
        cpu_pct = round(max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0)), 1) if d_total > 0 else 0.0

        disk = shutil.disk_usage(str(PROJECT_PATH.drive or "C:\\"))
        disk_free_gb = round(disk.free / (1024 ** 3), 1)
        disk_total_gb = round(disk.total / (1024 ** 3), 1)

        msg = (
            f"Система: CPU {cpu_pct}%, RAM {ram_used_gb}/{ram_total_gb} ГБ ({ram_pct}%), "
            f"диск свободно {disk_free_gb}/{disk_total_gb} ГБ."
        )
        return {
            "success": True,
            "cpu_percent": cpu_pct,
            "ram_percent": ram_pct,
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "disk_free_gb": disk_free_gb,
            "disk_total_gb": disk_total_gb,
            "message": msg,
        }
    except Exception as exc:
        return {"success": False, "error": f"Не удалось получить статус системы: {exc}"}


def power_control(action: str) -> Dict[str, Any]:
    """Управляет питанием ПК: lock, shutdown (15с), restart (15с), cancel."""
    act = str(action or "").strip().lower()
    if act == "lock":
        try:
            ctypes.windll.user32.LockWorkStation()
            return {"success": True, "action": "lock", "message": "Компьютер заблокирован."}
        except Exception as exc:
            return {"success": False, "error": f"Ошибка блокировки ПК: {exc}"}
    elif act == "shutdown":
        subprocess.run(["shutdown", "/s", "/t", "15"], check=False)
        return {"success": True, "action": "shutdown", "message": "Выключение начнётся через 15 секунд (можно отменить)."}
    elif act == "restart":
        subprocess.run(["shutdown", "/r", "/t", "15"], check=False)
        return {"success": True, "action": "restart", "message": "Перезагрузка начнётся через 15 секунд (можно отменить)."}
    elif act == "cancel":
        res = subprocess.run(["shutdown", "/a"], check=False)
        if res.returncode == 0:
            return {"success": True, "action": "cancel", "message": "Выключение/перезагрузка отменены."}
        return {"success": False, "error": "Активного таймера выключения не найдено."}
    return {"success": False, "error": f"Неизвестная команда питания: '{act}'."}


def _check_private_windows_visible(target_title: Optional[str] = None) -> Optional[str]:
    """Возвращает заголовок приватного окна, если он попадает в снимок."""
    wins = _visible_windows()
    for _, _, title in wins:
        if target_title and title != target_title:
            continue
        if PRIVATE_WINDOW_RE.search(title):
            return title
    return None


def take_screenshot(
    window: str = "",
    output_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Делает снимок экрана или указанного окна и сохраняет в PNG.
    Блокирует съёмку приватных окон (пароли, банки, инкогнито).
    Синхронизирует результат с ImageContextTracker для последующего анализа через qwen3-vl:4b.
    """
    win_name = str(window or "").strip()
    bbox: Optional[Tuple[int, int, int, int]] = None
    target_title: Optional[str] = None

    if win_name:
        if not _HAS_WIN32 or win32gui is None:
            return {"success": False, "error": "Win32 API недоступен для захвата конкретного окна."}
        matched = _match_window(win_name, _visible_windows())
        if not matched:
            return {"success": False, "error": f"Окно '{win_name}' не найдено."}
        hwnd, _, target_title = matched
        if PRIVATE_WINDOW_RE.search(target_title):
            return {"success": False, "error": f"Съёмка приватного окна «{target_title}» запрещена политикой безопасности."}
        rect = win32gui.GetWindowRect(hwnd)
        if rect[2] - rect[0] < 50 or rect[3] - rect[1] < 50:
            return {"success": False, "error": f"Окно «{target_title}» свёрнуто или слишком мало для снимка."}
        bbox = rect
    else:
        priv = _check_private_windows_visible()
        if priv:
            return {"success": False, "error": f"На экране открыто приватное окно («{priv}»). Снимок отменён в целях безопасности."}

    try:
        img = ImageGrab.grab(bbox=bbox, all_screens=False)
        out_dir = Path(output_dir) if output_dir else SCREENSHOTS_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        fname = f"shot_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
        out_path = (out_dir / fname).resolve()
        img.save(out_path, format="PNG")

        agent = get_bound_image_agent()
        tracker = _resolve_context_tracker(agent)
        tracker.track_generation(
            file_path=str(out_path),
            prompt=f"screenshot:{target_title or 'desktop'}",
            width=img.width,
            height=img.height,
        )
        _sync_agent_legacy_cache(agent, tracker)

        return {
            "success": True,
            "created_files": [str(out_path)],
            "width": img.width,
            "height": img.height,
            "window": target_title or "desktop",
            "message": f"Снимок экрана сохранён: {out_path.name}",
        }
    except Exception as exc:
        return {"success": False, "error": f"Ошибка создания снимка экрана: {exc}"}
