"""Build provincial end-use weights for the paper's cement-equivalent market.

The low-demand forecasts supply only the 2030 and 2060 *regional fractions*.
The model retains its own national cement demand in Mt of finished cement.
"""

import argparse
import csv
import hashlib
import math
from pathlib import Path

from openpyxl import load_workbook


MARKET_DIR = Path(__file__).resolve().parents[2] / "data" / "provincial_cement_market"
LI_FILE = "Fig. 1 Provincial cement demand.xlsx"
PMSFD_FILE = "provincial_material_inflows_1978-2023.xlsx"
SHA256 = {
    LI_FILE: "0de80f8594b155a4184525e0ba49f7302099ec3c6a8a30cbc2204630cddef947",
    PMSFD_FILE: "57f9bd62dea46aef0cd3a7869a0bd35f758267611d1abeb36c6c9d4b77a4edee",
}
BTH = "Beijing-Tianjin-Hebei"
BTH_NAMES = {"Beijing": "北京", "Tianjin": "天津", "Hebei": "河北"}
# Preserve the original workbook's "Inner Mongoria" and "Shannxi" labels.
REGIONS = {
    "Anhui": "安徽", "Chongqing": "重庆", "Fujian": "福建", "Gansu": "甘肃",
    "Guangdong": "广东", "Guangxi": "广西", "Guizhou": "贵州", "Hainan": "海南",
    "Heilongjiang": "黑龙江", "Henan": "河南", "Hubei": "湖北", "Hunan": "湖南",
    "Inner Mongoria": "内蒙古", "Jiangsu": "江苏", "Jiangxi": "江西", "Jilin": "吉林",
    "Liaoning": "辽宁", "Ningxia": "宁夏", "Qinghai": "青海", "Shandong": "山东",
    "Shanghai": "上海", "Shanxi": "山西", "Shannxi": "陕西", "Sichuan": "四川",
    "Tibet": "西藏", "Xinjiang": "新疆", "Yunnan": "云南", "Zhejiang": "浙江",
}
HISTORICAL_YEARS = set(range(2019, 2024))


def bth_fractions(path: Path) -> dict[str, float]:
    """Pool terminal-use cement inflows (tonnes) before computing fractions."""
    w = load_workbook(path, read_only=True, data_only=True)
    pooled = {}
    try:
        for source, name in BTH_NAMES.items():
            rows = iter(w[f"Inf_{source}"].values)
            title, sectors, headers = next(rows), next(rows), next(rows)
            if "(tonnes)" not in title[0]:
                raise ValueError(f"Expected tonnes in {source}")
            cement_columns = [idx for idx, material in enumerate(headers) if material == "Cement"]
            if (len(cement_columns) != 2 or sectors[1] != "Buildings"
                    or sectors[cement_columns[1]] != "Infrastructure"):
                raise ValueError(f"Unexpected material inflow layout in {source}")
            annual = {}
            for row in rows:
                year = row[0]
                if year not in HISTORICAL_YEARS:
                    continue
                values = [row[idx] for idx in cement_columns]
                if year in annual or any(not isinstance(v, (float, int)) or
                                         not math.isfinite(v) or v < 0 for v in values):
                    raise ValueError(f"Invalid annual inflow in {source}, {year}")
                annual[year] = sum(values)
            if set(annual) != HISTORICAL_YEARS:
                raise ValueError(f"Incomplete history for {source}")
            pooled[name] = math.fsum(annual.values())
    finally:
        w.close()
    total = math.fsum(pooled.values())
    if any(x <= 0 for x in pooled.values()):
        raise ValueError("Every province in the pooled BTH history must have positive inflow")
    return {name: value / total for name, value in pooled.items()}


def low_demand_shares(path: Path, bth: dict[str, float]) -> dict[int, dict[str, float]]:
    w = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(w["Sheet1"].values)
    finally:
        w.close()
    weights = {}
    for year, start in ((2030, 0), (2060, 6)):
        col = start + 2
        if (rows[3][start] != year or rows[5][col] != "Low cement demand scenario"
                or "1000 ton" not in rows[1][0]):
            raise ValueError("Li demand workbook labels or units differ from the enrolled release")
        regional = {}
        for row in rows[6:]:
            region = row[start]
            if region is None:
                continue
            value = row[col]
            if region in regional or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"Invalid regional demand for {region}, {year}")
            regional[region] = value
        if set(regional) != set(REGIONS) | {BTH, "China"}:
            raise ValueError(f"Unexpected region set for {year}")
        national = regional.pop("China")
        if not math.isclose(math.fsum(regional.values()), national, rel_tol=1e-10):
            raise ValueError(f"Source regional totals do not close for {year}")
        weights[year] = {cn: regional[en] / national for en, cn in REGIONS.items()}
        weights[year].update({cn: share * regional[BTH] / national for cn, share in bth.items()})
    return weights


def build(source_dir: Path, output: Path) -> None:
    for name, expected in SHA256.items():
        if hashlib.sha256((source_dir / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Source fingerprint mismatch: {name}")
    bth = bth_fractions(source_dir / PMSFD_FILE)
    anchors = low_demand_shares(source_dir / LI_FILE, bth)
    rows = []
    for year in range(2025, 2061, 5):
        alpha = max(0, year - 2030) / 30
        method = ("2030_backcast_calibration" if year == 2025 else
                  "published_low_share" if year in anchors else "linear_share_interpolation")
        shares = {p: (1 - alpha) * start + alpha * anchors[2060][p]
                  for p, start in anchors[2030].items()}
        if len(shares) != 31 or min(shares.values()) <= 0 or not math.isclose(
                math.fsum(shares.values()), 1.0, rel_tol=0, abs_tol=1e-10):
            raise ValueError(f"Provincial shares do not close for {year}")
        rows.extend((p, year, format(shares[p], ".16g"), method,
                     "pmsfd_2019_2023_pooled" if p in bth else "published_region")
                    for p in sorted(shares))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("province", "year", "share", "year_basis", "region_basis"))
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=MARKET_DIR / "sources")
    parser.add_argument("--output", type=Path, default=MARKET_DIR / "demand_shares.csv")
    args = parser.parse_args()
    build(args.source_dir, args.output)
