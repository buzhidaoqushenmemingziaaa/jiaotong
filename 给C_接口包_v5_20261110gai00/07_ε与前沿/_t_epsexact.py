# -*- coding: utf-8 -*-
"""验证 ε 健全性修复：solve_eps() 是否真的对**精确值**保证上限。"""
import io
import json
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")
import rolling as RL  # noqa: E402
import run_v11 as R  # noqa: E402

cfg = json.load(io.open("handover/line14.json", encoding="utf-8"))
case = R.Case(cfg, "morning")
case.tau = {d: 1 for d in case.D}
refs = R.norm_refs(case)


def plan_from(r):
    return {"a": {x: [r["a"][t][i] for t in range(case.T)]
                  for i, x in enumerate(r["rid"])},
            "w": {x: list(r["w"][x]) for x in r["rid"]},
            "x": {d: list(r["x"][d]) for d in case.D},
            "u": {d: list(r["u"][d]) for d in case.D},
            "s": {d: list(r["s"][d]) for d in case.D},
            "b": {d: list(r["b"][d]) for d in case.D}}


print("=" * 78)
print("① 精确结算与独立评价器 evaluate_plan 是否同口径")
print("=" * 78)
base = R.solve(case, time_limit=300, taus=1)
e = RL.evaluate_plan(case, plan_from(base), refs=refs)
print(f"  solve 内部 raw_exact.wait = {base['raw_exact']['wait']:.2f}")
print(f"  rolling.evaluate_plan     = {e['wait']:.2f}")
print(f"  偏差 = {base['raw_exact']['wait'] - e['wait']:+.4f}")
print(f"  模型内 raw.wait           = {base['raw']['wait']:.2f} "
      f"（偏低 {(base['raw']['wait'] / e['wait'] - 1) * 100:+.2f}%）")

print()
print("=" * 78)
print("② 旧路径 solve(eps=...) 仍然超限（复现缺陷）")
print("=" * 78)
CAPS = {"W": 7000, "G1": 260000, "B": 200}
r_old = R.solve(case, time_limit=300, taus=1, eps=dict(CAPS), minimize="K")
eo = RL.evaluate_plan(case, plan_from(r_old), refs=refs)
print(f"  模型 W={r_old['raw']['wait']:.0f} ≤ {CAPS['W']}？"
      f"{'是' if r_old['raw']['wait'] <= CAPS['W'] else '否'}")
print(f"  精确 W={eo['wait']:.0f} ≤ {CAPS['W']}？"
      f"{'是' if eo['wait'] <= CAPS['W'] else '★否，超 %.0f 人·h' % (eo['wait'] - CAPS['W'])}")

print()
print("=" * 78)
print("③ 新路径 solve_eps()：补切线重解直到认证")
print("=" * 78)
t0 = time.time()
r_new = R.solve_eps(case, eps=dict(CAPS), minimize="K", time_limit=300, taus=1)
dt = time.time() - t0
chk = r_new.get("eps_check") or {}
print(f"  status={r_new.get('status')}  certified={chk.get('certified')}  "
      f"rounds={chk.get('rounds')}  用时 {dt:.0f}s")
for h in chk.get("history") or []:
    print(f"    轮 {h['round']}: 模型 W={h['model_w']:.0f}  精确 W={h['exact_w']:.0f}"
          f"  超限 {h['overrun_pct']:+.2f}%  额外切线 {h['n_extra_tang']} 个")
if r_new.get("objective") is not None:
    en = RL.evaluate_plan(case, plan_from(r_new), refs=refs)
    print(f"  独立复核：精确 W={en['wait']:.0f}  精确 K={en['km']:.0f}  "
          f"G1={en['crowd1']:.0f}  B={en['hold']:.0f}")
    print(f"  → W 上限 {'✓满足' if en['wait'] <= CAPS['W'] + 1e-6 else '✗仍超限'}"
          f"（余量 {CAPS['W'] - en['wait']:+.0f} 人·h）")

print()
print("=" * 78)
print("④ 上限确实不可行时要如实报告，不能假装满足")
print("=" * 78)
r_bad = R.solve_eps(case, eps={"W": 100.0, "K": 10.0}, minimize="K",
                    time_limit=120, taus=1)
cb = r_bad.get("eps_check") or {}
print(f"  status={r_bad.get('status')}  certified={cb.get('certified')}  "
      f"objective={r_bad.get('objective')}")

json.dump({"base_model_w": base["raw"]["wait"],
           "base_exact_w": base["raw_exact"]["wait"],
           "old": {"model_w": r_old["raw"]["wait"], "exact_w": eo["wait"]},
           "new": {"status": r_new.get("status"), "check": chk,
                   "exact_w": (RL.evaluate_plan(case, plan_from(r_new), refs=refs)["wait"]
                               if r_new.get("objective") is not None else None),
                   "exact_k": (RL.evaluate_plan(case, plan_from(r_new), refs=refs)["km"]
                               if r_new.get("objective") is not None else None)},
           "infeasible_case": {"status": r_bad.get("status"),
                               "check": cb}},
          io.open("_eps_fix_verify.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("\n  已写 _eps_fix_verify.json")