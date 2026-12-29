# 委外加工闭环（Subcontracting）PRD V1.0

- **所属插件**：后端 `backend/plugin/purchasing`（接口前缀 `/api/v1/erp/subcontract`）｜ 前端 `frontend/apps/web-antdv-next/src/plugins/purchasing`（「采购管理 → 委外加工」页签）
- **Alembic 迁移头**：`b8s3u5b7c9n1`（基于 `a7e9s2o4p6f8` 增量演进）
- **对应路线图**：[GITHUB_MES_ERP_BENCHMARK_ROADMAP_V1.0.md](GITHUB_MES_ERP_BENCHMARK_ROADMAP_V1.0.md) 批次 5（委外加工闭环）
- **权限命名空间**：`erp:subcontract:*`（`view`、`create`、`confirm`、`issue`、`receive`、`settle`）

---

## 1. 业务目标与范围

离散制造常见**阳极氧化、电镀、热处理、表面喷涂与外协装配**等委外工序。发出给外协厂的原料/半成品**依然属于本企业资产**，若混用普通采购收货，会导致外协库存黑洞、损耗失真、成品成本少计加工费。

本模块建立独立于普通采购的委外加工闭环，并与 **`erp_kernel` 统一单账本同事务直写**：

1. **供应商准入复用**：创建委外单强制校验供应商活跃状态及 `SQM` 采购准入（`sqm_service.ensure_supplier_purchasable`）。
2. **供应商保管库存守恒**：每行外协物料实时计算：
   `供应商保管库存 = 已发外协量 - 回厂核销量 - 余料退回量 - 核准损耗量`
3. **同事务直写 `erp_kernel`（单账本零漂移）**：
   - 确认委外单 → 自动建立虚拟位 `WIP:<ORDER_NO>`（代表“外协供应商保管资产”）；
   - 发外协料 → `261`（`仓库 → WIP:<ORDER_NO>`，`Dr 5001 / Cr 1403`）；
   - 回厂收货 → `109` 消耗外协材料 + 若有加工费则暂估入账（`Dr 5001 生产成本 / Cr 2202 应付账款-暂估应付`）+ `101` 加工成品入库（单价 = `(实耗材料成本 + 加工费) / 回厂良品数`）；
   - 余料退回 → `262`（`WIP:<ORDER_NO> → 仓库`）；
   - 核准损耗报废 → `551`（`WIP:<ORDER_NO> → VIRT-SCRAP`，`Dr 5201 / Cr 5001`）。
4. **零外协余料结案门禁**：仅当该委外单所有外协物料 `供应商保管库存 == 0` 时，才允许结案（否则返回 `SUBCONTRACT_VENDOR_STOCK_NOT_ZERO`）。

---

## 2. 数据模型（5 张新表）

| 表名 | 职责 | 关键约束 |
| --- | --- | --- |
| `erp_subcontract_order` | 委外加工单头（供应商、产成品、工序名、加工单价、累计费用） | UK `(order_no, deleted)`；IDX `(supplier_id, status)` |
| `erp_subcontract_material_req` | 外协材料需求与发/耗/退/废台账 | UK `(subcontract_order_id, line_no, deleted)` |
| `erp_subcontract_issue` | 发外协料流水（关联库存流水与批次） | UK `(issue_no, deleted)` |
| `erp_subcontract_receipt` | 委外回厂收货与加工费归集流水 | UK `(receipt_no, deleted)` |
| `erp_subcontract_return_scrap` | 外协余料退回与核准损耗报废记录 | UK `(doc_no, deleted)` |

---

## 3. 接口清单（`/api/v1/erp/subcontract`）

全部路由挂载 `DependsJwtAuth + RequestPermission('erp:subcontract:*') + DependsRBAC`。

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| `GET /orders` | `view` | 查询委外单列表 |
| `GET /orders/{order_id}` | `view` | 查询委外单详情（含外协物料余额、发料/回厂/退废明细） |
| `GET /vendor-stock` | `view` | 查询供应商保管库存汇总（`vendor_held_quantity > 0`） |
| `POST /orders` | `create` | 新建草稿委外单（复用供应商 SQM 准入拦截） |
| `POST /orders/{order_id}/confirm` | `confirm` | 确认委外单并同事务建立 `WIP:<ORDER_NO>` |
| `POST /orders/{order_id}/cancel` | `confirm` | 取消无发料/回厂记录的委外单 |
| `POST /orders/{order_id}/issue` | `issue` | 发外协料出库（`ISSUE` + 内核 `261`） |
| `POST /orders/{order_id}/receive` | `receive` | 委外回厂收货（`PRODUCTION_RECEIPT` + 耗料 `109` + 加工费 `Dr 5001/Cr 2202` + `101`） |
| `POST /orders/{order_id}/return-material` | `issue` | 余料退回入库（`RETURN` + 内核 `262`） |
| `POST /orders/{order_id}/record-scrap` | `settle` | 核准外协损耗报废（内核 `551`，强制原因 ≥3 字） |
| `POST /orders/{order_id}/close` | `settle` | 零供应商余料结案 |

---

## 4. 验收标准与权限 SQL

- **权限初始化 SQL**：`docs/sql/subcontracting_permissions.sql`（在 `ErpPurchasing` 菜单下新增 6 个 `erp:subcontract:*` 按钮权限，Snowflake ID `1860000000000000371..376`）。
- **自动化验证**：
  - 离线单测：`backend/tests/plugin/purchasing/test_subcontracting.py`（发 105 → 回厂 100 含加工费 500 → 余 5 阻断结案 → 退 3 + 报废 2 → 余 0 结案成功 → `5001 == 0`、成品单价 = `27.00`、试算平衡与资产负债表全平）。
  - 真实 MySQL 8 事务回滚：`scripts/validate_subcontracting_mysql.py`。
  - 迁移往返：`a7e9s2o4p6f8 ↔ b8s3u5b7c9n1`。
