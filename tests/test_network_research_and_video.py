"""Тесты опциональных модулей Этапа 51: Network Research (SSRF Guard) и VideoAgent."""

from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from tools.agents import AgentContext, get_agent_registry, reset_agent_registry
from tools.agents.research import ResearchAgent
from tools.agents.video import VideoAgent
from tools.network_research import (
    NetworkResearchDisabledError,
    SSRFBlockedError,
    fetch_rss_feed,
    fetch_webpage_text,
    get_cbr_rates,
    get_weather_open_meteo,
    search_wikimedia_commons,
    search_wikipedia,
    validate_public_url,
)
from tools.permissions import PermissionManager, RiskLevel, SecurityPolicy
from tools.settings import get_app_settings, reset_app_settings


class TestNetworkResearchSSRF(unittest.TestCase):
    def setUp(self):
        reset_app_settings()

    def tearDown(self):
        reset_app_settings()

    def test_disabled_by_default_and_ssrf_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = get_app_settings(Path(tmp) / "settings.json")
            self.assertFalse(s.allow_network_tools)
            with self.assertRaises(NetworkResearchDisabledError):
                search_wikipedia("Python")

        for bad in (
            "http://127.0.0.1:8080/admin",
            "http://localhost:11434/api",
            "http://169.254.169.254/latest/meta-data",
            "https://192.168.0.10/",
            "ftp://example.com/file",
        ):
            with self.assertRaises(SSRFBlockedError):
                validate_public_url(bad)

        # Домен, резолвящийся в частный IP -> блок SSRF
        private_res = lambda h, p: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", p))]
        with self.assertRaises(SSRFBlockedError):
            validate_public_url("https://internal.corp.test/data", resolve_fn=private_res)

        public_res = lambda h, p: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))]
        self.assertEqual(validate_public_url("https://example.org/test", resolve_fn=public_res), "https://example.org/test")

    def test_network_helpers_and_research_agent_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = get_app_settings(Path(tmp) / "settings.json")
            s.set("allow_network_tools", True)

            public_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

            def fake_get(url, params=None, headers=None, timeout=12, allow_redirects=False):
                resp = MagicMock()
                resp.is_redirect = False
                resp.is_permanent_redirect = False
                resp.url = url
                if "wikipedia.org/w/api.php" in url:
                    resp.content = b'{"query":{"search":[{"title":"Python"}]}}'
                    resp.json.return_value = {"query": {"search": [{"title": "Python"}]}}
                elif "wikipedia.org/api/rest_v1" in url:
                    resp.content = b"{}"
                    resp.json.return_value = {
                        "title": "Python",
                        "extract": "Высокоуровневый язык программирования.",
                        "content_urls": {"desktop": {"page": "https://ru.wikipedia.org/wiki/Python"}},
                    }
                elif "geocoding-api.open-meteo.com" in url:
                    resp.content = b"{}"
                    resp.json.return_value = {"results": [{"name": "Москва", "latitude": 55.75, "longitude": 37.61}]}
                elif "api.open-meteo.com" in url:
                    resp.content = b"{}"
                    resp.json.return_value = {"current_weather": {"temperature": 18.5, "windspeed": 4.2, "weathercode": 1}}
                elif "cbr.ru" in url:
                    xml = (
                        '<?xml version="1.0" encoding="utf-8"?>'
                        '<ValCurs Date="20.12.2026"><Valute><CharCode>USD</CharCode>'
                        '<Nominal>1</Nominal><Name>Доллар США</Name><Value>91,50</Value></Valute></ValCurs>'
                    ).encode("utf-8")
                    resp.content = xml
                elif "rss" in url:
                    resp.content = b"<rss><channel><item><title>AI News</title><link>https://example.org/1</link><pubDate>Today</pubDate></item></channel></rss>"
                elif "commons.wikimedia.org" in url:
                    resp.content = b"{}"
                    resp.json.return_value = {"query": {"pages": {"1": {"title": "File:Cat.jpg", "imageinfo": [{"url": "https://upload.wikimedia.org/cat.jpg", "mime": "image/jpeg"}]}}}}
                else:
                    resp.content = b"<html><title>Test Page</title><body><script>bad()</script><p>Hello World</p></body></html>"
                    resp.text = resp.content.decode("utf-8")
                return resp

            with patch("tools.network_research.socket.getaddrinfo", return_value=public_dns), \
                 patch("tools.network_research.requests.get", side_effect=fake_get):
                wiki = search_wikipedia("Python")
                self.assertTrue(wiki["found"])
                self.assertIn("язык", wiki["summary"].lower())

                w = get_weather_open_meteo(city="Москва")
                self.assertEqual(w["temperature_c"], 18.5)

                cbr = get_cbr_rates(["USD"])
                self.assertEqual(cbr["rates"]["USD"]["per_unit_rub"], 91.5)

                rss = fetch_rss_feed("https://example.org/rss.xml")
                self.assertEqual(rss[0]["title"], "AI News")

                page = fetch_webpage_text("https://example.org/article")
                self.assertEqual(page["title"], "Test Page")
                self.assertNotIn("bad()", page["text"])
                self.assertIn("Hello World", page["text"])

                commons = search_wikimedia_commons("cat")
                self.assertEqual(commons[0]["mime"], "image/jpeg")

                ra = ResearchAgent(output_dir=tmp)
                rep = ra.run(AgentContext(task="Погода в Москве"))
                self.assertTrue(rep.success)
                self.assertIn("18.5°C", rep.data["report_content"])


class TestVideoAgent(unittest.TestCase):
    def test_webp_slideshow_and_screen_record_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "s1.png"
            p2 = root / "s2.png"
            Image.new("RGB", (320, 240), (200, 40, 40)).save(p1)
            Image.new("RGB", (320, 240), (40, 200, 40)).save(p2)

            va = VideoAgent(output_dir=root / "out")
            res = va.create_slideshow([p1, p2], seconds_per_slide=1.0, width=320, height=240, av_module=None)
            self.assertTrue(res.success, res.error)
            self.assertEqual(res.data["backend"], "pillow_webp")
            self.assertTrue(Path(res.created_files[0]).is_file())

            rec = va.record_screen(
                duration_sec=1.0,
                fps=2,
                grab_fn=lambda: Image.new("RGB", (160, 120), (10, 20, 30)),
                av_module=None,
            )
            self.assertTrue(rec.success, rec.error)
            self.assertEqual(rec.data["frames"], 2)

            # Явный .mp4 без PyAV -> честная ошибка с подсказкой
            fail_mp4 = va.create_slideshow([p1], output_path=root / "out.mp4", av_module=None)
            self.assertFalse(fail_mp4.success)
            self.assertIn("PyAV", fail_mp4.error)

            fail_trim = va.trim_video(p1, 0, 1, av_module=None)
            self.assertFalse(fail_trim.success)

    def test_pyav_mocked_and_permissions_screen_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "a.png"
            Image.new("RGB", (128, 128), (10, 100, 200)).save(p1)

            fake_av = MagicMock()
            fake_cnt = MagicMock()
            fake_stream = MagicMock()
            fake_stream.encode.return_value = [b"pkt"]
            fake_cnt.add_stream.return_value = fake_stream
            fake_av.open.return_value = fake_cnt

            va = VideoAgent(output_dir=root)
            res = va.create_slideshow([p1], seconds_per_slide=1.0, output_path=root / "show.mp4", width=128, height=128, av_module=fake_av)
            self.assertTrue(res.success, res.error)
            self.assertEqual(res.data["backend"], "pyav_mp4")
            fake_av.open.assert_called()

        reset_agent_registry()
        self.assertIsNotNone(get_agent_registry().get("video"))
        pm = PermissionManager(policy=SecurityPolicy.NORMAL)
        a_rec = pm.assess_subagent("video", context=AgentContext(task="record", metadata={"action": "record_screen"}))
        self.assertEqual(a_rec.risk_level, RiskLevel.HIGH)
        self.assertTrue(a_rec.screen_only)
        reset_agent_registry()


if __name__ == "__main__":
    unittest.main()
