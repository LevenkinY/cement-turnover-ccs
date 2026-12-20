"""Convex additional clinker operating expenditure close to design capacity."""
from math import isfinite

from pyomo.environ import Constraint, NonNegativeReals, Var

# RCR candidate, see parameters/parameter_high_utilization_20261124.md.
RCR_HIGH_UTILIZATION_THRESHOLD = 0.85
RCR_HIGH_UTILIZATION_PEAK = 10.0
RCR_HIGH_UTILIZATION_SEGMENTS = 4


def operating_cost_chords(threshold, peak, segments=RCR_HIGH_UTILIZATION_SEGMENTS):
    """Unit-capacity secants (slope, intercept) to the integral of the premium."""
    if not 0 < threshold < 1 or not isfinite(peak) or peak < 0:
        raise ValueError("Require 0 < utilization threshold < 1 and finite nonnegative premium")
    if not isinstance(segments, int) or segments < 1:
        raise ValueError("Require a positive integer number of segments")
    chords = []
    for k in range(segments):
        left = threshold + (1-threshold)*k/segments
        slope = peak*(k+.5)/segments
        cost_at_left = .5*peak*(1-threshold)*(k/segments)**2
        chords.append((slope, cost_at_left-slope*left))
    return chords


def add_operating_cost_curve(model, capacity, later_periods, settings):
    chords = operating_cost_chords(**settings)
    model.high_load_cost = Var(model.I, later_periods, domain=NonNegativeReals)

    def cost_lower_bound(m, i, t, k):
        slope, intercept = chords[k]
        # Perspective formulation also tightens the LP relaxation of y.
        return m.high_load_cost[i, t] >= capacity[i]*(slope*m.u[i, t] + intercept*m.y[i, t])

    model.high_load_bounds = Constraint(model.I, later_periods, range(len(chords)), rule=cost_lower_bound)
