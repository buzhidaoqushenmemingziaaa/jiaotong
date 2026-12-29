"""实验专用合成预测，不属于 engine/；D 方可用真实预测文件替换。"""

from __future__ import annotations
import copy
import json
from pathlib import Path
import numpy as np
from engine.specs import CaseConfig
from engine.topology import build_topology
from engine.demand import prepare_inputs


def make_forecast(config, peak, mape, seed=0, rolling=False):
    cfg = CaseConfig.from_dict(config) if isinstance(config, dict) else config
    inputs = prepare_inputs(cfg, build_topology(cfg), peak, None, "single")
    q = np.asarray(inputs["true"])
    qg = np.asarray(inputs["true_groups"])
    h, m = q.shape
    rng = np.random.default_rng(seed)
    global_noise = np.clip(rng.normal(size=(h, 1)), -3.5, 3.5)
    noise = 0.7 * np.clip(rng.normal(size=(h, m)), -3.5, 3.5) + 0.6 * global_noise
    leads = np.arange(1, h + 1)[:, None] / h

    # Bounded multiplicative noise; bisection calibrates the t0=0 sample MAPE exactly.
    def error(scale):
        return np.clip(scale * noise * leads, -0.95, 2.0)

    mask = q > 0
    lo, hi = 0.0, 1.0
    if mask.any():
        while np.abs(error(hi)[mask]).mean() < mape:
            hi *= 2
        for _ in range(60):
            mid = (lo + hi) / 2
            if np.abs(error(mid)[mask]).mean() < mape:
                lo = mid
            else:
                hi = mid
    scale = (lo + hi) / 2 if mape else 0.0

    def at(origin):
        lead = np.maximum(0, np.arange(h) - origin + 1)[:, None] / h
        factor = 1 + np.clip(scale * noise * lead, -0.95, 2.0)
        groupfactor = 1 + np.clip(scale * 0.6 * global_noise * lead, -0.95, 2.0)
        return {"q": (q * factor).tolist(), "qg": (qg * groupfactor).tolist()}

    fc = {
        **at(0),
        "mape": mape,
        "seed": seed,
        "mode": "rolling" if rolling else "single",
    }
    if rolling:
        fc["at"] = {str(t): at(t) for t in range(h)}
    return fc
