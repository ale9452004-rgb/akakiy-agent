"""Тесты гибридного Cloud LLM шлюза и DPAPI-хранилища секретов (Этап 47)."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools.cloud_llm import (
    CloudLLMError,
    HybridLLMClient,
    OpenAICompatibleClient,
    validate_provider_url,
)
from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy
from tools.secrets import SecretsManager
from tools.settings import AppSettings


class TestSecretsDPAPI(unittest.TestCase):
    def test_dpapi_encrypt_decrypt_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            sec_path = Path(tmp) / "secrets.bin"
            mgr = SecretsManager(storage_path=sec_path)
            self.assertFalse(mgr.has_secret("cloud_llm_api_key"))

            mgr.set_secret("cloud_llm_api_key", "sk-secret-test-987654")
            self.assertTrue(sec_path.is_file())
            raw_disk = sec_path.read_bytes()
            self.assertNotIn(b"sk-secret-test-987654", raw_disk)

            self.assertTrue(mgr.has_secret("cloud_llm_api_key"))
            self.assertEqual(mgr.get_secret("cloud_llm_api_key"), "sk-secret-test-987654")
            self.assertTrue(mgr.delete_secret("cloud_llm_api_key"))
            self.assertIsNone(mgr.get_secret("cloud_llm_api_key"))


class TestOpenAICompatibleAndHybrid(unittest.TestCase):
    def test_validate_provider_url_https_and_localhost(self):
        self.assertEqual(
            validate_provider_url("https://api.deepseek.com/v1/"),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            validate_provider_url("http://localhost:1234/v1"),
            "http://localhost:1234/v1/chat/completions",
        )
        with self.assertRaises(ValueError):
            validate_provider_url("http://api.example.com/v1")

    def test_openai_tool_calls_and_http_errors(self):
        client = OpenAICompatibleClient(
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key="sk-test",
        )
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": "call_abc",
                        "type": "function",
                        "function": {
                            "name": "calculate_math",
                            "arguments": '{"expression": "2+2"}',
                        },
                    }],
                }
            }]
        }
        with patch("tools.cloud_llm.requests.post", return_value=fake_resp) as post_mock:
            out = client.send_chat(
                [{"role": "user", "content": "Посчитай 2+2"}],
                tools=[{"type": "function", "function": {"name": "calculate_math"}}],
            )
            self.assertEqual(len(out["tool_calls"]), 1)
            self.assertEqual(out["tool_calls"][0]["id"], "call_abc")
            self.assertEqual(out["tool_calls"][0]["function"]["arguments"], {"expression": "2+2"})
            headers_sent = post_mock.call_args.kwargs["headers"]
            self.assertEqual(headers_sent["Authorization"], "Bearer sk-test")

        err_resp = MagicMock()
        err_resp.status_code = 401
        with patch("tools.cloud_llm.requests.post", return_value=err_resp):
            with self.assertRaises(CloudLLMError) as ctx:
                client.send_chat([{"role": "user", "content": "привет"}])
            self.assertIn("401", str(ctx.exception))

    def test_hybrid_modes_fallback_and_smart_routing(self):
        local = MagicMock()
        local.messages = [{"role": "system", "content": "sys"}]
        local.send_chat.return_value = {"content": "local-answer", "tool_calls": []}

        cloud = MagicMock()
        cloud.messages = []
        cloud.send_chat.return_value = {"content": "cloud-answer", "tool_calls": []}

        hybrid = HybridLLMClient(local_client=local, cloud_client=cloud, mode="smart_hybrid")
        # Запрос про код остаётся локально
        r_code = hybrid.send_chat([{"role": "user", "content": "проверь python код в проекте"}])
        self.assertEqual(r_code["content"], "local-answer")
        self.assertEqual(hybrid.last_backend_used, "local")

        # Общий запрос уходит в облако
        r_chat = hybrid.send_chat([{"role": "user", "content": "объясни теорию вероятностей"}])
        self.assertEqual(r_chat["content"], "cloud-answer")
        self.assertEqual(hybrid.last_backend_used, "cloud")

        # При сбое облака в cloud_with_fallback срабатывает откат на Ollama
        hybrid.mode = "cloud_with_fallback"
        cloud.send_chat.side_effect = CloudLLMError("timeout")
        r_fb = hybrid.send_chat([{"role": "user", "content": "привет"}])
        self.assertEqual(r_fb["content"], "local-answer")
        self.assertEqual(hybrid.last_backend_used, "local")

        # В cloud_only ошибка пробрасывается
        hybrid.mode = "cloud_only"
        with self.assertRaises(CloudLLMError):
            hybrid.send_chat([{"role": "user", "content": "привет"}])


class TestGatewaySettingsPermissionsAndAgent(unittest.TestCase):
    def test_settings_persistence_and_permissions_cloud_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            s_path = Path(tmp) / "settings.json"
            s = AppSettings(storage_path=s_path)
            s.from_dict({
                "llm_mode": "smart_hybrid",
                "cloud_provider_url": "https://api.deepseek.com/v1",
                "cloud_model": "deepseek-chat",
                "cloud_share_memory": False,
                "cloud_allow_files": False,
            })
            s2 = AppSettings(storage_path=s_path)
            self.assertEqual(s2.llm_mode, "smart_hybrid")
            self.assertEqual(s2.cloud_model, "deepseek-chat")
            self.assertFalse(s2.cloud_share_memory)

        pm = PermissionManager(policy=SecurityPolicy.NORMAL)
        a_local = pm.assess_tool("read_file", {"path": "README.md"})
        self.assertFalse(a_local.requires_confirmation)

        pm.set_cloud_privacy(True, allow_files=False)
        a_cloud = pm.assess_tool("read_file", {"path": "README.md"})
        self.assertEqual(a_cloud.risk_level, RiskLevel.HIGH)
        self.assertTrue(a_cloud.requires_confirmation)

        pm.set_cloud_privacy(True, allow_files=True)
        a_allowed = pm.assess_tool("read_file", {"path": "README.md"})
        self.assertFalse(a_allowed.requires_confirmation)

    def test_agent_respects_cloud_share_memory_flag(self):
        from tools.agent import Agent
        from tools.settings import get_app_settings, reset_app_settings

        reset_app_settings()
        with tempfile.TemporaryDirectory() as tmp:
            s = get_app_settings(Path(tmp) / "settings.json")
            s.from_dict({"llm_mode": "cloud_only", "cloud_share_memory": False})

            local = MagicMock()
            local.messages = [{"role": "system", "content": "sys"}]
            cloud = MagicMock()
            cloud.messages = []
            cloud.send_chat.return_value = {"content": "Ответ из облака", "tool_calls": []}

            hybrid = HybridLLMClient(local_client=local, cloud_client=cloud, mode="cloud_only")
            mock_ctx = MagicMock()
            mock_ctx.memory_manager = MagicMock()
            mock_ctx.memory_manager.get_summary_text.return_value = ""
            mock_ctx.build_messages_for_llm.return_value = [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "Привет"},
            ]

            mock_router = MagicMock()
            mock_router.route.return_value = {"type": "chat", "query": "Привет"}

            agent = Agent(
                context_manager=mock_ctx,
                ai_client=hybrid,
                router=mock_router,
                bridge=None,
                image_context_path=Path(tmp) / "img_ctx.json",
            )
            res = agent.process("Расскажи о квантовой физике")
            self.assertEqual(res.get("answer"), "Ответ из облака")
            mock_ctx.build_messages_for_llm.assert_called()
            kwargs = mock_ctx.build_messages_for_llm.call_args.kwargs
            self.assertFalse(kwargs.get("include_memory"))
            from tools.permissions import get_permission_manager
            get_permission_manager().set_cloud_privacy(False, False)
            reset_app_settings()


if __name__ == "__main__":
    unittest.main()
