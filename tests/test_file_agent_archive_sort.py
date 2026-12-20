"""
Тесты расширения FileAgent: ZIP-архивы, поиск дубликатов и обратимая сортировка папок (Этап 41).
"""

import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.agents.context import AgentContext
from tools.agents.file import FileAgent
from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy
from tools.router import CommandRouter


class TestFileAgentArchiveDuplicatesSort(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.agent = FileAgent(
            project_path=self.root,
            sort_history_path=self.root / "data" / "sort_history.json",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_and_extract_zip_archive(self):
        src_dir = self.root / "docs"
        src_dir.mkdir()
        (src_dir / "a.txt").write_text("hello", encoding="utf-8")
        (src_dir / "b.txt").write_text("world", encoding="utf-8")

        res = self.agent.run(
            AgentContext(
                task="упакуй docs в out/pack.zip",
                metadata={"action": "archive", "sources": ["docs"], "destination": "out/pack.zip"},
            )
        )
        self.assertTrue(res.success, res.error)
        zip_path = self.root / "out" / "pack.zip"
        self.assertTrue(zip_path.is_file())

        ex_res = self.agent.run(
            AgentContext(
                task="распакуй out/pack.zip в unpacked",
                metadata={"action": "extract", "source": "out/pack.zip", "destination": "unpacked"},
            )
        )
        self.assertTrue(ex_res.success, ex_res.error)
        self.assertTrue((self.root / "unpacked" / "docs" / "a.txt").is_file())
        self.assertEqual((self.root / "unpacked" / "docs" / "b.txt").read_text(encoding="utf-8"), "world")

    def test_extract_blocks_zip_slip_and_ads(self):
        evil_zip = self.root / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("../../outside.txt", "pwned")

        res = self.agent.extract_archive("evil.zip", "safe_out")
        self.assertFalse(res.success)
        self.assertFalse((self.root.parent / "outside.txt").exists())

        ads_zip = self.root / "ads.zip"
        with zipfile.ZipFile(ads_zip, "w") as zf:
            zf.writestr("file.txt:hidden", "stream")
        res_ads = self.agent.extract_archive("ads.zip", "safe_out2")
        self.assertFalse(res_ads.success)

    def test_find_duplicates(self):
        box = self.root / "box"
        box.mkdir()
        (box / "one.bin").write_bytes(b"identical-bytes-12345")
        (box / "two.bin").write_bytes(b"identical-bytes-12345")
        (box / "diff.bin").write_bytes(b"something-else-999999")

        res = self.agent.run(AgentContext(task="найди дубликаты в папке box"))
        self.assertTrue(res.success, res.error)
        groups = res.data["groups"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["files"]), 2)
        self.assertGreater(res.data["wasted_bytes"], 0)

    def test_sort_folder_and_undo(self):
        dl = self.root / "downloads"
        dl.mkdir()
        img = dl / "photo.png"
        doc = dl / "report.pdf"
        arc = dl / "backup.zip"
        dot = dl / ".hidden"
        img.write_bytes(b"png")
        doc.write_bytes(b"pdf")
        arc.write_bytes(b"zip")
        dot.write_text("keep", encoding="utf-8")

        sort_res = self.agent.run(AgentContext(task="разложи файлы в папке downloads"))
        self.assertTrue(sort_res.success, sort_res.error)
        self.assertEqual(sort_res.data["moved_count"], 3)
        self.assertTrue((dl / "картинки" / "photo.png").is_file())
        self.assertTrue((dl / "документы" / "report.pdf").is_file())
        self.assertTrue((dl / "архивы" / "backup.zip").is_file())
        self.assertTrue(dot.is_file())

        undo_res = self.agent.run(AgentContext(task="отмени последнюю сортировку"))
        self.assertTrue(undo_res.success, undo_res.error)
        self.assertEqual(undo_res.data["restored_count"], 3)
        self.assertTrue(img.is_file())
        self.assertTrue(doc.is_file())
        self.assertTrue(arc.is_file())
        self.assertFalse((dl / "картинки").exists())

    def test_permissions_and_router_for_new_file_actions(self):
        pm = PermissionManager(project_path=self.root, policy=SecurityPolicy.NORMAL)

        dup_assess = pm.assess_subagent("file", AgentContext(task="найди дубликаты в box", metadata={"action": "duplicates"}))
        self.assertEqual(dup_assess.risk_level, RiskLevel.SAFE)
        self.assertFalse(dup_assess.requires_confirmation)

        sort_assess = pm.assess_subagent("file", AgentContext(task="отсортируй папку downloads", metadata={"action": "sort", "file": "downloads"}))
        self.assertEqual(sort_assess.risk_level, RiskLevel.HIGH)
        self.assertTrue(sort_assess.requires_confirmation)

        arc_assess = pm.assess_subagent("file", AgentContext(task="упакуй .env в arc.zip", metadata={"action": "archive", "sources": [".env"], "destination": "arc.zip"}))
        self.assertFalse(arc_assess.allowed)

        router = CommandRouter()
        self.assertEqual(router.route("найди дубликаты в папке downloads")["action"], "duplicates")
        self.assertEqual(router.route("распакуй архив test.zip в out")["action"], "extract")
        self.assertEqual(router.route("упакуй docs в pack.zip")["action"], "archive")
        self.assertEqual(router.route("отсортируй папку downloads")["action"], "sort")
        self.assertEqual(router.route("отмени сортировку")["action"], "undo_sort")


if __name__ == "__main__":
    unittest.main()
