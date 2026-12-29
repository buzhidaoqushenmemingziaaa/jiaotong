# 项目记忆 / 交接文档（C 角色 · 前端开发）

> 作用：给后续会话或接手的人恢复上下文。**看这一份就能开工，也能随时交接。**
> 更新日期：2026-12-29
> **维护规则**：每推进一段工作，更新 §3 当前状态、§6 等 B 回复、§8 待办，并在 §11 加一条更新记录。改本文件前先重新读一遍，避免多方同时编辑互相覆盖。
> **依据优先级**：`给C_接口包_v5_20261110gai00/` 里 `04_后端服务/api_server.py` 的实际行为和 `10_前端示例/*.json` > `11_页面取数表.md` > 其它文档。根目录的 v2 旧文档和 Mock 已删除（2026-12-29），只在 git 历史里（提交 `88d1f8d`）。本文件 v2 时代的旧版也在那里：`git show 88d1f8d:memory.md`。

## 1 项目与分工

- **项目**：城轨列车上线数量与交路滚动决策系统（竞赛项目）。输入一条线路和高峰时段，输出各时段各交路开多少列车，并做可视化、方案对比和敏感性分析。
- **分工**（据 v2 时期的系统设计稿，已删除，见 git 历史 `88d1f8d:02_设计文档/系统设计稿.md`）：A 建模与参考结算器；B 引擎 `run_case.py`、`engine/` 和 HTTP 后端；**C（本角色）前端 `ui/`**；D 数据与预测；E 写作。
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
| `给B_前端对接问题清单_20261229.md`                                                              | 给 B 的 10 个问题 + 4 条待确认。整份清单（含第四节联调补充）已转交 B                                            |
| `.trae/rules/rules.md`                                                                      | Trae 的规则文件，2026-12-29 改成现行规则：以 v5 包为准、包内只读、先读本文件                                         |

v2 时代的旧文件（`00_先读C.md`、`修订说明_v2.md`、`C核对反馈_处理报告.md`、`C工期估算.md`、`01_数据契约/`、`02_设计文档/`、`03_可视化算法/`、`04_Mock后端/`、`05_配套文件/`）已于 2026-12-29 删除，需要时看 git 历史的 `88d1f8d`。运行图还原的参考算法在 v5 包里：`给C_接口包_v5_20261110gai00/03_可视化算法/viz_rail.py`。

## 3 当前状态（每次更新）

**一句话**（2026-12-29 深夜）：前端对真实后端的适配**已完成并实测通过**，已推送到 GitHub（`dev-v5`）。v2 旧文件已删除。负责人看过运行图，指出「全是直线、没有停车」，并给了想要的动画效果，**正在按他的意见修运行图、重做动画**（§8 第 16、17 项）。B 的回复可能要等很久，前端的工作不等他。

**git**：工作分支 `dev-v5`，从 main 的 `88d1f8d` 拉出，已推送到 origin（`origin/dev-v5`）。基线提交 `d72533f`（纳入 v5 包、B 清单和本文件），其后是适配提交「前端按 v5 真实后端完成适配」。main 仍停在 v2 版前端，没有合并。**推送注意**：本机当前网络下 `github.com` 的 22 和 443 端口都连不上，要走 `ssh.github.com:443`（办法见 §9）。

**环境**（2026-12-29 实测）：

- 默认 `python` 是 3.14。引擎要求 3.13，用 `py -3.13` 建了虚拟环境 **`.venv`**（3.13.15），引擎依赖已装。后端只认这个解释器。
- 后端在本机跑通，`api_selftest.py` **28/28 通过**（自测会在当前目录写 `_api_selftest_server.log`，换个临时目录跑）。
- Node v24.19.0，npm 11.17.0，`ui/node_modules` 已安装。`npx vue-tsc -b` 和 `npx vite build` 都通过。
- **本机比 B 的机器慢约 5 倍**（实测，`tau_steps: 1`）：

  | 算例 | 本机达到最优 | B 的机器 | 备注 |
  | --- | --- | --- | --- |
  | TOY6 | 0.5 秒 | — | 带预测误差约 2 秒 |
  | SH18 | 22 到 37 秒（早、晚高峰） | 7 秒 | |
  | SZ14 | 约 90 到 110 秒（早高峰、晚高峰、低需求变体） | 19 秒 | 带预测误差要解 2 次，共约 110 到 220 秒 |

  四个算例、两个高峰在接口层都跑通过，都是引擎最优、配置校验 8/8。所以界面默认时限是 180 秒。SZ14 用 30 或 60 秒会达到时限，但会带回一份完整方案（`status: "timeout"`，gap 约 1e-3）。

**启动**：双击项目根目录的 **`start.bat`**（内部调用 `start.ps1`）。它会检查 `.venv`、`ui\node_modules` 和后端脚本，没启动的服务各开一个新窗口，等前端能访问后打开浏览器。已经在跑的服务不会重复启动。`.\start.ps1 -DryRun` 只检查不启动。手动启动的命令：

```powershell
.\.venv\Scripts\python.exe -X utf8 "给C_接口包_v5_20261110gai00/04_后端服务/api_server.py" --port 8017   # 后端
cd ui; npm run dev                                                                                          # 前端，代理 /api 到 8017
npm run sync:cases                                                                                          # 交付包里的算例配置变了才需要：复制到 ui/src/data/cases
```

**模块状态**（都已接入真实后端并实测）：

| 模块 | 现状 |
| --- | --- |
| 接口层 `api/types.ts`、`api/client.ts`、`api/index.ts` | 重写。9 个端点；错误统一成 `ApiError{code, message}`；compare、sweep 用 10 分钟长超时；后端地址记在 `localStorage` 的 `rail:apiBase` |
| 算例 `stores/cases.ts`、`data/cases/*.json` | 新增。4 份配置的副本打包进前端；运行时和 `/api/cases` 对计数，不一致就在求解页提示 |
| 求解 `stores/solve.ts`、`views/SolveView.vue`、`components/solve/ParamPanel.vue` | 重写。任务和结果分两步取；任务号存浏览器，刷新能接回正在跑的任务，也能取回已完成的结果；调参面板含时限、τ、权重、高峰客流、预测误差、ε 模式 |
| 结果 `views/ResultsView.vue`、`domain/resultStatus.ts` | 重写。KPI 只读 `reference_settlement`；状态由前端 `classifyResult` 判定，不采用 `status_detail`；显示校验、后端消息、预测误差卡、ε 卡 |
| 可视化 `views/VisualizeView.vue` | 重写。五个 Tab：时空图、列车动画、车底运用、客流 vs 运力、满载率热力；线路数据读打包的配置；注入预测误差时多一张误差热力图；ε 结果没有的字段显示「未提供」 |
| 对比 `views/CompareView.vue`、敏感性 `views/SweepView.vue` | 重写。同步接口，限 4 个方案、6 个点，带等待计时 |
| 参数说明 `views/ConfigView.vue` | 改成只读：`describe_config` 的 44 个字段 + 当前算例取值 |
| 线路资料 `views/LineView.vue` | 原「线路建模」占位页改成只读的算例配置展示 |
| 诊断与帮助 `views/DiagnoseView.vue` | 新做：后端连接与换地址、算例副本校验、最近一次求解、错误码表、使用说明 |
| 报告导出 `views/ExportView.vue`、`domain/exportCsv.ts` | 新做：前端生成完整 JSON、指标、时序、库存 CSV。word、pdf 报告没做 |
| 测试运行 `views/TestView.vue` | 4 项自检都换成新端点 |
| 一键启动 `start.bat`、`start.ps1` | 新增。空跑检查通过；真正拉起新窗口的分支没在本机试过（写脚本时两个服务都已在跑） |
| 已删除 | `stores/config.ts`、`components/config/`、`components/Placeholder.vue`（已无占位页） |

## 4 真实后端速查

**启动**（2026-12-29 已在本机跑通，命令见 §3）：

- 后端自带 CORS，默认只监听本机。`ui/.env.development` 的代理目标已改成 `http://127.0.0.1:8017`。部署时改 `VITE_API_BASE`，或在诊断页里填后端地址。
- `04_后端服务/` 里的 `align_*.py` 是研究脚本，会改写研究输出，前端不要执行。
- 任务存在内存里，后端重启就丢；页面刷新不丢。
- **Vite 会优先加载 `vite.config.js`**。以前编译残留的 `.js` 会盖掉 `.ts`（代理指向旧的 8800 端口）。已删掉残留，并把 `tsconfig.node.json` 的输出改到 `node_modules/.tmp`。

**端点**：

| 端点                         | 说明                                                                                                            |
| -------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `GET /api/health`          | `ok`、`engine`、`cases`（**数字**）、`tasks`、`version`                                                               |
| `GET /api/cases`           | `cases[]`，每项有 `case_id`、`name`、`file`、`peaks[]`、`stations`、`length_km`、`fleet`、`routings`。**只有计数，没有配置内容**     |
| `GET /api/describe_config` | `groups[]`，共 8 组 44 字段。字段只有 `key`、`label`、`type`、`unit`、`required`、`editable`、`doc`，**没有 default 和 enum**     |
| `GET /api/describe_errors` | `{errors: {码: 文案}}`，17 个码。**文案与实际用法不一致**：实测 ε 无解返回 `E3002`，原文是「ε 模式未得最优解：Infeasible」，表里却写「求解超时，已返回当前最好解」。所以**失败提示不查表**，只显示后端返回的 `code` 和 `message`；码表只在诊断页原样列出 |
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
- 状态：`status` 取 optimal、timeout、eps_violated；`status_detail.class` 取 `optimal_proven`、`feasible_unproven`、`eps_certified`、`eps_violated`、`not_solved`。失败的任务没有结果，只有 `error`。`status_detail` 和 `inventory` 是可选字段，可能缺失。
- **`status_detail` 不可信，前端不采用**：达到时限但带回完整方案时，后端把它判成 `not_solved`（`api_server.py:552` 查的是 `"timelimit"`，引擎返回的是 `"timeout"`）。实测 SZ14 限时 30 秒就是这样。前端用 `domain/resultStatus.ts` 的 `classifyResult` 按结果自身判定：ε 看 `eps_check`；`timeout` 且方案完整显示「达到时限，返回当前最好方案（未证最优）」。已补进 B 清单第 10 项。
- `inventory.{P, E, b}[车场][t]` 是已重建好的库存序列，可直接画。`timeseries` 里的 `x`、`u`、`s` 是每步操作量，不是库存。
- `timeseries` 主要字段：`t`（1 到 H）、`a` 和 `w`（按交路）、`x`、`u`、`b`、`s`（按车场）、`a_total`、`z`、`F`、`g1`、`g2`、`q_hat`、`q_true`（按区段）、`qg_hat`、`qg_true`（按服务组）。区段键是字符串 `"1"` 到 `"M"`；下标等于 t−1；步长读配置的 `decision_period_min`，四份都是 15。
- `solver` 主要字段：`name`、`status`、`gap`、`objective`、`lower_bound`、`variables`、`constraints`、`runtime_s`。普通模式没有 `proven`。
- `validate`：`{pass, items[{code, name, pass, detail}]}`。`messages` 是字符串数组，`W_` 开头的是口径警告。
- **接口数字和论文数字不是同一口径**，页面上不能混排。论文三算例表读 `09_研究附件` 的静态总表。

**状态怎么显示**：`queued`、`running` 显示计算中；`failed` 显示后端的 `error.code` 和 `error.message`，不查错误码表；成功结果按 `classifyResult` 显示。字段缺失显示“未提供”，不要补零。

**compare**（同步）：请求 `{case, peak, time_limit_s, variants[{variant_id, name, routings}]}`。响应 `rows[]` 每行有 `objective`、`wait_raw` 到 `hold_raw`、`peak_online`、`peak_alloc`、`relative_pct`，百分比以第一行为零点。

**sweep**（同步）：请求 `{case, peak, param, values[], time_limit_s}`。`param` 只支持 `mape`、`tau_steps`、`umax_tph`、`alpha`。响应 `points[]` 每点有 `x`、`objective`、`cost_km`、`cost_wait`、`peak_online`、`forecast`、`regret`，单点失败时是 `{x, error}`。

- compare、sweep 和 solve 共用一把串行锁。B 的机器上 SZ14 单次求解约 19 到 25 秒，SH18 约 7 秒；**本机慢约 5 倍（见 §3）**。前端用 10 分钟长超时，对比限 4 个方案，扫描限 6 个点。

**ε 模式**：`mode: “eps”`。`eps` 的键可选 `cost_wait`、`cost_crowd1`、`cost_crowd2`、`cost_hold`、`cost_km`。`minimize` 可选 `cost_km`（默认）、`cost_wait`、`cost_hold`。

- **只有等待上限做精确认证**，超限会自动重解。其它上限不做复核，但照样返回 `certified: true`，前端不把它标成「已认证」，而是显示「上限在模型内满足（未做精确复核）」。`eps_check` 的字段是 `cap_w`、`certified`、`rounds`、`model_w`、`exact_w`、`overrun`、`history`。
- 认证通过时结果 `status` 为 optimal；超限时为 `eps_violated`，不能当可行解；解不出来时任务 failed，错误码 E3002（实测：等待上限设 1.0）。
- **ε 结果的 `timeseries` 没有 `F`、`g1`、`g2`、`q_hat`、`q_true`**，`t` 从 0 起；**没有 `summary` 和 `validate`**，`solver` 用 `elapsed`、`nvars`、`ncons`、`proven`。求解耗时取 `solver.elapsed`（`domain/resultStatus.ts` 的 `solveSeconds`）。相关的图对 ε 结果显示“未提供”。
- 求解页的 ε 上限默认值：取同一算例同一高峰上一次普通求解的对应成本（存在 `solveStore.lastPlain`），用户不知道该填多少时有个起点。

## 5 已定事项与默认方案

**已确认**（2026-12-29，C 本人）：

1. 一切矛盾以 v5 包为准。
2. 以真实后端为唯一目标。按 v2 Mock 写的对接代码可以不要，Mock 不再维护。
3. ε 模式和预测误差注入做进页面。
4. 本文件作为长期交接文档，持续更新状态。

**默认执行方案**（已向 C 说明理由，未提异议，可随时改）：

- **线路数据**：`06_配套文件` 的 4 份配置已打包进前端（`ui/src/data/cases/`，`npm run sync:cases` 同步，带 `_manifest.json` 记录 sha256）。运行时用 `/api/cases` 的站数和总里程校验副本是否过期。等 B 加了配置接口再切换。
- **参数配置页**：改成只读的参数说明。能调的参数（τ、权重、高峰断面客流、预测误差、时限、ε）在求解页的调参面板里。
- **部署**：不动 B 的包。前端用静态服务，后端跑 8017；演示前写一个一键启动脚本。
- **旧文件**：v2 旧文件已于 2026-12-29 经 C 确认后删除（9 项，见 §2）。

**适配中自己定的做法**（没逐一问过 C，觉得不合适可以改）：

- 结果状态不采用后端的 `status_detail`，前端按结果自身事实判定（原因见 §4）。
- 失败提示只显示后端的 `code` 和 `message`，不附错误码表的文案（码表和实际用法相反）。
- 原来 3 个占位页（线路建模、诊断、导出）都改成基于真实数据的只读页，项目里不再有占位页。「线路建模」改叫「线路资料」。
- ε 上限的默认值取上一次普通求解的对应成本。
- 上次选的算例（`rail:lastCase`）、后端地址（`rail:apiBase`）、上次任务号（`rail:lastTask`）记在浏览器 `localStorage` 里。
- 可视化的起始时刻按 06:00 显示。高峰的起始时刻不在算例配置里，这只是展示用的假定值，页面上有注明。

## 6 等 B 回复

清单在 `给B_前端对接问题清单_20261229.md`。需要 B 先答复的两件：

1. 新增 `GET /api/cases/{case_id}/config`，让前端能取到线路配置。（前端已用打包的副本过渡，不阻塞。）
2. ε 结果的结构向普通模式对齐，并说明 `certified` 的认证范围。（前端已按现状适配，不阻塞。）

其余 8 项不阻塞：错误码表、E3001 旧规则、`status_detail` 和 `inventory` 没有测试、文档滞后、ε 的两处代码小问题、未知参数被静默忽略、**达到时限时 `status_detail` 误判成 `not_solved`（第 10 项，联调时新发现）**。

状态：**整份清单（第一到九项和第四节的联调补充）已于 2026-12-29 转交 B，等回复。** B 回复后把结论记到 §5。

**B 可能很久才回复**（C 提醒，2026-12-29）。所以前端的工作不挂在 B 的回复上：能做的先做，不阻塞的就按现状处理；拿不准的事记在本文件里，不默认加进给 B 的清单。

B 回复后前端要做的事：加了配置接口就把 `stores/cases.ts` 的打包副本换成接口取数；ε 结果结构变了就改 `api/types.ts` 和 `VisualizeView.vue` 的降级逻辑；`status_detail` 修好后可以改回采用它，但 `classifyResult` 建议保留作兜底。

## 7 前端改造：已完成（代码结构速览）

原「改造清单」已全部做完，各模块现状见 §3。下面是改造后的代码分工，接手的人从这里找文件：

| 位置 | 作用 |
| --- | --- |
| `api/types.ts` | 真实后端的请求和响应类型，以 `10_前端示例/*.json` 为准。ε 和普通模式不一样的字段都标成可选 |
| `api/client.ts` | axios 实例、`ApiError`、`toErrorBody`、长超时常量、后端地址的读写 |
| `api/index.ts` | 9 个端点函数 |
| `stores/app.ts`、`stores/cases.ts`、`stores/meta.ts`、`stores/solve.ts` | 后端健康状态；算例列表和打包的配置副本；`describe_config` 和错误码表；求解任务和轮询 |
| `domain/format.ts` | `fmt` 系列：缺失显示「未提供」，不输出 NaN，也不补零 |
| `domain/resultStatus.ts` | `classifyResult`（状态判定）和 `solveSeconds`（求解耗时） |
| `domain/solveOptions.ts` | 调参面板的选项、权重和 ε 的名称表、`buildRequest`（只拼后端认识的键） |
| `domain/caseConfig.ts`、`domain/describeValue.ts` | 算例配置的类型；把配置里的任意值变成一行可读的摘要 |
| `domain/inventory.ts` | 取后端的 `inventory`，没有就按页面取数表的公式由 `timeseries` 重建 |
| `domain/exportCsv.ts` | CSV 拼装和下载 |
| `components/solve/ParamPanel.vue`、`CasePick.vue` | 调参面板；对比和敏感性页共用的「算例 + 高峰」选择 |
| `components/visualize/timetable.ts`、`AnimCanvas.vue` | 运行图还原和列车动画，沿用 v2 时期的实现，只把数据源换成打包的配置 |
| `composables/useEChart.ts`、`useElapsed.ts` | ECharts 实例的建立、销毁、自适应；同步接口的等待计时 |
| `scripts/sync-cases.mjs` | `npm run sync:cases`：从交付包复制算例配置并写 `_manifest.json` |

写页面时的规矩：不手抄字段，不自己编业务文案，缺失字段显示「未提供」而不是 0，后端不认识的参数不发。

## 8 待办（建议顺序）

| 序号 | 事项 | 状态 |
| --- | --- | --- |
| 0 | 把 v5 包、B 清单和本文件提交进 git；把 B 清单交给负责人 | 完成（2026-12-29） |
| 1 | 建虚拟环境、装依赖、启动后端，自测 28 项通过 | 完成 |
| 2 | 重写接口层和 solve store，测试页全部通过 | 完成 |
| 3 | 求解页：调参面板、ε、预测误差可用 | 完成，已在界面上实测 TOY6 和 SZ14 |
| 4 | 结果总览：KPI、状态、校验、消息、预测误差对比 | 完成，普通、ε、预测误差、达到时限四种结果都看过 |
| 5 | 可视化：接入真实线路数据，补库存图，ε 结果降级显示 | 完成。五个 Tab 都确认画出了内容；**图表的实际观感还没用眼睛看过**（见第 9 项） |
| 6 | 对比页、敏感性页 | 完成，TOY6 实测通过 |
| 7 | 参数说明只读页、线路资料页、诊断页、导出页 | 完成。导出的 JSON 和 CSV 在浏览器外生成过一遍，内容正确（带 BOM、缺失留空、ε 结果没有客流列） |
| 8 | 一键启动脚本 `start.bat` | 写好了，空跑通过。演示前在两个服务都没启动的状态下实际点一次 |
| 9 | 打开浏览器把图表过一遍：时空图、库存图、客流、满载率、对比柱状图、扫描曲线。自动化测试时浏览器面板在后台，截不了图，只验证了数据 | **待做** |
| 10 | 把适配改动提交到 `dev-v5` 并推送 | 完成（2026-12-29） |
| 11 | 把 B 清单「第四节 联调后的补充」转交给 B | 完成（2026-12-29，已转交） |
| 12 | 删除 v2 旧文件（9 项，清单见 §2） | 完成（2026-12-29，C 确认后删除） |
| 13 | word、pdf 版报告 | 未开始，看演示需要 |
| 14 | SH18、SZ14_d48700、晚高峰在界面上完整走一遍（含可视化里的运行图：SH18 的 r1、r2 从第 4 站出发） | 接口层已全部跑通，界面没看过 |
| 15 | 运行图和动画开段初期偏稀（v2 时期就记着「待改进」）。原因：还原算法（与包内 `03_可视化算法/viz_rail.py` 相同）用 λ=a/T_r 积分推始发时刻，默认时段从 0 开始「冷启动」，第一个交路周期内画出的车数远少于 `a(t)`。实测 SH18 晚高峰第 1 步 `a`=8 列，运行图里只有 1 列在跑。SH18 一个交路周期近 2 小时，4 小时窗口的前一半都受影响 | **暂不处理**（C 决定，2026-12-29）：先严格按结果画，不补画，也不放进 B 清单。情况：结果只给了高峰开始时已在线的车数（配置 `scenario.initial.<peak>.fleet_per_routing`，SH18 晚高峰 r0 是 14 列），没有给这些车在哪。要补齐只能由前端假定它们的位置（例如沿线均匀铺开），这是前端自己加的假设，偏离包内参考算法。负责人看动画时若觉得开头车太少，再提这件事，由负责人或 B 定了再做 |
| 16 | 按负责人的意见修运行图：每站画到点和发点（中间是停站平段），终点折返连成一条线，停站处画点，默认显示前 2 小时 | 进行中 |
| 17 | 按负责人给的视频重做列车动画：一条线路、往返两个方向、时钟、倍速、进度条、在线车数，点击列车看它的到发时刻表。配色先照视频按方向分（C 定）；运行图仍按交路配色 | 待做 |

## 9 经验与坑

- **运行图还原**：不能让每趟车无限循环，否则在途车数会虚高。每趟车跑完一个往返就交给下一趟。可参考包内的 `03_可视化算法/viz_rail.py`。
- **在线车底数必须等于 `timeseries.a_total`**。这条验收标准仍然有效。
- 时空图曾经白屏：从“先求解再进可视化”进来时 watch 不触发。已用 `onMounted` 兜底，重构时别丢。（现在的实现是 `watch([activeTab, hasResult, result, lineCfg], …, {immediate: true})` 加 `nextTick`，作用相同。）
- SH18 的 r1、r2 从第 4 站出发。接入真实配置后还没在界面上验证运行图和动画。
- 派浏览器子代理做验证时，报告太长会被截断并误报“预算耗尽”，要让它们压短报告。
- Windows 下 Python 读写文件显式写 `encoding="utf-8"`，运行时加 `-X utf8`。MSYS 的 `/tmp` 路径要先用 `cygpath -w` 转一下再交给原生 Python。
- v5 包内部也分层次：`02_设计文档`、`07_ε与前沿` 是历史或旧口径，不要照着做。
- **Git Bash 下 `git ls-files` 会把中文路径转成八进制转义**，核对文件字节是否一致时要加 `-c core.quotepath=false`，并用 `hash-object --no-filters` 绕开换行转换（仓库 `core.autocrlf=true`）。
- **Vite 优先加载 `vite.config.js`**：残留的编译产物会盖掉 `.ts`，表现为代理指向旧端口。`ui/.gitignore` 已忽略这类产物。
- **内置浏览器在后台时页面是 `visibilityState: "hidden"`**：截图报「surface preparation timed out」，Playwright 的点击会挂起（可操作性检查依赖 rAF），`requestAnimationFrame` 不跑，`setTimeout` 被节流到约一分钟一次。这种情况下的验证办法：用页面内脚本（`element.click()`、原生 `input`/`change` 事件）驱动，读 `innerText` 和 Pinia 状态（`document.querySelector('#app').__vue_app__.config.globalProperties.$pinia.state.value`），图表用画布 `getImageData` 抽样看有没有画上东西。ECharts 在后台页也能画出第一帧。
- **Element Plus 的控件用脚本驱动**：`el-switch` 点根元素；`el-input-number` 给内部 `input` 设值后依次派发 `input` 和 `change`；`el-select` 先点 `.el-select__wrapper`（要先派发 `mousedown`），再点 `.el-select-dropdown__item`。
- **结果里的 Proxy 对象经自动化通道序列化会变成 `{}`**（如 `store.request`）。在页面里先 `JSON.stringify` 或逐个取字段再传出来。
- **本文件会被编辑器自动格式化**（表格对齐、保存时重排）。每次改之前重新读一遍，否则会报「文件已被修改」。
- **本机推 GitHub，22 端口被拒绝**（2026-12-29 实测，`github.com` 的 443 也不通），`ssh.github.com:443` 能通。临时办法：在命令前加 `GIT_SSH_COMMAND="ssh -o HostName=ssh.github.com -p 443"` 再执行 `git push` / `git pull`。长期办法：在 `~/.ssh/config` 里加 `Host github.com`、`HostName ssh.github.com`、`Port 443`、`User git` 四行（还没加）。

## 10 相关文档

- `给B_前端对接问题清单_20261229.md`：给 B 的问题清单
- `给C_接口包_v5_20261110gai00/11_页面取数表.md`：页面取数规则原文
- `给C_接口包_v5_20261110gai00/00_先读C.md`、`04_后端服务/给C_后端服务层说明_20261029gai00.md`：包内说明，部分滞后，以示例 JSON 为准

## 11 更新记录（新条目加在最上面）

- **2026-12-29（深夜）删除 v2 旧文件，记下负责人的意见。** C 确认后删了 9 项：`00_先读C.md`、`修订说明_v2.md`、`C核对反馈_处理报告.md`、`C工期估算.md`、`01_数据契约/`、`02_设计文档/`、`03_可视化算法/`、`04_Mock后端/`、`05_配套文件/`（都在 git 历史的 `88d1f8d` 里）。删之前查过：前端代码不依赖它们，只剩 `timetable.ts` 的两行注释引用 `viz_rail.py`，已改成指向 v5 包里那份。`.trae/rules/rules.md` 从「严格按数据契约和设计文档开发」改成现行规则。负责人看过运行图，指出「全是直线、没有平的部分，说明没有停车」，并给了一段列车运行模拟器的视频作为想要的动画效果。查明原因：还原单程时间时漏了停站时间，把停站错算进了折返（§8 第 16 项）。C 的决定：清单第四节已转交 B；开段偏稀先不处理，不进 B 清单（第 15 项）；动画配色先照视频按方向分。B 可能很久才回复，前端不等他（§6）。
- **2026-12-29（深夜）适配改动已提交并推送。** C 确认后，提交「前端按 v5 真实后端完成适配」到 `dev-v5`（紧跟基线 `d72533f`），已推送到 origin；main 没动。提交前重跑了类型检查和生产构建，都通过。推送时发现本机连不上 `github.com:22`，改走 `ssh.github.com:443`（见 §9）。顺带把 `ui/tsconfig.tsbuildinfo` 移出跟踪（`.gitignore` 早已忽略它，文件还在磁盘上）。还剩：图表没有用眼睛看过、清单补充段没转交 B、v2 旧文件等确认后删除。
- **2026-12-29（深夜）前端适配完成，未提交。** 搭好 `.venv`，后端自测 28/28；重写了接口层、三个 store 和全部页面，3 个占位页改成只读页，类型检查和生产构建通过。界面实测通过：TOY6、SZ14、SH18 的求解流程、ε 模式（通过和无解两种）、预测误差注入、方案对比、敏感性扫描、参数说明、达到时限（SZ14 限时 30 秒带回完整方案）、求解中途刷新页面接回任务。接口层把 4 个算例、早晚高峰都跑了一遍，全部引擎最优、校验 8/8。写了 `start.bat` 一键启动。实测新发现：达到时限时后端 `status_detail` 误判成 `not_solved`，前端改为自行判定并补进 B 清单第 10 项；错误码表里 E3002 的文案和实际相反，失败提示改为不查表；时空图开段初期偏稀（§8 第 15 项）。本机求解比 B 的机器慢约 5 倍。还剩：图表没有用眼睛看过、改动没提交、清单补充段没转交 B。
- **2026-12-29（晚）** 问题清单已发给 B，等回复。建分支 `dev-v5` 并提交基线。开始适配，进度见 §3。
- **2026-12-29** 把本文件重写为交接文档。当天完成：核对 v5 包（内容为 gai05，SHA256 136/136 一致）；查清真实后端与前端 v2 契约的差异；定下适配方向；写出 B 清单。**前端尚未开始适配**，环境未搭建。
- **2026-10-27 及之前** 按 v2 Mock 完成配置页、求解页、结果页、列车动画骨架和时空图。细节见 git 历史版本。
