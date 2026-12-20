"""
Тесты модуля мгновенной обработки изображений на базе Pillow (Этап 39: Pillow Fast-Path).
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

from tools.agents.context import AgentContext
from tools.agents.image import ImageAgent
from tools.edit_planner import EditPlanner
from tools.image_pillow_ops import apply_pillow_edit, detect_pillow_operation
from tools.image_tools import (
    bind_active_image_agent,
    create_collage,
    edit_image,
    reset_fallback_image_context,
    select_image,
)
from tools.router import CommandRouter


class TestPillowOperations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.src = self.tmp_dir / "sample.png"
        im = Image.new("RGB", (320, 200), (180, 90, 40))
        im.save(self.src, format="PNG")

    def tearDown(self):
        self.tmp.cleanup()

    def test_detect_pillow_operations_and_semantic_guards(self):
        self.assertEqual(detect_pillow_operation("поверни картинку налево")["op"], "rotate_left")
        self.assertEqual(detect_pillow_operation("поверни на 90 градусов")["op"], "rotate")
        self.assertEqual(detect_pillow_operation("отрази по горизонтали")["op"], "flip_horizontal")
        self.assertEqual(detect_pillow_operation("обрежь в квадрат")["op"], "crop_square")
        self.assertEqual(detect_pillow_operation("обрежь в круг")["op"], "crop_circle")
        self.assertEqual(detect_pillow_operation("сделай чёрно-белой")["op"], "grayscale")
        self.assertEqual(detect_pillow_operation("сделай в сепии")["op"], "sepia")
        self.assertEqual(detect_pillow_operation("размой картинку")["op"], "blur")
        self.assertEqual(detect_pillow_operation("добавь резкости")["op"], "sharpen")
        self.assertEqual(detect_pillow_operation("сделай ярче")["op"], "brighter")
        self.assertEqual(detect_pillow_operation("сделай темнее")["op"], "darker")
        self.assertEqual(detect_pillow_operation("удали exif")["op"], "strip_exif")
        self.assertEqual(detect_pillow_operation("конвертируй в jpg")["op"], "convert_format")
        self.assertEqual(detect_pillow_operation("измени размер до 640x480")["op"], "resize")

        cap = detect_pillow_operation("добавь подпись: Привет, мир!")
        self.assertIsNotNone(cap)
        self.assertEqual(cap["op"], "caption")
        self.assertEqual(cap["params"]["text"], "Привет, мир!")

        # Семантические правки НЕ должны перехватываться Pillow
        self.assertIsNone(detect_pillow_operation("сделай кота рыжим"))
        self.assertIsNone(detect_pillow_operation("поменяй фон на ночной лес"))
        self.assertIsNone(detect_pillow_operation("добавь туман на фото"))
        self.assertIsNone(detect_pillow_operation("убери человека с фото"))

    def test_apply_geometry_filters_and_formats(self):
        rot_out = apply_pillow_edit(self.src, "rotate_left", self.tmp_dir / "rot.png")
        with Image.open(rot_out) as im:
            self.assertEqual(im.size, (200, 320))

        sq_out = apply_pillow_edit(self.src, "crop_square", self.tmp_dir / "sq.png")
        with Image.open(sq_out) as im:
            self.assertEqual(im.size, (200, 200))

        circ_out = apply_pillow_edit(self.src, "crop_circle", self.tmp_dir / "circ.png")
        with Image.open(circ_out) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.getpixel((0, 0))[3], 0)

        gray_out = apply_pillow_edit(self.src, "grayscale", self.tmp_dir / "gray.png")
        with Image.open(gray_out) as im:
            px = im.getpixel((10, 10))
            self.assertEqual(px[0], px[1])
            self.assertEqual(px[1], px[2])

        for op_name in ("sepia", "blur", "sharpen", "brighter", "darker", "contrast", "flip_horizontal", "flip_vertical"):
            out = apply_pillow_edit(self.src, op_name, self.tmp_dir / f"{op_name}.png")
            self.assertTrue(out.is_file())

        cap_out = apply_pillow_edit(self.src, "caption", self.tmp_dir / "cap.png", {"text": "Тестовая подпись"})
        self.assertTrue(cap_out.is_file())

        res_out = apply_pillow_edit(self.src, "resize", self.tmp_dir / "res.png", {"width": 160, "height": 100})
        with Image.open(res_out) as im:
            self.assertEqual(im.size, (160, 100))

        jpg_out = apply_pillow_edit(self.src, "convert_format", self.tmp_dir / "out.png", {"format": "jpg"})
        self.assertEqual(jpg_out.suffix, ".jpg")
        self.assertTrue(jpg_out.is_file())

        pdf_out = apply_pillow_edit(self.src, "convert_format", self.tmp_dir / "out.png", {"format": "pdf"})
        self.assertEqual(pdf_out.suffix, ".pdf")
        self.assertTrue(pdf_out.read_bytes().startswith(b"%PDF"))

    def test_exif_is_stripped(self):
        jpg_with_exif = self.tmp_dir / "with_exif.jpg"
        im = Image.new("RGB", (120, 120), (20, 120, 200))
        exif = Image.Exif()
        exif[271] = "TestCameraMaker"
        im.save(jpg_with_exif, format="JPEG", exif=exif)

        cleaned = apply_pillow_edit(jpg_with_exif, "strip_exif", self.tmp_dir / "clean.jpg")
        with Image.open(cleaned) as out_im:
            self.assertEqual(len(out_im.getexif()), 0)

    def test_collage_builds_grid(self):
        im2 = self.tmp_dir / "sample2.png"
        Image.new("RGB", (200, 300), (40, 120, 220)).save(im2, format="PNG")
        out = apply_pillow_edit("", "collage", self.tmp_dir / "collage.png", {"image_paths": [str(self.src), str(im2)]})
        self.assertTrue(out.is_file())
        with Image.open(out) as col:
            self.assertGreater(col.width, 1000)
            self.assertGreater(col.height, 600)


class TestPillowFastPathIntegration(unittest.TestCase):
    def setUp(self):
        reset_fallback_image_context()
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.src = self.tmp_dir / "base.png"
        Image.new("RGB", (256, 128), (100, 150, 200)).save(self.src, format="PNG")

    def tearDown(self):
        reset_fallback_image_context()
        self.tmp.cleanup()

    def test_edit_planner_and_router_pick_pillow_mode(self):
        planner = EditPlanner()
        plan = planner.plan("поверни картинку налево", base_prompt="landscape")
        self.assertEqual(plan.action_type, "pillow")
        self.assertEqual(plan.recommended_mode, "pillow")
        self.assertEqual(plan.pillow_op, "rotate_left")
        self.assertEqual(plan.denoise, 0.0)

        router = CommandRouter()
        route = router.route(
            "сделай картинку чёрно-белой",
            last_image={"created_files": [str(self.src)], "prompt": "cat"},
        )
        self.assertEqual(route.get("type"), "image")
        self.assertEqual(route.get("action"), "edit")
        self.assertEqual(route.get("recommended_mode"), "pillow")
        self.assertEqual(route.get("pillow_op"), "grayscale")

    def test_image_agent_runs_pillow_without_comfyui_or_vram(self):
        mock_vram = MagicMock()
        agent = ImageAgent(output_dir=str(self.tmp_dir / "out"), vram_manager=mock_vram)
        agent.client = MagicMock()
        agent.client.is_available.return_value = False

        ctx = AgentContext(
            task="поверни направо",
            metadata={
                "action": "edit",
                "edit_type": "pillow",
                "recommended_mode": "pillow",
                "pillow_op": "rotate_right",
                "source_image_path": str(self.src),
            },
        )
        res = agent.run(ctx)
        self.assertTrue(res.success, res.error)
        self.assertEqual(res.data.get("edit_mode"), "pillow")
        self.assertEqual(len(res.created_files), 1)
        mock_vram.prepare_for_image_generation.assert_not_called()
        agent.client.queue_prompt.assert_not_called()
        with Image.open(res.created_files[0]) as out_im:
            self.assertEqual(out_im.size, (128, 256))

    def test_image_tools_edit_and_collage_with_mock_agent(self):
        mock_vram = MagicMock()
        img_agent = ImageAgent(output_dir=str(self.tmp_dir / "out"), vram_manager=mock_vram)
        img_agent.client = MagicMock()
        img_agent.client.is_available.return_value = False

        fake_parent = MagicMock()
        fake_parent.ai = None
        fake_parent.image_context = None
        fake_parent.run_subagent = lambda name, task="", **kw: img_agent.run(
            AgentContext(task=task, metadata=kw)
        )

        with bind_active_image_agent(fake_parent):
            sel = select_image(str(self.src), prompt="test")
            self.assertTrue(sel["success"])
            res = edit_image("отрази по горизонтали")
            self.assertTrue(res["success"], res.get("error"))
            self.assertEqual(res["edit_mode"], "pillow")

            col = create_collage([str(self.src), res["created_files"][0]])
            self.assertTrue(col["success"], col.get("error"))
            self.assertEqual(col["edit_mode"], "pillow")
            self.assertTrue(Path(col["created_files"][0]).is_file())


if __name__ == "__main__":
    unittest.main()
