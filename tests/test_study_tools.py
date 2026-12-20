"""
Тесты математического, инженерного и учебного модуля (Этап 40: Study & Math Tools).
"""

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from skills.registry import load_builtin_skills
from skills.study import StudySkill
from tools.registry import TOOLS
from tools.router import CommandRouter
from tools.study_tools import (
    calculate_math,
    convert_units,
    create_calendar_event,
    plot_functions,
)


class TestStudyMathTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_calculate_math_arithmetic_percent_and_equation(self):
        res1 = calculate_math("15% от 2400")
        self.assertTrue(res1["success"])
        self.assertEqual(res1["result"], "360")

        res2 = calculate_math("2^10 + sqrt(144)")
        self.assertTrue(res2["success"])
        self.assertEqual(res2["result"], "1036")

        res3 = calculate_math("x^2 - 5x + 6 = 0")
        self.assertTrue(res3["success"])
        self.assertEqual(sorted(res3["solutions"]), ["2", "3"])

        bad = calculate_math("__import__('os').system('echo hack')")
        self.assertFalse(bad["success"])

    def test_plot_functions_creates_valid_png(self):
        res = plot_functions(
            ["x^2 - 4", "2sin(x)"],
            start=-5,
            end=5,
            output_dir=self.tmp_dir,
        )
        self.assertTrue(res["success"], res.get("error"))
        self.assertEqual(len(res["created_files"]), 1)
        out = Path(res["created_files"][0])
        self.assertTrue(out.is_file())
        with Image.open(out) as im:
            self.assertEqual(im.size, (1200, 800))

        # Проверка разрыва в 1/x
        res_div = plot_functions(["1/x"], start=-2, end=2, output_dir=self.tmp_dir)
        self.assertTrue(res_div["success"])

        # Защита от инъекций в формулах
        bad_plot = plot_functions(["__import__('os')"], output_dir=self.tmp_dir)
        self.assertFalse(bad_plot["success"])

    def test_convert_units(self):
        r1 = convert_units("100", "км/ч", "м/с")
        self.assertTrue(r1["success"])
        self.assertAlmostEqual(r1["result"], 100.0 / 3.6, places=4)

        r2 = convert_units("25", "°C", "°F")
        self.assertTrue(r2["success"])
        self.assertAlmostEqual(r2["result"], 77.0, places=4)

        r3 = convert_units("5", "ГБ", "МБ")
        self.assertTrue(r3["success"])
        self.assertAlmostEqual(r3["result"], 5120.0, places=4)

        bad = convert_units("10", "м", "кг")
        self.assertFalse(bad["success"])

    def test_create_calendar_event_ics(self):
        res = create_calendar_event(
            title="Встреча по проекту",
            when="25.12.2026 15:30",
            minutes=45,
            place="Офис",
            output_dir=self.tmp_dir,
        )
        self.assertTrue(res["success"], res.get("error"))
        ics_path = Path(res["created_files"][0])
        self.assertTrue(ics_path.is_file())
        body = ics_path.read_text(encoding="utf-8")
        self.assertIn("BEGIN:VCALENDAR", body)
        self.assertIn("SUMMARY:Встреча по проекту", body)
        self.assertIn("DTSTART:20261225T153000", body)
        self.assertIn("DTEND:20261225T161500", body)
        self.assertIn("LOCATION:Офис", body)

    def test_router_skill_and_registry_integration(self):
        for name in ("calculate_math", "plot_functions", "convert_units", "create_calendar_event"):
            self.assertIn(name, TOOLS)

        reg = load_builtin_skills(include_extended=True)
        skill = reg.get("study")
        self.assertIsInstance(skill, StudySkill)
        self.assertIs(reg.find_matching_skill("построй график y = x^2"), skill)

        router = CommandRouter()
        r_plot = router.route("построй график x^2 - 4 от -5 до 5")
        self.assertEqual(r_plot.get("tool"), "plot_functions")
        self.assertEqual(r_plot["arguments"]["start"], -5.0)
        self.assertEqual(r_plot["arguments"]["end"], 5.0)

        r_conv = router.route("переведи 100 км/ч в м/с")
        self.assertEqual(r_conv.get("tool"), "convert_units")
        self.assertEqual(r_conv["arguments"]["value"], "100")

        r_eq = router.route("реши уравнение x^2 - 5x + 6 = 0")
        self.assertEqual(r_eq.get("tool"), "calculate_math")

        r_calc = router.route("сколько будет 15% от 2400?")
        self.assertEqual(r_calc.get("tool"), "calculate_math")


if __name__ == "__main__":
    unittest.main()
