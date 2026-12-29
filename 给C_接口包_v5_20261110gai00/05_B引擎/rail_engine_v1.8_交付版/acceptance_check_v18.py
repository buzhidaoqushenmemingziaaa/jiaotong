"""增强验收器：不修改 handover/ 的原始脚本。"""

import argparse
import json
from pathlib import Path
from audit_result import audit_result

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="独立反算全部库存、C14/C15及求解目标")
    ap.add_argument("results")
    ap.add_argument("--config", required=True)
    a = ap.parse_args()
    try:
        config = json.loads(Path(a.config).read_text(encoding="utf-8-sig"))
        result = json.loads(Path(a.results).read_text(encoding="utf-8-sig"))
        audit = audit_result(config, result)
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        audit = {"pass": False, "failures": [f"结果或配置结构无效：{exc}"]}
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    raise SystemExit(0 if audit["pass"] else 1)
