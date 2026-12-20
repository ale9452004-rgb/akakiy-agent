"""Позволяет запускать интерфейс командой `python -m ui.web_hud`."""

from ui.web_hud.server import launch_hud

if __name__ == "__main__":
    launch_hud(start_backends=True)
