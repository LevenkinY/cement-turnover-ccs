"""Run local revision cases, including an optional certified S4/S5 warm start."""
import argparse
from dataclasses import replace
import math
from pathlib import Path
from unittest.mock import patch
import sys

LOCAL_GUROBI_OPTIONS = {
    "Threads": 4,
    "SoftMemLimit": 10.0,
    "Method": 2,
    "MIPFocus": 3,
    "NodefileStart": 0.5,
}


def priority_batch(argv):
    import run_rcr_revision as batch

    parser = argparse.ArgumentParser(description="Reuse frozen S1, warm-start S4 and then S5.")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seconds", type=int, default=5000)
    parser.add_argument("--seed-seconds", type=int, default=1200)
    parser.add_argument("--gap", type=float, default=.002)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    if not (0 < args.seed_seconds < args.seconds and 0 < args.gap < 1):
        parser.error("Require 0 < seed-seconds < seconds and 0 < gap < 1")
    out = args.output.resolve()
    cases = batch.matrix()
    batch.validate_fleet_manifest(batch.WORKING)
    # Verify the baseline, including its recorded solver certificate, even in preview.
    batch.run_case("s1_ordered", cases["s1_ordered"], out, args.gap, args.seconds,
                   local_gurobi=True, reuse_frozen_s1=True)
    for name, source in (("matched_s4_ordered", "s1_ordered"), ("s5_ordered", "matched_s4_ordered")):
        print(f"{name}: seed from {source}, up to {args.seed_seconds}s of {args.seconds}s, "
              f"target {args.gap:.3%}", flush=True)
        if args.execute:
            case = cases[name]
            path = batch.result_path(out, source)
            # The batch signature includes both the source file and the seed budget.
            case = replace(case, options=case.options + ("--asset-seed", str(path),
                                                         "--asset-seconds", str(args.seed_seconds)))
            batch.run_case(name, case, out, args.gap, args.seconds, local_gurobi=True, uniform_gap=True)
    if args.execute:
        batch.summarize_pairs(out)


def local_options(argv):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--asset-seed", type=Path)
    parser.add_argument("--asset-seconds", type=float)
    parser.add_argument("--lns-start", type=Path)
    parser.add_argument("--lns-rounds", type=int, default=0)
    parser.add_argument("--lns-lines", type=int, default=24)
    parser.add_argument("--lns-round-seconds", type=float, default=50.)
    parser.add_argument("--lns-seed-seconds", type=float)
    parser.add_argument("--lns-seed", type=int, default=1)
    parser.add_argument("--local-threads", type=int)
    parser.add_argument("--gap-abs-kcny", type=float)
    args, remaining = parser.parse_known_args(argv)
    for value in (args.asset_seconds, args.lns_seed_seconds, args.lns_round_seconds,
                  args.local_threads, args.gap_abs_kcny):
        if value is not None and (not math.isfinite(value) or value <= 0):
            parser.error("Require finite positive resource limits and absolute cost tolerance")
    if args.lns_rounds < 0 or args.lns_lines < 1 or not 0 <= args.lns_seed <= 2_000_000_000:
        parser.error("Invalid neighbourhood count, size or random seed")
    if args.asset_seconds is not None and (not args.asset_seed or args.lns_seed_seconds is not None):
        parser.error("--asset-seconds requires --asset-seed and replaces --lns-seed-seconds")
    if args.lns_start and (args.asset_seed or args.lns_seed_seconds):
        parser.error("A certified full start replaces all seed searches")
    args.rolling = bool(args.asset_seed or args.lns_start or args.lns_rounds)
    if not args.rolling and args.lns_seed_seconds:
        parser.error("--lns-seed-seconds requires a seed search or neighbourhoods")
    if args.rolling and any(k.split("=")[0] in {"--near-opt-identity-reference", "--af-seed-seconds",
            "--af-candidate-seconds", "--af-candidate-start", "--af-project-channels", "--af-project-start"}
            for k in remaining):
        parser.error("Rolling search cannot be combined with a different start or objective strategy")
    if args.rolling:
        output_parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
        output_parser.add_argument("-o", "--output", required=True, type=Path)
        outputs, _ = output_parser.parse_known_args(remaining)
        args.output = outputs.output
    return args, remaining


def run_child():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
    from src_v5 import main as app

    args, model_args = local_options(sys.argv[1:])
    defaults = {**app.SOLVER_OPTIONS, **LOCAL_GUROBI_OPTIONS}

    class LocalModel(app.V4Model):
        def solve(self, solver=None, options=None, **kwargs):
            if str(solver or self.config.SOLVER).lower() != "gurobi":
                raise ValueError("The local Gurobi entry point requires Gurobi")
            if args.local_threads:
                options["Threads"] = args.local_threads
            if args.gap_abs_kcny and self.model.total_cost.active:
                # Never transfer a kCNY stopping criterion to an identity-distance objective.
                # Relative and absolute Gurobi stopping tolerances are alternatives.
                options.update(MIPGap=0., MIPGapAbs=args.gap_abs_kcny)
            return super().solve(solver=solver, options=options, **kwargs)

        def _solve_file(self, mps_path, solver_name, opts, mip_start=None, af_seed_seconds=0, diagnostic=True):
            if not args.rolling:
                return super()._solve_file(mps_path, solver_name, opts, mip_start, af_seed_seconds, diagnostic)
            if mip_start or af_seed_seconds:
                raise ValueError("Rolling search takes its own starting point")
            from src_v5.model.rolling_search import solve_rolling
            return solve_rolling(self, mps_path, opts, args.output, args)

    with (patch.object(app, "V4Model", LocalModel), patch.object(app, "SOLVER_OPTIONS", defaults),
          patch.object(sys, "argv", [sys.argv[0], *model_args])):
        app.main()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--priority-s4-s5"]:
        priority_batch(sys.argv[2:])
    else:
        run_child()
