"""
Модуль специализированного Sub-Agent'а генерации изображений (ImageAgent).

Обеспечивает:
- подключение к локальному изолированному ComfyUI Worker по HTTP API;
- формирование валидного графа workflow для модели SDXL-Lightning 4-step;
- передачу задачи из AgentContext (prompt, negative_prompt, seed, steps, resolution);
- надёжное получение результата через ComfyUI API /view;
- сохранение готовых файлов в директорию data/generated/images/ с безопасными уникальными именами;
- возврат стандартизированного AgentResult с created_files;
- надёжную обработку ошибок (недоступность сервера, таймауты, сбои воркера) без исключений наружу.
"""

from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
import random
import shutil
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

import requests

logger = logging.getLogger(__name__)

from config import PROJECT_PATH
from tools.agents.base import SubAgent
from tools.agents.comfyui_client import (
    ComfyUIClient,
    RESOLUTION_PRESETS,
    safe_validate_resolution,
    safe_validate_count,
    normalize_mask_bbox,
    generate_feathered_mask_png,
)
from tools.agents.context import AgentContext
from tools.agents.image_workflows import (
    ImageWorkflowMixin,
    DEFAULT_CHECKPOINT,
    DEFAULT_NEGATIVE_PROMPT,
    DEFAULT_WIDTH,
    DEFAULT_HEIGHT,
    DEFAULT_STEPS,
    DEFAULT_CFG,
    DEFAULT_SAMPLER,
    DEFAULT_SCHEDULER,
)
from tools.agents.result import AgentResult
from tools.vram import VRAMManager, get_vram_manager


class ImageAgent(ImageWorkflowMixin, SubAgent):
    """
    Специализированный SubAgent генерации изображений через локальный ComfyUI Worker.
    """

    name: str = "image"
    description: str = "Специализированный sub-agent для генерации изображений через локальный ComfyUI Worker."
    capabilities: List[str] = ["image_generation", "sdxl_lightning", "text_to_image"]

    DEFAULT_CHECKPOINT = DEFAULT_CHECKPOINT
    DEFAULT_NEGATIVE_PROMPT = DEFAULT_NEGATIVE_PROMPT
    DEFAULT_WIDTH = DEFAULT_WIDTH
    DEFAULT_HEIGHT = DEFAULT_HEIGHT
    DEFAULT_STEPS = DEFAULT_STEPS
    DEFAULT_CFG = DEFAULT_CFG
    DEFAULT_SAMPLER = DEFAULT_SAMPLER
    DEFAULT_SCHEDULER = DEFAULT_SCHEDULER
    DEFAULT_TIMEOUT = 60

    def __init__(
        self,
        name: Optional[str] = None,
        description: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        base_url: str = "http://127.0.0.1:8188",
        output_dir: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        enabled: bool = True,
        vram_manager: Optional[VRAMManager] = None
    ):
        super().__init__(
            name=name or self.name,
            description=description or self.description,
            capabilities=capabilities or self.capabilities,
            enabled=enabled
        )
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.output_dir = Path(output_dir) if output_dir else (PROJECT_PATH / "data" / "generated" / "images")
        self.client = ComfyUIClient(base_url=self.base_url, timeout=self.timeout)
        self.vram_manager = vram_manager or get_vram_manager()

    def _generate_safe_filename(self) -> str:
        """Генерирует безопасное уникальное имя для сохраняемого файла изображения."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_suffix = uuid.uuid4().hex[:6]
        return f"img_{timestamp}_{unique_suffix}.png"

    def run(self, context: AgentContext) -> AgentResult:
        """
        Выполняет генерацию изображения по переданному контексту.
        """
        if not self.validate_context(context):
            return AgentResult.fail(
                error="Некорректный контекст: ожидается экземпляр AgentContext."
            )

        if not self.enabled:
            return AgentResult.fail(
                error=f"Sub-agent '{self.name}' отключен."
            )

        # 1. Извлечение и валидация текстового запроса (prompt)
        prompt = context.task.strip()
        if not prompt:
            prompt = str(context.get("prompt", "")).strip()

        if not prompt:
            return AgentResult.fail(
                error="Не указан текст запроса (prompt) для генерации изображения."
            )

        # 1.1. Извлечение и безопасная нормализация разрешения и количества
        aspect_ratio = str(context.get("aspect_ratio", "")).strip().lower()
        raw_width = context.get("width")
        raw_height = context.get("height")

        if aspect_ratio in RESOLUTION_PRESETS and (raw_width is None or raw_height is None):
            width, height = RESOLUTION_PRESETS[aspect_ratio]
        else:
            w_val = raw_width if raw_width is not None else self.DEFAULT_WIDTH
            h_val = raw_height if raw_height is not None else self.DEFAULT_HEIGHT
            width, height = safe_validate_resolution(w_val, h_val)

        count = safe_validate_count(context.get("count", 1))

        # 1.2. Извлечение и валидация параметров редактирования (Scenario C)
        action = str(context.get("action", "generate")).strip().lower()
        edit_type = str(context.get("edit_type", "general")).strip().lower()
        source_image_path = context.get("source_image_path")
        protect_bbox = context.get("protect_bbox")
        raw_mask_bbox = protect_bbox if protect_bbox is not None else context.get("mask_bbox")
        invert_mask = bool(context.get("invert_mask", False) or (protect_bbox is not None) or (edit_type == "background" and raw_mask_bbox is not None and not context.get("invert_mask") is False))
        mask_bbox = raw_mask_bbox
        mask_path_raw = context.get("mask_path")
        mask_path = str(mask_path_raw).strip() if mask_path_raw else None
        feather = context.get("feather", 12)
        raw_control_type = context.get("control_type")
        requested_control_type = str(raw_control_type).strip().lower() if raw_control_type else None
        control_strength = context.get("control_strength", 0.8)
        normalized_mask_bbox = None
        controlnet_name: Optional[str] = None
        inpaint_checkpoint: Optional[str] = None
        pillow_op = context.get("pillow_op")
        pillow_params = dict(context.get("pillow_params") or {})
        recommended_mode = str(context.get("recommended_mode", "")).strip().lower()

        if action == "collage":
            return self._run_pillow_fast_path(
                op="collage",
                params={"image_paths": context.get("image_paths") or []},
                source_image_path=None,
                prompt=prompt,
            )

        if action == "edit":
            if not source_image_path:
                return AgentResult.fail(
                    error="Не указан путь к исходному изображению для редактирования (source_image_path)."
                )
            if not Path(source_image_path).is_file():
                return AgentResult.fail(
                    error=f"Исходное изображение не найдено на диске: {source_image_path}"
                )
            if raw_width is None and raw_height is None:
                try:
                    from PIL import Image
                    with Image.open(source_image_path) as src_im:
                        src_w, src_h = src_im.size
                        if src_w > 0 and src_h > 0:
                            width, height = int(src_w), int(src_h)
                except Exception:
                    pass

            if mask_path:
                if not Path(mask_path).is_file():
                    return AgentResult.fail(
                        error=f"Файл маски не найден на диске: {mask_path}"
                    )
            elif mask_bbox is not None:
                normalized_mask_bbox = normalize_mask_bbox(
                    mask_bbox, img_width=width, img_height=height
                )
                if normalized_mask_bbox is None:
                    return AgentResult.fail(
                        error="Некорректные координаты области маски (mask_bbox): ожидается [x1, y1, x2, y2]."
                    )

            has_explicit_mask = bool(mask_path or normalized_mask_bbox is not None)

            if requested_control_type:
                controlnet_name = self.find_controlnet_model(requested_control_type)
                if not controlnet_name:
                    comp_label = (
                        "ControlNet OpenPose (SDXL)"
                        if any(k in requested_control_type for k in ("openpose", "pose", "dwpose"))
                        else f"ControlNet {requested_control_type.upper() if requested_control_type == 'canny' else requested_control_type.title()} (SDXL)"
                    )
                    msg = (
                        f"Для структурного редактирования с '{requested_control_type}' требуется "
                        f"модель {comp_label}, которая в данный момент не установлена в ComfyUI "
                        f"(workers/comfyui/models/controlnet/).\n\n"
                        "Доступные варианты:\n"
                        "1. Выполнить редактирование без ControlNet (через img2img или точечный inpainting по маске).\n"
                        "2. Сгенерировать новое изображение по уточнённому промпту."
                    )
                    return AgentResult.ok(
                        message=msg,
                        data={
                            "status": "missing_model",
                            "edit_type": edit_type,
                            "control_type": requested_control_type,
                            "missing_component": comp_label,
                            "source_image": str(source_image_path),
                            "alternatives": ["img2img_variation", "generate_new"],
                        }
                    )

            # Проверка доступности специализированных моделей (Rule 5 & Rule 7)
            if edit_type == "pose" and not self.has_controlnet_openpose() and not has_explicit_mask:
                msg = (
                    "Для точного изменения позы персонажа с сохранением исходного изображения требуется "
                    "модель управления позой (ControlNet OpenPose для SDXL), которая в данный момент "
                    "не установлена в ComfyUI.\n\n"
                    "Доступные варианты:\n"
                    "1. Сгенерировать новое изображение с нужной позой по уточненному промпту.\n"
                    "2. Создать вариацию через img2img (с изменением композиции без жесткой фиксации позы).\n\n"
                    "Уточните, какой вариант вы хотите выполнить."
                )
                return AgentResult.ok(
                    message=msg,
                    data={
                        "status": "missing_model",
                        "edit_type": "pose",
                        "missing_component": "ControlNet OpenPose (SDXL)",
                        "source_image": str(source_image_path),
                        "alternatives": ["generate_new", "img2img_variation"]
                    }
                )

            if edit_type == "remove" and not self.has_inpaint_model() and not has_explicit_mask:
                msg = (
                    "Для точечного удаления объекта с сохранением остального изображения требуется "
                    "модель Inpainting или разметка маски, которая в данный момент не установлена в ComfyUI.\n\n"
                    "Доступные варианты:\n"
                    "1. Перегенерировать изображение с уточнением (только один объект, без лишних деталей).\n"
                    "2. Создать вариацию через img2img.\n\n"
                    "Уточните, какой вариант вы хотите выполнить."
                )
                return AgentResult.ok(
                    message=msg,
                    data={
                        "status": "missing_model",
                        "edit_type": "remove",
                        "missing_component": "Inpainting Model / Segmentation Mask",
                        "source_image": str(source_image_path),
                        "alternatives": ["revise_prompt", "img2img_variation"]
                    }
                )

            if has_explicit_mask:
                inpaint_checkpoint = self.get_inpaint_checkpoint()

            # Мгновенный Pillow Fast-Path (без ComfyUI и без выгрузки Ollama из VRAM)
            if (
                not has_explicit_mask
                and not requested_control_type
                and (edit_type == "pillow" or recommended_mode == "pillow" or pillow_op)
            ):
                eff_op = str(pillow_op or "").strip().lower()
                if not eff_op:
                    from tools.image_pillow_ops import detect_pillow_operation
                    hit = detect_pillow_operation(str(context.get("edit_instruction") or prompt))
                    if hit:
                        eff_op = hit["op"]
                        if not pillow_params:
                            pillow_params = dict(hit.get("params") or {})
                if eff_op:
                    return self._run_pillow_fast_path(
                        op=eff_op,
                        params=pillow_params,
                        source_image_path=source_image_path,
                        prompt=prompt,
                    )

        # 2. Проверка доступности ComfyUI Worker и автозапуск по требованию
        if not self.client.is_available():
            try:
                from infrastructure.comfyui_manager import get_comfyui_manager
                comfy_mgr = get_comfyui_manager()
                if comfy_mgr.is_starting():
                    wait_timeout = getattr(comfy_mgr, "timeout", 30.0)
                    if not comfy_mgr.wait_until_ready(timeout=wait_timeout):
                        return AgentResult.fail(
                            error="Локальный ComfyUI Worker ещё запускается. Пожалуйста, повторите запрос через несколько секунд."
                        )
                elif self.base_url.rstrip("/") == str(getattr(comfy_mgr, "base_url", "")).rstrip("/"):
                    logger.info("ComfyUI не запущен — выполняется автоматический запуск по требованию...")
                    ok_start, start_msg = comfy_mgr.ensure_running()
                    if not ok_start:
                        return AgentResult.fail(
                            error=f"Локальный ComfyUI Worker недоступен: {start_msg}"
                        )
            except Exception as exc:
                logger.warning("Ошибка автозапуска ComfyUI по требованию: %s", exc)

        if not self.client.is_available():
            return AgentResult.fail(
                error=f"Локальный ComfyUI Worker недоступен по адресу {self.base_url}. Убедитесь, что воркер запущен."
            )

        # 3. Подготовка VRAM (выгрузка Ollama) через VRAMManager
        manage_vram = context.get("manage_vram", True)
        vram_prepare_info = None
        if manage_vram and self.vram_manager:
            vram_prepare_info = self.vram_manager.prepare_for_image_generation(
                model=context.get("ollama_model")
            )
            if not vram_prepare_info.get("success"):
                return AgentResult.fail(
                    error=f"Ошибка подготовки VRAM: {vram_prepare_info.get('error')}",
                    data={"vram_prepare": vram_prepare_info}
                )

        # 4. Выполнение генерации в защищенном блоке try...finally
        staged_input_name = None
        staged_input_path = None
        staged_mask_name = None
        staged_mask_path = None
        if action == "edit" and source_image_path:
            try:
                comfy_input_dir = PROJECT_PATH / "workers" / "comfyui" / "input"
                comfy_input_dir.mkdir(parents=True, exist_ok=True)
                src_p = Path(source_image_path)
                stamp = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
                staged_input_name = f"edit_in_{stamp}{src_p.suffix}"
                staged_input_path = comfy_input_dir / staged_input_name
                shutil.copy2(src_p, staged_input_path)

                if mask_path:
                    mask_src_p = Path(mask_path)
                    staged_mask_name = f"mask_{stamp}{mask_src_p.suffix or '.png'}"
                    staged_mask_path = comfy_input_dir / staged_mask_name
                    shutil.copy2(mask_src_p, staged_mask_path)
                elif normalized_mask_bbox is not None:
                    staged_mask_name = f"mask_{stamp}.png"
                    staged_mask_path = comfy_input_dir / staged_mask_name
                    generate_feathered_mask_png(
                        source_image_path=str(source_image_path),
                        mask_bbox=list(normalized_mask_bbox),
                        output_path=staged_mask_path,
                        fallback_width=width,
                        fallback_height=height,
                        feather=feather,
                        invert=invert_mask,
                    )
            except Exception as ex:
                for p in (staged_input_path, staged_mask_path):
                    if p and p.exists():
                        try:
                            p.unlink()
                        except Exception:
                            pass
                return AgentResult.fail(
                    error=f"Ошибка подготовки входных файлов в ComfyUI input: {ex}"
                )

        saved_target_paths = []
        total_file_size = 0
        generation_time = 0.0
        generation_error = None
        last_prompt_id = None
        workflow_data = None
        vram_restore_info = None
        cleanup_error = None
        used_seeds = []
        edit_mode = "txt2img"

        t_overall_start = time.time()
        try:
            # 3.1. Семантическая компиляция и обогащение промпта для SDXL-Lightning
            skip_compile = bool(context.get("skip_compile", False))
            if not skip_compile and action != "edit":
                from tools.prompt_compiler import compile_image_prompt
                effective_prompt, effective_negative, prompt_meta = compile_image_prompt(
                    raw_prompt=prompt,
                    count=count,
                    negative_prompt=context.get("negative_prompt"),
                    is_revision=bool(context.get("is_revision", False)),
                    critique_details=context.get("critique_details")
                )
                llm_translated = context.get("llm_translated_prompt")
                if llm_translated and str(llm_translated).strip():
                    effective_prompt = str(llm_translated).strip()
                    prompt_meta = dict(prompt_meta)
                    prompt_meta["llm_translated"] = True
            else:
                effective_prompt = prompt
                raw_neg = context.get("negative_prompt")
                effective_negative = str(raw_neg) if raw_neg else self.DEFAULT_NEGATIVE_PROMPT
                prompt_meta = {}

            negative_prompt = effective_negative
            raw_ckpt = context.get("checkpoint")
            checkpoint = str(raw_ckpt) if raw_ckpt else (
                inpaint_checkpoint if (staged_mask_name and inpaint_checkpoint) else self.DEFAULT_CHECKPOINT
            )
            use_inpaint_cond = bool(staged_mask_name and ("inpaint" in checkpoint.lower()))
            is_non_lightning_inpaint = (
                "inpaint" in checkpoint.lower() and "lightning" not in checkpoint.lower()
            )
            is_masked_standard = bool(staged_mask_name and not is_non_lightning_inpaint)
            default_steps = (
                20 if is_non_lightning_inpaint
                else (6 if is_masked_standard else self.DEFAULT_STEPS)
            )
            default_cfg = (
                6.5 if is_non_lightning_inpaint
                else (2.4 if is_masked_standard else self.DEFAULT_CFG)
            )
            steps = int(context.get("steps", default_steps))
            cfg = float(context.get("cfg", default_cfg))
            sampler = str(context.get("sampler", self.DEFAULT_SAMPLER))
            scheduler = str(context.get("scheduler", self.DEFAULT_SCHEDULER))
            base_seed = context.get("seed")
            timeout = int(context.get("timeout", self.timeout))

            self.output_dir.mkdir(parents=True, exist_ok=True)

            for i in range(count):
                if base_seed is not None:
                    curr_seed = int(base_seed) + i
                else:
                    curr_seed = random.randint(1, 2**32 - 1)
                used_seeds.append(curr_seed)

                if action == "edit" and staged_input_name:
                    if staged_mask_name:
                        edit_mode = "inpaint"
                        denoise = float(context.get("denoise", 0.78))
                        workflow = self.build_inpaint_workflow(
                            input_image_name=staged_input_name,
                            mask_image_name=staged_mask_name,
                            prompt=effective_prompt,
                            negative_prompt=effective_negative,
                            seed=curr_seed,
                            denoise=denoise,
                            steps=steps,
                            cfg=cfg,
                            sampler=sampler,
                            scheduler=scheduler,
                            checkpoint=checkpoint,
                            use_inpaint_conditioning=use_inpaint_cond,
                        )
                    elif controlnet_name:
                        edit_mode = "controlnet"
                        denoise = float(context.get("denoise", 0.72))
                        workflow = self.build_controlnet_workflow(
                            input_image_name=staged_input_name,
                            controlnet_name=controlnet_name,
                            prompt=effective_prompt,
                            negative_prompt=effective_negative,
                            seed=curr_seed,
                            denoise=denoise,
                            control_type=requested_control_type or "canny",
                            control_strength=float(control_strength if control_strength is not None else 0.8),
                            steps=steps,
                            cfg=cfg,
                            sampler=sampler,
                            scheduler=scheduler,
                            checkpoint=checkpoint,
                        )
                    else:
                        edit_mode = "img2img"
                        denoise = float(context.get("denoise", 0.65))
                        workflow = self.build_img2img_workflow(
                            input_image_name=staged_input_name,
                            prompt=effective_prompt,
                            negative_prompt=effective_negative,
                            seed=curr_seed,
                            denoise=denoise,
                            steps=steps,
                            cfg=cfg,
                            sampler=sampler,
                            scheduler=scheduler,
                            checkpoint=checkpoint
                        )
                else:
                    edit_mode = "txt2img"
                    workflow = self.build_workflow(
                        prompt=effective_prompt,
                        negative_prompt=effective_negative,
                        seed=curr_seed,
                        width=width,
                        height=height,
                        steps=steps,
                        cfg=cfg,
                        sampler=sampler,
                        scheduler=scheduler,
                        checkpoint=checkpoint
                    )

                # Отправка задачи в ComfyUI
                try:
                    prompt_res = self.client.queue_prompt(workflow)
                    prompt_id = prompt_res.get("prompt_id")
                    if not prompt_id:
                        raise RuntimeError("ComfyUI не вернул prompt_id задачи.")
                    last_prompt_id = prompt_id
                except Exception as e:
                    raise RuntimeError(f"Ошибка при отправке задачи в ComfyUI: {e}")

                # Ожидание завершения генерации
                t_iter_start = time.time()
                deadline = t_iter_start + timeout
                output_images_info = []

                while time.time() < deadline:
                    time.sleep(0.5)
                    try:
                        hist_item = self.client.get_history(prompt_id)
                        if hist_item:
                            status = hist_item.get("status", {})
                            if status.get("status_str") == "error":
                                messages = status.get("messages", [])
                                raise RuntimeError(f"Ошибка выполнения графа в ComfyUI: {messages}")

                            if status.get("completed", False):
                                outputs = hist_item.get("outputs", {})
                                for _, node_out in outputs.items():
                                    if isinstance(node_out, dict) and "images" in node_out:
                                        imgs = node_out["images"]
                                        if imgs:
                                            output_images_info.extend(imgs)
                                break
                    except Exception as ex:
                        if "Ошибка выполнения графа" in str(ex):
                            raise ex
                        pass

                if not output_images_info:
                    if time.time() >= deadline:
                        raise TimeoutError(f"Превышено время ожидания генерации изображения ({timeout} сек).")
                    raise RuntimeError("ComfyUI завершил задачу, но не вернул выходное изображение.")

                # Скачивание и сохранение изображений текущей итерации
                for img_info in output_images_info:
                    remote_filename = img_info.get("filename")
                    subfolder = img_info.get("subfolder", "")
                    folder_type = img_info.get("type", "output")
                    if not remote_filename:
                        continue

                    image_bytes = self.client.view_image(
                        filename=remote_filename,
                        subfolder=subfolder,
                        folder_type=folder_type
                    )
                    if not image_bytes or len(image_bytes) == 0:
                        raise RuntimeError("Получено пустое изображение (0 байт) от ComfyUI.")

                    safe_name = self._generate_safe_filename()
                    target_path = (self.output_dir / safe_name).resolve()
                    with open(target_path, "wb") as f:
                        f.write(image_bytes)
                    saved_target_paths.append(target_path)
                    total_file_size += len(image_bytes)

            workflow_data = {
                "raw_prompt": prompt,
                "positive_prompt": effective_prompt,
                "negative_prompt": effective_negative,
                "prompt_metadata": prompt_meta,
                "edit_mode": edit_mode,
                "mask_used": bool(staged_mask_name),
                "controlnet_used": controlnet_name,
                "width": width,
                "height": height,
                "steps": steps,
                "cfg": cfg,
                "sampler": sampler,
                "scheduler": scheduler,
                "checkpoint": checkpoint,
                "seed": base_seed if base_seed is not None else (used_seeds[0] if used_seeds else None),
                "seeds": used_seeds,
                "count": count
            }
            generation_time = time.time() - t_overall_start

        except Exception as e:
            generation_error = str(e)
        finally:
            # Очистка временных файлов (вход + маска) в ComfyUI input при редактировании
            for staged_p in (staged_input_path, staged_mask_path):
                if staged_p:
                    try:
                        if staged_p.exists():
                            staged_p.unlink()
                    except Exception:
                        pass

            # Гарантированное освобождение VRAM через VRAMManager в блоке finally
            vram_freed_by_manager = False
            if manage_vram and self.vram_manager:
                try:
                    vram_restore_info = self.vram_manager.restore_after_image_generation()
                    if vram_restore_info.get("success"):
                        vram_freed_by_manager = True
                    else:
                        cleanup_error = vram_restore_info.get("error", "ComfyUI /free failed")
                except Exception as e:
                    cleanup_error = str(e)
            if context.get("auto_free", True) and not vram_freed_by_manager:
                try:
                    self.client.free_memory()
                except Exception as e:
                    if not cleanup_error:
                        cleanup_error = str(e)

        # Обработка результатов
        if generation_error is not None and not saved_target_paths:
            return AgentResult.fail(
                error=generation_error,
                data={
                    "prompt": prompt,
                    "prompt_id": last_prompt_id,
                    "vram_prepare": vram_prepare_info,
                    "vram_restore": vram_restore_info,
                    "vram_cleanup_error": cleanup_error
                }
            )

        # Генерация/редактирование успешны
        if len(saved_target_paths) == 1:
            safe_name = saved_target_paths[0].name
            if action == "edit":
                msg = f"Изображение успешно отредактировано: {safe_name}"
            else:
                msg = f"Изображение успешно сгенерировано: {safe_name}"
        else:
            names = ", ".join(p.name for p in saved_target_paths)
            if action == "edit":
                msg = f"Успешно отредактировано изображений: {len(saved_target_paths)} ({names})"
            else:
                msg = f"Успешно сгенерировано изображений: {len(saved_target_paths)} ({names})"

        if generation_error is not None:
            msg += f" (Частичный сбой: {generation_error})"
        if cleanup_error:
            msg += f" (Предупреждение: ошибка освобождения VRAM: {cleanup_error})"

        res_data = {
            "prompt": prompt,
            "saved_to": [str(p) for p in saved_target_paths],
            "count": len(saved_target_paths),
            "width": width,
            "height": height,
            "file_size_bytes": total_file_size,
            "generation_time_sec": round(generation_time, 2),
            "vram_prepare": vram_prepare_info,
            "vram_restore": vram_restore_info,
            "vram_cleanup_error": cleanup_error,
            "partial_error": generation_error,
        }
        if workflow_data:
            res_data.update(workflow_data)

        return AgentResult.ok(
            message=msg,
            created_files=[str(p) for p in saved_target_paths],
            data=res_data
        )

    def _run_pillow_fast_path(
        self,
        op: str,
        params: Dict[str, Any],
        source_image_path: Optional[str],
        prompt: str,
    ) -> AgentResult:
        """Выполняет детерминированную обработку изображения через Pillow без ComfyUI и VRAM."""
        from PIL import Image as PILImage
        from tools.image_pillow_ops import apply_pillow_edit

        t_start = time.time()
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            safe_name = self._generate_safe_filename()
            target_path = (self.output_dir / safe_name).resolve()
            saved_path = apply_pillow_edit(
                source_image_path=source_image_path or "",
                op=op,
                output_path=target_path,
                params=params,
            )
            elapsed = time.time() - t_start
            file_size = saved_path.stat().st_size if saved_path.exists() else 0

            out_w, out_h = None, None
            if saved_path.suffix.lower() != ".pdf":
                try:
                    with PILImage.open(saved_path) as im:
                        out_w, out_h = im.size
                except Exception:
                    pass

            msg = (
                f"Коллаж успешно создан (Pillow): {saved_path.name}"
                if op == "collage"
                else f"Изображение успешно обработано (Pillow, {op}): {saved_path.name}"
            )
            return AgentResult.ok(
                message=msg,
                created_files=[str(saved_path)],
                data={
                    "prompt": prompt,
                    "edit_mode": "pillow",
                    "pillow_op": op,
                    "pillow_params": dict(params),
                    "saved_to": [str(saved_path)],
                    "count": 1,
                    "width": out_w,
                    "height": out_h,
                    "file_size_bytes": file_size,
                    "generation_time_sec": round(elapsed, 3),
                },
            )
        except Exception as exc:
            return AgentResult.fail(
                error=f"Ошибка быстрой обработки изображения (Pillow/{op}): {exc}"
            )
