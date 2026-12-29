# -*- coding: utf-8 -*-
"""滚动时域闭环（rolling horizon）与方案结算。

课题标题里的「滚动决策」就落在这一层。

三种策略
--------
1. **perfect_foresight** —— 用真值需求一次求解，作为**下界（理想基准）**
2. **static_openloop**   —— 站在 t=0 用当时的预测把全程 16 步**一次定死**，不再修正
3. **rolling_closedloop** —— 每步重优化：用当前预测求解 [t, T)，**只执行第 t 步**，
                            下一步带着已执行的决策与更新的预测重新求解

评价口径
--------
三种策略的**决策**都用**真值需求**结算（`evaluate_plan`），
所以得到的是"实际发生"的成本，可以直接比较。

    realized = 用真值算的成本
    planned  = 求解时用预测算的成本（仅用于看"计划与实际的偏差"）
    regret   = (realized − perfect) / perfect     相对理想基准的后悔值

★ 结算与 solve() 共用 `run_v11.norm_refs()`，否则两者目标值不可比。

用法:
    python rolling.py --config handover/line14.json --mape 0.20
"""

from __future__ import annotations

import argparse
import io
import json
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import od_demand                                   # noqa: E402
from run_v11 import Case, solve, norm_refs         # noqa: E402


# ==========================================================================
# 结算：给定决策方案 + 给定需求，算目标值（不需要解 LP）
# ==========================================================================


def evaluate_plan(case, plan, q=None, qg=None, refs=None):
    """用给定需求结算一个**已定方案**的成本（与 solve() 的目标函数同口径）。

    plan : {"a": {rid:[T]}, "x": {d:[T]}, "u": {d:[T]}, "s": {d:[T]},
            "b": {d:[T]}, "w": {rid:[T]}}
    q    : [T][M] 断面客流（默认真值 case.q_hat）
    qg   : [T][ng] 组候车人数（默认真值 OD 分组）
    """
    c = case
    r = refs or norm_refs(c)
    Q = q if q is not None else c.q_hat
    keep = list(range(len(c.routes)))
    gsets, gpax = od_demand.regroup(c.dem, c.topo, keep)
    if qg is not None:
        gpax = qg
    rid = [x["id"] for x in c.routes]

    wait = crowd1 = crowd2 = km = hold = 0.0
    for t in range(c.T):
        # 等待：各组按合并发车频率
        for gi, gset in enumerate(gsets):
            F = sum(plan["a"][c.R[ri]][t] / c.Tcyc[c.R[ri]] for ri in gset)
            H = 1.0 / F if F > 1e-9 else 1e6
            wait += gpax[t][gi] * (c.dt / 60.0) * H / 120.0
        # 车公里
        for x in rid:
            km += plan["a"][x][t] * (2.0 * c.Lr[x] / c.Tcyc[x]) * c.dt
        # 待班（含准备区间）
        for d in c.D:
            hold += plan["b"][d][t]
            for j in range(c.tau[d]):
                if t - j >= 0:
                    hold += plan["x"][d][t - j]
        # 拥挤缺口（按真值/预测客流）
        for m in range(c.M):
            F = sum(c.A[x][m] * 60.0 * plan["a"][x][t] / c.Tcyc[x] for x in rid)
            crowd1 += max(0.0, Q[t][m] - c.rho1 * c.C * F)
            crowd2 += max(0.0, Q[t][m] - c.rho2 * c.C * F)

    obj = (c.alpha * wait / r["W"] + c.beta1 * crowd1 / r["C"]
           + c.beta2 * crowd2 / r["C"] + c.gamma * km / r["K"]
           + c.delta * c.c_hold * hold / r["H"])
    return {"objective": obj, "wait": wait, "crowd1": crowd1, "crowd2": crowd2,
            "km": km, "hold": hold}


def _blank(case):
    T, D, R = case.T, case.D, case.R
    return {"a": {x: [0] * T for x in R},
            "x": {d: [0] * T for d in D}, "u": {d: [0] * T for d in D},
            "s": {d: [0] * T for d in D}, "b": {d: [0] * T for d in D},
            "w": {x: [0] * T for x in R}}


def _record(plan, res, t):
    """把第 t 步的决策写进方案（只写这一步）。"""
    for i, x in enumerate(res["rid"]):
        plan["a"][x][t] = res["a"][t][i]
        plan["w"][x][t] = res["w"][x][t]
    for d in res["x"]:
        plan["x"][d][t] = res["x"][d][t]
        plan["u"][d][t] = res["u"][d][t]
        plan["s"][d][t] = res["s"][d][t]
        plan["b"][d][t] = res["b"][d][t]


# ==========================================================================
# 三种策略
# ==========================================================================


def perfect_foresight(case, time_limit=180, **over):
    """理想基准：用真值需求一次求解。"""
    res = solve(case, time_limit=time_limit, **over)
    plan = _blank(case)
    for t in range(case.T):
        _record(plan, res, t)
    return plan, res


def static_openloop(case, fc, time_limit=180, **over):
    """开环：站在 t=0 用当时的预测把全程定死，之后不再修正。"""
    q_hat, qg_hat = fc.at(0)
    res = solve(case, time_limit=time_limit, q_arr=q_hat, qg_arr=qg_hat, **over)
    plan = _blank(case)
    for t in range(case.T):
        _record(plan, res, t)
    return plan, res


def rolling_closedloop(case, fc, window=None, time_limit=60, verbose=False, **over):
    """闭环：每步重优化，只执行第一步。

    window : 优化时域长度（步）。None = 一直到时域末（不截断）。
             给定时只用 [t, t+window) 的预测求解——更贴近真实调度。
    """
    T = case.T
    plan = _blank(case)
    hist = []
    for t0 in range(T):
        q_hat, qg_hat = fc.at(t0)
        # 截断优化时域
        if window is not None and t0 + window < T:
            q_use = list(q_hat[:t0 + window]) + [[0.0] * case.M] * (T - t0 - window)
            qg_use = (list(qg_hat[:t0 + window])
                      + [[0.0] * len(qg_hat[0])] * (T - t0 - window))
        else:
            q_use, qg_use = q_hat, qg_hat
        res = solve(case, time_limit=time_limit, q_arr=q_use, qg_arr=qg_use,
                    t_start=t0, fixed=plan, **over)
        if res["status"] != "Optimal":
            hist.append({"t": t0, "status": res["status"]})
            if verbose:
                print(f"    t={t0:>2}  {res['status']}")
            continue
        _record(plan, res, t0)
        hist.append({"t": t0, "status": "Optimal",
                     "planned": res["objective"],
                     "alloc": {x: res["a"][t0][i]
                               for i, x in enumerate(res["rid"])}})
        if verbose:
            al = " ".join(f"{x}={res['a'][t0][i]}"
                          for i, x in enumerate(res["rid"]))
            print(f"    t={t0:>2}  计划目标 {res['objective']:.5f}  执行 {al}")
    return plan, hist


# ==========================================================================
# 一个 MAPE × 种子的实验单元
# ==========================================================================


def run_one(case, mape, seed, window=None, time_limit=60, verbose=False,
            pf_cache=None):
    """一个 (MAPE, 种子) 单元。

    pf_cache : 理想基准解（与 MAPE/种子无关，批量实验时只算一次）
    """
    from forecast import Forecast
    fc = Forecast(case, mape=mape, seed=seed)

    if pf_cache is None:
        p_pf, e_pf = perfect_foresight(case, time_limit=max(time_limit, 180))
    else:
        p_pf, e_pf = pf_cache
    p_ol, _ = static_openloop(case, fc, time_limit=max(time_limit, 180))
    p_cl, hist = rolling_closedloop(case, fc, window=window,
                                    time_limit=time_limit, verbose=verbose)

    e_ol = evaluate_plan(case, p_ol)
    e_cl = evaluate_plan(case, p_cl)

    # 开环在 t=0 的"计划值"（用预测算的），以及它用真值算的实际值
    q_hat0, qg_hat0 = fc.at(0)
    e_ol_planned = evaluate_plan(case, p_ol, q=q_hat0, qg=qg_hat0)

    return {
        "mape": mape, "seed": seed, "window": window,
        "perfect": e_pf["objective"], "static": e_ol["objective"],
        "rolling": e_cl["objective"],
        "perfect_detail": e_pf, "static_detail": e_ol, "rolling_detail": e_cl,
        "static_planned": e_ol_planned["objective"],
        # 后悔值：相对理想基准多花的比例
        "regret_static": (e_ol["objective"] - e_pf["objective"]) / e_pf["objective"] * 100,
        "regret_rolling": (e_cl["objective"] - e_pf["objective"]) / e_pf["objective"] * 100,
        # 计划与实际的偏差（只有开环才有意义：它不做任何修正）
        "plan_bias_static": (e_ol["objective"] - e_ol_planned["objective"])
        / e_ol_planned["objective"] * 100,
        "hist": hist,
    }


def baseline(case, time_limit=180):
    """理想基准（与 MAPE/种子无关，批量实验只需算一次）。"""
    p, res = perfect_foresight(case, time_limit=time_limit)
    return p, evaluate_plan(case, p)


# ==========================================================================


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="handover/line14.json")
    ap.add_argument("--peak", default="morning")
    ap.add_argument("--mape", type=float, default=0.20)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--window", type=int, default=None)
    ap.add_argument("--time-limit", type=float, default=60)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    cfg = json.load(io.open(a.config, encoding="utf-8"))
    case = Case(cfg, a.peak)
    print(f"算例 {cfg['meta']['case_id']} {a.peak}　Δ={case.dt}min × {case.T} 步")
    print(f"MAPE={a.mape:.0%}　种子数={a.seeds}　优化时域="
          f"{'全程' if a.window is None else f'{a.window} 步'}\n")

    print(f"  {'种子':>4} {'理想基准':>10} {'开环':>10} {'闭环':>10} "
          f"{'开环后悔':>9} {'闭环后悔':>9} {'闭环改善':>9}")
    rows = []
    for s in range(a.seeds):
        r = run_one(case, a.mape, s, window=a.window, time_limit=a.time_limit,
                    verbose=a.verbose)
        rows.append(r)
        impr = (r["regret_static"] - r["regret_rolling"])
        print(f"  {s:>4} {r['perfect']:>10.5f} {r['static']:>10.5f} "
              f"{r['rolling']:>10.5f} {r['regret_static']:>8.2f}% "
              f"{r['regret_rolling']:>8.2f}% {impr:>8.2f}pp")

    if len(rows) > 1:
        print(f"\n  均值：开环后悔 {np.mean([x['regret_static'] for x in rows]):.2f}%　"
              f"闭环后悔 {np.mean([x['regret_rolling'] for x in rows]):.2f}%")

    out = f"viz_out/uncertainty_mape{int(a.mape * 100)}.json"
    import os
    os.makedirs("viz_out", exist_ok=True)
    json.dump([{k: v for k, v in r.items() if k != "hist"} for r in rows],
              io.open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n  写出 {out}")


if __name__ == "__main__":
    main()
