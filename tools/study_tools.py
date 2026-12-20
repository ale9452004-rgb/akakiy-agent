"""
Математический, инженерный и учебный модуль Акакия (Study & Math Tools).

Обеспечивает полностью локальное и безопасное выполнение без внешних API:
- calculate_math: точные вычисления (включая проценты) и решение уравнений на SymPy;
- plot_functions: построение PNG-графиков до 5 функций на базе NumPy + Pillow + AST;
- convert_units: точная конвертация физических величин и температур;
- create_calendar_event: генерация событий календаря в формате iCalendar (.ics).
"""

from __future__ import annotations

import ast
from datetime import datetime, timedelta
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple, Union
import uuid

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

from config import PROJECT_PATH
from tools.datetime_utils import parse_reminder_time

PLOTS_DIR = PROJECT_PATH / "data" / "generated" / "plots"
CALENDAR_DIR = PROJECT_PATH / "data" / "generated" / "calendar"

MAX_EXPR_LENGTH = 300
MAX_FORMULAS = 5
MAX_AST_NODES = 80
MAX_PLOT_RANGE = 10_000
PLOT_POINTS = 1500
PLOT_SIZE = (1200, 800)
PLOT_MARGIN = 70
GRID_LINES = 10
PLOT_COLORS = ("#d1462f", "#2468b4", "#2d8a4e", "#8a4fbf", "#c27a12")

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
)

_SYMPY_TRANSFORMATIONS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)

_ALLOWED_SYMPY_LOCALS = {
    "x": sp.Symbol("x"),
    "y": sp.Symbol("y"),
    "z": sp.Symbol("z"),
    "pi": sp.pi,
    "e": sp.E,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "tg": sp.tan,
    "asin": sp.asin,
    "acos": sp.acos,
    "atan": sp.atan,
    "arctg": sp.atan,
    "sqrt": sp.sqrt,
    "abs": sp.Abs,
    "exp": sp.exp,
    "ln": sp.log,
    "log": lambda v: sp.log(v, 10),
    "lg": lambda v: sp.log(v, 10),
    "log10": lambda v: sp.log(v, 10),
    "log2": lambda v: sp.log(v, 2),
}

_NP_FUNCTIONS = {
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "tg": np.tan,
    "asin": np.arcsin,
    "arcsin": np.arcsin,
    "acos": np.arccos,
    "arccos": np.arccos,
    "atan": np.arctan,
    "arctg": np.arctan,
    "sqrt": np.sqrt,
    "abs": np.abs,
    "exp": np.exp,
    "ln": np.log,
    "log": np.log10,
    "lg": np.log10,
    "log10": np.log10,
    "log2": np.log2,
}
_NP_CONSTANTS = {"pi": np.pi, "e": np.e}
_NP_OPERATORS = {
    ast.Add: np.add,
    ast.Sub: np.subtract,
    ast.Mult: np.multiply,
    ast.Div: np.divide,
    ast.Pow: np.power,
}

UNITS: Dict[str, Dict[str, float]] = {
    "длина": {
        "мм": 0.001, "см": 0.01, "дм": 0.1, "м": 1.0, "км": 1000.0,
        "дюйм": 0.0254, "фут": 0.3048, "ярд": 0.9144, "миля": 1609.344,
    },
    "масса": {
        "мг": 1e-6, "г": 0.001, "кг": 1.0, "ц": 100.0, "т": 1000.0,
        "унция": 0.028349523125, "фунт": 0.45359237,
    },
    "время": {
        "мс": 0.001, "с": 1.0, "мин": 60.0, "ч": 3600.0,
        "сутки": 86400.0, "неделя": 604800.0,
    },
    "площадь": {
        "см2": 1e-4, "м2": 1.0, "сотка": 100.0, "га": 10_000.0, "км2": 1e6,
    },
    "объём": {"мл": 0.001, "л": 1.0, "м3": 1000.0},
    "скорость": {
        "м/с": 1.0, "км/ч": 1.0 / 3.6, "миль/ч": 0.44704, "узел": 1852.0 / 3600.0,
    },
    "данные": {
        "байт": 1.0, "КБ": 1024.0, "МБ": 1024.0 ** 2, "ГБ": 1024.0 ** 3, "ТБ": 1024.0 ** 4,
    },
    "энергия": {
        "Дж": 1.0, "кДж": 1000.0, "кал": 4.184, "ккал": 4184.0, "кВт·ч": 3.6e6,
    },
}

UNIT_ALIASES: Dict[str, str] = {
    "mm": "мм", "миллиметр": "мм", "миллиметров": "мм", "миллиметра": "мм",
    "cm": "см", "сантиметр": "см", "сантиметров": "см", "сантиметра": "см",
    "m": "м", "метр": "м", "метров": "м", "метра": "м",
    "km": "км", "километр": "км", "километров": "км", "километра": "км",
    "inch": "дюйм", "дюймов": "дюйм", "дюйма": "дюйм",
    "ft": "фут", "футов": "фут", "фута": "фут",
    "миль": "миля", "мили": "миля",
    "mg": "мг", "g": "г", "грамм": "г", "граммов": "г", "грамма": "г",
    "kg": "кг", "килограмм": "кг", "килограммов": "кг", "килограмма": "кг",
    "тонн": "т", "тонна": "т", "тонны": "т",
    "sec": "с", "сек": "с", "секунд": "с", "секунда": "с", "секунды": "с",
    "min": "мин", "минут": "мин", "минута": "мин", "минуты": "мин",
    "h": "ч", "час": "ч", "часа": "ч", "часов": "ч",
    "дней": "сутки", "день": "сутки", "дня": "сутки", "суток": "сутки",
    "недель": "неделя", "недели": "неделя",
    "м/с": "м/с", "m/s": "м/с", "м/сек": "м/с",
    "км/ч": "км/ч", "km/h": "км/ч", "км/час": "км/ч",
    "mph": "миль/ч", "миль/час": "миль/ч",
    "l": "л", "литр": "л", "литров": "л", "литра": "л",
    "ml": "мл", "миллилитров": "мл",
    "b": "байт", "байтов": "байт", "byte": "байт", "bytes": "байт",
    "kb": "КБ", "кб": "КБ", "килобайт": "КБ",
    "mb": "МБ", "мб": "МБ", "мегабайт": "МБ",
    "gb": "ГБ", "гб": "ГБ", "гигабайт": "ГБ",
    "tb": "ТБ", "тб": "ТБ", "терабайт": "ТБ",
    "дж": "Дж", "кдж": "кДж", "кал": "кал", "ккал": "ккал", "квтч": "кВт·ч", "квт*ч": "кВт·ч",
    "c": "°C", "°c": "°C", "с": "°C", "°с": "°C", "цельсий": "°C", "цельсия": "°C",
    "f": "°F", "°f": "°F", "фаренгейт": "°F", "фаренгейта": "°F",
    "k": "K", "к": "K", "кельвин": "K", "кельвина": "K", "кельвинов": "K",
}
TEMPERATURES = ("°C", "°F", "K")
ABSOLUTE_ZERO = -273.15


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=max(12, int(size)))
            except OSError:
                continue
    return ImageFont.load_default()


def _normalize_formula_text(expr: str) -> str:
    text = expr.strip()
    for old, new in (
        ("−", "-"), ("—", "-"), ("–", "-"),
        ("×", "*"), ("·", "*"), ("÷", "/"),
        ("^", "**"), ("π", "pi"), ("²", "**2"), ("³", "**3"),
        (",", "."), ("х", "x"), ("Х", "x"),
    ):
        text = text.replace(old, new)
    return text


def _safe_sympy_parse(expr: str) -> sp.Expr:
    cleaned = _normalize_formula_text(expr)
    if not cleaned or len(cleaned) > MAX_EXPR_LENGTH:
        raise ValueError("Выражение пустое или слишком длинное.")
    if "__" in cleaned or any(bad in cleaned for bad in ("import", "lambda", "eval", "exec", "open")):
        raise ValueError("Недопустимые конструкции в математическом выражении.")
    return parse_expr(
        cleaned,
        local_dict=_ALLOWED_SYMPY_LOCALS,
        global_dict={
            "__builtins__": {},
            "Integer": sp.Integer,
            "Float": sp.Float,
            "Rational": sp.Rational,
            "Symbol": sp.Symbol,
        },
        transformations=_SYMPY_TRANSFORMATIONS,
        evaluate=True,
    )


def _format_sympy_number(val: sp.Expr) -> str:
    simplified = sp.simplify(val)
    if simplified.is_Integer:
        return str(int(simplified))
    try:
        fval = float(simplified.evalf())
        if math.isfinite(fval):
            if abs(fval - round(fval)) < 1e-12:
                return str(int(round(fval)))
            return f"{fval:.10g}"
    except (TypeError, ValueError):
        pass
    return str(simplified)


def calculate_math(expression: str) -> Dict[str, Any]:
    """
    Вычисляет математическое выражение, проценты или решает уравнение через SymPy.
    """
    raw = str(expression or "").strip()
    if not raw:
        return {"success": False, "error": "Не указано математическое выражение."}

    # Помощь с русским форматом процентов: "15% от 2400"
    m_pct = re.match(
        r"^\s*([+-]?\d+(?:[.,]\d+)?)\s*%\s*(?:от|of)\s*(.+)$",
        raw,
        re.IGNORECASE,
    )
    if m_pct:
        try:
            pct = float(m_pct.group(1).replace(",", "."))
            base_expr = _safe_sympy_parse(m_pct.group(2))
            res = sp.Rational(str(pct)) / 100 * base_expr
            formatted = _format_sympy_number(res)
            return {
                "success": True,
                "expression": raw,
                "result": formatted,
                "message": f"{raw} = {formatted}",
            }
        except Exception as exc:
            return {"success": False, "error": f"Не удалось вычислить проценты: {exc}"}

    # Заменяем "15%" на "(15/100)" внутри выражений
    prep = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", lambda m: f"({m.group(1).replace(',', '.')}/100)", raw)

    # Уравнение с '='
    if "=" in prep:
        parts = prep.split("=")
        if len(parts) != 2:
            return {"success": False, "error": "Ожидается ровно один знак '=' в уравнении."}
        try:
            lhs = _safe_sympy_parse(parts[0])
            rhs = _safe_sympy_parse(parts[1])
            eq = sp.Eq(lhs, rhs)
            syms = sorted(eq.free_symbols, key=lambda s: s.name)
            if not syms:
                truth = bool(sp.simplify(lhs - rhs) == 0)
                ans = "Верно" if truth else "Неверно"
                return {
                    "success": True,
                    "expression": raw,
                    "result": ans,
                    "message": f"{raw}: {ans}",
                }
            target_sym = syms[0]
            solutions = sp.solve(eq, target_sym)
            formatted_sols = [_format_sympy_number(s) for s in solutions]
            if not formatted_sols:
                ans_text = "Решений нет"
            elif len(formatted_sols) == 1:
                ans_text = f"{target_sym.name} = {formatted_sols[0]}"
            else:
                ans_text = f"{target_sym.name} ∈ {{{', '.join(formatted_sols)}}}"
            return {
                "success": True,
                "expression": raw,
                "solutions": formatted_sols,
                "result": ans_text,
                "message": f"Решение уравнения {raw}: {ans_text}",
            }
        except Exception as exc:
            return {"success": False, "error": f"Не удалось решить уравнение '{raw}': {exc}"}

    # Обычное арифметическое/символьное выражение
    try:
        parsed = _safe_sympy_parse(prep)
        if parsed.free_symbols:
            simplified = sp.simplify(parsed)
            formatted = str(simplified)
        else:
            formatted = _format_sympy_number(parsed)
        return {
            "success": True,
            "expression": raw,
            "result": formatted,
            "message": f"{raw} = {formatted}",
        }
    except Exception as exc:
        return {"success": False, "error": f"Не удалось вычислить '{raw}': {exc}"}


def _prepare_plot_formula(formula: str) -> str:
    text = re.sub(r"^\s*(?:y|f\s*\(\s*x\s*\))\s*=", "", formula.strip().lower())
    text = _normalize_formula_text(text)
    text = re.sub(r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*(?=[a-z(])", r"\1*", text)
    text = re.sub(r"\)\s*(?=[a-z0-9(])", ")*", text)
    return re.sub(r"\bx\s*(?=\()", "x*", text).strip()


def _eval_plot_ast(node: ast.AST, x: np.ndarray):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        if abs(node.value) <= 1e12:
            return float(node.value)
    elif isinstance(node, ast.Name):
        if node.id == "x":
            return x
        if node.id in _NP_CONSTANTS:
            return _NP_CONSTANTS[node.id]
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        val = _eval_plot_ast(node.operand, x)
        return -val if isinstance(node.op, ast.USub) else val
    elif isinstance(node, ast.BinOp) and type(node.op) in _NP_OPERATORS:
        return _NP_OPERATORS[type(node.op)](_eval_plot_ast(node.left, x), _eval_plot_ast(node.right, x))
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _NP_FUNCTIONS
        and len(node.args) == 1
        and not node.keywords
    ):
        return _NP_FUNCTIONS[node.func.id](_eval_plot_ast(node.args[0], x))
    raise ValueError("Неподдерживаемая конструкция в формуле графика. Разрешены x, числа, + - * / ^ и sin/cos/tan/sqrt/abs/exp/ln/log.")


def _calculate_plot_points(formula: str, x: np.ndarray) -> np.ndarray:
    if not formula.strip() or len(formula) > MAX_EXPR_LENGTH:
        raise ValueError("Формула пустая или слишком длинная.")
    tree = ast.parse(_prepare_plot_formula(formula), mode="eval").body
    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise ValueError("Формула слишком сложная для построения.")
    with np.errstate(all="ignore"):
        values = np.broadcast_to(np.asarray(_eval_plot_ast(tree, x), dtype=float), x.shape).copy()
    values[~np.isfinite(values)] = np.nan
    return values


def _choose_y_limits(values_list: List[np.ndarray]) -> Tuple[float, float]:
    known = np.concatenate([item[np.isfinite(item)] for item in values_list])
    if not len(known):
        raise ValueError("На указанном отрезке функция нигде не определена.")
    low, high = np.percentile(known, [2, 98])
    full_low, full_high = float(known.min()), float(known.max())
    if full_high - full_low <= (high - low) * 3:
        low, high = full_low, full_high
    space = (high - low) * 0.1 or max(1.0, abs(high) * 0.1)
    return float(low - space), float(high + space)


def _choose_grid_step(length: float) -> float:
    rough = max(1e-9, length / GRID_LINES)
    power = 10 ** np.floor(np.log10(rough))
    return float(next(power * size for size in (1, 2, 5, 10) if power * size >= rough))


def plot_functions(
    formulas: Union[List[str], str],
    start: float = -10.0,
    end: float = 10.0,
    output_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Строит PNG-график одной или нескольких функций y = f(x) и сохраняет файл в data/generated/plots/.
    """
    if isinstance(formulas, str):
        formula_list = [f.strip() for f in formulas.split(";") if f.strip()]
    elif isinstance(formulas, (list, tuple)):
        formula_list = [str(f).strip() for f in formulas if str(f).strip()]
    else:
        return {"success": False, "error": "Параметр formulas должен быть списком или строкой формул."}

    if not 1 <= len(formula_list) <= MAX_FORMULAS:
        return {"success": False, "error": f"Можно построить от 1 до {MAX_FORMULAS} функций за раз."}

    try:
        x_start = float(start)
        x_end = float(end)
    except (TypeError, ValueError):
        return {"success": False, "error": "Некорректные границы диапазона start/end."}

    if not (-MAX_PLOT_RANGE <= x_start < x_end <= MAX_PLOT_RANGE) or (x_end - x_start) < 1e-3:
        return {"success": False, "error": "Диапазон должен удовлетворять -10000 <= start < end <= 10000."}

    try:
        x = np.linspace(x_start, x_end, PLOT_POINTS)
        values_list = [_calculate_plot_points(f, x) for f in formula_list]
        y_low, y_high = _choose_y_limits(values_list)
    except Exception as exc:
        return {"success": False, "error": f"Ошибка расчёта графика: {exc}"}

    width, height = PLOT_SIZE
    image = Image.new("RGB", PLOT_SIZE, "white")
    draw = ImageDraw.Draw(image)
    small_font = _load_font(18)
    normal_font = _load_font(22)

    def to_x(val: float) -> float:
        return PLOT_MARGIN + (val - x_start) / (x_end - x_start) * (width - PLOT_MARGIN * 2)

    def to_y(val: float) -> float:
        return height - PLOT_MARGIN - (val - y_low) / (y_high - y_low) * (height - PLOT_MARGIN * 2)

    for limits, is_vert in (((x_start, x_end), True), ((y_low, y_high), False)):
        step = _choose_grid_step(limits[1] - limits[0])
        first = int(np.ceil(limits[0] / step))
        last = int(np.floor(limits[1] / step))
        for n in range(first, last + 1):
            val = n * step
            color, lw = ("#27343f", 3) if n == 0 else ("#dbe3ea", 1)
            label = f"{val:.6g}".replace(".", ",")
            if is_vert:
                px = to_x(val)
                draw.line((px, PLOT_MARGIN, px, height - PLOT_MARGIN), fill=color, width=lw)
                draw.text((px, height - PLOT_MARGIN + 8), label, font=small_font, fill="#4b5b68", anchor="ma")
            else:
                py = to_y(val)
                draw.line((PLOT_MARGIN, py, width - PLOT_MARGIN, py), fill=color, width=lw)
                draw.text((PLOT_MARGIN - 8, py), label, font=small_font, fill="#4b5b68", anchor="rm")

    layer = Image.new("RGBA", PLOT_SIZE)
    layer_draw = ImageDraw.Draw(layer)
    for item, color in zip(values_list, PLOT_COLORS):
        pts: List[Tuple[float, float]] = []
        for idx in range(len(x) + 1):
            is_end = idx == len(x) or np.isnan(item[idx])
            is_jump = not is_end and bool(pts) and abs(item[idx] - item[idx - 1]) > (y_high - y_low)
            if is_end or is_jump:
                if len(pts) > 1:
                    layer_draw.line(pts, fill=color, width=4, joint="curve")
                pts = []
            if not is_end:
                clipped = float(np.clip(item[idx], y_low - (y_high - y_low), y_high + (y_high - y_low)))
                pts.append((to_x(float(x[idx])), to_y(clipped)))

    box = (PLOT_MARGIN, PLOT_MARGIN, width - PLOT_MARGIN, height - PLOT_MARGIN)
    cropped = layer.crop(box)
    image.paste(cropped, box, cropped)

    legend_x = PLOT_MARGIN
    for formula, color in zip(formula_list, PLOT_COLORS):
        clean_f = re.sub(r"^\s*(?:y|f\s*\(\s*x\s*\))\s*=\s*", "", formula, flags=re.IGNORECASE)
        label = f"y = {clean_f}"
        draw.line((legend_x, 34, legend_x + 32, 34), fill=color, width=5)
        draw.text((legend_x + 42, 34), label, font=normal_font, fill="#27343f", anchor="lm")
        legend_x += 75 + int(draw.textlength(label, font=normal_font))

    out_dir = Path(output_dir) if output_dir else PLOTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"plot_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
    out_path = (out_dir / fname).resolve()
    image.save(out_path, format="PNG")

    return {
        "success": True,
        "formulas": formula_list,
        "range": [x_start, x_end],
        "created_files": [str(out_path)],
        "message": f"График построен и сохранён: {out_path.name}",
    }


def _resolve_unit(raw_unit: str) -> str:
    clean = str(raw_unit or "").strip()
    if not clean:
        return ""
    for group in UNITS.values():
        if clean in group:
            return clean
    if clean in TEMPERATURES:
        return clean
    low = clean.lower().replace(" ", "")
    if low in UNIT_ALIASES:
        return UNIT_ALIASES[low]
    for group in UNITS.values():
        for canonical in group:
            if canonical.lower() == low:
                return canonical
    return clean


def convert_units(value: Union[float, int, str], source: str, target: str) -> Dict[str, Any]:
    """
    Переводит физические величины, единицы данных, скорости и температуры.
    """
    try:
        num = float(str(value).strip().replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return {"success": False, "error": f"Не удалось распознать число '{value}'."}

    if not math.isfinite(num) or abs(num) > 1e15:
        return {"success": False, "error": "Число выходит за допустимые пределы."}

    src = _resolve_unit(source)
    dst = _resolve_unit(target)
    if not src or not dst:
        return {"success": False, "error": "Укажите исходную и целевую единицы измерения."}

    if src in TEMPERATURES and dst in TEMPERATURES:
        celsius = {"°C": num, "°F": (num - 32.0) * 5.0 / 9.0, "K": num + ABSOLUTE_ZERO}[src]
        if celsius < ABSOLUTE_ZERO - 1e-9:
            return {"success": False, "error": "Температура не может быть ниже абсолютного нуля (-273.15 °C)."}
        res = {"°C": celsius, "°F": celsius * 9.0 / 5.0 + 32.0, "K": celsius - ABSOLUTE_ZERO}[dst]
    else:
        group = next((u for u in UNITS.values() if src in u and dst in u), None)
        if group is None:
            return {"success": False, "error": f"Нельзя перевести '{source}' в '{target}'."}
        res = num * group[src] / group[dst]

    formatted_in = f"{num:.10g}"
    formatted_out = f"{res:.8g}"
    return {
        "success": True,
        "value": num,
        "source": src,
        "target": dst,
        "result": res,
        "message": f"{formatted_in} {src} = {formatted_out} {dst}",
    }


def _ics_escape(text: str) -> str:
    cleaned = re.sub(r"[\x00-\x09\x0b-\x1f]", " ", str(text or "").replace("\r\n", "\n"))
    return re.sub(r"([\\;,])", r"\\\1", cleaned[:300]).replace("\n", "\\n")


def _ics_fold(line: str) -> str:
    chunks: List[str] = []
    cur = ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 73:
            chunks.append(cur)
            cur = " "
        cur += ch
    return "\r\n".join([*chunks, cur])


def create_calendar_event(
    title: str,
    when: str,
    minutes: int = 60,
    place: str = "",
    output_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Создаёт событие календаря в стандарте iCalendar (.ics).
    """
    clean_title = str(title or "").strip()
    if not clean_title:
        return {"success": False, "error": "Не указано название события (title)."}

    try:
        dur_min = max(5, min(7 * 24 * 60, int(minutes)))
    except (TypeError, ValueError):
        dur_min = 60

    start_dt: Optional[datetime] = None
    when_str = str(when or "").strip()
    parsed_dt = parse_reminder_time(when_str)
    if isinstance(parsed_dt, datetime):
        start_dt = parsed_dt
    elif isinstance(parsed_dt, str) and parsed_dt:
        try:
            start_dt = datetime.fromisoformat(parsed_dt)
        except ValueError:
            start_dt = None
    if start_dt is None:
        for fmt in ("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M", "%d.%m.%Y"):
            try:
                start_dt = datetime.strptime(when_str, fmt)
                if fmt == "%d.%m.%Y":
                    start_dt = start_dt.replace(hour=9, minute=0)
                break
            except ValueError:
                continue

    if start_dt is None:
        return {
            "success": False,
            "error": f"Не удалось распознать дату и время '{when}'. Укажите, например, 'завтра в 18:30' или '25.12.2026 15:00'.",
        }

    end_dt = start_dt + timedelta(minutes=dur_min)
    uid = f"{uuid.uuid4().hex}@akakiy.local"
    now_stamp = datetime.now().strftime("%Y%m%dT%H%M%S")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Akakiy//Calendar//RU",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now_stamp}",
        f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}",
        f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}",
        f"SUMMARY:{_ics_escape(clean_title)}",
    ]
    if place and str(place).strip():
        lines.append(f"LOCATION:{_ics_escape(str(place).strip())}")
    lines.extend(["END:VEVENT", "END:VCALENDAR"])

    ics_body = "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"

    out_dir = Path(output_dir) if output_dir else CALENDAR_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"event_{start_dt.strftime('%Y%m%d_%H%M')}_{uuid.uuid4().hex[:6]}.ics"
    out_path = (out_dir / fname).resolve()
    out_path.write_text(ics_body, encoding="utf-8")

    return {
        "success": True,
        "title": clean_title,
        "start_at": start_dt.isoformat(timespec="minutes"),
        "duration_minutes": dur_min,
        "created_files": [str(out_path)],
        "message": f"Событие календаря «{clean_title}» ({start_dt:%d.%m.%Y %H:%M}) сохранено в {out_path.name}",
    }
