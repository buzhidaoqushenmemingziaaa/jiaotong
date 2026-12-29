# -*- coding: utf-8 -*-
"""OD 需求分配（移植自参考实现 railroll/demand.py + topology.py）。

口径与参考实现**完全一致**，这样才能把 v1.0 与 v1.1 的差异从"需求口径差异"里剥离出来。

    OD 重力模型 → 逐站上下客 → 沿方向累加得断面客流
    并按「哪些交路能全程服务该 OD 对」划分 OD 服务组

输出：
    section_flow[t][m]   断面客流（人/h）
    boardings[t][i]      车站上车人数（人/h）
    group_pax[t][g]      OD 服务组的候车人数（人/h）
    od_group[i][j]       服务组编号，-1 = 无服务
    group_routes[g]      该组由哪些交路服务

论文里这一层应由 AFC → K 短路 + Logit 分配 → OD 替换。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


# --------------------------------------------------------------------------
# 空间权重
# --------------------------------------------------------------------------


def spatial_weights(n_st, direction="inbound", cbd_scale=0.12):
    """返回 (起点权重, 讫点权重)，各自归一化。

    inbound （进城，往岗厦北 = 低站号）：起点偏外围，讫点偏市中心。
    cbd_scale > 0 时讫点用 CBD 集中型 w = exp(-x / cbd_scale)；越小越集中。
    """
    home, work = [], []
    for i in range(n_st):
        x = i / (n_st - 1)
        if cbd_scale and cbd_scale > 0:
            cbd = math.exp(-x / cbd_scale)
            sub = 0.15 + 0.85 * x ** 1.6
            h, w = (sub, cbd) if direction == "inbound" else (cbd, sub)
        elif direction == "inbound":
            h, w = 0.15 + 0.85 * x ** 1.6, 1.00 - 0.80 * x ** 1.1
        else:
            h, w = 1.00 - 0.80 * x ** 1.1, 0.15 + 0.85 * x ** 1.6
        home.append(h)
        work.append(w)
    sh, sw = sum(home), sum(work)
    return [h / sh for h in home], [w / sw for w in work]


# --------------------------------------------------------------------------
# OD 服务组
# --------------------------------------------------------------------------


@dataclass
class ODTopology:
    A: list
    common_sections: list
    route_length_km: list
    route_cycle_min: list
    group_routes: list
    od_group: list
    n_routes: int
    n_sections: int
    n_stations: int
    section_route: list          # 每区段归给「覆盖它的最短交路」
    cfg_routings: list = None    # 配置里的交路定义（regroup 用）


def build_topology(cfg):
    """由配置派生 A 矩阵与 OD 服务组。"""
    routes = cfg["routings"]
    L = cfg["line"]
    n_m = len(L["stations"]) - 1
    n_st = len(L["stations"])
    n_r = len(routes)

    A, rng, cyc, length = [], [], [], []
    for r in routes:
        o, t = r["origin"] - 1, r["terminus"] - 1
        secs = list(range(o, t))
        row = [0] * n_m
        for m in secs:
            row[m] = 1
        A.append(row)
        rng.append((o, t))
        cyc.append(r["cycle_time_min"])
        length.append(sum(L["section_length_km"][o:t]))

    common = [m for m in range(n_m) if sum(A[r][m] for r in range(n_r)) >= 2]

    # OD 服务组：能全程服务该 OD 对的交路集合
    seen, group_routes = {}, []
    od_group = [[-1] * n_st for _ in range(n_st)]
    for i in range(n_st):
        for j in range(n_st):
            if i == j:
                continue
            lo, hi = (i, j) if i < j else (j, i)
            serving = tuple(r for r, (a, b) in enumerate(rng) if a <= lo and hi <= b)
            if not serving:
                continue
            if serving not in seen:
                seen[serving] = len(group_routes)
                group_routes.append(serving)
            od_group[i][j] = seen[serving]

    # 每区段归给覆盖它的最短交路
    order = sorted(range(n_r), key=lambda r: rng[r][1] - rng[r][0])
    section_route = [next(r for r in order if A[r][m]) for m in range(n_m)]

    return ODTopology(A=A, common_sections=common, route_length_km=length,
                      route_cycle_min=cyc, group_routes=group_routes,
                      od_group=od_group, n_routes=n_r, n_sections=n_m,
                      n_stations=n_st, section_route=section_route,
                      cfg_routings=routes)


# --------------------------------------------------------------------------
# 需求
# --------------------------------------------------------------------------


@dataclass
class Demand:
    section_flow: list
    boardings: list
    alightings: list
    group_pax: list
    direction: str
    peak_section_flow: float
    od_share: list = field(default_factory=list)      # 归一化 OD 份额
    shape: list = field(default_factory=list)         # 时段形状
    peak_total: float = 0.0
    # ★ 已按 peak_section_flow_target 标定后的峰时总候车需求（人/h）。
    #   早前版本 regroup() 误用未标定的 peak_total，把候车人数放大了 1/k 倍
    #   （14 号线早高峰 k≈0.693，放大 44.2%）。目标值因分子分母同倍缩放而抵消，
    #   但 wait_raw / Wref 这些展示用的物理量是错的。见 2026-10-17 交叉审查 §5.6。
    peak_total_eff: float = 0.0


def regroup(dem, topo, keep_idx):
    """按**实际可用的交路子集**重算 OD 服务组与各组候车人数。

    ★ 必要性：若把某条交路从方案里去掉，它原本服务的 OD 对**不会消失**——
    它们会落到服务它的其余交路上（通常是全线交路）。若不重算，
    那部分乘客的等待成本会凭空消失，方案对比就失真了。
    """
    n_st = topo.n_stations
    rng = [(min(r["origin"], r["terminus"]) - 1, max(r["origin"], r["terminus"]) - 1)
           for r in topo.cfg_routings]
    seen, groups = {}, []
    od_g = [[-1] * n_st for _ in range(n_st)]
    for i in range(n_st):
        for j in range(n_st):
            if i == j:
                continue
            lo, hi = (i, j) if i < j else (j, i)
            serving = tuple(r for r in keep_idx if rng[r][0] <= lo and hi <= rng[r][1])
            if not serving:
                continue
            if serving not in seen:
                seen[serving] = len(groups)
                groups.append(serving)
            od_g[i][j] = seen[serving]
    gshare = [0.0] * len(groups)
    od = dem.od_share
    for i in range(n_st):
        for j in range(n_st):
            g = od_g[i][j]
            if g >= 0 and od:
                gshare[g] += od[i][j]
    # ★ 用标定后的峰时总量，不能用未标定的 dem.peak_total
    #   （旧写法 s * dem.peak_total * shape[t] 会丢掉 peak_section_flow_target
    #     的缩放系数 k，把候车人数放大约 1/k 倍）
    tot_eff = getattr(dem, "peak_total_eff", 0.0) or dem.peak_total
    gp = [[s * tot_eff * dem.shape[t] for s in gshare]
          for t in range(len(dem.shape))]
    return groups, gp


def build_demand(cfg, topo, peak="morning", cbd_scale=None, trip_decay=0.0):
    """OD 重力模型 → 断面客流 + 服务组候车人数。"""
    L = cfg["line"]
    n_st = len(L["stations"])
    n_m = n_st - 1
    T = cfg["scenario"]["horizon_steps"]
    dcfg = cfg["demand"]
    peak_cfg = dcfg.get("peaks", {}).get(peak, {})
    direction = peak_cfg.get("direction", "inbound")
    cs = cbd_scale if cbd_scale is not None else peak_cfg.get("cbd_scale", 0.12)
    home, work = spatial_weights(n_st, direction, cs)

    od = [[0.0] * n_st for _ in range(n_st)]
    for i in range(n_st):
        for j in range(n_st):
            if i == j:
                continue
            toward = (j < i) if direction == "inbound" else (j > i)
            if not toward:
                continue
            dist = abs(i - j)
            od[i][j] = home[i] * work[j] * (dist ** (-trip_decay) if trip_decay else 1.0)
    tot = sum(sum(r) for r in od)
    if tot <= 0:
        raise ValueError("OD 权重全为 0，检查 direction")

    board = [sum(od[i]) / tot for i in range(n_st)]
    alight = [sum(od[i][j] for i in range(n_st)) / tot for j in range(n_st)]
    n_g = len(topo.group_routes)
    gshare = [0.0] * n_g
    for i in range(n_st):
        for j in range(n_st):
            g = topo.od_group[i][j]
            if g >= 0:
                gshare[g] += od[i][j] / tot

    shape = peak_cfg.get("temporal_shape")
    if not shape:
        shape = [0.10, 0.20, 0.35, 0.55, 0.75, 0.90, 1.00, 1.00,
                 0.97, 0.90, 0.78, 0.62, 0.45, 0.30, 0.18, 0.10]
    shape = (shape * (T // len(shape) + 1))[:T]
    peak_total = peak_cfg.get("peak_total_pax_per_hour", 96000.0)

    sf = [[0.0] * n_m for _ in range(T)]
    bd = [[0.0] * n_st for _ in range(T)]
    al = [[0.0] * n_st for _ in range(T)]
    gp = [[0.0] * n_g for _ in range(T)]
    for t in range(T):
        q = peak_total * shape[t]
        b = [x * q for x in board]
        a = [x * q for x in alight]
        bd[t], al[t] = b, a
        gp[t] = [x * q for x in gshare]
        if direction == "inbound":
            onboard = 0.0
            for m in range(n_m - 1, -1, -1):
                onboard += b[m + 1] - a[m + 1]
                sf[t][m] = max(0.0, onboard)
        else:
            onboard = 0.0
            for m in range(n_m):
                onboard += b[m] - a[m]
                sf[t][m] = max(0.0, onboard)

    p = max(max(r) for r in sf)
    target = peak_cfg.get("peak_section_flow_target", 0.0)
    if target and p > 0:
        k = target / p
        sf = [[v * k for v in r] for r in sf]
        bd = [[v * k for v in r] for r in bd]
        al = [[v * k for v in r] for r in al]
        gp = [[v * k for v in r] for r in gp]
        p = target
    od_share = [[od[i][j] / tot for j in range(n_st)] for i in range(n_st)]
    # 峰时总候车需求（已含标定系数 k）——regroup() 必须用它，不能用 peak_total
    tp = max(range(T), key=lambda t: sum(gp[t]))
    peak_total_eff = sum(gp[tp])
    return Demand(section_flow=sf, boardings=bd, alightings=al, group_pax=gp,
                  direction=direction, peak_section_flow=p,
                  od_share=od_share, shape=shape, peak_total=peak_total,
                  peak_total_eff=peak_total_eff)
