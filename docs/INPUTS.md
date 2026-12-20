# National model and input requirements

## Time, units and decisions

The 2025 calibration covers all lines that operated during the year. The 2030 opening stock excludes the 17 annual-only lines. Decisions occur at five-year nodes through 2060. The 2025 and 2060 endpoints each represent 2.5 years, with five years at interior nodes. The central case uses a 5% real discount rate in constant 2025 CNY. The model uses kt, ktce and thousand CNY internally. Some national analysis programs report CNY 100 million. Companion fields ending in `_bn` are in CNY billion.

From 2030, the spatial model allows redistribution among eligible buyers within 50 km of a 5 km supply cell in the same province. Annual calibration uses separate rules. Clinker output and cement-equivalent trade enter the provincial market balance separately. The cumulative budget equals 60% of a constant-intensity reference. The 2060 ceiling is 10% of the unmitigated 2025 benchmark. See SI Sections S1–S3 for the definitions.

## Inputs to obtain separately

Keep the repository-relative layout. A prepared study bundle contains more than raw plant records. The native runner checks the original manifest before executing.

| Location | Contents |
|---|---|
| `v5/data/fleet_revisions/20261204_w5_match50/` | Compiled line roster, annual and year-end cohorts, availability, calibrated output limits, fuel geometry and delivery settings. |
| `model_input/` within that fleet | Plant characteristics and intensities, regional and technology paths, demand scenarios, sink capacity and injection rates. |
| `validation/` within that fleet | `final_input_manifest.csv` and `final_input_validation_summary.json`. The manifest identifies files by relative path and digest. |
| `v5/data/provincial_cement_market/` | Demand shares, directed routes and source tables. |
| `data/raw/` and `v5/parameters/` | Source rasters, geography, parameter workbook and registration records required by the input manifest. |
| Additional fleet directories | Alternate inventories, waste supply and geometry variants used by specific tests. |

The frozen manifest also references development provenance files outside this national code release, including historical workflows and other integration modules. Obtain the complete matching validation bundle from the authors for a national replay. The input checker reports missing prerequisites and validates the native manifest when they are present. Do not disable these checks or rename a different set of inputs to match. The public code checksum list covers a separate scope.

## Native execution

Install `requirements.txt` in a clean Python 3.13 environment. The study used COPT 8.0.7, Gurobi 12.0.3 and HiGHS for different stages. A national run requires adequate memory and an appropriate solver licence. The `--copt` route below requires COPT. Choose a new output directory.

```sh
python -m pip install -r requirements.txt
python scripts/check_inputs.py
python v5/scenarios/run_rcr_revision.py --help
```

After successful input validation, a native comparison can be launched with

```sh
python v5/scenarios/run_rcr_revision.py --case s5_ordered --case s5_neutral_ordered \
    --case self_ordered --execute --copt --output output/central
```

The driver resolves dependencies before implementation. A fresh optimization may select another feasible reference or another near-optimal schedule. Use the frozen companion tables for the precise comparisons in the paper. The default native scenario suite and the full set of sensitivity experiments have different scopes.

## Research archive programs

In [the December national analysis directory](../v5/results/RCR_national_20261215/bin), use the following entry points to inspect each computation.

| Question | Files |
|---|---|
| Which scenario was exported? | `cases.py`, `export_v5.py`, `extensions.py`, `further.py`, `external_validity.py`, `technical.py` |
| How were sparse problems solved and original shipments checked? | `engine.py`, `network.py`, `origcheck.py`, `restore_integer.py` |
| How were bounds certified? | `dualcheck.py`, `certify.py`, `site_tree.py`, `site_certificate.py`, `round_down.cpp`, `site_pricing.cpp` |
| How were costs, physical flows and comparisons calculated? | `ledger.py`, `accounts.py`, `panel.py`, `coal_account.py`, `commitment_effects.py` |
| How were near-optimal sets, fuel delivery and timing assessed? | `confirmed_rosters.py`, `policy_sets.py`, `physical_frontier.py`, `physical_timing.py`, `timing_assessment.py` |

These are selected research routines. Individual programs assume the original batch layout, including matrix exports, verified solution vectors, matching contracts, earlier reference runs, solver receipts and certificates. Some scripts write intermediate files or start solver jobs. Work on a fresh copy of the matching archive. The public synthetic example in [Verification](VERIFICATION.md) is independent of those files.
