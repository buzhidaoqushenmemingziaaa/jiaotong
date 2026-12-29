import json
from pathlib import Path
from audit_result import audit_result

root = Path(__file__).resolve().parent
records = []
for p in sorted((root / "results").rglob("*_result.json")):
    stem = p.name.removesuffix("_result.json")
    cfgp = p.with_name(stem + "_config.json")
    if cfgp.exists():
        c = json.loads(cfgp.read_text(encoding="utf-8"))
        r = json.loads(p.read_text(encoding="utf-8"))
        audit = audit_result(c, r)
        records.append({"file": str(p), "status": r["status"], **audit})
for cpath, rpath in [
    ("data/line14.json", "results/SZ14/SZ14_evening_single_results.json"),
    ("data/line14.json", "results/SZ14/SZ14_morning_single_results.json"),
    ("data/toyline.json", "results/TOY6/TOY6_morning_single_results.json"),
    ("data/line14.json", "results/SZ14/SZ14_morning_rolling_results.json"),
    ("results/rolling_demo/config.json", "results/rolling_demo/SZ14_morning_rolling_results.json"),
    *[("data/line14.json", f"results/validation/tau_{t}.json") for t in range(4)],
]:
    if (root / rpath).exists():
        c = json.loads((root / cpath).read_text(encoding="utf-8"))
        r = json.loads((root / rpath).read_text(encoding="utf-8"))
        records.append({"file": rpath, "status": r["status"], **audit_result(c, r)})
for record in records:
    path = Path(record["file"])
    if path.is_absolute():
        record["file"] = path.relative_to(root).as_posix()
(root / "results/validation/independent_audit.json").write_text(
    json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
)
print("审计", len(records), "份，失败", sum(not r["pass"] for r in records))
for r in records:
    if not r["pass"]:
        print(r)
raise SystemExit(0 if records and all(r["pass"] for r in records) else 1)
