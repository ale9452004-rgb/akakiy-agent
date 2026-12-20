"""
Пакет современного Web HUD интерфейса «Акакий // CORE 2.5» (Classic Stark HUD — Holo Cyan).

Работает поверх локального HTTP + WebSocket сервера в окне Microsoft Edge / Chrome (`--app=`).
Старый Tkinter Desktop Hub (`gui.py`) остаётся полностью рабочим как fallback (`--gui`).
"""

from ui.web_hud.server import AkakiyHudServer, launch_hud

__all__ = ["AkakiyHudServer", "launch_hud"]
