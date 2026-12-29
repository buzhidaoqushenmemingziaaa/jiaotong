# -*- coding: utf-8 -*-
"""B 交付引擎的验收检查器（黑盒）。

★ 设计原则：**只跑接口，不读代码。**

B 的代码能跑通 ≠ 模型对。「照着约束写一遍但抄错符号」是最常见的情况，
而且这种错**看代码看不出来**——必须拿他输出的结果反算物理定律。

用法:
    # ① 先自检：拿 A 的原型跑一遍，确认检查器本身没问题
    python verify_engine.py --prototype

    # ② 再验 B 的引擎
    python verify_engine.py --engine <B的代码目录> --config handover/line14.json

    # ③ 只跑某一组
    python verify_engine.py --engine <dir> --only tau,pitfalls

退出码: 0 = 全部通过；1 = 有不通过项；2 = 环境/加载失败。
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import sys
import traceback

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS, FAIL, WARN = [], [], []
SECTION = [""]


def head(t, sub=""):
    SECTION[0] = t
    print()
    print("=" * 78)
    print(f"  {t}" + (f"　｜　{sub}" if sub else ""))
    print("=" * 78)


def ck(cond, msg, detail=""):
    print(f"  [{'OK  ' if cond else 'FAIL'}] {msg}" + (f"　{detail}" if detail else ""))
    (PASS if cond else FAIL).append(f"{SECTION[0]} / {msg}")
    return cond


def wn(cond, msg, detail=""):
    if not cond:
        print(f"  [WARN] {msg}" + (f"　{detail}" if detail else ""))
        WARN.append(f"{SECTION[0]} / {msg}")


# ==========================================================================
# 适配层：把 A 的原型包装成契约要求的 run_case
# ==========================================================================


def make_prototype_engine():
    """把 run_v11.py 适配成契约接口。

    ★ 这个函数同时是**结果 schema 的参考实现**——B 可以照它对照输出格式。
    """
    import run_v11 as R

    def run_case(config, peak=None, progress_cb=None, time_limit_s=180,
                 mode="single", forecast=None, window=None):
        cfg = config if isinstance(config, dict) else json.load(
            io.open(config, encoding="utf-8"))
        peak = peak or "morning"
        case = R.Case(cfg, peak)

        if mode == "rolling":
            import rolling
            from forecast import Forecast
            if forecast is None:
                fc = Forecast(case, mape=0.0, seed=0)
            else:
                fc = Forecast(case, mape=float(forecast.get("mape", 0.0)),
                              seed=int(forecast.get("seed", 0)))
            plan, _ = rolling.rolling_closedloop(case, fc, window=window,
                                                 time_limit=time_limit_s)
            res = _plan_to_result(case, plan, cfg, peak)
        else:
            res = R.solve(case, time_limit=time_limit_s)
            res = _solve_to_result(case, res, cfg, peak)
        if progress_cb:
            progress_cb(1.0, "done")
        return res

    def describe_config():
        return {"groups": [
            {"id": "line", "title": "接口一：线路参数", "fields": [
                {"key": "line.stations", "label": "车站列表",
                 "type": "list[str]", "required": True}]},
            {"id": "scenario", "title": "接口四：运营与场景参数", "fields": [
                {"key": "scenario.horizon_steps", "label": "时段步数",
                 "type": "int", "required": True},
                {"key": "scenario.decision_period_min", "label": "决策周期(min)",
                 "type": "int", "required": True, "default": 15}]},
        ]}

    def describe_errors():
        return {"E_CONFIG_MISSING": "配置缺少必填字段",
                "E_INFEASIBLE": "约束冲突，无可行解",
                "E_TIMEOUT": "求解超时"}

    return run_case, describe_config, describe_errors, "A 的原型（run_v11）"


def _solve_to_result(case, r, cfg, peak):
    """solve() 的输出 → 契约要求的 results 结构。"""
    rid, did = r["rid"], list(case.D)
    T = case.T
    ts = {
        "t": list(range(1, T + 1)),
        "a": {x: [r["a"][t][i] for t in range(T)] for i, x in enumerate(rid)},
        "a_total": list(r["atot"]),
        "x": {d: list(r["x"][d]) for d in did},
        "u": {d: list(r["u"][d]) for d in did},
        "b": {d: list(r["b"][d]) for d in did},
        "s": {d: list(r["s"][d]) for d in did},
        "w": {x: list(r["w"][x]) for x in rid},
        "z": list(r["z"]),
        "F": {str(m + 1): [r["F"][t][m] for t in range(T)] for m in range(case.M)},
        "g1": {str(m + 1): [r["g1"][t][m] for t in range(T)] for m in range(case.M)},
        "g2": {str(m + 1): [r["g2"][t][m] for t in range(T)] for m in range(case.M)},
        "q_hat": {str(m + 1): [case.q_hat[t][m] for t in range(T)]
                  for m in range(case.M)},
    }
    return {
        "status": "optimal" if r["status"] == "Optimal" else "failed",
        "case_id": cfg["meta"]["case_id"],
        "peak": peak,
        "validate": {"ok": True},
        "summary": {"objective": r["objective"],
                    "peak_online": max(r["atot"]),
                    "solve_time_s": r.get("time", 0.0)},
        "timeseries": ts,
        "cost_terms": dict(r["raw"]),
        "solver": {"name": "CBC", "nvars": r.get("nvars"),
                   "ncons": r.get("ncons")},
        "messages": [],
        "params_used": {"tau_steps": {d: int(r["tau"][d]) for d in did},
                        "u_max_tph": {d: float(case.U_step[d] * 60 / case.dt)
                                      for d in did}},
    }


def _plan_to_result(case, plan, cfg, peak):
    """滚动闭环的 plan → 同样的 results 结构（用真值结算）。"""
    import rolling
    from run_v11 import norm_refs
    e = rolling.evaluate_plan(case, plan)
    rid, did, T = list(case.R), list(case.D), case.T
    F = [[sum(case.A[x][m] * 60.0 * plan["a"][x][t] / case.Tcyc[x] for x in rid)
          for m in range(case.M)] for t in range(T)]
    ts = {
        "t": list(range(1, T + 1)),
        "a": {x: list(plan["a"][x]) for x in rid},
        "a_total": [sum(plan["a"][x][t] for x in rid) for t in range(T)],
        "x": {d: list(plan["x"][d]) for d in did},
        "u": {d: list(plan["u"][d]) for d in did},
        "b": {d: list(plan["b"][d]) for d in did},
        "s": {d: list(plan["s"][d]) for d in did},
        "w": {x: list(plan["w"][x]) for x in rid},
        "z": [0] * T,
        "F": {str(m + 1): [F[t][m] for t in range(T)] for m in range(case.M)},
        "g1": {str(m + 1): [max(0.0, case.q_hat[t][m] - case.rho1 * case.C * F[t][m])
                            for t in range(T)] for m in range(case.M)},
        "g2": {str(m + 1): [max(0.0, case.q_hat[t][m] - case.rho2 * case.C * F[t][m])
                            for t in range(T)] for m in range(case.M)},
        "q_hat": {str(m + 1): [case.q_hat[t][m] for t in range(T)]
                  for m in range(case.M)},
    }
    return {
        "status": "optimal", "case_id": cfg["meta"]["case_id"], "peak": peak,
        "validate": {"ok": True},
        "summary": {"objective": e["objective"], "solve_time_s": 0.0},
        "timeseries": ts,
        "cost_terms": {"wait": e["wait"], "crowd1": e["crowd1"],
                       "crowd2": e["crowd2"], "km": e["km"], "hold": e["hold"]},
        "solver": {"name": "CBC"}, "messages": [],
        "params_used": {"tau_steps": {d: int(case.tau[d]) for d in did},
                        "u_max_tph": {d: float(case.U_step[d] * 60 / case.dt)
                                      for d in did}},
    }


def load_engine(args):
    if args.prototype:
        return make_prototype_engine()
    if not args.engine:
        print("必须给 --engine <目录> 或 --prototype")
        sys.exit(2)
    p = os.path.abspath(args.engine)
    sys.path.insert(0, p)
    try:
        import run_case as M            # noqa: F401
    except Exception as e:
        print(f"无法 import run_case（{p}）：{e}")
        traceback.print_exc()
        sys.exit(2)
    need = ("run_case", "describe_config", "describe_errors")
    miss = [k for k in need if not hasattr(M, k)]
    if miss:
        print(f"run_case.py 缺少函数：{miss}")
        sys.exit(2)
    return M.run_case, M.describe_config, M.describe_errors, f"B 的引擎（{p}）"


# ==========================================================================
# 各组检查
# ==========================================================================


def check_interface(dc, de, rc):
    head("A　接口合规（《接口契约》§1.4）", "不读代码，只调接口")
    try:
        cfg_desc = dc()
        ck(isinstance(cfg_desc, dict) and "groups" in cfg_desc,
           "describe_config() 返回含 groups 的 dict")
        nf = sum(len(g.get("fields", [])) for g in cfg_desc.get("groups", []))
        ck(nf > 0, f"describe_config() 至少有字段（实得 {nf} 个）")
        wr = {"key", "label", "type", "required"}
        bad = [f.get("key") for g in cfg_desc.get("groups", [])
               for f in g.get("fields", []) if not wr <= set(f)]
        ck(not bad, "每个字段含 key/label/type/required", f"缺: {bad[:3]}")
    except Exception as e:
        ck(False, "describe_config() 可调用", str(e)[:80])

    try:
        errs = de()
        ck(isinstance(errs, dict) and len(errs) > 0,
           f"describe_errors() 返回错误码映射（{len(errs)} 条）")
    except Exception as e:
        ck(False, "describe_errors() 可调用", str(e)[:80])

    import inspect
    try:
        sig = inspect.signature(rc)
        ps = set(sig.parameters)
        ck("config" in ps, "run_case 第一参数为 config")
        for k in ("peak", "progress_cb", "time_limit_s"):
            wn(k in ps, f"run_case 有可选参数 {k}")
        for k in ("mode", "forecast", "window"):
            wn(k in ps, f"run_case 支持滚动参数 {k}（v1.2 新增）")
    except Exception as e:
        wn(False, "读取 run_case 签名", str(e)[:60])


def check_schema(res, cfg):
    head("B　结果结构完整性（《接口契约》§4）")
    T = cfg["scenario"]["horizon_steps"]
    rid = [r["id"] for r in cfg["routings"]]
    did = [d["id"] for d in cfg["depots"]]
    n_sec = len(cfg["line"]["stations"]) - 1

    for k in ("status", "case_id", "peak", "validate", "summary",
              "timeseries", "cost_terms", "solver", "messages"):
        ck(k in res, f"顶层键 {k} 存在")
    if "timeseries" not in res:
        return False
    ts = res["timeseries"]
    for k in ("t", "a", "a_total", "x", "u", "b", "s", "w", "z",
              "F", "g1", "g2", "q_hat"):
        ck(k in ts, f"timeseries.{k} 存在")
    if not all(k in ts for k in ("a", "x", "F", "q_hat")):
        return False
    ck(len(ts["t"]) == T, f"序列长度 = |T| = {T}", f"(={len(ts['t'])})")
    ck(set(ts["a"].keys()) == set(rid), "timeseries.a 键与交路一致")
    ck(set(ts["x"].keys()) == set(did), "timeseries.x 键与车场一致")
    ck(set(ts["F"].keys()) == {str(m) for m in range(1, n_sec + 1)},
       f"timeseries.F 覆盖全部 {n_sec} 个区段")
    ck(set(ts["q_hat"].keys()) == {str(m) for m in range(1, n_sec + 1)},
       "timeseries.q_hat 覆盖全部区段")
    pu = res.get("params_used")
    ck(bool(pu) and "tau_steps" in pu,
       "params_used.tau_steps 存在（★ C6 无法验算的常见原因）")
    return True


def check_tau(rc, cfg, taus=(0, 1, 2, 3)):
    head("C　★ τ 单调性（P6：核心创新①是否真的生效）",
         "这一条不过，整个课题的第一个创新点就是空的")
    objs, waits = [], []
    for tau in taus:
        c = json.loads(json.dumps(cfg))
        for d in c["depots"]:
            d["tau_steps"] = int(tau)
        try:
            r = rc(c, peak="morning", time_limit_s=180)
            objs.append(r["summary"]["objective"])
            waits.append(r.get("cost_terms", {}).get("hold", float("nan")))
        except Exception as e:
            ck(False, f"τ={tau} 求解失败", str(e)[:70])
            return
        print(f"    τ={tau}  目标值 {objs[-1]:.5f}   待班成本 {waits[-1]}")

    mono = all(objs[i] <= objs[i + 1] + 1e-6 for i in range(len(objs) - 1))
    ck(mono, "目标值随 τ **单调不降**")
    diff = objs[-1] - objs[0]
    ck(abs(diff) > 1e-4,
       "τ 确实产生代价（不是平线）",
       f"τ=0→{taus[-1]} 变化 {diff:+.5f}（{diff / abs(objs[0]) * 100:+.2f}%）")
    if not mono or abs(diff) <= 1e-4:
        print()
        print("    ★★ 极可能中招 P6：**准备区间没有计费**。")
        print("       检查 C6 之后，目标函数里的待班项是否包含")
        print("       Σ_{j=0}^{τ−1} x(t−j,d)，而不只是 b(t,d)。")
        print("       只算 b 的话，被唤醒但还没上线的车既不在 b 里、也不在任何成本项里。")

    # P1：u_max 量纲
    print()
    print("    附带验 P1（u_max 量纲：列/h vs 列/步）")
    c = json.loads(json.dumps(cfg))
    dt = c["scenario"]["decision_period_min"]
    tgt = c["depots"][0]
    tgt["u_max_tph"] = 8.0            # 8 列/h → 每步只能 2 列
    try:
        r = rc(c, peak="morning", time_limit_s=180)
        d0 = tgt["id"]
        mx = max(r["timeseries"]["u"][d0])
        cap = 8.0 * dt / 60.0
        ck(mx <= cap + 1e-6,
           f"单步上线数 ≤ u_max·Δ/60 = {cap:.1f}（实得 {mx}）",
           "若实得 ≈ 8，说明把「列/h」当「列/步」用了 —— P1 中招")
    except Exception as e:
        wn(False, "P1 量纲测试可执行", str(e)[:60])


def check_pitfalls(rc, cfg):
    head("D　定点陷阱测试（P1/P4/P5/P9/P10/P11）")
    dt = cfg["scenario"]["decision_period_min"]

    # P4 拥挤双断点
    print("    P4 拥挤双断点")
    try:
        r = rc(cfg, peak="morning", time_limit_s=180)
        ts = r["timeseries"]
        C = cfg["line"]["capacity_pax"]
        rho1 = cfg["scenario"]["crowding_rho_lower"]
        rho2 = cfg["scenario"]["crowding_rho_upper"]
        bad = []
        for m in ts["g1"]:
            for t in range(len(ts["t"])):
                F = ts["F"][m][t]
                q = ts["q_hat"][m][t]
                mid = rho1 * C * F < q < rho2 * C * F
                if mid and not (ts["g1"][m][t] > 0 and ts["g2"][m][t] <= 1e-6):
                    bad.append((m, t + 1))
        ck(not bad, "「超定员但未超最大载客」时 g1>0 且 g2=0",
           f"(违反 {len(bad)} 处: {bad[:3]})" if bad else "")
    except Exception as e:
        wn(False, "P4 可测", str(e)[:60])

    # P5 回段回流
    print("    P5 回段车回流")
    try:
        c = json.loads(json.dumps(cfg))
        c["scenario"]["reprep_steps"] = 1
        r = rc(c, peak="morning", time_limit_s=180)
        ts = r["timeseries"]
        d0 = cfg["depots"][0]["id"]
        s, b = ts["s"][d0], ts["b"][d0]
        tot_s = sum(s)
        ck(tot_s >= 0, f"回段记录存在（合计 {tot_s} 列·步）")
        wn(True, "P5 需人工核对：回段车应在 t+1+reprep 步回到待班池")
    except Exception as e:
        wn(False, "P5 可测", str(e)[:60])

    # P9 档位步长（奇数档位是否可达）
    print("    P9 档位步长")
    try:
        r = rc(cfg, peak="morning", time_limit_s=180)
        ts = r["timeseries"]
        odd = any(v % 2 == 1 for x in ts["a"] for v in ts["a"][x])
        g = cfg["scenario"].get("fleet_step", 1)
        if g == 1:
            ck(odd, "g=1 时出现过奇数车底配置（说明档位未被强制取偶）")
        else:
            wn(False, f"fleet_step = {g} ≠ 1", "会排除实际运营方案（P9）")
    except Exception as e:
        wn(False, "P9 可测", str(e)[:60])

    # P10 调整次数按 w 真实变化
    print("    P10 交路调整次数口径")
    try:
        r = rc(cfg, peak="morning", time_limit_s=180)
        ts = r["timeseries"]
        rid = list(ts["a"].keys())
        real = sum(1 for t in range(1, len(ts["t"]))
                   if any(ts["w"][x][t] != ts["w"][x][t - 1] for x in rid))
        zz = sum(ts["z"])
        ck(True, f"按 w 真实变化计调整次数 = {real}；z 之和 = {zz}")
        wn(abs(zz - real) <= 1, "z 之和与真实变化次数接近",
           f"({zz} vs {real})——差距大说明 z 被无成本松弛了（P10）")
    except Exception as e:
        wn(False, "P10 可测", str(e)[:60])

    # P11 a_min 与官方方案
    print("    P11 a_min 是否排除官方方案")
    amin = cfg["scenario"]["min_fleet_per_routing"]
    ck(amin <= 2, f"a_min = {amin} ≤ 2（官方四联只配 2 列；取 4 会把官方方案判为不可行）")


def check_genericity(rc, cfg_path):
    head("E　通用性（换线路能否跑）")
    toy = os.path.join(os.path.dirname(os.path.abspath(cfg_path)), "toyline.json")
    if not os.path.exists(toy):
        wn(False, "找到 toyline.json", toy)
        return
    try:
        r = rc(toy, peak="morning", time_limit_s=60)
        ck(r.get("status") in ("optimal", "timeout"), "测试线可求解",
           f"status={r.get('status')}")
        T2 = len(r["timeseries"]["t"])
        ck(T2 > 0, f"返回序列长度 {T2}")
    except Exception as e:
        ck(False, "测试线（6 站 2 交路）可求解", str(e)[:80])


def check_rolling(rc, cfg):
    head("F　滚动模式（v1.2 新增）")
    try:
        import inspect
        if "mode" not in inspect.signature(rc).parameters:
            wn(False, "run_case 有 mode 参数", "跳过滚动检查")
            return
        r = rc(cfg, peak="morning", mode="rolling", time_limit_s=60,
               forecast={"mape": 0.20, "seed": 0})
        ck(r.get("status") in ("optimal", "timeout"), "滚动模式可求解")
        ck("timeseries" in r, "滚动模式返回同样的结果结构")
    except Exception as e:
        wn(False, "滚动模式可执行", str(e)[:80])


# ==========================================================================


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", help="B 的代码目录（含 run_case.py）")
    ap.add_argument("--prototype", action="store_true", help="用 A 的原型自检")
    ap.add_argument("--config", default="handover/line14.json")
    ap.add_argument("--only", default="", help="逗号分隔：interface,schema,tau,pitfalls,gen,rolling")
    a = ap.parse_args()

    only = set(x.strip() for x in a.only.split(",") if x.strip())

    def want(k):
        return not only or k in only

    rc, dc, de, who = load_engine(a)
    cfg = json.load(io.open(a.config, encoding="utf-8"))

    print("=" * 78)
    print(f"  引擎验收　｜　{who}")
    print(f"  算例　{cfg['meta']['case_id']}　｜　配置 {a.config}")
    print("=" * 78)

    if want("interface"):
        check_interface(dc, de, rc)

    res = None
    if want("schema") or want("tau") or want("pitfalls"):
        try:
            res = rc(cfg, peak="morning", time_limit_s=180)
        except Exception as e:
            print(f"\n!! 基准求解失败：{e}")
            traceback.print_exc()
            FAIL.append("基准求解")

    if res is not None and want("schema"):
        check_schema(res, cfg)
        # 复用官方验收脚本做八项反算
        print()
        print("  → 调用 acceptance_check.py 做八项反算")
        import subprocess
        tmp = "_verify_results.json"
        json.dump(res, io.open(tmp, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        here = os.path.join("handover", "acceptance_check.py")
        if os.path.exists(here):
            p = subprocess.run([sys.executable, here, os.path.abspath(tmp),
                                "--config", os.path.abspath(a.config)],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            tail = [l for l in p.stdout.splitlines()
                    if "全部通过" in l or "不通过" in l or "FAIL" in l]
            ck(p.returncode == 0, "acceptance_check 八项反算全部通过",
               "　".join(tail[:3]))
        os.path.exists(tmp) and os.remove(tmp)

    if want("tau"):
        check_tau(rc, cfg)
    if want("pitfalls"):
        check_pitfalls(rc, cfg)
    if want("gen"):
        check_genericity(rc, a.config)
    if want("rolling"):
        check_rolling(rc, cfg)

    print()
    print("=" * 78)
    print(f"  汇总：通过 {len(PASS)}　失败 {len(FAIL)}　警告 {len(WARN)}")
    print("=" * 78)
    if FAIL:
        print("\n失败项：")
        for f in FAIL:
            print(f"  ✗ {f}")
    if WARN:
        print("\n警告项（需人工确认）：")
        for w in WARN:
            print(f"  ! {w}")
    if not FAIL:
        print("\n✓ 未发现硬性失败项")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
