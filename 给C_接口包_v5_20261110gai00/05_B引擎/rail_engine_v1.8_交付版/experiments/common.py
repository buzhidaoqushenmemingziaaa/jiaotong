"""可复现实验，逐点保存配置/预测/结果；统一真值结算和状态记录。"""

from __future__ import annotations
import argparse
import copy
import csv
import json
from pathlib import Path
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from run_case import run_case
from experiments.forecast_fixture import make_forecast

ROOT = Path(__file__).resolve().parents[1]


def main(kind):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "data/line14.json"))
    ap.add_argument("--peak", default=None)
    ap.add_argument("--time-limit-s", type=float, default=60)
    ap.add_argument("--mode", choices=["single", "rolling"], default="single")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    peak = args.peak or cfg["scenario"]["peaks"][0]
    out = ROOT / "results" / "experiments" / peak
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    key = {"lag": "tau_steps_scan", "umax": "umax_tph_scan", "mape": "mape_scan"}[kind]
    for value in cfg["experiment"][key]:
        for seed in (cfg["experiment"]["seeds"] if kind == "mape" else [0]):
            c = copy.deepcopy(cfg)
            c["output"] = {
                "write_json": False,
                "write_csv": False,
                "write_figures": False,
            }
            for d in c["depots"]:
                d["tau_min"] = None
                d["tau_steps"] = int(value) if kind == "lag" else 1
                if kind == "umax":
                    d["u_max_tph"] = value
            forecast = (
                make_forecast(c, peak, value, seed, args.mode == "rolling")
                if kind == "mape"
                else None
            )
            res = run_case(
                c,
                peak=peak,
                forecast=forecast,
                mode=args.mode,
                time_limit_s=args.time_limit_s,
            )
            stem = f"{kind}_{value}_seed_{seed}_{args.mode}"
            (out / (stem + "_config.json")).write_text(
                json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            if forecast:
                (out / (stem + "_forecast.json")).write_text(
                    json.dumps(forecast, ensure_ascii=False), encoding="utf-8"
                )
            (out / (stem + "_result.json")).write_text(
                json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            rows.append(
                {
                    "parameter": value,
                    "seed": seed,
                    "mode": args.mode,
                    "status": res["status"],
                    "objective": res["summary"]["objective"],
                    "actual_objective": res["summary"]["actual_objective"],
                    "regret": res["summary"]["regret"],
                    "mape_actual": res["params_used"]["forecast_error_mape"],
                    **{
                        k: res["summary"][k]
                        for k in [
                            "cost_wait",
                            "cost_crowd",
                            "cost_km",
                            "cost_hold",
                            "solve_time_s",
                        ]
                    },
                }
            )
            print(
                f'{kind}={value} seed={seed} {res["status"]} actual={res["summary"]["actual_objective"]:.8f}',
                flush=True,
            )
    filename = (
        {"lag": "exp1_lag", "umax": "exp2_umax", "mape": "exp3_mape"}[kind]
        + "_"
        + args.mode
    )
    with (out / (filename + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    points = sorted(set(r["parameter"] for r in rows))
    means = []
    stds = []
    import statistics

    for x in points:
        values = [r["actual_objective"] for r in rows if r["parameter"] == x]
        means.append(statistics.mean(values))
        stds.append(statistics.stdev(values) if len(values) > 1 else 0.0)
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    ax.errorbar(points, means, yerr=stds, marker="o", capsize=4)
    ax.set_xlabel(
        {
            "lag": "出库提前期 τ（步）",
            "umax": "各车场出庫能力（列/h）",
            "mape": "合成预测目标 MAPE",
        }[kind]
    )
    ax.set_ylabel("真实客流下的归一化成本")
    ax.set_title(f"{peak} / {args.mode}（合成算例，OD 代理）")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(out / (filename + ".png"), dpi=150)
    plt.close(fig)
