"""Remaining service of surviving CCS vintages and renewed kilns, in terminal-year kCNY."""
from math import expm1, fsum, isclose, log1p

from pyomo.environ import Constraint, NonNegativeReals, Var, quicksum


def remaining_share(age, life, host_remaining, rate):
    """PV of usable service after the horizon, divided by PV of full-life service."""
    remaining = min(life - age, host_remaining)
    if remaining <= 0:
        return 0.0
    if rate == 0:
        return remaining / life
    log_discount = -log1p(rate)
    return ((1 + rate) ** (-age) * expm1(remaining * log_discount)
            / expm1(life * log_discount))


def capture_unit_cost(builder, i, t):
    cfg = builder.config
    decline = cfg.CCS_COST_DECLINE_SCENARIOS[cfg.CCS_COST_DECLINE_CASE][builder.years[t]]
    return cfg.CCS_PARAMS["capture_investment"] * decline * builder.plant_ccs_cost_multiplier[i]


class TerminalService:
    """One scaled continuous credit per eligible host. No additional binary decisions."""

    def __init__(self, builder):
        cfg = builder.config
        lives = cfg.TERMINAL_VALUE_ASSET_LIVES
        if cfg.SAME_SITE_RENEWAL_MAX_COUNT != 1:
            raise ValueError("Host service valuation requires at most one renewal per kiln")
        m = builder.model
        end = builder.T[-1]
        horizon = builder.years[end]
        age = {t: fsum(builder.period_weight[y] for y in builder.years[t:]) for t in builder.T}
        rate = cfg.DISCOUNT_RATE
        # The objective discounts the final row at D(T). Convert vintage PV
        # coefficients back to T here so the final discount is applied once.
        to_end = {t: (1 + rate) ** (horizon - y) for t, y in enumerate(builder.years)}
        self.renewal = {}
        self.capture = {}
        self.scale = {}
        for i in builder.I:
            renewal = builder.same_site_renewal_period[i]
            if renewal is None:
                host = max(0, builder.expiry_year[i] - horizon)
            else:
                # Survival past expiry requires renewal at the first node after
                # expiry. A closed line cannot restart, including in any_after_expiry.
                host = max(0, lives["renewal"] - age[renewal])
                share = remaining_share(age[renewal], lives["renewal"], host, rate)
                self.renewal[i] = (builder.cap[i] * cfg.SAME_SITE_RENEWAL_COST_CNY_PER_T_ANNUAL_CAPACITY
                                   * share * to_end[renewal])
            if not host or (m.z[i, end].fixed and m.z[i, end].value == 0):
                continue
            coefficients = {}
            for t in builder.T[1:]:
                share = remaining_share(age[t], lives["ccs"], host, rate)
                if share > 0:
                    coefficients[t] = capture_unit_cost(builder, i, t) * share * to_end[t]
            if coefficients and max(coefficients.values()) > 0:
                self.capture[i] = coefficients
                self.scale[i] = max(coefficients.values())

        # In operating years design cannot shrink. Hence the weighted sum of
        # true additions (weights <= 1) cannot exceed a surviving plant's design.
        weighted = {
            i: quicksum(price / self.scale[i] * m.ccs_new_design[i, t]
                        for t, price in prices.items())
            for i, prices in self.capture.items()
        }
        m.ccs_remaining_service = Var(list(weighted), within=NonNegativeReals)
        m.ccs_credit_vintage = Constraint(list(weighted), rule=lambda mm, i:
            mm.ccs_remaining_service[i] <= weighted[i])
        m.ccs_credit_survival = Constraint(list(weighted), rule=lambda mm, i:
            mm.ccs_remaining_service[i] <= mm.k_ccs[i, end])
        m.ccs_credit_floor = Constraint(list(weighted), rule=lambda mm, i:
            mm.ccs_remaining_service[i] >= weighted[i] - builder.plant_big_m[i] * (1 - mm.y[i, end]))

    def components(self, builder, *, numeric=False):
        end = builder.T[-1]
        if numeric:
            read = builder._solution_value
            capture = fsum(price * read("ccs_remaining_service", i) for i, price in self.scale.items())
            renewal = fsum(price * read("y", i, end) for i, price in self.renewal.items())
        else:
            m = builder.model
            capture = quicksum(price * m.ccs_remaining_service[i] for i, price in self.scale.items())
            renewal = quicksum(price * m.y[i, end] for i, price in self.renewal.items())
        return {"ccs_terminal_credit": -capture, "renewal_terminal_credit": -renewal}


def terminal_report(builder, results):
    """Reconstruct gross spending and credits from plant decisions, independently of auxiliary values."""
    cfg = builder.config
    mode = cfg.TERMINAL_VALUE_MODE
    years = builder.years
    horizon = years[-1]
    rate = cfg.DISCOUNT_RATE
    window = cfg.TERMINAL_TRUNCATION_WINDOW_YEARS
    lives = cfg.TERMINAL_VALUE_ASSET_LIVES
    names = {"ccs": "ccs_capture_investment", "renewal": "same_site_renewal"}
    gross = dict.fromkeys(names, 0.)
    recent = dict.fromkeys(names, 0.)
    credit = dict.fromkeys(names, 0.)
    by_year = {}
    host_lives = {}
    for i, plant in results["plants"].items():
        renewal_year = next((y for y in years if plant["r"][y] > .5), None)
        if renewal_year is None:
            host_lives[i] = max(0, builder.expiry_year[i] - horizon)
        else:
            used = sum(builder.period_weight[y] for y in years if y >= renewal_year)
            host_lives[i] = max(0, lives["renewal"] - used)
    for t, year in enumerate(years):
        age = sum(builder.period_weight[y] for y in years[t:])
        discount = (1 + rate) ** (years[0] - year)
        spent = dict.fromkeys(names, 0.)
        saved = dict.fromkeys(names, 0.)
        for i, plant in results["plants"].items():
            added = plant["ccs_new_design"][year]
            renewed = plant["r"][year]
            if not added and not renewed:
                continue
            amounts = {"ccs": added * capture_unit_cost(builder, i, t),
                       "renewal": renewed * builder.cap[i] * cfg.SAME_SITE_RENEWAL_COST_CNY_PER_T_ANNUAL_CAPACITY}
            for asset, amount in amounts.items():
                spent[asset] += discount * amount
                fraction = 1 - builder._terminal_charge_factor(asset, year)
                if mode == "host_service" and plant["y"][horizon] > .5:
                    # Independent annuity difference, using actual renewal decisions.
                    life = lives[asset]
                    start, stop = min(age, life), min(age + host_lives[i], life)
                    fraction = (stop - start) / life
                    if rate:
                        fraction = ((1 + rate)**-start - (1 + rate)**-stop) / (1 - (1 + rate)**-life)
                saved[asset] += discount * amount * fraction
        for asset in names:
            gross[asset] += spent[asset]
            credit[asset] += saved[asset]
            if year >= horizon - window:
                recent[asset] += spent[asset]
        by_year[year] = {"gross_discounted_kCNY": spent, "credit_discounted_kCNY": saved}

    components = results["cost_breakdown_total"]["components_discounted_kCNY"]
    for asset, capex in (("ccs", "ccs_capex"), ("renewal", "same_site_renewal_capex")):
        recorded = components[capex] + components.get(asset + "_terminal_credit", 0.)
        if not isclose(recorded, gross[asset] - credit[asset], rel_tol=1e-8, abs_tol=.1):
            raise ValueError(f"Terminal value reconciliation failed for {asset}")

    def totals(values):
        return {**{names[k]: v for k, v in values.items()}, "total": sum(values.values())}

    measures = results["cost_calibers"]["measure_expenditure_kCNY"]
    gross_total = sum(gross.values())
    return {
        "ccs_commitment_window_years": int(cfg.CCS_MIN_OPERATING_YEARS),
        "ccs_commitment_enforced_within_horizon_only": True,
        "declared_terminal_mode": cfg.CCS_TERMINAL_COMMITMENT_MODE,
        "terminal_value_mode": mode,
        "terminal_value_assigned_to_ccs": mode != "none",
        "terminal_value_assigned_to_renewal": mode != "none",
        "terminal_value_credited_kCNY": totals(credit),
        "gross_capex_discounted_kCNY": totals(gross),
        "investment_by_vintage": by_year,
        "renewal_capex_charged_in_full_at_renewal": mode != "annuity_consistent_guarded",
        "truncation_window_years": window,
        "truncation_cutoff_year": horizon - window,
        "truncated_capex_discounted_kCNY": totals(recent),
        "truncated_capex_share_of_gross_capex": sum(recent.values()) / gross_total if gross_total else None,
        "truncated_capex_caliber": "Gross discounted investment in the inclusive window, with year and scale factors.",
        "truncated_capex_share_of_measure_expenditure": sum(recent.values()) / measures if measures else None,
        "note": ("Credits are base-year PV. Host service credits appear as negative terminal-year components. "
                 "The legacy guarded arm nets its credits at investment. Gross window spending is exposure."),
    }
