"""Rank only injectable saline aquifers. Distances and costs use km and CNY/tCO2."""
import numpy as np


def injectable_costs(storage, cfg):
    sea = storage["is_offshore"].to_numpy(bool) if "is_offshore" in storage else np.zeros(len(storage), bool)
    ids = storage.storage_idx.to_numpy()
    p, offshore = cfg.CCS_PARAMS, cfg.OFFSHORE_PARAMS
    transport = (p["pipeline_investment"] + p["pipeline_om"]) * np.where(
        sea, offshore["pipeline_cost_factor"], 1.)
    storage_cost = p["dsa_cost"] * np.where(sea, offshore["storage_cost_factor"], 1.)
    eligible = (storage.dsa_capacity.to_numpy() > 0) & (storage.dsa_rate.to_numpy() > 0)

    def cheapest(distance, maximum, count):
        j = np.flatnonzero(eligible & (distance <= maximum))
        unit = distance[j] * transport[j] + storage_cost[j]
        return j[np.lexsort((ids[j], unit))[:count]]

    return cheapest
