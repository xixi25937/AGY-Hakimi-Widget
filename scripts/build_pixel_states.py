"""Build the 7-state animated pixel Hajimi GIF pack under assets/pixel-hakimi/.

Reuses cutout, scaling, connected-component sparkle separation, and FASTOCTREE
shared-palette GIF encoding from scripts/draw_pixel_hakimi.py.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.draw_pixel_hakimi import (  # noqa: E402
    ASSETS_DIR,
    BOTTOM_MARGIN,
    FIT_H,
    FIT_W,
    OUT_SIZE,
    build_shared_palette_frames,
    cutout_border_bfs,
    fit_to_canvas,
    split_character_and_sparkles,
)

STATES_OUT_DIR = ASSETS_DIR / "pixel-hakimi"

MANIFEST_TEMPLATE = {
    "canvas": [OUT_SIZE, OUT_SIZE],
    "head_box": [52, 20, 204, 148],
    "body_box": [60, 148, 196, 250],
    "states": {
        "idle": "idle.gif",
        "drag": "drag.gif",
        "move": "move.gif",
        "turn": "turn.gif",
        "click_tsundere": "click_tsundere.gif",
        "click_happy": "click_happy.gif",
        "click_shy": "click_shy.gif",
    },
    "move_stride_px": 140,
}


def split_horizontal_pair(cut: Image.Image) -> tuple[Image.Image, Image.Image]:
    """Split a 2-sprite horizontal sheet at the widest quiet column valley in [30%..70%]."""
    w, h = cut.size
    alpha = cut.split()[3].load()
    x0 = int(w * 0.30)
    x1 = int(w * 0.70)
    counts = [
        sum(1 for y in range(h) if alpha[x, y] > 24)
        for x in range(x0, x1)
    ]
    min_val = min(counts)
    if min_val > 12:
        raise RuntimeError(
            f"Pair sprites lack clean center gap (min_col_opaque={min_val} in [{x0}..{x1}])"
        )
    best_start = best_end = 0
    cur_start: int | None = None
    for i, c in enumerate(counts):
        if c == min_val:
            if cur_start is None:
                cur_start = i
            if (i - cur_start) >= (best_end - best_start):
                best_start, best_end = cur_start, i
        else:
            cur_start = None
    mid_x = x0 + (best_start + best_end) // 2
    print(f"  split_horizontal_pair: w={w} mid_x={mid_x} min_col_opaque={min_val} gap_px={best_end - best_start + 1}")
    return cut.crop((0, 0, mid_x, h)), cut.crop((mid_x, 0, w, h))


def fit_single(cut: Image.Image, bottom_margin: int = BOTTOM_MARGIN) -> Image.Image:
    """Tight-crop opaque pixels and fit into OUT_SIZE x OUT_SIZE with custom bottom headroom."""
    mask = cut.split()[3].point(lambda p: 255 if p > 16 else 0)
    bbox = mask.getbbox()
    if not bbox:
        raise RuntimeError("Cutout resulted in an empty image")
    cropped = cut.crop(bbox)
    cropped.thumbnail((FIT_W, FIT_H), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (OUT_SIZE, OUT_SIZE), (0, 0, 0, 0))
    ox = (OUT_SIZE - cropped.width) // 2
    oy = OUT_SIZE - bottom_margin - cropped.height
    canvas.paste(cropped, (ox, max(0, oy)), cropped)
    return canvas


def fit_pair_shared_scale(
    img_a: Image.Image,
    img_b: Image.Image,
    bottom_margin: int = BOTTOM_MARGIN,
) -> tuple[Image.Image, Image.Image]:
    """Fit two cropped sprites using one shared scale factor so frames never jitter in size."""
    crops = []
    for im in (img_a, img_b):
        mask = im.split()[3].point(lambda p: 255 if p > 16 else 0)
        bbox = mask.getbbox()
        if not bbox:
            raise RuntimeError("One frame of horizontal pair is empty after cutout")
        crops.append(im.crop(bbox))
    ca, cb = crops
    scale = min(FIT_W / max(ca.width, cb.width), FIT_H / max(ca.height, cb.height), 1.0)
    results = []
    for c in (ca, cb):
        nw = max(1, int(round(c.width * scale)))
        nh = max(1, int(round(c.height * scale)))
        resized = c.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (OUT_SIZE, OUT_SIZE), (0, 0, 0, 0))
        ox = (OUT_SIZE - nw) // 2
        oy = OUT_SIZE - bottom_margin - nh
        canvas.paste(resized, (ox, max(0, oy)), resized)
        results.append(canvas)
    return results[0], results[1]


def _composite_shifted(dst: Image.Image, layer: Image.Image, dx: int = 0, dy: int = 0) -> None:
    w, h = layer.size
    sx0 = max(0, -dx)
    sy0 = max(0, -dy)
    sx1 = min(w, w - dx)
    sy1 = min(h, h - dy)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    dst.alpha_composite(layer.crop((sx0, sy0, sx1, sy1)), (max(0, dx), max(0, dy)))


def _shift_canvas(layer: Image.Image, dx: int = 0, dy: int = 0) -> Image.Image:
    out = Image.new("RGBA", (OUT_SIZE, OUT_SIZE), (0, 0, 0, 0))
    _composite_shifted(out, layer, dx=dx, dy=dy)
    return out


def _save_gif(rgba_frames: list[Image.Image], durations: list[int], out_path: Path) -> None:
    gif_frames = build_shared_palette_frames(rgba_frames, alpha_cutoff=128)
    gif_frames[0].save(
        out_path,
        save_all=True,
        append_images=gif_frames[1:],
        duration=durations,
        loop=0,
        transparency=0,
        disposal=2,
        optimize=False,
    )
    print(f"  saved {out_path.name}: {len(gif_frames)} frames, {out_path.stat().st_size} bytes")


def _load_cutout(path: Path) -> Image.Image:
    with Image.open(path) as raw:
        return cutout_border_bfs(raw)


def write_states_sheet(state_samples: list[tuple[str, list[Image.Image]]], sheet_path: Path) -> None:
    """Save 7-row x 4-col sheet: (frame A light, frame A dark, frame B light, frame B dark)."""
    pad = 10
    label_w = 136
    fw, fh = OUT_SIZE, OUT_SIZE
    cols = 4
    total_w = label_w + cols * fw + (cols + 1) * pad
    total_h = len(state_samples) * fh + (len(state_samples) + 1) * pad
    sheet = Image.new("RGBA", (total_w, total_h), (242, 238, 252, 255))
    draw = ImageDraw.Draw(sheet)

    tile = 16
    for row_idx, (state_name, samples) in enumerate(state_samples):
        oy = pad + row_idx * (fh + pad)
        draw.text((14, oy + fh // 2 - 6), state_name, fill=(45, 33, 94, 255))
        for si in range(2):
            frame = samples[min(si, len(samples) - 1)]
            for mode in range(2):
                col_idx = si * 2 + mode
                ox = label_w + pad + col_idx * (fw + pad)
                if mode == 0:
                    for ty in range(0, fh, tile):
                        for tx in range(0, fw, tile):
                            c = (255, 255, 255, 255) if ((tx // tile) + (ty // tile)) % 2 == 0 else (224, 218, 240, 255)
                            draw.rectangle((ox + tx, oy + ty, ox + tx + tile - 1, oy + ty + tile - 1), fill=c)
                else:
                    draw.rectangle((ox, oy, ox + fw - 1, oy + fh - 1), fill=(30, 30, 46, 255))
                sheet.alpha_composite(frame, (ox, oy))

    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_path, "PNG")


def build_all(args: argparse.Namespace) -> None:
    STATES_OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. idle (neutral + blink)
    print("[idle]")
    base = fit_to_canvas(_load_cutout(args.ref))
    char_layer, left_sp, right_sp = split_character_and_sparkles(base)
    blink_base = fit_to_canvas(_load_cutout(args.idle_blink))
    blink_char, _, _ = split_character_and_sparkles(blink_base)

    idle_motion = [
        (0, 0, 0, False, 280),
        (-2, +2, -2, False, 200),
        (-4, +4, -4, False, 240),
        (-2, +2, -2, False, 200),
        (0, -2, +2, False, 280),
        (0, -1, +1, False, 260),
        (0, 0, 0, True, 130),
        (-1, +1, -1, True, 130),
        (0, 0, 0, False, 260),
        (-1, -1, +1, False, 240),
    ]
    idle_frames: list[Image.Image] = []
    idle_durs: list[int] = []
    for cdy, ldy, rdy, is_blink, dur in idle_motion:
        fr = Image.new("RGBA", (OUT_SIZE, OUT_SIZE), (0, 0, 0, 0))
        _composite_shifted(fr, blink_char if is_blink else char_layer, dy=cdy)
        _composite_shifted(fr, left_sp, dy=ldy)
        _composite_shifted(fr, right_sp, dy=rdy)
        idle_frames.append(fr)
        idle_durs.append(dur)
    _save_gif(idle_frames, idle_durs, STATES_OUT_DIR / "idle.gif")
    shutil.copy2(STATES_OUT_DIR / "idle.gif", ASSETS_DIR / "pixel-hakimi.gif")
    base.save(ASSETS_DIR / "pixel-hakimi.png", "PNG", optimize=True)

    # 2. drag
    print("[drag]")
    da_raw, db_raw = split_horizontal_pair(_load_cutout(args.drag_pair))
    drag_a, drag_b = fit_pair_shared_scale(da_raw, db_raw, bottom_margin=16)
    _save_gif(
        [drag_a, _shift_canvas(drag_a, dy=-3), drag_b, _shift_canvas(drag_b, dy=2)],
        [140, 120, 140, 120],
        STATES_OUT_DIR / "drag.gif",
    )

    # 3. move
    print("[move]")
    ma_raw, mb_raw = split_horizontal_pair(_load_cutout(args.move_pair))
    move_a, move_b = fit_pair_shared_scale(ma_raw, mb_raw, bottom_margin=BOTTOM_MARGIN)
    _save_gif(
        [move_a, _shift_canvas(move_a, dy=-4), move_b, _shift_canvas(move_b, dy=-4)],
        [130, 110, 130, 110],
        STATES_OUT_DIR / "move.gif",
    )

    # 4. turn
    print("[turn]")
    tl_raw, tr_raw = split_horizontal_pair(_load_cutout(args.turn_pair))
    turn_l, turn_r = fit_pair_shared_scale(tl_raw, tr_raw, bottom_margin=BOTTOM_MARGIN)
    _save_gif(
        [
            base,
            turn_l,
            _shift_canvas(turn_l, dy=-2),
            base,
            turn_r,
            _shift_canvas(turn_r, dy=-2),
            base,
            _shift_canvas(base, dy=-1),
        ],
        [320, 260, 260, 280, 260, 260, 240, 280],
        STATES_OUT_DIR / "turn.gif",
    )

    # 5. click_tsundere
    print("[click_tsundere]")
    tsun = fit_single(_load_cutout(args.click_tsundere))
    _save_gif(
        [
            _shift_canvas(tsun, dx=-2, dy=0),
            _shift_canvas(tsun, dx=2, dy=-3),
            _shift_canvas(tsun, dx=-2, dy=-2),
            _shift_canvas(tsun, dx=2, dy=0),
            _shift_canvas(tsun, dx=-1, dy=-2),
            tsun,
        ],
        [120, 110, 110, 120, 140, 180],
        STATES_OUT_DIR / "click_tsundere.gif",
    )

    # 6. click_happy
    print("[click_happy]")
    happy = fit_single(_load_cutout(args.click_happy), bottom_margin=12)
    _save_gif(
        [
            happy,
            _shift_canvas(happy, dy=-8),
            _shift_canvas(happy, dy=-12),
            _shift_canvas(happy, dy=-3),
            _shift_canvas(happy, dy=-7),
            happy,
        ],
        [110, 110, 130, 110, 110, 150],
        STATES_OUT_DIR / "click_happy.gif",
    )

    # 7. click_shy
    print("[click_shy]")
    shy = fit_single(_load_cutout(args.click_shy))
    _save_gif(
        [
            shy,
            _shift_canvas(shy, dx=-1, dy=-2),
            _shift_canvas(shy, dx=0, dy=-3),
            _shift_canvas(shy, dx=1, dy=-2),
            shy,
            _shift_canvas(shy, dy=-1),
        ],
        [180, 170, 180, 170, 180, 200],
        STATES_OUT_DIR / "click_shy.gif",
    )

    # Manifest
    mf_path = STATES_OUT_DIR / "manifest.json"
    mf_path.write_text(json.dumps(MANIFEST_TEMPLATE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Manifest saved: {mf_path}")

    # Verification sheet from decoded GIFs (2 representative frames each)
    if args.sheet is not None:
        sample_indices = {
            "idle": (0, 6),
            "drag": (0, 2),
            "move": (0, 2),
            "turn": (1, 4),
            "click_tsundere": (1, 5),
            "click_happy": (0, 2),
            "click_shy": (0, 2),
        }
        state_samples: list[tuple[str, list[Image.Image]]] = []
        for state_name, (ia, ib) in sample_indices.items():
            gpath = STATES_OUT_DIR / f"{state_name}.gif"
            with Image.open(gpath) as dec:
                pair = []
                for idx in (ia, ib):
                    dec.seek(min(idx, dec.n_frames - 1))
                    pair.append(dec.convert("RGBA"))
            state_samples.append((state_name, pair))
        write_states_sheet(state_samples, args.sheet)
        print(f"Sheet saved: {args.sheet} ({args.sheet.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 7-state pixel Hajimi GIF pack.")
    parser.add_argument("--ref", type=Path, required=True)
    parser.add_argument("--idle-blink", type=Path, required=True)
    parser.add_argument("--drag-pair", type=Path, required=True)
    parser.add_argument("--move-pair", type=Path, required=True)
    parser.add_argument("--turn-pair", type=Path, required=True)
    parser.add_argument("--click-tsundere", type=Path, required=True)
    parser.add_argument("--click-happy", type=Path, required=True)
    parser.add_argument("--click-shy", type=Path, required=True)
    parser.add_argument("--sheet", type=Path, default=None)
    build_all(parser.parse_args())


if __name__ == "__main__":
    main()
