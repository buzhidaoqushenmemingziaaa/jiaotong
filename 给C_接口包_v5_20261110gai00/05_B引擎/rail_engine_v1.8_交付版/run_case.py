# -*- coding: utf-8 -*-
"""服务层唯一入口。

对 C 暴露三个函数：describe_config / describe_errors / run_case。
界面层只 import run_case，不直接 import engine.*。
"""

from __future__ import annotations

import csv
import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from engine.specs import CaseConfig, ConfigError, SolveError
from engine.topology import build_topology
from engine.validate import validate_config
from engine.model_core import precompute, build_model, reference_costs
from engine.demand import prepare_inputs
from engine.evaluate import empty_plan, extract_step, append_step, settle
from engine.solve import solve_exact
from engine.evaluate import evaluate
from engine.viz import plot_all

ProgressCallback = Callable[[str], None]


def describe_config() -> dict[str, Any]:
    """引擎的配置 schema；C 据此动态生成表单。"""

    def f(
        key: str,
        label: str,
        type_: str,
        unit: str,
        required: bool,
        editable: bool,
        doc: str,
    ) -> dict:
        return {
            "key": key,
            "label": label,
            "type": type_,
            "unit": unit,
            "required": required,
            "editable": editable,
            "doc": doc,
        }

    groups = [
        {
            "id": "meta",
            "title": "标识信息",
            "fields": [
                f(
                    "meta.case_id",
                    "算例标识",
                    "str",
                    "",
                    True,
                    True,
                    "英文短名，如 SZ14",
                ),
                f(
                    "meta.line_name",
                    "线路中文名",
                    "str",
                    "",
                    True,
                    True,
                    "显示在报告与图题中",
                ),
                f(
                    "meta.automation_level",
                    "自动化等级",
                    "str",
                    "",
                    True,
                    False,
                    "必须为 GoA4",
                ),
            ],
        },
        {
            "id": "line",
            "title": "接口一：线路参数",
            "fields": [
                f(
                    "line.stations",
                    "车站列表",
                    "list[str]",
                    "",
                    True,
                    True,
                    "按运行方向排列",
                ),
                f(
                    "line.section_length_km",
                    "区间长度",
                    "list[float]",
                    "km",
                    True,
                    True,
                    "共 N−1 项",
                ),
                f(
                    "line.section_speed_limit_kmh",
                    "区间限速",
                    "list[float]",
                    "km/h",
                    True,
                    True,
                    "共 N−1 项",
                ),
                f(
                    "line.dwell_time_s",
                    "停站时间",
                    "list[float]",
                    "s",
                    True,
                    True,
                    "共 N 项",
                ),
                f(
                    "line.run_time_min",
                    "区间运行时分",
                    "list[float]",
                    "min",
                    True,
                    True,
                    "共 N−1 项",
                ),
                f(
                    "line.total_length_km",
                    "线路全长",
                    "float",
                    "km",
                    True,
                    False,
                    "由区间长度求和派生",
                ),
                f(
                    "line.capacity_pax",
                    "列车定员 C",
                    "int",
                    "人/列",
                    True,
                    True,
                    "站立密度 6 人/m² 对应值",
                ),
                f(
                    "line.capacity_max_pax",
                    "最大载客量",
                    "int",
                    "人/列",
                    True,
                    True,
                    "站立密度 9 人/m² 对应值",
                ),
                f(
                    "line.min_headway_s",
                    "最小追踪间隔",
                    "dict",
                    "s",
                    True,
                    True,
                    "含 shared/exclusive/shared_sections；区段号从 1 起",
                ),
            ],
        },
        {
            "id": "routing",
            "title": "接口二：交路体系",
            "fields": [
                f(
                    "routings",
                    "交路列表",
                    "list",
                    "",
                    True,
                    True,
                    "每个交路含 id/origin/terminus/周期",
                ),
                f(
                    "turnbacks",
                    "折返站列表",
                    "list",
                    "",
                    True,
                    True,
                    "含 station/min_time_s/capacity_tph",
                ),
            ],
        },
        {
            "id": "depot",
            "title": "接口三：车场参数",
            "fields": [
                f(
                    "depots",
                    "车场列表",
                    "list",
                    "",
                    True,
                    True,
                    "每个车场含 tau/u_max/fleet_size",
                ),
                f(
                    "depots[].tau_min",
                    "出库提前期",
                    "float|null",
                    "min",
                    False,
                    True,
                    "实测值；扫描时置 null",
                ),
                f(
                    "depots[].tau_steps",
                    "出库提前期步数",
                    "int|null",
                    "步",
                    False,
                    True,
                    "与 tau_min 二选一",
                ),
                f(
                    "depots[].u_max_tph",
                    "出段能力",
                    "float",
                    "列/h",
                    True,
                    True,
                    "须为 Δ 换算系数的整数倍",
                ),
                f(
                    "depots[].fleet_size",
                    "配属车底数",
                    "int",
                    "组",
                    True,
                    True,
                    "车队总量",
                ),
            ],
        },
        {
            "id": "scenario",
            "title": "接口四：运营与场景",
            "fields": [
                f(
                    "scenario.decision_period_min",
                    "决策周期 Δ",
                    "float",
                    "min",
                    True,
                    True,
                    "建议 15",
                ),
                f(
                    "scenario.horizon_steps",
                    "时段数 |T|",
                    "int",
                    "步",
                    True,
                    True,
                    "两峰各独立建模",
                ),
                f(
                    "scenario.peaks",
                    "峰列表",
                    "list[str]",
                    "",
                    True,
                    True,
                    "如 morning/evening",
                ),
                f(
                    "scenario.min_routing_hold_steps",
                    "最小保持步数",
                    "int",
                    "步",
                    True,
                    True,
                    "C9 稳定性",
                ),
                f(
                    "scenario.min_fleet_per_routing",
                    "交路最小车底数",
                    "int",
                    "列",
                    True,
                    True,
                    "经济性下限",
                ),
                f(
                    "scenario.max_fleet_total",
                    "车底数上界",
                    "int",
                    "列",
                    True,
                    True,
                    "通常等于配属总数",
                ),
                f(
                    "scenario.fleet_step",
                    "档位间隔 g",
                    "int",
                    "列",
                    True,
                    True,
                    "各交路车底数须为其整数倍",
                ),
                f(
                    "scenario.forecast_error_mape",
                    "预测误差强度 η",
                    "float",
                    "",
                    True,
                    True,
                    "误差带半宽",
                ),
                f(
                    "scenario.weights",
                    "成本权重",
                    "dict",
                    "",
                    True,
                    True,
                    "alpha/beta1/beta2/gamma/delta",
                ),
                f(
                    "scenario.hold_cost",
                    "单位待班成本",
                    "float|null",
                    "",
                    True,
                    True,
                    "必须为正有限数，null 报 E1004",
                ),
            ],
        },
        {
            "id": "demand",
            "title": "需求数据",
            "fields": [
                f(
                    "demand.source",
                    "数据来源",
                    "str",
                    "",
                    True,
                    True,
                    "inline/csv/synthetic",
                ),
                f(
                    "demand.path",
                    "CSV 路径",
                    "str",
                    "",
                    False,
                    True,
                    "source=csv 时必填",
                ),
                f(
                    "demand.section_flow_peak_pax_per_h",
                    "断面高峰客流",
                    "dict",
                    "人/h",
                    True,
                    True,
                    "每峰 N−1 项",
                ),
            ],
        },
        {
            "id": "experiment",
            "title": "实验扫描设定",
            "fields": [
                f(
                    "experiment.tau_steps_scan",
                    "τ 扫描点",
                    "list[int]",
                    "步",
                    False,
                    True,
                    "时滞对比实验",
                ),
                f(
                    "experiment.umax_tph_scan",
                    "u_max 扫描点",
                    "list[float]",
                    "列/h",
                    False,
                    True,
                    "出库能力实验",
                ),
                f(
                    "experiment.mape_scan",
                    "MAPE 扫描点",
                    "list[float]",
                    "",
                    False,
                    True,
                    "预测误差实验",
                ),
                f(
                    "experiment.seeds",
                    "随机种子",
                    "list[int]",
                    "",
                    False,
                    True,
                    "多 seed 取均值",
                ),
            ],
        },
    ]
    groups.append(
        {
            "id": "extensions",
            "title": "滚动与校准参数",
            "fields": [
                f(
                    "scenario.reprep_steps",
                    "回段整备步数",
                    "int",
                    "步",
                    True,
                    True,
                    "回段后 1+reprep_steps 步进入待班",
                ),
                f(
                    "scenario.b_init_total",
                    "初始待班合计",
                    "int",
                    "列",
                    False,
                    True,
                    "应等于各车场初始待班之和",
                ),
                f(
                    "scenario.n_maint",
                    "检修不可用车底",
                    "int",
                    "列",
                    False,
                    True,
                    "从全队配属中扣除",
                ),
                f(
                    "scenario.normalization",
                    "固定归一化基准",
                    "dict",
                    "",
                    False,
                    True,
                    "wait/crowd/km/hold；所有实验使用同一组",
                ),
                f(
                    "scenario.initial",
                    "各峰初始状态",
                    "dict",
                    "列",
                    True,
                    True,
                    "fleet_per_routing/standby_per_depot；可给 online_per_depot",
                ),
                f(
                    "demand.profile_params.temporal_shape",
                    "按峰时间形状",
                    "dict|list",
                    "",
                    False,
                    True,
                    "每峰 horizon_steps 个非负系数",
                ),
                f(
                    "demand.service_groups",
                    "OD 服务组定义",
                    "list",
                    "",
                    False,
                    True,
                    "每组 id/routes；顺序对应 qg 各列",
                ),
                f(
                    "demand.group_flow_pax_per_h",
                    "真实服务组到达率",
                    "dict",
                    "人/h",
                    False,
                    True,
                    "每峰 T×G；未给时采用带警告的嵌套断面代理",
                ),
            ],
        }
    )
    return {"groups": groups}


def describe_errors() -> dict[str, str]:
    return {
        "E1001": "必填字段缺失",
        "E1002": "数组长度或客流维度不符",
        "E1003": "字段取值不合法",
        "E1004": "hold_cost 为 null，待班成本不可省",
        "E1005": "u_max_tph 不是决策周期换算系数的整数倍",
        "E2001": "V1 校验失败：存在未被交路覆盖的区段",
        "E2002": "V2 校验失败：交路端点不在折返站集合内",
        "E2003": "V3 校验失败：车底数不足或备用率过低",
        "E2004": "V4 校验失败：目标高峰方案超过区段通过能力",
        "E2005": "V5 校验失败：时段范围不足以覆盖出库提前期",
        "E2006": "可用车底上限或初始总量校验失败",
        "E2007": "折返能力校验失败",
        "E2008": "初始待班口径校验失败",
        "E3003": "求解器不可用或未找到可行整数解",
        "E3001": "模型不可行，请检查 C6 时滞、C8 车队总量或 C10 区段能力",
        "E3002": "求解超时，已返回当前最好解",
        "E4001": "输出目录不可写",
    }


def _notify(cb: ProgressCallback | None, message: str) -> None:
    if cb is not None:
        cb(message)


def _load_config(config: str | Path | dict[str, Any] | CaseConfig) -> CaseConfig:
    if isinstance(config, CaseConfig):
        return deepcopy(config)
    if isinstance(config, (str, Path)):
        return CaseConfig.from_json(config)
    if isinstance(config, dict):
        return CaseConfig.from_dict(config)
    raise ConfigError("E1003", "config 必须是文件路径、dict 或 CaseConfig")


def _initial_state(cfg: CaseConfig, peak: str) -> dict[str, dict[str, int]]:
    init = cfg.scenario.initial.get(peak)
    if init is None:
        fleet = dict(cfg.scenario.target_peak_plan.get(peak, {}))
        return {"fleet_per_routing": fleet, "standby_per_depot": {}}
    return {
        "fleet_per_routing": dict(init.get("fleet_per_routing", {})),
        "standby_per_depot": dict(init.get("standby_per_depot", {})),
    }


def run_case(
    config,
    peak=None,
    progress_cb=None,
    time_limit_s=180,
    mode="single",
    forecast=None,
    window=None,
) -> dict:
    import time
    import math

    cfg = _load_config(config)
    if mode not in ("single", "rolling"):
        raise ConfigError("E1003", "mode 必须为 single 或 rolling")
    if (
        not isinstance(time_limit_s, (int, float))
        or not math.isfinite(time_limit_s)
        or time_limit_s <= 0
    ):
        raise ConfigError("E1003", "time_limit_s 必须为正有限数")
    if window is not None and (
        not isinstance(window, int) or isinstance(window, bool) or window < 1
    ):
        raise ConfigError("E1003", "window 必须为正整数或 None")
    _notify(progress_cb, "读取与校验配置")
    report = validate_config(cfg)
    if not report.passed:
        failed = [i for i in report.items if not i["pass"]]
        raise ConfigError(
            failed[0]["code"], "; ".join(i["name"] + i["detail"] for i in failed)
        )
    peak = peak or cfg.scenario.peaks[0]
    if peak not in cfg.scenario.peaks:
        raise ConfigError("E1003", f"未知峰名 {peak}")
    topo = build_topology(cfg)
    const = precompute(cfg, topo)
    inputs = prepare_inputs(cfg, topo, peak, forecast, mode)
    refs = reference_costs(cfg, const, inputs)
    messages = list(getattr(cfg, "messages", [])) + inputs["messages"]
    if any(d.tau_steps is None and d.tau_min is None for d in cfg.depots):
        messages.append(
            "W_TAU_DEFAULT: 未指定的出库提前期按 0 步基线运行；真实场景请显式设置。"
        )
    messages.append(
        "W_INITIAL_ALLOCATION: 初始在线车底未按车场指定时，按剩余配属比例及最大余数法分配，详见 params_used。"
    )
    h = cfg.scenario.horizon_steps
    plan = empty_plan(cfg)
    solves = []
    qhat = []
    ghat = []
    prediction = inputs["initial"]
    began = time.perf_counter()
    for start in (range(1, h + 1) if mode == "rolling" else [1]):
        if start - 1 in inputs["updates"]:
            prediction = inputs["updates"][start - 1]
        end = min(h, start + window - 1) if mode == "rolling" and window else h
        req = {
            "peak": peak,
            "start": start,
            "end": end,
            "history": plan,
            "demand": prediction["q"],
            "group_demand": prediction["qg"],
            "groups": inputs["groups"],
            "refs": refs,
        }
        _notify(
            progress_cb,
            f"建立并求解 {'滚动第 '+str(start)+' 步' if mode=='rolling' else '全时域'}",
        )
        prob, v = build_model(cfg, topo, const, req)
        # time_limit_s is the per-subproblem limit; this is recorded, not a hidden whole-run promise.
        solved = solve_exact(prob, v, time_limit_s)
        if solved.status == "infeasible":
            raise SolveError("E3001", f"第 {start} 步模型不可行")
        if not solved.feasible:
            raise SolveError(
                "E3003", f"第 {start} 步在时限内未找到可行整数解；未输出伪造的零解"
            )
        solves.append(solved)
        for t in ([start] if mode == "rolling" else range(1, h + 1)):
            append_step(plan, extract_step(v, t, cfg))
            qhat.append(prediction["q"][t - 1])
            ghat.append(prediction["qg"][t - 1])
    baseline = None
    if (
        qhat != inputs["true"]
        or ghat != inputs["true_groups"]
        or (mode == "rolling" and window is not None)
    ):
        _notify(progress_cb, "计算完美预测基准与实际后悔值")
        req = {
            "peak": peak,
            "demand": inputs["true"],
            "group_demand": inputs["true_groups"],
            "groups": inputs["groups"],
            "refs": refs,
        }
        prob, v = build_model(cfg, topo, const, req)
        base = solve_exact(prob, v, time_limit_s)
        if base.status == "optimal":
            baseline = base.objective
        else:
            messages.append("W_BASELINE_UNPROVEN: 完美预测基准未证最优，后悔值不计算。")
    elif mode == "single" and solves[0].status == "optimal":
        baseline = solves[0].objective
    elif mode == "rolling" and all(s.status == "optimal" for s in solves):
        baseline = solves[0].objective
    result = evaluate(
        plan,
        cfg,
        topo,
        const,
        inputs,
        qhat,
        ghat,
        refs,
        solves,
        report,
        messages,
        peak,
        mode,
        window,
        baseline,
    )
    result["solver"]["wall_time_s"] = time.perf_counter() - began
    result["solver"]["time_limit_scope"] = "per_subproblem"
    if (
        mode == "single"
        and abs(result["summary"]["objective"] - solves[0].objective) > 1e-6
    ):
        raise SolveError("E3003", "求解目标与独立结算不一致，已停止输出")
    result["figures"] = []
    if cfg.output.write_json or cfg.output.write_csv or cfg.output.write_figures:
        out = Path(cfg.output.dir)
        try:
            out.mkdir(parents=True, exist_ok=True)
            stem = f"{cfg.meta.case_id}_{peak}_{mode}"
            if cfg.output.write_figures:
                result["figures"] = plot_all(
                    result, out / stem, cfg.output.figure_format, cfg.output.figure_dpi
                )
            if cfg.output.write_csv:
                _write_timeseries_csv(result, out / (stem + "_timeseries.csv"))
            if cfg.output.write_json:
                (out / (stem + "_results.json")).write_text(
                    json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
                    encoding="utf-8",
                )
        except OSError as exc:
            raise SolveError("E4001", str(exc)) from exc
    _notify(progress_cb, "完成")
    return result


def _write_timeseries_csv(results, path):
    ts = results["timeseries"]
    columns = {"t": ts["t"], "a_total": ts["a_total"], "z": ts["z"]}
    for group in ("a", "w", "x", "u", "b", "s", "F", "g1", "g2", "q_hat", "q_true"):
        columns.update({f"{group}_{k}": v for k, v in ts[group].items()})
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(zip(*columns.values()))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="城轨列车上线与交路滚动决策")
    parser.add_argument(
        "--config", default=str(Path(__file__).parent / "data/line14.json")
    )
    parser.add_argument("--peak")
    parser.add_argument("--mode", choices=["single", "rolling"], default="single")
    parser.add_argument("--window", type=int)
    parser.add_argument("--tau", type=int)
    parser.add_argument("--forecast", help="D 方预测 JSON 路径")
    parser.add_argument("--time-limit-s", type=float, default=180)
    args = parser.parse_args()
    try:
        cfg = CaseConfig.from_json(args.config)
        if args.tau is not None:
            cfg.depots = [
                replace(d, tau_steps=args.tau, tau_min=None) for d in cfg.depots
            ]
        fc = (
            json.loads(Path(args.forecast).read_text(encoding="utf-8"))
            if args.forecast
            else None
        )
        result = run_case(
            cfg,
            peak=args.peak,
            mode=args.mode,
            window=args.window,
            forecast=fc,
            time_limit_s=args.time_limit_s,
        )
        print(
            json.dumps(
                {
                    "status": result["status"],
                    "summary": result["summary"],
                    "messages": result["messages"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    except (ConfigError, SolveError) as exc:
        parser.exit(1, str(exc) + "\n")
