# -*- coding: utf-8 -*-
"""配置对象与异常定义。

对应文档：
  - 接口契约 §3  配置对象 config
  - 接口契约 §5.1 specs.py
  - 模型规范 §1/§2 集合与参数
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(Exception):
    """配置类错误，code/detail 供界面层渲染。"""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"[{code}] {detail}".rstrip())


class SolveError(Exception):
    """求解类错误，code/detail 供界面层渲染。"""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"[{code}] {detail}".rstrip())


def _missing(block: str, key: str) -> ConfigError:
    return ConfigError("E1001", f"缺少必填字段：{block}.{key}")


def _length(block: str, key: str, expect: int, actual: int) -> ConfigError:
    return ConfigError(
        "E1002",
        f"数组长度不符：{block}.{key} 应为 {expect} 项，实际 {actual} 项",
    )


def _as_float(value: Any, name: str) -> float:
    try:
        v = float(value)
        if not math.isfinite(v):
            raise ValueError("not finite")
        return v
    except (TypeError, ValueError) as exc:
        raise ConfigError("E1003", f"字段 {name} 必须为数值，实际为 {value!r}") from exc


def _as_int(value: Any, name: str) -> int:
    try:
        v = int(value)
        if isinstance(value, bool) or float(value) != v:
            raise ValueError("not an integer")
        return v
    except (TypeError, ValueError) as exc:
        raise ConfigError("E1003", f"字段 {name} 必须为整数，实际为 {value!r}") from exc


@dataclass(frozen=True)
class Meta:
    case_id: str
    line_name: str
    city: str = ""
    automation_level: str = "GoA4"
    data_provenance: str = ""
    station_source: str = ""


@dataclass(frozen=True)
class LineSpec:
    stations: list[str]
    section_length_km: list[float]
    section_speed_limit_kmh: list[float]
    dwell_time_s: list[float]
    run_time_min: list[float]
    total_length_km: float
    design_speed_kmh: float
    max_operating_speed_kmh: float
    train_type: str
    cars_per_train: int
    capacity_pax: int
    capacity_max_pax: int
    min_headway_s: dict[str, Any]
    stand_density_nominal: float = 6.0
    stand_density_max: float = 9.0

    @property
    def n_stations(self) -> int:
        return len(self.stations)

    @property
    def n_sections(self) -> int:
        return max(0, len(self.stations) - 1)


@dataclass(frozen=True)
class RoutingPattern:
    id: str
    name: str
    origin: int
    terminus: int
    run_time_min: float
    cycle_time_min: float
    is_full_line: bool = False


@dataclass(frozen=True)
class TurnbackSpec:
    station: int
    name: str
    type: str
    min_time_s: float
    capacity_tph: float
    tracks: int = 1


@dataclass(frozen=True)
class DepotSpec:
    id: str
    name: str
    station: int
    tau_min: float | None
    tau_steps: int | None
    u_max_tph: float
    fleet_size: int
    parking_slots: int = 0
    lead_tracks: int = 1


@dataclass(frozen=True)
class Scenario:
    decision_period_min: float
    horizon_steps: int
    horizon_span_min: float
    peaks: list[str]
    model_peaks_independently: bool
    min_routing_hold_steps: int
    min_fleet_per_routing: int
    max_fleet_total: int
    fleet_step: int
    target_peak_plan: dict[str, dict[str, int]]
    forecast_error_mape: float
    forecast_error_mode: str
    weights: dict[str, float]
    hold_cost: float | None
    initial: dict[str, dict[str, Any]]
    reprep_steps: int = 0
    b_init_total: int | None = None
    n_maint: int = 0
    normalization: dict[str, float] = field(default_factory=dict)
    crowding_rho_lower: float = 1.0
    crowding_rho_upper: float | None = None


@dataclass(frozen=True)
class Demand:
    section_flow_peak_pax_per_h: dict[str, list[float]]
    source: str = "inline"
    calibration: str = ""
    profile: str = "trapezoid"
    profile_params: dict[str, Any] = field(default_factory=dict)
    path: str | None = None
    service_groups: list[dict[str, Any]] = field(default_factory=list)
    group_flow_pax_per_h: dict[str, list[list[float]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Experiment:
    tau_steps_scan: list[int] = field(default_factory=lambda: [0, 1, 2, 3])
    umax_tph_scan: list[float] = field(default_factory=list)
    mape_scan: list[float] = field(default_factory=lambda: [0.10])
    seeds: list[int] = field(default_factory=lambda: [0])
    baseline: str = "no_lag_no_forecast_error"


@dataclass(frozen=True)
class Output:
    dir: str = "results"
    write_csv: bool = True
    write_json: bool = True
    write_figures: bool = True
    figure_format: str = "png"
    figure_dpi: int = 150


@dataclass
class CaseConfig:
    """不可跨模块隐藏的可变配置容器。

    dataclass 仅本类非 frozen，因为实验扫描需要用 with_overrides 复制并改写。
    """

    meta: Meta
    line: LineSpec
    routings: list[RoutingPattern]
    turnbacks: list[TurnbackSpec]
    depots: list[DepotSpec]
    scenario: Scenario
    demand: Demand
    experiment: Experiment = field(default_factory=Experiment)
    output: Output = field(default_factory=Output)

    @classmethod
    def from_json(cls, path: str | Path) -> "CaseConfig":
        p = Path(path)
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ConfigError("E1001", f"配置文件不存在：{p}") from exc
        except json.JSONDecodeError as exc:
            raise ConfigError("E1003", f"配置文件不是合法 JSON：{exc}") from exc
        return cls.from_dict(raw, base_dir=p.parent)

    @classmethod
    def from_dict(cls, raw, base_dir=None):
        try:

            def numbers(obj):
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if not k.startswith("_"):
                            numbers(v)
                elif isinstance(obj, list):
                    for v in obj:
                        numbers(v)
                elif isinstance(obj, float) and not math.isfinite(obj):
                    raise ConfigError("E1003", "配置含 NaN 或 Infinity")

            numbers(raw)
            return cls._from_dict(raw, base_dir)
        except ConfigError:
            raise
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError) as exc:
            raise ConfigError("E1003", f"配置字段格式不正确：{exc}") from exc

    @classmethod
    def _from_dict(
        cls, raw: dict[str, Any], base_dir: Path | None = None
    ) -> "CaseConfig":
        if not isinstance(raw, dict):
            raise ConfigError("E1003", "配置顶层必须是 JSON 对象")

        meta_raw = raw.get("meta", {})
        if not isinstance(meta_raw, dict):
            raise ConfigError("E1003", "meta 必须是对象")
        for key in ("case_id", "line_name", "automation_level"):
            if key not in meta_raw:
                raise _missing("meta", key)
        if meta_raw.get("automation_level") != "GoA4":
            raise ConfigError(
                "E1003",
                f"automation_level 必须为 GoA4，实际为 {meta_raw.get('automation_level')!r}",
            )
        meta = Meta(
            case_id=str(meta_raw["case_id"]),
            line_name=str(meta_raw["line_name"]),
            city=str(meta_raw.get("city", "")),
            automation_level=str(meta_raw["automation_level"]),
            data_provenance=str(meta_raw.get("data_provenance", "")),
            station_source=str(meta_raw.get("station_source", "")),
        )

        if "line" not in raw:
            raise _missing("config", "line")
        if "routings" not in raw:
            raise _missing("config", "routings")
        if "turnbacks" not in raw:
            raise _missing("config", "turnbacks")
        if "depots" not in raw:
            raise _missing("config", "depots")
        if "scenario" not in raw:
            raise _missing("config", "scenario")

        line_raw = raw["line"]
        for key in (
            "stations",
            "section_length_km",
            "section_speed_limit_kmh",
            "dwell_time_s",
            "run_time_min",
            "total_length_km",
            "design_speed_kmh",
            "max_operating_speed_kmh",
            "train_type",
            "cars_per_train",
            "capacity_pax",
            "capacity_max_pax",
            "min_headway_s",
        ):
            if key not in line_raw:
                raise _missing("line", key)

        stations = [str(s) for s in line_raw["stations"]]
        n_st = len(stations)
        n_sec = max(0, n_st - 1)
        if not stations:
            raise ConfigError("E1002", "line.stations 不能为空")
        for key, expect in (
            ("section_length_km", n_sec),
            ("section_speed_limit_kmh", n_sec),
            ("run_time_min", n_sec),
        ):
            vals = line_raw[key]
            if not isinstance(vals, list) or len(vals) != expect:
                raise _length(
                    "line", key, expect, len(vals) if isinstance(vals, list) else 0
                )
        if (
            not isinstance(line_raw["dwell_time_s"], list)
            or len(line_raw["dwell_time_s"]) != n_st
        ):
            raise _length(
                "line",
                "dwell_time_s",
                n_st,
                (
                    len(line_raw["dwell_time_s"])
                    if isinstance(line_raw["dwell_time_s"], list)
                    else 0
                ),
            )
        if not isinstance(line_raw["min_headway_s"], dict):
            raise ConfigError(
                "E1003", "line.min_headway_s 必须包含 shared 与 exclusive"
            )
        for key in ("shared", "exclusive"):
            if key not in line_raw["min_headway_s"]:
                raise _missing("line.min_headway_s", key)

        line = LineSpec(
            stations=stations,
            section_length_km=[float(v) for v in line_raw["section_length_km"]],
            section_speed_limit_kmh=[
                float(v) for v in line_raw["section_speed_limit_kmh"]
            ],
            dwell_time_s=[float(v) for v in line_raw["dwell_time_s"]],
            run_time_min=[float(v) for v in line_raw["run_time_min"]],
            total_length_km=_as_float(
                line_raw["total_length_km"], "line.total_length_km"
            ),
            design_speed_kmh=_as_float(
                line_raw["design_speed_kmh"], "line.design_speed_kmh"
            ),
            max_operating_speed_kmh=_as_float(
                line_raw["max_operating_speed_kmh"], "line.max_operating_speed_kmh"
            ),
            train_type=str(line_raw["train_type"]),
            cars_per_train=_as_int(line_raw["cars_per_train"], "line.cars_per_train"),
            capacity_pax=_as_int(line_raw["capacity_pax"], "line.capacity_pax"),
            capacity_max_pax=_as_int(
                line_raw["capacity_max_pax"], "line.capacity_max_pax"
            ),
            min_headway_s=copy.deepcopy(line_raw["min_headway_s"]),
            stand_density_nominal=float(line_raw.get("stand_density_nominal", 6.0)),
            stand_density_max=float(line_raw.get("stand_density_max", 9.0)),
        )

        routings = []
        for i, r_raw in enumerate(raw["routings"]):
            for key in (
                "id",
                "name",
                "origin",
                "terminus",
                "run_time_min",
                "cycle_time_min",
            ):
                if key not in r_raw:
                    raise _missing(f"routings[{i}]", key)
            origin = _as_int(r_raw["origin"], f"routings[{i}].origin")
            terminus = _as_int(r_raw["terminus"], f"routings[{i}].terminus")
            if origin < 1 or terminus <= origin or terminus > n_st:
                raise ConfigError(
                    "E1003",
                    f"交路 {r_raw['id']} 起讫站越界：origin={origin}, terminus={terminus}, N={n_st}",
                )
            routings.append(
                RoutingPattern(
                    id=str(r_raw["id"]),
                    name=str(r_raw["name"]),
                    origin=origin,
                    terminus=terminus,
                    run_time_min=_as_float(
                        r_raw["run_time_min"], f"routings[{i}].run_time_min"
                    ),
                    cycle_time_min=_as_float(
                        r_raw["cycle_time_min"], f"routings[{i}].cycle_time_min"
                    ),
                    is_full_line=bool(r_raw.get("is_full_line", False)),
                )
            )

        turnbacks = []
        for i, t_raw in enumerate(raw["turnbacks"]):
            for key in ("station", "name", "type", "min_time_s", "capacity_tph"):
                if key not in t_raw:
                    raise _missing(f"turnbacks[{i}]", key)
            turnbacks.append(
                TurnbackSpec(
                    station=_as_int(t_raw["station"], f"turnbacks[{i}].station"),
                    name=str(t_raw["name"]),
                    type=str(t_raw["type"]),
                    min_time_s=_as_float(
                        t_raw["min_time_s"], f"turnbacks[{i}].min_time_s"
                    ),
                    capacity_tph=_as_float(
                        t_raw["capacity_tph"], f"turnbacks[{i}].capacity_tph"
                    ),
                    tracks=_as_int(t_raw.get("tracks", 1), f"turnbacks[{i}].tracks"),
                )
            )

        depots = []
        dt = float(raw["scenario"].get("decision_period_min", 15.0))
        if dt <= 0:
            raise ConfigError("E1003", "scenario.decision_period_min 必须为正数")
        k = dt / 60.0
        for i, d_raw in enumerate(raw["depots"]):
            for key in ("id", "name", "station", "u_max_tph", "fleet_size"):
                if key not in d_raw:
                    raise _missing(f"depots[{i}]", key)
            u_max = _as_float(d_raw["u_max_tph"], f"depots[{i}].u_max_tph")
            step_cap = u_max * k
            if abs(step_cap - round(step_cap)) > 1e-9:
                raise ConfigError(
                    "E1005",
                    f"u_max_tph 不是 Δ 换算系数的整数倍：{d_raw['id']} 的 {u_max} × {k:.3f} = {step_cap:.3f}",
                )
            depots.append(
                DepotSpec(
                    id=str(d_raw["id"]),
                    name=str(d_raw["name"]),
                    station=_as_int(d_raw["station"], f"depots[{i}].station"),
                    tau_min=(
                        None
                        if d_raw.get("tau_min") is None
                        else float(d_raw.get("tau_min"))
                    ),
                    tau_steps=(
                        None
                        if d_raw.get("tau_steps") is None
                        else _as_int(d_raw.get("tau_steps"), "tau_steps")
                    ),
                    u_max_tph=u_max,
                    fleet_size=_as_int(d_raw["fleet_size"], f"depots[{i}].fleet_size"),
                    parking_slots=int(d_raw.get("parking_slots", 0)),
                    lead_tracks=int(d_raw.get("lead_tracks", 1)),
                )
            )

        sc_raw = raw["scenario"]
        for key in (
            "decision_period_min",
            "horizon_steps",
            "peaks",
            "model_peaks_independently",
            "min_routing_hold_steps",
            "min_fleet_per_routing",
            "max_fleet_total",
            "fleet_step",
            "target_peak_plan",
            "forecast_error_mape",
            "forecast_error_mode",
            "weights",
            "initial",
        ):
            if key not in sc_raw:
                raise _missing("scenario", key)
        # hold_cost 必须有键；值允许为 null，由 run_case 注入开发占位值。
        if "hold_cost" not in sc_raw:
            raise _missing("scenario", "hold_cost")

        scenario = Scenario(
            decision_period_min=float(sc_raw["decision_period_min"]),
            horizon_steps=_as_int(sc_raw["horizon_steps"], "scenario.horizon_steps"),
            horizon_span_min=float(sc_raw.get("horizon_span_min", 0.0)),
            peaks=[str(v) for v in sc_raw["peaks"]],
            model_peaks_independently=bool(sc_raw["model_peaks_independently"]),
            min_routing_hold_steps=_as_int(
                sc_raw["min_routing_hold_steps"], "scenario.min_routing_hold_steps"
            ),
            min_fleet_per_routing=_as_int(
                sc_raw["min_fleet_per_routing"], "scenario.min_fleet_per_routing"
            ),
            max_fleet_total=_as_int(
                sc_raw["max_fleet_total"], "scenario.max_fleet_total"
            ),
            fleet_step=_as_int(sc_raw["fleet_step"], "scenario.fleet_step"),
            target_peak_plan={
                str(p): {
                    str(r): _as_int(v, "fleet_per_routing") for r, v in plan.items()
                }
                for p, plan in sc_raw["target_peak_plan"].items()
            },
            forecast_error_mape=float(sc_raw["forecast_error_mape"]),
            forecast_error_mode=str(sc_raw["forecast_error_mode"]),
            weights={k: float(v) for k, v in sc_raw["weights"].items()},
            hold_cost=(
                None
                if sc_raw.get("hold_cost") is None
                else float(sc_raw.get("hold_cost"))
            ),
            initial={
                str(p): {
                    "fleet_per_routing": {
                        str(r): _as_int(v, "fleet_per_routing")
                        for r, v in init.get("fleet_per_routing", {}).items()
                    },
                    "standby_per_depot": {
                        str(d): _as_int(v, "standby_per_depot")
                        for d, v in init.get("standby_per_depot", {}).items()
                    },
                }
                for p, init in sc_raw["initial"].items()
            },
            reprep_steps=_as_int(
                sc_raw.get("reprep_steps", 0), "scenario.reprep_steps"
            ),
            b_init_total=sc_raw.get("b_init_total"),
            n_maint=_as_int(sc_raw.get("n_maint", 0), "scenario.n_maint"),
            normalization=copy.deepcopy(sc_raw.get("normalization", {})),
            crowding_rho_lower=float(sc_raw.get("crowding_rho_lower", 1.0)),
            crowding_rho_upper=(
                None
                if sc_raw.get("crowding_rho_upper") is None
                else float(sc_raw.get("crowding_rho_upper"))
            ),
        )

        demand_raw = raw.get("demand", {})
        demand_path = demand_raw.get("path")
        if demand_path and base_dir is not None and not Path(demand_path).is_absolute():
            demand_path = str(base_dir / demand_path)
        demand = Demand(
            section_flow_peak_pax_per_h={
                str(p): [float(v) for v in flows]
                for p, flows in demand_raw.get(
                    "section_flow_peak_pax_per_h", {}
                ).items()
            },
            source=str(demand_raw.get("source", "inline")),
            calibration=str(demand_raw.get("calibration", "")),
            profile=str(demand_raw.get("profile", "trapezoid")),
            profile_params={
                k: copy.deepcopy(v)
                for k, v in demand_raw.get("profile_params", {}).items()
            },
            path=None if demand_path is None else str(demand_path),
            service_groups=copy.deepcopy(demand_raw.get("service_groups", [])),
            group_flow_pax_per_h=copy.deepcopy(
                demand_raw.get("group_flow_pax_per_h", {})
            ),
        )

        experiment_raw = raw.get("experiment", {})
        experiment = Experiment(
            tau_steps_scan=[
                int(v) for v in experiment_raw.get("tau_steps_scan", [0, 1, 2, 3])
            ],
            umax_tph_scan=[float(v) for v in experiment_raw.get("umax_tph_scan", [])],
            mape_scan=[float(v) for v in experiment_raw.get("mape_scan", [0.10])],
            seeds=[int(v) for v in experiment_raw.get("seeds", [0])],
            baseline=str(experiment_raw.get("baseline", "no_lag_no_forecast_error")),
        )

        output_raw = raw.get("output", {})
        output = Output(
            dir=str(output_raw.get("dir", "results")),
            write_csv=bool(output_raw.get("write_csv", True)),
            write_json=bool(output_raw.get("write_json", True)),
            write_figures=bool(output_raw.get("write_figures", True)),
            figure_format=str(output_raw.get("figure_format", "png")),
            figure_dpi=int(output_raw.get("figure_dpi", 150)),
        )

        result = cls(
            meta=meta,
            line=line,
            routings=routings,
            turnbacks=turnbacks,
            depots=depots,
            scenario=scenario,
            demand=demand,
            experiment=experiment,
            output=output,
        )

        result._raw = copy.deepcopy(raw)
        result.messages = []
        if "beta" in scenario.weights and "beta1" not in scenario.weights:
            beta = scenario.weights["beta"]
            result.scenario = __import__("dataclasses").replace(
                scenario,
                weights={
                    "alpha": scenario.weights["alpha"],
                    "beta1": beta / 3,
                    "beta2": beta * 2 / 3,
                    "gamma": scenario.weights["gamma"],
                    "delta": scenario.weights["delta"],
                },
            )
            result.messages.append(
                "W_LEGACY_WEIGHTS: 旧 beta 拆分为 beta1=beta/3、beta2=2*beta/3；请标定五项权重。"
            )
        if "shared_sections" not in line.min_headway_s:
            line.min_headway_s["shared_sections"] = [
                m
                for m in range(1, n_sec + 1)
                if sum(r.origin <= m < r.terminus for r in routings) >= 2
            ]
            result.messages.append(
                "W_HEADWAY_DERIVED: 旧配置未声明 shared_sections，按重叠段推导。"
            )
        return result

    @staticmethod
    def _set_nested(obj: Any, path: str, value: Any) -> None:
        parts = path.split(".")
        target = obj
        for part in parts[:-1]:
            target = target[part] if isinstance(target, dict) else getattr(target, part)
        if isinstance(target, dict):
            target[parts[-1]] = value
        else:
            object.__setattr__(target, parts[-1], value)

    def with_overrides(self, **kwargs: Any) -> "CaseConfig":
        """复制配置并按点路径改值，供扫描实验使用。"""
        new = copy.deepcopy(self)
        for path, value in kwargs.items():
            self._set_nested(new, path, value)
        return new

    def to_dict(self) -> dict[str, Any]:
        """把 typed 配置还原为与输入 JSON 兼容的 dict，主要供结果落盘。"""

        def dump(obj: Any) -> Any:
            if hasattr(obj, "__dataclass_fields__"):
                return {
                    k: dump(v) for k, v in obj.__dict__.items() if not k.startswith("_")
                }
            if isinstance(obj, list):
                return [dump(v) for v in obj]
            if isinstance(obj, dict):
                return {str(k): dump(v) for k, v in obj.items()}
            if isinstance(obj, tuple):
                return [dump(v) for v in obj]
            return obj

        def merge(old, new):
            if isinstance(old, dict) and isinstance(new, dict):
                return {**old, **{k: merge(old.get(k), v) for k, v in new.items()}}
            if (
                isinstance(old, list)
                and isinstance(new, list)
                and all(isinstance(x, dict) and "id" in x for x in old + new)
            ):
                return [
                    merge(next((o for o in old if o["id"] == v["id"]), {}), v)
                    for v in new
                ]
            return new

        result = merge(copy.deepcopy(getattr(self, "_raw", {})), dump(self))
        result.pop("messages", None)
        return result
