"""Тесты SpreadsheetAgent (.xlsx с формулами, защитой от инъекций и диаграммами, Этап 50)."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock
import zipfile

from tools.agents import AgentContext, get_agent_registry, reset_agent_registry
from tools.agents.spreadsheet import (
    SpreadsheetAgent,
    sanitize_cell_text,
    validate_safe_formula,
)
from tools.router import CommandRouter


class TestSpreadsheetAgent(unittest.TestCase):
    def test_safe_formula_and_injection_protection(self):
        self.assertEqual(validate_safe_formula("=SUM(B2:B10)"), "SUM(B2:B10)")
        self.assertEqual(validate_safe_formula("=СУММ(A1:A5)"), "SUM(A1:A5)")
        with self.assertRaises(ValueError):
            validate_safe_formula("=CMD|'/C calc'!A0")
        with self.assertRaises(ValueError):
            validate_safe_formula('=WEBSERVICE("https://evil.test")')
        self.assertEqual(sanitize_cell_text("=1+1"), "'=1+1")
        self.assertEqual(sanitize_cell_text("обычный текст"), "обычный текст")

    def test_create_chart_and_read_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            ag = SpreadsheetAgent(output_dir=tmp)
            ctx = AgentContext(
                task="Бюджет Q1",
                metadata={
                    "title": "Бюджет",
                    "headers": ["Статья", "План", "Факт", "Разница"],
                    "rows": [
                        ["Аренда", 50000, 48000, "=C2-B2"],
                        ["Реклама", 20000, 25000, "=C3-B3"],
                        ["Итого", "=SUM(B2:B3)", "=SUM(C2:C3)", "=SUM(D2:D3)"],
                    ],
                    "chart": {"type": "bar", "title": "Бюджет"},
                    "filename": "budget.xlsx",
                },
            )
            res = ag.run(ctx)
            self.assertTrue(res.success)
            out_path = Path(res.created_files[0])
            self.assertTrue(out_path.is_file())

            # Проверяем наличие chart XML внутри .xlsx
            with zipfile.ZipFile(out_path, "r") as zf:
                names = zf.namelist()
                self.assertIn("xl/charts/chart1.xml", names)
                self.assertIn("xl/drawings/drawing1.xml", names)

            # Читаем книгу обратно
            read_res = ag.run(AgentContext(task="read", metadata={"action": "read", "file": str(out_path)}))
            self.assertTrue(read_res.success)
            rows = read_res.data["sheets"]["sheet1"]
            self.assertEqual(rows[0], ["Статья", "План", "Факт", "Разница"])
            self.assertEqual(rows[1][0], "Аренда")
            self.assertEqual(rows[1][3], "=C2-B2")
            self.assertEqual(rows[3][1], "=SUM(B2:B3)")

    def test_router_and_agent_spreadsheet_integration(self):
        reset_agent_registry()
        reg = get_agent_registry()
        self.assertIsNotNone(reg.get("spreadsheet"))

        router = CommandRouter()
        route = router.route("создай excel таблицу доходов за март")
        self.assertEqual(route["type"], "spreadsheet")

        from tools.agent import Agent
        with tempfile.TemporaryDirectory() as tmp:
            reg.register(SpreadsheetAgent(output_dir=tmp), override=True)
            mock_ctx = MagicMock()
            mock_ctx.memory_manager = MagicMock()
            mock_ctx.memory_manager.get_summary_text.return_value = ""
            ag = Agent(
                context_manager=mock_ctx,
                ai_client=MagicMock(),
                bridge=None,
                image_context_path=Path(tmp) / "img.json",
            )
            out = ag.process("создай excel таблицу расходов с графиком")
            self.assertEqual(out.get("type"), "spreadsheet")
            self.assertTrue(out.get("success"))
            self.assertTrue(Path(out["created_files"][0]).suffix == ".xlsx")
        reset_agent_registry()


if __name__ == "__main__":
    unittest.main()
