"""
Модуль мгновенных неблокирующих звуковых отбивок (VoiceCuePlayer) для голосового конвейера.
"""

from __future__ import annotations

import math
from pathlib import Path
import struct
import threading
from typing import Dict, Optional
import wave

from config import PROJECT_PATH

try:
    import winsound
except ImportError:
    winsound = None

CUES_DIR = PROJECT_PATH / "data" / "cache" / "cues"

CUE_SPECS = {
    "accepted": [(660, 0.065), (880, 0.075)],
    "done": [(587, 0.06), (784, 0.09)],
    "error": [(330, 0.09), (247, 0.12)],
}


def _generate_tone_wav(path: Path, notes: list[tuple[int, float]], sample_rate: int = 22050) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for freq, dur in notes:
        total = int(sample_rate * dur)
        fade = max(1, int(total * 0.18))
        for i in range(total):
            env = 1.0
            if i < fade:
                env = i / fade
            elif i > total - fade:
                env = (total - i) / fade
            sample = int(9000 * env * math.sin(2.0 * math.pi * freq * i / sample_rate))
            frames.extend(struct.pack("<h", max(-32767, min(32767, sample))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return path


class VoiceCuePlayer:
    """Проигрывает короткие кэшированные звуковые сигналы отклика без блокировки потока."""

    def __init__(self, enabled: bool = True, cache_dir: Optional[Path] = None):
        self.enabled = bool(enabled)
        self.cache_dir = Path(cache_dir) if cache_dir else CUES_DIR
        self._lock = threading.Lock()
        self._paths: Dict[str, Path] = {}

    def ensure_cues(self) -> Dict[str, Path]:
        with self._lock:
            for name, notes in CUE_SPECS.items():
                p = self.cache_dir / f"cue_{name}.wav"
                if not p.is_file():
                    _generate_tone_wav(p, notes)
                self._paths[name] = p
            return dict(self._paths)

    def play(self, cue_name: str = "accepted") -> bool:
        if not self.enabled or winsound is None:
            return False
        if cue_name not in CUE_SPECS:
            return False
        try:
            paths = self.ensure_cues()
            target = paths.get(cue_name)
            if not target or not target.is_file():
                return False
            winsound.PlaySound(str(target), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
        except Exception:
            return False
