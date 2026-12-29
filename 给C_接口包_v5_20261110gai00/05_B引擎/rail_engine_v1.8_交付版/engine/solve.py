"""CBC 调用、可行性复核与服务组候车割平面收敛证书。"""

from __future__ import annotations
import math
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
import pulp
from .specs import SolveError


@dataclass
class SolveResult:
    name: str
    status: str
    objective: float | None
    gap: float | None
    variables: int
    constraints: int
    solve_time_s: float
    lower_bound: float | None = None
    feasible: bool = False
    iterations: int = 1


def feasible(prob, tol=1e-5):
    for v in prob.variables():
        x = v.value()
        if x is None or not math.isfinite(x):
            return False
        if v.lowBound is not None and x < v.lowBound - tol:
            return False
        if v.upBound is not None and x > v.upBound + tol:
            return False
        if v.cat == pulp.LpInteger and abs(x - round(x)) > tol:
            return False
    for c in prob.constraints.values():
        residual = c.value()
        # CBC solution text uses limited digits; allow relative numerical noise.
        scale = max(
            1.0, abs(c.constant), sum(abs(coef * v.value()) for v, coef in c.items())
        )
        bound = max(tol, 1e-7 * scale)
        if c.sense == 0 and abs(residual) > bound:
            return False
        if c.sense == -1 and residual > bound:
            return False
        if c.sense == 1 and residual < -bound:
            return False
    return True


def solve(prob, time_limit_s=180, warm_start=False):
    start = time.perf_counter()
    scale = getattr(prob, "objective_scale", 1.0)
    cbc = pulp.PULP_CBC_CMD()
    if not cbc.available():
        raise SolveError("E3003", "CBC 不可用；安装 requirements.txt 指定 PuLP 版本")
    with tempfile.TemporaryDirectory(prefix="rail_cbc_") as tmp:
        mps = os.path.join(tmp, "model.mps")
        sol = os.path.join(tmp, "model.sol")
        vs, vn, cn, on = prob.writeMPS(mps, rename=1)
        mip_args = []
        if warm_start and feasible(prob):
            mst = os.path.join(tmp, "start.mst")
            with open(mst, "w", encoding="utf-8") as stream:
                stream.write("Stopped on time - objective value 0\n")
                for i, var in enumerate(vs):
                    stream.write(f"{i:7d} {vn[var.name]} {var.value():.16g} 0\n")
            mip_args = ["-mips", mst]
        args = [
            cbc.path,
            mps,
            *mip_args,
            "-sec",
            str(max(0.01, float(time_limit_s))),
            "-threads",
            "0",
            "-randomSeed",
            "1",
            "-randomCbcSeed",
            "1",
            "-ratio",
            "0",
            "-timeMode",
            "elapsed",
            "-solve",
            "-printingOptions",
            "all",
            "-solution",
            sol,
        ]
        try:
            process = subprocess.run(
                args,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=max(0.01, time_limit_s) + 5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            if os.environ.get("RAIL_DEBUG_DIR"):
                from pathlib import Path

                out = Path(os.environ["RAIL_DEBUG_DIR"])
                out.mkdir(parents=True, exist_ok=True)
                (out / "cbc_timeout.log").write_bytes(exc.stdout or b"")
            return SolveResult(
                "CBC",
                "timeout",
                None,
                None,
                prob.numVariables(),
                prob.numConstraints(),
                time.perf_counter() - start,
            )
        if not os.path.exists(sol):
            raise SolveError(
                "E3003",
                f"CBC 未生成解文件，退出码 {process.returncode}：{process.stderr[-500:]}",
            )
        with open(sol, encoding="utf-8") as stream:
            header = stream.readline().lower()
        sc, values, rc, pi, sl, ss = cbc.readsol_MPS(sol, prob, vs, vn, cn, on)
        prob.assignVarsVals(values)
        prob.assignStatus(sc, ss)
        ok = feasible(prob) and "no integer solution" not in header
        if os.environ.get("RAIL_DEBUG_DIR"):
            from pathlib import Path

            out = Path(os.environ["RAIL_DEBUG_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            (out / "cbc.log").write_text(process.stdout, encoding="utf-8")
            (out / "cbc.sol").write_text(Path(sol).read_text(), encoding="utf-8")
            checks = []
            for c in prob.constraints.values():
                value = c.value()
                scale_c = max(
                    1.0,
                    abs(c.constant),
                    sum(abs(coef * v.value()) for v, coef in c.items()),
                )
                tolerance = max(1e-5, 1e-7 * scale_c)
                if (
                    (c.sense == 0 and abs(value) > tolerance)
                    or (c.sense == -1 and value > tolerance)
                    or (c.sense == 1 and value < -tolerance)
                ):
                    checks.append((c.name, value, tolerance))
            (out / "residuals.txt").write_text(str(checks), encoding="utf-8")
        optimal = header.startswith("optimal") and ss == pulp.LpSolutionOptimal
        status = (
            "optimal"
            if optimal and ok
            else (
                "infeasible"
                if "infeasible" in header
                else "timeout" if ok else "not_solved"
            )
        )
        obj = float(pulp.value(prob.objective)) / scale if ok else None
        lb = None
        match = re.search(r"Lower bound:\s*([-+0-9.eE]+)", process.stdout)
        if optimal:
            lb = obj
        elif match:
            lb = float(match.group(1)) / scale
        gap = (
            max(0.0, (obj - lb) / max(abs(obj), 0.000000000001))
            if obj is not None and lb is not None
            else None
        )
        return SolveResult(
            "CBC",
            status,
            obj,
            gap,
            prob.numVariables(),
            prob.numConstraints(),
            time.perf_counter() - start,
            lb,
            ok,
        )


def solve_exact(prob, variables, time_limit_s=180):
    from .model_core import add_wait_cut

    began = time.perf_counter()
    best = None
    best_values = None
    lower = None
    iteration = 0
    while time.perf_counter() - began < time_limit_s:
        iteration += 1
        result = solve(
            prob,
            max(0.01, time_limit_s - (time.perf_counter() - began)),
            warm_start=iteration > 1,
        )
        if result.status == "infeasible":
            return result
        if result.lower_bound is not None:
            lower = max(lower if lower is not None else -math.inf, result.lower_bound)
        if not result.feasible:
            break
        error = 0.0
        missing = []
        for key, (wait, freq, coeff) in variables["waits"].items():
            f = float(pulp.value(freq))
            exact = 1 / (2 * f)
            delta = max(0.0, exact - float(wait.value()))
            error += variables["wait_weight"] * coeff * delta
            if delta > 1e-10:
                missing.append((key, wait, freq, f))
        upper = result.objective + error
        if best is None or upper < best:
            best = upper
            best_values = {v.name: v.value() for v in prob.variables()}
        gap = (
            max(0.0, (best - lower) / max(abs(best), 0.000000000001))
            if lower is not None
            else None
        )
        if lower is not None and best - lower <= 1e-8 * max(1.0, abs(best)):
            prob.assignVarsVals(best_values)
            return SolveResult(
                "CBC",
                "optimal",
                best,
                gap,
                prob.numVariables(),
                prob.numConstraints(),
                time.perf_counter() - began,
                lower,
                True,
                iteration,
            )
        if result.status != "optimal" or not missing:
            break
        for (t, g), wait, freq, f in missing:
            add_wait_cut(prob, wait, freq, f, f"refine_{iteration}_{t}_{g}")
        for wait, freq, _ in variables["waits"].values():
            wait.setInitialValue(1 / (2 * float(pulp.value(freq))))
    if best_values is not None:
        prob.assignVarsVals(best_values)
    gap = (
        max(0.0, (best - lower) / max(abs(best), 0.000000000001))
        if best is not None and lower is not None
        else None
    )
    return SolveResult(
        "CBC",
        "timeout" if best is not None else "not_solved",
        best,
        gap,
        prob.numVariables(),
        prob.numConstraints(),
        time.perf_counter() - began,
        lower,
        best is not None,
        iteration,
    )
