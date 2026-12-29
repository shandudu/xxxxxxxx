# 制造报价、BOM/工艺成本估算与实际毛利回看 PRD V1.0

更新日期：2026-12-29 | 对应路线图：批次 10（对标项 I） | 归属插件：`sales`（联动 `bom` / `routing` / `costing` / `erp_kernel`） | 接口前缀：`/api/v1/erp/quotation`

## 1. 业务目标与首期范围

建立面向定制与离散加工企业的**客户制造报价（完全独立于采购询价 RFQ 表）→ BOM 材料 / 工艺工时 / 外协 / 模具摊销成本估算快照 → 多数量阶梯报价 → SoD 审批 → 一键转销售订单 → 实际成本与估算毛利回看**闭环。

首期核心设计原则：
- **独立建单**：客户侧销售报价使用独立 `erp_manufacturing_quotation` / `erp_manufacturing_quotation_tier` 表，绝不与采购侧 `erp_supplier_quotation` 混用。
- **版本冻结与快照**：修订报价自动递增 `version_no` 并将旧版本标为 `SUPERSEDED`；报价单保存不可变 `bom_routing_snapshot` 与分项成本（材料、人工、制造费用、外协加工、模具摊销）。
- **数量阶梯匹配**：按 `min_quantity <= order_quantity <= max_quantity` 自动命中对应阶梯单价，转单生成标准 `SalesOrder` 并回写关联合同号，防止重复转单与过期转单。
- **实际毛利回看**：自动联查已转销售订单对应的 `erp_kernel` `601` 实际结转成本或 `erp_work_order_cost` 工单实际单价，输出**估算 vs 实际成本差异、毛利额差异与毛利率偏差（百分点）**。

## 2. 数据模型（2 张表，Alembic `g5q8u1o6t9m4`）

| 表名 | 用途 | 关键约束 |
| --- | --- | --- |
| `erp_manufacturing_quotation` | 客户制造报价单头（版本、BOM/工艺快照、五项成本估算、审批、转 SO 关联） | `uk_erp_mfg_quote_no`, `uk_erp_mfg_quote_group_ver` |
| `erp_manufacturing_quotation_tier` | 数量阶梯报价行（起止数量、阶梯单价、阶梯预估成本与毛利率、交期） | `uk_erp_mfg_quote_tier_no` |

## 3. 权限定义（`docs/sql/manufacturing_quotation_permissions.sql`）

挂载于 `ErpSales` 下（ID `1860000000000000421..425`）：
- `erp:quotation:view`：制造报价查看
- `erp:quotation:create`：制造报价与修订维护
- `erp:quotation:approve`：制造报价审批
- `erp:quotation:convert`：制造报价转销售订单
- `erp:quotation:lookback`：估算与实际毛利回看

## 4. 验收规则 `ACC-QUOTE-01`

1. 依据 BOM/工艺与五项成本估算自动汇总单位预估成本并冻结快照；支持多数量阶梯与修订升版（旧版 `SUPERSEDED`）。
2. 提交人与审批人强制分离（SoD）；未审批、过期或已转单报价禁止转销售订单。
3. 转销售订单按订购数量自动匹配阶梯单价，在同事务内创建标准 `SalesOrder` 并锁定关联。
4. 实际毛利回看准确对比估算成本/毛利率与 `erp_kernel` `601` / `erp_work_order_cost` 实际成本并输出差异。
