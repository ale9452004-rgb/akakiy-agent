"""
Тесты системного управления Windows, мультимедиа и снимков экрана + Vision (Этап 43).
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from tools import system_tools
from tools.image_tools import bind_active_image_agent, get_active_image, reset_fallback_image_context
from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy, bind_voice_input_context
from tools.registry import TOOLS
from tools.router import CommandRouter


class TestSystemTools(unittest.TestCase):
    def setUp(self):
        reset_fallback_image_context()
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self):
        reset_fallback_image_context()
        self.tmp.cleanup()

    def test_system_status_returns_metrics(self):
        res = system_tools.get_system_status()
        self.assertTrue(res["success"], res.get("error"))
        self.assertGreater(res["ram_total_gb"], 0)
        self.assertGreaterEqual(res["cpu_percent"], 0.0)
        self.assertGreater(res["disk_total_gb"], 0)

    def test_set_volume_and_media_mocked(self):
        bad = system_tools.set_volume(150)
        self.assertFalse(bad["success"])

        with patch("tools.system_tools._set_volume_via_core_audio", return_value=True):
            ok = system_tools.set_volume(45)
            self.assertTrue(ok["success"])
            self.assertEqual(ok["level"], 45)

        with patch("tools.system_tools._press_vk") as mock_vk:
            m_res = system_tools.control_media("play_pause")
            self.assertTrue(m_res["success"])
            mock_vk.assert_called_once_with(system_tools.VK_MEDIA_PLAY_PAUSE)

    def test_theme_and_settings_mocked(self):
        with patch("tools.system_tools.winreg.CreateKey") as mock_key, \
             patch("tools.system_tools.winreg.SetValueEx") as mock_set, \
             patch("tools.system_tools.ctypes.windll.user32.SendMessageTimeoutW"):
            mock_key.return_value.__enter__.return_value = MagicMock()
            res = system_tools.set_windows_theme("dark")
            self.assertTrue(res["success"])
            self.assertEqual(mock_set.call_count, 2)

        with patch("tools.system_tools.os.startfile") as mock_start:
            s_res = system_tools.open_windows_settings("вайфай")
            self.assertTrue(s_res["success"])
            mock_start.assert_called_once_with("ms-settings:network-wifi")

    def test_power_control_mocked(self):
        with patch("tools.system_tools.ctypes.windll.user32.LockWorkStation") as mock_lock:
            res = system_tools.power_control("lock")
            self.assertTrue(res["success"])
            mock_lock.assert_called_once()

        with patch("tools.system_tools.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            res_sd = system_tools.power_control("shutdown")
            self.assertTrue(res_sd["success"])
            res_cancel = system_tools.power_control("cancel")
            self.assertTrue(res_cancel["success"])

    def test_take_screenshot_blocks_private_windows_and_tracks_image_context(self):
        with patch("tools.system_tools._visible_windows", return_value=[(1, "chrome", "KeePassXC — Пароли")]):
            blocked = system_tools.take_screenshot()
            self.assertFalse(blocked["success"])
            self.assertIn("приватн", blocked["error"].lower())

        fake_img = Image.new("RGB", (640, 360), (20, 40, 80))
        with patch("tools.system_tools._visible_windows", return_value=[(2, "notepad", "Заметка — Блокнот")]), \
             patch("tools.system_tools.ImageGrab.grab", return_value=fake_img):
            shot = system_tools.take_screenshot(output_dir=self.tmp_dir)
            self.assertTrue(shot["success"], shot.get("error"))
            shot_path = Path(shot["created_files"][0])
            self.assertTrue(shot_path.is_file())

            # Проверяем связку с ImageContextTracker для последующего inspect_image
            active = get_active_image()
            self.assertTrue(active["has_active_image"])
            self.assertEqual(Path(active["active_image_path"]).resolve(), shot_path.resolve())

    def test_screen_only_and_router_integration(self):
        for name in ("set_volume", "control_media", "set_windows_theme", "open_windows_settings", "system_status", "power_control", "take_screenshot"):
            self.assertIn(name, TOOLS)

        pm = PermissionManager(policy=SecurityPolicy.NORMAL)
        assess_sd = pm.assess_tool("power_control", {"action": "shutdown"})
        self.assertEqual(assess_sd.risk_level, RiskLevel.CRITICAL)
        self.assertTrue(assess_sd.screen_only)
        self.assertTrue(assess_sd.requires_confirmation)

        # Голосовой ввод без экранного GUI-обработчика не может подтвердить screen_only
        with bind_voice_input_context(True):
            approved, msg, _ = pm.check_and_confirm("tool", "power_control", {"action": "shutdown"})
            self.assertFalse(approved)
            self.assertIn("голосом", msg.lower())

        router = CommandRouter()
        self.assertEqual(router.route("статус системы")["tool"], "system_status")
        self.assertEqual(router.route("сделай скриншот")["tool"], "take_screenshot")
        self.assertEqual(router.route("поставь громкость на 60%")["tool"], "set_volume")
        self.assertEqual(router.route("включи тёмную тему")["tool"], "set_windows_theme")
        self.assertEqual(router.route("открой настройки wifi")["tool"], "open_windows_settings")
        self.assertEqual(router.route("выключи компьютер")["tool"], "power_control")


if __name__ == "__main__":
    unittest.main()
