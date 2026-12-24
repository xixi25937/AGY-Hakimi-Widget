"""Prepare transparent mascot cutout, plugin logo, and synthesized WAV sound effects.

Uses border BFS flood-fill (never global color-key) so white eye highlights
and inner ear fluff remain fully opaque.
"""

from __future__ import annotations

import math
import os
import struct
import sys
import wave
from collections import deque
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"
SOUNDS_DIR = ASSETS_DIR / "sounds"

SAMPLE_RATE = 22050


def is_bg_white(r: int, g: int, b: int) -> bool:
    return r > 230 and g > 230 and b > 230 and (max(r, g, b) - min(r, g, b)) < 24


def cutout_border_bfs(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    visited = bytearray(w * h)
    is_bg = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()

    def try_seed(x: int, y: int) -> None:
        idx = y * w + x
        if visited[idx]:
            return
        visited[idx] = 1
        r, g, b, _ = px[x, y]
        if is_bg_white(r, g, b):
            is_bg[idx] = 1
            queue.append((x, y))

    for x in range(w):
        try_seed(x, 0)
        try_seed(x, h - 1)
    for y in range(h):
        try_seed(0, y)
        try_seed(w - 1, y)

    while queue:
        x, y = queue.popleft()
        if x > 0:
            try_seed(x - 1, y)
        if x + 1 < w:
            try_seed(x + 1, y)
        if y > 0:
            try_seed(x, y - 1)
        if y + 1 < h:
            try_seed(x, y + 1)

    # Clear confirmed background pixels
    for y in range(h):
        row = y * w
        for x in range(w):
            if is_bg[row + x]:
                px[x, y] = (0, 0, 0, 0)

    # Soft 1-2px edge anti-aliasing & white-halo despill on boundary pixels
    # Pass 1: direct neighbors of background
    # Pass 2: neighbors of pass-1 near-white edge pixels
    pass1_edges: list[tuple[int, int]] = []
    for y in range(h):
        row = y * w
        for x in range(w):
            idx = row + x
            if is_bg[idx]:
                continue
            near_bg = (
                (x > 0 and is_bg[idx - 1])
                or (x + 1 < w and is_bg[idx + 1])
                or (y > 0 and is_bg[idx - w])
                or (y + 1 < h and is_bg[idx + w])
            )
            if near_bg:
                pass1_edges.append((x, y))

    for x, y in pass1_edges:
        r, g, b, a = px[x, y]
        lum = (r + g + b) / 3.0
        sat = max(r, g, b) - min(r, g, b)
        # If pixel is bright and desaturated, feather alpha strongly and pull away from white
        if lum > 220 and sat < 32:
            new_a = max(0, min(255, int((252 - lum) / 32.0 * 140)))
            px[x, y] = (max(0, r - 45), max(0, g - 48), max(0, b - 35), new_a)
        elif lum > 175 and sat < 55:
            # Partial white fringe despill against purple-tinted lineart
            factor = 1.0 - (lum - 175) / 140.0 * 0.45
            new_a = max(120, min(255, int(a * factor + 90)))
            px[x, y] = (
                max(0, int(r * 0.88 - 10)),
                max(0, int(g * 0.86 - 12)),
                max(0, int(b * 0.92 - 4)),
                new_a,
            )

    # Pass 2: very soft cleanup for remaining white halo pixels touching low-alpha pixels
    alpha_snap = rgba.split()[3].load()
    for x, y in pass1_edges:
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if is_bg[idx]:
                    continue
                r, g, b, a = px[nx, ny]
                lum = (r + g + b) / 3.0
                sat = max(r, g, b) - min(r, g, b)
                if a > 200 and lum > 228 and sat < 24 and alpha_snap[x, y] < 120:
                    px[nx, ny] = (max(0, r - 25), max(0, g - 28), max(0, b - 18), 160)

    return rgba


def build_mascot_and_logo(src_image: Path) -> tuple[Path, Path]:
    if not src_image.exists():
        raise FileNotFoundError(f"Source image not found: {src_image}")

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    src = Image.open(src_image)
    cut = cutout_border_bfs(src)

    # Tight crop to visible pixels (alpha > 16)
    alpha = cut.split()[3]
    mask = alpha.point(lambda p: 255 if p > 16 else 0)
    bbox = mask.getbbox()
    if not bbox:
        raise RuntimeError("Cutout resulted in an empty image")

    left, top, right, bottom = bbox
    bw, bh = right - left, bottom - top
    pad = int(max(bw, bh) * 0.03)
    crop_box = (
        max(0, left - pad),
        max(0, top - pad),
        min(cut.width, right + pad),
        min(cut.height, bottom + pad),
    )
    cropped = cut.crop(crop_box)

    # Mascot: max 512px
    mascot = cropped.copy()
    mascot.thumbnail((512, 512), Image.Resampling.LANCZOS)
    mascot_path = ASSETS_DIR / "gemini-cat.png"
    mascot.save(mascot_path, "PNG", optimize=True)

    # Plugin logo: 256x256 square with ~10% transparent margin
    logo_size = 256
    inner = int(logo_size * 0.80)
    logo_art = cropped.copy()
    logo_art.thumbnail((inner, inner), Image.Resampling.LANCZOS)
    logo = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
    lx = (logo_size - logo_art.width) // 2
    ly = (logo_size - logo_art.height) // 2
    logo.paste(logo_art, (lx, ly), logo_art)
    logo_path = ASSETS_DIR / "logo.png"
    logo.save(logo_path, "PNG", optimize=True)

    return mascot_path, logo_path


def write_wav(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            clamped = max(-1.0, min(1.0, s))
            frames.extend(struct.pack("<h", int(clamped * 30000)))
        wf.writeframes(bytes(frames))


def synth_sweep(
    duration: float,
    f_start: float,
    f_end: float,
    amp: float = 0.5,
    attack: float = 0.008,
    release: float = 0.03,
    harmonics: tuple[tuple[float, float], ...] = ((1.0, 1.0),),
    vibrato_hz: float = 0.0,
    vibrato_depth: float = 0.0,
) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        u = i / max(1, n - 1)
        # Smooth ease curve for pitch glide
        freq = f_start + (f_end - f_start) * (u ** 0.85)
        if vibrato_hz > 0:
            freq *= 1.0 + vibrato_depth * math.sin(2.0 * math.pi * vibrato_hz * t)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        val = 0.0
        for mult, weight in harmonics:
            val += weight * math.sin(phase * mult)
        # Envelope with smooth cosine fade-in/out to prevent clicks
        env = 1.0
        if t < attack:
            env = 0.5 - 0.5 * math.cos(math.pi * t / attack)
        elif t > duration - release:
            rem = max(0.0, duration - t)
            env = 0.5 - 0.5 * math.cos(math.pi * rem / release)
        out.append(val * amp * env)
    return out


def synth_note(freq: float, duration: float, amp: float = 0.4, decay: float = 6.5) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    attack = 0.005
    release = min(0.03, duration * 0.25)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        val = (
            math.sin(2.0 * math.pi * freq * t) * 0.72
            + math.sin(2.0 * math.pi * freq * 2.0 * t) * 0.20
            + math.sin(2.0 * math.pi * freq * 3.0 * t) * 0.08
        )
        env = math.exp(-decay * t)
        if t < attack:
            env *= 0.5 - 0.5 * math.cos(math.pi * t / attack)
        if t > duration - release:
            rem = max(0.0, duration - t)
            env *= 0.5 - 0.5 * math.cos(math.pi * rem / release)
        out.append(val * amp * env)
    return out


def concat_with_offset(notes: list[tuple[float, list[float]]]) -> list[float]:
    total = 0
    for start_sec, buf in notes:
        end = int(start_sec * SAMPLE_RATE) + len(buf)
        if end > total:
            total = end
    out = [0.0] * total
    for start_sec, buf in notes:
        off = int(start_sec * SAMPLE_RATE)
        for i, v in enumerate(buf):
            out[off + i] += v
    peak = max((abs(x) for x in out), default=1.0)
    if peak > 0.92:
        scale = 0.92 / peak
        out = [x * scale for x in out]
    return out


def build_sounds() -> list[Path]:
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    specs: dict[str, list[float]] = {
        # Cute rising/falling cat-chirp tones
        "meow_press.wav": synth_sweep(
            0.13,
            520,
            920,
            amp=0.32,
            attack=0.01,
            release=0.04,
            harmonics=((1.0, 0.78), (2.0, 0.16), (3.0, 0.06)),
            vibrato_hz=26,
            vibrato_depth=0.025,
        ),
        "meow_release.wav": synth_sweep(
            0.15,
            880,
            560,
            amp=0.30,
            attack=0.008,
            release=0.055,
            harmonics=((1.0, 0.75), (2.0, 0.18), (3.0, 0.07)),
            vibrato_hz=20,
            vibrato_depth=0.02,
        ),
        # Crystalline chime harmonics
        "star_press.wav": concat_with_offset([
            (0.0, synth_note(1046.5, 0.18, amp=0.45, decay=11.0)),
            (0.03, synth_note(1568.0, 0.20, amp=0.25, decay=12.0)),
        ]),
        "star_release.wav": concat_with_offset([
            (0.0, synth_note(1318.5, 0.18, amp=0.40, decay=11.0)),
            (0.03, synth_note(1975.5, 0.24, amp=0.28, decay=9.5)),
        ]),
        # Bouncy Q-弹 bubble pop
        "pop_press.wav": synth_sweep(
            0.09,
            260,
            680,
            amp=0.52,
            attack=0.004,
            release=0.028,
            harmonics=((1.0, 0.92), (2.0, 0.08)),
        ),
        "pop_release.wav": synth_sweep(
            0.10,
            620,
            340,
            amp=0.46,
            attack=0.004,
            release=0.035,
            harmonics=((1.0, 0.90), (2.0, 0.10)),
        ),
        # Cheerful 3-note starry arpeggio (C6 - E6 - G6)
        "turn_done.wav": concat_with_offset([
            (0.00, synth_note(1046.5, 0.28, amp=0.42, decay=7.5)),
            (0.08, synth_note(1318.5, 0.30, amp=0.42, decay=7.0)),
            (0.16, synth_note(1568.0, 0.42, amp=0.45, decay=5.2)),
            (0.16, synth_note(2093.0, 0.35, amp=0.18, decay=7.0)),
        ]),
        # Soft single sparkle ping
        "thinking.wav": concat_with_offset([
            (0.00, synth_note(1760.0, 0.22, amp=0.28, decay=13.0)),
            (0.015, synth_note(2637.0, 0.18, amp=0.12, decay=16.0)),
        ]),
    }

    for fname, samples in specs.items():
        out = SOUNDS_DIR / fname
        write_wav(out, samples)
        generated.append(out)
    return generated


def main() -> None:
    src_arg = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MASCOT_SRC", "").strip()
    if src_arg:
        mascot_path, logo_path = build_mascot_and_logo(Path(src_arg))
        print(f"Mascot: {mascot_path} ({mascot_path.stat().st_size} bytes)")
        print(f"Logo:   {logo_path} ({logo_path.stat().st_size} bytes)")
    else:
        print("Skipping mascot cutout (pass image path as CLI arg or MASCOT_SRC env var to regenerate).")
    sounds = build_sounds()
    for s in sounds:
        print(f"Sound:  {s.name} ({s.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
