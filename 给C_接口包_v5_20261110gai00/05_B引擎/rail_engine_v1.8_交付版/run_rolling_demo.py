import json
from pathlib import Path
from run_case import run_case
from experiments.forecast_fixture import make_forecast

p = Path("results/rolling_demo")
p.mkdir(parents=True, exist_ok=True)
c = json.loads(Path("data/line14.json").read_text(encoding="utf-8"))
for d in c["depots"]:
    d["tau_steps"] = 1
    d["tau_min"] = None
c["output"]["dir"] = str(p)
f = make_forecast(c, "morning", 0.2, 0, rolling=True)
(p / "config.json").write_text(
    json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8"
)
(p / "forecast.json").write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
r = run_case(
    c,
    peak="morning",
    forecast=f,
    mode="rolling",
    time_limit_s=45,
    progress_cb=lambda msg: print(msg, flush=True),
)
print(json.dumps(r["summary"], ensure_ascii=False), flush=True)
