# -*- coding: utf-8 -*-
"""求解前参数校验（参数清单 §6 的五项公式）。

对应错误码：E2001–E2005（接口契约 §7）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import math
from .specs import CaseConfig, ConfigError
from .topology import build_topology


@dataclass
class ValidateReport:
    passed: bool
    items: list[dict] = field(default_factory=list)

    @property
    def pass_(self) -> bool:
        return self.passed

    def as_dict(self) -> dict:
        return {"pass": self.passed, "items": self.items}


def _item(code: str, name: str, passed: bool, detail: str = "") -> dict:
    return {"code": code, "name": name, "pass": passed, "detail": detail}


def validate_config(cfg: CaseConfig) -> ValidateReport:
    validate_values(cfg)
    items: list[dict] = []
    topo = build_topology(cfg)
    n_sections = cfg.line.n_sections

    # V1 交路覆盖
    uncovered = [
        m
        for m in range(1, n_sections + 1)
        if sum(topo.A[r.id][m - 1] for r in cfg.routings) == 0
    ]
    items.append(
        _item(
            "E2001",
            "V1 交路覆盖",
            not uncovered,
            "" if not uncovered else f"未覆盖区段：{uncovered}",
        )
    )

    # V2 折返可行性
    bad_turnback = [
        r.id
        for r in cfg.routings
        if r.origin not in topo.turnback_set or r.terminus not in topo.turnback_set
    ]
    items.append(
        _item(
            "E2002",
            "V2 折返可行性",
            not bad_turnback,
            "" if not bad_turnback else f"端点不可折返的交路：{bad_turnback}",
        )
    )

    # V3 车底数充足
    fleet = sum(d.fleet_size for d in cfg.depots)
    plans = cfg.scenario.target_peak_plan
    v3_fail: list[str] = []
    for peak, plan in plans.items():
        a_peak = sum(plan.values())
        reserve = fleet - a_peak
        if fleet < a_peak:
            v3_fail.append(f"{peak}: 配属 {fleet} < 高峰在线 {a_peak}")
        if fleet and reserve / fleet < 0.10:
            v3_fail.append(f"{peak}: 备用率 {reserve / fleet:.0%} < 10%")
        bad = [
            rid
            for rid, v in plan.items()
            if v != 0
            and (
                v < cfg.scenario.min_fleet_per_routing
                or v % cfg.scenario.fleet_step != 0
            )
        ]
        if bad:
            v3_fail.append(f"{peak}: 交路车底不合档位/下限：{bad}")
    items.append(_item("E2003", "V3 车底数充足", not v3_fail, "; ".join(v3_fail)))

    # V4 区段能力自洽
    v4_fail: list[str] = []
    for peak, plan in plans.items():
        for m in range(1, n_sections + 1):
            flow = sum(
                topo.A[r.id][m - 1] * 60.0 * plan.get(r.id, 0) / r.cycle_time_min
                for r in cfg.routings
            )
            if flow > topo.capacity_tph[m - 1] + 1e-9:
                v4_fail.append(
                    f"{peak} 区段 m={m}: 流 {flow:.1f} > 能力 {topo.capacity_tph[m - 1]:.1f}"
                )
    items.append(_item("E2004", "V4 区段能力自洽", not v4_fail, "; ".join(v4_fail)))

    # V5 时段范围自洽
    from .model_core import effective_tau

    tau_max = max(effective_tau(cfg).values(), default=0)
    v5_ok = cfg.scenario.horizon_steps >= tau_max + 1
    items.append(
        _item(
            "E2005",
            "V5 时段范围自洽",
            v5_ok,
            f"|T|={cfg.scenario.horizon_steps}, τ_max+1={tau_max + 1}",
        )
    )

    available = fleet - cfg.scenario.n_maint
    sc_max = cfg.scenario.max_fleet_total
    v6 = []
    v7 = []
    v8 = []
    cap = {x.station: x.capacity_tph for x in cfg.turnbacks}
    from .model_core import initial_allocation

    for peak in cfg.scenario.peaks:
        init = cfg.scenario.initial[peak]
        a0 = sum(init["fleet_per_routing"].values())
        b0 = sum(init["standby_per_depot"].values())
        if (
            a0 + b0 > available
            or a0 > sc_max
            or sum(plans.get(peak, {}).values()) > min(available, sc_max)
        ):
            v6.append(peak)
        if cfg.scenario.b_init_total is not None and b0 != cfg.scenario.b_init_total:
            v8.append(peak)
        for d in cfg.depots:
            if init["standby_per_depot"].get(d.id, 0) > d.fleet_size:
                v8.append(d.id)
        allocation, _ = initial_allocation(cfg, peak)
        if any(
            allocation[d.id] + init["standby_per_depot"].get(d.id, 0) > d.fleet_size
            for d in cfg.depots
        ):
            v8.append(peak + ":online_per_depot")
        for plan in (plans.get(peak, {}), init["fleet_per_routing"]):
            for station, limit in cap.items():
                flow = sum(
                    60 * plan.get(r.id, 0) / r.cycle_time_min
                    for r in cfg.routings
                    if station in (r.origin, r.terminus)
                )
                if flow > limit + 1e-8:
                    v7.append(f"{peak}:station={station}")
    items.append(_item("E2006", "V6 可用车底与初始总量", not v6, str(v6)))
    items.append(_item("E2007", "V7 折返能力", not v7, str(v7)))
    items.append(_item("E2008", "V8 初始待班口径", not v8, str(v8)))
    return ValidateReport(passed=all(item["pass"] for item in items), items=items)


def validate_values(cfg):
    sc = cfg.scenario

    def require(ok, msg, code="E1003"):
        if not ok:
            raise ConfigError(code, msg)

    for name, value in (
        ("decision_period_min", sc.decision_period_min),
        ("horizon_steps", sc.horizon_steps),
        ("min_routing_hold_steps", sc.min_routing_hold_steps),
        ("min_fleet_per_routing", sc.min_fleet_per_routing),
        ("fleet_step", sc.fleet_step),
        ("max_fleet_total", sc.max_fleet_total),
    ):
        require(math.isfinite(value) and value > 0, name + " 必须为正数")
    require(sc.hold_cost is not None, "hold_cost 为 null，请明确指定正成本", "E1004")
    require(
        math.isfinite(sc.hold_cost) and sc.hold_cost > 0,
        "hold_cost 必须为正有限数",
        "E1004",
    )
    require(sc.reprep_steps >= 0 and sc.n_maint >= 0, "reprep_steps/n_maint 不能为负")
    require(
        cfg.demand.source in ("inline", "synthetic", "csv"), "不支持的 demand.source"
    )
    require(sc.peaks and len(set(sc.peaks)) == len(sc.peaks), "peaks 不能为空或重复")
    require(
        cfg.routings and cfg.depots and cfg.line.n_sections > 0,
        "至少需要一个交路、车场和区段",
    )
    require(
        set(sc.weights) == {"alpha", "beta1", "beta2", "gamma", "delta"},
        "weights 必须包含五项",
    )
    require(
        all(math.isfinite(v) and v >= 0 for v in sc.weights.values())
        and sum(sc.weights.values()) > 0,
        "权重须非负有限且不能全零",
    )
    require(sc.weights["beta2"] >= sc.weights["beta1"], "beta2 应不小于 beta1")
    require(
        cfg.line.capacity_pax > 0
        and cfg.line.capacity_max_pax >= cfg.line.capacity_pax,
        "载客定员不合法",
    )
    require(
        sc.crowding_rho_lower > 0
        and (
            sc.crowding_rho_upper is None
            or sc.crowding_rho_upper > sc.crowding_rho_lower
        ),
        "拥挤断点顺序不合法",
    )
    for values in (
        cfg.line.section_length_km,
        cfg.line.section_speed_limit_kmh,
        cfg.line.run_time_min,
    ):
        require(
            all(math.isfinite(x) and x > 0 for x in values), "区段参数必须为正有限数"
        )
    require(
        all(math.isfinite(x) and x >= 0 for x in cfg.line.dwell_time_s),
        "停站时间必须非负有限",
    )
    require(
        abs(sum(cfg.line.section_length_km) - cfg.line.total_length_km) < 1e-3,
        "线路长度与区段和不一致",
    )
    hw = cfg.line.min_headway_s
    require(
        all(
            isinstance(hw[k], (float, int)) and math.isfinite(hw[k]) and hw[k] > 0
            for k in ("shared", "exclusive")
        ),
        "追踪间隔必须为正有限数",
    )
    require(
        isinstance(hw["shared_sections"], list)
        and all(
            isinstance(x, int) and 1 <= x <= cfg.line.n_sections
            for x in hw["shared_sections"]
        ),
        "shared_sections 区段越界",
    )
    rids = {r.id for r in cfg.routings}
    dids = {d.id for d in cfg.depots}
    require(
        len(rids) == len(cfg.routings) and len(dids) == len(cfg.depots),
        "交路/车场 id 不得重复",
    )
    for r in cfg.routings:
        require(
            math.isfinite(r.cycle_time_min) and r.cycle_time_min > 0,
            "交路周期必须为正有限数",
        )
    for tb in cfg.turnbacks:
        require(
            math.isfinite(tb.capacity_tph) and tb.capacity_tph > 0,
            "折返能力必须为正有限数",
        )
    for d in cfg.depots:
        require(
            d.fleet_size >= 0 and math.isfinite(d.u_max_tph) and d.u_max_tph >= 0,
            "配属/出库能力不可为负",
        )
        require(d.tau_steps is None or d.tau_steps >= 0, "tau_steps 不可为负")
        require(
            d.tau_min is None or math.isfinite(d.tau_min) and d.tau_min >= 0,
            "tau_min 不合法",
        )
        if d.tau_steps is not None and d.tau_min is not None:
            require(
                d.tau_steps == math.ceil(d.tau_min / sc.decision_period_min),
                "tau_steps 与 tau_min 不一致",
            )
    for peak in sc.peaks:
        require(peak in sc.initial, "缺少峰初始条件 " + peak, "E1001")
        require(peak in sc.target_peak_plan, "缺少目标高峰方案 " + peak, "E1001")
        require(set(sc.target_peak_plan[peak]) <= rids, "目标方案引用未知交路")
        init = sc.initial[peak]
        require(
            set(init["fleet_per_routing"]) <= rids
            and set(init["standby_per_depot"]) <= dids,
            "初始条件引用未知 id",
        )
        require(
            all(v >= 0 for v in init["standby_per_depot"].values()), "初始待班不可为负"
        )
        require(
            all(
                v == 0 or v >= sc.min_fleet_per_routing and v % sc.fleet_step == 0
                for v in init["fleet_per_routing"].values()
            ),
            "初始在线数不满足档位/最小值",
        )
