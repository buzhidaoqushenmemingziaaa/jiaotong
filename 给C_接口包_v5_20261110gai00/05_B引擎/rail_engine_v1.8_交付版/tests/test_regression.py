"""回归测试；独立守恒审计在 audit_result.py。"""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from run_case import run_case
from engine.specs import CaseConfig, ConfigError, SolveError
from engine.model_core import build_model, precompute, reference_costs
from engine.topology import build_topology
from engine.demand import prepare_inputs, load_demand
from engine.solve import solve_exact, feasible
from engine.evaluate import empty_plan, extract_step, append_step, evaluate
from engine.validate import validate_config
from audit_result import audit_result

ROOT = Path(__file__).resolve().parents[1]


def config(name="toyline"):
    c = json.loads((ROOT / "data" / f"{name}.json").read_text(encoding="utf-8"))
    c["output"] = {"write_json": False, "write_csv": False, "write_figures": False}
    return c


class Regression(unittest.TestCase):
    def test_single_physics_objective_and_reproducibility(self):
        c = config()
        r = run_case(c, time_limit_s=20)
        r2 = run_case(c, time_limit_s=20)
        self.assertEqual(r["status"], "optimal")
        self.assertEqual(r["summary"]["objective"], r2["summary"]["objective"])
        self.assertTrue(audit_result(c, r)["pass"], audit_result(c, r))
        self.assertEqual(len(r["validate"]["items"]), 8)
        self.assertEqual(c, config(), "不得修改调用方 config")

    def test_independent_audit_rejects_tampering(self):
        c = config()
        r = run_case(c, time_limit_s=20)
        wrong = copy.deepcopy(r)
        wrong["timeseries"]["b"]["D1"][2] += 1
        self.assertFalse(audit_result(c, wrong)["pass"])
        wrong = copy.deepcopy(r)
        wrong["summary"]["objective"] += 0.01
        self.assertFalse(audit_result(c, wrong)["pass"])
        wrong = copy.deepcopy(r)
        wrong["cost_terms"]["crowd1_raw"] += 1
        self.assertFalse(audit_result(c, wrong)["pass"])

    def test_timing_returns_reprep_and_initial_standby(self):
        c = config()
        c["scenario"]["initial"]["morning"]["standby_per_depot"]["D1"] = 2
        c["depots"][0]["tau_steps"] = 2
        c["scenario"]["reprep_steps"] = 1
        cfg = CaseConfig.from_dict(c)
        topo = build_topology(cfg)
        const = precompute(cfg, topo)
        inp = prepare_inputs(cfg, topo, "morning", None, "single")
        refs = reference_costs(cfg, const, inp)
        req = {
            "peak": "morning",
            "demand": inp["true"],
            "group_demand": inp["true_groups"],
            "groups": inp["groups"],
            "refs": refs,
        }
        p, v = build_model(cfg, topo, const, req)
        # Force a return, then a reuse after exactly 1+reprep steps without a new wakeup.
        p += v["u"][1]["D1"] == 2
        p += v["s"][2]["D1"] == 1
        p += v["b"][3]["D1"] == 0
        p += v["u"][4]["D1"] == 1
        p += v["x"][2]["D1"] == 0
        result = solve_exact(p, v, 20)
        self.assertTrue(result.feasible)
        plan = empty_plan(cfg)
        for t in range(1, cfg.scenario.horizon_steps + 1):
            append_step(plan, extract_step(v, t, cfg))
        r = evaluate(
            plan,
            cfg,
            topo,
            const,
            inp,
            inp["true"],
            inp["true_groups"],
            refs,
            [result],
            validate_config(cfg),
            [],
            "morning",
            "single",
            None,
        )
        self.assertTrue(audit_result(c, r)["pass"], audit_result(c, r))
        self.assertEqual(
            r["timeseries"]["u"]["D1"][0], 2, "初始已待班车辆无需再次等 tau"
        )
        self.assertEqual(r["timeseries"]["x"]["D1"][1], 0)
        self.assertEqual(r["timeseries"]["s"]["D1"][1], 1)
        self.assertEqual(r["timeseries"]["u"]["D1"][3], 1)
        self.assertGreaterEqual(r["timeseries"]["b"]["D1"][3], 0)

    def test_rolling_external_forecasts_carry_state_and_history(self):
        c = config()
        c["depots"][0]["tau_steps"] = 1
        c["scenario"]["reprep_steps"] = 1
        cfg = CaseConfig.from_dict(c)
        topo = build_topology(cfg)
        inp = prepare_inputs(cfg, topo, "morning", None, "single")
        at = {}
        for t in range(c["scenario"]["horizon_steps"]):
            at[str(t)] = {
                "q": [
                    [
                        v * (1 + 0.3 * (j - t + 1) / len(inp["true"])) if j >= t else v
                        for v in row
                    ]
                    for j, row in enumerate(inp["true"])
                ]
            }
        f = {"q": at["0"]["q"], "at": at, "mape": 0.3, "seed": 7}
        r = run_case(c, mode="rolling", window=4, forecast=f, time_limit_s=20)
        self.assertEqual(
            len(r["solver"]["subproblems"]), c["scenario"]["horizon_steps"]
        )
        self.assertTrue(audit_result(c, r)["pass"], audit_result(c, r))
        self.assertAlmostEqual(r["timeseries"]["q_hat"]["1"][2], at["2"]["q"][2][0])
        self.assertIsNotNone(r["summary"]["regret"])
        self.assertGreaterEqual(r["summary"]["regret"], -1e-6)

    def test_full_window_perfect_rolling_equals_single(self):
        c = config()
        c["depots"][0]["tau_steps"] = 1
        single = run_case(c, time_limit_s=20)
        rolling = run_case(c, mode="rolling", time_limit_s=20)
        self.assertAlmostEqual(
            single["summary"]["objective"], rolling["summary"]["objective"], places=6
        )
        self.assertTrue(audit_result(c, rolling)["pass"], audit_result(c, rolling))

    def test_invalid_input_contract(self):
        changes = [
            ("hold_cost", None),
            ("hold_cost", 0),
            ("fleet_step", 0),
            ("fleet_step", 1.5),
            ("horizon_steps", 0),
            ("reprep_steps", -1),
        ]
        for k, v in changes:
            with self.subTest(k=k, v=v):
                c = config()
                c["scenario"][k] = v
                with self.assertRaises(ConfigError):
                    run_case(c)
        c = config()
        c["line"]["capacity_pax"] = float("nan")
        with self.assertRaises(ConfigError):
            run_case(c)
        with self.assertRaises(ConfigError):
            run_case({"meta": {}})
        with self.assertRaises(ConfigError):
            run_case(config(), forecast={"q": [[1]]})
        with self.assertRaises(ConfigError):
            run_case(config(), mode="invalid")
        with self.assertRaises(ConfigError):
            run_case(config(), window=0)
        with self.assertRaises(ConfigError):
            run_case(config(), time_limit_s=0)

    def test_csv_strict_indices_and_values(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "q.csv"
            for text in [
                "t,sec1\n1.5,4\n",
                "t,sec1\n1,NaN\n",
                "t,sec1\n1,-1\n",
                "t,sec1\n2,4\n",
                "t,sec1\n1,4,5\n",
            ]:
                p.write_text(text, encoding="utf-8")
                with self.assertRaises(ConfigError):
                    load_demand(p)
            p.write_text("t,sec1\n1,4\n2,5\n", encoding="utf-8-sig")
            self.assertEqual(load_demand(p)["section_flow_pax_per_h"], [[4.0], [5.0]])

    def test_explicit_shared_sections_and_roundtrip(self):
        c = config("line14")
        c["_my_note"] = "keep"
        c["meta"]["extra"] = "keep"
        cfg = CaseConfig.from_dict(c)
        topo = build_topology(cfg)
        self.assertAlmostEqual(topo.capacity_tph[6], 3600 / 195)
        self.assertEqual(cfg.to_dict()["_my_note"], "keep")
        self.assertEqual(cfg.to_dict()["meta"]["extra"], "keep")
        changed = cfg.with_overrides(**{"scenario.reprep_steps": 2})
        self.assertEqual(changed.scenario.reprep_steps, 2)
        self.assertEqual(cfg.scenario.reprep_steps, 0)

    def test_group_forecast_and_true_cost_are_distinct(self):
        c = config()
        cfg = CaseConfig.from_dict(c)
        topo = build_topology(cfg)
        inp = prepare_inputs(cfg, topo, "morning", None, "single")
        c["demand"]["service_groups"] = inp["groups"]
        c["demand"]["group_flow_pax_per_h"] = {"morning": inp["true_groups"]}
        fc = {
            "q": [[v * 0.6 for v in row] for row in inp["true"]],
            "qg": [[v * 0.6 for v in row] for row in inp["true_groups"]],
        }
        r = run_case(c, forecast=fc, time_limit_s=20)
        self.assertNotEqual(
            r["summary"]["forecast_objective"], r["summary"]["actual_objective"]
        )
        self.assertEqual(r["params_used"]["group_source"], "provided")
        self.assertTrue(audit_result(c, r)["pass"], audit_result(c, r))

    def test_zero_demand_and_short_limit_do_not_fabricate_results(self):
        c = config()
        c["demand"]["section_flow_peak_pax_per_h"]["morning"] = [0] * 5
        r = run_case(c, time_limit_s=20)
        self.assertTrue(audit_result(c, r)["pass"], audit_result(c, r))
        try:
            r = run_case(config("line14"), time_limit_s=0.001)
        except SolveError as exc:
            self.assertEqual(exc.code, "E3003")
        else:
            self.assertEqual(r["status"], "timeout")
            self.assertTrue(audit_result(config("line14"), r)["pass"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
