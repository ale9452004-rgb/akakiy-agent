"""
Генератор локальных интерактивных HTML-приложений и учебных веб-артефактов (WebArtifactAgent).

Создаёт автономные HTML-файлы в data/generated/web/ с обязательной
Content-Security-Policy (CSP) изоляцией без сетевых запросов (default-src 'none'):
- интерактивные квизы и тесты (quiz);
- учебные флэш-карточки с переворачиванием (flashcards);
- одностраничные мини-приложения: Pomodoro-таймер, калькулятор, канбан-доска, дашборд (app).
"""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple, Union

from tools.agents.base import SubAgent
from tools.agents.context import AgentContext
from tools.agents.result import AgentResult, Artifact, ArtifactType

DEFAULT_OUTPUT_DIR = Path("data/generated/web")

STRICT_CSP_CONTENT = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'none'; "
    "connect-src 'none'; "
    "object-src 'none'; "
    "frame-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none';"
)

CSP_META_TAG = f'<meta http-equiv="Content-Security-Policy" content="{STRICT_CSP_CONTENT}">'

_EXTERNAL_SRC_RE = re.compile(
    r"<\s*(?:script|iframe|frame|object|embed|link)\b[^>]*\b(?:src|href)\s*=\s*['\"]?\s*(?:https?:|//)[^>]*>(?:.*?<\s*/\s*(?:script|iframe|object)\s*>)?",
    re.IGNORECASE | re.DOTALL,
)
_NET_CALL_RE = re.compile(
    r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|navigator\.sendBeacon)\b",
    re.IGNORECASE,
)


def sanitize_html_fragment(fragment: str) -> str:
    """Удаляет внешние загрузки и сетевые API из произвольного HTML/JS-фрагмента."""
    cleaned = _EXTERNAL_SRC_RE.sub("<!-- blocked external resource -->", str(fragment or ""))
    cleaned = _NET_CALL_RE.sub("/* blocked_network_api */ undefined", cleaned)
    return cleaned


def _slugify(text: str, fallback: str = "web_artifact") -> str:
    raw = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_-]+", "_", str(text or "").strip().lower()).strip("_")
    translit_map = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }
    ascii_slug = "".join(translit_map.get(ch, ch) for ch in raw)
    ascii_slug = re.sub(r"[^a-z0-9_-]+", "_", ascii_slug).strip("_")
    return (ascii_slug[:40] if ascii_slug else fallback)


_BUILTIN_QUIZZES: Dict[str, List[Dict[str, Any]]] = {
    "python": [
        {
            "question": "Какая коллекция в Python сохраняет порядок элементов и допускает дубликаты?",
            "options": ["set", "list", "frozenset", "dict_keys"],
            "correct": 1,
            "explanation": "Список (list) — упорядоченная изменяемая последовательность с поддержкой дубликатов.",
        },
        {
            "question": "Что вернёт выражение len({1, 2, 2, 3})?",
            "options": ["4", "3", "2", "Ошибка TypeError"],
            "correct": 1,
            "explanation": "Множество (set) автоматически удаляет повторяющиеся элементы.",
        },
        {
            "question": "Какое ключевое слово используется для создания генератора в функции?",
            "options": ["return", "async", "yield", "lambda"],
            "correct": 2,
            "explanation": "Ключевое слово yield превращает функцию в функцию-генератор.",
        },
        {
            "question": "Как безопасно объединить пути к файлам в современном Python?",
            "options": ["str.split", "pathlib.Path", "eval", "pickle"],
            "correct": 1,
            "explanation": "Модуль pathlib.Path предоставляет объектно-ориентированную работу с путями.",
        },
    ],
    "математик": [
        {
            "question": "Чему равна производная функции f(x) = x²?",
            "options": ["x", "2x", "x³/3", "2"],
            "correct": 1,
            "explanation": "По правилу дифференцирования степенной функции (xⁿ)' = n·xⁿ⁻¹.",
        },
        {
            "question": "Чему равен косинус угла 0 радиан?",
            "options": ["0", "-1", "1", "0.5"],
            "correct": 2,
            "explanation": "cos(0) = 1.",
        },
        {
            "question": "Сумма внутренних углов треугольника на евклидовой плоскости равна:",
            "options": ["90°", "180°", "270°", "360°"],
            "correct": 1,
            "explanation": "Классическая теорема планиметрии: сумма углов треугольника равна 180°.",
        },
    ],
}

_BUILTIN_FLASHCARDS: Dict[str, List[Dict[str, str]]] = {
    "английск": [
        {"front": "Resilience", "back": "Устойчивость, способность быстро восстанавливаться"},
        {"front": "Latency", "back": "Задержка отклика (время ожидания)"},
        {"front": "Concurrency", "back": "Конкурентность (одновременное выполнение задач)"},
        {"front": "Constraint", "back": "Ограничение, условие"},
        {"front": "Throughput", "back": "Пропускная способность"},
    ],
    "python": [
        {"front": "List comprehension", "back": "[x * 2 for x in items if x > 0] — компактное построение списка"},
        {"front": "Context manager (with)", "back": "Гарантированное освобождение ресурсов через __enter__ / __exit__"},
        {"front": "Decorator (@wrap)", "back": "Функция высшего порядка, расширяющая поведение другой функции"},
        {"front": "RLock", "back": "Реентерабельная блокировка для многопоточного доступа из одного потока"},
    ],
}


_BASE_STYLES = """
:root {
  --bg: #0d1117;
  --card: #161b22;
  --border: #30363d;
  --text: #e6edf3;
  --muted: #8b949e;
  --accent: #2f81f7;
  --green: #3fb950;
  --red: #f85149;
  --amber: #d29922;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  min-height: 100vh;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 32px 16px;
}
.container {
  width: 100%;
  max-width: 780px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 24px 28px;
  box-shadow: 0 12px 32px rgba(0,0,0,0.45);
}
h1 { margin: 0 0 6px; font-size: 22px; }
.subtitle { color: var(--muted); font-size: 13px; margin-bottom: 20px; }
.badge {
  display: inline-block;
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border);
  color: var(--green);
  margin-bottom: 12px;
}
button {
  background: #21262d;
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 16px;
  font-size: 14px;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
button:hover { background: #30363d; border-color: var(--accent); }
button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
button.primary:hover { filter: brightness(1.1); }
button.good { background: #14361d; border-color: var(--green); color: var(--green); }
button.bad { background: #3b1216; border-color: var(--red); color: var(--red); }
.row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
"""


def _wrap_csp_html(title: str, subtitle: str, body_html: str, script_js: str = "", extra_css: str = "") -> str:
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    safe_body = sanitize_html_fragment(body_html)
    safe_script = sanitize_html_fragment(script_js)
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  {CSP_META_TAG}
  <title>{safe_title}</title>
  <style>
{_BASE_STYLES}
{extra_css}
  </style>
</head>
<body>
  <main class="container">
    <span class="badge">CSP Sandboxed • Offline Only</span>
    <h1>{safe_title}</h1>
    <div class="subtitle">{safe_sub}</div>
    {safe_body}
  </main>
  <script>
{safe_script}
  </script>
</body>
</html>
"""


class WebArtifactAgent(SubAgent):
    """Sub-Agent для генерации автономных CSP-изолированных HTML-артефактов."""

    name: str = "web_artifact"
    description: str = "Генератор локальных интерактивных HTML-приложений, квизов и флэш-карточек (CSP Sandbox)."
    capabilities: List[str] = [
        "web_artifact", "html", "quiz", "flashcards", "app", "pomodoro", "calculator", "kanban"
    ]

    def __init__(self, output_dir: Optional[Union[str, Path]] = None, enabled: bool = True):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
            enabled=enabled,
        )
        self.output_dir = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR

    @staticmethod
    def detect_kind(task: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        meta = metadata or {}
        explicit = str(meta.get("kind") or meta.get("artifact_kind") or "").strip().lower()
        if explicit in ("quiz", "flashcards", "app"):
            return explicit
        low = str(task or "").lower()
        if re.search(r"(?:викторин|тест\w*|квиз|опросник)", low):
            return "quiz"
        if re.search(r"(?:фл[еэ]ш[\s\-]*карт|карточк)", low):
            return "flashcards"
        return "app"

    @staticmethod
    def _pick_quiz_questions(topic: str, metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        custom = metadata.get("questions")
        if isinstance(custom, list) and custom:
            normalized = []
            for q in custom:
                if isinstance(q, dict) and q.get("question") and isinstance(q.get("options"), list):
                    normalized.append({
                        "question": str(q["question"]),
                        "options": [str(o) for o in q["options"]],
                        "correct": int(q.get("correct", 0)),
                        "explanation": str(q.get("explanation", "")),
                    })
            if normalized:
                return normalized

        low = topic.lower()
        for key, items in _BUILTIN_QUIZZES.items():
            if key in low:
                return items

        clean_topic = topic.strip() or "Эрудиция и технологии"
        return [
            {
                "question": f"Ключевая цель изучения темы «{clean_topic}» на практике:",
                "options": [
                    "Системное понимание принципов и применение в задачах",
                    "Случайное запоминание терминов без связи",
                    "Полный отказ от проверки результатов",
                    "Игнорирование базовых определений",
                ],
                "correct": 0,
                "explanation": "Осознанное понимание принципов позволяет применять знания в новых задачах.",
            },
            {
                "question": f"Какой подход эффективнее при освоении темы «{clean_topic}»?",
                "options": [
                    "Только пассивное чтение без практики",
                    "Интервальное повторение и практические мини-проекты",
                    "Зубрёжка за 5 минут до экзамена",
                    "Работа без обратной связи",
                ],
                "correct": 1,
                "explanation": "Активное припоминание (Active Recall) и практика закрепляют материал лучше всего.",
            },
            {
                "question": f"Что помогает закрепить знания по теме «{clean_topic}»?",
                "options": [
                    "Объяснение ключевых идей простыми словами",
                    "Изоляция теории от реальных примеров",
                    "Пропуск сложных вопросов",
                    "Отсутствие заметок",
                ],
                "correct": 0,
                "explanation": "Техника Фейнмана быстро выявляет пробелы в понимании.",
            },
        ]

    @staticmethod
    def _pick_flashcards(topic: str, metadata: Dict[str, Any]) -> List[Dict[str, str]]:
        custom = metadata.get("cards")
        if isinstance(custom, list) and custom:
            normalized = []
            for c in custom:
                if isinstance(c, dict) and c.get("front") and c.get("back"):
                    normalized.append({"front": str(c["front"]), "back": str(c["back"])})
            if normalized:
                return normalized

        low = topic.lower()
        for key, items in _BUILTIN_FLASHCARDS.items():
            if key in low:
                return items

        clean_topic = topic.strip() or "Базовые понятия"
        return [
            {"front": f"{clean_topic}: Основное понятие", "back": "Ключевой термин и его практический смысл в рамках выбранной темы."},
            {"front": f"{clean_topic}: Применение", "back": "Типовой сценарий использования и ограничения подхода."},
            {"front": f"{clean_topic}: Проверка", "back": "Критерий корректности решения и частые ошибки."},
        ]

    def _build_quiz_html(self, title: str, questions: List[Dict[str, Any]]) -> str:
        body = """
<div id="quiz-progress" class="subtitle"></div>
<div id="quiz-box"></div>
"""
        css = """
.option-btn { width: 100%; text-align: left; margin-bottom: 10px; display: block; }
.explain { margin-top: 12px; padding: 12px; border-radius: 8px; background: #0d1117; border: 1px solid var(--border); font-size: 13px; color: var(--muted); }
"""
        js = f"""
const QUESTIONS = {json.dumps(questions, ensure_ascii=False)};
let idx = 0, score = 0, answered = false;

function renderQuestion() {{
  const box = document.getElementById('quiz-box');
  const prog = document.getElementById('quiz-progress');
  if (idx >= QUESTIONS.length) {{
    prog.textContent = 'Тест завершён';
    const pct = Math.round((score / Math.max(1, QUESTIONS.length)) * 100);
    box.innerHTML = `<h2>Результат: ${{score}} из ${{QUESTIONS.length}} (${{pct}}%)</h2>
      <p class="subtitle">Можно пройти викторину заново для закрепления.</p>
      <button class="primary" id="restart-btn">Пройти снова</button>`;
    document.getElementById('restart-btn').onclick = () => {{ idx = 0; score = 0; renderQuestion(); }};
    return;
  }}
  answered = false;
  const q = QUESTIONS[idx];
  prog.textContent = `Вопрос ${{idx + 1}} из ${{QUESTIONS.length}} • Верно: ${{score}}`;
  box.innerHTML = `<h2 style="font-size:18px;margin-top:0;">${{escapeHtml(q.question)}}</h2>
    <div id="opts"></div>
    <div id="feedback"></div>`;
  const optsEl = document.getElementById('opts');
  q.options.forEach((opt, i) => {{
    const btn = document.createElement('button');
    btn.className = 'option-btn';
    btn.textContent = opt;
    btn.onclick = () => pickOption(i);
    optsEl.appendChild(btn);
  }});
}}

function pickOption(choice) {{
  if (answered) return;
  answered = true;
  const q = QUESTIONS[idx];
  const btns = document.querySelectorAll('.option-btn');
  btns.forEach((b, i) => {{
    if (i === q.correct) b.classList.add('good');
    else if (i === choice) b.classList.add('bad');
    b.disabled = true;
  }});
  if (choice === q.correct) score++;
  const fb = document.getElementById('feedback');
  const exp = q.explanation ? `<div class="explain">${{escapeHtml(q.explanation)}}</div>` : '';
  fb.innerHTML = `${{exp}}<div style="margin-top:14px;"><button class="primary" id="next-btn">${{idx + 1 < QUESTIONS.length ? 'Следующий вопрос' : 'Показать итог'}}</button></div>`;
  document.getElementById('next-btn').onclick = () => {{ idx++; renderQuestion(); }};
}}

function escapeHtml(s) {{
  return String(s).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
}}
renderQuestion();
"""
        return _wrap_csp_html(f"Викторина: {title}", "Интерактивный локальный тест", body, js, css)

    def _build_flashcards_html(self, title: str, cards: List[Dict[str, str]]) -> str:
        body = """
<div id="fc-status" class="subtitle"></div>
<div id="fc-card" class="flashcard" tabindex="0" title="Нажмите, чтобы перевернуть карточку"></div>
<div class="row" style="margin-top:16px;">
  <button id="btn-flip" class="primary">Перевернуть</button>
  <button id="btn-know" class="good">Знаю</button>
  <button id="btn-repeat" class="bad">Повторить</button>
  <button id="btn-shuffle">Перемешать</button>
</div>
"""
        css = """
.flashcard {
  min-height: 170px;
  background: #0d1117;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 28px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  text-align: center;
  font-size: 20px;
  cursor: pointer;
  user-select: none;
}
.flashcard .side-label { font-size: 11px; color: var(--muted); text-transform: uppercase; margin-bottom: 10px; letter-spacing: 0.08em; }
"""
        js = f"""
let CARDS = {json.dumps(cards, ensure_ascii=False)};
let pos = 0, flipped = false, known = 0;

function draw() {{
  const card = CARDS[pos];
  document.getElementById('fc-status').textContent = `Карточка ${{pos + 1}} из ${{CARDS.length}} • Изучено: ${{known}}`;
  const el = document.getElementById('fc-card');
  const label = flipped ? 'Ответ' : 'Вопрос / Термин';
  const text = flipped ? card.back : card.front;
  el.innerHTML = `<div class="side-label">${{label}}</div><div>${{escapeHtml(text)}}</div>`;
}}

function flip() {{ flipped = !flipped; draw(); }}
function nextCard(isKnown) {{
  if (isKnown) known++;
  flipped = false;
  pos = (pos + 1) % CARDS.length;
  draw();
}}
function shuffleCards() {{
  for (let i = CARDS.length - 1; i > 0; i--) {{
    const j = Math.floor(Math.random() * (i + 1));
    [CARDS[i], CARDS[j]] = [CARDS[j], CARDS[i]];
  }}
  pos = 0; flipped = false; draw();
}}
function escapeHtml(s) {{
  return String(s).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
}}
document.getElementById('fc-card').onclick = flip;
document.getElementById('btn-flip').onclick = flip;
document.getElementById('btn-know').onclick = () => nextCard(true);
document.getElementById('btn-repeat').onclick = () => nextCard(false);
document.getElementById('btn-shuffle').onclick = shuffleCards;
draw();
"""
        return _wrap_csp_html(f"Флэш-карточки: {title}", "Кликните по карточке для переворота", body, js, css)

    def _build_mini_app_html(self, title: str, task: str, metadata: Dict[str, Any]) -> str:
        custom_body = metadata.get("html_body")
        custom_js = metadata.get("script_js", "")
        if isinstance(custom_body, str) and custom_body.strip():
            return _wrap_csp_html(title, "Автономное веб-приложение Акакия", custom_body, str(custom_js or ""))

        low = f"{title} {task}".lower()
        if any(w in low for w in ("помодоро", "pomodoro", "таймер", "timer")):
            body = """
<div id="timer-mode" class="subtitle">Фокус-сессия (25:00)</div>
<div id="timer-display" style="font-size:56px;font-weight:700;font-family:monospace;margin:12px 0;">25:00</div>
<div class="row">
  <button id="t-start" class="primary">Старт / Пауза</button>
  <button id="t-work">Фокус 25м</button>
  <button id="t-break">Перерыв 5м</button>
  <button id="t-reset">Сброс</button>
</div>
"""
            js = """
let totalSec = 25 * 60, leftSec = totalSec, running = false, iv = null;
function fmt(s) {
  const m = String(Math.floor(s / 60)).padStart(2, '0');
  const sec = String(s % 60).padStart(2, '0');
  return `${m}:${sec}`;
}
function render() { document.getElementById('timer-display').textContent = fmt(leftSec); }
function setMode(mins, label) {
  clearInterval(iv); running = false;
  totalSec = mins * 60; leftSec = totalSec;
  document.getElementById('timer-mode').textContent = label;
  render();
}
document.getElementById('t-start').onclick = () => {
  if (running) { clearInterval(iv); running = false; return; }
  running = true;
  iv = setInterval(() => {
    if (leftSec > 0) { leftSec--; render(); }
    else { clearInterval(iv); running = false; document.getElementById('timer-mode').textContent = 'Время вышло!'; }
  }, 1000);
};
document.getElementById('t-work').onclick = () => setMode(25, 'Фокус-сессия (25:00)');
document.getElementById('t-break').onclick = () => setMode(5, 'Короткий перерыв (05:00)');
document.getElementById('t-reset').onclick = () => { clearInterval(iv); running = false; leftSec = totalSec; render(); };
render();
"""
            return _wrap_csp_html(f"Pomodoro: {title}", "Автономный таймер фокусировки", body, js)

        if any(w in low for w in ("калькулятор", "calc")):
            body = """
<input id="calc-in" type="text" placeholder="Например: (125 * 4) / 2" style="width:100%;padding:12px;font-size:18px;border-radius:8px;border:1px solid var(--border);background:#0d1117;color:var(--text);margin-bottom:12px;">
<div class="row">
  <button id="calc-go" class="primary">Вычислить</button>
  <button id="calc-clr">Очистить</button>
</div>
<div id="calc-out" style="margin-top:14px;font-size:20px;font-weight:600;color:var(--green);"></div>
"""
            js = """
document.getElementById('calc-go').onclick = () => {
  const raw = document.getElementById('calc-in').value.trim();
  if (!/^[0-9+\\-*/().\\s]+$/.test(raw)) {
    document.getElementById('calc-out').textContent = 'Допустимы только числа и операторы + - * / ( )';
    return;
  }
  try {
    const val = Function(`"use strict"; return (${raw});`)();
    document.getElementById('calc-out').textContent = `= ${val}`;
  } catch (e) {
    document.getElementById('calc-out').textContent = 'Ошибка в выражении';
  }
};
document.getElementById('calc-clr').onclick = () => {
  document.getElementById('calc-in').value = '';
  document.getElementById('calc-out').textContent = '';
};
"""
            return _wrap_csp_html(f"Калькулятор: {title}", "Безопасный автономный расчёт", body, js)

        # Универсальная интерактивная канбан/заметочная доска для мини-приложений
        body = """
<div class="row" style="margin-bottom:16px;">
  <input id="item-in" type="text" placeholder="Добавить элемент или задачу..." style="flex:1;padding:10px;border-radius:8px;border:1px solid var(--border);background:#0d1117;color:var(--text);">
  <button id="item-add" class="primary">Добавить</button>
</div>
<ul id="item-list" style="list-style:none;padding:0;margin:0;"></ul>
"""
        js = """
const items = [{text: 'Изучить интерактивный артефакт', done: false}];
function renderList() {
  const ul = document.getElementById('item-list');
  ul.innerHTML = '';
  items.forEach((it, i) => {
    const li = document.createElement('li');
    li.style = 'display:flex;justify-content:space-between;align-items:center;padding:10px 12px;border:1px solid var(--border);border-radius:8px;margin-bottom:8px;background:#0d1117;';
    const span = document.createElement('span');
    span.textContent = it.text;
    if (it.done) span.style.textDecoration = 'line-through';
    span.style.cursor = 'pointer';
    span.onclick = () => { items[i].done = !items[i].done; renderList(); };
    const del = document.createElement('button');
    del.textContent = 'Удалить';
    del.onclick = () => { items.splice(i, 1); renderList(); };
    li.appendChild(span); li.appendChild(del); ul.appendChild(li);
  });
}
document.getElementById('item-add').onclick = () => {
  const v = document.getElementById('item-in').value.trim();
  if (!v) return;
  items.push({text: v, done: false});
  document.getElementById('item-in').value = '';
  renderList();
};
renderList();
"""
        return _wrap_csp_html(title or "Мини-приложение", "Автономный одностраничный HTML-инструмент", body, js)

    def run(self, context: AgentContext) -> AgentResult:
        if not self.validate_context(context):
            return AgentResult(success=False, message="Некорректный контекст для WebArtifactAgent.", error="Invalid AgentContext")

        task = str(context.task or "").strip()
        meta = dict(context.metadata or {})
        kind = self.detect_kind(task, meta)
        title = str(meta.get("title") or task or "Веб-артефакт").strip()

        if kind == "quiz":
            questions = self._pick_quiz_questions(title, meta)
            html_doc = self._build_quiz_html(title, questions)
        elif kind == "flashcards":
            cards = self._pick_flashcards(title, meta)
            html_doc = self._build_flashcards_html(title, cards)
        else:
            html_doc = self._build_mini_app_html(title, task, meta)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        slug = _slugify(title, fallback=kind)
        filename = f"{slug}_{uuid.uuid4().hex[:8]}.html"
        out_path = self.output_dir / filename
        out_path.write_text(html_doc, encoding="utf-8")

        artifact = Artifact(
            name=filename,
            type=ArtifactType.FILE,
            path=str(out_path),
            metadata={"artifact_kind": kind, "csp_isolated": True, "title": title},
        )
        kind_ru = {"quiz": "викторина", "flashcards": "флэш-карточки", "app": "HTML мини-приложение"}.get(kind, kind)
        return AgentResult(
            success=True,
            message=f"Создан интерактивный веб-артефакт ({kind_ru}) с CSP-изоляцией: {out_path}",
            created_files=[str(out_path)],
            artifacts=[artifact],
            data={"file_path": str(out_path), "kind": kind, "title": title, "csp_isolated": True},
        )
