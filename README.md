# Configuration lock-in in China’s contracting cement sector

Research code for **Avoiding Configuration Lock-in in China’s Contracting Cement Sector: Joint Optimization of Capacity Turnover, Alternative Fuels, and Carbon Capture**.

The model follows 1,545 clinker lines active during 2025, including 1,528 eligible at year end. It couples retirement and same-site renewal with clinker production, local fuel procurement and carbon capture and storage (CCS) through 2060. The central experiment asks how much it costs to keep a kiln schedule chosen without local fuel information once physical supply constraints apply.

**Code release v1.0.0 · revised 20 December 2026 · MIT**  
[Download the source archive](https://github.com/LevenkinY/cement-turnover-ccs/releases/tag/v1.0.0) · [Model and inputs](docs/INPUTS.md) · [Figures](docs/FIGURES.md) · [Verification](docs/VERIFICATION.md) · [Citation](CITATION.md)

## Choose a starting point

| Available material | What you can do |
|---|---|
| This checkout and Python | Check source integrity, run synthetic tests with the test dependencies, inspect the scenario definitions and enumerate small optimization problems. |
| Supplementary Data 1, supplied separately | Check aggregate balances, recalculate cost and physical comparisons, and render Figs. S1–S13. |
| Authorized national inputs and solver access | Run the native model. Replaying the specific schedules, numerical certificates and main figures also requires the corresponding research archive. |

The repository distributes code. Third-party licences restrict redistribution of the underlying plant inventory and coordinates. The release excludes empirical inputs, results, map layers, credentials, solver licences and manuscript files. See the article’s data availability statement for access to supporting materials.

## Check the code without study data

Use CPython 3.13 in the repository root. The commands below use a POSIX shell.

```sh
python3 scripts/verify_release.py
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m pytest -q
python v5/scenarios/run_rcr_revision.py --case s5_ordered --case s5_neutral_ordered
```

The last command prints both planning and implementation chains without solving. In a code-only checkout, 77 tests run and five fleet-dependent tests are skipped. The synthetic tests use HiGHS and require no commercial licence.

## Recalculate the paper comparisons

Set `SUPP` to the extracted Supplementary Data 1 directory containing `catalogue.csv` and `data/`. The first two programs use the Python standard library.

```sh
python scripts/verify_tables.py "$SUPP"
python scripts/report_comparisons.py "$SUPP/data"
python -m pip install -r requirements-si.txt
python scripts/plot_si.py --data "$SUPP/data" --output output
```

The [figure guide](docs/FIGURES.md) gives separate instructions for the main figures and the graphical abstract.

## Follow the experiment

REF supplies the annual national quantities and mean delivered prices of biomass and refuse-derived fuel. POOL allocates each fuel freely across eligible lines. PROP assigns it in proportion to clinker output. Implementation fixes only kiln operation and renewal, restores local procurement and reoptimizes production, fuel deliveries and CCS.

| Paper label | Native scenario | Role |
|---|---|---|
| REF | `s1_ordered` | Selected spatial schedule for fuel matching |
| REF-Slow / REF-Deep | `s2_slow_ordered` / `s3_deep_ordered` | Alternative demand paths |
| POOL / PROP | `matched_s4_ordered` / `matched_s4_neutral_ordered` | National planning rules |
| POOL-Imp / PROP-Imp | `s5_ordered` / `s5_neutral_ordered` | Local implementation on the selected schedules |
| REF-Imp | `self_ordered` | Reoptimization with the REF schedule fixed |
| P-POOL / T | `province_y_ordered` / `bridge_ordered` | Restore provincial ceilings, then local routes at matched prices |

In the selected central comparison, POOL displaces 29.1% of REF’s 2060 operating capacity. POOL-Imp uses 25.9% less alternative fuel than planned over 2030–2060. Its discounted commitment loss is CNY 47.30–51.02 billion (2.98–3.23%) relative to the unrestricted spatial minimum G*. These are optimization bounds at fixed inputs. Best spatial is the lowest-cost feasible spatial solution found and supplies an upper bound on G*. REF remains the fixed matching reference.

## Source guide

- [Model](v5/model/src_v5) and [preprocessing](v5/model/preprocessing) implement the fleet, physical balances, fuel network, mixed capture, storage and objective.
- [Scenario driver](v5/scenarios/run_rcr_revision.py) handles the native comparison chains. [National analysis](v5/results/RCR_national_20261215/bin) contains the revision-specific matrix, bound, verification and post-processing routines. The directory contains source code only.
- [Table checks](scripts/verify_tables.py), [comparison calculations](scripts/report_comparisons.py) and [SI plots](scripts/plot_si.py) read the companion data directly.
- [Release notes](RELEASE_NOTES.md) explain the change from the original single-version distribution. For reproducibility, record the full Git commit alongside v1.0.0.
