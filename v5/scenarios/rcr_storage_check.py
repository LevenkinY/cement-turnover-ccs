"""Independent conditional DSA routing LP for named Gurobi .sol files.

The source, type and period quantities are fixed. EOR links never change.
Use the central constant real transport/storage costs. No estimate of MILP regret.
"""
from collections import defaultdict
import argparse
import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import coo_matrix

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "v5/model"))
from src_v5 import data_loader_v5 as dl
from src_v5.config_v5 import config as cfg
from src_v5.provenance import sha256


def fixed_flows(path):
    flows = defaultdict(float)
    pat = re.compile(r"f_p_dsa\((\d+)_(\d+)_(\d+)\)\s+(\S+)")
    with path.open() as f:
        for line in f:
            if not line.startswith("f_p_dsa"):
                continue
            m = pat.fullmatch(line.strip())
            if not m:
                raise ValueError(f"Unrecognized column {line}")
            i, _, t, value = m.groups()
            value = float(value)
            if not np.isfinite(value) or value < -1e-6:
                raise ValueError(line)
            flows[int(t), int(i)] += max(0., value)
    if sum(flows.values()) <= 0:
        raise ValueError("No physical saline injections in solution")
    return {key: q for key, q in flows.items() if q > 1e-8}


def check(path, output):
    if not cfg.REVIEWED_CELL_FLEET:
        raise ValueError("Select a reviewed matched fleet")
    digest = sha256(path)
    cert = path.with_name("summary.json")
    if cert.is_file() and json.loads(cert.read_text()).get("solution_sha256", digest) != digest:
        raise ValueError("Source file does not match its certificate")
    flows = fixed_flows(path)
    data = dl.load_all(provincial_cement_market=True)
    s = data["storage"].set_index("storage_idx")
    compact = dl.build_plant_storage_assignment(data["plants"], data["storage"],
                                                cfg.TRANSPORT_MAX_KM, cfg.NEAREST_SINKS_PER_PLANT)
    expanded = data["plant_storage"]
    def dsa(graph, i):
        return {j for j, dist, kind in graph.get(i, []) if kind == "dsa"}
    pts = pd.read_excel(cfg.DATA_INPUT / "plants/plant_data.xlsx").set_index("id")
    cap = s.dsa_capacity.to_numpy() * cfg.STORAGE_CUMULATIVE_SCALE * 1000
    rates = np.minimum(s.dsa_rate.to_numpy()*1000*cfg.STORAGE_RATE_SCALE,
                       np.minimum(cap / cfg.STORAGE_RATE_DEPLETION_YEARS,
                                  1000 * cfg.STORAGE_MAX_WELLS_PER_NODE * cfg.STORAGE_RATE_PER_WELL_MT_YR))
    # Independent full enumeration, including all eligible offshore nodes.
    sea = s.is_offshore.to_numpy(bool)
    routes = {}
    for i in data["plants"].plant_id:
        km = dl.haversine_km(pts.at[i,"latitude"], pts.at[i,"longitude"],
                             s.latitude.to_numpy(), s.longitude.to_numpy())
        unit = .26 * km * np.where(sea, 1.55, 1.) + 25 * np.where(sea, 3., 1.)
        index = np.flatnonzero((km <= 500.) & (rates > 0))
        ordered = sorted(index, key=lambda k: (unit[k], s.index[k]))
        original = dsa(compact, i)
        expected = original | {s.index[k] for k in ordered[:20]}
        if expected != dsa(expanded, i):
            raise ValueError(f"Independent arc check failed on line {i}")
        routes[i] = [(k, unit[k], s.index[k] in original, s.index[k] in expected) for k in ordered]
    weights = {t: cfg.PERIOD_WEIGHTS[y] for t, y in enumerate(cfg.T_LIST)}
    dates = sorted({t for t, i in flows})
    # When total operating years <= 30 the rate bound implies the stock limit.
    joint = sum(weights[t] for t in dates) > cfg.STORAGE_RATE_DEPLETION_YEARS
    records = []
    for group in ([dates] if joint else [[t] for t in dates]):
        sources = sorted(k for k in flows if k[0] in group)
        for label in ("compact", "expanded", "full"):
            ii, jj, kk, c, w = [], [], [], [], []
            for a, (t, i) in enumerate(sources):
                for k, cost, old, new in routes[i]:
                    if (label == "compact" and not old) or (label == "expanded" and not new):
                        continue
                    ii.append(a)
                    jj.append(group.index(t)*len(s) + k)
                    kk.append(k)
                    w.append(weights[t])
                    c.append(cost * weights[t] * (1+cfg.DISCOUNT_RATE)**(2025-cfg.T_LIST[t]))
            n = len(ii)
            equality = coo_matrix((np.ones(n), (ii, np.arange(n))), shape=(len(sources), n))
            ub = np.tile(rates, len(group))
            constraints = coo_matrix((np.ones(n), (jj, np.arange(n))), shape=(len(ub), n))
            if joint:
                from scipy.sparse import vstack
                constraints = vstack([constraints, coo_matrix((w, (kk, np.arange(n))), shape=(len(s), n))])
                ub = np.r_[ub, cap]
            lp = linprog(c, A_ub=constraints, b_ub=ub, A_eq=equality,
                         b_eq=[flows[a] for a in sources], method="highs") if n else None
            if label == "full" and not (lp and lp.success):
                raise ValueError("Full routing LP failed")
            records.append(dict(years="-".join(str(cfg.T_LIST[t]) for t in group), graph=label,
                                n_sources=len(sources), arcs=n,
                                annual_sum_kt=sum(flows[a] for a in sources),
                                cost_pv_kCNY=lp.fun if lp and lp.success else None,
                                status=lp.message if lp else "no eligible arcs", source_sha256=digest,
                                national_graph_arcs=sum(map(len, (compact if label=="compact" else expanded).values()))
                                if label!="full" else None))
    frame = pd.DataFrame(records)
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False)
    print(frame[["years","graph","arcs","cost_pv_kCNY"]].to_string(index=False))
    print(frame.groupby("graph").cost_pv_kCNY.sum(min_count=len(dates) if not joint else 1))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("solution", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    check(args.solution, args.output)
