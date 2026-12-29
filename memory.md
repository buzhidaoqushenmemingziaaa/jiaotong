# 项目记忆 / 交接文档（C 角色 · 前端开发）

> 作用：给后续会话或接手的人恢复上下文。**看这一份就能开工，也能随时交接。**
> 更新日期：2026-12-29
> **维护规则**：每推进一段工作，更新 §3 当前状态、§6 等 B 回复、§8 待办，并在 §11 加一条更新记录。改本文件前先重新读一遍，避免多方同时编辑互相覆盖。
> **依据优先级**：`给C_接口包_v5_20261110gai00/` 里 `04_后端服务/api_server.py` 的实际行为和 `10_前端示例/*.json` > `11_页面取数表.md` > 其它文档。根目录的 v2 旧文档和 Mock 只作历史参考。本文件 v2 时代的旧版在 git 历史里：`git show 88d1f8d:memory.md`。

## 1 项目与分工

- **项目**：城轨列车上线数量与交路滚动决策系统（竞赛项目）。输入一条线路和高峰时段，输出各时段各交路开多少列车，并做可视化、方案对比和敏感性分析。
- **分工**（据系统设计稿）：A 建模与参考结算器；B 引擎 `run_case.py`、`engine/` 和 HTTP 后端；**C（本角色）前端 `ui/`**；D 数据与预测；E 写作。
- **C 的边界**：不建模型，不写校验逻辑，不手抄字段，不自编业务文案。界面只按接口返回渲染。
- **沟通路径**：B 的交付包由负责人转交；C 的问题清单直接和B交流。

## 2 目录地图

| 路径                                                                                     | 作用                                                                            |
| -------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| `给C_接口包_v5_20261110gai00/`                                                             | **唯一依据**。B 的真实后端、引擎、4 个算例、示例和文档。内容为 gai05（已按 `SHA256清单gai05.json` 核对 136/136） |
| `…/04_后端服务/api_server.py`                                                              | 真实后端。Python 标准库 HTTP 服务，默认端口 8017                                             |
| `…/04_后端服务/api_selftest.py`                                                            | 接口自测 28 项                                                                     |
| `…/05_B引擎/rail_engine_v1.8_交付版/`                                                       | B 引擎：`run_case.py`、`engine/`、`requirements.txt`                               |
| `…/05_结算器/`                                                                            | A 的参考结算和 ε 求解（`run_v11.py`）                                                   |
| `…/06_配套文件/*.json`                                                                     | 4 个算例的完整配置（线路、交路、车场、需求）                                                       |
| `…/10_前端示例/`                                                                           | 真实响应示例。`状态展示示例gai01.json` 是构造的测试数据，不是求解结果                                     |
| `…/11_页面取数表.md`                                                                        | 页面取数与状态规则，末尾「v5 增补」最新                                                         |
| `…/12_验收记录/`                                                                           | B 的验收与自测记录                                                                    |
| `ui/`                                                                                  | C 的前端。Vue3 + Vite + Element Plus + ECharts + Pinia                            |
| `给B_前端对接问题清单_20261229.md`                                                              | 给 B 的 9 个问题 + 4 条待确认                                                          |
| `00_先读C.md`、`修订说明_v2.md`、`C核对反馈_处理报告.md`、`01_数据契约/`、`02_设计文档/`、`04_Mock后端/`、`05_配套文件/` | v2 时代（2026-10）的旧文件，**不再作为依据**。跑通真实后端后再删                                       |
| `03_可视化算法/viz_rail.py`                                                                 | 运行图还原算法参考，和 v5 包里那份完全相同                                                       |
| `C工期估算.md`                                                                             | 2026-10 的工期估算，按 Mock 时代估的，只能参考                                                |

## 3 当前状态（每次更新）

**一句话**（2026-12-29）：真实后端已到货且完整。前端仍是 10 月按 v2 Mock 写的版本，**尚未开始适配**。方向和问题清单已定，下一步是搭环境、重写接口层。

**git**：工作分支 `dev-v5`，从 main 的 `88d1f8d` 拉出。基线提交已纳入 v5 包、B 清单和本文件。main 仍停在 v2 版前端，适配做完再推进。有远程 origin（GitHub），基线提交没有推送。

**环境**（2026-12-29 实测）：

- 默认 `python` 是 3.14。引擎要求 3.13，`py -3.13` 已装（3.13.15）。
- **没有虚拟环境，引擎依赖一个都没装**（pulp、numpy、matplotlib 在 3.13 和 3.14 里都缺）。真实后端还没在本机跑过。
- 依赖以引擎的 `requirements.txt` 为准：`pulp==3.3.0`、numpy、matplotlib。旧记录里“PuLP 钉 3.3.2”是 v2 时代 A 原型的环境，不再适用。
- Node v24.19.0，npm 11.17.0，`ui/node_modules` 已安装。

**模块状态**：

| 模块                                                                  | 现状                                            | 下一步             |
| ------------------------------------------------------------------- | --------------------------------------------- | --------------- |
| 工程骨架、路由、布局                                                          | 可用，与契约无关                                      | 不用动             |
| 接口层 `api/index.ts`、`api/client.ts`                                  | 按 v2 写，端点几乎全对不上                               | 重写              |
| 求解 `stores/solve.ts`、`views/SolveView.vue`                          | 按 v2 写。结果的取法、进度、日志、失败信息都变了                    | 重写；加调参面板、ε、预测误差 |
| 结果总览 `views/ResultsView.vue`                                        | 按 v2 写。KPI 来源和量纲都变了                           | 重写              |
| 参数配置 `views/ConfigView.vue`、`stores/config.ts`、`components/config/` | 按 v2 写的可编辑表单                                  | 改成只读的参数说明页      |
| 可视化 `views/VisualizeView.vue`、`components/visualize/`               | 时空图、列车动画可用；客流 vs 运力、满载率热力只有骨架。硬编码的线路数据和真实配置不符 | 接入真实配置，补库存图     |
| 测试运行 `views/TestView.vue`                                           | 4 项自检，其中 2 项的端点已不存在                           | 改端点             |
| 方案对比、敏感性、导出、诊断、线路建模                                                 | 占位页                                           | 未开始             |
| 一键启动脚本                                                              | 没有                                            | 演示前做            |

## 4 真实后端速查

**启动**（按包内 `06_配套文件/环境说明.md` 整理，**尚未在本机跑通**）：

```powershell
# ① 项目根目录：建虚拟环境并装引擎依赖，只需一次
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r "给C_接口包_v5_20261110gai00/05_B引擎/rail_engine_v1.8_交付版/requirements.txt"

# ② 启动后端。服务按自身文件位置找引擎和算例，在哪个目录执行都行
.\.venv\Scripts\python.exe -X utf8 "给C_接口包_v5_20261110gai00/04_后端服务/api_server.py" --port 8017

# ③ 自测：另开终端，进入 给C_接口包_v5_20261110gai00/04_后端服务，用同一个解释器，应为 28/28
python -X utf8 api_selftest.py --port 8021
```

- 后端自带 CORS，默认只监听本机。开发时把 `ui/.env.development` 的代理目标从 8800 改成 `http://127.0.0.1:8017`。
- `04_后端服务/` 里的 `align_*.py` 是研究脚本，会改写研究输出，前端不要执行。
- 任务存在内存里，后端重启就丢。

**端点**：

| 端点                         | 说明                                                                                                            |
| -------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `GET /api/health`          | `ok`、`engine`、`cases`（**数字**）、`tasks`、`version`                                                               |
| `GET /api/cases`           | `cases[]`，每项有 `case_id`、`name`、`file`、`peaks[]`、`stations`、`length_km`、`fleet`、`routings`。**只有计数，没有配置内容**     |
| `GET /api/describe_config` | `groups[]`，共 8 组 44 字段。字段只有 `key`、`label`、`type`、`unit`、`required`、`editable`、`doc`，**没有 default 和 enum**     |
| `GET /api/describe_errors` | `{errors: {码: 文案}}`，17 个码。**文案与实际用法不一致**，见 B 清单第 3 项                                                          |
| `POST /api/solve`          | 异步，返回 `{task_id, status: "queued"}`                                                                           |
| `GET /api/task/{id}`       | 只有任务状态：`status`、`progress`（**0 到 100**）、`stage`、`logs`（**元素是 `{t, msg}` 对象**）、`error{code, message}`。**不带结果** |
| `GET /api/result/{id}`     | 完整结果。任务没完成时返回 E4005                                                                                           |
| `POST /api/compare`        | 同步执行，耗时长                                                                                                      |
| `POST /api/sweep`          | 同步执行，耗时长                                                                                                      |

已不存在的端点：`/api/meta/*`、`/api/task/{id}/series`、`/api/config/validate`、`/api/export/*`。出错一律是 HTTP 400、404 或 500，响应体为 `{error: {code, message}}`。

**算例**（`case` 填 `case_id`；高峰是独立参数 `peak`）：

| case_id       | 说明                                      | 站数  | peaks           | 时段数 |
| ------------- | --------------------------------------- | --- | --------------- | --- |
| `SZ14`        | 深圳地铁 14 号线                              | 18  | morning、evening | 16  |
| `SZ14_d48700` | SZ14 的低需求变体，早高峰断面客流 48700（SZ14 为 57500） | 18  | morning、evening | 16  |
| `SH18`        | 上海地铁 18 号线                              | 32  | morning、evening | 16  |
| `TOY6`        | 6 站测试线。没有高峰定义，不能调高峰断面客流；权重键是 `beta`     | 6   | morning         | 8   |

**solve 请求**：`{case, peak, time_limit_s, tau_steps, weights, peak_section_flow_target, forecast_error_mape, forecast_error_seed}`，ε 模式另加 `mode`、`eps`、`minimize`。

- **每次都显式传 `tau_steps: 1`**。四个算例配置里它都是 null，不传就按 τ=0 求解。
- `cbd_scale` 会被 E4001 拒绝。**其它不认识的键被静默忽略**，所以只发上面列出的参数。
- `config` 是整体替换算例配置，不用。
- `time_limit_s` 按单个子问题计。带预测误差时会解 2 次，ε 最多解 5 次，实际耗时可能远大于它。
- `forecast_error_mape` 取 0 到 0.5。

**结果字段**（以 `10_前端示例/示例结果_*.json` 为准）：

- **KPI 的权威来源是 `reference_settlement`**：`objective`、`wait`、`crowd1`、`crowd2`、`km`、`hold`、`peak_alloc`、`peak_online`、`refs`。`summary.objective` 与它同口径。`summary.engine_objective` 只作诊断。
- **量纲坑**：`summary.cost_wait` 等于 `wait_raw × 60`，单位是人·min；`summary.cost_crowd` 是速率，也没拆成两项。**不要用 `summary.cost_*` 做卡片。**
- `cost_terms`：`wait_raw`、`crowd1_raw`、`crowd2_raw`、`km_raw`、`hold_raw`，是引擎口径。
- 状态：`status` 取 optimal、timeout、eps_violated；`status_detail.class` 取 `optimal_proven`、`feasible_unproven`、`eps_certified`、`eps_violated`。失败的任务没有结果，只有 `error`。`status_detail` 和 `inventory` 是可选字段，可能缺失。
- `inventory.{P, E, b}[车场][t]` 是已重建好的库存序列，可直接画。`timeseries` 里的 `x`、`u`、`s` 是每步操作量，不是库存。
- `timeseries` 主要字段：`t`（1 到 H）、`a` 和 `w`（按交路）、`x`、`u`、`b`、`s`（按车场）、`a_total`、`z`、`F`、`g1`、`g2`、`q_hat`、`q_true`（按区段）、`qg_hat`、`qg_true`（按服务组）。区段键是字符串 `"1"` 到 `"M"`；下标等于 t−1；步长读配置的 `decision_period_min`，四份都是 15。
- `solver` 主要字段：`name`、`status`、`gap`、`objective`、`lower_bound`、`variables`、`constraints`、`runtime_s`。普通模式没有 `proven`。
- `validate`：`{pass, items[{code, name, pass, detail}]}`。`messages` 是字符串数组，`W_` 开头的是口径警告。
- **接口数字和论文数字不是同一口径**，页面上不能混排。论文三算例表读 `09_研究附件` 的静态总表。

**状态怎么显示**：`queued`、`running` 显示计算中；`failed` 显示 `error.code` 和 `error.message`；成功结果按 `status_detail.class` 显示，文案见页面取数表。字段缺失显示“未提供”，不要补零。

**compare**（同步）：请求 `{case, peak, time_limit_s, variants[{variant_id, name, routings}]}`。响应 `rows[]` 每行有 `objective`、`wait_raw` 到 `hold_raw`、`peak_online`、`peak_alloc`、`relative_pct`，百分比以第一行为零点。

**sweep**（同步）：请求 `{case, peak, param, values[], time_limit_s}`。`param` 只支持 `mape`、`tau_steps`、`umax_tph`、`alpha`。响应 `points[]` 每点有 `x`、`objective`、`cost_km`、`cost_wait`、`peak_online`、`forecast`、`regret`，单点失败时是 `{x, error}`。

- compare、sweep 和 solve 共用一把串行锁。SZ14 单次求解约 19 到 25 秒，SH18 约 7 秒。**前端要设长超时，并限制扫描点数。**

**ε 模式**：`mode: "eps"`。`eps` 的键可选 `cost_wait`、`cost_crowd1`、`cost_crowd2`、`cost_hold`、`cost_km`。`minimize` 可选 `cost_km`（默认）、`cost_wait`、`cost_hold`。

- **只有等待上限做精确认证**，超限会自动重解。其它上限不做复核，但照样返回 `certified: true`，页面上不能宣称“已认证”。`eps_check` 的字段是 `cap_w`、`certified`、`rounds`、`model_w`、`exact_w`、`overrun`、`history`。
- 认证通过时结果 `status` 为 optimal；超限时为 `eps_violated`，不能当可行解；解不出来时任务 failed，错误码 E3002。
- **ε 结果的 `timeseries` 没有 `F`、`g1`、`g2`、`q_hat`、`q_true`**，`t` 从 0 起，`solver` 和 `summary` 的字段也不同，没有 `validate`。相关的图对 ε 结果显示“未提供”。

## 5 已定事项与默认方案

**已确认**（2026-12-29，C 本人）：

1. 一切矛盾以 v5 包为准。
2. 以真实后端为唯一目标。按 v2 Mock 写的对接代码可以不要，Mock 不再维护。
3. ε 模式和预测误差注入做进页面。
4. 本文件作为长期交接文档，持续更新状态。

**默认执行方案**（已向 C 说明理由，未提异议，可随时改）：

- **线路数据**：先把 `06_配套文件` 的 4 份配置打包进前端，运行时用 `/api/cases` 的站数和总里程校验副本是否过期。同时请 B 加配置接口，到了再切换。
- **参数配置页**：改成只读的参数说明。能调的参数（τ、权重、高峰断面客流、预测误差、时限、ε）放到求解页。
- **部署**：不动 B 的包。前端用静态服务，后端跑 8017；演示前写一个一键启动脚本。
- **旧文件**：v2 旧文件和旧代码等真实后端跑通后一次性删。

## 6 等 B 回复

清单在 `给B_前端对接问题清单_20261229.md`。需要 B 先答复的两件：

1. 新增 `GET /api/cases/{case_id}/config`，让前端能取到线路配置。
2. ε 结果的结构向普通模式对齐，并说明 `certified` 的认证范围。

其余 7 项不阻塞：错误码表、E3001 旧规则、`status_detail` 和 `inventory` 没有测试、文档滞后、ε 的两处代码小问题、未知参数被静默忽略。

状态：**清单已于 2026-12-29 发给 B，等回复。**B 回复后把结论记到 §5。

## 7 前端改造清单（按文件）

| 文件                                                             | 要改什么                                                                                        |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `api/index.ts`                                                 | 端点改名；新增 `result()`；删掉 meta、series、validate、export                                           |
| `api/client.ts`                                                | 加响应拦截器，把 `error.code` 和 `error.message` 解出来；compare、sweep 用长超时                              |
| `stores/solve.ts`                                              | 改成先取 task、完成后取 result；进度按 0 到 100；日志取 `.msg`；失败读 `error`；保存完整结果                             |
| `views/SolveView.vue`                                          | 算例读 `case_id` 和 `peaks`；加调参面板、ε 开关、预测误差滑块                                                   |
| `views/ResultsView.vue`                                        | KPI 读 `reference_settlement`；状态读 `status_detail.class`；展示 `messages`、`forecast`、`eps_check` |
| `views/ConfigView.vue`、`stores/config.ts`、`components/config/` | 改只读；适配新类型名（dict、list、带 null 的类型）；错误表解包                                                      |
| `views/VisualizeView.vue`、`components/visualize/`              | 删掉硬编码的线路表，读打包的配置；步长和定员取配置；加库存图；ε 结果降级显示                                                     |
| `views/TestView.vue`                                           | 自检项换成新端点                                                                                    |
| `.env.development`                                             | 代理目标 8800 改成 8017                                                                           |
| 5 个占位页                                                         | 对比、敏感性优先；导出、诊断、线路建模靠后                                                                       |

可以直接复用、不用动的：工程骨架、布局、路由、ECharts 封装、`components/visualize/timetable.ts`（运行图还原）、`AnimCanvas.vue`。

## 8 待办（建议顺序）

| 序号 | 事项 | 状态 |
|---|---|---|
| 0 | 把 v5 包、B 清单和本文件提交进 git；把 B 清单交给负责人 | 完成（2026-12-29） |
| 1 | 建虚拟环境、装依赖、启动后端，自测 28 项通过 | 待做 |
| 2 | 重写接口层和 solve store，测试页全部通过 | 待做 |
| 3 | 求解页：4 个算例都能求解；调参面板、ε、预测误差可用 | 待做 |
| 4 | 结果总览：KPI、状态、校验、消息、预测误差对比 | 待做 |
| 5 | 可视化：接入真实线路数据，补库存图，ε 结果降级显示 | 待做 |
| 6 | 对比页、敏感性页 | 待做 |
| 7 | 参数说明只读页、诊断页、导出（前端生成 JSON 和 CSV） | 待做 |
| 8 | 一键启动脚本；删除旧文件和旧代码 | 待做 |

## 9 经验与坑

- **运行图还原**：不能让每趟车无限循环，否则在途车数会虚高。每趟车跑完一个往返就交给下一趟。可参考 `viz_rail.py`。
- **在线车底数必须等于 `timeseries.a_total`**。这条验收标准仍然有效。
- 时空图曾经白屏：从“先求解再进可视化”进来时 watch 不触发。已用 `onMounted` 兜底，重构时别丢。
- SH18 的 r1、r2 从第 4 站出发。接入真实配置后要验证运行图和动画。
- 派浏览器子代理做验证时，报告太长会被截断并误报“预算耗尽”，要让它们压短报告。
- Windows 下 Python 读写文件显式写 `encoding="utf-8"`，运行时加 `-X utf8`。
- v5 包内部也分层次：`02_设计文档`、`07_ε与前沿` 是历史或旧口径，不要照着做。

## 10 相关文档

- `给B_前端对接问题清单_20261229.md`：给 B 的问题清单
- `给C_接口包_v5_20261110gai00/11_页面取数表.md`：页面取数规则原文
- `给C_接口包_v5_20261110gai00/00_先读C.md`、`04_后端服务/给C_后端服务层说明_20261029gai00.md`：包内说明，部分滞后，以示例 JSON 为准

## 11 更新记录（新条目加在最上面）

- **2026-12-29（晚）** 问题清单已发给 B，等回复。建分支 `dev-v5` 并提交基线。开始适配，进度见 §3。
- **2026-12-29** 把本文件重写为交接文档。当天完成：核对 v5 包（内容为 gai05，SHA256 136/136 一致）；查清真实后端与前端 v2 契约的差异；定下适配方向；写出 B 清单。**前端尚未开始适配**，环境未搭建。
- **2026-10-27 及之前** 按 v2 Mock 完成配置页、求解页、结果页、列车动画骨架和时空图。细节见 git 历史版本。
