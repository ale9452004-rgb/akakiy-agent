"""
Модуль пользовательских макрокоманд, дообучения на поправках и привычек по времени суток.

Хранит данные изолированно в data/macros.json и data/habits.json
с потокобезопасной атомарной записью (.tmp -> os.replace).
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Tuple, Union

from config import PROJECT_PATH

DEFAULT_MACROS_FILE = PROJECT_PATH / "data" / "macros.json"
DEFAULT_HABITS_FILE = PROJECT_PATH / "data" / "habits.json"


def normalize_trigger(text: str) -> str:
    t = str(text or "").strip().lower().replace("ё", "е")
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def split_compound_commands(actions: str) -> List[str]:
    """Разбивает составную строку макрокоманды на отдельные команды."""
    raw = str(actions or "").strip()
    if not raw:
        return []
    parts = re.split(r"\s*(?:;|,\s*затем\s+|\s+и\s+затем\s+|\s+потом\s+|\s+и\s+)\s*", raw, flags=re.IGNORECASE)
    return [p.strip(" .") for p in parts if p and p.strip(" .")]


def _time_bucket(dt: datetime) -> str:
    hour = dt.hour
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 24:
        return "evening"
    return "night"


class MacroAndHabitManager:
    """Управляет макрокомандами (custom commands), исправлениями и привычками."""

    def __init__(
        self,
        macros_path: Optional[Union[str, Path]] = None,
        habits_path: Optional[Union[str, Path]] = None,
    ):
        self.macros_path = Path(macros_path) if macros_path else DEFAULT_MACROS_FILE
        self.habits_path = Path(habits_path) if habits_path else DEFAULT_HABITS_FILE
        self._lock = threading.RLock()
        self.macros: List[Dict[str, Any]] = []
        self.habits: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._load()

    def _load(self) -> None:
        with self._lock:
            if self.macros_path.is_file():
                try:
                    data = json.loads(self.macros_path.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        self.macros = data
                except Exception:
                    self.macros = []
            if self.habits_path.is_file():
                try:
                    hdata = json.loads(self.habits_path.read_text(encoding="utf-8"))
                    if isinstance(hdata, dict):
                        self.habits = hdata
                except Exception:
                    self.habits = {}

    def _save_json(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def save_macro(self, trigger: str, actions: str, source: str = "user") -> Dict[str, Any]:
        clean_trigger = str(trigger or "").strip(" .,:;\"'«»")
        norm = normalize_trigger(clean_trigger)
        clean_actions = str(actions or "").strip()
        if len(norm) < 2 or not clean_actions:
            return {"success": False, "error": "Укажите триггер-фразу и действия для макрокоманды."}

        # Защита от прямой саморекурсии
        for step in split_compound_commands(clean_actions):
            if normalize_trigger(step) == norm:
                return {"success": False, "error": "Макрокоманда не может вызывать саму себя."}

        with self._lock:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for entry in self.macros:
                if entry.get("norm_trigger") == norm:
                    entry["trigger"] = clean_trigger
                    entry["actions"] = clean_actions
                    entry["source"] = source
                    entry["updated_at"] = now_str
                    self._save_json(self.macros_path, self.macros)
                    return {
                        "success": True,
                        "macro": dict(entry),
                        "message": f"Макрокоманда «{clean_trigger}» обновлена.",
                    }

            next_id = max((int(m.get("id", 0)) for m in self.macros), default=0) + 1
            entry = {
                "id": next_id,
                "trigger": clean_trigger,
                "norm_trigger": norm,
                "actions": clean_actions,
                "source": source,
                "created_at": now_str,
                "updated_at": now_str,
            }
            self.macros.append(entry)
            self._save_json(self.macros_path, self.macros)
            return {
                "success": True,
                "macro": dict(entry),
                "message": f"Запомнил макрокоманду «{clean_trigger}» → «{clean_actions}».",
            }

    def find_macro(self, user_input: str) -> Optional[Dict[str, Any]]:
        norm = normalize_trigger(user_input)
        if not norm:
            return None
        with self._lock:
            for entry in self.macros:
                if entry.get("norm_trigger") == norm:
                    return dict(entry)
        return None

    def list_macros(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(m) for m in self.macros]

    def delete_macro(self, target: Union[int, str]) -> Dict[str, Any]:
        raw = str(target or "").strip()
        if not raw:
            return {"success": False, "error": "Укажите ID или фразу макрокоманды."}
        with self._lock:
            idx_to_del = None
            try:
                tid = int(raw.lstrip("#№"))
                for i, m in enumerate(self.macros):
                    if int(m.get("id", -1)) == tid:
                        idx_to_del = i
                        break
            except ValueError:
                pass
            if idx_to_del is None:
                norm = normalize_trigger(raw)
                for i, m in enumerate(self.macros):
                    if m.get("norm_trigger") == norm:
                        idx_to_del = i
                        break
            if idx_to_del is None:
                return {"success": False, "error": f"Макрокоманда '{raw}' не найдена."}
            removed = self.macros.pop(idx_to_del)
            self._save_json(self.macros_path, self.macros)
            return {"success": True, "deleted": removed, "message": f"Макрокоманда «{removed['trigger']}» удалена."}

    def record_habit(self, command_text: str, now: Optional[datetime] = None) -> None:
        clean = str(command_text or "").strip()
        norm = normalize_trigger(clean)
        if len(norm) < 3 or len(clean) > 120:
            return
        dt = now or datetime.now()
        bucket = _time_bucket(dt)
        with self._lock:
            bucket_map = self.habits.setdefault(bucket, {})
            item = bucket_map.get(norm)
            if item:
                item["count"] = int(item.get("count", 0)) + 1
                item["text"] = clean
                item["last_used"] = dt.strftime("%Y-%m-%d %H:%M:%S")
            else:
                bucket_map[norm] = {
                    "text": clean,
                    "count": 1,
                    "last_used": dt.strftime("%Y-%m-%d %H:%M:%S"),
                }
            self._save_json(self.habits_path, self.habits)

    def suggest_habits(self, now: Optional[datetime] = None, min_count: int = 3, limit: int = 3) -> List[str]:
        dt = now or datetime.now()
        bucket = _time_bucket(dt)
        with self._lock:
            bucket_map = self.habits.get(bucket, {})
            ranked = [
                v for v in bucket_map.values()
                if int(v.get("count", 0)) >= min_count and v.get("text")
            ]
            ranked.sort(key=lambda x: int(x.get("count", 0)), reverse=True)
            return [str(item["text"]) for item in ranked[:limit]]


_global_macro_mgr: Optional[MacroAndHabitManager] = None
_macro_lock = threading.Lock()


def get_macro_manager() -> MacroAndHabitManager:
    global _global_macro_mgr
    with _macro_lock:
        if _global_macro_mgr is None:
            _global_macro_mgr = MacroAndHabitManager()
        return _global_macro_mgr


def reset_macro_manager() -> None:
    global _global_macro_mgr
    with _macro_lock:
        _global_macro_mgr = None
