"""Build the paper market's directed tariffs from frozen public routing inputs.

Costs in this file are per *physical* tonne. The builder converts a clinker
service to CNY per tonne of cement equivalent with the scenario's annual ratio.
"""
import argparse
import csv
import json
from math import isfinite
from pathlib import Path

MARKET = Path(__file__).resolve().parents[2] / "data" / "provincial_cement_market"
ROAD_RATE = 0.40  # working real CNY per physical tonne per road kilometre


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def build_routes(source):
    points = records(source / "routing_points.csv")
    idx = {point["point"]: i for i, point in enumerate(points)}
    response = json.loads((source / "osrm_road_table.json").read_text())
    distances = response["distances"]
    if response["code"] != "Ok" or len(idx) != len(points) or len(distances) != len(points):
        raise ValueError("Invalid OSRM reference matrix or duplicate reference point")
    for i, point in enumerate(points):
        if len(distances[i]) != len(points):
            raise ValueError("Invalid OSRM column count")
        for waypoints in ("sources", "destinations"):
            lon, lat = response[waypoints][i]["location"]
            if max(abs(lon-float(point["longitude"])), abs(lat-float(point["latitude"]))) > 0.025:
                raise ValueError(f"OSRM reference point order/location mismatch at {point['point']}")

    def road_km(a, b):
        metres = distances[idx[a]][idx[b]]
        if metres is None or not isfinite(metres) or metres <= 0:
            raise ValueError(f"No valid reference road distance for {a} to {b}")
        return metres / 1000

    def tariff(route_id, a, b, mode, cargo, road, water=0., water_rate=0.,
               terminal=0., ferry=0.):
        return dict(route_id=route_id, origin=a, destination=b, mode=mode, cargo=cargo,
                    distance_km=round(road+water, 6), road_km=round(road, 6),
                    water_km=water, road_cny_per_t_km=ROAD_RATE,
                    water_cny_per_t_km=water_rate, terminal_cny_per_t=terminal,
                    ferry_cny_per_t=ferry,
                    unit_cost_cny_per_physical_t=round(road*ROAD_RATE + water*water_rate
                                                      + terminal + ferry, 8))

    routes = []
    for pair in records(source / "wang_adjacent_pairs.csv"):
        a, b = pair["province_a"], pair["province_b"]
        if "海南" in (a, b):  # Island service includes an explicit ferry; no land arc.
            continue
        for p, r in [(a, b), (b, a)]:
            routes.append(tariff(f"road_{idx[p]+1:02}_{idx[r]+1:02}", p, r,
                                 "road", "cement", road_km(p, r)))
    for service in records(source / "water_services.csv"):
        origin, dest = service["origin"], service["destination"]
        road = road_km(origin, service["load_access"]) + road_km(service["unload_access"], dest)
        routes.append(tariff(service["route_id"], origin, dest, service["mode"], service["cargo"],
                             road, float(service["water_km"]), float(service["water_cny_per_t_km"]),
                             float(service["two_terminal_cny_per_t"]), float(service["ferry_cny_per_t"])))
    return routes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=MARKET / "routes.csv")
    args = parser.parse_args()
    rows = build_routes(MARKET / "sources")
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
