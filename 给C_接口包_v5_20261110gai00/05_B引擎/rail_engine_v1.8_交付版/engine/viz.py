# -*- coding: utf-8 -*-
"""结果出图；界面层与论文实验共用同一套图。

对应接口契约 §5.7、§10.2；引擎层不依赖 tkinter。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def _setup_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def _ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _save(fig, out_dir: str | Path, name: str, fmt: str, dpi: int) -> str:
    out = _ensure_dir(out_dir)
    path = out / f"{name}.{fmt}"
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return str(path)


def plot_timeseries(
    results: dict[str, Any],
    out_dir: str | Path,
    fmt: str = "png",
    dpi: int = 150,
) -> str:
    _setup_font()
    ts = results["timeseries"]
    t = ts["t"]
    fig, axes = plt.subplots(2, 2, figsize=(10, 7))

    ax = axes[0, 0]
    for rid, vals in ts["a"].items():
        ax.plot(t, vals, marker="o", label=rid)
    ax.plot(t, ts["a_total"], color="black", linewidth=2, label="总计")
    ax.set_title("在线车底 a[t,r]")
    ax.set_xlabel("时段")
    ax.set_ylabel("列")
    ax.legend()
    ax.grid(alpha=0.3)

    ax = axes[0, 1]
    for did, vals in ts["x"].items():
        ax.plot(t, vals, marker="o", label=f"{did} 唤醒 x")
    for did, vals in ts["u"].items():
        ax.plot(t, vals, marker="s", linestyle="--", label=f"{did} 上线 u")
    returned = [sum(v[i] for v in ts["s"].values()) for i in range(len(t))]
    ax.plot(t, returned, color="gray", linestyle=":", label="回段合计 s")
    ax.set_title("唤醒、上线与回段")
    ax.set_xlabel("时段")
    ax.set_ylabel("列")
    ax.legend()
    ax.grid(alpha=0.3)

    ax = axes[1, 0]
    for did, vals in ts["b"].items():
        ax.plot(t, vals, marker="o", label=f"{did} 待班 b")
    for did, xs in ts["x"].items():
        tau = results["params_used"]["tau_steps"][did]
        preparing = (
            [sum(xs[max(0, i - tau + 1) : i + 1]) for i in range(len(t))]
            if tau
            else [0] * len(t)
        )
        ax.plot(t, preparing, linestyle="--", label=f"{did} 准备中")
    ax.set_title("待班与准备中的列车")
    ax.set_ylim(bottom=0)
    ax.set_xlabel("时段")
    ax.set_ylabel("列")
    ax.legend()
    ax.grid(alpha=0.3)

    ax = axes[1, 1]
    ax.step(t, ts["z"], where="mid", label="结构调整 z")
    ax.set_title("交路结构调整")
    ax.set_xlabel("时段")
    ax.set_ylabel("0/1")
    ax.set_ylim(-0.1, 1.1)
    ax.legend()
    ax.grid(alpha=0.3)

    fig.tight_layout()
    return _save(fig, out_dir, "timeseries", fmt, dpi)


def plot_cost_breakdown(
    results: dict[str, Any],
    out_dir: str | Path,
    fmt: str = "png",
    dpi: int = 150,
) -> str:
    _setup_font()
    terms = results["cost_terms"]
    labels = ["乘客等待", "拥挤缺口", "车公里", "待班成本"]
    values = [
        terms["weighted"]["wait"],
        terms["weighted"]["crowd1"] + terms["weighted"]["crowd2"],
        terms["weighted"]["km"],
        terms["weighted"]["hold"],
    ]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 4.5))
    ax1.bar(labels, values, color=["#4C72B0", "#DD8452", "#55A868", "#C44E52"])
    ax1.set_title("四项加权归一化成本")
    ax1.tick_params(axis="x", rotation=15)
    ax1.grid(axis="y", alpha=0.3)

    if sum(values) == 0:
        ax2.text(0.5, 0.5, "成本合计为 0", ha="center")
        fig.tight_layout()
        return _save(fig, out_dir, "cost_breakdown", fmt, dpi)
    ax2.pie(
        values,
        labels=labels,
        autopct="%1.1f%%",
        startangle=90,
        colors=["#4C72B0", "#DD8452", "#55A868", "#C44E52"],
    )
    ax2.set_title("成本结构")
    fig.tight_layout()
    return _save(fig, out_dir, "cost_breakdown", fmt, dpi)


def plot_sections(
    results: dict[str, Any],
    out_dir: str | Path,
    fmt: str = "png",
    dpi: int = 150,
) -> str:
    _setup_font()
    ts = results["timeseries"]
    t = ts["t"]
    fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    for m, vals in ts["F"].items():
        axes[0].plot(t, vals, marker=".", label=f"区段 {m}")
    axes[0].set_title("区段列车流 F[t,m]")
    axes[0].set_ylabel("列/h")
    axes[0].grid(alpha=0.3)

    for m, vals in ts["g1"].items():
        axes[1].plot(t, vals, marker=".", label=f"区段 {m}")
    axes[1].set_title("超定员缺口 g1[t,m]（g2 见结果表）")
    axes[1].set_xlabel("时段")
    axes[1].set_ylabel("人/h")
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    return _save(fig, out_dir, "sections", fmt, dpi)


def plot_all(
    results: dict[str, Any],
    out_dir: str | Path,
    fmt: str = "png",
    dpi: int = 150,
) -> list[str]:
    return [
        plot_timeseries(results, out_dir, fmt, dpi),
        plot_cost_breakdown(results, out_dir, fmt, dpi),
        plot_sections(results, out_dir, fmt, dpi),
    ]
