# 采购询比价 RFQ 与比价定点 PRD V1.0

更新日期：2026-12-28 | 对应路线图：批次 6（对标项 E） | 归属插件：`purchasing` | 接口前缀：`/api/v1/erp/rfq`

## 1. 业务目标与首期范围

本模块建立采购前置的**内部询比价（RFQ）→ 多供应商多版本报价 → 币种与单位标准化比价 → SQM/OTIF/AVL 综合定点审批 → 分批/全量转采购订单**闭环，补齐既有 `erp_purchase_order` 之前缺少的寻源与价格溯源能力。

首期范围：
- 支持手工发起或引用 MRP 建议 / 采购申请单号（`source_type`、`source_ref_no`）。
- 不依赖外部供应商门户，由采购员在系统内录入各供应商报价及修订版本（新版本自动递增 `version_no`，并将同供应商旧 `SUBMITTED` 版本置为 `SUPERSEDED` 保留历史）。
- 支持跨币种汇率换算与跨单位换算（折算到本位币与物料基本单位的含税/未税单价）。
- 比价矩阵自动联查 **SQM 最新评分/等级**、**采购 OTIF 履约率** 与 **AVL/PPAP 准入状态**，并标出过期、未准入、MOQ 不可满足等禁用原因。
- 定点审批强制填写选择依据（`selection_reason`），生成不可变价格、汇率、单位换算、交期与质量快照。
- 支持将同一份定点单分批或全量转为多张标准 `PurchaseOrder`，防超额转单，并在转单时再次校验报价有效期、SQM 冻结与 AVL 准入。

## 2. 数据模型（6 张表，Alembic `c9r4f6q8a2b3`）

| 表名 | 用途 | 关键约束 |
| --- | --- | --- |
| `erp_rfq` | 询价单表头（标题、本位币、来源、截止时间、状态） | `uk_erp_rfq_no_deleted` |
| `erp_rfq_line` | 询价明细行（物料、基本单位、需求量、已定点量、已转单量） | `uk_erp_rfq_line_no` |
| `erp_supplier_quotation` | 供应商报价头（版本号、币种、汇率、有效期、付款条件、状态） | `uk_erp_supplier_quote_no`, `uk_erp_supplier_quote_ver` |
| `erp_supplier_quotation_line` | 报价明细（报价单位、换算系数、单价、税率、折算含/未税单价、MOQ、交期） | `uk_erp_supplier_quote_line` |
| `erp_rfq_award` | 定点记录（不可变价格/汇率/换算/SQM/OTIF/AVL 快照、选择依据、已转数量） | `uk_erp_rfq_award_no` |
| `erp_rfq_po_conversion` | 定点转采购订单追溯表（关联 `erp_purchase_order` 与明细行） | 外键关联定点单与 PO |

## 3. 状态机与核心规则

- **询价单 `RfqStatus`**：`DRAFT` → `OPEN`（发布）→ `EVALUATING`（收到首份报价）→ `AWARDED`（所有行已定满）→ `CONVERTED`（所有行已转满）；支持在未发生转单前 `CANCELLED`，以及 `OPEN/EVALUATING/AWARDED/CONVERTED` → `CLOSED`。
- **供应商报价 `SupplierQuotationStatus`**：`SUBMITTED`（有效活跃）/ `SUPERSEDED`（被同供应商新版本替代）/ `WITHDRAWN`。
- **定点记录 `RfqAwardStatus`**：`AWARDED` → `PARTIALLY_CONVERTED` → `CONVERTED` / `CANCELLED`。
- **标准化折算公式**：
  - `normalized_unit_price = round(unit_price * exchange_rate / unit_conversion_factor, 6)`
  - `normalized_excl_tax_price = round(normalized_unit_price / (1 + tax_rate), 6)`
  - 转 PO 单价（原报价币种 / 物料基本单位）：`po_unit_price = round(unit_price_snapshot / unit_conversion_factor_snapshot, 6)`
- **核心门禁与错误码**：
  - `RFQ_QUOTATION_NOT_ACTIVE`：只能对当前活跃 `SUBMITTED` 版本定点。
  - `RFQ_QUOTATION_EXPIRED`：过期报价禁止定点或转 PO。
  - `RFQ_SELECTION_REASON_REQUIRED`：定点必须填写选择依据。
  - `RFQ_AWARD_BELOW_MOQ`：定点数量不得低于最小起订量 MOQ。
  - `RFQ_AWARD_EXCEEDS_REQUESTED`：累计定点量不得超过询价需求量。
  - `RFQ_CONVERT_EXCEEDS_AWARDED`：累计转 PO 量不得超过定点量。
  - 复用 `PurchasingService._require_supplier` 与 `supplier_lifecycle_service.ensure_supplier_material_approved`，确保未准入 / SQM 阻断供应商无法定点或转单。

## 4. 权限定义（`docs/sql/rfq_permissions.sql`）

挂载于 `ErpPurchasing` 下（ID `1860000000000000381..386`）：
- `erp:rfq:view`：询比价查看（列表、详情、比价矩阵）
- `erp:rfq:create`：询价单创建
- `erp:rfq:publish`：询价单发布、关闭、取消
- `erp:rfq:quote`：供应商报价录入
- `erp:rfq:award`：比价定点审批
- `erp:rfq:convert`：定点转采购订单

## 5. 验收规则 `ACC-RFQ-01`

1. 跨币种、跨单位报价正确折算为本位币基本单位单价并按合资格优先升序排名；同供应商新版本自动替代旧版本且保留历史。
2. 比价矩阵展示供应商 SQM 评分/等级、OTIF 履约率、AVL 准入状态与不可定点原因。
3. 过期报价、未准入/禁用供应商、低于 MOQ、超需求定点均被严格拦截。
4. 定点快照保存完整依据与评分；支持分批转多张 PO（按报价币种与换算后单价），超额转单与转单前过期均被拦截。
5. 真实 MySQL 8 事务回滚与 Alembic 迁移 `b8s3u5b7c9n1 -> c9r4f6q8a2b3` 往返验证通过。
