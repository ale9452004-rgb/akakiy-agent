"""
Тесты пользовательских макрокоманд, поправок, привычек и учёта расходов (Этап 44).
"""

from datetime import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from skills.household import HouseholdSkill
from tools.agent import Agent
from tools.context import ContextManager
from tools.household import HouseholdManager
from tools.macros import MacroAndHabitManager, split_compound_commands
from tools.memory import MemoryManager
from tools.registry import TOOLS
from tools.router import CommandRouter


class TestMacrosHabitsAndExpenses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_macro_crud_and_split(self):
        steps = split_compound_commands("открой блокнот и поставь громкость 20; покажи задачи")
        self.assertEqual(steps, ["открой блокнот", "поставь громкость 20", "покажи задачи"])

        mgr = MacroAndHabitManager(
            macros_path=self.tmp_dir / "macros.json",
            habits_path=self.tmp_dir / "habits.json",
        )
        res = mgr.save_macro("рабочий режим", "покажи задачи и статус системы")
        self.assertTrue(res["success"])
        self.assertIsNotNone(mgr.find_macro("Рабочий режим!"))

        # Защита от саморекурсии
        self_ref = mgr.save_macro("петля", "петля")
        self.assertFalse(self_ref["success"])

        # Персистентность после перезагрузки
        mgr2 = MacroAndHabitManager(
            macros_path=self.tmp_dir / "macros.json",
            habits_path=self.tmp_dir / "habits.json",
        )
        self.assertEqual(len(mgr2.list_macros()), 1)
        del_res = mgr2.delete_macro("рабочий режим")
        self.assertTrue(del_res["success"])
        self.assertEqual(len(mgr2.list_macros()), 0)

    def test_habits_by_time_of_day(self):
        mgr = MacroAndHabitManager(
            macros_path=self.tmp_dir / "macros.json",
            habits_path=self.tmp_dir / "habits.json",
        )
        morning = datetime(2026, 12, 20, 8, 30)
        evening = datetime(2026, 12, 20, 20, 30)
        for _ in range(3):
            mgr.record_habit("сводка дня", now=morning)
        mgr.record_habit("статус системы", now=morning)

        self.assertEqual(mgr.suggest_habits(now=morning), ["сводка дня"])
        self.assertEqual(mgr.suggest_habits(now=evening), [])

    def test_expenses_in_household_and_router(self):
        self.assertIn("add_expense", TOOLS)
        self.assertIn("show_expenses", TOOLS)

        hm = HouseholdManager(storage_path=self.tmp_dir / "household.json")
        r1 = hm.add_expense("350.50", "еда", "обед")
        self.assertTrue(r1["success"])
        hm.add_expense(150, "транспорт")

        rep = hm.show_expenses("month")
        self.assertTrue(rep["success"])
        self.assertAlmostEqual(rep["total"], 500.50, places=2)
        self.assertEqual(rep["by_category"]["еда"], 350.50)

        router = CommandRouter()
        r_add = router.route("я потратил 300 рублей на еду")
        self.assertEqual(r_add["tool"], "add_expense")
        self.assertEqual(r_add["arguments"]["amount"], "300")
        self.assertEqual(r_add["arguments"]["category"], "еду")

        r_show = router.route("покажи расходы за неделю")
        self.assertEqual(r_show["tool"], "show_expenses")
        self.assertEqual(r_show["arguments"]["period"], "week")

    def test_agent_teaches_executes_macro_and_learns_correction(self):
        mem = MemoryManager(storage_path=self.tmp_dir / "mem.json")
        ctx = ContextManager(memory_manager=mem)
        macro_mgr = MacroAndHabitManager(
            macros_path=self.tmp_dir / "macros.json",
            habits_path=self.tmp_dir / "habits.json",
        )
        fake_ai = MagicMock()
        fake_ai.ask.return_value = {"content": "ок", "tool_calls": []}
        fake_ai.send_chat.return_value = {"content": "ок", "tool_calls": [], "message": {"content": "ок"}}
        agent = Agent(memory_manager=mem, context_manager=ctx, ai_client=fake_ai, macro_manager=macro_mgr)

        # Обучение составной макрокоманде
        teach_res = agent.process("когда я говорю утренний расчёт, посчитай 10 + 5 и переведи 100 км/ч в м/с")
        self.assertEqual(teach_res["type"], "macro")
        self.assertTrue(teach_res["success"])

        # Выполнение сохранённой макрокоманды без вызова LLM
        run_res = agent.process("утренний расчёт")
        self.assertEqual(run_res["type"], "macro")
        self.assertTrue(run_res["success"])
        self.assertIn("15", run_res["answer"])
        self.assertIn("м/с", run_res["answer"])

        # Обучение через поправку ("я имел в виду...")
        agent._last_user_phrase = "го кодить математику"
        corr = agent.process("нет, я имел в виду посчитай 2 + 2")
        self.assertIn("4", corr["answer"])
        self.assertIn("Запомнил", corr["answer"])
        self.assertIsNotNone(macro_mgr.find_macro("го кодить математику"))


if __name__ == "__main__":
    unittest.main()
