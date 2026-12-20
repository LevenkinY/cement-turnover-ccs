"""COPT MPS solve for the shared revision scenario and reporting entry point."""
from math import isfinite
from .final_builder import _HighsResultAdapter


def solve_file(path, options, start):
    import coptpy as cp

    env = cp.Envr()
    model = env.createModel("cement")
    model.setParam("Logging", int(bool(options.get("tee", False))))
    model.readMps(path)
    for key, param in (("Threads", "Threads"), ("TimeLimit", "TimeLimit"), ("MIPGap", "RelGap")):
        if key in options:
            model.setParam(param, options[key])
    variables = model.getVars()
    names = [v.getName() for v in variables]
    applied = 0
    if start and model.ismip:
        pairs = [(v, start[n]) for v, n in zip(variables, names) if n in start]
        if pairs:
            model.setMipStart([v for v, _ in pairs], [x for _, x in pairs])
            model.loadMipStart()
            applied = len(pairs)
    model.solve()
    is_mip = model.ismip
    code = model.mipstatus if is_mip else model.lpstatus
    status = {cp.COPT.OPTIMAL: "optimal", cp.COPT.TIMEOUT: "timeLimit",
              cp.COPT.INFEASIBLE: "infeasible", cp.COPT.UNBOUNDED: "unbounded",
              cp.COPT.INF_OR_UNB: "infeasibleOrUnbounded",
              cp.COPT.INTERRUPTED: "interrupted"}.get(code, "stopped")
    available = model.hasmipsol if is_mip else model.haslpsol
    upper = model.objval if available else None
    lower = model.bestbnd if is_mip else upper if status == "optimal" else None
    if lower is not None and (not isfinite(lower) or abs(lower) >= cp.COPT.INFINITY):
        lower = None
    gap = model.bestgap if available and is_mip and lower is not None else (
        0. if available and status == "optimal" else None)
    adapter = _HighsResultAdapter.from_projection(names, model.getValues() if available else None,
        dict(incumbent_kCNY=upper, bound_kCNY=lower, gap=gap, seconds=model.solvingtime), status)
    adapter.NodeCount = model.nodecnt if is_mip else 0
    return adapter, status, applied
