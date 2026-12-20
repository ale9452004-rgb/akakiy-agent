"""
Локальный диктофон Акакия (VoiceRecorder) на базе sounddevice и стандартной библиотеки wave.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional, Union
import uuid
import wave

import numpy as np
import sounddevice as sd

from config import PROJECT_PATH

DEFAULT_AUDIO_DIR = PROJECT_PATH / "data" / "generated" / "audio"
SAMPLE_RATE = 44_100
MAX_RECORD_SECONDS = 30 * 60


class VoiceRecorder:
    """Потокобезопасный фоновый диктофон (WAV, 44.1 kHz, 16-bit PCM mono)."""

    def __init__(self, output_dir: Optional[Union[str, Path]] = None):
        self.output_dir = Path(output_dir) if output_dir else DEFAULT_AUDIO_DIR
        self._lock = threading.RLock()
        self._recording = False
        self._stop_event = threading.Event()
        self._chunks: List[np.ndarray] = []
        self._thread: Optional[threading.Thread] = None
        self._started_at: float = 0.0
        self._last_saved: Optional[Path] = None
        self._error: Optional[str] = None

    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start_recording(self, seconds: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            if self._recording:
                return {"success": False, "error": "Запись уже идёт."}

            dur_limit: Optional[float] = None
            if seconds is not None:
                try:
                    val = float(seconds)
                    if val <= 0 or val > MAX_RECORD_SECONDS:
                        return {"success": False, "error": f"Длительность должна быть от 1 до {MAX_RECORD_SECONDS} секунд."}
                    dur_limit = val
                except (TypeError, ValueError):
                    return {"success": False, "error": "Некорректная длительность записи."}

            self._chunks = []
            self._error = None
            self._last_saved = None
            self._stop_event.clear()
            self._recording = True
            self._started_at = time.time()

            self._thread = threading.Thread(
                target=self._record_worker,
                args=(dur_limit,),
                daemon=True,
                name="Akakiy-VoiceRecorder",
            )
            self._thread.start()
            msg = f"Запись голоса начата (лимит {int(dur_limit)} с)." if dur_limit else "Запись голоса начата."
            return {"success": True, "recording": True, "message": msg}

    def _record_worker(self, dur_limit: Optional[float]) -> None:
        def _callback(indata, frames, time_info, status):
            if self._stop_event.is_set():
                raise sd.CallbackStop()
            self._chunks.append(indata.copy())

        try:
            with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", callback=_callback):
                deadline = time.time() + dur_limit if dur_limit else None
                while not self._stop_event.is_set():
                    if deadline is not None and time.time() >= deadline:
                        break
                    self._stop_event.wait(0.1)
        except Exception as exc:
            self._error = str(exc)
        finally:
            self._flush_to_disk()

    def _flush_to_disk(self) -> Optional[Path]:
        with self._lock:
            self._recording = False
            if not self._chunks:
                return None
            try:
                self.output_dir.mkdir(parents=True, exist_ok=True)
                fname = f"rec_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
                out_path = (self.output_dir / fname).resolve()
                pcm = np.concatenate(self._chunks, axis=0)
                with wave.open(str(out_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(SAMPLE_RATE)
                    wf.writeframes(pcm.tobytes())
                self._last_saved = out_path
                return out_path
            except Exception as exc:
                self._error = str(exc)
                return None

    def stop_recording(self) -> Dict[str, Any]:
        thread_ref: Optional[threading.Thread] = None
        with self._lock:
            if not self._recording and self._thread is None and self._last_saved is None:
                return {"success": False, "error": "Активная запись не запущена."}
            self._stop_event.set()
            thread_ref = self._thread

        if thread_ref and thread_ref.is_alive():
            thread_ref.join(timeout=5.0)

        with self._lock:
            self._thread = None
            elapsed = round(max(0.0, time.time() - self._started_at), 2)
            if self._error and not self._last_saved:
                return {"success": False, "error": f"Ошибка записи звука: {self._error}"}
            if not self._last_saved or not self._last_saved.is_file():
                return {"success": False, "error": "Запись остановлена, но аудиоданные не были получены."}
            saved = self._last_saved
            return {
                "success": True,
                "created_files": [str(saved)],
                "duration_seconds": elapsed,
                "message": f"Голосовая запись сохранена: {saved.name} ({elapsed} с).",
            }


_global_recorder: Optional[VoiceRecorder] = None
_rec_lock = threading.Lock()


def get_voice_recorder() -> VoiceRecorder:
    global _global_recorder
    with _rec_lock:
        if _global_recorder is None:
            _global_recorder = VoiceRecorder()
        return _global_recorder


def start_voice_recording(seconds: Optional[int] = None) -> Dict[str, Any]:
    return get_voice_recorder().start_recording(seconds=seconds)


def stop_voice_recording() -> Dict[str, Any]:
    return get_voice_recorder().stop_recording()
