"""Comic speech bubble painter with starry-purple outline and rolling number animation."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
)


@dataclass
class BubbleState:
    visible: bool = False
    mode: str = "stat"  # "stat" | "quote" | "turn_cost" | "welcome"
    badge: str = ""
    label: str = ""
    hero: str = ""
    hint: str = ""
    quote_text: str = ""
    cost_bubble_active: bool = False
    # Rolling numeric animation support
    anim_prefix: str = ""
    anim_suffix: str = ""
    anim_decimals: int = 2
    anim_from: float = 0.0
    anim_to: float = 0.0
    anim_progress: float = 1.0  # 0..1


OUTLINE_COLOR = QColor("#3B2D7A")
FILL_COLOR = QColor(255, 255, 255, 250)
SHADOW_COLOR = QColor(59, 45, 122, 42)
BADGE_BG = QColor("#EFE9FF")
BADGE_TEXT = QColor("#5A42B8")
COST_COLOR = QColor("#D93B6E")
HERO_COLOR = QColor("#2D215E")
SUB_COLOR = QColor("#6C6390")
TEXT_SHADOW = QColor(139, 114, 224, 38)


def _cute_font(pixel_size: int, bold: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(["Arial Rounded MT", "Comic Sans MS", "幼圆", "YouYuan", "Microsoft YaHei UI"])
    font.setPixelSize(max(8, int(pixel_size)))
    font.setBold(bold)
    font.setStyleStrategy(QFont.PreferAntialias)
    font.setLetterSpacing(QFont.PercentageSpacing, 103.0)
    return font


def _draw_soft_text(
    painter: QPainter,
    rect: QRectF,
    flags: int,
    text: str,
    color: QColor,
    s: float,
) -> None:
    painter.setPen(TEXT_SHADOW)
    painter.drawText(rect.translated(0.8 * s, 1.2 * s), flags, text)
    painter.setPen(color)
    painter.drawText(rect, flags, text)


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def draw_speech_bubble(
    painter: QPainter,
    bubble_rect: QRectF,
    mascot_flipped: bool,
    state: BubbleState,
    scale: float = 1.0,
) -> None:
    """Draw a comic ellipse speech bubble with 2 trailing dots & text inside bubble_rect."""
    if not state.visible:
        return

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)

    s = max(0.6, min(2.2, scale))
    stroke_w = max(2.2, 2.8 * s)

    # Main ellipse leaves room below for trailing tail bubbles
    tail_space = 26.0 * s
    ell_rect = QRectF(
        bubble_rect.left() + stroke_w,
        bubble_rect.top() + stroke_w,
        bubble_rect.width() - stroke_w * 2,
        max(56.0, bubble_rect.height() - tail_space - stroke_w),
    )

    # Trailing small bubbles point toward mascot head
    # Normal (mascot on right): bubble is to upper-left, dots trail down-right
    # Flipped (mascot on left): bubble is to upper-right, dots trail down-left
    cx = ell_rect.center().x()
    by = ell_rect.bottom()
    direction = -1.0 if mascot_flipped else 1.0

    dot1 = QPointF(cx + direction * ell_rect.width() * 0.24, by + 9.0 * s)
    dot1_rx, dot1_ry = 8.5 * s, 6.0 * s
    dot2 = QPointF(cx + direction * ell_rect.width() * 0.36, by + 20.0 * s)
    dot2_rx, dot2_ry = 5.4 * s, 4.0 * s

    # Soft shadow
    painter.setPen(Qt.NoPen)
    painter.setBrush(SHADOW_COLOR)
    painter.drawRoundedRect(ell_rect.translated(2.5 * s, 4.0 * s), ell_rect.height() * 0.44, ell_rect.height() * 0.44)
    painter.drawEllipse(dot1 + QPointF(2.0 * s, 3.0 * s), dot1_rx, dot1_ry)
    painter.drawEllipse(dot2 + QPointF(1.5 * s, 2.5 * s), dot2_rx, dot2_ry)

    # Rounded comic bubble body + dots with crisp deep star-purple border
    pen = QPen(OUTLINE_COLOR, stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(FILL_COLOR)

    # Subtle rounded superellipse feels extra cute and fits Chinese text cleanly
    body_path = QPainterPath()
    radius = min(ell_rect.height() * 0.46, 56.0 * s)
    body_path.addRoundedRect(ell_rect, radius, radius)
    painter.drawPath(body_path)
    painter.drawEllipse(dot1, dot1_rx, dot1_ry)
    painter.drawEllipse(dot2, dot2_rx, dot2_ry)

    # Text area padding inside bubble
    pad_x = 18.0 * s
    pad_y = 12.0 * s
    inner = ell_rect.adjusted(pad_x, pad_y, -pad_x, -pad_y)

    if state.mode == "quote":
        _draw_quote_content(painter, inner, state, s)
    else:
        _draw_stat_content(painter, inner, state, s)

    painter.restore()


def _draw_badge(painter: QPainter, inner: QRectF, text: str, s: float) -> float:
    if not text:
        return inner.top()
    font = _cute_font(max(9, int(11.0 * s)), bold=True)
    painter.setFont(font)
    fm = QFontMetricsF(font)
    tw = fm.horizontalAdvance(text)
    th = fm.height()
    bw = min(inner.width(), tw + 14.0 * s)
    bh = th + 4.0 * s
    bx = inner.center().x() - bw / 2.0
    by = inner.top() + 1.0 * s
    rect = QRectF(bx, by, bw, bh)

    painter.save()
    painter.setPen(Qt.NoPen)
    painter.setBrush(BADGE_BG)
    painter.drawRoundedRect(rect, bh / 2.0, bh / 2.0)
    painter.setPen(BADGE_TEXT)
    painter.drawText(rect, Qt.AlignCenter, text)
    painter.restore()
    return by + bh + 5.0 * s


def _draw_quote_content(painter: QPainter, inner: QRectF, state: BubbleState, s: float) -> None:
    # No persona/category badge in speech bubbles; let the line speak naturally.
    text_rect = inner.adjusted(2.0 * s, 2.0 * s, -2.0 * s, -2.0 * s)
    length = len(state.quote_text)
    if length > 46:
        px = max(10, int(12.0 * s))
    elif length > 32:
        px = max(11, int(13.0 * s))
    else:
        px = max(12, int(14.5 * s))
    font = _cute_font(px, bold=False)
    painter.setFont(font)
    _draw_soft_text(painter, text_rect, int(Qt.AlignCenter | Qt.TextWordWrap), state.quote_text, HERO_COLOR, s)


def _draw_stat_content(painter: QPainter, inner: QRectF, state: BubbleState, s: float) -> None:
    # Compute hero display text (with rolling animation if active)
    if state.anim_progress < 1.0 and (state.anim_prefix or state.anim_suffix or state.anim_to != state.anim_from):
        eased = _ease_out_cubic(state.anim_progress)
        val = state.anim_from + (state.anim_to - state.anim_from) * eased
        hero_text = f"{state.anim_prefix}{val:.{state.anim_decimals}f}{state.anim_suffix}"
    else:
        hero_text = state.hero

    cur_top = inner.top()
    if state.badge:
        cur_top = _draw_badge(painter, inner, state.badge, s)

    avail = QRectF(inner.left(), cur_top, inner.width(), max(20.0, inner.bottom() - cur_top))
    y1 = avail.top()
    h_label = avail.height() * 0.25
    h_hero = avail.height() * 0.42
    h_hint = avail.height() * 0.33

    # Line 1: label
    f_label = _cute_font(max(9, int(11.5 * s)), bold=(state.mode == "turn_cost"))
    painter.setFont(f_label)
    painter.setPen(SUB_COLOR)
    painter.drawText(QRectF(avail.left(), y1, avail.width(), h_label), Qt.AlignCenter, state.label)

    # Line 2: hero value (auto shrink slightly if wide)
    hero_px = max(13, int((18.0 if len(hero_text) <= 13 else 14.5) * s))
    f_hero = _cute_font(hero_px, bold=True)
    painter.setFont(f_hero)
    _draw_soft_text(
        painter,
        QRectF(avail.left(), y1 + h_label, avail.width(), h_hero),
        int(Qt.AlignCenter),
        hero_text,
        COST_COLOR if state.mode == "turn_cost" else HERO_COLOR,
        s,
    )

    # Line 3: hint / reaction (wrapped)
    f_hint = _cute_font(max(8, int(10.5 * s)), bold=False)
    painter.setFont(f_hint)
    painter.setPen(SUB_COLOR)
    painter.drawText(
        QRectF(avail.left(), y1 + h_label + h_hero, avail.width(), h_hint),
        int(Qt.AlignCenter | Qt.TextWordWrap),
        state.hint,
    )


def draw_thinking_chip(painter: QPainter, anchor_rect: QRectF, text: str, phase: float, scale: float = 1.0) -> None:
    """Draw a compact floating sparkle pill while AGY is thinking."""
    s = max(0.6, min(2.2, scale))
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    font = _cute_font(max(9, int(11.0 * s)), bold=True)
    painter.setFont(font)
    fm = QFontMetricsF(font)
    tw = fm.horizontalAdvance(text)
    pw = tw + 18.0 * s
    ph = fm.height() + 8.0 * s
    bob = math.sin(phase * 3.0) * 2.5 * s
    px = anchor_rect.center().x() - pw / 2.0
    py = max(2.0, anchor_rect.top() - ph - 2.0 * s + bob)
    rect = QRectF(px, py, pw, ph)

    painter.setPen(QPen(OUTLINE_COLOR, max(1.5, 2.0 * s)))
    painter.setBrush(QColor(246, 241, 255, 246))
    painter.drawRoundedRect(rect, ph / 2.0, ph / 2.0)
    painter.setPen(BADGE_TEXT)
    painter.drawText(rect, Qt.AlignCenter, text)
    painter.restore()
