"""Road freight from the AF supply proxy to the kiln, net of reference delivery."""
from collections import defaultdict
from contextlib import contextmanager
import json
from math import fsum, isclose, isfinite
from pathlib import Path

from pyomo.environ import Constraint, ConstraintList, Expression, NonNegativeReals, Var, inequality, quicksum, value

from src_v5.provenance import sha256
from src_v5.fleet_inputs import CELL_MATCH

FUELS = ("bio", "wst")


def clinker_intensities(builder, targets):
    """S4-N. Internal cement flows cancel under a single annual clinker ratio."""
    market = builder.provincial_market
    if market is None or builder.data.get("_af_plant_access_mode") != "national":
        raise ValueError("S4-N needs national pooling and provincial cement balances")
    result = {}
    for t in builder.T[1:]:
        year = builder.years[t]
        ratio = builder.clinker_ratio_path[year]
        cement = fsum(market.demand[p, t] for p in market.names)
        if (not 0 < ratio <= 1 or not isfinite(cement) or cement <= 0
                or not isclose(cement, 1000 * builder.demand_path[year], rel_tol=1e-10)):
            raise ValueError(f"Invalid S4-N clinker denominator in {year}")
        for fuel in FUELS:
            amount = targets[year][fuel]
            if not isfinite(amount) or amount < 0:
                raise ValueError(f"Invalid S4-N {fuel} quantity in {year}")
            result[fuel, t] = amount / (cement * ratio)
    return result


def install_clinker_match(builder, targets):
    """Two linear equations per future kiln-year imply both national targets."""
    m = builder.model
    a = clinker_intensities(builder, targets)
    future = builder.T[1:]
    m.af_match_bio = Constraint(builder.I, future, rule=lambda mm, i, t:
        mm.af_bio[i, t] == a["bio", t] * builder.cap[i] * mm.u[i, t])
    m.af_match_rdf = Constraint(builder.I, future, rule=lambda mm, i, t:
        mm.af_supply[i, t] - mm.af_bio[i, t] == a["wst", t] * builder.cap[i] * mm.u[i, t])


def register_geometry(data, group_file):
    group_file = Path(group_file)
    if (group_file.parent / "af_delivery_settings.json").is_file():
        path = group_file.with_name(group_file.name.replace("af_release_groups_", "af_freight_"))
        data["af_freight_file"] = path.name
        data["af_freight_sha256"] = sha256(path)


def _distance(value):
    value = float(value)
    if not isfinite(value) or value < 0:
        raise ValueError("AF road distance must be finite and nonnegative")
    return value


class FuelFreight:
    band_km = None
    match_cells = False

    def __init__(self, builder):
        data = builder.data
        settings = data["af_delivery_settings"]
        path = Path(builder.config.FLEET_REVISION_DIR) / data["af_freight_file"]
        if sha256(path) != data["af_freight_sha256"]:
            raise ValueError("AF freight geometry changed after loading")
        geometry = json.loads(path.read_text())
        if geometry.get("source_basis") != settings.get("source_basis"):
            raise ValueError("AF freight and resource rights use different source denominators")
        if geometry["release_group_sha256"] != data["af_release_group_sha256"]:
            raise ValueError("AF freight and resource rights correspond to different geometries")
        self.reference = {f: _distance(geometry["reference_km"][f]) for f in FUELS}
        # The 2025 annual anchor stays local. Changing the future graph must
        # not implicitly shift the source price in a spatial sensitivity.
        self.match_cells = data.get("af_release_policy") == CELL_MATCH
        future = (builder.config.AF_REFERENCE_ROAD_KM_FUTURE if self.match_cells
                  else geometry.get("reference_km_future"))
        if future is None:
            self.reference_future = dict(self.reference)
            self.future_reference_source = "reference_km (legacy fallback)"
        else:
            if set(future) != set(FUELS):
                raise ValueError("reference_km_future must cover both fuels")
            self.reference_future = {f: _distance(future[f]) for f in FUELS}
            self.future_reference_source = ("AF_REFERENCE_ROAD_KM_FUTURE" if self.match_cells
                                            else "reference_km_future")
        self.rate = {f: float(settings[k + "_rate"]) for f, k in zip(FUELS, ("bio", "rdf"))}
        self.mass = {f: 29.3076 / float(settings[k + "_lhv"]) for f, k in zip(FUELS, ("bio", "rdf"))}
        if any(not isfinite(x) or x <= 0 for x in (*self.rate.values(), *self.mass.values())):
            raise ValueError("Invalid AF freight tariff or heating value")
        self.own_km = self._map(geometry["own_km"])
        self.annual_km = self._map(geometry["annual_km"])
        self.raw_groups = geometry["group_km"]
        self.arcs = defaultdict(list)
        self.match = data.get("af_s1_match")
        self.neutral = data.get("_af_plant_access_mode") in {
            "national", "strict", "nominal_heat", "plant_only",
            "capacity_share_within_province_and_equalised_province_allocation",
        }
        bands = settings.get("own_distance_bands", 1)
        if bands not in (1, 2):
            raise ValueError("Unsupported number of AF own-source distance bands")
        if bands == 2 and not self.neutral:
            if geometry.get("own_band_basis") != "province_5km_cells_equal_entitlement_halves":
                raise ValueError("Missing 5 km equal-entitlement AF distance bands")
            self.band_km = {}
            for f in FUELS:
                pairs = geometry["own_band_km"][f]
                self.band_km[f] = {}
                for i, mean in self.own_km[f].items():
                    near, far = map(_distance, pairs[str(i)])
                    if near > far or not isclose((near + far) / 2, mean, rel_tol=1e-10, abs_tol=1e-9):
                        raise ValueError(f"AF own distance bands disagree with full-use mean for {i}/{f}")
                    self.band_km[f][i] = (near, far)
        self.metadata = dict(reference_road_km=self.reference,
                             reference_road_km_future=self.reference_future,
                             future_reference_source=self.future_reference_source,
                             rate_CNY_per_t_km=self.rate,
                             tonnes_per_tce=self.mass, geometry_sha256=data["af_freight_sha256"],
                             future_distance="national_reference" if self.neutral else "source_weighted_pooled_road_km",
                             reference_price="2025 coal parity at the annual reference haul, future ratios at reference_road_km_future",
                             future_price_ratio={"bio": settings.get("bio_price_ratio", 1.),
                                                 "wst": settings.get("rdf_price_ratio", 1.)},
                             road_factor=geometry["road_factor"])
        if self.match_cells:
            shared = "national_shared" if "af_national_pool" in data else "provincial_shared"
            self.metadata.update(allocation=shared if self.neutral else CELL_MATCH,
                                 cells_sha256=data["af_cells_sha256"])
            if not self.neutral:
                self.metadata["future_distance"] = "cell_to_kiln"
        if self.band_km:
            self.metadata.update(future_distance="own_5km_halves_and_source_weighted_transfer_road_km",
                                 own_distance_bands=2, own_band_basis=geometry["own_band_basis"])
        self.metadata["future_physical_haul"] = not self.neutral
        self.metadata["future_pricing"] = "reference" if self.neutral else "physical_haul"
        if self.match:
            self.metadata.update(future_pricing="S1_national_mean_by_year_and_fuel", match=self.match)
            if self.neutral:
                self.metadata["future_distance"] = self.metadata["future_pricing"]
            else:
                self.metadata["physical_haul_note"] = (
                    "Feasible dispatch only. Uniform charges leave the physical haul non-unique."
                )

    @staticmethod
    def _map(mapping):
        return {fuel: {int(i): _distance(v) for i, v in mapping[fuel].items()} for fuel in FUELS}

    def pooled_distances(self, channel, groups, raw_to_core):
        """Pool each receiving kiln's distance using the constituent source supply masses."""
        distances = self.raw_groups[channel]
        weights = defaultdict(float)
        sums = defaultdict(lambda: defaultdict(float))
        for (members, supply), kms in zip(groups, distances, strict=True):
            group = frozenset(members)
            core = raw_to_core[group]
            if len(core) <= 1:
                continue
            weights[core] += supply
            for i, km in zip(members, kms, strict=True):
                if i in core:
                    sums[core][i] += supply * _distance(km)
        return {g: {i: total / weights[g] for i, total in by_id.items()}
                for g, by_id in sums.items() if weights[g] > 0}

    def distances(self, fuel, t):
        return self.annual_km[fuel] if t == 0 else self.own_km[fuel]

    def reference_at(self, fuel, t):
        """Reference haul by period: 2025 keeps the annual calibration anchor."""
        return self.reference[fuel] if t == 0 else self.reference_future[fuel]

    def uniform_distance(self, fuel, t):
        if self.match:
            return self.match["mean_road_km"][self.years[t]][fuel]
        return self.reference_at(fuel, t)

    def _install_bands(self, builder):
        """One continuous far quantity per positive right. Near = burn - receipts - far."""
        m = builder.model
        self.half_right = {f: {} for f in FUELS}
        if not self.band_km:
            return
        # Rebuild references when a path commitment replaces the transfer graph.
        if hasattr(m, "af_own_band_balance"):
            m.del_component(m.af_own_band_balance)
            for f in FUELS:
                m.del_component(getattr(m, "af_own_far_" + f))
        m.af_own_band_balance = ConstraintList()
        channels = getattr(builder, "_af_release_channels", {})
        for f, caps in (("bio", m.af_bio_access), ("wst", m.af_waste_access)):
            limits = self.half_right[f]
            for i in builder.I:
                near, far = self.band_km[f][i]
                if far - near <= 1e-9:
                    continue
                for t in builder.T[1:]:
                    # Release replaces the access row but preserves its original constant RHS.
                    half = float(value(caps[i, t].upper)) / 2
                    if half > 0 and not (m.y[i,t].fixed and not m.y[i,t].value):
                        limits[i,t] = half
            far_flow = Var(list(limits), within=NonNegativeReals,
                           bounds=lambda m, i, t: (0., limits[i,t]))
            m.add_component("af_own_far_" + f, far_flow)
            receipts = defaultdict(list)
            for (p, fuel, t), arcs in self.arcs.items():
                if fuel == f:
                    for edge, i, km in arcs:
                        receipts[i,t].append(m.af_transfer[edge,t])
            for (i, t), half in limits.items():
                bio = m.af_bio[i,t]
                burn = bio if f == "bio" else m.af_supply[i,t] - bio
                near_flow = burn - quicksum(receipts[i,t]) - far_flow[i,t]
                row = m.af_own_band_balance.add(inequality(0., near_flow, half))
                channel = channels.get((builder.province_map[i], f))
                if channel is not None:
                    channel.rows.append(row)

    def term(self, province, ids, fuel, t, read):
        """Sum billed and reference freight, kCNY/year. Each unit burned is charged once."""
        rate = self.rate[fuel] * self.mass[fuel]
        reference = self.reference_at(fuel, t)
        if t and self.match_cells and not self.neutral:
            burn = quicksum(read("af_bio", i, t) if fuel == "bio" else
                            read("af_supply", i, t) - read("af_bio", i, t) for i in ids)
            # In the bridge, physical tonne-km are still constrained and
            # audited, but the tariff is independent of the assigned route.
            haul = (burn * self.uniform_distance(fuel, t) if self.match
                    else read("af_haul", self.haul_index[province, fuel, t]))
            return haul * rate, burn * reference * rate
        own = self.distances(fuel, t)
        sums = []
        limits = self.half_right[fuel]
        def own_cost_km(i):
            return self.band_km[fuel][i][0] if (i,t) in limits else own[i]
        for i in ids:
            bio = read("af_bio", i, t)
            burn = bio if fuel == "bio" else read("af_supply", i, t) - bio
            distance = self.uniform_distance(fuel, t) if self.neutral and t else own_cost_km(i)
            sums.append((burn, distance, i))
        # All burned fuel first carries the receiving kiln's own-supply tariff.
        # Every received tonne replaces that tariff with its source group's rate.
        physical = quicksum(burn * km for burn, km, i in sums)
        physical += quicksum(read("af_transfer", edge, t) * (km - own_cost_km(i))
                             for edge, i, km in self.arcs.get((province, fuel, t), ()))
        physical += quicksum(read("af_own_far_" + fuel, i, t) * (self.band_km[fuel][i][1] - km)
                             for burn, km, i in sums if (i,t) in limits)
        base = quicksum(burn for burn, km, i in sums) * reference
        return physical * rate, base * rate

    def install(self, builder):
        m = builder.model
        self.haul_index = getattr(m, "haul_index", {})
        self.years = builder.years
        self._install_bands(builder)
        if getattr(builder, "data", {}).get("_af_plant_access_mode") == "bridge" and not self.match:
            raise ValueError("The bridge requires an S1 uniform price reference")
        if self.match and not hasattr(m, "af_match_bio"):
            mode = self.match.get("mode", "cumulative")
            future = builder.T[1:]
            if mode == "annual":
                targets = self.match["annual_target_ktce"]
                m.af_match_bio = Constraint(future, rule=lambda mm, t:
                    quicksum(mm.af_bio[i,t] for i in builder.I) == targets[self.years[t]]["bio"])
                m.af_match_rdf = Constraint(future, rule=lambda mm, t:
                    quicksum(mm.af_supply[i,t] - mm.af_bio[i,t] for i in builder.I)
                    == targets[self.years[t]]["wst"])
            elif mode == "per_clinker":
                install_clinker_match(builder, self.match["annual_target_ktce"])
            elif mode == "cumulative":
                targets = self.match["target_ktce"]
                bio = quicksum(builder.period_weight[self.years[t]] * m.af_bio[i, t]
                               for t in future for i in builder.I)
                total = quicksum(builder.period_weight[self.years[t]] * m.af_supply[i, t]
                                 for t in future for i in builder.I)
                m.af_match_bio = Constraint(expr=bio == targets["bio"])
                m.af_match_rdf = Constraint(expr=total - bio == targets["wst"])
            elif mode != "free":
                raise ValueError(f"Unknown S1 quantity matching mode: {mode}")
        self.members = {p: [i for i in builder.I if builder.province_map[i] == p] for p in builder.P}
        physical, reference = {}, {}
        read = lambda n, *idx: getattr(m, n)[idx]
        for p, ids in self.members.items():
            for f in FUELS:
                for t in builder.T:
                    physical[p,f,t], reference[p,f,t] = self.term(p, ids, f, t, read)
        if hasattr(m, "af_road_freight"):
            # A post-build path commitment may have replaced the delivery graph.
            # Preserve expression identities already referenced by the objective.
            for key, expr in physical.items():
                m.af_road_freight[key].set_value(expr)
        else:
            m.af_road_freight = Expression(list(physical), initialize=physical)
            m.af_reference_freight = Expression(list(reference), initialize=reference)

    def costs(self, builder, t, numeric=False):
        weight = builder.period_weight[builder.years[t]]
        physical, reference = {}, {}
        for fuel in FUELS:
            if numeric:
                terms = [self.term(p, ids, fuel, t, builder._solution_value)
                         for p, ids in self.members.items()]
                physical[fuel] = fsum(q[0] for q in terms) * weight
                reference[fuel] = fsum(q[1] for q in terms) * weight
            else:
                m = builder.model
                physical[fuel] = quicksum(m.af_road_freight[p,fuel,t] for p in builder.P) * weight
                reference[fuel] = quicksum(m.af_reference_freight[p,fuel,t] for p in builder.P) * weight
        return sum(physical.values()) - sum(reference.values()), {
            **{"af_freight_" + f: v for f, v in physical.items()},
            **{"af_reference_freight_" + f: v for f, v in reference.items()},
        }

    def shipment_audit(self, builder, results):
        """Reprice delivered physical tonnes and compare to the objective diagnostics."""
        report = {}
        plants = results["plants"]
        for t, year in enumerate(builder.years):
            weight = builder.period_weight[year]
            cost_row = results["cost_breakdown"][year]
            detail = cost_row["diagnostics_nominal_kCNY"]
            report[year] = {}
            coal = builder.config.COAL_PRICE_SCHEDULE[year]
            purchase_delta = 0.
            for fuel, field in (("bio", "af_bio_ktce"), ("wst", "af_waste_ktce")):
                burn = {i: plants[i][field][year] for i in builder.I}
                residual = burn.copy()
                energy_km = 0.
                for p in self.members:
                    for edge, i, km in self.arcs.get((p, fuel, t), ()):
                        incoming = builder._solution_value("af_transfer", edge, t)
                        residual[i] -= incoming
                        energy_km += incoming * km
                if min(residual.values()) < -1e-4:
                    raise ValueError(f"AF shipments exceed {fuel} burn at a kiln in {year}")
                uniform = self.neutral and t > 0
                reference = self.reference_at(fuel, t)
                near_total = far_total = 0.
                cell_haul = t and self.match_cells and not self.neutral
                if cell_haul:
                    energy_km = fsum(builder._solution_value("af_haul", self.haul_index[p, fuel, t])
                                     for p in self.members)
                else:
                    km_map = self.distances(fuel, t)
                    for i, q in residual.items():
                        half = self.half_right[fuel].get((i,t))
                        if half is None:
                            energy_km += q * (self.uniform_distance(fuel, t) if uniform else km_map[i])
                            continue
                        far = builder._solution_value("af_own_far_" + fuel, i, t)
                        near = q - far
                        if min(near, far) < -1e-4 or max(near, far) > half + 1e-4:
                            raise ValueError(f"Invalid own-source allocation for {i}/{fuel}/{year}")
                        d1, d2 = self.band_km[fuel][i]
                        energy_km += near * d1 + far * d2
                        near_total += near
                        far_total += far
                quantity = fsum(burn.values())
                mass = quantity * self.mass[fuel]
                tonne_km = None if uniform else energy_km * self.mass[fuel]
                priced_km = (mass * self.uniform_distance(fuel, t) if uniform or (self.match and t)
                             else tonne_km)
                gross = priced_km * self.rate[fuel]
                reference_bill = mass * reference * self.rate[fuel]
                if (not isclose(gross * weight, detail["af_freight_" + fuel], rel_tol=1e-9, abs_tol=1e-5)
                        or not isclose(reference_bill * weight, detail["af_reference_freight_" + fuel],
                                       rel_tol=1e-9, abs_tol=1e-5)):
                    raise ValueError(f"AF tonne-kilometre accounting fails for {fuel} in {year}")
                ratio = self.metadata["future_price_ratio"][fuel] if year > 2025 else 1.
                source_price = coal * ratio / self.mass[fuel] - reference * self.rate[fuel]
                if source_price < 0:
                    raise ValueError(f"Negative implied source price for {fuel} in {year}")
                delivered = source_price * mass + gross
                if self.match and t:
                    expected = self.match["delivered_CNY_per_tce"][year][fuel] * quantity
                    if not isclose(delivered, expected, rel_tol=1e-9, abs_tol=1e-5):
                        raise ValueError(f"Matched S4 charge failed for {fuel} in {year}")
                    if self.match.get("mode") in ("annual", "per_clinker"):
                        target = self.match["annual_target_ktce"][year][fuel]
                        if not isclose(quantity, target, rel_tol=0, abs_tol=1e-5):
                            raise ValueError(f"Matched S4 annual use failed for {fuel} in {year}")
                        if self.match["mode"] == "per_clinker":
                            a = clinker_intensities(builder, self.match["annual_target_ktce"])
                            for i, amount in burn.items():
                                q = builder.cap[i] * builder._solution_value("u", i, t)
                                if not isclose(amount, a[fuel, t] * q, rel_tol=0, abs_tol=1e-6):
                                    raise ValueError(f"S4-N allocation failed for {fuel}, kiln {i}, {year}")
                purchase_delta += delivered - gross + reference_bill - coal * quantity
                report[year][fuel] = dict(delivered_mass_kt=mass, road_kt_km=tonne_km,
                                          reference_price_CNY_per_tce=coal * ratio,
                                          source_price_CNY_per_t=source_price,
                                          delivered_purchase_kCNY=delivered,
                                          mean_road_km=tonne_km / mass if not uniform and mass > 0 else None,
                                          physical_freight_kCNY=None if uniform else tonne_km * self.rate[fuel],
                                          priced_road_kt_km=priced_km, priced_freight_kCNY=gross,
                                          reference_freight_kCNY=reference_bill,
                                          freight_delta_kCNY=gross-reference_bill)
                if self.band_km and t:
                    report[year][fuel].update(own_near_ktce=near_total, own_far_ktce=far_total,
                                              own_unsegmented_ktce=fsum(residual.values())-near_total-far_total,
                                              received_ktce=fsum(burn.values())-fsum(residual.values()))
            if not isclose(purchase_delta * weight, detail["af_fuel_delta"], rel_tol=1e-9, abs_tol=1e-4):
                raise ValueError(f"AF reference purchase accounting fails in {year}")
        if self.match and self.match.get("mode", "cumulative") == "cumulative":
            for fuel, target in self.match["target_ktce"].items():
                actual = fsum(builder.period_weight[y] * report[y][fuel]["delivered_mass_kt"]
                              / self.mass[fuel] for y in self.years[1:])
                if not isclose(actual, target, rel_tol=0, abs_tol=1e-5):
                    raise ValueError(f"Matched S4 cumulative use failed for {fuel}")
        return report


@contextmanager
def relaxed_freight(builder, channels, *, candidate=False):
    """Price a transfer-free MPS. The certified master uses a per-kiln cost lower bound."""
    restored = []
    freight = getattr(builder, "fuel_freight", None)
    try:
        if freight is not None:
            m = builder.model
            for c in channels:
                f = c.fuel
                for t in builder.T[1:]:
                    if freight.neutral:
                        continue  # No transfer-specific objective coefficients at the neutral tariff.
                    own = freight.own_km[f]
                    distance = {i: own[i] for i in c.kilns}
                    if not candidate:
                        # Every feasible burn is a mixture of own and eligible transfers.
                        if freight.band_km:
                            distance = {i: freight.band_km[f][i][0] for i in c.kilns}
                        for _, i, km in freight.arcs.get((c.province, f, t), ()):
                            distance[i] = min(distance[i], km)
                    burn = m.af_bio
                    unit = freight.rate[f] * freight.mass[f]
                    proxy = quicksum(unit * km * (burn[i,t] if f == "bio" else m.af_supply[i,t] - burn[i,t])
                                     for i, km in distance.items())
                    term = m.af_road_freight[c.province, f, t]
                    restored.append((term, term.expr))
                    term.set_value(proxy)
        yield
    finally:
        for term, expr in restored:
            term.set_value(expr)
