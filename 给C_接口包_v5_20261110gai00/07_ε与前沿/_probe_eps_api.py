# -*- coding: utf-8 -*-
"""验证 ε 模式接通：正常认证、上限不可行、参数校验。"""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
PORT = 8051
BASE = f"http://127.0.0.1:{PORT}"


def http(method, path, body=None, timeout=600):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def wait(tid, limit=600):
    t0 = time.time()
    while time.time() - t0 < limit:
        _, st = http("GET", f"/api/task/{tid}")
        if st["status"] in ("done", "failed"):
            return st
        time.sleep(0.5)
    return {"status": "timeout"}


def main():
    log = open("_probe_eps_api.log", "w", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-X", "utf8", "api_server.py",
                          "--port", str(PORT)], stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                if http("GET", "/api/health", timeout=2)[0] == 200:
                    break
            except Exception:                             # noqa: BLE001
                time.sleep(0.5)

        print("① TOY6 · eps={cost_wait: 1e6} · minimize=cost_km（应认证通过）")
        code, s = http("POST", "/api/solve",
                       {"case": "TOY6", "peak": "morning", "time_limit_s": 60,
                        "mode": "eps", "eps": {"cost_wait": 1e6},
                        "minimize": "cost_km"})
        print("   受理:", code, s.get("mode"), s.get("task_id"))
        st = wait(s["task_id"])
        print("   任务:", st["status"], (st.get("error") or {}).get("code"))
        if st["status"] == "done":
            _, r = http("GET", f"/api/result/{s['task_id']}")
            chk = r.get("eps_check") or {}
            print(f"   status={r['status']} certified={chk.get('certified')} "
                  f"rounds={chk.get('rounds')} exact_w={chk.get('exact_w')}")
            print(f"   summary.objective={r['summary']['objective']:.5f} "
                  f"峰值={r['summary'].get('peak_online')}")
            print(f"   消息: {[m[:38] for m in (r.get('messages') or [])]}")

        print("\n② TOY6 · eps={cost_wait: 1.0}（应不可行 → failed/E3001）")
        code, s2 = http("POST", "/api/solve",
                        {"case": "TOY6", "peak": "morning", "time_limit_s": 60,
                         "mode": "eps", "eps": {"cost_wait": 1.0}})
        st2 = wait(s2["task_id"], 300)
        print("   任务:", st2["status"], st2.get("error"))

        print("\n③ 参数校验")
        for name, body in (
            ("未知 eps 键", {"case": "TOY6", "mode": "eps", "eps": {"foo": 1}}),
            ("mode 非法", {"case": "TOY6", "mode": "bogus"}),
            ("eps 但无 mode", {"case": "TOY6", "eps": {"cost_wait": 1}}),
            ("minimize 非法", {"case": "TOY6", "mode": "eps",
                              "eps": {"cost_wait": 1e9}, "minimize": "nope"}),
            ("compare 传 eps", {"case": "TOY6", "eps": {"cost_wait": 1}}),
        ):
            c, e = http("POST", "/api/solve" if "compare" not in name else "/api/compare", body)
            print(f"   {name}: HTTP {c} → {(e.get('error') or {}).get('code')}")
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except Exception:                                 # noqa: BLE001
            p.kill()
        log.close()


if __name__ == "__main__":
    main()