# -*- coding: utf-8 -*-
"""共同 refs 注入实验 v2（2026-11-08 按评审四条修正）。

v1 的错（全部已核）：
  ① 丢了共享需求：只注入 normalization，没注入 group_flow_pax_per_h，
     于是 B 回到断面差分代理 —— 不能说「两侧在共享需求下求解」；
  ② 把 `summary.objective` 当成 B 的内部近似目标 —— 它其实是 B 按其需求做的**精确结算**，
     内部求解目标在 `solver.objective`；两者相差还混入了代理需求 vs OD 需求的区别；
  ③ 百分比算错（0.00332648/0.097404 = 3.415%，不是 0.35%），且把「两个不同口径自报值之差」
     存成了方案差；
  ④ 两侧预算不同（B 120 s / A 180 s），且未做交叉可行性检查，不能断言残差来源。

v2 做法：沿用第一层的输入生成与顺序映射，两侧**同预算**，各侧分别记录
「内部求解目标 / 按共享需求精确结算值 / bound 与 gap / 完整方案 / 实际生效配置」。

用法: python align_common_refs_gai00.py [case] [budget_s]
输出: _common_refs_<case>_v2_20261108gai00.json
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
from pathlib import Path
PACKAGE = Path(__file__).resolve().parent.parent
ROOT = str(PACKAGE / "09_研究附件")
sys.path.insert(0, str(PACKAGE / "05_结算器"))
ENG = str(PACKAGE / "05_B引擎" / "rail_engine_v1.8_交付版")
sys.path.insert(0, ROOT)
sys.path.insert(0, ENG)

import od_demand  # noqa: E402
import rolling as RL  # noqa: E402
import run_case as RC  # noqa: E402
import run_v11 as A  # noqa: E402
from engine.demand import service_groups  # noqa: E402
from engine.topology import build_topology  # noqa: E402

PEAK = "morning"


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def group_flows(case, cfg):
    """第一层同款：返回 A 顺序 / B 顺序 / 映射。"""
    gsets, gpax = od_demand.regroup(case.dem, case.topo, list(range(len(case.routes))))
    rid_index = {r["id"]: i for i, r in enumerate(cfg["routings"])}
    cfg_obj = RC._load_config(cfg)
    b_groups = service_groups(cfg_obj, build_topology(cfg_obj))
    a_by_key = {tuple(sorted(g)): gi for gi, g in enumerate(gsets)}
    order = [a_by_key[tuple(sorted(rid_index[x] for x in g["routes"]))] for g in b_groups]
    gf_b = [[gpax[t][order[gi]] for gi in range(len(order))] for t in range(len(gpax))]
    mapping = [{"b_order": gi, "a_order": order[gi]} for gi in range(len(order))]
    return [[v for v in row] for row in gpax], gf_b, mapping


def plan_of_A(ra, case):
    return {"a": {x: [ra["a"][t][i] for t in range(case.T)]
                  for i, x in enumerate(ra["rid"])},
            "w": {x: list(ra["w"][x]) for x in ra["rid"]},
            "x": {d: list(ra["x"][d]) for d in case.D},
            "u": {d: list(ra["u"][d]) for d in case.D},
            "s": {d: list(ra["s"][d]) for d in case.D},
            "b": {d: list(ra["b"][d]) for d in case.D}}


def main():
    case_name = sys.argv[1] if len(sys.argv) > 1 else "line14"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 180.0
    cfg_raw = json.load(io.open(str(PACKAGE / "06_配套文件" / f"{case_name}.json"), encoding="utf-8"))
    for d in cfg_raw["depots"]:
        d["tau_steps"], d["tau_min"] = 1, None
    cfg_raw.setdefault("output", {}).update(
        {"write_csv": False, "write_json": False, "write_figures": False})

    # ---- 共享需求：沿用第一层生成方式（A 的 OD → 组客流，注入 B）----
    case_for_gf = A.Case(cfg_raw, PEAK)
    case_for_gf.tau = {d: 1 for d in case_for_gf.D}
    gf_a, gf_b, mapping = group_flows(case_for_gf, cfg_raw)

    cfg_b = copy.deepcopy(cfg_raw)
    cfg_b["demand"].setdefault("group_flow_pax_per_h", {})[PEAK] = gf_b

    # 共同基准：A 的口径（在**同 τ**下算）
    REF = A.norm_refs(case_for_gf)
    cfg_b["scenario"]["normalization"] = {"wait": REF["W"], "crowd": REF["C"],
                                          "km": REF["K"], "hold": REF["H"]}
    print(f"共同 refs：W={REF['W']:.2f} C={REF['C']:.2f} K={REF['K']:.2f} H={REF['H']:.2f}")
    print(f"预算：两侧各 {budget:.0f} s")

    # ---- B 求解（共享需求 + 同基准 + 同预算）----
    print("B 求解……")
    rb = RC.run_case(cfg_b, peak=PEAK, time_limit_s=budget)
    if rb.get("status") not in ("optimal", "Optimal"):
        raise SystemExit(f"B 未得解：{rb.get('status')}")
    ts = rb["timeseries"]
    plan_b = {k: {kk: list(vv) for kk, vv in ts[k].items()}
              for k in ("a", "w", "x", "u", "s", "b")}
    q_shared = ts.get("q_true")
    if isinstance(q_shared, dict):
        keys = sorted(q_shared, key=lambda x: int(x))
        q_shared = [[q_shared[k][t] for k in keys] for t in range(len(q_shared[keys[0]]))]

    # ---- A 求解（同基准 + 同预算；需求由同一配置派生）----
    print("A 求解……")
    case_a = A.Case(cfg_raw, PEAK)
    case_a.tau = {d: 1 for d in case_a.D}
    ra = A.solve(case_a, time_limit=budget, refs=REF, taus=1,
                 q_arr=q_shared, qg_arr=gf_a)
    if ra.get("objective") is None:
        raise SystemExit(f"A 未得解：{ra.get('status')}")
    plan_a = plan_of_A(ra, case_a)

    # ---- 同一精确结算器、同一共享需求与共享 refs 复评两侧方案 ----
    e_b = RL.evaluate_plan(case_a, plan_b, q=q_shared, qg=gf_a, refs=REF)
    e_a = RL.evaluate_plan(case_a, plan_a, q=q_shared, qg=gf_a, refs=REF)

    b_internal = (rb.get("solver") or {}).get("objective")
    b_settled = (rb.get("summary") or {}).get("objective")   # B 按自身需求精确结算
    a_internal = ra["objective"]                              # A 的内部（切线近似）目标

    def rel(x, base):
        return None if (x is None or not base) else (x - base) / base * 100

    print(f"\n{'':8s}{'内部求解目标':>16s}{'精确结算(共享输入/refs)':>26s}")
    print(f"{'B':8s}{b_internal!s:>16s}{e_b['objective']:>26.12f}")
    print(f"{'A':8s}{a_internal:>16.12f}{e_a['objective']:>26.12f}")
    print(f"\nB：自身精确结算 {b_settled:.12f}；与共享需求精确值差 "
          f"{(e_b['objective'] - b_settled):+.6f}（{rel(e_b['objective'], b_settled):+.3f}%）"
          " ← 这部分是**需求输入不同**造成的，不是线性化误差")
    print(f"方案精确差：B − A = {(e_b['objective'] - e_a['objective']):+.8f}"
          f"（{rel(e_b['objective'], e_a['objective']):+.4f}%）")
    print("注：两侧预算相同，但**交叉可行性未核验**，该结果只作初步观察。")

    out = {"case": case_name, "peak": PEAK, "budget_s": budget,
           "common_refs": REF,
           "shared_input": {"group_order_mapping": mapping,
                            "q_sha256": hashlib.sha256(
                                json.dumps(q_shared).encode()).hexdigest(),
                            "qg_A_sha256": hashlib.sha256(
                                json.dumps(gf_a).encode()).hexdigest(),
                            "qg_B_sha256": hashlib.sha256(
                                json.dumps(gf_b).encode()).hexdigest()},
           "B": {"internal_objective": b_internal,
                 "settled_own_demand": b_settled,
                 "exact_shared_input": e_b["objective"],
                 "solver": rb.get("solver"),
                 "plan": plan_b},
           "A": {"internal_objective": a_internal,
                 "exact_shared_input": e_a["objective"],
                 "status": ra.get("status"), "proven": ra.get("proven"),
                 "elapsed": ra.get("elapsed"), "lower_bound": ra.get("lower_bound"),
                 "gap": ra.get("gap"), "plan": plan_a},
           "diffs": {
               "B_own_vs_shared_exact": e_b["objective"] - (b_settled or 0),
               "B_own_vs_shared_exact_pct": rel(e_b["objective"], b_settled),
               "exact_B_minus_exact_A": e_b["objective"] - e_a["objective"],
               "exact_rel_pct": rel(e_b["objective"], e_a["objective"]),
               "note": "同一精确结算器 + 同一共享输入 + 同一 refs 下的方案差；"
                       "尚未做交叉可行性检查，不可归因残差来源。"},
           "cross_feasibility": "未核验（下一步：A 方案过 B 的校验、B 方案过 A 的 C1–C15）",
           "conclusion_scope": "仅本次两方案；两侧求解输入相同（共享 q/qg）、refs 相同、预算相同，"
                               "但交叉可行性未核验，结论只作初步观察。"}
    cfgp = str(PACKAGE / "06_配套文件" / "实际生效配置" / f"_common_refs_cfg_{case_name}_20261108gai00.json")
    json.dump(cfg_b, io.open(cfgp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    out["effective_config"] = {"path": os.path.basename(cfgp),
                               "sha256": sha_file(cfgp)}
    path = f"{ROOT}\\_common_refs_{case_name}_v2_20261108gai00.json"
    json.dump(out, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n已写出 {path}")


if __name__ == "__main__":
    main()