"""Typesetting in millimetres. One renderer for proofs and publication PNGs."""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon, Rectangle
from matplotlib.text import Text
from PIL import Image
from shapely.geometry import LineString
from shapely.geometry import box as polygon_box
from shapely.strtree import STRtree

INK = "#192f3e"
SUB = "#415969"
AXIS = "#647984"
GRID = "#d6e0e4"
PALE = "#edf2f4"
BLUE = "#176499"
NAVY = "#245474"
INHERITED = "#3b6788"
GREEN = "#59ac92"
TEAL = "#007869"
ORANGE = "#bf501b"
RUST = "#a14018"
VIOLET = "#705490"
REST = "#ccd7dd"
WHITE = "#ffffff"
MM = 25.4
BODY = 8.0
NOTE = 7.5
HEAD = 8.8
MIN_FONT = 7.2

mpl.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans"],
        "font.size": BODY,
        "text.color": INK,
        "axes.unicode_minus": True,
        "axes.axisbelow": True,
        "axes.linewidth": 0.55,
        "axes.edgecolor": AXIS,
        "axes.facecolor": WHITE,
        "figure.facecolor": WHITE,
        "savefig.facecolor": WHITE,
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "text.hinting": "none",
        "text.antialiased": True,
        "lines.dash_capstyle": "butt",
        "lines.solid_capstyle": "butt",
        "path.simplify": False,
        "legend.frameon": False,
        "hatch.linewidth": 0.25,
        "mathtext.fontset": "dejavusans",
    }
)


def signed(x, decimals=1):
    return f"{x:+.{decimals}f}".replace("-", "−")


class Page:
    """All public coordinates are measured from the upper left."""

    def __init__(self, num, height, dpi):
        self.num = num
        self.w, self.h = 180.0, float(height)
        self.dpi = dpi
        self.f = Figure(figsize=(self.w / MM, self.h / MM), dpi=dpi, facecolor=WHITE)
        FigureCanvasAgg(self.f)
        self.tr = self.f.transFigure
        self.notes = []
        self.geography = []
        self.strokes = []

    def axes(self, x, y, w, h, z=0):
        ax = self.f.add_axes((x / self.w, 1 - (y + h) / self.h, w / self.w, h / self.h), zorder=z)
        ax.set_axis_off()
        return ax

    def text(self, x, y, t, sz=BODY, c=INK, align="left", bold=False, *, va="center", rotation=0, **kw):
        return self.f.text(
            x / self.w,
            1 - y / self.h,
            str(t),
            ha=align,
            va=va,
            fontsize=sz,
            weight="bold" if bold else "normal",
            color=c,
            linespacing=1.15,
            rotation=rotation,
            rotation_mode="anchor",
            zorder=20,
            **kw,
        )

    def head(self, x, y, letter, title=""):
        self.text(x, y, letter, 11.5, bold=True)
        if title:
            self.text(x + 6.0, y + 0.15, title, HEAD, bold=True)

    def line(self, x1, y1, x2, y2, c=AXIS, lw=0.55, ls="-", z=5):
        self.path([x1, x2], [y1, y2], c, lw, ls, z)

    def path(self, x, y, c=AXIS, lw=0.55, ls="-", z=5):
        self.strokes.append(LineString(list(zip(x, y))))
        self.f.add_artist(
            Line2D(
                np.asarray(x) / self.w,
                1 - np.asarray(y) / self.h,
                transform=self.tr,
                color=c,
                lw=lw,
                ls=ls,
                zorder=z,
                solid_joinstyle="round",
            )
        )

    def rect(self, x, y, w, h, c, ec="none", lw=0, z=3, **kw):
        if w < 0 or h < 0:
            raise ValueError("Rectangle width/height must be positive")
        self.f.add_artist(
            Rectangle(
                (x / self.w, 1 - (y + h) / self.h),
                w / self.w,
                h / self.h,
                transform=self.tr,
                fc=c,
                ec=ec,
                lw=lw,
                zorder=z,
                **kw,
            )
        )

    def polygon(self, pts, c, z=2):
        self.f.add_artist(
            Polygon(
                [(x / self.w, 1 - y / self.h) for x, y in pts],
                closed=True,
                transform=self.tr,
                fc=c,
                ec="none",
                zorder=z,
            )
        )

    def dot(self, x, y, c, ms=4.6, mark="o", ec=WHITE, lw=0.45, z=8):
        self.f.add_artist(
            Line2D(
                [x / self.w],
                [1 - y / self.h],
                transform=self.tr,
                marker=mark,
                mfc=c,
                mec=ec,
                ms=ms,
                mew=lw,
                ls="none",
                zorder=z,
            )
        )

    def cap(self, x, y1, y2, c, lw=1.7, half=1.3):
        self.line(x, y1, x, y2, c, lw)
        for y in [y1, y2]:
            self.line(x - half, y, x + half, y, c, 1.05, z=6)

    def key(self, x, y, c, label, *, mark=None, sz=NOTE, ms=5.2, ec="none"):
        if mark is None:
            self.rect(x, y - 1.1, 4.0, 2.2, c, ec=ec, lw=0.4)
        else:
            self.dot(x + 2, y, c, ms, mark, ec=ec, lw=0.45)
        self.text(x + 5.45, y, label, sz, SUB)

    def vertical_scale(self, x, x2, fn, ticks, unit="", ticksz=NOTE):
        for tick in ticks:
            y = fn(tick)
            self.text(x - 2.0, y, f"{tick:g}", ticksz, SUB, "right")
            self.line(x, y, x2, y, GRID if tick else AXIS, 0.45 if tick else 0.7, z=1)
        if unit:
            self.text(x, fn(ticks[-1]) - 5.0, unit, NOTE, SUB)

    def check_layout(self):
        self.f.canvas.draw()
        renderer = self.f.canvas.get_renderer()
        bb, texts = self.f.bbox, []
        mm = MM / self.dpi
        coastal = STRtree(self.geography)
        rules = STRtree(self.strokes)
        margins = []
        for t in self.f.findobj(Text):
            if not t.get_visible() or not t.get_text().strip():
                continue
            box = t.get_window_extent(renderer)
            if not (box.width and box.height):
                continue
            if not all(math.isfinite(k) for k in box.bounds):
                raise ValueError("Non-finite text position")
            if box.x0 < 0 or box.y0 < 0 or box.x1 > bb.x1 or box.y1 > bb.y1:
                self.notes.append(f"Clipped: {t.get_text()}")
            if t.get_fontsize() < MIN_FONT:
                self.notes.append(f"Small text: {t.get_text()}")
            bounds = polygon_box(box.x0 * mm, self.h - box.y1 * mm, box.x1 * mm, self.h - box.y0 * mm)
            if len(coastal.query(bounds.buffer(0.2), predicate="intersects")):
                self.notes.append(f"Cartography under {t.get_text()}")
            if len(rules.query(bounds, predicate="intersects")):
                self.notes.append(f"Stroke under {t.get_text()}")
            margins.append(min(box.x0, box.y0, bb.x1 - box.x1, bb.y1 - box.y1) * mm)
            for other, rect in texts:
                if rect.overlaps(box):
                    self.notes.append(f"Intersecting text: {other.get_text()} / {t.get_text()}")
            texts.append((t, box))
        if not texts:
            raise ValueError("Empty figure")
        return {
            "text_runs": len(texts),
            "minimum_pt": min(t.get_fontsize() for t, _ in texts),
            "min_text_margin_mm": min(margins),
            "map_features_checked": len(self.geography),
            "strokes_checked": len(self.strokes),
            "layout_warnings": self.notes,
        }

    def save(self, dest: Path, proof=False):
        qa = self.check_layout()
        if self.notes and not proof:
            raise ValueError(str(self.notes))
        dest.mkdir(exist_ok=True, parents=True)
        out = dest / f"Figure_{self.num}.png"
        # Save the actual Agg raster audited above. No resize, crop or postprocessing.
        rgba = Image.frombuffer(
            "RGBA", self.f.canvas.get_width_height(), self.f.canvas.buffer_rgba(), "raw", "RGBA", 0, 1
        )
        rgb = rgba.convert("RGB")
        rgb.save(out, format="PNG", dpi=(self.dpi, self.dpi), compress_level=6)
        qa.update({"width_mm": self.w, "height_mm": self.h, "pixels": list(rgb.size), "dpi": self.dpi})
        self.f.clear()
        return qa
