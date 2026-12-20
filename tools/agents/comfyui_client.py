"""
HTTP-клиент ComfyUI и утилиты валидации параметров / масок изображений.
"""

import logging
import math
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests

logger = logging.getLogger(__name__)


class ComfyUIClient:
    """
    Легковесный HTTP-клиент для взаимодействия с локальным ComfyUI Worker.
    """

    def __init__(self, base_url: str = "http://127.0.0.1:8188", timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def is_available(self) -> bool:
        """Проверяет доступность ComfyUI сервера."""
        try:
            resp = requests.get(f"{self.base_url}/system_stats", timeout=3)
            return resp.status_code == 200
        except Exception:
            return False

    def queue_prompt(self, workflow: Dict[str, Any], client_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Отправляет JSON workflow в очередь генерации ComfyUI (/prompt).
        Возвращает ответ сервера с prompt_id.
        """
        payload: Dict[str, Any] = {"prompt": workflow}
        if client_id:
            payload["client_id"] = client_id

        resp = requests.post(
            f"{self.base_url}/prompt",
            json=payload,
            timeout=10
        )
        if resp.status_code != 200:
            raise RuntimeError(
                f"ComfyUI вернул ошибку при постановке задачи: HTTP {resp.status_code} - {resp.text}"
            )
        return resp.json()

    def get_history(self, prompt_id: str) -> Optional[Dict[str, Any]]:
        """
        Получает статус и результаты выполнения задачи (/history/{prompt_id}).
        """
        resp = requests.get(
            f"{self.base_url}/history/{prompt_id}",
            timeout=5
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data.get(prompt_id)

    def view_image(self, filename: str, subfolder: str = "", folder_type: str = "output") -> bytes:
        """
        Скачивает сгенерированное изображение через эндпоинт /view.
        """
        params = {
            "filename": filename,
            "subfolder": subfolder,
            "type": folder_type
        }
        resp = requests.get(
            f"{self.base_url}/view",
            params=params,
            timeout=15
        )
        if resp.status_code != 200:
            raise RuntimeError(
                f"Не удалось загрузить изображение через /view: HTTP {resp.status_code}"
            )
        return resp.content

    def free_memory(self) -> bool:
        """
        Запрашивает освобождение VRAM в ComfyUI (/free).
        """
        try:
            resp = requests.post(
                f"{self.base_url}/free",
                json={"unload_models": True, "free_memory": True},
                timeout=5
            )
            return resp.status_code == 200
        except Exception:
            return False


RESOLUTION_PRESETS: Dict[str, Tuple[int, int]] = {
    "square": (1024, 1024),
    "квадрат": (1024, 1024),
    "квадратное": (1024, 1024),
    "квадратный": (1024, 1024),
    "1:1": (1024, 1024),
    "landscape": (1216, 832),
    "широкое": (1216, 832),
    "широкий": (1216, 832),
    "горизонтальное": (1216, 832),
    "горизонтальный": (1216, 832),
    "альбомное": (1216, 832),
    "пейзажное": (1216, 832),
    "16:9": (1344, 768),
    "portrait": (832, 1216),
    "вертикальное": (832, 1216),
    "вертикальный": (832, 1216),
    "портретное": (832, 1216),
    "портретный": (832, 1216),
    "9:16": (768, 1344),
}


def safe_validate_resolution(width: Any, height: Any) -> Tuple[int, int]:
    """
    Безопасно валидирует и нормализует разрешение для SDXL на 8 GB VRAM:
    - минимальный размер стороны: 512 px
    - максимальный размер стороны: 1536 px
    - масштабирует при превышении ~1.35 MP с сохранением соотношения сторон
    - округляет до ближайшего кратного 64 (требование VAE SDXL)
    """
    try:
        w = int(width)
        h = int(height)
    except (ValueError, TypeError):
        return 1024, 1024

    if w <= 0:
        w = 1024
    if h <= 0:
        h = 1024

    MAX_PIXELS = 1344 * 768  # ~1.03 MP
    total = w * h
    if total > 1_350_000:
        scale = (MAX_PIXELS / total) ** 0.5
        w = int(w * scale)
        h = int(h * scale)

    w = max(512, min(1536, round(w / 64) * 64))
    h = max(512, min(1536, round(h / 64) * 64))

    return w, h


def safe_validate_count(count: Any) -> int:
    """Безопасно валидирует количество изображений (1..4) для защиты от OOM и таймаутов."""
    try:
        c = int(count)
    except (ValueError, TypeError):
        c = 1
    return max(1, min(4, c))


def normalize_mask_bbox(
    raw_bbox: Any,
    img_width: Optional[int] = None,
    img_height: Optional[int] = None,
) -> Optional[Tuple[float, float, float, float]]:
    """
    Валидирует и нормализует прямоугольник маски в (left, top, right, bottom) в [0.0, 1.0].
    Поддерживает как нормализованные значения (0..1), так и пиксельные / 0..1000 координаты.
    """
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return None
    try:
        vals = [float(v) for v in raw_bbox]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(v) for v in vals):
        return None

    x1, y1, x2, y2 = vals
    max_v = max(abs(x1), abs(y1), abs(x2), abs(y2))
    if max_v > 1.5:
        if img_width and img_height and img_width > 0 and img_height > 0:
            x1 /= float(img_width)
            x2 /= float(img_width)
            y1 /= float(img_height)
            y2 /= float(img_height)
        elif max_v <= 1000.0:
            x1 /= 1000.0
            y1 /= 1000.0
            x2 /= 1000.0
            y2 /= 1000.0

    x1 = max(0.0, min(1.0, x1))
    y1 = max(0.0, min(1.0, y1))
    x2 = max(0.0, min(1.0, x2))
    y2 = max(0.0, min(1.0, y2))

    left, right = (x1, x2) if x1 <= x2 else (x2, x1)
    top, bottom = (y1, y2) if y1 <= y2 else (y2, y1)
    if (right - left) < 0.01 or (bottom - top) < 0.01:
        return None

    return (left, top, right, bottom)


def generate_feathered_mask_png(
    source_image_path: str,
    mask_bbox: Any,
    output_path: Path,
    fallback_width: int = 1024,
    fallback_height: int = 1024,
    feather: int = 16,
    invert: bool = False,
) -> Tuple[int, int]:
    """
    Создаёт PNG-маску с мягким размытием краёв (GaussianBlur).
    Если invert=False: белый (255) внутри bbox — область правки, чёрный (0) снаружи — сохраняется.
    Если invert=True: чёрный (0) внутри bbox — защищённый объект, белый (255) снаружи — область перерисовки (например, замена фона).
    """
    from PIL import Image, ImageDraw, ImageFilter

    img_w, img_h = int(fallback_width or 1024), int(fallback_height or 1024)
    try:
        with Image.open(source_image_path) as src_im:
            if src_im.size[0] > 0 and src_im.size[1] > 0:
                img_w, img_h = int(src_im.size[0]), int(src_im.size[1])
    except Exception as exc:
        logger.debug(f"generate_feathered_mask_png: не удалось прочитать размеры {source_image_path}: {exc}")

    norm = normalize_mask_bbox(mask_bbox, img_width=img_w, img_height=img_h)
    if norm is None:
        raise ValueError(
            "Некорректный формат mask_bbox: ожидается список из 4 чисел [x1, y1, x2, y2]."
        )

    x1, y1, x2, y2 = norm
    px1 = max(0, min(img_w - 1, int(round(x1 * img_w))))
    py1 = max(0, min(img_h - 1, int(round(y1 * img_h))))
    px2 = max(px1 + 1, min(img_w, int(round(x2 * img_w))))
    py2 = max(py1 + 1, min(img_h, int(round(y2 * img_h))))

    bg_color = 255 if invert else 0
    fg_color = 0 if invert else 255
    mask_img = Image.new("L", (img_w, img_h), bg_color)
    draw = ImageDraw.Draw(mask_img)
    draw.rectangle([px1, py1, px2, py2], fill=fg_color)

    try:
        blur_radius = max(0.0, min(128.0, float(feather)))
    except (TypeError, ValueError):
        blur_radius = 16.0
    if blur_radius > 0:
        mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    mask_img.convert("RGB").save(str(output_path), format="PNG")
    return img_w, img_h
