# ERP + MOM 统一单账本内核（`erp_kernel`）PRD V1.0

- **插件路径**：后端 `backend/plugin/erp_kernel` ｜ 前端 `frontend/apps/web-antdv-next/src/plugins/erp-kernel`
- **接口前缀**：`/api/v1/erp/kernel`（全接口强制 JWT + `RequestPermission('erp:kernel:*')` + RBAC）
- **当前迁移头**：`z6k9m2p4r7s8`（基于 `y5r8c0n2v4p6`、`x4k7m9p1r3s5` 增量演进）
- **适用场景**：离散制造（如电池顶盖、壳体、电机定子铁芯等）——贵重主材正领料、辅料/包材线边仓倒冲、冲压边角料过磅回收、零在制结案与财务自动出表。

---

## 1. 背景与核心设计思想

传统中小制造企业采用“**金蝶 ERP + 独立 MES/MOM**”双系统异步拼装模式，月底最常见的事故是**“在制（WIP）对不上”**：异步接口卡单、跨月延迟、绕过系统手工改单、报废/边角料口径不一致，导致两本账长期劈叉。

`erp_kernel` 借鉴 **SAP S/4HANA** 的三大核心骨架，配合 **ATL 三层逻辑边界（WMS/线边 → MES → 总账）**，在**同一套数据库强事务**内落盘实物账与财务账：

1. **统一库位抽象（含虚拟 WIP 库位）**：仓库、线边仓、工单在制位（`WIP:<WO_NO>`）、边角废料库、外部供应商/客户、生产转化位与报废位全部统一为 `erp_kernel_location`。
2. **统一移动类型引擎（Movement Type）**：禁止业务代码直接改库存余额，所有物流动作必须通过成对可红冲的移动类型过账（`101/102`、`109/110`、`261/262`、`311/312`、`531/532`、`551/552`、`601/602`）。
3. **自动科目矩阵（Mini-OBYC）+ 统一日记账（Mini-ACDOCA）**：每笔事实流水 `erp_kernel_stock_wip_ledger` 在同一事务内按“移动类型 + 物料估值类”自动生成借贷平衡的 `erp_kernel_universal_journal` 分录。**FI（外账总账）与 CO（工单成本）同源零对账。**

---

## 2. 四阶段能力闭环

### Phase 1：移动引擎、混合领料/倒冲、边角料与零在制结案
- **组织与账期隔离**：支持公司代码/工厂代码（`company_code`/`plant_code`）与会计期间锁（`OPEN`/`CLOSED`），关账期间禁止一切过账与红冲。
- **混合领料策略（`KernelBackflushProfile`）**：
  - `DIRECT`（正领料）：铝卷、硅钢卷等贵重主材按单发至 `WIP:<WO>`。
  - `BACKFLUSH_OP`（工序倒冲）：关键件（如防爆阀）按指定工序报工倒冲，支持 `require_lot_binding` 批次强绑定。
  - `BACKFLUSH_COMPLETE`（完工倒冲）：密封圈、吸塑盘、绝缘纸、扣片等辅料/包材按完工良品（及 `backflush_on_scrap` 计料报废）与损耗率自动扣减线边仓。
  - `OVERHEAD_EXPENSE`（通用耗材）：如冲压油，不走逐单倒冲，按期间制造费用归集。
- **缺料防负库存策略**：支持 `STRICT`（严控拦截）与 `BACKLOG`（挂起欠料队列并支持补拨 `311` 后一键补冲 `clear_backflush_backlog`）。
- **边角料回收（`531/532`）**：将冲压余料从 `WIP:<WO>` 过磅移入 `OFFCUT` 库位（`Dr 1409 / Cr 5001`），直接冲减工单实际材料成本。
- **零在制结案门禁（`settle_work_order`）**：强制校验工单 `WIP:<WO>` 所有物料余额为 `0` 且无未清 `PARTIAL_BACKLOG`，归集实际材料、废料冲减、人工制造费与价差/量差，自动将 `5001` 结清至差异科目（`5201`/`5202`）。
- **不可变红冲（`reverse_movement`）**：禁止删除历史流水；支持幂等重放、禁止二次红冲或红冲反转记录、拦截已开票/已入有效对账单的流水红冲。

### Phase 2：月结往来对账、三单匹配、`2202` 暂估核销与多对多核销
- **月结对账单（`KernelReconciliationStatement`）**：支持按供应商/客户拉取周期内未对账流水（严格过滤 `partner_code` 并排除 `BOOTSTRAP` 初始库存），确认/作废状态机闭环。
- **明细级三单匹配与自动冲暂估（`KernelPartnerInvoice`）**：
  - AP 发票关联采购收货 `source_ledger_id`，校验单价与累计开票数量（防超开/红冲/往来不符）；
  - 自动冲减 `2202 应付账款-暂估应付`，价差计入 `5202 采购价格差异`，进项税计入 `2221.01`，通过 `price_var = net_amt - prov_amt` 保证分录零尾差。
  - AR 发票记录 `1122 应收账款`、`6001 主营业务收入` 与 `2221.02 销项税额`。
- **暂估未开票报表（`stock_interim_report`）**：实时展示 `2202` 暂估应付待核销明细与总额（借鉴 Odoo Stock Interim 思路，免月初全量回冲）。
- **多对多收付款核销与账龄**：支持一笔收付款分配至多张发票或分次核销，并输出未到期、`1-30`、`31-60`、`61-90`、`>90` 天 5 档 AP/AR 账龄表。

### Track 1：现有 ERP / MES 同事务直写闭环与历史补录
- **同事务自动直写（`KernelAutoSyncService`）**：只要数据库中存在 `status='ACTIVE'` 的 `KernelOrg`，以下所有业务动作都在**同一个数据库事务**内直接写入 `erp_kernel_stock_wip_ledger` 和 `erp_kernel_universal_journal`——要么一起提交成功，要么一起回滚（彻底告别手工桥接漏单和跨系统异步掉单）：
  - `PurchasingService.create_receipt` → `101` 入库（含 `partner_code` / 采购单价 / 批次）；
  - `ProductionService.release_order` → 自动创建 `WIP:<WO_NO>` 虚拟在制库位；
  - `ProductionService.issue_material` → `261` 发料入在制；
  - `ProductionService.return_material` → `262` 退料出在制；
  - `ProductionService.report_completion` → 按 BOM 比例执行 `109` 完工出在制（含倒冲策略触发）+ `101` 成品入库（按实耗成本计价）；
  - `SalesService.create_shipment`（含 `HuShippingService` 整箱/扫托发货）→ `601` 结转销售成本；
  - `InventoryService.post_movement`（跨仓调拨）→ `311` 厂内调拨；
  - `InventoryService.post_adjustment` / `SCRAP` → `101` 盘盈 / `551` 报废盘亏。
- **幂等去重与期初对齐**：同事务直写复用 `BRIDGE:{org_id}:...` 幂等键，历史补录接口（`/bridge/purchase-receipts`、`/bridge/sales-shipments`、`/bridge/production-reports`）重复调用零重记；新增 `POST /bridge/sync-opening-balances` 支持期初库存一键对齐。
- **关账硬门禁**：一旦会计期间 `CLOSED`，现有采购收货/生产领退报工/销售发货同样会被 `FINANCE_PERIOD_CLOSED` 拦下并整事务回滚。

### Phase 4：三大分析报表、月结 5 项体检与自动结转损益（`4103`）
- **利润表（`GET /reports/income-statement`）**：汇总主营收入（`6001`）、主营成本（`6401`）、生产差异（`5201`）、采购价差（`5202`）、毛利、毛利率与净利润；自动排除 `CLO-*` 结转凭证，确保已关账期间仍可回看真实经营利润。
- **资产负债表（`GET /reports/balance-sheet`）**：按 `period.end_date` 截止日输出累计余额——资产类（含 `5001` 在制存货）、负债类（含 `5101` 已分配费用）、所有者权益类（含 `4103 本年利润`）与未结转损益，实时校验 `资产 = 负债 + 权益`。
- **工单成本与差异分析表（`GET /reports/work-order-variance`）**：逐单展示良品/报废/良率、净实际成本、产出标准成本、用量差异、价格差异、总差异与差异率。
- **月结 5 项体检（`GET /periods/{period_id}/close-check`）**：
  1. `TRIAL_BALANCE`（`BLOCKING`）：本期试算平衡校验；
  2. `OPEN_BACKFLUSH_BACKLOG`（`BLOCKING`）：截止期末无待补冲倒冲欠料；
  3. `DRAFT_STATEMENTS`（`WARNING`）：提醒未确认草稿往来对账单；
  4. `INVENTORY_GL_RECON`（`INFO`）：仓库/线边/废料明细估值 vs `1403+1405+1409` 总账余额对照；
  5. `OPEN_WIP_SNAPSHOT`（`INFO`）：结转下期的非零在制工单数与 `5001` 账面在制余额快照。
- **一键结转损益并关账（`POST /periods/{period_id}/close`）**：支持 `carry_forward_pnl: true`（默认开启），自动补齐 `4103 本年利润` 科目并生成 `CLO-<期间>-<随机码>` 结转凭证，将本期所有损益与差异科目清零结转至 `4103`，复核试算平衡后锁定账期。重复关账幂等不重记。

---

## 3. 核心数据表清单（18 张表）

| 域 | 表名 | 职责 |
|---|---|---|
| 基础与账期 | `erp_kernel_org`、`erp_kernel_period` | 组织/工厂主数据、会计期间与关账锁 |
| 库位与移动规则 | `erp_kernel_location`、`erp_kernel_movement_type` | 物理/虚拟库位、正反向成对移动类型定义 |
| 物流事实与余额 | `erp_kernel_stock_wip_ledger`、`erp_kernel_stock_wip_balance` | 不可变流水（含 `partner_code`/`partner_name`）、带版本乐观锁余额 |
| 科目与总账 | `erp_kernel_gl_account`、`erp_kernel_account_rule`、`erp_kernel_universal_journal` | 科目表（含 `4103`）、Mini-OBYC 矩阵、Mini-ACDOCA 统一日记账 |
| 倒冲与结案 | `erp_kernel_backflush_profile`、`erp_kernel_backflush_log`、`erp_kernel_wo_settlement` | 混合领料策略、倒冲与欠料日志、工单组织级唯一结算记录 |
| 对账与核销 | `erp_kernel_recon_statement`、`erp_kernel_recon_line`、`erp_kernel_partner_invoice`、`erp_kernel_partner_invoice_line`、`erp_kernel_payment_settlement`、`erp_kernel_settlement_allocation` | 月结对账单、明细级三单匹配发票、收付款与多对多核销 |

---

## 4. 并发安全与红线约束

1. **统一锁序**：`Org → Period → Payment/Ledger → Invoice/Balance`（多余额按 `(location_id, material_code, lot_no)` 排序锁定），杜绝 AB-BA 死锁。
2. **事务冲突映射**：自动将 MySQL `1062`/`1205`/`1213`/`3572` 及 PostgreSQL `23505`/`40P01`/`55P03`/`40001` 映射为可重试 HTTP `409 Conflict`。
3. **移动平均重算**：采购/完工 `101` 与红冲 `102`、`531/532` 同步重算目标/来源余额移动平均单价。
4. **权限与前端规范**：全部路由挂载 `DependsJwtAuth + RequestPermission('erp:kernel:*') + DependsRBAC`（`view`/`post`/`manage`/`settle`/`close`）。前端采用 `generateUuid` 生成幂等键，下拉检索统一配置 `option-filter-prop="label"`。

---

## 5. 核心 API 清单（`/api/v1/erp/kernel`）

| 分组 | 方法与路径 | 权限 | 说明 |
|---|---|---|---|
| 初始化与总览 | `GET /dashboard`、`POST /bootstrap-demo`、`GET /orgs`、`GET /locations`、`GET /movement-types`、`GET /accounts`、`GET /account-rules` | `view` / `manage` | 一键初始化铁芯/顶盖演示数据与基础主数据查询 |
| 移动与红冲 | `GET /balances`、`GET /ledger`、`POST /movements`、`POST /ledger/{id}/reverse` | `view` / `post` | 统一过账引擎、余额与不可变流水红冲 |
| 倒冲与边角料 | `GET/PUT /backflush-profiles`、`POST /backflush/report`、`GET /backflush/logs`、`POST /backflush/backlogs/{id}/clear`、`POST /offcuts/recover` | `view` / `manage` / `post` | 报工倒冲、欠料补冲与 `531` 废料回收 |
| 在制与结案 | `POST /wip-locations/ensure`、`GET /wip-summary`、`POST /wip/consume`、`GET/POST /settlements` | `view` / `post` / `settle` | 工单虚拟 WIP 位、完工出在制与零在制结案 |
| 往来对账核销 | `GET /recon/statements`、`POST /recon/statements/generate`、`POST /recon/statements/{id}/confirm|cancel`、`GET/POST /recon/invoices`、`GET/POST /recon/payments`、`GET/POST /recon/allocations`、`GET /recon/aging`、`GET /recon/stock-interim` | `view` / `post` / `settle` | 对账单、三单匹配、`2202` 暂估与账龄 |
| 单据桥接 | `POST /bridge/purchase-receipts`、`POST /bridge/sales-shipments`、`POST /bridge/production-reports` | `post` | 遗留 ERP/MES 幂等入账 |
| 报表与月结 | `GET /journal`、`GET /trial-balance`、`GET /reports/income-statement`、`GET /reports/balance-sheet`、`GET /reports/work-order-variance`、`GET /periods/{id}/close-check`、`POST /periods/{id}/close` | `view` / `close` | 三大经营报表、月结 5 项体检与 `4103` 自动结转关账 |

---

## 6. 验收与验证边界

- **离线单测**：`backend/tests/plugin/erp_kernel/test_erp_kernel_plugin.py`、`test_erp_kernel_bridge.py`（已纳入 `validate_project_acceptance.py --profile offline`）。
- **真实 MySQL 事务回滚验收**：`scripts/validate_erp_kernel_mysql.py`（已纳入 `focused` 与 `full` 验收矩阵），覆盖初始化、倒冲欠料补冲、边角料回收、零在制结案、AP 对账三单匹配/付款核销、三大报表、月结体检与 `4103` 自动结转损益关账。
- **迁移头验证**：`scripts/validate_migration_head.py`（当前 `head = z6k9m2p4r7s8`）。
- **边界说明**：当前 `erp_kernel` 处于独立单账本内核阶段；与旧 `finance` 模块的自动凭证双写统一、在线 Redis 权限扫描与真实浏览器端到端压测待后续按需推进。
