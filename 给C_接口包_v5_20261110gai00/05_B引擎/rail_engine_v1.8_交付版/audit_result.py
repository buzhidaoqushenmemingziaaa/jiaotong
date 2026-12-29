"""独立于建模约束的结果审计：整数性、守恒、时滞、总车队及目标反算。"""

from __future__ import annotations
import math


def audit_result(cfg, res, tol=1e-6):
    failures = []

    def ck(ok, msg):
        if not ok:
            failures.append(msg)

    sc = cfg["scenario"]
    ts = res["timeseries"]
    pu = res["params_used"]
    h = sc["horizon_steps"]
    dt = sc["decision_period_min"]
    rids = [r["id"] for r in cfg["routings"]]
    dids = [d["id"] for d in cfg["depots"]]
    init = sc["initial"][res["peak"]]
    a0 = init["fleet_per_routing"]
    b0 = init["standby_per_depot"]
    tau = pu["tau_steps"]
    rep = sc.get("reprep_steps", 0)
    available = sum(d["fleet_size"] for d in cfg["depots"]) - sc.get("n_maint", 0)
    ck(ts["t"] == list(range(1, h + 1)), "time index")
    for key in ["a", "w", "x", "u", "b", "s"]:
        ck(
            set(ts[key]) == set(rids if key in ("a", "w") else dids),
            f"{key} identifiers",
        )
        for ident, values in ts[key].items():
            ck(len(values) == h, f"{key} length")
            ck(
                all(
                    isinstance(v, (int, float))
                    and math.isfinite(v)
                    and v >= 0
                    and abs(v - round(v)) < tol
                    for v in values
                ),
                f"{key} integer/nonnegative",
            )
    cumulative = {d: 0 for d in dids}
    last_change = None
    for t in range(h):
        total = sum(ts["a"][r][t] for r in rids)
        ck(
            total == ts["a_total"][t]
            and total <= min(available, sc["max_fleet_total"]),
            f"C4/C14 t={t+1}",
        )
        ck(
            sum(ts["u"][d][t] for d in dids) == 0
            or sum(ts["s"][d][t] for d in dids) == 0,
            f"no simultaneous dispatch/return t={t+1}",
        )
        prev = sum(a0.values()) if t == 0 else ts["a_total"][t - 1]
        ck(
            total - prev == sum(ts["u"][d][t] - ts["s"][d][t] for d in dids),
            f"C5 t={t+1}",
        )
        changed = any(
            ts["w"][r][t] != (int(a0.get(r, 0) > 0) if t == 0 else ts["w"][r][t - 1])
            for r in rids
        )
        ck(ts["z"][t] == int(changed), f"C9 exact indicator t={t+1}")
        if changed:
            ck(
                last_change is None or t - last_change >= sc["min_routing_hold_steps"],
                f"C9 hold t={t+1}",
            )
            last_change = t
        for r in rids:
            a = ts["a"][r][t]
            ck(
                a % sc["fleet_step"] == 0
                and (a == 0 or a >= sc["min_fleet_per_routing"])
                and ts["w"][r][t] == int(a > 0),
                f"C2/C3 {r} t={t+1}",
            )
        for d in cfg["depots"]:
            k = d["id"]
            previous = b0.get(k, 0) if t == 0 else ts["b"][k][t - 1]
            x = ts["x"][k][t - tau[k]] if t >= tau[k] else 0
            returned = ts["s"][k][t - 1 - rep] if t > rep else 0
            ck(
                ts["b"][k][t] == previous + x + returned - ts["u"][k][t],
                f"C6 {k} t={t+1}",
            )
            ck(ts["u"][k][t] <= pu["u_max_tph"][k] * dt / 60 + tol, f"C7 {k} t={t+1}")
            cumulative[k] += ts["x"][k][t]
            quota = d["fleet_size"] - b0.get(k, 0) - pu["initial_online_per_depot"][k]
            ck(cumulative[k] <= quota, f"C8 {k} t={t+1}")
        preparing = sum(
            ts["x"][d][j] for d in dids for j in range(max(0, t - tau[d] + 1), t + 1)
        )
        returning = sum(
            ts["s"][d][j] for d in dids for j in range(max(0, t - rep), t + 1)
        )
        standby = sum(ts["b"][d][t] for d in dids)
        dormant = (
            available - sum(a0.values()) - sum(b0.values()) - sum(cumulative.values())
        )
        ck(
            total + preparing + returning + standby + dormant == available
            and dormant >= 0,
            f"fleet conservation t={t+1}",
        )
        for m in ts["F"]:
            freq = sum(
                60 * ts["a"][r["id"]][t] / r["cycle_time_min"]
                for r in cfg["routings"]
                if r["origin"] <= int(m) < r["terminus"]
            )
            ck(abs(freq - ts["F"][m][t]) < tol, f"C10 flow {m} t={t+1}")
            hw = cfg["line"]["min_headway_s"]
            shared = hw.get(
                "shared_sections",
                [
                    s
                    for s in range(1, len(cfg["line"]["stations"]))
                    if sum(r["origin"] <= s < r["terminus"] for r in cfg["routings"])
                    > 1
                ],
            )
            ck(
                freq <= 3600 / hw["shared" if int(m) in shared else "exclusive"] + tol,
                f"C10 cap {m} t={t+1}",
            )
            for g, rho in [
                ("g1", sc["crowding_rho_lower"]),
                ("g2", sc["crowding_rho_upper"]),
            ]:
                expected = max(
                    0, ts["q_hat"][m][t] - rho * cfg["line"]["capacity_pax"] * freq
                )
                ck(abs(expected - ts[g][m][t]) < tol, f"C11 {g} {m} t={t+1}")
        for tb in cfg["turnbacks"]:
            freq = sum(
                60 * ts["a"][r["id"]][t] / r["cycle_time_min"]
                for r in cfg["routings"]
                if tb["station"] in (r["origin"], r["terminus"])
            )
            ck(freq <= tb["capacity_tph"] + tol, f'C15 station={tb["station"]} t={t+1}')
    ck(res["summary"]["structure_changes"] == sum(ts["z"]), "structure_changes summary")
    qbasis = "q_hat" if pu["objective_basis"] == "forecast" else "q_true"
    recomputed_crowd = {}
    for key, rho in (
        ("crowd1_raw", sc["crowding_rho_lower"]),
        ("crowd2_raw", sc["crowding_rho_upper"]),
    ):
        expected = sum(
            max(
                0.0,
                ts[qbasis][m][t] - rho * cfg["line"]["capacity_pax"] * ts["F"][m][t],
            )
            for m in ts["F"]
            for t in range(h)
        )
        recomputed_crowd[key] = expected
        ck(
            abs(res["cost_terms"][key] - expected) < tol,
            key + " independently recomputed",
        )
    ct = res["cost_terms"]
    refs = pu["normalization"]
    wt = pu["weights"]
    km = sum(
        sum(ts["a"][r["id"]])
        * 2
        * sum(cfg["line"]["section_length_km"][r["origin"] - 1 : r["terminus"] - 1])
        / r["cycle_time_min"]
        * dt
        for r in cfg["routings"]
    )
    hold = sum(map(sum, ts["b"].values())) + sum(
        ts["x"][d][t - j]
        for d in dids
        for t in range(h)
        for j in range(tau[d])
        if t >= j
    )
    ck(abs(ct["km_raw"] - km) < tol, "cost km")
    ck(ct["hold_raw"] == hold, "cost hold")
    qkey = "qg_hat" if pu["objective_basis"] == "forecast" else "qg_true"
    wait = 0.0
    cycles = {r["id"]: r["cycle_time_min"] for r in cfg["routings"]}
    for g in pu["service_groups"]:
        for t in range(h):
            f = sum(60 * ts["a"][r][t] / cycles[r] for r in g["routes"])
            if f:
                wait += ts[qkey][g["id"]][t] * dt / 60 / (2 * f)
    ck(ct["wait_raw"] is None or abs(ct["wait_raw"] - wait) < tol, "cost wait")
    if ct["wait_raw"] is not None:
        objective = (
            wt["alpha"] * wait / refs["wait"]
            + (wt["beta1"] * ct["crowd1_raw"] + wt["beta2"] * ct["crowd2_raw"])
            / refs["crowd"]
            + wt["gamma"] * km / refs["km"]
            + wt["delta"] * pu["hold_cost"] * hold / refs["hold"]
        )
        ck(abs(objective - res["summary"]["objective"]) < tol, "objective consistency")
        if pu["mode"] == "single":
            ck(
                abs(objective - res["solver"]["objective"]) < tol,
                "solver objective consistency",
            )
    return {"pass": not failures, "failures": failures}
