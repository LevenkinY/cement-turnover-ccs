"""Exact projection of uncapacitated kiln-to-market flows onto identical route profiles."""


class ClinkerDeliveries:
    def __init__(self, by_plant, province, distance, cost):
        self.members = {}
        self.origin = {}
        self.arcs = []
        profiles = {}
        for i in sorted(by_plant):
            markets = sorted(by_plant[i])
            profile = (province[i], tuple((j, distance[i, j], cost[i, j]) for j in markets))
            group = profiles.setdefault(profile, i)
            if group not in self.members:
                self.members[group] = []
                self.arcs.extend((group, j) for j in markets)
            self.origin[i] = group
            self.members[group].append(i)
        self.suppliers = {}
        for group, market in self.arcs:
            self.suppliers.setdefault(market, []).append(group)

    def project_start(self, start, periods, *, complete=False):
        """Read historical full route starts. Keep a pooled hint only if all members are known."""
        if not any(name.startswith("f_dem(") for name in start):
            return start
        if any(name.startswith("f_dem_group(") for name in start):
            raise ValueError("Mixed pooled and kiln-level delivery starts")
        if complete:
            expected = sum(len(self.members[g]) for g, _ in self.arcs) * len(periods)
            if sum(n.startswith("f_dem(") for n in start) != expected:
                raise ValueError("Historical start has a different kiln-to-market network")
        projected = {name: val for name, val in start.items() if not name.startswith("f_dem(")}
        for group, j in self.arcs:
            market_label = str(j).replace("-", "_")  # Pyomo MPS regional external-market identifiers
            for t in periods:
                target = f"f_dem_group({group}_{market_label}_{t})"
                names = [f"f_dem({i}_{market_label}_{t})" for i in self.members[group]]
                if all(n in start for n in names):
                    projected[target] = sum(float(start[n]) for n in names)
                elif complete:
                    raise ValueError(f"Historical start lacks kiln shipments for {target}")
        return projected
