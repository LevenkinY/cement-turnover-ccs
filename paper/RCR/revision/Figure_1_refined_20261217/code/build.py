"""Build the editable, single-page draw.io master with refined academic slate-ink palette."""
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import ImageFont
import base64

out = Path(__file__).resolve().parents[1]
W, H = 1340, 1211
doc = ET.Element("mxfile", host="Electron", compressed="false")
view = ET.SubElement(doc, "diagram", name="Figure 1", id="rcr-fig1-refined")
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

from palette import (
    ink,
    sub,
    axis,
    frame_stroke,
    card_stroke,
    module_stroke,
    rule,
    white,
    soft,
    tab_bg,
    tab_stroke,
    blue,
    navy_accent,
    teal,
    teal_ink,
    rust,
    violet,
    kiln,
    bio,
    waste,
    storage,
    nodata_fill,
    radius,
)

coords = {'1': (0, 0, W, H)}
fonts = {}


def box(id, x, y, w, h, fill='none', stroke='none', lw=1.5, p='1', extra='', label=''):
    xx, yy, ww, hh = coords[p]
    if id in coords:
        raise ValueError(id)
    coords[id] = (x, y, w, h)
    style = f'rounded=0;html=0;fillColor={fill};strokeColor={stroke};strokeWidth={lw};' + extra
    if extra == 'group;':
        style = 'group;'
    el = E(root, 'mxCell', id=id, value=label, style=style, vertex='1', parent=p)
    E(el, 'mxGeometry', x=str(x - xx), y=str(y - yy), width=str(w), height=str(h), as_='geometry')
    return id


def grp(id, x, y, w, h, p='1'):
    return box(id, x, y, w, h, p=p, extra='group;')


def txt(id, x, y, w, s, size=21, b=False, c=None, a='left', p='1'):
    if c is None:
        c = ink if b else sub
    if (size, b) not in fonts:
        font = 'Arial Bold.ttf' if b else 'Arial.ttf'
        fonts[size, b] = ImageFont.truetype('/System/Library/Fonts/Supplemental/' + font, size * 5)
    lines = s.split('|')
    line_len = max(fonts[size, b].getlength(t) / 5 for t in lines)
    if line_len > w - 1:
        print('WIDTH', id, round(line_len), w)
    h = round(size * 1.2 * len(lines) + 3)
    return box(
        id,
        x,
        y - h / 2,
        w,
        h,
        p=p,
        label='\n'.join(lines),
        extra=f'text;whiteSpace=nowrap;align={a};verticalAlign=middle;spacing=0;spacingTop=0;fontFamily=Arial;fontSize={size};fontColor={c};fontStyle={int(b)};',
    )


def line(id, x, y, u, v, c=axis, lw=2.2, head=False, p='1', pts=(), ends=None, dash=False):
    xx, yy, _, _ = coords[p]
    style = f'edgeStyle=none;rounded=0;html=0;endArrow={"block" if head else "none"};endFill=1;endSize=6;strokeColor={c};strokeWidth={lw};dashed={int(dash)};'
    att = {}
    if ends:
        (a, ax, ay), (b, bx, by) = ends
        att = dict(source=a, target=b)
        style += f'exitX={ax};exitY={ay};exitPerimeter=0;entryX={bx};entryY={by};entryPerimeter=0;'
    e = E(root, 'mxCell', id=id, style=style, edge='1', parent=p, **att)
    g = E(e, 'mxGeometry', relative='1', as_='geometry')
    for q, r, key in [(x, y, 'sourcePoint'), (u, v, 'targetPoint')]:
        E(g, 'mxPoint', x=str(q - xx), y=str(r - yy), as_=key)
    if pts:
        a = E(g, 'Array', as_='points')
        for q, r in pts:
            E(a, 'mxPoint', x=str(q - xx), y=str(r - yy))


def ball(id, x, y, c, r=9, p='1'):
    return box(id, x - r, y - r, r * 2, r * 2, c, p=p, extra='ellipse;aspect=fixed;')


# Refined light-slate architectural section headers aligned with Figs. 2-5 ink palette.
def frame(id, x, y, w, h, title, tw):
    box(id, x, y, w, h, 'none', frame_stroke, 1.65)
    box(id + '-tab', x + 21, y - 20, tw, 37, tab_bg, tab_stroke, 1.3, extra='rounded=1;arcSize=14;')
    txt(id + '-name', x + 21, y - 2, tw, title, 23, True, ink, 'center')


def photo(id, name, x, y, w):
    g = grp(id, x, y, w, w * 0.984)
    b64 = base64.b64encode((out / 'maps' / (name + '.png')).read_bytes()).decode()
    box(
        id + '-map',
        x,
        y,
        w,
        w * 0.984,
        p=g,
        extra='shape=image;aspect=fixed;imageAspect=1;image=data:image/png,' + b64 + ';',
    )
    return g


# 1. Input data and calibration
frame('inputs', 16, 26, 970, 306, 'Input data and calibration', 324)
k = photo('fleet', 'Kilns_2025', 30, 47, 275)
txt('units', 37, 237, 95, 'Capacity', 18, True, ink, p=k)
for i, n in enumerate([2500, 5000, 10000]):
    y = 259 + 22 * i
    ball('cap' + str(i), 48, y, kiln, (n / 5000) ** 0.5 * radius, k)
    txt('day' + str(i), 62, y, 115, format(n, ',') + ' t/d', 18, False, sub, p=k)

box('input-boundary', 313, 52, 651, 151, soft, 'none', 1.0)


def row(id, y, label, body, x=328, xx=475):
    txt(id + '-label', x, y, xx - x - 3, label, 21, True, ink)
    txt(id + '-desc', xx, y, 960 - xx, body, 21, False, sub)


row('roster', 67, 'Kiln lines', '1,545 in 2025 and 1,528 at year end')
row('attributes', 96, 'Fleet data', 'Location, capacity and commissioning year')
row('fuel-data', 125, 'Fuel sources', 'Biomass and RDF in 5 km cells')
row('links', 154, 'Networks', '31 cement markets and 1,674 potential sinks')
row('historical', 183, 'Data checks', 'Provincial capacity and historical kiln output')

box('base-boundary', 313, 210, 651, 103, soft, 'none', 1.0)
row('calibration', 230, 'Calibration', '2025 output and 5% alternative fuel heat share')
row('demand', 261, 'Demand', 'Central (REF), REF-Slow or REF-Deep decline')
row('time', 292, 'Horizon', '2025–2060 in five-year steps')

# Right column: Spatial inputs
frame('layers', 1032, 26, 293, 1165, 'Spatial inputs', 188)
line(
    'spatial-input',
    1032,
    139,
    986,
    139,
    axis,
    2.6,
    True,
    ends=(('layers', 0, 113 / 1165), ('inputs', 1, 113 / 306)),
)

for i, (name, title, note, y) in enumerate(
    [
        ('Storage', 'CO₂ storage sites', 'By storage type', 52),
        ('Biomass_2060', 'Biomass supply in 2060', 'Per 25 km grid cell', 431),
        ('RDF_2060', 'RDF supply in 2060', 'By province', 800),
    ]
):
    x = 1036
    txt(name + '-title', x, y + 17, 284, title, 22, True, ink, 'center')
    txt(name + '-subtitle', x, y + 46, 284, note, 20, False, sub, 'center')
    if i:
        line(name + '-rule', 1047, y - 14, 1310, y - 14, rule, 1.35)
    g = photo(name + 'layer', name, x, y + 63, 285)
    if i == 0:
        for j, (lab, clr) in enumerate(zip(('DSA', 'EOR', 'Both'), storage)):
            y0 = y + 277 + 26 * j
            box('sq' + str(j), 1048, y0 - 8, 16, 16, clr, p=g)
            txt('key' + str(j), 1073, y0, 90, lab, 19, False, sub, p=g)
    else:
        colors = bio if i == 1 else waste
        txt(name + '-unit', 1046, y + 281, 120, 'ktce/yr', 19, True, ink, p=g)
        seg = 29
        for j in range(4):
            box(
                name + '-gradient' + str(j),
                1047 + seg * j,
                y + 299,
                seg + 0.5,
                13,
                colors[j],
                p=g,
                extra='gradientColor=' + colors[j + 1] + ';gradientDirection=east;',
            )
        ticks = ['0', '9', '36'] if i == 1 else ['0', '410', '820']
        for j, v in enumerate(ticks):
            tx = 1047 + (seg * 2) * j - (0 if j == 0 else 19 if j == 1 else 38)
            txt(name + '-tick' + str(j), tx, y + 330, 38, v, 19, False, sub, ['left', 'center', 'right'][j], g)
    if i == 2:
        box('nodata', 1048, y + 356, 16, 13, nodata_fill, frame_stroke, 0.9)
        txt('nodata-label', 1073, y + 362, 130, 'No data', 18, False, sub)

# 2. Optimization model
frame('model', 16, 375, 970, 385, 'Optimization model', 255)
line('calibrate-to-model', 501, 332, 501, 375, axis, 2.6, True, ends=(('inputs', 0.5, 1), ('model', 0.5, 0)))

box('model-summary', 34, 402, 934, 129, soft)
box('obj-accent', 34, 402, 4, 63, navy_accent)
box('con-accent', 34, 466, 4, 65, '#8FA3B0')
line('model-sep', 48, 465, 954, 465, rule, 1.25)
txt('obj-label', 50, 433, 135, 'Objective', 22, True, ink)
txt(
    'obj-body',
    191,
    433,
    766,
    'Minimize the discounted cost of kiln turnover, operations, fuel substitution,|product freight and CCS under perfect foresight.',
    21,
    False,
    sub,
)
txt('limits', 50, 498, 137, 'Constraints', 22, True, ink)
txt(
    'limit-detail',
    191,
    498,
    770,
    'Cement balance, capacity decline, utilization, kiln heat, fuel access, CO₂|injection and storage limits, cumulative carbon budget and 2060 cap',
    21,
    False,
    sub,
)
box('milp-mask', 565, 360, 394, 30, white)
txt('milp', 565, 375, 394, 'Mixed-integer linear program (MILP)', 21, True, sub, 'center')

# Core modules with subtle semantic top accent bars bridging inputs & counterfactuals
module_specs = [
    (34, 236, 'Capacity turnover', 'Retention or exit|Same-site renewal|Kiln utilization', kiln),
    (373, 237, 'Clinker production', 'Output by kiln|Fuel and process|CO₂ emissions', frame_stroke),
    (729, 239, 'Mitigation', 'Fuel substitution|CO₂ capture,|transport and storage', teal),
]
for i, (x, w, title, body, acc) in enumerate(module_specs):
    g = grp('module' + str(i), x, 552, w, 146)
    box(g + '-box', x, 552, w, 146, white, module_stroke, 1.35, p=g)
    box(g + '-accent', x, 552, w, 3.5, acc, p=g)
    txt(g + '-title', x + 4, 582, w - 8, title, 22, True, ink, 'center', g)
    txt(g + '-body', x + 4, 647, w - 8, body, 21, False, sub, 'center', g)

for i, (a, b, x, u, y, desc) in enumerate(
    [(0, 1, 270, 373, 636, 'Capacity'), (1, 2, 610, 729, 615, 'Kiln heat &|flue gas'), (2, 1, 729, 610, 675, 'Abatement')]
):
    line(
        'flow' + str(i),
        x,
        y,
        u,
        y,
        axis,
        2.25,
        True,
        ends=(('module' + str(a), int(x < u), (y - 552) / 146), ('module' + str(b), int(x > u), (y - 552) / 146)),
    )
    txt('flowlab' + str(i), min(x, u), y - (30 if i == 1 else 20), abs(x - u), desc, 19, False, sub, 'center')

line(
    'feedback',
    848.5,
    698,
    152,
    698,
    axis,
    2.2,
    True,
    pts=[(848.5, 728), (152, 728)],
    ends=(('module2', 0.5, 1), ('module0', 0.5, 1)),
)
box('feedback-label-bg', 285, 711, 432, 33, white)
txt('feedback-label', 285, 728, 432, 'Site-specific mitigation costs and potential', 21, False, sub, 'center')

# 3. Counterfactual design
frame('design', 16, 804, 970, 387, 'Counterfactual design', 288)
box('central-mask', 615, 788, 344, 31, white)
txt('central', 615, 804, 344, 'Central demand path (REF)', 21, True, sub, 'center')
line('model-to-design', 501, 760, 501, 804, axis, 2.6, True, ends=(('model', 0.5, 1), ('design', 0.5, 0)))

card_specs = [
    ('s1', 34, 254, 'Spatial planning', blue, '#EDF4F8'),
    ('s4', 322, 338, 'National allocation', frame_stroke, '#F1F4F6'),
    ('s5', 700, 268, 'Implementation', teal, '#EAF4F2'),
]
for id, x, w, header, c, bg in card_specs:
    g = grp(id, x, 831, w, 208)
    box(id + '-bg', x, 831, w, 208, white, card_stroke, 1.25, p=g)
    box(id + '-top', x + 0.6, 831.6, w - 1.2, 45, bg, p=g)
    box(id + '-accent', x, 831, w, 4, c, p=g)
    txt(id + '-header', x + 2, 856, w - 4, header, 22, True, ink, 'center', g)
    line(id + '-rule', x + 12, 955, x + w - 12, 955, rule, 1.2, p=id)

txt('spatial', 37, 915, 248, 'Kilns compete for fuel|within 50 km in the|same province.', 20, False, sub, 'center', 's1')
txt('schedule', 37, 978, 248, 'Spatial reference (REF)', 21, True, blue, 'center', 's1')
txt('schedule-info', 37, 1015, 248, 'Fuel use and prices', 20, False, sub, 'center', 's1')
txt(
    'match',
    326,
    915,
    330,
    'Match REF’s national quantity and|mean delivered price for each|fuel and year.',
    20,
    False,
    sub,
    'center',
    's4',
)
txt(
    'restore',
    705,
    915,
    258,
    'Restore local supply,|competition and costs.|Drop national fuel rules.',
    20,
    False,
    sub,
    'center',
    's5',
)

for i, (suffix, plan_txt, impl_txt, color) in enumerate(
    [
        ('Y', 'POOL · National fuel pool', 'POOL-Imp · Fix POOL', rust),
        ('N', 'PROP · By clinker output', 'PROP-Imp · Fix PROP', violet),
    ]
):
    y = 978 + i * 37
    txt('plan' + suffix, 335, y, 311, plan_txt, 21, True, color, p='s4')
    txt('impl' + suffix, 712, y, 249, impl_txt, 21, True, color, p='s5')
    line(
        'carry' + suffix,
        660,
        y,
        700,
        y,
        color,
        2.55,
        True,
        ends=(('s4', 1, (y - 831) / 208), ('s5', 0, (y - 831) / 208)),
    )

line(
    'match-route',
    288,
    995,
    322,
    915,
    blue,
    2.45,
    True,
    pts=[(305, 995), (305, 915)],
    ends=(('s1', 1, 164 / 208), ('s4', 0, 84 / 208)),
)

# Implementation summary strip with teal left anchor
box('commit', 34, 1052, 934, 68, '#F2F7F6')
box('commit-accent', 34, 1052, 4, 68, teal)
txt('commit-title', 50, 1071, 255, 'Fixed at implementation', 21, True, teal_ink)
txt('commit-body', 312, 1071, 646, 'Operation and same-site renewal by kiln and year', 21, False, sub)
txt('free-title', 50, 1101, 255, 'Reoptimized', 21, True, teal_ink)
txt('free-body', 312, 1101, 646, 'Output, fuel purchases, shipments and all CCS decisions', 21, False, sub)

# Commitment loss strip with warm rust left anchor
box('loss-bg', 34, 1132, 934, 44, '#FAF4EE', '#E4D2C5', 0.9)
box('loss-accent', 34, 1132, 4, 44, rust)
txt(
    'loss',
    44,
    1154,
    916,
    'Commitment loss = POOL-Imp or PROP-Imp minimum cost − Unrestricted spatial optimum (G*)',
    20,
    True,
    ink,
    'center',
)

for el in root.iter():
    if 'as_' in el.attrib:
        el.set('as', el.attrib.pop('as_'))
ET.indent(doc)
ET.ElementTree(doc).write(out / 'Figure_1_refined.drawio', encoding='utf-8', xml_declaration=True)
print('Cells', len(root))
