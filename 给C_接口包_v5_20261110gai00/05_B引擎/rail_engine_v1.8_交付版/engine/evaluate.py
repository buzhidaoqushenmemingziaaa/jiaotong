"""统一的成本结算：求解目标、预测结算与真实客流结算使用同一公式。"""

from __future__ import annotations
import math
import pulp
from .model_core import effective_tau, initial_allocation


def extract_step(v, t, cfg):
    def integer(expr):
        val = pulp.value(expr)
        if val is None or abs(val - round(val)) > 1e-4:
            raise ValueError("解中存在未赋值或非整数决策")
        return int(round(val))

    row = {
        key: {ident: integer(expr) for ident, expr in v[key][t].items()}
        for key in ("a", "w", "x", "u", "b", "s")
    }
    row["a_total"] = sum(row["a"].values())
    row["z"] = integer(v["z"][t])
    return row


def empty_plan(cfg):
    return {
        **{k: {r.id: [] for r in cfg.routings} for k in ("a", "w")},
        **{k: {d.id: [] for d in cfg.depots} for k in ("x", "u", "b", "s")},
        "a_total": [],
        "z": [],
    }


def append_step(plan, row):
    for key in plan:
        if isinstance(plan[key], dict):
            for ident in plan[key]:
                plan[key][ident].append(row[key][ident])
        else:
            plan[key].append(row[key])


def settle(plan, cfg, topo, const, groups, q, qg, refs):
    h = len(plan["a_total"])
    dt = cfg.scenario.decision_period_min
    flow = [
        [
            sum(
                topo.A[r.id][m] * 60 * plan["a"][r.id][t] / r.cycle_time_min
                for r in cfg.routings
            )
            for m in range(cfg.line.n_sections)
        ]
        for t in range(h)
    ]
    rho2 = (
        cfg.scenario.crowding_rho_upper
        or cfg.line.capacity_max_pax / cfg.line.capacity_pax
    )
    gaps = [
        [
            [
                max(0.0, q[t][m] - rho * cfg.line.capacity_pax * flow[t][m])
                for m in range(cfg.line.n_sections)
            ]
            for t in range(h)
        ]
        for rho in (cfg.scenario.crowding_rho_lower, rho2)
    ]
    cycles = {r.id: r.cycle_time_min for r in cfg.routings}
    wait = 0.0
    unserved = 0.0
    for t in range(h):
        for i, g in enumerate(groups):
            f = sum(60 * plan["a"][r][t] / cycles[r] for r in g["routes"])
            if f > 0:
                wait += qg[t][i] * dt / 60 / (2 * f)
            elif qg[t][i] > 0:
                unserved += qg[t][i] * dt / 60
    tau = effective_tau(cfg)
    hold_b = sum(sum(row) for row in plan["b"].values())
    hold_x = sum(
        plan["x"][d.id][t - j]
        for t in range(h)
        for d in cfg.depots
        for j in range(tau[d.id])
        if t - j >= 0
    )
    km = sum(
        plan["a"][r.id][t] * 2 * const["lengths"][r.id] / r.cycle_time_min * dt
        for r in cfg.routings
        for t in range(h)
    )
    c1 = sum(map(sum, gaps[0]))
    c2 = sum(map(sum, gaps[1]))
    hold = hold_b + hold_x
    wt = cfg.scenario.weights
    weighted = {
        "wait": wt["alpha"] * wait / refs["wait"],
        "crowd1": wt["beta1"] * c1 / refs["crowd"],
        "crowd2": wt["beta2"] * c2 / refs["crowd"],
        "km": wt["gamma"] * km / refs["km"],
        "hold": wt["delta"] * cfg.scenario.hold_cost * hold / refs["hold"],
    }
    terms = {
        "wait_raw": wait if not unserved else None,
        "crowd1_raw": c1,
        "crowd2_raw": c2,
        "crowd_raw": c1 + c2,
        "km_raw": km,
        "hold_raw": hold,
        "hold_standby": hold_b,
        "hold_preparation": hold_x,
        "weighted": weighted,
        "reference_costs": refs,
        "weights": dict(wt),
        "hold_cost": cfg.scenario.hold_cost,
        "unserved_group_arrivals": unserved,
    }
    terms.update(
        {"wait": terms["wait_raw"], "crowd1": c1, "crowd2": c2, "km": km, "hold": hold}
    )
    return {
        "objective": sum(weighted.values()) if not unserved else None,
        "terms": terms,
        "F": flow,
        "g1": gaps[0],
        "g2": gaps[1],
    }


def evaluate(
    plan,
    cfg,
    topo,
    const,
    inputs,
    qhat,
    ghat,
    refs,
    solve_results,
    report,
    messages,
    peak,
    mode,
    window,
    baseline=None,
):
    predicted = settle(plan, cfg, topo, const, inputs["groups"], qhat, ghat, refs)
    actual = settle(
        plan,
        cfg,
        topo,
        const,
        inputs["groups"],
        inputs["true"],
        inputs["true_groups"],
        refs,
    )
    h = cfg.scenario.horizon_steps
    ts = {"t": list(range(1, h + 1)), **plan}
    for key, rows in (
        ("F", predicted["F"]),
        ("g1", predicted["g1"]),
        ("g2", predicted["g2"]),
        ("q_hat", qhat),
        ("q_true", inputs["true"]),
    ):
        ts[key] = {
            str(m + 1): [rows[t][m] for t in range(h)]
            for m in range(cfg.line.n_sections)
        }
    ts["qg_hat"] = {
        g["id"]: [ghat[t][i] for t in range(h)] for i, g in enumerate(inputs["groups"])
    }
    ts["qg_true"] = {
        g["id"]: [inputs["true_groups"][t][i] for t in range(h)]
        for i, g in enumerate(inputs["groups"])
    }
    ts["g"] = ts["g2"]  # deprecated read-only compatibility alias
    errors = [
        abs(qhat[t][m] - q) / q
        for t, row in enumerate(inputs["true"])
        for m, q in enumerate(row)
        if q > 0
    ]
    online0, source = initial_allocation(cfg, peak)
    status = (
        "optimal" if all(s.status == "optimal" for s in solve_results) else "timeout"
    )
    chosen = predicted if mode == "single" else actual
    ct = chosen["terms"]
    elapsed = sum(s.solve_time_s for s in solve_results)
    regret = None
    if (
        baseline is not None
        and chosen["objective"] is not None
        and actual["objective"] is not None
    ):
        regret = (actual["objective"] - baseline) / max(abs(baseline), 0.000000000001)
    return {
        "status": status,
        "case_id": cfg.meta.case_id,
        "peak": peak,
        "validate": report.as_dict(),
        "summary": {
            "objective": chosen["objective"],
            "forecast_objective": predicted["objective"],
            "actual_objective": actual["objective"],
            "perfect_information_objective": baseline,
            "regret": regret,
            "cost_wait": ct["wait_raw"] * 60 if ct["wait_raw"] is not None else None,
            "cost_crowd": ct["crowd_raw"] * cfg.scenario.decision_period_min / 60,
            "cost_km": ct["km_raw"],
            "cost_hold": ct["hold_raw"],
            "total_wakeups": sum(map(sum, plan["x"].values())),
            "max_standby": max(
                sum(plan["b"][d.id][t] for d in cfg.depots) for t in range(h)
            ),
            "structure_changes": sum(plan["z"]),
            "peak_online": max(plan["a_total"]),
            "solve_time_s": elapsed,
        },
        "timeseries": ts,
        "cost_terms": ct,
        "forecast_cost_terms": predicted["terms"],
        "actual_cost_terms": actual["terms"],
        "solver": {
            "name": "CBC",
            "status": status,
            "gap": solve_results[0].gap if mode == "single" else None,
            "objective": solve_results[0].objective if mode == "single" else None,
            "lower_bound": solve_results[0].lower_bound if mode == "single" else None,
            "variables": max(s.variables for s in solve_results),
            "constraints": max(s.constraints for s in solve_results),
            "runtime_s": elapsed,
            "subproblems": [s.__dict__ for s in solve_results],
            "optimality_scope": (
                "whole_horizon" if mode == "single" else "each_receding_subproblem_only"
            ),
        },
        "params_used": {
            "tau_steps": effective_tau(cfg),
            "u_max_tph": {d.id: d.u_max_tph for d in cfg.depots},
            "reprep_steps": cfg.scenario.reprep_steps,
            "forecast_error_mape": sum(errors) / len(errors) if errors else 0.0,
            "forecast_error_mape_requested": inputs["metadata"].get("mape"),
            "forecast_error_seed": inputs["metadata"].get("seed"),
            "weights": dict(cfg.scenario.weights),
            "hold_cost": cfg.scenario.hold_cost,
            "horizon_steps": h,
            "target_peak_plan": cfg.scenario.target_peak_plan[peak],
            "mode": mode,
            "window": window,
            "normalization": refs,
            "initial_online_per_depot": online0,
            "initial_allocation_source": source,
            "group_source": inputs["group_source"],
            "service_groups": inputs["groups"],
            "waiting_unit": "passenger_hour",
            "objective_basis": "forecast" if mode == "single" else "true_demand",
        },
        "messages": messages,
    }
