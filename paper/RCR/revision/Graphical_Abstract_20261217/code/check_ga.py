"""Validate Graphical Abstract draw.io structure, font sizes, and WCAG contrast."""
import re
from pathlib import Path
from xml.etree import ElementTree as ET

OUT = Path(__file__).resolve().parents[1]
root = ET.parse(OUT / "Graphical_Abstract_R1.drawio")
cells = root.findall(".//mxCell")
ids = {c.get("id") for c in cells}
assert len(cells) == len(ids), "Duplicate IDs found"

texts = [c for c in cells if c.get("value")]
fs = [float(re.search(r"fontSize=([0-9.]+)", c.get("style")).group(1)) for c in texts]
# At Elsevier 13 cm thumbnail width (5.12 in = 368.5 pt), font scale = 368.5 / 1500 = 0.246
# Actually at 10 in full width = 720 pt, min font in pt = min(fs) * 720 / 1500
print(f"Text cells: {len(texts)}, min font: {min(fs)} (={min(fs)*720/1500:.1f} pt at 10 in width)")


def lum(hexcode):
    a = [int(hexcode[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(w * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), a))


fg = {
    re.search(r"fontColor=(#[a-fA-F0-9]+)", c.get("style")).group(1)
    for c in texts
    if c.get("id") not in {"h1-num", "h2-num", "h3-num"}
}
low = min((lum("#EDF4F8") + 0.05) / (lum(c) + 0.05) for c in fg)
assert low >= 4.5, f"Contrast too low: {low:.2f}"
print(f"Minimum contrast against tinted backgrounds: {low:.2f}")
print("Distinct non-white text colors:", sorted(fg))
