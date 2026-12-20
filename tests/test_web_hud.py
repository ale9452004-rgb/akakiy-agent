"""Тесты современного интерфейса «Акакий // MK-VII» Web HUD (ui/web_hud)."""

import asyncio
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch
import urllib.error
import urllib.request

from tools.household import HouseholdManager
from tools.memory import MemoryManager
from tools.settings import get_app_settings, reset_app_settings
from ui.web_hud.server import AkakiyHudServer


class TestWebHudServer(unittest.TestCase):
    def setUp(self):
        reset_app_settings()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = get_app_settings(self.root / "settings.json")
        self.household = HouseholdManager(storage_path=self.root / "household.json")
        self.memory = MemoryManager(storage_path=self.root / "memory.json")
        self.mock_agent = MagicMock()
        self.mock_agent.process.return_value = {
            "type": "chat",
            "answer": "Системы в норме, сэр.",
            "success": True,
        }
        self.mock_agent.permission_manager = None
        self.mock_agent.image_context = MagicMock()

        self.server = AkakiyHudServer(
            agent=self.mock_agent,
            household=self.household,
            memory=self.memory,
            enable_telemetry=False,
            enable_reminders=False,
        )
        self.http_port, self.ws_port = self.server.start_servers()

    def tearDown(self):
        self.server.stop()
        reset_app_settings()
        self.tmp.cleanup()

    def test_http_serves_static_assets_and_blocks_traversal(self):
        for rel in ("/", "/styles.css", "/core.js", "/markdown.js", "/app.js"):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.http_port}{rel}", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = resp.read()
                self.assertGreater(len(body), 100)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"http://127.0.0.1:{self.http_port}/artifacts/../../config.py", timeout=5)
        self.assertEqual(ctx.exception.code, 404)

    def test_websocket_auth_and_snapshot(self):
        import websockets

        async def run_bad():
            with self.assertRaises(Exception):
                async with websockets.connect(f"ws://127.0.0.1:{self.ws_port}/?token=wrong") as ws:
                    await ws.recv()

        async def run_good():
            url = f"ws://127.0.0.1:{self.ws_port}/?token={self.server.session_token}"
            async with websockets.connect(url) as ws:
                raw = await asyncio.wait_for(ws.recv(), timeout=3)
                data = json.loads(raw)
                self.assertEqual(data["type"], "snapshot")
                self.assertIn("telemetry", data["payload"])
                self.assertIn("settings", data["payload"])

        asyncio.run(run_bad())
        asyncio.run(run_good())

    def test_crud_settings_chat_and_confirm_flow(self):
        # Задачи, напоминания, заметки, списки, расходы, память
        self.server.handle_client_message({"action": "task_add", "payload": {"text": "Проверить HUD"}})
        self.server.handle_client_message({"action": "reminder_add", "payload": {"text": "Созвон", "time": "через 1 час"}})
        self.server.handle_client_message({"action": "note_add", "payload": {"title": "Идея", "content": "Mark VII"}})
        self.server.handle_client_message({"action": "list_create", "payload": {"name": "Покупки"}})
        self.server.handle_client_message({"action": "list_add_item", "payload": {"list_name": "Покупки", "text": "Кофе"}})
        self.server.handle_client_message({"action": "expense_add", "payload": {"amount": 250, "category": "кофе", "description": "латте"}})
        self.server.handle_client_message({"action": "memory_add", "payload": {"text": "Любит стиль Mark VII"}})

        snap = self.server.build_snapshot()
        self.assertEqual(len(snap["tasks"]), 1)
        self.assertEqual(len(snap["reminders"]), 1)
        self.assertEqual(len(snap["notes"]), 1)
        self.assertEqual(len(snap["lists"]), 1)
        self.assertEqual(snap["expenses"]["total"], 250.0)
        self.assertEqual(len(snap["memories"]), 1)

        # Массовая очистка (Удалить все) + удаление пункта списка
        self.server.handle_client_message({"action": "list_delete_item", "payload": {"list_name": "Покупки", "item_id": 1}})
        self.assertEqual(len(self.server.build_snapshot()["lists"][0]["items"]), 0)
        self.server.handle_client_message({"action": "lists_clear"})
        self.server.handle_client_message({"action": "tasks_clear"})
        self.server.handle_client_message({"action": "reminders_clear"})
        self.server.handle_client_message({"action": "notes_clear"})
        snap_cleared = self.server.build_snapshot()
        self.assertEqual(len(snap_cleared["lists"]), 0)
        self.assertEqual(len(snap_cleared["tasks"]), 0)
        self.assertEqual(len(snap_cleared["reminders"]), 0)
        self.assertEqual(len(snap_cleared["notes"]), 0)

        # Чат
        self.server.handle_client_message({"action": "chat_send", "payload": {"text": "Привет"}})
        deadline = time.time() + 3.0
        while self.server.is_busy and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(any("Системы в норме" in m.get("text", "") for m in self.server.chat_history))

        # Настройки (секрет не попадает в settings.json)
        with patch("tools.secrets.get_secrets_manager") as mock_sec_mgr:
            sec_inst = MagicMock()
            mock_sec_mgr.return_value = sec_inst
            res = self.server.handle_client_message({
                "action": "settings_save",
                "payload": {
                    "llm_mode": "smart_hybrid",
                    "cloud_provider_url": "https://api.deepseek.com/v1",
                    "cloud_model": "deepseek-chat",
                    "cloud_api_key": "sk-test-dpapi-only",
                    "allow_network_tools": True,
                },
            })
            self.assertTrue(res["success"])
            sec_inst.set_secret.assert_called_once_with("cloud_llm_api_key", "sk-test-dpapi-only")
            saved_json = (self.root / "settings.json").read_text(encoding="utf-8")
            self.assertNotIn("sk-test-dpapi-only", saved_json)

        # Потокобезопасное подтверждение безопасности
        approved_box = []

        def ask_worker():
            approved_box.append(self.server._on_confirmation_requested("run_command", {"command": "echo ok"}))

        th = threading.Thread(target=ask_worker)
        th.start()
        deadline = time.time() + 2.0
        while not self.server._pending_confirms and time.time() < deadline:
            time.sleep(0.02)
        cid = next(iter(self.server._pending_confirms.keys()))
        self.server.handle_client_message({"action": "confirm_response", "payload": {"id": cid, "approved": True}})
        th.join(timeout=2.0)
        self.assertEqual(approved_box, [True])

    def test_voice_service_event_sink_integration(self):
        mock_voice_inst = MagicMock()
        mock_voice_inst.start_session.return_value = True
        mock_voice_inst.is_running = True

        with patch("voice.service.VoiceService", return_value=mock_voice_inst) as vs_cls:
            self.server.handle_client_message({"action": "toggle_voice"})
            vs_cls.assert_called_once_with(agent=self.mock_agent, event_sink=self.server._on_voice_event)
            mock_voice_inst.start_session.assert_called_once_with(continuous=True)
            self.assertTrue(self.server.voice_active)

            self.server._on_voice_event("voice_audio_level", {"level": 0.65})
            self.assertAlmostEqual(self.server.audio_level, 0.65)
            self.server._on_voice_event("voice_recognized", {"text": "покажи задачи"})
            self.assertTrue(any(m.get("author") == "Вы (Голос)" and m.get("text") == "покажи задачи" for m in self.server.chat_history))
            self.server._on_voice_event("voice_agent_result", {
                "query": "покажи задачи",
                "payload": {"type": "tool", "tool": "list_tasks", "result": {"success": True, "message": "Активных задач: 1."}},
            })
            self.assertTrue(any(m.get("author") == "Акакий (Голос)" and "Активных задач" in m.get("text", "") for m in self.server.chat_history))
            self.server._on_voice_event("voice_mode_toggle", {"enabled": False})
            self.assertFalse(self.server.voice_active)

    def test_unified_llm_settings_ollama_and_delete_key(self):
        # Сохранение local_model и динамический бейдж в топ-баре
        res = self.server.handle_client_message({
            "action": "settings_save",
            "payload": {"llm_mode": "local_only", "local_model": "qwen3.5:4b", "vision_model": "qwen3-vl:4b"},
        })
        self.assertTrue(res["success"])
        self.assertEqual(self.settings.local_model, "qwen3.5:4b")
        snap = self.server.build_snapshot()
        self.assertEqual(snap["settings"]["local_model"], "qwen3.5:4b")
        self.assertEqual(snap["llm"]["label"], "QWEN3.5:4B")

        # Список и проверка моделей Ollama
        mock_mgr = MagicMock()
        mock_mgr.is_running.return_value = True
        mock_mgr.list_installed_models.return_value = ["qwen3:8b", "qwen3.5:4b", "qwen3-vl:4b"]
        mock_mgr.check_model_available.return_value = (True, "Модель 'qwen3.5:4b' доступна в Ollama.")
        mock_mgr.check_vision_model_available.return_value = (True, "Модель 'qwen3-vl:4b' доступна в Ollama.")
        self.server.ollama_mgr = mock_mgr

        listed = self.server.handle_client_message({"action": "ollama_list_models", "payload": {"notify": False}})
        self.assertTrue(listed["running"])
        self.assertIn("qwen3.5:4b", listed["models"])

        tested = self.server.handle_client_message({
            "action": "ollama_test",
            "payload": {"local_model": "qwen3.5:4b", "vision_model": "qwen3-vl:4b"},
        })
        self.assertTrue(tested["success"])
        self.assertTrue(tested["local_ok"])
        self.assertTrue(tested["vision_ok"])

        # Удаление облачного ключа из DPAPI
        with patch("tools.secrets.get_secrets_manager") as mock_sec_mgr:
            sec_inst = MagicMock()
            mock_sec_mgr.return_value = sec_inst
            del_res = self.server.handle_client_message({"action": "cloud_delete_key"})
            self.assertTrue(del_res["success"])
            sec_inst.delete_secret.assert_called_once_with("cloud_llm_api_key")

    def test_tts_settings_preview_and_sample_upload(self):
        import base64

        mock_tts = MagicMock()
        mock_voice = MagicMock()
        mock_voice.tts = mock_tts
        self.server.voice = mock_voice

        # Сохранение настроек голоса и hot-apply
        res = self.server.handle_client_message({
            "action": "settings_save",
            "payload": {
                "tts_engine": "silero",
                "tts_voice": "aidar",
                "tts_rate": "+10%",
                "tts_pitch": "-6Hz",
                "tts_ref_text": "Тестовый текст",
            },
        })
        self.assertTrue(res["success"])
        snap = self.server.build_snapshot()
        self.assertEqual(snap["settings"]["tts_engine"], "silero")
        self.assertEqual(snap["settings"]["tts_voice"], "aidar")
        mock_tts.apply_settings.assert_called()

        # Прослушивание (preview) и остановка
        prev = self.server.handle_client_message({
            "action": "tts_preview",
            "payload": {
                "tts_engine": "silero",
                "tts_voice": "eugene",
                "tts_rate": "+0%",
                "tts_pitch": "+0Hz",
            },
        })
        self.assertTrue(prev["success"])
        mock_tts.stop.assert_called()
        mock_tts.speak.assert_called_once()
        _, kwargs = mock_tts.speak.call_args
        self.assertEqual(kwargs["override"]["engine"], "silero")
        self.assertEqual(kwargs["override"]["voice"], "eugene")

        stop_res = self.server.handle_client_message({"action": "tts_stop"})
        self.assertTrue(stop_res["success"])

        # Мгновенное сохранение настроек голоса (tts_save)
        ts_res = self.server.handle_client_message({
            "action": "tts_save",
            "payload": {
                "tts_engine": "gemini_tts",
                "tts_voice": "Charon",
                "tts_gemini_model": "gemini-2.5-flash-preview-tts",
                "tts_rate": "+0%",
                "tts_pitch": "+0Hz",
            },
        })
        self.assertTrue(ts_res["success"])
        self.assertEqual(self.settings.tts_engine, "gemini_tts")
        self.assertEqual(self.settings.tts_voice, "Charon")
        self.assertEqual(self.settings.tts_gemini_model, "gemini-2.5-flash-preview-tts")

        # Загрузка образца голоса в изолированную папку
        samples_dir = self.root / "voice_samples"
        fake_wav = base64.b64encode(b"RIFF1234WAVEfmt ").decode("ascii")
        with patch("ui.web_hud.server.VOICE_SAMPLES_DIR", samples_dir):
            up = self.server.handle_client_message({
                "action": "tts_upload_sample",
                "payload": {"filename": "my voice.wav", "data_b64": f"data:audio/wav;base64,{fake_wav}"},
            })
            self.assertTrue(up["success"])
            self.assertTrue((samples_dir / "my_voice.wav").exists())
            self.assertEqual(self.settings.tts_ref_audio, str(samples_dir / "my_voice.wav"))

            bad = self.server.handle_client_message({
                "action": "tts_upload_sample",
                "payload": {"filename": "evil.exe", "data_b64": fake_wav},
            })
            self.assertFalse(bad["success"])

    def test_chat_attachments_real_image_context_and_files(self):
        import base64
        from tools.image_context import ImageContextTracker

        clip_dir = self.root / "clipboard"
        up_dir = self.root / "uploads"
        tracker = ImageContextTracker(storage_path=self.root / "img_ctx.json")
        self.mock_agent.image_context = tracker
        self.mock_agent.process.reset_mock()

        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR").decode("ascii")
        txt_b64 = base64.b64encode("Привет из файла".encode("utf-8")).decode("ascii")

        with patch("ui.web_hud.server.CLIPBOARD_DIR", clip_dir), \
             patch("ui.web_hud.server.UPLOADS_DIR", up_dir):
            res = self.server.handle_client_message({
                "action": "chat_send",
                "payload": {
                    "text": "проанализируй вложения",
                    "attachments": [
                        {"name": "photo.png", "data_b64": f"data:image/png;base64,{png_b64}"},
                        {"name": "report.txt", "data_b64": f"data:text/plain;base64,{txt_b64}"},
                        {"name": "virus.exe", "data_b64": txt_b64},
                    ],
                },
            })
            deadline = time.time() + 3.0
            while self.server.is_busy and time.time() < deadline:
                time.sleep(0.05)

        self.assertTrue(res["success"])
        # Только .png и .txt приняты; .exe отклонён
        self.assertEqual(len(res["attachments"]), 2)
        self.assertTrue(tracker.has_active_image(validate_disk=True))
        active_path = tracker.get_active_image_path(validate_disk=True)
        self.assertTrue(active_path and active_path.endswith(".png"))

        called_prompt = self.mock_agent.process.call_args[0][0]
        self.assertIn("[Прикреплённое изображение:", called_prompt)
        self.assertIn("[Прикреплённый файл:", called_prompt)
        self.assertNotIn("virus.exe", called_prompt)


if __name__ == "__main__":
    unittest.main()
