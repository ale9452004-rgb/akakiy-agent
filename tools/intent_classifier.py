"""
Лёгкий оффлайн ML-классификатор интентов на базе символьных n-грамм и NumPy.

Выступает вторым эшелоном маршрутизации в CommandRouter (после точных
регулярных выражений и до вызова LLM):
- распознаёт разговорные формулировки и опечатки (например, «пакажи задки», «сводка на днь»);
- обучается на NumPy за доли секунды и кэширует веса в data/intent_model.npz;
- поддерживает онлайн-дообучение на подтверждённых фразах пользователя.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import threading
import zipfile
import zlib
from typing import Dict, List, Optional, Tuple, Union

import numpy as np

from config import PROJECT_PATH

DEFAULT_INTENT_MODEL_PATH = PROJECT_PATH / "data" / "intent_model.npz"

FEATURE_COUNT = 4096
TRAINING_STEPS = 220
LEARNING_RATE = 0.14
WEIGHT_DECAY = 1e-4
USER_EXAMPLE_WEIGHT = 4.0

MIN_CONFIDENCE = 0.55
MIN_MARGIN = 0.14
MIN_KNOWN_SHARE = 0.45

DEFAULT_INTENT_PHRASES: Dict[str, List[str]] = {
    "daily_briefing": [
        "что у меня сегодня",
        "что запланировано на сегодня",
        "сводка дня",
        "утренний брифинг",
        "дневной брифинг",
        "план на сегодняшний день",
    ],
    "list_tasks": [
        "покажи задачи",
        "покажи мои задачи",
        "какие у меня задачи",
        "список задач",
        "выведи задачи",
        "мои текущие задачи",
    ],
    "list_reminders": [
        "покажи напоминания",
        "какие у меня напоминания",
        "о чём ты должен напомнить",
        "список моих напоминаний",
    ],
    "list_notes": [
        "покажи заметки",
        "мои сохранённые заметки",
        "список заметок",
        "что у меня в заметках",
    ],
    "system_status": [
        "статус системы",
        "какая нагрузка на процессор",
        "сколько свободно памяти и диска",
        "проверь состояние компьютера",
        "загрузка цп и озу",
    ],
    "list_windows": [
        "покажи открытые окна",
        "какие программы сейчас открыты",
        "список запущенных окон",
    ],
    "show_desktop": [
        "покажи рабочий стол",
        "сверни все окна на экране",
    ],
    "show_expenses": [
        "покажи мои расходы",
        "сколько я потратил",
        "статистика трат за месяц",
    ],
    "recall_memory": [
        "что ты обо мне знаешь",
        "что ты помнишь",
        "покажи долговременную память",
    ],
    "unknown": [
        "привет как дела",
        "как твои дела",
        "как дела акакий",
        "спасибо большое",
        "что нового расскажешь",
        "расскажи историю про космос",
        "почему небо голубое",
        "помоги разобраться с архитектурой",
        "придумай название для стартапа",
        "напиши код сортировки массива",
        "объясни теорию относительности",
    ],
}


@dataclass(frozen=True)
class IntentPrediction:
    intent: str
    confidence: float
    is_confident: bool
    alternative: str = ""


def _normalize(text: str) -> str:
    t = str(text or "").strip().lower().replace("ё", "е")
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _text_pieces(text: str) -> List[Tuple[str, float]]:
    words = _normalize(text).split()
    words = ["0" if w.isdigit() else w for w in words]
    pieces: List[Tuple[str, float]] = []
    for w in words:
        pieces.append((f"w:{w}", 1.0))
        padded = f"<{w}>"
        for size in (3, 4, 5):
            if len(padded) >= size:
                for idx in range(len(padded) - size + 1):
                    pieces.append((f"c:{padded[idx:idx + size]}", 0.5))
    for left, right in zip(words, words[1:]):
        pieces.append((f"b:{left} {right}", 0.7))
    return pieces


def _piece_index(piece: str) -> int:
    return zlib.crc32(piece.encode("utf-8")) % FEATURE_COUNT


def _vectorize(text: str) -> np.ndarray:
    vec = np.zeros(FEATURE_COUNT, dtype=np.float32)
    for piece, weight in _text_pieces(text):
        vec[_piece_index(piece)] += weight
    norm = float(np.linalg.norm(vec))
    return (vec / norm) if norm > 0.0 else vec


def _softmax(scores: np.ndarray) -> np.ndarray:
    shifted = scores - scores.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


class IntentClassifier:
    """Локальный оффлайн-классификатор интентов на NumPy."""

    def __init__(
        self,
        model_path: Optional[Union[str, Path]] = None,
        phrases_by_intent: Optional[Dict[str, List[str]]] = None,
    ):
        self.model_path = Path(model_path) if model_path else DEFAULT_INTENT_MODEL_PATH
        self.phrases_by_intent = dict(phrases_by_intent or DEFAULT_INTENT_PHRASES)
        self._lock = threading.RLock()
        self.intents: List[str] = []
        self._weights = np.zeros((FEATURE_COUNT, 0), dtype=np.float32)
        self._bias = np.zeros(0, dtype=np.float32)
        self._known_pieces: set[str] = set()
        self._user_examples: List[Tuple[str, str]] = []
        self._user_phrase_map: Dict[str, str] = {}
        self._ready = False

    def _compute_signature(self) -> str:
        payload = json.dumps(
            {"phrases": self.phrases_by_intent, "user": self._user_examples},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def ensure_ready(self) -> None:
        with self._lock:
            if self._ready:
                return
            sig = self._compute_signature()
            if self.model_path.is_file() and self._load(self.model_path, sig):
                self._ready = True
                return
            self.train(self.phrases_by_intent, self._user_examples)
            self._save(self.model_path, sig)
            self._ready = True

    def train(
        self,
        phrases_by_intent: Dict[str, List[str]],
        user_examples: Optional[List[Tuple[str, str]]] = None,
    ) -> None:
        with self._lock:
            examples = list(user_examples or [])
            samples: List[Tuple[str, str, float]] = [
                (phrase, intent, 1.0)
                for intent, phrases in phrases_by_intent.items()
                for phrase in phrases
            ]
            samples += [
                (phrase, intent, USER_EXAMPLE_WEIGHT)
                for phrase, intent in examples
                if intent in phrases_by_intent
            ]
            intents = sorted(phrases_by_intent.keys())
            intent_idx = {name: i for i, name in enumerate(intents)}
            features = np.stack([_vectorize(p) for p, _, _ in samples])
            labels = np.array([intent_idx[intent] for _, intent, _ in samples])
            weights = np.array([w for _, _, w in samples], dtype=np.float32)

            class_totals = np.bincount(labels, weights=weights, minlength=len(intents))
            weights /= np.maximum(class_totals[labels], 1e-6).astype(np.float32)
            weights /= weights.sum()

            w_mat, b_vec = self._fit(features, labels, weights, len(intents))
            known = {piece for p, _, _ in samples for piece, _ in _text_pieces(p)}
            user_map = {_normalize(p): intent for p, intent in examples if intent in phrases_by_intent}

            self.intents = intents
            self._weights = w_mat
            self._bias = b_vec
            self._known_pieces = known
            self._user_phrase_map = user_map
            self._ready = True

    @staticmethod
    def _fit(
        features: np.ndarray,
        labels: np.ndarray,
        sample_weights: np.ndarray,
        intent_count: int,
    ) -> Tuple[np.ndarray, np.ndarray]:
        inputs = np.hstack([features, np.ones((len(features), 1), dtype=np.float32)])
        targets = np.eye(intent_count, dtype=np.float32)[labels]
        params = np.zeros((inputs.shape[1], intent_count), dtype=np.float32)
        m = np.zeros_like(params)
        v = np.zeros_like(params)

        for step in range(1, TRAINING_STEPS + 1):
            probs = _softmax(inputs @ params)
            err = (probs - targets) * sample_weights[:, None]
            grad = inputs.T @ err + WEIGHT_DECAY * params
            m = 0.9 * m + 0.1 * grad
            v = 0.999 * v + 0.001 * (grad ** 2)
            m_hat = m / (1.0 - 0.9 ** step)
            v_hat = v / (1.0 - 0.999 ** step)
            params -= LEARNING_RATE * m_hat / (np.sqrt(v_hat) + 1e-8)

        return params[:-1], params[-1]

    def _save(self, path: Path, signature: str) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            details = json.dumps(
                {
                    "signature": signature,
                    "intents": self.intents,
                    "known_pieces": sorted(self._known_pieces),
                    "user_phrase_map": self._user_phrase_map,
                },
                ensure_ascii=False,
            )
            tmp = path.with_suffix(".tmp.npz")
            np.savez_compressed(tmp, weights=self._weights, bias=self._bias, details=np.array(details))
            tmp.replace(path)
        except Exception:
            pass

    def _load(self, path: Path, signature: str) -> bool:
        try:
            with np.load(path, allow_pickle=False) as stored:
                details = json.loads(str(stored["details"]))
                weights, bias = stored["weights"], stored["bias"]
            if details.get("signature") != signature:
                return False
            if weights.shape != (FEATURE_COUNT, len(details["intents"])):
                return False
            self.intents = list(details["intents"])
            self._weights = weights
            self._bias = bias
            self._known_pieces = set(details["known_pieces"])
            self._user_phrase_map = dict(details.get("user_phrase_map") or {})
            return True
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error):
            return False

    def learn_example(self, phrase: str, intent: str) -> bool:
        norm = _normalize(phrase)
        if not norm or intent not in self.phrases_by_intent:
            return False
        with self._lock:
            self._user_examples.append((norm, intent))
            self.train(self.phrases_by_intent, self._user_examples)
            self._save(self.model_path, self._compute_signature())
            return True

    def predict(self, text: str) -> IntentPrediction:
        with self._lock:
            self.ensure_ready()
            norm = _normalize(text)
            if norm in self._user_phrase_map:
                return IntentPrediction(self._user_phrase_map[norm], 1.0, True)

            pieces = _text_pieces(text)
            if not pieces or not self.intents:
                return IntentPrediction("", 0.0, False)

            probs = _softmax((_vectorize(text) @ self._weights + self._bias)[None, :])[0]
            order = np.argsort(probs)[::-1]
            top_intent = self.intents[order[0]]
            conf = float(probs[order[0]])
            runner_up_intent = self.intents[order[1]] if len(order) > 1 else ""
            runner_up_conf = float(probs[order[1]]) if len(order) > 1 else 0.0
            margin = conf - runner_up_conf
            known_share = sum(1 for p, _ in pieces if p in self._known_pieces) / len(pieces)

            is_conf = (
                top_intent != "unknown"
                and conf >= MIN_CONFIDENCE
                and margin >= MIN_MARGIN
                and known_share >= MIN_KNOWN_SHARE
            )
            return IntentPrediction(top_intent, conf, is_conf, runner_up_intent)


_global_classifier: Optional[IntentClassifier] = None
_clf_lock = threading.Lock()


def get_intent_classifier() -> IntentClassifier:
    global _global_classifier
    with _clf_lock:
        if _global_classifier is None:
            _global_classifier = IntentClassifier()
        return _global_classifier


def reset_intent_classifier() -> None:
    global _global_classifier
    with _clf_lock:
        _global_classifier = None
