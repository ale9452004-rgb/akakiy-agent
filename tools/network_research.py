"""
Опциональные сетевые инструменты для ResearchAgent (Этап 51A).

Все вызовы:
1. Отключены по умолчанию и требуют AppSettings.allow_network_tools == True;
2. Защищены от SSRF (блокируют localhost, private/link-local/reserved IP до и после DNS-резолвинга);
3. Поддерживают Wikipedia, Open-Meteo, курсы валют ЦБ РФ, RSS/Atom-ленты, чтение веб-текста и Wikimedia Commons.
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import xml.etree.ElementTree as ET
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote, urljoin, urlparse

import requests

MAX_RESPONSE_BYTES = 512 * 1024  # 512 KB
DEFAULT_TIMEOUT = 12


class NetworkResearchDisabledError(PermissionError):
    """Сетевые инструменты отключены в настройках (allow_network_tools=False)."""


class SSRFBlockedError(ValueError):
    """URL или целевой IP заблокирован политикой анти-SSRF."""


def is_network_tools_enabled() -> bool:
    from tools.settings import get_app_settings
    return bool(getattr(get_app_settings(), "allow_network_tools", False))


def require_network_enabled() -> None:
    if not is_network_tools_enabled():
        raise NetworkResearchDisabledError(
            "Сетевые инструменты отключены (allow_network_tools=False). Включите их в Настройках."
        )


def _is_disallowed_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_public_url(
    raw_url: str,
    resolve_fn: Optional[Callable[[str, int], List[Any]]] = None,
) -> str:
    """Проверяет публичность URL и отсутствие внутренних/частных IP-адресов (SSRF Guard)."""
    clean = str(raw_url or "").strip()
    parts = urlparse(clean)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SSRFBlockedError("Поддерживаются только публичные http:// или https:// URL.")
    if parts.username or parts.password:
        raise SSRFBlockedError("Запрещены учётные данные в URL.")

    host = parts.hostname.lower().rstrip(".")
    if host in ("localhost", "ip6-localhost") or host.endswith(".local") or host.endswith(".internal"):
        raise SSRFBlockedError(f"Локальный хост запрещён политикой SSRF: {host}")

    # Если передан литеральный IP
    try:
        ipaddress.ip_address(host)
        if _is_disallowed_ip(host):
            raise SSRFBlockedError(f"Внутренний IP-адрес запрещён: {host}")
        return clean
    except ValueError:
        pass

    resolver = resolve_fn or (lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM))
    try:
        infos = resolver(host, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"Не удалось разрешить домен '{host}': {exc}") from exc

    ips = [info[4][0] for info in infos if len(info) >= 5 and info[4]]
    if not ips:
        raise SSRFBlockedError(f"Домен '{host}' не вернул IP-адресов.")
    for ip_val in ips:
        if _is_disallowed_ip(ip_val.split("%")[0]):
            raise SSRFBlockedError(f"Домен '{host}' указывает на запрещённый внутренний IP ({ip_val}).")
    return clean


def _safe_get(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    timeout: int = DEFAULT_TIMEOUT,
    resolve_fn: Optional[Callable[[str, int], List[Any]]] = None,
) -> requests.Response:
    require_network_enabled()
    current = validate_public_url(url, resolve_fn=resolve_fn)
    headers = {"User-Agent": "AkakiyAssistant/2.5 (+https://localhost)"}
    for _ in range(4):
        resp = requests.get(
            current,
            params=params,
            headers=headers,
            timeout=timeout,
            allow_redirects=False,
        )
        if resp.is_redirect or resp.is_permanent_redirect:
            loc = resp.headers.get("Location")
            if not loc:
                break
            current = validate_public_url(urljoin(current, loc), resolve_fn=resolve_fn)
            params = None
            continue
        if len(resp.content or b"") > MAX_RESPONSE_BYTES:
            raise ValueError("Ответ сервера превысил лимит 512 КБ.")
        resp.raise_for_status()
        return resp
    raise ValueError("Превышено число перенаправлений URL.")


def search_wikipedia(query: str, lang: str = "ru") -> Dict[str, Any]:
    """Ищет краткую справку в Википедии."""
    q = str(query or "").strip()
    if not q:
        raise ValueError("Укажите запрос для поиска в Википедии.")
    lang_code = re.sub(r"[^a-z]", "", str(lang or "ru").lower()) or "ru"
    api_url = f"https://{lang_code}.wikipedia.org/w/api.php"
    resp = _safe_get(
        api_url,
        params={
            "action": "query",
            "list": "search",
            "srsearch": q,
            "srlimit": 1,
            "format": "json",
        },
    )
    hits = (resp.json().get("query") or {}).get("search") or []
    if not hits:
        return {"found": False, "query": q, "title": "", "summary": "", "url": ""}
    title = hits[0].get("title", q)
    sum_url = f"https://{lang_code}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}"
    sum_resp = _safe_get(sum_url)
    data = sum_resp.json()
    return {
        "found": True,
        "query": q,
        "title": data.get("title", title),
        "summary": data.get("extract", ""),
        "url": ((data.get("content_urls") or {}).get("desktop") or {}).get("page", ""),
    }


def get_weather_open_meteo(
    city: str = "",
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
) -> Dict[str, Any]:
    """Получает текущую погоду через Open-Meteo API."""
    resolved_name = city.strip()
    if latitude is None or longitude is None:
        if not resolved_name:
            raise ValueError("Укажите город или координаты для прогноза погоды.")
        geo = _safe_get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": resolved_name, "count": 1, "language": "ru", "format": "json"},
        ).json()
        results = geo.get("results") or []
        if not results:
            raise ValueError(f"Город '{resolved_name}' не найден в Open-Meteo.")
        latitude = float(results[0]["latitude"])
        longitude = float(results[0]["longitude"])
        resolved_name = results[0].get("name", resolved_name)

    fc = _safe_get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": latitude, "longitude": longitude, "current_weather": "true"},
    ).json()
    cw = fc.get("current_weather") or {}
    return {
        "city": resolved_name or f"{latitude},{longitude}",
        "latitude": latitude,
        "longitude": longitude,
        "temperature_c": cw.get("temperature"),
        "windspeed_kmh": cw.get("windspeed"),
        "weathercode": cw.get("weathercode"),
    }


def get_cbr_rates(char_codes: Optional[List[str]] = None) -> Dict[str, Any]:
    """Загружает официальные курсы валют ЦБ РФ (XML_daily.asp)."""
    resp = _safe_get("https://www.cbr.ru/scripts/XML_daily.asp")
    root = ET.fromstring(resp.content)
    wanted = {c.upper().strip() for c in (char_codes or ["USD", "EUR", "CNY"])}
    rates: Dict[str, Dict[str, Any]] = {}
    for val in root.findall("Valute"):
        code = (val.findtext("CharCode") or "").upper().strip()
        if wanted and code not in wanted:
            continue
        nominal = int((val.findtext("Nominal") or "1").strip())
        raw_val = (val.findtext("Value") or "0").replace(",", ".").strip()
        value = float(raw_val)
        rates[code] = {
            "name": (val.findtext("Name") or code).strip(),
            "nominal": nominal,
            "value_rub": value,
            "per_unit_rub": round(value / max(1, nominal), 4),
        }
    return {"date": root.attrib.get("Date", ""), "rates": rates}


def fetch_rss_feed(url: str, limit: int = 5) -> List[Dict[str, str]]:
    """Читает публичную RSS/Atom-ленту и возвращает список новостей."""
    resp = _safe_get(url)
    root = ET.fromstring(resp.content)
    items: List[Dict[str, str]] = []
    for item in root.findall(".//item")[:max(1, limit)]:
        items.append({
            "title": (item.findtext("title") or "").strip(),
            "link": (item.findtext("link") or "").strip(),
            "pubDate": (item.findtext("pubDate") or "").strip(),
        })
    if not items:
        atom_ns = "{http://www.w3.org/2005/Atom}"
        for entry in root.findall(f".//{atom_ns}entry")[:max(1, limit)]:
            link_el = entry.find(f"{atom_ns}link")
            items.append({
                "title": (entry.findtext(f"{atom_ns}title") or "").strip(),
                "link": link_el.attrib.get("href", "") if link_el is not None else "",
                "pubDate": (entry.findtext(f"{atom_ns}updated") or "").strip(),
            })
    return items


def fetch_webpage_text(url: str, max_chars: int = 8000) -> Dict[str, str]:
    """Читает текст публичной веб-страницы (с SSRF-защитой и очисткой скриптов/тегов)."""
    resp = _safe_get(url)
    raw_html = resp.text or ""
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""
    stripped = re.sub(r"<(?:script|style|noscript)[^>]*>.*?</(?:script|style|noscript)>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    stripped = re.sub(r"<[^>]+>", " ", stripped)
    clean_text = re.sub(r"\s+", " ", html.unescape(stripped)).strip()[:max(100, max_chars)]
    return {"url": resp.url or url, "title": title, "text": clean_text}


def search_wikimedia_commons(query: str, limit: int = 5) -> List[Dict[str, str]]:
    """Ищет открытые медиафайлы на Wikimedia Commons."""
    q = str(query or "").strip()
    if not q:
        return []
    resp = _safe_get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "generator": "search",
            "gsrsearch": q,
            "gsrnamespace": 6,
            "gsrlimit": max(1, min(10, limit)),
            "prop": "imageinfo",
            "iiprop": "url|mime",
            "format": "json",
        },
    ).json()
    pages = (resp.get("query") or {}).get("pages") or {}
    out: List[Dict[str, str]] = []
    for p in pages.values():
        infos = p.get("imageinfo") or []
        if infos:
            out.append({
                "title": p.get("title", ""),
                "url": infos[0].get("url", ""),
                "mime": infos[0].get("mime", ""),
            })
    return out
