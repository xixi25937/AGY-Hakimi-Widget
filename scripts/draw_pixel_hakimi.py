"""Convert the chosen pixel-art mini Hajimi image into crisp 256x256 PNG + animated GIF.

Pipeline (Candidate B — preserves exact silhouette, heterochromia, and delicate curls):
  1. Full-resolution border-BFS pure-white cutout with 2-pass edge despill (zero white halo
     on dark wallpapers/IDEs while keeping inner white ear fluff, eye catchlights, star
     hairpin, sleeves, and skirt lace fully opaque).
  2. Tight-crop and fit into 256x256 with top/bottom headroom for bounce animation.
  3. Connected-component separation of the two original outlined floating Gemini sparkles.
  4. 6-frame gentle idle float + opposite-phase sparkle bob saved to lossless/high-fidelity
     shared-palette GIF (`FASTOCTREE`, index 0 = transparent, preserves amber-gold eye).

Usage:
  python scripts/draw_pixel_hakimi.py <source_image> [--sheet <preview.png>]
"""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"

OUT_SIZE = 256
FIT_W = 240
FIT_H = 234
BOTTOM_MARGIN = 6


def is_bg_white(r: int, g: int, b: int) -> bool:
    return r > 230 and g > 230 and b > 230 and (max(r, g, b) - min(r, g, b)) < 24


def cutout_border_bfs(img: Image.Image) -> Image.Image:
    """Remove exterior white background with 2-pass soft despill (matching prepare_assets.py)."""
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

    for y in range(h):
        row = y * w
        for x in range(w):
            if is_bg[row + x]:
                px[x, y] = (0, 0, 0, 0)

    # Pass 1 boundary pixels touching exterior background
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
        if lum > 220 and sat < 32:
            new_a = max(0, min(255, int((252 - lum) / 32.0 * 140)))
            px[x, y] = (max(0, r - 45), max(0, g - 48), max(0, b - 35), new_a)
        elif lum > 175 and sat < 55:
            factor = 1.0 - (lum - 175) / 140.0 * 0.45
            new_a = max(120, min(255, int(a * factor + 90)))
            px[x, y] = (
                max(0, int(r * 0.88 - 10)),
                max(0, int(g * 0.86 - 12)),
                max(0, int(b * 0.92 - 4)),
                new_a,
            )

    # Pass 2 gentle cleanup for remaining white halo pixels touching feathered edge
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


def fit_to_canvas(cut: Image.Image) -> Image.Image:
    """Tight-crop opaque pixels and center on OUT_SIZE x OUT_SIZE with bounce headroom."""
    mask = cut.split()[3].point(lambda p: 255 if p > 16 else 0)
    bbox = mask.getbbox()
    if not bbox:
        raise RuntimeError("Cutout resulted in an empty image")
    cropped = cut.crop(bbox)
    cropped.thumbnail((FIT_W, FIT_H), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (OUT_SIZE, OUT_SIZE), (0, 0, 0, 0))
    ox = (OUT_SIZE - cropped.width) // 2
    oy = OUT_SIZE - BOTTOM_MARGIN - cropped.height
    canvas.paste(cropped, (ox, oy), cropped)
    return canvas


def split_character_and_sparkles(canvas: Image.Image) -> tuple[Image.Image, Image.Image, Image.Image]:
    """Separate main character and left/right floating sparkle islands via 8-neighbor BFS."""
    w, h = canvas.size
    px = canvas.load()
    vis = bytearray(w * h)
    comps: list[tuple[int, float, list[tuple[int, int]]]] = []

    for y in range(h):
        for x in range(w):
            idx = y * w + x
            if vis[idx] or px[x, y][3] <= 24:
                continue
            vis[idx] = 1
            q: deque[tuple[int, int]] = deque([(x, y)])
            pts: list[tuple[int, int]] = []
            sum_x = 0.0
            while q:
                cx, cy = q.popleft()
                pts.append((cx, cy))
                sum_x += cx
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < w and 0 <= ny < h:
                            nidx = ny * w + nx
                            if not vis[nidx] and px[nx, ny][3] > 24:
                                vis[nidx] = 1
                                q.append((nx, ny))
            comps.append((len(pts), sum_x / len(pts), pts))

    if not comps:
        return canvas, Image.new("RGBA", (w, h), (0, 0, 0, 0)), Image.new("RGBA", (w, h), (0, 0, 0, 0))

    comps.sort(key=lambda c: c[0], reverse=True)
    main_area, main_cx, main_pts = comps[0]

    # Assign main pixels + any tiny specks touching main area, and separate left/right sparkles
    char_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    left_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    right_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cpx, lpx, rpx = char_layer.load(), left_layer.load(), right_layer.load()

    for x, y in main_pts:
        cpx[x, y] = px[x, y]

    left_count = 0
    right_count = 0
    for area, cx, pts in comps[1:]:
        if area >= 20 and area < main_area * 0.08:
            target = lpx if cx < main_cx else rpx
            if cx < main_cx:
                left_count += 1
            else:
                right_count += 1
        else:
            target = cpx
        for x, y in pts:
            target[x, y] = px[x, y]

    # Preserve soft feathered alpha pixels (alpha <= 24) adjacent to opaque layer pixels
    for layer, l_dst in ((char_layer, cpx), (left_layer, lpx), (right_layer, rpx)):
        src_a = layer.split()[3].load()
        additions: list[tuple[int, int, tuple[int, int, int, int]]] = []
        for y in range(h):
            for x in range(w):
                if 0 < px[x, y][3] <= 24 and src_a[x, y] == 0:
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h and src_a[nx, ny] > 24:
                                additions.append((x, y, px[x, y]))
                                break
                        else:
                            continue
                        break
        for x, y, val in additions:
            l_dst[x, y] = val

    print(f"Components: main={main_area}px, left_sparkles={left_count}, right_sparkles={right_count}")
    return char_layer, left_layer, right_layer


def build_shared_palette_frames(rgba_frames: list[Image.Image], alpha_cutoff: int = 128) -> list[Image.Image]:
    """Convert RGBA frames to high-fidelity P-mode GIF frames (index 0 = transparent)."""
    color_set: set[tuple[int, int, int]] = set()
    opaque_samples: list[tuple[int, int, int]] = []
    for frame in rgba_frames:
        px = frame.load()
        w, h = frame.size
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if a >= alpha_cutoff:
                    color_set.add((r, g, b))
                    opaque_samples.append((r, g, b))

    if len(color_set) <= 255:
        unique_rgb = sorted(color_set)
    else:
        # FASTOCTREE preserves small rare hues (like the amber-gold right eye)
        side = max(1, int(len(opaque_samples) ** 0.5) + 1)
        strip = Image.new("RGB", (side, side), opaque_samples[0])
        spx = strip.load()
        for idx, rgb in enumerate(opaque_samples):
            spx[idx % side, idx // side] = rgb
        q_img = strip.quantize(
            colors=255,
            method=Image.Quantize.FASTOCTREE,
            dither=Image.Dither.NONE,
        )
        raw_pal = q_img.getpalette() or []
        seen: set[tuple[int, int, int]] = set()
        unique_rgb = []
        for i in range(255):
            rgb = (raw_pal[i * 3], raw_pal[i * 3 + 1], raw_pal[i * 3 + 2])
            if rgb not in seen:
                seen.add(rgb)
                unique_rgb.append(rgb)

    rgb_to_idx = {rgb: idx for idx, rgb in enumerate(unique_rgb, start=1)}
    flat_pal: list[int] = [0, 0, 0]
    for r, g, b in unique_rgb:
        flat_pal.extend([r, g, b])
    while len(flat_pal) < 256 * 3:
        flat_pal.extend([0, 0, 0])

    def _map_rgb(rgb: tuple[int, int, int]) -> int:
        hit = rgb_to_idx.get(rgb)
        if hit is not None:
            return hit
        r0, g0, b0 = rgb
        best_idx = 1
        best_dist = 10**9
        for i, (r, g, b) in enumerate(unique_rgb, start=1):
            d = (r - r0) ** 2 + (g - g0) ** 2 + (b - b0) ** 2
            if d < best_dist:
                best_dist = d
                best_idx = i
        rgb_to_idx[rgb] = best_idx
        return best_idx

    out_frames: list[Image.Image] = []
    for frame in rgba_frames:
        w, h = frame.size
        p_img = Image.new("P", (w, h), 0)
        p_img.putpalette(flat_pal)
        src = frame.load()
        dst = p_img.load()
        for y in range(h):
            for x in range(w):
                r, g, b, a = src[x, y]
                dst[x, y] = 0 if a < alpha_cutoff else _map_rgb((r, g, b))
        p_img.info["transparency"] = 0
        out_frames.append(p_img)
    return out_frames


def write_preview_sheet(frames: list[Image.Image], sheet_path: Path) -> None:
    """Save 2-row contact sheet: top row light checkerboard, bottom row dark IDE slate."""
    pad = 10
    fw, fh = frames[0].size
    total_w = len(frames) * fw + (len(frames) + 1) * pad
    total_h = 2 * fh + 3 * pad
    sheet = Image.new("RGBA", (total_w, total_h), (242, 238, 252, 255))
    draw = ImageDraw.Draw(sheet)

    tile = 16
    for i, frame in enumerate(frames):
        ox = pad + i * (fw + pad)
        oy0 = pad
        for ty in range(0, fh, tile):
            for tx in range(0, fw, tile):
                c = (255, 255, 255, 255) if ((tx // tile) + (ty // tile)) % 2 == 0 else (224, 218, 240, 255)
                draw.rectangle((ox + tx, oy0 + ty, ox + tx + tile - 1, oy0 + ty + tile - 1), fill=c)
        sheet.alpha_composite(frame, (ox, oy0))

        oy1 = pad * 2 + fh
        draw.rectangle((ox, oy1, ox + fw - 1, oy1 + fh - 1), fill=(30, 30, 46, 255))
        sheet.alpha_composite(frame, (ox, oy1))

    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_path, "PNG")


def generate_assets(src_path: Path, sheet_path: Path | None = None) -> tuple[Path, Path]:
    if not src_path.is_file():
        raise FileNotFoundError(f"Source image not found: {src_path}")
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    with Image.open(src_path) as raw:
        cut = cutout_border_bfs(raw)
    base = fit_to_canvas(cut)
    char_layer, left_sparkle, right_sparkle = split_character_and_sparkles(base)

    # (char_dy, left_sparkle_dy, right_sparkle_dy) — frame 0 is neutral
    motion = [
        (0,  0,  0),
        (-2, +2, -2),
        (-4, +4, -4),
        (-2, +2, -2),
        (0,  -2, +2),
        (0,  -1, +1),
    ]
    durations = [260, 180, 220, 180, 240, 280]

    def _composite_shifted(dst: Image.Image, layer: Image.Image, dy: int) -> None:
        if dy == 0:
            dst.alpha_composite(layer)
        elif dy < 0:
            dst.alpha_composite(layer.crop((0, -dy, OUT_SIZE, OUT_SIZE)), (0, 0))
        else:
            dst.alpha_composite(layer.crop((0, 0, OUT_SIZE, OUT_SIZE - dy)), (0, dy))

    rgba_frames: list[Image.Image] = []
    for cdy, ldy, rdy in motion:
        frame = Image.new("RGBA", (OUT_SIZE, OUT_SIZE), (0, 0, 0, 0))
        _composite_shifted(frame, char_layer, cdy)
        _composite_shifted(frame, left_sparkle, ldy)
        _composite_shifted(frame, right_sparkle, rdy)
        rgba_frames.append(frame)

    png_path = ASSETS_DIR / "pixel-hakimi.png"
    base.save(png_path, "PNG", optimize=True)

    gif_frames = build_shared_palette_frames(rgba_frames, alpha_cutoff=128)
    gif_path = ASSETS_DIR / "pixel-hakimi.gif"
    gif_frames[0].save(
        gif_path,
        save_all=True,
        append_images=gif_frames[1:],
        duration=durations,
        loop=0,
        transparency=0,
        disposal=2,
        optimize=False,
    )

    if sheet_path is not None:
        with Image.open(gif_path) as decoded:
            sheet_frames = []
            for i in range(decoded.n_frames):
                decoded.seek(i)
                sheet_frames.append(decoded.convert("RGBA"))
        write_preview_sheet(sheet_frames, sheet_path)

    return png_path, gif_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build crisp pixel-art mini Hajimi PNG & GIF from source image.")
    parser.add_argument("source", type=Path, help="Path to pixel-art sprite image.")
    parser.add_argument("--sheet", type=Path, default=None, help="Optional preview contact sheet output path.")
    args = parser.parse_args()
    png_path, gif_path = generate_assets(args.source, args.sheet)
    print(f"PNG: {png_path} ({png_path.stat().st_size} bytes)")
    print(f"GIF: {gif_path} ({gif_path.stat().st_size} bytes)")
    if args.sheet:
        print(f"Sheet: {args.sheet} ({args.sheet.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
