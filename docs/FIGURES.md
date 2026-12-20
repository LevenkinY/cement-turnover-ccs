# Figure reproduction

## Supplementary figures

Install the plotting dependencies with `python -m pip install -r requirements-si.txt`. Use the corresponding Supplementary Data 1 tables, including the original case keys and row order.

```sh
python scripts/verify_tables.py "$SUPP"
python scripts/plot_si.py --data "$SUPP/data" --output output --only Figure_S9
python scripts/plot_si.py --data "$SUPP/data" --output output
```

The full run creates `output/PNG/Figure_S1.png` through `Figure_S13.png` at 600 dpi. Use `--preview` for faster drafts. The program translates archive labels into the paper’s scenario names. In Fig. S9, I under PROP remains unresolved. In Figs. S12–S13, “Open” means the direction is unresolved at the stated cost tolerance. The historical-grid and gas case concerns implementation of the selected schedules.

## Main figures

The main figure programs retain their original relative paths. Use a working copy with locally authorized inputs. The main figures require materials beyond the companion tables. No map, plant-level file or model output is embedded in the source archive.

| Relative path | Required material |
|---|---|
| `paper/RCR/revision/R1_20261215/03_Reproducibility/` | Companion data and its original checksum list |
| `paper/RCR/revision/results_basis_20261215/` | Frozen research tables and checksum list, including line-level evidence, provincial mechanism tables and the timing of buyer exits |
| `v5/data/fleet_revisions/20261204_w5_match50/` | Fuel cells and storage inputs for spatial maps |
| `input/中华人民共和国.geojson` | Study basemap for the main spatial panels |

The shared reader is [evidence.py](../paper/RCR/revision/Results_rework_20261216/Figures_2-5/code/evidence.py). It validates the tables it reads against the two supplied manifests. Some plotting scripts also read files directly. Install the full requirements, provision the inputs and run from the repository root.

```sh
F=paper/RCR/revision
D="$F/Results_rework_20261216/redesign_v2"
for i in 2 3 4 5; do python "$D/plot_fig$i.py"; done
python "$F/Figure_1_refined_20261217/code/maps.py"
python "$F/Figure_1_refined_20261217/code/build.py"
python "$F/Figure_1_refined_20261217/code/check.py"
```

Figures 2–5 are written next to their scripts. Fig. 4c compares POOL-Imp with REF, while Fig. S4c compares POOL-Imp with POOL. Fig. 5a uses Best spatial. The planning minima in Fig. 5b hold each selected operating and renewal schedule fixed. The additional diagnostic image from the Fig. 5 program is separate from the numbered supplement.

## Editable diagrams

The diagram builders use fonts in the macOS supplemental font directory. Other platforms need equivalent local font paths and may render text differently. The graphical abstract builder draws its own icons.

```sh
F=paper/RCR/revision
python "$F/Graphical_Abstract_20261217/code/build_ga.py"
python "$F/Graphical_Abstract_20261217/code/check_ga.py"
```

Open the resulting `Figure_1_refined.drawio` or `Graphical_Abstract_R1.drawio` in draw.io Desktop and export a cropped, single-page vector PDF. Provide the exported path to `code/export.py` for Fig. 1 or `code/export_ga.py` for the graphical abstract. Both render PNGs in the corresponding diagram directory. Fonts, rendering versions and PDF exporters affect byte-level reproducibility.
