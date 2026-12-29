# -*- coding: utf-8 -*-
"""C1–C15 方案级审计 v4（2026-11-08 按评审四条缺陷重写）。

v3 的缺陷（评审实测，全部成立）：
  ① **C15 没接入** —— 折返容量降到 1 列/h 仍全通过；
  ② **整数检查前先 int()** —— 在线车数 +0.9 被截断后全通过；
  ③ **未知交路/缺车辆段被静默忽略** —— 凭空加 1000 列也不报错；
  ④ **C12 自造限制** —— 要求首步不低于初始在线，而模型允许首步收车（误报）；
另：C4 用同一个和自比是恒等式，改标「派生量重建」；C11 可用共享 q 与方案频率重建。

v4 规则：
  · 先做**原始数据校验**（类型/整数性/负值/未知交路/缺段），不合格直接判「原始数据不合格」，
    不做任何 int() 规整；
  · C4 标为派生量重建（pass=None，不计入通过）；
  · C12 改为「初始库存分解自洽 + 首步状态可由初始库存解释」，不再要求首步单调不减；
  · C11 用 g = max(0, q − ρ·C·F) 重建并核验拥挤成本；方案若带 g 则比对；
  · 增补建模条件「r0 全程开行」（A 侧模型约束），单列不计入 C 编号。
"""
from __future__ import annotations

import hashlib
import io
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")
from pathlib import Path
PACKAGE = Path(__file__).resolve().parent.parent
ROOT = str(PACKAGE / "09_研究附件")
sys.path.insert(0, str(PACKAGE / "05_结算器"))
sys.path.insert(0, ROOT)

import run_v11 as A  # noqa: E402

TOL = 1e-6


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def worst(items):
    if not items:
        return {"max_violation": 0.0, "at": None, "n": 0}
    m = max(items, key=lambda x: x[2])
    return {"max_violation": m[2], "at": f"t={m[0]} {m[1]}", "n": len(items)}


def validate_raw(plan, case):
    """原始数据校验：标识集合完全匹配、长度=T、有限、整数、非负；不做任何规整。

    v5（评审 2026-11-09）：此前会漏检「序列多出第 17 步」「多出未知车辆段」，
    且 NaN / 缺 w[r0] 会抛异常而不是返回「原始数据不合格」。
    """
    import math
    probs = []
    want_routes, want_depots = set(case.R), set(case.D)
    for key in ("a", "w"):
        got = set(plan.get(key) or {})
        if got != want_routes:
            probs.append(f"{key} 交路集合不匹配：多 {sorted(got - want_routes)}，"
                         f"缺 {sorted(want_routes - got)}")
    for key in ("x", "u", "s", "b"):
        got = set(plan.get(key) or {})
        if got != want_depots:
            probs.append(f"{key} 车辆段集合不匹配：多 {sorted(got - want_depots)}，"
                         f"缺 {sorted(want_depots - got)}")

    def check_series(key, ident, arr, binary=False):
        if not isinstance(arr, list):
            probs.append(f"{key}[{ident}] 不是列表")
            return
        if len(arr) != case.T:
            probs.append(f"{key}[{ident}] 长度 {len(arr)} ≠ T={case.T}")
        for t, v in enumerate(arr):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                probs.append(f"{key}[{ident}][{t}] 非数值 {v!r}")
                continue
            if not math.isfinite(v):
                probs.append(f"{key}[{ident}][{t}] 非有限值 {v!r}")
                continue
            if binary:
                if v not in (0, 1):
                    probs.append(f"{key}[{ident}][{t}]={v} 非 0/1")
            elif abs(v - round(v)) > 1e-9:
                probs.append(f"{key}[{ident}][{t}]={v} 非整数")
            elif v < 0:
                probs.append(f"{key}[{ident}][{t}]={v} 为负")

    for rid in sorted(want_routes & set(plan.get("a") or {})):
        check_series("a", rid, plan["a"][rid])
    for rid in sorted(want_routes & set(plan.get("w") or {})):
        check_series("w", rid, plan["w"][rid], binary=True)
    for key in ("x", "u", "s", "b"):
        for dd in sorted(want_depots & set(plan.get(key) or {})):
            check_series(key, dd, plan[key][dd])
    return probs


def check_C12(c, atot, uq, sq):
    """C12：初始库存分解自洽 + 首步 atot = a0 + u0 − s0。

    ★ 只核「可由初始库存解释」，**不要求首步不低于初始在线**：
      模型允许首步净收车（C5 本身就写成 a0 − a−1 = u0 − s0）。
    """
    viol = []
    for dd in c.D:
        parts = (c.A0.get(dd, 0) + c.b0.get(dd, 0) + c.P0.get(dd, 0)
                 + c.E0.get(dd, 0) + c.I0.get(dd, 0))
        rhs = c.n_d[dd] - c.M_d.get(dd, 0)
        if abs(rhs - parts) > TOL:
            viol.append((0, f"{dd} n−m={rhs}≠分项和{parts}", abs(rhs - parts)))
    prev = sum(c.a0.values())
    rhs0 = prev + sum(uq[dd][0] for dd in c.D) - sum(sq[dd][0] for dd in c.D)
    if abs(atot[0] - rhs0) > TOL:
        viol.append((0, f"首步 atot={atot[0]}≠a0+u−s={rhs0}", abs(atot[0] - rhs0)))
    return viol


def audit(case, plan, q_shared=None, q_source="case.q_hat"):
    c = case
    raw_problems = validate_raw(plan, c)
    if raw_problems:
        return {"raw_ok": False, "raw_problems": raw_problems[:20],
                "raw_problem_n": len(raw_problems)}, None

    rid = [x for x in c.R if x in plan["a"]]
    T = c.T
    a = {x: [int(round(plan["a"][x][t])) for t in range(T)] for x in rid}
    w = {x: [int(plan["w"][x][t]) for t in range(T)] for x in rid}
    xq = {d: [int(round(plan["x"][d][t])) for t in range(T)] for d in c.D}
    uq = {d: [int(round(plan["u"][d][t])) for t in range(T)] for d in c.D}
    sq = {d: [int(round(plan["s"][d][t])) for t in range(T)] for d in c.D}
    bq = {d: [int(round(plan["b"][d][t])) for t in range(T)] for d in c.D}
    atot = [sum(a[x][t] for x in rid) for t in range(T)]
    res = {}

    viol = []
    for r in rid:
        K = sorted(c.Kr[r])
        for t in range(T):
            if a[r][t] not in K:
                viol.append((t, f"{r} a={a[r][t]}∉K_r", min(abs(a[r][t] - k) for k in K)))
    res["C1C2"] = {"spec": "a{t,r} ∈ K{r}", "check": "档位集合成员性（λ 唯一+映射的等价形式）",
                   **worst(viol)}

    viol = []
    for r in rid:
        amax = max(c.Kr[r])
        for t in range(T):
            if a[r][t] < c.a_min * w[r][t]:
                viol.append((t, f"{r} 低于开行下限", c.a_min * w[r][t] - a[r][t]))
            if a[r][t] > amax * w[r][t]:
                viol.append((t, f"{r} 高于开行上限", a[r][t] - amax * w[r][t]))
    res["C3"] = {"spec": "a_min·w ≤ a ≤ a_max·w", "check": "逐时段逐交路", **worst(viol)}

    res["C4"] = {"spec": "a{t} = Σ{r} a{t,r}", "check": "派生量重建（恒等式，不作为独立检查）",
                 "max_violation": 0.0, "at": None, "n": 0, "pass": None}

    viol = [(t, f"atot={atot[t]}>{c.n_avail}", atot[t] - c.n_avail)
            for t in range(T) if atot[t] > c.n_avail + TOL]
    res["C14"] = {"spec": "a{t} ≤ n_avail", "check": f"n_avail={c.n_avail}", **worst(viol)}

    viol = []
    for t in range(T):
        prev = sum(c.a0.values()) if t == 0 else atot[t - 1]
        lhs = atot[t] - prev
        rhs = sum(uq[d][t] for d in c.D) - sum(sq[d][t] for d in c.D)
        if abs(lhs - rhs) > TOL:
            viol.append((t, f"净增{lhs}vs u−s={rhs}", abs(lhs - rhs)))
    res["C5"] = {"spec": "a{t}−a{t−1}=Σu−Σs（t=0 用初始在线）", "check": "允许首步净收车",
                 **worst(viol)}

    viol = []
    for d in c.D:
        tau = c.tau.get(d, 0)
        for t in range(T):
            b_prev = c.b0.get(d, 0) if t == 0 else bq[d][t - 1]
            pp = t - tau
            qq = t - 1 - c.reprep
            rhs = b_prev + (xq[d][pp] if pp >= 0 else 0) \
                + (sq[d][qq] if qq >= 0 else 0) - uq[d][t]
            if abs(bq[d][t] - rhs) > TOL:
                viol.append((t, f"{d} b递推", abs(bq[d][t] - rhs)))
    res["C6"] = {"spec": "b{t,d}=b{t−1,d}+x{t−τ,d}+s{t−1−reprep,d}−u{t,d}",
                 "check": "逐车场逐时段（含 τ 到达与回流）", **worst(viol)}

    viol = []
    for d in c.D:
        for t in range(T):
            if uq[d][t] > c.U_step[d] + TOL:
                viol.append((t, f"{d} u={uq[d][t]}>{c.U_step[d]}", uq[d][t] - c.U_step[d]))
    res["C7"] = {"spec": "u ≤ U_step = u_max·Δ/60", "check": "列/步", **worst(viol)}

    viol = []
    for d in c.D:
        used = sum(xq[d])
        if used > c.I0[d] + TOL:
            viol.append((0, f"{d} Σx={used}>I0={c.I0[d]}", used - c.I0[d]))
    res["C8"] = {"spec": "Σx{t,d} ≤ I0(d)", "check": "初始休眠库存", **worst(viol)}

    viol = []
    for t in range(T):
        s_tot = sum(sq[d][t] for d in c.D)
        prev = atot[t - 1] if t >= 1 else sum(c.a0.values())
        if s_tot > prev + TOL:
            viol.append((t, f"Σs={s_tot}>a{{t−1}}={prev}", s_tot - prev))
    res["C8b"] = {"spec": "Σs{t,d} ≤ a{t−1}", "check": "禁免费循环", **worst(viol)}

    viol = []
    for t in range(T):
        u_tot = sum(uq[d][t] for d in c.D)
        s_tot = sum(sq[d][t] for d in c.D)
        if u_tot > 0 and s_tot > 0:
            viol.append((t, f"u={u_tot}且s={s_tot}", min(u_tot, s_tot)))
    res["C8c"] = {"spec": "同一步 Σu 与 Σs 不得同时为正（全线）",
                  "check": "人为简化假设，须在论文声明", **worst(viol)}

    z = [0] * T
    for t in range(1, T):
        if any(w[x][t] != w[x][t - 1] for x in rid):
            z[t] = 1
    viol = []
    for t in range(0, T - c.dmin + 1):
        s = sum(z[t:t + c.dmin])
        if s > 1:
            viol.append((t, f"Δmin内z和={s}", s - 1))
    res["C9"] = {"spec": "任意 Δmin 步内 Δw 至多一次", "check": f"Δmin={c.dmin}", **worst(viol)}

    viol = []
    for t in range(T):
        for m in range(c.M):
            flow = sum(c.A[x][m] * 60.0 * a[x][t] / c.Tcyc[x] for x in rid)
            cap = 3600.0 / c.h_min[m]
            if flow > cap + TOL:
                viol.append((t, f"m={m+1} {flow:.3f}/{cap:.3f}", flow - cap))
    res["C10"] = {"spec": "Σ A·60·a/T ≤ 3600/h_min", "check": "逐时段逐区段", **worst(viol)}

    # ★ C15（v3 漏掉）：按折返资源聚合，含**起点与终点**
    caps = {t["station"]: t["capacity_tph"] for t in c.cfg["turnbacks"]}
    ends = {c.R[i]: (c.routes[i]["origin"], c.routes[i]["terminus"])
            for i in range(len(c.R))}
    viol = []
    for st, cap in caps.items():
        for t in range(T):
            flow = sum(60.0 * a[x][t] / c.Tcyc[x] for x in rid
                       if x in ends and st in ends[x])
            if flow > cap + TOL:
                viol.append((t, f"站{st} {flow:.3f}/{cap:.3f}", flow - cap))
    res["C15"] = {"spec": "Σ{r: s∈{起点,终点}} 60a/T ≤ Cap_s", "check": "按折返资源聚合",
                  **worst(viol)}

    # ★ C11（v5）：用**实际求解输入的共享断面客流**与方案频率重建 g。
    #   说明：这是「缺口重建」，**未**与保存的辅助变量 g 或结算分项逐项对照，
    #   不能宣称「拥挤成本已独立核验」。
    Q = q_shared if q_shared is not None else c.q_hat
    viol = []
    g_sum1 = g_sum2 = 0.0
    for t in range(T):
        for m in range(c.M):
            F = sum(c.A[x][m] * 60.0 * a[x][t] / c.Tcyc[x] for x in rid)
            q = Q[t][m]
            g1 = max(0.0, q - c.rho1 * c.C * F)
            g2 = max(0.0, q - c.rho2 * c.C * F)
            g_sum1 += g1
            g_sum2 += g2
            if g2 > g1 + TOL:            # 双断点必须满足 g2 ≤ g1
                viol.append((t, f"m={m+1} g2>{g1}", g2 - g1))
    res["C11"] = {"spec": "g1=max(0,q−ρ1CF)、g2=max(0,q−ρ2CF)、g2≤g1",
                  "check": "由共享 q 与方案频率**重建缺口**（未与保存的 g / 结算分项对照）",
                  "q_source": q_source,
                  "reconstructed_g1_sum": g_sum1, "reconstructed_g2_sum": g_sum2,
                  **worst(viol)}

    # ★ C12（v4）：初始库存分解自洽 + 首步状态可由初始库存解释（不要求单调不减）
    res["C12"] = {"spec": "初始分解 n−m=A0+b0+P0+E0+I0；首步 atot=a0+u−s",
                  "check": "允许首步净收车（不再要求单调）",
                  **worst(check_C12(c, atot, uq, sq))}

    viol = []
    for r in rid:
        for t in range(T):
            if w[r][t] not in (0, 1):
                viol.append((t, f"{r} w 非0/1", 1.0))
    for d in c.D:
        for arr in (xq[d], uq[d], sq[d], bq[d]):
            for t in range(T):
                if arr[t] < 0:
                    viol.append((t, f"{d} 负值", -arr[t]))
    res["C13"] = {"spec": "a/x/u/s/b 非负整数、w 二元",
                  "check": "原始数据校验阶段已判类型与整数性", **worst(viol)}

    # 建模条件（非 C 编号）：A 侧模型要求 r0 全程开行
    viol = [(t, f"r0 w={w['r0'][t]}", 1.0) for t in range(T)
            if "r0" in w and w["r0"][t] != 1]
    res["r0on"] = {"spec": "r0 全程开行（A 侧建模条件）", "check": "仅 A 侧模型强制",
                   **worst(viol)}

    for k, v in res.items():
        if v.get("pass", "unset") == "unset":
            v["pass"] = (v["max_violation"] is not None and v["max_violation"] <= TOL)
    return {"raw_ok": True, "raw_problems": []}, res


def main():
    case_name = sys.argv[1] if len(sys.argv) > 1 else "line14"
    sides = sys.argv[2].split(",") if len(sys.argv) > 2 else ["A", "B"]
    import os as _os
    src = _os.environ.get("AUDIT_SRC") or f"{ROOT}\\_common_refs_{case_name}_v2_20261108gai00.json"
    d = json.load(io.open(src, encoding="utf-8"))
    eff = str(PACKAGE / "06_配套文件" / "实际生效配置" / Path(d["effective_config"]["path"]).name)
    fp_ok = sha_file(eff) == d["effective_config"]["sha256"]
    if not fp_ok:
        print("★ 配置身份未确认：生效配置指纹与求解记录不一致，本次审计中止。")
        out = {"case": case_name, "config": d["effective_config"]["path"],
               "fingerprint_match": False,
               "verdict": "配置身份未确认（指纹不一致），拒绝输出验收结论",
               "sides": {}}
        path = f"{ROOT}\\_constraint_audit_{case_name}_globalstop_20261109gai00.json"
        path = str(PACKAGE / "12_验收记录" / (Path(path).stem.replace("gai00", "gai01") + ".json"))
        json.dump(out, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"已写出 {path}")
        return
    cfg = json.load(io.open(eff, encoding="utf-8"))
    case = A.Case(cfg, "morning")
    case.tau = {x: 1 for x in case.D}
    print(f"生效配置：{d['effective_config']['path']}（指纹一致）")

    # ★ 取**实际求解用的共享断面客流**（由生效配置派生，与 B 求解时同源）
    import hashlib as _h
    ENG = str(PACKAGE / "05_B引擎" / "rail_engine_v1.8_交付版")
    if ENG not in sys.path:
        sys.path.insert(0, ENG)
    import run_case as RC
    from engine.demand import prepare_demand
    q_shared = prepare_demand(RC._load_config(cfg), "morning")["true"]
    q_hash = _h.sha256(json.dumps(q_shared).encode()).hexdigest()
    rec_hash = (d.get("shared_input") or {}).get("q_sha256")
    q_ok = (rec_hash is None) or (q_hash == rec_hash)
    print(f"共享客流哈希：{q_hash[:16]}… 与求解记录{'一致' if q_ok else '不一致'}"
          f"（max|q_shared−case.q_hat| 见下）")
    if not q_ok:
        print("★ 共享客流与求解记录不一致，本次审计中止（避免用错输入）。")
        return
    dq = max(abs(q_shared[t][m] - case.q_hat[t][m])
             for t in range(case.T) for m in range(case.M))
    print(f"共享 q 与 case.q_hat 最大差：{dq:.6f} 人/h\n")

    out = {"case": case_name, "config": d["effective_config"]["path"],
           "fingerprint_match": fp_ok, "tolerance": TOL, "sides": {}}
    order = ["C1C2", "C3", "C4", "C5", "C6", "C7", "C8", "C8b", "C8c", "C9",
             "C10", "C15", "C11", "C12", "C13", "C14", "r0on"]
    for side in sides:
        raw, res = audit(case, d[side]["plan"], q_shared=q_shared,
                         q_source="生效配置派生的共享断面客流")
        out["sides"][side] = {"raw": raw, "constraints": res}
        print(f"=== {side}")
        if not raw["raw_ok"]:
            print("  原始数据不合格：", raw["raw_problems"][:5])
            continue
        print(f"{'项':6s}{'最差残差':>12s}{'位置':>26s}{'判定':>8s}")
        for k in order:
            v = res[k]
            mv = v["max_violation"]
            st = "派生" if v["pass"] is None else ("通过" if v["pass"] else "不通过")
            print(f"{k:6s}{('—' if mv is None else f'{mv:.3e}'):>12s}"
                  f"{str(v['at'] or '—')[:26]:>26s}{st:>8s}")
        npass = sum(1 for k in order if res[k]["pass"] is True)
        nfail = sum(1 for k in order if res[k]["pass"] is False)
        nder = sum(1 for k in order if res[k]["pass"] is None)
        print(f"—— 通过 {npass} / 不通过 {nfail} / 派生不复核 {nder}\n")

    path = f"{ROOT}\\_constraint_audit_{case_name}_{'_'.join(sides)}_v2_20261108gai00.json"
    path = str(PACKAGE / "12_验收记录" / (Path(path).stem.replace("gai00", "gai01") + ".json"))
    json.dump(out, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"已写出 {path}")


if __name__ == "__main__":
    main()
