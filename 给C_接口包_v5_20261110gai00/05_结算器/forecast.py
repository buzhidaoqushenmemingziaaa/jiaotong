# -*- coding: utf-8 -*-
"""预测误差注入（半合成需求）。

课题标题里的「预测不确定性」就落在这一层：模型求解用的是**预测值** q̂，
而实际发生的是**真值** q。两者的差就是预测误差。

误差结构（三项相乘，全部可开关）：

    q̂(t,m) = q(t,m) · [ 1 + s(t) · ( w_sec·z_sec(t,m) + w_glob·z_glob(t) ) ]
    s(t)   = MAPE · ( lead(t) / T_total )^lead_power        ← 误差随预测提前期增长

    z_sec(t,m)  标准正态，逐步×区段 独立          —— 空间随机性
    z_glob(t)   标准正态，逐步 共用               —— 全局随机性（所有区段同向偏）
    lead(t)     预测提前期（步）；lead_power 控制增长快慢

**为什么误差要随提前期增长**：这正是滚动时域有价值的原因——
远期预测不准，所以不该一次性把 16 步都定死。

服务组候车需求只承担**全局分量** z_glob：
按区段聚合会抵消掉各自的随机项（大数定律），留下的是共同偏误。

用法：
    fc = Forecast(case, mape=0.20, seed=1)
    q_hat, qg_hat = fc.sample()          # 一套预测
    fc.realized_mape(q_hat)              # 校验实际误差是否接近设定值
"""

from __future__ import annotations

import math

import numpy as np


class Forecast:
    """预测误差生成器。

    Parameters
    ----------
    case : Case
        提供 q_hat（真值断面客流）与 T/M 维度。
    mape : float
        目标平均绝对百分比误差，如 0.20 表示 20%。
    seed : int
        随机种子（保证可复现）。
    lead_power : float
        误差随提前期增长的指数；0 = 不增长（各步同等不准），1 = 线性增长。
    w_sec, w_glob : float
        空间/全局分量的权重（不必和为 1，最终会按实际 MAPE 标定）。
    growth : bool
        False 时退化为「误差不随提前期增长」（对照组用）。
    """

    def __init__(self, case, mape=0.20, seed=0, lead_power=1.0,
                 w_sec=0.7, w_glob=0.6, growth=True, group_global_only=True,
                 clip_sigma=3.5, clip_lo=0.35, clip_hi=2.5):
        self.case = case
        self.mape = float(mape)
        self.seed = int(seed)
        self.lead_power = float(lead_power)
        self.w_sec = float(w_sec)
        self.w_glob = float(w_glob)
        self.growth = bool(growth)
        self.group_global_only = bool(group_global_only)
        # 截断：正态尾太厚，MAPE=20% 时会出现"预测值只剩真值 9%"的极端情形，
        # 不现实。按 σ 截断 + 上下限双重约束。
        self.clip_sigma = float(clip_sigma)
        self.clip_lo = float(clip_lo)
        self.clip_hi = float(clip_hi)
        self.T = case.T
        self.M = case.M

    # ------------------------------------------------------------------
    def _field(self):
        """生成乘性误差场。

        返回 (raw[T][M], s[T], gcal[T])：
            raw   总误差因子（已标定到目标 MAPE）
            s     逐步的误差尺度（体现提前期增长）
            gcal  标定后的**全局分量**（供服务组候车需求使用）
        """
        rng = np.random.default_rng(self.seed)
        z_sec = rng.standard_normal((self.T, self.M))
        z_glob = rng.standard_normal(self.T)
        lead = np.arange(1, self.T + 1, dtype=float) / self.T
        if not self.growth:
            lead = np.ones(self.T)
        s = self.mape * lead ** self.lead_power            # [T]

        sec = self.w_sec * z_sec
        glo = self.w_glob * z_glob                          # [T]

        # 标定：迭代调整尺度，使**截断之后**的平均绝对误差正好等于目标 MAPE。
        # （先标定再截断会让实测 MAPE 低于设定值。）
        for _ in range(8):
            zt = np.clip(sec + glo[:, None], -self.clip_sigma, self.clip_sigma)
            raw = 1.0 + s[:, None] * zt
            cur = float(np.abs(raw - 1.0).mean())
            if cur < 1e-12:
                break
            k = self.mape / cur
            if abs(k - 1.0) < 1e-4:
                break
            sec, glo = sec * k, glo * k
        zt = np.clip(sec + glo[:, None], -self.clip_sigma, self.clip_sigma)
        raw = np.clip(1.0 + s[:, None] * zt, 0.10, self.clip_hi)
        return raw, s, glo

    def sample(self, q_true=None):
        """生成一套预测（站在 t=0 看全程）。返回 (q_hat[T][M], qg_hat[T][ng])。"""
        return self.at(0, q_true)

    def at(self, t0, q_true=None):
        """**站在第 t0 步**看未来。

        ★ 滚动闭环的关键：同一批随机数，但提前期从 t0 重新起算，
          所以**同一个未来时刻的预测精度会随 t0 推进而提高**——
          这正是滚动时域有价值的原因。
        """
        c = self.case
        qt = q_true if q_true is not None else c.q_hat
        raw = self.factor(t0)
        q_hat = [[max(0.0, qt[t][m] * raw[t][m]) for m in range(self.M)]
                 for t in range(self.T)]
        gsets, gpax = self._groups()
        s = self._s_at(t0)
        qg_hat = []
        for t in range(self.T):
            if t < t0:
                qg_hat.append([gpax[t][g] for g in range(len(gsets))])
                continue
            if self.group_global_only:
                f = max(0.05, 1.0 + s[t] * self._glo[t])
            else:
                f = float(raw[t].mean())
            qg_hat.append([gpax[t][g] * f for g in range(len(gsets))])
        return q_hat, qg_hat

    def _s_at(self, t0):
        """站在 t0 看各步的误差尺度 s（提前期 = t − t0 + 1）。"""
        lead = np.array([max(1.0, t - t0 + 1) for t in range(self.T)]) / self.T
        if not self.growth:
            lead = np.ones(self.T)
        s = self.mape * lead ** self.lead_power
        if t0 > 0:
            s[:t0] = 0.0
        return s

    def factor(self, t0=0):
        """乘性误差因子 raw[T][M]（站在 t0 看）。"""
        self._ensure_draw()
        s = self._s_at(t0)
        zt = np.clip(self._sec + self._glo[:, None],
                     -self.clip_sigma, self.clip_sigma)
        return np.clip(1.0 + s[:, None] * zt, 0.10, self.clip_hi)

    def _ensure_draw(self):
        """随机数只抽一次并缓存——滚动过程中同一时刻的误差必须自洽。"""
        if getattr(self, "_drawn", False):
            return
        rng = np.random.default_rng(self.seed)
        z_sec = rng.standard_normal((self.T, self.M))
        z_glob = rng.standard_normal(self.T)
        sec, glo = self.w_sec * z_sec, self.w_glob * z_glob
        # 标定到 t0=0 的目标 MAPE；之后各 t0 沿用同一尺度（预测逐步变准）
        s0 = self._s_at(0)
        for _ in range(8):
            zt = np.clip(sec + glo[:, None], -self.clip_sigma, self.clip_sigma)
            cur = float(np.abs(s0[:, None] * zt).mean())
            if cur < 1e-12:
                break
            k = self.mape / cur
            if abs(k - 1.0) < 1e-4:
                break
            sec, glo = sec * k, glo * k
        self._sec, self._glo = sec, glo
        self._drawn = True

    def _groups(self):
        import od_demand
        keep = list(range(len(self.case.routes)))
        return od_demand.regroup(self.case.dem, self.case.topo, keep)

    # ------------------------------------------------------------------
    def realized_mape(self, q_hat, q_true=None):
        """实际达到的 MAPE（按 |q̂−q|/q 在全体 t,m 上平均）。"""
        c = self.case
        qt = q_true if q_true is not None else c.q_hat
        num = den = 0.0
        for t in range(self.T):
            for m in range(self.M):
                den += 1.0
                if qt[t][m] > 1e-9:
                    num += abs(q_hat[t][m] - qt[t][m]) / qt[t][m]
        return num / max(den, 1e-9)

    def describe(self):
        return (f"MAPE={self.mape:.0%} seed={self.seed} "
                f"lead_power={self.lead_power} growth={self.growth}")


# ----------------------------------------------------------------------
# 自检
# ----------------------------------------------------------------------


def _selftest():
    import io
    import json
    import sys
    sys.path.insert(0, ".")
    from run_v11 import Case

    cfg = json.load(io.open("handover/line14.json", encoding="utf-8"))
    case = Case(cfg, "morning")
    print(f"{'设定MAPE':>9} {'实测MAPE':>9} {'峰值比':>8} {'最小比':>8}")
    for mape in (0.05, 0.10, 0.20, 0.30):
        f = Forecast(case, mape=mape, seed=42)
        qh, qg = f.sample()
        act = f.realized_mape(qh)
        ratio = np.array(qh) / np.maximum(np.array(case.q_hat), 1e-9)
        print(f"{mape:>9.0%} {act:>9.1%} {ratio.max():>8.2f} {ratio.min():>8.2f}")
    print("\n提前期增长效应（MAPE=20%，看逐步平均绝对误差）：")
    f = Forecast(case, mape=0.20, seed=42)
    qh, _ = f.sample()
    a = np.array(case.q_hat)
    e = np.abs(np.array(qh) - a) / np.maximum(a, 1e-9)
    for t in range(0, case.T, 3):
        print(f"  步{t + 1:>2}  平均绝对误差 {e[t].mean():>6.1%}")


if __name__ == "__main__":
    _selftest()
