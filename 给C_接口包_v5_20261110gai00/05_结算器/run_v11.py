# -*- coding: utf-8 -*-
"""v1.1 模型的最小可运行实现（PuLP + CBC）。

按《模型规范》v1.1 建 C1–C15 与目标函数，用于验证修订后的结果。
不是交付代码——B 的实现应以《接口契约》为准。这个脚本的作用是：
**把 v1.0 → v1.1 的修订在数值上看出来。**

用法:
    python run_v11.py --config handover/line14.json
    python run_v11.py --config handover/line14.json --tau 2
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time
import re

import pulp

import od_demand

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ==========================================================================


class Case:
    def __init__(self, cfg, peak="morning", cbd_scale=None, headway_scale=1.0):
        self.cfg = cfg
        self.peak = peak
        L, sc = cfg["line"], cfg["scenario"]
        self.stations = L["stations"]
        self.N = len(self.stations)
        self.M = self.N - 1
        self.T = sc["horizon_steps"]
        self.dt = sc["decision_period_min"]
        self.C = L["capacity_pax"]
        self.Cmax = L["capacity_max_pax"]
        self.rho1 = sc["crowding_rho_lower"]
        self.rho2 = sc["crowding_rho_upper"]
        self.routes = cfg["routings"]
        self.R = [r["id"] for r in self.routes]
        self.depots = cfg["depots"]
        self.D = [d["id"] for d in self.depots]
        self.n_avail = sum(d["fleet_size"] for d in self.depots)
        self.a_max = sc["max_fleet_total"]
        self.g = sc["fleet_step"]
        self.a_min = sc["min_fleet_per_routing"]
        self.dmin = sc["min_routing_hold_steps"]
        self.reprep = sc.get("reprep_steps", 0)
        self.tau = {d["id"]: (d.get("tau_steps") or 0) for d in self.depots}
        self.U_step = {d["id"]: d["u_max_tph"] * self.dt / 60.0 for d in self.depots}
        self.n_d = {d["id"]: d["fleet_size"] for d in self.depots}
        self.h_min = {m: (L["min_headway_s"]["shared"] if (m + 1) in
                          L["min_headway_s"]["shared_sections"]
                          else L["min_headway_s"]["exclusive"])
                      for m in range(self.M)}
        self.Tcyc = {r["id"]: r["cycle_time_min"] for r in self.routes}
        # 交路自身里程（规范 §2.6）
        self.Lr = {}
        for r in self.routes:
            o, t = r["origin"] - 1, r["terminus"] - 1
            self.Lr[r["id"]] = sum(L["section_length_km"][o:t])
        # 折返能力
        tb = {t["station"]: t for t in cfg["turnbacks"]}
        self.Cap = {r["id"]: tb[r["terminus"]]["capacity_tph"] for r in self.routes}
        # A 矩阵（区段 0..M-1）
        self.A = {r["id"]: [1 if r["origin"] - 1 <= m < r["terminus"] - 1 else 0
                            for m in range(self.M)] for r in self.routes}
        # 各交路的档位集合 Kr（规范 §8：按折返能力取上界）
        self.Kr = {}
        for r in self.routes:
            cap_ub = int(self.Cap[r["id"]] * self.Tcyc[r["id"]] / 60.0)
            ub = min(self.a_max, cap_ub)
            self.Kr[r["id"]] = list(range(0, ub + 1, self.g))
        # 初始状态
        ini = sc["initial"][peak]
        self.a0 = {r: ini["fleet_per_routing"].get(r, 0) for r in self.R}
        self.b0 = {d: ini["standby_per_depot"].get(d, 0) for d in self.D}
        # ★ v1.3：完整初始库存分解（规范 C8）
        #    n_d = m_d + A⁰_d + b⁰_d + P⁰_d + E⁰_d + I⁰_d
        #    x 只能消耗 I⁰_d（初始休眠且可新唤醒）。
        #    旧写法 Σx ≤ n_d − b⁰_d 漏扣初始在线 A⁰_d、检修 m_d、准备中 P⁰_d、整备中 E⁰_d,
        #    会高估可唤醒数（14 号线早高峰：39 vs 正确 33）。
        self.M_d = {d: int((sc.get("maintenance_reserve_per_depot") or {}).get(d, 0))
                    for d in self.D}
        self.P0 = {d: int((sc.get("preparing_per_depot") or {}).get(d, 0))
                   for d in self.D}
        self.E0 = {d: int((sc.get("maintaining_per_depot") or {}).get(d, 0))
                   for d in self.D}
        # A⁰_d：配置可直接给；未给时按各车场出段能力 u_max 分摊（最大余数法）
        _a0_tot = sum(self.a0.values())
        _ex = (ini.get("initial_online_per_depot")
               or sc.get("initial_online_per_depot") or {})
        if _ex:
            self.A0 = {d: int(_ex.get(d, 0)) for d in self.D}
        else:
            w = {d["id"]: d["u_max_tph"] for d in self.depots}
            sw = sum(w.values()) or 1
            raw = {d: _a0_tot * w[d] / sw for d in self.D}
            self.A0 = {d: int(v) for d, v in raw.items()}
            rem = _a0_tot - sum(self.A0.values())
            for d in sorted(raw, key=lambda x: raw[x] - int(raw[x]), reverse=True)[:rem]:
                self.A0[d] += 1
        self.I0 = {d: self.n_d[d] - self.M_d[d] - self.A0[d] - self.b0[d]
                   - self.P0[d] - self.E0[d] for d in self.D}
        _sum_a0 = sum(self.A0.values())
        if _sum_a0 != _a0_tot:
            raise SystemExit(f"配置错误：Σ_d A⁰_d = {_sum_a0} 与 Σ_r a⁰_r = {_a0_tot} 不符")
        if any(v < 0 for v in self.I0.values()):
            raise SystemExit(f"配置错误：初始休眠 I⁰ 为负 {self.I0}")
        # 需求：OD 重力模型（移植自参考实现，口径完全一致）
        import od_demand
        self.topo = od_demand.build_topology(cfg)
        self.dem = od_demand.build_demand(cfg, self.topo, peak=peak,
                                          cbd_scale=cbd_scale)
        self.cbd_scale = (cbd_scale if cbd_scale is not None
                          else cfg["demand"].get("peaks", {})
                          .get(peak, {}).get("cbd_scale", 0.12))
        # headway_scale < 1 表示放宽最小追踪间隔（用于诊断共线段能力是否卡住小交路）
        if headway_scale != 1.0:
            self.h_min = {m: v * headway_scale for m, v in self.h_min.items()}
        self.group_pax = self.dem.group_pax
        self.q_hat = self.dem.section_flow
        self.groups = [{"name": "G%d" % gi, "idx": gi,
                        "routes": [self.R[r] for r in rset]}
                       for gi, rset in enumerate(self.topo.group_routes)]
        # 各交路独占车站（route 口径与出图用）
        self.excl = {r["id"]: [] for r in self.routes}
        served = {}
        for ri, r in enumerate(self.routes):
            for s in range(r["origin"] - 1, r["terminus"]):
                served.setdefault(s, []).append(ri)
        for s, rs in served.items():
            short = min(rs, key=lambda ri: self.routes[ri]["terminus"]
                        - self.routes[ri]["origin"])
            self.excl[self.routes[short]["id"]].append(s)
        # 权重
        w = sc["weights"]
        self.alpha = w["alpha"]
        self.beta1 = w.get("beta1", 0.15)
        self.beta2 = w.get("beta2", 0.25)
        self.gamma = w["gamma"]
        self.delta = w["delta"]
        # ★ 显式 0 与缺失要分开：`or 1.0` 会把合法的零成本消融改成 1.0
        _hc = sc.get("hold_cost")
        self.c_hold = 1.0 if _hc is None else float(_hc)

    def _shape(self, t, p):
        a, b, c = p["ramp_up_steps"], p["plateau_steps"], p["ramp_down_steps"]
        if t < a:
            return 0.45 + 0.55 * (t + 1) / max(1, a)
        if t < a + b:
            return 1.0
        k = t - a - b
        return max(0.30, 1.0 - 0.70 * (k + 1) / max(1, c))


# ==========================================================================


def state_audit(case, r):
    """全状态守恒审计（规范 C8 末段）。

        在线 + 待班 + 准备中 + 整备中 + 剩余休眠 == Σ_d (n_d − m_d)

    准备中 = 最近 τ 步内被唤醒、尚未到达可上线时点的车
    整备中 = 最近 (1+t_reprep) 步内回段、尚未回到待班池的车
    剩余休眠 = I⁰ 合计 − 累计已唤醒
    """
    c = case
    tau_r = r.get("tau") or c.tau      # ★ 用本次求解实际生效的 τ，不是配置里的
    tot = sum(c.n_d[d] - c.M_d[d] for d in c.D)
    rows = []
    xcum = 0
    for t in range(c.T):
        xcum += sum(r["x"][d][t] for d in c.D)
        # 初始准备中/整备中的任务：本版没有逐笔到达序列，
        # 保守地视为整个窗内都未完成（因此始终计入在途，守恒才成立）
        prep = sum(c.P0.values()) + sum(
            r["x"][d][tp] for d in c.D
            for tp in range(max(0, t - tau_r[d] + 1), t + 1))
        rep = sum(c.E0.values()) + sum(
            r["s"][d][tp] for d in c.D
            for tp in range(max(0, t - c.reprep), t + 1))
        dorm = sum(c.I0.values()) - xcum
        lhs = (r["atot"][t] + sum(r["b"][d][t] for d in c.D)
               + prep + rep + dorm)
        rows.append((t + 1, r["atot"][t], sum(r["b"][d][t] for d in c.D),
                     prep, rep, dorm, lhs - tot))
    worst = max(abs(x[-1]) for x in rows)
    return {"ok": worst < 1e-6, "worst": worst, "rows": rows, "total": tot}


def norm_refs(case):
    """归一化基准。

    ★ 必须用**全交路集合**计算，不能按变体各自算——
      否则去掉一条交路会同时改变它的基准值，变体之间就不可比了。
      （早期版本按变体算 Kmref，导致「仅全线」的车公里项被相对放大，
        嵌套增益被虚高到 17%；修正后真实的增益小得多。）

    solve() 与 rolling.py 的结算必须共用这一份，否则两者的目标值不可比。
    """
    c = case
    _ag, _agp = od_demand.regroup(c.dem, c.topo, list(range(len(c.routes))))
    W = sum(_agp[t][g] * (c.dt / 60.0)
            * (max(c.Tcyc[c.R[r]] for r in _ag[g]) / max(1, c.a_min)) / 120.0
            for t in range(c.T) for g in range(len(_ag))) or 1.0
    K = sum(max(c.Kr[r]) * (2.0 * c.Lr[r] / c.Tcyc[r]) * c.dt * c.T
            for r in c.R) or 1.0
    C = sum(sum(c.q_hat[t]) for t in range(c.T)) or 1.0
    H = c.T * c.n_avail or 1.0
    return {"W": W, "C": C, "K": K, "H": H}


def solve(case: Case, time_limit=120, msg=False, q_arr=None, qg_arr=None,
          t_start=0, fixed=None, refs=None, **over):
    """求解。默认（t_start=0）为**单期全时域**优化，行为与旧版完全一致。

    滚动时域支持（新增，默认不启用）：
        q_arr   [T][M]  断面客流，用于拥挤缺口 C11（默认 case.q_hat）
        qg_arr  [T][ng] 各 OD 服务组候车人数，用于等待成本（默认 OD 分组值）
        t_start int     从第 t_start 步开始优化；之前的步视为**已执行**（已知常数）
        fixed   dict    已执行的决策 {"a":{rid:[T]},"x":{d:[T]},
                                     "u":{d:[T]},"s":{d:[T]},"b":{d:[T]}}

    **over 可覆盖：taus(步)、u_scale、routes(交路子集)。
    """
    c = case
    fixed = fixed or {}
    Q = q_arr if q_arr is not None else c.q_hat
    TS = list(range(t_start, c.T))
    routes = [r for r in c.routes if r["id"] in (over.get("routes") or c.R)]
    rid = [r["id"] for r in routes]
    A = {r["id"]: c.A[r["id"]] for r in routes}
    Tcyc = {r["id"]: c.Tcyc[r["id"]] for r in routes}
    Kr = {r["id"]: c.Kr[r["id"]] for r in routes}
    Lr = {r["id"]: c.Lr[r["id"]] for r in routes}
    Cap = {r["id"]: c.Cap[r["id"]] for r in routes}
    tau = dict(c.tau)
    if "taus" in over:
        tau = {d: over["taus"] for d in c.D}
    Ust = dict(c.U_step)
    if "u_scale" in over:
        Ust = {d: v * over["u_scale"] for d, v in Ust.items()}
    # 折返资源：站号 → 使用它的交路；能力取该站 capacity_tph
    _tb = {t["station"]: t["capacity_tph"] for t in c.cfg["turnbacks"]}
    RES, RES_CAP = {}, {}
    for r in routes:
        for st in {r["origin"], r["terminus"]}:
            RES.setdefault(st, []).append(r["id"])
    for st in RES:
        RES_CAP[st] = _tb.get(st, 1e9)

    # ---- OD 服务组：组内乘客共享合并发车频率 ----
    # ★ 必须按**实际可用的交路子集**重算分组：
    #   去掉某条交路后，它服务的 OD 对不会消失，会落到其余交路上。
    #   不重算的话，那部分乘客的等待成本会凭空消失，方案对比失真。
    keep_idx = [i for i, r in enumerate(c.routes) if r["id"] in rid]
    gsets, gpax = od_demand.regroup(c.dem, c.topo, keep_idx)
    groups = [{"name": "G%d" % gi, "idx": gi,
               "routes": [c.R[r] for r in rset]} for gi, rset in enumerate(gsets)]
    if qg_arr is not None:
        gpax = qg_arr
    qg = {(t, g["name"]): gpax[t][g["idx"]] for t in range(c.T) for g in groups}
    # 1/F 的切线点（F 单位：列/min）
    TANG = [0.04, 0.06, 0.09, 0.13, 0.18, 0.25, 0.35, 0.50, 0.70, 1.00]

    # 归一化基准（与 rolling.py 的结算共用同一份）
    # ★ refs 可由外部注入：让 A 的**优化目标**与 B 使用同一套基准，
    #   而不只是事后结算对齐（2026-11-08 评审要求）。
    _rf = refs if refs is not None else norm_refs(c)
    Wref, Crewf, Kmref, Holdref = _rf["W"], _rf["C"], _rf["K"], _rf["H"]

    p = pulp.LpProblem("rail_v11", pulp.LpMinimize)

    # ---- 已执行步（t < t_start）的决策，作为常数 ----
    def _fix(key, d_or_rid, t, default):
        seq = (fixed.get(key) or {}).get(d_or_rid)
        return int(seq[t]) if seq is not None and t >= 0 else default

    a_fix = {(t, x): _fix("a", x, t, 0) for t in range(t_start) for x in rid}
    x_fix = {(t, d): _fix("x", d, t, 0) for t in range(t_start) for d in c.D}
    u_fix = {(t, d): _fix("u", d, t, 0) for t in range(t_start) for d in c.D}
    s_fix = {(t, d): _fix("s", d, t, 0) for t in range(t_start) for d in c.D}
    b_fix = {(t, d): _fix("b", d, t, c.b0[d] if t == 0 else 0)
             for t in range(t_start) for d in c.D}
    atot_fix = {t: sum(a_fix[(t, x)] for x in rid) for t in range(t_start)}
    # z 只有下界、无成本；已执行段的 z 按 w 的真实变化定义
    z_fix = {t: (1 if t > 0 and any(
        (fixed.get("w") or {}).get(x, [0] * c.T)[t]
        != (fixed.get("w") or {}).get(x, [0] * c.T)[t - 1] for x in rid) else 0)
        for t in range(t_start)}

    lam = {(t, r["id"], k): pulp.LpVariable(f"lam_{t}_{r['id']}_{k}", cat="Binary")
           for t in TS for r in routes for k in Kr[r["id"]]}
    av = {(t, r["id"]): pulp.LpVariable(f"a_{t}_{r['id']}", lowBound=0, cat="Integer")
          for t in TS for r in routes}
    wv = {(t, r["id"]): pulp.LpVariable(f"w_{t}_{r['id']}", cat="Binary")
          for t in TS for r in routes}
    zv = {t: pulp.LpVariable(f"z_{t}", cat="Binary") for t in TS}
    xv = {(t, d): pulp.LpVariable(f"x_{t}_{d}", lowBound=0, cat="Integer")
          for t in TS for d in c.D}
    uv = {(t, d): pulp.LpVariable(f"u_{t}_{d}", lowBound=0, cat="Integer")
          for t in TS for d in c.D}
    bv = {(t, d): pulp.LpVariable(f"b_{t}_{d}", lowBound=0, cat="Integer")
          for t in TS for d in c.D}
    sv = {(t, d): pulp.LpVariable(f"s_{t}_{d}", lowBound=0, cat="Integer")
          for t in TS for d in c.D}
    atot = {t: pulp.LpVariable(f"atot_{t}", lowBound=0) for t in TS}
    # 服务组：F[t,g] 合并发车频率（列/min），H[t,g] 发车间隔（min）
    Fg = {(t, g["name"]): pulp.LpVariable(f"Fg_{t}_{g['name']}", lowBound=0)
          for t in TS for g in groups}
    Hg = {(t, g["name"]): pulp.LpVariable(f"Hg_{t}_{g['name']}", lowBound=1.0)
          for t in TS for g in groups}
    V = {(r["id"], k): k * (2.0 * Lr[r["id"]] / Tcyc[r["id"]]) * c.dt
         for r in routes for k in Kr[r["id"]]}
    Fv = {(t, m): pulp.LpVariable(f"F_{t}_{m}", lowBound=0)
          for t in TS for m in range(c.M)}
    g1 = {(t, m): pulp.LpVariable(f"g1_{t}_{m}", lowBound=0)
          for t in TS for m in range(c.M)}
    g2 = {(t, m): pulp.LpVariable(f"g2_{t}_{m}", lowBound=0)
          for t in TS for m in range(c.M)}

    # ★ 场景扩展（P3 场景期望 MPC）：物理变量仍只有一套，
    #   只把需求相关的 g1/g2 复制到每个场景。scen = [(q, qg, prob), ...]
    SCEN = over.get("scen") or None
    if SCEN:
        _Z = {"g1": [g1], "g2": [g2]}
        for si in range(1, len(SCEN)):
            _Z["g1"].append({(t, m): pulp.LpVariable(f"g1_s{si}_{t}_{m}",
                                                     lowBound=0)
                             for t in TS for m in range(c.M)})
            _Z["g2"].append({(t, m): pulp.LpVariable(f"g2_s{si}_{t}_{m}",
                                                     lowBound=0)
                             for t in TS for m in range(c.M)})
    else:
        _Z = {"g1": [g1], "g2": [g2]}

    # ---- 访问器：t < t_start 时返回已执行的常数 ----
    def aval(t, x):
        return av[(t, x)] if t >= t_start else a_fix[(t, x)]

    def atot_(t):
        if t < 0:
            return sum(c.a0[r] for r in rid)
        return atot[t] if t >= t_start else atot_fix[t]

    def bval(t, d):
        if t < 0:
            return c.b0[d]
        return bv[(t, d)] if t >= t_start else b_fix[(t, d)]

    def xval(t, d):
        if t < 0:
            return 0
        return xv[(t, d)] if t >= t_start else x_fix[(t, d)]

    def sval(t, d):
        if t < 0:
            return 0
        return sv[(t, d)] if t >= t_start else s_fix[(t, d)]

    def wval(t, x):
        if t < 0:
            return 0
        if t >= t_start:
            return wv[(t, x)]
        return (fixed.get("w") or {}).get(x, [0] * c.T)[t]

    def zval(t):
        if t < 0:
            return 0
        return zv[t] if t >= t_start else z_fix[t]

    for t in TS:
        # C1 档位唯一
        for r in routes:
            p += pulp.lpSum(lam[(t, r["id"], k)] for k in Kr[r["id"]]) == 1, f"C1_{t}_{r['id']}"
        # C2 车底数与档位
        for r in routes:
            p += av[(t, r["id"])] == pulp.lpSum(
                k * lam[(t, r["id"], k)] for k in Kr[r["id"]]), f"C2_{t}_{r['id']}"
        # C3 开行状态耦合
        for r in routes:
            p += av[(t, r["id"])] >= c.a_min * wv[(t, r["id"])], f"C3a_{t}_{r['id']}"
            p += av[(t, r["id"])] <= max(Kr[r["id"]]) * wv[(t, r["id"])], f"C3b_{t}_{r['id']}"
        # C4 总在线
        p += atot[t] == pulp.lpSum(av[(t, r["id"])] for r in routes), f"C4_{t}"
        # C14 瞬时上限
        p += atot[t] <= c.n_avail, f"C14_{t}"
        # C5 净增上线
        p += atot[t] - atot_(t - 1) == pulp.lpSum(uv[(t, d)] for d in c.D) - \
            pulp.lpSum(sv[(t, d)] for d in c.D), f"C5_{t}"
        for d in c.D:
            # C7 出库能力（列/步）
            p += uv[(t, d)] <= Ust[d], f"C7_{t}_{d}"
            # C6 时滞库存动态（含回段回流）
            pp = t - tau[d]
            qq = t - 1 - c.reprep
            p += bv[(t, d)] == bval(t - 1, d) + xval(pp, d) + sval(qq, d) \
                - uv[(t, d)], f"C6_{t}_{d}"
        # C10 区段能力
        for m in range(c.M):
            p += Fv[(t, m)] == pulp.lpSum(
                A[r["id"]][m] * 60.0 * av[(t, r["id"])] / Tcyc[r["id"]] for r in routes), \
                f"C10def_{t}_{m}"
            p += Fv[(t, m)] <= 3600.0 / c.h_min[m], f"C10cap_{t}_{m}"
            # C11 双断点拥挤缺口（用预测/真值客流）
            if SCEN:
                for si, (_qs, _qgs, _ps) in enumerate(SCEN):
                    if not _ps:
                        continue
                    qv = _qs[t][m]
                    p += (_Z["g1"][si][(t, m)]
                          >= qv - c.rho1 * c.C * Fv[(t, m)],
                          f"C11a_s{si}_{t}_{m}")
                    p += (_Z["g2"][si][(t, m)]
                          >= qv - c.rho2 * c.C * Fv[(t, m)],
                          f"C11b_s{si}_{t}_{m}")
            else:
                qv = Q[t][m]
                p += g1[(t, m)] >= qv - c.rho1 * c.C * Fv[(t, m)], f"C11a_{t}_{m}"
                p += g2[(t, m)] >= qv - c.rho2 * c.C * Fv[(t, m)], f"C11b_{t}_{m}"
        # C15 折返能力（v1.3：按**折返资源**聚合，不是按交路各查各的终点）
        #   交路 r 每个往返周期在起点站与终点站各折返一次（B_{r,j}=1）。
        #   多条交路共用同一折返站时（14 号线三条交路都从 1 号站始发），
        #   必须把它们的作业量加总，否则会漏掉共享起点的瓶颈。
        for st, rlist in RES.items():
            p += pulp.lpSum(60.0 * av[(t, x)] / Tcyc[x] for x in rlist) \
                <= RES_CAP[st], f"C15_{t}_{st}"
        # 服务组：合并频率与其倒数的切线线性化
        for g in groups:
            gn = g["name"]
            p += Fg[(t, gn)] == pulp.lpSum(av[(t, x)] / Tcyc[x] for x in g["routes"]), \
                f"Fg_{t}_{gn}"
            for _fi, F0 in enumerate(tuple(TANG) + tuple(over.get("extra_tang") or ())):
                p += (Hg[(t, gn)] >= 2.0 / F0 - Fg[(t, gn)] / (F0 * F0),
                      f"Ht_{t}_{gn}_{_fi}")

    # 全线交路全程开行（保证每组都有服务，避免 1/F 无穷）
    for t in TS:
        if "r0" in rid:
            p += wv[(t, "r0")] == 1, f"r0on_{t}"

    # C8 唤醒配额（v1.3 完整初始分解）：只能消耗初始休眠库存 I⁰_d
    for d in c.D:
        used = sum(x_fix[(t, d)] for t in range(t_start))
        p += pulp.lpSum(xv[(t, d)] for t in TS) <= c.I0[d] - used, f"C8_{d}"

    # C8b（v1.3 新增）：本步新上线车不得被同一步回段循环使用
    #   否则可形成「唤醒→上线→立刻回段→再唤醒」的免费循环，绕开待班计费。
    #   注意：不禁止「同步加车+收车」本身，只禁止用本步刚上线的车去回段。
    for t in TS:
        p += pulp.lpSum(sv[(t, d)] for d in c.D) <= atot_(t - 1), f"C8b_{t}"

    # C8c（默认开启）：同一步「加车」与「收车」完全互斥。
    #   ★ 为什么 Σs ≤ a(t−1) 还不够（2026-10-18 独立复核用反例证明）：
    #     若初始在线 6、待班 4，每步 u=4、s=4、从不新唤醒，
    #     则 b 恒为 0，准备与待班成本被完全绕开——模型靠"倒腾初始库存"就能供给，
    #     永远不需要唤醒，τ 这个创新点就失效了。
    #   实证：加上全互斥后目标值上升 1.8~2.2%，且"同时加收车"的步数从 9~13 降为 0。
    #   ⚠️ 全互斥本身是**人为简化**（15 min 内不同站台同时加收车并非物理不可能），
    #     所以：① 必须写进规范；② 提供 strict_excl=False 供敏感性对比。
    #   ★ 范围很关键（2026-10-18 复核反例）：
    #     若 y 是**逐车场**的（y[t,d]），只禁止同一场同时加收车，
    #     则 D1 在第 1 步「加 4」、D2 在第 1 步「收 4」，第 2 步互换，
    #     两个场各自都满足互斥，但全线每步仍是「加 4 收 4」，
    #     待班恒为 0、hold 成本被绕开、守恒审计也照样通过。
    #     ⇒ 必须用**全线共用**的 y[t] 限制 Σu 与 Σs。
    #   代价：会连带禁止「不同车场同时加收车」这一物理上并非不可能的操作，
    #         所以它是一条必须声明的简化假设。
    if over.get("strict_excl", True):
        _scope = over.get("excl_scope", "global")
        if _scope == "global":
            yv = {t: pulp.LpVariable(f"yg_{t}", cat="Binary") for t in TS}
            for t in TS:
                p += pulp.lpSum(uv[(t, d)] for d in c.D) \
                    <= sum(Ust.values()) * yv[t], f"C8c_u_{t}"
                p += pulp.lpSum(sv[(t, d)] for d in c.D) \
                    <= sum(c.n_d.values()) * (1 - yv[t]), f"C8c_s_{t}"
        else:                                   # 逐场（仅供对比，有漏洞）
            yv = {(t, d): pulp.LpVariable(f"y_{t}_{d}", cat="Binary")
                  for t in TS for d in c.D}
            for t in TS:
                for d in c.D:
                    p += uv[(t, d)] <= Ust[d] * yv[(t, d)], f"C8c_u_{t}_{d}"
                    p += sv[(t, d)] <= c.n_d[d] * (1 - yv[(t, d)]), f"C8c_s_{t}_{d}"

    # C9 最小保持间隔（跨越 t_start 的窗口也要约束）
    for r in routes:
        for t in TS:
            if t >= 1:
                p += zv[t] >= wval(t, r["id"]) - wval(t - 1, r["id"]), f"C9a_{t}_{r['id']}"
                p += zv[t] >= wval(t - 1, r["id"]) - wval(t, r["id"]), f"C9b_{t}_{r['id']}"
    w0 = max(0, t_start - c.dmin + 1)
    for t in range(w0, c.T - c.dmin + 1):
        p += pulp.lpSum(zval(k) for k in range(t, t + c.dmin)) <= 1, f"C9w_{t}"

    # 目标函数（含准备区间计费 P6）——只对尚未执行的步计费
    # ★ 2026-10-18 新增 ε-约束模式（eps / minimize）：
    #   把「争权重」换成「给定服务水平阈值，最小化某一项」。
    #   默认 eps=None → 行为与旧版完全一致（加权目标）。
    _term = {"W": [], "G1": [], "G2": [], "K": [], "B": []}
    # 场景下每个场景有自己的候车需求 qg
    _scen_qg = [qg]
    if SCEN:
        _scen_qg = [{(t, g["name"]): SCEN[si][1][t][g["idx"]]
                     for t in range(c.T) for g in groups}
                    for si in range(len(SCEN))]
    _sW, _sG1, _sG2 = [], [], []
    for t in TS:
        if SCEN:
            _w = pulp.lpSum(
                SCEN[si][2] * pulp.lpSum(
                    _scen_qg[si][(t, g["name"])] * (c.dt / 60.0)
                    * Hg[(t, g["name"])] / 120.0 for g in groups)
                for si in range(len(SCEN)) if SCEN[si][2])
            _a = pulp.lpSum(
                SCEN[si][2] * pulp.lpSum(_Z["g1"][si][(t, m)]
                                         for m in range(c.M))
                for si in range(len(SCEN)) if SCEN[si][2])
            _b = pulp.lpSum(
                SCEN[si][2] * pulp.lpSum(_Z["g2"][si][(t, m)]
                                         for m in range(c.M))
                for si in range(len(SCEN)) if SCEN[si][2])
        else:
            _w = pulp.lpSum(
                qg[(t, g["name"])] * (c.dt / 60.0) * Hg[(t, g["name"])] / 120.0
                for g in groups)
            _a = pulp.lpSum(g1[(t, m)] for m in range(c.M))
            _b = pulp.lpSum(g2[(t, m)] for m in range(c.M))
        _sW.append(_w)
        _sG1.append(_a)
        _sG2.append(_b)
        _term["K"].append(pulp.lpSum(
            V[(r["id"], k)] * lam[(t, r["id"], k)]
            for r in routes for k in Kr[r["id"]]))
        _hold = pulp.lpSum(bv[(t, d)] for d in c.D)
        for d in c.D:
            for j in range(tau[d]):
                _hold = _hold + xval(t - j, d)
        _term["B"].append(_hold)
    _term["W"], _term["G1"], _term["G2"] = _sW, _sG1, _sG2

    _TOT = {k: pulp.lpSum(v) for k, v in _term.items()}
    _REF = {"W": Wref, "G1": Crewf, "G2": Crewf, "K": Kmref, "B": Holdref}

    # ---- CVaR（P4）：min E[J_s] + λ[ η + Σ p_s ξ_s/(1−a) ] , ξ_s ≥ L_s − η ----
    _cvar = over.get("cvar") or None
    if _cvar and SCEN:
        _lam_ = float(_cvar.get("lam", 0.5))
        _a_ = float(_cvar.get("a", 0.9))
        if not 0.0 <= _a_ < 1.0:
            raise ValueError("cvar.a 必须在 [0,1) 内")
        # 逐场景的归一化成本 J_s 与严重缺口 L_s
        _Js, _Ls, _ps = [], [], []
        for si, (_qs, _qgs, _pr) in enumerate(SCEN):
            if not _pr:
                continue
            _Ws = pulp.lpSum(
                _scen_qg[si][(t, g["name"])] * (c.dt / 60.0)
                * Hg[(t, g["name"])] / 120.0 for t in TS for g in groups)
            _Gs1 = pulp.lpSum(_Z["g1"][si][(t, m)]
                              for t in TS for m in range(c.M))
            _Gs2 = pulp.lpSum(_Z["g2"][si][(t, m)]
                              for t in TS for m in range(c.M))
            _Js.append(c.alpha * _Ws / Wref
                       + c.beta1 * _Gs1 / Crewf
                       + c.beta2 * _Gs2 / Crewf)
            _Ls.append(_Gs2 / Crewf)
            _ps.append(float(_pr))
        _eta = pulp.LpVariable("cvar_eta", lowBound=None)
        _xi = [pulp.LpVariable(f"cvar_xi_{i}", lowBound=0)
               for i in range(len(_Js))]
        for i in range(len(_Js)):
            p += _xi[i] >= _Ls[i] - _eta, f"cvar_xi_{i}"
        _E = pulp.lpSum(_ps[i] * _Js[i] for i in range(len(_Js)))
        _CV = _eta + pulp.lpSum(_ps[i] * _xi[i]
                                for i in range(len(_xi))) / (1.0 - _a_)
        p += (_E + c.gamma * _TOT["K"] / Kmref
              + c.delta * c.c_hold * _TOT["B"] / Holdref + _lam_ * _CV)
    elif over.get("eps"):
        # ★ ε-约束模式：eps 用**物理单位**（W 人·h、G1/G2 人/h、K 列·km、B 列·步），
        #   便于界面直接展示「等待不超过 7000 人·h」这类业务语言。
        #   目标仍用归一化值，保证数值尺度稳定。
        for nm, cap in over["eps"].items():
            if nm not in _TOT:
                raise ValueError(f"eps 未知项 {nm}，可选 {list(_TOT)}")
            p += _TOT[nm] <= float(cap), f"eps_{nm}"
        goal = over.get("minimize", "K")
        if goal not in _TOT:
            raise ValueError(f"minimize 未知项 {goal}")
        p += _TOT[goal] / _REF[goal]
    else:
        p += (c.alpha * _TOT["W"] / Wref
              + c.beta1 * _TOT["G1"] / Crewf
              + c.beta2 * _TOT["G2"] / Crewf
              + c.gamma * _TOT["K"] / Kmref
              + c.delta * c.c_hold * _TOT["B"] / Holdref)

    # One invocation, with explicit proof state and a retained solver log.
    fd, log_path = tempfile.mkstemp(prefix="rail_cbc_", suffix=".log")
    os.close(fd)
    started = time.perf_counter()
    solver = pulp.PULP_CBC_CMD(msg=False, timeLimit=time_limit, logPath=log_path)
    p.solve(solver)
    elapsed = time.perf_counter() - started
    with open(log_path, encoding="utf-8", errors="replace") as stream:
        solver_log = stream.read()
    sol_status = getattr(p, "sol_status", None)
    proven = p.status == pulp.LpStatusOptimal and sol_status == pulp.LpSolutionOptimal
    feasible = sol_status in (pulp.LpSolutionOptimal, pulp.LpSolutionIntegerFeasible)
    if feasible:
        for variable in p.variables():
            value = variable.value()
            if value is None or not math.isfinite(value):
                feasible = False; break
            if variable.cat != pulp.LpContinuous and abs(value-round(value)) > 1e-5:
                feasible = False; break
            if ((variable.lowBound is not None and value < variable.lowBound-1e-5)
                or (variable.upBound is not None and value > variable.upBound+1e-5)):
                feasible = False; break
        for constraint in p.constraints.values():
            residual = constraint.value()
            scale = max(1.0, abs(constraint.constant),
                        sum(abs(coef * (var.value() or 0)) for var, coef in constraint.items()))
            tol = max(1e-5, 1e-7 * scale)
            if residual is None or (constraint.sense == 0 and abs(residual)>tol) or (constraint.sense == -1 and residual>tol) or (constraint.sense == 1 and residual < -tol):
                feasible = False; break
    timed_out = "Stopped on time limit" in solver_log
    st = "Optimal" if proven and feasible else ("TimeLimit" if timed_out else "Feasible") if feasible else ("Infeasible" if p.status == pulp.LpStatusInfeasible else "NotSolved")
    obj = pulp.value(p.objective) if feasible else None
    match = re.search(r"Lower bound:\s*([-+0-9.eE]+)", solver_log)
    bound = obj if proven and feasible else float(match.group(1)) if match else None
    meta = {"status": st, "objective": obj, "proven": bool(proven and feasible),
            "elapsed": elapsed, "time": elapsed, "time_limit_s": time_limit,
            "solution_status": sol_status, "lower_bound": bound,
            "gap": max(0.0, (obj-bound)/max(abs(obj),1e-12)) if obj is not None and bound is not None else None,
            "solver_log": solver_log, "termination": st}
    try:
        os.remove(log_path)
    except OSError:
        pass
    if not feasible:
        return meta
    r = {**meta, "rid": rid, "tau": tau, "nvars": p.numVariables(),
         "ncons": p.numConstraints(), "t_start": t_start}

    def _g(get, fix, t, default=0.0):
        """取变量值；t < t_start 时取已执行常数。"""
        if t < t_start:
            return float(fix(t))
        v = get(t)
        return float(v) if v is not None else float(default)

    r["a"] = [[int(round(_g(lambda tt: av[(tt, x)].value(),
                            lambda tt: a_fix[(tt, x)], t)))
               for x in rid] for t in range(c.T)]
    r["atot"] = [int(round(_g(lambda tt: atot[tt].value(),
                              lambda tt: atot_fix[tt], t)))
                 for t in range(c.T)]
    for key, store, fixd in (("x", xv, x_fix), ("u", uv, u_fix),
                             ("b", bv, b_fix), ("s", sv, s_fix)):
        r[key] = {d: [int(round(_g(lambda tt: store[(tt, d)].value(),
                                   lambda tt: fixd[(tt, d)], t))) for t in range(c.T)]
                  for d in c.D}
    r["w"] = {x: [int(round(_g(lambda tt: wv[(tt, x)].value(),
                               lambda tt: (fixed.get("w") or {}).get(
                                   x, [0] * c.T)[tt], t))) for t in range(c.T)]
              for x in rid}
    r["z"] = [int(round(_g(lambda tt: zv[tt].value(),
                           lambda tt: z_fix[tt], t))) for t in range(c.T)]
    # ★ 调整次数必须按 w 的**真实变化**计数：z 只有下界约束、没有成本，
    #   求解器在 Δw = 0 时可以随手取 z = 1（这是规范层面的缺口，参考实现也踩到了）。
    r["n_change"] = sum(1 for t in range(1, c.T)
                        if any(r["w"][x][t] != r["w"][x][t - 1] for x in rid))
    # F / g1 / g2 只对 t >= t_start 有变量；t < t_start 用真值回算
    r["F"] = [[(_g(lambda tt: Fv[(tt, m)].value(), lambda tt: 0.0, t)
                if t >= t_start else
                sum(A[x][m] * 60.0 * a_fix[(t, x)] / Tcyc[x] for x in rid))
               for m in range(c.M)] for t in range(c.T)]
    for key, gv in (("g1", g1), ("g2", g2)):
        rho = c.rho1 if key == "g1" else c.rho2
        r[key] = [[(_g(lambda tt: gv[(tt, m)].value(), lambda tt: 0.0, t)
                    if t >= t_start else
                    max(0.0, Q[t][m] - rho * c.C * r["F"][t][m]))
                   for m in range(c.M)] for t in range(c.T)]
    # 各服务组的发车间隔 H（min）——用于等待成本回算
    r["H"] = []
    for t in range(c.T):
        row = []
        for g in groups:
            if t >= t_start:
                row.append(Hg[(t, g["name"])].value() or 1.0)
            else:
                f = sum(a_fix[(t, x)] / Tcyc[x] for x in g["routes"])
                row.append(1.0 / f if f > 1e-9 else 1e6)
        r["H"].append(row)
    # 原始成本量（未归一）
    r["raw"] = {
        "wait": sum(qg[(t, g["name"])] * (c.dt / 60.0) * r["H"][t][g["idx"]] / 120.0
                    for t in range(c.T) for g in groups),
        "crowd1": sum(sum(r["g1"][t]) for t in range(c.T)),
        "crowd2": sum(sum(r["g2"][t]) for t in range(c.T)),
        "km": sum(V[(x, k)] * (lam[(t, x, k)].value() or 0)
                  for t in TS for x in rid for k in Kr[x]),
        "hold": sum(r["b"][d][t] + sum(r["x"][d][t - j] for j in range(tau[d])
                                       if t - j >= 0)
                    for t in range(c.T) for d in c.D),
    }
    r["refs"] = {"W": Wref, "C": Crewf, "K": Kmref, "H": Holdref}

    # ---- 精确结算（★ 2026-10-24 新增，ε 健全性修复的底座）----
    # ★ 为什么必须有这一块：模型里的等待成本用的是**切线辅助变量** H_g，
    #   H_g ≥ 各条 1/F 的切线（凸函数 ⇒ 切线是全局下界），故可行域内
    #   H_g 的最小取值 max_k t_k(F) **小于等于**真实 1/F（如 F=0.5 时
    #   1/F=2.000，取切线点 0.35/0.50 处最大值得 2.0 附近，取 0.18/0.25
    #   处则只有 1.94 量级），于是模型内 W 系统性偏低约 −1.5%（实测
    #   6061 vs 6156）。凡是「对 ε 上限负责」的场合，都不能用模型值，
    #   必须用整数决策 a 回算真实并发频率 F、再由 H=1/F 结算。
    #   这里统一产出 r["Fg"]（真实频率，列/min）、r["H_true"]、r["raw_exact"]，
    #   供 solve_eps() 与所有报表使用；r["raw"] 保持旧口径不动，以免
    #   下游脚本口径突变。
    _pos = {x: i for i, x in enumerate(rid)}
    r["Fg"] = [[sum(r["a"][t][_pos[x]] / Tcyc[x] for x in g["routes"])
                for g in groups] for t in range(c.T)]
    r["H_true"] = [[(1.0 / f if f > 1e-9 else 1e6) for f in row]
                   for row in r["Fg"]]
    _w_all = sum(qg[(t, g["name"])] * (c.dt / 60.0) * r["H_true"][t][g["idx"]] / 120.0
                 for t in range(c.T) for g in groups)
    _w_ts = sum(qg[(t, g["name"])] * (c.dt / 60.0) * r["H_true"][t][g["idx"]] / 120.0
                for t in TS for g in groups)
    r["raw_exact"] = dict(r["raw"])
    r["raw_exact"].update({"wait": _w_all, "wait_eps_scope": _w_ts,
                           "eps_scope": [int(t_start), int(c.T)],
                           "wait_model": r["raw"]["wait"]})
    return r


def solve_eps(case: Case, eps: dict, minimize="K", time_limit=300, max_round=4,
              tol_rel=0.0, msg=False, **over):
    """ε-约束模式的**可证明**版本：解后按精确值复核，超限就补切线重解。

    背景（2026-10-24 核实）：原 ε 模式直接拿模型内的切线辅助变量 H_g 结算 W，
    而 H_g 是 1/F 的下界，导致「W ≤ ε 在模型里成立、精确结算却超限」
    （14 号线实测：模型 6998 ≤ 7000，精确 7104，超 1.49%）。这是**健全性**
    缺陷，不是精度问题——契约不能承诺一个连自己都没满足的上限。

    做法（cutting-plane on 1/F）：
      ① 正常求解；
      ② 用整数 a 回算真实 F，按 H=1/F 精确算 W；满足上限则**认证通过**；
      ③ 否则，把本解各步各组的**实际**并发频率 F 作为新切线点塞回模型
         （H_g ≥ 2/F₀ − F_g/F₀²），使这些工作点上的近似变成精确；
      ④ 重解，最多 max_round 轮。
    仍不满足就**如实返回** status="EpsViolated"（不假装满足），
    符合契约「对精确值保证上限，否则返回 Infeasible」的要求。

    返回额外字段 eps_check:
      {"cap_w", "certified", "rounds", "model_w", "exact_w", "overrun", "history"}
    """
    if not eps:
        raise ValueError("eps 不能为空")
    cap = float(eps["W"]) if "W" in eps else None
    extra, hist = [], []
    r = None
    for rd in range(max_round + 1):
        if cap is None:
            r = solve(case, time_limit=time_limit, msg=msg, eps=dict(eps),
                      minimize=minimize, **over)
            if r.get("objective") is not None:
                r["eps_check"] = {"cap_w": None, "certified": True, "rounds": 0,
                                  "history": [], "note": "无 W 上限，无需切线补强"}
            return r
        r = solve(case, time_limit=time_limit, msg=msg, eps=dict(eps),
                  minimize=minimize, extra_tang=tuple(extra), **over)
        if r.get("objective") is None:                      # 真不可行/超时
            r["eps_check"] = {"cap_w": cap, "certified": False, "rounds": rd,
                              "history": hist,
                              "reason": "未得最优解：%s" % r.get("status")}
            return r
        ew = r["raw_exact"]["wait_eps_scope"]
        hist.append({"round": rd, "model_w": r["raw"]["wait"], "exact_w": ew,
                     "cap_w": cap, "n_extra_tang": len(extra),
                     "overrun_pct": (ew / cap - 1.0) * 100.0 if cap else 0.0})
        if ew <= cap * (1.0 + tol_rel) + 1e-9:              # 认证通过
            r["eps_check"] = {"cap_w": cap, "certified": True, "rounds": rd,
                              "model_w": r["raw"]["wait"], "exact_w": ew,
                              "overrun": 0.0, "history": hist}
            return r
        # 补切线：把本解的实际工作点变成精确点
        add = set()
        for row in r["Fg"]:
            for f in row:
                if 1e-6 < f <= 1.5:
                    add.add(round(max(0.02, f), 4))
        new = sorted(add - set(extra))
        if not new:                                          # 无点可补 → 收敛不了
            break
        extra.extend(new)
    if r is not None and r.get("objective") is not None:
        ew = r["raw_exact"]["wait_eps_scope"]
        r["eps_check"] = {"cap_w": cap, "certified": False,
                          "rounds": len(hist) - 1,
                          "model_w": r["raw"]["wait"], "exact_w": ew,
                          "overrun": ew - cap,
                          "overrun_pct": (ew / cap - 1.0) * 100.0,
                          "history": hist}
        r["status"] = "EpsViolated"      # ★ 不假装满足，交给调用方决定
    return r


# ==========================================================================


def table(r, case, tag=""):
    print(f"\n{'=' * 78}")
    print(f"  {tag}  状态={r['status']}  目标值={r['objective']:.5f}  "
          f"用时 {r.get('time', 0):.1f}s  变量 {r.get('nvars')} 约束 {r.get('ncons')}")
    print(f"{'=' * 78}")
    print(f"  {'t':>3} {'时刻':>6}  " + "".join(f"{x:>5}" for x in r["rid"]) +
          f" {'合计':>5} {'唤醒':>5} {'上线':>5} {'待班':>5} {'回段':>5} {'共线流':>7} {'缺口2':>7}")
    for t in range(case.T):
        hh, mm = 6 + int(t * case.dt // 60), int(t * case.dt % 60)
        print(f"  {t:>3} {hh:02d}:{mm:02d}  " +
              "".join(f"{v:>5}" for v in r["a"][t]) +
              f" {r['atot'][t]:>5} {sum(v[t] for v in r['x'].values()):>5}"
              f" {sum(v[t] for v in r['u'].values()):>5}"
              f" {sum(v[t] for v in r['b'].values()):>5}"
              f" {sum(v[t] for v in r['s'].values()):>5}"
              f" {r['F'][t][0]:>7.2f} {sum(r['g2'][t]):>7.0f}")
    rw = r["raw"]
    print(f"\n  原始成本量：等待 {rw['wait']:>10.1f} 人·h ｜ 拥挤1 {rw['crowd1']:>8.0f} ｜ "
          f"拥挤2 {rw['crowd2']:>8.0f} ｜ 车公里 {rw['km']:>9.1f} ｜ 待班 {rw['hold']:>7.0f}")
    print(f"  结构调整次数 {r['n_change']}（z 之和 {sum(r['z'])}，含无成本松弛）"
          f"  ｜  峰值在线 {max(r['atot'])} 列")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="handover/line14.json")
    ap.add_argument("--peak", default="morning")
    ap.add_argument("--tau", type=int, default=None)
    ap.add_argument("--time-limit", type=float, default=180)
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    case = Case(cfg, a.peak)
    print(f"算例 {cfg['meta']['case_id']}  峰 {a.peak}  |T|={case.T} |M|={case.M} "
          f"|R|={len(case.R)} |D|={len(case.D)}  g={case.g}")
    print(f"档位集合 Kr: " + "  ".join(f"{r}={len(case.Kr[r])}档(≤{max(case.Kr[r])})"
                                       for r in case.R))
    print(f"交路里程 Lr: " + "  ".join(f"{r}={case.Lr[r]:.1f}km" for r in case.R))
    print(f"初始 a0={case.a0}  b0={case.b0}（合计 {sum(case.b0.values())}）")

    base = None
    if a.tau is None:
        # ---- τ 扫描：P6 的核心验证 ----
        print(f"\n{'#' * 78}\n#  τ 扫描（验证 P6：准备区间计费后 τ 应单调产生代价）\n{'#' * 78}")
        print(f"  {'τ(步)':>6} {'目标值':>11} {'等待':>10} {'车公里':>10} {'待班':>9} "
              f"{'峰值在线':>8} {'相对τ=0':>9}")
        rows = []
        for tau in [0, 1, 2, 3]:
            r = solve(case, time_limit=a.time_limit, taus=tau)
            rows.append((tau, r))
            z0 = rows[0][1]["objective"]
            print(f"  {tau:>6} {r['objective']:>11.5f} {r['raw']['wait']:>10.1f} "
                  f"{r['raw']['km']:>10.1f} {r['raw']['hold']:>9.0f} "
                  f"{max(r['atot']):>8} {(r['objective'] / z0 - 1) * 100:>8.2f}%")
        mono = all(rows[i][1]["objective"] <= rows[i + 1][1]["objective"] + 1e-9
                   for i in range(len(rows) - 1))
        print(f"\n  → 单调不降：{'是 ✓（P6 修复生效）' if mono else '否 ✗'}")
        print(f"  → τ=0→3 目标值上升 {(rows[-1][1]['objective'] / rows[0][1]['objective'] - 1) * 100:.2f}%")
        base = rows[1][1] if len(rows) > 1 else rows[0][1]
        table(rows[1][1], case, "τ = 1 步（基准）")
    else:
        base = solve(case, time_limit=a.time_limit, taus=a.tau)
        table(base, case, f"τ = {a.tau} 步")

    # ---- 交路结构对比（P2 的核心验证）----
    print(f"\n{'#' * 78}\n#  交路结构对比（验证 P2：车公里改用交路自身里程）\n{'#' * 78}")
    print(f"  {'方案':<22} {'目标值':>11} {'车公里':>10} {'等待':>10} {'峰值在线':>8} {'相对':>8}")
    variants = [("三级嵌套（原样）", None),
                ("两级（全线+南约）", ["r0", "r1"]),
                ("两级（全线+四联）", ["r0", "r2"]),
                ("仅全线", ["r0"])]
    z0 = None
    for name, sub in variants:
        # ★ 必须与基准用同一个 τ，否则比的是两个不同的模型
        r = solve(case, time_limit=a.time_limit, taus=1, routes=sub) if sub else base
        if z0 is None:
            z0 = r["objective"]
        print(f"  {name:<22} {r['objective']:>11.5f} {r['raw']['km']:>10.1f} "
              f"{r['raw']['wait']:>10.1f} {max(r['atot']):>8} "
              f"{(r['objective'] / z0 - 1) * 100:>7.2f}%")

    # ---- Δ_min 扫描 ----
    print(f"\n{'#' * 78}\n#  Δ_min 扫描（C9 稳定性代价）\n{'#' * 78}")
    print(f"  {'Δ_min(步)':>10} {'目标值':>11} {'结构调整':>10}")
    for dm in [1, 2, 4, 6, 8]:
        case.dmin = dm
        r = solve(case, time_limit=a.time_limit)
        print(f"  {dm:>10} {r['objective']:>11.5f} {r['n_change']:>7}（z={sum(r['z'])!s:>3}）")
    case.dmin = cfg["scenario"]["min_routing_hold_steps"]


if __name__ == "__main__":
    main()
