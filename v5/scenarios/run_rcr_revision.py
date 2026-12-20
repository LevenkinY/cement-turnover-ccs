"""Run the reviewed RCR comparisons in an explicitly selected output directory."""
import argparse
import csv
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "v5/model"
FLEETS = ROOT / "v5/data/fleet_revisions"
FORMAL_SCENARIOS = (
    "s1_ordered", "s2_slow_ordered", "s3_deep_ordered", "matched_s4_ordered",
    "s5_ordered",
)
sys.path.insert(0, str(MODEL))
from src_v5.counterfactual import validate_reference_incumbent
from src_v5.fleet_inputs import ALTERNATE_FLEET_NAME, WORKING_FLEET_NAME, future_geometry
from src_v5.provenance import fingerprint, sha256
from src_v5.provincial_market_inputs import DIRECTORY as PROVINCIAL_MARKET_DIR, FILES as MARKET_FILES, verify_paper_bundle

WORKING = FLEETS / WORKING_FLEET_NAME
ALTERNATE = FLEETS / ALTERNATE_FLEET_NAME


@dataclass(frozen=True)
class Case:
    options: tuple[str, ...] = ()
    source: str | None = None
    near_reference: str | None = None
    redistribute: bool = False
    alternate_roster: bool = False
    fuel_reference: str | None = None
    wastegrid: bool = False


def allocation(mode="strict"):
    return ("--rcr-af-allocation", mode)


def sensitivities():
    """One change per group. Each group re-estimates its own matched reference."""
    return {
        "coal_rising": ("--rcr-coal-case", "rising"),
        "af_high": ("--af-investment-per-tce", "790.48"),
        "price_parity": ("--rcr-af-parity",),
        "no_inheritance": ("--rcr-no-af-inheritance",),
        "static_w5": ("--rcr-biomass-case", "static"),
        "bio_competition": ("--rcr-biomass-case", "competition"),
        "rdf_competition": ("--rcr-rdf-case", "competition"),
        "wide_budget": ("--budget-case", "B40_CUM70"),
        "no_credit": ("--no-biomass-dsa-credit",),
        "no_exit_limit": (),
        "ts_learning": ("--rcr-ts-learning",),
        "compact_graph": ("--rcr-sink-graph", "original"),
        "mixed30": ("--rcr-mixed-intervals", "30"),
        "short_radius": ("--rcr-af-access-file", str(WORKING / "af_access_eoy_grid5km_75_30.csv")),
        # The old clinker tariff is undefined for the provincial cement market.
        "af_ceiling": ("--rcr-lower-af-ceiling",),
        "ccs_10": ("--ccs-min-operating-years", "10"),
        "coverage": (), "wastegrid": (), "wastegrid_coverage": (),
        **{name: ("--rcr-capture-utility-case", name)
           for name in ("clean_electric", "clean_gas", "historic_gas")},
    }


REVIEW_SUITE = (
    "s1_ordered", "self_ordered", "matched_s4_ordered", "s5_ordered",
    "reverse_ordered", "s4_self_ordered", "bridge_ordered",
    "matched_s4_neutral_ordered", "s5_neutral_ordered",
    "s4_self_neutral_ordered", "reverse_neutral_ordered",
    "province_y_ordered", "province_y_fixed", "strict_y_ordered", "strict_y_fixed",
    "matched_s4_cumulative_ordered", "s5_cumulative_ordered",
    "reverse_cumulative_ordered", "s4_self_cumulative_ordered", "bridge_cumulative_ordered",
    "matched_s4_free_ordered", "s5_free_ordered", "reverse_free_ordered", "s4_self_free_ordered", "staged_2030",
)


def matrix():
    high = ("--rcr-calendar", "through2030", "--rcr-high-load-cost", "--provincial-cement-market")
    base = high + ("--rcr-ordered-exit",)
    cases = {"s1_ordered": Case(base), "self_ordered": Case(base, source="s1_ordered"),
             "s1_ordered_grid5": Case(base),
             # Historical unmapped-price variants remain explicit, outside formal batches.
             "strict_s4_ordered": Case(allocation() + base),
             "strict_s5_ordered": Case(base, source="strict_s4_ordered"),
             "s6_province_informed_ordered": Case(allocation("plant_only") + base),
             "s6_fixed_ordered": Case(base, source="s6_province_informed_ordered")}
    for tag, mode in (("", "annual"), ("_neutral", "per_clinker"),
                      ("_cumulative", "cumulative"), ("_free", "free")):
        key = tag + "_ordered"
        options = allocation("national") + base + ("--rcr-match-mode", mode)
        s4 = "matched_s4" + key
        cases[s4] = Case(options, fuel_reference="s1_ordered")
        cases["s5" + key] = Case(base, source=s4)
        cases["reverse" + key] = Case(options, source="s1_ordered", fuel_reference="s1_ordered")
        cases["s4_self" + key] = Case(options, source=s4, fuel_reference="s1_ordered")
        if mode in ("annual", "cumulative"):
            cases["bridge" + key] = Case(allocation("bridge") + options[2:], fuel_reference="s1_ordered")
    for label, mode in (("province_y", "plant_only"), ("strict_y", "strict")):
        cases[label + "_ordered"] = Case(allocation(mode) + base + ("--rcr-match-mode", "annual"),
                                          fuel_reference="s1_ordered")
        cases[label + "_fixed"] = Case(base, source=label + "_ordered")
    cases["staged_2030"] = Case(base + ("--fixed-capacity-through-year", "2030"), source="matched_s4_ordered")
    # Near-optimal identity requires a certified lower bound on the same domain.
    for key, ref in (("near_s1", "s1_ordered"), ("near_s4", "matched_s4_ordered")):
        cases[key] = replace(cases[ref], options=cases[ref].options + (
            "--certified-near-optimal", "--near-opt-direction", "farthest",
            "--near-opt-cost-tolerance", "0.0025"), near_reference=ref)
        cases[key + "_fixed"] = Case(base, source=key)
    for tag, extra in sensitivities().items():
        common = (high if tag == "no_exit_limit" else base) + extra
        kw = dict(alternate_roster=tag.endswith("coverage"), wastegrid=tag.startswith("wastegrid"))
        cases[tag + "_joint"] = Case(common, **kw)
        cases[tag + "_source"] = Case(allocation("national") + common + ("--rcr-match-mode", "annual"),
                                     fuel_reference=tag + "_joint", **kw)
        cases[tag + "_fixed"] = Case(common, source=tag + "_source", **kw)
    for name, demand in (("s2_slow_ordered", "d_high"), ("s3_deep_ordered", "d_low")):
        common = base + ("--demand-scenario", demand)
        cases[name] = Case(common)
        cases[name + "_source"] = Case(allocation("national") + common + ("--rcr-match-mode", "annual"),
                                       fuel_reference=name)
        cases[name + "_fixed"] = Case(common, source=name + "_source")
    return cases


def ordered_cases(names, cases):
    seen = set()

    def visit(name):
        if name in seen:
            return
        for prerequisite in (cases[name].source, cases[name].near_reference, cases[name].fuel_reference,
                             fixed_benchmarks().get(name)):
            if prerequisite:
                yield from visit(prerequisite)
        seen.add(name)
        yield name

    return [name for item in names for name in visit(item)]


def result_path(output, case_name):
    return output / case_name / "S1_baseline_results.json"


def checked_result(path):
    result = json.loads(path.read_text())
    validate_reference_incumbent(result)
    metadata = result.get("capacity_path_counterfactual", {})
    if metadata.get("enabled") and not metadata.get("turnover_identity_verified"):
        raise ValueError(f"Fixed-path identity was not verified: {path}")
    audit = result.get("capacity_dispatch_export_validation") or {}
    cfg = result.get("effective_config", {})
    if cfg.get("review_base_sha256") and (
            audit.get("status") != "PASS" or not cfg.get("review_settings")
            or not result.get("cost_ledger") or not result.get("accounting_version")):
        raise ValueError(f"Reviewed results need a complete physical and cost audit: {path}")
    if str(audit.get("status", "")).lower() in {"fail", "failed"}:
        raise ValueError(f"Dispatch audit failed: {path}")
    return result


def file_signature(paths):
    return {str(p.relative_to(ROOT)): sha256(p) for p in paths if p.is_file()}


def run_signature(fleet, case, source, solver_settings):
    paths = [p for p in fleet.rglob("*") if "validation" not in p.parts]
    paths += list((MODEL / "src_v5").rglob("*.py"))
    paths += [Path(__file__), Path(__file__).with_name("build_rcr_af_redistribution.py")]
    if case.redistribute:
        paths += [MODEL / "preprocessing" / name for name in
                  ("af_handoff.py", "build_plant_af_catchment.py")]
    paths += [Path(arg) for arg in case.options if arg.startswith(str(ROOT))]
    paths += [fleet / "validation/final_input_manifest.csv"]
    if "--provincial-cement-market" in case.options:
        paths.extend(PROVINCIAL_MARKET_DIR / name for name in MARKET_FILES.values())
    return fingerprint((case.options, source, file_signature(paths), solver_settings))


def validate_fleet_manifest(fleet):
    validation_dir = fleet / "validation"
    summary = json.loads((validation_dir / "final_input_validation_summary.json").read_text())
    if not summary["status_counts"].get("PASS") or summary["status_counts"].get("FAIL", 0):
        raise ValueError(f"Fleet validation did not pass: {fleet}")
    manifest_path = validation_dir / "final_input_manifest.csv"
    if summary.get("manifest_sha256") != sha256(manifest_path):
        raise ValueError(f"Manifest checksum missing or inconsistent: {fleet}")
    seen = set()
    with manifest_path.open() as f:
        for row in csv.DictReader(f):
            path = ROOT / row["path"]
            if path in seen:
                raise ValueError(f"Duplicate validated path: {path}")
            seen.add(path)
            if not path.is_file() or sha256(path) != row["sha256"]:
                raise ValueError(f"Validated input changed: {path}")


    required = {fleet / "af_cells.npz", fleet / "af_delivery_settings.json",
                ROOT / "v5/parameters/parameter_sources.xlsx", Path(__file__).resolve(),
                *(MODEL / "src_v5").rglob("*.py")}
    if required - seen:
        raise ValueError(f"Incomplete source or input provenance: {sorted(required-seen)}")


def fixed_benchmarks():
    mapped = {name: "s1_ordered" for name in (
        "strict_s5_ordered", "s6_fixed_ordered", "s5_ordered", "self_ordered", "s5_cumulative_ordered",
        "s5_free_ordered", "staged_2030", "strict_y_fixed", "province_y_fixed", "near_s4_fixed", "near_s1_fixed")}
    mapped["s5_neutral_ordered"] = "s1_ordered"
    for key in ("", "_neutral", "_cumulative", "_free"):
        for role in ("s4_self", "reverse"):
            mapped[role + key + "_ordered"] = "matched_s4" + key + "_ordered"
    mapped.update({k + "_fixed": k + "_joint" for k in sensitivities()})
    mapped.update({k + "_fixed": k for k in ("s2_slow_ordered", "s3_deep_ordered")})
    return mapped


def summarize_pairs(output):
    from comparison_contract import classify, interval, loss_diagnostics

    mapped = fixed_benchmarks()
    pairs = {}
    for fixed, joint in mapped.items():
        f, j = result_path(output, fixed), result_path(output, joint)
        if not all(p.is_file() and p.with_name("run_manifest.json").is_file() for p in (f, j)):
            continue
        for path in (f, j):
            manifest = json.loads(path.with_name("run_manifest.json").read_text())
            if manifest["result_sha256"] != sha256(path):
                raise ValueError(f"Case result changed after validation: {path}")
        first, second = checked_result(j), checked_result(f)
        classification = classify(first, second)
        spread = interval(first, second) if classification == "fixed_path_loss" else None
        pairs[fixed] = {"benchmark": joint, "classification": classification,
                        "solver_interval_kcny": spread}
        if spread is not None:
            pairs[fixed]["diagnostics"] = loss_diagnostics(first, second, precision_kcny=100000)
    (output / "paired_comparisons.json").write_text(json.dumps(pairs, indent=2) + "\n")


def case_inputs(case):
    fleet = ALTERNATE if case.alternate_roster else WORKING
    if case.wastegrid:
        fleet = FLEETS / (WORKING_FLEET_NAME + "_wastegrid" + ("_exclude_1606" if case.alternate_roster else ""))
    paths = [str(MODEL)]
    if os.environ.get("PYTHONPATH"):
        paths.append(os.environ["PYTHONPATH"])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(paths), "CEMENT_FLEET_REVISION_DIR": str(fleet)}
    return fleet, env


def build_case(name, case):
    if case.source or case.near_reference or case.redistribute or case.fuel_reference:
        raise ValueError(f"{name} requires a solved reference; build its source first.")
    fleet, env = case_inputs(case)
    validate_fleet_manifest(fleet)
    print(f"Building {name} with {fleet.name}", flush=True)
    subprocess.run([sys.executable, "-m", "src_v5.main", "-s", "S1_baseline",
                    "--build-only", *case.options], check=True, cwd=ROOT, env=env)


def frozen_local_s1_manifest(result_file, source_run, case):
    """Bind an audited formal S1 export to the actual inputs and completed local solve."""
    result = checked_result(result_file)
    evidence_file = source_run / "summary.json"
    evidence = json.loads(evidence_file.read_text())
    bundle = json.loads((source_run.parent.parent / "bundle.json").read_text())
    if bundle.get("fleet") != WORKING.name:
        raise ValueError(f"Frozen S1 belongs to fleet {bundle.get('fleet')}; "
                         f"the current batch uses {WORKING.name}")
    geometry = future_geometry(WORKING)
    if (WORKING / "af_cells.npz").is_file() and bundle.get("af_cells_sha256") != sha256(WORKING / "af_cells.npz"):
        raise ValueError("Frozen S1 origin-to-kiln network differs from this batch")
    for field, name in (("af_eoy_allocation_sha256", f"af_access_eoy_{geometry}.csv"),
                        ("af_release_group_sha256", f"af_release_groups_{geometry}.json")):
        if bundle.get(field) != sha256(WORKING / name):
            raise ValueError(f"Frozen S1 fuel input differs from the current batch: {name}")
    if (case.source or case.near_reference or case.redistribute
            or evidence["model_sha256"] != bundle["mps_sha256"]
            or evidence["solution_sha256"] != sha256(source_run / "verified.sol")):
        raise ValueError("Frozen S1 source matrix, incumbent, or case mismatch")
    config = result["effective_config"]
    if (WORKING / "af_cells.npz").is_file():
        from src_v5.provenance import model_code_fingerprint
        from export_rcr_s1_highs_cold import validate_central_bundle
        validate_central_bundle(bundle)
        if (not config.get("review_base_sha256") or config.get("model_code_sha256") != model_code_fingerprint()
                or config["review_base_sha256"] != bundle.get("review_base_sha256")):
            raise ValueError("Frozen result predates this revision or uses different code")
    if "--provincial-cement-market" in case.options:
        for obj in (bundle, config):
            verify_paper_bundle(obj, PROVINCIAL_MARKET_DIR)
    for key in ("model_input_sha256", "model_code_sha256", "scenario_settings_sha256",
                "af_eoy_allocation_sha256", "af_release_group_sha256"):
        if config.get(key) != bundle[key]:
            raise ValueError(f"Frozen S1 formal export differs from its local bundle: {key}")
    for key, measured in (("objective_value", "verified_upper_kCNY"),
                          ("objective_bound", "lower_kCNY")):
        if not math.isclose(result["solver"][key], evidence[measured], rel_tol=0., abs_tol=.01):
            raise ValueError(f"Frozen S1 formal result differs from solver summary: {key}")
    reference = {
        "source_directory": os.path.relpath(source_run, result_file.parent),
        "summary_sha256": sha256(evidence_file), "model_sha256": evidence["model_sha256"],
        "solution_sha256": evidence["solution_sha256"], "log_sha256": sha256(source_run / "gurobi.log"),
    }
    return {"signature": run_signature(WORKING, case, None, ("frozen_local_s1", reference)),
            "result_sha256": sha256(result_file), "frozen_local_s1": reference}


def write_frozen_local_s1_manifest(batch_dir, source_run_dir):
    """Called after certifying the named solution on the rebuilt formal MPS."""
    path = result_path(Path(batch_dir).resolve(), "s1_ordered")
    manifest = frozen_local_s1_manifest(path, Path(source_run_dir).resolve(), matrix()["s1_ordered"])
    destination = path.with_name("run_manifest.json")
    if destination.exists():
        if json.loads(destination.read_text()) != manifest:
            raise ValueError(f"Existing S1 manifest differs. Use a new batch directory: {destination}")
        return
    with destination.open("x") as stream:
        stream.write(json.dumps(manifest, indent=2) + "\n")


def run_case(name, case, output, gap, seconds, uniform_gap=False, seed_seconds=0, local_gurobi=False, reuse_frozen_s1=False):
    directory = output / name
    result = result_path(output, name)
    fleet, env = case_inputs(case)
    references = {}
    for key in (case.source, case.near_reference, case.fuel_reference):
        if key and key not in references:
            path = result_path(output, key)
            checked_result(path)
            references[key] = sha256(path)
            if json.loads(path.with_name("run_manifest.json").read_text())["result_sha256"] != references[key]:
                raise ValueError(f"Unverified reference artifact for {key}")
    reference = result_path(output, case.source or case.near_reference) if case.source or case.near_reference else None
    if not uniform_gap and name in {"strict_s4", "strict_s4_calendar", "strict_s4_high_load", "strict_s4_ordered", "strict_s4_ordered_static2"}:
        gap = min(gap, .001)
    settings = (gap, seconds, seed_seconds) if seed_seconds else (gap, seconds)
    if "--af-candidate-start" in case.options:
        settings += (sha256(Path(case.options[case.options.index("--af-candidate-start") + 1])),)
    if "--af-project-start" in case.options:
        start = Path(case.options[case.options.index("--af-project-start") + 1])
        settings += (sha256(start),)
    if local_gurobi:
        settings += ("local_gurobi", sha256(Path(__file__).with_name("run_mac_rcr_case.py")))
    for option in ("--lns-start", "--asset-seed"):
        if option in case.options:
            start = Path(case.options[case.options.index(option) + 1])
            settings += (sha256(start),)
            if option == "--lns-start":
                settings += (sha256(start.with_name("summary.json")),)
    signature = run_signature(fleet, case, references or None, settings)
    manifest = directory / "run_manifest.json"
    if reuse_frozen_s1 and name == "s1_ordered":
        if not (manifest.is_file() and result.is_file()
                and "frozen_local_s1" in json.loads(manifest.read_text())):
            raise ValueError("--reuse-frozen-s1 requires a certified S1 in this batch directory")
    if result.is_file() and manifest.is_file():
        prior = json.loads(manifest.read_text())
        if local_gurobi and name == "s1_ordered" and "frozen_local_s1" in prior:
            source_run = (directory / prior["frozen_local_s1"]["source_directory"]).resolve()
            if prior != frozen_local_s1_manifest(result, source_run, case):
                raise ValueError(f"Frozen S1 provenance mismatch: {directory}")
            solver = checked_result(result)["solver"]
            achieved = (solver["objective_value"] - solver["objective_bound"]) / abs(solver["objective_value"])
            if achieved > gap and not reuse_frozen_s1:
                raise ValueError(f"Frozen S1 gap {achieved:.4%} exceeds requested {gap:.4%}")
            print(f"Reused frozen S1 from {source_run.name} (certified gap {achieved:.4%})", flush=True)
            return
        if prior != {"signature": signature, "result_sha256": sha256(result)}:
            raise ValueError(f"Existing results for {name} fail provenance checks. Use a new run directory.")
        checked_result(result)
        print(f"Reused verified case {name}", flush=True)
        return
    if directory.exists():
        raise FileExistsError(f"Incomplete run exists for {name}. Use a new run directory.")
    directory.mkdir(parents=True)
    if local_gurobi:
        entry = [str(Path(__file__).with_name("run_mac_rcr_case.py")), "--solver", "gurobi", "--tee"]
    else:
        entry = ["-m", "src_v5.main", "--solver-profile", "final"]
    command = [sys.executable, *entry, "-s", "S1_baseline",
               "-o", str(directory), "--mip-gap", str(gap),
               "--time-limit", str(seconds), *case.options]
    if seed_seconds:
        command += ["--af-seed-seconds", str(seed_seconds), "--tee"]
    if case.source:
        command += ["--fixed-capacity-path", str(reference), "--expected-source-sha256", references[case.source]]
    if case.fuel_reference:
        command += ["--rcr-match-s1", str(result_path(output, case.fuel_reference)),
                    "--expected-s1-sha256", references[case.fuel_reference]]
    if case.near_reference:
        command += ["--near-opt-identity-reference", str(reference),
                    "--near-opt-cost-reference", str(reference)]
    if case.redistribute:
        trajectory = directory / "redistributed_access.json"
        subprocess.run(
            [sys.executable, str(Path(__file__).with_name("build_rcr_af_redistribution.py")),
             str(reference), str(trajectory)],
            env=env, cwd=ROOT, check=True,
        )
        command += ["--rcr-af-trajectory-file", str(trajectory)]
    print(f"Running {name}", flush=True)
    with (directory / "stdout.log").open("w") as log:
        subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    checked_result(result)
    manifest.write_text(json.dumps({"signature": signature, "result_sha256": sha256(result)},
                                   indent=2) + "\n")


def main():
    cases = matrix()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=cases)
    parser.add_argument("--all", action="store_true", help="Review suite and one-factor families, excluding optional near-optimal solves")
    parser.add_argument("--keep-going", action="store_true",
                        help="Continue independent families after a failed branch. Record failures and return nonzero.")
    parser.add_argument("--review-suite", action="store_true",
                        help="Include both reciprocal evaluations, bridge, province and cumulative controls")
    for opt, kind in (("lns-rounds", int), ("lns-lines", int), ("lns-round-seconds", float),
                      ("lns-seed-seconds", float), ("lns-seed", int), ("asset-seconds", float),
                      ("local-threads", int), ("gap-abs-kcny", float)):
        parser.add_argument("--" + opt, type=kind)
    for opt in ("lns-start", "asset-seed"):
        parser.add_argument("--" + opt, metavar="CASE=FILE", action="append", default=[])
    parser.add_argument("--formal-scenarios", action="store_true",
                        help="Run manuscript S1–S5. Select province_y_fixed for the annual province-informed sensitivity")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--build-only", action="store_true", help="Build one or more source cases without solving")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--local-gurobi", action="store_true",
                        help="Use the Mac 4-thread/10 GB Gurobi options and the requested gap for each case")
    parser.add_argument("--gap", type=float, default=.002)
    parser.add_argument("--reuse-frozen-s1", action="store_true",
                        help="Reuse the prior certified S1 at its recorded gap; --gap applies to new solves")
    parser.add_argument("--s5-gap", type=float, help="Optional relative gap for the central real-resource S5 evaluation only")
    parser.add_argument("--seconds", type=int, default=7200)
    parser.add_argument("--s1-seed-seconds", type=int, default=0, help="Additional zero-transfer start search time for the fine-grid or 5 km ordered S1")
    parser.add_argument("--af-release-retained-mass-fraction", "--s1-af-retained-mass-fraction", type=float,
                        help="Override transferable mass retention for all selected dynamic cases, including paired sources")
    parser.add_argument("--af-candidate-seconds", type=int, help="Free real-geography cases: candidate + redispatch budget within --seconds (default one third for seeded cases and direct solve for cold cases; 0 disables)")
    parser.add_argument("--af-candidate-start", dest="case_starts", metavar="CASE=FILE", action="append", default=[],
                        help="Certified named start for this target case; repeat for other free real-geography cases")
    parser.add_argument("--s1-af-candidate-start", type=Path, help="Verified full S1 .sol; never applied to another scenario")
    parser.add_argument("--copt", action="store_true", help="Use COPT on the execution host for each selected scenario")
    parser.add_argument("--s1-af-project-channels", type=int, default=0,
                        help="Project this many of the largest AF channels in ordered S1 with HiGHS")
    parser.add_argument("--s1-af-project-start", type=Path,
                        help="Optional HiGHS solution verified against the full S1")
    parser.add_argument("--s1-highs-ipx", action="store_true",
                        help="Use HiGHS with IPX for ordered S1, including the full-network comparison")
    parser.add_argument("--s1-highs-threads", type=int, default=16,
                        help="Thread count for the ordered S1 HiGHS routes (default: 16)")
    args = parser.parse_args()
    if args.local_gurobi and (args.s1_highs_ipx or args.s1_af_project_channels):
        parser.error("Select one solver route per batch")
    if args.s1_seed_seconds < 0:
        parser.error("--s1-seed-seconds must be nonnegative")
    if args.s1_af_project_channels < 0 or (args.s1_af_project_start and not args.s1_af_project_channels):
        parser.error("AF projection start requires a positive channel count")
    if not 0 < args.gap < 1 or args.seconds < 1:
        parser.error("gap and seconds must be positive")
    if sum(map(bool, (args.formal_scenarios, args.review_suite, args.case, args.all))) > 1:
        parser.error("Select one of --case, --formal-scenarios, --review-suite, --all")
    selected = args.case or ["s1_ordered", "matched_s4_ordered", "s5_ordered"]
    if args.all:
        selected = [*FORMAL_SCENARIOS, *REVIEW_SUITE, *(k + "_fixed" for k in sensitivities()),
                    "s2_slow_ordered_fixed", "s3_deep_ordered_fixed"]
    elif args.formal_scenarios:
        selected = FORMAL_SCENARIOS
    elif args.review_suite:
        selected = REVIEW_SUITE
    names = ordered_cases(selected, cases)
    targeted = {}
    for flag, values in (("--lns-start", args.lns_start), ("--asset-seed", args.asset_seed)):
        for spec in values:
            key, sep, filename = spec.partition("=")
            if not sep or key not in names or key in targeted or not Path(filename).is_file():
                parser.error(f"{flag} needs one selected CASE=FILE per target")
            targeted[key] = (flag, str(Path(filename).resolve()))
    if (any(v is not None and v > args.seconds / 2 for v in (args.asset_seconds, args.lns_seed_seconds))
            or (args.lns_seed is not None and args.lns_seed > 2_000_000_000)):
        parser.error("Seeds must fit in half the time budget and use a seed at most 2e9")
    if args.asset_seconds is not None and not args.asset_seed:
        parser.error("--asset-seconds requires an asset seed")
    local_keys = ("lns_rounds", "lns_lines", "lns_round_seconds", "lns_seed_seconds",
                  "lns_seed", "asset_seconds", "local_threads", "gap_abs_kcny")
    specified = {k: getattr(args, k) for k in local_keys if getattr(args, k) is not None}
    if (specified or targeted) and (not args.local_gurobi or args.build_only):
        parser.error("Rolling and absolute solver controls require --local-gurobi")
    if any(not math.isfinite(v) or (v < 0 if k in ("lns_rounds", "lns_seed") else v <= 0)
           for k, v in specified.items()):
        parser.error("Invalid local solver limits")
    if (args.lns_rounds or targeted) and (args.af_candidate_seconds or args.case_starts
                                         or args.s1_af_candidate_start or args.s1_seed_seconds):
        parser.error("Use one starting strategy per run")
    if args.gap_abs_kcny and args.s5_gap:
        parser.error("Absolute gap replaces relative termination")
    if args.reuse_frozen_s1 and (not args.local_gurobi or "s1_ordered" not in names or args.build_only):
        parser.error("--reuse-frozen-s1 requires a local Gurobi batch including the frozen S1")
    if args.s5_gap is not None and ("s5_ordered" not in names or not 0 < args.s5_gap < 1):
        parser.error("--s5-gap requires s5_ordered and a fraction in (0, 1)")
    gaps = {name: args.s5_gap if name == "s5_ordered" and args.s5_gap is not None else args.gap
            for name in names}
    if args.af_release_retained_mass_fraction is not None:
        parser.error("Retained mass fractions belong to limited-release fleets, not matched cells")
    if args.s1_af_project_channels:
        parser.error("Transfer-channel projection belongs to the historical entitlement model")
    if args.s1_highs_ipx or args.s1_af_project_channels:
        highs_cases = {"s1_ordered", "s1_ordered_grid5"}.intersection(names)
        if not highs_cases or args.s1_seed_seconds or args.s1_highs_threads < 1:
            parser.error("HiGHS IPX requires ordered S1, positive threads, and no Gurobi seed stage")
        options = ("--solver", "highs", "--highs-mip-lp-solver", "ipx",
                   "--threads", str(args.s1_highs_threads), "--tee")
        if args.s1_af_project_channels:
            options += ("--af-project-channels", str(args.s1_af_project_channels))
        if args.s1_af_project_start:
            start = args.s1_af_project_start.resolve()
            if not start.is_file():
                parser.error(f"Missing AF projection start: {start}")
            options += ("--af-project-start", str(start))
        for name in highs_cases:
            cases[name] = replace(cases[name], options=cases[name].options + options)
    if args.af_candidate_seconds is not None and not 0 <= args.af_candidate_seconds < args.seconds:
        parser.error("Require 0 <= af-candidate-seconds < seconds")
    if args.copt and (args.local_gurobi or args.s1_highs_ipx or args.s1_af_project_channels or args.s1_seed_seconds):
        parser.error("Select one solver route per batch")
    starts = {"s1_ordered": args.s1_af_candidate_start} if args.s1_af_candidate_start else {}
    for spec in args.case_starts:
        key, sep, filename = spec.partition("=")
        if not sep or not filename or key in starts:
            parser.error("Expected one CASE=FILE per AF candidate reference")
        starts[key] = Path(filename)
    for key, path in starts.items():
        if key not in names or not path.is_file():
            parser.error(f"AF candidate reference requires a selected case and an existing file: {key}={path}")
    for name in names:
        case = cases[name]
        candidate_seconds = args.af_candidate_seconds
        if candidate_seconds is None:
            candidate_seconds = args.seconds // 3 if name in starts else 0
        opts = case.options
        if args.copt:
            opts += ("--solver", "copt", "--tee")
        neutral = "--rcr-af-allocation" in opts and opts[opts.index("--rcr-af-allocation") + 1] != "province_only"
        explicit_s1 = name in {"s1_ordered", "s1_ordered_grid5"} and (args.s1_seed_seconds or args.s1_af_project_channels)
        eligible = not (case.source or case.near_reference or neutral or explicit_s1
                        or "--rcr-static-af" in opts or (name == "s1_ordered" and args.reuse_frozen_s1))
        if name in starts and not (eligible and candidate_seconds):
            parser.error(f"{name} does not use free-path AF candidate search")
        if candidate_seconds and eligible:
            opts += ("--af-candidate-seconds", str(candidate_seconds))
            if name in starts:
                opts += ("--af-candidate-start", str(starts[name].resolve()))
        frozen = name == "s1_ordered" and args.reuse_frozen_s1
        free = not (case.source or case.near_reference or frozen)
        if name in targeted and not free:
            parser.error(f"{name} is not a free-path local solve")
        for k, v in specified.items():
            if k in ("local_threads", "gap_abs_kcny"):
                if not frozen:
                    opts += ("--" + k.replace("_", "-"), str(v))
            elif free and (args.lns_rounds or name in targeted):
                if k == "asset_seconds" and targeted.get(name, (None,))[0] != "--asset-seed":
                    continue
                if k == "lns_seed_seconds" and name in targeted and (targeted[name][0] == "--lns-start" or args.asset_seconds):
                    continue
                opts += ("--" + k.replace("_", "-"), str(v))
        cases[name] = replace(case, options=opts + targeted.get(name, ()))
    if args.build_only:
        if args.all or not args.case or any(cases[name].source or cases[name].near_reference
                                            or cases[name].fuel_reference for name in args.case):
            parser.error("--build-only requires explicit cases without a solved reference")
        for name in args.case:
            build_case(name, cases[name])
    elif args.execute:
        if args.output is None:
            parser.error("--execute requires an explicit --output directory")
        for fleet in {case_inputs(cases[name])[0] for name in names}:
            validate_fleet_manifest(fleet)
        failures = {}
        for name in names:
            case = cases[name]
            blocked = {k for k in (case.source, case.near_reference, case.fuel_reference,
                                   fixed_benchmarks().get(name)) if k in failures}
            if blocked:
                failures[name] = {"status": "skipped", "unavailable": sorted(blocked)}
                continue
            try:
                run_case(name, case, args.output.resolve(), gaps[name], args.seconds,
                         reuse_frozen_s1=args.reuse_frozen_s1,
                         uniform_gap=args.formal_scenarios or args.local_gurobi or args.copt,
                         local_gurobi=args.local_gurobi,
                         seed_seconds=args.s1_seed_seconds if name in {"s1_ordered", "s1_ordered_grid5"} else 0)
            except (subprocess.CalledProcessError, ValueError, OSError, RuntimeError) as exc:
                if not args.keep_going:
                    raise
                failures[name] = {"status": "unverified", "error": str(exc)}
                print(f"{name}: unverified, see its log. {exc}", file=sys.stderr, flush=True)
        if failures:
            args.output.mkdir(parents=True, exist_ok=True)
            (args.output / "unresolved_cases.json").write_text(json.dumps(failures, indent=2) + "\n")
        summarize_pairs(args.output.resolve())
        if failures:
            raise SystemExit("Incomplete branches. See unresolved_cases.json before interpreting results.")
    else:
        for name in names:
            precision = ("reuse verified S1 at recorded gap" if name == "s1_ordered" and args.reuse_frozen_s1
                         else f"requested_gap={gaps[name]:.4%}")
            if args.gap_abs_kcny and "reuse" not in precision:
                precision = f"absolute_gap_kCNY={args.gap_abs_kcny}"
            print(name, cases[name], precision)


if __name__ == "__main__":
    main()
