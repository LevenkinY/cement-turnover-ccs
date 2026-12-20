"""Shared, registered capture-utility scenarios, per physical tonne handled.

This is an emissions sensitivity. The separate fixed and variable O&M charges
already cover utility purchases. No power, gas or steam charge is added here.
"""

HEAT_GJ_PER_T = 3.78
POWER_KWH_PER_T = 0.535 / 3.6 * 1000
RECOVERED_HEAT_SHARE = .04
GAS_EFFICIENCY = .90
ELECTRIC_EFFICIENCY = .95
GAS_KG_CO2_PER_GJ = 56.1
CHINA_GRID_KG_PER_KWH = .5306
CLEAN_GRID_KG_PER_KWH = .10

STEAM_GJ_PER_T = HEAT_GJ_PER_T * (1 - RECOVERED_HEAT_SHARE)
GAS_INPUT_GJ_PER_T = STEAM_GJ_PER_T / GAS_EFFICIENCY
ELECTRIC_STEAM_KWH_PER_T = STEAM_GJ_PER_T / ELECTRIC_EFFICIENCY * 1000 / 3.6


def utility_intensity(case: str) -> float:
    """Return tCO2 budgeted per tCO2 captured, including all biogenic streams."""
    if case == "direct":
        return 0.  # utility emissions excluded from the direct accounting boundary
    if case == "clean_electric":
        return (POWER_KWH_PER_T + ELECTRIC_STEAM_KWH_PER_T) * CLEAN_GRID_KG_PER_KWH / 1000
    if case in ("clean_gas", "historic_gas"):
        grid = CLEAN_GRID_KG_PER_KWH if case == "clean_gas" else CHINA_GRID_KG_PER_KWH
        return (GAS_INPUT_GJ_PER_T * GAS_KG_CO2_PER_GJ + POWER_KWH_PER_T * grid) / 1000
    raise ValueError(f"Unsupported capture utility case: {case!r}")
