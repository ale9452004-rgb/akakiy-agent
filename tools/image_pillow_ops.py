"""
Модуль мгновенной локальной обработки изображений на базе Pillow (Pillow Fast-Path).

Обеспечивает детерминированные геометрические и цветовые операции без запуска
ComfyUI и без выгрузки LLM из VRAM:
- поворот (налево, направо, 180°, произвольный угол);
- отражение (по горизонтали, по вертикали);
- кадрирование (в квадрат, в круг с прозрачностью);
- цветовые фильтры (ч/б, сепия, яркость, контраст, резкость, размытие);
- добавление текстовой подписи;
- очистка EXIF-метаданных;
- конвертация форматов (PNG, JPG, WEBP, BMP, PDF);
- сборка коллажа из 2–9 изображений.
"""

from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFilter,
    ImageFont,
    ImageOps,
)

PILLOW_SUPPORTED_OPS = {
    "rotate_left",
    "rotate_right",
    "rotate_180",
    "rotate",
    "flip_horizontal",
    "flip_vertical",
    "crop_square",
    "crop_circle",
    "grayscale",
    "sepia",
    "blur",
    "sharpen",
    "brighter",
    "darker",
    "contrast",
    "caption",
    "strip_exif",
    "convert_format",
    "resize",
    "collage",
}

PILLOW_FORMAT_MAP = {
    "png": ("PNG", ".png"),
    "jpg": ("JPEG", ".jpg"),
    "jpeg": ("JPEG", ".jpg"),
    "webp": ("WEBP", ".webp"),
    "bmp": ("BMP", ".bmp"),
    "pdf": ("PDF", ".pdf"),
}

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
)

# Семантические маркеры, при наличии которых правку нельзя сводить к фильтру Pillow
_SEMANTIC_OVERRIDE_RE = re.compile(
    r"\b(?:кот\w*|собак\w*|машин\w*|человек\w*|люд\w*|фон\w*|неб\w*|море|лес\w*|замок|"
    r"глаз\w*|волос\w*|шерст\w*|одежд\w*|плать\w*|куртк\w*|рук\w*|лиц\w*|поз[ауеы]|"
    r"стил[ьею]|аниме|акварел\w*|киберпанк|закат\w*|туман\w*|дожд\w*|снег\w*|"
    r"рыж\w*|красн\w*|син[иея]\w*|зелен\w*|зелён\w*|желт\w*|жёлт\w*|фиолетов\w*|розов\w*|золотист\w*)\b",
    re.IGNORECASE,
)


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Подбирает системный шрифт Windows с поддержкой кириллицы или fallback."""
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=max(12, int(size)))
            except OSError:
                continue
    return ImageFont.load_default()


def _flatten_rgba_to_rgb(img: Image.Image, bg_color: Tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    """Преобразует изображение с альфа-каналом в RGB на сплошном фоне."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, bg_color)
        canvas.paste(rgba, mask=rgba.split()[3])
        return canvas
    return img.convert("RGB") if img.mode != "RGB" else img


def _apply_sepia(img: Image.Image) -> Image.Image:
    """Накладывает тёплый эффект сепии с сохранением альфа-канала."""
    has_alpha = "A" in img.getbands()
    alpha = img.getchannel("A") if has_alpha else None
    gray = ImageOps.grayscale(img)
    sepia_rgb = ImageOps.colorize(gray, black="#2b1d0e", white="#f5e1c0").convert("RGB")
    if alpha is not None:
        sepia_rgba = sepia_rgb.convert("RGBA")
        sepia_rgba.putalpha(alpha)
        return sepia_rgba
    return sepia_rgb


def _apply_crop_square(img: Image.Image) -> Image.Image:
    """Обрезает изображение по центру в квадрат."""
    side = min(img.width, img.height)
    left = (img.width - side) // 2
    top = (img.height - side) // 2
    return img.crop((left, top, left + side, top + side))


def _apply_crop_circle(img: Image.Image) -> Image.Image:
    """Обрезает изображение в круг на прозрачном фоне (RGBA)."""
    sq = _apply_crop_square(img).convert("RGBA")
    side = sq.width
    mask = Image.new("L", (side, side), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, side - 1, side - 1), fill=255)
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    out.paste(sq, (0, 0), mask=mask)
    return out


def _apply_caption(img: Image.Image, text: str) -> Image.Image:
    """Добавляет читаемую подпись в нижней части изображения."""
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("Не указан текст подписи (caption).")

    base = img.convert("RGBA")
    w, h = base.size
    font_size = max(20, min(64, int(min(w, h) * 0.05)))
    font = _load_font(font_size)

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    max_text_width = int(w * 0.88)
    words = clean_text.split()
    lines: List[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_text_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)

    line_heights = []
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        line_heights.append(max(font_size, bbox[3] - bbox[1]))

    line_gap = max(6, int(font_size * 0.25))
    pad_y = max(14, int(font_size * 0.55))
    total_text_h = sum(line_heights) + line_gap * max(0, len(lines) - 1)
    bar_h = min(h, total_text_h + pad_y * 2)
    bar_top = h - bar_h

    draw.rectangle((0, bar_top, w, h), fill=(10, 14, 22, 195))

    y = bar_top + (bar_h - total_text_h) // 2
    for idx, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        x = max(12, (w - tw) // 2)
        draw.text((x, y), line, font=font, fill=(255, 255, 255, 255))
        y += line_heights[idx] + line_gap

    combined = Image.alpha_composite(base, overlay)
    return combined if "A" in img.getbands() else combined.convert("RGB")


def _build_collage(image_paths: Sequence[str], cell_size: int = 600, gap: int = 16) -> Image.Image:
    """Собирает сетку-коллаж из 2–9 изображений."""
    valid_paths = [Path(p) for p in image_paths if p and Path(p).is_file()]
    if len(valid_paths) < 2:
        raise ValueError("Для создания коллажа требуется минимум 2 существующих изображения.")
    if len(valid_paths) > 9:
        valid_paths = valid_paths[:9]

    count = len(valid_paths)
    cols = 2 if count <= 4 else 3
    rows = math.ceil(count / cols)

    canvas_w = cols * cell_size + (cols + 1) * gap
    canvas_h = rows * cell_size + (rows + 1) * gap
    canvas = Image.new("RGB", (canvas_w, canvas_h), (18, 22, 30))

    for idx, p in enumerate(valid_paths):
        with Image.open(p) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
            rgb = _flatten_rgba_to_rgb(im, (18, 22, 30))
            fitted = ImageOps.fit(rgb, (cell_size, cell_size), method=Image.Resampling.LANCZOS)
        r = idx // cols
        c = idx % cols
        x = gap + c * (cell_size + gap)
        y = gap + r * (cell_size + gap)
        canvas.paste(fitted, (x, y))

    return canvas


def detect_pillow_operation(instruction: str) -> Optional[Dict[str, Any]]:
    """
    Распознаёт однозначные детерминированные операции Pillow в инструкции пользователя.
    Возвращает словарь {"op": str, "params": dict, "description": str} или None,
    если инструкция требует нейросетевого редактирования (ComfyUI SDXL).
    """
    raw = str(instruction or "").strip()
    if not raw:
        return None
    low = raw.lower()

    # Защита от захвата сложных семантических правок
    # (но разрешаем геометрию и форматы даже если рядом слово "фото"/"картинка")
    has_semantic_target = bool(_SEMANTIC_OVERRIDE_RE.search(low))

    # 1. Подпись текста на картинке
    m_cap = re.search(
        r"(?:добавь|напиши|нанеси|вставь|сделай)\s+(?:на\s+(?:картинк\w*|фото\w*|изображен\w*)\s+)?подпись(?:\s*[:\-]\s*|\s+)(.+)$",
        raw,
        re.IGNORECASE,
    )
    if m_cap:
        cap_text = m_cap.group(1).strip().strip("\"'«»“”")
        if cap_text:
            return {
                "op": "caption",
                "params": {"text": cap_text},
                "description": f"добавление подписи «{cap_text}»",
            }

    # 2. Очистка EXIF
    if re.search(r"\b(?:удали|очисти|убери|сотри)\s+(?:метаданные|exif)\b", low):
        return {"op": "strip_exif", "params": {}, "description": "удаление EXIF-метаданных"}

    # 3. Конвертация формата
    m_conv = re.search(
        r"\b(?:конвертируй|переведи|сохрани|экспортируй|преобразуй)\b.*?\b(?:в|как)\s+(png|jpe?g|webp|bmp|pdf)\b",
        low,
    )
    if m_conv:
        fmt = m_conv.group(1).lower()
        return {
            "op": "convert_format",
            "params": {"format": fmt},
            "description": f"конвертация в {fmt.upper()}",
        }

    # 4. Изменение размера WxH
    m_resize = re.search(
        r"\b(?:измени\s+размер|масштабируй|сделай\s+размер|уменьши\s+до|увеличь\s+до|resize)\b.*?(\d{2,4})\s*[xхXХ*×]\s*(\d{2,4})\b",
        low,
    )
    if m_resize:
        rw, rh = int(m_resize.group(1)), int(m_resize.group(2))
        if 32 <= rw <= 4096 and 32 <= rh <= 4096:
            return {
                "op": "resize",
                "params": {"width": rw, "height": rh},
                "description": f"изменение размера на {rw}x{rh}",
            }

    # 5. Повороты и отражения
    m_angle = re.search(
        r"\b(?:поверни|разверни|rotate)\b.*?(\-?\d{1,3})\s*(?:градус\w*|°|deg)?\b",
        low,
    )
    if m_angle and not has_semantic_target:
        angle = int(m_angle.group(1)) % 360
        if angle == 180:
            return {"op": "rotate_180", "params": {}, "description": "поворот на 180°"}
        return {
            "op": "rotate",
            "params": {"angle": angle},
            "description": f"поворот на {angle}°",
        }

    if re.search(r"\b(?:поверни|разверни|rotate)\b.*?\b(?:налево|влево|против\s+часовой|left)\b", low) and not has_semantic_target:
        return {"op": "rotate_left", "params": {}, "description": "поворот налево (90°)"}
    if re.search(r"\b(?:поверни|разверни|rotate)\b.*?\b(?:направо|вправо|по\s+часовой|right)\b", low) and not has_semantic_target:
        return {"op": "rotate_right", "params": {}, "description": "поворот направо (90°)"}
    if re.search(r"\b(?:переверни|разверни)\b.*?\b(?:вверх\s+ногами|на\s*180)\b", low) and not has_semantic_target:
        return {"op": "rotate_180", "params": {}, "description": "поворот на 180°"}

    if re.search(r"\b(?:отрази|отзеркаль|зеркально)\b.*?\b(?:вертикал\w*|вверх\s+вниз)\b", low) and not has_semantic_target:
        return {"op": "flip_vertical", "params": {}, "description": "отражение по вертикали"}
    if re.search(r"\b(?:отрази|отзеркаль|зеркально|mirror|flip)\b", low) and not has_semantic_target:
        return {"op": "flip_horizontal", "params": {}, "description": "отражение по горизонтали"}

    # 6. Кадрирование в квадрат / круг
    if re.search(r"\b(?:обрежь|кадрируй|вырежи|сделай)\b.*?\b(?:в\s+круг|круглой|круглым|circle)\b", low) and not has_semantic_target:
        return {"op": "crop_circle", "params": {}, "description": "обрезка в круг"}
    if re.search(r"\b(?:обрежь|кадрируй|сделай)\b.*?\b(?:в\s+квадрат|квадратной|квадратным|square)\b", low) and not has_semantic_target:
        return {"op": "crop_square", "params": {}, "description": "обрезка в квадрат"}

    # 7. Цветовые фильтры (строго при отсутствии семантических объектов/фона/стилей)
    if not has_semantic_target:
        if re.search(r"\b(?:ч[её]рно[\s-]*бел\w*|ч/б|grayscale|монохром\w*|обесцветь)\b", low):
            return {"op": "grayscale", "params": {}, "description": "чёрно-белый фильтр"}
        if re.search(r"\b(?:сепи[июя]|sepia)\b", low):
            return {"op": "sepia", "params": {}, "description": "фильтр сепия"}
        if re.search(r"\b(?:размой|размытие|блюр|blur)\b", low):
            return {"op": "blur", "params": {}, "description": "размытие"}
        if re.search(r"\b(?:резкост\w*|чёткост\w*|четкост\w*|sharpen)\b", low):
            return {"op": "sharpen", "params": {}, "description": "повышение резкости"}
        if re.search(r"\b(?:сделай\s+ярче|осветли|повысь\s+яркость|прибавь\s+яркости|brighter)\b", low):
            return {"op": "brighter", "params": {}, "description": "увеличение яркости"}
        if re.search(r"\b(?:сделай\s+темнее|затемни|уменьши\s+яркость|убавь\s+яркости|darker)\b", low):
            return {"op": "darker", "params": {}, "description": "уменьшение яркости"}
        if re.search(r"\b(?:повысь\s+контраст\w*|добавь\s+контраст\w*|контрастнее|contrast)\b", low):
            return {"op": "contrast", "params": {}, "description": "повышение контраста"}

    return None


def apply_pillow_edit(
    source_image_path: str | Path,
    op: str,
    output_path: str | Path,
    params: Optional[Dict[str, Any]] = None,
) -> Path:
    """
    Применяет детерминированную операцию Pillow к изображению и сохраняет результат.
    EXIF-теги исходного изображения не переносятся (безопасность приватности).
    """
    op_name = str(op or "").strip().lower()
    if op_name not in PILLOW_SUPPORTED_OPS:
        raise ValueError(f"Неподдерживаемая операция Pillow: {op_name}")

    opts = dict(params or {})
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if op_name == "collage":
        paths = opts.get("image_paths") or []
        result_img = _build_collage(paths)
        result_img.save(out_path, format="PNG")
        return out_path

    src_path = Path(source_image_path)
    if not src_path.is_file():
        raise FileNotFoundError(f"Исходное изображение не найдено: {src_path}")

    with Image.open(src_path) as raw_im:
        img = ImageOps.exif_transpose(raw_im)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")

        if op_name == "rotate_left":
            out_img = img.rotate(90, expand=True)
        elif op_name == "rotate_right":
            out_img = img.rotate(-90, expand=True)
        elif op_name == "rotate_180":
            out_img = img.rotate(180, expand=True)
        elif op_name == "rotate":
            angle = float(opts.get("angle", 90))
            out_img = img.rotate(-angle, expand=True)
        elif op_name == "flip_horizontal":
            out_img = ImageOps.mirror(img)
        elif op_name == "flip_vertical":
            out_img = ImageOps.flip(img)
        elif op_name == "crop_square":
            out_img = _apply_crop_square(img)
        elif op_name == "crop_circle":
            out_img = _apply_crop_circle(img)
        elif op_name == "grayscale":
            has_alpha = "A" in img.getbands()
            alpha = img.getchannel("A") if has_alpha else None
            gray = ImageOps.grayscale(img).convert("RGB")
            if alpha is not None:
                out_img = gray.convert("RGBA")
                out_img.putalpha(alpha)
            else:
                out_img = gray
        elif op_name == "sepia":
            out_img = _apply_sepia(img)
        elif op_name == "blur":
            radius = float(opts.get("radius", 3.0))
            out_img = img.filter(ImageFilter.GaussianBlur(radius=max(0.5, min(20.0, radius))))
        elif op_name == "sharpen":
            out_img = ImageEnhance.Sharpness(img).enhance(float(opts.get("factor", 1.8)))
        elif op_name == "brighter":
            out_img = ImageEnhance.Brightness(img).enhance(float(opts.get("factor", 1.25)))
        elif op_name == "darker":
            out_img = ImageEnhance.Brightness(img).enhance(float(opts.get("factor", 0.78)))
        elif op_name == "contrast":
            out_img = ImageEnhance.Contrast(img).enhance(float(opts.get("factor", 1.30)))
        elif op_name == "caption":
            out_img = _apply_caption(img, str(opts.get("text", "")))
        elif op_name == "strip_exif":
            out_img = img.copy()
        elif op_name == "resize":
            tw = max(32, min(4096, int(opts.get("width", img.width))))
            th = max(32, min(4096, int(opts.get("height", img.height))))
            out_img = img.resize((tw, th), resample=Image.Resampling.LANCZOS)
        elif op_name == "convert_format":
            fmt_key = str(opts.get("format", "png")).strip().lower().lstrip(".")
            if fmt_key not in PILLOW_FORMAT_MAP:
                raise ValueError(f"Неподдерживаемый целевой формат: {fmt_key}")
            pil_fmt, ext = PILLOW_FORMAT_MAP[fmt_key]
            if out_path.suffix.lower() != ext:
                out_path = out_path.with_suffix(ext)
            save_img = _flatten_rgba_to_rgb(img) if pil_fmt in ("JPEG", "BMP", "PDF") else img
            save_img.save(out_path, format=pil_fmt)
            return out_path
        else:
            out_img = img

        # Сохранение без переноса EXIF
        target_ext = out_path.suffix.lower()
        if target_ext in (".jpg", ".jpeg"):
            _flatten_rgba_to_rgb(out_img).save(out_path, format="JPEG", quality=92)
        elif target_ext == ".webp":
            out_img.save(out_path, format="WEBP", quality=92)
        else:
            out_img.save(out_path, format="PNG")

    return out_path
