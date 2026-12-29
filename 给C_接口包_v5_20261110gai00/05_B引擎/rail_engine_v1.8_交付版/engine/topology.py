# -*- coding: utf-8 -*-
"""拓扑派生：A[r][m]、共线段、区段能力、折返站集合。

对应文档：
  - 模型规范 §2.1/§2.6、C10
  - 参数清单 §2.3、接口契约 §5.2
"""

from __future__ import annotations

from dataclasses import dataclass

from .specs import CaseConfig


@dataclass
class Topology:
    A: dict[str, list[int]]
    shared_count: list[int]
    is_shared: list[bool]
    capacity_tph: list[float]
    turnback_set: set[int]


def build_topology(cfg: CaseConfig) -> Topology:
    n_sections = cfg.line.n_sections
    A: dict[str, list[int]] = {}
    for r in cfg.routings:
        A[r.id] = [
            1 if r.origin <= m < r.terminus else 0 for m in range(1, n_sections + 1)
        ]

    shared_count = [sum(A[r.id][m] for r in cfg.routings) for m in range(n_sections)]
    is_shared = [
        m + 1 in cfg.line.min_headway_s["shared_sections"] for m in range(n_sections)
    ]
    headway = cfg.line.min_headway_s
    capacity_tph = [
        3600.0 / (headway["shared"] if shared else headway["exclusive"])
        for shared in is_shared
    ]
    turnback_set = {t.station for t in cfg.turnbacks}
    return Topology(
        A=A,
        shared_count=shared_count,
        is_shared=is_shared,
        capacity_tph=capacity_tph,
        turnback_set=turnback_set,
    )
