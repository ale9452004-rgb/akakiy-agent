import asyncio
from concurrent.futures import ThreadPoolExecutor
import ctypes
import html
import logging
import os
from pathlib import Path
import queue
import re
import tempfile
import threading
import time
from typing import Any, Callable, Dict, Optional

from voice.cleaner import clean_for_speech
from voice.normalizer import normalize_text_for_speech

logger = logging.getLogger(__name__)

# Путь к локальной модели Silero по умолчанию
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SILERO_MODEL_PATH = PROJECT_ROOT / "models" / "silero" / "v4_ru.pt"
SILERO_SAMPLE_RATE = 48000
SILERO_SPEAKERS = ("eugene", "aidar", "baya", "kseniya", "xenia")
EDGE_TTS_VOICES = ("ru-RU-DmitryNeural", "ru-RU-SvetlanaNeural")
_EDGE_RATE_RE = re.compile(r"^[+-]\d{1,3}%$")
_EDGE_PITCH_RE = re.compile(r"^[+-]\d{1,3}Hz$")


def _normalize_edge_rate(val: Any) -> str:
    raw = str(val or "+0%").strip()
    if _EDGE_RATE_RE.match(raw):
        return raw
    try:
        num = int(float(raw.replace("%", "")))
        num = max(-50, min(50, num))
        return f"{num:+d}%"
    except Exception:
        return "+0%"


def _normalize_edge_pitch(val: Any) -> str:
    raw = str(val or "+0Hz").strip()
    if _EDGE_PITCH_RE.match(raw):
        return raw
    try:
        num = int(float(raw.replace("Hz", "").replace("hz", "")))
        num = max(-50, min(50, num))
        return f"{num:+d}Hz"
    except Exception:
        return "+0Hz"


def _is_edge_tts_available() -> bool:
    try:
        import edge_tts  # noqa: F401
        return True
    except Exception:
        return False


def split_text_into_speech_chunks(
    text: str,
    target_chunk_chars: int = 350,
    max_chunk_chars: int = 500
) -> list[str]:
    """
    Разбивает длинный текст на безопасные и естественные для синтезатора Silero фрагменты:
    1. Сначала делит по границам предложений (. ! ? \n).
    2. Если отдельное предложение превышает max_chunk_chars, дробит его по пунктуации (, ; : —) или пробелам.
    3. Объединяет предложения в оптимальные порции размером ~250-400 символов.
    """
    text = text.strip()
    if not text:
        return []

    # 1. Разбиение по границам предложений
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    if not raw_sentences:
        raw_sentences = [text]

    # 2. Если предложение длиннее max_chunk_chars, делим по пунктуации внутри него
    refined_sentences = []
    for s in raw_sentences:
        if len(s) <= max_chunk_chars:
            refined_sentences.append(s)
        else:
            clauses = [c.strip() for c in re.split(r"(?<=[,;:—])\s+", s) if c.strip()]
            cur_clause = ""
            for c in clauses:
                if len(c) > max_chunk_chars:
                    words = c.split()
                    sub = ""
                    for w in words:
                        if len(sub) + len(w) + 1 <= max_chunk_chars:
                            sub = (sub + " " + w).strip()
                        else:
                            if sub:
                                refined_sentences.append(sub)
                            sub = w
                    if sub:
                        refined_sentences.append(sub)
                else:
                    if len(cur_clause) + len(c) + 1 <= target_chunk_chars:
                        cur_clause = (cur_clause + " " + c).strip()
                    else:
                        if cur_clause:
                            refined_sentences.append(cur_clause)
                        cur_clause = c
            if cur_clause:
                refined_sentences.append(cur_clause)

    # 3. Группировка предложений в сбалансированные блоки
    chunks = []
    current_chunk = ""
    for s in refined_sentences:
        if not current_chunk:
            current_chunk = s
        elif len(current_chunk) + len(s) + 1 <= target_chunk_chars:
            current_chunk += " " + s
        else:
            chunks.append(current_chunk)
            current_chunk = s
    if current_chunk:
        chunks.append(current_chunk)

    # 4. Проверка и нормализация граничной пунктуации каждого фрагмента
    final_chunks = []
    for i, ch in enumerate(chunks):
        ch = ch.strip()
        if not ch:
            continue
        if ch[-1] not in ".!?:;,-":
            ch += "." if i == len(chunks) - 1 else ","
        final_chunks.append(ch)

    return final_chunks


def _split_edge_chunks_fast(text: str) -> list[str]:
    """Разбивает текст для быстрого старта Edge TTS: первый чанк — короткое первое предложение."""
    clean = (text or "").strip()
    if not clean:
        return []
    m = re.match(r"^(.{12,140}?[.!?])\s+(.+)$", clean, flags=re.DOTALL)
    if m:
        head = m.group(1).strip()
        tail = split_text_into_speech_chunks(m.group(2).strip(), target_chunk_chars=220, max_chunk_chars=320)
        return [head] + tail
    return split_text_into_speech_chunks(clean, target_chunk_chars=220, max_chunk_chars=320)


class TextToSpeechEngine:
    """
    Потокобезопасный локальный движок озвучивания речи.
    Обрабатывает фразы через внутреннюю очередь в выделенном рабочем потоке.

    Основной движок (выбирается в AppSettings / «Настр.» → «ГОЛОС (TTS)»):
      - Edge TTS (`ru-RU-DmitryNeural`, `ru-RU-SvetlanaNeural`) — максимально живая речь без нагрузки на VRAM;
      - Silero TTS v4_ru (48 кГц, выбор дикторов: `eugene`, `aidar`, `baya`, `kseniya`, `xenia`, строго на CPU);
      - слот `custom_clone` (под будущее локальное клонирование Qwen3-TTS по своему .wav-образцу);
      - автоматический резервный откат: Edge TTS -> Silero (48 кГц) -> Windows SAPI (Microsoft Pavel).
    """

    def __init__(
        self,
        voice_name_hint: str = "eugene",
        rate: int = -1,
        pitch: int = -2,
        model_path: Optional[Path] = None,
        engine: Optional[str] = None,
        tts_voice: Optional[str] = None,
        tts_rate: Optional[str] = None,
        tts_pitch: Optional[str] = None,
        ref_audio: Optional[str] = None,
        ref_text: Optional[str] = None,
    ):
        self.voice_name_hint = (voice_name_hint or "eugene").lower()
        # Если передан масштаб WPM (> 10), нормализуем под SAPI (-10..+10)
        self.rate = -1 if rate > 10 else rate
        self.pitch = pitch
        self.model_path = Path(model_path) if model_path else DEFAULT_SILERO_MODEL_PATH

        # Загружаем параметры голоса из AppSettings (если не переданы явно)
        cfg_engine, cfg_voice, cfg_rate, cfg_pitch, cfg_ref, cfg_ref_txt = self._read_app_voice_settings()
        self.tts_engine: str = str(engine or cfg_engine or "edge_tts").strip().lower()
        self.tts_voice: str = str(tts_voice or cfg_voice or "ru-RU-DmitryNeural").strip()
        if self.tts_engine == "silero" and self.tts_voice.lower() in SILERO_SPEAKERS:
            self.voice_name_hint = self.tts_voice.lower()
        self.tts_rate: str = _normalize_edge_rate(tts_rate if tts_rate is not None else cfg_rate)
        self.tts_pitch: str = _normalize_edge_pitch(tts_pitch if tts_pitch is not None else cfg_pitch)
        self.tts_ref_audio: str = str(ref_audio if ref_audio is not None else cfg_ref).strip()
        self.tts_ref_text: str = str(ref_text if ref_text is not None else cfg_ref_txt).strip()

        self._queue = queue.Queue()
        self._stop_event = threading.Event()
        self._current_stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

        self._backend = "none"  # "edge_tts", "silero", "custom_clone" или "sapi"
        self._silero_model = None
        self._speaker = None
        self._engine = None  # Алиас для обратной совместимости с тестами/моками
        self._current_stream = None
        self._current_mci_alias: Optional[str] = None
        self._mci_counter = 0
        self._silero_lock = threading.Lock()
        self.last_error: Optional[str] = None
        self.last_backend_used: Optional[str] = None

        self.voice_name: str = "Инициализация..."
        self._is_speaking = False

        # 1. Инициализация выбранного движка (Silero загружается лениво при fallback)
        self._select_backend()

        # 2. Запуск рабочего потока обработки очереди
        self._start_worker()

    @staticmethod
    def _read_app_voice_settings():
        try:
            from tools.settings import get_app_settings
            s = get_app_settings()
            return (
                getattr(s, "tts_engine", "edge_tts"),
                getattr(s, "tts_voice", "ru-RU-DmitryNeural"),
                getattr(s, "tts_rate", "+0%"),
                getattr(s, "tts_pitch", "+0Hz"),
                getattr(s, "tts_ref_audio", ""),
                getattr(s, "tts_ref_text", ""),
            )
        except Exception:
            return ("edge_tts", "ru-RU-DmitryNeural", "+0%", "+0Hz", "", "")

    def _select_backend(self) -> None:
        eng = self.tts_engine
        if eng == "edge_tts" and _is_edge_tts_available():
            self._backend = "edge_tts"
            voice = self.tts_voice if self.tts_voice in EDGE_TTS_VOICES or "-" in self.tts_voice else "ru-RU-DmitryNeural"
            self.voice_name = f"Edge TTS {voice} (Neural)"
            return
        if eng == "custom_clone":
            if _is_edge_tts_available():
                self._backend = "edge_tts"
                self.voice_name = "Слот клонирования (временный Edge TTS)"
                return
        if eng in ("silero", "edge_tts", "custom_clone"):
            if self._init_silero():
                return
        self._init_sapi_sync()

    def apply_settings(
        self,
        engine: Optional[str] = None,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        ref_audio: Optional[str] = None,
        ref_text: Optional[str] = None,
    ) -> None:
        """Применяет новые настройки голоса на лету без перезапуска Акакия."""
        if engine is not None:
            self.tts_engine = str(engine).strip().lower() or "edge_tts"
        if voice is not None and str(voice).strip():
            self.tts_voice = str(voice).strip()
            if self.tts_voice.lower() in SILERO_SPEAKERS:
                self.voice_name_hint = self.tts_voice.lower()
        if rate is not None:
            self.tts_rate = _normalize_edge_rate(rate)
        if pitch is not None:
            self.tts_pitch = _normalize_edge_pitch(pitch)
        if ref_audio is not None:
            self.tts_ref_audio = str(ref_audio).strip()
        if ref_text is not None:
            self.tts_ref_text = str(ref_text).strip()
        self._select_backend()
        logger.info(f"TTS настройки применены: engine={self.tts_engine}, voice={self.tts_voice}, backend={self._backend}")

    def _start_worker(self):
        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._run_tts_loop,
            daemon=True,
            name="Akakiy-TTS-Worker"
        )
        self._worker_thread.start()

    def _init_silero(self) -> bool:
        """Загружает модель Silero TTS на CPU (48 кГц) и настраивает голос."""
        with self._silero_lock:
            if self._silero_model is not None:
                speaker = self.voice_name_hint if hasattr(self._silero_model, "speakers") and self.voice_name_hint in self._silero_model.speakers else "eugene"
                self.voice_name = f"Silero {speaker.capitalize()} (48 кГц CPU)"
                self._backend = "silero"
                return True
            if not self.model_path.exists():
                logger.info(f"Файл модели Silero не найден ({self.model_path}), активируется SAPI fallback.")
                return False
            try:
                import torch
                device = torch.device("cpu")
                self._silero_model = torch.package.PackageImporter(str(self.model_path)).load_pickle("tts_models", "model")
                self._silero_model.to(device)
                speaker = self.voice_name_hint if hasattr(self._silero_model, "speakers") and self.voice_name_hint in self._silero_model.speakers else "eugene"
                self.voice_name = f"Silero {speaker.capitalize()} (48 кГц CPU)"
                self._backend = "silero"
                logger.info(f"Инициализирован TTS: {self.voice_name}")
                return True
            except Exception as e:
                logger.warning(f"Не удалось загрузить Silero TTS: {e}. Переключение на SAPI fallback.")
                self._silero_model = None
                return False

    def _init_sapi_sync(self):
        """Определяет имя голоса для SAPI при создании, если Silero недоступен."""
        self._backend = "sapi"
        self.voice_name = "Microsoft Pavel (SAPI Fallback)"

    def _setup_sapi(self) -> bool:
        """Инициализирует или восстанавливает COM SpVoice в текущем рабочем потоке."""
        if self._speaker is not None:
            return True
        try:
            import win32com.client
            self._speaker = win32com.client.Dispatch("SAPI.SpVoice")
            if self._engine is None:
                self._engine = self._speaker

            selected_token = None
            # 1. Поиск в каталоге Windows OneCore (где расположен Microsoft Pavel)
            try:
                cat_onecore = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
                cat_onecore.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", False)
                tokens = cat_onecore.EnumerateTokens()
                for i in range(tokens.Count):
                    tok = tokens.Item(i)
                    desc = tok.GetDescription().lower()
                    if "pavel" in desc:
                        selected_token = tok
                        break

                if not selected_token:
                    for i in range(tokens.Count):
                        tok = tokens.Item(i)
                        desc = tok.GetDescription().lower()
                        if "russian" in desc or "ru-" in desc:
                            selected_token = tok
                            break
            except Exception as e:
                logger.debug(f"Каталог OneCore недоступен: {e}")

            # 2. Если в OneCore не найден, поиск в стандартном SAPI5 (fallback)
            if not selected_token:
                try:
                    for v in self._speaker.GetVoices():
                        desc = v.GetDescription().lower()
                        if "pavel" in desc or "russian" in desc or "irina" in desc:
                            selected_token = v
                            break
                except Exception as e:
                    logger.debug(f"Поиск в SAPI5 завершился с ошибкой: {e}")

            if selected_token:
                self._speaker.Voice = selected_token
                desc = selected_token.GetDescription()
                if self._backend == "sapi":
                    self.voice_name = f"{desc} (SAPI Fallback)"
            elif hasattr(self._speaker, "Voice"):
                desc = self._speaker.Voice.GetDescription()
                if self._backend == "sapi":
                    self.voice_name = f"{desc} (SAPI Fallback)"

            # Установка базовой скорости (-10..+10)
            try:
                self._speaker.Rate = self.rate
            except Exception:
                pass

            logger.info(f"SAPI SpVoice инициализирован: {self.voice_name} (rate={self.rate}, pitch={self.pitch})")
            return True

        except Exception as e:
            logger.warning(f"Не удалось инициализировать SAPI.SpVoice: {e}")
            self._speaker = None
            return False

    def _speak_edge_tts(
        self,
        text: str,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        on_start: Optional[Callable[[], None]] = None,
    ) -> None:
        """Синтезирует живую речь через Edge TTS (по фразам) и воспроизводит через Windows MCI."""
        import edge_tts

        chosen_voice = str(voice or self.tts_voice or "ru-RU-DmitryNeural").strip()
        if chosen_voice.lower() in SILERO_SPEAKERS or "-" not in chosen_voice:
            chosen_voice = "ru-RU-DmitryNeural"
        chosen_rate = _normalize_edge_rate(rate if rate is not None else self.tts_rate)
        chosen_pitch = _normalize_edge_pitch(pitch if pitch is not None else self.tts_pitch)

        chunks = _split_edge_chunks_fast(text)
        if not chunks:
            return

        mci = ctypes.windll.winmm.mciSendStringW
        err_fn = ctypes.windll.winmm.mciGetErrorStringW
        first_chunk = True

        def _download_chunk(seg: str) -> str:
            """Синтезирует один чанк Edge TTS во временный MP3 (с 1 автоповтором)."""
            tmp_fd, tmp_path = tempfile.mkstemp(prefix="akakiy_tts_", suffix=".mp3")
            os.close(tmp_fd)

            async def _synth():
                comm = edge_tts.Communicate(text=seg, voice=chosen_voice, rate=chosen_rate, pitch=chosen_pitch)
                await asyncio.wait_for(comm.save(tmp_path), timeout=25.0)

            last_exc = None
            try:
                for attempt in range(2):
                    if self._current_stop_event.is_set() or self._stop_event.is_set():
                        return ""
                    try:
                        asyncio.run(_synth())
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        if attempt == 0 and not self._current_stop_event.is_set() and not self._stop_event.is_set():
                            time.sleep(0.35)
                if last_exc is not None:
                    raise last_exc
                if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                    raise RuntimeError("Edge TTS вернул пустой аудиофайл.")
                return tmp_path
            except Exception:
                try:
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except OSError:
                    pass
                raise

        def _remove_file(path: str) -> None:
            if path:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass

        # Последовательно скачиваем строго по 1 чанку, но параллельно с воспроизведением предыдущего
        # (max_workers=1): ноль пауз между предложениями и без лишней нагрузки на WebSocket.
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Akakiy-EdgePrefetch")
        pending_future = pool.submit(_download_chunk, chunks[0])
        try:
            for idx in range(len(chunks)):
                if self._current_stop_event.is_set() or self._stop_event.is_set():
                    break

                try:
                    tmp_path = pending_future.result()
                except Exception as exc:
                    if idx > 0:
                        self.last_error = f"Edge TTS (чанк {idx + 1}/{len(chunks)}): {exc}"
                        logger.warning(self.last_error)
                        break
                    raise

                # Если остановлено во время загрузки — подчищаем файл и выходим
                if not tmp_path or self._current_stop_event.is_set() or self._stop_event.is_set():
                    _remove_file(tmp_path)
                    break

                # Запускаем загрузку следующего чанка, пока текущий играет
                next_future = None
                if idx + 1 < len(chunks) and not self._current_stop_event.is_set() and not self._stop_event.is_set():
                    next_future = pool.submit(_download_chunk, chunks[idx + 1])

                self._mci_counter += 1
                alias = f"akakiy_tts_{id(self)}_{self._mci_counter}"
                try:
                    open_rc = mci(f'open "{tmp_path}" type mpegvideo alias {alias}', None, 0, None)
                    if open_rc != 0:
                        ebuf = ctypes.create_unicode_buffer(256)
                        err_fn(open_rc, ebuf, 256)
                        raise RuntimeError(f"Ошибка открытия MP3 через Windows MCI ({open_rc}): {ebuf.value}")

                    self._current_mci_alias = alias
                    play_rc = mci(f"play {alias}", None, 0, None)
                    if play_rc != 0:
                        ebuf = ctypes.create_unicode_buffer(256)
                        err_fn(play_rc, ebuf, 256)
                        raise RuntimeError(f"Ошибка воспроизведения MP3 через Windows MCI ({play_rc}): {ebuf.value}")

                    if first_chunk:
                        first_chunk = False
                        if on_start and callable(on_start):
                            try:
                                on_start()
                            except Exception:
                                pass

                    buf = ctypes.create_unicode_buffer(64)
                    while not self._current_stop_event.is_set() and not self._stop_event.is_set():
                        mci(f"status {alias} mode", buf, 64, None)
                        mode = buf.value.strip().lower()
                        if mode in ("stopped", ""):
                            break
                        time.sleep(0.04)
                finally:
                    if self._current_mci_alias == alias:
                        self._current_mci_alias = None
                    try:
                        mci(f"stop {alias}", None, 0, None)
                        mci(f"close {alias}", None, 0, None)
                    except Exception:
                        pass
                    _remove_file(tmp_path)

                pending_future = next_future
                if pending_future is None:
                    break
        finally:
            if pending_future is not None:
                if not pending_future.done():
                    pending_future.cancel()
                elif not pending_future.cancelled():
                    try:
                        leftover = pending_future.result()
                        if leftover:
                            _remove_file(leftover)
                    except Exception:
                        pass
            pool.shutdown(wait=False, cancel_futures=True)

    def _speak_silero(
        self,
        text: str,
        on_start: Optional[Callable[[], None]] = None,
        speaker_override: Optional[str] = None,
    ):
        """
        Синтезирует речь через Silero на CPU (48 кГц) с безопасным разбиением на фрагменты
        и непрерывным потоковым выводом в sounddevice.OutputStream.
        """
        import sounddevice as sd
        sample_rate = SILERO_SAMPLE_RATE
        desired = (speaker_override or self.voice_name_hint or "eugene").lower()
        speaker = desired if hasattr(self._silero_model, "speakers") and desired in self._silero_model.speakers else "eugene"

        # Нормализация чисел, латиницы и технических символов перед синтезом Silero
        text = normalize_text_for_speech(text)
        chunks = split_text_into_speech_chunks(text)
        if not chunks:
            return

        stream = sd.OutputStream(samplerate=sample_rate, channels=1, dtype="float32")
        self._current_stream = stream
        chunk_size = 2400  # 50 мс порции при частоте 48 кГц
        first_chunk = True

        try:
            stream.start()
            total_chunks = len(chunks)
            for idx, chunk in enumerate(chunks):
                if self._current_stop_event.is_set() or self._stop_event.is_set():
                    break

                audio_tensor = self._silero_model.apply_tts(
                    text=chunk,
                    speaker=speaker,
                    sample_rate=sample_rate,
                    put_accent=True,
                    put_yo=True
                )

                if self._current_stop_event.is_set() or self._stop_event.is_set():
                    break

                if first_chunk:
                    first_chunk = False
                    if on_start and callable(on_start):
                        try:
                            on_start()
                        except Exception:
                            pass

                audio_np = audio_tensor.numpy()

                # К последнему фрагменту добавляем хвост тишины (~150 мс),
                # чтобы акустический спад последнего слога не срезался драйвером звуковой карты
                is_last_chunk = (idx == total_chunks - 1)
                if is_last_chunk:
                    import numpy as np
                    tail_silence = np.zeros(int(sample_rate * 0.15), dtype="float32")
                    audio_np = np.concatenate([audio_np, tail_silence])

                for i in range(0, len(audio_np), chunk_size):
                    if self._current_stop_event.is_set() or self._stop_event.is_set():
                        break
                    stream.write(audio_np[i : i + chunk_size])

                # Небольшая естественная пауза между чанками (~50 мс)
                if not is_last_chunk and not self._current_stop_event.is_set() and not self._stop_event.is_set():
                    import numpy as np
                    inter_chunk = np.zeros(int(sample_rate * 0.05), dtype="float32")
                    stream.write(inter_chunk)

            # Дожидаемся полного завершения воспроизведения всех буферов в динамики
            if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                stream.stop()

        except Exception:
            if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                raise
        finally:
            self._current_stream = None
            try:
                if self._current_stop_event.is_set() or self._stop_event.is_set():
                    stream.abort()
                stream.close()
            except Exception:
                pass

    def _speak_sapi(self, text: str, on_start: Optional[Callable[[], None]] = None):
        """Озвучивает текст через SAPI с модуляцией pitch и rate."""
        if not self._speaker or self._current_stop_event.is_set() or self._stop_event.is_set():
            return
        escaped = html.escape(text)
        xml_text = f'<pitch absmiddle="{self.pitch}"><rate speed="{self.rate}">{escaped}</rate></pitch>'
        if on_start and callable(on_start):
            try:
                on_start()
            except Exception:
                pass
        self._speaker.Speak(xml_text, 1 | 8)  # SVSFlagsAsync | SVSFIsXML

        while not self._current_stop_event.is_set() and not self._stop_event.is_set():
            if self._speaker.WaitUntilDone(50):
                break

    def _run_tts_loop(self):
        """Выполняется в выделенном потоке."""
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass

        if self._backend == "sapi":
            self._setup_sapi()

        while not self._stop_event.is_set():
            try:
                task = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue

            if task is None:
                break

            if len(task) == 4:
                text, on_start, on_finish, override = task
            else:
                text, on_start, on_finish = task
                override = None
            clean_text = clean_for_speech(text) if text else ""

            # Если текста нет или в нём нет ни одной буквы/цифры
            if not clean_text or not any(c.isalnum() for c in clean_text):
                self._queue.task_done()
                if on_finish and callable(on_finish):
                    try:
                        on_finish()
                    except Exception:
                        pass
                continue

            self._is_speaking = True
            self._current_stop_event.clear()

            try:
                eff_engine = str((override or {}).get("engine") or self.tts_engine or "edge_tts").strip().lower()
                eff_voice = str((override or {}).get("voice") or self.tts_voice or "ru-RU-DmitryNeural").strip()
                eff_rate = (override or {}).get("rate", self.tts_rate)
                eff_pitch = (override or {}).get("pitch", self.tts_pitch)

                # Если _engine был замокан в тестах с интерфейсом .say()
                if self._engine and hasattr(self._engine, "say"):
                    if on_start and callable(on_start):
                        try:
                            on_start()
                        except Exception:
                            pass
                    self._engine.say(clean_text)
                    if hasattr(self._engine, "runAndWait"):
                        self._engine.runAndWait()
                elif eff_engine == "custom_clone":
                    logger.info("Слот custom_clone пока без подключённого GPU-сервера Qwen3-TTS; используется резервный синтез.")
                    spoken = False
                    if _is_edge_tts_available() and not self._current_stop_event.is_set():
                        try:
                            self._speak_edge_tts(clean_text, voice=eff_voice, rate=eff_rate, pitch=eff_pitch, on_start=on_start)
                            spoken = True
                        except Exception as ex:
                            logger.warning(f"Edge TTS fallback из custom_clone не удался ({ex}), пробуем Silero.")
                    if not spoken and not self._current_stop_event.is_set():
                        if self._init_silero():
                            self._speak_silero(clean_text, on_start=on_start)
                        elif self._setup_sapi():
                            self._speak_sapi(clean_text, on_start=on_start)
                elif eff_engine == "edge_tts" and _is_edge_tts_available():
                    try:
                        self.last_backend_used = "edge_tts"
                        self._speak_edge_tts(clean_text, voice=eff_voice, rate=eff_rate, pitch=eff_pitch, on_start=on_start)
                        self.last_error = None
                    except Exception as ex:
                        self.last_error = f"Edge TTS: {ex}"
                        if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                            logger.warning(f"Ошибка Edge TTS ({ex}), автооткат на Silero 48 кГц для: {clean_text[:40]}")
                            if self._init_silero():
                                norm_text = normalize_text_for_speech(clean_text)
                                if any("\u0400" <= c <= "\u04ff" for c in norm_text):
                                    self.last_backend_used = "silero"
                                    self._speak_silero(norm_text, on_start=on_start)
                                elif self._setup_sapi():
                                    self.last_backend_used = "sapi"
                                    self._speak_sapi(clean_text, on_start=on_start)
                            elif self._setup_sapi():
                                self.last_backend_used = "sapi"
                                self._speak_sapi(clean_text, on_start=on_start)
                elif eff_engine == "silero" or (self._backend == "silero" and self._silero_model):
                    if self._silero_model is None:
                        self._init_silero()
                    norm_text = normalize_text_for_speech(clean_text)
                    has_cyrillic = any("\u0400" <= c <= "\u04ff" for c in norm_text)
                    if self._silero_model is not None and has_cyrillic:
                        try:
                            speaker_hint = eff_voice.lower() if eff_voice.lower() in SILERO_SPEAKERS else self.voice_name_hint
                            self._speak_silero(norm_text, on_start=on_start, speaker_override=speaker_hint)
                        except Exception as ex:
                            if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                                logger.warning(f"Ошибка Silero ({ex}), fallback на SAPI для: {clean_text[:40]}")
                                if self._setup_sapi():
                                    self._speak_sapi(clean_text, on_start=on_start)
                    else:
                        if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                            if self._setup_sapi():
                                self._speak_sapi(clean_text, on_start=on_start)
                else:
                    if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                        if self._setup_sapi():
                            self._speak_sapi(clean_text, on_start=on_start)

            except Exception as ex:
                logger.error(f"Ошибка воспроизведения речи: {ex}")
            finally:
                self._is_speaking = False
                self._queue.task_done()
                if on_finish and callable(on_finish):
                    try:
                        on_finish()
                    except Exception:
                        pass

        # Cleanup при завершении рабочего потока
        self._speaker = None
        self._engine = None
        try:
            import pythoncom
            pythoncom.CoUninitialize()
        except Exception:
            pass

    def speak(
        self,
        text: str,
        on_start: Optional[Callable[[], None]] = None,
        on_finish: Optional[Callable[[], None]] = None,
        override: Optional[Dict[str, Any]] = None,
    ):
        """
        Ставит текст в очередь на озвучивание.
        Не блокирует вызывающий поток.
        """
        if not text or not text.strip():
            if on_finish and callable(on_finish):
                on_finish()
            return

        if override:
            self._queue.put((text, on_start, on_finish, override))
        else:
            self._queue.put((text, on_start, on_finish))

    def stop(self):
        """Прерывает текущее воспроизведение и очищает очередь."""
        while not self._queue.empty():
            try:
                task = self._queue.get_nowait()
                self._queue.task_done()
                if task and len(task) >= 3:
                    pending_finish = task[2]
                    if pending_finish and callable(pending_finish):
                        try:
                            pending_finish()
                        except Exception:
                            pass
            except queue.Empty:
                break

        self._current_stop_event.set()

        # Windows MCI останавливает и закрывает свой alias внутри рабочего потока
        # по флагу _current_stop_event (вызов из чужого потока в winmm не надёжен).

        # Если воспроизводит sounddevice
        if hasattr(self, "_current_stream") and self._current_stream is not None:
            try:
                self._current_stream.abort()
            except Exception as e:
                logger.debug(f"TTS: ошибка abort sounddevice stream: {e}")

        try:
            import sounddevice as sd
            sd.stop()
        except Exception as e:
            logger.debug(f"TTS: ошибка sounddevice.stop(): {e}")

        # Если воспроизводит SAPI
        if self._speaker and self._is_speaking:
            try:
                # SVSFPurgeBeforeSpeak = 2, SVSFlagsAsync = 1
                self._speaker.Speak("", 2 | 1)
            except Exception as e:
                logger.debug(f"TTS: ошибка остановки SAPI speaker: {e}")

        if self._engine and hasattr(self._engine, "stop"):
            try:
                self._engine.stop()
            except Exception as e:
                logger.debug(f"TTS: ошибка остановки pyttsx3 engine: {e}")

        self._is_speaking = False

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def shutdown(self):
        """Корректно останавливает фоновый поток TTS."""
        self.stop()
        self._stop_event.set()
        self._queue.put(None)
