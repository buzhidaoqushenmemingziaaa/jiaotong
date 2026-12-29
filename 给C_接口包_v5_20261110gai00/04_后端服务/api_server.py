# -*- coding: utf-8 -*-
"""城轨决策系统的后端服务层（HTTP 使用标准库；求解依赖见 requirements.txt）。

定位
----
B 的 `run_case.py` 是**求解内核**（函数调用 `run_case(config, peak) -> results`），
本文件把它包成**HTTP 服务**：任务、进度、错误码、内存结果、并发控制、CORS。
前端（C 负责）只按《接口契约》§4 的 JSON 结构对接，不需要关心引擎。

为什么不用 FastAPI
------------------
本机环境实测没有 fastapi / flask / pydantic。装依赖在比赛现场是风险，
而且前端要的只是「标准 JSON over HTTP + CORS」，标准库够用。
⇒ 安装引擎依赖后，使用 `python api_server.py` 启动。

启动
----
    python api_server.py --port 8017
    python api_server.py --port 8017 --engine "D:\\...\\rail_engine_v1.8_交付版"

端点（与《接口契约》一致，另加 /api/health、/api/cases）
--------------------------------------------------------
    GET  /api/health               服务与引擎状态
    GET  /api/cases                可用算例列表
    GET  /api/describe_config      参数表单 schema（42 字段，直接透传引擎）
    GET  /api/describe_errors      错误码 → 中文
    POST /api/solve                提交求解 → {task_id}
    GET  /api/task/<id>            任务状态 + 进度 + 日志
    GET  /api/result/<id>          结果（契约 §4 的 results）
    POST /api/compare              多方案对比（§4.5）
    POST /api/sweep                敏感性扫描（§4.5）
    GET  /                         内置极简单页（仅用于后端验收，不是正式 UI）
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
# 引擎路径：仓库内默认 B_v18/...；接口包内是 05_B引擎/...（两处都试，谁存在用谁）
_ENGINE_CANDIDATES = [
    HERE / "B_v18" / "rail_engine_v1.8_交付版",
    HERE / "05_B引擎" / "rail_engine_v1.8_交付版",
    HERE.parent / "05_B引擎" / "rail_engine_v1.8_交付版",
    HERE.parent / "B_v18" / "rail_engine_v1.8_交付版",
]


def _default_engine() -> str:
    env = os.environ.get("RAIL_ENGINE_DIR")
    if env:
        return env
    for c in _ENGINE_CANDIDATES:
        if c.is_dir():
            return str(c)
    return str(_ENGINE_CANDIDATES[0])


DEFAULT_ENGINE = _default_engine()

# ---------------------------------------------------------------------------
# 引擎加载
# ---------------------------------------------------------------------------


class EngineError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Engine:
    """B 引擎的薄封装：只管调用与异常归一化。"""

    def __init__(self, engine_dir: Path):
        self.dir = Path(engine_dir)
        self.module = None
        self.error = None
        try:
            sys.path.insert(0, str(self.dir))
            import run_case as rc            # noqa: PLC0415
            self.module = rc
            self.describe_config = rc.describe_config
            self.describe_errors = rc.describe_errors
        except Exception as exc:                          # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"

    @property
    def available(self) -> bool:
        return self.module is not None

    def run(self, cfg: dict, peak: str, time_limit_s: float,
            progress_cb=None, forecast: dict | None = None) -> dict:
        if not self.available:
            raise EngineError("E9001", f"引擎不可用：{self.error}")
        try:
            kwargs = {"peak": peak, "time_limit_s": time_limit_s,
                      "progress_cb": progress_cb}
            if forecast is not None:
                kwargs["forecast"] = forecast
            return self.module.run_case(cfg, **kwargs)
        except Exception as exc:                          # noqa: BLE001
            code = getattr(exc, "code", None) or "E9002"
            raise EngineError(code, str(exc)) from exc


ENGINE: Engine | None = None

# ---------------------------------------------------------------------------
# 算例库
# ---------------------------------------------------------------------------

CASE_DIRS = [d for d in (HERE / "handover",
                         HERE / "06_配套文件",
                         HERE.parent / "handover",
                         HERE.parent / "06_配套文件") if d.is_dir()]


def list_cases() -> list[dict]:
    out = []
    for d in CASE_DIRS:
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
                sc = cfg.get("scenario", {})
                line = cfg.get("line", {})
                out.append({
                    "case_id": cfg.get("meta", {}).get("case_id") or p.stem,
                    "name": cfg.get("meta", {}).get("line_name") or p.stem,
                    "file": p.name,
                    "peaks": sc.get("peaks") or [],
                    "stations": len(line.get("stations") or []),
                    "length_km": line.get("total_length_km"),
                    "fleet": sc.get("max_fleet_total"),
                    "routings": len(cfg.get("routings") or []),
                })
            except Exception as exc:                      # noqa: BLE001
                out.append({"case_id": p.stem, "error": str(exc)})
    return out


def load_case(case_id: str) -> tuple[dict, Path]:
    for d in CASE_DIRS:
        for p in d.glob("*.json"):
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
            except Exception:                             # noqa: BLE001
                continue
            if cfg.get("meta", {}).get("case_id") == case_id or p.stem == case_id:
                return cfg, p
    raise EngineError("E4002", f"找不到算例 {case_id}")

# ---------------------------------------------------------------------------
# 任务管理
# ---------------------------------------------------------------------------

STAGE_PCT = {"读取与校验配置": 12, "建立并求解 全时域": 45, "完成": 100}
TASKS: dict[str, dict] = {}
LOCK = threading.Lock()
EXECUTOR: ThreadPoolExecutor | None = None
# ★ 计算串行锁：solve 走线程池，compare/sweep 直接在请求线程里跑。
#   三者共用这把锁，避免 CBC 并发把 CPU 打满、也避免结果互相拖慢。
#   （Codex 2026-10-24 指出 compare/sweep 未纳入任务队列——完全任务化是后续工作，
#     这里先保证不并发、并在响应里标明它们是同步执行。）
HEAVY = threading.Lock()


def _new_task(kind: str, params: dict) -> str:
    tid = uuid.uuid4().hex[:12]
    with LOCK:
        TASKS[tid] = {"task_id": tid, "kind": kind, "status": "queued",
                      "progress": 0, "stage": "排队中", "logs": [],
                      "result": None, "error": None, "params": params,
                      "created": time.time(), "finished": None}
    return tid


def _log(tid: str, msg: str, pct: int | None = None):
    with LOCK:
        t = TASKS.get(tid)
        if not t:
            return
        t["logs"].append({"t": round(time.time() - t["created"], 2), "msg": msg})
        t["stage"] = msg
        if pct is not None:
            t["progress"] = max(t["progress"], min(99, pct))


def _finish(tid: str, result=None, error: EngineError | None = None):
    with LOCK:
        t = TASKS.get(tid)
        if not t:
            return
        t["finished"] = time.time()
        if error:
            t["status"] = "failed"
            t["error"] = {"code": error.code, "message": error.message}
            t["stage"] = "失败"
        else:
            t["status"] = "done"
            t["result"] = result
            t["progress"] = 100
            t["stage"] = "完成"


def _run_solve(tid: str, cfg: dict, peak: str, time_limit_s: float,
               forecast: dict | None = None):
    def cb(msg: str):
        _log(tid, str(msg), STAGE_PCT.get(str(msg), None))

    with LOCK:
        TASKS[tid]["status"] = "running"
    HEAVY.acquire()                      # 与 compare/sweep 串行，避免 CBC 并发抢 CPU
    try:
        _log(tid, "开始求解", 5)
        if forecast is not None:
            _log(tid, f"注入预测误差 mape={forecast.get('mape')} "
                      f"seed={forecast.get('seed')}", 8)
        res = ENGINE.run(cfg, peak, time_limit_s, progress_cb=cb,
                         forecast=forecast)
        if res.get("status") == "infeasible":
            raise EngineError("E3001", "模型不可行：请放宽车底数/时段或检查交路覆盖")
        # ★ 统一结算：官方数字走 A 口径，引擎自报值降级为诊断字段
        res["forecast"] = forecast_metadata(forecast)
        ref = reference_settle(cfg, peak, res)
        if ref:
            res["reference_settlement"] = ref
            sm = res.setdefault("summary", {})
            sm["engine_objective"] = sm.get("objective")
            sm["objective"] = ref["objective"]
            res.setdefault("messages", []).append(
                "W_SETTLE_BASIS: 本接口的参考结算是「B 引擎求解 + A 的 OD 需求事后评价」，"
                "与论文表格使用的「共享 q/qg + 共同 refs」口径不同，两者数字不可互比。")
            res.setdefault("messages", []).append(
                "W_REFERENCE_SETTLEMENT: summary.objective 已按论文同一套表达式重算"
                "（A 参考实现口径）；引擎自报值保留在 summary.engine_objective，"
                "两者不可混用或相减。")
            ratio = (ref["objective"] / sm["engine_objective"]
                     if sm.get("engine_objective") else 1.0)
            if not 0.67 <= ratio <= 1.5:
                res["messages"].append(
                    f"W_SETTLEMENT_DIVERGENCE: 本算例两套结算口径相差 {ratio:.2f} 倍"
                    "（常见于小算例/冒烟算例，如 TOY6）。**引用该算例的数字前先确认口径**；"
                    "正式算例（SZ14 / SH18）应落在 1.2 倍以内。")
        try:
            res["status_detail"] = _status_detail(res)
            res["inventory"] = _inventory_series(cfg, res["timeseries"])
        except Exception:                                  # noqa: BLE001
            pass
        _finish(tid, res)
    except EngineError as exc:
        _finish(tid, error=exc)
    except Exception as exc:                              # noqa: BLE001
        traceback.print_exc()
        _finish(tid, error=EngineError("E9003", f"{type(exc).__name__}: {exc}"))
    finally:
        HEAVY.release()

# ---------------------------------------------------------------------------
# 参数覆盖（solve 的 body 可以直接改少量参数，便于前端做「改参数 → 变结果」）
# ---------------------------------------------------------------------------


EPS_KEYS = ("cost_wait", "cost_crowd1", "cost_crowd2", "cost_hold", "cost_km")
EPS_MINIMIZE = ("cost_km", "cost_wait", "cost_hold")
# 契约用 cost_* 命名，A 参考实现内部用 W/G1/G2/B/K —— 这里做唯一映射
EPS_TO_ENGINE = {"cost_wait": "W", "cost_crowd1": "G1", "cost_crowd2": "G2",
                 "cost_hold": "B", "cost_km": "K"}


def check_eps(body):
    """校验 ε-约束入参（2026-10-29 新增：ε 模式正式接通）。"""
    mode = body.get("mode") or "single"
    if mode not in ("single", "eps"):
        raise EngineError("E4001", f"mode 只支持 single / eps，收到 {mode!r}")
    eps = body.get("eps")
    minimize = body.get("minimize")
    if mode != "eps":
        if eps is not None or minimize is not None:
            raise EngineError("E4001", "eps / minimize 只在 mode=\"eps\" 下有效")
        return
    if not isinstance(eps, dict) or not eps:
        raise EngineError("E1001", "mode=\"eps\" 时 eps 必须是非空字典，"
                                   f"键取自 {list(EPS_KEYS)}")
    bad = [k for k in eps if k not in EPS_KEYS]
    if bad:
        raise EngineError("E4001", f"eps 含未知键 {bad}，可选 {list(EPS_KEYS)}")
    for k, v in eps.items():
        if not isinstance(v, (int, float)) or v != v or v < 0:
            raise EngineError("E4001", f"eps[{k}] 必须是非负有限数，收到 {v!r}")
    if minimize is not None and minimize not in EPS_MINIMIZE:
        raise EngineError("E4001", f"minimize 只支持 {list(EPS_MINIMIZE)}，收到 {minimize!r}")


def check_supported(body):
    check_eps(body)
    if body.get("cbd_scale") is not None:
        raise EngineError(
            "E4001",
            "cbd_scale 目前只影响 A 结算器的 OD 生成，B 引擎不消费该参数；"
            "接受它会造成「参数变了、模型没变」的假联动。待需求生成器统一后再开放。")
    config = body.get("config")
    if isinstance(config, dict):
        for part in (config, config.get("scenario", {})):
            for k in ("mode", "eps", "minimize"):
                if part.get(k) is not None:
                    raise EngineError("E4001", f"config 中的 {k} 尚未支持（请用顶层参数）")
        peaks = (config.get("demand") or {}).get("peaks") or {}
        if any("cbd_scale" in v for v in peaks.values() if isinstance(v, dict)):
            case_id = body.get("case") or body.get("case_id")
            if not case_id:
                raise EngineError("E4001", "含 CBD 参数的 config 须指定基准 case；暂不支持自定义 CBD")
            baseline, _ = load_case(case_id)
            original = (baseline.get("demand") or {}).get("peaks") or {}
            if peaks != original:
                raise EngineError("E4001", "高级 config 暂不支持修改 OD 生成参数；峰值请使用顶层 peak_section_flow_target")


def forecast_metadata(forecast):
    if forecast is None:
        return None
    return {**{k: forecast.get(k) for k in
               ("mape_requested", "mape_realized_pct", "eta", "seed")},
            "distribution": "uniform_relative", "mape_unit": "fraction",
            "realized_unit": "percent", "scope": "positive true section-flow cells"}


def apply_overrides(cfg: dict, body: dict, peak: str) -> dict:
    """把 body 里的少量参数写进配置。

    ★ 2026-10-24 按 Codex 复核修订：**只接受引擎真正会消费的参数**。
      · `peak_section_flow_target`：引擎不读它，读的是 `section_flow_peak_pax_per_h`
        数组 → 这里按比例缩放整条剖面，保证「改参数真的改了求解输入」。
      · `cbd_scale`：只影响 A 结算器的 OD 生成，引擎完全不消费 →
        **直接拒绝**（静默接受会造成「参数变了、模型没变」的假联动）。
    """
    check_supported(body)
    c = copy.deepcopy(body.get("config") or cfg)
    if body.get("tau_steps") is not None:
        for d in c.get("depots") or []:
            d["tau_steps"] = int(body["tau_steps"])
            d["tau_min"] = None
    if body.get("weights") and isinstance(body["weights"], dict):
        c["scenario"].setdefault("weights", {}).update(body["weights"])
    # 峰值客流：按比例缩放断面剖面（引擎真正读的那份）
    if body.get("peak_section_flow_target") is not None:
        old = ((c.get("demand", {}).get("peaks") or {}).get(peak) or {}).get("peak_section_flow_target")
        new = float(body["peak_section_flow_target"])
        if not math.isfinite(new) or new <= 0:
            raise EngineError("E4001", "峰值客流必须为有限正数")
        if not old:
            raise EngineError("E1003", "该算例未定义 peak_section_flow_target，无法按比例缩放")
        ratio = new / float(old)
        prof = (c["demand"].get("section_flow_peak_pax_per_h") or {}).get(peak)
        if not prof:
            raise EngineError("E1003", "该算例缺少 section_flow_peak_pax_per_h 剖面，"
                                       "无法把峰值改动传导到求解器")
        c["demand"]["section_flow_peak_pax_per_h"][peak] = [round(v * ratio, 1) for v in prof]
        c["demand"]["peaks"][peak]["peak_section_flow_target"] = new
        c.setdefault("_api_overrides", []).append(
            f"peak_section_flow_target {old} → {new}（剖面按 ×{ratio:.4f} 缩放）")
    if body.get("forecast_error_mape") is not None:
        c["scenario"]["forecast_error_mape"] = float(body["forecast_error_mape"])
    return c


def _no_side_output(cfg: dict) -> dict:
    """服务层不需要引擎往磁盘写 csv/json/图；关掉以免多任务互相覆盖。"""
    c = copy.deepcopy(cfg)
    out = c.setdefault("output", {})
    out["write_csv"] = False
    out["write_json"] = False
    out["write_figures"] = False
    return c


def load_reference():
    for cand in (HERE / "05_结算器", HERE.parent / "05_结算器", HERE, HERE.parent):
        if (cand / "rolling.py").is_file():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            break
    try:
        import rolling as RL                             # noqa: PLC0415
        import run_v11 as A                              # noqa: PLC0415
    except Exception as exc:
        raise EngineError("E9003", f"参考结算器加载失败：{exc}") from exc
    return A, RL


def reference_settle(cfg: dict, peak: str, result: dict,
                     refs: dict | None = None) -> dict | None:
    """用**论文同一套表达式**（A 参考实现的 `evaluate_plan`）给引擎的方案重新打分。

    ★ 为什么需要它：B 引擎自报的 objective 与 A 参考实现不是一个尺度
      （同一方案 B 报 0.117、A 口径只有 0.098，差在引擎内部的目标归一化与拥挤项口径）。
      交接约定要求「各算法共同采用同一等待目标、最终用同一表达式结算」，
      所以**对外的参考评价数字走这里**，引擎自报值只作诊断（summary.engine_objective）。

    结算模块（run_v11 / rolling / od_demand）在以下位置查找：
      接口包内 `05_结算器/`、仓库根目录；加载或结算失败则返回明确错误。
    """
    A, RL = load_reference()
    ts = result.get("timeseries") or {}
    if not all(k in ts for k in ("a", "w", "x", "u", "s", "b")):
        raise EngineError("E9003", "结果缺少完整方案，不能进行参考结算")
    try:
        case = A.Case(cfg, peak)
        case.tau = {d: int((next((x for x in cfg["depots"] if x["id"] == d),
                                 {}) or {}).get("tau_steps") or 0)
                    for d in case.D}
        # ★ refs 可由调用方冻结传入：方案对比时必须让所有变体共用同一把尺子，
        #   否则删掉一条交路会连带改变归一化基准（实测 Kref 12821→9165，差 28.5%）。
        refs = refs if refs is not None else A.norm_refs(case)
        plan = {k: {kk: list(vv) for kk, vv in ts[k].items()}
                for k in ("a", "w", "x", "u", "s", "b")}
        e = RL.evaluate_plan(case, plan, refs=refs)
    except Exception as exc:                              # noqa: BLE001
        raise EngineError("E9003", f"参考结算失败：{exc}") from exc
    T = len(ts.get("a_total") or next(iter(ts["a"].values())))
    pk = max(range(T), key=lambda t: sum(plan["a"][k][t] for k in plan["a"]))
    return {"basis": "A-OD（结算用 A 的 OD 需求；引擎求解用配置断面剖面，二者来源不同，"
                     "故本接口数字不等于研究流程的共享 q/qg 口径）",
            "objective": e["objective"], "wait": e["wait"],
            "crowd1": e["crowd1"], "crowd2": e["crowd2"],
            "km": e["km"], "hold": e["hold"],
            "peak_alloc": {k: plan["a"][k][pk] for k in plan["a"]},
            "peak_online": sum(plan["a"][k][pk] for k in plan["a"]),
            "refs": refs,
            "note": "按 A 参考实现（论文同一套表达式）结算；与引擎自报 objective "
                    "不是一个尺度，界面应显示本字段"}


def make_forecast(cfg: dict, peak: str, mape: float, seed: int = 0) -> dict:
    """按 MAPE 生成一份**外部预测**，交给引擎使用。

    ★ 为什么必须在服务层做：B 的引擎明确拒绝在引擎内制造误差
      （只吃外部给的 forecast 数组，给元数据会回 W_FORECAST_METADATA_ONLY）。
      所以在 single 模式下改 mape 而不提供预测数组，结果不会有任何变化——
      "预测误差敏感性"这条功能必须由服务层（D 方预测的角色）生成 q/qg。
    误差模型：逐单元乘性均匀噪声 q̂ = q·(1+U(−η,+η))，与 14 号线算例口径一致。
    """
    import random                                        # noqa: PLC0415
    from engine.demand import (prepare_demand, proxy_groups,   # noqa: PLC0415
                               service_groups)
    from engine.topology import build_topology           # noqa: PLC0415

    cfg_obj = ENGINE.module._load_config(cfg)             # 解析成 CaseConfig
    topo = build_topology(cfg_obj)
    q_true = prepare_demand(cfg_obj, peak)["true"]
    groups = service_groups(cfg_obj, topo)
    rng = random.Random(seed)
    # ★ 2026-10-24 按 Codex 复核修订：乘性均匀扰动 e ~ U(−η,+η) 的期望绝对误差是 η/2，
    #   所以「请求 MAPE = m」时扰动半宽应取 η = 2m；否则请求 20% 实测只有约 10%。
    mape_target = float(mape)
    if not math.isfinite(mape_target) or not 0 <= mape_target <= 0.5:
        raise EngineError("E4001", "forecast_error_mape 必须在 0 至 0.5 之间")
    eta = 2.0 * mape_target
    q_hat = [[max(0.0, v * (1.0 + rng.uniform(-eta, eta))) for v in row]
             for row in q_true]
    qg_hat = proxy_groups(cfg_obj, topo, groups, q_hat)
    # 记录实测 MAPE（逐格 |q̂−q|/q 的均值），供界面与论文对照
    num = den = 0.0
    for rt, rh in zip(q_true, q_hat):
        for a_, b_ in zip(rt, rh):
            if a_ > 0:
                num += abs(b_ - a_) / a_
                den += 1
    realized = (num / den * 100) if den else None
    return {"q": q_hat, "qg": qg_hat,
            "mape": mape_target, "mape_requested": mape_target,
            "mape_realized_pct": round(realized, 3) if realized is not None else None,
            "eta": eta, "seed": seed}

# ---------------------------------------------------------------------------
# 端点实现
# ---------------------------------------------------------------------------


def _inventory_series(cfg: dict, ts: dict) -> dict:
    """库存序列：待班 b 是库存；准备中 P、整备中 E 需按操作量重建。

    P[d,t] = P0[d] + Σ x[d,j]，j ∈ [max(0,t−τ+1), t]；τ=0 时求和为空。
    E[d,t] = E0[d] + Σ s[d,j]，j ∈ [max(0,t−reprep), t]。
    ★ x/u/s 是**每步操作量**，不能直接当库存画（2026-11-10 评审指出）。
    """
    sc = cfg.get("scenario") or {}
    ini = (sc.get("initial") or {}).get(
        ts.get("_peak") or next(iter(sc.get("peaks") or ["morning"]), "morning")) or {}
    P0 = sc.get("preparing_per_depot") or {}
    E0 = sc.get("maintaining_per_depot") or {}
    rep = int(sc.get("reprep_steps") or 0)
    out = {"P": {}, "E": {}, "b": {}}
    for d in (x["id"] for x in cfg.get("depots") or []):
        tau = int(next((x for x in cfg["depots"] if x["id"] == d), {}).get("tau_steps") or 0)
        xs = ts["x"][d]
        ss = ts["s"][d]
        T = len(xs)
        P, E = [], []
        for t in range(T):
            p = int(P0.get(d, 0)) + sum(xs[j] for j in range(max(0, t - tau + 1), t + 1))
            e = int(E0.get(d, 0)) + sum(ss[j] for j in range(max(0, t - rep), t + 1))
            P.append(p); E.append(e)
        out["P"][d] = P
        out["E"][d] = E
        out["b"][d] = list(ts["b"][d])
    return out


def _status_detail(res: dict) -> dict:
    """把「任务状态 / 可行性 / 最优性 / 认证」拆开，避免用一个字段表达全部含义。

    class 取值：optimal_proven / feasible_unproven / infeasible_proven /
               eps_certified / eps_violated / not_solved
    """
    solver = res.get("solver") or {}
    st = str(solver.get("status") or "").lower()
    _proven = solver.get("proven")
    _gap = solver.get("gap")
    # 普通 B 响应没有 proven 字段：以 gap≈0 作为"内部模型已证最优"的证据
    proven = bool(_proven) if _proven is not None else (
        _gap is not None and abs(float(_gap)) <= 1e-9)
    eps = res.get("eps_check") or {}
    feasible = None
    if eps:
        feasible = bool(eps.get("certified"))
        if feasible:
            return {"class": "eps_certified",
                    "note": "ε 已通过精确上限认证；最优性见 solver.proven"}
        return {"class": "eps_violated",
                "note": "ε 未通过认证：精确值超上限，不可作可行解"}
    if st in ("infeasible", "infeasibleorunbounded"):
        return {"class": "infeasible_proven",
                "note": "求解器明确报告不可行"}
    if st in ("optimal",) and proven:
        return {"class": "optimal_proven",
                "note": "引擎内部模型已证最优；不等于参考评价目标已最优"}
    if st in ("optimal", "timelimit", "feasible"):
        return {"class": "feasible_unproven",
                "note": "有可行解，但未取得最优性证明"}
    return {"class": "not_solved", "note": f"求解未完成（status={solver.get('status')!r}）"}


def _eps_timeseries(case, r):
    """把 A 参考实现的解转换成契约的 timeseries 结构（供结算器与前端共用）。"""
    T = case.T
    ts = {"t": list(range(T)),
          "a": {x: [int(r["a"][t][i]) for t in range(T)]
                for i, x in enumerate(r["rid"])},
          "a_total": [int(v) for v in r["atot"]],
          "w": {x: [int(v) for v in r["w"][x]] for x in r["rid"]},
          "x": {d: [int(v) for v in r["x"][d]] for d in case.D},
          "u": {d: [int(v) for v in r["u"][d]] for d in case.D},
          "s": {d: [int(v) for v in r["s"][d]] for d in case.D},
          "b": {d: [int(v) for v in r["b"][d]] for d in case.D},
          "z": [int(v) for v in r["z"]]}
    return ts


def _run_eps(tid: str, cfg: dict, peak: str, time_limit_s: float,
             eps: dict, minimize: str, forecast: dict | None = None):
    """ε-约束求解：走 A 参考实现（B 引擎未实现 ε），结果仍按同一套表达式结算。"""
    def cb(msg: str):
        _log(tid, str(msg), STAGE_PCT.get(str(msg), None))

    with LOCK:
        TASKS[tid]["status"] = "running"
    HEAVY.acquire()
    try:
        _log(tid, "开始 ε-约束求解（A 参考实现）", 5)
        A, _ = load_reference()
        case = A.Case(cfg, peak)
        case.tau = {d: int((next((x for x in cfg["depots"] if x["id"] == d), {}) or {})
                          .get("tau_steps") or 0) for d in case.D}
        over = {}
        if forecast is not None:
            over = {"q_arr": forecast["q"], "qg_arr": forecast["qg"]}
            _log(tid, f"注入预测误差 mape={forecast.get('mape')}", 10)
        _log(tid, "建立并求解（ε 模式）", 20)
        r = A.solve_eps(case,
                        eps={EPS_TO_ENGINE[k]: float(v) for k, v in eps.items()},
                        minimize=EPS_TO_ENGINE[minimize],
                        time_limit=time_limit_s, max_round=4, **over)
        if r.get("objective") is None:
            raise EngineError("E3002", f"ε 模式未得最优解：{r.get('status')}；"
                                       "请放宽上限或加大 time_limit_s")
        chk = r.get("eps_check") or {}
        ts = _eps_timeseries(case, r)
        res = {"status": "optimal", "case_id": cfg.get("meta", {}).get("case_id"),
               "peak": peak, "mode": "eps", "timeseries": ts,
               "eps_check": chk,
               "summary": {"objective": None,
                           "model_wait": (r.get("raw") or {}).get("wait"),
                           "peak_online": max(ts["a_total"])},
               "messages": [],
               "solver": {"name": "CBC(A 参考实现)", "status": r.get("status"),
                          "proven": bool(r.get("proven")),
                          "elapsed": r.get("elapsed"),
                          "nvars": r.get("nvars"), "ncons": r.get("ncons")},
               "params_used": {"mode": "eps", "eps": eps, "minimize": minimize,
                               "tau_steps": case.tau, "time_limit_s": time_limit_s}}
        res["forecast"] = forecast_metadata(forecast)
        res["messages"].append(
            "W_EPS_MODE: ε 模式由 A 参考实现求解（B 引擎未实现 ε），"
            "方案来自 A 的 MILP；结算仍走同一套表达式，"
            "因此 summary.objective 与普通模式可比。")
        ref = reference_settle(cfg, peak, res)
        if ref:
            res["reference_settlement"] = ref
            res["summary"]["objective"] = ref["objective"]
            res["summary"]["engine_objective"] = None      # ε 模式无引擎自报值
        if not chk.get("certified"):
            res["status"] = "eps_violated"
            res["messages"].append(
                f"W_EPS_UNCERTIFIED: 精确等待 {chk.get('exact_w')} 超过上限 "
                f"{chk.get('cap_w')}（超出 {chk.get('overrun')}），"
                "未通过认证，请勿作为可行解使用。")
        try:
            res["status_detail"] = _status_detail(res)
            res["inventory"] = _inventory_series(cfg, res["timeseries"])
        except Exception:                                  # noqa: BLE001
            pass
        try:
            res["status_detail"] = _status_detail(res)
            res["inventory"] = _inventory_series(cfg, res["timeseries"])
        except Exception:                                  # noqa: BLE001
            pass
        _finish(tid, res)
    except EngineError as exc:
        _finish(tid, error=exc)
    except Exception as exc:                              # noqa: BLE001
        traceback.print_exc()
        _finish(tid, error=EngineError("E9003", f"{type(exc).__name__}: {exc}"))
    finally:
        HEAVY.release()


def api_solve(body: dict) -> dict:
    check_supported(body)
    case_id = body.get("case") or body.get("case_id")
    peak = body.get("peak")
    if not case_id and not body.get("config"):
        raise EngineError("E1001", "缺少 case（算例标识）")
    cfg, _ = ((body["config"], None) if body.get("config") else load_case(case_id))
    peak = peak or (cfg.get("scenario", {}).get("peaks") or ["morning"])[0]
    if peak not in (cfg.get("scenario", {}).get("peaks") or [peak]):
        raise EngineError("E1003", f"未知峰名 {peak}")
    cfg = _no_side_output(apply_overrides(cfg, body, peak))
    tl = float(body.get("time_limit_s") or 180)
    fc = None
    if body.get("forecast_error_mape") is not None:
        mape = float(body["forecast_error_mape"])
        seed = int(body.get("forecast_error_seed") or 0)
        fc = make_forecast(cfg, peak, mape, seed)
    tid = _new_task("solve", {"case": case_id, "peak": peak,
                              "time_limit_s": tl})
    mode = body.get("mode") or "single"
    if mode == "eps":
        tid = _new_task("eps", {"case": case_id, "peak": peak,
                                "eps": body["eps"],
                                "minimize": body.get("minimize") or "cost_km",
                                "time_limit_s": tl})
        EXECUTOR.submit(_run_eps, tid, cfg, peak, tl, body["eps"],
                        body.get("minimize") or "cost_km", fc)
        return {"task_id": tid, "status": "queued", "mode": "eps"}
    EXECUTOR.submit(_run_solve, tid, cfg, peak, tl, fc)
    return {"task_id": tid, "status": "queued"}


def api_compare(body: dict) -> dict:
    # 先拦本端点不支持的入参：ε 只在 solve 上开放，
    # 且不能让 check_supported 的 eps 校验抢先返回 E1001（这里应统一 E4001）。
    for key in ("config", "weights", "tau_steps", "peak_section_flow_target",
                "forecast_error_mape", "mode", "eps", "minimize"):
        if body.get(key) is not None:
            raise EngineError("E4001", f"此端点不支持 {key}；ε 模式请用 /api/solve")
    check_supported(body)
    case_id = body.get("case") or body.get("case_id")
    cfg, _ = load_case(case_id)
    peak = body.get("peak") or (cfg.get("scenario", {}).get("peaks") or ["morning"])[0]
    tl = float(body.get("time_limit_s") or 180)
    all_ids = [r["id"] for r in cfg.get("routings") or []]
    variants = body.get("variants") or [
        {"variant_id": "v_full", "name": "全部交路", "routings": all_ids},
        {"variant_id": "v_base_r0", "name": "仅全线", "routings": [all_ids[0]]},
    ]
    # ★ 基准必须冻结在**完整算例**上：若按各变体自己的交路子集算归一化基准，
    #   每个变体的尺子不同（实测 Kref 12821 → 9165，差 28.5%），百分比就没意义了。
    refs_frozen = None
    try:
        A, _ = load_reference()
        refs_frozen = A.norm_refs(A.Case(cfg, peak))
    except Exception as exc:                              # noqa: BLE001
        raise EngineError("E9003", f"无法冻结归一化基准：{exc}") from exc

    rows = []
    base_obj = None
    for v in variants:
        sub = copy.deepcopy(cfg)
        keep = set(v.get("routings") or all_ids)
        sub["routings"] = [r for r in sub["routings"] if r["id"] in keep]
        if not sub["routings"]:
            raise EngineError("E4001", f"变体 {v.get('name')} 的交路集合为空")
        # ★ 只删 routings 不够：scenario.target_peak_plan 与 initial.fleet_per_routing
        #   仍引用被删掉的交路 id，引擎会报 E1003「目标方案引用未知交路」。
        sc = sub.setdefault("scenario", {})
        for pk, plan in (sc.get("target_peak_plan") or {}).items():
            sc["target_peak_plan"][pk] = {k: n for k, n in plan.items() if k in keep}
        for pk, ini in (sc.get("initial") or {}).items():
            if isinstance(ini, dict) and isinstance(ini.get("fleet_per_routing"), dict):
                ini["fleet_per_routing"] = {k: n for k, n in
                                            ini["fleet_per_routing"].items() if k in keep}
        sub = _no_side_output(sub)
        try:
            res = ENGINE.run(sub, peak, tl)
        except EngineError as exc:
            raise EngineError(exc.code, f"变体 {v.get('variant_id')} 求解失败：{exc.message}") from exc
        # 用**冻结基准**结算（而不是变体自己的基准）
        ref = reference_settle(sub, peak, res, refs=refs_frozen) or {}
        obj = ref.get("objective")
        base_obj = base_obj if base_obj is not None else obj
        rows.append({
            "variant_id": v.get("variant_id"),
            "name": v.get("name"),
            "objective": obj,
            "engine_objective": (res.get("summary") or {}).get("objective"),
            "wait_raw": ref.get("wait"),
            "crowd1_raw": ref.get("crowd1"),
            "crowd2_raw": ref.get("crowd2"),
            "km_raw": ref.get("km"),
            "hold_raw": ref.get("hold"),
            "peak_online": ref.get("peak_online"),
            "peak_alloc": ref.get("peak_alloc"),
            # ★ 百分比只用**同一结算口径**的 objective 计算
            "relative_pct": (None if base_obj in (None, 0) or obj is None
                             else (obj - base_obj) / base_obj * 100),
        })
    return {"case": case_id, "peak": peak,
            "base_variant": rows[0]["variant_id"] if rows else None,
            "refs_frozen": refs_frozen,
            "note": "所有变体共用同一归一化基准（refs_frozen），"
                    "relative_pct 由同口径 objective 计算，可直接用展示值复算。",
            "rows": rows}


SWEEP_PARAMS = {
    # param: (读取当前值的函数, 写入函数)
    "mape": (lambda c, pk: c["scenario"].get("forecast_error_mape"),
             lambda c, pk, v: c["scenario"].__setitem__("forecast_error_mape", float(v))),
    "tau_steps": (lambda c, pk: (c["depots"][0].get("tau_steps")),
                  lambda c, pk, v: [d.__setitem__("tau_steps", int(v))
                                    for d in c["depots"]]),
    "umax_tph": (lambda c, pk: c["depots"][0].get("u_max_tph"),
                 lambda c, pk, v: [d.__setitem__("u_max_tph", float(v))
                                   for d in c["depots"]]),
    "alpha": (lambda c, pk: (c["scenario"].get("weights") or {}).get("alpha"),
              lambda c, pk, v: c["scenario"]["weights"].__setitem__("alpha", float(v))),

}


def api_sweep(body: dict) -> dict:
    for key in ("config", "weights", "tau_steps", "peak_section_flow_target",
                "forecast_error_mape", "mode", "eps", "minimize"):
        if body.get(key) is not None:
            raise EngineError("E4001", f"此端点不支持 {key}；ε 模式请用 /api/solve")
    check_supported(body)
    case_id = body.get("case") or body.get("case_id")
    param = body.get("param")
    values = body.get("values")
    if param not in SWEEP_PARAMS:
        raise EngineError("E4001", f"param 必须是 {list(SWEEP_PARAMS)} 之一")
    if not isinstance(values, list) or not values:
        raise EngineError("E1001", "values 必须是非空数组")
    cfg0, _ = load_case(case_id)
    peak = body.get("peak") or (cfg0.get("scenario", {}).get("peaks") or ["morning"])[0]
    tl = float(body.get("time_limit_s") or 180)
    _, setter = SWEEP_PARAMS[param]
    pts = []
    seed = int(body.get("forecast_error_seed") or 0)
    for v in values:
        c = copy.deepcopy(cfg0)
        setter(c, peak, v)
        c = _no_side_output(c)
        fc = (make_forecast(c, peak, float(v), seed) if param == "mape" else None)
        try:
            res = ENGINE.run(c, peak, tl, forecast=fc)
            s = res.get("summary") or {}
            ref = reference_settle(c, peak, res) or {}
            pts.append({"x": v,
                        "objective": ref.get("objective", s.get("objective")),
                        "engine_objective": s.get("objective"),
                        "forecast": forecast_metadata(fc),
                        "cost_km": ref.get("km", s.get("cost_km")),
                        "cost_wait": ref.get("wait", s.get("cost_wait")),
                        "peak_online": ref.get("peak_online", s.get("peak_online")),
                        "regret": s.get("regret")})
        except EngineError as exc:
            pts.append({"x": v, "error": {"code": exc.code, "message": exc.message}})
    return {"case": case_id, "param": param, "peak": peak, "points": pts}


def api_task(task_id: str) -> dict:
    with LOCK:
        t = TASKS.get(task_id)
        if not t:
            raise EngineError("E4004", f"任务 {task_id} 不存在")
        return {k: t[k] for k in ("task_id", "kind", "status", "progress",
                                  "stage", "logs", "error", "params",
                                  "created", "finished")}


def api_result(task_id: str) -> dict:
    with LOCK:
        t = TASKS.get(task_id)
        if not t:
            raise EngineError("E4004", f"任务 {task_id} 不存在")
        if t["status"] != "done":
            raise EngineError("E4005", f"任务尚未完成（{t['status']}）")
        return t["result"]

# ---------------------------------------------------------------------------
# HTTP 层
# ---------------------------------------------------------------------------

LANDING = """<!doctype html><meta charset="utf-8">
<title>城轨决策系统 · 后端验收页</title>
<style>body{font:14px/1.6 system-ui,"Microsoft YaHei";margin:24px;max-width:900px}
code{background:#f3f4f6;padding:1px 4px;border-radius:3px}
pre{background:#f8fafc;border:1px solid #e5e7eb;padding:10px;overflow:auto;max-height:320px}
button{padding:6px 12px;margin:4px 6px 4px 0}</style>
<h2>后端验收页（不是正式 UI，正式界面由 C 负责）</h2>
<p>引擎状态：<code id="eng">…</code>　算例数：<code id="cases">…</code></p>
<p>
<button onclick="ping()">health</button>
<button onclick="cases()">cases</button>
<button onclick="schema()">describe_config</button>
<button onclick="solve()">solve(line14 morning)</button>
<button onclick="task()">task</button>
<button onclick="res()">result</button>
</p>
<pre id="out">点上面按钮。</pre>
<script>
let tid=null;
const o=document.getElementById('out'), put=x=>o.textContent=
  typeof x==='string'?x:JSON.stringify(x,null,1);
async function j(u,opt){const r=await fetch(u,opt);return r.json()}
async function ping(){const h=await j('/api/health');document.getElementById('eng').textContent=h.engine;put(h)}
async function cs(){const c=await j('/api/cases');document.getElementById('cases').textContent=c.cases.length;put(c)}
async function schema(){put(await j('/api/describe_config'))}
async function solve(){const r=await j('/api/solve',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({case:'SZ14',peak:'morning',time_limit_s:60})});tid=r.task_id;put(r)}
async function task(){put(tid?await j('/api/task/'+tid):'先点 solve')}
async function res(){put(tid?await j('/api/result/'+tid):'先点 solve')}
</script>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "RailDecisionAPI/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):        # 静音默认访问日志
        pass

    # ---- 通用响应 ----
    def _send(self, code: int, payload: dict | str, ctype="application/json"):
        body = payload if isinstance(payload, str) else \
            json.dumps(payload, ensure_ascii=False)
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods",
                         "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:                                 # noqa: BLE001
            raise EngineError("E1003", "请求体不是合法 JSON")

    def do_OPTIONS(self):                     # noqa: N802
        self._send(204, "")

    def do_GET(self):                         # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        try:
            if path == "/":
                return self._send(200, LANDING, "text/html")
            if path == "/api/health":
                return self._send(200, {
                    "ok": True, "engine": "available" if ENGINE.available else "missing",
                    "engine_dir": str(ENGINE.dir), "engine_error": ENGINE.error,
                    "cases": len(list_cases()), "tasks": len(TASKS),
                    "version": self.server_version,
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                })
            if path == "/api/cases":
                return self._send(200, {"cases": list_cases()})
            if path == "/api/describe_config":
                return self._send(200, ENGINE.describe_config())
            if path == "/api/describe_errors":
                return self._send(200, {"errors": ENGINE.describe_errors()})
            if path.startswith("/api/task/"):
                return self._send(200, api_task(path.rsplit("/", 1)[-1]))
            if path.startswith("/api/result/"):
                return self._send(200, api_result(path.rsplit("/", 1)[-1]))
            raise EngineError("E4003", f"未知路径 {path}")
        except EngineError as exc:
            code = 404 if exc.code in ("E4003", "E4004", "E4002") else 400
            return self._send(code, {"error": {"code": exc.code,
                                               "message": exc.message}})
        except Exception as exc:                          # noqa: BLE001
            traceback.print_exc()
            return self._send(500, {"error": {"code": "E9000",
                                              "message": f"{type(exc).__name__}: {exc}"}})

    def do_POST(self):                        # noqa: N802
        path = urlparse(self.path).path.rstrip("/")
        try:
            body = self._body()
            if path == "/api/solve":
                return self._send(200, api_solve(body))
            if path == "/api/compare":
                with HEAVY:                    # 同步执行（未任务化），串行以免抢 CPU
                    return self._send(200, api_compare(body))
            if path == "/api/sweep":
                with HEAVY:
                    return self._send(200, api_sweep(body))
            raise EngineError("E4003", f"未知路径 {path}")
        except EngineError as exc:
            code = 404 if exc.code == "E4003" else 400
            return self._send(code, {"error": {"code": exc.code,
                                               "message": exc.message}})
        except Exception as exc:                          # noqa: BLE001
            traceback.print_exc()
            return self._send(500, {"error": {"code": "E9000",
                                              "message": f"{type(exc).__name__}: {exc}"}})


def main():
    global ENGINE, EXECUTOR
    ap = argparse.ArgumentParser(description="城轨决策系统后端服务层")
    ap.add_argument("--port", type=int, default=8017)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--engine", default=DEFAULT_ENGINE,
                    help=f"引擎目录，自动探测结果为 {DEFAULT_ENGINE}")
    ap.add_argument("--workers", type=int, default=1,
                    help="并发求解数（CBC 吃 CPU，默认串行）")
    a = ap.parse_args()

    ENGINE = Engine(Path(a.engine))
    EXECUTOR = ThreadPoolExecutor(max_workers=max(1, a.workers))
    print(f"引擎：{a.engine}  → {'可用' if ENGINE.available else '不可用：' + str(ENGINE.error)}")
    print(f"算例：{len(list_cases())} 个 → {[c['case_id'] for c in list_cases()]}")
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"服务：http://{a.host}:{a.port}   端点见文件头")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n停止")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()