# v4 修订数据契约

当前权威字段、单位、库存公式与状态分支见包根 11_页面取数表.md。
请求形状见 04_后端服务/给C_后端服务层说明_20261029gai00.md。
真实普通响应见 10_前端示例/示例结果_*.json；请按不同 mode 处理可选字段。
任务 queued/running/done/failed 与结果 optimal/eps_violated 等不可混用。
普通 B solver 没有 proven 字段；summary.engine_objective 是自身精确结算，solver.objective 才是内部求解目标。
ε 未获目标值时 E3001 可能代表预算耗尽，不能单靠错误码断言不可行。
reference_settlement 五项为前端 KPI 权威来源；原 cost_terms 按引擎口径，不混搭计算参考目标。
