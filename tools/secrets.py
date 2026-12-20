"""
Защищённое хранилище секретов и API-ключей Акакия (Windows DPAPI).

Использует системный Win32 DPAPI (win32crypt.CryptProtectData / CryptUnprotectData)
для шифрования секретов под текущего пользователя Windows в data/secrets.bin.
Никогда не сохраняет API-ключи открытым текстом в settings.json или логах.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import threading
from typing import Dict, Optional, Union

from config import PROJECT_PATH

logger = logging.getLogger(__name__)

DEFAULT_SECRETS_FILE = PROJECT_PATH / "data" / "secrets.bin"

try:
    import win32crypt
    _HAS_DPAPI = True
except ImportError:
    win32crypt = None
    _HAS_DPAPI = False


class SecretsError(RuntimeError):
    """Ошибка защищённого хранилища секретов."""


class SecretsManager:
    """Потокобезопасное DPAPI-хранилище API-ключей."""

    def __init__(self, storage_path: Optional[Union[str, Path]] = None):
        self.storage_path = Path(storage_path) if storage_path else DEFAULT_SECRETS_FILE
        self._lock = threading.RLock()

    def _protect(self, raw_bytes: bytes) -> bytes:
        if not _HAS_DPAPI or win32crypt is None:
            raise SecretsError("Windows DPAPI (win32crypt) недоступен в текущей среде.")
        return win32crypt.CryptProtectData(raw_bytes, "AkakiySecrets", None, None, None, 0)

    def _unprotect(self, enc_bytes: bytes) -> bytes:
        if not _HAS_DPAPI or win32crypt is None:
            raise SecretsError("Windows DPAPI (win32crypt) недоступен в текущей среде.")
        _, raw = win32crypt.CryptUnprotectData(enc_bytes, None, None, None, 0)
        return raw

    def _load_all(self) -> Dict[str, str]:
        if not self.storage_path.is_file():
            return {}
        try:
            enc = self.storage_path.read_bytes()
            if not enc:
                return {}
            raw = self._unprotect(enc)
            data = json.loads(raw.decode("utf-8"))
            return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except SecretsError:
            raise
        except Exception as exc:
            logger.warning("Не удалось расшифровать хранилище секретов %s: %s", self.storage_path, exc)
            return {}

    def _save_all(self, data: Dict[str, str]) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        enc = self._protect(payload)
        tmp = self.storage_path.with_suffix(".tmp")
        tmp.write_bytes(enc)
        os.replace(tmp, self.storage_path)

    def set_secret(self, key: str, value: str) -> bool:
        clean_key = str(key or "").strip()
        if not clean_key:
            raise ValueError("Имя секрета не может быть пустым.")
        with self._lock:
            all_data = self._load_all()
            if not value:
                all_data.pop(clean_key, None)
            else:
                all_data[clean_key] = str(value)
            self._save_all(all_data)
            return True

    def get_secret(self, key: str) -> Optional[str]:
        clean_key = str(key or "").strip()
        if not clean_key:
            return None
        with self._lock:
            try:
                return self._load_all().get(clean_key)
            except SecretsError:
                return None

    def has_secret(self, key: str) -> bool:
        val = self.get_secret(key)
        return bool(val and val.strip())

    def delete_secret(self, key: str) -> bool:
        clean_key = str(key or "").strip()
        if not clean_key:
            return False
        with self._lock:
            all_data = self._load_all()
            if clean_key not in all_data:
                return False
            all_data.pop(clean_key, None)
            self._save_all(all_data)
            return True


_global_secrets_mgr: Optional[SecretsManager] = None
_secrets_lock = threading.Lock()


def get_secrets_manager() -> SecretsManager:
    global _global_secrets_mgr
    with _secrets_lock:
        if _global_secrets_mgr is None:
            _global_secrets_mgr = SecretsManager()
        return _global_secrets_mgr


def reset_secrets_manager() -> None:
    global _global_secrets_mgr
    with _secrets_lock:
        _global_secrets_mgr = None
