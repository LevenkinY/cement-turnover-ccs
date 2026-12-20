"""Build the editable draw.io master for the R1 Graphical Abstract (1500x600, 2.5:1 Elsevier ratio)."""
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import ImageFont
from icons import make_icons

OUT = Path(__file__).resolve().parents[1]
W, H = 1500, 600

# Shared palette aligned 100% with Figure_1_refined and Figures 2-5
INK = "#192F3E"
SUB = "#415969"
AXIS = "#4A6272"
FRAME = "#5E727F"
CARD_BORDER = "#C3D0D8"
RULE = "#D4DEE4"
WHITE = "#FFFFFF"
SOFT = "#F4F7F9"
TAB_BG = "#EBF1F5"

BLUE = "#22618A"
BLUE_BG = "#EDF4F8"
BLUE_BD = "#B8D0DF"

TEAL = "#1D7468"
TEAL_INK = "#175950"
TEAL_BG = "#EDF6F4"
TEAL_BD = "#B5D5CE"

RUST = "#A44722"
RUST_BG = "#FAF3EE"
RUST_BD = "#E2C9B8"

doc = ET.Element("mxfile", host="Electron", compressed="false")
view = ET.SubElement(doc, "diagram", name="Graphical Abstract", id="rcr-ga-r1")
model = ET.SubElement(
    view,
    "mxGraphModel",
    grid="0",
    guides="1",
    page="1",
    pageScale="1",
    pageWidth=str(W),
    pageHeight=str(H),
    background="#ffffff",
    math="0",
    shadow="0",
)
root = ET.SubElement(model, "root")
E = ET.SubElement
E(root, "mxCell", id="0")
E(root, "mxCell", id="1", parent="0")

coords = {"1": (0, 0, W, H)}
fonts = {}
icons = make_icons()


def box(id, x, y, w, h, fill="none", stroke="none", lw=1.3, p="1", extra="", label=""):
    xx, yy, _, _ = coords[p]
    if id in coords:
        raise ValueError(f"Duplicate id: {id}")
    coords[id] = (x, y, w, h)
    style = f"rounded=0;html=0;fillColor={fill};strokeColor={stroke};strokeWidth={lw};" + extra
    if extra == "group;":
        style = "group;"
    el = E(root, "mxCell", id=id, value=label, style=style, vertex="1", parent=p)
    E(el, "mxGeometry", x=str(x - xx), y=str(y - yy), width=str(w), height=str(h), as_="geometry")
    return id


def grp(id, x, y, w, h, p="1"):
    return box(id, x, y, w, h, p=p, extra="group;")


def svg_img(id, name, x, y, w, h, p="1"):
    return box(
        id,
        x,
        y,
        w,
        h,
        p=p,
        extra=f"shape=image;aspect=fixed;imageAspect=1;image=data:image/svg+xml,{icons[name]};",
    )


def txt(id, x, y, w, s, size=18, b=False, c=None, a="left", p="1"):
    """y denotes vertical centre."""
    if c is None:
        c = INK if b else SUB
    if (size, b) not in fonts:
        font = "Arial Bold.ttf" if b else "Arial.ttf"
        fonts[size, b] = ImageFont.truetype("/System/Library/Fonts/Supplemental/" + font, size * 5)
    lines = s.split("|")
    line_len = max(fonts[size, b].getlength(t) / 5 for t in lines)
    if line_len > w - 1:
        print("WIDTH_WARN", id, round(line_len), ">", w)
    h = round(size * 1.22 * len(lines) + 3)
    return box(
        id,
        x,
        y - h / 2,
        w,
        h,
        p=p,
        label="\n".join(lines),
        extra=f"text;whiteSpace=nowrap;align={a};verticalAlign=middle;spacing=0;spacingTop=0;fontFamily=Arial;fontSize={size};fontColor={c};fontStyle={int(b)};",
    )


def line(id, x, y, u, v, c=AXIS, lw=2.2, head=True, start_head=False, p="1", pts=(), ends=None, dash=False):
    xx, yy, _, _ = coords[p]
    style = (
        f'edgeStyle=none;rounded=0;html=0;'
        f'endArrow={"block" if head else "none"};endFill=1;endSize=5.5;'
        f'startArrow={"block" if start_head else "none"};startFill=1;startSize=5.5;'
        f"strokeColor={c};strokeWidth={lw};dashed={int(dash)};"
    )
    att = {}
    if ends:
        (a, ax, ay), (b, bx, by) = ends
        att = dict(source=a, target=b)
        style += f"exitX={ax};exitY={ay};exitPerimeter=0;entryX={bx};entryY={by};entryPerimeter=0;"
    e = E(root, "mxCell", id=id, style=style, edge="1", parent=p, **att)
    g = E(e, "mxGeometry", relative="1", as_="geometry")
    for q, r, key in [(x, y, "sourcePoint"), (u, v, "targetPoint")]:
        E(g, "mxPoint", x=str(q - xx), y=str(r - yy), as_=key)
    if pts:
        a = E(g, "Array", as_="points")
        for q, r in pts:
            E(a, "mxPoint", x=str(q - xx), y=str(r - yy))


# Explicit full-canvas white backdrop to lock exact 2.5:1 (1500x600) Elsevier ratio & crisp outer margins
box("canvas-bg", 0, 0, W, H, WHITE, "none", 0)

# =====================================================================
# COLUMN HEADERS (3-column horizontal narrative)
# =====================================================================
col_headers = [
    ("h1", 26, 434, "1", "Planning conditions", BLUE),
    ("h2", 494, 496, "2", "Co-optimization & commitment", INK),
    ("h3", 1024, 450, "3", "Consequences", RUST),
]
for hid, x, w, num, title, badge_c in col_headers:
    box(hid + "-badge", x, 19, 26, 26, badge_c, extra="rounded=1;arcSize=26;")
    txt(hid + "-num", x, 32, 26, num, 16, True, WHITE, "center")
    txt(hid + "-title", x + 35, 32, w - 35, title, 23, True, INK, "left")
    line(hid + "-rule", x, 55, x + w, 55, RULE, 1.5, head=False)

# Inter-column flow arrows
line("col1-to-col2", 463, 180, 490, 180, BLUE, 2.8, head=True)
line("col2b-to-col3", 993, 178, 1020, 178, BLUE, 2.6, head=True)
line("col2a-to-col3", 993, 452, 1020, 452, RUST, 2.8, head=True)


# =====================================================================
# COLUMN 1: PLANNING CONDITIONS (x=26..460, w=434)
# =====================================================================
# 1A: Declining demand & fleet contraction (y=68..236, h=168)
box("c1a-bg", 26, 68, 434, 168, WHITE, CARD_BORDER, 1.2)
box("c1a-bar", 26, 68, 434, 3.5, BLUE)
txt("c1a-head", 40, 88, 406, "Declining demand & fleet contraction", 18, True, INK)
svg_img("c1a-curve", "demand_curve", 38, 108, 196, 93)
# Right side contraction stats + kiln icons
txt("c1a-big", 246, 126, 200, "1,528 → 344", 26, True, BLUE)
txt("c1a-sub", 246, 152, 200, "clinker lines (2025–2060)", 14.5, False, SUB)
svg_img("c1a-kilns", "fleet_shrink", 246, 168, 170, 34)
txt("c1a-note", 246, 214, 204, "211 core lines across all 3 paths", 13.5, False, SUB)

# 1B: Local 50 km fuel access conceptual schematic (y=250..406, h=156)
box("c1b-bg", 26, 250, 434, 156, WHITE, CARD_BORDER, 1.2)
box("c1b-bar", 26, 250, 434, 3.5, TEAL)
txt("c1b-head", 40, 270, 406, "Local fuel competition shapes site value", 18, True, INK)
svg_img("c1b-map", "local_access", 38, 288, 196, 107)
txt("c1b-p1", 248, 309, 202, "5 km supply cells", 16, True, INK)
txt("c1b-p1s", 248, 329, 202, "Kilns compete within 50 km", 14.5, False, SUB)
txt("c1b-p2", 248, 358, 202, "Site-specific access", 16, True, TEAL_INK)
txt("c1b-p2s", 248, 378, 202, "Early exits strand nearby fuel", 14.5, False, SUB)

# 1C: Spatially uneven fuels & storage sinks (y=420..574, h=154)
box("c1c-bg", 26, 420, 434, 154, SOFT, CARD_BORDER, 1.15)
txt("c1c-head", 40, 441, 406, "Spatially uneven fuels & CO₂ storage", 17.5, True, INK)
res_specs = [
    ("bio", "icon_biomass", "Biomass", "58.0 Mtce", 42),
    ("rdf", "icon_rdf", "RDF", "6.9 Mtce", 148),
    ("dsa", "icon_dsa", "DSA sinks", "Saline", 254),
    ("eor", "icon_eor", "EOR sinks", "Oil fields", 360),
]
for rid, icon_name, label, sublab, rx in res_specs:
    box("res-card-" + rid, rx, 460, 94, 100, WHITE, "#D5DFE6", 1.0, extra="rounded=1;arcSize=8;")
    svg_img("res-ico-" + rid, icon_name, rx + 25, 469, 44, 44)
    txt("res-lab-" + rid, rx + 2, 526, 90, label, 15, True, INK, "center")
    txt("res-sub-" + rid, rx + 2, 545, 90, sublab, 13, False, SUB, "center")


# =====================================================================
# COLUMN 2: CO-OPTIMIZATION & COMMITMENT (x=494..990, w=496)
# =====================================================================
# 2A: Spatial planning (REF) (y=68..278, h=210)
box("c2a-bg", 494, 68, 496, 210, BLUE_BG, BLUE_BD, 1.3)
box("c2a-bar", 494, 68, 496, 4, BLUE)
txt("c2a-head", 512, 91, 340, "Spatial planning (REF)", 20, True, BLUE)
txt("c2a-tag", 820, 91, 154, "Benchmark", 14.5, True, BLUE, "right")
txt("c2a-sub", 512, 115, 460, "Line-level MILP with 50 km provincial fuel competition", 15.5, False, SUB)

# Triangular 3-node MILP coupling (Alternative fuels on top, Carbon capture on bottom)
box("n-cap", 514, 143, 198, 108, WHITE, BLUE_BD, 1.35, extra="rounded=1;arcSize=8;")
svg_img("n-cap-ico", "kiln_blue", 597, 153, 32, 26)
txt("n-cap-t", 520, 195, 186, "Capacity turnover", 17, True, INK, "center")
txt("n-cap-b", 520, 221, 186, "Retire · Retain · Renew", 14.5, False, SUB, "center")

box("n-af", 766, 132, 204, 49, TEAL_BG, TEAL_BD, 1.35, extra="rounded=1;arcSize=8;")
txt("n-af-t", 772, 148, 192, "Alternative fuels", 16.5, True, TEAL_INK, "center")
txt("n-af-b", 772, 168, 192, "Local Biomass & RDF", 13.5, False, SUB, "center")

box("n-ccs", 766, 213, 204, 49, WHITE, BLUE_BD, 1.35, extra="rounded=1;arcSize=8;")
txt("n-ccs-t", 772, 229, 192, "Carbon capture", 16.5, True, INK, "center")
txt("n-ccs-b", 772, 249, 192, "Capture · Transport · Storage", 13.5, False, SUB, "center")

# Bidirectional arrows among the 3 nodes (clear 28 px gap for vertical arrow)
line("e-cap-af", 714, 180, 763, 158, TEAL, 2.0, head=True, start_head=True)
line("e-cap-ccs", 714, 216, 763, 236, BLUE, 2.0, head=True, start_head=True)
line("e-af-ccs", 868, 183, 868, 211, AXIS, 1.9, head=True, start_head=True)

# Clean unobstructed connector from REF down to POOL ("Match REF’s yearly fuel use & mean price")
line("b-to-a", 602, 278, 602, 316, BLUE, 2.4, head=True)
txt("b-to-a-lbl", 618, 297, 340, "Match REF’s yearly fuel use & mean price", 14, True, BLUE, "left")

# 2B: National-pool commitment (POOL -> POOL-Imp) (y=318..574, h=256)
box("c2b-bg", 494, 318, 496, 256, RUST_BG, RUST_BD, 1.3)
box("c2b-bar", 494, 318, 496, 4, RUST)
txt("c2b-head", 512, 341, 360, "National-pool commitment (POOL)", 20, True, RUST)
txt("c2b-tag", 826, 341, 148, "Counterfactual", 14.5, True, RUST, "right")
txt("c2b-sub", 512, 365, 460, "Ignores local fuel geography during fleet selection", 15.5, False, SUB)

# 3 clean vertical steps
steps_data = [
    ("st1", 385, WHITE, RUST_BD, "icon_pool", "Plan fleet POOL under a national fuel pool", INK),
    ("st2", 449, "#FFF8F3", "#D8A485", "icon_padlock", "Lock kiln operation & renewal schedule", RUST),
    ("st3", 513, TEAL_BG, TEAL_BD, "icon_pin", "Restore local routes; reoptimize (POOL-Imp)", TEAL_INK),
]
for sid, sy, sfill, sbd, sico, stext, stc in steps_data:
    box(sid + "-box", 514, sy, 456, 44, sfill, sbd, 1.3, extra="rounded=1;arcSize=12;")
    svg_img(sid + "-ico", sico, 527, sy + 10, 24, 24)
    txt(sid + "-txt", 562, sy + 22, 398, stext, 16.5, True, stc, "left")

line("st1-2", 742, 430, 742, 447, RUST, 2.2, head=True)
line("st2-3", 742, 494, 742, 511, TEAL, 2.2, head=True)


# =====================================================================
# COLUMN 3: CONSEQUENCES (x=1024..1474, w=450)
# =====================================================================
# 3A: Fleet re-selection in 2060 (y=68..246, h=178)
box("c3a-bg", 1024, 68, 450, 178, WHITE, CARD_BORDER, 1.2)
box("c3a-bar", 1024, 68, 450, 3.5, BLUE)
txt("c3a-head", 1040, 88, 418, "Fleet re-selection in 2060", 18.5, True, INK)

# Visual REF vs POOL kiln comparison strips
# Row REF
box("rowB", 1040, 105, 418, 36, BLUE_BG, BLUE_BD, 0.9, extra="rounded=1;arcSize=14;")
txt("rowB-lab", 1054, 123, 58, "REF", 15, True, BLUE)
svg_img("rowB-sh", "kiln_grey", 1122, 110, 30, 24)
txt("rowB-sht", 1158, 123, 94, "232 shared", 14.5, False, SUB)
txt("rowB-plus", 1254, 123, 18, "+", 16, True, SUB, "center")
svg_img("rowB-un", "kiln_blue", 1278, 110, 30, 24)
txt("rowB-unt", 1314, 123, 134, "112 REF-only", 15.5, True, BLUE)

# Row POOL
box("rowA", 1040, 148, 418, 36, RUST_BG, RUST_BD, 0.9, extra="rounded=1;arcSize=14;")
txt("rowA-lab", 1054, 166, 58, "POOL", 15, True, RUST)
svg_img("rowA-sh", "kiln_grey", 1122, 153, 30, 24)
txt("rowA-sht", 1158, 166, 94, "232 shared", 14.5, False, SUB)
txt("rowA-plus", 1254, 166, 18, "+", 16, True, SUB, "center")
svg_img("rowA-un", "kiln_rust", 1278, 153, 30, 24)
txt("rowA-unt", 1314, 166, 134, "91 POOL-only", 15.5, True, RUST)

# Headline number 55.6%
txt("c3a-num", 1040, 214, 110, "55.6%", 31, True, BLUE)
txt("c3a-desc", 1152, 206, 308, "of REF’s 2060 capacity differs by line", 15.5, True, INK)
txt("c3a-note", 1152, 227, 308, "88.9% masked in provincial totals", 14, False, SUB)

# 3B: CO2 capture relocation (y=260..408, h=148)
box("c3b-bg", 1024, 260, 450, 148, WHITE, CARD_BORDER, 1.2)
box("c3b-bar", 1024, 260, 450, 3.5, TEAL)
txt("c3b-head", 1040, 281, 418, "CO₂ capture relocation (2030–2060)", 18.5, True, INK)
svg_img("c3b-ico", "icon_capture_shift", 1040, 304, 116, 82)
txt("c3b-num", 1170, 323, 288, "26.1%", 31, True, TEAL)
txt("c3b-desc", 1170, 353, 288, "of common capture shifts lines", 16, True, INK)
txt("c3b-note", 1170, 377, 288, "1,170 Mt CO₂ · −25.9% AF shortfall", 14.5, False, SUB)

# 3C: Commitment loss (y=422..574, h=152)
box("c3c-bg", 1024, 422, 450, 152, RUST_BG, RUST_BD, 1.35)
box("c3c-bar", 1024, 422, 4.5, 152, RUST)
txt("c3c-head", 1042, 443, 416, "Commitment loss (2030–2060)", 18.5, True, INK)
svg_img("c3c-ico", "icon_cost_up", 1040, 466, 116, 82)
txt("c3c-num", 1168, 486, 294, "+CNY 47.3–51.0 bn", 26.5, True, RUST)
txt("c3c-desc", 1168, 517, 294, "discounted system cost (+3.0–3.2%)", 15.5, True, INK)
txt("c3c-note", 1168, 541, 294, "Driven by added & earlier capture", 14.5, False, SUB)

for el in root.iter():
    if "as_" in el.attrib:
        el.set("as", el.attrib.pop("as_"))
ET.indent(doc)
target = OUT / "Graphical_Abstract_R1.drawio"
ET.ElementTree(doc).write(target, encoding="utf-8", xml_declaration=True)
print("Wrote", target, "with", len(root), "cells.")
