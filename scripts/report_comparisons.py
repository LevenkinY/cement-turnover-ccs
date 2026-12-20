"""Recalculate the physical comparisons and cost bounds from Supplementary Data 1."""
import argparse
import csv
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path


def rows(folder, name):
    with (folder / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def interval(lower, upper):
    if lower > upper:
        raise ValueError("Inconsistent optimization bounds")
    cents = Decimal("0.01")
    lo = lower.quantize(cents, rounding=ROUND_FLOOR)
    hi = upper.quantize(cents, rounding=ROUND_CEILING)
    return f"{lo}–{hi}"


def report(data):
    cases = rows(data, "cases.csv")
    locations = rows(data, "geography.csv")
    for rule, label in (("Y", "POOL"), ("N", "PROP")):
        c, = (r for r in cases if r["key"] == "S4" + rule)
        g, = (r for r in locations if r["first"] == "B" and r["second"] == rule)
        ref = Decimal(c["capacity_ref_Mtpa"])
        removed = Decimal(c["capacity_removed_Mtpa"])
        added = Decimal(c["capacity_added_Mtpa"])
        fuel_gap = 1 - Decimal(c["realized_Mtce"]) / Decimal(c["planned_Mtce"])
        moved = Decimal(g["capture_line_Mt"]) / Decimal(g["common_capture_Mt"])
        # Bounds use the unrestricted spatial minimum, not the REF dispatch.
        impl_l, impl_u = Decimal(c["L5_bn"]), Decimal(c["U5_bn"])
        spatial_l, spatial_u = Decimal(c["L1_bn"]), Decimal(c["U1_bn"])
        lo = max(Decimal(0), impl_l - spatial_u)
        hi = impl_u - spatial_l
        plan = interval(impl_l - Decimal(c["chosen_plan_U_bn"]),
                        impl_u - Decimal(c["fixed_plan_L_bn"]))
        print(f"{label}  |  displaced REF capacity {removed/ref:.1%}  |  "
              f"two-sided difference {(removed+added)/ref:.1%}")
        print(f"  Fuel shortfall vs plan {fuel_gap:.1%}. Common capture moved vs REF {moved:.1%}.")
        print(f"  Commitment loss vs G* (billion CNY) {interval(lo, hi)} "
              f"({interval(100*lo/spatial_u, 100*hi/spatial_l)}%).")
        print(f"  Implementation minus conditional planning minimum (billion CNY) {plan}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Directory containing cases.csv and geography.csv")
    report(parser.parse_args().data)
