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
PARTY_COLOR = QColor("#C8329B")
PARTY_BADGE_BG = QColor("#FFE8F5")
PARTY_BADGE_TEXT = QColor("#B42882")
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
    tail_space = 22.0 * s
    ell_rect = QRectF(
        bubble_rect.left() + stroke_w,
        bubble_rect.top() + stroke_w,
        bubble_rect.width() - stroke_w * 2,
        max(68.0, bubble_rect.height() - tail_space - stroke_w),
    )

    # Trailing small bubbles point toward mascot head
    # Normal (mascot on right): bubble is to upper-left, dots trail down-right
    # Flipped (mascot on left): bubble is to upper-right, dots trail down-left
    cx = ell_rect.center().x()
    by = ell_rect.bottom()
    direction = -1.0 if mascot_flipped else 1.0

    dot1 = QPointF(cx + direction * ell_rect.width() * 0.24, by + 7.5 * s)
    dot1_rx, dot1_ry = 8.0 * s, 5.5 * s
    dot2 = QPointF(cx + direction * ell_rect.width() * 0.36, by + 16.5 * s)
    dot2_rx, dot2_ry = 5.0 * s, 3.8 * s

    radius = min(ell_rect.height() * 0.36, 38.0 * s)

    # Soft shadow
    painter.setPen(Qt.NoPen)
    painter.setBrush(SHADOW_COLOR)
    painter.drawRoundedRect(ell_rect.translated(2.5 * s, 4.0 * s), radius, radius)
    painter.drawEllipse(dot1 + QPointF(2.0 * s, 3.0 * s), dot1_rx, dot1_ry)
    painter.drawEllipse(dot2 + QPointF(1.5 * s, 2.5 * s), dot2_rx, dot2_ry)

    # Rounded comic bubble body + dots with crisp deep star-purple border
    pen = QPen(OUTLINE_COLOR, stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(FILL_COLOR)

    body_path = QPainterPath()
    body_path.addRoundedRect(ell_rect, radius, radius)
    painter.drawPath(body_path)
    painter.drawEllipse(dot1, dot1_rx, dot1_ry)
    painter.drawEllipse(dot2, dot2_rx, dot2_ry)

    # Text area padding inside bubble
    pad_x = 16.0 * s
    pad_y = 9.0 * s
    inner = ell_rect.adjusted(pad_x, pad_y, -pad_x, -pad_y)

    if state.mode == "quote":
        _draw_quote_content(painter, inner, state, s)
    else:
        _draw_stat_content(painter, inner, state, s)

    painter.restore()


def _draw_badge(
    painter: QPainter,
    inner: QRectF,
    text: str,
    s: float,
    bg_color: QColor | None = None,
    text_color: QColor | None = None,
) -> float:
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
    painter.setBrush(bg_color or BADGE_BG)
    painter.drawRoundedRect(rect, bh / 2.0, bh / 2.0)
    painter.setPen(text_color or BADGE_TEXT)
    painter.drawText(rect, Qt.AlignCenter, text)
    painter.restore()
    return by + bh + 3.0 * s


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
    flags = int(Qt.AlignHCenter | Qt.TextWordWrap)
    font = _cute_font(px, bold=False)
    while px > 9:
        font = _cute_font(px, bold=False)
        needed_h = QFontMetricsF(font).boundingRect(text_rect.toRect(), flags, state.quote_text).height()
        if needed_h <= text_rect.height():
            break
        px -= 1
    painter.setFont(font)
    draw_flags = int((Qt.AlignVCenter if needed_h <= text_rect.height() else Qt.AlignTop) | Qt.AlignHCenter | Qt.TextWordWrap)
    _draw_soft_text(painter, text_rect, draw_flags, state.quote_text, HERO_COLOR, s)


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
        if state.mode == "party":
            cur_top = _draw_badge(painter, inner, state.badge, s, PARTY_BADGE_BG, PARTY_BADGE_TEXT)
        else:
            cur_top = _draw_badge(painter, inner, state.badge, s)

    avail = QRectF(inner.left(), cur_top, inner.width(), max(24.0, inner.bottom() - cur_top))
    y1 = avail.top()

    # Line 1: label measured dynamically
    f_label = _cute_font(max(9, int(11.0 * s)), bold=(state.mode == "turn_cost"))
    fm_label = QFontMetricsF(f_label)
    h_label = max(14.0 * s, fm_label.height() + 1.0 * s)
    painter.setFont(f_label)
    painter.setPen(SUB_COLOR)
    painter.drawText(QRectF(avail.left(), y1, avail.width(), h_label), Qt.AlignCenter, state.label)

    # Line 2: hero value (shrink if wider than bubble inner width)
    hero_px = max(12, int((18.0 if len(hero_text) <= 13 else 15.0) * s))
    min_hero_px = max(11, int(12.0 * s))
    f_hero = _cute_font(hero_px, bold=True)
    fm_hero = QFontMetricsF(f_hero)
    while hero_px > min_hero_px and fm_hero.horizontalAdvance(hero_text) > avail.width():
        hero_px -= 1
        f_hero = _cute_font(hero_px, bold=True)
        fm_hero = QFontMetricsF(f_hero)
    h_hero = max(21.0 * s, fm_hero.height() + 2.0 * s)
    painter.setFont(f_hero)
    hero_color = (
        PARTY_COLOR
        if state.mode == "party"
        else COST_COLOR
        if state.mode == "turn_cost"
        else HERO_COLOR
    )
    _draw_soft_text(
        painter,
        QRectF(avail.left(), y1 + h_label, avail.width(), h_hero),
        int(Qt.AlignCenter),
        hero_text,
        hero_color,
        s,
    )

    # Line 3: hint / reaction gets all remaining height and shrinks to fit without clipping
    y_hint = y1 + h_label + h_hero + 1.0 * s
    hint_rect = QRectF(avail.left(), y_hint, avail.width(), max(18.0 * s, avail.bottom() - y_hint))
    hint_px = max(9, int(10.5 * s))
    hint_flags = int(Qt.AlignHCenter | Qt.TextWordWrap)
    f_hint = _cute_font(hint_px, bold=False)
    needed_h = QFontMetricsF(f_hint).boundingRect(hint_rect.toRect(), hint_flags, state.hint).height()
    while hint_px > 8 and needed_h > hint_rect.height():
        hint_px -= 1
        f_hint = _cute_font(hint_px, bold=False)
        needed_h = QFontMetricsF(f_hint).boundingRect(hint_rect.toRect(), hint_flags, state.hint).height()
    painter.setFont(f_hint)
    painter.setPen(SUB_COLOR)
    draw_hint_flags = int((Qt.AlignVCenter if needed_h <= hint_rect.height() else Qt.AlignTop) | Qt.AlignHCenter | Qt.TextWordWrap)
    painter.drawText(hint_rect, draw_hint_flags, state.hint)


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
