"""
Опциональный Sub-Agent для обработки видео и слайд-шоу (VideoAgent, Этап 51B).

Поддерживает:
- сборку слайд-шоу из изображений с опциональной аудиодорожкой (MP4 через PyAV `av`,
  либо анимированный WebP-слайдшоу на Pillow при отсутствии `av` и `allow_webp_fallback=True`);
- обрезку (trim_video) и склейку видео (concat_videos) через PyAV (`av`);
- запись экрана (record_screen) с ограничением длительности и поддержкой `screen_only` в PermissionManager.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Union

from PIL import Image, ImageGrab, ImageOps

from tools.agents.base import SubAgent
from tools.agents.context import AgentContext
from tools.agents.result import AgentResult, Artifact, ArtifactType

DEFAULT_OUTPUT_DIR = Path("data/generated/video")


def has_pyav() -> bool:
    """Проверяет доступность опционального пакета PyAV (`av`)."""
    return importlib.util.find_spec("av") is not None


def _load_pyav(av_module: Optional[Any] = None):
    if av_module is not None:
        return av_module
    try:
        import av  # type: ignore
        return av
    except ImportError:
        return None


def _fit_frame(img: Image.Image, width: int, height: int) -> Image.Image:
    rgb = img.convert("RGB")
    return ImageOps.pad(rgb, (width, height), color=(13, 17, 23))


class VideoAgent(SubAgent):
    """Специализированный Sub-Agent для видео, слайд-шоу и записи экрана."""

    name: str = "video"
    description: str = "Видео-субагент: слайд-шоу с озвучкой, обрезка/склейка видео (PyAV) и запись экрана."
    capabilities: List[str] = ["video", "slideshow", "trim", "concat", "screen_record"]

    def __init__(self, output_dir: Optional[Union[str, Path]] = None, enabled: bool = True):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
            enabled=enabled,
        )
        self.output_dir = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR

    def create_slideshow(
        self,
        images: List[Union[str, Path]],
        audio_path: Optional[Union[str, Path]] = None,
        seconds_per_slide: float = 3.0,
        output_path: Optional[Union[str, Path]] = None,
        width: int = 1280,
        height: int = 720,
        allow_webp_fallback: bool = True,
        av_module: Optional[Any] = None,
    ) -> AgentResult:
        """Создаёт видео-слайдшоу (MP4 на PyAV или анимированный WebP на Pillow при отсутствии PyAV)."""
        if not images:
            return AgentResult.fail(error="Укажите хотя бы одно изображение для слайд-шоу.")
        dur = max(0.3, min(30.0, float(seconds_per_slide)))

        pil_frames: List[Image.Image] = []
        for item in images:
            p = Path(item)
            if not p.is_file():
                return AgentResult.fail(error=f"Изображение не найдено: {p}")
            with Image.open(p) as im:
                pil_frames.append(_fit_frame(im, width, height))

        av_mod = _load_pyav(av_module)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        want_mp4 = output_path is not None and str(output_path).lower().endswith(".mp4")

        if av_mod is None:
            if not allow_webp_fallback or want_mp4:
                return AgentResult.fail(
                    error="Для сборки MP4-слайдшоу требуется PyAV (установите: pip install av).",
                    message="Пакет PyAV (av) не установлен. Можно собрать MP4 после `pip install av`.",
                )
            out_file = Path(output_path) if output_path else (self.output_dir / f"slideshow_{uuid.uuid4().hex[:8]}.webp")
            out_file.parent.mkdir(parents=True, exist_ok=True)
            pil_frames[0].save(
                out_file,
                format="WEBP",
                save_all=True,
                append_images=pil_frames[1:],
                duration=int(dur * 1000),
                loop=0,
            )
            art = Artifact(name=out_file.name, type=ArtifactType.FILE, path=str(out_file), metadata={"backend": "pillow_webp"})
            return AgentResult.ok(
                message=f"Создано анимированное WebP-слайдшоу ({len(pil_frames)} кадров): {out_file.name}",
                created_files=[str(out_file)],
                artifacts=[art],
                data={"file_path": str(out_file), "frames": len(pil_frames), "backend": "pillow_webp"},
            )

        out_file = Path(output_path) if output_path else (self.output_dir / f"slideshow_{uuid.uuid4().hex[:8]}.mp4")
        out_file.parent.mkdir(parents=True, exist_ok=True)
        fps = 10
        frames_per_slide = max(1, int(round(dur * fps)))

        try:
            container = av_mod.open(str(out_file), mode="w")
            v_stream = container.add_stream("mpeg4", rate=fps)
            v_stream.width = width
            v_stream.height = height
            v_stream.pix_fmt = "yuv420p"

            for pil_im in pil_frames:
                vf = av_mod.VideoFrame.from_image(pil_im)
                for _ in range(frames_per_slide):
                    for packet in v_stream.encode(vf):
                        container.mux(packet)

            for packet in v_stream.encode():
                container.mux(packet)

            if audio_path and Path(audio_path).is_file():
                a_in = av_mod.open(str(audio_path))
                a_stream = container.add_stream("aac", rate=44100)
                for a_frame in a_in.decode(audio=0):
                    for pkt in a_stream.encode(a_frame):
                        container.mux(pkt)
                for pkt in a_stream.encode():
                    container.mux(pkt)
                a_in.close()

            container.close()
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка кодирования слайд-шоу через PyAV: {exc}")

        art = Artifact(name=out_file.name, type=ArtifactType.FILE, path=str(out_file), metadata={"backend": "pyav_mp4"})
        return AgentResult.ok(
            message=f"MP4 слайд-шоу создано ({len(pil_frames)} слайдов): {out_file.name}",
            created_files=[str(out_file)],
            artifacts=[art],
            data={"file_path": str(out_file), "slides": len(pil_frames), "backend": "pyav_mp4"},
        )

    def trim_video(
        self,
        source: Union[str, Path],
        start_sec: float,
        end_sec: float,
        output_path: Optional[Union[str, Path]] = None,
        av_module: Optional[Any] = None,
    ) -> AgentResult:
        """Обрезает видео по интервалу [start_sec, end_sec] через PyAV."""
        src = Path(source)
        if not src.is_file():
            return AgentResult.fail(error=f"Видеофайл не найден: {src}")
        if start_sec < 0 or end_sec <= start_sec:
            return AgentResult.fail(error="Некорректный диапазон обрезки (требуется 0 <= start_sec < end_sec).")

        av_mod = _load_pyav(av_module)
        if av_mod is None:
            return AgentResult.fail(
                error="Для обрезки видео требуется PyAV (pip install av).",
                message="Пакет PyAV (av) не установлен.",
            )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_file = Path(output_path) if output_path else (self.output_dir / f"{src.stem}_trim_{uuid.uuid4().hex[:6]}.mp4")
        out_file.parent.mkdir(parents=True, exist_ok=True)

        try:
            in_cnt = av_mod.open(str(src))
            out_cnt = av_mod.open(str(out_file), mode="w")
            in_v = next((s for s in in_cnt.streams if s.type == "video"), None)
            if in_v is None:
                in_cnt.close()
                out_cnt.close()
                return AgentResult.fail(error="В файле отсутствует видеопоток.")
            out_v = out_cnt.add_stream(template=in_v)
            for pkt in in_cnt.demux(in_v):
                if pkt.dts is None:
                    continue
                t_sec = float(pkt.pts * pkt.time_base) if pkt.pts is not None else 0.0
                if start_sec <= t_sec <= end_sec:
                    pkt.stream = out_v
                    out_cnt.mux(pkt)
            out_cnt.close()
            in_cnt.close()
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка обрезки видео через PyAV: {exc}")

        art = Artifact(name=out_file.name, type=ArtifactType.FILE, path=str(out_file))
        return AgentResult.ok(
            message=f"Видео обрезано [{start_sec}..{end_sec}с]: {out_file.name}",
            created_files=[str(out_file)],
            artifacts=[art],
            data={"file_path": str(out_file), "start_sec": start_sec, "end_sec": end_sec},
        )

    def concat_videos(
        self,
        sources: List[Union[str, Path]],
        output_path: Optional[Union[str, Path]] = None,
        av_module: Optional[Any] = None,
    ) -> AgentResult:
        """Склеивает 2+ видеофайла через PyAV."""
        if not sources or len(sources) < 2:
            return AgentResult.fail(error="Укажите минимум два видеофайла для склейки.")
        src_paths = [Path(s) for s in sources]
        for sp in src_paths:
            if not sp.is_file():
                return AgentResult.fail(error=f"Видеофайл не найден: {sp}")

        av_mod = _load_pyav(av_module)
        if av_mod is None:
            return AgentResult.fail(
                error="Для склейки видео требуется PyAV (pip install av).",
                message="Пакет PyAV (av) не установлен.",
            )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_file = Path(output_path) if output_path else (self.output_dir / f"concat_{uuid.uuid4().hex[:8]}.mp4")
        out_file.parent.mkdir(parents=True, exist_ok=True)

        try:
            out_cnt = av_mod.open(str(out_file), mode="w")
            out_v = None
            for sp in src_paths:
                in_cnt = av_mod.open(str(sp))
                in_v = next((s for s in in_cnt.streams if s.type == "video"), None)
                if in_v is not None:
                    if out_v is None:
                        out_v = out_cnt.add_stream(template=in_v)
                    for frame in in_cnt.decode(in_v):
                        for pkt in out_v.encode(frame):
                            out_cnt.mux(pkt)
                in_cnt.close()
            if out_v is not None:
                for pkt in out_v.encode():
                    out_cnt.mux(pkt)
            out_cnt.close()
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка склейки видео через PyAV: {exc}")

        art = Artifact(name=out_file.name, type=ArtifactType.FILE, path=str(out_file))
        return AgentResult.ok(
            message=f"Склеено {len(src_paths)} видеофайлов: {out_file.name}",
            created_files=[str(out_file)],
            artifacts=[art],
            data={"file_path": str(out_file), "sources_count": len(src_paths)},
        )

    def record_screen(
        self,
        duration_sec: float = 3.0,
        fps: int = 5,
        output_path: Optional[Union[str, Path]] = None,
        grab_fn: Optional[Callable[[], Image.Image]] = None,
        av_module: Optional[Any] = None,
        allow_webp_fallback: bool = True,
    ) -> AgentResult:
        """Записывает экран с безопасным ограничением длительности (1..60 сек)."""
        dur = max(0.5, min(60.0, float(duration_sec)))
        rate = max(1, min(30, int(fps)))
        total_frames = max(1, int(round(dur * rate)))
        capture = grab_fn or ImageGrab.grab

        frames: List[Image.Image] = []
        interval = 1.0 / rate
        try:
            for idx in range(total_frames):
                frames.append(capture().convert("RGB"))
                if idx + 1 < total_frames and grab_fn is None:
                    time.sleep(interval)
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка захвата экрана: {exc}")

        av_mod = _load_pyav(av_module)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if av_mod is None:
            if not allow_webp_fallback:
                return AgentResult.fail(error="Для записи экрана в MP4 требуется PyAV (pip install av).")
            out_file = Path(output_path) if output_path else (self.output_dir / f"screen_{uuid.uuid4().hex[:8]}.webp")
            out_file.parent.mkdir(parents=True, exist_ok=True)
            frames[0].save(
                out_file,
                format="WEBP",
                save_all=True,
                append_images=frames[1:],
                duration=int(1000 / rate),
                loop=0,
            )
            art = Artifact(name=out_file.name, type=ArtifactType.FILE, path=str(out_file), metadata={"backend": "pillow_webp"})
            return AgentResult.ok(
                message=f"Запись экрана сохранена ({len(frames)} кадров): {out_file.name}",
                created_files=[str(out_file)],
                artifacts=[art],
                data={"file_path": str(out_file), "frames": len(frames), "backend": "pillow_webp"},
            )

        out_file = Path(output_path) if output_path else (self.output_dir / f"screen_{uuid.uuid4().hex[:8]}.mp4")
        out_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            w, h = frames[0].size
            w = w - (w % 2)
            h = h - (h % 2)
            cnt = av_mod.open(str(out_file), mode="w")
            v_stream = cnt.add_stream("mpeg4", rate=rate)
            v_stream.width = max(2, w)
            v_stream.height = max(2, h)
            v_stream.pix_fmt = "yuv420p"
            for f_im in frames:
                if f_im.size != (v_stream.width, v_stream.height):
                    f_im = f_im.resize((v_stream.width, v_stream.height))
                vf = av_mod.VideoFrame.from_image(f_im)
                for pkt in v_stream.encode(vf):
                    cnt.mux(pkt)
            for pkt in v_stream.encode():
                cnt.mux(pkt)
            cnt.close()
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка сохранения записи экрана в MP4: {exc}")

        art = Artifact(name=out_file.name, type=ArtifactType.FILE, path=str(out_file), metadata={"backend": "pyav_mp4"})
        return AgentResult.ok(
            message=f"Запись экрана в MP4 сохранена ({len(frames)} кадров): {out_file.name}",
            created_files=[str(out_file)],
            artifacts=[art],
            data={"file_path": str(out_file), "frames": len(frames), "backend": "pyav_mp4"},
        )

    def run(self, context: AgentContext) -> AgentResult:
        if not self.validate_context(context):
            return AgentResult.fail(error="Некорректный контекст для VideoAgent.")
        if not self.enabled:
            return AgentResult.fail(error=f"Субагент '{self.name}' отключён.")

        meta = dict(context.metadata or {})
        action = str(meta.get("action") or "slideshow").strip().lower()
        if action == "slideshow":
            imgs = meta.get("images") or context.files
            return self.create_slideshow(
                images=imgs,
                audio_path=meta.get("audio_path"),
                seconds_per_slide=float(meta.get("seconds_per_slide", 3.0)),
                output_path=meta.get("output_path"),
                allow_webp_fallback=bool(meta.get("allow_webp_fallback", True)),
            )
        if action == "trim":
            src = meta.get("source") or (context.files[0] if context.files else "")
            return self.trim_video(
                source=src,
                start_sec=float(meta.get("start_sec", 0.0)),
                end_sec=float(meta.get("end_sec", 5.0)),
                output_path=meta.get("output_path"),
            )
        if action == "concat":
            return self.concat_videos(
                sources=meta.get("sources") or context.files,
                output_path=meta.get("output_path"),
            )
        if action == "record_screen":
            return self.record_screen(
                duration_sec=float(meta.get("duration_sec", 3.0)),
                fps=int(meta.get("fps", 5)),
                output_path=meta.get("output_path"),
                allow_webp_fallback=bool(meta.get("allow_webp_fallback", True)),
            )
        return AgentResult.fail(error=f"Неизвестное действие VideoAgent: '{action}'.")
