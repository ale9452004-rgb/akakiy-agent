"""
Модуль управления приложениями, окнами и буфером обмена Windows (PCControl).

Обеспечивает:
- индексацию ярлыков и системных программ Windows без внешних зависимостей;
- запуск и мягкое закрытие (WM_CLOSE) программ по русским названиям;
- управление окнами: список, фокус, сворачивание, разворачивание, привязка к левой/правой половине экрана;
- безопасную работу с буфером обмена (чтение/копирование) и вставку текста только в белый список приложений.
"""

from __future__ import annotations

import difflib
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    import win32api
    import win32clipboard
    import win32con
    import win32gui
    import win32process
    _HAS_WIN32 = True
except ImportError:
    win32api = None
    win32clipboard = None
    win32con = None
    win32gui = None
    win32process = None
    _HAS_WIN32 = False

SKIPPED_PROGRAM_RE = re.compile(r"uninstall|удал|деинсталл|readme|help|справка|website", re.IGNORECASE)
PROTECTED_PROCESSES = {
    "textinputhost", "shellexperiencehost", "searchhost", "startmenuexperiencehost",
    "explorer", "csrss", "winlogon", "dwm", "akakiy",
}
TYPING_PROCESSES = {
    "notepad", "winword", "excel", "powerpnt", "wordpad", "soffice",
    "chrome", "msedge", "firefox", "opera", "browser",
    "telegram", "discord", "whatsapp", "obsidian", "notion",
}
DESKTOP_TITLES = {"", "program manager"}

SPOKEN_APP_ALIASES: Dict[str, List[str]] = {
    "блокнот": ["notepad", "блокнот"],
    "калькулятор": ["calc", "calculator", "калькулятор"],
    "паинт": ["mspaint", "paint"],
    "пейнт": ["mspaint", "paint"],
    "проводник": ["explorer", "проводник", "file explorer"],
    "хром": ["chrome", "google chrome"],
    "гугл хром": ["chrome", "google chrome"],
    "браузер": ["chrome", "msedge", "firefox", "opera", "yandex"],
    "эдж": ["msedge", "microsoft edge"],
    "файрфокс": ["firefox"],
    "опера": ["opera"],
    "телеграм": ["telegram"],
    "телеграмм": ["telegram"],
    "телега": ["telegram"],
    "дискорд": ["discord"],
    "ворд": ["winword", "word"],
    "эксель": ["excel"],
    "поверпоинт": ["powerpnt", "powerpoint"],
    "вс код": ["code", "visual studio code"],
    "vscode": ["code", "visual studio code"],
    "диспетчер задач": ["taskmgr", "task manager", "диспетчер задач"],
    "терминал": ["wt", "cmd", "powershell", "терминал", "windows terminal"],
    "настройки": ["ms-settings:", "параметры", "settings"],
    "параметры": ["ms-settings:", "параметры", "settings"],
}

SYSTEM_COMMANDS: Dict[str, str] = {
    "notepad": "notepad.exe",
    "calc": "calc.exe",
    "mspaint": "mspaint.exe",
    "explorer": "explorer.exe",
    "taskmgr": "taskmgr.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "wt": "wt.exe",
}

MAX_TYPED_LENGTH = 3000
MAX_CLIPBOARD_READ = 4000
MIN_SIMILARITY = 0.72
WM_CLOSE = 0x0010


def _normalize_app_name(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower().replace("ё", "е"))


def _get_process_name_by_pid(pid: int) -> str:
    """Возвращает имя процесса (без .exe) по PID через Win32 API."""
    if not _HAS_WIN32 or not pid:
        return ""
    handle = None
    try:
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        exe_path = win32process.GetModuleFileNameEx(handle, 0)
        return Path(exe_path).stem.lower()
    except Exception:
        return ""
    finally:
        if handle:
            try:
                win32api.CloseHandle(handle)
            except Exception:
                pass


def index_installed_programs() -> List[Dict[str, str]]:
    """Собирает список ярлыков меню Пуск и базовых системных утилит Windows."""
    programs: List[Dict[str, str]] = []
    seen = set()

    for key, exe in SYSTEM_COMMANDS.items():
        seen.add(key)
        programs.append({"name": key, "target": exe})

    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for item in root.rglob("*.lnk"):
                stem = item.stem.strip()
                if not stem or SKIPPED_PROGRAM_RE.search(stem):
                    continue
                low = _normalize_app_name(stem)
                if low not in seen:
                    seen.add(low)
                    programs.append({"name": stem, "target": str(item)})
        except OSError:
            continue
    return programs


def find_program(spoken_name: str, programs: Optional[List[Dict[str, str]]] = None) -> Optional[Dict[str, str]]:
    """Находит программу по русскому алиасу, системному имени или нечёткому совпадению."""
    query = _normalize_app_name(spoken_name)
    if len(query) < 2:
        return None

    # Проверка прямых алиасов (например, "настройки" -> ms-settings:)
    alias_candidates = SPOKEN_APP_ALIASES.get(query, [query])
    for cand in alias_candidates:
        if cand.startswith("ms-settings:"):
            return {"name": "Параметры Windows", "target": cand}
        if cand in SYSTEM_COMMANDS:
            return {"name": cand, "target": SYSTEM_COMMANDS[cand]}

    catalog = programs if programs is not None else index_installed_programs()
    best_item = None
    best_score = 0.0

    for cand in alias_candidates:
        for entry in catalog:
            pname = _normalize_app_name(entry["name"])
            if cand == pname:
                return entry
            if re.search(rf"\b{re.escape(cand)}\b", pname):
                score = 0.90 + 0.09 * len(cand) / max(len(pname), 1)
            else:
                score = difflib.SequenceMatcher(None, cand, pname).ratio() * 0.95
            if score > best_score:
                best_score = score
                best_item = entry

    return best_item if best_score >= MIN_SIMILARITY else None


def open_program(name: str) -> Dict[str, Any]:
    """Запускает программу Windows по названию."""
    clean = str(name or "").strip()
    if not clean:
        return {"success": False, "error": "Не указано название программы."}

    match = find_program(clean)
    if not match:
        return {"success": False, "error": f"Программа '{clean}' не найдена на компьютере."}

    target = match["target"]
    try:
        if target.startswith("ms-settings:") or target.lower().endswith(".lnk"):
            os.startfile(target)
        else:
            subprocess.Popen([target], close_fds=True)
        return {
            "success": True,
            "program": match["name"],
            "target": target,
            "message": f"Открыта программа {match['name']}.",
        }
    except Exception as exc:
        return {"success": False, "error": f"Не удалось запустить '{match['name']}': {exc}"}


def _visible_windows() -> List[Tuple[int, str, str]]:
    """Возвращает список (hwnd, process_name, title) видимых окон."""
    if not _HAS_WIN32:
        return []
    windows: List[Tuple[int, str, str]] = []
    own_pid = os.getpid()

    def _cb(hwnd: int, _) -> None:
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if title.lower() in DESKTOP_TITLES:
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == own_pid:
            return
        proc = _get_process_name_by_pid(pid)
        windows.append((hwnd, proc, title))

    win32gui.EnumWindows(_cb, None)
    return windows


def _match_window(name: str, windows: List[Tuple[int, str, str]]) -> Optional[Tuple[int, str, str]]:
    query = _normalize_app_name(name)
    if not query:
        return None
    candidates = SPOKEN_APP_ALIASES.get(query, [query])

    for hwnd, proc, title in windows:
        proc_norm = _normalize_app_name(proc)
        title_norm = _normalize_app_name(title)
        for cand in candidates:
            if cand == proc_norm or cand in proc_norm or cand in title_norm:
                return (hwnd, proc, title)
    return None


def list_windows() -> Dict[str, Any]:
    """Возвращает список заголовков открытых окон Windows."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен в текущей среде."}
    wins = _visible_windows()
    titles = [f"{title} ({proc or 'app'})" for _, proc, title in wins]
    return {
        "success": True,
        "count": len(wins),
        "windows": [{"hwnd": h, "process": p, "title": t} for h, p, t in wins],
        "message": "Открытые окна:\n" + "\n".join(f"- {t}" for t in titles) if titles else "Открытых окон не найдено.",
    }


def close_program(name: str) -> Dict[str, Any]:
    """Мягко закрывает окна указанной программы через WM_CLOSE (без принудительного kill)."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен."}
    clean = str(name or "").strip()
    if not clean:
        return {"success": False, "error": "Не указано название программы для закрытия."}

    wins = _visible_windows()
    query = _normalize_app_name(clean)
    candidates = SPOKEN_APP_ALIASES.get(query, [query])

    closed_titles: List[str] = []
    for hwnd, proc, title in wins:
        if proc in PROTECTED_PROCESSES:
            continue
        proc_norm = _normalize_app_name(proc)
        title_norm = _normalize_app_name(title)
        if any(cand == proc_norm or cand in proc_norm or (len(cand) >= 3 and cand in title_norm) for cand in candidates):
            win32gui.PostMessage(hwnd, WM_CLOSE, 0, 0)
            closed_titles.append(title)

    if not closed_titles:
        return {"success": False, "error": f"Открытых окон программы '{clean}' не найдено."}
    return {
        "success": True,
        "closed": closed_titles,
        "message": f"Отправлена команда закрытия окнам ({len(closed_titles)}): {', '.join(closed_titles[:3])}.",
    }


def control_window(name: str, action: str = "focus") -> Dict[str, Any]:
    """Управляет окном: focus, minimize, maximize, left, right."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен."}
    act = str(action or "focus").strip().lower()
    if act not in ("focus", "minimize", "maximize", "left", "right"):
        return {"success": False, "error": f"Неизвестное действие над окном: '{act}'."}

    wins = _visible_windows()
    matched = _match_window(name, wins)
    if not matched:
        return {"success": False, "error": f"Окно '{name}' не найдено."}

    hwnd, proc, title = matched
    try:
        if act == "minimize":
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        elif act == "maximize":
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        elif act in ("left", "right"):
            monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
            left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
            half = (right - left) // 2
            x_pos = left if act == "left" else left + half
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.MoveWindow(hwnd, x_pos, top, half, bottom - top, True)
        else:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.SetForegroundWindow(hwnd)
        return {
            "success": True,
            "window": title,
            "process": proc,
            "action": act,
            "message": f"Окно «{title}»: выполнено '{act}'.",
        }
    except Exception as exc:
        return {"success": False, "error": f"Не удалось выполнить '{act}' для окна '{title}': {exc}"}


def show_desktop() -> Dict[str, Any]:
    """Сворачивает все окна и показывает рабочий стол (Win+D)."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен."}
    try:
        for key, flags in (
            (win32con.VK_LWIN, 0),
            (ord("D"), 0),
            (ord("D"), win32con.KEYEVENTF_KEYUP),
            (win32con.VK_LWIN, win32con.KEYEVENTF_KEYUP),
        ):
            win32api.keybd_event(key, 0, flags, 0)
        return {"success": True, "message": "Рабочий стол показан."}
    except Exception as exc:
        return {"success": False, "error": f"Ошибка переключения на рабочий стол: {exc}"}


def _raw_read_clipboard() -> Optional[str]:
    win32clipboard.OpenClipboard()
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        return None
    finally:
        win32clipboard.CloseClipboard()


def _raw_copy_clipboard(text: str) -> None:
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


def copy_text(text: str) -> Dict[str, Any]:
    """Копирует текст в системный буфер обмена Windows."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен."}
    val = str(text or "")
    if not val:
        return {"success": False, "error": "Нечего копировать в буфер обмена."}
    try:
        _raw_copy_clipboard(val)
        return {"success": True, "length": len(val), "message": "Текст скопирован в буфер обмена."}
    except Exception as exc:
        return {"success": False, "error": f"Ошибка записи в буфер обмена: {exc}"}


def read_clipboard() -> Dict[str, Any]:
    """Читает текст из системного буфера обмена Windows."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен."}
    try:
        text = _raw_read_clipboard()
        if not text:
            return {"success": False, "error": "В буфере обмена нет текста."}
        clipped = text[:MAX_CLIPBOARD_READ]
        return {"success": True, "text": clipped, "message": clipped}
    except Exception as exc:
        return {"success": False, "error": f"Ошибка чтения буфера обмена: {exc}"}


def type_text(window: str, text: str) -> Dict[str, Any]:
    """Безопасно вставляет текст в разрешённое окно (без нажатия Enter)."""
    if not _HAS_WIN32:
        return {"success": False, "error": "Win32 API (pywin32) недоступен."}
    clean_text = str(text or "")
    if not clean_text or len(clean_text) > MAX_TYPED_LENGTH:
        return {"success": False, "error": f"Текст должен быть от 1 до {MAX_TYPED_LENGTH} символов."}

    wins = _visible_windows()
    matched = _match_window(window, wins)
    if not matched:
        return {"success": False, "error": f"Окно '{window}' не найдено."}
    hwnd, proc, title = matched
    if proc not in TYPING_PROCESSES:
        return {
            "success": False,
            "error": f"Вставка текста в процесс '{proc}' запрещена политикой безопасности (разрешены только текстовые редакторы, браузеры и мессенджеры).",
        }

    try:
        prev = _raw_read_clipboard()
        _raw_copy_clipboard(clean_text)
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.25)
            for key, flags in (
                (win32con.VK_CONTROL, 0),
                (ord("V"), 0),
                (ord("V"), win32con.KEYEVENTF_KEYUP),
                (win32con.VK_CONTROL, win32con.KEYEVENTF_KEYUP),
            ):
                win32api.keybd_event(key, 0, flags, 0)
            time.sleep(0.25)
        finally:
            if prev is not None:
                try:
                    _raw_copy_clipboard(prev)
                except Exception:
                    pass
        return {"success": True, "window": title, "message": f"Текст вставлен в окно «{title}»."}
    except Exception as exc:
        return {"success": False, "error": f"Ошибка вставки текста в '{title}': {exc}"}
