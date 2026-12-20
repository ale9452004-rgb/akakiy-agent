import base64
from concurrent.futures import ThreadPoolExecutor
import html
import logging
from pathlib import Path
import queue
import re
import threading
from typing import Any, Callable, Dict, Optional

from voice.cleaner import clean_for_speech
from voice.normalizer import normalize_text_for_speech

logger = logging.getLogger(__name__)

# Путь к локальной модели Silero по умолчанию
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SILERO_MODEL_PATH = PROJECT_ROOT / "models" / "silero" / "v4_ru.pt"
SILERO_SAMPLE_RATE = 48000
SILERO_SPEAKERS = ("eugene", "aidar", "baya", "kseniya", "xenia")
GEMINI_TTS_VOICES = ("Charon", "Orus", "Puck", "Fenrir", "Kore", "Aoede", "Zephyr")
DEFAULT_GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"
GEMINI_TTS_MODELS = ("gemini-2.5-flash-preview-tts", "gemini-3.1-flash-tts-preview")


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


class TextToSpeechEngine:
    """
    Потокобезопасный локальный движок озвучивания речи.
    Обрабатывает фразы через внутреннюю очередь в выделенном рабочем потоке.

    Основной движок (выбирается в AppSettings / «Настр.» → «ГОЛОС (TTS)»):
      - Gemini TTS (`gemini-2.5-flash-preview-tts` / `gemini-3.1-flash-tts-preview`) — живые актёрские голоса, 0 МБ VRAM, нативный PCM 24 кГц;
      - Silero TTS v4_ru (48 кГц, выбор дикторов: `eugene`, `aidar`, `baya`, `kseniya`, `xenia`, строго на CPU, резерв при 429/офлайн);
      - слот `custom_clone` (под будущее локальное клонирование Qwen3-TTS по своему .wav-образцу);
      - автоматический резервный откат: Gemini TTS -> Silero (48 кГц) -> Windows SAPI (Microsoft Pavel).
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
        gemini_model: Optional[str] = None,
        ref_audio: Optional[str] = None,
        ref_text: Optional[str] = None,
    ):
        self.voice_name_hint = (voice_name_hint or "eugene").lower()
        # Если передан масштаб WPM (> 10), нормализуем под SAPI (-10..+10)
        self.rate = -1 if rate > 10 else rate
        self.pitch = pitch
        self.model_path = Path(model_path) if model_path else DEFAULT_SILERO_MODEL_PATH

        # Загружаем параметры голоса из AppSettings (если не переданы явно)
        cfg_engine, cfg_voice, cfg_rate, cfg_pitch, cfg_gmodel, cfg_ref, cfg_ref_txt = self._read_app_voice_settings()
        self.tts_engine: str = str(engine or cfg_engine or "gemini_tts").strip().lower()
        self.tts_voice: str = str(tts_voice or cfg_voice or "Charon").strip()
        if self.tts_voice.lower() in SILERO_SPEAKERS:
            self.voice_name_hint = self.tts_voice.lower()
        self.tts_rate: str = str(tts_rate if tts_rate is not None else cfg_rate).strip() or "+0%"
        self.tts_pitch: str = str(tts_pitch if tts_pitch is not None else cfg_pitch).strip() or "+0Hz"
        raw_gm = str(gemini_model if gemini_model is not None else cfg_gmodel).strip()
        self.tts_gemini_model: str = raw_gm if raw_gm in GEMINI_TTS_MODELS else DEFAULT_GEMINI_TTS_MODEL
        self.tts_ref_audio: str = str(ref_audio if ref_audio is not None else cfg_ref).strip()
        self.tts_ref_text: str = str(ref_text if ref_text is not None else cfg_ref_txt).strip()

        self._queue = queue.Queue()
        self._stop_event = threading.Event()
        self._current_stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

        self._backend = "none"  # "gemini_tts", "silero", "custom_clone" или "sapi"
        self._silero_model = None
        self._speaker = None
        self._engine = None  # Алиас для обратной совместимости с тестами/моками
        self._current_stream = None
        self._silero_lock = threading.Lock()
        self.last_error: Optional[str] = None
        self.last_backend_used: Optional[str] = None
        self.on_audio_level: Optional[Callable[[float], None]] = None

        self.voice_name: str = "Инициализация..."
        self._is_speaking = False
        self._emit_audio_level(0.0)

        # 1. Инициализация выбранного движка (Silero грузится лениво при fallback из Gemini TTS)
        self._select_backend()

        # 2. Запуск рабочего потока обработки очереди
        self._start_worker()

    @staticmethod
    def _read_app_voice_settings():
        try:
            from tools.settings import get_app_settings
            s = get_app_settings()
            return (
                getattr(s, "tts_engine", "gemini_tts"),
                getattr(s, "tts_voice", "Charon"),
                getattr(s, "tts_rate", "+0%"),
                getattr(s, "tts_pitch", "+0Hz"),
                getattr(s, "tts_gemini_model", DEFAULT_GEMINI_TTS_MODEL),
                getattr(s, "tts_ref_audio", ""),
                getattr(s, "tts_ref_text", ""),
            )
        except Exception:
            return ("gemini_tts", "Charon", "+0%", "+0Hz", DEFAULT_GEMINI_TTS_MODEL, "", "")

    def _select_backend(self) -> None:
        eng = self.tts_engine
        if eng == "gemini_tts":
            self._backend = "gemini_tts"
            v = self.tts_voice if self.tts_voice in GEMINI_TTS_VOICES else "Charon"
            self.voice_name = f"Gemini TTS {v} ({self.tts_gemini_model})"
            return
        if eng in ("silero", "custom_clone"):
            if self._init_silero():
                return
        self._init_sapi_sync()

    def apply_settings(
        self,
        engine: Optional[str] = None,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        gemini_model: Optional[str] = None,
        ref_audio: Optional[str] = None,
        ref_text: Optional[str] = None,
    ) -> None:
        """Применяет новые настройки голоса на лету без перезапуска Акакия."""
        if engine is not None:
            raw_eng = str(engine).strip().lower()
            self.tts_engine = raw_eng if raw_eng in ("gemini_tts", "silero", "custom_clone", "sapi") else "gemini_tts"
        if voice is not None and str(voice).strip():
            self.tts_voice = str(voice).strip()
            if self.tts_voice.lower() in SILERO_SPEAKERS:
                self.voice_name_hint = self.tts_voice.lower()
        if rate is not None:
            self.tts_rate = str(rate).strip() or "+0%"
        if pitch is not None:
            self.tts_pitch = str(pitch).strip() or "+0Hz"
        if gemini_model is not None and str(gemini_model).strip():
            gm = str(gemini_model).strip()
            self.tts_gemini_model = gm if gm in GEMINI_TTS_MODELS else DEFAULT_GEMINI_TTS_MODEL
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
                # Прогреваем модель короткой фразой, чтобы первый ответ звучал за ~0.1–0.2 с
                try:
                    self._silero_model.apply_tts(text="ок.", speaker=speaker, sample_rate=SILERO_SAMPLE_RATE)
                except Exception:
                    pass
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

    def _emit_audio_level(self, level: float) -> None:
        cb = self.on_audio_level
        if cb is not None and callable(cb):
            try:
                cb(max(0.0, min(1.0, float(level))))
            except Exception:
                pass

    @staticmethod
    def _chunk_rms_level(chunk) -> float:
        try:
            import numpy as np
            arr = np.asarray(chunk, dtype="float32")
            if arr.size == 0:
                return 0.0
            rms = float(np.sqrt(np.mean(arr * arr)))
            return min(1.0, rms * 3.8)
        except Exception:
            return 0.0

    def _speak_gemini_tts(
        self,
        text: str,
        voice: Optional[str] = None,
        model: Optional[str] = None,
        on_start: Optional[Callable[[], None]] = None,
    ) -> None:
        """Синтезирует живую речь через Gemini TTS API (PCM 24 кГц) с предзагрузкой чанков."""
        import numpy as np
        import requests
        import sounddevice as sd
        from tools.secrets import get_secrets_manager

        api_key = (get_secrets_manager().get_secret("cloud_llm_api_key") or "").strip()
        if not api_key:
            raise RuntimeError("Не задан API-ключ Gemini в Windows DPAPI.")

        chosen_voice = str(voice or self.tts_voice or "Charon").strip()
        if chosen_voice not in GEMINI_TTS_VOICES:
            chosen_voice = "Charon"
        chosen_model = str(model or self.tts_gemini_model or DEFAULT_GEMINI_TTS_MODEL).strip()
        if chosen_model not in GEMINI_TTS_MODELS:
            chosen_model = DEFAULT_GEMINI_TTS_MODEL

        # Экономим квоту Gemini TTS RPM: короткие/средние ответы шлём 1 запросом (<= 480 симв.)
        clean = (text or "").strip()
        if len(clean) <= 480:
            chunks = [clean] if clean else []
        else:
            chunks = split_text_into_speech_chunks(clean, target_chunk_chars=480, max_chunk_chars=650)
        if not chunks:
            return

        alt_model = next((m for m in GEMINI_TTS_MODELS if m != chosen_model), chosen_model)
        model_order = [chosen_model] if alt_model == chosen_model else [chosen_model, alt_model]

        def _fetch_pcm(seg: str):
            payload = {
                "contents": [{"parts": [{"text": seg}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": chosen_voice}
                        }
                    },
                },
            }
            last_err = None
            for mdl in model_order:
                endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
                resp = requests.post(
                    endpoint,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                    timeout=20,
                )
                if resp.status_code != 200:
                    short_err = f"HTTP {resp.status_code}"
                    try:
                        err_obj = resp.json().get("error", {})
                        if err_obj.get("message"):
                            short_err = f"HTTP {resp.status_code}: {str(err_obj['message']).splitlines()[0][:120]}"
                    except Exception:
                        pass
                    last_err = RuntimeError(f"Gemini TTS ({mdl}) {short_err}")
                    continue
                data = resp.json()
                cands = data.get("candidates") or []
                cand = cands[0] if cands and isinstance(cands[0], dict) else {}
                parts = (cand.get("content") or {}).get("parts") or []
                inline = next((p.get("inlineData") for p in parts if isinstance(p, dict) and p.get("inlineData")), None)
                if not inline or not inline.get("data"):
                    reason = cand.get("finishReason") or "empty"
                    last_err = RuntimeError(f"Gemini TTS ({mdl}) вернул пустое аудио ({reason})")
                    continue
                mime = str(inline.get("mimeType") or "")
                rate_match = re.search(r"rate=(\d+)", mime)
                sr = int(rate_match.group(1)) if rate_match else 24000
                raw = base64.b64decode(inline["data"])
                audio = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
                return audio, sr
            raise last_err or RuntimeError("Gemini TTS не вернул аудио.")

        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Akakiy-GeminiTTS")
        pending_future = pool.submit(_fetch_pcm, chunks[0])
        stream = None
        current_sr = 0
        first_chunk = True
        try:
            for idx in range(len(chunks)):
                if self._current_stop_event.is_set() or self._stop_event.is_set():
                    break
                try:
                    audio_np, sr = pending_future.result()
                except Exception as exc:
                    if idx > 0:
                        self.last_error = f"Gemini TTS (чанк {idx + 1}/{len(chunks)}): {exc}"
                        logger.warning(self.last_error)
                        break
                    raise

                if self._current_stop_event.is_set() or self._stop_event.is_set():
                    break

                next_future = None
                if idx + 1 < len(chunks):
                    next_future = pool.submit(_fetch_pcm, chunks[idx + 1])

                if stream is None or current_sr != sr:
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass
                    stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32")
                    self._current_stream = stream
                    stream.start()
                    current_sr = sr

                if first_chunk:
                    first_chunk = False
                    if on_start and callable(on_start):
                        try:
                            on_start()
                        except Exception:
                            pass

                step = max(256, int(sr * 0.05))
                for pos in range(0, len(audio_np), step):
                    if self._current_stop_event.is_set() or self._stop_event.is_set():
                        break
                    seg = audio_np[pos : pos + step]
                    if self.on_audio_level is not None:
                        self._emit_audio_level(self._chunk_rms_level(seg))
                    stream.write(seg)

                pending_future = next_future
                if pending_future is None:
                    break

            if stream is not None and not self._current_stop_event.is_set() and not self._stop_event.is_set():
                tail = np.zeros(int(current_sr * 0.1), dtype="float32")
                stream.write(tail)
                stream.stop()
        finally:
            self._emit_audio_level(0.0)
            self._current_stream = None
            if stream is not None:
                try:
                    if self._current_stop_event.is_set() or self._stop_event.is_set():
                        stream.abort()
                    stream.close()
                except Exception:
                    pass
            if pending_future is not None and not pending_future.done():
                pending_future.cancel()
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
                    seg = audio_np[i : i + chunk_size]
                    if self.on_audio_level is not None:
                        self._emit_audio_level(self._chunk_rms_level(seg))
                    stream.write(seg)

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
            self._emit_audio_level(0.0)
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
                eff_engine = str((override or {}).get("engine") or self.tts_engine or "gemini_tts").strip().lower()
                eff_voice = str((override or {}).get("voice") or self.tts_voice or "Charon").strip()
                eff_gmodel = str((override or {}).get("gemini_model") or self.tts_gemini_model or DEFAULT_GEMINI_TTS_MODEL).strip()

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
                elif eff_engine == "gemini_tts":
                    try:
                        self.last_backend_used = "gemini_tts"
                        self._speak_gemini_tts(clean_text, voice=eff_voice, model=eff_gmodel, on_start=on_start)
                        self.last_error = None
                    except Exception as ex:
                        self.last_error = str(ex)
                        if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                            logger.warning(f"Сбой Gemini TTS ({ex}), автооткат на Silero 48 кГц.")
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
                elif eff_engine in ("silero", "custom_clone") or (self._backend == "silero" and self._silero_model):
                    if eff_engine == "custom_clone":
                        logger.info("Слот custom_clone пока без подключённого GPU-сервера Qwen3-TTS; используется Silero 48 кГц.")
                    if self._silero_model is None:
                        self._init_silero()
                    norm_text = normalize_text_for_speech(clean_text)
                    has_cyrillic = any("\u0400" <= c <= "\u04ff" for c in norm_text)
                    if self._silero_model is not None and has_cyrillic:
                        try:
                            speaker_hint = eff_voice.lower() if eff_voice.lower() in SILERO_SPEAKERS else self.voice_name_hint
                            self.last_backend_used = "silero"
                            self._speak_silero(norm_text, on_start=on_start, speaker_override=speaker_hint)
                            self.last_error = None
                        except Exception as ex:
                            self.last_error = f"Silero: {ex}"
                            if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                                logger.warning(f"Ошибка Silero ({ex}), fallback на SAPI для: {clean_text[:40]}")
                                if self._setup_sapi():
                                    self.last_backend_used = "sapi"
                                    self._speak_sapi(clean_text, on_start=on_start)
                    else:
                        if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                            if self._setup_sapi():
                                self.last_backend_used = "sapi"
                                self._speak_sapi(clean_text, on_start=on_start)
                else:
                    if not self._current_stop_event.is_set() and not self._stop_event.is_set():
                        if self._setup_sapi():
                            self.last_backend_used = "sapi"
                            self._speak_sapi(clean_text, on_start=on_start)

            except Exception as ex:
                logger.error(f"Ошибка воспроизведения речи: {ex}")
            finally:
                self._is_speaking = False
                self._emit_audio_level(0.0)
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
        self._emit_audio_level(0.0)

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def shutdown(self):
        """Корректно останавливает фоновый поток TTS."""
        self.stop()
        self._stop_event.set()
        self._queue.put(None)
