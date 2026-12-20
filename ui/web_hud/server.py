"""
Локальный HTTP + WebSocket сервер для интерфейса «Акакий // MK-VII» Web HUD.

Обеспечивает:
- безопасную раздачу статики `ui/web_hud/static/` и сгенерированных артефактов `/artifacts/`;
- аутентификацию WebSocket-сессии по одноразовому токену (`?ws=<port>&token=<tok>`) и локальному Origin;
- полную двунаправленную синхронизацию с Agent, HouseholdManager, MemoryManager,
  AppSettings, SecretsManager, PermissionManager, VoiceService и живой телеметрией CPU/RAM/GPU/VRAM;
- запуск отдельного безрамочного окна Edge/Chrome в режиме `--app=` без новых зависимостей.
"""

from __future__ import annotations

import asyncio
import base64
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, unquote, urlparse

try:
    import websockets
except ImportError:  # pragma: no cover
    websockets = None

from config import PROJECT_PATH
from notifications.monitor import ReminderMonitor
from tools.agent import Agent
from tools.household import HouseholdManager
from tools.image_context import DEFAULT_IMAGE_CONTEXT_PATH
from tools.memory import MemoryManager, get_memory_manager
from tools.dispatcher import set_action_observer, set_confirmation_handler
from tools.permissions import get_permission_manager
from tools.settings import get_app_settings
from tools.system_tools import get_system_status
from tools.validation import validate_project
from ui.web_visual_core import find_edge_binary, get_free_port
from ui.work_results import build_work_result_entry
from ui.ux_extras import DEFAULT_SUGGESTION_CHIPS, suggest_followups

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
GENERATED_DIR = (PROJECT_PATH / "data" / "generated").resolve()
CLIPBOARD_DIR = (GENERATED_DIR / "clipboard").resolve()
UPLOADS_DIR = (GENERATED_DIR / "uploads").resolve()
VOICE_SAMPLES_DIR = (PROJECT_PATH / "data" / "voice_samples").resolve()
ALLOWED_VOICE_SAMPLE_EXTS = {".wav", ".mp3", ".ogg"}
MAX_VOICE_SAMPLE_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
ALLOWED_UPLOAD_EXTS = ALLOWED_IMAGE_EXTS | {
    ".pdf", ".docx", ".txt", ".md", ".csv", ".json", ".py", ".js",
    ".html", ".css", ".log", ".xlsx", ".pptx", ".xml", ".yaml", ".yml", ".zip",
}
MAX_CHAT_UPLOAD_BYTES = 15 * 1024 * 1024


def _find_app_browser() -> Optional[str]:
    """Резервный поиск браузера для `--app=` (Chrome -> Яндекс Браузер -> Edge)."""
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files\Yandex\YandexBrowser\Application\browser.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Yandex\YandexBrowser\Application\browser.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return find_edge_binary()


def _read_gpu_telemetry() -> Dict[str, Any]:
    """Читает температуру и VRAM GPU через nvidia-smi с безопасным fallback."""
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=temperature.gpu,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 4:
                temp_c = int(float(parts[0]))
                used_mb = float(parts[1])
                total_mb = max(1.0, float(parts[2]))
                util = int(float(parts[3]))
                return {
                    "available": True,
                    "temp_c": temp_c,
                    "vram_used_gb": round(used_mb / 1024.0, 1),
                    "vram_total_gb": round(total_mb / 1024.0, 1),
                    "vram_percent": int(round((used_mb / total_mb) * 100.0)),
                    "gpu_percent": util,
                }
    except Exception:
        pass
    return {
        "available": False,
        "temp_c": None,
        "vram_used_gb": 0.0,
        "vram_total_gb": 0.0,
        "vram_percent": 0,
        "gpu_percent": 0,
    }


def _collect_telemetry(gpu_cache: Dict[str, Any]) -> Dict[str, Any]:
    sys_info = {}
    try:
        sys_info = get_system_status()
    except Exception:
        pass
    now = time.time()
    if now - float(gpu_cache.get("_ts", 0.0)) >= 4.0:
        gpu_data = _read_gpu_telemetry()
        gpu_cache["data"] = gpu_data
        gpu_cache["_ts"] = now
    else:
        gpu_data = gpu_cache.get("data", {"available": False})

    return {
        "cpu_percent": round(float(sys_info.get("cpu_percent", 0.0)), 1),
        "ram_percent": int(sys_info.get("ram_percent", 0)),
        "ram_used_gb": round(float(sys_info.get("ram_used_gb", 0.0)), 1),
        "ram_total_gb": round(float(sys_info.get("ram_total_gb", 0.0)), 1),
        "disk_free_gb": round(float(sys_info.get("disk_free_gb", 0.0)), 1),
        "disk_total_gb": round(float(sys_info.get("disk_total_gb", 0.0)), 1),
        "gpu": gpu_data,
    }


def _artifact_to_public(art: Any) -> Dict[str, Any]:
    if hasattr(art, "to_dict"):
        d = dict(art.to_dict())
    elif isinstance(art, dict):
        d = dict(art)
    else:
        d = {"name": str(art), "path": str(art), "type": "file"}

    raw_path = d.get("path") or ""
    if raw_path:
        try:
            p = Path(raw_path).resolve()
            if p.is_file() and p.is_relative_to(GENERATED_DIR):
                rel = p.relative_to(GENERATED_DIR).as_posix()
                d["url"] = f"/artifacts/{rel}"
        except Exception:
            pass
    return d


def _make_http_handler(static_dir: Path, generated_dir: Path):
    class HudHTTPHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path or "/")
            if path.startswith("/artifacts/"):
                rel = path[len("/artifacts/"):].lstrip("/\\")
                target = (generated_dir / rel).resolve()
                if not target.is_relative_to(generated_dir) or not target.is_file():
                    self.send_error(404, "Artifact not found")
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                try:
                    data = target.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype or "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    self.send_error(500, "Read failed")
                return

            if path == "/":
                self.path = "/index.html"
            return super().do_GET()

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(static_dir), **kwargs)

        def end_headers(self):
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def log_message(self, format, *args):
            pass

    return HudHTTPHandler


class AkakiyHudServer:
    """Мост между ядром Акакия и современным интерфейсом Mark VII Web HUD."""

    VALID_STATES = ("idle", "listening", "thinking", "working", "speaking", "success", "error")

    def __init__(
        self,
        agent: Optional[Agent] = None,
        household: Optional[HouseholdManager] = None,
        memory: Optional[MemoryManager] = None,
        ollama_mgr: Any = None,
        comfyui_mgr: Any = None,
        voice: Any = None,
        static_dir: Optional[Path] = None,
        http_port: Optional[int] = None,
        ws_port: Optional[int] = None,
        enable_telemetry: bool = True,
        enable_reminders: bool = True,
    ):
        self._lock = threading.RLock()
        self.memory = memory or get_memory_manager()
        self.household = household or HouseholdManager()
        self.settings = get_app_settings()
        self.agent = agent or Agent(
            memory_manager=self.memory,
            image_context_path=DEFAULT_IMAGE_CONTEXT_PATH,
            enable_llm_image_routing=True,
        )
        self.ollama_mgr = ollama_mgr
        self.comfyui_mgr = comfyui_mgr
        self.voice = voice
        self.static_dir = Path(static_dir) if static_dir else STATIC_DIR

        self.http_port = http_port or get_free_port()
        self.ws_port = ws_port or get_free_port()
        self.session_token = secrets.token_urlsafe(18)

        self.state = "idle"
        self.audio_level = 0.0
        self.comfyui_status = {"ok": False, "text": "ОЖИДАНИЕ"}
        self.voice_active = False
        self.is_busy = False
        self._ollama_running: Optional[bool] = None
        self._ollama_models: List[str] = []
        self._preview_tts: Any = None
        self.active_agents: Dict[str, str] = {
            "ImageAgent": "ожидание",
            "CodingAgent": "ожидание",
            "ResearchAgent": "ожидание",
            "FileAgent": "ожидание",
            "WebArtifact": "ожидание",
            "Spreadsheet": "ожидание",
        }
        self.chat_history: List[Dict[str, Any]] = [
            {
                "id": "welcome",
                "author": "Акакий",
                "role": "assistant",
                "text": "Системы CORE 2.5 в сети. Готов к диалогу, задачам, коду, графике и голосовым командам.",
                "time": time.strftime("%H:%M:%S"),
                "badge": "CORE",
                "artifacts": [],
                "created_files": [],
                "suggestions": [{"label": lbl, "prompt": pr} for lbl, pr in DEFAULT_SUGGESTION_CHIPS],
            }
        ]
        self.log_history: List[Dict[str, str]] = [
            {"time": time.strftime("%H:%M:%S"), "level": "SYS", "text": "Classic Stark HUD CORE 2.5 инициализирован."}
        ]
        self.recent_results: List[Dict[str, Any]] = []
        self._gpu_cache: Dict[str, Any] = {"_ts": 0.0, "data": {"available": False}}

        self._pending_confirms: Dict[str, Dict[str, Any]] = {}
        self.enable_telemetry = enable_telemetry
        self.enable_reminders = enable_reminders

        self.http_server: Optional[ThreadingHTTPServer] = None
        self.http_thread: Optional[threading.Thread] = None
        self.ws_loop: Optional[asyncio.AbstractEventLoop] = None
        self.ws_thread: Optional[threading.Thread] = None
        self._ws_stop_event: Optional[asyncio.Event] = None
        self._clients: Set[Any] = set()
        self._telemetry_stop = threading.Event()
        self._telemetry_thread: Optional[threading.Thread] = None
        self.reminder_monitor: Optional[ReminderMonitor] = None
        self.browser_process: Optional[subprocess.Popen] = None
        self.temp_profile_dir: Optional[str] = None
        self.is_running = False

    # =========================================================================
    # Жизненный цикл серверов и окна
    # =========================================================================

    def start_servers(self) -> Tuple[int, int]:
        if self.is_running:
            return self.http_port, self.ws_port

        handler_cls = _make_http_handler(self.static_dir, GENERATED_DIR)
        self.http_server = ThreadingHTTPServer(("127.0.0.1", self.http_port), handler_cls)
        self.http_thread = threading.Thread(target=self.http_server.serve_forever, name="HudHTTPThread", daemon=True)
        self.http_thread.start()

        if websockets is not None:
            self.ws_thread = threading.Thread(target=self._run_ws_loop, name="HudWSThread", daemon=True)
            self.ws_thread.start()
            deadline = time.time() + 3.0
            while self.ws_loop is None and time.time() < deadline:
                time.sleep(0.02)

        # Подключение коллбэков безопасности и наблюдателя инструментов
        try:
            set_confirmation_handler(self._on_confirmation_requested)
            set_action_observer(self._on_action_observed)
            if self.agent is not None and hasattr(self.agent, "permission_manager") and self.agent.permission_manager:
                self.agent.permission_manager.set_confirmation_handler(self._on_confirmation_requested)
        except Exception as exc:
            logger.debug("HUD: не удалось привязать обработчики подтверждения: %s", exc)

        # Фоновый монитор напоминаний
        if self.enable_reminders and self.household is not None:
            try:
                self.reminder_monitor = ReminderMonitor(
                    household=self.household,
                    on_reminder=self._on_reminder_due,
                    interval_sec=5.0,
                )
                self.reminder_monitor.start()
            except Exception as exc:
                logger.debug("HUD: ошибка запуска ReminderMonitor: %s", exc)

        # Фоновый поток телеметрии
        if self.enable_telemetry:
            self._telemetry_stop.clear()
            self._telemetry_thread = threading.Thread(target=self._telemetry_loop, name="HudTelemetry", daemon=True)
            self._telemetry_thread.start()

        self.is_running = True
        return self.http_port, self.ws_port

    def build_app_url(self) -> str:
        return f"http://127.0.0.1:{self.http_port}/?ws={self.ws_port}&token={self.session_token}"

    def launch(self, width: int = 1480, height: int = 920) -> Optional[subprocess.Popen]:
        self.start_servers()
        url = self.build_app_url()
        browser_bin = _find_app_browser()
        if not browser_bin:
            import webbrowser
            webbrowser.open(url)
            return None

        self.temp_profile_dir = tempfile.mkdtemp(prefix="akakiy_hud_")
        cmd = [
            browser_bin,
            f"--app={url}",
            f"--window-size={width},{height}",
            f"--user-data-dir={self.temp_profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,OptimizationHints",
            "--enable-gpu-rasterization",
        ]
        self.browser_process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return self.browser_process

    def stop(self) -> None:
        self._telemetry_stop.set()
        if self.reminder_monitor is not None:
            try:
                self.reminder_monitor.stop()
            except Exception:
                pass
            self.reminder_monitor = None

        # Сброс ожидающих подтверждений
        with self._lock:
            for item in self._pending_confirms.values():
                item["approved"] = False
                item["event"].set()
            self._pending_confirms.clear()

        try:
            set_confirmation_handler(None)
            set_action_observer(None)
        except Exception:
            pass

        if self.voice is not None:
            try:
                if hasattr(self.voice, "shutdown"):
                    self.voice.shutdown()
                elif hasattr(self.voice, "stop"):
                    self.voice.stop()
            except Exception:
                pass

        if self._preview_tts is not None:
            try:
                self._preview_tts.shutdown()
            except Exception:
                pass
            self._preview_tts = None

        if self.browser_process is not None:
            try:
                self.browser_process.terminate()
                self.browser_process.wait(timeout=1.5)
            except Exception:
                try:
                    self.browser_process.kill()
                except Exception:
                    pass
            self.browser_process = None

        if self.http_server is not None:
            try:
                self.http_server.shutdown()
                self.http_server.server_close()
            except Exception:
                pass
            self.http_server = None

        if self.ws_loop is not None and self._ws_stop_event is not None:
            try:
                self.ws_loop.call_soon_threadsafe(self._ws_stop_event.set)
            except Exception:
                pass
        if self.ws_thread is not None and self.ws_thread.is_alive():
            self.ws_thread.join(timeout=1.5)
        self.ws_loop = None
        self.ws_thread = None

        if self.temp_profile_dir and os.path.exists(self.temp_profile_dir):
            shutil.rmtree(self.temp_profile_dir, ignore_errors=True)
            self.temp_profile_dir = None

        self.is_running = False

    # =========================================================================
    # WebSocket цикл и широковещательные события
    # =========================================================================

    def _is_valid_ws_request(self, websocket: Any) -> bool:
        req = getattr(websocket, "request", None)
        raw_path = getattr(req, "path", "") or getattr(websocket, "path", "") or ""
        qs = parse_qs(urlparse(raw_path).query)
        token = (qs.get("token") or [""])[0]
        if not secrets.compare_digest(token, self.session_token):
            return False
        headers = getattr(req, "headers", None)
        origin = headers.get("Origin", "") if headers else ""
        if origin:
            parsed = urlparse(origin)
            if parsed.hostname not in ("127.0.0.1", "localhost"):
                return False
        return True

    def _run_ws_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.ws_loop = loop

        async def handler(websocket):
            if not self._is_valid_ws_request(websocket):
                await websocket.close(code=1008, reason="Unauthorized")
                return
            self._clients.add(websocket)
            try:
                await websocket.send(json.dumps({"type": "snapshot", "payload": self.build_snapshot()}, ensure_ascii=False))
                async for raw_msg in websocket:
                    try:
                        msg = json.loads(raw_msg)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(msg, dict):
                        await asyncio.to_thread(self.handle_client_message, msg)
            except Exception:
                pass
            finally:
                self._clients.discard(websocket)

        async def main():
            self._ws_stop_event = asyncio.Event()
            async with websockets.serve(handler, "127.0.0.1", self.ws_port, max_size=24 * 1024 * 1024):
                await self._ws_stop_event.wait()

        try:
            loop.run_until_complete(main())
        except Exception as exc:
            logger.debug("HUD WS loop stopped: %s", exc)
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()
            except Exception:
                pass

    def broadcast(self, event_type: str, payload: Any) -> None:
        loop = self.ws_loop
        if not loop or loop.is_closed() or not self._clients:
            return
        data = json.dumps({"type": event_type, "payload": payload}, ensure_ascii=False)

        async def _send():
            for ws in list(self._clients):
                try:
                    await ws.send(data)
                except Exception:
                    self._clients.discard(ws)

        try:
            asyncio.run_coroutine_threadsafe(_send(), loop)
        except RuntimeError:
            pass

    def set_state(self, state: str, status_text: Optional[str] = None) -> None:
        if state in self.VALID_STATES:
            self.state = state
            self.broadcast("state", {"state": state, "text": status_text or state.upper()})

    def set_audio_level(self, level: float) -> None:
        clamped = max(0.0, min(1.0, float(level)))
        self.audio_level = clamped
        self.broadcast("audio_level", {"level": clamped})

    def append_log(self, level: str, text: str) -> None:
        entry = {"time": time.strftime("%H:%M:%S"), "level": level, "text": str(text)}
        with self._lock:
            self.log_history.append(entry)
            if len(self.log_history) > 250:
                self.log_history = self.log_history[-250:]
        self.broadcast("log", entry)

    def _telemetry_loop(self) -> None:
        while not self._telemetry_stop.wait(2.5):
            if self._clients:
                self.broadcast("telemetry", _collect_telemetry(self._gpu_cache))

    # =========================================================================
    # Снимок состояния для UI
    # =========================================================================

    def _get_llm_badge(self) -> Dict[str, str]:
        mode = getattr(self.settings, "llm_mode", "local_only") or "local_only"
        local_model = str(getattr(self.settings, "local_model", "qwen3:8b") or "qwen3:8b").strip()
        cloud_model = str(getattr(self.settings, "cloud_model", "") or "").strip()
        if mode == "cloud_only" and cloud_model:
            return {"mode": mode, "label": f"CLOUD: {cloud_model[:16]}", "tone": "amber"}
        if mode in ("cloud_with_fallback", "smart_hybrid") and cloud_model:
            tag = "HYBRID" if mode == "smart_hybrid" else "FALLBACK"
            return {"mode": mode, "label": f"LLM: {tag}", "tone": "amber"}
        return {"mode": mode, "label": local_model.upper()[:18], "tone": "cyan"}

    def _get_settings_public(self) -> Dict[str, Any]:
        has_key = False
        try:
            from tools.secrets import get_secrets_manager
            has_key = bool(get_secrets_manager().has_secret("cloud_llm_api_key"))
        except Exception:
            pass
        return {
            "notification_sound": bool(getattr(self.settings, "notification_sound", True)),
            "speak_reminders": bool(getattr(self.settings, "speak_reminders", True)),
            "local_model": str(getattr(self.settings, "local_model", "qwen3:8b")),
            "vision_model": str(getattr(self.settings, "vision_model", "qwen3-vl:4b")),
            "llm_mode": str(getattr(self.settings, "llm_mode", "local_only")),
            "cloud_provider_url": str(getattr(self.settings, "cloud_provider_url", "")),
            "cloud_model": str(getattr(self.settings, "cloud_model", "")),
            "cloud_share_memory": bool(getattr(self.settings, "cloud_share_memory", False)),
            "cloud_allow_files": bool(getattr(self.settings, "cloud_allow_files", False)),
            "allow_network_tools": bool(getattr(self.settings, "allow_network_tools", False)),
            "has_cloud_key": has_key,
            "ollama_running": self._ollama_running,
            "installed_ollama_models": list(self._ollama_models),
            "tts_engine": str(getattr(self.settings, "tts_engine", "gemini_tts")),
            "tts_voice": str(getattr(self.settings, "tts_voice", "Charon")),
            "tts_rate": str(getattr(self.settings, "tts_rate", "+0%")),
            "tts_pitch": str(getattr(self.settings, "tts_pitch", "+0Hz")),
            "tts_gemini_model": str(getattr(self.settings, "tts_gemini_model", "gemini-2.5-flash-preview-tts")),
            "tts_ref_audio": str(getattr(self.settings, "tts_ref_audio", "")),
            "tts_ref_text": str(getattr(self.settings, "tts_ref_text", "")),
        }

    def _get_lists_snapshot(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        try:
            res = self.household.show_list()
            raw_lists = res.get("lists", []) if isinstance(res, dict) else []
            for entry in raw_lists:
                if isinstance(entry, str):
                    l_name = entry.strip()
                    if not l_name:
                        continue
                    detail = self.household.show_list(l_name)
                    items = detail.get("items", []) if isinstance(detail, dict) else []
                    out.append({"name": l_name, "items": items if isinstance(items, list) else []})
                elif isinstance(entry, dict):
                    l_name = str(entry.get("name") or entry.get("list_name") or entry.get("title") or "").strip()
                    if l_name:
                        items = entry.get("items", [])
                        out.append({"name": l_name, "items": items if isinstance(items, list) else []})
            return out
        except Exception:
            pass
        return out

    def _get_expenses_snapshot(self) -> Dict[str, Any]:
        try:
            res = self.household.show_expenses()
            return res if isinstance(res, dict) else {"items": [], "total": 0}
        except Exception:
            return {"items": [], "total": 0}

    def build_snapshot(self) -> Dict[str, Any]:
        tasks = []
        reminders = []
        notes = []
        memories = []
        try:
            t_res = self.household.list_tasks()
            tasks = t_res.get("tasks", []) if isinstance(t_res, dict) else (t_res if isinstance(t_res, list) else [])
        except Exception:
            pass
        try:
            r_res = self.household.list_reminders()
            reminders = r_res.get("reminders", []) if isinstance(r_res, dict) else (r_res if isinstance(r_res, list) else [])
        except Exception:
            pass
        try:
            n_res = self.household.list_notes()
            notes = n_res.get("notes", []) if isinstance(n_res, dict) else (n_res if isinstance(n_res, list) else [])
        except Exception:
            pass
        try:
            memories = list(self.memory.get_all())
        except Exception:
            pass

        with self._lock:
            return {
                "state": self.state,
                "is_busy": self.is_busy,
                "voice_active": self.voice_active,
                "comfyui": dict(self.comfyui_status),
                "llm": self._get_llm_badge(),
                "telemetry": _collect_telemetry(self._gpu_cache),
                "active_agents": dict(self.active_agents),
                "tasks": tasks,
                "reminders": reminders,
                "notes": notes,
                "lists": self._get_lists_snapshot(),
                "expenses": self._get_expenses_snapshot(),
                "memories": memories,
                "settings": self._get_settings_public(),
                "chat": list(self.chat_history[-100:]),
                "logs": list(self.log_history[-150:]),
                "recent_results": list(self.recent_results[-10:]),
            }

    def _broadcast_data_refresh(self) -> None:
        self.broadcast("snapshot", self.build_snapshot())

    # =========================================================================
    # Обработка сообщений от Web UI
    # =========================================================================

    def handle_client_message(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        action = str(msg.get("action") or "").strip()
        payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}

        if action == "init":
            snap = self.build_snapshot()
            self.broadcast("snapshot", snap)
            return snap

        if action == "chat_send":
            text = str(payload.get("text") or "").strip()
            saved_attachments: List[Dict[str, str]] = []
            clip_b64 = payload.get("clipboard_image_b64")
            if clip_b64:
                saved_path = self._attach_image_b64(str(clip_b64))
                if saved_path:
                    saved_attachments.append({"kind": "image", "name": Path(saved_path).name, "path": saved_path})
            raw_atts = payload.get("attachments")
            if isinstance(raw_atts, list):
                for att in raw_atts[:6]:
                    if not isinstance(att, dict):
                        continue
                    item = self._attach_file_payload(
                        str(att.get("name") or "file"),
                        str(att.get("data_b64") or ""),
                    )
                    if item:
                        saved_attachments.append(item)
            if not text and not saved_attachments:
                return {"success": False, "error": "Empty prompt"}
            if not text and saved_attachments:
                has_img = any(a["kind"] == "image" for a in saved_attachments)
                text = "опиши что на картинке" if has_img else "изучи прикреплённый файл"
            self._submit_chat(text, attachments=saved_attachments)
            return {"success": True, "attachments": saved_attachments}

        if action == "attach_image":
            b64 = str(payload.get("image_b64") or "")
            saved = self._attach_image_b64(b64, filename=str(payload.get("name") or ""))
            return {"success": bool(saved), "path": saved or ""}

        if action == "attach_file":
            item = self._attach_file_payload(
                str(payload.get("name") or "file"),
                str(payload.get("data_b64") or ""),
            )
            return {"success": bool(item), "attachment": item}

        if action == "clear_chat":
            with self._lock:
                self.chat_history = []
                self.log_history = []
            if hasattr(self.agent, "context_manager") and hasattr(self.agent.context_manager, "clear_history"):
                try:
                    self.agent.context_manager.clear_history()
                except Exception:
                    pass
            self.append_log("SYS", "Диалог и история очищены.")
            self._broadcast_data_refresh()
            return {"success": True}

        if action == "confirm_response":
            cid = str(payload.get("id") or "")
            approved = bool(payload.get("approved", False))
            with self._lock:
                item = self._pending_confirms.get(cid)
                if item:
                    item["approved"] = approved
                    item["event"].set()
            return {"success": True}

        if action == "toggle_voice":
            self._toggle_voice()
            return {"success": True, "voice_active": self.voice_active}

        if action == "power_off_models":
            threading.Thread(target=self._power_off_models_worker, daemon=True).start()
            return {"success": True}

        # CRUD: Задачи
        if action == "task_add":
            txt = str(payload.get("text") or "").strip()
            if txt:
                res = self.household.create_task(txt)
                self.append_log("DONE", f"Задача создана: {txt}")
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "task_toggle":
            tid = payload.get("id")
            if tid is not None:
                res = self.household.toggle_task(int(tid)) if hasattr(self.household, "toggle_task") else self.household.complete_task(int(tid))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "task_delete":
            tid = payload.get("id")
            if tid is not None:
                res = self.household.delete_task(int(tid))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "tasks_clear":
            res = self.household.clear_tasks()
            self.append_log("DONE", res.get("message", "Все задачи удалены.") if isinstance(res, dict) else "Все задачи удалены.")
            self.broadcast("toast", {"kind": "success", "title": "Задачи очищены", "text": res.get("message", "Все задачи удалены.") if isinstance(res, dict) else "Готово."})
            self._broadcast_data_refresh()
            return res if isinstance(res, dict) else {"success": True}

        # CRUD: Напоминания
        if action == "reminder_add":
            txt = str(payload.get("text") or "").strip()
            when = str(payload.get("time") or "через 1 час").strip()
            if txt:
                res = self.household.create_reminder(txt, when)
                self.append_log("DONE", f"Напоминание: {txt} ({when})")
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "reminder_complete":
            rid = payload.get("id")
            if rid is not None:
                res = self.household.complete_reminder(int(rid))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "reminder_delete":
            rid = payload.get("id")
            if rid is not None:
                res = self.household.delete_reminder(int(rid))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "reminders_clear":
            res = self.household.clear_reminders()
            self.append_log("DONE", res.get("message", "Все напоминания удалены.") if isinstance(res, dict) else "Все напоминания удалены.")
            self.broadcast("toast", {"kind": "success", "title": "Напоминания очищены", "text": res.get("message", "Все напоминания удалены.") if isinstance(res, dict) else "Готово."})
            self._broadcast_data_refresh()
            return res if isinstance(res, dict) else {"success": True}

        # CRUD: Заметки
        if action == "note_add":
            title = str(payload.get("title") or "").strip()
            content = str(payload.get("content") or "").strip()
            if title or content:
                res = self.household.create_note(title or "Заметка", content or title)
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "note_delete":
            nid = payload.get("id")
            if nid is not None:
                res = self.household.delete_note(int(nid))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "notes_clear":
            res = self.household.clear_notes()
            self.append_log("DONE", res.get("message", "Все заметки удалены.") if isinstance(res, dict) else "Все заметки удалены.")
            self.broadcast("toast", {"kind": "success", "title": "Заметки очищены", "text": res.get("message", "Все заметки удалены.") if isinstance(res, dict) else "Готово."})
            self._broadcast_data_refresh()
            return res if isinstance(res, dict) else {"success": True}

        # CRUD: Списки
        if action == "list_create":
            name = str(payload.get("name") or "").strip()
            if name:
                res = self.household.create_list(name)
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "list_add_item":
            name = str(payload.get("list_name") or "").strip()
            item_txt = str(payload.get("text") or "").strip()
            if name and item_txt:
                res = self.household.add_list_item(name, item_txt)
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "list_toggle_item":
            name = str(payload.get("list_name") or "").strip()
            idx = payload.get("item_id")
            if name and idx is not None:
                res = self.household.toggle_list_item(name, int(idx))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "list_delete_item":
            name = str(payload.get("list_name") or "").strip()
            idx = payload.get("item_id")
            if name and idx is not None:
                res = self.household.delete_list_item(name, int(idx))
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "list_delete":
            name = str(payload.get("name") or "").strip()
            if name:
                res = self.household.delete_list(name)
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}
        if action == "lists_clear":
            lists_snap = self._get_lists_snapshot()
            removed = 0
            for lst in lists_snap:
                l_name = str((lst or {}).get("name") or (lst or {}).get("title") or "").strip()
                if l_name:
                    self.household.delete_list(l_name)
                    removed += 1
            msg = f"Удалены все списки ({removed} шт.)."
            self.append_log("DONE", msg)
            self.broadcast("toast", {"kind": "success", "title": "Списки очищены", "text": msg})
            self._broadcast_data_refresh()
            return {"success": True, "removed": removed, "message": msg}

        # Расходы
        if action == "expense_add":
            amount = payload.get("amount")
            cat = str(payload.get("category") or "разное").strip()
            desc = str(payload.get("description") or "").strip()
            if amount:
                res = self.household.add_expense(float(amount), cat, note=desc)
                self._broadcast_data_refresh()
                return res if isinstance(res, dict) else {"success": True}

        # CRUD: Память
        if action == "memory_add":
            txt = str(payload.get("text") or "").strip()
            if txt:
                ok, msg_txt, _ = self.memory.remember(txt)
                if ok and hasattr(self.agent, "_sync_memory_to_system_prompt"):
                    self.agent._sync_memory_to_system_prompt()
                self.append_log("DONE" if ok else "ERR", msg_txt)
                self._broadcast_data_refresh()
                return {"success": ok, "message": msg_txt}
        if action == "memory_delete":
            mid = payload.get("id")
            if mid is not None:
                ok, msg_txt = self.memory.forget(int(mid))
                self._broadcast_data_refresh()
                return {"success": ok, "message": msg_txt}

        # Настройки и единый LLM шлюз (Ollama + Cloud API)
        if action == "settings_save":
            return self._save_settings(payload)
        if action == "cloud_test":
            return self._test_cloud(payload)
        if action == "cloud_delete_key":
            return self._delete_cloud_key()
        if action == "ollama_list_models":
            return self._list_ollama_models(notify=bool(payload.get("notify", True)))
        if action == "ollama_test":
            return self._test_ollama(payload)
        if action == "tts_preview":
            return self._preview_tts_voice(payload)
        if action == "tts_save":
            return self._save_tts_settings(payload)
        if action == "tts_stop":
            return self._stop_tts_voice()
        if action == "tts_upload_sample":
            return self._upload_voice_sample(payload)
        if action == "run_validation":
            res = validate_project()
            self.broadcast("toast", {
                "kind": "success" if res.get("success") else "error",
                "title": "Проверка проекта",
                "text": res.get("message") or str(res.get("errors") or ""),
            })
            self.append_log("DONE" if res.get("success") else "ERR", res.get("message", ""))
            return res

        if action == "open_artifact":
            return self._open_artifact_safe(str(payload.get("path") or ""))

        if action == "telemetry_request":
            t = _collect_telemetry(self._gpu_cache)
            self.broadcast("telemetry", t)
            return t

        return {"success": False, "error": f"Неизвестное действие: {action}"}

    # =========================================================================
    # Внутренние обработчики
    # =========================================================================

    def _bind_active_image(self, image_path: Path, prompt: str = "Изображение из Web HUD") -> None:
        ctx = getattr(self.agent, "image_context", None)
        if ctx is None:
            return
        if hasattr(ctx, "select_active_image"):
            ctx.select_active_image(str(image_path), prompt=prompt, validate_disk=True, source="hud_upload")
        elif hasattr(ctx, "set_active_image"):
            ctx.set_active_image(str(image_path), source="clipboard", prompt=prompt)

    def _attach_image_b64(self, raw_b64: str, filename: str = "") -> Optional[str]:
        try:
            ext = Path(filename).suffix.lower() if filename else ""
            if ext not in ALLOWED_IMAGE_EXTS:
                if raw_b64.startswith("data:image/jpeg"):
                    ext = ".jpg"
                elif raw_b64.startswith("data:image/webp"):
                    ext = ".webp"
                elif raw_b64.startswith("data:image/gif"):
                    ext = ".gif"
                elif raw_b64.startswith("data:image/bmp"):
                    ext = ".bmp"
                else:
                    ext = ".png"
            body = raw_b64.split(",", 1)[1] if "," in raw_b64 else raw_b64
            raw_bytes = base64.b64decode(body)
            if len(raw_bytes) > MAX_CHAT_UPLOAD_BYTES:
                self.broadcast("toast", {"kind": "error", "title": "Вложение отклонено", "text": "Изображение превышает 15 МБ."})
                return None
            CLIPBOARD_DIR.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(filename).stem).strip("_") if filename else "hud_clip"
            stem = stem or "hud_clip"
            out_path = CLIPBOARD_DIR / f"{stem}_{int(time.time() * 1000)}{ext}"
            out_path.write_bytes(raw_bytes)
            self._bind_active_image(out_path, prompt=f"Прикреплённое изображение: {out_path.name}")
            self.append_log("INFO", f"Прикреплено изображение: {out_path.name}")
            return str(out_path)
        except Exception as exc:
            self.append_log("ERR", f"Ошибка вставки изображения: {exc}")
            return None

    def _attach_file_payload(self, filename: str, raw_b64: str) -> Optional[Dict[str, str]]:
        clean_name = Path(filename or "file").name
        ext = Path(clean_name).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTS:
            msg = f"Тип файла «{ext or 'без расширения'}» не поддерживается."
            self.append_log("ERR", msg)
            self.broadcast("toast", {"kind": "error", "title": "Вложение отклонено", "text": msg})
            return None
        if not raw_b64:
            return None
        if ext in ALLOWED_IMAGE_EXTS:
            saved = self._attach_image_b64(raw_b64, filename=clean_name)
            return {"kind": "image", "name": clean_name, "path": saved} if saved else None
        try:
            body = raw_b64.split(",", 1)[1] if "," in raw_b64 else raw_b64
            raw_bytes = base64.b64decode(body)
            if len(raw_bytes) > MAX_CHAT_UPLOAD_BYTES:
                msg = f"Файл {clean_name} превышает 15 МБ."
                self.broadcast("toast", {"kind": "error", "title": "Вложение отклонено", "text": msg})
                return None
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(clean_name).stem).strip("_") or "upload"
            out_path = UPLOADS_DIR / f"{stem}_{int(time.time() * 1000)}{ext}"
            out_path.write_bytes(raw_bytes)
            self.append_log("INFO", f"Прикреплён файл: {out_path.name} ({len(raw_bytes)} байт)")
            return {"kind": "file", "name": clean_name, "path": str(out_path)}
        except Exception as exc:
            self.append_log("ERR", f"Ошибка сохранения файла {clean_name}: {exc}")
            return None

    def _submit_chat(self, text: str, attachments: Optional[List[Dict[str, str]]] = None) -> None:
        att_list = list(attachments or [])
        agent_input = text
        if att_list:
            notes = []
            for att in att_list:
                tag = "Прикреплённое изображение" if att.get("kind") == "image" else "Прикреплённый файл"
                notes.append(f"[{tag}: {att.get('path')}]")
            agent_input = f"{text}\n" + "\n".join(notes)

        user_msg = {
            "id": f"u_{int(time.time() * 1000)}",
            "author": "Вы",
            "role": "user",
            "text": text,
            "time": time.strftime("%H:%M:%S"),
            "badge": f"📎 {len(att_list)}" if att_list else None,
            "attachments": [{"kind": a.get("kind"), "name": a.get("name"), "path": a.get("path")} for a in att_list],
            "artifacts": [],
            "created_files": [],
            "suggestions": [],
        }
        with self._lock:
            self.chat_history.append(user_msg)
            self.is_busy = True
        self.broadcast("chat_message", user_msg)
        self.append_log("USER", text + (f" ({len(att_list)} влож.)" if att_list else ""))
        self.set_state("thinking", "АНАЛИЗ ЗАПРОСА")
        threading.Thread(target=self._worker_agent, args=(agent_input,), daemon=True).start()

    def _worker_agent(self, user_input: str) -> None:
        try:
            resp = self.agent.process(user_input)
            work_entry = build_work_result_entry(resp, query=user_input)
            self.recent_results.append(work_entry)
            if len(self.recent_results) > 20:
                self.recent_results.pop(0)

            has_err = not work_entry.get("success", True)
            raw_ans = (work_entry.get("error") or work_entry.get("message") or "Выполнено.") if has_err else (work_entry.get("message") or "Действие выполнено.")
            artifacts = [_artifact_to_public(a) for a in (work_entry.get("artifacts") or [])]
            chips = [{"label": lbl, "prompt": pr} for lbl, pr in suggest_followups(resp if isinstance(resp, dict) else work_entry)]

            msg = {
                "id": f"a_{int(time.time() * 1000)}",
                "author": "Акакий",
                "role": "assistant",
                "text": str(raw_ans),
                "time": time.strftime("%H:%M:%S"),
                "badge": work_entry.get("domain_badge") or (str(work_entry.get("type") or "").upper() or "CORE"),
                "artifacts": artifacts,
                "created_files": list(work_entry.get("created_files") or []),
                "suggestions": chips,
                "is_error": has_err,
            }
            with self._lock:
                self.chat_history.append(msg)
                self.is_busy = False

            self.broadcast("chat_message", msg)
            self.append_log("ERR" if has_err else "DONE", f"[{work_entry.get('type')}] {str(raw_ans)[:140]}")
            self.set_state("error" if has_err else "success", "СБОЙ" if has_err else "ВЫПОЛНЕНО")
            self._broadcast_data_refresh()
            time.sleep(1.2)
            if not self.is_busy and not self.voice_active:
                self.set_state("idle", "ГОТОВ")
        except Exception as exc:
            err_msg = {
                "id": f"e_{int(time.time() * 1000)}",
                "author": "Акакий",
                "role": "assistant",
                "text": f"Ошибка выполнения: {exc}",
                "time": time.strftime("%H:%M:%S"),
                "badge": "ERR",
                "artifacts": [],
                "created_files": [],
                "suggestions": [{"label": lbl, "prompt": pr} for lbl, pr in DEFAULT_SUGGESTION_CHIPS],
                "is_error": True,
            }
            with self._lock:
                self.chat_history.append(err_msg)
                self.is_busy = False
            self.broadcast("chat_message", err_msg)
            self.append_log("ERR", str(exc))
            self.set_state("error", "ОШИБКА")

    def _on_confirmation_requested(self, tool_name: str, kwargs: Dict[str, Any]) -> bool:
        cid = f"cfm_{secrets.token_hex(6)}"
        ev = threading.Event()
        record = {"event": ev, "approved": False}
        with self._lock:
            self._pending_confirms[cid] = record
        self.broadcast("confirm_request", {
            "id": cid,
            "tool": str(tool_name),
            "details": json.dumps(kwargs or {}, ensure_ascii=False, indent=2)[:800],
        })
        ev.wait(timeout=120.0)
        with self._lock:
            res = bool(self._pending_confirms.pop(cid, {}).get("approved", False))
        return res

    def _on_action_observed(self, event_type: str, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        t_name = str(data.get("tool") or data.get("agent") or "")
        if event_type == "before_tool":
            self.set_state("working", f"РАБОТА: {t_name[:18].upper()}")
            self.append_log("TOOL", f"Запуск инструмента: {t_name}")
            if "image" in t_name:
                self.active_agents["ImageAgent"] = "активен"
            elif "file" in t_name or "pdf" in t_name:
                self.active_agents["FileAgent"] = "активен"
        elif event_type == "after_tool":
            t_res = data.get("result")
            ok = not (isinstance(t_res, dict) and t_res.get("success") is False)
            self.append_log("DONE" if ok else "ERR", f"Завершён инструмент: {t_name}")
            self.active_agents["ImageAgent"] = "ожидание"
            self.active_agents["FileAgent"] = "ожидание"

    def _on_reminder_due(self, reminder: Dict[str, Any]) -> None:
        text = str(reminder.get("text") or "Напоминание")
        self.broadcast("reminder_due", {
            "id": reminder.get("id"),
            "text": text,
            "remind_at": reminder.get("remind_at", ""),
        })
        self.append_log("INFO", f"Наступило напоминание: {text}")
        if getattr(self.settings, "notification_sound", True):
            try:
                from notifications.sound import play_system_sound
                play_system_sound()
            except Exception:
                pass

    def _on_voice_event(self, event_type: str, data: Dict[str, Any]) -> None:
        payload = data if isinstance(data, dict) else {}
        if event_type in ("voice_audio_level", "audio_level"):
            self.set_audio_level(float(payload.get("level", 0.0)))
        elif event_type in ("voice_state", "state"):
            st = str(payload.get("state") or "idle")
            if st in self.VALID_STATES:
                self.set_state(st)
            if st == "speaking" and self.voice is not None and getattr(self.voice, "tts", None) is not None:
                tts_obj = self.voice.tts
                self.append_log("VOICE", f"Озвучка [{getattr(tts_obj, 'tts_engine', '')}/{getattr(tts_obj, 'tts_voice', '')}]")
                last_err = getattr(tts_obj, "last_error", None)
                if last_err:
                    self.append_log("ERR", f"Предыдущий сбой TTS: {last_err}")
            if st == "idle" and self.voice is not None and not getattr(self.voice, "is_running", False):
                if self.voice_active:
                    self.voice_active = False
                    self.set_audio_level(0.0)
                    self.broadcast("service_status", {"voice_active": False})
        elif event_type in ("voice_recognized", "recognized"):
            txt = str(payload.get("text") or "").strip()
            if txt:
                user_msg = {
                    "id": f"vu_{int(time.time() * 1000)}",
                    "author": "Вы (Голос)",
                    "role": "user",
                    "text": txt,
                    "time": time.strftime("%H:%M:%S"),
                    "badge": "ГОЛОС",
                    "artifacts": [],
                    "created_files": [],
                    "suggestions": [],
                }
                with self._lock:
                    self.chat_history.append(user_msg)
                self.broadcast("chat_message", user_msg)
                self.append_log("VOICE", f"Распознано: {txt}")
        elif event_type in ("voice_agent_result", "result"):
            res_payload = payload.get("payload", payload) if "payload" in payload else payload
            v_query = str(payload.get("query") or "")
            work_entry = build_work_result_entry(res_payload, query=v_query)
            self.recent_results.append(work_entry)
            if len(self.recent_results) > 20:
                self.recent_results.pop(0)
            has_err = not work_entry.get("success", True)
            raw_ans = (
                f"Ошибка: {work_entry.get('error') or 'Действие не выполнено.'}"
                if has_err
                else str(work_entry.get("message") or work_entry.get("answer") or "")
            )
            artifacts = [_artifact_to_public(a) for a in (work_entry.get("artifacts") or [])]
            chips = [{"label": lbl, "prompt": pr} for lbl, pr in suggest_followups(res_payload if isinstance(res_payload, dict) else work_entry)]
            if raw_ans:
                msg = {
                    "id": f"va_{int(time.time() * 1000)}",
                    "author": "Акакий (Голос)",
                    "role": "assistant",
                    "text": raw_ans,
                    "time": time.strftime("%H:%M:%S"),
                    "badge": work_entry.get("domain_badge") or "ГОЛОС",
                    "artifacts": artifacts,
                    "created_files": list(work_entry.get("created_files") or []),
                    "suggestions": chips,
                    "is_error": has_err,
                }
                with self._lock:
                    self.chat_history.append(msg)
                self.broadcast("chat_message", msg)
                self.append_log("ERR" if has_err else "DONE", f"Голосовой ответ [{work_entry.get('type')}]: {raw_ans[:120]}")
            self._broadcast_data_refresh()
        elif event_type in ("voice_mode_toggle", "stopped"):
            enabled = bool(payload.get("enabled", False)) if event_type == "voice_mode_toggle" else False
            self.voice_active = enabled
            if not enabled:
                self.set_audio_level(0.0)
                self.set_state("idle", "ГОТОВ")
                self.append_log("VOICE", "Голосовой режим отключён.")
            self.broadcast("service_status", {"voice_active": self.voice_active})
        elif event_type == "voice_error":
            err_msg = str(payload.get("message") or "Сбой голосового сеанса")
            self.set_state("error", "СБОЙ ГОЛОСА")
            self.append_log("ERR", f"Голосовой сбой: {err_msg}")
            self.broadcast("toast", {"kind": "error", "title": "Голосовой режим", "text": err_msg})

    def _toggle_voice(self) -> None:
        if self.voice is None:
            try:
                from voice.service import VoiceService
                self.voice = VoiceService(agent=self.agent, event_sink=self._on_voice_event)
                # Переиспользуем единый движок TTS вместо двух параллельных экземпляров
                if self._preview_tts is not None and hasattr(self.voice, "tts"):
                    old_tts = self.voice.tts
                    self.voice.tts = self._preview_tts
                    self._preview_tts = None
                    if hasattr(self.voice, "_sync_pipeline"):
                        self.voice._sync_pipeline()
                    if old_tts is not None and old_tts is not self.voice.tts and hasattr(old_tts, "shutdown"):
                        try:
                            old_tts.shutdown()
                        except Exception:
                            pass
                if hasattr(self.voice, "tts") and self.voice.tts is not None:
                    self.voice.tts.on_audio_level = self.set_audio_level
            except Exception as exc:
                self.broadcast("toast", {"kind": "error", "title": "Голосовой режим", "text": f"Недоступен: {exc}"})
                self.append_log("ERR", f"VoiceService недоступен: {exc}")
                return

        if self.voice_active:
            try:
                if hasattr(self.voice, "stop_session"):
                    self.voice.stop_session()
                elif hasattr(self.voice, "stop"):
                    self.voice.stop()
            except Exception:
                pass
            self.voice_active = False
            self.set_audio_level(0.0)
            self.set_state("idle", "ГОТОВ")
        else:
            try:
                if hasattr(self.voice, "start_session"):
                    started = self.voice.start_session(continuous=True)
                    self.voice_active = bool(started) if started is not None else True
                elif hasattr(self.voice, "start"):
                    self.voice.start()
                    self.voice_active = True
                if self.voice_active:
                    self.set_state("listening", "СЛУШАЮ")
                    self.append_log("VOICE", "Голосовой сеанс запущен.")
            except Exception as exc:
                self.broadcast("toast", {"kind": "error", "title": "Микрофон", "text": str(exc)})
                self.append_log("ERR", f"Ошибка запуска микрофона: {exc}")
                self.voice_active = False
        self.broadcast("service_status", {"voice_active": self.voice_active})

    def _power_off_models_worker(self) -> None:
        self.set_state("working", "ВЫГРУЗКА VRAM")
        msgs = []
        try:
            if self.ollama_mgr:
                _, m = self.ollama_mgr.unload_models()
                msgs.append(f"Ollama: {m}")
            else:
                from infrastructure.ollama_manager import get_ollama_manager
                _, m = get_ollama_manager().unload_models()
                msgs.append(f"Ollama: {m}")
        except Exception as exc:
            msgs.append(f"Ollama: {exc}")
        try:
            if self.comfyui_mgr and hasattr(self.comfyui_mgr, "free_vram"):
                self.comfyui_mgr.free_vram()
                msgs.append("ComfyUI VRAM очищена")
        except Exception as exc:
            msgs.append(f"ComfyUI: {exc}")
        summary = " | ".join(msgs)
        self.append_log("SYS", f"Выгрузка моделей: {summary}")
        self.broadcast("toast", {"kind": "success", "title": "VRAM освобождена", "text": summary})
        self.set_state("idle", "ГОТОВ")

    def _get_ollama_mgr(self) -> Any:
        if self.ollama_mgr is not None:
            return self.ollama_mgr
        from infrastructure.ollama_manager import get_ollama_manager
        return get_ollama_manager()

    def _list_ollama_models(self, notify: bool = True) -> Dict[str, Any]:
        try:
            mgr = self._get_ollama_mgr()
            running = bool(mgr.is_running())
            models = list(mgr.list_installed_models()) if running else []
        except Exception as exc:
            running = False
            models = []
            if notify:
                self.broadcast("toast", {"kind": "error", "title": "Ollama", "text": str(exc)})
        self._ollama_running = running
        self._ollama_models = models
        out = {
            "success": running,
            "running": running,
            "models": models,
            "local_model": str(getattr(self.settings, "local_model", "qwen3:8b")),
            "vision_model": str(getattr(self.settings, "vision_model", "qwen3-vl:4b")),
        }
        self.broadcast("ollama_models", out)
        if notify:
            if running:
                msg = f"Найдено моделей: {len(models)}" if models else "Ollama запущен, но список моделей пуст."
                self.broadcast("toast", {"kind": "success", "title": "Модели Ollama", "text": msg})
            else:
                self.broadcast("toast", {"kind": "error", "title": "Ollama недоступен", "text": "Запустите Ollama (ollama serve) и повторите обновление."})
        return out

    def _test_ollama(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        local_model = str(payload.get("local_model") or getattr(self.settings, "local_model", "qwen3:8b") or "qwen3:8b").strip()
        vision_model = str(payload.get("vision_model") or getattr(self.settings, "vision_model", "qwen3-vl:4b") or "qwen3-vl:4b").strip()
        try:
            mgr = self._get_ollama_mgr()
            running = bool(mgr.is_running())
            if not running:
                self._ollama_running = False
                self._ollama_models = []
                self.broadcast("ollama_models", {"running": False, "models": [], "local_model": local_model, "vision_model": vision_model})
                msg = "Ollama не запущен (http://localhost:11434). Запустите ollama serve."
                self.broadcast("toast", {"kind": "error", "title": "Проверка Ollama", "text": msg})
                return {"success": False, "running": False, "message": msg}
            models = list(mgr.list_installed_models())
            self._ollama_running = True
            self._ollama_models = models
            ok_local, msg_local = mgr.check_model_available(local_model)
            ok_vision, msg_vision = mgr.check_vision_model_available(vision_model)
            ok = bool(ok_local and ok_vision)
            summary = f"{msg_local} | {msg_vision}"
            self.broadcast("ollama_models", {
                "running": True,
                "models": models,
                "local_model": local_model,
                "vision_model": vision_model,
                "local_ok": bool(ok_local),
                "vision_ok": bool(ok_vision),
            })
            self.broadcast("toast", {
                "kind": "success" if ok else "amber",
                "title": "Проверка Ollama",
                "text": summary,
            })
            return {"success": ok, "running": True, "local_ok": bool(ok_local), "vision_ok": bool(ok_vision), "models": models, "message": summary}
        except Exception as exc:
            msg = str(exc)
            self.broadcast("toast", {"kind": "error", "title": "Проверка Ollama", "text": msg})
            return {"success": False, "running": False, "message": msg}

    def _delete_cloud_key(self) -> Dict[str, Any]:
        try:
            from tools.secrets import get_secrets_manager
            get_secrets_manager().delete_secret("cloud_llm_api_key")
        except Exception as exc:
            self.broadcast("toast", {"kind": "error", "title": "DPAPI ключ", "text": str(exc)})
            return {"success": False, "error": str(exc)}
        if hasattr(self.agent, "refresh_ai_client"):
            try:
                self.agent.refresh_ai_client()
            except Exception:
                pass
        self.append_log("SETTINGS", "Облачный API-ключ удалён из DPAPI.")
        self.broadcast("toast", {"kind": "success", "title": "Ключ удалён", "text": "API-ключ удалён из зашифрованного хранилища Windows DPAPI."})
        self._broadcast_data_refresh()
        return {"success": True}

    def _get_tts_engine(self) -> Any:
        if self.voice is not None and getattr(self.voice, "tts", None) is not None:
            self.voice.tts.on_audio_level = self.set_audio_level
            return self.voice.tts
        if self._preview_tts is None:
            from voice.tts import TextToSpeechEngine
            self._preview_tts = TextToSpeechEngine()
        self._preview_tts.on_audio_level = self.set_audio_level
        return self._preview_tts

    def _apply_tts_settings_to_engines(self) -> None:
        for tts_target in (
            getattr(self.voice, "tts", None) if self.voice is not None else None,
            self._preview_tts,
        ):
            if tts_target is not None and hasattr(tts_target, "apply_settings"):
                try:
                    tts_target.apply_settings(
                        engine=self.settings.tts_engine,
                        voice=self.settings.tts_voice,
                        rate=self.settings.tts_rate,
                        pitch=self.settings.tts_pitch,
                        gemini_model=self.settings.tts_gemini_model,
                        ref_audio=self.settings.tts_ref_audio,
                        ref_text=self.settings.tts_ref_text,
                    )
                except Exception:
                    pass

    def _save_tts_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        updates: Dict[str, Any] = {}
        for key in ("tts_engine", "tts_voice", "tts_rate", "tts_pitch", "tts_gemini_model", "tts_ref_audio", "tts_ref_text"):
            if key in payload:
                updates[key] = payload[key]
        if not updates:
            return {"success": False, "error": "Нет параметров TTS."}
        self.settings.from_dict(updates, save=True)
        self._apply_tts_settings_to_engines()
        self.append_log("SETTINGS", f"Голос обновлён и сохранён: {self.settings.tts_engine} / {self.settings.tts_voice} ({self.settings.tts_rate}, {self.settings.tts_pitch}).")
        self.broadcast("toast", {"kind": "success", "title": "Голос сохранён", "text": f"{self.settings.tts_voice} ({self.settings.tts_rate}, {self.settings.tts_pitch})"})
        return {"success": True, "settings": self._get_settings_public()}

    def _preview_tts_voice(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        text = str(payload.get("text") or "Привет! Я Акакий. Системы CORE 2.5 готовы к работе.").strip()
        override = {
            "engine": str(payload.get("tts_engine") or getattr(self.settings, "tts_engine", "gemini_tts")).strip(),
            "voice": str(payload.get("tts_voice") or getattr(self.settings, "tts_voice", "Charon")).strip(),
            "rate": str(payload.get("tts_rate") or getattr(self.settings, "tts_rate", "+0%")).strip(),
            "pitch": str(payload.get("tts_pitch") or getattr(self.settings, "tts_pitch", "+0Hz")).strip(),
            "gemini_model": str(payload.get("tts_gemini_model") or getattr(self.settings, "tts_gemini_model", "gemini-2.5-flash-preview-tts")).strip(),
        }
        try:
            tts = self._get_tts_engine()
            tts.stop()

            def _on_preview_start() -> None:
                if not self.is_busy and not self.voice_active:
                    self.set_state("speaking", "ОТВЕТ")

            def _on_preview_finish() -> None:
                self.set_audio_level(0.0)
                if not self.is_busy and not self.voice_active:
                    self.set_state("idle", "ГОТОВ")

            tts.speak(text, on_start=_on_preview_start, on_finish=_on_preview_finish, override=override)
            label = f"{override['engine']} • {override['voice']}"
            self.broadcast("toast", {"kind": "success", "title": "Прослушивание голоса", "text": f"Воспроизвожу ({label})..."})
            return {"success": True, "engine": override["engine"], "voice": override["voice"]}
        except Exception as exc:
            self.broadcast("toast", {"kind": "error", "title": "Ошибка TTS", "text": str(exc)})
            return {"success": False, "error": str(exc)}

    def _stop_tts_voice(self) -> Dict[str, Any]:
        try:
            if self.voice is not None and getattr(self.voice, "tts", None) is not None:
                self.voice.tts.stop()
            if self._preview_tts is not None:
                self._preview_tts.stop()
            self.set_audio_level(0.0)
            if not self.is_busy and not self.voice_active:
                self.set_state("idle", "ГОТОВ")
            return {"success": True}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def _upload_voice_sample(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        raw_name = str(payload.get("filename") or "voice_sample.wav").strip()
        ext = Path(raw_name).suffix.lower()
        if ext not in ALLOWED_VOICE_SAMPLE_EXTS:
            msg = "Поддерживаются только аудиофайлы .wav, .mp3 или .ogg."
            self.broadcast("toast", {"kind": "error", "title": "Образец голоса", "text": msg})
            return {"success": False, "error": msg}

        raw_b64 = str(payload.get("data_b64") or "").strip()
        if not raw_b64:
            return {"success": False, "error": "Пустой файл."}
        try:
            body = raw_b64.split(",", 1)[1] if "," in raw_b64 else raw_b64
            raw_bytes = base64.b64decode(body)
        except Exception as exc:
            return {"success": False, "error": f"Ошибка декодирования файла: {exc}"}

        if len(raw_bytes) > MAX_VOICE_SAMPLE_BYTES:
            msg = "Файл слишком большой (максимум 15 МБ). Загрузите 5–15 секунд речи."
            self.broadcast("toast", {"kind": "error", "title": "Образец голоса", "text": msg})
            return {"success": False, "error": msg}

        VOICE_SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw_name).stem).strip("_") or "sample"
        out_path = VOICE_SAMPLES_DIR / f"{safe_stem}{ext}"
        out_path.write_bytes(raw_bytes)
        rel_or_abs = str(out_path)
        self.settings.set("tts_ref_audio", rel_or_abs, save=True)
        if self.voice is not None and getattr(self.voice, "tts", None) is not None:
            try:
                self.voice.tts.apply_settings(ref_audio=rel_or_abs)
            except Exception:
                pass
        self.append_log("SETTINGS", f"Загружен образец голоса: {out_path.name} ({len(raw_bytes)} байт).")
        self.broadcast("toast", {"kind": "success", "title": "Образец сохранён", "text": f"Файл {out_path.name} готов для будущего клонирования (Qwen3-TTS)."})
        self._broadcast_data_refresh()
        return {"success": True, "path": rel_or_abs, "filename": out_path.name}

    def _save_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        updates: Dict[str, Any] = {}
        for key in (
            "notification_sound",
            "speak_reminders",
            "local_model",
            "vision_model",
            "llm_mode",
            "cloud_provider_url",
            "cloud_model",
            "cloud_share_memory",
            "cloud_allow_files",
            "allow_network_tools",
            "tts_engine",
            "tts_voice",
            "tts_rate",
            "tts_pitch",
            "tts_gemini_model",
            "tts_ref_audio",
            "tts_ref_text",
        ):
            if key in payload:
                updates[key] = payload[key]

        raw_url = str(updates.get("cloud_provider_url") or "").strip()
        if raw_url:
            try:
                from tools.cloud_llm import validate_provider_url
                updates["cloud_provider_url"] = validate_provider_url(raw_url)
            except Exception as exc:
                self.broadcast("toast", {"kind": "error", "title": "Настройки Cloud LLM", "text": str(exc)})
                return {"success": False, "error": str(exc)}

        self.settings.from_dict(updates, save=True)
        api_key = str(payload.get("cloud_api_key") or "").strip()
        if api_key:
            from tools.secrets import get_secrets_manager
            get_secrets_manager().set_secret("cloud_llm_api_key", api_key)

        if hasattr(self.agent, "refresh_ai_client"):
            try:
                self.agent.refresh_ai_client()
            except Exception:
                pass

        self._apply_tts_settings_to_engines()

        self.append_log("SETTINGS", f"Настройки сохранены (LLM: {self.settings.llm_mode}, local: {self.settings.local_model}, TTS: {self.settings.tts_engine}/{self.settings.tts_voice}).")
        self.broadcast("toast", {"kind": "success", "title": "Настройки сохранены", "text": f"LLM: {self.settings.llm_mode} • Голос: {self.settings.tts_voice}"})
        self._broadcast_data_refresh()
        return {"success": True}

    def _test_cloud(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = str(payload.get("cloud_provider_url") or self.settings.cloud_provider_url or "").strip()
        model = str(payload.get("cloud_model") or self.settings.cloud_model or "gpt-4o-mini").strip()
        api_key = str(payload.get("cloud_api_key") or "").strip()
        if not api_key:
            try:
                from tools.secrets import get_secrets_manager
                api_key = get_secrets_manager().get_secret("cloud_llm_api_key") or ""
            except Exception:
                api_key = ""
        try:
            from tools.cloud_llm import OpenAICompatibleClient
            client = OpenAICompatibleClient(base_url=url, model=model, api_key=api_key, timeout=15)
            ok, msg = client.test_connection()
        except Exception as exc:
            ok, msg = False, str(exc)
        self.broadcast("toast", {"kind": "success" if ok else "error", "title": "Проверка Cloud LLM", "text": msg})
        return {"success": ok, "message": msg}

    def _open_artifact_safe(self, raw_path: str) -> Dict[str, Any]:
        if not raw_path:
            return {"success": False, "error": "Путь не указан."}
        try:
            p = Path(raw_path).resolve()
            if not p.exists() or not (p.is_relative_to(PROJECT_PATH.resolve()) or p.is_relative_to(GENERATED_DIR)):
                return {"success": False, "error": "Доступ к пути запрещён."}
            os.startfile(str(p))  # type: ignore[attr-defined]
            return {"success": True}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def _on_comfyui_status(self, ok: bool, text: str) -> None:
        self.comfyui_status = {"ok": bool(ok), "text": str(text)[:24]}
        self.broadcast("service_status", {"comfyui": self.comfyui_status})
        self.append_log("SYS" if ok else "ERR", f"ComfyUI: {text}")


def launch_hud(start_backends: bool = True) -> None:
    """Точка входа для запуска современного окна «Акакий // CORE 2.5» Web HUD."""
    import sys
    from infrastructure.comfyui_manager import get_comfyui_manager
    from infrastructure.ollama_manager import get_ollama_manager

    settings = get_app_settings()
    ollama_mgr = None
    comfyui_mgr = None
    if start_backends:
        if getattr(settings, "llm_mode", "local_only") != "cloud_only":
            ollama_mgr = get_ollama_manager()
            ollama_mgr.start_or_connect()
        if bool(settings.get("auto_start_comfyui", True)):
            comfyui_mgr = get_comfyui_manager()

    server = AkakiyHudServer(ollama_mgr=ollama_mgr, comfyui_mgr=comfyui_mgr)
    if comfyui_mgr is not None:
        comfyui_mgr.start_async(callback=server._on_comfyui_status)

    started_at = time.time()
    server.start_servers()
    url = server.build_app_url()
    if sys.stdout is not None:
        try:
            print(f"\n[Akakiy CORE 2.5 Stark HUD] Запущен: {url}\n", flush=True)
        except Exception:
            pass

    used_native_window = False
    try:
        try:
            import webview
            webview.create_window(
                "АКАКИЙ // CORE 2.5",
                url=url,
                width=1480,
                height=920,
                min_size=(1024, 680),
                background_color="#03070e",
                text_select=True,
                resizable=True,
            )
            used_native_window = True
            webview.start(gui="edgechromium", debug=False, private_mode=True)
        except Exception as exc:
            logger.warning("pywebview недоступен (%s), резервный запуск через браузер.", exc)
            used_native_window = False

        if not used_native_window:
            proc = server.launch()
            if proc is not None:
                proc.wait()
                # Если браузер делегировал окно существующему процессу и сразу вернулся,
                # держим сервер живым, пока открыто хотя бы одно WebSocket-подключение.
                if time.time() - started_at < 3.0:
                    had_client = False
                    idle_since = None
                    while True:
                        time.sleep(0.5)
                        if server._clients:
                            had_client = True
                            idle_since = None
                        elif had_client:
                            if idle_since is None:
                                idle_since = time.time()
                            elif time.time() - idle_since >= 4.0:
                                break
                        elif time.time() - started_at >= 20.0:
                            break
            else:
                while True:
                    time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        if comfyui_mgr is not None:
            try:
                comfyui_mgr.cleanup()
            except Exception:
                pass
        if ollama_mgr is not None:
            try:
                ollama_mgr.cleanup()
            except Exception:
                pass
