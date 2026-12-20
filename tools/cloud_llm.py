"""
Гибридный шлюз облачных LLM (Local-First + OpenAI-Compatible API Gateway).

Обеспечивает:
- OpenAICompatibleClient: универсальный клиент под /v1/chat/completions
  (DeepSeek, OpenRouter, Groq, GigaChat, YandexGPT, OpenAI, LM Studio и др.)
  с адаптацией tool_calls и Vision-запросов к контракту OllamaClient;
- HybridLLMClient: обёртка над локальным OllamaClient и облачным клиентом
  с режимами local_only, cloud_with_fallback, cloud_only и smart_hybrid;
- безопасную валидацию URL (HTTPS обязательно для внешних хостов) и локализацию HTTP-ошибок.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse

import requests

from ollama_client import DEFAULT_VISION_MODEL, OllamaClient, encode_images_base64

logger = logging.getLogger(__name__)

LLM_MODES = ("local_only", "cloud_with_fallback", "cloud_only", "smart_hybrid")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

HTTP_ERROR_MESSAGES = {
    400: "облачный сервис не понял запрос (ошибка 400).",
    401: "облачный сервис не принял API-ключ (ошибка 401). Проверьте ключ в настройках.",
    402: "на счёте облачного сервиса закончились средства или токены (ошибка 402).",
    403: "облачный сервис отказал в доступе (ошибка 403). Проверьте права ключа и регион.",
    404: "выбранная модель или endpoint не найдены (ошибка 404).",
    413: "запрос слишком большой для модели (ошибка 413).",
    422: "сервис не смог обработать формат запроса (ошибка 422).",
    429: "превышен лимит запросов облачного API (ошибка 429). Повторите позже.",
    500: "внутренняя ошибка облачного сервиса (500).",
    502: "шлюз облачного сервиса временно недоступен (502).",
    503: "облачный сервис перегружен (503).",
    504: "облачный сервис не успел ответить (504).",
}

_LOCAL_PRIVATE_CODE_RE = re.compile(
    r"\b(?:код\w*|файл\w*|проект\w*|git\b|коммит\w*|терминал\w*|python|\.py\b|\.env\b|парол\w*|секрет\w*)\b",
    re.IGNORECASE,
)


class CloudLLMError(RuntimeError):
    """Ошибка обращения к облачному LLM API с человекочитаемым описанием."""


def validate_provider_url(raw_url: str) -> str:
    """Проверяет URL провайдера (HTTPS для внешних адресов, HTTP только для localhost)."""
    clean = str(raw_url or "").strip().rstrip("/")
    if not clean:
        raise ValueError("Укажите базовый URL облачного API (например, https://api.openai.com/v1).")
    parts = urlparse(clean)
    is_local = (parts.hostname or "").lower() in LOCAL_HOSTS
    if parts.scheme != "https" and not (parts.scheme == "http" and is_local):
        raise ValueError("Внешний провайдер обязан использовать https:// (http:// разрешён только для localhost).")
    if not parts.hostname or parts.username or parts.query or parts.fragment:
        raise ValueError("Некорректный URL провайдера API.")
    return clean if clean.endswith("/chat/completions") else (clean + "/chat/completions")


def _convert_messages_to_openai(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Преобразует сообщения формата Ollama в формат OpenAI /v1/chat/completions."""
    out: List[Dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        images = msg.get("images")

        new_msg: Dict[str, Any] = {"role": role}
        if images:
            blocks: List[Dict[str, Any]] = []
            if content:
                blocks.append({"type": "text", "text": str(content)})
            for b64 in images:
                blocks.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                })
            new_msg["content"] = blocks
        else:
            new_msg["content"] = content if content is not None else ""

        if role == "assistant" and msg.get("tool_calls"):
            converted_calls = []
            for idx, tc in enumerate(msg["tool_calls"]):
                fn = tc.get("function") or {}
                args = fn.get("arguments", {})
                args_str = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
                converted_calls.append({
                    "id": tc.get("id") or f"call_{idx}",
                    "type": "function",
                    "function": {
                        "name": fn.get("name", ""),
                        "arguments": args_str,
                    },
                })
            new_msg["tool_calls"] = converted_calls

        if role == "tool" and msg.get("tool_call_id"):
            new_msg["tool_call_id"] = msg["tool_call_id"]

        out.append(new_msg)
    return out


def _normalize_openai_tool_calls(raw_calls: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Приводит tool_calls ответа OpenAI к формату, ожидаемому Agent (arguments -> dict)."""
    normalized: List[Dict[str, Any]] = []
    for idx, call in enumerate(raw_calls or []):
        fn = call.get("function") or {}
        raw_args = fn.get("arguments", "{}")
        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                parsed_args = {}
        elif isinstance(raw_args, dict):
            parsed_args = raw_args
        else:
            parsed_args = {}
        normalized.append({
            "id": call.get("id") or f"call_{idx}",
            "type": "function",
            "function": {
                "name": fn.get("name", ""),
                "arguments": parsed_args,
            },
        })
    return normalized


class OpenAICompatibleClient:
    """Универсальный клиент OpenAI-совместимых LLM API с контрактом OllamaClient."""

    is_cloud = True

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        headers: Optional[Dict[str, str]] = None,
        max_history: int = 24,
        timeout: int = 60,
    ):
        self._lock = threading.RLock()
        self.endpoint_url = validate_provider_url(base_url)
        self.model = str(model or "").strip()
        if not self.model:
            raise ValueError("Не указана модель для облачного API.")
        self.api_key = str(api_key or "").strip()
        self.headers = dict(headers or {})
        self.max_history = max_history
        self.timeout = timeout
        self.base_system_prompt = (
            "Ты Акакий — персональный ИИ-ассистент пользователя. "
            "Отвечай на русском языке."
        )
        self.messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.base_system_prompt}
        ]

    def set_system_prompt(self, content: str) -> None:
        with self._lock:
            if self.messages and self.messages[0].get("role") == "system":
                self.messages[0]["content"] = content
            else:
                self.messages.insert(0, {"role": "system", "content": content})

    def get_system_prompt(self) -> str:
        with self._lock:
            if self.messages and self.messages[0].get("role") == "system":
                return self.messages[0].get("content", "")
            return self.base_system_prompt

    def _trim_history(self) -> None:
        with self._lock:
            if len(self.messages) > self.max_history:
                sys_msg = self.messages[0] if (self.messages and self.messages[0].get("role") == "system") else None
                recent = self.messages[-(self.max_history - 1):]
                self.messages = ([sys_msg] + [m for m in recent if m.get("role") != "system"]) if sys_msg else recent

    def add_interaction(self, user_text: str, assistant_text: str) -> None:
        with self._lock:
            self.messages.append({"role": "user", "content": str(user_text)})
            self.messages.append({"role": "assistant", "content": str(assistant_text)})
            self._trim_history()

    def reset_history(self, keep_system: bool = True) -> None:
        with self._lock:
            if keep_system and self.messages and self.messages[0].get("role") == "system":
                self.messages = [self.messages[0]]
            else:
                self.messages = []

    def commit_turn(self, turn_messages: List[Dict[str, Any]]) -> None:
        with self._lock:
            self.messages.extend(turn_messages)
            self._trim_history()

    def send_chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        response_format: Optional[Union[str, Dict[str, Any]]] = None,
        timeout: Optional[int] = None,
        think: Optional[bool] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        req_headers = {"Content-Type": "application/json", **self.headers}
        if self.api_key:
            req_headers["Authorization"] = f"Bearer {self.api_key}"

        payload: Dict[str, Any] = {
            "model": model or self.model,
            "messages": _convert_messages_to_openai(messages),
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        elif isinstance(response_format, dict):
            payload["response_format"] = {"type": "json_object"}
        if options:
            if "temperature" in options:
                payload["temperature"] = options["temperature"]
            if "num_predict" in options:
                payload["max_tokens"] = options["num_predict"]

        try:
            resp = requests.post(
                self.endpoint_url,
                headers=req_headers,
                json=payload,
                timeout=timeout or self.timeout,
            )
        except requests.Timeout as exc:
            raise CloudLLMError("Превышено время ожидания ответа от облачного API.") from exc
        except requests.RequestException as exc:
            raise CloudLLMError(f"Ошибка сети при обращении к облачному API: {exc}") from exc

        if resp.status_code >= 400:
            friendly = HTTP_ERROR_MESSAGES.get(resp.status_code, f"ошибка облачного API (HTTP {resp.status_code}).")
            raise CloudLLMError(friendly)

        try:
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
        except (ValueError, IndexError, AttributeError) as exc:
            raise CloudLLMError(f"Некорректный ответ JSON от облачного API: {exc}") from exc

        answer = msg.get("content") or ""
        if isinstance(answer, list):
            answer = "".join(str(part.get("text", "")) for part in answer if isinstance(part, dict))
        tool_calls = _normalize_openai_tool_calls(msg.get("tool_calls"))

        normalized_msg = {
            "role": "assistant",
            "content": answer,
        }
        if tool_calls:
            normalized_msg["tool_calls"] = tool_calls

        return {
            "content": answer,
            "tool_calls": tool_calls,
            "message": normalized_msg,
        }

    def send_vision_query(
        self,
        prompt: str,
        images: Union[str, Path, bytes, bytearray, List[Any], tuple],
        model: Optional[str] = None,
        response_format: Optional[Union[str, Dict[str, Any]]] = None,
        timeout: int = 60,
        think: Optional[bool] = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        encoded = encode_images_base64(images)
        if not encoded:
            raise ValueError("Не переданы изображения для Vision-запроса.")
        messages = [{"role": "user", "content": str(prompt or "").strip(), "images": encoded}]
        return self.send_chat(
            messages,
            tools=None,
            model=model or self.model,
            response_format=response_format,
            timeout=timeout,
            options=options,
        )

    def send_tool_step(self, turn_messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        with self._lock:
            msgs = self.messages + turn_messages
        return self.send_chat(msgs, tools=tools)

    def ask(self, user_message: str, add_to_history: bool = True, tools=None, images=None, model: Optional[str] = None):
        with self._lock:
            req_msgs = list(self.messages)
        out_msg: Dict[str, Any] = {"role": "user", "content": user_message}
        if images is not None:
            encoded = encode_images_base64(images)
            if encoded:
                out_msg["images"] = encoded
        req_msgs.append(out_msg)
        result = self.send_chat(req_msgs, tools=tools, model=model)
        if add_to_history and not result.get("tool_calls"):
            self.add_interaction(user_message, result.get("content", ""))
        return result["content"] if tools is None else result

    def test_connection(self) -> Tuple[bool, str]:
        try:
            res = self.send_chat(
                [{"role": "user", "content": "Ответь одним словом: ОК"}],
                options={"num_predict": 16, "temperature": 0.0},
                timeout=15,
            )
            txt = str(res.get("content", "")).strip()
            return True, f"Подключение успешно ({self.model}): {txt[:60]}"
        except Exception as exc:
            return False, str(exc)


class HybridLLMClient:
    """
    Гибридный шлюз (Local-First + Cloud API) с автоматическим fallback на локальную Ollama.
    """

    def __init__(
        self,
        local_client: Optional[OllamaClient] = None,
        cloud_client: Optional[OpenAICompatibleClient] = None,
        mode: str = "local_only",
    ):
        self._lock = threading.RLock()
        self.local_client = local_client or OllamaClient()
        self.cloud_client = cloud_client
        self.mode = mode if mode in LLM_MODES else "local_only"
        self.last_backend_used = "local"

    @property
    def messages(self) -> List[Dict[str, Any]]:
        return self.local_client.messages

    @messages.setter
    def messages(self, val: List[Dict[str, Any]]) -> None:
        self.local_client.messages = val
        if self.cloud_client is not None:
            self.cloud_client.messages = list(val)

    def set_system_prompt(self, content: str) -> None:
        self.local_client.set_system_prompt(content)
        if self.cloud_client is not None:
            self.cloud_client.set_system_prompt(content)

    def get_system_prompt(self) -> str:
        return self.local_client.get_system_prompt()

    def add_interaction(self, user_text: str, assistant_text: str) -> None:
        self.local_client.add_interaction(user_text, assistant_text)
        if self.cloud_client is not None:
            self.cloud_client.add_interaction(user_text, assistant_text)

    def reset_history(self, keep_system: bool = True) -> None:
        self.local_client.reset_history(keep_system=keep_system)
        if self.cloud_client is not None:
            self.cloud_client.reset_history(keep_system=keep_system)

    def commit_turn(self, turn_messages: List[Dict[str, Any]]) -> None:
        self.local_client.commit_turn(turn_messages)

    def will_use_cloud(self, messages: Optional[List[Dict[str, Any]]] = None) -> bool:
        if self.cloud_client is None or self.mode == "local_only":
            return False
        if self.mode in ("cloud_only", "cloud_with_fallback"):
            return True
        # smart_hybrid: код/приватные файлы оставляем локально
        if messages:
            last_user = next((str(m.get("content", "")) for m in reversed(messages) if m.get("role") == "user"), "")
            if _LOCAL_PRIVATE_CODE_RE.search(last_user):
                return False
        return True

    def send_chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        response_format: Optional[Union[str, Dict[str, Any]]] = None,
        timeout: int = 120,
        think: Optional[bool] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        use_cloud = self.will_use_cloud(messages)
        if use_cloud and self.cloud_client is not None:
            try:
                res = self.cloud_client.send_chat(
                    messages=messages,
                    tools=tools,
                    model=None,  # используем cloud_client.model, а не локальный qwen3:8b
                    response_format=response_format,
                    timeout=min(timeout, 90),
                    think=think,
                    options=options,
                )
                self.last_backend_used = "cloud"
                return res
            except CloudLLMError as exc:
                if self.mode == "cloud_only":
                    raise
                logger.warning("Сбой облачного LLM (%s), автоматический откат на локальную Ollama.", exc)

        self.last_backend_used = "local"
        return self.local_client.send_chat(
            messages=messages,
            tools=tools,
            model=model,
            response_format=response_format,
            timeout=timeout,
            think=think,
            options=options,
        )

    def send_vision_query(
        self,
        prompt: str,
        images: Union[str, Path, bytes, bytearray, List[Any], tuple],
        model: Optional[str] = None,
        response_format: Optional[Union[str, Dict[str, Any]]] = None,
        timeout: int = 120,
        think: Optional[bool] = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        # Локальные изображения для безопасности по умолчанию инспектирует локальная qwen3-vl:4b,
        # но в режиме cloud_only используется облачный клиент.
        if self.mode == "cloud_only" and self.cloud_client is not None:
            self.last_backend_used = "cloud"
            return self.cloud_client.send_vision_query(
                prompt=prompt,
                images=images,
                model=None,
                response_format=response_format,
                timeout=min(timeout, 90),
                think=think,
                options=options,
            )
        self.last_backend_used = "local"
        return self.local_client.send_vision_query(
            prompt=prompt,
            images=images,
            model=model or DEFAULT_VISION_MODEL,
            response_format=response_format,
            timeout=timeout,
            think=think,
            options=options,
        )

    def send_tool_step(self, turn_messages: List[Dict[str, Any]], tools=None):
        with self._lock:
            msgs = list(self.messages) + list(turn_messages)
        return self.send_chat(msgs, tools=tools)

    def ask(self, user_message: str, add_to_history: bool = True, tools=None, images=None, model: Optional[str] = None):
        if self.will_use_cloud([{"role": "user", "content": user_message}]) and self.cloud_client is not None:
            try:
                ans = self.cloud_client.ask(user_message, add_to_history=add_to_history, tools=tools, images=images)
                self.last_backend_used = "cloud"
                return ans
            except CloudLLMError as exc:
                if self.mode == "cloud_only":
                    raise
                logger.warning("Сбой облачного LLM (%s), откат на локальную Ollama.", exc)
        self.last_backend_used = "local"
        return self.local_client.ask(user_message, add_to_history=add_to_history, tools=tools, images=images, model=model)
