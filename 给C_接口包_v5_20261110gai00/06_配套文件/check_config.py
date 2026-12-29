# -*- coding: utf-8 -*-
"""配置自检脚本（通用版）。

对任意一份配置执行《参数清单（通用版）》§6 的五项校验，外加若干内部自洽性检查。
**不针对任何具体线路**——所有期望值都从配置本身推导。

用法:
    python check_config.py                     # 默认检查 line14.json
    python check_config.py toyline.json        # 检查指定配置
    python check_config.py a.json b.json       # 一次检查多份

退出码: 0 = 全部通过；1 = 有任一项不通过。
"""

import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
TOL = 0.01          # 0.01 min = 0.6 s，远低于运营数据的有效分辨率

FAILURES = []


def ok(cond, msg, detail=""):
    tag = "OK  " if cond else "FAIL"
    if not cond:
        FAILURES.append(f"{msg} {detail}".strip())
    print(f"    [{tag}] {msg}" + (f"  {detail}" if detail else ""))
    return cond


def head(title):
    print()
    print(title)
    print("-" * len(title))


# --------------------------------------------------------------------------
# 校验主体
# --------------------------------------------------------------------------


def check(path):
    global FAILURES
    FAILURES = []
    c = json.load(open(path, encoding="utf-8"))
    L = c["line"]
    stations = L["stations"]
    n_st = len(stations)
    n_sec = n_st - 1
    routings = c["routings"]
    depots = c["depots"]
    tb = c["turnbacks"]
    sc = c["scenario"]
    tb_set = {t["station"] for t in tb}

    print()
    print("=" * 68)
    print(f"配置: {os.path.basename(path)}   算例: {c['meta']['case_id']}   "
          f"线路: {c['meta']['line_name']}")
    print("=" * 68)

    # ---------------- 1 字段完整性 ----------------
    head("1  字段完整性")
    ok(len(L["section_length_km"]) == n_sec, f"区间长度 {len(L['section_length_km'])} 项 = N−1 = {n_sec}")
    ok(len(L["section_speed_limit_kmh"]) == n_sec, f"区间限速 {len(L['section_speed_limit_kmh'])} 项 = {n_sec}")
    ok(len(L["dwell_time_s"]) == n_st, f"停站时间 {len(L['dwell_time_s'])} 项 = N = {n_st}")
    ok(len(L["run_time_min"]) == n_sec, f"区间运行时分 {len(L['run_time_min'])} 项 = {n_sec}")
    ok(c["meta"]["automation_level"] == "GoA4", "自动化等级为 GoA4",
       f"(实际 {c['meta']['automation_level']})")

    # ★ 两套实现的初始化键名不同（A: initial_online_per_depot，B: online_per_depot）。
    #   两键同时存在时数值必须相等，否则两侧会读到不同的初始库存（2026-11-09 踩过：
    #   SH18 本应 6/0，B 因键名不认而按配属比例算成 4/2）。
    for pk, ini in (sc.get("initial") or {}).items():
        a_key = ini.get("initial_online_per_depot")
        b_key = ini.get("online_per_depot")
        # 共享实验配置必须**两键齐全且相等**：A 读 initial_online_per_depot，B 读 online_per_depot
        if True:
            ok(a_key is not None and b_key is not None
               and a_key == b_key,
               f"{pk} 初始在线两键齐全且同值（initial_online_per_depot / online_per_depot）",
               f"(A 侧={a_key} B 侧={b_key})")
            total = sum((a_key or b_key or {}).values())
            ok(total == sum(ini.get("fleet_per_routing", {}).values()),
               f"{pk} 初始在线合计 = fleet_per_routing 合计",
               f"({total} vs {sum(ini.get('fleet_per_routing', {}).values())})")

    # ---------------- 2 派生量自洽 ----------------
    head("2  派生量自洽")
    tot_len = sum(L["section_length_km"])
    ok(abs(tot_len - L["total_length_km"]) / L["total_length_km"] < 0.01,
       "线路全长 = Σ 区间长度",
       f"({tot_len:.2f} vs 声明 {L['total_length_km']})")

    rho2 = L["capacity_max_pax"] / L["capacity_pax"]
    ok(abs(rho2 - sc["crowding_rho_upper"]) < 0.005, "拥挤分段点上界 ρ{2} = C_max / C",
       f"({rho2:.3f} vs 声明 {sc['crowding_rho_upper']})")

    dt = sc["decision_period_min"]
    k = dt / 60.0
    umax_bad = [d["id"] for d in depots if abs(d["u_max_tph"] * k - round(d["u_max_tph"] * k)) > 1e-9]
    ok(not umax_bad, f"u_max 为 Δ 换算系数的整数倍（每步容量 U{{step}} = u_max × Δ/60 为整数）",
       f"(Δ/60 = {k:.3f} → u_max × {k:.3f} 为整数；不合规: {umax_bad})"
       if umax_bad else f"(Δ/60 = {k:.3f}，如 {depots[0]['u_max_tph']} × {k:.3f} = "
                        f"{depots[0]['u_max_tph'] * k:.2f} 列/步)")

    # ---------------- 3 交路自洽 ----------------
    head("3  交路自洽：T{r} = 2·R{r} + 2·t_cycle")
    cyc = c["turnback_cycle_min"]
    rec = c.get("turnback_recovery_min")
    for r in routings:
        o, t = r["origin"], r["terminus"]
        rt = sum(L["run_time_min"][o - 1:t - 1])
        dw = sum(L["dwell_time_s"][o - 1:t]) / 60.0
        one_way = rt + dw
        cycle = 2 * one_way + 2 * cyc
        ok(abs(one_way - r["run_time_min"]) < TOL and abs(cycle - r["cycle_time_min"]) < TOL,
           f"{r['id']} {r['name']}",
           f"运行 {rt:.2f} + 停站 {dw:.2f} = {one_way:.2f} min / 往返 {cycle:.1f} "
           f"(声明 {r['run_time_min']} / {r['cycle_time_min']})")

    if rec is not None:
        bad = [t["name"] for t in tb if abs(t["min_time_s"] / 60.0 + rec - cyc) >= TOL]
        ok(not bad, "折返周期 = 最小折返时间 + 缓冲",
           f"({tb[0]['min_time_s'] / 60:.1f} + {rec:.1f} = {cyc:.1f} min)"
           + (f"  不符: {bad}" if bad else ""))

    # ---------------- 4 校验一：交路覆盖 ----------------
    head("4  校验一（参数清单 §6）交路覆盖：Σ{r} A{r,m} ≥ 1")
    A = {}
    for r in routings:
        A[r["id"]] = [1 if r["origin"] <= m < r["terminus"] else 0 for m in range(1, n_sec + 1)]
    uncovered = [m for m in range(1, n_sec + 1)
                 if sum(A[r["id"]][m - 1] for r in routings) == 0]
    ok(not uncovered, f"全部 {n_sec} 个区段均被覆盖", f"(未覆盖: {uncovered})" if uncovered else "")
    shared = [m for m in range(1, n_sec + 1)
              if sum(A[r["id"]][m - 1] for r in routings) >= 2]
    print(f"         多交路重叠段（叠加交路数 ≥2，由拓扑派生）：{shared if shared else '无'}")
    decl = L["min_headway_s"].get("shared_sections")
    if decl is None:
        print("         [WARN] 未声明 min_headway_s.shared_sections，"
              "将按「叠加交路数 ≥2」推导——★ 二者不是同一个概念，建议显式声明")
        shared_eff = shared
    else:
        ok(sorted(decl) == sorted(set(decl)), "shared_sections 无重复项", f"({len(decl)} 个区段)")
        shared_eff = sorted(decl)
        print(f"         声明适用紧间隔的区段（运营事实）：{shared_eff}")
        extra = sorted(set(shared) - set(decl))
        if extra:
            print(f"         [提示] 区段 {extra} 有多条交路经过但未声明紧间隔——"
                  f"若该段实测发车密度低则属正常")

    # ---------------- 5 校验二：折返可行性 ----------------
    head("5  校验二（参数清单 §6）折返可行性：端点 ∈ S_turn")
    for r in routings:
        ok(r["origin"] in tb_set and r["terminus"] in tb_set, f"{r['id']} 两端点均可折返",
           f"({r['origin']}→{r['origin_name']}, {r['terminus']}→{r['terminus_name']})")

    # ---------------- 6 校验三：车底数充足 ----------------
    head("6  校验三（参数清单 §6）车底数：Σ{d} n{d} ≥ a_peak + a_reserve")
    fleet = sum(d["fleet_size"] for d in depots)
    ok(fleet == sc["max_fleet_total"], "配属总数 = max_fleet_total",
       f"({fleet} vs {sc['max_fleet_total']})")
    plans = sc.get("target_peak_plan", {})
    if not plans:
        ok(False, "配置缺少 target_peak_plan，无法执行校验三与校验四")
    for peak, plan in plans.items():
        a_peak = sum(plan.values())
        a_res = fleet - a_peak
        rate = a_res / fleet
        ok(fleet >= a_peak and rate >= 0.10, f"{peak} 参考方案 {a_peak} 列在线 + 备用 {a_res} 列",
           f"(备用率 {rate:.0%}" + ("" if rate >= 0.10 else "，低于 10% 下限") + ")")
        bad = [rid for rid, v in plan.items()
               if v != 0 and (v < sc["min_fleet_per_routing"] or v % sc["fleet_step"] != 0)]
        ok(not bad, f"{peak} 各交路车底数 ≥ a_min 且为档位间隔整数倍",
           f"(不合规: {bad})" if bad else f"(a_min={sc['min_fleet_per_routing']}, 间隔={sc['fleet_step']})")

    # ---------------- 7 校验四：区段能力自洽 ----------------
    head("7  校验四（参数清单 §6）区段能力：Σ{r} A{r,m}·60·a{r}/T{r} ≤ F_m^cap")
    hw = L["min_headway_s"]
    shared_set = set(shared_eff)
    for peak, plan in plans.items():
        worst = None
        for m in range(1, n_sec + 1):
            h = hw["shared"] if m in shared_set else hw["exclusive"]
            cap = 3600.0 / h
            flow = sum(A[r["id"]][m - 1] * 60.0 * plan.get(r["id"], 0) / r["cycle_time_min"]
                       for r in routings)
            if worst is None or flow / cap > worst[1]:
                worst = (m, flow / cap, flow, cap, h)
        m, ratio, flow, cap, h = worst
        ok(flow <= cap, f"{peak} 最紧区段 m={m}（{'共线' if m in shared_set else '独立'}，h={h:.0f}s）",
           f"流 {flow:.1f} ≤ 能力 {cap:.1f} 列/h（占用 {ratio:.0%}）")

    # ---------------- 7b 车底总数上界（信息性） ----------------
    if plans and shared_set:
        h = hw["shared"]
        cap = 3600.0 / h
        # 全部车底集中在周期最长的交路上时，共线段还能容纳多少列车
        r_long = max(routings, key=lambda r: r["cycle_time_min"])
        max_online = cap * r_long["cycle_time_min"] / 60.0
        binding = "共线段通过能力" if max_online < fleet else "车底总数"
        print(f"         参考：车底全部投入周期最长的交路 {r_long['id']}"
              f"（T={r_long['cycle_time_min']:.0f} min）时，共线段最多容纳 "
              f"{max_online:.0f} 列在线；配属 {fleet} 列")
        print(f"         → 瓶颈是【{binding}】")

    # ---------------- 8 校验五：时段范围自洽 ----------------
    head("8  校验五（参数清单 §6）时段范围：|T| ≥ τ{步} + 1")
    tmax = max(c.get("experiment", {}).get("tau_steps_scan", [0]))
    ok(sc["horizon_steps"] >= tmax + 1, f"|T| = {sc['horizon_steps']} ≥ τ_max + 1 = {tmax + 1}")

    # ---------------- 9 折返能力 ----------------
    head("9  折返能力：实际值 vs 理论上限 n_tk·3600/t_min")
    for t in tb:
        ub = t["tracks"] * 3600.0 / t["min_time_s"]
        ratio = t["capacity_tph"] / ub
        ok(0.4 <= ratio <= 0.95, f"{t['name']} {t['type']}折返 {t['tracks']} 条",
           f"上限 {ub:.1f} / 实际 {t['capacity_tph']:.1f} = {ratio:.0%}")

    # ---------------- 10 需求与档位 ----------------
    head("10  需求与档位")
    for peak, flows in c["demand"]["section_flow_peak_pax_per_h"].items():
        ok(len(flows) == n_sec, f"{peak} 断面客流 {len(flows)} 项 = {n_sec}")
    g = sc["fleet_step"]
    K = list(range(0, sc["max_fleet_total"] + 1, g))
    ok(K and K[-1] == sc["max_fleet_total"], f"档位集合 K 共 {len(K)} 档",
       f"(0, {g}, …, {K[-1]})")
    ok(sc["min_fleet_per_routing"] in K, "a_min 落在档位集合内",
       f"({sc['min_fleet_per_routing']} ∈ K = {K[0]}…{K[-1]})")

    return not FAILURES


# --------------------------------------------------------------------------

if __name__ == "__main__":
    args = sys.argv[1:]
    targets = args if args else ["line14.json"]
    results = {}
    for t in targets:
        p = t if os.path.isabs(t) else os.path.join(HERE, t)
        if not os.path.exists(p):
            print(f"[跳过] 找不到 {p}")
            continue
        results[t] = check(p)

    print()
    print("=" * 68)
    if not targets:
        print("没有可检查的配置")
    else:
        for t, passed in results.items():
            print(f"  {'通过' if passed else '不通过'}  {t}")
    total_fail = sum(1 for v in results.values() if not v)
    print("=" * 68)
    print("全部通过" if total_fail == 0 else f"{total_fail} 份配置存在问题")
    sys.exit(0 if total_fail == 0 else 1)
