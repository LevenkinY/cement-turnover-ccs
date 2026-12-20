"""Read the two December 15 freezes and reconcile units, cohorts and comparisons.

No solver, live model or historic submission outputs are used. The numerical
literals in the checks are regression anchors, never replacements for source data.
"""

from __future__ import annotations

import hashlib
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from types import SimpleNamespace as Record

import numpy as np
import pandas as pd

YEARS = np.arange(2025, 2061, 5)
FUT = YEARS[1:]
KEY = "demand_frozen"


def bound(value, upper=False, places=2):
    rounding = ROUND_CEILING if upper else ROUND_FLOOR
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=rounding)


def check(condition, description):
    if not condition:
        raise ValueError(description)


def same(a, b, label, tol=2e-6):
    np.testing.assert_allclose(
        np.asarray(a, float), np.asarray(b, float), rtol=1e-9, atol=tol, err_msg=label
    )


def select(df, **filters):
    for k, val in filters.items():
        df = df[df[k].eq(val)]
    check(len(df) == 1, f"Expected one row for {filters}, got {len(df)}")
    return df.iloc[0]


class Freeze:
    def __init__(self, revision):
        self.used = {}
        self._frames = {}
        self.dirs = {
            "R": revision / "R1_20261215/03_Reproducibility",
            "G": revision / "results_basis_20261215",
        }
        self.lists = {}
        for key, path in self.dirs.items():
            rows = (path / "SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines()
            self.lists[key] = {s.split(maxsplit=1)[1]: s.split()[0] for s in rows if s}

    def read(self, file, group="R"):
        if (group, file) in self._frames:
            return self._frames[group, file]
        rel = f"data/{file}.csv"
        path = self.dirs[group] / rel
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        check(self.lists[group][rel] == digest, f"Checksum mismatch for {path}")
        self.used[f"{group}/{file}.csv"] = digest
        df = pd.read_csv(path, keep_default_na=False, na_values=[""])
        self._frames[group, file] = df
        return df

    def g(self, file):
        return self.read(file, "G")

    def annual(self, job):
        z = self.read("annual")
        v = z[z.job == job].set_index("year").sort_index()
        same(v.index, YEARS, job)
        same(v.w.values[1:], [5] * 6 + [2.5], "Future physical integration weights")
        return v

    def location(self):
        s = self.g("eligible_exposure").query("year == 2060").set_index("plant_id")
        r = self.g("retained_by_point")
        check(not r.duplicated(["plant_id", "year"]).any(), "Repeated line and year")
        check(s.index.is_unique and len(s) == 1545 and s.EOY.sum() == 1528, "Opening fleet")
        check(s[["longitude", "latitude", "cap_ktpa"]].notna().all().all(), "Incomplete locations")
        check(s.longitude.between(73, 135).all() and s.latitude.between(17, 54).all(), "Coordinates")
        check(set(s.index) == set(r.plant_id) and len(r) == 7 * len(s), "Retained-by-point keys")
        v = s.join(r[r.year == 2060].set_index("plant_id")[["live_A", "live_B"]], validate="1:1")
        check(not ((v.live_A | v.live_B) & ~v.EOY).any(), "Activity outside the opening fleet")
        return v

    def fig2(self):
        s = self.location()
        annual = self.annual("B")
        turns = self.read("turnover").query("job=='B'").set_index("year").loc[FUT]
        ids = s.index[s.EOY]
        r = self.g("retained_by_point")
        live = r.pivot(index="plant_id", columns="year", values="live_B").loc[ids, FUT].copy()
        live.insert(0, 2025, True)
        rn = r.pivot(index="plant_id", columns="year", values="renew_B").loc[ids, FUT].copy()
        rn.insert(0, 2025, False)
        check(not live.isna().any().any() and not rn.isna().any().any(), "Missing lifecycle state")
        check((np.diff(live.astype(int), axis=1) <= 0).all(), "Re-entry into the operating fleet")
        check(not (rn & ~live).any().any() and (rn.sum(axis=1) <= 1).all(), "Renewal state")
        same(live.sum(), [1528, 1013, 735, 550, 445, 365, 352, 344], "Operating lines")
        same(live[FUT].sum(), annual.loc[FUT, "y"], "Annual B vs line census")
        same(-np.diff(live.sum()), turns.post_base_exits, "Closures on year-end stock")
        same(rn[FUT].sum(), turns.renewed, "New renewals")
        same(
            turns.loc[
                2030,
                ["post_base_exits", "already_documented", "expired_not_renewed", "exits_before_expiry"],
            ],
            [515, 46, 8, 461],
            "First exits",
        )
        same(
            live.T.astype(float).dot(s.loc[ids, "cap_ktpa"]) / 1000,
            [turns.beginning_Mtpa.iloc[0], *annual.loc[FUT, "capacity"]],
            "Opening stock and capacity",
        )
        same(annual.q / annual.capacity, annual.utilization, "Capacity-weighted utilization")
        same((annual.af_bio + annual.wst) / annual.heat, annual.tsr, "Thermal substitution")
        check(annual.loc[annual.physical.gt(1e-6)].index.min() == 2045, "Onset of capture")
        renewed = rn.cummax(axis=1) & live
        u = self.read("renewal").query("key=='B' and class_of_site=='renewed'").set_index("year")
        same(renewed[FUT].sum(), u.loc[FUT, "operating"], "Existing renewed lines")
        share_q = u.loc[2060, "annual_clinker_Mt"] / annual.loc[2060, "q"]
        check(round(share_q * 100) == 91, "Renewed clinker production")

        m = self.g("common_membership").query("year == 2060 and ensemble == @KEY").set_index("plant_id")
        check(m.index.is_unique and m.index.isin(ids).all(), "Common-line membership")
        same(m.active_count.eq(3), m.active_in_all, "Shared-core definition")
        same(m.capacity_Mtpa, s.loc[m.index, "cap_ktpa"] / 1000, "Core capacities")
        sites = m.join(s[["longitude", "latitude", "province"]], validate="1:1")
        core = sites[sites.active_in_all]
        provinces = core.groupby("province").capacity_Mtpa.sum().sort_values(ascending=False)
        check(
            list(provinces.head(5).index) == ["河北", "河南", "湖南", "四川", "广东"],
            "Largest core provinces",
        )
        top5 = 100 * provinces.head(5).sum() / provinces.sum()
        check(len(provinces) == 28 and round(top5, 1) == 37.5, "Core province shares")
        common = select(self.read("common_lines"), ensemble=KEY, year=2060)
        same(
            [len(sites), len(core), provinces.sum()],
            [common.union_count, common.shared_count, common.shared_Mtpa],
            "Three-path intersection",
        )
        same([len(sites), len(core), provinces.sum()], [467, 211, 323.144], "Published core")
        paths = self.read("core_shares").query("year==2060 and ensemble==@KEY").set_index("slot")
        paths = paths.loc[["slow", "medium", "deep"]]
        d = self.read("demand").query("year==2060").set_index("case").loc[["hi", "base", "lo"]]
        same(paths.active, d.y, "Terminals across demand paths")
        same(paths.capacity_Mtpa, d.capacity, "2060 operating capacities")
        same(100 * provinces.sum() / paths.capacity_Mtpa, paths.capacity_shared_pct, "Core fractions")
        same(paths.active.sum(), m.active_count.sum(), "Number of memberships")
        check(core.index.isin(live.index[live[2060]]).all(), "Missing core members in B")
        nb = m.loc[live.index[live[2060]], "active_count"].value_counts()
        same(nb.loc[[3, 2, 1]], [211, 116, 17], "Line intersections in B")
        # A row always represents the same kiln line across all eight node years.
        ordering = pd.DataFrame(
            {
                "last": live.mul(YEARS, axis=1).max(axis=1),
                "core": ids.isin(core.index),
                "first": rn.idxmax(axis=1).where(rn.any(axis=1), 9999),
                "capacity": s.loc[ids, "cap_ktpa"],
            }
        )
        ordering = ordering.sort_values(
            ["last", "core", "first", "capacity", "plant_id"],
            ascending=[False, False, True, False, True],
        )
        state = (live.astype(int) + renewed.astype(int)).loc[ordering.index].to_numpy()
        same((state > 0).sum(axis=0), live.sum(), "Raster row order")
        check(ordering.core.iloc[: len(core)].all(), "Core marker must align with rows")
        out = {
            "lines": live.sum().tolist(),
            "renewals": rn.sum().tolist(),
            "early_2030": int(turns.loc[2030, "exits_before_expiry"]),
            "renewed_output_pct": 100 * share_q,
            "core_lines": len(core),
            "core_Mt_per_year": provinces.sum(),
            "top_five_pct": top5,
            "other_members": len(sites) - len(core),
            "core_provinces": len(provinces),
            "capacity_shares_pct": paths.capacity_shared_pct.tolist(),
            "utilization_pct": (100 * annual.loc[FUT, "utilization"]).tolist(),
            "AF_pct": (100 * annual.loc[FUT, "tsr"]).tolist(),
        }
        return Record(
            state=state,
            count=live.sum().to_numpy(),
            paths=paths,
            sites=sites,
            core=len(core),
            shared=provinces.sum(),
            annual=annual,
            turns=turns,
            report=out,
        )

    def fig3(self):
        points = self.location()
        pts = points[points.live_A | points.live_B].copy()
        pts["group"] = np.select([pts.live_B & pts.live_A, pts.live_B], ["Shared", "B"], "A")
        p = select(self.read("portfolios"), year=2060, left="B", right="Implement A")
        n, cap = pts.groupby("group").size(), pts.groupby("group").cap_ktpa.sum() / 1000
        order = ["B", "A", "Shared"]
        same(n[order], [p.only_l, p.only_r, p.shared], "Exclusive and shared lines")
        same(cap[order], [p.cap_only_l, p.cap_only_r, p.cap_shared], "Exclusive and shared capacity")
        same([n.B, n.A, n.Shared], [112, 91, 232], "2060 map")
        same(
            [cap.B + cap.Shared, cap.A + cap.Shared, cap.A + cap.B],
            [p.cap_l, p.cap_r, p.cap_xor],
            "Composition",
        )
        byprov = pts.groupby(["province", "group"]).cap_ktpa.sum().unstack(fill_value=0) / 1000
        same((byprov.B - byprov.A).abs().sum(), p.cap_after_province_net, "Provincial netting")
        prov = self.read("provinces")
        same(
            (prov.capacity_G1 - prov.capacity_G5).abs().sum(),
            p.cap_after_province_net,
            "Provincial check",
        )
        hidden = (1 - p.cap_after_province_net / p.cap_xor) * 100
        one, both = 100 * p.cap_only_l / p.cap_l, 100 * p.cap_xor / p.cap_l
        case = select(self.read("cases"), key="S4Y")
        same([one, both], [case.displaced_pct, case.symmetric_pct], "Two capacity denominators")
        h = select(prov, province="Hunan")
        hp = pts[pts.province == "湖南"]
        same(hp.groupby("group").size()[order], [8, 7, 15], "Hunan map")
        hcap = np.array([h.capacity_G1, h.capacity_G5])
        hbio = np.array([h.bio_coverage_2060_B, h.bio_coverage_2060_A])
        same(
            hcap,
            [hp.loc[hp.live_B, "cap_ktpa"].sum() / 1000, hp.loc[hp.live_A, "cap_ktpa"].sum() / 1000],
            "Hunan total capacity",
        )
        hv = self.g("coverage_annual_province").query("year==2060 and province=='湖南' and fuel=='bio'")
        same(hbio, hv.set_index("key").loc[["B", "A"], "reachable"], "Hunan access vs use")
        rel = 100 * np.array([hcap[1] / hcap[0] - 1, hbio[1] / hbio[0] - 1])
        check(round(rel[0], 1) == -2.2 and round(rel[1]) == -38, "Hunan contrast")
        ex = (
            self.read("exchange")
            .query("group=='age' and base=='A'")
            .set_index("planner")
            .loc[["Y", "N"]]
        )
        sel = self.g("exchange_selection").query("group=='age'")
        check(len(sel) == 13 and ex.n.eq(len(sel)).all(), "13 matched exchanges")
        for name in ("real_id", "pool_id"):
            pairs = points.loc[sel[name]]
            same(pairs.capacity, sel.rated_tpd, "Paired line capacity")
            same(pairs.commission_year, sel.vintage_real, "Paired commissioning year")
            check((pairs.province.values == sel.province.values).all(), "Paired province")
            same(pairs.cap_ktpa.sum() / 1000, ex.one_side_Mtpa.iloc[0], "Swapped capacity")
        same(
            ex.loc["Y", ["dG_L_bn", "dG_U_bn"]],
            ex.loc["N", ["dG_L_bn", "dG_U_bn"]],
            "One spatial comparison",
        )
        intervals = np.vstack(
            [ex[["dP_L_bn", "dP_U_bn"]].values, ex.loc["Y", ["dG_L_bn", "dG_U_bn"]].values]
        ).astype(float)
        check((intervals[:2] > 0).all() and (intervals[-1] < 0).all(), "Reversal")
        out = {
            "counts": n.to_dict(),
            "capacity_Mt_per_year": cap.to_dict(),
            "B_only_pct_B": one,
            "both_only_pct_B": both,
            "line_difference_Mt_per_year": p.cap_xor,
            "province_net_Mt_per_year": p.cap_after_province_net,
            "hidden_pct": hidden,
            "Hunan_capacity_B_A": hcap.tolist(),
            "Hunan_access_B_A": hbio.tolist(),
            "Hunan_delta_pct": rel.tolist(),
            "exchange_bn_Y_N_local": intervals.tolist(),
            "coordinates": pts.groupby(["longitude", "latitude"]).ngroups,
            "mixed_coordinates": int((pts.groupby(["longitude", "latitude"]).group.nunique() > 1).sum()),
        }
        return Record(
            pts=pts,
            p=p,
            n=n,
            cap=cap,
            hcap=hcap,
            hbio=hbio,
            rel=rel,
            intervals=intervals,
            hidden=hidden,
            one=one,
            both=both,
            report=out,
        )

    def fig4(self):
        b, a = self.annual("B"), self.annual("Implement A")
        years = FUT
        w = b.loc[years, "w"]
        plan = select(self.read("reassignment"), series="Y")
        z = select(self.read("assignment"), path="A", rule="Y")
        ca = select(self.read("cases"), key="S4Y")
        cn = select(self.read("cases"), key="S4N")
        limits = self.read("annual_limits").query("series=='Y'").set_index("year").loc[years]
        vals = [plan.planned, plan.exact_schedules, plan.unmatched_max, plan.real_use]
        same(
            vals,
            [z.planned_Mtce, z.delivered_Max_Mtce, (limits.max_AF * w).sum(), z.AF_after_Mtce],
            "Delivery ceilings",
        )
        same(
            vals,
            [ca.planned_Mtce, ca.delivered_as_planned_Mtce, ca.heat_bound_Mtce, ca.realized_Mtce],
            "AF vs primary cases",
        )
        same(plan.planned, (self.annual("Plan A").loc[years, "af_supply"] * w).sum(), "A plan")
        same(plan.real_use, (a.loc[years, "af_supply"] * w).sum(), "A implementation")
        same((1 - plan.real_use / plan.planned) * 100, ca.after_loss_pct, "Fuel gap")
        check(plan.exact_schedules < plan.real_use < plan.unmatched_max < plan.planned, "Ceiling order")
        same(np.round([ca.after_loss_pct, cn.after_loss_pct], 1), [25.9, 25.9], "Two allocations")
        keys = {"reference": "B", "replay": "A", "fuel": "bio"}
        origin = select(self.read("origins"), **keys)
        lost = select(self.read("access_loss"), **keys)
        same(origin.left_unique - origin.right_unique, origin.net_unique, "Exclusive sources")
        same(origin.net_unique + origin.change_common, origin.difference, "Biomass closure")
        same((w * (b.af_bio - a.af_bio).loc[years]).sum(), origin.difference, "Biomass balance")
        loss = self.g("coverage_exit_timing").query("key=='A' and fuel=='bio'")
        same(
            loss.query("last_receivers_lost <= 2040").exclusive.sum(),
            lost.earliest_loss,
            "Last local buyer regardless of exit reason",
        )
        same(loss.exclusive.sum(), lost.gross_loss, "B-exclusive gross supply")
        same(lost.earliest_loss / lost.gross_loss * 100, lost.earliest_loss_pct, "Timing denominator")
        check(lost.earliest_loss_pct > 75, "Lost by 2040")

        # Physical capture uses all carbon streams. The similarly named 'captured'
        # column excludes biogenic CO2; provinces.capture_change uses another base.
        prov = self.g("province_by_point").query("job in ['A','B'] and year>=2030").copy()
        prov["capture"] = (prov.f_p_dsa + prov.f_p_eor) / 1000
        pn = prov.pivot(index=["province", "year"], columns="job", values="capture")
        terminal = pn.xs(2060, level="year")
        check(len(terminal) == 30 and pn.notna().all().all(), "Modelled provinces")
        for job, flow in (("A", a), ("B", b)):
            same(pn[job].groupby("year").sum().loc[years], flow.loc[years, "physical"], "Province sums")
        tp = self.g("terminal_provinces").query("series=='Y' and job in ['A','B']")
        tt = tp.pivot(index="province", columns="job", values="capture_Mt")
        same(terminal, tt.reindex(terminal.index, fill_value=0).fillna(0), "2060 captures by province")
        delta = terminal.A - terminal.B
        national = terminal.sum()
        check(delta.abs().max() <= 1.2, "Symmetric map scale")
        same(delta.sum(), a.loc[2060, "physical"] - b.loc[2060, "physical"], "Map closure")
        cum_delta = ((a.physical - b.physical).loc[years] * w).sum()
        prov_check = self.g("provincial_mechanism").query("series=='Y'")
        same(
            cum_delta,
            (prov_check.G5_captured_Mt - prov_check.G1_captured_Mt).sum(),
            "Cumulative contrast",
        )

        key = {"series": "Y", "comparison": "from_frozen_reference", "metric": "captured_Mt"}
        u = select(self.read("relocation"), **key)
        yearly = self.g("location_by_year")
        for k, v in key.items():
            yearly = yearly[yearly[k].eq(v)]
        yearly = yearly.set_index("year").loc[years]
        common = np.minimum(b.physical.loc[years], a.physical.loc[years])
        same(yearly.common_total, common, "Common capture by year")
        same(yearly.common_total - yearly.overlap, yearly.unmatched_at_line, "Annual overlap")
        same(
            common - pn.min(axis=1).groupby("year").sum(),
            yearly.unmatched_at_province,
            "Provincial unmatched quantities",
        )
        components = ["same_coordinates", "within_province_other_site", "unmatched_at_province"]
        for col in ["common_total", "unmatched_at_line", "overlap"] + components:
            same(u[col], (yearly[col] * w).sum(), "Integration of " + col)
        split = u[components].to_numpy(float)
        same(split.sum(), u.unmatched_at_line, "Reallocation grouping")
        geo = self.read("geography")
        contrasts = [select(geo, first=l, second=r) for l, r in [("B", "Y"), ("Y", "P"), ("P", "T")]]
        for row in contrasts:
            same(
                100 * row.capture_line_Mt / row.common_capture_Mt,
                row.capture_line_pct,
                "Pairwise common denominator",
            )
        same(contrasts[0].capture_line_pct, u.unmatched_share_pct, "B vs A implemented")
        percentages = np.array([v.capture_line_pct for v in contrasts])
        same(percentages.round(1), [26.1, 9.6, 30.6], "Location comparisons")
        out = {
            "A_plan_designated_ceiling_use_Mtce": vals,
            "deficit_pct_A_N": [ca.after_loss_pct, cn.after_loss_pct],
            "biomass_total_exclusive_shared_Mtce": [
                origin.difference,
                origin.net_unique,
                origin.change_common,
            ],
            "lost_by_2040_pct": lost.earliest_loss_pct,
            "capture_2060_Mt_per_year": national.to_dict(),
            "2060_A_minus_B_Mt_per_year": delta.sum(),
            "2030_2060_A_minus_B_Mt": cum_delta,
            "common_capture_Mt": u.common_total,
            "unmatched_Mt": u.unmatched_at_line,
            "unmatched_parts_Mt": dict(zip(components, split)),
            "relocated_pct_BY_YP_PT": percentages.tolist(),
        }
        return Record(
            plan=plan,
            gap=ca.after_loss_pct,
            origin=origin,
            delta=delta,
            national=national,
            u=u,
            split=split,
            rates=percentages,
            report=out,
        )

    def fig5(self):
        cost = (
            self.read("cost_components")
            .query("portfolio=='A' and comparator=='Best spatial'")
            .set_index("component")
        )
        # Independently reconstruct all seven steps from the original ledgers.
        groups = {
            "Variable capture O&M": ["capture_variable_OM"],
            "Capture investment": ["capture_capital", "capture_residual", "capture_reconnect"],
            "Fixed capture O&M": ["capture_fixed_OM"],
            "CO2 transport and storage": ["DSA_shipping_storage", "EOR_shipping_storage"],
            "Product freight": ["product_transport"],
            "Fuel and equipment": [
                "dispatch_fuel",
                "AF_capital",
                "AF_handling",
                "AF_delivered_purchase",
                "avoided_coal",
            ],
            "Operation and turnover": [
                "capacity_operation",
                "renewal_gross",
                "renewal_residual",
                "early_exit",
                "high_load",
            ],
        }
        cost = cost.loc[list(groups)]
        ledger = self.read("cost_ledgers").set_index("job")
        diff = ledger.loc["Implement A"] - ledger.loc["Best spatial"]
        changes = cost.delta_bn.to_numpy()
        for n, fields in groups.items():
            same(diff.loc[[c + "_bn" for c in fields]].sum(), cost.loc[n, "delta_bn"], n)
        same(changes.sum(), diff.recomputed_bn, "Point total vs full ledger")
        same(changes.sum(), cost.total_delta_bn, "Feasible point total")
        check(len(changes) == 7 and cost.total_delta_bn.nunique() == 1, "Waterfall categories")
        impl, best = self.annual("Implement A"), self.annual("Best spatial")
        host = [int(q.loc[2045, "z"]) for q in [impl, best]]
        same(host, [94, 19], "First capture fleets")
        for schedule in [impl, best]:
            check(schedule.index[schedule.physical.gt(1e-6)].min() == 2045, "First year")
        w = impl.loc[FUT, "w"]
        physical = {
            var: [float((t.loc[FUT, var] * w).sum()) for t in (impl, best)]
            for var in ["af_bio", "credit"]
        }
        check(all(a < b for a, b in physical.values()), "Biomass and credit direction")

        z = self.read("set_loss").query("anchor=='B'").copy()
        same(z.tolerance_pct, z.basis_points / 100, "Tolerance units")
        same(z.regret_L_bn, np.maximum(0, z.implement_L_bn - z.geographic_U_bn), "Whole-set loss bounds")
        bounds = z.pivot(index="tolerance_pct", columns="rule", values="regret_L_bn").sort_index()
        same(bounds.index, [0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.5], "Tolerance grid")
        check((np.diff(bounds.to_numpy(), axis=0) <= 0).all(), "Tolerance monotonicity")
        t = self.read("commitments").query("prior=='A'").set_index("until").loc[FUT]
        same(t.regret_L_bn, t.L_bn - t.global_U_bn, "Unrestricted lower bounds")
        same(t.regret_U_bn, t.U_bn - t.global_L_bn, "Unrestricted upper bounds")
        check(
            (t.regret_L_bn <= t.regret_U_bn).all() and (np.diff(t.regret_L_bn) >= 0).all(),
            "Increasing horizon lower bounds",
        )
        same(t.loc[2060, "AF_future"], (impl.loc[FUT, "af_supply"] * w).sum(), "Full lock-in fuel")
        same(
            t.loc[2030, "recovery_L_bn"],
            t.loc[2060, "L_bn"] - t.loc[2030, "U_bn"],
            "Savings cancel common reference",
        )
        a = select(self.read("cases"), key="S4Y")
        c = self.read("stages").set_index("stage")
        same([a.loss_L_bn, a.loss_U_bn], t.loc[2060, ["regret_L_bn", "regret_U_bn"]], "Table 1 loss")
        same(
            [a.loss_L_bn, a.loss_U_bn],
            [c.loc["S5-Y", "L_bn"] - c.loc["S1", "U_bn"], c.loc["S5-Y", "U_bn"] - c.loc["S1", "L_bn"]],
            "Stage bounds",
        )
        same(
            100 * np.array([a.loss_L_bn, a.loss_U_bn]) / c.loc["S1", ["U_bn", "L_bn"]].to_numpy(float),
            [a.loss_L_pct, a.loss_U_pct],
            "Table 1 percent",
        )
        same(
            np.array([a.loss_L_bn, a.loss_U_bn]) / ((impl.loc[FUT, "q"] * w).sum() / 1000),
            [a.loss_L_CNY_per_t, a.loss_U_CNY_per_t],
            "Table 1 unit cost",
        )
        check(a.loss_L_bn <= changes.sum() <= a.loss_U_bn, "Feasible point for selected pair")
        out = {
            "components_bn": cost.delta_bn.to_dict(),
            "point_total_bn": changes.sum(),
            "hosts_2045": host,
            "biomass_and_credit_implemented_vs_best": physical,
            "tolerance_0.10_lower_bn": bounds.loc[0.1].to_dict(),
            "duration": t[["regret_L_bn", "regret_U_bn", "AF_future"]].to_dict("index"),
            "avoided_lower_bn": t.loc[2030, "recovery_L_bn"],
            "table1_loss_pct": [a.loss_L_pct, a.loss_U_pct],
            "table1_per_t": [a.loss_L_CNY_per_t, a.loss_U_CNY_per_t],
        }
        return Record(changes=changes, total=changes.sum(), host=host, bounds=bounds, t=t, report=out)
