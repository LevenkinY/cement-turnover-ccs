# Checks performed on 20 December 2026

| Scope | Check and outcome |
|---|---|
| Public checkout | 77 synthetic tests passed in a fresh CPython 3.13.5 environment. Five input-dependent tests were skipped. |
| Local study environment | All 82 tests passed with the compiled fleet directories present. The central input manifest passed the native checker with the supporting bundle. |
| Model source | 58 released files listed in the central fleet validation manifest matched their recorded SHA-256 digests. |
| Small optimization problems | The compiled bound checker passed 160 enumerated examples covering 20,480 states. |
| Companion data | The standard-library verifier checked 87 tables, 23,832 records and 1,194 documented fields. The comparisons script reconstructed the central POOL and PROP intervals. |
| Main figures | With local inputs, the Fig. 1 editable source matched its reference. Rendering its existing cropped PDF reproduced the 600 dpi image. Figs. 2–5 matched the embedded PNGs byte for byte. |
| Supporting figures | All 13 numbered SI PNGs matched the embedded files byte for byte. The graphical abstract builder reproduced the editable source. |

The checks covered code paths, small test problems, tables and figure generation. No fresh national optimization was performed for this packaging pass. The original calculations used more than one solver and computation environment. The repository neither supplies commercial licences nor bundles frozen national solution vectors.

## Inspect the release

Run `python scripts/verify_release.py` before adding any study materials. The root manifest covers every distributed file except the manifest itself. It does not verify externally supplied data. Run `python scripts/check_inputs.py` after installing the model dependencies. Exit code 2 is expected on a checkout missing the separate input bundle.

## Enumerate synthetic bounds

The following example uses a C++17 compiler on macOS or Linux and the test dependencies. Run from the repository root with a new output path. The compiled routines use directed numerical bounds and must be built without fast math or fused operations.

```sh
D=v5/results/RCR_national_20261215
mkdir -p "$D/work"
for unit in round_down site_pricing; do
  c++ -std=c++17 -O2 -ffp-contract=off -fno-fast-math -fPIC -shared \
    "$D/bin/$unit.cpp" -o "$D/work/$unit.so"
done
python "$D/bin/site_examples.py" "$D/work/examples"
```

## Read the comparison bounds

For lower and upper bounds L and U, the commitment-loss interval is bounded below by max(0, L_impl − U_spatial) and above by U_impl − L_spatial. Relative bounds use the opposite spatial endpoint in the denominator. The comparison against the conditional planning minimum uses the same operating and renewal decisions on both sides. Monetary intervals are rounded outwards. The unit of the reported cost differences is billion 2025 CNY.

The common-capture share uses the weighted sum of the smaller national capture total at each node as its denominator. The fuel shortfall uses planned volumes. Both are comparisons of selected schedules. Only the separate near-optimal set calculations provide statements about every qualifying schedule.
