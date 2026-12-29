# -*- coding: utf-8 -*-
"""后端服务层自测：起服务 → 逐个端点打一遍 → 打印判定表。

覆盖：
  ① health / cases / describe_config / describe_errors
  ② solve（异步）→ task 轮询 → result（检查契约字段）
  ③ compare（多方案）与 sweep（敏感性）
  ④ 错误路径（未知 param 400/E4001、未知任务 404/E4004）
用法: python api_selftest.py [--port 8021] [--case TOY6]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
PY = sys.executable
BASE = None
RESULTS = []


def http(method: str, path: str, body=None, timeout=30):
    url = BASE + path
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:                                 # noqa: BLE001
            return e.code, {"error": {"code": "?", "message": "non-json"}}


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"  {'✓' if ok else '✗'} {name}  {detail}")


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8021)
    ap.add_argument("--case", default="TOY6")
    ap.add_argument("--line14", default="SZ14")
    ap.add_argument("--keep", action="store_true", help="测完不关服务")
    a = ap.parse_args()
    BASE = f"http://127.0.0.1:{a.port}"

    print(f"[1/4] 启动服务 :{a.port}")
    log = open("_api_selftest_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen([PY, "-X", "utf8", str(Path(__file__).with_name("api_server.py")), "--port", str(a.port)],
                            stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                code, h = http("GET", "/api/health", timeout=2)
                if code == 200:
                    break
            except Exception:                             # noqa: BLE001
                time.sleep(0.5)
        else:
            raise SystemExit("服务没起来，看 _api_selftest_server.log")
        check("health", h.get("engine") == "available",
              f"engine={h.get('engine')} cases={h.get('cases')}")

        print("[2/4] 元数据端点")
        code, c = http("GET", "/api/cases")
        ids = [x["case_id"] for x in c.get("cases", [])]
        check("cases", code == 200 and len(ids) >= 2, f"{ids}")
        case = a.case if a.case in ids else ids[0]
        code, dc = http("GET", "/api/describe_config")
        nf = sum(len(g["fields"]) for g in dc.get("groups", []))
        check("describe_config", code == 200 and nf > 30, f"{len(dc.get('groups', []))} 组 / {nf} 字段")
        code, de = http("GET", "/api/describe_errors")
        check("describe_errors", code == 200 and len(de.get("errors", {})) >= 10,
              f"{len(de.get('errors', {}))} 个错误码")

        # This must run before solve: loading the settlement module there used to hide a cold-start bug.
        code, first = http("POST", "/api/compare", {"case": "TOY6", "time_limit_s": 5})
        code2, second = http("POST", "/api/compare", {"case": "TOY6", "time_limit_s": 5})
        check("冷启动首次 compare 基准有效", code == 200 and bool(first.get("refs_frozen")))
        check("连续 compare 同口径", code2 == 200 and first.get("refs_frozen") == second.get("refs_frozen")
              and all(abs(a["objective"]-b["objective"]) < 1e-8 for a,b in zip(first.get("rows",[]), second.get("rows",[]))))
        for endpoint, body in [("solve", {"case":"TOY6","cbd_scale":.3}),
                               ("sweep", {"case":"TOY6","param":"cbd_scale","values":[.3]}),
                               ("compare", {"case":"TOY6","eps":{"W":1}}),
                               ("sweep", {"case":"TOY6","param":"mape","values":[.2],"mode":"eps"}),
                               ("solve", {"case":"TOY6","forecast_error_mape":.6})]:
            c, error = http("POST", "/api/"+endpoint, body)
            check("拒绝未支持输入 "+endpoint+str(body), c==400 and error.get("error",{}).get("code")=="E4001")

        print(f"[3/4] 求解流程（{case} 早高峰）")
        t0 = time.time()
        code, s = http("POST", "/api/solve",
                       {"case": case, "peak": "morning", "time_limit_s": 60, "forecast_error_mape": .2})
        tid = s.get("task_id")
        check("solve 受理", code == 200 and tid, f"task={tid}")
        st = {}
        for _ in range(240):
            code, st = http("GET", f"/api/task/{tid}")
            if st.get("status") in ("done", "failed"):
                break
            time.sleep(0.5)
        dt = time.time() - t0
        check("task 完成", st.get("status") == "done",
              f"status={st.get('status')} progress={st.get('progress')} {dt:.1f}s "
              f"日志{len(st.get('logs') or [])}条")
        if st.get("status") == "done":
            code, r = http("GET", f"/api/result/{tid}")
            check("solve 返回实测 MAPE", isinstance((r.get("forecast") or {}).get("mape_realized_pct"), (int,float)))
            need = ["status", "case_id", "peak", "summary", "timeseries",
                    "cost_terms", "params_used", "solver", "validate", "messages"]
            miss = [k for k in need if k not in r]
            settled = bool(r.get("reference_settlement")) and \
                r["summary"].get("engine_objective") is not None
            check("result 契约字段", code == 200 and not miss,
                  f"缺 {miss}" if miss else
                  f"objective={r['summary']['objective']:.5f} 峰值在线={r['summary'].get('peak_online')}")
            check("统一结算生效", settled,
                  f"engine_objective={r['summary'].get('engine_objective')} "
                  f"→ objective={r['summary']['objective']:.5f}"
                  if settled else "reference_settlement 缺失，界面会显示引擎自报值（不可对外）")

        print("[4/4] 对比 / 敏感性 / 错误路径")
        code, cp = http("POST", "/api/compare", {"case": case, "time_limit_s": 60})
        rows = cp.get("rows", [])
        check("compare", code == 200 and rows and "relative_pct" in rows[0],
              f"{[(r.get('name'), round(r.get('objective') or 0, 5)) for r in rows]}")
        if len(rows) >= 2 and rows[0].get("objective"):
            a0 = rows[0]["objective"]
            a1 = rows[1]["objective"]
            expect = (a1 - a0) / a0 * 100
            got = rows[1].get("relative_pct")
            check("compare 百分比可由展示值复算",
                  got is not None and abs(got - expect) < 1e-6,
                  f"展示值复算 {expect:+.4f}% vs 接口 {got:+.4f}%")
        code, sw = http("POST", "/api/sweep",
                        {"case": case, "param": "mape", "values": [0.05, 0.2],
                         "time_limit_s": 60})
        pts = sw.get("points", [])
        check("sweep 返回实测 MAPE", bool(pts) and all(isinstance((p.get("forecast") or {}).get("mape_realized_pct"),(int,float)) for p in pts))
        check("sweep", code == 200 and len(pts) == 2,
              f"{[(p.get('x'), round(p.get('objective') or 0, 5)) for p in pts]}")
        code, e1 = http("POST", "/api/sweep", {"case": case, "param": "nope", "values": [1]})
        check("错误码 E4001", code == 400 and
              (e1.get("error") or {}).get("code") == "E4001", f"{code} {e1.get('error')}")

        print("[4b/4] ε 模式（v3.2 接通）")
        code, es = http("POST", "/api/solve",
                        {"case": case, "peak": "morning", "time_limit_s": 60,
                         "mode": "eps", "eps": {"cost_wait": 1e6},
                         "minimize": "cost_km"})
        check("eps 受理", code == 200 and es.get("mode") == "eps"
              and es.get("task_id"), f"{es}")
        if es.get("task_id"):
            est = {}
            for _ in range(240):
                _, est = http("GET", f"/api/task/{es['task_id']}")
                if est.get("status") in ("done", "failed"):
                    break
                time.sleep(0.5)
            check("eps 求解完成", est.get("status") == "done",
                  f"status={est.get('status')} {(est.get('error') or {}).get('code')}")
            if est.get("status") == "done":
                _, er = http("GET", f"/api/result/{es['task_id']}")
                chk = er.get("eps_check") or {}
                check("eps 认证字段", bool(chk.get("certified")) and
                      chk.get("exact_w") is not None,
                      f"certified={chk.get('certified')} exact_w={chk.get('exact_w')} "
                      f"cap={chk.get('cap_w')} rounds={chk.get('rounds')}")
                check("eps 上限成立",
                      chk.get("exact_w", 1e18) <= chk.get("cap_w", -1) + 1e-6,
                      f"{chk.get('exact_w')} ≤ {chk.get('cap_w')}")
                check("eps 结果可结算",
                      (er.get("summary") or {}).get("objective") is not None
                      and bool(er.get("reference_settlement")),
                      f"objective={(er.get('summary') or {}).get('objective')}")
        code, e3 = http("POST", "/api/solve",
                        {"case": case, "peak": "morning", "time_limit_s": 30,
                         "mode": "eps", "eps": {"cost_wait": 1.0}})
        st3 = {}
        if e3.get("task_id"):
            for _ in range(240):
                _, st3 = http("GET", f"/api/task/{e3['task_id']}")
                if st3.get("status") in ("done", "failed"):
                    break
                time.sleep(0.5)
        check("eps 上限不可行时如实失败", st3.get("status") == "failed",
              f"{(st3.get('error') or {}).get('code')} {(st3.get('error') or {}).get('message', '')[:40]}")

        code, e2 = http("GET", "/api/task/notexist")
        check("未知任务 404", code == 404, f"{e2.get('error')}")

        print("\n" + "=" * 66)
        bad = [n for n, ok, _ in RESULTS if not ok]
        print(f"  {len(RESULTS) - len(bad)}/{len(RESULTS)} 通过"
              + (f"　失败：{bad}" if bad else "　全部通过 ✓"))
        return 1 if bad else 0
    finally:
        if not a.keep:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:                             # noqa: BLE001
                proc.kill()
        log.close()


if __name__ == "__main__":
    sys.exit(main())