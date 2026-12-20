"""
Тесты модуля управления программами, окнами и буфером обмена Windows (Этап 42: PCControl).
"""

import unittest
from unittest.mock import MagicMock, patch

from skills.registry import load_builtin_skills
from skills.system import SystemSkill
from tools import pc_control
from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy
from tools.registry import TOOLS
from tools.router import CommandRouter


class TestPCControl(unittest.TestCase):
    def test_find_program_with_russian_aliases_and_fuzzy(self):
        catalog = [
            {"name": "notepad", "target": "notepad.exe"},
            {"name": "Google Chrome", "target": r"C:\ProgramData\...\Google Chrome.lnk"},
            {"name": "Telegram Desktop", "target": r"C:\Users\u\Telegram.lnk"},
            {"name": "Visual Studio Code", "target": r"C:\Users\u\VSCode.lnk"},
        ]
        m1 = pc_control.find_program("блокнот", programs=catalog)
        self.assertEqual(m1["target"], "notepad.exe")

        m2 = pc_control.find_program("телега", programs=catalog)
        self.assertIn("Telegram", m2["name"])

        m3 = pc_control.find_program("настройки", programs=catalog)
        self.assertEqual(m3["target"], "ms-settings:")

        self.assertIsNone(pc_control.find_program("несуществующая_программа_xyz", programs=catalog))

    def test_open_program_mocked(self):
        with patch("tools.pc_control.find_program", return_value={"name": "notepad", "target": "notepad.exe"}):
            with patch("tools.pc_control.subprocess.Popen") as mock_popen:
                res = pc_control.open_program("блокнот")
        self.assertTrue(res["success"])
        mock_popen.assert_called_once()

    def test_close_program_respects_protected_processes(self):
        fake_wins = [
            (101, "notepad", "Безымянный — Блокнот"),
            (102, "explorer", "Проводник"),
        ]
        with patch("tools.pc_control._visible_windows", return_value=fake_wins), \
             patch.object(pc_control, "win32gui") as mock_gui:
            res = pc_control.close_program("блокнот")
            self.assertTrue(res["success"])
            mock_gui.PostMessage.assert_called_once_with(101, pc_control.WM_CLOSE, 0, 0)

            res_prot = pc_control.close_program("проводник")
            self.assertFalse(res_prot["success"])

    def test_control_window_left_snap_mocked(self):
        fake_wins = [(201, "chrome", "Google Chrome")]
        with patch("tools.pc_control._visible_windows", return_value=fake_wins), \
             patch.object(pc_control, "win32gui") as mock_gui, \
             patch.object(pc_control, "win32api") as mock_api, \
             patch.object(pc_control, "win32con") as mock_con:
            mock_api.GetMonitorInfo.return_value = {"Work": (0, 0, 1920, 1040)}
            res = pc_control.control_window("хром", "left")
            self.assertTrue(res["success"])
            mock_gui.MoveWindow.assert_called_once_with(201, 0, 0, 960, 1040, True)

    def test_type_text_blocks_unsafe_processes(self):
        fake_wins = [(301, "powershell", "Windows PowerShell")]
        with patch("tools.pc_control._visible_windows", return_value=fake_wins):
            res = pc_control.type_text("powershell", "Remove-Item -Recurse")
            self.assertFalse(res["success"])
            self.assertIn("запрещена", res["error"])

    def test_clipboard_copy_and_read_mocked(self):
        with patch("tools.pc_control._raw_copy_clipboard") as mock_copy, \
             patch("tools.pc_control._raw_read_clipboard", return_value="hello clipboard"):
            c_res = pc_control.copy_text("abc")
            self.assertTrue(c_res["success"])
            mock_copy.assert_called_once_with("abc")

            r_res = pc_control.read_clipboard()
            self.assertTrue(r_res["success"])
            self.assertEqual(r_res["text"], "hello clipboard")

    def test_permissions_router_skill_and_registry(self):
        for t in ("open_program", "close_program", "list_windows", "control_window", "show_desktop", "copy_text", "read_clipboard", "type_text"):
            self.assertIn(t, TOOLS)

        pm = PermissionManager(policy=SecurityPolicy.NORMAL)
        self.assertEqual(pm.assess_tool("list_windows", {}).risk_level, RiskLevel.SAFE)
        self.assertEqual(pm.assess_tool("open_program", {"name": "блокнот"}).risk_level, RiskLevel.LOW)
        self.assertTrue(pm.assess_tool("close_program", {"name": "блокнот"}).requires_confirmation)
        self.assertTrue(pm.assess_tool("type_text", {"window": "notepad", "text": "hi"}).requires_confirmation)
        self.assertTrue(pm.assess_tool("read_clipboard", {}).requires_confirmation)

        reg = load_builtin_skills(include_extended=True)
        skill = reg.get("system")
        self.assertIsInstance(skill, SystemSkill)
        self.assertIs(reg.find_matching_skill("открой блокнот"), skill)

        router = CommandRouter()
        self.assertEqual(router.route("открой блокнот")["tool"], "open_program")
        self.assertEqual(router.route("закрой блокнот")["tool"], "close_program")
        self.assertEqual(router.route("покажи открытые окна")["tool"], "list_windows")
        self.assertEqual(router.route("поставь хром на левую половину экрана")["tool"], "control_window")
        self.assertEqual(router.route("покажи рабочий стол")["tool"], "show_desktop")
        self.assertEqual(router.route("прочитай буфер обмена")["tool"], "read_clipboard")
        # Не должно перехватывать открытие файлов проекта
        self.assertNotEqual(router.route("открой файл config.py").get("tool"), "open_program")


if __name__ == "__main__":
    unittest.main()
