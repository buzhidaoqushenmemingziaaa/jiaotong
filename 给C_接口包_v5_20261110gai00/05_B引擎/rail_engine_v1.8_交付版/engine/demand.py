"""需求加载与 D 方预测接口。引擎不生成随机预测；实验夹具在 experiments/。"""

from __future__ import annotations
import csv
import math
from pathlib import Path
from .specs import ConfigError


def matrix(value, rows, cols, name):
    if not isinstance(value, (list, tuple)) or len(value) != rows:
        raise ConfigError("E1002", f"{name} 应为 {rows}×{cols} 数组")
    out = []
    for row in value:
        if not isinstance(row, (list, tuple)) or len(row) != cols:
            raise ConfigError("E1002", f"{name} 每行应有 {cols} 列")
        try:
            vals = [float(v) for v in row]
        except (TypeError, ValueError) as exc:
            raise ConfigError("E1002", f"{name} 含非数值") from exc
        if any(not math.isfinite(v) or v < 0 for v in vals):
            raise ConfigError("E1002", f"{name} 必须非负且有限")
        out.append(vals)
    return out


def load_demand(path):
    if isinstance(path, dict):
        return path
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            header = next(reader)
            cols = len(header) - 1
            if [x.strip() for x in header] != ["t"] + [
                f"sec{i}" for i in range(1, cols + 1)
            ]:
                raise ValueError("表头应为 t,sec1,...,secM")
            rows = [row for row in reader if row]
            if not rows or any(len(row) != cols + 1 for row in rows):
                raise ValueError("行宽不一致或数据为空")
            times = [float(row[0]) for row in rows]
            if times != list(range(1, len(rows) + 1)):
                raise ValueError("t 必须连续从 1 开始，不可重复、跳号或含小数")
            values = matrix([row[1:] for row in rows], len(rows), cols, "CSV")
            return {
                "t": list(range(1, len(rows) + 1)),
                "section_flow_pax_per_h": values,
            }
    except (OSError, ValueError, StopIteration, UnicodeError) as exc:
        raise ConfigError("E1002", f"无法读取客流 CSV：{exc}") from exc


def trapezoid_factors(cfg, peak=None):
    h = cfg.scenario.horizon_steps
    pp = cfg.demand.profile_params
    shape = pp.get("temporal_shape")
    if isinstance(shape, dict):
        if peak not in shape:
            raise ConfigError("E1002", f"temporal_shape 缺少峰 {peak}")
        shape = shape[peak]
    if shape is not None:
        return [row[0] for row in matrix([[v] for v in shape], h, 1, "temporal_shape")]
    up, plateau, down = [
        pp.get(k, 0) for k in ("ramp_up_steps", "plateau_steps", "ramp_down_steps")
    ]
    if not pp:
        return [1.0] * h
    if (
        any(not isinstance(v, int) or v < 0 for v in (up, plateau, down))
        or up + plateau + down != h
    ):
        raise ConfigError("E1002", "梯形各阶段步数之和必须等于 horizon_steps")

    def ramp(a, b, n):
        return [b] if n == 1 else [a + (b - a) * i / (n - 1) for i in range(n)]

    return ramp(0.45, 1.0, up) + [1.0] * plateau + ramp(1.0, 0.35, down)


def prepare_demand(cfg, peak, seed=0):
    h, m = cfg.scenario.horizon_steps, cfg.line.n_sections
    if cfg.demand.source == "csv":
        if not cfg.demand.path:
            raise ConfigError("E1001", "demand.source=csv 时必须给 path")
        q = load_demand(cfg.demand.path)["section_flow_pax_per_h"]
    else:
        profile = matrix(
            [cfg.demand.section_flow_peak_pax_per_h.get(peak)], 1, m, "断面高峰客流"
        )[0]
        q = [[v * f for v in profile] for f in trapezoid_factors(cfg, peak)]
    q = matrix(q, h, m, "真实客流")
    return {"true": q, "forecast": [row[:] for row in q]}


def service_groups(cfg, topo):
    """按能全程服务 OD 的交路集合分组，排序固定且与线路名称无关。"""
    if cfg.demand.service_groups:
        groups = cfg.demand.service_groups
        ids = {r.id for r in cfg.routings}
        if any(not g.get("routes") or not set(g["routes"]) <= ids for g in groups):
            raise ConfigError("E1003", "service_groups.routes 含未知交路或空集合")
        if len({g["id"] for g in groups}) != len(groups):
            raise ConfigError("E1003", "服务组 id 重复")
        return groups
    groups = set()
    for i in range(1, cfg.line.n_stations):
        for j in range(i + 1, cfg.line.n_stations + 1):
            eligible = tuple(
                r.id for r in cfg.routings if r.origin <= i and j <= r.terminus
            )
            if eligible:
                groups.add(eligible)
    return [
        {"id": f"group_{i+1}", "routes": list(r)}
        for i, r in enumerate(sorted(groups, key=lambda x: (len(x), x)))
    ]


def proxy_groups(cfg, topo, groups, q):
    """无 OD 时的显式断面代理，仅适用于嵌套组，不能声称是真实上车人数。"""
    sets = [set(g["routes"]) for g in groups]
    if any(not (a <= b or b <= a) for a in sets for b in sets):
        raise ConfigError(
            "E1002", "非嵌套线路须提供 demand.group_flow_pax_per_h 及 service_groups"
        )
    out = []
    for row in q:
        vals = [0.0] * len(groups)
        for i in sorted(range(len(groups)), key=lambda i: len(sets[i])):
            sections = [
                m
                for m in range(cfg.line.n_sections)
                if {r.id for r in cfg.routings if topo.A[r.id][m]} == sets[i]
            ]
            total = max((row[m] for m in sections), default=0.0)
            vals[i] = max(
                0.0,
                total - sum(vals[j] for j in range(len(groups)) if sets[j] < sets[i]),
            )
        out.append(vals)
    return out


def prepare_inputs(cfg, topo, peak, forecast, mode):
    q = prepare_demand(cfg, peak)["true"]
    groups = service_groups(cfg, topo)
    rawg = cfg.demand.group_flow_pax_per_h.get(peak)
    proxy = rawg is None
    qg = (
        proxy_groups(cfg, topo, groups, q)
        if proxy
        else matrix(rawg, len(q), len(groups), "真实服务组客流")
    )
    messages = []
    if proxy:
        messages.append(
            "W_GROUP_PROXY: 未提供 OD 服务组真实上车率，使用嵌套断面差额代理；不能据此声称复现 A 的 OD 黄金基准。"
        )
    forecast = {} if forecast is None else forecast
    if not isinstance(forecast, dict):
        raise ConfigError("E1003", "forecast 必须是 dict 或 None")
    if forecast and "q" not in forecast and not forecast.get("at"):
        messages.append(
            "W_FORECAST_METADATA_ONLY: forecast 只有 mape/seed 等元数据，没有预测数组；按契约使用真值，不在引擎内制造误差。"
        )
    if forecast.get("at") and mode != "rolling":
        raise ConfigError("E1003", "forecast.at 仅用于 rolling 模式")

    def parse(block):
        qhat = matrix(block.get("q", q), len(q), cfg.line.n_sections, "forecast.q")
        if "qg" in block:
            gh = matrix(block["qg"], len(q), len(groups), "forecast.qg")
        elif proxy:
            gh = proxy_groups(cfg, topo, groups, qhat)
        elif qhat == q:
            gh = qg
        else:
            raise ConfigError(
                "E1002", "有真实服务组数据时，非完美预测须同时提供 forecast.qg"
            )
        return {"q": qhat, "qg": gh}

    initial = parse(forecast)
    updates = {}
    for key, block in forecast.get("at", {}).items():
        try:
            t = int(key)
        except (ValueError, TypeError) as exc:
            raise ConfigError("E1003", "forecast.at 索引须为 0 起整数") from exc
        if (
            str(t) != str(key)
            or not 0 <= t < len(q)
            or not isinstance(block, dict)
            or "q" not in block
        ):
            raise ConfigError(
                "E1002", "forecast.at[t0] 须给全时域 [T][M] 预测数组且索引不越界"
            )
        updates[t] = parse(block)
    return {
        "true": q,
        "true_groups": qg,
        "groups": groups,
        "initial": initial,
        "updates": updates,
        "messages": messages,
        "group_source": "section_proxy" if proxy else "provided",
        "metadata": {k: forecast.get(k) for k in ("mape", "seed")},
    }
