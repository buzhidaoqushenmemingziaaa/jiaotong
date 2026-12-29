# -*- coding: utf-8 -*-
"""验收脚本：独立验算 B 交付的结果。

★ 设计原则：**只读结果，不读代码。**

读代码验收是没用的——代码能跑通不等于模型对，而且 B 可能是"照着约束写了一遍
但抄错了符号"。正确做法是拿他输出的结果，用 C1–C13 的物理定律**反算**一遍。
逐条对上，才算真的对。

用法:
    python acceptance_check.py results_morning.json --config line14.json
    python acceptance_check.py results.json --config toyline.json --peak morning

B 需要先把 run_case 的返回结果 dump 成 JSON：
    import json
    json.dump(res, open("results_morning.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

退出码: 0 = 全部通过；1 = 有不通过项。
"""

import argparse
import json
import math
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FAIL = []
WARN = []
TOL = 1e-6


def head(t):
    print()
    print(t)
    print("-" * len(t))


def check(cond, msg, detail=""):
    print(f"    [{'OK  ' if cond else 'FAIL'}] {msg}" + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(msg)
    return cond


def warn(cond, msg, detail=""):
    if not cond:
        print(f"    [WARN] {msg}  {detail}")
        WARN.append(msg)


# --------------------------------------------------------------------------


def get(ts, key, ident, t):
    """取 timeseries[key][ident] 的第 t 个（t 从 1 开始）。"""
    return ts[key][ident][t - 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--config", default="line14.json")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))

    def rp(p):
        return p if os.path.isabs(p) else os.path.join(here, p)

    res = json.load(open(rp(args.results), encoding="utf-8"))
    cfg = json.load(open(rp(args.config), encoding="utf-8"))

    L = cfg["line"]
    sc = cfg["scenario"]
    routings = cfg["routings"]
    depots = cfg["depots"]
    rid = [r["id"] for r in routings]
    did = [d["id"] for d in depots]
    n_sec = len(L["stations"]) - 1
    T = sc["horizon_steps"]
    dt = sc["decision_period_min"]

    # τ 必须从 results.params_used 读，不许猜配置——配置里的 tau_steps 常为 null
    pu = res.get("params_used")
    if not pu or "tau_steps" not in pu:
        print()
        print("!! results.params_used.tau_steps 缺失 —— C6（核心创新①）无法验算。")
        print("   见接口契约 §4.3：结果文件必须记录本次实际生效的 τ。")
        FAIL.append("params_used.tau_steps 缺失")
        tau = {d["id"]: 0 for d in depots}
    else:
        tau = {d["id"]: int(pu["tau_steps"].get(d["id"], 0)) for d in depots}
    # u_max 同理：以结果自记录的为准
    umax = {d["id"]: d["u_max_tph"] for d in depots}
    if pu and "u_max_tph" in pu:
        umax = {d["id"]: float(pu["u_max_tph"].get(d["id"], d["u_max_tph"]))
                for d in depots}

    print("=" * 70)
    print(f"验收：{os.path.basename(args.results)}   配置：{os.path.basename(args.config)}")
    print(f"算例 {cfg['meta']['case_id']}   线路 {cfg['meta']['line_name']}   peak={res.get('peak')}")
    print("=" * 70)

    # ---------------- A 结构 ----------------
    head("A  交付结构完整性（接口契约 §4）")
    check(res.get("status") in ("optimal", "timeout"), "status 合法",
          f"(={res.get('status')})")
    for k in ("status", "case_id", "peak", "validate", "summary", "timeseries",
              "cost_terms", "solver", "messages"):
        check(k in res, f"顶层键 {k} 存在")
    if FAIL:
        print("\n结构不完整，后续验算无法进行。")
        return 1

    ts, sm = res["timeseries"], res["summary"]

    for k in ("t", "a", "a_total", "x", "u", "b", "s", "w", "z", "F", "g1", "g2", "q_hat"):
        ok_k = k in ts
        check(ok_k, f"timeseries.{k} 存在")
        if not ok_k:
            return 1

    check(len(ts["t"]) == T, f"序列长度 = |T| = {T}")
    for k in ("a", "x", "u", "b", "s", "w"):
        check(set(ts[k].keys()) == set(rid if k in ("a", "w") else did),
              f"timeseries.{k} 的键与配置一致",
              f"({sorted(ts[k].keys())})")
    check(set(ts["F"].keys()) == {str(m) for m in range(1, n_sec + 1)},
          f"timeseries.F 覆盖全部 {n_sec} 个区段")
    for _k in ("g1", "g2"):
        check(set(ts[_k].keys()) == {str(m) for m in range(1, n_sec + 1)},
              f"timeseries.{_k} 覆盖全部 {n_sec} 个区段")
    check(set(ts["q_hat"].keys()) == {str(m) for m in range(1, n_sec + 1)},
          f"timeseries.q_hat 覆盖全部 {n_sec} 个区段")

    # ---------------- B 逐条约束反算 ----------------
    head("B  逐条反算 C2–C11 / C14 / C15（从结果，不看代码）")

    # C2 档位
    bad = [(t, r) for t in range(1, T + 1) for r in rid
           if ts["a"][r][t - 1] % sc["fleet_step"] != 0]
    check(not bad, f"C2  各交路车底数 a{{t,r}} 为 fleet_step({sc['fleet_step']}) 的整数倍",
          f"(违反: {bad[:5]})" if bad else "")

    check(all(0 <= ts["a"][r][t - 1] <= sc["max_fleet_total"]
              for t in range(1, T + 1) for r in rid),
          f"C2  a{{t,r}} 落在 [0, a_max={sc['max_fleet_total']}] 内")

    # C3 开行状态与规模耦合
    a_min = sc["min_fleet_per_routing"]
    bad = []
    for t in range(1, T + 1):
        for r in rid:
            a, w = ts["a"][r][t - 1], ts["w"][r][t - 1]
            if w == 1 and a < a_min:
                bad.append((t, r, "开行但车底< a_min", a))
            if w == 0 and a != 0:
                bad.append((t, r, "未开行但车底≠0", a))
    check(not bad, f"C3  w{{t,r}}=1 ⟺ a{{t,r}} ≥ a_min({a_min})，w=0 ⟺ a=0",
          f"(违反: {bad[:5]})" if bad else "")

    # C4 总在线车底
    bad = [t for t in range(1, T + 1)
           if abs(ts["a_total"][t - 1] - sum(ts["a"][r][t - 1] for r in rid)) > TOL]
    check(not bad, "C4  a{t} = Σ{r} a{t,r}", f"(违反时段: {bad[:5]})" if bad else "")

    # C5 净增上线与车底需求耦合
    bad = []
    a0 = sc["initial"].get(res["peak"], {}).get("fleet_per_routing", {})
    a_prev = sum(a0.get(r, 0) for r in rid)
    for t in range(1, T + 1):
        u_sum = sum(ts["u"][d][t - 1] for d in did)
        lhs = ts["a_total"][t - 1] - a_prev
        s_sum = sum(ts["s"][d][t - 1] for d in did)
        rhs = u_sum - s_sum
        if abs(lhs - rhs) > TOL:
            bad.append((t, lhs, rhs))
        a_prev = ts["a_total"][t - 1]
    check(not bad, "C5  a{t} − a{t−1} = Σ{d} u{t,d} − s{t}",
          f"(违反: {bad[:5]})" if bad else "")

    # C6 时滞库存动态 —— 核心创新①
    # ★ 必须含**回段回流**项 s(t−1−t_reprep,d)：回段列车整备后再上线。
    #   早期版本漏了这一项（P5），会把正确实现判为错。
    reprep = int(sc.get("reprep_steps", 0) or 0)
    ok6 = True
    bad = []
    for d in did:
        tp = tau[d]
        b_prev = sc["initial"].get(res["peak"], {}).get("standby_per_depot", {}).get(d, 0)
        for t in range(1, T + 1):
            p = t - tp
            x_p = ts["x"][d][p - 1] if p >= 1 else 0
            q = t - 1 - reprep
            s_q = ts["s"][d][q - 1] if q >= 1 else 0
            rhs = b_prev + x_p + s_q - ts["u"][d][t - 1]
            if abs(ts["b"][d][t - 1] - rhs) > TOL:
                bad.append((d, t, ts["b"][d][t - 1], rhs))
            b_prev = ts["b"][d][t - 1]
    if bad:
        ok6 = False
    check(ok6, f"C6  b{{t,d}} = b{{t−1,d}} + x{{t−τ,d}} − u{{t,d}}   ★核心创新①",
          f"(违反: {bad[:4]})" if bad else f"(τ = {tau})")

    bad = [(d, t) for d in did for t in range(1, T + 1) if ts["b"][d][t - 1] < 0]
    check(not bad, "C6  b{t,d} ≥ 0（不凭空出现列车）", f"(违反: {bad[:5]})" if bad else "")

    bad = [(d, t) for d in did for t in range(1, T + 1)
           if t <= tau[d] and ts["u"][d][t - 1] > 0]
    check(not bad, "C6  t ≤ τ{d} 时 u{t,d} = 0（时滞真的生效了）",
          f"(违反: {bad[:5]})" if bad else "")

    # C7 出库能力
    bad = []
    for d in depots:
        cap = umax[d["id"]] * dt / 60.0
        for t in range(1, T + 1):
            if ts["u"][d["id"]][t - 1] > cap + TOL:
                bad.append((d["id"], t, ts["u"][d["id"]][t - 1], cap))
    check(not bad, "C7  u{t,d} ≤ U{{step}} = u_max,d · Δ/60（列/h 先换算成列/步）",
          f"(违反: {bad[:5]})" if bad else
          f"(u_max {umax} 列/h × {dt}/60 → 每步 ≤ "
          f"{ {k: round(v * dt / 60, 2) for k, v in umax.items()} } 列)")

    # C8 车队总量
    bad = []
    for d in depots:
        tot = sum(ts["x"][d["id"]][t - 1] for t in range(1, T + 1))
        if tot > d["fleet_size"]:
            bad.append((d["id"], tot, d["fleet_size"]))
    check(not bad, "C8  Σ{t} x{t,d} ≤ n{d}（不凭空造车）",
          f"(违反: {bad[:5]})" if bad else "")

    # C9 最小保持间隔
    D = sc["min_routing_hold_steps"]
    bad = []
    for t in range(1, T - D + 2):
        if sum(ts["z"][k - 1] for k in range(t, t + D)) > 1:
            bad.append(t)
    check(not bad, f"C9  任意 {D} 步窗口内 z{{t}} 之和 ≤ 1   ★核心创新②",
          f"(违反窗口起点: {bad[:5]})" if bad else "")

    a_prev = {r: a0.get(r, 0) for r in rid}
    bad = []
    for t in range(1, T + 1):
        changed = any((ts["w"][r][t - 1] != (1 if a_prev[r] > 0 else 0)) for r in rid)
        if changed and ts["z"][t - 1] == 0:
            bad.append(t)
        a_prev = {r: ts["a"][r][t - 1] for r in rid}
    warn(not bad, "C9  z{t} 未覆盖全部结构变化（非致命，但结果可能不满足约束）",
         f"(时段: {bad[:5]})")

    # C10 区段通过能力
    A = {r["id"]: [1 if r["origin"] <= m < r["terminus"] else 0
                   for m in range(1, n_sec + 1)] for r in routings}
    overlap = [m for m in range(1, n_sec + 1) if sum(A[r][m - 1] for r in rid) >= 2]
    shared = L["min_headway_s"].get("shared_sections")
    if shared is None:
        warn(False, "min_headway_s.shared_sections 未声明，按叠加交路数 ≥2 推导",
             f"(重叠段 {overlap})")
        shared = overlap
    else:
        extra = sorted(set(overlap) - set(shared))
        if extra:
            print(f"          [注] 区段 {extra} 有多交路经过但适用普通间隔（配置已显式声明）")
    Cyc = {r["id"]: r["cycle_time_min"] for r in routings}
    bad, badcap = [], []
    for t in range(1, T + 1):
        for m in range(1, n_sec + 1):
            f = sum(A[r][m - 1] * 60.0 * ts["a"][r][t - 1] / Cyc[r] for r in rid)
            if abs(f - ts["F"][str(m)][t - 1]) > 0.01:
                bad.append((t, m, round(ts["F"][str(m)][t - 1], 2), round(f, 2)))
            h = L["min_headway_s"]["shared"] if m in shared else L["min_headway_s"]["exclusive"]
            if ts["F"][str(m)][t - 1] > 3600.0 / h + 0.01:
                badcap.append((t, m, round(ts["F"][str(m)][t - 1], 2), round(3600.0 / h, 2)))
    check(not bad, "C10 F{t,m} = Σ{r} A{r,m}·60·a{t,r}/T{r}",
          f"(违反: {bad[:4]})" if bad else "")
    check(not badcap, "C10 F{t,m} ≤ 3600/h_min（区段能力，紧间隔段最紧）",
          f"(违反: {badcap[:4]})" if badcap else f"(紧间隔段 m = {shared})")

    # C11 运力缺口线性化（v1.1：双断点）
    if "q_hat" in ts:
        C = L["capacity_pax"]
        rho1 = sc["crowding_rho_lower"]
        rho2 = sc["crowding_rho_upper"]
        bad1, bad2, n1 = [], [], 0
        for t in range(1, T + 1):
            for m in range(1, n_sec + 1):
                q = ts["q_hat"][str(m)][t - 1]
                f = ts["F"][str(m)][t - 1]
                e1 = max(0.0, q - rho1 * C * f)
                e2 = max(0.0, q - rho2 * C * f)
                if e1 > 1.0:
                    n1 += 1
                if abs(ts["g1"][str(m)][t - 1] - e1) > max(1.0, 0.02 * e1):
                    bad1.append((t, m, round(ts["g1"][str(m)][t - 1], 1), round(e1, 1)))
                if abs(ts["g2"][str(m)][t - 1] - e2) > max(1.0, 0.02 * e2):
                    bad2.append((t, m, round(ts["g2"][str(m)][t - 1], 1), round(e2, 1)))
        check(not bad1, "C11a g1{t,m} = max(0, q̂ − ρ{1}·C·F)　v1.1 双断点",
              f"(违反: {bad1[:4]})" if bad1 else f"(ρ{1} 断点被触发 {n1} 次)")
        check(not bad2, "C11b g2{t,m} = max(0, q̂ − ρ{2}·C·F)",
              f"(违反: {bad2[:4]})" if bad2 else "")
    else:
        check(False, "C11 缺少 q_hat，无法反算运力缺口（接口契约 §4.2 要求）")

    # ---------------- C 目标函数口径 ----------------
    head("C  目标函数口径一致性（summary 与 timeseries 必须对得上）")
    if "cost_terms" in res:
        ct = res["cost_terms"]
        g_sum = sum(ts["g2"][str(m)][t - 1] for t in range(1, T + 1)
                    for m in range(1, n_sec + 1))
        g1_sum = sum(ts["g1"][str(m)][t - 1] for t in range(1, T + 1)
                     for m in range(1, n_sec + 1))
        warn(abs(ct.get("crowd1_raw", g1_sum) - g1_sum) <= max(1.0, 0.01 * g1_sum),
             "cost_terms.crowd1_raw 与 Σ g1{t,m} 一致",
             f"({ct.get('crowd1_raw')} vs {g1_sum:.1f})")
        warn(abs(ct.get("crowd2_raw", g_sum) - g_sum) <= max(1.0, 0.01 * g_sum),
             "cost_terms.crowd2_raw 与 Σ g2{t,m} 一致",
             f"({ct.get('crowd2_raw')} vs {g_sum:.1f})")
        # ★ P6 修正后的口径：待班成本 = Σ b + Σ_{j<τ} x(t−j)
        #   （被唤醒但尚未上线的车也要计待命代价；只算 b 会让 τ 完全无代价）
        hold_b = sum(ts["b"][d][t - 1] for t in range(1, T + 1) for d in did)
        hold_x = sum(ts["x"][d][t - 1 - j]
                     for d in did for t in range(1, T + 1)
                     for j in range(tau[d]) if t - 1 - j >= 0)
        hold = hold_b + hold_x
        warn(abs(ct.get("hold_raw", hold) - hold) <= max(1.0, 0.01 * hold),
             "cost_terms.hold_raw 与 Σb + Σ准备区间 x 一致（P6 口径）",
             f"({ct.get('hold_raw')} vs b={hold_b} + x={hold_x} = {hold})")
    else:
        warn(False, "缺少 cost_terms，无法核对成本口径")

    check(isinstance(sm.get("objective"), (int, float)), "summary.objective 存在",
          f"(Z = {sm.get('objective')})")
    warn(sm.get("structure_changes", 0) <= math.ceil(T / D),
         f"结构变化次数 ≤ ⌈|T|/Δ_min⌉ = {math.ceil(T / D)}",
         f"(实际 {sm.get('structure_changes')})")

    # ---------------- D 交付卫生 ----------------
    head("D  交付卫生")
    warn(res["solver"].get("name") == "CBC", "求解器为 CBC", f"({res['solver'].get('name')})")
    warn(isinstance(res["solver"].get("runtime_s"), (int, float)), "记录了求解耗时")
    warn(not res.get("messages") or isinstance(res["messages"], list),
         "messages 为列表", f"({type(res.get('messages')).__name__})")

    # ---------------- 汇总 ----------------
    print()
    print("=" * 70)
    if FAIL:
        print(f"不通过：{len(FAIL)} 项")
        for f in FAIL:
            print(f"  - {f}")
    else:
        print("全部通过 —— 结果满足 C2–C11 / C14 / C15 的全部可反算约束")
    if WARN:
        print(f"\n告警 {len(WARN)} 项（不阻断，但建议确认）：")
        for w in WARN:
            print(f"  - {w}")
    print("=" * 70)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
