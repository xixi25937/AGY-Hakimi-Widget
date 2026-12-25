"""Manifest loading, head/body hit-zone mapping, and patrol helpers for pixel Hajimi."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

from .paths import PIXEL_STATES_DIR

PIXEL_STATE_NAMES: tuple[str, ...] = (
    "idle",
    "drag",
    "move",
    "turn",
    "click_tsundere",
    "click_happy",
    "click_shy",
    "listen",
)

DEFAULT_MANIFEST: dict[str, Any] = {
    "canvas": [256, 256],
    "head_box": [52, 20, 204, 148],
    "body_box": [60, 148, 196, 250],
    "states": {name: f"{name}.gif" for name in PIXEL_STATE_NAMES},
    "move_stride_px": 140,
}


def load_pixel_manifest(states_dir: Path | None = None) -> dict[str, Any]:
    """Load assets/pixel-hakimi/manifest.json safely, falling back to DEFAULT_MANIFEST."""
    target_dir = states_dir or PIXEL_STATES_DIR
    mf_path = target_dir / "manifest.json"
    merged = json.loads(json.dumps(DEFAULT_MANIFEST))
    try:
        if mf_path.is_file():
            raw = json.loads(mf_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in ("canvas", "head_box", "body_box", "move_stride_px"):
                    if key in raw:
                        merged[key] = raw[key]
                if isinstance(raw.get("states"), dict):
                    merged["states"] = {
                        str(k): str(v) for k, v in raw["states"].items() if k and v
                    }
    except Exception:
        pass
    return merged


def resolve_pixel_state_paths(states_dir: Path | None = None) -> dict[str, Path]:
    """Return {state_name: gif_path} for all existing state GIFs declared in manifest."""
    target_dir = states_dir or PIXEL_STATES_DIR
    mf = load_pixel_manifest(target_dir)
    out: dict[str, Path] = {}
    for name, rel in (mf.get("states") or {}).items():
        candidate = target_dir / str(rel)
        if candidate.is_file() and candidate.suffix.lower() == ".gif":
            out[str(name)] = candidate
    return out


def hit_zone(
    local_x: float,
    local_y: float,
    rect_x: float,
    rect_y: float,
    rect_w: float,
    rect_h: float,
    flipped: bool = False,
    manifest: dict[str, Any] | None = None,
) -> str:
    """Map a local widget pointer coordinate to 'head', 'body', or 'none'."""
    if rect_w <= 0.0 or rect_h <= 0.0:
        return "none"
    if not (rect_x <= local_x <= rect_x + rect_w and rect_y <= local_y <= rect_y + rect_h):
        return "none"
    mf = manifest or DEFAULT_MANIFEST
    cw, ch = mf.get("canvas") or (256, 256)
    cw_f = max(1.0, float(cw))
    ch_f = max(1.0, float(ch))
    nx = (local_x - rect_x) / rect_w
    ny = (local_y - rect_y) / rect_h
    if flipped:
        nx = 1.0 - nx
    cx = nx * cw_f
    cy = ny * ch_f

    hx0, hy0, hx1, hy1 = mf.get("head_box") or DEFAULT_MANIFEST["head_box"]
    if hx0 <= cx <= hx1 and hy0 <= cy <= hy1:
        return "head"
    bx0, by0, bx1, by1 = mf.get("body_box") or DEFAULT_MANIFEST["body_box"]
    if bx0 <= cx <= bx1 and by0 <= cy <= by1:
        return "body"
    # Outer edge fallback so clicks on wide hair curls or skirt lace still feel responsive
    return "head" if cy <= hy1 else "body"


def choose_patrol_target(
    cur_x: float,
    min_x: float,
    max_x: float,
    rng: random.Random | None = None,
) -> float:
    """Pick a new horizontal patrol target inside [min_x, max_x] away from cur_x."""
    lo = float(min_x)
    hi = float(max_x)
    if hi <= lo + 20.0:
        return (lo + hi) * 0.5
    chooser = rng or random
    cur = max(lo, min(hi, float(cur_x)))
    for _ in range(8):
        dist = chooser.uniform(160.0, 420.0)
        direction = chooser.choice((-1.0, 1.0))
        cand = max(lo, min(hi, cur + direction * dist))
        if abs(cand - cur) >= 120.0:
            return cand
    # Fall back to whichever side has more room
    return hi if (hi - cur) >= (cur - lo) else lo


def step_patrol_x(
    cur_x: float,
    target_x: float,
    speed_px_per_sec: float,
    dt: float,
) -> tuple[float, int, bool]:
    """Advance cur_x smoothly toward target_x. Returns (next_x, dir -1|0|1, arrived)."""
    diff = float(target_x) - float(cur_x)
    if abs(diff) <= 1.0:
        return float(target_x), 0, True
    step = max(0.0, float(speed_px_per_sec)) * max(0.0, float(dt))
    direction = 1 if diff > 0 else -1
    if step >= abs(diff):
        return float(target_x), direction, True
    return float(cur_x) + direction * step, direction, False


def choose_patrol_target_2d(
    cur_x: float,
    cur_y: float,
    min_x: float,
    max_x: float,
    min_y: float,
    max_y: float,
    rng: random.Random | None = None,
) -> tuple[float, float]:
    """Pick a 2D roaming target inside [min_x, max_x] x [min_y, max_y]."""
    lo_x, hi_x = float(min_x), max(float(min_x), float(max_x))
    lo_y, hi_y = float(min_y), max(float(min_y), float(max_y))
    cx = max(lo_x, min(hi_x, float(cur_x)))
    cy = max(lo_y, min(hi_y, float(cur_y)))
    chooser = rng or random
    for _ in range(12):
        dx = chooser.choice((-1.0, 1.0)) * chooser.uniform(160.0, 460.0)
        dy = chooser.uniform(-160.0, 160.0)
        tx = max(lo_x, min(hi_x, cx + dx))
        ty = max(lo_y, min(hi_y, cy + dy))
        if math.hypot(tx - cx, ty - cy) >= 160.0:
            return tx, ty
    corners = [(lo_x, lo_y), (hi_x, lo_y), (lo_x, hi_y), (hi_x, hi_y)]
    return max(corners, key=lambda pt: math.hypot(pt[0] - cx, pt[1] - cy))


def step_patrol_2d(
    cur_x: float,
    cur_y: float,
    target_x: float,
    target_y: float,
    speed_px_per_sec: float,
    dt: float,
) -> tuple[float, float, int, bool]:
    """Advance (cur_x, cur_y) smoothly toward target. Returns (nx, ny, dir -1|0|1, arrived)."""
    dx = float(target_x) - float(cur_x)
    dy = float(target_y) - float(cur_y)
    dist = math.hypot(dx, dy)
    if dist <= 1.0:
        return float(target_x), float(target_y), 0, True
    facing = -1 if dx < -0.5 else (1 if dx > 0.5 else 0)
    step = max(0.0, float(speed_px_per_sec)) * max(0.0, float(dt))
    if step >= dist:
        return float(target_x), float(target_y), facing, True
    ratio = step / dist
    return float(cur_x) + dx * ratio, float(cur_y) + dy * ratio, facing, False
