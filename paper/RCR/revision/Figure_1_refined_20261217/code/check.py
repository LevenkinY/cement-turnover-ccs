"""Confirm draw.io assets, structure, typography, and WCAG contrast ratios."""
import hashlib, base64, re
from pathlib import Path
from xml.etree import ElementTree as ET

base = Path(__file__).resolve().parents[1]
root = ET.parse(base / 'Figure_1_refined.drawio')
cells = root.findall('.//mxCell')
ids = {c.get('id') for c in cells}
assert len(cells) == len(ids)
for c in cells:
    for k in ['parent', 'source', 'target']:
        if c.get(k):
            assert c.get(k) in ids

images = [c for c in cells if 'image=data:image/' in c.get('style', '')]
assert len(images) == 4
digest = lambda b: hashlib.sha256(b).hexdigest()
assert {digest(p.read_bytes()) for p in (base / 'maps').glob('*.png')} == {
    digest(base64.b64decode(c.get('style').split('image/png,')[1].split(';')[0])) for c in images
}

texts = [c for c in cells if c.get('value')]
fs = [int(re.search(r'fontSize=(\d+)', c.get('style')).group(1)) for c in texts]
assert min(fs) * 161.5 / 25.4 * 72 / 1340 > 6
print(
    len(texts),
    'text cells,',
    len(images),
    'matching embedded maps,',
    sum(c.get('edge') == '1' for c in cells),
    'edges, minimum font',
    min(fs),
)

entries = {c.get('id'): c for c in cells}
for edge, source, target in [
    ('spatial-input', 'layers', 'inputs'),
    ('calibrate-to-model', 'inputs', 'model'),
    ('model-to-design', 'model', 'design'),
    ('match-route', 's1', 's4'),
    ('carryY', 's4', 's5'),
    ('carryN', 's4', 's5'),
]:
    assert (entries[edge].get('source'), entries[edge].get('target')) == (source, target)

for rule_key, plan_prefix, impl_prefix in [
    ('Y', 'POOL · ', 'POOL-Imp · Fix POOL'),
    ('N', 'PROP · ', 'PROP-Imp · Fix PROP'),
]:
    assert entries['plan' + rule_key].get('value').startswith(plan_prefix)
    assert entries['impl' + rule_key].get('value') == impl_prefix


def lum(hexcode):
    a = [int(hexcode[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(w * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), a))


fg = {re.search(r'fontColor=(#[a-fA-F0-9]+)', c.get('style')).group(1) for c in texts}
low = min((lum('#EBF1F5') + 0.05) / (lum(c) + 0.05) for c in fg)
assert low >= 4.5, f'Contrast too low: {low:.2f}'
print('Minimum label contrast against tinted backgrounds:', round(low, 2))
print('Distinct text colours:', sorted(fg))
