"""Paper market inputs. Cargo costs refer to a physical tonne at the delivery point."""
import hashlib
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd

from src_v5.provenance import fingerprint, model_code_fingerprint


MODE = "provincial_cement_equivalent"
DIRECTORY = Path(__file__).resolve().parents[2] / "data" / "provincial_cement_market"
FILES = {"demand_shares": "demand_shares.csv", "routes": "routes.csv"}
MAINLAND = frozenset(
    "北京 天津 河北 山西 内蒙古 辽宁 吉林 黑龙江 上海 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 "
    "广东 广西 海南 重庆 四川 贵州 云南 西藏 陕西 甘肃 青海 宁夏 新疆".split()
)


def verify_paper_bundle(bundle, directory=DIRECTORY):
    expected = {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                for name in FILES.values()}
    if bundle.get("market_input_provenance", {}).get("files_sha256") != expected:
        raise ValueError("The S1 artifact differs from the current provincial cement market")
    if bundle.get("model_code_sha256") != model_code_fingerprint():
        raise ValueError("The S1 artifact was generated using a different model version")


def load_market(years, directory=DIRECTORY):
    tables, digests = {}, {}
    for key, filename in FILES.items():
        raw = (directory / filename).read_bytes()
        tables[key] = pd.read_csv(BytesIO(raw))
        digests[filename] = hashlib.sha256(raw).hexdigest()
    shares, routes = tables["demand_shares"], tables["routes"]
    if not {"year", "province", "share"} <= set(shares):
        raise ValueError("Provincial cement demand requires year, province and share")
    expected = {(y, p) for y in years for p in MAINLAND}
    if (len(shares) != len(expected) or set(zip(shares.year, shares.province)) != expected
            or not np.isfinite(shares.share).all() or (shares.share < 0).any()
            or not np.allclose(shares.groupby("year").share.sum(), 1, atol=1e-9, rtol=0)):
        raise ValueError("Expected normalized cement use shares for all 31 provinces in each model year")
    physical_columns = ["distance_km", "road_km", "water_km", "road_cny_per_t_km",
                        "water_cny_per_t_km", "terminal_cny_per_t", "ferry_cny_per_t",
                        "unit_cost_cny_per_physical_t"]
    required = {"origin", "destination", "route_id", "mode", "cargo", *physical_columns}
    if not required <= set(routes):
        raise ValueError(f"Missing provincial cement transport columns: {sorted(required - set(routes))}")
    if (routes[list(required)].isna().any().any()
            or routes.duplicated(["origin", "destination", "route_id"]).any()
            or (routes.origin == routes.destination).any()
            or not (set(routes.origin) | set(routes.destination)) <= MAINLAND
            or not set(routes["mode"]) <= {"road", "water", "road_ferry"}
            or not set(routes.cargo) <= {"clinker", "cement"}):
        raise ValueError("Invalid or duplicate provincial cement route")
    numbers = routes[physical_columns].to_numpy(dtype=float)
    if (not np.isfinite(numbers).all() or (numbers < 0).any() or (routes.distance_km <= 0).any()
            or (routes.unit_cost_cny_per_physical_t <= 0).any()):
        raise ValueError("Invalid route leg or unit cost per physical tonne")
    tariff = (routes.road_km * routes.road_cny_per_t_km + routes.water_km * routes.water_cny_per_t_km
              + routes.terminal_cny_per_t + routes.ferry_cny_per_t)
    max_tariff_error = float((tariff - routes.unit_cost_cny_per_physical_t).abs().max())
    if (max_tariff_error > 1e-6
            or not np.allclose(routes.road_km + routes.water_km, routes.distance_km, rtol=0, atol=1e-5)):
        raise ValueError("Provincial route distances or physical tariffs do not match their recorded legs")
    # Imports may serve provinces with no kilns, including Shanghai.
    for origin in MAINLAND:
        reached = {origin}
        while True:
            connected = reached | set(routes.loc[routes.origin.isin(reached), "destination"])
            if reached == connected:
                break
            reached = connected
        if reached != MAINLAND:
            raise ValueError(f"Market graph from {origin} cannot reach {sorted(MAINLAND - reached)}")
    metadata = {"mode": MODE, "files_sha256": digests,
                "market_sha256": fingerprint((MODE, digests)),
                "max_tariff_error_cny_per_physical_t": max_tariff_error,
                "province_count": len(MAINLAND), "service_count": len(routes), "preflight": "PASS"}
    return tables, metadata
