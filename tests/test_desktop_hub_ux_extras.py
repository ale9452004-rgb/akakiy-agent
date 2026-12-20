"""Тесты Desktop Hub UX 2.5 (Этап 49): Ctrl+K, /slash, Ctrl+V фото, чипсы и Pomodoro."""

from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from ui.ux_extras import (
    CommandPaletteDialog,
    PomodoroWidget,
    filter_palette_actions,
    filter_slash_commands,
    save_clipboard_image,
    suggest_followups,
)
from ui.views.chat import ChatView


class TestUXHelpers(unittest.TestCase):
    def test_palette_and_slash_filtering(self):
        all_p = filter_palette_actions("")
        self.assertGreaterEqual(len(all_p), 8)
        cloud = filter_palette_actions("cloud")
        self.assertTrue(any(item["target"] == "settings" for item in cloud))

        slash_all = filter_slash_commands("/")
        self.assertGreaterEqual(len(slash_all), 10)
        q_items = filter_slash_commands("/quiz")
        self.assertEqual(len(q_items), 1)
        self.assertEqual(q_items[0]["cmd"], "/quiz")
        self.assertEqual(filter_slash_commands("обычный текст"), [])

    def test_save_clipboard_image_handles_image_and_ignores_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Plain text / empty clipboard -> None
            self.assertIsNone(save_clipboard_image(grab_fn=lambda: None, output_dir=tmp))

            # PIL Image -> PNG saved
            img = Image.new("RGB", (64, 48), (20, 120, 220))
            saved = save_clipboard_image(grab_fn=lambda: img, output_dir=tmp)
            self.assertIsNotNone(saved)
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.suffix, ".png")

            # File list in clipboard -> copied as PNG
            src = Path(tmp) / "src.jpg"
            img.save(src, format="JPEG")
            saved2 = save_clipboard_image(grab_fn=lambda: [str(src)], output_dir=tmp)
            self.assertIsNotNone(saved2)
            self.assertTrue(saved2.is_file())

    def test_suggest_followups_adapts_to_response_type(self):
        img_chips = suggest_followups({"type": "image"})
        self.assertTrue(any("Vision" in lbl for lbl, _ in img_chips))
        web_chips = suggest_followups({"type": "web_artifact"})
        self.assertTrue(any("карточки" in lbl.lower() for lbl, _ in web_chips))


class TestUXWidgetsTk(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_pomodoro_widget_lifecycle(self):
        finished = []
        w = PomodoroWidget(self.root, work_minutes=1, break_minutes=1, on_finish=finished.append)
        w.pack()
        self.assertEqual(w.remaining_seconds, 60)
        w.start()
        self.assertTrue(w.is_running)
        w.remaining_seconds = 1
        w._tick()
        self.assertFalse(w.is_running)
        self.assertEqual(finished, ["work"])
        w.cycle_mode()
        self.assertEqual(w.mode, "break")
        w.stop()

    def test_command_palette_dialog_filters_and_executes(self):
        executed = []
        dlg = CommandPaletteDialog(self.root, on_execute=executed.append)
        dlg.entry.insert(0, "настройки")
        dlg._refresh_list(dlg.entry.get())
        dlg._trigger_selected()
        self.assertEqual(len(executed), 1)
        self.assertEqual(executed[0]["target"], "settings")

    def test_chat_view_chips_and_gui_paste(self):
        mock_shell = MagicMock()
        mock_shell.chat_messages = []
        mock_shell.log_messages = []
        cv = ChatView(self.root, shell=mock_shell)
        cv.pack()
        self.root.update_idletasks()
        cv.set_suggestions([("Тест чип", "проверка чипса")])
        btns = cv.chips_frame.winfo_children()
        self.assertEqual(len(btns), 1)
        btns[0].invoke()
        mock_shell.submit_command_text.assert_called_once_with("проверка чипса")

    def test_gui_full_ux_extras_smoke(self):
        from gui import AkakiyGUI
        mock_agent = MagicMock()
        mock_agent.image_context = MagicMock()
        with patch("gui.VoiceService", None), patch("gui.GlobalHotKeyManager", None):
            app = AkakiyGUI(self.root, agent=mock_agent, ollama_mgr=None, comfyui_mgr=None)
            self.root.update_idletasks()

            self.assertIsNotNone(app.pomodoro_widget)

            # Slash menu opens on '/'
            app.cmd_input.delete(0, tk.END)
            app.cmd_input.insert(0, "/quiz")
            app._on_cmd_key_release()
            self.assertIsNotNone(app._slash_popup)
            app._on_slash_selected()
            self.assertIn("викторин", app.cmd_input.get().lower())

            # Paste image from clipboard binds image_context
            img = Image.new("RGB", (32, 32), (255, 0, 0))
            with tempfile.TemporaryDirectory() as tmp:
                with patch("ui.ux_extras.CLIPBOARD_DIR", Path(tmp)):
                    saved = app.paste_clipboard_image(grab_fn=lambda: img)
            self.assertIsNotNone(saved)
            mock_agent.image_context.set_active_image.assert_called_once()
            app._cleanup_on_close(destroy_root=False)


if __name__ == "__main__":
    unittest.main()
