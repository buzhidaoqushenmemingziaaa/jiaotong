# -*- coding: utf-8 -*-
"""D 方案第一层 v2：同一方案、同一输入，A/B 五项物量 + 综合目标逐项对照。

v2 按 2026-11-08 评审修正：
  ① refs 从 `res["cost_terms"]["reference_costs"]` 读（映射 wait→W, crowd→C, km→K, hold→H）；
  ② 容差改为混合判据 |A−B| ≤ atol + rtol·max(|A|,|B|)，atol 按各项单位给，输入一致性单独查；
  ③ **按算例分别留档**（`_stage1_align_<case>_20261108gai00.json`），保存完整方案、共享 q/qg、
     服务组顺序映射、配置指纹、双方 refs 与评分分项，避免不同算例互相覆盖。

用法: python align_stage1_gai00.py [case ...]   缺省跑 line14
输出: _stage1_align_<case>_20261108gai00.json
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
# 混合容差：atol 按单位量级给，rtol 只吸收浮点累计误差。
#   W 人·h、G1/G2 人/h 的量级是 1e2~1e6 → atol 1e-6 足够区分「真不同」与「浮点噪声」；
#   K 列·km、B 列·步 是整数×常数的精确累加 → atol 1e-9。
TOL = {"W": {"atol": 1e-6, "rtol": 1e-9},
       "G1": {"atol": 1e-6, "rtol": 1e-9},
       "G2": {"atol": 1e-6, "rtol": 1e-9},
       "K": {"atol": 1e-9, "rtol": 1e-9},
       "B": {"atol": 1e-9, "rtol": 1e-9}}
REF_MAP = {"wait": "W", "crowd": "C", "km": "K", "hold": "H"}


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def group_flows(case, cfg):
    """返回 (A 顺序, B 顺序, 顺序映射)，用于同一份组客流在两个口径下对齐。"""
    gsets, gpax = od_demand.regroup(case.dem, case.topo, list(range(len(case.routes))))
    rid_index = {r["id"]: i for i, r in enumerate(cfg["routings"])}
    cfg_obj = RC._load_config(cfg)
    b_groups = service_groups(cfg_obj, build_topology(cfg_obj))
    a_by_key = {tuple(sorted(g)): gi for gi, g in enumerate(gsets)}
    order = [a_by_key[tuple(sorted(rid_index[x] for x in g["routes"]))] for g in b_groups]
    gf_b = [[gpax[t][order[gi]] for gi in range(len(order))] for t in range(len(gpax))]
    mapping = [{"b_order": gi, "b_routes": b_groups[gi]["routes"],
                "a_order": order[gi], "a_routes": [case.R[i] for i in gsets[order[gi]]]}
               for gi in range(len(order))]
    return [[v for v in row] for row in gpax], gf_b, mapping


def score(items: dict, refs: dict, w: dict, c_hold: float = 1.0) -> float:
    """按加权和重组综合目标（items 用 W/G1/G2/K/B，refs 用 W/C/K/H）。

    ★ 待班项必须乘 hold_cost（配置项 scenario.hold_cost）：
      目标式是 δ · c_hold · B / H，漏掉 c_hold 在 c_hold=1 时看不出问题，
      参数一变就会错（2026-11-08 评审指出）。
    """
    return (w["alpha"] * items["W"] / refs["W"]
            + w["beta1"] * items["G1"] / refs["C"]
            + w["beta2"] * items["G2"] / refs["C"]
            + w["gamma"] * items["K"] / refs["K"]
            + w["delta"] * c_hold * items["B"] / refs["H"])


def run_case(case_name: str) -> dict:
    cfg_path = str(PACKAGE / "06_配套文件" / f"{case_name}.json")
    cfg = json.load(io.open(cfg_path, encoding="utf-8"))
    import os as _os
    scale = float(_os.environ.get("STAGE1_SCALE", "1"))
    if scale != 1:
        # 放大需求：断面剖面与峰值目标同乘，OD 由配置派生 → 组客流随之放大，
        # 目的只有一个：造出 G2 > 0 的场景，检验第二档拥挤项在两边是否也逐项一致。
        prof = (cfg.get("demand", {}).get("section_flow_peak_pax_per_h") or {}).get(PEAK)
        if prof:
            cfg["demand"]["section_flow_peak_pax_per_h"][PEAK] = [v * scale for v in prof]
        pk = ((cfg.get("demand", {}).get("peaks") or {}).get(PEAK) or {})
        if pk.get("peak_section_flow_target"):
            pk["peak_section_flow_target"] = pk["peak_section_flow_target"] * scale
    case = A.Case(cfg, PEAK)
    gf_a, gf_b, mapping = group_flows(case, cfg)

    cfg_b = copy.deepcopy(cfg)
    cfg_b.setdefault("demand", {}).setdefault("group_flow_pax_per_h", {})[PEAK] = gf_b
    for d in cfg_b["depots"]:
        d["tau_steps"], d["tau_min"] = 1, None
    for k in ("write_csv", "write_json", "write_figures"):
        cfg_b.setdefault("output", {})[k] = False

    res = RC.run_case(cfg_b, peak=PEAK, time_limit_s=90)
    if res.get("status") not in ("optimal", "Optimal"):
        raise SystemExit(f"{case_name}: B 未得解 {res.get('status')}")
    ts = res["timeseries"]
    plan = {k: {kk: list(vv) for kk, vv in ts[k].items()}
            for k in ("a", "w", "x", "u", "s", "b")}

    # 共享断面客流（B 求解时用的那份）
    q = ts.get("q_true")
    if isinstance(q, dict):
        keys = sorted(q, key=lambda x: int(x))
        q = [[q[k][t] for k in keys] for t in range(len(q[keys[0]]))]

    case_a = A.Case(cfg_b, PEAK)
    case_a.tau = {d: 1 for d in case_a.D}
    refs_a = A.norm_refs(case_a)
    e_a = RL.evaluate_plan(case_a, plan, q=q, qg=gf_a, refs=refs_a)

    ct = res.get("cost_terms") or {}
    refs_b_raw = ct.get("reference_costs") or {}
    refs_b = {REF_MAP[k]: v for k, v in refs_b_raw.items() if k in REF_MAP}
    e_ab = RL.evaluate_plan(case_a, plan, q=q, qg=gf_a, refs=refs_b) if refs_b else None

    items_a = {"W": e_a["wait"], "G1": e_a["crowd1"], "G2": e_a["crowd2"],
               "K": e_a["km"], "B": e_a["hold"]}
    items_b = {k: ct.get(f"{k.lower()}_raw") for k in ("W", "G1", "G2", "K", "B")}
    items_b = {"W": ct.get("wait_raw"), "G1": ct.get("crowd1_raw"),
               "G2": ct.get("crowd2_raw"), "K": ct.get("km_raw"),
               "B": ct.get("hold_raw")}
    w = cfg["scenario"]["weights"]
    c_hold = float(cfg["scenario"].get("hold_cost") or 1.0)

    rows = []
    for key in ("W", "G1", "G2", "K", "B"):
        a_val, b_val = items_a[key], items_b[key]
        if a_val is None or b_val is None:
            rows.append({"item": key, "A": a_val, "B": b_val,
                         "abs_diff": None, "rel_diff": None, "tol": TOL[key],
                         "consistent": False, "reason": "缺值"})
            continue
        ad = abs(a_val - b_val)
        rd = ad / max(abs(a_val), abs(b_val)) if max(abs(a_val), abs(b_val)) else 0.0
        limit = TOL[key]["atol"] + TOL[key]["rtol"] * max(abs(a_val), abs(b_val))
        rows.append({"item": key, "A": a_val, "B": b_val, "abs_diff": ad,
                     "rel_diff": rd, "limit": limit,
                     "consistent": ad <= limit, "reason": ""})

    obj_b_refs = score(items_a, refs_b, w, c_hold) if refs_b else None
    obj_a_refs = score(items_a, refs_a, w, c_hold)
    b_reported = (res.get("summary") or {}).get("objective")
    # ★ 综合目标也纳入自动判定：不能因为五项物量一致就放过目标不一致的情况
    comp_diff = (abs(obj_b_refs - b_reported)
                 if (obj_b_refs is not None and b_reported is not None) else None)
    comp_limit = 1e-12 + 1e-9 * abs(b_reported or 0.0)
    comp_ok = comp_diff is not None and comp_diff <= comp_limit

    out = {
        "case": case_name, "peak": PEAK,
        "generated_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "config_path": f"handover/{case_name}.json",
        "config_sha256": sha256_file(cfg_path),
        "tolerance": TOL,
        "tolerance_note": "|A-B| ≤ atol + rtol·max(|A|,|B|)；输入一致性另行检查，不靠放宽容差吸收",
        "group_order_mapping": mapping,
        "refs_A": refs_a, "refs_B": refs_b, "refs_B_raw": refs_b_raw,
        "weights": w,
        "items": rows,
        "composite": {
            "recomposed_with_B_refs": obj_b_refs,
            "recomposed_with_A_refs": obj_a_refs,
            "B_reported_objective": b_reported,
            "diff_B_vs_recomposed": comp_diff,
            "limit": comp_limit,
            "consistent": comp_ok,
            "hold_cost_used": c_hold,
            "note": "同一套物量换归一化基准即可解释综合目标差异；这是事后评分核对，"
                    "不代表优化过程已使用统一基准。",
        },
        "shared_input": {"q_sha256_head": hashlib.sha256(
            json.dumps(q, sort_keys=True).encode()).hexdigest()[:16],
            "qg_A_sha256_head": hashlib.sha256(
                json.dumps(gf_a, sort_keys=True).encode()).hexdigest()[:16],
            "qg_B_sha256_head": hashlib.sha256(
                json.dumps(gf_b, sort_keys=True).encode()).hexdigest()[:16]},
        "plan": plan,
        "b_cost_terms": ct,
        "verdict": {
            "consistent_items": [r["item"] for r in rows if r["consistent"]],
            "inconsistent_items": [r["item"] for r in rows if not r["consistent"]],
            "composite_consistent": comp_ok,
            "all_pass": (all(r["consistent"] for r in rows) and comp_ok),
            "scope": "仅本算例、本方案、共享需求下；不含其他 τ / 窗口 / 约束实现差异",
        },
    }
    tag = "" if scale == 1 else f"_x{scale:g}"
    path = f"{ROOT}\\_stage1_align_{case_name}{tag}_20261108gai00.json"
    # ★ 保存**实际生效**的输入：修改后的完整配置单独落盘并给全量哈希；
    #   共享数组（q / qg 两套顺序）原样内嵌，保证以后无需重新求解即可复核。
    cfg_eff_path = str(PACKAGE / "06_配套文件" / "实际生效配置" / f"_stage1_cfg_{case_name}{tag}_20261108gai00.json")
    json.dump(cfg_b, io.open(cfg_eff_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    out["effective_input"] = {
        "demand_scale": scale,
        "tau_steps": {d["id"]: d.get("tau_steps") for d in cfg_b["depots"]},
        "config_effective_path": os.path.basename(cfg_eff_path),
        "config_effective_sha256": sha256_file(cfg_eff_path),
        "q": q,
        "qg_A_order": gf_a,
        "qg_B_order": gf_b,
    }
    json.dump(out, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"\n=== {case_name}（config sha {out['config_sha256'][:12]}）")
    print(f"{'项':4s}{'A':>20s}{'B':>20s}{'|差|':>10s}{'容差':>10s}  判定")
    for r in rows:
        print(f"{r['item']:4s}{r['A']:>20.6f}{r['B']:>20.6f}{r['abs_diff']:>10.2e}"
              f"{r['limit']:>10.2e}  {'一致' if r['consistent'] else '不一致'}")
    print(f"综合目标：B refs 重组 {obj_b_refs} ｜ B 自报 {b_reported} ｜ A refs 重组 {obj_a_refs}")
    print(f"已写出 {path}")
    return out


def main():
    cases = sys.argv[1:] or ["line14"]
    bad = []
    for c in cases:
        out = run_case(c)
        if not out["verdict"]["all_pass"]:
            bad.append((c, out["verdict"]["inconsistent_items"],
                        out["verdict"]["composite_consistent"]))
    print(f"\n汇总：{len(cases)} 个算例，未通过 {len(bad)} 个 {bad if bad else ''}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())