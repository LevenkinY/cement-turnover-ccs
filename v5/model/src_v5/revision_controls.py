"""Reviewed paper controls applied to a fresh data load before spatial treatments."""
from math import isclose, isfinite
from src_v5.fleet_inputs import CELL_MATCH

CHOICES = {
    "coal_case": ("constant", "rising"),
    "biomass_case": ("dynamic", "static", "competition"),
    "rdf_case": ("baseline", "competition"),
    "capture_utility_case": ("direct", "clean_electric", "clean_gas", "historic_gas"),
    "sink_graph": ("expanded", "original"),
    "mixed_intervals": (15, 30),
}
FLAGS = ("af_parity", "no_af_inheritance", "ts_learning")


def add_review_arguments(parser):
    group = parser.add_argument_group("RCR matched fleet, 2026-12-12")
    for key, values in CHOICES.items():
        group.add_argument("--rcr-" + key.replace("_", "-"), type=type(values[0]),
                           choices=values, help=f"Paper default {values[0]}")
    for key in FLAGS:
        group.add_argument("--rcr-" + key.replace("_", "-"), action="store_true", default=None)


def review_from_args(args):
    return {k: getattr(args, "rcr_" + k) for k in (*CHOICES, *FLAGS)
            if getattr(args, "rcr_" + k) is not None}


def apply_review_controls(data, config, review_settings=None):
    """Return the same data object. Mutate neither original files nor module defaults."""
    settings = dict(review_settings or {})
    if "review_settings" in data:
        raise ValueError("Apply reviewed controls only once on freshly loaded inputs")
    if not (getattr(config, "REVIEWED_CELL_FLEET", False) and data.get("af_release_policy") == CELL_MATCH):
        if settings:
            raise ValueError("Reviewed controls require the 20261204 matched fleet")
        return data
    if set(settings).difference(CHOICES, FLAGS):
        raise ValueError("Unknown review settings")
    for k, choices in CHOICES.items():
        if settings.setdefault(k, choices[0]) not in choices:
            raise ValueError(f"Invalid {k}")
    for k in FLAGS:
        if type(settings.setdefault(k, False)) is not bool:
            raise ValueError(f"Expected boolean {k}")
    data["review_settings"] = settings
    config.COAL_PRICE_SCHEDULE = dict(config.COAL_PRICE_CASES[settings["coal_case"]])
    config.AF_FUEL_PRICE = config.COAL_PRICE_SCHEDULE
    data["inherit_af_design"] = not settings["no_af_inheritance"]
    data["transport_storage_learning"] = settings["ts_learning"]
    data["capture_utility_case"] = settings["capture_utility_case"]
    delivery = dict(data["af_delivery_settings"], mixed_capture_intervals=settings["mixed_intervals"])
    if settings["af_parity"]:
        delivery.update(bio_price_ratio=1., rdf_price_ratio=1.)
    data["af_delivery_settings"] = delivery
    if settings["sink_graph"] == "original":
        from src_v5.data_loader_v5 import build_plant_storage_assignment
        data["plant_storage"] = build_plant_storage_assignment(
            data["plants"], data["storage"], config.TRANSPORT_MAX_KM, config.NEAREST_SINKS_PER_PLANT)
    data["sink_graph"] = settings["sink_graph"]
    # Modify only future potentials. Preserve calibrated 2025 quantities, equipment
    # and prices as well as maturity, spatial weights and the original RDF vintage.
    if settings["biomass_case"] == "dynamic" and settings["rdf_case"] == "baseline":
        return data
    for key, row in data["province_af_pool_channel"].items():
        if key[1] <= 2025:
            continue
        g = float(row["bio_growth"])
        if not isfinite(g) or g <= 0:
            raise ValueError(f"Invalid biomass growth at {key}")
        factors = {"bio": {"static": 1. / g, "competition": .5, "dynamic": 1.}[settings["biomass_case"]],
                   "wst": .5 if settings["rdf_case"] == "competition" else 1.}
        for fuel, factor in factors.items():
            pool = data["af_alloc_" + fuel]
            if not isclose(pool.get(key, 0.), row[fuel], abs_tol=1e-8, rel_tol=1e-10):
                raise ValueError(f"Pre-treatment allocation and resource pool disagree for {key}, {fuel}")
            row[fuel] *= factor
            if key in pool:
                pool[key] = row[fuel]
        if settings["biomass_case"] == "static":
            row["bio_growth"] = 1.
        data["province_af_pool_ktce"][key] = row["bio"] + row["wst"]
    return data
