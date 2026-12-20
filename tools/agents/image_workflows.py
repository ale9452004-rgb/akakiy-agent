"""
Генераторы ComfyUI workflow-графов и инспекция доступных моделей для ImageAgent.
"""

import random
from typing import Any, Dict, List, Optional

from config import PROJECT_PATH

DEFAULT_CHECKPOINT = "sdxl_lightning_4step.safetensors"
DEFAULT_NEGATIVE_PROMPT = "blurry, low quality, distorted, bad anatomy, ugly, watermark, signature"
DEFAULT_WIDTH = 1024
DEFAULT_HEIGHT = 1024
DEFAULT_STEPS = 4
DEFAULT_CFG = 1.5
DEFAULT_SAMPLER = "euler"
DEFAULT_SCHEDULER = "sgm_uniform"


class ImageWorkflowMixin:
    """Миксин построения JSON-графов ComfyUI (txt2img, img2img, inpaint, ControlNet) и поиска моделей."""

    def build_workflow(
        self,
        prompt: str,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        seed: Optional[int] = None,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        steps: int = DEFAULT_STEPS,
        cfg: float = DEFAULT_CFG,
        sampler: str = DEFAULT_SAMPLER,
        scheduler: str = DEFAULT_SCHEDULER,
        checkpoint: str = DEFAULT_CHECKPOINT
    ) -> Dict[str, Any]:
        """Формирует минимальный стандартный JSON-граф для SDXL-Lightning 4-step."""
        if seed is None:
            seed = random.randint(1, 2**32 - 1)

        return {
            "1": {
                "inputs": {"ckpt_name": checkpoint},
                "class_type": "CheckpointLoaderSimple"
            },
            "2": {
                "inputs": {"text": prompt, "clip": ["1", 1]},
                "class_type": "CLIPTextEncode"
            },
            "3": {
                "inputs": {"text": negative_prompt, "clip": ["1", 1]},
                "class_type": "CLIPTextEncode"
            },
            "4": {
                "inputs": {"width": width, "height": height, "batch_size": 1},
                "class_type": "EmptyLatentImage"
            },
            "5": {
                "inputs": {
                    "seed": seed,
                    "steps": steps,
                    "cfg": cfg,
                    "sampler_name": sampler,
                    "scheduler": scheduler,
                    "denoise": 1.0,
                    "model": ["1", 0],
                    "positive": ["2", 0],
                    "negative": ["3", 0],
                    "latent_image": ["4", 0]
                },
                "class_type": "KSampler"
            },
            "6": {
                "inputs": {"samples": ["5", 0], "vae": ["1", 2]},
                "class_type": "VAEDecode"
            },
            "7": {
                "inputs": {"filename_prefix": "Akakiy_ImageAgent", "images": ["6", 0]},
                "class_type": "SaveImage"
            }
        }

    def get_available_models(self) -> Dict[str, List[str]]:
        """Возвращает словарь реально установленных в ComfyUI моделей по категориям."""
        models_root = PROJECT_PATH / "workers" / "comfyui" / "models"
        res: Dict[str, List[str]] = {
            "checkpoints": [],
            "controlnet": [],
            "inpaint": [],
            "loras": []
        }
        if not models_root.exists():
            return res

        for category, key in [
            ("checkpoints", "checkpoints"),
            ("controlnet", "controlnet"),
            ("loras", "loras"),
        ]:
            cat_dir = models_root / category
            if cat_dir.is_dir():
                for f in cat_dir.iterdir():
                    if f.is_file() and not f.name.startswith("put_"):
                        res[key].append(f.name)

        return res

    def has_controlnet_openpose(self) -> bool:
        """Проверяет наличие установленной модели ControlNet OpenPose/DWPose для SDXL."""
        return self.find_controlnet_model("openpose") is not None

    def has_controlnet_canny(self) -> bool:
        """Проверяет наличие установленной модели ControlNet Canny для SDXL."""
        return self.find_controlnet_model("canny") is not None

    def find_controlnet_model(self, control_type: str) -> Optional[str]:
        """Возвращает имя файла установленной модели ControlNet заданного типа (или None)."""
        ct = str(control_type or "").strip().lower()
        if not ct:
            return None

        if any(k in ct for k in ("openpose", "pose", "dwpose")):
            terms = ("openpose", "pose", "dwpose")
        elif "canny" in ct:
            terms = ("canny",)
        elif "depth" in ct:
            terms = ("depth",)
        elif any(k in ct for k in ("softedge", "hed", "scribble")):
            terms = ("softedge", "hed", "scribble")
        else:
            terms = (ct,)

        models = self.get_available_models()
        for f in models.get("controlnet", []):
            name_lower = f.lower()
            if any(term in name_lower for term in terms):
                return f
        return None

    def get_inpaint_checkpoint(self) -> Optional[str]:
        """Возвращает имя установленного Inpaint checkpoint (если есть)."""
        models = self.get_available_models()
        for f in models.get("checkpoints", []):
            if "inpaint" in f.lower():
                return f
        return None

    def has_inpaint_model(self) -> bool:
        """Проверяет наличие специализированной Inpaint-модели."""
        models = self.get_available_models()
        for cat in ("checkpoints", "controlnet"):
            for f in models.get(cat, []):
                if "inpaint" in f.lower():
                    return True
        return False

    def build_img2img_workflow(
        self,
        input_image_name: str,
        prompt: str,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        seed: Optional[int] = None,
        denoise: float = 0.65,
        steps: int = DEFAULT_STEPS,
        cfg: float = DEFAULT_CFG,
        sampler: str = DEFAULT_SAMPLER,
        scheduler: str = DEFAULT_SCHEDULER,
        checkpoint: str = DEFAULT_CHECKPOINT
    ) -> Dict[str, Any]:
        """Формирует стандартный JSON-граф img2img для SDXL-Lightning 4-step."""
        if seed is None:
            seed = random.randint(1, 2**32 - 1)

        denoise = max(0.1, min(1.0, float(denoise)))

        return {
            "1": {"inputs": {"ckpt_name": checkpoint}, "class_type": "CheckpointLoaderSimple"},
            "2": {"inputs": {"text": prompt, "clip": ["1", 1]}, "class_type": "CLIPTextEncode"},
            "3": {"inputs": {"text": negative_prompt, "clip": ["1", 1]}, "class_type": "CLIPTextEncode"},
            "4": {"inputs": {"image": input_image_name}, "class_type": "LoadImage"},
            "5": {"inputs": {"pixels": ["4", 0], "vae": ["1", 2]}, "class_type": "VAEEncode"},
            "6": {
                "inputs": {
                    "seed": seed,
                    "steps": steps,
                    "cfg": cfg,
                    "sampler_name": sampler,
                    "scheduler": scheduler,
                    "denoise": denoise,
                    "model": ["1", 0],
                    "positive": ["2", 0],
                    "negative": ["3", 0],
                    "latent_image": ["5", 0]
                },
                "class_type": "KSampler"
            },
            "7": {"inputs": {"samples": ["6", 0], "vae": ["1", 2]}, "class_type": "VAEDecode"},
            "8": {"inputs": {"filename_prefix": "Akakiy_ImageAgent_Edit", "images": ["7", 0]}, "class_type": "SaveImage"}
        }

    def build_inpaint_workflow(
        self,
        input_image_name: str,
        mask_image_name: str,
        prompt: str,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        seed: Optional[int] = None,
        denoise: float = 0.78,
        steps: int = DEFAULT_STEPS,
        cfg: float = DEFAULT_CFG,
        sampler: str = DEFAULT_SAMPLER,
        scheduler: str = DEFAULT_SCHEDULER,
        checkpoint: str = DEFAULT_CHECKPOINT,
        use_inpaint_conditioning: bool = False,
    ) -> Dict[str, Any]:
        """Формирует JSON-граф локального Inpainting."""
        if seed is None:
            seed = random.randint(1, 2**32 - 1)

        denoise = max(0.15, min(1.0, float(denoise)))

        workflow: Dict[str, Any] = {
            "1": {"inputs": {"ckpt_name": checkpoint}, "class_type": "CheckpointLoaderSimple"},
            "2": {"inputs": {"text": prompt, "clip": ["1", 1]}, "class_type": "CLIPTextEncode"},
            "3": {"inputs": {"text": negative_prompt, "clip": ["1", 1]}, "class_type": "CLIPTextEncode"},
            "4": {"inputs": {"image": input_image_name}, "class_type": "LoadImage"},
            "9": {"inputs": {"image": mask_image_name, "channel": "red"}, "class_type": "LoadImageMask"},
        }

        if use_inpaint_conditioning:
            workflow["10"] = {
                "inputs": {
                    "positive": ["2", 0],
                    "negative": ["3", 0],
                    "vae": ["1", 2],
                    "pixels": ["4", 0],
                    "mask": ["9", 0],
                    "noise_mask": True,
                },
                "class_type": "InpaintModelConditioning"
            }
            pos_ref = ["10", 0]
            neg_ref = ["10", 1]
            latent_ref = ["10", 2]
        else:
            workflow["5"] = {"inputs": {"pixels": ["4", 0], "vae": ["1", 2]}, "class_type": "VAEEncode"}
            workflow["10"] = {"inputs": {"samples": ["5", 0], "mask": ["9", 0]}, "class_type": "SetLatentNoiseMask"}
            pos_ref = ["2", 0]
            neg_ref = ["3", 0]
            latent_ref = ["10", 0]

        workflow["6"] = {
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": sampler,
                "scheduler": scheduler,
                "denoise": denoise,
                "model": ["1", 0],
                "positive": pos_ref,
                "negative": neg_ref,
                "latent_image": latent_ref
            },
            "class_type": "KSampler"
        }
        workflow["7"] = {"inputs": {"samples": ["6", 0], "vae": ["1", 2]}, "class_type": "VAEDecode"}
        workflow["8"] = {"inputs": {"filename_prefix": "Akakiy_ImageAgent_Inpaint", "images": ["7", 0]}, "class_type": "SaveImage"}
        return workflow

    def build_controlnet_workflow(
        self,
        input_image_name: str,
        controlnet_name: str,
        prompt: str,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        seed: Optional[int] = None,
        denoise: float = 0.72,
        control_type: str = "canny",
        control_strength: float = 0.8,
        start_percent: float = 0.0,
        end_percent: float = 1.0,
        steps: int = DEFAULT_STEPS,
        cfg: float = DEFAULT_CFG,
        sampler: str = DEFAULT_SAMPLER,
        scheduler: str = DEFAULT_SCHEDULER,
        checkpoint: str = DEFAULT_CHECKPOINT,
    ) -> Dict[str, Any]:
        """Формирует JSON-граф редактирования с ControlNet (Canny / OpenPose / Depth)."""
        if seed is None:
            seed = random.randint(1, 2**32 - 1)

        denoise = max(0.15, min(1.0, float(denoise)))
        control_strength = max(0.0, min(2.0, float(control_strength)))
        ct = str(control_type or "canny").strip().lower()

        workflow: Dict[str, Any] = {
            "1": {"inputs": {"ckpt_name": checkpoint}, "class_type": "CheckpointLoaderSimple"},
            "2": {"inputs": {"text": prompt, "clip": ["1", 1]}, "class_type": "CLIPTextEncode"},
            "3": {"inputs": {"text": negative_prompt, "clip": ["1", 1]}, "class_type": "CLIPTextEncode"},
            "4": {"inputs": {"image": input_image_name}, "class_type": "LoadImage"},
            "5": {"inputs": {"pixels": ["4", 0], "vae": ["1", 2]}, "class_type": "VAEEncode"},
            "9": {"inputs": {"control_net_name": controlnet_name}, "class_type": "ControlNetLoader"},
        }

        if ct == "canny":
            workflow["10"] = {
                "inputs": {
                    "image": ["4", 0],
                    "low_threshold": 0.4,
                    "high_threshold": 0.8,
                },
                "class_type": "Canny"
            }
            hint_image_ref = ["10", 0]
        else:
            hint_image_ref = ["4", 0]

        workflow["11"] = {
            "inputs": {
                "positive": ["2", 0],
                "negative": ["3", 0],
                "control_net": ["9", 0],
                "image": hint_image_ref,
                "strength": control_strength,
                "start_percent": max(0.0, min(1.0, float(start_percent))),
                "end_percent": max(0.0, min(1.0, float(end_percent))),
                "vae": ["1", 2],
            },
            "class_type": "ControlNetApplyAdvanced"
        }
        workflow["6"] = {
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": sampler,
                "scheduler": scheduler,
                "denoise": denoise,
                "model": ["1", 0],
                "positive": ["11", 0],
                "negative": ["11", 1],
                "latent_image": ["5", 0]
            },
            "class_type": "KSampler"
        }
        workflow["7"] = {"inputs": {"samples": ["6", 0], "vae": ["1", 2]}, "class_type": "VAEDecode"}
        workflow["8"] = {"inputs": {"filename_prefix": "Akakiy_ImageAgent_ControlNet", "images": ["7", 0]}, "class_type": "SaveImage"}
        return workflow
