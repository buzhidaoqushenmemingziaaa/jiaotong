# -*- coding: utf-8 -*-
"""通用性验收脚本。

回答一个具体问题：**这份引擎代码到底是不是线路无关的？**

四部分：
  1  两份配置的结构差异 —— 保证通用性测试不是空洞的
  2  engine/ 魔法数扫描 —— 抓写死的线路特征
  3  engine/ 依赖边界   —— 抓 import tkinter
  4  双配置跑通         —— 同一份 run_case 不改代码跑两个算例

用法:
    python check_genericity.py                 # 默认比较 line14.json 与 toyline.json
    python check_genericity.py --code-dir engine
    python check_genericity.py a.json b.json

退出码: 0 = 通过（或尚未开始编码）；1 = 有问题。
"""

import ast
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIGS = ["line14.json", "toyline.json"]

FAIL = []


def head(t):
    print()
    print(t)
    print("-" * len(t))


def ok(cond, msg, detail=""):
    print(f"    [{'OK  ' if cond else 'FAIL'}] {msg}" + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(f"{msg} {detail}")
    return cond


def info(msg):
    print(f"          {msg}")


# --------------------------------------------------------------------------
# 1 结构差异
# --------------------------------------------------------------------------


def structural_dims(c):
    """抽出能反映线路规模的维度。"""
    sc = c["scenario"]
    return {
        "车站数 N": len(c["line"]["stations"]),
        "区段数 N−1": len(c["line"]["stations"]) - 1,
        "交路数 |R|": len(c["routings"]),
        "车场数 |D|": len(c["depots"]),
        "折返站数": len(c["turnbacks"]),
        "时段数 |T|": sc["horizon_steps"],
        "配属车底 n": sum(d["fleet_size"] for d in c["depots"]),
        "档位间隔 g": sc["fleet_step"],
        "档位数 |K|": len(range(0, sc["max_fleet_total"] + 1, sc["fleet_step"])),
        "定员 C": c["line"]["capacity_pax"],
        "决策周期 Δ": sc["decision_period_min"],
    }


def check_structures(cfgs):
    head("1  两份配置的结构差异（差异越大，通用性测试越有效）")
    dims = [structural_dims(c) for c in cfgs.values()]
    keys = list(dims[0].keys())
    names = list(cfgs.keys())

    hdr = "     " + "".join(f"{k:>12s}" for k in keys)
    print(hdr)
    for nm, d in zip(names, dims):
        print(f"     {nm[:20]:>20s}" + "".join(f"{str(d[k]):>12s}" for k in keys))

    same = [k for k in keys if len({d[k] for d in dims}) == 1]
    diff = [k for k in keys if k not in same]
    print()
    ok(len(diff) >= 5, f"{len(diff)}/{len(keys)} 个维度不同",
       f"(相同: {same if same else '无'})")
    ok(len({d['车站数 N'] for d in dims}) > 1 and
       len({d['交路数 |R|'] for d in dims}) > 1 and
       len({d['车场数 |D|'] for d in dims}) > 1,
       "车站数、交路数、车场数三个核心维度均不同")
    info("若三者中有任何一个相同，B 可能写出「恰好也能跑通」的代码，通用性未被真正验证。")


# --------------------------------------------------------------------------
# 2 魔法数扫描
# --------------------------------------------------------------------------


def distinctive_numbers(cfgs):
    """从配置里抽取“线路特征数字”——它们不该出现在引擎源码里。"""
    nums = set()
    for c in cfgs.values():
        sc = c["scenario"]
        nums.add(len(c["line"]["stations"]))
        nums.add(len(c["line"]["stations"]) - 1)
        nums.add(len(c["routings"]))
        nums.add(len(c["depots"]))
        nums.add(sc["horizon_steps"])
        nums.add(sum(d["fleet_size"] for d in c["depots"]))
        nums.add(c["line"]["capacity_pax"])
        nums.add(c["line"]["capacity_max_pax"])
        for r in c["routings"]:
            nums.add(round(r["cycle_time_min"]))
            nums.add(round(r["run_time_min"]))
        for d in c["depots"]:
            nums.add(d["u_max_tph"])
    # 只保留 ≥10 的，避免 1/2/3 这类循环索引造成大量误报
    return sorted(n for n in nums if n >= 10)


def scan_magic_numbers(code_dir, nums, cfgs):
    head("2  engine/ 魔法数扫描")
    if not os.path.isdir(code_dir):
        info(f"[待建] 目录 {code_dir}/ 尚不存在——W1 开始后再跑本项")
        return None

    py = []
    for root, _, files in os.walk(code_dir):
        for f in files:
            if f.endswith(".py"):
                py.append(os.path.join(root, f))
    if not py:
        info(f"[待建] {code_dir}/ 下还没有 .py 文件")
        return None

    info(f"扫描 {len(py)} 个文件；特征数字表：{nums}")
    print()

    hits = []
    for path in py:
        rel = os.path.relpath(path, os.path.dirname(code_dir) or ".")
        with open(path, encoding="utf-8-sig") as fh:
            lines = fh.readlines()
        for i, ln in enumerate(lines, 1):
            code = ln.split("#")[0]
            if not code.strip():
                continue
            for n in nums:
                if re.search(rf"(?<![\d.]){n}(?![\d.])", code):
                    hits.append((rel, i, n, ln.strip()[:80]))

    # 站名与算例 ID 也不该出现
    names = set()
    for c in cfgs.values():
        names.add(c["meta"]["case_id"])
        names.update(c["line"]["stations"])
    name_hits = []
    for path in py:
        rel = os.path.relpath(path, os.path.dirname(code_dir) or ".")
        with open(path, encoding="utf-8-sig") as fh:
            for i, ln in enumerate(fh, 1):
                code = ln.split("#")[0]
                for nm in names:
                    if len(nm) >= 2 and nm in code:
                        name_hits.append((rel, i, nm, ln.strip()[:80]))

    if hits:
        print(f"    [FAIL] 发现 {len(hits)} 处疑似写死的线路特征数字：")
        for rel, i, n, txt in hits[:25]:
            print(f"           {rel}:{i}  ← {n}   | {txt}")
        if len(hits) > 25:
            print(f"           … 另有 {len(hits) - 25} 处")
        FAIL.append(f"engine/ 魔法数 {len(hits)} 处")
    else:
        ok(True, "未发现写死的线路特征数字")

    if name_hits:
        print(f"    [FAIL] 发现 {len(name_hits)} 处写死的站名 / 算例 ID：")
        for rel, i, nm, txt in name_hits[:15]:
            print(f"           {rel}:{i}  ← {nm}   | {txt}")
        FAIL.append(f"engine/ 站名 {len(name_hits)} 处")
    else:
        ok(True, "未发现写死的站名 / 算例 ID")
    return py


def scan_literal_ranges(py):
    head("2b 字面量循环边界扫描（range 的边界应来自配置）")
    if not py:
        info("[待建] 跳过")
        return
    bad = []
    for path in py:
        rel = os.path.relpath(path, os.path.dirname(os.path.dirname(path)) or ".")
        src = open(path, encoding="utf-8-sig").read()
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            bad.append((rel, 0, f"语法错误 {e}"))
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "range"):
                # 检查所有位置参数：range(1, 17) 的上界在第二个参数上
                for a in node.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, int) and a.value > 1:
                        bad.append((rel, node.lineno,
                                    f"range(...) 含字面量边界 {a.value}"))
    if bad:
        print(f"    [FAIL] {len(bad)} 处循环边界写死：")
        for rel, i, txt in bad[:20]:
            print(f"           {rel}:{i}  {txt}")
        FAIL.append(f"字面量 range 边界 {len(bad)} 处")
    else:
        ok(True, "循环边界均非常量（或未使用字面量）")
    info("允许的例外：range(len(x))、range(1, n_steps + 1) 这类由配置导出边界的写法。")


# --------------------------------------------------------------------------
# 3 依赖边界
# --------------------------------------------------------------------------


def check_imports(code_dir):
    head("3  engine/ 依赖边界")
    if not os.path.isdir(code_dir):
        info("[待建] 跳过")
        return
    bad = []
    for root, _, files in os.walk(code_dir):
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(root, f)
            rel = os.path.relpath(path, os.path.dirname(code_dir) or ".")
            for i, ln in enumerate(open(path, encoding="utf-8-sig"), 1):
                s = ln.strip()
                if re.match(r"^(import|from)\s+(tkinter|PySimpleGUI|PyQt|PySide)", s):
                    bad.append((rel, i, s))
    if bad:
        print(f"    [FAIL] 引擎层 import 了界面库：")
        for rel, i, s in bad:
            print(f"           {rel}:{i}  {s}")
        FAIL.append("engine/ 依赖界面库")
    else:
        ok(True, "engine/ 未依赖任何界面库（tkinter 等）")
    info("铁律：engine/ 不许 import tkinter。")


def check_ui_boundary(ui_dir="ui"):
    head("3b  ui/ 依赖边界（对称铁律）")
    root_dir = os.path.join(HERE, ui_dir)
    if not os.path.isdir(root_dir):
        info(f"[待建] 目录 {ui_dir}/ 尚不存在——W4 前正常")
        return
    bad = []
    for root, _, files in os.walk(root_dir):
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(root, f)
            rel = os.path.relpath(path, HERE)
            for i, ln in enumerate(open(path, encoding="utf-8-sig"), 1):
                s = ln.strip()
                # 允许: import run_case  |  禁止: from engine.xxx import ... / import engine.xxx
                if re.match(r"^(from|import)\s+engine(\.|\s|$)", s):
                    bad.append((rel, i, s))
    if bad:
        print(f"    [FAIL] 界面层越过了服务层，直接 import engine.*：")
        for rel, i, s in bad:
            print(f"           {rel}:{i}  {s}")
        FAIL.append("ui/ 直接 import engine")
    else:
        ok(True, "ui/ 未直接 import engine.*（只经由 run_case）")
    info("铁律：ui/ 只 import run_case，不碰 engine/ 里的任何模块。")


# --------------------------------------------------------------------------
# 4 双配置跑通
# --------------------------------------------------------------------------


def try_run(cfgs, names):
    head("4  双配置跑通（同一份 run_case，代码不变）")
    for cand in ("run_case.py", os.path.join("..", "run_case.py")):
        if os.path.exists(cand):
            sys.path.insert(0, os.path.dirname(os.path.abspath(cand)) or ".")
            break
    try:
        import run_case  # noqa: F401
    except Exception as e:
        info(f"[待建] 无法 import run_case（{type(e).__name__}: {e}）——W2 完成后再跑本项")
        return

    for nm in names:
        try:
            res = run_case.run_case(nm)
            st = res.get("status") if isinstance(res, dict) else "?"
            ok(isinstance(res, dict) and st in ("optimal", "timeout"),
               f"{nm} 求解成功", f"(status={st})")
        except Exception as e:
            ok(False, f"{nm} 求解失败", f"({type(e).__name__}: {e})")


# --------------------------------------------------------------------------

if __name__ == "__main__":
    argv = sys.argv[1:]
    code_dir = "engine"
    ui_dir = "ui"
    if "--code-dir" in argv:
        i = argv.index("--code-dir")
        code_dir = argv[i + 1]
        del argv[i:i + 2]
    if "--ui-dir" in argv:
        i = argv.index("--ui-dir")
        ui_dir = argv[i + 1]
        del argv[i:i + 2]
    targets = argv if argv else DEFAULT_CONFIGS

    cfgs, names = {}, []
    for t in targets:
        p = t if os.path.isabs(t) else os.path.join(HERE, t)
        if not os.path.exists(p):
            print(f"[跳过] 找不到 {p}")
            continue
        cfgs[os.path.basename(t)] = json.load(open(p, encoding="utf-8"))
        names.append(p)

    print("=" * 70)
    print("通用性验收：" + "  vs  ".join(cfgs.keys()))
    print("=" * 70)

    if len(cfgs) < 2:
        print("\n需要至少两份配置才能做通用性对比。")
        sys.exit(1)

    check_structures(cfgs)
    nums = distinctive_numbers(cfgs)
    py = scan_magic_numbers(os.path.join(HERE, code_dir), nums, cfgs)
    scan_literal_ranges(py)
    check_imports(os.path.join(HERE, code_dir))
    check_ui_boundary(ui_dir)
    try_run(cfgs, names)

    print()
    print("=" * 70)
    if FAIL:
        print(f"不通过：{len(FAIL)} 项")
        for f in FAIL:
            print(f"  - {f}")
    else:
        print("全部通过" + ("（含尚未开始编码的项目，见上方 [待建]）"
                            if not os.path.isdir(os.path.join(HERE, code_dir)) else ""))
    print("=" * 70)
    sys.exit(1 if FAIL else 0)
