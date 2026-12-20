"""Shared colours for map fills, native legends and model elements (refined slate-ink palette aligned with Figs. 2-5)."""
ink = '#192F3E'
sub = '#415969'
axis = '#4A6272'
frame_stroke = '#5E727F'
card_stroke = '#B2C1CB'
module_stroke = '#A8B9C4'
rule = '#CFD9DF'
white = '#FFFFFF'
soft = '#F4F7F9'
tab_bg = '#EBF1F5'
tab_stroke = '#7D93A1'

blue = '#22618A'
navy_accent = '#245474'
teal = '#1D7468'
teal_ink = '#175950'
rust = '#A44722'
violet = '#684F86'
kiln = '#416581'

bio = ['#F2F7F5', '#D3E5DF', '#A3C7BF', '#719F98', '#275A54']
waste = ['#FBF7F1', '#EEDCC4', '#DDB68C', '#C4814E', '#9E4E26']
storage = ['#92B9CF', '#C98245', '#684F86']
nodata_fill = '#DCE2E6'
map_edge = '#687D8A'

# The 180 mm internal map panel is placed at 275 drawing units.
# Radius refers to the 5000 t/d line. Bubble area is linear in daily capacity.
radius = 2.38
marker_area = (2 * radius * 180 / 275 * 72 / 25.4) ** 2
