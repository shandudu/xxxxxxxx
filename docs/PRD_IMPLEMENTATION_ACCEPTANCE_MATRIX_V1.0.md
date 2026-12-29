# PRD 实现与验收矩阵 V1.0

新增：[单件 SN 序列号过站防跳站与关键件一对一装配绑定追溯 PRD](SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md)。2026-12-29 批次 12：3 张新表（`mes_wip_serial_unit` / `mes_wip_serial_pass_log` / `mes_wip_keypart_binding`）、严格按序锁站防跳站防重、关键件一对一 SN 与批次门禁、`TraceRelation` 谱系同步、NG 冻结/返工回流/换件留痕及 HU 反向穿透；Alembic head=`i7s0n3w6k9p2`。

新增：[工位/机台扫码上料、工序级 BOM 防错与报工自动消耗闭环 PRD](SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md)。2026-12-29 批次 11（Phase 1+2 全量落地）：3 张新表 + `mes_material_consumption.feeding_id`、6 重防错门禁、FIFO 跨卷自动扣料、`BACKFLUSH_OP` 工序报工自动联动与 `report_completion` 零双扣、换卷 `splice`、尾料 `unload`/`262`、跨工单转挂 `262+261` 双单闭环、IoT 低料脉冲 Andon 预警；Alembic head=`h6f9e2d5c8a1`。

新增：[制造报价、BOM/工艺成本估算与实际毛利回看 PRD](MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md)。2026-12-29 批次 10（路线图全部 10 批收官）：独立客户制造报价版本、料/工/费/外协/模具摊销快照、数量阶梯、SoD 审批转销售订单及实际毛利回看；Alembic head=`g5q8u1o6t9m4`。

新增：[设备与电子秤数据接入、生产事件与 OEE 对账 PRD](IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md)。2026-12-29 批次 9：采集点字段映射、双时间戳与原始载荷留痕、幂等重放、计数器重置/乱序/断线补发识别、设备计数 vs 人工报工 OEE 对账；Alembic head=`f4i7o0t5d8e3`。

新增：[巡检控制计划、过程采样与 SPC 异常处置 PRD](IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md)。2026-12-29 批次 8：规格限与控制限分离、逐样本子组采样、样本不足诚实拦截、Xbar-R/I-MR 控制图与 Cp/Cpk 测算及失控自动联动 Andon；Alembic head=`e3s6p9c4q7r2`。

新增：[替代料审批、MRP 缺料缓解与实际投料追溯 PRD](SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md)。2026-12-29 批次 7：有方向替代关系与 SoD 审批、客户/效期/质检门禁、MRP 缺料缓解不重复扣减、工单冻结与实际替代领耗及 `erp_kernel` 同步追溯；Alembic head=`d2s5u8b3m6n9`。

新增：[采购询比价 RFQ 与比价定点 PRD](PURCHASING_RFQ_QUOTATION_PRD_V1.0.md)。2026-12-28 批次 6：多版本供应商报价、跨币种/单位标准化比价、SQM/OTIF/AVL 联合准入、强制依据定点快照与分批转采购订单；Alembic head=`c9r4f6q8a2b3`。

新增：[委外加工闭环 PRD](SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md)。2026-12-28 批次 5：发外协料、供应商保管库存、分批回厂与加工费暂估、余料退回/核准损耗、零余料结案，并同事务直写 `erp_kernel`；Alembic head=`b8s3u5b7c9n1`。

新增：[电子作业指导书（eSOP）与首件放行（FAI）PRD](ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md)。2026-12-28 批次 4：受控 eSOP 版本库、工单下达冻结不可变快照、操作员确认、首件检验审批/例外放行（强制 SoD）与 `ProductionExecution` / `Shopfloor` 双入口开工门禁；Alembic head=`a7e9s2o4p6f8`。

新增：[ERP + MOM 统一单账本内核 PRD](ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md)。2026-12-28 完成 Phase 4（利润表、资产负债表、工单差异分析、月结 5 项体检与 `4103` 自动结转损益关账），配合既有 Phase 1（混合领料/倒冲/边角料/零在制结案）、Phase 2（往来对账/三单匹配/`2202` 暂估/多对多核销/账龄）与 Track 1（遗留单据幂等桥接），并同步纳入 `validate_project_baseline.py` 与 `validate_project_acceptance.py`（offline / focused / full）。当前 Alembic head = `z6k9m2p4r7s8`；在线 Redis 权限扫描与现场浏览器端到端待拉起 Redis 后验证。

新增：[ECO 工程变更审批与在制影响 PRD](ENGINEERING_CHANGE_ECO_PRD_V1.0.md)。2026-10-01 批次 3：审批、冻结、成套生效、旧工单/MRP 影响确认及前端实现；376 项选定测试、真实 MySQL 冷迁移/并发/故障回滚、权限 SQL、focused 八项检查、前端类型检查/构建与镜像比较通过。本机迁移 current=head；真实 JWT/Redis、现场浏览器、影响上限大数据量、远端 CI/full 未验收，详见专项 PRD。

新增：[组托/拆托与扫托交付 PRD](PALLET_GROUP_SCAN_DELIVERY_PRD_V1.0.md)。当前实现与验收进度见该文档，不代表全项目验收完成。

2026-09-30 批次 2 `ACC-PALLET-01`：组托/拆托、完整托展开复核与发货、原托码历史追溯实现；200 项选定测试、真实 MySQL 组托/抢托/拆托竞争和第二箱失败回滚、ASGI+MySQL 实际业务接口通过；focused 六项检查、前端类型检查/构建、两份 F 盘源码比较和本地迁移 current=head 通过。真实 JWT/Redis、现场扫码与浏览器弱网、远端 CI、full 全项目验收未通过或未执行，具体记录见上方 PRD。下方早期批次数字仅表示各自当时的结果。

新增：[整箱分配与扫码发货复核 PRD](HU_PICKING_SHIPMENT_PRD_V1.0.md)，验收范围按该文档记录。

新增：[包装扫码找箱 PRD](PACKAGING_HU_LOOKUP_PRD_V1.0.md)，范围与验收见该文档。

新增：[装箱扫码追溯 PRD](PACKAGING_SCAN_TRACE_PRD_V1.0.md)，实现与验证范围见该文档。

更新日期：2026-09-27。范围：F 盘项目第二批验收加固。

## 1. 状态定义

- 部分验证：仅下表明确列出的规则有可执行证据，不代表整个 PRD 完成。
- 待逐项核对：已收录文档，尚未建立完整的需求—代码—测试映射；不能据此判断未实现或已完成。
- CI 待运行：工作流已配置，但本轮没有推送，也未取得 GitHub Actions 运行证据。

## 2. 本批需求级矩阵

| 编号 | PRD / 验收规则 | 实现入口 | 测试证据 | 状态与边界 |
| --- | --- | --- | --- | --- |
| ACC-SNWIP-01..04 | 单件 SN 过站与关键件一对一追溯：赋码上限防重、防跳站/防重/幂等、关键件必绑与一对一防重、`TraceRelation` 同步、NG 冻结/返工回流/换件留痕及下游 HU 反查 | `backend/plugin/production/service/serial_wip_service.py`、`api/v1/mes/serial_wip.py`、`frontend/apps/web-antdv-next/src/plugins/production/views/serial-wip.vue` | `backend/tests/plugin/production/test_serial_wip_genealogy.py`、`scripts/validate_serial_wip_mysql.py` | 2026-12-29 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建验证；权限 SQL `docs/sql/serial_wip_permissions.sql` |
| ACC-FEED-01..05 | 工位/机台扫码上料闭环：6 重防错门禁、双卷 FIFO 自动扣料、`LINE_SIDE_STOCK` 与 `BACKFLUSH_OP` 联动零双扣、替代料折算、换卷/卸料 `262`/跨工单 `262+261` 双单转挂、IoT 低料脉冲预警 | `backend/plugin/production/service/feeding_service.py`、`api/v1/mes/feeding.py`、`frontend/apps/web-antdv-next/src/plugins/production/views/feeding.vue` | `backend/tests/plugin/production/test_material_feeding.py`、`scripts/validate_material_feeding_mysql.py` | 2026-12-29 本地实现，待终审回归验收；权限 SQL `docs/sql/feeding_permissions.sql` |
| ACC-QUOTE-01 | 制造报价与实际毛利回看：独立客户报价版本、BOM/工艺五项成本快照、数量阶梯自动匹配转 SO、SoD 审批与实际成本/毛利率偏差回看 | `backend/plugin/sales/service/quotation_service.py`、`api/v1/erp/quotation.py`、`frontend/apps/web-antdv-next/src/plugins/sales/views/quotation.vue` | `backend/tests/plugin/sales/test_manufacturing_quotation.py`、`scripts/validate_manufacturing_quotation_mysql.py` | 2026-12-29 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建通过；待在线 Redis 启动后补权限 SQL |
| ACC-IOT-01 | 设备/电子秤接入与 OEE 对账：四要素原始留痕、严格幂等与重放、累计计数器重置/乱序/补发识别、设备计数与人工报工分离对账 | `backend/plugin/equipment/service/iot_service.py`、`api/v1/mes/iot.py`、`frontend/apps/web-antdv-next/src/plugins/equipment/views/iot.vue` | `backend/tests/plugin/equipment/test_iot_device.py`、`scripts/validate_iot_device_mysql.py` | 2026-12-29 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建通过；物理设备联调待现场验收 |
| ACC-SPC-01 | 巡检 SPC：规格限与控制限分离、逐样本时间序列、样本不足不输出虚假 Cp/Cpk、Xbar-R/I-MR 与 WE 判异自动触发 QUALITY Andon | `backend/plugin/quality/service/spc_service.py`、`api/v1/mes/spc.py`、`frontend/apps/web-antdv-next/src/plugins/quality/views/spc.vue` | `backend/tests/plugin/quality/test_spc.py`、`scripts/validate_spc_mysql.py` | 2026-12-29 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建通过；待在线 Redis 启动后补权限 SQL |
| ACC-SUBMAT-01 | 替代料闭环：单向替代 + SoD 审批、客户/质检/效期门禁、MRP 共享替代池防重用、工单冻结快照、实际替代领耗与 `erp_kernel` `261/262` 同事务同步及成品批次追溯 | `backend/plugin/bom/service/substitute_service.py`、`api/v1/mes/substitute.py`、`frontend/apps/web-antdv-next/src/plugins/bom/views/substitute.vue` | `backend/tests/plugin/bom/test_substitute_material.py`、`scripts/validate_substitute_material_mysql.py` | 2026-12-29 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建通过；待在线 Redis 启动后补权限 SQL |
| ACC-RFQ-01 | 采购询比价 RFQ：多版本报价归档、跨币种/跨单位折算、SQM/OTIF/AVL 联合准入、强制依据定点快照、分批转 PO 防超额与有效期复核 | `backend/plugin/purchasing/service/rfq_service.py`、`api/v1/erp/rfq.py`、`frontend/apps/web-antdv-next/src/plugins/purchasing/views/rfq.vue` | `backend/tests/plugin/purchasing/test_rfq.py`、`scripts/validate_rfq_mysql.py` | 2026-12-28 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建通过；待在线 Redis 启动后补权限 SQL |
| ACC-SUB-01 | 委外加工闭环：SQM 准入、供应商保管库存守恒、加工费暂估 `Dr 5001 / Cr 2202`、同事务直写 `erp_kernel`、零余料结案门禁 | `backend/plugin/purchasing/service/subcontract_service.py`、`api/v1/erp/subcontract.py`、`frontend/apps/web-antdv-next/src/plugins/purchasing/views/subcontract.vue` | `backend/tests/plugin/purchasing/test_subcontracting.py`、`scripts/validate_subcontracting_mysql.py` | 2026-12-28 本地离线 + MySQL 8 事务回滚 + 迁移往返 + 前端构建通过；待在线 Redis 启动后补权限 SQL |
| ACC-ESOP-01 | eSOP 版本互斥与不可变、工单下达冻结快照、操作员确认与首件放行 SoD 硬门禁（覆盖执行与工位派工双入口） | `backend/plugin/production/service/esop_service.py`、`api/v1/mes/esop.py`、`frontend/apps/web-antdv-next/src/plugins/production/views/esop.vue` | `backend/tests/plugin/production/test_esop_fai.py`、`scripts/validate_esop_fai_mysql.py` | 2026-12-28 本地离线 + MySQL 事务回滚 + 迁移往返 + 前端构建通过；待在线 Redis 启动后补权限 SQL 与浏览器实测 |
| ACC-KERNEL-01 | 统一单账本内核 + 同事务直写闭环：现有采购/库存/生产/销售与 `erp_kernel` 同事务原子提交/回滚，混合倒冲、边角料回收、零在制结案、往来对账/核销、三大报表与 `4103` 月结结转 | `backend/plugin/erp_kernel/`、`auto_sync_service.py`、`frontend/apps/web-antdv-next/src/plugins/erp-kernel/` | `backend/tests/plugin/erp_kernel/test_unified_closed_loop.py`、`scripts/validate_unified_closed_loop_mysql.py`、`scripts/validate_erp_kernel_mysql.py` | 2026-12-28 本地离线 + MySQL 8 同事务闭环回滚 + 前端构建通过；待在线 Redis 启动后补 `validate_route_permissions.py` |
| ACC-ECO-01 | 审批分离、目标冻结、BOM/工艺/计划原子生效、旧快照保留与影响确认 | `backend/plugin/production/service/engineering_service.py`、`engineering_guard.py`、`frontend/apps/web-antdv-next/src/plugins/production/views/engineering.vue` | `scripts/validate_engineering_change_mysql.py`、`tests/acceptance/test_engineering_change.py`、`test_engineering_guards.py`、`scripts/validate_engineering_permissions_mysql.py` | 2026-10-01 本地通过；旧 MRP 只确认需重算，不自动重算/混搭；具体现场与 full 边界见专项 PRD |
| ACC-HU-SHIP-01 | 整箱分配、逐箱复核、一次出库、客户签收追溯与库存保护 | `backend/plugin/sales/service/hu_shipping_service.py`、`backend/plugin/inventory/service/hu_stock_guard.py`、`frontend/apps/web-antdv-next/src/plugins/sales/views/hu-delivery.vue` | `scripts/validate_hu_shipping_mysql.py`、`tests/acceptance/test_hu_shipping.py`、`tests/acceptance/test_role_http.py` | 2026-09-30 MySQL 冷建迁移/两连接抢箱/并发过账/事务回滚通过；153 项选定离线测试及前端构建通过。完整启动受本机 Redis 影响；边界及旧 OTIF 脚本失败见专项 PRD |
| ACC-HTTP-01 | 核心主数据：客户分页返回非空 ORM 数据并序列化 | `backend/plugin/customer/api/v1/erp/customer.py` | `scripts/validate_http_mysql.py` | 本地真实 MySQL + ASGI 路由通过；身份注入，不覆盖登录 |
| ACC-HTTP-02 | 核心主数据：BOM 按实际产品 ID 过滤、空页和非法分页参数 | `backend/plugin/bom/api/v1/mes/bom.py` | `scripts/validate_http_mysql.py` | 本地通过；不依赖固定产品 ID 14 |
| ACC-RBAC-01 | 包装操作角色不能执行质量检验或放行；正确权限允许到达服务 | `backend/plugin/production/api/v1/mes/packaging.py` | `tests/acceptance/test_role_http.py` | 真实路由和 RBAC；服务替身，无业务写入 |
| ACC-RBAC-02 | 非财务关账权限、禁用角色/菜单、非 staff 均不得关账 | `backend/plugin/finance/api/v1/erp/finance.py` | `tests/acceptance/test_role_http.py` | 本地通过；不覆盖数据范围、职责分离和关账并发 |
| ACC-PKG-01 | 装箱/开箱使旧称重判定失效，重试不重复计数 | `backend/plugin/production/service/packaging_service.py` | `backend/tests/plugin/production/test_packaging_safety.py`、`scripts/validate_finished_goods_packaging_rollback.py` | 第一批规则本轮复验通过；多连接并发待验收 |
| ACC-PKG-02 | 多箱全部封箱才完成，历史按箱隔离与分页，查看需授权 | `backend/plugin/production/service/packaging_service.py`、`frontend/apps/web-antdv-next/src/plugins/packaging/views/index.vue` | `backend/tests/plugin/production/test_packaging_safety.py`、`tests/acceptance/test_role_http.py`、`scripts/validate_finished_goods_packaging_rollback.py` | 2026-09-28 本地双箱 MySQL 回滚及角色测试通过；弱网浏览器测试待执行 |
| ACC-RUN-01 | 离线模式不得调度数据库/Redis/完整应用启动 | `scripts/validate_project_acceptance.py` | `tests/acceptance/test_acceptance_runner.py` | 本地通过；full 保留旧域回归 |
| ACC-CI-01 | main/master/PR 触发独立业务质量门禁 | `.github/workflows/business-acceptance.yml` | GitHub Actions offline/http-mysql jobs | CI 待运行；MySQL job 使用临时 ORM schema，不证明 Alembic 迁移通过 |

## 3. 全项目 PRD 清单

新增专项：[PACKAGING_REWORK_CLOSED_LOOP_PRD_V1.0.md](PACKAGING_REWORK_CLOSED_LOOP_PRD_V1.0.md)。实现范围为数量不变的包装整改；验收结果见该文档末尾执行记录。

以下清单用于防止遗漏，不把“有文件”当作“已实现”。新增 PRD 必须同步登记。

| PRD | 本轮状态 | 后续验收要求 |
| --- | --- | --- |
| [ALERT_CENTER_PRD_V1.0.md](ALERT_CENTER_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [APS_FINITE_CAPACITY_SCHEDULING_PRD_V1.0.md](APS_FINITE_CAPACITY_SCHEDULING_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [BILINGUAL_BUSINESS_DICTIONARY_PRD_V1.0.md](BILINGUAL_BUSINESS_DICTIONARY_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [BUDGET_COST_CENTER_EXPENSE_PRD_V1.0.md](BUDGET_COST_CENTER_EXPENSE_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [CUSTOMER_AFTER_SALES_EXECUTION_PRD_V1.0.md](CUSTOMER_AFTER_SALES_EXECUTION_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [CUSTOMER_RMA_NCR_CAPA_PRD_V1.0.md](CUSTOMER_RMA_NCR_CAPA_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [DEMO_BUSINESS_DATA_PRD_V1.0.md](DEMO_BUSINESS_DATA_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [EQUIPMENT_MAINTENANCE_DOWNTIME_PRD_V1.0.md](EQUIPMENT_MAINTENANCE_DOWNTIME_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md](ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md) | 部分验证 | 见 ACC-KERNEL-01；在线 Redis 权限与浏览器端到端待验证 |
| [ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md](ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md) | 部分验证 | 见 ACC-ESOP-01；权限 SQL 与真实浏览器实测待执行 |
| [FINANCE_AUTOMATION_INVOICE_MATCH_BANK_PRD_V1.0.md](FINANCE_AUTOMATION_INVOICE_MATCH_BANK_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [FINANCE_CLOSE_COUNT_TAX_CASHFLOW_PRD_V1.0.md](FINANCE_CLOSE_COUNT_TAX_CASHFLOW_PRD_V1.0.md) | 部分验证 | 见 ACC-RBAC-02；真实关账业务与并发待验收 |
| [FINISHED_GOODS_SCAN_PACKAGING_PRD_V1.0.md](FINISHED_GOODS_SCAN_PACKAGING_PRD_V1.0.md) | 部分验证 | 见 ACC-PKG-01、ACC-RBAC-01；发货门禁、打印、并发未完成 |
| [FIXED_ASSET_COUNT_BARCODE_DUAL_DEPRECIATION_PRD_V1.0.md](FIXED_ASSET_COUNT_BARCODE_DUAL_DEPRECIATION_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [FIXED_ASSET_LIFECYCLE_DEPRECIATION_PRD_V1.0.md](FIXED_ASSET_LIFECYCLE_DEPRECIATION_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [FIXED_ASSET_MOBILE_COUNT_PRD_V1.0.md](FIXED_ASSET_MOBILE_COUNT_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [FIXED_ASSET_MOBILE_OFFLINE_APPROVAL_PRD_V1.0.md](FIXED_ASSET_MOBILE_OFFLINE_APPROVAL_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [INVENTORY_FINANCE_AR_AP_PROFIT_PRD_V1.0.md](INVENTORY_FINANCE_AR_AP_PROFIT_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [INVENTORY_SAFETY_REPLENISHMENT_PRD_V1.0.md](INVENTORY_SAFETY_REPLENISHMENT_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md](IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md) | 部分验证 | 见 ACC-SPC-01；权限 SQL 与真实浏览器实测待执行 |
| [IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md](IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md) | 部分验证 | 见 ACC-IOT-01；权限 SQL 与物理设备接入待现场验证 |
| [LOT_SHELF_LIFE_FEFO_RECALL_PRD_V1.0.md](LOT_SHELF_LIFE_FEFO_RECALL_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [MANUFACTURING_HAPPY_PATH_DEMO_PRD_V1.0.md](MANUFACTURING_HAPPY_PATH_DEMO_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [MANUFACTURING_PERFORMANCE_OEE_PRD_V1.0.md](MANUFACTURING_PERFORMANCE_OEE_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md](MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md) | 部分验证 | 见 ACC-QUOTE-01；权限 SQL 与真实浏览器实测待执行 |
| [MES_ERP_CORE_MODULES_PRD.md](MES_ERP_CORE_MODULES_PRD.md) | 部分验证 | 见 ACC-HTTP-01/02；其他主数据及端到端链路待验收 |
| [MOLD_LIFECYCLE_MANAGEMENT_PRD_V1.0.md](MOLD_LIFECYCLE_MANAGEMENT_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [MPS_MRP_MODULE_PRD_V1.0.md](MPS_MRP_MODULE_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [MRP_NET_REQUIREMENT_ACTION_PRD_V1.0.md](MRP_NET_REQUIREMENT_ACTION_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [PRODUCTION_ANDON_DISPATCH_PRD_V1.0.md](PRODUCTION_ANDON_DISPATCH_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [PRODUCTION_COST_ACCOUNTING_MARGIN_PRD_V1.0.md](PRODUCTION_COST_ACCOUNTING_MARGIN_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md](SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md) | 部分验证 | 见 ACC-FEED-01..05；权限 SQL 与现场扫码实机待验证 |
| [SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md](SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md) | 部分验证 | 见 ACC-SNWIP-01..04；权限 SQL 与现场扫码实机待验证 |
| [PURCHASE_RECEIPT_FIXED_ASSET_MATCHING_PRD_V1.0.md](PURCHASE_RECEIPT_FIXED_ASSET_MATCHING_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [PURCHASING_RFQ_QUOTATION_PRD_V1.0.md](PURCHASING_RFQ_QUOTATION_PRD_V1.0.md) | 部分验证 | 见 ACC-RFQ-01；权限 SQL 与真实浏览器实测待执行 |
| [QUALITY_AFTER_SALES_OPERATION_DASHBOARD_PRD_V1.0.md](QUALITY_AFTER_SALES_OPERATION_DASHBOARD_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [QUALITY_CAPA_8D_PRD_V1.0.md](QUALITY_CAPA_8D_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [QUALITY_NONCONFORMANCE_CLOSED_LOOP_PRD_V1.0.md](QUALITY_NONCONFORMANCE_CLOSED_LOOP_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [QUALITY_REWORK_PRODUCTION_RELEASE_PRD_V1.0.md](QUALITY_REWORK_PRODUCTION_RELEASE_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [REPAIR_PARTS_COST_DOWNTIME_PRD_V1.0.md](REPAIR_PARTS_COST_DOWNTIME_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SALES_ORDER_ATP_CTP_PROMISE_PRD_V1.0.md](SALES_ORDER_ATP_CTP_PROMISE_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SALES_ORDER_DELIVERY_OTIF_PRD_V1.0.md](SALES_ORDER_DELIVERY_OTIF_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SALES_ORDER_DRIVEN_HAPPY_PATH_PRD_V1.0.md](SALES_ORDER_DRIVEN_HAPPY_PATH_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SHOPFLOOR_DISPATCH_TERMINAL_PRD_V1.0.md](SHOPFLOOR_DISPATCH_TERMINAL_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md](SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md) | 部分验证 | 见 ACC-SUB-01；权限 SQL 与真实浏览器实测待执行 |
| [SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md](SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md) | 部分验证 | 见 ACC-SUBMAT-01；权限 SQL 与真实浏览器实测待执行 |
| [SUPPLIER_PURCHASE_OTIF_IMPACT_PRD_V1.0.md](SUPPLIER_PURCHASE_OTIF_IMPACT_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SUPPLIER_QUALIFICATION_PPAP_AVL_PRD_V1.0.md](SUPPLIER_QUALIFICATION_PPAP_AVL_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [SUPPLIER_QUALITY_MANAGEMENT_PRD_V1.0.md](SUPPLIER_QUALITY_MANAGEMENT_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |
| [WORKFORCE_QUALIFICATION_ROSTER_ACCESS_PRD_V1.0.md](WORKFORCE_QUALIFICATION_ROSTER_ACCESS_PRD_V1.0.md) | 待逐项核对 | 补需求编号、代码入口、异常及跨模块验收 |

## 4. 执行入口

从后端仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe scripts/validate_project_acceptance.py --profile offline
.\.venv\Scripts\python.exe scripts/validate_project_acceptance.py --profile focused
.\.venv\Scripts\python.exe scripts/validate_project_acceptance.py --profile full --include-frontend
```

- `offline`：仓库静态基线和选定单元/HTTP 权限测试；不运行 `backend/conftest.py` 的完整应用启动，不依赖未提交的 Compose 私有环境文件。
- `focused`：offline + 箱托交付 + ECO/权限 SQL + HTTP/MySQL 分页 + ORM 分页 + 包装回滚；只代表本批范围通过。
- `full`：保留现有全域验收脚本；本轮未全量执行。旧脚本不统一保证只读，运行前应使用专用验收环境。
- `--skip-mysql` 为 offline 的兼容别名，不再误跑其余 MySQL/Redis 依赖检查。
- `--list` 仅展示计划；`--timeout` 为每条命令的超时秒数。
- 前端验收改用本仓库 `frontend`，不再构建旁边的另一份项目；需在该目录独立安装依赖。

## 5. 验证边界与待办

本轮不等于整项目验收完成。完整登录/JWT/Redis 中间件、数据权限、审批职责分离、所有 PRD 逐项核对、Alembic 干净库全量升级回滚、MySQL 多连接竞争和浏览器端到端仍需后续验证。HTTP/MySQL 脚本使用事务夹具，finally 无条件回滚；MySQL 自增序列出现空号不属于遗留业务数据。

本轮本地证据：41 项选定测试通过；HTTP/MySQL 客户和 BOM 非空页、空页、非法分页参数通过；ORM 分页与包装 MySQL 回滚通过；两份工作流 YAML 可解析，CI 目标表外键闭包与 MySQL DDL 可编译。未取得 GitHub Actions 运行结果，未运行前端构建或 full 全域验收。
