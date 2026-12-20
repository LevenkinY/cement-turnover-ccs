"""Use draw.io's temporary cropped PDF to avoid the desktop bitmap tile limit."""
import sys
from pathlib import Path
import pymupdf
from PIL import Image
import numpy as np
out=Path(__file__).resolve().parents[1]
doc=pymupdf.open(sys.argv[1])
assert len(doc)==1 and len(doc[0].get_images())==4
p=doc[0]
for text in ['POOL', 'PROP', 'POOL-Imp', 'PROP-Imp', 'REF-Slow', 'REF-Deep', 'Commitment loss', '1,545', '1,528']:
    assert text in p.get_text()
thumb=[]
for w,dpi in [(4252,600),(8503,1200)]:
    z=(w-.15)/p.rect.width
    pm=p.get_pixmap(matrix=pymupdf.Matrix(z,z))
    assert pm.width==w
    pm.set_dpi(dpi,dpi)
    target=out/f'Figure_1_{dpi}dpi.png'
    pm.save(str(target))
    del pm
    im=Image.open(target)
    assert im.mode=='RGB' and abs(im.info['dpi'][0]-dpi)<.02
    print(target.name,im.size,im.info['dpi'])
    im.thumbnail((1330,1300),Image.Resampling.LANCZOS)
    im=im.resize((1330,round(1330*p.rect.height/p.rect.width)))
    thumb.append(np.asarray(im,dtype=float))
    if dpi==1200: im.save(out/'Figure_1_preview.png')
assert np.mean(abs(thumb[0]-thumb[1]))<5
for t in thumb:
    assert all((chunk<180).mean()>.005 for chunk in np.array_split(t,10))
print('Mean pixel difference',np.mean(abs(thumb[0]-thumb[1])))
