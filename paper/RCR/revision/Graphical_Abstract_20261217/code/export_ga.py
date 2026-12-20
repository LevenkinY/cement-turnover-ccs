"""Render 600 dpi and 300 dpi RGB PNGs + preview from draw.io cropped vector PDF."""
import sys
from pathlib import Path
import pymupdf
from PIL import Image
import numpy as np

OUT = Path(__file__).resolve().parents[1]
doc = pymupdf.open(sys.argv[1])
assert len(doc) == 1
p = doc[0]

for key in ["55.6%", "26.1%", "47.3", "1,528", "344", "50 km", "Spatial planning (REF)", "POOL-Imp", "112 REF-only", "91 POOL-only"]:
    assert key in p.get_text(), f"Missing text in exported PDF: {key}"

# 10 x 4 inches (exact 2.5:1 Elsevier Graphical Abstract aspect ratio)
# 600 dpi -> 6000 x 2400 px; 300 dpi -> 3000 x 1200 px (exceeds Elsevier 1328x531 minimum cleanly)
for width_px, dpi, fname in [
    (6000, 600, "Graphical_Abstract_600dpi.png"),
    (3000, 300, "Graphical_Abstract_300dpi.png"),
]:
    z = width_px / p.rect.width
    pm = p.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
    pm.set_dpi(dpi, dpi)
    target = OUT / fname
    pm.save(str(target))
    im = Image.open(target)
    print(f"{fname}: {im.size}, dpi={im.info.get('dpi')}, mode={im.mode}")
    if dpi == 600:
        prev = im.resize((1500, round(1500 * im.size[1] / im.size[0])), Image.Resampling.LANCZOS)
        prev.save(OUT / "Graphical_Abstract_preview.png")
