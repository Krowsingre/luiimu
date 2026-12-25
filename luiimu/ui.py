"""The monochrome glass widget and integrated settings interface.

Everything is painted here (no font icons, no images except the bundled
Echolume font) so it looks the same on every machine. Sizes come from the
concept artwork; SCALE resizes the whole interface at once.
"""
from __future__ import annotations

import math
import random
import threading
import time
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QPointF, QRectF, QSize,
                            QStandardPaths, QStringListModel, Qt, QTime, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QGuiApplication, QIcon,
                           QImage, QImageReader,
                           QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import (QApplication, QCompleter, QFileDialog, QLineEdit, QMenu, QSpinBox,
                               QTimeEdit,
                               QWidget)

from . import wallpapers
from .core import APP_VERSION, DARK, GLASS_COLORS, LIGHT, log, resource
from .glass_motion import GlassFrame, frame_at

SCALE = 1.0          # 1.0 = the concept's pixel sizes; 0.9 makes everything 10% smaller
MARGIN = 18          # transparent border around each glass card, for the shadow
FAMILY = "Echolume"


def u(v: float) -> float:
    return v * SCALE


def ui(v: float) -> int:
    return round(v * SCALE)


def load_fonts() -> None:
    """Register the bundled Echolume weights; fall back to Segoe UI if they fail."""
    global FAMILY
    folder = resource("fonts")
    loaded = False
    for path in sorted(folder.glob("*.ttf")) if folder.exists() else []:
        if QFontDatabase.addApplicationFont(str(path)) >= 0:
            loaded = True
    if not loaded:
        log.warning("Echolume font not found in %s; using Segoe UI", folder)
        FAMILY = "Segoe UI"


def font(px: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(FAMILY)
    f.setFamilies([FAMILY, "Segoe UI", "sans-serif"])
    f.setPixelSize(max(6, round(u(px))))
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


# Hue (degrees) for each glass colour; mono has none.
HUES = {"red": 356, "orange": 26, "yellow": 48, "green": 140, "blue": 212, "indigo": 236,
        "violet": 276}


def hsl(h: float, s: float, l: float, a: int = 255) -> QColor:
    return QColor.fromHslF((h % 360) / 360, s, l, a / 255)


class Mono:
    """Colours for one appearance of the glass: light or dark, mono or tinted.

    A colour keeps the same hue in both modes: pale, bright glass in light mode and
    deep glass in dark mode.
    """

    def __init__(self, night: bool, color: str = "mono"):
        self.night, self.color = night, color
        if night:
            self.base = ("#343436", "#1E1E20")
            self.alpha = 236
            self.text = QColor("#F4F4F5")
            self.sub = QColor("#BDBDC1")
            self.divider = QColor(255, 255, 255, 48)
            self.edge_outer = QColor(255, 255, 255, 150)
            self.edge_inner = QColor(255, 255, 255, 34)
            self.shadow = QColor(0, 0, 0, 60)
            self.mottle = [QColor(255, 255, 255, 14), QColor(0, 0, 0, 40)]
            self.sheen = QColor(255, 255, 255, 34)
            self.hover = QColor(255, 255, 255, 22)
            self.field = QColor(0, 0, 0, 70)
            self.field_edge = QColor(255, 255, 255, 120)
        else:
            self.base = ("#FBFBFC", "#ECECEE")
            self.alpha = 242
            self.text = QColor("#161617")
            self.sub = QColor("#5F5F63")
            self.divider = QColor(0, 0, 0, 34)
            self.edge_outer = QColor(0, 0, 0, 46)
            self.edge_inner = QColor(255, 255, 255, 235)
            self.shadow = QColor(20, 20, 30, 34)
            self.mottle = [QColor(0, 0, 0, 15), QColor(255, 255, 255, 140)]
            self.sheen = QColor(255, 255, 255, 150)
            self.hover = QColor(0, 0, 0, 14)
            self.field = QColor(255, 255, 255, 200)
            self.field_edge = QColor(0, 0, 0, 52)
        # Buttons: the selected one is filled; the rest are plain glass.
        if night:
            self.fill = ((0, QColor("#FFFFFF")), (1, QColor("#DADADC")))
            self.fill_label = QColor("#111112")
            self.pill = (QColor(40, 40, 42, 200), QColor(18, 18, 20, 200))
            self.pill_edge = QColor(255, 255, 255, 215)
        else:
            self.fill = ((0, QColor("#3C3C3E")), (0.5, QColor("#161617")), (1, QColor("#0A0A0B")))
            self.fill_label = QColor("#FFFFFF")
            self.pill = (QColor(255, 255, 255, 250), QColor(240, 240, 242, 250))
            self.pill_edge = QColor(0, 0, 0, 105)
        if color in HUES:
            self._tint(HUES[color])

    def _tint(self, h: float):
        if self.night:
            self.base = (hsl(h, .42, .25).name(), hsl(h, .48, .12).name())
            self.text = hsl(h, .35, .96)
            self.sub = hsl(h, .25, .78)
            self.mottle = [hsl(h, .6, .7, 16), hsl(h, .5, .05, 44)]
            self.sheen = hsl(h, .5, .85, 34)
            self.field = hsl(h, .5, .06, 80)
            self.fill = ((0, hsl(h, .75, .93)), (1, hsl(h, .55, .80)))
            self.fill_label = hsl(h, .6, .12)
            self.pill = (hsl(h, .4, .2, 200), hsl(h, .45, .09, 200))
        else:
            self.base = (hsl(h, .75, .96).name(), hsl(h, .55, .88).name())
            self.text = hsl(h, .45, .10)
            self.sub = hsl(h, .25, .36)
            self.mottle = [hsl(h, .5, .3, 15), hsl(h, .8, .98, 140)]
            self.sheen = hsl(h, .8, .98, 150)
            self.field = hsl(h, .7, .98, 200)
            self.fill = ((0, hsl(h, .5, .36)), (.5, hsl(h, .6, .22)), (1, hsl(h, .65, .14)))
            self.fill_label = hsl(h, .4, .98)
            self.pill = (hsl(h, .8, .985, 250), hsl(h, .5, .93, 250))


def _qc(hex_color: str | None, fallback: QColor, alpha: int = 255) -> QColor:
    c = QColor(hex_color) if hex_color else QColor(fallback)
    if not c.isValid():
        c = QColor(fallback)
    c.setAlpha(alpha)
    return c


class ThemeGlass(Mono):
    """A theme pack's look. One palette for both modes, as its concept board shows:
    tinted glass, a coloured edge glow, and its own colours for each kind of button.
    Missing colours fall back to dark mono glass."""

    def __init__(self, night: bool, palette: dict, slug: str = "theme"):
        super().__init__(True, "mono")
        self.mode_night = night                  # the Windows mode, for anything that cares
        self.color = "theme:" + slug
        c = palette.get
        mono = Mono(True)
        top = _qc(c("panel_fill_top"), QColor(mono.base[0]))
        bottom = _qc(c("panel_fill_bottom"), QColor(mono.base[1]))
        self.base = (top.name(), bottom.name())
        self.alpha = 226
        self.text = _qc(c("text_primary"), mono.text)
        self.sub = _qc(c("text_secondary"), mono.sub)
        glow = _qc(c("panel_glow"), mono.text)
        border = _qc(c("panel_border"), mono.text)
        self.glow = glow
        self.divider = _qc(c("text_secondary"), mono.sub, 70)
        self.edge_outer = _qc(c("panel_border"), mono.text, 110)
        self.edge_inner = _qc(c("panel_glow"), mono.text, 30)
        self.shadow = _qc(c("panel_glow"), mono.text, 55)       # the glow around the card
        self.mottle = [_qc(c("panel_glow"), mono.text, 22), QColor(0, 0, 0, 36)]
        self.sheen = _qc(c("text_primary"), mono.text, 40)
        self.hover = _qc(c("text_primary"), mono.text, 26)
        self.field = _qc(c("input_fill"), QColor(0, 0, 0), 205)
        self.field_edge = QColor(border)
        self.field_edge.setAlpha(150)
        auto = _qc(c("button_auto_fill") or c("save_button_fill"), QColor("#111"))
        self.fill = ((0, auto.lighter(135)), (1, auto))
        self.fill_label = _qc(c("save_button_text") or c("text_primary"), mono.text)
        self.fill_glow = _qc(c("button_auto_glow") or c("panel_glow"), mono.text)
        second = _qc(c("secondary_button_fill"), QColor(top))
        self.pill = (_qc(c("secondary_button_fill"), second, 235), _qc(c("secondary_button_fill"),
                                                                        second, 215).darker(115))
        self.pill_edge = QColor(border)
        self.pill_edge.setAlpha(190)
        self.pill_text = _qc(c("secondary_button_text"), self.text)
        # The light and dark mode buttons have their own colours when not selected.
        self.mode_pills = {
            LIGHT: (_qc(c("button_light_fill"), second), _qc(c("button_light_text"), self.text)),
            DARK: (_qc(c("button_dark_fill"), second), _qc(c("button_dark_text"), self.text)),
        }
        self.toggle_track = _qc(c("toggle_track"), QColor(top))
        self.toggle_knob = _qc(c("toggle_knob"), self.text)


# ---------------------------------------------------------------- glass

_NOISE: dict[bool, QImage] = {}


def _noise(night: bool) -> QImage:
    if night not in _NOISE:
        rnd = random.Random(7)
        img = QImage(96, 96, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        for y in range(96):
            for x in range(96):
                v = rnd.randint(0, 255)
                a = rnd.randint(0, 9 if night else 7)
                img.setPixelColor(x, y, QColor(v, v, v, a))
        _NOISE[night] = img
    return _NOISE[night]


def paint_glass(p: QPainter, r: QRectF, radius: float, pal: Mono, seed: int = 1,
                motion: GlassFrame | None = None) -> QPainterPath:
    """A frosted glass card: shadow, body, cloudy texture, sheen and a bevelled edge."""
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(MARGIN, 0, -2):              # soft shadow, slightly lower than the card
        t = 1 - i / MARGIN
        c = QColor(pal.shadow)
        c.setAlpha(int(pal.shadow.alpha() * t * t))
        p.setBrush(c)
        p.drawRoundedRect(r.adjusted(-i * 0.7, -i * 0.35, i * 0.7, i * 0.9), radius + i * 0.7,
                          radius + i * 0.7)

    shape = QPainterPath()
    shape.addRoundedRect(r, radius, radius)
    body = QLinearGradient(r.topLeft(), r.bottomLeft())
    for pos, col in ((0, pal.base[0]), (1, pal.base[1])):
        c = QColor(col)
        c.setAlpha(pal.alpha)
        body.setColorAt(pos, c)
    p.fillPath(shape, body)
    p.setClipPath(shape)

    rnd = random.Random(seed)                   # cloudy patches, the same every repaint
    for _ in range(7):
        cx = r.left() + (rnd.random() + (motion.frost_x if motion else 0)) * r.width()
        cy = r.top() + (rnd.random() + (motion.frost_y if motion else 0)) * r.height()
        rad = (0.25 + rnd.random() * 0.45) * max(r.width(), r.height())
        col = QColor(pal.mottle[rnd.random() < 0.5])
        g = QRadialGradient(QPointF(cx, cy), rad)
        g.setColorAt(0, col)
        clear = QColor(col)
        clear.setAlpha(0)
        g.setColorAt(1, clear)
        p.fillRect(r, g)
    p.fillRect(r, _noise(pal.night))            # fine grain (tiles)

    depth = QLinearGradient(QPointF(r.left(), r.bottom() - r.height() * 0.16), r.bottomLeft())
    depth.setColorAt(0, QColor(0, 0, 0, 0))                 # glass thickness at the bottom
    depth.setColorAt(1, QColor(0, 0, 0, 70 if pal.night else 26))
    p.fillRect(r, depth)
    sheen = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.45))
    sheen.setColorAt(0, pal.sheen)
    sheen.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(r, sheen)
    if pal.night:                               # corner glints
        for pt in (r.topRight() + QPointF(-radius, radius * 0.6),
                   r.bottomLeft() + QPointF(radius, -radius * 0.6)):
            g = QRadialGradient(pt, radius * 2.2)
            g.setColorAt(0, QColor(255, 255, 255, 40))
            g.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(r, g)
    if motion is not None:
        # Three separate but coordinated glass-only layers. Text and icons are
        # rendered later, outside the clipping and animation transforms.
        # A soft light sweeps across the glass, the frost breathes, and a click
        # sends a bright wash from the top-left corner.
        glow_x = r.left() + r.width() * (-0.1 + 1.2 * motion.drift)
        glow_y = r.top() + min(r.height(), u(130)) * (0.1 + 0.3 * motion.breath)
        drift = QRadialGradient(QPointF(glow_x, glow_y), max(u(150), 1.0))
        drift.setColorAt(0, QColor(255, 255, 255, int((38 if pal.night else 70) * (0.55 + 0.45 * motion.breath))))
        drift.setColorAt(0.5, QColor(255, 255, 255, int((12 if pal.night else 22) * (0.55 + 0.45 * motion.breath))))
        drift.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(shape, drift)
        # White on pale glass hardly shows, so a soft shade travels opposite the light.
        shade_x = r.left() + r.width() * (1.1 - 1.2 * motion.drift)
        shade = QRadialGradient(QPointF(shade_x, r.bottom() - min(r.height(), u(130)) * 0.2),
                                max(u(140), 1.0))
        shade.setColorAt(0, QColor(0, 0, 0, int((40 if pal.night else 30) * (0.5 + 0.5 * motion.breath))))
        shade.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillPath(shape, shade)
        p.fillPath(shape, QColor(255, 255, 255, int((12 if pal.night else 16) * motion.breath)))
        if motion.reactive > 0:
            reaction = QLinearGradient(r.topLeft(), r.bottomRight())
            # Bright on dark glass; on pale glass a cool grey wash reads better than white.
            tone = (255, 255, 255) if pal.night else (90, 100, 120)
            peak = 110 if pal.night else 60
            reaction.setColorAt(0, QColor(*tone, int(peak * motion.reactive)))
            reaction.setColorAt(0.6, QColor(*tone, int(peak * 0.22 * motion.reactive)))
            reaction.setColorAt(1, QColor(*tone, 0))
            p.fillPath(shape, reaction)
    p.setClipping(False)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(pal.edge_inner, 1.6))
    p.drawRoundedRect(r.adjusted(1.6, 1.6, -1.6, -1.6), radius - 1.5, radius - 1.5)
    p.setPen(QPen(pal.edge_outer, 1))
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    if motion is not None and motion.edge > 0:
        # A traveling partial perimeter reflection, clipped to the outer outline.
        border = QPainterPath()
        border.addRoundedRect(r.adjusted(0.7, 0.7, -0.7, -0.7), radius, radius)
        length = border.length()
        if length > 0:
            glint = QColor(255, 255, 255) if pal.night else QColor(60, 70, 90)
            glint.setAlpha(round((235 if pal.night else 150) * motion.edge))
            p.setPen(QPen(glint, 2.4,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            span = min(length * 0.14, 130.0)
            start = motion.edge_position * max(0, length - span)
            glide = QPainterPath(border.pointAtPercent(border.percentAtLength(start)))
            for i in range(1, 41):
                glide.lineTo(border.pointAtPercent(border.percentAtLength(start + span * i / 40)))
            p.drawPath(glide)
    p.restore()
    return shape


def paint_pill(p: QPainter, r: QRectF, pal: Mono, filled: bool, hover: bool = False,
               kind: str | None = None) -> QColor:
    """A rounded glass button. Returns the colour its label should use. `kind` (light or
    dark) lets a theme give the mode buttons their own colours."""
    p.save()
    themed = getattr(pal, "mode_pills", None)
    if filled and getattr(pal, "fill_glow", None) is not None:
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(8, 0, -2):               # the theme's coloured glow
            glow = QColor(pal.fill_glow)
            glow.setAlpha(12)
            p.setBrush(glow)
            p.drawRoundedRect(r.adjusted(-i, -i, i, i), r.height() / 2 + i, r.height() / 2 + i)
    rad = r.height() / 2 if r.height() < u(46) else r.height() * 0.42
    path = QPainterPath()
    path.addRoundedRect(r, rad, rad)
    if filled:
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if pal.night:
            for i in range(6, 0, -2):           # glow
                p.setPen(Qt.PenStyle.NoPen)
                glow = QColor(pal.fill[0][1])
                glow.setAlpha(10)
                p.setBrush(glow)
                p.drawRoundedRect(r.adjusted(-i, -i, i, i), rad + i, rad + i)
        for pos, col in pal.fill:
            g.setColorAt(pos, col)
        label = pal.fill_label
        p.fillPath(path, g)
        hl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.5))
        hl.setColorAt(0, QColor(255, 255, 255, 120 if pal.night else 60))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(path, hl)
        p.setPen(QPen(QColor(0, 0, 0, 120) if not pal.night else QColor(255, 255, 255, 230), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
    else:
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        top, bottom, label = pal.pill[0], pal.pill[1], getattr(pal, "pill_text", pal.text)
        if themed and kind in themed:
            fill, label = themed[kind]
            top, bottom = fill, fill.darker(108)
        g.setColorAt(0, top)
        g.setColorAt(1, bottom)
        edge = pal.pill_edge
        p.fillPath(path, g)
        if hover:
            p.fillPath(path, pal.hover)
        p.setPen(QPen(edge, 1.3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.65, 0.65, -0.65, -0.65), rad, rad)
    p.restore()
    return label


# ---------------------------------------------------------------- drawn marks

def draw_wordmark(p: QPainter, x: float, baseline: float, xh: float, color: QColor) -> float:
    """The lowercase 'luiimu' wordmark from the concept, drawn as strokes. Returns width."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    sw = xh * 0.125
    p.setPen(QPen(color, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    gap, asc, top = xh * 0.42, xh * 1.55, baseline - xh
    cx = x + sw / 2

    def letter_u(x0):
        w = xh * 0.93
        r = w / 2
        path = QPainterPath(QPointF(x0, top))
        path.lineTo(x0, baseline - r)
        path.arcTo(QRectF(x0, baseline - 2 * r, w, 2 * r), 180, 180)
        path.lineTo(x0 + w, top)
        p.drawPath(path)
        p.drawLine(QPointF(x0 + w, baseline - r), QPointF(x0 + w, baseline))
        return w

    def letter_i(x0):
        p.drawLine(QPointF(x0, top), QPointF(x0, baseline))
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(x0, top - xh * 0.36), sw * 0.78, sw * 0.78)
        p.restore()
        return 0.0

    def letter_m(x0):
        w = xh * 1.46
        r = w / 4
        path = QPainterPath(QPointF(x0, baseline))
        path.lineTo(x0, top)
        path.moveTo(x0, baseline)
        path.lineTo(x0, top + r)
        path.arcTo(QRectF(x0, top, 2 * r, 2 * r), 180, -180)
        path.lineTo(x0 + 2 * r, baseline)
        path.moveTo(x0 + 2 * r, top + r)
        path.arcTo(QRectF(x0 + 2 * r, top, 2 * r, 2 * r), 180, -180)
        path.lineTo(x0 + 4 * r, baseline)
        p.drawPath(path)
        return w

    p.drawLine(QPointF(cx, baseline - asc), QPointF(cx, baseline))          # l
    cx += gap * 0.9
    cx += letter_u(cx) + gap
    cx += letter_i(cx) + gap
    cx += letter_i(cx) + gap
    cx += letter_m(cx) + gap * 0.95
    cx += letter_u(cx)
    p.restore()
    return cx + sw / 2 - x


GLYPH_EXTENT = 0.86          # icon half-height, as a share of half its size


def draw_icon(p: QPainter, name: str, c: QPointF, size: float, color: QColor,
              weight: float = 1.0) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, max(1.2, size * 0.085 * weight), Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    r = size / 2
    e = r * GLYPH_EXTENT          # every icon's outermost point is e from its centre
    if name == "gear":
        teeth, ro, ri = 8, e, e * 0.76
        path = QPainterPath()
        for i in range(teeth):
            a = i * 2 * math.pi / teeth
            half = math.pi / teeth
            pts = [(a - half * 0.95, ri), (a - half * 0.42, ro), (a + half * 0.42, ro),
                   (a + half * 0.95, ri)]
            for k, (ang, rad) in enumerate(pts):
                pt = QPointF(c.x() + math.cos(ang) * rad, c.y() + math.sin(ang) * rad)
                if i == 0 and k == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(c, r * 0.3, r * 0.3)
    elif name == "chevron-up":
        p.drawPolyline([QPointF(c.x() - r * 0.42, c.y() + r * 0.18),
                        QPointF(c.x(), c.y() - r * 0.22),
                        QPointF(c.x() + r * 0.42, c.y() + r * 0.18)])
    elif name == "collapse-stack":
        # Top chevron points down, lower chevron points up.
        top = c.y() - r * 0.47
        bottom = c.y() + r * 0.47
        p.drawPolyline([QPointF(c.x() - r * 0.42, top - r * 0.18),
                        QPointF(c.x(), top + r * 0.22),
                        QPointF(c.x() + r * 0.42, top - r * 0.18)])
        p.drawPolyline([QPointF(c.x() - r * 0.42, bottom + r * 0.18),
                        QPointF(c.x(), bottom - r * 0.22),
                        QPointF(c.x() + r * 0.42, bottom + r * 0.18)])
    elif name == "tray-down":
        # Down-arrow into a tray: arrow from the top of the box, tray along its bottom.
        p.drawLine(QPointF(c.x(), c.y() - e), QPointF(c.x(), c.y() + e * 0.3))
        p.drawPolyline([QPointF(c.x() - e * 0.45, c.y() - e * 0.15), QPointF(c.x(), c.y() + e * 0.3),
                        QPointF(c.x() + e * 0.45, c.y() - e * 0.15)])
        p.drawLine(QPointF(c.x() - e, c.y() + e), QPointF(c.x() + e, c.y() + e))
    elif name == "theme":
        # A circle split by an S-curve: the theme / colour panel.
        p.drawEllipse(c, e, e)
        half = e / 2
        s_curve = QPainterPath(QPointF(c.x(), c.y() - e))
        s_curve.arcTo(QRectF(c.x() - half, c.y() - e, e, e), 90, 180)
        s_curve.arcTo(QRectF(c.x() - half, c.y(), e, e), 90, -180)
        p.drawPath(s_curve)
    elif name == "updown":
        for d in (-1, 1):
            y = c.y() + d * r * 0.42
            p.drawPolyline([QPointF(c.x() - r * 0.36, y - d * r * 0.2), QPointF(c.x(), y + d * r * 0.18),
                            QPointF(c.x() + r * 0.36, y - d * r * 0.2)])
    elif name in ("chevron-left", "chevron-right"):
        d = -1 if name == "chevron-left" else 1
        p.drawPolyline([QPointF(c.x() - d * r * 0.18, c.y() - r * 0.42),
                        QPointF(c.x() + d * r * 0.22, c.y()),
                        QPointF(c.x() - d * r * 0.18, c.y() + r * 0.42)])
    elif name == "chevron-down":
        p.drawPolyline([QPointF(c.x() - r * 0.42, c.y() - r * 0.18),
                        QPointF(c.x(), c.y() + r * 0.22),
                        QPointF(c.x() + r * 0.42, c.y() - r * 0.18)])
    elif name == "search":
        lens = QPointF(c.x() - r * 0.15, c.y() - r * 0.15)
        p.drawEllipse(lens, r * 0.5, r * 0.5)
        p.drawLine(QPointF(lens.x() + r * 0.36, lens.y() + r * 0.36),
                   QPointF(c.x() + r * 0.7, c.y() + r * 0.7))
    p.restore()


def draw_half_disc(p: QPainter, c: QPointF, radius: float, night: bool) -> None:
    """The concept's mode mark: a circle, one half light and one half dark."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(c.x() - radius, c.y() - radius, 2 * radius, 2 * radius)
    light_half, dark_half = (QColor("#4A4A4C"), QColor("#F2F2F3")) if night else \
        (QColor("#F4F4F5"), QColor("#0E0E0F"))
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0, light_half.lighter(108))
    g.setColorAt(1, light_half)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawPie(rect, 90 * 16, 180 * 16)
    p.setBrush(dark_half)
    p.drawPie(rect, -90 * 16, 180 * 16)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, 90) if not night else QColor(255, 255, 255, 140), 1))
    p.drawEllipse(rect.adjusted(0.5, 0.5, -0.5, -0.5))
    p.restore()


def tray_icon(night_taskbar: bool) -> QIcon:
    """Tray icon drawn in code, so it can follow the taskbar's theme."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        draw_half_disc(p, QPointF(size / 2, size / 2), size * 0.44, night_taskbar)
        p.end()
        icon.addPixmap(pm)
    return icon


def load_thumb(path: str, size: QSize) -> QImage | None:
    """The picture scaled and centre-cropped to fill `size`, or None if unreadable.
    Reads only as many pixels as it needs; safe to call from a background thread."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    full = reader.size()
    if full.isValid() and full.width() and full.height():
        k = max(size.width() / full.width(), size.height() / full.height())
        reader.setScaledSize(QSize(max(1, round(full.width() * k)),
                                   max(1, round(full.height() * k))))
    img = reader.read()
    if img.isNull():
        return None
    img = img.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                     Qt.TransformationMode.SmoothTransformation)
    x, y = (img.width() - size.width()) // 2, (img.height() - size.height()) // 2
    return img.copy(x, y, size.width(), size.height())


# ---------------------------------------------------------------- shared behaviour

class WidgetKeys(QObject):
    """The widget's keyboard shortcuts, for key presses anywhere in its own window."""

    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget

    def eventFilter(self, obj, event):
        if event.type() == event.Type.KeyPress and isinstance(obj, QWidget) and \
                obj.window() is self.widget:
            return self.widget.handle_key(event, obj)
        return False


class GlassWindow(QWidget):
    """Frameless, translucent window holding one glass card, draggable by its body."""

    def __init__(self, flags, card: QSize):
        super().__init__(None, flags | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.pal = Mono(False)
        self._drag: QPoint | None = None
        self._pressed_at: QPoint | None = None
        self.hot: str | None = None             # name of the hit area under the mouse
        self.set_card(card)

    def set_card(self, card: QSize):
        self.card_size = card
        self.setFixedSize(card.width() + 2 * MARGIN, card.height() + 2 * MARGIN)

    def card(self) -> QRectF:
        return QRectF(MARGIN, MARGIN, self.card_size.width(), self.card_size.height())

    def at(self, x: float, y: float) -> QPointF:
        """A point in concept coordinates, inside the card."""
        return QPointF(MARGIN + u(x), MARGIN + u(y))

    def box(self, x: float, y: float, w: float, h: float) -> QRectF:
        return QRectF(MARGIN + u(x), MARGIN + u(y), u(w), u(h))

    # hit areas: name -> QRectF; subclasses fill this in paint and act in clicked()
    def areas(self) -> dict[str, QRectF]:
        return {}

    def hit(self, pos) -> str | None:
        for name, rect in self.areas().items():
            if rect.contains(QPointF(pos)):
                return name
        return None

    def clicked(self, name: str | None) -> None:
        pass

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed_at = e.globalPosition().toPoint()
            if self.hit(e.position()) is None:
                self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            return
        hot = self.hit(e.position())
        if hot != self.hot:
            self.hot = hot
            self.setCursor(Qt.CursorShape.PointingHandCursor if hot else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        moved = (self._pressed_at is not None and
                 (e.globalPosition().toPoint() - self._pressed_at).manhattanLength() > 4)
        dragging = self._drag is not None
        self._drag = None
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if dragging and moved:
            self.dragged()
        else:
            self.clicked(self.hit(e.position()))

    def dragged(self) -> None:
        pass

    def leaveEvent(self, e):
        if self.hot:
            self.hot = None
            self.update()

    def painter(self) -> QPainter:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        return p

    def text(self, p: QPainter, rect: QRectF, s: str, f: QFont, color: QColor,
             align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
        p.setFont(f)
        p.setPen(color)
        p.drawText(rect, int(align), s)

    def icon_button(self, p: QPainter, name: str, icon: str, c: QPointF, size: float,
                    weight: float = 1.0):
        if self.hot == name:
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.pal.hover)
            p.drawEllipse(c, size * 0.9, size * 0.9)
            p.restore()
        draw_icon(p, icon, c, size, self.pal.text, weight)


# ---------------------------------------------------------------- the widget

class FlowWidget(GlassWindow):
    """Full: wordmark, Light/Auto/Dark, status, built-in Settings. Mini: two lines, two buttons."""
    mode_chosen = Signal(str)
    settings_requested = Signal()
    hide_requested = Signal()
    layout_changed = Signal()
    settings_saved = Signal(object)          # dict: see begin_settings
    color_chosen = Signal(str)
    theme_chosen = Signal(str)               # a theme's slug, or "" for none
    themes_requested = Signal()
    wallpaper_resume_requested = Signal()    # "resume switching" after an outside change
    update_requested = Signal()              # "check for updates" or "update now"

    EXPANDED = (320, 130)
    COLLAPSED = (232, 64)
    # Panels below the main widget share one spacing scale, measured from the panel top:
    # INSET between a divider and the rows next to it, GAP between rows in a section,
    # and a caption 18 below the section above, 8 above its first row.
    # Every section, however short, sits between two dividers.
    INSET, GAP = 16, 8
    # Header buttons: one size for every icon, so none looks smaller than another.
    HEADER_BUTTONS = ("settings", "theme_button", "collapse", "minimize")
    HEADER_ICONS = {"settings": "gear", "theme_button": "theme",
                    "collapse": "collapse-stack", "minimize": "tray-down"}
    HEADER_BUTTON, HEADER_PITCH = 30, 33
    HEADER_LEFT = 308 - 3 * 33 - 30          # the last button ends at 308
    ICON_SIZE = 18
    # The chevrons keep their own drawing and size (size, weight).
    ICON_OVERRIDES = {"collapse": (22, 0.95)}
    ROW = 32                 # one-line rows: a field, a toggle
    ROW2 = 36                # two-line rows: a label with a note under it
    # The schedule section. Its rows depend on what is switched on, so _layout works
    # out the tops; these are the tops with sun mode, the weekday rows and the sensor
    # row all off.
    SUN_TOP = 16             # "follow sunrise and sunset"
    FIELD_TOPS = (56, 96)    # sun mode off: light / dark time fields
    FIELD_HEIGHT = 32
    # Sun mode on, in place of the time fields: place, today's times, "adjust timing",
    # and (opened) the two offsets.
    PLACE_TOP, TODAY_TOP, ADJUST_TOP, OFFSET_TOPS = 56, 96, 136, (176, 216)
    ALT_TOP = 136            # "different times on some days"
    # With it on: the day chips, then that schedule's light and dark time fields.
    DAYS_TOP, ALT_FIELD_TOPS = 176, (216, 256)
    ALT_ROWS = 3 * (ROW + GAP)
    DAY_LETTERS = ("m", "t", "w", "t", "f", "s", "s")
    FOLLOW_TOP = 176         # "follow room light": only on PCs with a light sensor
    SENSOR_ROW = ROW + GAP
    TYPING_TOP = 176         # "wait until I stop typing", a label with a note (ROW2)
    STARTUP_DIVIDER = 228
    STARTUP_TOP = 244        # startup
    UPDATE_DIVIDER = 292
    UPDATE_CAPTION_TOP = 308  # updates
    UPDATE_LAUNCH_TOP = 328   # update on launch
    UPDATE_TOP = 368          # what was found, and check for updates / update now
    DIVIDER_TOP = 416        # save / cancel
    BUTTON_TOP = 432
    SETTINGS_HEIGHT = 480
    UPDATE_BUTTON = (154, 150)   # x, width
    # The colour panel (Ctrl+C), on the same scale.
    COLOR_CAPTION_TOP = 16   # glass colour
    SWATCH_TOP = 36
    THEME_DIVIDER = 84
    THEME_TOP = 100          # theme
    WALL_DIVIDER = 148
    WALL_CAPTION_TOP = 164   # background / wallpaper
    DIM_TOP = 184
    WALL_SWITCH_TOP = 228
    SCREENS_TOP = 272        # screen chips: only with two or more screens connected
    WALL_ROW_TOPS = {LIGHT: 272, DARK: 320}
    WALL_ROW_HEIGHT = 40
    COLOR_DIVIDER_TOP = 376  # save / cancel
    COLOR_BUTTON_TOP = 392
    COLORS_HEIGHT = 440
    SWATCH_PITCH = 36
    PICTURE_FILTER = "Pictures (*.jpg *.jpeg *.jfif *.png *.bmp *.dib *.gif *.tif *.tiff)"
    # Glass motion: smooth while an effect plays, slow for the ambient drift.
    EFFECT_MS = 16           # ~60 FPS for the shimmer and the reaction
    AMBIENT_MS = 66          # ~15 FPS keeps the sweeping light smooth
    REACT_S, EDGE_S = 1.0, 0.9

    def __init__(self, collapsed: bool, pinned: bool):
        self.collapsed, self.pinned = collapsed, pinned
        super().__init__(Qt.WindowType.Tool, self._size())
        self.setWindowTitle("luiimu")
        if pinned:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.settings_open = False           # a panel (Settings or colours) is open
        self.panel = "settings"              # which panel: "settings" or "colors"
        self.settings_progress = 0.0
        self.settings_startup = False
        self.settings_wallpaper_switch = False
        self.settings_sensor = False
        self.settings_follow_light = False
        self.settings_alt = False                # different times on some days
        self.settings_sun = False                # follow sunrise and sunset
        self.settings_wait_typing = False
        self.settings_typing_available = True
        self.settings_sun_adjust = False         # the offsets are shown
        self.settings_place: dict | None = None  # {"id", "label", "lat", "lon"}
        self.place_results: list = []            # the places in the dropdown now
        # Set by the app: (lat, lon, light offset, dark offset) -> "light 7:18am · ..."
        self.sun_preview = lambda lat, lon, lo, do: ""
        self.region_code = ""                    # the Windows region, for first suggestions
        self.settings_alt_days: set[int] = {5, 6}
        self.settings_update_on_launch = True
        # Updates, as the app reports them: idle, checking, available, downloading,
        # installing, current (up to date) or failed.
        self.update_state, self.update_version, self.update_fraction = "idle", "", 0.0
        self.app_version = APP_VERSION
        self.glass_color = "mono"
        self.night = False                   # the Windows mode shown
        self.theme, self.theme_palette = "", None
        self.theme_names: list[tuple[str, str]] = []    # (slug, name), set by the app
        self._all_wallpapers = {LIGHT: "", DARK: ""}
        # Per-screen pictures: {device path: {light, dark}}; "" means "same as all".
        self.settings_screen_wallpapers: dict[str, dict] = {}
        self.screens: list[tuple[str, str]] = []     # connected screens (path, label), by position
        self.wall_scope = ""                         # "" = all screens, or a screen's path
        self.wallpaper_paused = False            # you changed the wallpaper outside luiimu
        # The saved settings, as the app last gave them: each panel edits its own
        # part and saves the rest unchanged.
        self.values = {"light_at": "07:00", "dark_at": "19:00", "startup": False,
                       "wallpaper_switch": False, "light_wallpaper": "", "dark_wallpaper": "",
                       "dim": 0, "follow_light": False, "update_on_launch": True,
                       "alt_enabled": False, "alt_days": [5, 6], "alt_light_at": "09:00",
                       "alt_dark_at": "20:00"}
        self.picture_folders: list[Path] | None = None    # None: Pictures, Windows, Desktop
        self.picker: WallpaperPicker | None = None
        self._thumbs: dict[tuple, QImage] = {}
        self.settings_error = ""
        self._settings_anchor = None
        self._settings_animation = QVariantAnimation(self)
        self._settings_animation.setDuration(280)
        self._settings_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._settings_animation.valueChanged.connect(self._animate_settings)
        self._settings_animation.finished.connect(self._settings_finished)
        self.light_field = TimeField(self, "07:00", lambda: self.pal)
        self.dark_field = TimeField(self, "19:00", lambda: self.pal)
        self.alt_light_field = TimeField(self, "09:00", lambda: self.pal)
        self.alt_dark_field = TimeField(self, "20:00", lambda: self.pal)
        self.light_offset_field = OffsetField(self, lambda: self.pal)
        self.dark_offset_field = OffsetField(self, lambda: self.pal)
        for field in (self.light_offset_field, self.dark_offset_field):
            field.edit.valueChanged.connect(lambda *_: self.update())
        self.place_field = SearchField(self, lambda: self.pal)
        self.place_field.edit.setPlaceholderText("search for a place")
        self._place_model = QStringListModel(self)
        self._completer = QCompleter(self._place_model, self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setMaxVisibleItems(8)
        self.place_field.edit.setCompleter(self._completer)
        self.place_field.edit.textEdited.connect(self._place_typed)
        self._completer.activated[str].connect(self._place_chosen)
        self.dim_field = PercentField(self, lambda: self.pal)
        for field in (self.light_field, self.dark_field, self.alt_light_field,
                      self.alt_dark_field):
            field.edit.timeChanged.connect(self._clear_settings_error)
        for field in self._field_list():
            field.hide()
        self.info = {"selected": "auto", "status": "auto mode: dark at 7:00pm",
                     "mini_top": "auto mode", "mini_bottom": "dark at 7:00pm", "current": "light"}
        self.motion_enabled = True
        self._motion_epoch = time.monotonic()
        self._react_at = None
        self._edge_at = None
        self._motion_timer = QTimer(self)
        self._motion_timer.timeout.connect(self._animate_glass)
        # Started by showEvent, stopped by hideEvent; the rate follows _schedule_motion.
        # Keyboard shortcuts work only while the widget has focus: Ctrl+C and Ctrl+1..3
        # mean copy and tab switching everywhere else. They are read from every key press
        # in this window, whichever field has focus, so a focused or hidden field can't
        # swallow them.
        self.keys = {Qt.Key.Key_1: lambda: self._key_mode(LIGHT),
                     Qt.Key.Key_2: lambda: self._key_mode("auto"),
                     Qt.Key.Key_3: lambda: self._key_mode(DARK),
                     Qt.Key.Key_C: self.toggle_colors,
                     Qt.Key.Key_M: self.toggle_collapsed}
        self._key_filter = WidgetKeys(self)
        QApplication.instance().installEventFilter(self._key_filter)

    @property
    def settings_wallpapers(self) -> dict:
        """The pictures being edited: all screens', or the chosen screen's."""
        if self.wall_scope:
            return self.settings_screen_wallpapers.setdefault(self.wall_scope,
                                                              {LIGHT: "", DARK: ""})
        return self._all_wallpapers

    @settings_wallpapers.setter
    def settings_wallpapers(self, value: dict):
        self._all_wallpapers = value

    def set_screens(self, screens: list[tuple[str, str]]):
        """Connected screens, left to right. Chips appear for two or more."""
        self.screens = list(screens) if len(screens) >= 2 else []
        if self.wall_scope and self.wall_scope not in dict(self.screens):
            self.wall_scope = ""
        self._layout_colors()
        if self.settings_open and self.panel == "colors":
            self._animate_settings(self.settings_progress)

    def _layout_colors(self):
        """The colour panel's rows below the switch, moved down by the screen chips."""
        cls = type(self)
        shift = self.ROW + self.GAP if self.screens else 0
        self.WALL_ROW_TOPS = {k: v + shift for k, v in cls.WALL_ROW_TOPS.items()}
        for name in ("COLOR_DIVIDER_TOP", "COLOR_BUTTON_TOP", "COLORS_HEIGHT"):
            setattr(self, name, getattr(cls, name) + shift)

    def screen_box(self, i: int) -> QRectF:
        """Chip i of "all" plus one per screen, equal widths across the row."""
        n = len(self.screens) + 1
        pitch = (288 + self.GAP) / n
        return self.box(16 + i * pitch, self.EXPANDED[1] + self.SCREENS_TOP,
                        pitch - self.GAP, self.ROW)

    def _size(self) -> QSize:
        w, h = self.COLLAPSED if self.collapsed else self.EXPANDED
        return QSize(ui(w), ui(h))

    def set_glass_color(self, color: str):
        self.glass_color = color
        self.show_state(self.night, self.info, force=True)

    def set_theme(self, slug: str, palette: dict | None):
        """A theme pack's look (palette from its theme.json), or None for the glass colour."""
        self.theme, self.theme_palette = (slug, palette) if palette is not None else ("", None)
        self.show_state(self.night, self.info, force=True)

    def palette_for(self, night: bool) -> Mono:
        if self.theme_palette is not None:
            return ThemeGlass(night, self.theme_palette, self.theme)
        return Mono(night, self.glass_color)

    def show_state(self, night: bool, info: dict, force: bool = False):
        changed = self.night != night or force
        self.night = night
        self.pal = self.palette_for(night)
        self.info = info
        if changed:
            for field in self._field_list():   # the field text colour follows the theme
                field.restyle()
            self._react()
        self.update()

    def set_motion(self, enabled: bool):
        self.motion_enabled = enabled
        self._schedule_motion()
        self.update()

    def _effects_playing(self) -> bool:
        now = time.monotonic()
        return ((self._react_at is not None and now - self._react_at < self.REACT_S) or
                (self._edge_at is not None and now - self._edge_at < self.EDGE_S))

    def _schedule_motion(self):
        """Repaint fast only while an effect plays; never while hidden or turned off."""
        if not hasattr(self, "_motion_timer"):
            return
        if not self.isVisible() or not self.motion_enabled:
            self._motion_timer.stop()
            return
        interval = self.EFFECT_MS if self._effects_playing() else self.AMBIENT_MS
        if self._motion_timer.interval() != interval or not self._motion_timer.isActive():
            self._motion_timer.start(interval)

    def _animate_glass(self):
        self.update()
        self._schedule_motion()

    def _react(self):
        self._react_at = time.monotonic()
        self._schedule_motion()

    def showEvent(self, e):
        super().showEvent(e)
        self._schedule_motion()

    def hideEvent(self, e):
        if hasattr(self, "_motion_timer"):
            self._motion_timer.stop()
        super().hideEvent(e)

    def mouseMoveEvent(self, e):
        previous = self.hot
        super().mouseMoveEvent(e)
        if self.hot is not None and self.hot != previous and self._drag is None:
            self._touch_glass()

    def _touch_glass(self):
        self._edge_at = time.monotonic()
        self._schedule_motion()

    def _glass_frame(self):
        if not self.motion_enabled:
            return None
        now = time.monotonic()
        return frame_at(now - self._motion_epoch,
                        None if self._react_at is None else now - self._react_at,
                        None if self._edge_at is None else now - self._edge_at)

    def areas(self):
        if self.collapsed:
            return {
                "expand": self.box(197, 7, 27, 24),
                "minimize": self.box(197, 33, 27, 24),
            }
        # Four equal buttons at an equal pitch, in reading order: settings, theme,
        # collapse to mini-mode, minimize to tray.
        areas = {name: self.box(self.HEADER_LEFT + i * self.HEADER_PITCH, 13,
                                self.HEADER_BUTTON, 28)
                 for i, name in enumerate(self.HEADER_BUTTONS)}
        areas.update({
                 LIGHT: self.box(16, 52, 90, 34), "auto": self.box(115, 52, 90, 34),
                 DARK: self.box(214, 52, 90, 34)})
        if self.settings_progress > .9 and self.panel == "colors":
            base = self.EXPANDED[1]
            for i, name in enumerate(GLASS_COLORS):
                areas["color_" + name] = self.swatch_box(i)
            areas["theme"] = self.box(186, base + self.THEME_TOP, 118, self.ROW)
            if self.wallpaper_paused:
                areas["wallpaper_resume"] = self.box(232, base + self.WALL_CAPTION_TOP - 6,
                                                     72, 24)
            areas.update({
                "wallpaper_switch": self.box(16, base + self.WALL_SWITCH_TOP, 288, self.ROW2),
                **({f"screen_{i}": self.screen_box(i) for i in range(len(self.screens) + 1)}
                   if self.screens else {}),
                "choose_" + LIGHT: self.choose_box(LIGHT),
                "choose_" + DARK: self.choose_box(DARK),
                "save": self.box(116, base + self.COLOR_BUTTON_TOP, 90, 32),
                "cancel": self.box(214, base + self.COLOR_BUTTON_TOP, 90, 32)})
        elif self.settings_progress > .9:
            base = self.EXPANDED[1]
            areas.update({
                "sun_enabled": self.box(16, base + self.SUN_TOP, 288, self.ROW),
                **({"sun_adjust": self.box(16, base + self.ADJUST_TOP, 288, self.ROW)}
                   if self.settings_sun else {}),
                "alt_enabled": self.box(16, base + self.ALT_TOP, 288, self.ROW),
                "wait_typing": self.box(16, base + self.TYPING_TOP, 288, self.ROW2),
                **({f"day_{i}": self.day_box(i) for i in range(7)} if self.settings_alt else {}),
                "startup": self.box(16, base + self.STARTUP_TOP, 288, self.ROW),
                **({"follow_light": self.box(16, base + self.FOLLOW_TOP, 288, self.ROW)}
                   if self.settings_sensor else {}),
                "update_on_launch": self.box(16, base + self.UPDATE_LAUNCH_TOP, 288, self.ROW),
                "update": self.update_box(),
                "save": self.box(116, base + self.BUTTON_TOP, 90, 32),
                "cancel": self.box(214, base + self.BUTTON_TOP, 90, 32)})
        return areas

    def day_box(self, i: int) -> QRectF:
        """Seven equal day chips across the row, Monday first."""
        pitch = (288 + self.GAP) / 7
        return self.box(16 + i * pitch, self.EXPANDED[1] + self.DAYS_TOP,
                        pitch - self.GAP, self.ROW)

    def swatch_box(self, i: int) -> QRectF:
        x = 16 + i * self.SWATCH_PITCH + (288 - 8 * self.SWATCH_PITCH) / 2
        return self.box(x, self.EXPANDED[1] + self.SWATCH_TOP, self.SWATCH_PITCH, self.ROW)

    def update_box(self) -> QRectF:
        x, width = self.UPDATE_BUTTON
        return self.box(x, self.EXPANDED[1] + self.UPDATE_TOP, width, self.ROW)

    def update_busy(self) -> bool:
        return self.update_state in ("checking", "downloading", "installing")

    def update_button_text(self) -> str:
        if self.update_state == "available":
            return "update now"
        if self.update_state == "checking":
            return "checking…"
        if self.update_state == "downloading":
            return f"updating {round(self.update_fraction * 100)}%"
        if self.update_state == "installing":
            return "updating…"
        return "check for updates"

    def update_note(self) -> str:
        """The line left of the button."""
        return {"available": f"{self.update_version} is ready",
                "downloading": f"getting {self.update_version}",
                "installing": "restarting…",
                "current": "you're up to date",
                "failed": "couldn't check"}.get(self.update_state, "")

    def set_update_state(self, state: str, version: str = "", fraction: float = 0.0):
        self.update_state, self.update_version, self.update_fraction = state, version, fraction
        self.update()

    def choose_box(self, theme: str) -> QRectF:
        top = self.EXPANDED[1] + self.WALL_ROW_TOPS[theme]
        return self.box(238, top + (self.WALL_ROW_HEIGHT - 30) / 2, 66, 30)

    def clicked(self, name):
        if name:
            self._touch_glass()
            if name in (LIGHT, "auto", DARK, "collapse", "expand", "settings", "theme_button"):
                self._react()
        if name == "settings":
            # The gear toggles; the tray and context menu items only open.
            if self.settings_open and self.panel == "settings":
                self.close_settings()
            else:
                self.settings_requested.emit()
        elif name == "theme_button":
            self.toggle_colors()                 # the same as Ctrl+C
        elif name == "cancel":
            self.close_settings()
        elif name and name.startswith("color_"):
            if not self.theme:                   # a theme sets its own colours
                self.set_glass_color(name[len("color_"):])
                self.color_chosen.emit(self.glass_color)
        elif name == "theme":
            self._theme_menu()
        elif name == "save":
            self._save_integrated_settings()
        elif name == "startup":
            self.settings_startup = not self.settings_startup
            self.update()
        elif name == "wait_typing":
            self.settings_wait_typing = not self.settings_wait_typing
            self.update()
        elif name == "sun_enabled":
            self.settings_sun = not self.settings_sun
            self._clear_settings_error()
            self._relayout_open_panel()
        elif name == "sun_adjust":
            self.settings_sun_adjust = not self.settings_sun_adjust
            self._relayout_open_panel()
        elif name == "alt_enabled":
            self.settings_alt = not self.settings_alt
            self._clear_settings_error()
            self._relayout_open_panel()
        elif name and name.startswith("day_"):
            self.settings_alt_days ^= {int(name[4:])}
            self._clear_settings_error()
            self.update()
        elif name == "follow_light":
            self.settings_follow_light = not self.settings_follow_light
            self.update()
        elif name == "update_on_launch":
            self.settings_update_on_launch = not self.settings_update_on_launch
            self.update()
        elif name == "update":
            if not self.update_busy():
                self.update_requested.emit()
        elif name and name.startswith("screen_"):
            i = int(name[len("screen_"):])
            self.wall_scope = "" if i == 0 else self.screens[i - 1][0]
            self.update()
        elif name == "wallpaper_resume":
            self.wallpaper_resume_requested.emit()
        elif name == "wallpaper_switch":
            self.settings_wallpaper_switch = not self.settings_wallpaper_switch
            self._clear_settings_error()
            self.update()
        elif name in ("choose_" + LIGHT, "choose_" + DARK):
            self._choose_wallpaper(name.split("_", 1)[1])
        elif name == "minimize":
            self.hide_requested.emit()
        elif name in ("collapse", "expand"):
            self.toggle_collapsed()
        elif name in (LIGHT, "auto", DARK):
            self.mode_chosen.emit(name)

    def dragged(self):
        if self.settings_open:
            self._settings_anchor = QPoint(self.pos())
        self.layout_changed.emit()

    def handle_key(self, e, target=None) -> bool:
        """Ctrl+1/2/3, Ctrl+C, Ctrl+M. Ctrl+C still copies text you have selected."""
        if e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier != Qt.KeyboardModifier.ControlModifier:
            return False
        action = self.keys.get(Qt.Key(e.key()))
        if action is None:
            return False
        if e.key() == Qt.Key.Key_C:
            focus = target or QApplication.focusWidget()
            line = focus.lineEdit() if hasattr(focus, "lineEdit") else focus
            if isinstance(line, QLineEdit) and line.hasSelectedText() and line.isVisible():
                return False
        if not e.isAutoRepeat():
            action()
        return True

    def _key_mode(self, mode: str):
        self._react()
        self.mode_chosen.emit(mode)

    def _open_panel(self, kind: str) -> bool:
        """Start opening `kind`; False if it is already open. Another open panel
        closes at once, so the two never share the glass."""
        if self.collapsed:
            self.toggle_collapsed()
        if self.settings_open and self.panel == kind:
            return False
        if self.settings_open or self.settings_progress:
            self.close_settings(immediate=True)
        self.panel = kind
        self.settings_open = True
        self._react()
        self._touch_glass()
        return True

    def _animate_open(self):
        self._settings_anchor = QPoint(self.pos())
        self._settings_animation.stop()
        self._settings_animation.setStartValue(self.settings_progress)
        self._settings_animation.setEndValue(1.0)
        self._settings_animation.start()

    def set_wallpaper_paused(self, paused: bool):
        if paused != self.wallpaper_paused:
            self.wallpaper_paused = paused
            self.update()

    def set_values(self, values: dict):
        """The saved settings (see begin_settings). Kept so either panel can save."""
        self.values = {k: v for k, v in values.items() if k != "light_sensor"}
        self.settings_sensor = values.get("light_sensor", self.settings_sensor)

    def toggle_colors(self):
        """Ctrl+C and the theme button: glass colour, theme and wallpaper, opened like
        Settings."""
        if self.settings_open and self.panel == "colors":
            self.close_settings()
            return
        if self._open_panel("colors"):
            v = self.values
            self.settings_wallpaper_switch = v["wallpaper_switch"]
            self.settings_wallpapers = {LIGHT: v["light_wallpaper"], DARK: v["dark_wallpaper"]}
            self.settings_screen_wallpapers = {
                path: {LIGHT: e.get(LIGHT, ""), DARK: e.get(DARK, "")}
                for path, e in (v.get("monitor_wallpapers") or {}).items()}
            self.wall_scope = ""
            self._layout_colors()
            self.dim_field.edit.setValue(v.get("dim", 0))
            self.settings_error = ""
            self.dim_field.restyle()
            self._position_settings_fields()
            self._animate_open()

    def _theme_menu(self):
        self.themes_requested.emit()             # the app re-reads the Themes folder
        menu = QMenu(self)
        for slug, name in [("", "None")] + self.theme_names:
            item = menu.addAction(name)
            item.setCheckable(True)
            item.setChecked(slug == self.theme)
            item.triggered.connect(lambda checked=False, s=slug: self.theme_chosen.emit(s))
        if not self.theme_names:
            menu.addSeparator()
            menu.addAction("No themes in the Themes folder").setEnabled(False)
        r = self.areas()["theme"]
        menu.exec(self.mapToGlobal(r.bottomLeft().toPoint()))
        menu.deleteLater()

    def theme_name(self) -> str:
        return next((n for s, n in self.theme_names if s == self.theme), self.theme) or "none"

    def begin_settings(self, values: dict):
        """values: light_at, dark_at ("HH:MM"), startup, wallpaper_switch,
        light_wallpaper, dark_wallpaper. Save emits settings_saved with the same keys."""
        self.set_values(values)
        self.settings_sensor = values.get("light_sensor", False)
        if not self._open_panel("settings"):
            return
        self.settings_startup = values["startup"]
        self.settings_follow_light = values.get("follow_light", False)
        self.settings_update_on_launch = values.get("update_on_launch", True)
        self.settings_alt = values.get("alt_enabled", False)
        self.settings_alt_days = set(values.get("alt_days", [5, 6]))
        self.settings_sun = values.get("sun_enabled", False)
        self.settings_wait_typing = values.get("wait_typing", False)
        self.settings_typing_available = values.get("typing_available", True)
        self.settings_sun_adjust = bool(values.get("sun_light_offset_min") or
                                        values.get("sun_dark_offset_min"))
        lat, lon = values.get("sun_lat"), values.get("sun_lon")
        self.settings_place = None if lat is None or lon is None else {
            "id": values.get("sun_place_id"), "label": values.get("sun_place_label", ""),
            "lat": lat, "lon": lon}
        self.place_field.edit.setText(self.settings_place["label"] if self.settings_place
                                      else "")
        self.light_offset_field.edit.setValue(values.get("sun_light_offset_min", 0))
        self.dark_offset_field.edit.setValue(values.get("sun_dark_offset_min", 0))
        self._layout()
        self.settings_error = ""
        self.light_field.edit.setTime(QTime.fromString(values["light_at"], "HH:mm"))
        self.dark_field.edit.setTime(QTime.fromString(values["dark_at"], "HH:mm"))
        self.alt_light_field.edit.setTime(
            QTime.fromString(values.get("alt_light_at", "09:00"), "HH:mm"))
        self.alt_dark_field.edit.setTime(
            QTime.fromString(values.get("alt_dark_at", "20:00"), "HH:mm"))
        for field in self._field_list():
            field.restyle()
        self._position_settings_fields()
        self._animate_open()

    def close_settings(self, immediate: bool = False):
        if not self.settings_open and not self.settings_progress:
            return
        self.settings_open = False
        if self.picker is not None:
            self.picker.close()
        self._react()
        self._touch_glass()
        self._settings_animation.stop()
        if immediate:
            self._animate_settings(0.0)
            self._settings_finished()
        else:
            self._settings_animation.setStartValue(self.settings_progress)
            self._settings_animation.setEndValue(0.0)
            self._settings_animation.start()

    def _settings_finished(self):
        if not self.settings_open:
            for field in self._field_list():
                field.hide()
            self._settings_anchor = None
            self.layout_changed.emit()

    def _layout(self):
        """Work out the schedule section's rows from what is switched on, then move
        everything below it by the same amount."""
        cls, step = type(self), self.ROW + self.GAP
        top = cls.SUN_TOP + step
        if self.settings_sun:
            self.PLACE_TOP, self.TODAY_TOP, self.ADJUST_TOP = top, top + step, top + 2 * step
            top += 3 * step
            if self.settings_sun_adjust:
                self.OFFSET_TOPS = (top, top + step)
                top += 2 * step
        else:
            self.FIELD_TOPS = (top, top + step)
            top += 2 * step
        self.ALT_TOP = top
        top += step
        if self.settings_alt:
            self.DAYS_TOP, self.ALT_FIELD_TOPS = top, (top + step, top + 2 * step)
            top += 3 * step
        self.FOLLOW_TOP = top
        if self.settings_sensor:
            top += step
        self.TYPING_TOP = top
        shift = top - cls.TYPING_TOP
        for name in ("STARTUP_DIVIDER", "STARTUP_TOP", "UPDATE_DIVIDER", "UPDATE_CAPTION_TOP",
                     "UPDATE_LAUNCH_TOP", "UPDATE_TOP", "DIVIDER_TOP", "BUTTON_TOP",
                     "SETTINGS_HEIGHT"):
            setattr(self, name, getattr(cls, name) + shift)

    def _relayout_open_panel(self):
        """A row appeared or went away while the panel is open: resize it in place."""
        self._layout()
        self._animate_settings(self.settings_progress)

    def _field_list(self):
        return (self.light_field, self.dark_field, self.place_field, self.light_offset_field,
                self.dark_offset_field, self.alt_light_field, self.alt_dark_field,
                self.dim_field)

    def _field_shown(self, field) -> bool:
        """Whether the open panel's current rows include this field."""
        if field in (self.light_field, self.dark_field):
            return not self.settings_sun
        if field is self.place_field:
            return self.settings_sun
        if field in (self.light_offset_field, self.dark_offset_field):
            return self.settings_sun and self.settings_sun_adjust
        if field in (self.alt_light_field, self.alt_dark_field):
            return self.settings_alt
        return True

    def _field_boxes(self):
        """(field, x, top within the panel, width) for each input field."""
        return ((self.light_field, 186, self.FIELD_TOPS[0], 118),
                (self.dark_field, 186, self.FIELD_TOPS[1], 118),
                (self.place_field, 16, self.PLACE_TOP, 288),
                (self.light_offset_field, 186, self.OFFSET_TOPS[0], 118),
                (self.dark_offset_field, 186, self.OFFSET_TOPS[1], 118),
                (self.alt_light_field, 186, self.ALT_FIELD_TOPS[0], 118),
                (self.alt_dark_field, 186, self.ALT_FIELD_TOPS[1], 118),
                (self.dim_field, 214, self.DIM_TOP + (self.ROW2 - self.FIELD_HEIGHT) / 2, 90))

    def _field_panel(self, field) -> str:
        return "colors" if field is self.dim_field else "settings"

    def _position_settings_fields(self):
        base = self.EXPANDED[1]
        for field, x, top, width in self._field_boxes():
            field.setGeometry(self.box(x, base + top, width, self.FIELD_HEIGHT).toRect())

    def _animate_settings(self, value):
        self.settings_progress = float(value)
        if self.collapsed:
            return
        height = ui(self.EXPANDED[1] + self.panel_height() * self.settings_progress)
        self.set_card(QSize(ui(self.EXPANDED[0]), height))
        if self._settings_anchor is not None:
            anchor = self._settings_anchor
            screen = QGuiApplication.screenAt(anchor + QPoint(self.width() // 2, 10)) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            # Keep the original top edge anchored unless there is insufficient
            # room below. Only shift the complete continuous window upward.
            y = max(area.top(), min(anchor.y(), area.bottom() - self.height() + 1))
            self.move(anchor.x(), y)
        self._position_settings_fields()
        # Child widgets are not clipped by the painter, so each field appears only
        # once the panel has opened past its bottom edge.
        revealed = self.panel_height() * self.settings_progress
        for field, _x, top, _w in self._field_boxes():
            field.setVisible(self._field_shown(field) and self.panel == self._field_panel(field) and
                             revealed >= top + self.FIELD_HEIGHT)
        self.update()

    def panel_height(self) -> int:
        return self.COLORS_HEIGHT if self.panel == "colors" else self.SETTINGS_HEIGHT

    def _save_integrated_settings(self):
        """Save the open panel's part; the rest of the settings go back unchanged."""
        values = dict(self.values)
        self.settings_error = ""
        if self.panel == "settings":
            light = self.light_field.time().toString("HH:mm")
            dark = self.dark_field.time().toString("HH:mm")
            alt_light = self.alt_light_field.time().toString("HH:mm")
            alt_dark = self.alt_dark_field.time().toString("HH:mm")
            if (light == dark and not self.settings_sun) or \
                    (self.settings_alt and alt_light == alt_dark):
                self.settings_error = "times must differ"
            # No day ticked: there is nothing to be different on, so it turns itself off.
            alt_on = self.settings_alt and bool(self.settings_alt_days)
            values.update({"alt_enabled": alt_on, "alt_days": sorted(self.settings_alt_days),
                           "alt_light_at": alt_light, "alt_dark_at": alt_dark})
            place = self.settings_place
            if self.settings_sun and place is None:
                self.settings_error = "choose a place"
            values["wait_typing"] = self.settings_wait_typing
            values.update({"sun_enabled": self.settings_sun,
                           "sun_light_offset_min": self.light_offset_field.edit.value(),
                           "sun_dark_offset_min": self.dark_offset_field.edit.value()})
            if place is not None:
                values.update({"sun_place_id": place["id"], "sun_place_label": place["label"],
                               "sun_lat": place["lat"], "sun_lon": place["lon"]})
            values.update({"light_at": light, "dark_at": dark, "startup": self.settings_startup,
                           "follow_light": self.settings_follow_light,
                           "update_on_launch": self.settings_update_on_launch})
        else:
            screens = {path: dict(e, label=dict(self.screens).get(path, ""))
                       for path, e in self.settings_screen_wallpapers.items()
                       if e.get(LIGHT) or e.get(DARK)}
            if self.settings_wallpaper_switch and not any(self._all_wallpapers.values()) and \
                    not screens:
                self.settings_error = "choose a background"
            values.update({"wallpaper_switch": self.settings_wallpaper_switch,
                           "light_wallpaper": self._all_wallpapers[LIGHT],
                           "dark_wallpaper": self._all_wallpapers[DARK],
                           "monitor_wallpapers": screens,
                           "dim": self.dim_field.edit.value()})
        if self.settings_error:
            self.update()
            return
        self.values = dict(values)
        self.settings_saved.emit(values)
        self.close_settings()

    def sun_today_text(self) -> str:
        place = self.settings_place
        if place is None:
            return "choose a place"
        return self.sun_preview(place["lat"], place["lon"],
                                self.light_offset_field.edit.value(),
                                self.dark_offset_field.edit.value())

    def _place_typed(self, text: str):
        from . import places
        # The text no longer names the chosen place: saving needs a new choice.
        self.settings_place = None
        self.place_results = places.search(text, 8, self.region_code)
        self._place_labels = place_labels(self.place_results)
        self._place_model.setStringList(self._place_labels)
        if self.place_results:
            self._completer.complete()

    def _place_chosen(self, label: str):
        labels = getattr(self, "_place_labels", [])
        place = self.place_results[labels.index(label)] if label in labels else None
        if place is None:
            return
        self.settings_place = {"id": place.id, "label": label,
                               "lat": place.lat, "lon": place.lon}
        self.place_field.edit.setText(label)
        self._clear_settings_error()
        self.update()

    def _choose_wallpaper(self, theme: str):
        """Open the picker beside the widget: built-in pictures, yours, or browse."""
        if self.picker is not None:
            self.picker.close()
        self.picker = WallpaperPicker(self, theme)
        self.picker.destroyed.connect(lambda *_: setattr(self, "picker", None))
        self.picker.open_beside(self)

    def set_wallpaper(self, theme: str, value: str, pair: bool = False):
        """From the picker. With `pair`, either half of a built-in pair sets both modes,
        each to its own half."""
        self.settings_wallpapers[theme] = value
        entry = wallpapers.pair_of(value) if pair and wallpapers.is_builtin(value) else None
        if entry is not None:
            self.settings_wallpapers[LIGHT] = entry.light
            self.settings_wallpapers[DARK] = entry.dark
        self._clear_settings_error()
        self.update()

    def browse_wallpaper(self, theme: str):
        current = self.settings_wallpapers[theme]
        start = str(Path(current).parent) if current and not wallpapers.is_builtin(current) else \
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        path, _ = QFileDialog.getOpenFileName(self, f"{theme} mode background", start,
                                              self.PICTURE_FILTER)
        if path:
            self.set_wallpaper(theme, str(Path(path)))     # Windows separators

    def thumbnail(self, value: str, size: QSize) -> QImage | None:
        """The picture scaled and centre-cropped to fill `size`; cached; None if unreadable.
        `value` is a path or a built-in picture's name."""
        source = wallpapers.source(value)
        if source is None:
            return None
        path = str(source)
        try:
            stamp = Path(path).stat().st_mtime
        except OSError:
            return None
        key = (path, stamp, size.width(), size.height())
        if key not in self._thumbs:
            img = load_thumb(path, size)
            if img is None:
                return None
            self._thumbs = {k2: v for k2, v in self._thumbs.items() if k2[0] != path}
            self._thumbs[key] = img
        return self._thumbs[key]

    def error_box(self) -> QRectF:
        """Left of Save, level with the buttons."""
        top = self.COLOR_BUTTON_TOP if self.panel == "colors" else self.BUTTON_TOP
        return self.box(16, self.EXPANDED[1] + top, 92, 32)

    def _clear_settings_error(self):
        if self.settings_error:
            self.settings_error = ""
            self.update()

    def keyPressEvent(self, e):
        # Enter saves; a focused time field passes Enter on to here.
        if self.settings_open and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._save_integrated_settings()
            return
        super().keyPressEvent(e)

    def toggle_collapsed(self):
        if self.settings_open or self.settings_progress:
            self.close_settings(immediate=True)
        right = self.x() + self.width()
        self.collapsed = not self.collapsed
        self.set_card(self._size())
        self.move(right - self.width(), self.y())
        self.hot = None
        self.update()
        self.layout_changed.emit()

    def toggle_pin(self):
        self.pinned = not self.pinned
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.pinned)
        if visible:
            self.show()
        self.layout_changed.emit()

    def place(self, x: int | None, y: int | None):
        """Restore a saved position, but never off-screen (monitors change)."""
        screen = QGuiApplication.primaryScreen()
        if x is not None and y is not None:
            screen = QGuiApplication.screenAt(QPoint(x + self.width() // 2,
                                                     y + self.height() // 2)) or screen
        area = screen.availableGeometry()
        if x is None or y is None:
            x, y = area.right() - self.width() - 8, area.bottom() - self.height() - 8
        self.move(max(area.left(), min(x, area.right() - self.width())),
                  max(area.top(), min(y, area.bottom() - self.height())))

    def mouseDoubleClickEvent(self, e):
        # Double-click an empty part: full widget to mini mode and back.
        if e.button() == Qt.MouseButton.LeftButton and self.hit(e.position()) is None:
            self.toggle_collapsed()

    def contextMenuEvent(self, e):
        # Same names and check marks as the tray's Widget submenu.
        # The key names after the tab are only shown; the widget handles the keys itself.
        menu = QMenu(self)
        for label, action, checked in (("Mini mode\tCtrl+M", self.toggle_collapsed, self.collapsed),
                                       ("Keep on top", self.toggle_pin, self.pinned)):
            item = menu.addAction(label, action)
            item.setCheckable(True)
            item.setChecked(checked)
        menu.addAction("Glass colour...\tCtrl+C", self.toggle_colors)
        menu.addAction("Settings...", self.settings_requested.emit)
        menu.addSeparator()
        menu.addAction("Hide to tray", self.hide_requested.emit)
        menu.exec(e.globalPos())
        menu.deleteLater()

    def paintEvent(self, e):
        p = self.painter()
        card = self.card()
        paint_glass(p, card, u(20 if not self.collapsed else 18), self.pal,
                    seed=3 if self.collapsed else 5, motion=self._glass_frame())
        if self.collapsed:
            self._paint_collapsed(p)
        else:
            self._paint_expanded(p)
            if self.settings_progress:
                p.save()
                clip = self.box(0, self.EXPANDED[1], self.EXPANDED[0],
                                self.panel_height() * self.settings_progress)
                p.setClipRect(clip)
                if self.panel == "colors":
                    self._paint_colors(p)
                else:
                    self._paint_integrated_settings(p)
                p.restore()

    def _paint_toggle(self, p: QPainter, toggle: QRectF, on: bool):
        self._paint_toggle_on(p, toggle, on, self.pal)

    @staticmethod
    def _paint_toggle_on(p: QPainter, toggle: QRectF, on: bool, pal: Mono):
        p.save()
        track = QPainterPath()
        track.addRoundedRect(toggle, u(12), u(12))
        if getattr(pal, "toggle_track", None) is not None:
            p.fillPath(track, pal.fill[1][1] if on else pal.toggle_track)
            p.setPen(QPen(pal.field_edge, 1))
            p.drawRoundedRect(toggle, u(12), u(12))
            knob_x = toggle.right() - u(11) if on else toggle.left() + u(11)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(pal.toggle_knob)
            p.drawEllipse(QPointF(knob_x, toggle.center().y()), u(9.2), u(9.2))
            p.restore()
            return
        if on:
            tg = QLinearGradient(toggle.topLeft(), toggle.bottomLeft())
            for pos, col in pal.fill:
                tg.setColorAt(pos, col)
            p.fillPath(track, tg)
        else:
            p.fillPath(track, pal.field)
        p.setPen(QPen(pal.field_edge, 1))
        p.drawRoundedRect(toggle, u(12), u(12))
        knob_x = toggle.right() - u(11) if on else toggle.left() + u(11)
        knob = QPointF(knob_x, toggle.center().y())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pal.fill_label if on else pal.text)
        p.drawEllipse(knob, u(9.2), u(9.2))
        p.restore()

    def _caption(self, p: QPainter, rect: QRectF, text: str,
                 align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
        self._caption_on(p, self, rect, text, align)

    @staticmethod
    def _caption_on(p: QPainter, window: GlassWindow, rect: QRectF, text: str,
                    align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
        caption = font(9.5)
        caption.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, u(1.6))
        window.text(p, rect, text, caption, window.pal.text, align)

    def _label_row(self, p: QPainter, top: float, width: float, label: str, note: str = ""):
        """A row's label: one line centred in ROW, or a label and a note filling ROW2."""
        if note:
            self.text(p, self.box(16, top, width, 21), label, font(13), self.pal.text)
            self.text(p, self.box(16, top + 21, width, 15), note, font(10.5), self.pal.text)
        else:
            self.text(p, self.box(16, top, width, self.ROW), label, font(13), self.pal.text)

    def _toggle_row(self, p: QPainter, top: float, height: float, on: bool):
        self._paint_toggle(p, self.box(260, top + (height - 24) / 2, 44, 24), on)

    def _divider(self, p: QPainter, y: float):
        p.setPen(QPen(self.pal.divider, 1))
        p.drawLine(self.at(16, y), self.at(304, y))

    def _paint_integrated_settings(self, p: QPainter):
        pal = self.pal
        base = self.EXPANDED[1]
        left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        self._divider(p, base)
        self._label_row(p, base + self.SUN_TOP, 236, "follow sunrise and sunset")
        self._toggle_row(p, base + self.SUN_TOP, self.ROW, self.settings_sun)
        if self.settings_sun:
            self._label_row(p, base + self.TODAY_TOP, 64, "today")
            self.text(p, self.box(80, base + self.TODAY_TOP, 224, self.ROW),
                      self.sun_today_text(), font(12.5), pal.text,
                      Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
            self._label_row(p, base + self.ADJUST_TOP, 236, "adjust timing")
            draw_icon(p, "chevron-down" if self.settings_sun_adjust else "chevron-right",
                      self.at(292, base + self.ADJUST_TOP + self.ROW / 2), u(14), pal.text, 0.9)
            if self.settings_sun_adjust:
                self._label_row(p, base + self.OFFSET_TOPS[0], 164, "light after sunrise")
                self._label_row(p, base + self.OFFSET_TOPS[1], 164, "dark after sunset")
        else:
            self._label_row(p, base + self.FIELD_TOPS[0], 164, "light mode time")
            self._label_row(p, base + self.FIELD_TOPS[1], 164, "dark mode time")
        self._label_row(p, base + self.ALT_TOP, 236, "different times on some days")
        self._toggle_row(p, base + self.ALT_TOP, self.ROW, self.settings_alt)
        if self.settings_alt:
            for i, letter in enumerate(self.DAY_LETTERS):
                r = self.day_box(i)
                on = i in self.settings_alt_days
                color = paint_pill(p, r, pal, on, self.hot == f"day_{i}")
                self.text(p, r, letter, font(12.5), color, Qt.AlignmentFlag.AlignCenter)
            self._label_row(p, base + self.ALT_FIELD_TOPS[0], 164, "light on those days")
            self._label_row(p, base + self.ALT_FIELD_TOPS[1], 164, "dark on those days")
        if self.settings_sensor:
            self._label_row(p, base + self.FOLLOW_TOP, 236, "follow room light")
            self._toggle_row(p, base + self.FOLLOW_TOP, self.ROW, self.settings_follow_light)
        note = ("waits for a pause in typing; never reads keys"
                if self.settings_typing_available else "not available on this PC")
        self._label_row(p, base + self.TYPING_TOP, 236, "wait until i stop typing", note)
        self._toggle_row(p, base + self.TYPING_TOP, self.ROW2, self.settings_wait_typing)
        self._divider(p, base + self.STARTUP_DIVIDER)
        self._label_row(p, base + self.STARTUP_TOP, 236, "start with windows")
        self._toggle_row(p, base + self.STARTUP_TOP, self.ROW, self.settings_startup)

        self._divider(p, base + self.UPDATE_DIVIDER)
        cap = self.box(16, base + self.UPDATE_CAPTION_TOP, 288, 12)
        self._caption(p, cap, "updates")
        self._caption(p, cap, f"version {self.app_version}",
                      Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self._label_row(p, base + self.UPDATE_LAUNCH_TOP, 236, "update on launch")
        self._toggle_row(p, base + self.UPDATE_LAUNCH_TOP, self.ROW,
                         self.settings_update_on_launch)
        note = self.update_note()
        if note:
            self.text(p, self.box(16, base + self.UPDATE_TOP, self.UPDATE_BUTTON[0] - 24,
                                  self.ROW), note, font(11.5), pal.text, left)
        r = self.update_box()
        busy = self.update_busy()
        p.save()
        if busy:
            p.setOpacity(0.6)
        color = paint_pill(p, r, pal, self.update_state == "available",
                           self.hot == "update" and not busy)
        self.text(p, r, self.update_button_text(), font(12.5), color,
                  Qt.AlignmentFlag.AlignCenter)
        p.restore()

        self._paint_save_cancel(p, base + self.DIVIDER_TOP)

    def _paint_colors(self, p: QPainter):
        """Glass colour swatches and the theme list."""
        pal = self.pal
        base = self.EXPANDED[1]
        self._divider(p, base)
        cap = self.box(16, base + self.COLOR_CAPTION_TOP, 288, 12)
        self._caption(p, cap, "glass colour")
        self._caption(p, cap, "set by theme" if self.theme else self.glass_color,
                      Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        p.save()
        if self.theme:
            p.setOpacity(0.35)                   # the theme's colours win while it is on
        for i, name in enumerate(GLASS_COLORS):
            r = self.swatch_box(i)
            c = r.center()
            swatch = Mono(self.night, name)      # the colour as a selected pill shows it
            g = QLinearGradient(QPointF(c.x(), c.y() - u(11)), QPointF(c.x(), c.y() + u(11)))
            for pos, col in swatch.fill:
                g.setColorAt(pos, col)
            p.setPen(QPen(swatch.pill_edge, 1))
            p.setBrush(g)
            p.drawEllipse(c, u(11), u(11))
            if name == self.glass_color or self.hot == "color_" + name:
                p.setBrush(Qt.BrushStyle.NoBrush)
                ring = pal.text if name == self.glass_color else pal.sub
                p.setPen(QPen(ring, u(1.4)))
                p.drawEllipse(c, u(14.5), u(14.5))
        p.restore()
        self._divider(p, base + self.THEME_DIVIDER)
        top = base + self.THEME_TOP
        self._label_row(p, top, 164, "theme")
        r = self.areas()["theme"] if self.settings_progress > .9 else \
            self.box(186, top, 118, self.ROW)
        p.save()
        path = QPainterPath()
        path.addRoundedRect(r.adjusted(.5, .5, -.5, -.5), u(10), u(10))
        p.fillPath(path, pal.hover if self.hot == "theme" else pal.field)
        p.setPen(QPen(pal.field_edge, 1))
        p.drawPath(path)
        self.text(p, r.adjusted(u(12), 0, -u(30), 0), self.theme_name().lower(), font(13), pal.text)
        draw_icon(p, "chevron-down", QPointF(r.right() - u(17), r.center().y()), u(18), pal.text, 0.8)
        p.restore()
        left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        # Background / wallpaper
        self._divider(p, base + self.WALL_DIVIDER)
        cap = self.box(16, base + self.WALL_CAPTION_TOP, 288, 12)
        self._caption(p, cap, "background / wallpaper")
        if self.wallpaper_paused:
            r = self.box(232, base + self.WALL_CAPTION_TOP - 6, 72, 24)
            if self.hot == "wallpaper_resume":
                hover = QPainterPath()
                hover.addRoundedRect(r, u(8), u(8))
                p.fillPath(hover, pal.hover)
            self._caption(p, cap.adjusted(0, 0, -u(6), 0), "resume",
                          Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self._label_row(p, base + self.DIM_TOP, 192, "dim wallpaper in dark mode",
                        "while switching is off")
        top = base + self.WALL_SWITCH_TOP
        self._label_row(p, top, 236, "switch backgrounds with mode",
                        "paused: changed outside luiimu" if self.wallpaper_paused
                        else "presets remain saved when off")
        self._toggle_row(p, top, self.ROW2, self.settings_wallpaper_switch)
        chips = ["all"] + [str(n + 1) for n in range(len(self.screens))] if self.screens else []
        for i, label in enumerate(chips):
            r = self.screen_box(i)
            scope = "" if i == 0 else self.screens[i - 1][0]
            color = paint_pill(p, r, pal, scope == self.wall_scope, self.hot == f"screen_{i}")
            self.text(p, r, label, font(12.5), color, Qt.AlignmentFlag.AlignCenter)

        p.save()
        if not self.settings_wallpaper_switch:
            p.setOpacity(0.55)                  # still choosable, just quieter while off
        for theme in (LIGHT, DARK):
            top = base + self.WALL_ROW_TOPS[theme]
            self.text(p, self.box(16, top, 80, self.WALL_ROW_HEIGHT), f"{theme} mode\nbackground",
                      font(12.5), pal.text, left)
            value = self.settings_wallpapers[theme]
            inherited = bool(self.wall_scope) and not value
            if inherited:
                value = self._all_wallpapers[theme]       # this screen uses all screens'
            thumb = self.box(104, top + 2, 52, 36)
            frame = QPainterPath()
            frame.addRoundedRect(thumb, u(7), u(7))
            ratio = self.devicePixelRatioF()
            image = self.thumbnail(value, QSize(round(thumb.width() * ratio),
                                                round(thumb.height() * ratio))) if value else None
            if image is not None:
                p.save()
                p.setClipPath(frame)
                p.drawImage(thumb, image)
                p.restore()
            else:
                p.fillPath(frame, pal.field)
            p.setPen(QPen(pal.field_edge, 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(frame)
            name_box = self.box(164, top, 66, self.WALL_ROW_HEIGHT)
            if inherited:
                name = "same as all"
            elif not value:
                name = "none"
            elif image is None:
                name = "missing"
            else:
                name = wallpapers.label(value)
            name_font = font(10.5)
            name = QFontMetricsF(name_font).elidedText(name, Qt.TextElideMode.ElideMiddle,
                                                       name_box.width())
            self.text(p, name_box, name, name_font, pal.text, left)
            r = self.choose_box(theme)
            color = paint_pill(p, r, pal, False, self.hot == "choose_" + theme)
            self.text(p, r, "choose", font(12), color, Qt.AlignmentFlag.AlignCenter)
        p.restore()

        self._paint_save_cancel(p, base + self.COLOR_DIVIDER_TOP)

    def _paint_save_cancel(self, p: QPainter, divider: float):
        pal = self.pal
        self._divider(p, divider)
        if self.settings_error:
            # Beside the buttons, in the space left of Save; wraps rather than clips.
            self.text(p, self.error_box(), self.settings_error, font(11),
                      QColor("#FF9999") if pal.night else QColor("#A82020"),
                      Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft |
                      Qt.TextFlag.TextWordWrap)
        for key, label, filled in (("save", "save", True), ("cancel", "cancel", False)):
            # Paint rects must exist throughout the expansion animation, even
            # before the controls become interactive (settings_progress <= .9).
            r = self.box(116 if key == "save" else 214, divider + self.INSET, 90, 32)
            color = paint_pill(p, r, pal, filled, self.hot == key)
            self.text(p, r, label, font(13), color, Qt.AlignmentFlag.AlignCenter)

    def _paint_expanded(self, p: QPainter):
        pal, info = self.pal, self.info
        draw_wordmark(p, MARGIN + u(16), MARGIN + u(39), u(15), pal.text)
        areas = self.areas()
        for name in self.HEADER_BUTTONS:
            size, weight = self.ICON_OVERRIDES.get(name, (self.ICON_SIZE, 1.0))
            self.icon_button(p, name, self.HEADER_ICONS[name], areas[name].center(), u(size), weight)
        for mode, label in ((LIGHT, "light"), ("auto", "auto"), (DARK, "dark")):
            r = self.areas()[mode]
            color = paint_pill(p, r, pal, info["selected"] == mode, self.hot == mode, mode)
            weight = QFont.Weight.Medium if info["selected"] == mode else QFont.Weight.Normal
            self.text(p, r, label, font(15, weight), color, Qt.AlignmentFlag.AlignCenter)
        self.text(p, self.box(16, 96, 288, 24), info["status"], font(13), pal.sub,
                  Qt.AlignmentFlag.AlignCenter)

    def _paint_collapsed(self, p: QPainter):
        pal = self.pal
        draw_wordmark(p, MARGIN + u(12), MARGIN + u(40), u(12), pal.text)
        p.setPen(QPen(pal.divider, 1))
        p.drawLine(self.at(90, 12), self.at(90, 52))
        rail = self.box(197, 7, 27, 50)
        p.setBrush(pal.field if pal.night else QColor(255, 255, 255, 90))
        p.setPen(QPen(pal.field_edge, 1))
        p.drawRoundedRect(rail, u(9), u(9))
        p.setPen(QPen(pal.divider, 1))
        p.drawLine(QPointF(rail.left(), rail.center().y()), QPointF(rail.right(), rail.center().y()))
        for name, rect in (("expand", self.areas()["expand"]), ("minimize", self.areas()["minimize"])):
            if self.hot == name:
                p.save()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(pal.hover)
                p.drawRoundedRect(rect.adjusted(u(1), u(1), -u(1), -u(1)), u(7), u(7))
                p.restore()
        draw_icon(p, "chevron-up", self.areas()["expand"].center(), u(20), pal.text, 0.95)
        draw_icon(p, "tray-down", self.areas()["minimize"].center(), u(self.ICON_SIZE), pal.text)
        self.text(p, self.box(100, 13, 90, 17), self.info["mini_top"], font(11.2), pal.text)
        self.text(p, self.box(100, 34, 90, 16), self.info["mini_bottom"], font(10.2), pal.sub)


class StepField(QWidget):
    """A rounded field with up/down chevrons around a spin box. Type, scroll or click."""

    def __init__(self, parent, edit, pal_getter):
        super().__init__(parent)
        self.pal_getter = pal_getter
        self.edit = edit
        edit.setParent(self)
        edit.setButtonSymbols(QTimeEdit.ButtonSymbols.NoButtons)
        edit.setFrame(False)
        edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        edit.setFont(font(17))
        self.setCursor(Qt.CursorShape.IBeamCursor)

    def resizeEvent(self, e):
        self.edit.setGeometry(ui(6), 0, self.width() - ui(36), self.height())

    def restyle(self):
        # A palette, not a stylesheet: with a stylesheet and no buttons, Qt gives the
        # inner text box zero width and the value disappears.
        pal = self.pal_getter()
        qp = self.edit.palette()
        for role, color in ((QPalette.ColorRole.Base, QColor(0, 0, 0, 0)),
                            (QPalette.ColorRole.Window, QColor(0, 0, 0, 0)),
                            (QPalette.ColorRole.Text, pal.text),
                            (QPalette.ColorRole.Highlight, QColor("#5A5A5E" if pal.night else "#CFCFD4")),
                            (QPalette.ColorRole.HighlightedText, pal.text)):
            qp.setColor(role, color)
        self.edit.setPalette(qp)
        self.edit.lineEdit().setPalette(qp)

    def mousePressEvent(self, e):
        if e.position().x() > self.width() - ui(34):
            self.edit.stepBy(1 if e.position().y() < self.height() / 2 else -1)
        else:
            self.edit.setFocus()

    def paintEvent(self, e):
        pal = self.pal_getter()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(pal.field_edge, 1))
        p.setBrush(pal.field)
        p.drawRoundedRect(r, u(10), u(10))
        draw_icon(p, "updown", QPointF(self.width() - u(19), self.height() / 2), u(18), pal.text, 0.8)


class TimeField(StepField):
    """'7:00 AM'; the chevrons step 15 minutes."""

    def __init__(self, parent, value: str, pal_getter):
        edit = QTimeEdit(QTime.fromString(value, "HH:mm"))
        edit.setDisplayFormat("h:mm AP")
        edit.setCurrentSection(QTimeEdit.Section.MinuteSection)
        super().__init__(parent, edit, pal_getter)

    def time(self) -> QTime:
        return self.edit.time()

    def mousePressEvent(self, e):
        if e.position().x() > self.width() - ui(34):
            step = 15 * 60 if e.position().y() < self.height() / 2 else -15 * 60
            self.edit.setTime(self.edit.time().addSecs(step))
        else:
            self.edit.setFocus()


class PercentField(StepField):
    """'40%' in steps of 10; 0 reads 'off'."""

    def __init__(self, parent, pal_getter):
        edit = QSpinBox()
        edit.setRange(0, 90)
        edit.setSingleStep(10)
        edit.setSuffix("%")
        edit.setSpecialValueText("off")
        super().__init__(parent, edit, pal_getter)


class OffsetField(StepField):
    """Minutes from -120 to +120 in steps of 5: '+15 min', 'on time'."""

    def __init__(self, parent, pal_getter):
        edit = SignedSpinBox()
        edit.setRange(-120, 120)
        edit.setSingleStep(5)
        edit.setValue(0)
        super().__init__(parent, edit, pal_getter)


def snap_offset(minutes: int) -> int:
    """The nearest 5-minute step in -120..120 (halves round away from zero)."""
    step = int(abs(minutes) / 5 + 0.5) * 5
    return max(-120, min(120, step if minutes >= 0 else -step))


def place_labels(results) -> list[str]:
    """One label per result; repeated labels get their coordinates so each is distinct."""
    counts: dict[str, int] = {}
    for p in results:
        counts[p.label] = counts.get(p.label, 0) + 1
    return [p.label if counts[p.label] == 1 else
            f"{p.label} ({abs(p.lat):.2f}°{'N' if p.lat >= 0 else 'S'}, "
            f"{abs(p.lon):.2f}°{'E' if p.lon >= 0 else 'W'})" for p in results]


class SignedSpinBox(QSpinBox):
    def textFromValue(self, v: int) -> str:
        return "on time" if v == 0 else f"{v:+d} min"

    def valueFromText(self, text: str) -> int:
        if text.strip() == "on time":
            return 0
        digits = text.replace("min", "").replace(" ", "")
        try:
            # Settings keep offsets in steps of 5, so a typed +7 becomes +5.
            return snap_offset(int(digits))
        except ValueError:
            return self.value()

    def validate(self, text, pos):
        from PySide6.QtGui import QValidator
        t = text.replace("min", "").replace(" ", "")
        if text.strip() in ("on time", "") or t in ("+", "-") or t.lstrip("+-").isdigit():
            return QValidator.State.Intermediate if t in ("", "+", "-") else \
                QValidator.State.Acceptable, text, pos
        return QValidator.State.Invalid, text, pos


# ---------------------------------------------------------------- wallpaper picker

_PICTURE_THUMBS: dict[tuple, QImage] = {}      # (path, w, h) -> thumbnail; kept between opens


class PictureFinder(QObject):
    """Finds your pictures and reads their thumbnails on a background thread.
    Pictures on screen are read first; everything else follows in order."""
    found = Signal(list)
    thumb = Signal(str, QImage)
    finished = Signal()

    def __init__(self, folders, size: QSize):
        super().__init__()
        self.folders, self.size = list(folders), size
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._wanted: list[str] = []
        self._thread = threading.Thread(target=self._run, name="luiimu-pictures", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def want(self, paths: list[str]):
        with self._lock:
            self._wanted = list(paths)

    def _run(self):
        paths, batch = [], []
        try:
            for path in wallpapers.find_pictures(self.folders, stop=self._stop.is_set):
                paths.append(path)
                batch.append(path)
                if len(batch) == 24:
                    self.found.emit(batch)
                    batch = []
            if batch:
                self.found.emit(batch)
            done: set[str] = set()
            todo = iter(paths)
            while not self._stop.is_set():
                with self._lock:
                    wanted = [p for p in self._wanted if p not in done]
                path = wanted[0] if wanted else next(todo, None)
                if path is None:
                    break
                if path in done:
                    continue
                done.add(path)
                key = (path, self.size.width(), self.size.height())
                if key in _PICTURE_THUMBS:
                    continue
                img = load_thumb(path, self.size)
                if img is not None and not self._stop.is_set():
                    self.thumb.emit(path, img)
        except Exception:                       # a thread must never take the app down
            log.exception("Looking for pictures failed")
        finally:
            if not self._stop.is_set():
                self.finished.emit()


class SearchField(QWidget):
    """A rounded field with a magnifier, matching the time fields."""

    def __init__(self, parent, pal_getter):
        super().__init__(parent)
        self.pal_getter = pal_getter
        self.edit = QLineEdit(self)
        self.edit.setFrame(False)
        self.edit.setFont(font(13))
        self.edit.setPlaceholderText("search by name")
        self.edit.setClearButtonEnabled(False)

    def resizeEvent(self, e):
        self.edit.setGeometry(ui(32), 0, self.width() - ui(42), self.height())

    def restyle(self):
        pal = self.pal_getter()
        qp = self.edit.palette()
        for role, color in ((QPalette.ColorRole.Base, QColor(0, 0, 0, 0)),
                            (QPalette.ColorRole.Window, QColor(0, 0, 0, 0)),
                            (QPalette.ColorRole.Text, pal.text),
                            (QPalette.ColorRole.PlaceholderText, pal.sub),
                            (QPalette.ColorRole.Highlight, QColor("#5A5A5E" if pal.night else "#CFCFD4")),
                            (QPalette.ColorRole.HighlightedText, pal.text)):
            qp.setColor(role, color)
        self.edit.setPalette(qp)

    def paintEvent(self, e):
        pal = self.pal_getter()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(pal.field_edge, 1))
        p.setBrush(pal.field)
        p.drawRoundedRect(r, u(10), u(10))
        draw_icon(p, "search", QPointF(u(17), self.height() / 2), u(16), pal.sub, 0.9)


class WallpaperPicker(GlassWindow):
    """Choose a mode's picture: luiimu's own, one of yours (searchable), or any file."""

    WIDTH = 320
    THUMB = (66, 38)
    PITCH_X, PITCH_Y = 74, 46               # thumbnail plus the 8 px gap
    CAPTION_TOP = 16
    BUILTIN_TOP = 36
    PAIR_LABEL_TOP = 78
    PAIR_TOP = 98
    YOURS_CAPTION_TOP = 148
    SEARCH_TOP = 168
    GRID_TOP = 208
    GRID_ROWS = 4
    DIVIDER_TOP = 400
    BUTTON_TOP = 416
    HEIGHT = 464

    def __init__(self, owner: FlowWidget, theme: str):
        super().__init__(Qt.WindowType.Popup, QSize(ui(self.WIDTH), ui(self.HEIGHT)))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.owner, self.theme = owner, theme
        self.pal = owner.pal
        self.pair = True
        self.pictures: list[str] = []
        self.shown: list[str] = []
        self.scroll = 0                     # first visible grid row
        self.searching = True
        # luiimu's own pictures, read afresh from its Wallpapers folder on every open,
        # laid out four thumbnails to a page without splitting a pair across pages.
        self.pages: list[list[tuple[int, str, wallpapers.Entry]]] = [[]]
        for entry in wallpapers.catalog():
            refs = entry.refs
            if len(self.pages[-1]) + len(refs) > 4:
                self.pages.append([])
            for ref in refs:
                self.pages[-1].append((len(self.pages[-1]), ref, entry))
        current = owner.settings_wallpapers.get(theme, "")
        self.page = next((i for i, page in enumerate(self.pages)
                          if any(ref == current for _s, ref, _e in page)), 0)
        self.search = SearchField(self, lambda: self.pal)
        self.search.restyle()
        self.search.setGeometry(self.box(16, self.SEARCH_TOP, 288, 32).toRect())
        self.search.edit.textChanged.connect(self._filter)
        ratio = owner.devicePixelRatioF()
        self.thumb_px = QSize(round(u(self.THUMB[0]) * ratio), round(u(self.THUMB[1]) * ratio))
        folders = owner.picture_folders
        if folders is None:
            folders = wallpapers.default_folders(
                QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation),
                QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation))
        self.finder = PictureFinder(folders, self.thumb_px)
        self.finder.found.connect(self._found)
        self.finder.thumb.connect(self._thumb)
        self.finder.finished.connect(self._finished)
        self.finder.start()

    # ---- placement and life

    def open_beside(self, widget: QWidget):
        """Left of the widget if there is room, otherwise right; top edges level."""
        screen = QGuiApplication.screenAt(widget.geometry().center()) or \
            QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = widget.x() - self.width() + MARGIN
        if x < area.left():
            x = widget.x() + widget.width() - MARGIN
        x = max(area.left(), min(x, area.right() - self.width() + 1))
        y = max(area.top(), min(widget.y(), area.bottom() - self.height() + 1))
        self.move(x, y)
        self.show()
        self.search.edit.setFocus()

    def closeEvent(self, e):
        self.finder.stop()
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)

    # ---- pictures arriving from the finder

    def _found(self, paths: list):
        self.pictures.extend(paths)
        self._filter()

    def _thumb(self, path: str, img: QImage):
        _PICTURE_THUMBS[(path, img.width(), img.height())] = img
        self.update()

    def _finished(self):
        self.searching = False
        self.update()

    def _filter(self, *_):
        query = self.search.edit.text()
        self.shown = [p for p in self.pictures if wallpapers.matches(p, query)]
        self.scroll = max(0, min(self.scroll, self._max_scroll()))
        self._want_visible()
        self.update()

    def _max_scroll(self) -> int:
        rows = (len(self.shown) + 3) // 4
        return max(0, rows - self.GRID_ROWS)

    def _visible(self) -> list[tuple[int, str]]:
        first = self.scroll * 4
        return list(enumerate(self.shown))[first:first + 4 * self.GRID_ROWS]

    def _want_visible(self):
        self.finder.want([p for _i, p in self._visible()])

    def wheelEvent(self, e):
        steps = -1 if (e.angleDelta().y() or e.angleDelta().x()) > 0 else 1
        if e.position().y() < u(self.PAIR_TOP) + MARGIN:      # over luiimu's own pictures
            self.turn_page(steps)
            self.hot = self.hit(e.position())
            return
        scroll = max(0, min(self.scroll + steps, self._max_scroll()))
        if scroll != self.scroll:
            self.scroll = scroll
            self._want_visible()
            self.hot = self.hit(e.position())
            self.update()

    # ---- hit areas

    def builtin_box(self, i: int) -> QRectF:
        return self.box(16 + i * self.PITCH_X, self.BUILTIN_TOP, *self.THUMB)

    def grid_box(self, index: int) -> QRectF:
        row, col = divmod(index - self.scroll * 4, 4)
        return self.box(16 + col * self.PITCH_X, self.GRID_TOP + row * self.PITCH_Y, *self.THUMB)

    def builtins(self) -> list[str]:
        """The pictures on the current page, in slot order."""
        return [ref for _slot, ref, _entry in self.pages[self.page]]

    def turn_page(self, step: int):
        page = max(0, min(self.page + step, len(self.pages) - 1))
        if page != self.page:
            self.page = page
            self.update()

    def pager_boxes(self) -> tuple[QRectF, QRectF]:
        return (self.box(226, self.CAPTION_TOP - 6, 24, 24), self.box(282, self.CAPTION_TOP - 6, 24, 24))

    def areas(self):
        areas = {f"builtin_{i}": self.builtin_box(i) for i in range(len(self.builtins()))}
        if len(self.pages) > 1:
            areas["page_prev"], areas["page_next"] = self.pager_boxes()
        areas["pair"] = self.box(16, self.PAIR_TOP, 288, 32)
        for index, _path in self._visible():
            areas[f"pic_{index}"] = self.grid_box(index)
        areas["browse"] = self.box(16, self.BUTTON_TOP, 90, 32)
        areas["cancel"] = self.box(214, self.BUTTON_TOP, 90, 32)
        return areas

    def mousePressEvent(self, e):
        # Nothing here drags: a popup that wanders off is just confusing.
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed_at = e.globalPosition().toPoint()

    def clicked(self, name):
        if not name:
            return
        if name.startswith("builtin_"):
            self.owner.set_wallpaper(self.theme, self.builtins()[int(name[8:])], self.pair)
            self.close()
        elif name.startswith("pic_"):
            self.owner.set_wallpaper(self.theme, str(Path(self.shown[int(name[4:])])))
            self.close()
        elif name == "page_prev":
            self.turn_page(-1)
        elif name == "page_next":
            self.turn_page(1)
        elif name == "pair":
            self.pair = not self.pair
            self.update()
        elif name == "browse":
            owner, theme = self.owner, self.theme
            self.close()
            QTimer.singleShot(0, lambda: owner.browse_wallpaper(theme))
        elif name == "cancel":
            self.close()

    # ---- painting

    def _thumb_frame(self, p: QPainter, r: QRectF, img: QImage | None, selected: bool,
                     hot: bool):
        pal = self.pal
        frame = QPainterPath()
        frame.addRoundedRect(r, u(7), u(7))
        if img is not None:
            p.save()
            p.setClipPath(frame)
            p.drawImage(r, img)
            p.restore()
        else:
            p.fillPath(frame, pal.field)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(pal.field_edge, 1))
        p.drawPath(frame)
        if selected or hot:
            p.setPen(QPen(pal.text if selected else pal.sub, u(1.4)))
            p.drawRoundedRect(r.adjusted(-u(3), -u(3), u(3), u(3)), u(9), u(9))

    def paintEvent(self, e):
        p = self.painter()
        pal = self.pal
        paint_glass(p, self.card(), u(20), pal, seed=7)
        owner = self.owner
        current = owner.settings_wallpapers.get(self.theme, "")
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        cap = self.box(16, self.CAPTION_TOP, 288, 12)
        owner._caption_on(p, self, cap, "luiimu wallpapers")
        if len(self.pages) > 1:
            prev, nxt = self.pager_boxes()
            for name, box, icon, enabled in (("page_prev", prev, "chevron-left", self.page > 0),
                                             ("page_next", nxt, "chevron-right",
                                              self.page < len(self.pages) - 1)):
                if self.hot == name and enabled:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(pal.hover)
                    p.drawRoundedRect(box, u(7), u(7))
                p.save()
                p.setOpacity(1.0 if enabled else 0.3)
                draw_icon(p, icon, box.center(), u(16), pal.text, 0.9)
                p.restore()
            owner._caption_on(p, self, QRectF(prev.right(), cap.top(), nxt.left() - prev.right(),
                                                 cap.height()),
                              f"{self.page + 1} / {len(self.pages)}", Qt.AlignmentFlag.AlignCenter)
        else:
            owner._caption_on(p, self, cap, f"for {self.theme} mode", right)

        page = self.pages[self.page]
        for slot, ref, _entry in page:
            r = self.builtin_box(slot)
            img = owner.thumbnail(ref, self.thumb_px)
            self._thumb_frame(p, r, img, ref == current, self.hot == f"builtin_{slot}")
        groups: dict[str, list[int]] = {}
        for slot, _ref, entry in page:
            groups.setdefault(entry.key, []).append(slot)
        for key, slots in groups.items():
            entry = next(e for _s, _r, e in page if e.key == key)
            width = len(slots) * self.PITCH_X - 8
            r = self.box(16 + slots[0] * self.PITCH_X, self.PAIR_LABEL_TOP, width, 12)
            text = QFontMetricsF(font(10.5)).elidedText(entry.label, Qt.TextElideMode.ElideRight,
                                                         u(width))
            self.text(p, r, text, font(10.5), pal.sub, Qt.AlignmentFlag.AlignCenter)
        if not page:
            self.text(p, self.box(16, self.BUILTIN_TOP, 288, 54), "no pictures in luiimu's "
                      "wallpapers folder", font(11), pal.sub, Qt.AlignmentFlag.AlignCenter)
        self.text(p, self.box(16, self.PAIR_TOP, 236, 32), "set light and dark together",
                  font(13), pal.text)
        owner._paint_toggle_on(p, self.box(260, self.PAIR_TOP + 4, 44, 24), self.pair, pal)

        cap = self.box(16, self.YOURS_CAPTION_TOP, 288, 12)
        owner._caption_on(p, self, cap, "your pictures")
        hot_pic = self.hot[4:] if self.hot and self.hot.startswith("pic_") else None
        if hot_pic is not None:
            name = Path(self.shown[int(hot_pic)]).name
            name = QFontMetricsF(font(9.5)).elidedText(name, Qt.TextElideMode.ElideMiddle, u(170))
            owner._caption_on(p, self, cap, name, right)
        elif self.pictures:
            owner._caption_on(p, self, cap, f"{len(self.shown)} found", right)

        visible = self._visible()
        for index, path in visible:
            r = self.grid_box(index)
            img = _PICTURE_THUMBS.get((path, self.thumb_px.width(), self.thumb_px.height()))
            self._thumb_frame(p, r, img, wallpapers.source(current) == Path(path),
                              self.hot == f"pic_{index}")
        if not visible:
            if self.searching:
                note = "looking for pictures…"
            elif self.pictures:
                note = "no matches"
            else:
                note = "no pictures found"
            self.text(p, self.box(16, self.GRID_TOP, 288, 4 * self.PITCH_Y - 8), note,
                      font(12), pal.sub, Qt.AlignmentFlag.AlignCenter)
        elif self._max_scroll():
            # A slim scroll mark in the right margin.
            track = self.GRID_ROWS * self.PITCH_Y - 8
            rows = (len(self.shown) + 3) // 4
            length = max(u(16), u(track) * self.GRID_ROWS / rows)
            top = u(self.GRID_TOP) + (u(track) - length) * self.scroll / self._max_scroll()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(pal.divider)
            p.drawRoundedRect(QRectF(MARGIN + u(308), MARGIN + top, u(3), length), u(1.5), u(1.5))

        p.setPen(QPen(pal.divider, 1))
        p.drawLine(self.at(16, self.DIVIDER_TOP), self.at(304, self.DIVIDER_TOP))
        for key, label in (("browse", "browse…"), ("cancel", "cancel")):
            r = self.areas()[key]
            color = paint_pill(p, r, pal, False, self.hot == key)
            self.text(p, r, label, font(13), color, Qt.AlignmentFlag.AlignCenter)
