"""
Тесты оффлайн ML-классификатора интентов (Этап 45: IntentClassifier).
"""

import tempfile
import unittest
from pathlib import Path

from tools.intent_classifier import IntentClassifier
from tools.router import CommandRouter


class TestIntentClassifier(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.model_path = Path(self.tmp.name) / "intent_model.npz"

    def tearDown(self):
        self.tmp.cleanup()

    def test_trains_caches_and_handles_typos(self):
        clf = IntentClassifier(model_path=self.model_path)
        clf.ensure_ready()
        self.assertTrue(self.model_path.is_file())

        # Опечатки и разговорные вариации
        p1 = clf.predict("пакажи задачи")
        self.assertEqual(p1.intent, "list_tasks")
        self.assertTrue(p1.is_confident)

        p1b = clf.predict("покажи задачки")
        self.assertEqual(p1b.intent, "list_tasks")
        self.assertTrue(p1b.is_confident)

        p2 = clf.predict("утрений брифинг на сегодя")
        self.assertEqual(p2.intent, "daily_briefing")
        self.assertTrue(p2.is_confident)

        p3 = clf.predict("статус ситсемы процессор")
        self.assertEqual(p3.intent, "system_status")
        self.assertTrue(p3.is_confident)

        # Загрузка кэша из файла
        clf2 = IntentClassifier(model_path=self.model_path)
        clf2.ensure_ready()
        p4 = clf2.predict("мои сохранёные заметки")
        self.assertEqual(p4.intent, "list_notes")

    def test_unknown_and_online_learning(self):
        clf = IntentClassifier(model_path=self.model_path)
        p_unk = clf.predict("почему небо голубое")
        self.assertFalse(p_unk.is_confident)

        self.assertTrue(clf.learn_example("чекни систему пк", "system_status"))
        p_learned = clf.predict("чекни систему пк")
        self.assertEqual(p_learned.intent, "system_status")
        self.assertTrue(p_learned.is_confident)

    def test_router_second_echelon_uses_intent_model(self):
        clf = IntentClassifier(model_path=self.model_path)
        router = CommandRouter(intent_classifier=clf, enable_intent_model=True)
        res = router.route("какая нагрузка на процессор")
        self.assertEqual(res.get("type"), "tool")
        self.assertEqual(res.get("tool"), "system_status")
        self.assertTrue(res.get("via_intent_model"))


if __name__ == "__main__":
    unittest.main()
