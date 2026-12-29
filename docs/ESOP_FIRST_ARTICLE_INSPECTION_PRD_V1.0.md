# 电子作业指导书（eSOP）与首件放行（FAI）PRD V1.0

- **所属插件**：后端 `backend/plugin/production`（接口前缀 `/api/v1/mes/esop`）｜ 前端 `frontend/apps/web-antdv-next/src/plugins/production`（嵌入「生产执行 → eSOP 与首件放行」页签）
- **Alembic 迁移头**：`a7e9s2o4p6f8`（基于 `z6k9m2p4r7s8` 增量演进）
- **对应路线图**：[GITHUB_MES_ERP_BENCHMARK_ROADMAP_V1.0.md](GITHUB_MES_ERP_BENCHMARK_ROADMAP_V1.0.md) 批次 4（eSOP + 首件放行）
- **权限命名空间**：`mes:esop:*`（`view`、`manage`、`confirm`、`fai_submit`、`fai_approve`、`fai_override`）

---

## 1. 业务目标与范围

离散制造车间（铁芯、壳体、顶盖冲压/装配/检测）经常出现“新版图纸/工艺已改，工位还挂着旧纸质指导书”或“首件没检完就开始批量生产导致整批报废”。本批次在现有生产执行和工位派工门禁之上，落地**版本受控的电子作业指导书（eSOP）+ 首件放行（FAI）硬门禁**：

1. **受控 eSOP 版本库**：支持 `PDF` / `IMAGE` / `STEP_GUIDE`（分步图文指引），按 `(工序, 可选物料)` 确定适用范围；同一作用域最多允许一份 `ACTIVE` 生效版本，发布新版时原子将旧版置为 `OBSOLETE`，已发布/作废版本严格只读不可篡改。
2. **工单下达自动冻结快照**：`ProductionService.release_order` 下达工单时，为每道 `WorkOrderOperation` 查找当前 `ACTIVE` eSOP（优先匹配“工序 + 产品物料”，其次回退“工序通用”），写入不可变快照 `mes_wo_operation_esop`。后续发布新版 eSOP **不会影响已下达/在制工单的快照与历史执行证据**。
3. **工位确认与首件放行（FAI）门禁**：
   - 操作员确认：`EsopConfirmation` 记录 `(工单工序, 操作员, eSOP快照)`，校验操作员处于启用状态（`User.status == 1`）。
   - 首件放行（FAI）：作用域为 `work_order_operation_id`，状态机 `PENDING → APPROVED / REJECTED / OVERRIDDEN`。强制职责分离（SoD）：**审批人/例外放行人不得等于提交人**，驳回与例外放行必须填写不少于 3 字的原因并保留完整审计信息。
4. **服务端统一开工硬拦截**：`ProductionExecutionService.start`（同时自动覆盖 `ShopfloorService.start_dispatch`）在开工前强制调用 `esop_service.enforce_start_gate()`，杜绝只在前端按钮隐藏控制。无 eSOP 快照的旧工单/工序保持 100% 向后兼容放行。

---

## 2. 数据模型（4 张新表）

| 表名 | 职责 | 关键约束 |
| --- | --- | --- |
| `mes_esop_document` | 受控 eSOP 版本库（草稿/生效/作废） | UK `(doc_code, version, deleted)`；FK `operation_id`、`material_id`；IDX `(operation_id, material_id, status)` |
| `mes_wo_operation_esop` | 工单下达时冻结的不可变 eSOP 快照 | UK `(work_order_operation_id, deleted)`；FK `work_order_id`、`work_order_operation_id`、`esop_document_id` |
| `mes_esop_confirmation` | 操作员阅读/逐步确认留痕 | UK `(work_order_operation_id, operator_id, wo_operation_esop_id, deleted)` |
| `mes_first_article_inspection` | 首件检验与审批/例外放行记录 | UK `(fai_no, deleted)`；IDX `(work_order_id, work_order_operation_id, status)` |

---

## 3. 接口清单（`/api/v1/mes/esop`）

全部路由挂载 `DependsJwtAuth + RequestPermission('mes:esop:*') + DependsRBAC`。

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| `GET /documents` | `view` | 查询 eSOP 版本列表（支持按工序/物料/状态筛选） |
| `GET /documents/{doc_id}` | `view` | 查询单个 eSOP 版本详情 |
| `POST /documents` | `manage` | 新建草稿版 eSOP |
| `PUT /documents/{doc_id}` | `manage` | 修改草稿版 eSOP（已发布/作废拒绝） |
| `POST /documents/{doc_id}/publish` | `manage` | 发布生效（锁定工序，同作用域旧版原子作废） |
| `POST /documents/{doc_id}/obsolete` | `manage` | 停用作废生效版本 |
| `GET /work-orders/{order_id}/snapshots` | `view` | 查询工单冻结的 eSOP 快照及当前操作员确认/FAI 门禁状态 |
| `GET /work-orders/{order_id}/operations/{operation_id}/gate` | `view` | 预检某工单工序是否允许开工 |
| `POST /work-orders/{order_id}/operations/{operation_id}/confirm` | `confirm` | 操作员确认已阅 eSOP 快照（幂等） |
| `GET /fai` | `view` | 查询首件检验记录列表 |
| `POST /work-orders/{order_id}/operations/{operation_id}/fai` | `fai_submit` | 提交首件检验（含样件数、测量项明细） |
| `POST /fai/{fai_id}/approve` | `fai_approve` | 批准首件放行（强制 `approver != submitter`） |
| `POST /fai/{fai_id}/reject` | `fai_approve` | 驳回首件（强制填写原因且 `approver != submitter`） |
| `POST /fai/{fai_id}/override` | `fai_override` | 例外放行（仅 `PENDING`/`REJECTED`，强制原因且 `authorizer != submitter`） |

---

## 4. 核心错误码

- `ESOP_OPERATOR_NOT_ACTIVE`：当前用户缺失或已禁用，禁止确认、提报/审批首件或开工。
- `ESOP_VERSION_IMMUTABLE`：非草稿版 eSOP 禁止修改。
- `ESOP_SNAPSHOT_NOT_FOUND`：该工单工序未冻结 eSOP 快照。
- `ESOP_CONFIRMATION_REQUIRED`：开工前必须先确认当前冻结的 eSOP 版本。
- `FAI_ALREADY_PENDING_OR_PASSED`：已有待审或已通过/已例外放行的首件记录。
- `FAI_APPROVER_MUST_DIFFER_FROM_SUBMITTER`：违反职责分离，提交人不得审批或例外放行本人首件。
- `FAI_DECISION_REASON_REQUIRED`：驳回或例外放行必须填写不少于 3 个字符的原因。
- `FAI_APPROVAL_REQUIRED`：开工前必须完成首件批准或经授权例外放行。

---

## 5. 验收标准与权限 SQL

- **权限初始化 SQL**：`docs/sql/esop_fai_permissions.sql`（在 `MesProduction` 菜单下新增 6 个 `mes:esop:*` 按钮权限，Snowflake ID `1860000000000000361..366`）。
- **自动化验证**：
  - 离线单测：`backend/tests/plugin/production/test_esop_fai.py`（覆盖发布互斥、工单下达冻结、新版不影响旧工单、`Execution` 与 `Shopfloor` 双入口门禁、禁用账号阻断、SoD 自审阻断、例外放行审计、无 eSOP 向后兼容）。
  - 真实 MySQL 事务回滚：`scripts/validate_esop_fai_mysql.py`。
  - 迁移升降级：`a7e9s2o4p6f8` ↔ `z6k9m2p4r7s8` 往返通过。
- **后续可扩展**：按班次/换模/设备重启细化首件触发策略；对接设备电子秤/SPC 采样数据自动回填首件测量值。
