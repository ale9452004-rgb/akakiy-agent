"""Тесты PDF-утилит в FileAgent и чтения/инкрементальной правки .docx/.pptx (Этап 50)."""

from pathlib import Path
import tempfile
import unittest

from PIL import Image

from tools.agents import AgentContext
from tools.agents.document import DocumentAgent
from tools.agents.file import FileAgent
from tools.agents.presentation import PresentationAgent


class TestPdfAndOfficeEdit(unittest.TestCase):
    def test_file_agent_merge_and_extract_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "doc1.pdf"
            p2 = root / "doc2.pdf"
            # Генерируем реальные валидные PDF через Pillow
            im1 = Image.new("RGB", (200, 200), (200, 30, 30))
            im2 = Image.new("RGB", (200, 200), (30, 200, 30))
            im3 = Image.new("RGB", (200, 200), (30, 30, 200))
            im1.save(p1, "PDF")
            im2.save(p2, "PDF", save_all=True, append_images=[im3])

            fa = FileAgent(project_path=root)
            merged_res = fa.merge_pdfs(["doc1.pdf", "doc2.pdf"], "merged.pdf")
            self.assertTrue(merged_res.success, merged_res.error)
            self.assertEqual(merged_res.data["total_pages"], 3)
            self.assertTrue((root / "merged.pdf").is_file())

            # Извлекаем страницы 1,3
            ext_res = fa.extract_pdf_pages("merged.pdf", pages="1,3", output_path="subset.pdf")
            self.assertTrue(ext_res.success, ext_res.error)
            self.assertEqual(ext_res.data["extracted_pages"], [1, 3])
            subset_bytes = (root / "subset.pdf").read_bytes()
            self.assertIn(b"/Count 2", subset_bytes)

    def test_document_agent_read_append_and_replace_with_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backups = root / "backups"
            da = DocumentAgent(output_dir=root)
            create_res = da.run(AgentContext(
                task="Отчёт по проекту",
                metadata={
                    "title": "Отчёт 2026",
                    "sections": [{"heading": "Введение", "paragraphs": ["Версия черновика 1."]}],
                    "filename": "report.docx",
                },
            ))
            self.assertTrue(create_res.success)
            doc_path = Path(create_res.created_files[0])

            # Чтение
            read_1 = da.read_document(doc_path)
            self.assertTrue(read_1.success)
            self.assertIn("Версия черновика 1.", read_1.data["text"])

            # Инкрементальное добавление раздела с бэкапом
            app_res = da.append_sections(
                doc_path,
                [{"heading": "Итоги", "paragraphs": ["Задача выполнена полностью."]}],
                backup_dir=backups,
            )
            self.assertTrue(app_res.success)
            self.assertTrue(Path(app_res.data["backup_path"]).is_file())

            # Замена текста с бэкапом
            rep_res = da.replace_text(doc_path, "черновика 1", "финальная 2", backup_dir=backups)
            self.assertTrue(rep_res.success)
            self.assertEqual(rep_res.data["replacements"], 1)

            read_2 = da.read_document(doc_path)
            self.assertIn("Версия финальная 2.", read_2.data["text"])
            self.assertIn("Задача выполнена полностью.", read_2.data["text"])
            self.assertGreaterEqual(len(list(backups.glob("*.bak"))), 2)

    def test_presentation_agent_read_append_slide_and_replace_with_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backups = root / "backups"
            pa = PresentationAgent(output_dir=root)
            create_res = pa.run(AgentContext(
                task="Обзор",
                metadata={
                    "title": "Обзор релиза",
                    "slides": [{"title": "Ключевые цели", "blocks": ["Ускорить систему в 2 раза"]}],
                    "filename": "deck.pptx",
                },
            ))
            self.assertTrue(create_res.success)
            pptx_path = Path(create_res.created_files[0])

            read_1 = pa.read_presentation(pptx_path)
            self.assertTrue(read_1.success)
            self.assertEqual(read_1.data["slides_count"], 2)

            app_res = pa.append_slide(pptx_path, title="Дальнейшие шаги", blocks=["Запуск тестов"], backup_dir=backups)
            self.assertTrue(app_res.success)
            self.assertEqual(app_res.data["slide_number"], 3)
            self.assertTrue(Path(app_res.data["backup_path"]).is_file())

            rep_res = pa.replace_text(pptx_path, "в 2 раза", "в 5 раз", backup_dir=backups)
            self.assertTrue(rep_res.success)
            self.assertEqual(rep_res.data["replacements"], 1)

            read_2 = pa.read_presentation(pptx_path)
            self.assertEqual(read_2.data["slides_count"], 3)
            all_lines = " ".join(" ".join(s["lines"]) for s in read_2.data["slides"])
            self.assertIn("в 5 раз", all_lines)
            self.assertIn("Дальнейшие шаги", all_lines)


if __name__ == "__main__":
    unittest.main()
