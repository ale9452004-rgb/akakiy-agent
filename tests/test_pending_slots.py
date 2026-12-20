"""
Тесты слот-доуточнения (_pending_slot) в CommandRouter и Agent (Этап 45).
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from tools.agent import Agent
from tools.context import ContextManager
from tools.household import HouseholdManager, get_household_manager, reset_household_manager
from tools.macros import MacroAndHabitManager
from tools.memory import MemoryManager


class TestPendingSlots(unittest.TestCase):
    def setUp(self):
        reset_household_manager()
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        get_household_manager(storage_path=self.tmp_dir / "household.json")

        mem = MemoryManager(storage_path=self.tmp_dir / "mem.json")
        ctx = ContextManager(memory_manager=mem)
        macro_mgr = MacroAndHabitManager(
            macros_path=self.tmp_dir / "macros.json",
            habits_path=self.tmp_dir / "habits.json",
        )
        fake_ai = MagicMock()
        self.agent = Agent(memory_manager=mem, context_manager=ctx, ai_client=fake_ai, macro_manager=macro_mgr)

    def tearDown(self):
        reset_household_manager()
        self.tmp.cleanup()

    def test_reminder_missing_time_pending_slot_flow(self):
        r1 = self.agent.process("напомни мне позвонить маме")
        self.assertTrue(r1.get("expects_answer"))
        self.assertIn("Когда напомнить", r1["answer"])
        self.assertIsNotNone(self.agent._pending_slot)

        r2 = self.agent.process("через 15 минут")
        self.assertEqual(r2.get("tool"), "create_reminder")
        self.assertTrue(r2.get("success"))
        self.assertIsNone(self.agent._pending_slot)
        self.assertEqual(len(get_household_manager().reminders), 1)

    def test_expense_missing_category_and_cancel(self):
        r1 = self.agent.process("я потратил 450 рублей")
        self.assertTrue(r1.get("expects_answer"))
        self.assertIsNotNone(self.agent._pending_slot)

        r2 = self.agent.process("еда")
        self.assertEqual(r2.get("tool"), "add_expense")
        self.assertTrue(r2.get("success"))
        self.assertEqual(get_household_manager().expenses[0]["amount"], 450.0)

        # Отмена слота
        self.agent.process("напомни выпить воды")
        r_cancel = self.agent.process("отмена")
        self.assertIn("отменил", r_cancel["answer"].lower())
        self.assertIsNone(self.agent._pending_slot)


if __name__ == "__main__":
    unittest.main()
