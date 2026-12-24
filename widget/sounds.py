"""Non-blocking WAV sound player with in-memory PCM volume scaling via winsound."""

from __future__ import annotations

import array
import io
import sys
import time
import wave
from pathlib import Path

from .paths import SOUNDS_DIR

if sys.platform == "win32":
    import winsound
else:
    winsound = None  # type: ignore[assignment]


SOUND_PRESETS: dict[str, str] = {
    "meow": "哈基米喵系",
    "star": "星光叮咚",
    "pop": "Q弹啵啵",
    "custom": "自定义 WAV",
}


def scale_wav_bytes(raw_wav: bytes, volume: float) -> bytes:
    """Scale 16-bit PCM WAV bytes by volume (0.0..1.0) in memory."""
    vol = max(0.0, min(1.0, float(volume)))
    if vol >= 0.999:
        return raw_wav
    with wave.open(io.BytesIO(raw_wav), "rb") as rf:
        params = rf.getparams()
        frames = rf.readframes(params.nframes)

    if params.sampwidth == 2:
        samples = array.array("h")
        samples.frombytes(frames)
        if sys.byteorder == "big":
            samples.byteswap()
        for i in range(len(samples)):
            v = int(samples[i] * vol)
            if v > 32767:
                v = 32767
            elif v < -32768:
                v = -32768
            samples[i] = v
        if sys.byteorder == "big":
            samples.byteswap()
        scaled_frames = samples.tobytes()
    elif params.sampwidth == 1:
        # 8-bit unsigned PCM centered at 128
        scaled_frames = bytes(
            max(0, min(255, int(128 + (b - 128) * vol))) for b in frames
        )
    else:
        scaled_frames = frames

    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setparams(params)
        wf.writeframes(scaled_frames)
    return out.getvalue()


class SoundPlayer:
    def __init__(self) -> None:
        self._raw_cache: dict[str, bytes] = {}
        self._scaled_cache: dict[tuple[str, int], bytes] = {}
        self._last_press_ts: float = 0.0
        self._last_play_ts: float = 0.0

    def _load_raw(self, path: Path) -> bytes | None:
        key = str(path)
        if key in self._raw_cache:
            return self._raw_cache[key]
        try:
            if not path.is_file():
                return None
            data = path.read_bytes()
            # Validate WAV header cheaply
            with wave.open(io.BytesIO(data), "rb") as wf:
                _ = wf.getnchannels()
            self._raw_cache[key] = data
            return data
        except Exception:
            return None

    def clear_cache(self) -> None:
        self._raw_cache.clear()
        self._scaled_cache.clear()

    def _resolve_path(self, kind: str, sound_set: str, custom_press: str = "", custom_release: str = "") -> Path:
        if kind == "turn_done":
            return SOUNDS_DIR / "turn_done.wav"
        if kind == "thinking":
            return SOUNDS_DIR / "thinking.wav"
        if sound_set == "custom":
            target = custom_press if kind == "press" else custom_release
            if target and Path(target).is_file():
                return Path(target)
            sound_set = "meow"
        if sound_set not in ("meow", "star", "pop"):
            sound_set = "meow"
        return SOUNDS_DIR / f"{sound_set}_{kind}.wav"

    def play(
        self,
        kind: str,
        sound_set: str = "meow",
        volume: float = 0.6,
        enabled: bool = True,
        custom_press: str = "",
        custom_release: str = "",
    ) -> bool:
        if not enabled or volume <= 0.01 or winsound is None:
            return False

        now = time.monotonic()
        # Overlap guard: prevent rapid double-click stutter & short press swallowing release
        if kind == "press":
            if now - self._last_press_ts < 0.06:
                return False
            self._last_press_ts = now
        elif kind == "release":
            if now - self._last_press_ts < 0.07:
                # Too soon after press; skip cutting off press chime harshly
                return False
        elif kind in ("thinking", "turn_done"):
            if now - self._last_play_ts < 0.25:
                return False

        path = self._resolve_path(kind, sound_set, custom_press, custom_release)
        raw = self._load_raw(path)
        if not raw:
            return False

        try:
            vol_pct = int(round(max(0.0, min(1.0, float(volume))) * 100))
            cache_key = (str(path), vol_pct)
            scaled = self._scaled_cache.get(cache_key)
            if scaled is None:
                scaled = scale_wav_bytes(raw, vol_pct / 100.0)
                self._scaled_cache[cache_key] = scaled
            flags = winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT
            winsound.PlaySound(scaled, flags)
            self._last_play_ts = now
            return True
        except Exception:
            return False
