"""
Целевые модульные тесты для исправлений по результатам аудита кода Акакия.
"""

from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

from agents.coding import CodingAgent as DomainCodingAgent
from agents.household import HouseholdAgent
from tools.agent import Agent
from tools.agents.context import AgentContext
from tools.agents.file import FileAgent
from tools.agents.image import ImageAgent
from tools.agents.result import AgentResult
from tools.dispatcher import set_confirmation_handler
from tools.files import list_files
from tools.household import HouseholdManager
from tools.image_tools import edit_image, inspect_image, select_image
from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy, reset_permission_manager
from tools.terminal import run_command
from tools.validation import validate_project
from ui.views.home import HomeView


class TestSecurityAndPermissionsFixes(unittest.TestCase):
    """Проверка закрытия обходов безопасности и разрешений."""

    def setUp(self):
        reset_permission_manager()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.mgr = PermissionManager(project_path=self.temp_dir.name)

    def tearDown(self):
        set_confirmation_handler(None)
        reset_permission_manager()
        self.temp_dir.cleanup()

    def test_compound_shell_commands_not_classified_as_safe(self):
        for cmd in (
            "git status; whoami",
            "echo ok && Remove-Item foo",
            "dir | Out-File out.txt",
            "echo $(whoami)",
        ):
            assessment = self.mgr.assess_tool("run_command", {"command": cmd})
            self.assertNotEqual(
                assessment.risk_level,
                RiskLevel.SAFE,
                f"Составная команда '{cmd}' не должна классифицироваться как SAFE",
            )
            self.assertTrue(assessment.requires_confirmation)

    def test_non_tty_without_handler_denies_high_risk(self):
        assessment = self.mgr.assess_tool("run_command", {"command": "Get-Process"})
        self.assertEqual(assessment.risk_level, RiskLevel.HIGH)
        with patch("sys.stdin.isatty", return_value=False):
            self.assertFalse(self.mgr.request_confirmation(assessment))

    def test_protected_files_blocked_in_file_and_coding_agents(self):
        a_file = self.mgr.assess_subagent("file", context=AgentContext(task="создай", metadata={"action": "create", "filename": ".env"}))
        self.assertFalse(a_file.allowed)
        self.assertEqual(a_file.risk_level, RiskLevel.CRITICAL)

        a_code = self.mgr.assess_subagent("coding", context=AgentContext(task="правь", metadata={"edits": [{"file": ".git/config", "old_text": "a", "new_text": "b"}]}))
        self.assertFalse(a_code.allowed)
        self.assertEqual(a_code.risk_level, RiskLevel.CRITICAL)

        fa = FileAgent(project_path=self.temp_dir.name)
        res_fa = fa.create(".env", "SECRET=1")
        self.assertFalse(res_fa.success)

    def test_household_agent_respects_confirmation_rejection_for_delete(self):
        hm = HouseholdManager(storage_path=Path(self.temp_dir.name) / "hh.json")
        hm.create_task("Важная задача")
        agent = HouseholdAgent(household_manager=hm)

        set_confirmation_handler(lambda tool, kw: False)
        res = agent.execute("удали задачу 1")
        self.assertFalse(res.success)
        self.assertIn("отменил", res.error.lower())
        self.assertEqual(len(hm.tasks), 1)

    def test_domain_coding_agent_respects_confirmation_rejection(self):
        py_file = Path(self.temp_dir.name) / "mod.py"
        py_file.write_text("X = 1\n", encoding="utf-8")
        agent = DomainCodingAgent(project_path=self.temp_dir.name)

        set_confirmation_handler(lambda tool, kw: False)
        res = agent.execute(f"замени 'X = 1' на 'X = 2' в файле {py_file.name}", files=[str(py_file)])
        self.assertFalse(res.success)
        self.assertIn("отменил", res.error.lower())
        self.assertEqual(py_file.read_text(encoding="utf-8"), "X = 1\n")

    def test_terminal_blocks_quoted_and_exe_git_mutations(self):
        for cmd in ("& 'git' add .", 'git.exe commit -m "x"', "cmd /c git push"):
            res = run_command(cmd)
            self.assertFalse(res["success"])
            self.assertIn("запрещено", res["error"].lower())

    def test_image_tools_reject_non_images_and_protected_paths(self):
        for bad in (".env", "tools/agent.py", "../secret.png"):
            self.assertFalse(select_image(bad)["success"])
            self.assertFalse(inspect_image("что тут", image_path=bad)["success"])
            self.assertFalse(edit_image("измени", target_image_path=bad)["success"])


class TestCoreAndUIBugFixes(unittest.TestCase):
    """Проверка исправления рекурсии, частичного сбоя ImageAgent, HomeView и валидации."""

    def test_agent_image_llm_fallback_no_infinite_recursion(self):
        mock_ai = MagicMock()
        mock_ai.send_chat.side_effect = ConnectionError("Ollama down")
        with tempfile.TemporaryDirectory() as tmp_dir:
            agent = Agent(
                ai_client=mock_ai,
                image_context_path=Path(tmp_dir) / "img_ctx.json",
                enable_llm_image_routing=True,
            )
            fake_res = AgentResult.ok(message="OK", created_files=[str(Path(tmp_dir) / "a.png")])
            with patch.object(agent, "run_subagent", return_value=fake_res) as mock_sub:
                resp = agent.process("нарисуй рыжего кота")
                self.assertTrue(resp["success"])
                self.assertEqual(resp["type"], "image")
                mock_sub.assert_called_once()

    def test_image_agent_reports_partial_error_on_multi_count(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            ia = ImageAgent(output_dir=Path(tmp_dir))
            ia.vram_manager = MagicMock()
            ia.vram_manager.prepare_for_image_generation.return_value = {"success": True}
            ia.vram_manager.restore_after_image_generation.return_value = {"success": True}
            ia.client = MagicMock()
            ia.client.is_available.return_value = True
            ia.client.queue_prompt.side_effect = [{"prompt_id": "p1"}, RuntimeError("GPU OOM on #2")]
            ia.client.get_history.return_value = {
                "status": {"completed": True},
                "outputs": {"8": {"images": [{"filename": "ok.png", "subfolder": "", "type": "output"}]}},
            }
            ia.client.view_image.return_value = b"\x89PNG\r\n\x1a\n"

            res = ia.run(AgentContext(task="two cats", metadata={"count": 2}))
            self.assertTrue(res.success)
            self.assertEqual(len(res.created_files), 1)
            self.assertIn("Частичный сбой", res.message)
            self.assertIn("GPU OOM on #2", res.data["partial_error"])

    def test_home_view_does_not_mutate_due_reminders(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            hm = HouseholdManager(storage_path=Path(tmp_dir) / "hh.json")
            hm.create_reminder("Позвонить", "2020-01-01 10:00:00")
            self.assertEqual(hm.count_due_reminders(), 1)

            root = tk.Tk()
            root.withdraw()
            try:
                shell = MagicMock()
                shell.household = hm
                shell.current_state = "idle"
                shell.recent_work_results = []
                view = HomeView(root, shell=shell)
                view.pack()
                root.update_idletasks()
                if view.neural_core:
                    view.neural_core.stop()
            finally:
                root.destroy()

            # После рендера HomeView напоминание всё ещё не помечено triggered и доступно монитору
            self.assertFalse(hm.reminders[0]["triggered"])
            due = hm.check_due_reminders()
            self.assertEqual(due["due_count"], 1)

    def test_validation_and_list_files_skip_workers(self):
        val = validate_project()
        self.assertTrue(val["success"])
        self.assertLess(val["files_checked"], 300)

        files_res = list_files()
        self.assertTrue(files_res["success"])
        self.assertFalse(any(f.startswith("workers") for f in files_res["files"]))

    def test_edit_file_stores_backup_under_backups_edits(self):
        from tools.files import edit_file
        with tempfile.TemporaryDirectory() as tmp_dir:
            target_file = Path(tmp_dir) / "sample_edit.py"
            target_file.write_text("value = 1\n", encoding="utf-8")
            res = edit_file("sample_edit.py", "value = 1", "value = 2", base_path=tmp_dir)
            self.assertTrue(res["success"])
            self.assertFalse((Path(tmp_dir) / "sample_edit.py.bak").exists())
            bak_path = Path(res["backup"])
            self.assertTrue(bak_path.exists())
            self.assertIn("backups", bak_path.parts)
            try:
                bak_path.unlink()
            except OSError:
                pass

    def test_subagent_adapter_unifies_subagent_and_domain_registry(self):
        from agents.adapter import SubAgentAdapter
        from agents.registry import AgentRegistry as DomainRegistry
        from tools.agents.echo import EchoAgent

        reg = DomainRegistry()
        adapter = SubAgentAdapter(EchoAgent(), display_name="Echo Helper")
        reg.register(adapter)
        res = reg.execute("echo", "проверка адаптера")
        self.assertTrue(res.success)
        self.assertEqual(res.data.get("agent"), "echo")

    def test_akakiy_cloud_facade_and_reminders_search_pagination(self):
        from ui.cloud import AkakiyCloud
        from ui.akakiy_core import AkakiyCore
        from ui.views.reminders import RemindersView

        root = tk.Tk()
        root.withdraw()
        try:
            cloud = AkakiyCloud(root, size=100)
            self.assertIsInstance(cloud, AkakiyCore)
            cloud.set_state("waiting")
            self.assertEqual(cloud.state, "thinking")
            cloud.stop()

            with tempfile.TemporaryDirectory() as tmp_dir:
                hm = HouseholdManager(storage_path=Path(tmp_dir) / "rem.json")
                hm.create_reminder("Купить молоко", "2099-01-01 10:00:00")
                hm.create_reminder("Позвонить врачу", "2099-01-01 12:00:00")
                shell = MagicMock()
                shell.household = hm
                view = RemindersView(root, shell=shell)
                view.pack()
                root.update_idletasks()
                self.assertIsNotNone(view.entry_rem_search)
                self.assertIsNotNone(view.paged_controller)
                self.assertEqual(len(view.paged_controller.model.filtered_items), 2)
                view.entry_rem_search.insert(0, "врачу")
                view._on_search_changed()
                self.assertEqual(len(view.paged_controller.model.filtered_items), 1)
                self.assertEqual(view.paged_controller.model.filtered_items[0]["text"], "Позвонить врачу")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
