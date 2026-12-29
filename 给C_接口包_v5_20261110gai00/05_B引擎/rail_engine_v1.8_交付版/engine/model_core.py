"""模型规范 C1–C15。服务组候车用凸倒数的割平面精确求解。"""

from __future__ import annotations
import math
import pulp
from .specs import ConfigError
from .demand import load_demand, prepare_demand, trapezoid_factors


def effective_tau(cfg):
    return {
        d.id: (
            d.tau_steps
            if d.tau_steps is not None
            else (
                math.ceil(d.tau_min / cfg.scenario.decision_period_min)
                if d.tau_min is not None
                else 0
            )
        )
        for d in cfg.depots
    }


def initial_allocation(cfg, peak):
    init = cfg.scenario.initial[peak]
    a0 = sum(init["fleet_per_routing"].values())
    provided = (
        getattr(cfg, "_raw", {})
        .get("scenario", {})
        .get("initial", {})
        .get(peak, {})
        .get("online_per_depot")
    )
    if provided is not None:
        if (
            set(provided) != {d.id for d in cfg.depots}
            or any(not isinstance(v, int) or v < 0 for v in provided.values())
            or sum(provided.values()) != a0
        ):
            raise ConfigError(
                "E1003", "initial.online_per_depot 必须为非负整数且合计等于初始在线数"
            )
        return dict(provided), "provided"
    # 配属比例、最大余数法；缺少初始车底归属时公开该假设。
    caps = {
        d.id: d.fleet_size - init["standby_per_depot"].get(d.id, 0) for d in cfg.depots
    }
    total = sum(caps.values())
    if total < a0:
        raise ConfigError("E2008", "初始在线加待班超过配属")
    shares = {d: a0 * c / total if total else 0 for d, c in caps.items()}
    alloc = {d: int(v) for d, v in shares.items()}
    for d in sorted(caps, key=lambda d: (-(shares[d] - alloc[d]), d))[
        : a0 - sum(alloc.values())
    ]:
        alloc[d] += 1
    return alloc, "proportional_largest_remainder"


def precompute(cfg, topo, demand=None):
    dt = cfg.scenario.decision_period_min
    capturn = {x.station: x.capacity_tph for x in cfg.turnbacks}
    K = {}
    lengths = {}
    for r in cfg.routings:
        sections = [m for m in range(cfg.line.n_sections) if topo.A[r.id][m]]
        limit = min(
            cfg.scenario.max_fleet_total,
            sum(d.fleet_size for d in cfg.depots) - cfg.scenario.n_maint,
            min(topo.capacity_tph[m] for m in sections) * r.cycle_time_min / 60,
            capturn[r.terminus] * r.cycle_time_min / 60,
            capturn[r.origin] * r.cycle_time_min / 60,
        )
        K[r.id] = [0] + [
            a
            for a in range(
                cfg.scenario.fleet_step,
                math.floor(limit + 1e-8) + 1,
                cfg.scenario.fleet_step,
            )
            if a >= cfg.scenario.min_fleet_per_routing
        ]
        lengths[r.id] = sum(cfg.line.section_length_km[m] for m in sections)
    return {
        "K": K,
        "lengths": lengths,
        "V": {
            (r.id, a): a * 2 * lengths[r.id] / r.cycle_time_min * dt
            for r in cfg.routings
            for a in K[r.id]
        },
    }


def reference_costs(cfg, const, inputs):
    """所有比较固定同一真值与同一基准；不随预测、τ、窗口或所求方案变化。"""
    h = cfg.scenario.horizon_steps
    dt = cfg.scenario.decision_period_min
    fleet = sum(d.fleet_size for d in cfg.depots) - cfg.scenario.n_maint
    full = [
        r for r in cfg.routings if r.origin == 1 and r.terminus == cfg.line.n_stations
    ]
    reference_route = max(full or cfg.routings, key=lambda r: const["lengths"][r.id])
    refs = {
        "wait": max(1.0, sum(sum(row) for row in inputs["true_groups"]) * dt / 60 / 2),
        "crowd": max(1.0, sum(sum(row) for row in inputs["true"])),
        "km": max(
            1.0,
            fleet
            * 2
            * const["lengths"][reference_route.id]
            / reference_route.cycle_time_min
            * dt
            * h,
        ),
        "hold": max(1.0, fleet * h),
    }
    refs.update(cfg.scenario.normalization)
    if set(refs) != {"wait", "crowd", "km", "hold"} or any(
        not math.isfinite(v) or v <= 0 for v in refs.values()
    ):
        raise ConfigError(
            "E1003", "normalization 仅接受 wait/crowd/km/hold 四个正有限数"
        )
    return refs


def add_wait_cut(prob, waitvar, freq, f, name):
    # 1/(2F) 在 F=f 的切线；对 F>0 为全局下界，在整数方案的实际频率处相等。
    prob += waitvar >= 1 / f - freq / (2 * f * f), name


def build_model(cfg, topo, const, peak_req):
    start = peak_req.get("start", 1)
    end = peak_req.get("end", cfg.scenario.horizon_steps)
    times = list(range(start, end + 1))
    rids = [r.id for r in cfg.routings]
    dids = [d.id for d in cfg.depots]
    hist = peak_req.get("history", {})
    tau = effective_tau(cfg)
    reprep = cfg.scenario.reprep_steps
    dt = cfg.scenario.decision_period_min
    refs = peak_req["refs"]
    init = cfg.scenario.initial[peak_req["peak"]]
    online0, allocation_source = initial_allocation(cfg, peak_req["peak"])
    a0 = sum(init["fleet_per_routing"].values())
    fleet = sum(d.fleet_size for d in cfg.depots) - cfg.scenario.n_maint
    prob = pulp.LpProblem("rail_dispatch", pulp.LpMinimize)
    # C1/C2 精确消元：整数档位索引 k 与 a=g*k 一一对应，无需每档一个二元 λ。
    # 服务组等待由频率割平面表达，车公里线性，所以保留 one-hot 不再有数学用途。
    level = {
        t: {
            r: pulp.LpVariable(
                f"level_{t}_{r}",
                lowBound=0,
                upBound=max(const["K"][r]) // cfg.scenario.fleet_step,
                cat="Integer",
            )
            for r in rids
        }
        for t in times
    }
    a = {t: {r: cfg.scenario.fleet_step * level[t][r] for r in rids} for t in times}
    w = pulp.LpVariable.dicts("w", (times, rids), cat="Binary")
    v = {
        key: pulp.LpVariable.dicts(
            key, (times, dids), lowBound=0, upBound=fleet, cat="Integer"
        )
        for key in ("x", "u", "b", "s")
    }
    z = pulp.LpVariable.dicts("z", times, cat="Binary")
    direction = pulp.LpVariable.dicts("dispatch_direction", times, cat="Binary")
    changed = pulp.LpVariable.dicts("changed", (times, rids), cat="Binary")
    total = {t: pulp.lpSum(a[t].values()) for t in times}

    def previous(key, t, d):
        if t < 1:
            return 0
        return v[key][t][d] if t >= start else hist[key][d][t - 1]

    def past_z(t):
        return z[t] if t >= start else hist["z"][t - 1]

    for t in times:
        for r in rids:
            prob += (
                a[t][r] >= cfg.scenario.min_fleet_per_routing * w[t][r],
                f"C3_min_{t}_{r}",
            )
            prob += a[t][r] <= max(const["K"][r]) * w[t][r], f"C3_max_{t}_{r}"
            # C2/C3/C13 encoded exactly by route-specific admissible integer levels.
            prev = (
                (1 if init["fleet_per_routing"].get(r, 0) > 0 else 0)
                if t == 1
                else w[t - 1][r] if t > start else hist["w"][r][t - 2]
            )
            diff = changed[t][r]
            prob += diff >= w[t][r] - prev
            prob += diff >= prev - w[t][r]
            prob += diff <= w[t][r] + prev
            prob += diff <= 2 - w[t][r] - prev
            prob += z[t] >= diff
        prob += z[t] <= pulp.lpSum(changed[t].values()), f"C9_exact_{t}"
        hold = cfg.scenario.min_routing_hold_steps
        prob += (
            pulp.lpSum(past_z(j) for j in range(max(1, t - hold + 1), t + 1)) <= 1,
            f"C9_window_{t}",
        )
        prev_total = (
            a0 if t == 1 else total[t - 1] if t > start else hist["a_total"][t - 2]
        )
        prob += (
            total[t] - prev_total
            == pulp.lpSum(v["u"][t].values()) - pulp.lpSum(v["s"][t].values()),
            f"C5_{t}",
        )
        prob += pulp.lpSum(v["s"][t].values()) <= prev_total, f"C5_return_available_{t}"
        # Homogeneous fleet: no depot-transfer service is specified. Forbid artificial
        # same-step dispatch/return cycles that move ready stock into a free return pipeline.
        prob += (
            pulp.lpSum(v["u"][t].values())
            <= sum(d.u_max_tph * dt / 60 for d in cfg.depots) * direction[t],
            f"C5_dispatch_direction_{t}",
        )
        prob += (
            pulp.lpSum(v["s"][t].values()) <= fleet * (1 - direction[t]),
            f"C5_return_direction_{t}",
        )
        prob += total[t] <= min(fleet, cfg.scenario.max_fleet_total), f"C14_{t}"
        for d in cfg.depots:
            did = d.id
            prev_b = (
                init["standby_per_depot"].get(did, 0)
                if t == 1
                else previous("b", t - 1, did)
            )
            prob += (
                v["b"][t][did]
                == prev_b
                + previous("x", t - tau[did], did)
                + previous("s", t - 1 - reprep, did)
                - v["u"][t][did],
                f"C6_{t}_{did}",
            )
            prob += v["u"][t][did] <= d.u_max_tph * dt / 60, f"C7_{t}_{did}"
    for d in cfg.depots:
        quota = d.fleet_size - init["standby_per_depot"].get(d.id, 0) - online0[d.id]
        used = sum(hist.get("x", {}).get(d.id, []))
        prob += pulp.lpSum(v["x"][t][d.id] for t in times) <= quota - used, f"C8_{d.id}"
    past_used = sum(sum(vals) for vals in hist.get("x", {}).values())
    prob += (
        pulp.lpSum(v["x"][t][d] for t in times for d in dids)
        <= fleet - a0 - sum(init["standby_per_depot"].values()) - past_used,
        "C8_available_fleet",
    )
    # C10 duplicate section rows are retained as cheap expressions; bounds are deduplicated.
    F = {
        t: {
            m
            + 1: pulp.lpSum(
                topo.A[r.id][m] * 60 / r.cycle_time_min * a[t][r.id]
                for r in cfg.routings
            )
            for m in range(cfg.line.n_sections)
        }
        for t in times
    }
    for t in times:
        seen = set()
        for m in range(cfg.line.n_sections):
            key = (tuple(topo.A[r][m] for r in rids), topo.capacity_tph[m])
            if key not in seen:
                prob += F[t][m + 1] <= topo.capacity_tph[m], f"C10_{t}_{m+1}"
            seen.add(key)
        # C15 both endpoints, shared physical turnback station aggregated.
        for tb in cfg.turnbacks:
            prob += (
                pulp.lpSum(
                    60 / r.cycle_time_min * a[t][r.id]
                    for r in cfg.routings
                    if tb.station in (r.origin, r.terminus)
                )
                <= tb.capacity_tph,
                f"C15_{t}_{tb.station}",
            )
    g1 = pulp.LpVariable.dicts(
        "g1", (times, list(range(1, cfg.line.n_sections + 1))), lowBound=0
    )
    g2 = pulp.LpVariable.dicts(
        "g2", (times, list(range(1, cfg.line.n_sections + 1))), lowBound=0
    )
    rho2 = (
        cfg.scenario.crowding_rho_upper
        or cfg.line.capacity_max_pax / cfg.line.capacity_pax
    )
    for t in times:
        for m in F[t]:
            prob += (
                g1[t][m]
                >= peak_req["demand"][t - 1][m - 1]
                - cfg.scenario.crowding_rho_lower * cfg.line.capacity_pax * F[t][m],
                f"C11a_{t}_{m}",
            )
            prob += (
                g2[t][m]
                >= peak_req["demand"][t - 1][m - 1]
                - rho2 * cfg.line.capacity_pax * F[t][m],
                f"C11b_{t}_{m}",
            )
    waits = {}
    wait_parts = []
    cycles = {r.id: r.cycle_time_min for r in cfg.routings}
    for t in times:
        for i, group in enumerate(peak_req["groups"]):
            qg = peak_req["group_demand"][t - 1][i]
            if qg <= 0:
                continue
            freq = pulp.lpSum(60 / cycles[r] * a[t][r] for r in group["routes"])
            minfreq = min(
                60 / cycles[r] * min((k for k in const["K"][r] if k), default=fleet + 1)
                for r in group["routes"]
            )
            maxfreq = sum(60 / cycles[r] * max(const["K"][r]) for r in group["routes"])
            prob += freq >= minfreq, f"service_{t}_{i}"
            wait = pulp.LpVariable(f"wait_{t}_{i}", lowBound=0)
            knots = {minfreq, maxfreq}
            # Exact knots for single-route groups; geometric initial cuts for combined frequencies.
            if len(group["routes"]) == 1:
                r = group["routes"][0]
                knots.update(60 * k / cycles[r] for k in const["K"][r] if k)
            else:
                cut_intervals = max(8, 2 * len(const["K"][group["routes"][0]]))
                knots.update(
                    minfreq * (maxfreq / minfreq) ** (j / cut_intervals)
                    for j in range(cut_intervals + 1)
                )
            for j, f in enumerate(sorted(knots)):
                add_wait_cut(prob, wait, freq, f, f"wait_cut_{t}_{i}_{j}")
            waits[(t, i)] = (wait, freq, qg * dt / 60)
            wait_parts.append(qg * dt / 60 * wait)
    wait_obj = pulp.lpSum(wait_parts)
    crowd1 = pulp.lpSum(g1[t][m] for t in times for m in F[t])
    crowd2 = pulp.lpSum(g2[t][m] for t in times for m in F[t])
    km = pulp.lpSum(
        a[t][r.id] * 2 * const["lengths"][r.id] / r.cycle_time_min * dt
        for t in times
        for r in cfg.routings
    )
    hold = pulp.lpSum(
        v["b"][t][d] + pulp.lpSum(previous("x", t - j, d) for j in range(tau[d]))
        for t in times
        for d in dids
    )
    wt = cfg.scenario.weights
    objective = (
        wt["alpha"] * wait_obj / refs["wait"]
        + (wt["beta1"] * crowd1 + wt["beta2"] * crowd2) / refs["crowd"]
        + wt["gamma"] * km / refs["km"]
        + wt["delta"] * cfg.scenario.hold_cost * hold / refs["hold"]
    )
    prob += objective * 10000
    prob.objective_scale = 10000
    v.update(
        {
            "a": a,
            "w": w,
            "z": z,
            "F": F,
            "g1": g1,
            "g2": g2,
            "level": level,
            "waits": waits,
            "objective": objective,
            "times": times,
            "wait_weight": wt["alpha"] / refs["wait"],
            "online0": online0,
            "allocation_source": allocation_source,
        }
    )
    return prob, v


def apply_warm_start(*args, **kwargs):
    """保留旧接口；不再提交原实现中可能违反库存/档位的伪可行热启动。"""
