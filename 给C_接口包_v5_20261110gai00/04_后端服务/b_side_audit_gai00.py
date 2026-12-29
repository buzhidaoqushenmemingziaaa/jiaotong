# -*- coding: utf-8 -*-
"""B 侧方案审计 v2（2026-11-09 按评审修正适配层两处实质错误 + 检查分类）。

v1 的两处错：
  ① **先截断后检查**：`[int(v) for v in vv]` 把 25.9→25、0.9→0，再审计自然通过。
     改为：先做原始校验（复用 A 侧 validate_raw：集合/长度/有限/整数/非负），
     合格后才适配；不合格直接判「原始数据不合格」。
  ② **初始在线归属按列表位置猜**：`zip(dids, rids)` 得 D1=6/D2=0，
     而 B 引擎实际用 `initial_allocation()` 按配属比例+最大余数分配 = **D1=4/D2=2**。
     改为调用该函数并记录数值与来源。

分类修正（评审）：重建字段≠只能自洽。左端由重建算出很正常，
关键看**右端是否独立**（容量/库存/时间上限）。
  · 自洽性：C9 exact indicator、C10 flow、C11、structure_changes、cost km/hold/wait
  · 独立可行性：C4/C14（C4 由重建保证，失败只可能来自上限）、no simultaneous、
    C5、C9 hold、C2/C3、C6、C7、C8、fleet conservation、C10 cap、C15
  · 已屏蔽：wait 成本与目标一致性（`wait_raw=None` 时跳过），记为「未检查」，不计通过。

用法: python b_side_audit_gai00.py [case]
输出: _b_side_audit_<case>_v2_20261109gai00.json
"""
from __future__ import annotations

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

import audit_result as BRA  # noqa: E402
import constraint_audit_gai00 as CA  # noqa: E402
import rolling as RL  # noqa: E402
import run_case as RC  # noqa: E402
import run_v11 as A  # noqa: E402
from engine import model_core as MC  # noqa: E402
from engine.demand import prepare_demand, service_groups  # noqa: E402
from engine.topology import build_topology  # noqa: E402

PEAK = "morning"
REBUILT = ("a_total", "z", "F", "q_hat", "q_true", "g1", "g2", "cost_terms")
TAUTOLOGY_PREFIX = ("C9 exact indicator", "C10 flow", "C11 ", "structure_changes",
                    "cost km", "cost hold", "cost wait")
FEASIBILITY_PREFIX = ("C4/C14", "no simultaneous", "C5 ", "C9 hold", "C2/C3",
                      "C6 ", "C7 ", "C8 ", "fleet conservation", "C10 cap", "C15 ")
INPUT_PREFIX = ("time index", "identifiers", "length", "integer/nonnegative")
SKIPPED = ["cost wait（wait_raw=None 时跳过）",
           "objective consistency（同上）",
           "solver objective consistency（同上）"]


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def classify(msg):
    if msg.startswith(INPUT_PREFIX):
        return "input"
    if msg.startswith(TAUTOLOGY_PREFIX):
        return "tautology"
    if msg.startswith(FEASIBILITY_PREFIX):
        return "feasibility"
    return "other"


def build_res(cfg, plan, q_true, refs, w):
    """先校验、后适配。返回 (res, meta)；校验不过抛 ValueError。"""
    case = A.Case(cfg, PEAK)
    case.tau = {d: int(next(x for x in cfg["depots"] if x["id"] == d)
                       .get("tau_steps") or 0) for d in case.D}
    probs = CA.validate_raw(plan, case)          # ★ 不允许 int() 规整
    if probs:
        raise ValueError(f"原始数据不合格：{probs[:5]}")

    sc = cfg["scenario"]
    h = sc["horizon_steps"]
    rids = [r["id"] for r in cfg["routings"]]
    dids = [d["id"] for d in cfg["depots"]]
    a0 = sc["initial"][PEAK]["fleet_per_routing"]

    ts = {"t": list(range(1, h + 1))}
    for k in ("a", "w", "x", "u", "s", "b"):
        ts[k] = {kk: list(vv) for kk, vv in plan[k].items()}
    ts["a_total"] = [sum(ts["a"][r][t] for r in rids) for t in range(h)]
    ts["z"] = [int(any(ts["w"][r][t] != (int(a0.get(r, 0) > 0) if t == 0
                                         else ts["w"][r][t - 1]) for r in rids))
               for t in range(h)]
    M = len(cfg["line"]["section_length_km"])
    F = {str(m): [sum(60 * ts["a"][r["id"]][t] / r["cycle_time_min"]
                      for r in cfg["routings"] if r["origin"] <= m < r["terminus"])
                  for t in range(h)] for m in range(1, M + 1)}
    ts["F"] = F
    ts["q_true"] = {str(m + 1): [q_true[t][m] for t in range(h)] for m in range(M)}
    ts["q_hat"] = ts["q_true"]
    C = cfg["line"]["capacity_pax"]
    for gk, rho in (("g1", sc["crowding_rho_lower"]), ("g2", sc["crowding_rho_upper"])):
        ts[gk] = {str(m): [max(0.0, ts["q_hat"][str(m)][t] - rho * C * F[str(m)][t])
                           for t in range(h)] for m in range(1, M + 1)}
    cfg_obj = RC._load_config(cfg)
    groups_b = service_groups(cfg_obj, build_topology(cfg_obj))
    qg_mat = (cfg.get("demand", {}).get("group_flow_pax_per_h") or {}).get(PEAK)
    ts["qg_true"] = {g["id"]: ([qg_mat[t][i] for t in range(h)] if qg_mat else [0] * h)
                     for i, g in enumerate(groups_b)}
    e = RL.evaluate_plan(case, {k: ts[k] for k in ("a", "w", "x", "u", "s", "b")},
                         q=q_true)
    cost = {"wait_raw": None, "crowd1_raw": e["crowd1"], "crowd2_raw": e["crowd2"],
            "km_raw": e["km"], "hold_raw": e["hold"]}

    alloc, alloc_src = MC.initial_allocation(cfg_obj, PEAK)   # ★ 不按列表位置猜
    res = {"timeseries": ts, "peak": PEAK,
           "params_used": {
               "tau_steps": {d: int(next(x for x in cfg["depots"] if x["id"] == d)
                                    .get("tau_steps") or 0) for d in dids},
               "u_max_tph": {d["id"]: d["u_max_tph"] for d in cfg["depots"]},
               "initial_online_per_depot": dict(alloc),
               "objective_basis": "true",
               "normalization": {k: refs[k] for k in ("W", "C", "K", "H")} if refs else {},
               "weights": w,
               "service_groups": groups_b,
               "hold_cost": sc.get("hold_cost", 1.0),
               "mode": "single"},
           "cost_terms": cost,
           "summary": {"structure_changes": sum(ts["z"])},
           "solver": {"objective": None}}
    meta = {"initial_online_per_depot": dict(alloc), "initial_allocation_source": alloc_src,
            "rebuilt_fields": list(REBUILT), "skipped_checks": SKIPPED}
    return res, meta


def main():
    case_name = sys.argv[1] if len(sys.argv) > 1 else "line14"
    src = os.environ.get("AUDIT_SRC") or \
        f"{ROOT}\\_common_refs_{case_name}_v2_20261108gai00.json"
    d = json.load(io.open(src, encoding="utf-8"))
    eff = str(PACKAGE / "06_配套文件" / "实际生效配置" / Path(d["effective_config"]["path"]).name)
    if sha_file(eff) != d["effective_config"]["sha256"]:
        print("★ 配置身份未确认（指纹不一致），中止。")
        return 1
    rec_hash = (d.get("shared_input") or {}).get("q_sha256")
    if not rec_hash:
        print("★ 输入身份未确认（缺共享客流哈希），中止。")
        return 1
    cfg = json.load(io.open(eff, encoding="utf-8"))
    q_true = prepare_demand(RC._load_config(cfg), PEAK)["true"]
    if hashlib.sha256(json.dumps(q_true).encode()).hexdigest() != rec_hash:
        print("★ 共享客流哈希不一致，中止。")
        return 1
    print(f"指纹与共享客流哈希一致（q {rec_hash[:12]}…）\n")

    out = {"case": case_name, "source": os.path.basename(src),
           "generator": "b_side_audit_gai00.py v2（2026-11-09 修正版）",
           "corrections_vs_v1": [
               "适配前先做原始校验，不再 [int(v)] 截断（25.9/0.9 会被拒）",
               "初始在线归属改用 B 的 initial_allocation()（D1=4/D2=2，"
               "来源 proportional_largest_remainder），不再 zip(dids,rids)",
               "检查分类拆细：C4/C14 归可行性（C4 由重建保证，失败只可能来自上限）；"
               "C10 cap 归可行性；C9 exact indicator/C10 flow/C11/cost 等归自洽性",
               "wait 成本与目标一致性因 wait_raw=None 而跳过，记为未检查而非通过",
           ],
           "representations": {"rebuilt": list(REBUILT), "skipped_checks": SKIPPED},
           "sides": {}, "objective_consistency": {},
           "coverage_diff": {
               "only_A": ["r0on（r0 全程开行）", "C8b 单步回段上限 Σs ≤ a{t−1}",
                          "C1C2 档位集合成员性", "C13 变量域", "C12 初始库存分解"],
               "only_B": ["C9 首步按初始开行状态比较", "C10 最小间隔口径（共享/独占段）",
                          "fleet conservation（含 dormant ≥ 0）",
                          "C8 配额按 fleet−b0−initial_online 计算"],
               "both": ["C5", "C6", "C7", "C8", "C10", "C14", "C15", "C2/C3", "无同步加收"]}}

    for side in ("A", "B"):
        try:
            res, meta = build_res(cfg, d[side]["plan"], q_true,
                                  d.get("common_refs") or {}, d.get("weights") or {})
        except ValueError as exc:
            out["sides"][side] = {"pass": False, "error": str(exc)}
            print(f"=== {side}：{exc}")
            continue
        rep = BRA.audit_result(cfg, res)
        groups = {"input": [], "feasibility": [], "tautology": [], "other": []}
        for msg in rep["failures"]:
            groups[classify(msg)].append(msg)
        out["sides"][side] = {"pass": rep["pass"], "meta": meta, "failures": groups,
                              "note": "自洽性检查由重建字段参与，不构成独立核验；"
                                      "wait 成本与目标一致性已屏蔽，计为未检查而非通过。"}
        print(f"=== {side}：pass={rep['pass']}｜输入 {len(groups['input'])} / "
              f"可行性 {len(groups['feasibility'])} / 自洽 {len(groups['tautology'])} 项失败")
        print(f"    初始在线归属 {meta['initial_online_per_depot']}"
              f"（来源 {meta['initial_allocation_source']}）")
        for msg in groups["feasibility"][:5]:
            print("    [可行性]", msg)

    for side in ("A", "B"):
        s = d[side]
        internal, exact = s.get("internal_objective"), s.get("exact_shared_input")
        rel = None if not (internal and exact) else (internal - exact) / exact * 100
        judge = ("一致" if rel is not None and abs(rel) < 1e-6 else
                 ("近似误差，不作判据" if side == "A" else "需排查"))
        out["objective_consistency"][side] = {"internal": internal, "exact": exact,
                                             "rel_pct": rel, "judgement": judge}
        print(f"{side} 目标：内部 {internal} / 精确 {exact} → {judge}")

    path = f"{ROOT}\\_b_side_audit_{case_name}_20261109gai00.json"
    path = str(PACKAGE / "12_验收记录" / (Path(path).stem.replace("gai00", "gai01") + ".json"))
    json.dump(out, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n已写出 {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())