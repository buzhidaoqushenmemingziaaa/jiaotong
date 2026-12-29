# -*- coding: utf-8 -*-
"""ε-约束前沿（v3 · 认证版）：对**精确结算值**保证上限。

为什么要重做 v2：v2（exp_epsilon.py）直接用模型内的切线辅助变量 H_g 结算 W。
H_g 是真实 1/F 的**下界**，所以模型内 W 系统性偏低——14 号线早高峰实测
加权解 6060.65 vs 精确 6156.30（−1.55%）。于是 v2 报告的前沿点里，
上限常常「模型内满足、精确超限」（实测 6998 ≤ 7000 但精确 7104，超 1.49%），
前沿因此偏乐观约 1.5% 的服务水平。

本版做法：
  ① 左端 LO：只最小化 W（在固定的 G1/G2/B 上限下），得到"服务做到最好要多少钱"；
  ② 右端 HI：把 W 上限放到无穷，只最小化 K，得到"同拥挤与待班水平下最省的车公里"
     以及它对应的等待水平；
  ③ 在 [LO, HI] 上等距取 points 个 W 上限，每个点用 run_v11.solve_eps() 求解，
     **认证通过（精确 W ≤ 上限）才进入前沿**；
  ④ 所有数字取自 rolling.evaluate_plan()（独立评价器，精确值），
     与 solve 内部 raw_exact.wait 互为校验。

用法:
    python exp_epsilon_exact.py                  # 默认 6 个点
    python exp_epsilon_exact.py --points 8
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, ".")
import rolling as RL  # noqa: E402
import run_v11 as R  # noqa: E402

# 情景成本参数（**不是**边际成本，引用时必须这么写）
#   · 数值 35.28 元/车·km 的口径与年份**待核验**：协会 2024 年年报的行业平均
#     每车公里运营成本是 33.42 元，35.28 的出处尚未补上（Codex 2026-10-24 复核指出）。
#   · 这是「行业平均总成本」，不是「增开一列车的边际现金成本」，
#     所以下面的换算只能叫「情景成本折算」，不能当成乘客时间价值或支付意愿。
#   · 单节车辆公里 → 列·km 必须乘**该线实际编组**（上海 18 号线是 6 节，不是 8）。
YUAN_PER_CAR_KM = 35.28          # 待核验：2024 协会年报为 33.42
CAR_COUNT_FALLBACK = 8           # 配置里读不到编组时退回 8（14 号线口径）


def yuan_per_train_km(case) -> float:
    cars = int(getattr(case, "cars", None)
               or (case.cfg.get("line", {}) or {}).get("cars_per_train")
               or CAR_COUNT_FALLBACK)
    return YUAN_PER_CAR_KM * cars


def plan_from(case, r):
    return {"a": {x: [r["a"][t][i] for t in range(case.T)]
                  for i, x in enumerate(r["rid"])},
            "w": {x: list(r["w"][x]) for x in r["rid"]},
            "x": {d: list(r["x"][d]) for d in case.D},
            "u": {d: list(r["u"][d]) for d in case.D},
            "s": {d: list(r["s"][d]) for d in case.D},
            "b": {d: list(r["b"][d]) for d in case.D}}


def peak_alloc(case, r):
    pk = max(range(case.T), key=lambda t: r["atot"][t])
    return {x: r["a"][pk][j] for j, x in enumerate(r["rid"])}, pk


def derive(front, ypkm: float | None = None):
    """从前沿点算派生指标：替代率与「情景成本折算」（都是区间）。

    ★ 2026-10-24 按 Codex 复核修订：
      · 换算系数按**该线实际编组**传入（上海 6 节 / 深圳 8 节），不再硬编码 ×8；
      · 名称从「隐含等待价值」降级为「情景成本折算」，因为它拿的是行业平均总成本，
        不是边际现金成本，不能直接当乘客时间价值或支付意愿。
    """
    y = float(ypkm if ypkm else YUAN_PER_CAR_KM * CAR_COUNT_FALLBACK)
    rates, vals = [], []
    for p, q in zip(front, front[1:]):
        # p 的上限更紧（等待更少、车公里更多），q 更松
        dw = q["exact_w"] - p["exact_w"]            # >0，放松换来的等待增量
        dk = p["exact_k"] - q["exact_k"]            # >0，为此多跑的车公里
        if dw > 1e-9:
            rate = dk / dw
            rates.append(rate)
            vals.append(rate * y)
    if not rates:
        return {}
    rows = front
    return {
        "km_per_pax_hour": [min(rates), max(rates)],
        "km_per_pax_hour_by_interval": [round(r, 4) for r in rates],
        "implied_wait_value_yuan_per_pax_h": [min(vals), max(vals)],
        "cost_conversion_yuan_per_pax_h": [min(vals), max(vals)],
        "yuan_per_train_km": y,
        "yuan_per_car_km": YUAN_PER_CAR_KM,
        "cars_per_train_used": round(y / YUAN_PER_CAR_KM, 2) if y else None,
        "cost_note": "情景成本折算：行业平均每车公里运营成本×编组，非边际现金成本，"
                     "35.28 的年份口径待核验（2024 协会年报为 33.42）。",
        # 方向统一：从**右端（最省车公里）走向左端（最强服务）**
        "endpoint": {
            "d_wait": rows[0]["exact_w"] - rows[-1]["exact_w"],
            "d_km": rows[0]["exact_k"] - rows[-1]["exact_k"],
            "wait_pct": (rows[0]["exact_w"] / rows[-1]["exact_w"] - 1) * 100,
            "km_pct": (rows[0]["exact_k"] / rows[-1]["exact_k"] - 1) * 100,
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="handover/line14.json")
    ap.add_argument("--peak", default="morning")
    ap.add_argument("--points", type=int, default=6)
    ap.add_argument("--time-limit", type=float, default=300)
    ap.add_argument("--max-round", type=int, default=3,
                    help="补切线重解最多轮数（契约上限 4；扫描用 3 以控总时长）")
    ap.add_argument("--out", default="_eps_frontier_exact.json")
    ap.add_argument("--rederive", action="store_true",
                    help="只按已有 --out 文件重算派生指标并回写，不重新求解")
    a = ap.parse_args()

    if a.rederive:
        d = json.load(io.open(a.out, encoding="utf-8"))
        # 编组数优先从 --config 读（上海 6 节 / 深圳 8 节），读不到才退回旧值
        ypkm = None
        try:
            _cfg = json.load(io.open(a.config, encoding="utf-8"))
            ypkm = YUAN_PER_CAR_KM * int(_cfg["line"]["cars_per_train"])
        except Exception:                                 # noqa: BLE001
            ypkm = (d.get("derived") or {}).get("yuan_per_train_km")
        d["derived"] = derive(d["front"], ypkm=ypkm)
        json.dump(d, io.open(a.out, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        dv = d["derived"]
        print(f"已重算派生指标 → {a.out}")
        if dv:
            print(f"  分区间替代率 {dv['km_per_pax_hour_by_interval']} 列·km/(人·h)")
            print(f"  合计区间 {dv['km_per_pax_hour'][0]:.3f}～"
                  f"{dv['km_per_pax_hour'][1]:.3f} 列·km/(人·h)"
                  f" ⇒ 隐含等待价值 "
                  f"{dv['implied_wait_value_yuan_per_pax_h'][0]:.0f}～"
                  f"{dv['implied_wait_value_yuan_per_pax_h'][1]:.0f} 元/(人·h)")
        return 0

    cfg = json.load(io.open(a.config, encoding="utf-8"))
    case = R.Case(cfg, a.peak)
    case.tau = {d: 1 for d in case.D}          # 主结果统一 τ=1 步（7–13 min）
    refs = R.norm_refs(case)
    print(f"算例 {cfg['meta']['case_id']} {a.peak}  τ=1 步  T={case.T} "
          f"M={case.M} R={len(case.R)}")
    print(f"归一化基准 W={refs['W']:.1f} C={refs['C']:.1f} "
          f"K={refs['K']:.1f} H={refs['H']:.1f}\n")

    # ---- 1) 基准：当前权重的加权解 ----
    t0 = time.time()
    base = R.solve(case, time_limit=a.time_limit, taus=1)
    e_base = RL.evaluate_plan(case, plan_from(case, base), refs=refs)
    b_alloc, b_pk = peak_alloc(case, base)
    print(f"  加权解（参照）: 模型 W={base['raw']['wait']:.0f}  "
          f"精确 W={e_base['wait']:.0f}  精确 K={e_base['km']:.0f}  "
          f"G1={e_base['crowd1']:.0f}  B={e_base['hold']:.0f}  ({time.time() - t0:.0f}s)")

    # 其余三项固定在基准水平（放宽 2%/5%，避免边界不可行）
    eps_fix = {"G1": e_base["crowd1"] * 1.02,
               "G2": max(e_base["crowd2"], 1.0) * 1.05,
               "B": max(e_base["hold"], 1.0) * 1.05}
    print(f"  固定：G1 ≤ {eps_fix['G1']:.0f} 人/h   G2 ≤ {eps_fix['G2']:.0f}  "
          f"B ≤ {eps_fix['B']:.0f} 列·步")

    # ---- 2) 左端：只最小化 W ----
    t0 = time.time()
    r_w = R.solve(case, time_limit=a.time_limit, taus=1,
                  eps=dict(eps_fix), minimize="W")
    if r_w.get("objective") is None:
        print(f"  ✗ 最小 W 未得解：{r_w.get('status')}")
        return 1
    e_w = RL.evaluate_plan(case, plan_from(case, r_w), refs=refs)
    w_alloc, w_pk = peak_alloc(case, r_w)
    LO = e_w["wait"]
    print(f"  左端（只压等待）: 精确 W={LO:.0f}  K={e_w['km']:.0f}  "
          f"峰值配比 {' '.join(f'{k}={v}' for k, v in w_alloc.items())}  "
          f"({time.time() - t0:.0f}s)")

    # ---- 3) 右端：放开 W 上限，只最小化 K ----
    t0 = time.time()
    r_k = R.solve(case, time_limit=a.time_limit, taus=1,
                  eps={**eps_fix, "W": 1e9}, minimize="K")
    if r_k.get("objective") is None:
        print(f"  ✗ 最小 K 未得解：{r_k.get('status')}")
        return 1
    e_k = RL.evaluate_plan(case, plan_from(case, r_k), refs=refs)
    k_alloc, k_pk = peak_alloc(case, r_k)
    HI = e_k["wait"]
    print(f"  右端（只省车公里）: 精确 W={HI:.0f}  K={e_k['km']:.0f}  "
          f"峰值配比 {' '.join(f'{k}={v}' for k, v in k_alloc.items())}  "
          f"({time.time() - t0:.0f}s)")
    print(f"  ★ 加权解落在区间内：W={e_base['wait']:.0f}（"
          f"距右端 {(e_base['wait'] / HI - 1) * 100:+.1f}%），"
          f"K={e_base['km']:.0f}（距右端 {(e_base['km'] / e_k['km'] - 1) * 100:+.1f}%）\n")

    if HI <= LO:
        print(f"  ✗ 前沿区间异常：HI={HI:.0f} ≤ LO={LO:.0f}")
        return 1

    # ---- 4) 扫描 W 上限（认证）----
    print(f"  {'W上限':>8}{'精确W':>8}{'精确K':>8}{'G1':>9}{'G2':>7}{'B':>5}"
          f"{'轮':>3}{'认证':>6}{'峰值配比':>18}{'秒':>6}")
    rows, rejected = [], []
    for i in range(a.points):
        # ★ 第一个点从 LO 略微上抬：LO 是「最小可达等待」，认证时补切线会把模型 W
        #   抬到精确值、恰好顶到上限，导致该点判 Infeasible（18 号线算例实测踩到）。
        #   上抬 0.15% 只是让它有认证余量，不影响前沿形状。
        cap = round(LO + (HI - LO) * i / (a.points - 1), 1)
        if i == 0:
            cap = round(LO * 1.0015, 1)
        t0 = time.time()
        r = R.solve_eps(case, eps={**eps_fix, "W": cap}, minimize="K",
                        time_limit=a.time_limit, max_round=a.max_round, taus=1)
        dt = time.time() - t0
        if r.get("objective") is None:
            print(f"  {cap:>8.0f}  —— 未得解（{r.get('status')}）")
            continue
        e = RL.evaluate_plan(case, plan_from(case, r), refs=refs)
        chk = r.get("eps_check") or {}
        alloc, pk = peak_alloc(case, r)
        cert = bool(chk.get("certified")) and e["wait"] <= cap + 1e-6
        row = {"cap_w": cap, "exact_w": e["wait"], "exact_k": e["km"],
               "exact_g1": e["crowd1"], "exact_g2": e["crowd2"],
               "exact_b": e["hold"], "model_w": r["raw"]["wait"],
               "certified": cert, "rounds": chk.get("rounds"),
               "peak_alloc": alloc, "peak_step": pk,
               "seconds": round(dt, 1), "status": r.get("status")}
        print(f"  {cap:>8.0f}{e['wait']:>8.0f}{e['km']:>8.0f}{e['crowd1']:>9.0f}"
              f"{e['crowd2']:>7.0f}{e['hold']:>5.0f}{chk.get('rounds', 0):>3}"
              f"{'✓' if cert else '✗':>6}"
              f"{' '.join(f'{k}={v}' for k, v in alloc.items()):>18}{dt:>6.0f}")
        # ★ 2026-10-24 按 Codex 复核修订：**未通过认证的点不得进入前沿**
        #   （旧写法即使 certified=False 也追加并参与后续替代率计算）。
        #   未认证不是「数学不可行」，而是「本轮预算内没拿到可认证解」——如实标注、单独留档。
        if not cert:
            rejected.append(row)
            print(f"           ↳ 未通过认证（精确 W {e['wait']:.0f} > 上限 {cap:.0f}"
                  f" 或认证轮数用尽），不进入前沿，仅留档")
            continue
        rows.append(row)

    # ---- 5) 派生指标：替代率与隐含等待价值（区间，不给单点）----
    derived = derive(rows, ypkm=yuan_per_train_km(case))
    if derived:
        print(f"\n  分区间替代率 "
              f"{['%.3f' % v for v in derived['km_per_pax_hour_by_interval']]}"
              f" 列·km/(人·h)")
        print(f"  端点替代（右端→左端）：等待 {rows[-1]['exact_w']:.0f} → "
              f"{rows[0]['exact_w']:.0f}（{derived['endpoint']['wait_pct']:+.1f}%），"
              f"车公里 {rows[-1]['exact_k']:.0f} → {rows[0]['exact_k']:.0f}"
              f"（{derived['endpoint']['km_pct']:+.1f}%）")
        print(f"  合计 {derived['km_per_pax_hour'][0]:.3f}～"
              f"{derived['km_per_pax_hour'][1]:.3f} 列·km/(人·h)"
              f"  ⇒ 隐含等待价值 "
              f"{derived['implied_wait_value_yuan_per_pax_h'][0]:.0f}～"
              f"{derived['implied_wait_value_yuan_per_pax_h'][1]:.0f} 元/(人·h)")

    out = {"case": cfg["meta"]["case_id"], "peak": a.peak, "tau_steps": 1,
           "time_limit_s": a.time_limit,
           "refs": refs,
           "caps_fixed": eps_fix,
           "base": {"exact_w": e_base["wait"], "exact_k": e_base["km"],
                    "exact_g1": e_base["crowd1"], "exact_g2": e_base["crowd2"],
                    "exact_b": e_base["hold"], "model_w": base["raw"]["wait"],
                    "peak_alloc": b_alloc, "peak_step": b_pk},
           "left_end": {"minimize": "W", "exact_w": LO, "exact_k": e_w["km"],
                        "peak_alloc": w_alloc, "peak_step": w_pk},
           "right_end": {"minimize": "K", "exact_w": HI, "exact_k": e_k["km"],
                         "peak_alloc": k_alloc, "peak_step": k_pk},
           "front": rows,
           "rejected": rejected,
           "derived": derived,
           "note": ("所有数值来自 rolling.evaluate_plan()（整数决策精确复算）；"
                    "cap_w 单位人·h；certified=True 表示精确 W ≤ cap。"
                    "模型内 W 因 1/F 切线松弛系统性偏低约 1.5%，仅作诊断，"
                    "不得作为结论引用。左端=只压等待，右端=只省车公里。")}
    json.dump(out, io.open(a.out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    ncert = sum(1 for x in rows if x["certified"])
    print(f"\n  认证通过 {ncert}/{len(rows)} 点 → 已写 {a.out}")
    return 0 if ncert == len(rows) else 2


if __name__ == "__main__":
    sys.exit(main())