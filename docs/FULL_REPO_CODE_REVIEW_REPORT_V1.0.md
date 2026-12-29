# 全仓 4-Agent 并行深度代码审查与修复闭环报告 V1.0

> 更新日期：2026-12-29 | 审查范围：后端全部 19 个业务插件 + 前端 API/视图契约 + RBAC 权限 SQL | 验收基线：Alembic `i7s0n3w6k9p2`

---

## 1. 审查组织方式

采用独立只读审查流程，并行运行 **4 个互不共享上下文的独立审查子 Agent** 分域排查全仓后端插件、前端契约与权限脚本，随后逐条复核源码并完成最小化闭环修复与回归验证：

| 审查域 | 覆盖模块 | 核心审查维度 |
| --- | --- | --- |
| **生产执行与车间上料域** | `production`（含 `feeding`、`serial_wip`、`eco`、`esop`、`packaging`）、`operation_material`、`scheduling` | 行锁并发、数量守恒、跨工单双单事务闭环、FIFO、SoD 与权限 |
| **统一单账本内核与业财域** | `erp_kernel`、`costing`、`finance` | 借贷平衡、WIP 清算零双扣、替代料/倒冲折算、关账锁定、三单匹配 |
| **供应链、计划、工程与追溯域** | `purchasing`、`sales`、`inventory`、`planning`、`bom`、`routing`、`trace` 等 11 插件 | 库存守恒、HU/托盘门禁、RFQ/委外/替代料/报价逻辑与死查询 |
| **质量、设备、前端契约与 RBAC 域** | `quality`、`equipment`、`maintenance`、`performance`、全量前端契约与 `docs/sql/*.sql` | SPC/IoT 数学逻辑、后端路由 vs 前端调用契约、权限 SQL 对齐 |

---

## 2. 已确认并闭环修复的 P0 / P1 缺陷清单

| 级别 | 模块 / 文件 | 缺陷描述 | 修复方式 |
| --- | --- | --- | --- |
| **P0** | `backend/plugin/maintenance/service/maintenance_service.py` | `parse_json_list` 函数中部粘贴错位，导致任何非空 JSON 字符串返回 `None`，保养计划/任务接口触发 `ValidationError` | 恢复 `parse_json_list` 完整实现并补回归单测 |
| **P0** | `backend/plugin/production/service/production_service.py` / `execution_service.py` | `return_material()` 与手动 `consume()` 忽略在机挂料 `remaining_quantity`，可造成超退/双耗；`consume()` 将无 `issue_line_id` 的线边仓自动耗料计入正领上限 | 退料与手动耗料均扣除在机 `ACTIVE`/`QUEUED` 挂料余量；计算正领净耗上限时排除 `LINE_SIDE_STOCK` 自动耗料 |
| **P0** | `backend/plugin/erp_kernel/service/auto_sync_service.py` | `_feeding_consumed_codes` 存在替代料双扣、`ISSUE_LINE` 双扣与部分挂料漏扣；`is_final_report` 无条件全清 `WIP:<WO>` 将超领/废料成本资本化进成品单价 | 改为按原物料快照统计等效耗用量并仅在足额覆盖时排除；移除无条件全清 WIP，替代料按换算率线性核销 |
| **P0** | `backend/plugin/production/service/feeding_service.py` | `adjust()` 允许对 `UNLOADED` 行调整、正向调整绕过替代料审批额度、复活 `DEPLETED` 行破坏单槽单一 `ACTIVE`、负向调整不累加替代料已耗额度 | 拒绝 `UNLOADED` 调整；正向强制 Gate 2 额度校验；复活检查同槽已有 `ACTIVE` 则入队 `QUEUED`；负向同步累加 `consumed_substitute_quantity` |
| **P1** | `backend/plugin/production/service/feeding_service.py` | Gate 3 在 `ISSUE_LINE` 回退取领料行批次时漏查有效期与 `LotQualityHold` 冻结 | 抽取统一 `_check_lot_usable()` 在全部路径强制执行质量/效期/冻结校验 |
| **P1** | `backend/plugin/production/service/feeding_service.py` / `schema/feeding.py` | `splice()`/`transfer()` 缺少入口 `idempotency_key` 重放；替代料跨工单转挂未透传 `target_substitute_approval_id` | 补充幂等重放；`TransferFeedingInput` 新增并透传 `target_substitute_approval_id` |
| **P1** | `backend/plugin/production/service/feeding_service.py` | `auto_consume_for_execution` 加锁重查缺 `populate_existing=True` 与状态重过滤，多槽位 FIFO 未保证 `ACTIVE` 优先于 `QUEUED` | 补充 `populate_existing=True`、状态重过滤与 `ACTIVE` 优先排序 |
| **P1** | `backend/plugin/production/service/feeding_service.py` / `equipment/service/iot_service.py` | `on_iot_count_pulse` 未捕获 MySQL `ProgrammingError` 且无 savepoint 隔离，未计替代料换算率；IoT 乱序/重放未重算累计增量 `delta_value`；OEE 对账缺人工报工时间窗过滤 | 兼容 `ProgrammingError` 与 `begin_nested()` 隔离，计入换算率；新增 `_recompute_cumulative_deltas`；OEE 对账补时间窗过滤 |
| **P1** | `backend/plugin/erp_kernel/service/auto_sync_service.py` | `_valuation_class` 对 `SEMI_FINISHED` 返回 `'RAW'`（`1403`），与入库 `'FG'`（`1405`）跨科目不一致 | 统一将 `('FINISHED_PRODUCT', 'FINISHED_GOOD', 'SEMI_FINISHED')` 归类为 `'FG'` |
| **P1** | `backend/plugin/erp_kernel/service/reconciliation_service.py` | 显式传入 `ledger_ids` 时，`partner_code IS NULL` 业务流水可被误挂载到往来对账单/发票 | 对非 `BOOTSTRAP` 业务流水强制 `partner_code` 非空且一致 |
| **P1** | `backend/plugin/costing/service/costing_service.py` | `calculate_work_order` 重复将报废 `quality_loss` 叠加进 `total_cost`；`post_work_order` 缺关账检查与行锁 | `quality_loss` 改为备注分摊不重复计入 `total_cost`；补关账校验与 `with_for_update()` |
| **P1** | `backend/plugin/finance/service/finance_service.py` | 固定资产报废处置未冲销 `1602` 累计折旧且误取购置期间；多行三单匹配在存在价差时误将整单金额分摊给单行 | 报废按处置日匹配开放期间并同凭证冲销 `1602`；多行三单匹配按预期金额/数量比例分摊 |
| **P1** | `backend/plugin/sales/service/quotation_service.py` | `margin_lookback` 死查询（`601` 过滤 `quantity < 0`）；`quote_group_code` 未校验同客户同产品；阶梯区间允许重叠；SoD 未校验 `created_by` | 修正 `quantity > 0`；加组作用域一致性与阶梯防重叠校验；SoD 覆盖 `created_by` 与 `submitted_by` |
| **P1** | `backend/plugin/purchasing/service/rfq_service.py` | 已取消/关闭 RFQ 仍可将既有定点单转为 PO | `cancel_rfq` 联动取消未转单定点记录；`convert_award_to_po` 拦截 `CANCELLED`/`CLOSED` RFQ |
| **P1** | `backend/plugin/planning/service/planning_service.py` | MRP 运行中途异常会残留半成品需求与建议单并允许下达 | 用 `begin_nested()` savepoint 回滚残缺行；`firm_planned_order` 拦截非 `COMPLETED` 运行单 |
| **P1** | `backend/plugin/scheduling/service/workforce_service.py` | 宽松的全局 `(NULL, NULL)` 资质规则可绕过更严格的工序/中心专用规则 | 收窄至最具体的规则作用域集合进行判定 |

---

## 3. Wave 1 P2 加固与测试期间捕获缺陷（全部闭环）

1. **权限与安全加固**：新增 `docs/sql/legacy_plugin_permissions.sql`（补齐 `packaging` ×5、`workforce` ×2、`inventory` ×2 共 9 个权限码）；修复 `backend/plugin/config/api/v1/sys/config.py` 中 `sys.config.edits` → `sys:config:edit`；新增 `POST /api/v1/mes/feeding/{feeding_id}/override-shortage`（`mes:feeding:override` + SoD + 不可变审计流水）；Gate 6 跨槽 `carrier_barcode` 增加 `Material` 行锁防并发重挂。
2. **计划 / 承诺 / 补货可用库存口径统一**：`MRP` / `ATP-CTP` / `Replenishment` 均过滤 `HOLD`/`FAIL`/过期/`LotQualityHold` 冻结批次，并排除 `DRAFT` PO/WO。
3. **SPC / 模具 / 绩效 / 委外 / RFQ / 前端微修复**：`spc_service.py` 补充 `WE1_BEYOND_LCL_R`、未锁限 prior 统计评估与 Andon 去重；`mold_service.py` 扣减 `SCRAP` 残值；`performance_service.py` 看板 MTBF 除以 `max(parallel_capacity, 1)`；`subcontract_service.py` `confirm_order` 复核 SQM、禁取消 `COMPLETED`、强制批次与已发料校验；`rfq_service.py` 强制截止时间、本币 `exchange_rate=1`、同单位 `unit_conversion_factor=1`；前端修复 `feeding.vue` 换卷全字段、`quotation.vue` 驳回按钮、`iot.vue` 重放防连点、`subcontract.vue` 复合 `row-key`。
4. **单测补充期间捕获并修复的 3 处缺陷**：
   - `serial_wip_service.py`：反向查询下游装箱 HU 时 `PackagingHandlingUnitContent.handling_unit_id` 修正为 `PackagingHandlingUnitContent.hu_id`。
   - `feeding_service.py`：`override_shortage` 中兼容 Pydantic `use_enum_values=True` 字符串枚举取值。
   - `serial_wip_service.py`：`register_serials` 将重复 SN 校验移至工单 `planned_quantity` 上限校验之前。

---

## 4. 最终验收结果与后续低风险 Backlog

- **离线验收套件**：`435 passed, 0 failed`。
- **MySQL 8 真实库事务回滚验证**：11/11 套回滚脚本全部退出码 `0`（无脏数据残留）。
- **前端构建与镜像**：双目录 `1,289` 文件 `mismatches=0`，`vue-tsc` 与 Vite `9,498 modules` 构建全部退出码 `0`。
- **后续低风险优化项**：`quality_service.py` 多处置顺序与多行 RMA 累退上限、`maintenance_service.py` 备件费用贷方科目、`finance_service.py` 预算并发锁/AR-AP 关账校验/盘点软删过滤，以及本地 Redis 拉起后补跑在线路由权限扫描 `scripts/validate_route_permissions.py`。
