"""Classify comparisons before attaching economic interpretations."""
import math
from verify_pair_configs import MUST_MATCH, _canonical, _effective, _planning_mode

STRUCTURAL = {'planning_mode', 'carbon_target_active', 'capacity_path_fixed'}
PROVENANCE = {'market_input_provenance', 'model_input_sha256', 'model_code_sha256'}
PATH_LABELS = {'demand_market_arc_file', 'demand_market_node_file'}


def invalid_carbon_run(payload):
    c = _effective(payload)
    if c.get("fuel_specific_carbon"):
        return c.get("carbon_flow_accounting_version") not in {"split_streams_v1", "mixed_w5_v2"}
    return (float(c.get('af_biogenic_co2_per_tce', 0) or 0) > 0
            and c.get('carbon_flow_accounting_version') != 'treated_streams_v2')


def differences(a, b):
    ac, bc = _effective(a), _effective(b)
    keys = (set(ac) | set(bc)) - STRUCTURAL - PATH_LABELS - PROVENANCE
    # Phi=0 has the same equations before and after the accounting repair.
    if not any(c.get('fuel_specific_carbon') or float(c.get('af_biogenic_co2_per_tce', 0) or 0) for c in (ac, bc)):
        keys -= {'carbon_flow_accounting_version', 'capture_stream_assumption'}
    diff = [k for k in sorted(keys) if _canonical(ac.get(k)) != _canonical(bc.get(k))]
    for k in ('scenario', 'demand_scenario', 'carbon_budget_case'):
        if a.get(k) != b.get(k):
            diff.append(k)
    for k in ('model_input_sha256', 'model_code_sha256'):
        if ac.get(k) and bc.get(k) and ac[k] != bc[k]:
            diff.append(k)
    return sorted(set(diff))


def fixed(payload):
    return bool((payload.get('capacity_path_counterfactual') or {}).get('enabled'))


def classify(a, b):
    if any((r.get('capacity_path_counterfactual') or {}).get('historical_market_replay') for r in (a, b)):
        return 'historical_market_replay_diagnostic'
    if invalid_carbon_run(a) or invalid_carbon_run(b):
        return 'invalid_carbon_accounting'
    ac, bc = _effective(a), _effective(b)
    if not ac or not bc:
        return 'unverified'
    if ac.get("model_code_sha256") and bc.get("model_code_sha256") and ac["model_code_sha256"] != bc["model_code_sha256"]:
        return "unverified"
    if ac.get("review_base_sha256") or bc.get("review_base_sha256"):
        required = ("review_base_sha256", "model_input_sha256", "model_code_sha256",
                    "scenario_settings_sha256", "turnover_anchor_sha256", "review_settings")
        for result, config in ((a, ac), (b, bc)):
            if any(not config.get(k) for k in required):
                return "unverified"
            if result.get("near_optimal_identity", {}).get("enabled"):
                return "near_optimal_identity_diagnostic"
            if (result.get("capacity_dispatch_export_validation") or {}).get("status") != "PASS":
                return "unverified"
            if fixed(result):
                path = result["capacity_path_counterfactual"]
                if (path.get("turnover_identity_verified") is not True or not path.get("source_sha256")
                        or set(path.get("fixed_variables", ())) != {"y", "r"} or path.get("bounded_variables")):
                    return "unverified"
    if differences(a, b):
        return 'cross_setting_cost_difference'
    if any(k not in ac or k not in bc for k in MUST_MATCH if k not in STRUCTURAL | PATH_LABELS):
        return 'unverified'
    if 'stepwise_capacity' in {_planning_mode(a), _planning_mode(b)}:
        return 'cross_setting_cost_difference'
    if not fixed(a) and fixed(b):
        guard = b.get('capacity_path_guard') or {}
        if guard.get('status') in {'FAIL', 'failed'}:
            return 'unverified'
        return 'fixed_path_loss'
    if not fixed(a) and not fixed(b):
        return 'repeat_candidate'
    return 'cross_setting_cost_difference'


def interval(a, b):
    sa, sb = a.get('solver', {}), b.get('solver', {})
    vals = [sa.get('objective_bound'), sa.get('objective_value'),
            sb.get('objective_bound'), sb.get('objective_value')]
    if not all(type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e100 for v in vals):
        return None
    la, ua, lb, ub = vals
    if la > ua or lb > ub:
        return None
    for s in (sa, sb):
        count = s.get("solution_count")
        status = "".join(c for c in str(s.get("status", "")).lower() if c.isalnum())
        if (type(count) not in (int, float) or not math.isfinite(count) or count < 1
                or status not in {"", "feasible", "optimal", "timelimit", "suboptimal"}):
            return None
        # A local optimum is a candidate upper bound only. Check the scoped
        # certificate even if the outer solver record looks plausible.
        rolling = s.get("rolling_search")
        if rolling is not None:
            if (rolling.get("bound_scope") != "full_target" or not rolling.get("restored_original_matrix")
                    or rolling.get("original_fingerprint") is None
                    or rolling.get("original_fingerprint") != rolling.get("final_fingerprint")
                    or rolling.get("verified_upper_kCNY") != s["objective_value"]
                    or rolling.get("lower_kCNY") != s["objective_bound"]):
                return None
    return {'point': ub-ua, 'low': lb-ua, 'high': ub-la}


def loss_diagnostics(joint, fixed, precision_kcny=100000):
    """Report raw signed bounds and the nonnegative nested-set implication.

    The illustrative monetary precision concerns the *unclipped* interval.
    A positive lower bound and meeting a width target are different tests.
    """
    if not math.isfinite(precision_kcny) or precision_kcny <= 0:
        raise ValueError("Precision must be a finite positive amount in kCNY")
    if classify(joint, fixed) != "fixed_path_loss":
        raise ValueError("Expected comparable joint and fixed turnover models")
    lock = fixed["capacity_path_counterfactual"]
    if lock.get("turnover_identity_verified") is not True or lock.get("bounded_variables"):
        raise ValueError("Expected a verified turnover-only lock")
    raw = interval(joint, fixed)
    if raw is None:
        raise ValueError("No usable pair of full-model cost bounds")
    if raw["high"] < 0:
        raise ValueError("Fixed-path incumbent contradicts the joint lower bound")
    width = raw["high"] - raw["low"]
    return {**raw, "opportunity_low": max(0., raw["low"]), "opportunity_high": raw["high"],
            "width_kcny": width, "resolved_positive": raw["low"] > 0,
            "precision_kcny": precision_kcny, "within_precision": width <= precision_kcny}
