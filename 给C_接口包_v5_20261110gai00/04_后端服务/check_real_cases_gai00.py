# -*- coding: utf-8 -*-
"""真实算例的数值一致性核查（Codex §5 第 5 条）。

与接口形状测试（api_selftest）不同，本脚本验的是**数值自洽**：
  ① summary.objective 必须等于 reference_settlement.objective（同一口径，不许两个数）；
  ② 用返回的 timeseries 独立重算（rolling.evaluate_plan）必须复现 settlement 的 wait/km/hold；
  ③ settlement 的峰值配比必须与 timeseries 的 a_total 峰值一致（不许两套峰值）；
  ④ 引擎自报值与结算值都必须存在，且字段不重复语义。
在 SZ14 与 SH18 两个真实算例上跑。放进 04_后端服务 后执行：
    python check_real_cases_gai00.py
"""
from __future__ import annotations

import importlib
import sys
import pathlib

sys.stdout.reconfigure(encoding="utf-8")

import api_server as s

ROOT = pathlib.Path(__file__).resolve().parent.parent
CASES = ("SZ14", "SH18")
TIME_LIMIT = 90


def main():
    s.ENGINE = s.Engine(pathlib.Path(s.DEFAULT_ENGINE))
    A, base = s.load_reference()
    sys.path.insert(0, str(base))
    RL = importlib.import_module("rolling")

    rows, bad = [], 0
    for case_id in CASES:
        cfg, _ = s.load_case(case_id)
        peak = (cfg.get("scenario", {}).get("peaks") or ["morning"])[0]
        tid = s._new_task("solve", {})
        s._run_solve(tid, s._no_side_output(cfg), peak, TIME_LIMIT)
        st = s.api_task(tid)
        if st["status"] != "done":
            rows.append([case_id, "✗", f"求解失败：{st.get('error')}", "", ""])
            bad += 1
            continue
        r = s.api_result(tid)
        ref = r.get("reference_settlement") or {}
        sm = r.get("summary") or {}
        ts = r.get("timeseries") or {}

        # ① 目标值同口径
        d_obj = abs(sm.get("objective", 0) - ref.get("objective", -1))
        # ② 独立重算
        c = A.Case(cfg, peak)
        c.tau = {d: int((next((x for x in cfg["depots"] if x["id"] == d), {}) or {})
                        .get("tau_steps") or 0) for d in c.D}
        plan = {k: {kk: list(vv) for kk, vv in ts[k].items()}
                for k in ("a", "w", "x", "u", "s", "b")}
        e = RL.evaluate_plan(c, plan, refs=A.norm_refs(c))
        d_wait = abs(e["wait"] - ref.get("wait", -1))
        d_km = abs(e["km"] - ref.get("km", -1))
        d_hold = abs(e["hold"] - ref.get("hold", -1))
        # ③ 峰值一致
        pk = max(range(len(ts["a_total"])), key=lambda t: ts["a_total"][t])
        peak_ok = (sum(ref["peak_alloc"].values()) == ref["peak_online"]
                   == ts["a_total"][pk])
        ok = (d_obj < 1e-9 and d_wait < 1e-6 and d_km < 1e-6 and d_hold < 1e-6
              and peak_ok and sm.get("engine_objective") is not None)
        bad += 0 if ok else 1
        rows.append([case_id, "✓" if ok else "✗",
                     f"{sm['objective']:.5f}", f"Δobj {d_obj:.2e}",
                     f"ΔW {d_wait:.2e} ΔK {d_km:.2e} ΔB {d_hold:.2e}",
                     "峰值一致" if peak_ok else "峰值不一致"])

    print(f"{'算例':<8}{'判定':<6}{'官方目标值':<12}{'①目标值差':<14}②独立重算偏差")
    for row in rows:
        print(f"{row[0]:<8}{row[1]:<6}{row[2]:<12}{row[3]:<14}{row[4]}  {row[5] if len(row) > 5 else ''}")
    print(f"\n{'全部一致 ✓' if bad == 0 else f'{bad} 个算例不一致 ✗'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())