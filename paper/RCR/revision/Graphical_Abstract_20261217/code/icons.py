"""Generate clean, editorial SVG vector icons for the R1 Graphical Abstract."""
from pathlib import Path
import base64

OUT = Path(__file__).resolve().parents[1] / "icons"
OUT.mkdir(exist_ok=True)

# Palette aligned 100% with Figure_1_refined and Figures 2-5
INK = "#192F3E"
SUB = "#415969"
AXIS = "#4A6272"
MUTED = "#8D9EA8"
GRID = "#DCE5EB"
BLUE = "#22618A"
BLUE_LT = "#D6E7F2"
BLUE_MID = "#5E96B8"
TEAL = "#1D7468"
TEAL_LT = "#E3F2EF"
RUST = "#A44722"
RUST_LT = "#F3DDD0"
OCHRE = "#C98245"
RDF_CLR = "#B86B38"
DSA_CLR = "#4A83A6"


def _kiln_path(tx=0, ty=0, s=1.0):
    """Architectural cement plant silhouette (preheater tower + kiln hall + stack)."""
    # Coordinates in 0..32 x 0..26 box
    return f"""<g transform="translate({tx},{ty}) scale({s})">
      <path d="M2,24 L2,14 L9,10 L9,14 L15,10 L15,24 Z" />
      <rect x="17" y="5" width="6.5" height="19" rx="0.8"/>
      <rect x="25.5" y="1.5" width="3.6" height="22.5" rx="0.8"/>
      <rect x="1" y="23.2" width="30" height="1.8" rx="0.8"/>
    </g>"""


def make_icons():
    svgs = {}

    # 1. Declining demand & fleet contraction conceptual curve (195 x 92)
    svgs["demand_curve"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="195" height="92" viewBox="0 0 195 92">
      <!-- Subtle horizontal reference grid -->
      <line x1="16" y1="22" x2="184" y2="22" stroke="{GRID}" stroke-width="1"/>
      <line x1="16" y1="48" x2="184" y2="48" stroke="{GRID}" stroke-width="1"/>
      <!-- Axes -->
      <line x1="16" y1="10" x2="16" y2="74" stroke="{MUTED}" stroke-width="1.3"/>
      <line x1="16" y1="74" x2="184" y2="74" stroke="{MUTED}" stroke-width="1.3"/>
      <!-- 2025 vertical divider -->
      <line x1="94" y1="12" x2="94" y2="74" stroke="{MUTED}" stroke-width="1.1" stroke-dasharray="3,2.5"/>
      <!-- 3-path projection fan (Slower / Central / Deeper) -->
      <path d="M94,34 C122,40 150,45 180,48 L180,66 C150,64 122,55 94,34 Z" fill="{BLUE_LT}" opacity="0.85"/>
      <!-- Slower & Deeper bounds -->
      <path d="M94,34 C122,40 150,45 180,48" fill="none" stroke="{BLUE_MID}" stroke-width="1.5"/>
      <path d="M94,34 C122,55 150,64 180,66" fill="none" stroke="{BLUE_MID}" stroke-width="1.5"/>
      <!-- Historical rise & peak -->
      <path d="M20,69 C38,67 52,55 62,33 C68,19 73,14 78,22 C83,29 88,24 94,34" fill="none" stroke="{SUB}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
      <!-- Central decline path (B) -->
      <path d="M94,34 C122,48 150,55 180,58" fill="none" stroke="{BLUE}" stroke-width="2.8" stroke-linecap="round"/>
      <!-- Endpoint dots -->
      <circle cx="94" cy="34" r="3.4" fill="{INK}" stroke="#FFFFFF" stroke-width="1.2"/>
      <circle cx="180" cy="58" r="3.6" fill="{BLUE}" stroke="#FFFFFF" stroke-width="1.2"/>
      <!-- Crisp axis year labels -->
      <text x="94" y="87" font-family="Arial, sans-serif" font-size="10.5" font-weight="bold" fill="{INK}" text-anchor="middle">2025</text>
      <text x="176" y="87" font-family="Arial, sans-serif" font-size="10.5" font-weight="bold" fill="{BLUE}" text-anchor="middle">2060</text>
      <text x="148" y="30" font-family="Arial, sans-serif" font-size="9.5" fill="{SUB}" text-anchor="middle">3 demand paths</text>
    </svg>"""

    # 2. Fleet contraction miniature kiln visual (170 x 34)
    svgs["fleet_shrink"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="170" height="34" viewBox="0 0 170 34">
      <g fill="{BLUE}">{_kiln_path(2, 5, 0.78)}</g>
      <g fill="{MUTED}" opacity="0.65">{_kiln_path(28, 5, 0.78)}</g>
      <g fill="{MUTED}" opacity="0.65">{_kiln_path(54, 5, 0.78)}</g>
      <g fill="{MUTED}" opacity="0.45">{_kiln_path(80, 5, 0.78)}</g>
      <!-- Arrow -->
      <line x1="112" y1="18" x2="132" y2="18" stroke="{AXIS}" stroke-width="2.0" stroke-linecap="round"/>
      <polygon points="131,13.8 139,18 131,22.2" fill="{AXIS}"/>
      <!-- Retained core -->
      <g fill="{BLUE}">{_kiln_path(143, 5, 0.80)}</g>
    </svg>"""

    # 3. Local 50 km fuel access conceptual schematic (195 x 106)
    grid_dots = "\n".join(
        f'<circle cx="{x}" cy="{y}" r="1.2" fill="#C9D7E0"/>'
        for x in range(14, 190, 18)
        for y in range(12, 98, 18)
    )
    svgs["local_access"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="195" height="106" viewBox="0 0 195 106">
      <!-- 5 km grid background -->
      <rect x="2" y="2" width="191" height="102" rx="6" fill="#F8FAFB" stroke="{GRID}" stroke-width="1"/>
      {grid_dots}
      <!-- 50 km catchment circle around well-sited kiln -->
      <circle cx="64" cy="54" r="40" fill="{TEAL_LT}" fill-opacity="0.72" stroke="{TEAL}" stroke-width="1.6" stroke-dasharray="4.5,3"/>
      <!-- Supply routes inside catchment -->
      <line x1="38" y1="36" x2="60" y2="52" stroke="{TEAL}" stroke-width="1.4"/>
      <line x1="42" y1="74" x2="60" y2="58" stroke="{TEAL}" stroke-width="1.4"/>
      <line x1="88" y1="36" x2="68" y2="52" stroke="{RDF_CLR}" stroke-width="1.4"/>
      <!-- Fuel nodes inside catchment -->
      <circle cx="38" cy="36" r="4.2" fill="{TEAL}" stroke="#FFFFFF" stroke-width="1"/>
      <circle cx="42" cy="74" r="4.2" fill="{TEAL}" stroke="#FFFFFF" stroke-width="1"/>
      <circle cx="88" cy="36" r="4.2" fill="{RDF_CLR}" stroke="#FFFFFF" stroke-width="1"/>
      <!-- Stranded fuel node outside reach -->
      <line x1="121" y1="68" x2="147" y2="54" stroke="{MUTED}" stroke-width="1.2" stroke-dasharray="2.5,2.5"/>
      <circle cx="121" cy="68" r="4.0" fill="{TEAL}" opacity="0.48" stroke="#FFFFFF" stroke-width="1"/>
      <!-- Cross mark on unreachable link -->
      <path d="M131,58 L137,64 M137,58 L131,64" stroke="{RUST}" stroke-width="1.7" stroke-linecap="round"/>
      <!-- Kiln A (well-sited, blue) -->
      <g fill="{BLUE}">{_kiln_path(52, 43, 0.78)}</g>
      <!-- Kiln B (poorly sited / distant, muted rust) -->
      <g fill="{RUST}" opacity="0.88">{_kiln_path(146, 40, 0.78)}</g>
      <!-- Radius badge -->
      <rect x="44" y="8" width="40" height="14" rx="7" fill="#FFFFFF" stroke="{TEAL}" stroke-width="1"/>
      <text x="64" y="18" font-family="Arial, sans-serif" font-size="9.5" font-weight="bold" fill="{TEAL}" text-anchor="middle">50 km</text>
      <!-- Labels -->
      <text x="158" y="85" font-family="Arial, sans-serif" font-size="9" fill="{RUST}" text-anchor="middle">Out of reach</text>
    </svg>"""

    # 4. Biomass leaf icon (44 x 44)
    svgs["icon_biomass"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">
      <circle cx="22" cy="22" r="20" fill="{TEAL_LT}"/>
      <path d="M22,33 C13,31 10,23 13,15 C19,15 24,19 22,33 Z" fill="{TEAL}" opacity="0.82"/>
      <path d="M22,33 C31,30 34,20 30,11 C23,12 19,19 22,33 Z" fill="{TEAL}"/>
      <path d="M22,33 L27.5,16.5 M22,33 L15.5,19.5" stroke="#FFFFFF" stroke-width="1.4" stroke-linecap="round"/>
      <line x1="22" y1="33" x2="22" y2="37" stroke="{TEAL}" stroke-width="2" stroke-linecap="round"/>
    </svg>"""

    # 5. RDF refuse-derived fuel icon (44 x 44) - crisp geometric energy/pellet emblem
    svgs["icon_rdf"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">
      <circle cx="22" cy="22" r="20" fill="#F8ECE3"/>
      <!-- Outer hexagon fuel block -->
      <polygon points="22,8 33.5,14.6 33.5,27.8 22,34.4 10.5,27.8 10.5,14.6" fill="none" stroke="{RDF_CLR}" stroke-width="2.1" stroke-linejoin="round"/>
      <!-- Clean inner flame / energy conversion motif -->
      <path d="M22,13.5 C25.5,18 27.5,20.8 27.5,24.2 C27.5,27.4 25,29.8 22,29.8 C19,29.8 16.5,27.4 16.5,24.2 C16.5,21.5 18.2,19 19.6,17.4 C19.6,19.2 20.6,20.2 21.3,20.2 C21.2,17.8 21.7,15.5 22,13.5 Z" fill="{RDF_CLR}"/>
    </svg>"""

    # 6. DSA deep saline aquifer icon (44 x 44)
    svgs["icon_dsa"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">
      <circle cx="22" cy="22" r="20" fill="{BLUE_LT}" opacity="0.72"/>
      <!-- Geological strata -->
      <path d="M9,24 Q22,21.5 35,24" fill="none" stroke="{DSA_CLR}" stroke-width="1.8" stroke-linecap="round"/>
      <path d="M9,29.5 Q22,27 35,29.5" fill="none" stroke="{DSA_CLR}" stroke-width="1.8" stroke-linecap="round"/>
      <path d="M11,34.5 Q22,32.5 33,34.5" fill="none" stroke="{DSA_CLR}" stroke-width="1.6" stroke-linecap="round" opacity="0.7"/>
      <!-- CO2 injection well arrow -->
      <line x1="22" y1="9" x2="22" y2="27" stroke="{BLUE}" stroke-width="2.4" stroke-linecap="round"/>
      <polygon points="17.5,24.5 22,31.2 26.5,24.5" fill="{BLUE}"/>
    </svg>"""

    # 7. EOR enhanced oil recovery icon (44 x 44)
    svgs["icon_eor"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">
      <circle cx="22" cy="22" r="20" fill="#F9EFE4"/>
      <!-- Minimalist derrick -->
      <path d="M13,26 L16.5,14.5 L20,26 M14.2,21.5 L18.8,21.5" fill="none" stroke="{OCHRE}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
      <line x1="10.5" y1="12.5" x2="22.5" y2="16.5" stroke="{OCHRE}" stroke-width="2.1" stroke-linecap="round"/>
      <!-- Injection arrow -->
      <line x1="28.5" y1="11" x2="28.5" y2="27.5" stroke="{OCHRE}" stroke-width="2.1" stroke-linecap="round"/>
      <polygon points="24.8,25.2 28.5,31 32.2,25.2" fill="{OCHRE}"/>
      <!-- Reservoir strata -->
      <line x1="10" y1="26.5" x2="24" y2="26.5" stroke="{OCHRE}" stroke-width="1.5" stroke-linecap="round"/>
      <line x1="11" y1="32.5" x2="33" y2="32.5" stroke="{OCHRE}" stroke-width="1.6" stroke-linecap="round" opacity="0.75"/>
    </svg>"""

    # 8. Kiln silhouettes for Fleet re-selection (32 x 26)
    for name, color in [("kiln_blue", BLUE), ("kiln_rust", RUST), ("kiln_grey", MUTED)]:
        svgs[name] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="32" height="26" viewBox="0 0 32 26">
          <g fill="{color}">{_kiln_path(0, 0, 1.0)}</g>
        </svg>"""

    # 9. Small icons for Center commitment steps (24 x 24)
    svgs["icon_pool"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
      <circle cx="12" cy="12" r="9.5" fill="none" stroke="{RUST}" stroke-width="1.7"/>
      <ellipse cx="12" cy="12" rx="4.5" ry="9.5" fill="none" stroke="{RUST}" stroke-width="1.3"/>
      <line x1="2.8" y1="12" x2="21.2" y2="12" stroke="{RUST}" stroke-width="1.3"/>
    </svg>"""

    svgs["icon_padlock"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
      <path d="M7.5,11 V8.2 C7.5,5.6 9.5,3.8 12,3.8 C14.5,3.8 16.5,5.6 16.5,8.2 V11" fill="none" stroke="{RUST}" stroke-width="2.1" stroke-linecap="round"/>
      <rect x="5.2" y="10.8" width="13.6" height="10" rx="2.2" fill="{RUST}"/>
      <circle cx="12" cy="15.5" r="1.5" fill="#FFFFFF"/>
    </svg>"""

    svgs["icon_pin"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
      <circle cx="12" cy="12" r="9" fill="none" stroke="{TEAL}" stroke-width="1.6" stroke-dasharray="3,2"/>
      <circle cx="12" cy="12" r="4.2" fill="{TEAL}"/>
      <circle cx="12" cy="12" r="1.6" fill="#FFFFFF"/>
    </svg>"""

    # 10. Capture relocation conceptual vector graphic (116 x 82)
    svgs["icon_capture_shift"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="116" height="82" viewBox="0 0 116 82">
      <!-- Site 1 (original site, muted grey) -->
      <g fill="{MUTED}" opacity="0.72">{_kiln_path(5, 44, 0.85)}</g>
      <rect x="34" y="42" width="7" height="23" rx="1.5" fill="none" stroke="{MUTED}" stroke-width="1.6"/>
      <rect x="43" y="47" width="6" height="18" rx="1.5" fill="none" stroke="{MUTED}" stroke-width="1.5"/>
      <!-- Site 2 (relocated capture site, crisp teal) -->
      <g fill="{TEAL}">{_kiln_path(68, 44, 0.85)}</g>
      <rect x="97" y="38" width="7.5" height="27" rx="1.5" fill="{TEAL_LT}" stroke="{TEAL}" stroke-width="1.8"/>
      <rect x="106.5" y="44" width="6.5" height="21" rx="1.5" fill="{TEAL_LT}" stroke="{TEAL}" stroke-width="1.7"/>
      <!-- Curved relocation arrow jumping between capture units -->
      <path d="M38,37 C46,13 88,11 98,31" fill="none" stroke="{TEAL}" stroke-width="2.4" stroke-linecap="round"/>
      <polygon points="93.5,30.5 100.8,35.2 101.6,26.8" fill="{TEAL}"/>
      <!-- Subtle baseline -->
      <text x="26" y="77" font-family="Arial, sans-serif" font-size="9.5" fill="{SUB}" text-anchor="middle">Site 1</text>
      <text x="90" y="77" font-family="Arial, sans-serif" font-size="9.5" font-weight="bold" fill="{TEAL}" text-anchor="middle">Site 2</text>
    </svg>"""

    # 11. Capture-driven cost penalty conceptual graphic (116 x 82)
    svgs["icon_cost_up"] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="116" height="82" viewBox="0 0 116 82">
      <!-- Minimalist capture twin towers on left -->
      <rect x="12" y="26" width="11" height="40" rx="2" fill="{RUST_LT}" stroke="{RUST}" stroke-width="1.8"/>
      <rect x="27" y="34" width="10" height="32" rx="2" fill="{RUST_LT}" stroke="{RUST}" stroke-width="1.7"/>
      <line x1="23" y1="38" x2="27" y2="38" stroke="{RUST}" stroke-width="1.7"/>
      <line x1="23" y1="54" x2="27" y2="54" stroke="{RUST}" stroke-width="1.7"/>
      <!-- Rising cost bars on right -->
      <rect x="52" y="52" width="12" height="14" rx="1.5" fill="#E6C7B5"/>
      <rect x="70" y="38" width="12" height="28" rx="1.5" fill="#CF8F6B"/>
      <rect x="88" y="20" width="13" height="46" rx="1.5" fill="{RUST}"/>
      <!-- Upward arrow -->
      <path d="M53,43 L73,27 L91,12" fill="none" stroke="{RUST}" stroke-width="2.3" stroke-linecap="round"/>
      <polygon points="86,9.5 96,9 93,18.2" fill="{RUST}"/>
      <!-- Baseline -->
      <line x1="8" y1="66" x2="108" y2="66" stroke="{MUTED}" stroke-width="1.3"/>
      <text x="58" y="78" font-family="Arial, sans-serif" font-size="9.5" font-weight="bold" fill="{RUST}" text-anchor="middle">Capture cost surge</text>
    </svg>"""

    encoded = {}
    for name, svg in svgs.items():
        path = OUT / f"{name}.svg"
        path.write_text(svg.strip() + "\n", encoding="utf-8")
        encoded[name] = base64.b64encode(svg.strip().encode("utf-8")).decode("ascii")
    return encoded


if __name__ == "__main__":
    enc = make_icons()
    print(f"Generated {len(enc)} SVG icons in {OUT}")
