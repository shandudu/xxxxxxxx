# 工位/机台扫码上料、工序级 BOM 防错与报工自动消耗闭环 PRD V1.0

更新日期：2026-12-29 | 状态：已实现并验收（批次 11 · Alembic `h6f9e2d5c8a1`） | 归属插件：`production`（联动 `operation_material` / `scheduling` / `bom` / `trace` / `equipment` / `erp_kernel`） | 接口前缀：`/api/v1/mes/feeding` | Alembic 版本：`h6f9e2d5c8a1`

---

## 1. 业务背景、现状差距与六大设计铁律

### 1.1 现状能力与车间真实差距

本平台目前已落地「工序级 BOM 分配方案（`operation_material`）」、「统一单账本内核（`erp_kernel`）」及以下两种并行耗料样式：

| 既有样式 | 已实现链路 | 适用场景 | 现存车间实操差距 |
| --- | --- | --- | --- |
| **样式 1：MES 正领 + 手动登记消耗** | 仓库 `issue_material`（同事务写 `261` 入工单 WIP）→ 工序 `ProductionExecutionService.start` → 手动调用 `consume` 校验 `WorkOrderMaterialAllocation` 并写 `mes_material_consumption` → 工单 `report_completion` 同事务写 `109` 核销与 `101` 成品入库 | 硅钢卷、铝卷等高价值主材 / 强批次追溯物料 | 缺少「**料卷/料箱挂载到机台料槽（Feeding）**」这一层物理在机池；操作员无法扫料防错挂料，报工时仍需手动登记各批次消耗量，且不支持换卷接续与低料预警 |
| **样式 2：`erp_kernel` 线边仓 311 + 自动倒冲** | 大仓 `311` 调拨至线边仓（如 `LS-STAMP-01`）→ 工单 `report_completion` 经 `KernelAutoSyncService.on_production_report` 自动触发 `ErpKernelService.report_and_backflush` 倒冲（`BACKFLUSH_COMPLETE`） | 密封圈、扣片、绝缘纸、吸塑盘等高频标准件/包材 | 内核 `report_and_backflush` 已支持 `BACKFLUSH_OP`（按 `operation_code` 工序级倒冲与 `require_lot_binding`），但 `ProductionExecutionService.complete` **尚未自动串联调用** |

在冲压连卷（铁芯/壳体）、顶盖装配（防爆阀/密封圈）及锂电结构件产线中，操作员的实际动作是：**扫工位/料槽 → 扫料卷/料箱/HU 条码防错挂料 → 持续报工或设备计数时自动按 FIFO 扣减在机余量 → 低料报警换卷 → 余料扫码卸料或转挂下一工单**。本 PRD 旨在补齐这一层车间现场闭环，将既有样式 1 与样式 2 升级为统一的「**仓 → 线边 → 机台料位 → 报工自动扣料 → 财务 WIP 核销**」全链路。

### 1.2 六大设计铁律

1. **账实同事务守恒**：任何影响库存或工单 WIP 的上下料/自动扣料/退料/转挂动作，必须在同一个 SQLAlchemy 事务内联动 `inventory_service` 与 `erp_kernel` 过账，禁止异步队列造成月底 MES 与 ERP 在制差。
2. **工序级 BOM 硬防错**：上料挂槽必须严格匹配当前工单工序冻结快照（`WorkOrderMaterialAllocation` 或 `WorkOrderMaterialRequirement.work_order_operation_id`），错工序、错物料、未审批替代料一律硬拦截。
3. **FIFO 与换卷无缝接续**：同一料槽允许按挂料顺序排队多卷/多箱（`ACTIVE` + `QUEUED`），报工扣料按 `fifo_seq` 严格先入先出扣减；前卷归零自动切为 `DEPLETED` 并激活下一卷接续。
4. **零重复扣减铁律**：同一工单工序内的物料必须互斥归属且仅通过唯一路径扣除——**在机挂料自动消耗（`AUTO_CONSUME`）、工序级倒冲（`BACKFLUSH_OP`）、完工级倒冲（`BACKFLUSH_COMPLETE`）三者严禁对同一物料重复扣减**。
5. **全链路批次追溯（Genealogy）**：每次自动扣料均落盘 `mes_material_consumption`（绑定 `feeding_id` 与真实 `lot_id`）及 `mes_feeding_transaction`，支持从成品批次反查至具体工位、料槽、挂料卷号与替代料审批单。
6. **尾料可卸可退与跨工单双单闭环**：尾料卸料按来源路径精确释放或退回；跨工单转挂正领物料时，必须同事务完成旧工单 `262` 退料 + 新工单 `261` 领料双单闭环，严禁跨工单串账。

---

## 2. 端到端业务流程与四种物料消耗模型对照

### 2.1 全链路闭环流程

```mermaid
flowchart TD
    WH["主原料仓 (WH-RAW)"] -->|"正领 261 (主材/强追溯)"| ISS["工单领料行 (mes_material_issue_line)"]
    WH -->|"调拨 311 (只变库位不动WIP)"| LS["线边仓 (LS-STAMP-01)"]

    ISS -->|"来源: ISSUE_LINE"| SCAN["工位终端扫码上料 (6 重防错门禁)"]
    LS -->|"来源: LINE_SIDE_STOCK"| SCAN

    SCAN --> SLOT["机台在机料位池 (mes_station_material_feeding)"]
    SLOT -->|"队列排队 (QUEUED -> ACTIVE)"| EXEC["工序完工报工 (ProductionExecutionService.complete)"]

    EXEC -->|"存在在机挂料"| FIFO["按 fifo_seq 自动扣料 (AUTO_CONSUME)"]
    FIFO --> CONS["写 mes_material_consumption + mes_feeding_transaction"]
    FIFO -->|"余料不足"| SHORT["STRICT 硬拦截 或 欠料 + MATERIAL Andon"]

    EXEC -->|"无挂料且配置 BACKFLUSH_OP"| BFOP["同事务调用 report_and_backflush (operation_code)"]
    BFOP --> WIP["工单 WIP 虚拟库位"]
    CONS --> WIP

    SLOT -->|"老卷用尽"| SPLICE["换卷接续 (SPLICE -> DEPLETED)"]
    SLOT -->|"工单结束余料"| UNLOAD["尾料卸料 (UNLOAD / 262 退仓)"]
    SLOT -->|"余料转下工单"| XFER["跨工单转挂 (262 退旧 + 261 领新)"]

    EXEC -->|"末序完工 / 工单报工"| RPT["report_completion (109 核销 + 101 成品入库)"]
    RPT -->|"跳过已扣挂料与 BACKFLUSH_OP"| BFC["仅执行 BACKFLUSH_COMPLETE 剩余物料"]
```

### 2.2 四种物料消耗模型对照表

| 物料类别 | 典型示例 | `erp_kernel` 策略 | 备料动作（仓 → 现场） | 上料动作（机台） | 扣料触发时机 | 财务 / WIP 凭证 |
| --- | --- | --- | --- | --- | --- | --- |
| **高价值主材 / 卷料** | 硅钢卷、铝卷、铜排 | `DIRECT` | 正领出库 `issue_material`（大仓 → 工单 WIP） | 扫工位槽位 + 扫卷号挂料（`source_mode=ISSUE_LINE`） | 工序完工报工 `complete` 自动按 FIFO 扣减 `feeding`（不再手填消耗） | 领料时 `261`（`Dr 5001 / Cr 1403`）；完工报工按耗料比例 `109` 核销 + `101` 入成品 |
| **关键外购件（强批次）** | 防爆阀、极柱、贴片芯片 | `BACKFLUSH_OP`（`require_lot_binding=true`） | `311` 调拨至线边仓 | 扫工位槽位 + 扫批次/箱号挂料（`source_mode=LINE_SIDE_STOCK`） | 工序完工报工 `complete`：优先按在机 `feeding` FIFO 扣料并同步 `261`（携带真实 `lot_no`）；无挂料槽位则按报工传入 `component_lots` 走 `report_and_backflush(operation_code)` | 调拨 `311` 不动凭证；工序报工过 `261`（`Dr 5001 / Cr 1403`） |
| **标准小件 / 包材** | 密封圈、扣片、绝缘纸、吸塑盘 | `BACKFLUSH_COMPLETE` | `311` 调拨至线边仓 | 免扫码挂料（可选配置料槽监控低料） | 工单总完工报工 `report_completion` 自动倒冲（跳过已被挂料或 `BACKFLUSH_OP` 扣除的物料） | 报工同事务 `261` 进 WIP → `109` 核销 → `101` 入成品 |
| **通用耗材 / 辅料** | 冲压油、抹布、劳保、助焊剂 | `OVERHEAD_EXPENSE` | 领用出库计入制造费用 / 成本中心 | 免挂料 | 不挂工单、不进 BOM 倒冲，按期间费用分摊 | 领用时直接计入费用科目 |

---

## 3. 数据模型设计（3 张新表 + 1 个轻量可空列）

所有新模型均遵循仓库 SQLAlchemy `MappedAsDataclass` 规范（**必填字段在前、带 `default=` 字段在后**），基于当前 Alembic 头 `g5q8u1o6t9m4` 编写增量迁移（**严禁执行 `fba init`**）。

### 3.1 `mes_workstation_feeder_slot`（工位/机台料槽配置）

定义某工位/设备上有哪些物理上料槽位（如「1#冲床-左放卷轴」「顶盖装配台-防爆阀振动盘」）。

| 字段 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `id` | `BIGINT` (`id_key`) | 主键，`init=False` |
| `workstation_id` | `BIGINT` | 必填，FK → `mes_workstation.id` |
| `slot_code` | `VARCHAR(80)` | 必填，唯一约束 `uk_mes_feeder_slot_code(workstation_id, slot_code, deleted)` |
| `slot_name` | `VARCHAR(150)` | 必填，料槽展示名称 |
| `equipment_id` | `BIGINT NULL` | 可空，关联 `mes_equipment.id` |
| `allowed_material_id` | `BIGINT NULL` | 可空，限定专用料（空表示动态按工单工序校验） |
| `allow_multiple_lots` | `BOOLEAN` | 默认 `true`；为 `true` 时支持 `QUEUED` 队列排队换卷 |
| `shortage_policy` | `VARCHAR(20)` | `STRICT` / `BACKLOG`，默认 `STRICT`（未覆盖时继承 `erp_kernel_backflush_profile`） |
| `low_stock_threshold` | `NUMERIC(18,6)` | 默认 `0`；在机余量 ≤ 阈值时触发低料预警（可选自动抛 `MATERIAL` Andon） |
| `status` | `VARCHAR(20)` | `ACTIVE` / `DISABLED`，默认 `ACTIVE` |
| `remark` | `TEXT NULL` | 备注 |

### 3.2 `mes_station_material_feeding`（机台在机料位池）

记录每一卷/每一箱物料挂载在哪个工位料槽、服务于哪个工单工序、剩余多少可用量。

| 字段 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `id` | `BIGINT` (`id_key`) | 主键，`init=False` |
| `feeding_no` | `VARCHAR(100)` | 必填，唯一约束 `uk_mes_feeding_no(feeding_no, deleted)` |
| `workstation_id` | `BIGINT` | 必填，FK → `mes_workstation.id` |
| `feeder_slot_id` | `BIGINT` | 必填，FK → `mes_workstation_feeder_slot.id` |
| `work_order_id` | `BIGINT` | 必填，FK → `mes_work_order.id` |
| `work_order_operation_id` | `BIGINT` | 必填，FK → `mes_work_order_operation.id` |
| `requirement_id` | `BIGINT` | 必填，FK → `mes_work_order_material_requirement.id` |
| `material_id` | `BIGINT` | 必填，实际挂载物料（替代料时为替代料 ID） |
| `source_mode` | `VARCHAR(30)` | 必填，`ISSUE_LINE`（正领已入 WIP）或 `LINE_SIDE_STOCK`（线边仓待扣） |
| `loaded_quantity` | `NUMERIC(18,6)` | 必填，挂料初始数量（大于 0） |
| `consumed_quantity` | `NUMERIC(18,6)` | 默认 `0`，累计自动/人工消耗数量 |
| `unloaded_quantity` | `NUMERIC(18,6)` | 默认 `0`，累计卸料/转出数量 |
| `remaining_quantity` | `NUMERIC(18,6)` | 默认 `loaded_quantity`，强不变量：`loaded = consumed + unloaded + remaining` |
| `fifo_seq` | `BIGINT` | 必填，同料槽同需求单调递增序号，用于 FIFO 扣料排序 |
| `status` | `VARCHAR(20)` | `QUEUED` / `ACTIVE` / `DEPLETED` / `UNLOADED`，索引 `(workstation_id, work_order_operation_id, status)` |
| `loaded_at` | `DATETIME` | 必填，挂料时间 |
| `issue_line_id` | `BIGINT NULL` | 可空，当 `source_mode=ISSUE_LINE` 时必填，FK → `mes_material_issue_line.id` |
| `line_side_location_id` | `BIGINT NULL` | 可空，当 `source_mode=LINE_SIDE_STOCK` 时必填，指向线边仓 `KernelLocation.id`（不加跨插件强外键） |
| `lot_id` | `BIGINT NULL` | 可空，批次追溯 FK → `mes_material_lot.id` |
| `substitute_approval_id` | `BIGINT NULL` | 可空，索引；替代料审批单 ID（`WorkOrderSubstituteApproval.id`，不加跨插件强外键） |
| `carrier_barcode` | `VARCHAR(120) NULL` | 可空，料卷/料箱/HU 条码；同条码未处于 `DEPLETED`/`UNLOADED` 时防重复挂料 |
| `loaded_by` | `BIGINT NULL` | 可空，上料操作员 ID |
| `depleted_at` | `DATETIME NULL` | 可空，耗尽时间 |
| `unloaded_at` | `DATETIME NULL` | 可空，卸料时间 |
| `remark` | `TEXT NULL` | 备注 |

### 3.3 `mes_feeding_transaction`（不可变上下料与扣料流水）

| 字段 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `id` | `BIGINT` (`id_key`) | 主键，`init=False` |
| `tx_no` | `VARCHAR(100)` | 必填，唯一约束 `uk_mes_feeding_tx_no(tx_no, deleted)` |
| `feeding_id` | `BIGINT` | 必填，FK → `mes_station_material_feeding.id` |
| `tx_type` | `VARCHAR(30)` | 必填：`LOAD` / `AUTO_CONSUME` / `MANUAL_ADJUST` / `UNLOAD` / `SPLICE` / `TRANSFER_OUT` / `TRANSFER_IN` |
| `quantity_delta` | `NUMERIC(18,6)` | 必填，正数为增（挂入/转入），负数为减（扣料/卸出/转出） |
| `before_remaining` | `NUMERIC(18,6)` | 必填，变更前余量 |
| `after_remaining` | `NUMERIC(18,6)` | 必填，变更后余量 |
| `idempotency_key` | `VARCHAR(180)` | 必填，唯一约束 `uk_mes_feeding_tx_idem(idempotency_key)` |
| `execution_id` | `BIGINT NULL` | 可空，关联 `mes_production_execution.id` |
| `consumption_id` | `BIGINT NULL` | 可空，关联 `mes_material_consumption.id` |
| `stock_transaction_id` | `BIGINT NULL` | 可空，关联 `mes_stock_transaction.id`（退料/转挂时记录） |
| `related_feeding_id` | `BIGINT NULL` | 可空，换卷或转挂的对端 `feeding_id` |
| `reason_code` | `VARCHAR(60) NULL` | 可空，超耗修正/人工卸料原因码 |
| `operator_id` | `BIGINT NULL` | 可空，操作员 ID |
| `occurred_at` | `DATETIME` | 必填，业务发生时间 |
| `remark` | `TEXT NULL` | 备注 |

### 3.4 既有表最小扩展：`mes_material_consumption`

- 仅新增**可空索引列** `feeding_id: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)`，索引名 `idx_mes_material_consumption_feeding`。
- **不添加跨插件外键约束**，确保既有历史记录、手动 `consume` 入口与部分建表的 SQLite 离线单测零破坏兼容。

---

## 4. 六重扫码上料防错校验与报工自动扣料算法

### 4.1 六重扫码上料防错门禁（`precheck` 与 `load` 共用）

| 序号 | 校验维度 | 校验逻辑（服务端强校验，非仅前端提示） | 错误码 |
| --- | --- | --- | --- |
| 1 | **工序级 BOM 快照匹配** | 校验物料属于目标工单需求 `requirement_id`；若存在 `WorkOrderMaterialAllocation`，校验 `(requirement_id, work_order_operation_id)` 命中冻结分配；否则校验 `requirement.work_order_operation_id in (None, current_op_id)`；工位 `work_center_id` 须匹配工序工作中心 | `FEEDING_OPERATION_BOM_MISMATCH` / `FEEDING_WORK_CENTER_MISMATCH` |
| 2 | **替代料审批与额度门禁** | 当扫码物料 ≠ 需求原物料时，必须传入或自动匹配已生效（`ACTIVE`）的 `WorkOrderSubstituteApproval`，且本次挂料量 + 已挂未退/已耗量 ≤ `approved_substitute_quantity` | `FEEDING_SUBSTITUTE_NOT_APPROVED` / `FEEDING_SUBSTITUTE_QUOTA_EXCEEDED` |
| 3 | **批次质量、效期与冻结门禁** | 若提供 `lot_id`/`lot_no`：批次物料须与实际物料一致、`status == ACTIVE`、`quality_status == PASS`、未过有效期 `expiry_date`、且不存在生效中的 `LotQualityHold` 质量冻结记录 | `FEEDING_LOT_MATERIAL_MISMATCH` / `FEEDING_LOT_QUALITY_INVALID` / `FEEDING_LOT_EXPIRED` / `FEEDING_LOT_ON_HOLD` |
| 4 | **来源可用余量守恒** | `ISSUE_LINE`：`loaded_quantity` ≤ 领料行可用量（`quantity - returned_quantity - 已消耗未挂料 - 在机未耗挂料`）；`LINE_SIDE_STOCK`：校验线边仓 `KernelStockWipBalance` 可用量 ≥ `loaded_quantity` | `FEEDING_QTY_EXCEEDS_AVAILABLE_SOURCE` |
| 5 | **槽位状态与物料限制** | 料槽必须 `ACTIVE`；若配置了 `allowed_material_id`，扫码物料须一致；若 `allow_multiple_lots == false` 且槽位已有 `ACTIVE` 挂料，禁止重复挂入 | `FEEDING_SLOT_DISABLED` / `FEEDING_SLOT_MATERIAL_RESTRICTED` / `FEEDING_SLOT_OCCUPIED` |
| 6 | **重复条码防重挂** | 若传入非空 `carrier_barcode`（料卷/料箱/HU 条码），校验全局不存在同条码处于 `ACTIVE` 或 `QUEUED` 的记录（除非同一工单同一料槽幂等重放） | `FEEDING_CARRIER_ALREADY_MOUNTED` |

### 4.2 报工自动扣料算法与 `BACKFLUSH_OP` 联动

挂钩点：`ProductionExecutionService.complete`（`ShopfloorService.complete_dispatch` 内部已复用该服务，无需分叉逻辑）。在**同一数据库事务**中依次执行：

1. **查询本工序物料需求范围**：锁定当前 `WorkOrderOperation` 对应的所有 `WorkOrderMaterialRequirement` 及 `WorkOrderMaterialAllocation` 快照。
2. **计算每项需求本次应耗标准量**：
   - 若存在 `WorkOrderMaterialAllocation`，该工序单件定额 = `allocation.planned_quantity / order.planned_quantity`；否则 = `requirement.required_quantity / order.planned_quantity`。
   - 计耗基准量：`consume_base_qty = good_qty + (scrap_qty if backflush_on_scrap else 0)`。
   - 理论应耗原物料等效量：`required_equiv = round6(consume_base_qty * unit_quota)`（单耗中已含 BOM 损耗率 `loss_rate` 与固定损耗 `fixed_loss_qty` 摊销；如需显式按线边策略配置损耗系数，优先取 `KernelBackflushProfile.scrap_rate`）。
   - 记录本次已处理需求集合 `handled_material_codes: set[str]`，供后续防重复扣减使用。
3. **分支 A：存在在机挂料（`ACTIVE` / `QUEUED`）→ 自动 FIFO 扣减**：
   - 按 `order_by(fifo_seq.asc(), id.asc())` 逐笔加行锁（`SELECT ... FOR UPDATE`）读取该工序该需求下的在机料位池；
   - 若当前料位为替代料（`substitute_approval_id` 非空），按 `conversion_ratio_snapshot` 将剩余待扣原物料等效量换算为替代料实扣量：`actual_take = min(feeding.remaining_quantity, round6(need_equiv * ratio))`；
   - 更新 `feeding.consumed_quantity += actual_take`、`feeding.remaining_quantity -= actual_take`；若 `remaining_quantity == 0`，自动置 `status = DEPLETED`、`depleted_at = now`，并顺次将同槽位首个 `QUEUED` 记录提升为 `ACTIVE`；
   - 写入 `mes_material_consumption`（携带 `feeding_id`、`issue_line_id`、`lot_id`、真实 `material_id`）及 `mes_feeding_transaction(tx_type='AUTO_CONSUME', idempotency_key=f'EXEC_CONSUME:{execution.id}:{feeding.id}')`；
   - 若 `source_mode == 'LINE_SIDE_STOCK'`，同事务向 `erp_kernel` 过账 `261`（`from=line_side_location_id`, `to=wip_loc`, `lot_no=真实批次`, `work_order_no=order.work_order_no`, `operation_code=op_code`）；
   - 若 `source_mode == 'ISSUE_LINE'`，因领料时已过账 `261` 进 WIP，**严禁重复过账 `261`**，仅更新替代料消耗统计与 `mes_material_consumption`；
   - 若扣除后 `0 < remaining_quantity <= slot.low_stock_threshold`，自动创建/更新一条 `MATERIAL` 类型低料预警 Andon（去重避免重复轰炸）；
   - 将该物料加入 `handled_material_codes`。
4. **不足处理策略**：若所有挂料扣完后 `need_equiv > 0`：
   - 槽位或策略为 `STRICT`：抛出 `FEEDING_STOCK_INSUFFICIENT`，**整笔报工事务回滚**；
   - 策略为 `BACKLOG`：允许本次报工落账，差额写入欠料待补记录（`KernelBackflushLog.status = PARTIAL_BACKLOG`）并自动触发 `MATERIAL` Andon 提醒上料员补卷。
5. **分支 B：无在机挂料且存在 `ACTIVE` 的 `BACKFLUSH_OP` 配置**：
   - 对未在 `handled_material_codes` 中的工序级物料，同事务调用：
     `ErpKernelService.report_and_backflush(..., operation_code=op_code, component_lots=obj.component_lots, post_finished_receipt=False, idempotency_key=f'EXEC_BFOP:{execution.id}')`；
   - 该物料加入 `handled_material_codes`。
6. **零重复扣减约束（升级 `KernelAutoSyncService.on_production_report`）**：
   - 在工单总完工报工 `report_completion` 中执行 `BACKFLUSH_COMPLETE` 时，跳过所有已存在 `BACKFLUSH_OP` 配置或已由本工单 `mes_feeding_transaction(tx_type='AUTO_CONSUME')` 扣除过的物料编码，确保 `WIP 109` 核销与 `261` 倒冲**绝不双扣**。

---

## 5. 尾料卸料、换卷接续与跨工单转料闭环

### 5.1 换卷接续（`splice`）

1. 操作员扫描老料位（或选择当前 `ACTIVE` 料位）与新料卷条码，指定新料卷数量；
2. 服务端先执行完整 6 重防错门禁校验新料卷；
3. 同事务处理：
   - 老料位若仍有微小尾料，允许传 `residual_action`:
     - `SCRAP`：登记为报废损耗（`tx_type='MANUAL_ADJUST'`，写入损耗备注）；
     - `UNLOAD`：执行标准尾料卸料（见 5.2）；
     - `ZERO`：归零置 `DEPLETED`；
   - 新料卷作为下一 `fifo_seq` 挂入并直接设为 `ACTIVE`（老卷归零后）或 `QUEUED`（老卷仍余量继续用完）；
   - 双边写入 `mes_feeding_transaction(tx_type='SPLICE', related_feeding_id=...)` 实现换卷断点追溯。

### 5.2 尾料卸料（`unload`）

操作员填写实盘退回尾料数量 `unload_quantity`（须 `> 0` 且 `<= remaining_quantity`），可附差异损耗修正原因 `adjust_reason`：

- **`source_mode = ISSUE_LINE`**：
  - 扣减 `feeding.remaining_quantity`，累计 `unloaded_quantity`，若余量为 0 置 `UNLOADED`；
  - 默认选项 A（`release_to_issue_line=true`）：仅释放回原领料行未耗可用余额（物料仍留在当前工单 WIP，供同工单再次挂料）；
  - 选项 B（`create_return_doc=true`）：同事务自动调用 `ProductionService.return_material` 生成 `MaterialReturn` 退料单，库存回仓并自动过账 `erp_kernel` `262`（WIP → 原料仓）。
- **`source_mode = LINE_SIDE_STOCK`**：
  - 物料尚未过账 `261` 进入 WIP，卸料仅扣减在机池占用并写 `UNLOAD` 流水，线边仓账面余额自动恢复可用，不产生红字会计凭证。

### 5.3 跨工单余料转挂（`transfer`）

当工单 A 完工后机台上剩余半卷铝卷需要直接给紧接着生产的工单 B 使用时：

- **禁止直接修改 `feeding.work_order_id`**（会破坏 WIP 按工单核算与批次追溯）；
- **`source_mode = LINE_SIDE_STOCK`**：同事务在工单 A 写 `TRANSFER_OUT`（`UNLOADED`），在工单 B 执行 6 重防错后新开挂料行写 `TRANSFER_IN`（`related_feeding_id` 双向互指）。
- **`source_mode = ISSUE_LINE`（强制双单财务闭环）**：
  1. 对工单 A 同事务调用 `ProductionService.return_material`（退料单 + `262`：工单 A WIP → 原仓/中转仓）；
  2. 对工单 B 同事务调用 `ProductionService.issue_material`（领料单 + `261`：原仓/中转仓 → 工单 B WIP）；
  3. 同步关闭工单 A 料位（`TRANSFER_OUT`）、新建工单 B 料位（`TRANSFER_IN`），记录关联退/领单号与 `stock_transaction_id`。

---

## 6. API 接口契约与权限规划

### 6.1 REST 接口清单（前缀 `/api/v1/mes/feeding`）

| 方法 | 路径 | 用途 | 权限标识 |
| --- | --- | --- | --- |
| `GET` | `/slots` | 查询工位/机台料槽列表（含当前在机余料汇总） | `mes:feeding:view` |
| `POST` | `/slots` | 新增料槽配置 | `mes:feeding:slot` |
| `PUT` | `/slots/{slot_id}` | 更新料槽阈值/策略/启停状态 | `mes:feeding:slot` |
| `POST` | `/precheck` | 扫码防错预检（不落库，返回绿/红校验结果与可用余量） | `mes:feeding:load` |
| `POST` | `/load` | 正式扫码上料挂槽（支持 `ISSUE_LINE` / `LINE_SIDE_STOCK`） | `mes:feeding:load` |
| `POST` | `/{feeding_id}/splice` | 换卷接续（老卷置尽/卸尾料 + 新卷挂入） | `mes:feeding:load` |
| `POST` | `/{feeding_id}/unload` | 尾料卸料（可选同步生成 `262` 退料单） | `mes:feeding:unload` |
| `POST` | `/{feeding_id}/adjust` | 盘点/断料超耗修正（强制原因码） | `mes:feeding:adjust` |
| `POST` | `/{feeding_id}/transfer` | 跨工单余料转挂（正领料强制 `262`+`261` 双单闭环） | `mes:feeding:unload` |
| `GET` | `/workstations/{workstation_id}/board` | 工位终端在机料位看板（余量、预计可产件数、低料状态） | `mes:feeding:view` |
| `GET` | `/transactions` | 不可变上下料与扣料流水查询（按工单/批次/料槽/条码） | `mes:feeding:view` |

### 6.2 既有报工接口向后兼容扩展

- `POST /api/v1/mes/production/executions/{execution_id}/complete`（及 `ShopfloorService.complete_dispatch` 入参）新增两个**可选**字段：
  - `auto_consume_feeding: bool = True`（默认开启；存在挂料自动扣料并联动 `BACKFLUSH_OP`）；
  - `component_lots: dict[str, str] = {}`（用于无挂料但配置了 `BACKFLUSH_OP` 且 `require_lot_binding=true` 的物料传入批次号）。
- 老客户端不传新增字段时默认保持兼容。

### 6.3 权限 SQL 规划（`docs/sql/feeding_permissions.sql`）

挂载于 `MesProduction` 菜单下，预留 ID **`1860000000000000431..436`**（幂等事务化脚本，供非超管角色赋权）：

- `mes:feeding:view`：机台上料看板与流水查看
- `mes:feeding:slot`：工位料槽配置维护
- `mes:feeding:load`：扫码上料与换卷接续
- `mes:feeding:unload`：尾料卸料与跨工单转挂
- `mes:feeding:adjust`：损耗/余量人工修正
- `mes:feeding:override`：特批覆盖低料/缺料告警（预留主管权限）

---

## 7. 工位终端与管理后台前端交互设计

前端实现需严格保持主仓库 `F:\pythonProject\fastapi_best_architecture\frontend` 与运行镜像 `F:\pythonProject\fastapi-best-architecture-ui-master` **字节级一致**（通过 `validate_frontend_mirror.py`），表格统一使用 `antdv-next` 的 `:columns` + `#bodyCell` 写法。

### 7.1 工位终端「扫码上料」作业面板（面向平板 / 扫码枪）

- **单框智能扫码**：聚焦单一输入框，连续扫入「工位槽位码 → 料卷/批次/HU 箱码」自动识别并调用 `/precheck`，无需鼠标频繁点选。
- **强视觉防错反馈**：校验通过全框绿色高亮并支持回车即刻挂料；任一门禁拦截立即红色强弹窗 + 明确中文原因（例如「该铝卷未在当前工序 BOM 中分配」「批次存在质量冻结 Hold」「剩余可用量不足」）。
- **在机料位卡片看板**：每个料槽一张卡片，展示当前 `ACTIVE` 料号/批号、排队卷数（`QUEUED`）、余量进度条、**预计可产件数**（`remaining / unit_quota`），低料（≤ 阈值）黄色/红色闪烁并提供「呼叫补料 Andon」「换卷」「卸尾料」一键按钮。

### 7.2 管理后台「机台上料与耗料监控」页面

- **Tab 1：料槽主数据**（工位/设备绑定、专用料限制、低料阈值、缺料策略 `STRICT` / `BACKLOG`）。
- **Tab 2：在机料位监控**（按车间/工位/工单筛选当前挂料，查看剩余量、状态及跨工单转挂操作）。
- **Tab 3：上下料与自动扣料流水**（支持按成品批次、原料批次、料卷条码正反向追溯，联动跳转工单/退领单/替代料审批单）。

---

## 8. 分阶段实施路线与验收标准

### 8.1 分阶段实施计划

| 阶段 | 核心交付范围 | 依赖 / 迁移 |
| --- | --- | --- |
| **Phase 1（MVP 闭环）** | 3 张新表 + `mes_material_consumption.feeding_id` 增量迁移；料槽配置 CRUD；6 重扫码上料防错门禁（`ISSUE_LINE` 与 `LINE_SIDE_STOCK`）；`ProductionExecutionService.complete` 自动 FIFO 扣料 + 串联 `BACKFLUSH_OP` + `report_completion` 防重扣；基础尾料卸料（含 `262` 退料联动）；工位上料面板 + 后台监控页 + 离线单测 + MySQL 8 回滚验证 | 基于 Alembic `g5q8u1o6t9m4` 新建增量迁移 |
| **Phase 2（现场增强）** | 换卷无缝接续（`splice`）与 `QUEUED` 队列可视化；低料自动触发 `MATERIAL` Andon 去重；跨工单余料转挂（强制 `262`+`261` 双单闭环）；对接 `equipment` IoT 计数器脉冲触发在机余量实时预警（注：实际财务扣料仍以确认后的报工为准，遵循 `ACC-IOT-01` 不将设备脉冲直接等同于合格品） | 复用 Phase 1 表结构与 `production.andon` / `equipment.iot` |

### 8.2 验收标准（`ACC-FEED-01` ~ `ACC-FEED-05`）

| 编号 | 验收场景 | 通过判据 |
| --- | --- | --- |
| `ACC-FEED-01` | **6 重防错门禁全拦截** | 错工序投料、未审批替代料/超额度替代料、质检不合格/过期/被 Hold 冻结批次、超领料行或超线边仓余量、专用槽错料、未卸料条码重复挂载，6 类场景服务端均精确返回对应错误码且无脏数据写入 |
| `ACC-FEED-02` | **正领挂料 → 报工自动 FIFO 扣料** | `ISSUE_LINE` 挂入两卷（先卷 A 后卷 B）→ 工序报工消耗跨卷 → 自动先扣尽卷 A（置 `DEPLETED`）再扣卷 B（`ACTIVE`），生成带 `feeding_id` 与真实 `lot_id` 的 `mes_material_consumption`，且不重复过账 `261`；`loaded = consumed + unloaded + remaining` 恒等 |
| `ACC-FEED-03` | **`BACKFLUSH_OP` 联动与零重复扣减** | 线边仓 `311` 调拨后：① 挂料 `LINE_SIDE_STOCK` 物料在工序报工自动过账 `261` 并带真实 `lot_no`；② 无挂料但配置 `BACKFLUSH_OP` 的物料在工序报工自动倒冲；③ 最终 `report_completion` 执行时绝不对前两类物料再次倒冲或重复核销 |
| `ACC-FEED-04` | **替代料挂料与批次追溯** | 审批生效替代料按换算率挂入并报工自动扣料，消费明细落真实替代料 ID 与批号，通过成品批次可反查至工位、料槽、挂料单及替代料审批单 |
| `ACC-FEED-05` | **尾料卸料与跨工单转挂守恒** | ① `ISSUE_LINE` 卸料生成 `MaterialReturn` 并过账 `262` 回仓；② `LINE_SIDE_STOCK` 卸料仅释放在机占用不产红字凭证；③ 跨工单转挂正领料同事务生成旧工单 `262` + 新工单 `261` 双单，`erp_kernel` 试算平衡与各工单 WIP 余额精确守恒 |

### 8.3 落地验证门禁清单

1. **Alembic 往返**：MySQL 8 执行 `upgrade -> downgrade -> upgrade` 校验与 `validate_migration_head.py`。
2. **离线 SQLite 单测**：新增 `backend/tests/plugin/production/test_material_feeding.py` 覆盖 `ACC-FEED-01..05` 与旧接口兼容，并接入 `scripts/validate_project_acceptance.py`。
3. **MySQL 8 真实库回滚脚本**：新增 `scripts/validate_material_feeding_mysql.py`，完整跑通「正领+311+挂料防错+FIFO跨卷+`BACKFLUSH_OP`+卸料退仓+跨工单转挂+`erp_kernel` 平衡校验」并在末尾严格回滚无残留。
4. **前端构建与镜像同步**：执行 `pnpm -F @vben/web-antdv-next run typecheck` + `build` 与 `scripts/validate_frontend_mirror.py`（`mismatches=0`）。
