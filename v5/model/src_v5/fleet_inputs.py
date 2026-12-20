"""Locate the active revision and the biomass map used to compile a fleet."""
import json
from math import isfinite
from pathlib import Path


WORKING_FLEET_NAME = "20261204_w5_match50"
LOCAL50_FLEET_NAME = "20261204_w5_local50"
CELL_MATCH = "cell_match_v1"
ALTERNATE_FLEET_NAME = WORKING_FLEET_NAME + "_exclude_1606"
LOCAL75_FLEET_NAME = "20261204_w5_local75"
# Robustness arm (2026-12-09): same cells and arcs as the working fleet, with the RDF
# within-province weights rebuilt from the 2020 waste-heat raster minus 2020 facility
# incineration claimed within 50 km. Only the 50/50 geometry is recompiled.
WASTEGRID_FLEET_NAME = WORKING_FLEET_NAME + "_wastegrid"
LOCAL_GEOMETRIES = {
    WORKING_FLEET_NAME: "grid5km_50_50",
    LOCAL50_FLEET_NAME: "grid5km_50_50",
    LOCAL75_FLEET_NAME: "grid5km_75_50",
    WASTEGRID_FLEET_NAME: "grid5km_50_50",
}
DELIVERED_FLEETS = {WORKING_FLEET_NAME, ALTERNATE_FLEET_NAME,
                    LOCAL50_FLEET_NAME, LOCAL50_FLEET_NAME + "_exclude_1606",
                    LOCAL75_FLEET_NAME, LOCAL75_FLEET_NAME + "_exclude_1606",
                    WASTEGRID_FLEET_NAME, WASTEGRID_FLEET_NAME + "_exclude_1606",
                    "20261203_w5_spatial", "20261203_w5_spatial_exclude_1606",
                    "20261201_w5_delivered", "20261201_w5_delivered_exclude_1606"}
DELIVERY_MARKER = "af_delivery_settings.json"
BIOMASS_MARKER = "af_biomass_raster.txt"
W5_BIOMASS_RASTER = "bioenergy_s5_AF_min.tif"
W1_BIOMASS_RASTER = "bioenergy_s1_AFE_max.tif"


def biomass_raster(fleet, raw_dir):
    """Pre-W5 input revisions used the maximum-potential map."""
    name = W1_BIOMASS_RASTER
    if fleet is not None:
        marker = Path(fleet) / BIOMASS_MARKER
        if marker.is_file():
            name = marker.read_text().strip()
            if name not in (W1_BIOMASS_RASTER, W5_BIOMASS_RASTER):
                raise ValueError(f"Unrecognized biomass map in {marker}: {name}")
        if marker.parent.name in DELIVERED_FLEETS and name != W5_BIOMASS_RASTER:
            raise ValueError(f"W5 inputs require {W5_BIOMASS_RASTER} in {marker}")
    return Path(raw_dir) / "biomass" / name

def delivery_settings(fleet):
    """Load the versioned delivered-price and split-carbon treatment."""
    if fleet is None:
        return None
    root = Path(fleet)
    path = root / DELIVERY_MARKER
    if not path.exists() and root.name not in DELIVERED_FLEETS:
        return None
    values = json.loads(path.read_text())
    price_keys = ("bio_price_ratio", "rdf_price_ratio")
    expected_graph = LOCAL_GEOMETRIES.get(root.name.removesuffix("_exclude_1606"))
    matching = values.get("allocation_policy") == CELL_MATCH
    if root.name in (WORKING_FLEET_NAME, ALTERNATE_FLEET_NAME) and not matching:
        raise ValueError(f"Expected cell matching geometry in {path}")
    if "allocation_policy" in values and not matching:
        raise ValueError(f"Unknown fuel allocation policy in {path}")
    if matching and (values.get("future_geometry") != "grid5km_50_50"
                     or any(k in values for k in ("release_first_period_fraction",
                                                 "release_site_exception", "own_distance_bands"))):
        raise ValueError(f"Cell matching cannot use legacy release settings in {path}")
    if (expected_graph
            or "source_basis" in values or any(k in values for k in price_keys)):
        if values.get("source_basis") != "province_all":
            raise ValueError(f"Missing full-province source accounting in {path}")
        for key in price_keys:
            if type(values.get(key)) not in (float, int) or not 0 < values[key] < float("inf"):
                raise ValueError(f"Invalid {key} in {path}")
    for key in ("beta_bio", "beta_rdf", "phi_bio", "phi_rdf", "bio_rate",
                "rdf_rate", "bio_lhv", "rdf_lhv", "bio_access_factor"):
        if not isinstance(values.get(key), (float, int)) or not isfinite(values[key]) or values[key] < 0:
            raise ValueError(f"Invalid {key} in {path}")
    if (max(values["beta_bio"], values["beta_rdf"], values["bio_access_factor"]) > 1
            or min(values["bio_lhv"], values["rdf_lhv"], values["bio_access_factor"]) <= 0):
        raise ValueError(f"Out-of-range fuel input in {path}")
    if expected_graph or "mixed_capture_intervals" in values:
        n = values.get("mixed_capture_intervals")
        if type(n) is not int or not 1 <= n <= 255 or type(values.get("biomass_dsa_credit")) is not bool:
            raise ValueError(f"Missing or invalid mixed capture accounting in {path}")
        checks = ["ccs_reconnect_fraction"]
        if not matching:
            checks.append("release_first_period_fraction")
        for key in checks:
            if type(values.get(key)) not in (float, int) or not 0 <= values[key] <= 1:
                raise ValueError(f"Invalid {key} in {path}")
        if not matching and (type(values.get("own_distance_bands")) is not int or values["own_distance_bands"] not in (1, 2)):
            raise ValueError(f"Invalid own_distance_bands in {path}")
    if expected_graph or "future_geometry" in values:
        graph = values.get("future_geometry")
        if graph not in LOCAL_GEOMETRIES.values() or (expected_graph and graph != expected_graph):
            raise ValueError(f"Unexpected future fuel geometry {graph!r} in {path}")
        if not matching and values.get("release_site_exception") is not False:
            raise ValueError(f"Local fuel geometry requires uniform release in {path}")
    return values


def future_geometry(fleet):
    return (delivery_settings(fleet) or {}).get("future_geometry", "grid5km_150_50")
