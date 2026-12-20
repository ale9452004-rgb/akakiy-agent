"""
Тесты мгновенных звуковых отбивок и диктофона (Этап 46: Voice UX).
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy
from tools.registry import TOOLS
from tools.router import CommandRouter
from voice.cues import VoiceCuePlayer
from voice.pipeline import VoicePipeline, extract_speech_text
from voice.recorder import VoiceRecorder


class TestVoiceCuesAndRecorder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cue_player_generates_and_plays_wav(self):
        player = VoiceCuePlayer(enabled=True, cache_dir=self.tmp_dir / "cues")
        with patch("voice.cues.winsound") as mock_ws:
            mock_ws.SND_FILENAME = 1
            mock_ws.SND_ASYNC = 2
            mock_ws.SND_NODEFAULT = 4
            ok = player.play("accepted")
            self.assertTrue(ok)
            mock_ws.PlaySound.assert_called_once()
        self.assertTrue((self.tmp_dir / "cues" / "cue_accepted.wav").is_file())

    def test_recorder_saves_wav_from_chunks(self):
        rec = VoiceRecorder(output_dir=self.tmp_dir / "audio")
        rec._recording = True
        rec._chunks = [np.zeros((4410, 1), dtype=np.int16)]
        rec._flush_to_disk()
        res = rec.stop_recording()
        self.assertTrue(res["success"], res.get("error"))
        wav_path = Path(res["created_files"][0])
        self.assertTrue(wav_path.is_file())
        self.assertGreater(wav_path.stat().st_size, 1000)

    def test_extract_speech_text_handles_macro_and_nested_tool(self):
        self.assertEqual(
            extract_speech_text({"type": "tool", "result": {"success": True, "result": {"message": "10 + 5 = 15"}}}),
            "10 + 5 = 15",
        )
        self.assertEqual(
            extract_speech_text({"type": "macro", "message": "Готово"}),
            "Готово",
        )

    def test_pipeline_triggers_accepted_cue_when_enabled(self):
        mock_cue = MagicMock()
        mock_agent = MagicMock()
        mock_agent.process.return_value = {"type": "chat", "answer": "Ответ"}
        pipeline = VoicePipeline(
            agent=mock_agent,
            stt=MagicMock(),
            tts=MagicMock(),
            cue_player=mock_cue,
            enable_audio_cues=True,
        )
        pipeline.process_command("Акакий, расскажи про космос")
        mock_cue.play.assert_called_once_with("accepted")

    def test_permissions_router_and_registry(self):
        self.assertIn("start_voice_recording", TOOLS)
        self.assertIn("stop_voice_recording", TOOLS)

        pm = PermissionManager(policy=SecurityPolicy.NORMAL)
        assess = pm.assess_tool("start_voice_recording", {})
        self.assertEqual(assess.risk_level, RiskLevel.HIGH)
        self.assertTrue(assess.screen_only)
        self.assertTrue(assess.requires_confirmation)

        router = CommandRouter()
        self.assertEqual(router.route("включи диктофон")["tool"], "start_voice_recording")
        self.assertEqual(router.route("останови запись")["tool"], "stop_voice_recording")


if __name__ == "__main__":
    unittest.main()
