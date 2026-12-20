"""Provincial end-use balances in kt of cement equivalent per representative year."""
from collections import defaultdict
from math import fsum, isclose, isfinite

from pyomo.environ import Constraint, NonNegativeReals, Set, Var, quicksum


class ProvincialCementMarket:
    """A province can receive deliveries even if it has no clinker kiln."""

    def __init__(self, builder, tables):
        shares = tables["demand_shares"]
        self.provinces = sorted(set(shares["province"]))
        # Integer IDs keep solver column names portable across MPS readers.
        codes = {p: k for k, p in enumerate(self.provinces, 1)}
        self.names = {k: p for p, k in codes.items()}
        self.kilns = defaultdict(list)
        for i, province in builder.province_map.items():
            self.kilns[codes[province]].append(i)

        self.demand = {}
        self.year_basis = {}
        for t, year in enumerate(builder.years):
            rows = shares.loc[shares["year"] == year]
            if len(rows) != len(codes) or set(rows.province) != set(codes):
                raise ValueError(f"Incomplete/duplicate cement demand shares in {year}")
            if not all(isfinite(v) and v >= 0 for v in rows.share) or not isclose(
                fsum(rows.share), 1., rel_tol=0., abs_tol=1e-10
            ):
                raise ValueError(f"Cement demand shares must be nonnegative and sum to one in {year}")
            if not 0 < builder.clinker_ratio_path[year] <= 1:
                raise ValueError(f"Invalid clinker-to-cement mass ratio in {year}")
            if "year_basis" in rows:
                self.year_basis[year] = sorted(set(rows["year_basis"]))
            national_kt = 1000. * builder.demand_path[year]  # input Mt cement/yr
            if not isfinite(national_kt) or national_kt < 0.:
                raise ValueError(f"Invalid national cement end use in {year}")
            for row in rows.itertuples(index=False):
                self.demand[codes[row.province], t] = national_kt * row.share

        routes = tables["routes"]
        if routes.route_id.duplicated().any():
            raise ValueError("Duplicate provincial transport route ID")
        self.route = {}
        self.cost = {}
        for row in routes.sort_values("route_id").itertuples(index=False):
            p, r = codes[row.origin], codes[row.destination]
            if p == r or row.cargo not in ("cement", "clinker"):
                raise ValueError(f"Invalid cargo or intraprovincial route {row.route_id}")
            quantities = (row.unit_cost_cny_per_physical_t, row.distance_km, row.road_km, row.water_km)
            if not all(isfinite(v) and v >= 0 for v in quantities) or min(quantities[:2]) <= 0:
                raise ValueError(f"Invalid distance or cost on {row.route_id}")
            if not isclose(row.distance_km, row.road_km + row.water_km, abs_tol=1e-5):
                raise ValueError(f"Inconsistent leg distances on {row.route_id}")
            for t, year in enumerate(builder.years):
                mass = builder.clinker_ratio_path[year] if row.cargo == "clinker" else 1.
                price = mass * row.unit_cost_cny_per_physical_t
                key = (p, r, t)
                if price < self.cost.get(key, float("inf")):
                    self.cost[key] = price
                    self.route[key] = row
        self.arcs = sorted({(p, r) for p, r, _ in self.cost})
        self.inbound, self.outbound = defaultdict(list), defaultdict(list)
        for p, r in self.arcs:
            self.inbound[r].append(p)
            self.outbound[p].append(r)
        for p in self.names:
            if not self.inbound[p] and not self.kilns[p]:
                raise ValueError(f"No supply or inbound route for {self.names[p]}")

    def install(self, builder, model):
        model.PRODUCT_ARC = Set(initialize=self.arcs, dimen=2)
        model.f_cement_eq = Var(model.PRODUCT_ARC, model.T, within=NonNegativeReals)

        def balance(m, p, t):
            ratio = builder.clinker_ratio_path[builder.years[t]]
            supply = quicksum(builder.cap[i] * m.u[i, t] for i in self.kilns[p]) / ratio
            imports = quicksum(m.f_cement_eq[r, p, t] for r in self.inbound[p])
            exports = quicksum(m.f_cement_eq[p, r, t] for r in self.outbound[p])
            return supply + imports - exports == self.demand[p, t]

        model.cement_equivalent_balance = Constraint(list(self.names), model.T, rule=balance)

    def transport_cost(self, t, flow):
        # kt equivalent/year * CNY/t equivalent = kCNY/year.
        return quicksum(flow(p, r, t) * self.cost[p, r, t] for p, r in self.arcs)

    def extract(self, builder, results):
        annual = {}
        shipments = []
        for t, year in enumerate(builder.years):
            ratio = builder.clinker_ratio_path[year]
            imports, exports = defaultdict(float), defaultdict(float)
            annual_cost = 0.
            for p, r in self.arcs:
                x = builder._solution_value("f_cement_eq", p, r, t)
                if x == 0.:
                    continue
                row = self.route[p, r, t]
                imports[r] += x
                exports[p] += x
                physical = x * ratio if row.cargo == "clinker" else x
                charge = physical * row.unit_cost_cny_per_physical_t
                annual_cost += charge
                shipments.append({
                    "year": year, "origin": self.names[p], "destination": self.names[r],
                    "mode": row.mode, "tariff_cargo": row.cargo, "route_id": row.route_id,
                    "flow_kt_cement_equivalent": x, "implied_physical_cargo_kt": physical,
                    "distance_km": row.distance_km, "road_kt_km": physical * row.road_km,
                    "water_kt_km": physical * row.water_km,
                    "unit_cost_cny_per_physical_t": row.unit_cost_cny_per_physical_t,
                    "unit_cost_cny_per_equivalent_t": self.cost[p, r, t], "annual_cost_kCNY": charge,
                })
            accounts = {}
            for p, province in self.names.items():
                q = fsum(builder.cap[i] * builder._solution_value("u", i, t, raw=True) for i in self.kilns[p])
                gap = q / ratio + imports[p] - exports[p] - self.demand[p, t]
                accounts[province] = {"kiln_clinker_production_kt": q, "cement_equivalent_supply_kt": q / ratio,
                                      "end_use_demand_kt": self.demand[p, t], "imports_equivalent_kt": imports[p],
                                      "exports_equivalent_kt": exports[p], "balance_residual_equivalent_kt": gap}
            national_q = fsum(v["kiln_clinker_production_kt"] for v in accounts.values())
            national_demand = fsum(v["end_use_demand_kt"] for v in accounts.values())
            annual[year] = {
                "end_use_share_basis": self.year_basis.get(year),
                "national_clinker_production_kt": national_q,
                "national_cement_end_use_kt": national_demand,
                "national_clinker_balance_residual_kt": national_q - ratio * national_demand,
                "clinker_t_per_t_cement": ratio,
                "annual_cost_kCNY": annual_cost,
                "gross_shipped_equivalent_kt": fsum(exports.values()),
                "net_exporting_surplus_equivalent_kt": fsum(max(0., exports[p] - imports[p]) for p in self.names),
                "max_abs_province_residual_equivalent_kt": max(abs(v["balance_residual_equivalent_kt"]) for v in accounts.values()),
                "provinces": accounts,
            }
        results["cement_equivalent_delivery_routes"] = shipments
        results["cement_equivalent_market"] = {
            "units": "Flows are annual kt cement equivalent. Kiln production is kt clinker. "
                     "Physical shipment mass follows the selected tariff cargo. Gross shipments count network legs, "
                     "including provincial transshipment. Net surplus counts positive provincial net exports. "
                     "These flows do not identify grinding locations or observed finished-cement trade.",
            "per_period": annual,
        }
        results["regional_demand"] = {"enabled": True, "market_unit": "provincial_cement_equivalent",
                                      "n_market_nodes": len(self.names), "n_solver_arcs": len(self.arcs)}
