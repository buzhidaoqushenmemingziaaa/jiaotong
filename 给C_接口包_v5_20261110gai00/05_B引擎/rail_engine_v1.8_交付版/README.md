# 城轨列车上线数量与交路滚动决策引擎 v1.8

本版本在原 `rail_engine` 上完成模型修复、滚动闭环和可复现实验。默认数据取自返还包 v1.7 的合并配置。原始附件没有被修改。

建议先读 `修复说明与验收报告.md`，再运行示例。**本版本不能声称复现组长的黄金目标值**：交接包未给出 A 方实现、OD 服务组上车率和具体归一化基准。缺失项、采用的公开假设以及数值差异均在报告中列出。

## 快速运行

推荐右键打开 PowerShell 后执行 `powershell -File .\启动模型.ps1`。脚本自动定位项目，优先复用项目自身或上一级的可用虚拟环境；没有可用环境时才创建并安装依赖。晚高峰使用 `powershell -File .\启动模型.ps1 -Peak evening -Tau 1`。

本机开发时实际使用的环境是 `E:\chatgpt\rail_model_work\.venv`，位于项目上一级。此前对话给出的 `rail_engine_improved\.venv` 路径在未另行创建时不存在。直接使用 `启动模型.ps1` 可避免这类路径错误。

需要 Python 3.13。Windows PowerShell 在解压后的目录执行：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 run_case.py --config data/line14.json --peak morning --tau 1
```

也可执行 `运行示例.ps1`：创建本项目虚拟环境、安装依赖、运行早晚高峰和回归测试。首次安装需要联网。生成文件在 `results/`，各峰和运行模式使用不同文件名。

已附运行结果，不安装依赖也能直接查看 JSON、CSV 和 PNG。

## 服务接口

```python
from run_case import run_case, describe_config, describe_errors

result = run_case("data/line14.json", peak="morning")  # 完美预测、全时域
result = run_case(config_dict, peak="morning", mode="rolling",
                  forecast=forecast_dict, window=None, time_limit_s=180)
```

- `forecast=None` 按新接口契约使用真实需求，作为完美预测对照。
- `forecast.q` 为完整 `[T][M]` 预测断面客流，单位人/h；`forecast.qg` 为 `[T][G]` 服务组上车率。
- `forecast.at` 的键从 **0** 开始，表示当前决策时刻；每个值含完整全时域 `q/qg`。未更新的时刻沿用最近预测；历史决策不会改写。
- `mape/seed` 仅用于记录。只有这两个字段、没有数组时，引擎使用真值并在 `messages` 中明确提示；不会暗中注入随机误差。
- `window=None` 优化至高峰结束；`window=4` 等只看未来指定步数。短窗口存在末端效应，且可能无法提前足够时间唤醒车辆。
- `time_limit_s` 是**每个优化子问题**的求解限时，含该子问题的割平面迭代；滚动总时间及完美预测基准时间另外记录。CBC 退出宽限最多 5 秒。
- `progress_cb` 接收一个中文状态字符串；调用方自行处理 UI 线程安全。
- 非法配置抛 `ConfigError`，求解失败抛 `SolveError`，均含 `code/detail`。超时但有经过复核的可行整数解返回 `timeout`；无可行解时抛错，不返回补零的假结果。
- `status=optimal` 在滚动模式表示各次子问题都达到最优，不代表整个闭环方案是全时域最优。

详见 `模型实现口径.md`。

## 验证

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -X utf8 check_config.py line14.json toyline.json
.\.venv\Scripts\python.exe -X utf8 check_genericity.py
.\.venv\Scripts\python.exe -X utf8 verify_engine.py --engine . --config data/line14.json
.\.venv\Scripts\python.exe -X utf8 acceptance_check_v18.py results/validation/tau_3.json --config data/line14.json
```

`handover/` 中保留了组长的原始检查器，根目录同名检查器也保持原样。`acceptance_check_v18.py` 使用独立反算器 `audit_result.py`，补充了车队全状态守恒、C14、C15、成本复算和禁止同一步加车收车。原版 `acceptance_check.py` 对 **b0>0 且 τ>0** 的提前期检查存在误判，见报告；不要为了让这条错误断言通过而禁用初始待班车辆。

## 三组实验

```powershell
.\.venv\Scripts\python.exe -X utf8 experiments/exp1_lag.py
.\.venv\Scripts\python.exe -X utf8 experiments/exp2_umax.py
.\.venv\Scripts\python.exe -X utf8 experiments/exp3_mape.py
.\.venv\Scripts\python.exe -X utf8 experiments/exp3_mape.py --mode rolling
.\.venv\Scripts\python.exe -X utf8 run_rolling_demo.py
```

`exp1` 为 τ=0/1/2/3；`exp2` 对每个车场统一设置扫描的列/h 值，固定 τ=1；`exp3` 为 5/10/20/30% × 5 个种子，固定 τ=1。所有实验固定真值与归一化基准，逐点保存配置、预测与结果。图上展示真实客流结算成本，误差棒为种子间样本标准差。

实验预测生成器 `experiments/forecast_fixture.py` 是独立的合成测试夹具，固定一批随机数并随预测提前期缩短收敛，不属于 B 引擎的预测功能，也不是 D 方训练模型。

## 文件布局

- `engine/`：配置、拓扑、需求接口、模型、求解、结果结算、校验、绘图。
- `run_case.py`：C 方唯一服务入口；不依赖 UI。
- `data/`：返还包权威配置原样保留。
- `tests/`：针对回流、提前期、预测接口、滚动衔接、复现性和错误处理的回归测试。
- `results/validation/`：原版检查日志及增强审计。
- `results/experiments/morning/`：三组实验、逐点配置/结果/预测、图表。
- `results/rolling_demo/`：含真实预测更新的滚动示例。
- `源码修改.diff`：对照最初提交版本的源码变更。

## 使用范围

这是按 15 分钟粒度进行的研究模型，输出各交路车底数量、车场唤醒/上线/回段计划。它不包含列车级时刻表、股道进路、列车交路接续及安全联锁验证。配置中的需求、里程等仍含合成或占位数据；正式论文结论须补齐实测需求、服务组数据、归一化和成本标定。
