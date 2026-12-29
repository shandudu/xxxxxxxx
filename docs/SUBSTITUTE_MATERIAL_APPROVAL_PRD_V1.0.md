# 替代料审批、MRP 缺料缓解与实际投料追溯 PRD V1.0

更新日期：2026-12-29 | 对应路线图：批次 7（对标项 F） | 归属插件：`bom`（联动 `planning` / `production` / `trace` / `erp_kernel`） | 接口前缀：`/api/v1/mes/substitute`

## 1. 业务目标与首期范围

补齐离散制造中“主料缺货或工程临时替代”全闭环：**有方向替代关系维护与 SoD 审批 → 客户/产品/工序/有效期范围管控 → MRP 缺料替代测算（共享库存不重复抵扣）→ 工单级替代方案冻结 → 领料/退料/耗料按实际替代料记账并同事务同步 `erp_kernel` → BOM 理论需求与实际替代投料/成品批次双口径追溯**。

首期硬性规则：
- **严格有方向**：配置 `A -> B` 不得自动推导出 `B -> A`。
- **换算比例**：`conversion_ratio` 表示 `1 单位原物料 = conversion_ratio 单位替代料`（`> 0`）。
- **多维约束**：审批状态（`APPROVED` + 提交人与审批人职责分离 SoD）、生效期 `[effective_from, effective_to]`、适用成品/工序、客户限制模式（`ANY` / `ALLOW_ONLY` / `FORBID`）、物料与基本单位有效、批次质检 `PASS` 且未过期。
- **MRP 防重复抵扣**：同一份可用替代库存（仅计入 `status=ACTIVE`、`quality_status=PASS` 且未过期批次，并扣减该 MRP 运行中已被主料占用的在手库存）跨多条缺料行顺序扣减，绝不重复覆盖多条缺料。
- **理论与实际双口径可还原**：工单下达后的替代方案冻结不可变换算快照（后续停用规则不影响已冻结工单）；`WorkOrderMaterialRequirement.required_quantity` 保留 BOM 理论需求，领料/耗料与 `erp_kernel` 过账记录实际替代料与批次，支持一键展开原料/替代料批次到成品批次追溯。

## 2. 数据模型（3 张新表 + 1 列扩展，Alembic `d2s5u8b3m6n9`）

| 表 / 字段 | 用途 | 关键约束 |
| --- | --- | --- |
| `mes_material_substitute_rule` | 有方向替代关系主表（原物料、替代料、换算比例、优先级、成品/工序/客户限制、生效期、审批信息） | `uk_mes_sub_rule_code_deleted` |
| `mes_work_order_substitute_approval` | 工单冻结替代方案（冻结换算比例、批准原/替代量、实领/实退/实耗替代量） | `uk_mes_wo_sub_approval_no` |
| `mes_mrp_substitute_relief` | MRP 缺料替代测算快照（逐行记录缺口、缓解原量、扣减替代量与剩余缺口） | 外键关联 `mes_mrp_run` / `mes_mrp_requirement` |
| `mes_material_issue_line.substitute_approval_id` | 领料明细可选关联冻结替代方案 ID（建索引，支持原/替代混领与精确退料/耗料换算） | `idx_mes_material_issue_line_sub_approval` |

## 3. 核心错误码与门禁

- `SUBSTITUTE_SAME_MATERIAL`：原物料与替代料不可相同。
- `SUBSTITUTE_APPROVAL_SOD_VIOLATION`：提交人与审批人必须不同。
- `SUBSTITUTE_RULE_NOT_APPROVED` / `SUBSTITUTE_DIRECTION_MISMATCH` / `SUBSTITUTE_RULE_EXPIRED` / `SUBSTITUTE_SCOPE_MISMATCH` / `SUBSTITUTE_CUSTOMER_RESTRICTED`。
- `SUBSTITUTE_APPROVAL_EXCEEDS_REQUIREMENT` / `SUBSTITUTE_ISSUE_EXCEEDS_APPROVED`。
- `SUBSTITUTE_LOT_QUALITY_INVALID` / `SUBSTITUTE_LOT_EXPIRED`：不合格/未检或过期替代料批次严禁领用。

## 4. 权限定义（`docs/sql/substitute_material_permissions.sql`）

挂载于 `MesBom` 下（ID `1860000000000000391..396`）：
- `mes:substitute:view`：替代料查看
- `mes:substitute:create`：替代关系维护与提交
- `mes:substitute:approve`：替代关系审批与停用
- `mes:substitute:mrp`：MRP 缺料替代测算
- `mes:substitute:freeze`：工单替代方案冻结
- `mes:substitute:trace`：替代投料追溯

## 5. 验收规则 `ACC-SUBMAT-01`

1. 有方向规则与 SoD 审批：`A -> B` 不可反向用于 `B -> A`，提交人与审批人不同才可批准。
2. 客户限制、质检状态与效期：禁止客户拦截；`HOLD`/`UNINSPECTED` 及过期批次既不计入 MRP 可用替代池，也禁止工单领料。
3. MRP 跨行不重复覆盖：共享 100 替代库存（比例 1:2）面对 40 + 30 两条缺料时，第一行消耗 80 缓解 40，第二行仅得剩余 20 缓解 10、剩余缺口 20。
4. 冻结与实际投料追溯：停用规则不影响已冻结工单；按替代料领料扣减替代料库存并同步 `erp_kernel` `261`；耗料记录实际替代料及批次；追溯接口同时还原 BOM 理论需求、实际替代领耗批次与报工成品批次。
