# ERP + MES 全局实施总览与验收台账 V1.0（Batches 1–12 + 单账本内核）

> 更新日期：2026-12-29 | 归属仓库：`fastapi_best_architecture` | 当前 Alembic Head：`i7s0n3w6k9p2`

---

## 1. 全量交付里程碑（Batches 1–12 + `erp_kernel` + 4-Agent 深度审查 + Wave 1 P2 加固）

| 批次 / 模块 | 核心交付 | Alembic 版本 | 验收证据 |
| --- | --- | --- | --- |
| **批次 1：整箱分配与扫码发货复核** | `HU` 拣配、扫码复核、统一出库门禁、客户签收追溯（[HU_PICKING_SHIPMENT_PRD_V1.0.md](HU_PICKING_SHIPMENT_PRD_V1.0.md)） | 已入库 | 离线 + MySQL 回滚 + 前端构建通过 |
| **批次 2：组托/拆托与扫托交付** | 完整托展开、成员快照、竞争防护与客户签收追溯（[PALLET_GROUP_SCAN_DELIVERY_PRD_V1.0.md](PALLET_GROUP_SCAN_DELIVERY_PRD_V1.0.md)） | 已入库 | 离线 + MySQL 回滚 + 前端构建通过 |
| **批次 3：ECO 工程变更** | 审批分离、提交冻结、BOM/工艺/计划原子发布、旧工单/MRP 影响确认（[ENGINEERING_CHANGE_ECO_PRD_V1.0.md](ENGINEERING_CHANGE_ECO_PRD_V1.0.md)） | 已入库 | 376 项测试 + MySQL 并发/回滚通过 |
| **单账本内核 Phase 1–4 + 同事务直写闭环** | `erp_kernel` 18 张表、混合正领/倒冲/边角料、往来对账与核销、三大报表、`4103` 结转、`KernelAutoSyncService` 同事务原子直写（[ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md](ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md)） | `z6k9m2p4r7s8` | `validate_erp_kernel_mysql.py`、`validate_unified_closed_loop_mysql.py` 通过 |
| **批次 4：电子作业指导书（eSOP）+ 首件放行（FAI）** | 版本互斥、下达冻结快照、操作员确认、首件审批/SoD、`Execution`/`Shopfloor` 双入口拦截（[ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md](ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md)） | `a7e9s2o4p6f8` | `test_esop_fai.py`、`validate_esop_fai_mysql.py` 通过 |
| **批次 5：委外加工闭环（Subcontracting）** | 供应商保管库存守恒、SQM 准入、加工费暂估 `Dr 5001 / Cr 2202`、零余料结案、同事务直写 `erp_kernel`（[SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md](SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md)） | `b8s3u5b7c9n1` | `test_subcontracting.py`、`validate_subcontracting_mysql.py` 通过 |
| **批次 6：采购询比价 RFQ 与比价定点** | 6 张业务表、多版本报价归档、跨币种/单位标准化比价、SQM/OTIF/AVL 联合准入、强制依据定点快照、分批转 PO（[PURCHASING_RFQ_QUOTATION_PRD_V1.0.md](PURCHASING_RFQ_QUOTATION_PRD_V1.0.md)） | `c9r4f6q8a2b3` | `test_rfq.py`、`validate_rfq_mysql.py` 通过 |
| **批次 7：替代料审批、MRP 缺料缓解与实际投料追溯** | 3 张业务表 + `mes_material_issue_line.substitute_approval_id`、单向替代与 SoD 审批、客户/质检/效期门禁、MRP 共享池防重用、工单冻结、实际领耗与 `erp_kernel` 同步（[SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md](SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md)） | `d2s5u8b3m6n9` | `test_substitute_material.py`、`validate_substitute_material_mysql.py` 通过 |
| **批次 8：巡检控制计划、过程采样与 SPC 异常处置** | 4 张 SPC 表、规格限/控制限分离、逐样本子组、样本不足诚实拦截、Shewhart Xbar-R/I-MR 与 Cp/Cpk、失控自动触发 QUALITY Andon（[IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md](IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md)） | `e3s6p9c4q7r2` | `test_spc.py`、`validate_spc_mysql.py` 通过 |
| **批次 9：设备/电子秤数据接入、生产事件与 OEE 对账** | 3 张 IoT 表、采集点字段映射、双时间戳原始留痕、严格幂等重放、计数器重置/乱序/补发识别、设备计数 vs 人工报工差异核销（[IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md](IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md)） | `f4i7o0t5d8e3` | `test_iot_device.py`、`validate_iot_device_mysql.py` 通过 |
| **批次 10：制造报价、成本估算、转销售订单与实际毛利回看** | 2 张客户报价/阶梯表、BOM/工艺/外协/制造费用快照、修订作废旧版、SoD 审批、阶梯价转 SO、实际毛利差异回看（[MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md](MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md)） | `g5q8u1o6t9m4` | `test_manufacturing_quotation.py`、`validate_manufacturing_quotation_mysql.py` 通过 |
| **批次 11：工位/机台扫码上料闭环（Phase 1+2）** | 3 张新表 + `mes_material_consumption.feeding_id`、6 重防错门禁、FIFO 跨卷自动扣料、`BACKFLUSH_OP` 自动联动与零双扣、换卷 `splice`、尾料 `unload`/`262`、跨工单转挂 `262+261` 双单闭环、IoT 低料脉冲预警（[SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md](SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md)） | `h6f9e2d5c8a1` | `test_material_feeding.py`、`validate_material_feeding_mysql.py` 通过 |
| **全仓 4-Agent 深度审查 + Wave 1 P2 加固** | 4 域并行独立审查 + P0/P1/P2 全量闭环修复（详见 [FULL_REPO_CODE_REVIEW_REPORT_V1.0.md](FULL_REPO_CODE_REVIEW_REPORT_V1.0.md)） | `h6f9e2d5c8a1` | `test_p0_p1_fixes.py`、`test_wave1_p2_hardening.py` 通过 |
| **批次 12：单件 SN 过站防跳站与关键件一对一装配绑定追溯** | 3 张新表（`mes_wip_serial_unit` / `mes_wip_serial_pass_log` / `mes_wip_keypart_binding`）、赋码上限与防重、按序锁站防跳站防重幂等、关键件 1:1 SN 与批次门禁、`TraceRelation` 同步、NG 冻结/返工回流/换件留痕与 HU 反查（[SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md](SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md)） | `i7s0n3w6k9p2` | `test_serial_wip_genealogy.py`、`validate_serial_wip_mysql.py` 通过 |

---

## 2. 综合验收基线指标（2026-12-29）

- **离线核心验收套件**：`435 passed, 0 failed`（`validate_project_acceptance.py --profile offline`）。
- **Alembic 增量迁移链**：12 个 2026-12 增量迁移脚本全部纳入版本控制并完成 MySQL 8 `upgrade -> downgrade -> upgrade` 往返验证，当前 `head = i7s0n3w6k9p2`。
- **MySQL 8 真实库事务回滚验证**：11 套新模块与内核回滚脚本 100% 通过且零测试数据残留。
- **前端工程与双目录镜像**：`1,289` 份受检文件 `mismatches=0`，`vue-tsc --noEmit --skipLibCheck` 退出码 `0`，Vite 生产构建 `9,498 modules` 退出码 `0`。
- **文档总目录完整性**：[README.md](README.md) 索引 `missing=0, broken=0`。
