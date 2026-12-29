# 整箱分配与扫码发货复核 PRD V1.0

后续扩展：2026-09-30 的[组托/拆托与扫托交付 PRD](PALLET_GROUP_SCAN_DELIVERY_PRD_V1.0.md)扩展原输入码、托成员快照与扫托发货。本文件“不组托”的描述是批次 1 当时范围，当前托业务以新 PRD 为准，旧独立箱仍兼容。

日期：2026-09-30。后端 FastAPI/MySQL，前端 Vue；业务代码位于 F 盘项目。

## 目标与范围

销售订单行 → 分配多个已入库整箱 → 逐箱扫码复核 → 一次出库过账 → 箱码/发货/客户交付追溯。

首期每张拣配单只对应一个销售订单行，支持同物料不同批次箱；只支持无父容器的 CARTON，不支持组托、拆箱、部分箱、跨库移箱和已发箱退货。

## 库存与启用规则

1. 为物料配置整箱发货控制，默认关闭；使用 `erp:sales:confirm` 启用/关闭。已有入库未发箱或活动拣配单时不得关闭。启用时核对来源库位账面库存足以覆盖全部未发整箱。
2. 启用后普通销售发货接口必须拒绝该物料，所有整箱发货均走复核流程。
3. 当前生产报工已经入账，包装放行不再增加库存。箱的库位取包装任务所关联生产入库流水；本期不提供箱库位移动。
4. 启用物料的已入库未发整箱形成库存保护下限；调整/调拨/领用等负向流水不得降低库存到该下限以下。保护下限不再加到 `reserved_quantity`，避免重复占用。
5. 包装入库及拣配/发货时都核对箱量与账面库存。入库时已有库存不足就拒绝。分配只占用箱，不生成库存流水。

## 拣配与质量规则

- 拣配单创建需要 `erp:sales:shipment`，查看使用 `erp:sales:view`；沿用现有权限入口。
- 同一箱只能有一条活动分配；已发箱永不重复分配。取消保留分配事实并释放箱供重新分配。
- 订单必须可发货，客户必须启用发货；订单剩余数量要扣除同一行其他活动拣配占用量。创建单以幂等键防重复，并核对原请求参数。
- 箱必须 STORED、CARTON、无父箱，来源任务已包装放行；物料与订单行相同。箱内容、数量、批次及来源报告一致，SN 必须 ACTIVE 且质量 PASS；批次必须通过既有效期/质量/召回门禁。
- 保留分配时箱版本和数量；扫码复核只接受本单分配的箱码。重扫同箱不增加数量或生成新的复核事实。
- 发货前再次检查所有箱当前版本/状态、批次、SN、客户、订单余量、所有箱均已复核及实际库存。创建后发生质量隔离的箱不得沿用旧复核发出。
- 发货整次事务写入原销售 Shipment/ShipmentLine、出库流水、拣配状态和 HU=SHIPPED，SN 同步 SHIPPED；失败全部回滚。已有 OTIF/签收继续复用。
- 发货请求有幂等键；同单同键重试返回原发货，同单不同键已发也返回原单，不生成第二次出库；跨单重用键拒绝。
- 每箱关联发货行，按箱码查询可以看到订单、客户、分配、扫码时间、发货及签收状态。取消记录保留；不支持软删除这些历史。

## 页面与 API

销售页面新增“整箱交付”区域，包含物料控制开关、订单/行选择、输入多个箱码创建拣配、拣配列表、逐箱回车复核、取消/发货、箱码交付追溯。请求处理中禁用重复提交，网络不确定时复用原创建/发货幂等键。中英文完整。

- `GET/PUT /api/v1/erp/sales/hu-shipping/policies/{material_id}`。
- `GET/POST /api/v1/erp/sales/hu-picks`，GET 分页默认20、最大100。
- `GET /api/v1/erp/sales/hu-picks/{pick_id}`。
- `POST /api/v1/erp/sales/hu-picks/{pick_id}/scan|cancel|post`。
- `GET /api/v1/erp/sales/hu-shipping/by-code/{hu_code}`。

## 模型与并发

新增物料控制表、拣配头及整箱分配行；分配行使用箱 ID + 活动槽唯一约束，取消时将活动槽改为本行 ID，保留历史。记录原箱码、版本、数量、来源库位/批次及最终发货行。

同类事务锁顺序：销售订单 → 物料 → 包装任务按 ID → 箱按 ID → 追溯对象 → 库存位置。启用/库存保护共享物料锁。关键读取使用锁定读刷新 ORM，避免 MySQL 重复读旧快照导致重复分配。整箱只在发货事务内变为 SHIPPED。

发货只锁本次涉及的物料，避免多物料订单引入额外的反向锁顺序。唯一键冲突以及 MySQL 死锁/锁超时返回可识别的 409，事务依赖负责回滚，原请求可重试。扫码时间按 MySQL 当前字段的秒精度记录，重扫不改原时间。

## 验收

真实 MySQL 覆盖双箱分配/复核/发货、同键重试、错箱/未复核/超量/质量或效期变化拒绝、取消再分配、普通发货绕过拒绝、库存保护、两会话争抢同箱；检查出库量只扣一次且每箱可追溯。业务测试数据回滚或在独立验收 schema 中隔离。模型迁移、权限路由、前端类型检查和构建也必须通过。

现场扫码枪/浏览器操作、实物箱一致性、托盘和退货属于后续验收与批次。

## 实现与本地验证记录（2026-09-30）

已落地入口：销售管理 `/erp/sales` → “整箱交付”。先选择物料启用整箱控制，再选择已确认销售订单及订单行，输入箱码创建拣配；选择拣配单逐箱扫码，全部复核后点击发货过账；下方按箱码查询客户和签收。多批次由各箱的实际来源批次决定，不手工指定仓位或批次。

实现文件：

- 模型、输入输出及业务：`backend/plugin/sales/model/hu_shipping.py`、`schema/hu_shipping.py`、`service/hu_shipping_service.py`。
- API：`backend/plugin/sales/api/v1/erp/hu_shipping.py`；`plugin.toml` 为此文件单独配置发现入口，防止启动时漏注册或重复注册。
- 库存保护：`backend/plugin/inventory/service/hu_stock_guard.py`，接入原 `post_transaction` 和包装入库；原库存余额和有效期门禁使用当前锁定读。
- 前端：`frontend/apps/web-antdv-next/src/plugins/sales/views/hu-delivery.vue`、`api/hu-shipping.ts`。F 盘运行前端同步，不修改 C 盘旧项目。
- 迁移：`u1h4s6p8q0r2`，前序 `t0p3k5m7n9r1`。本机 MySQL 已升级到该单一 head。

验证证据：

| 规则 | 本地结果 / 证据 |
| --- | --- |
| 新表冷建与已有匹配表检查 | 独立临时 MySQL schema 使用真实 Alembic Operations 执行本条迁移，随后重复结构检查通过；不等同于整条历史迁移链的干净库验收 |
| 两箱发货 + SN + 客户签收追溯 | 两箱 10 件，其中一箱有 5 个 SN；出库量 -10，每箱独立发货行，SN=SHIPPED，客户/签收追溯通过 |
| 同键和不同键重试已发单 | 仍返回原发货；两会话同时过账只有一张发货单 |
| 两订单抢同箱 | 两连接并发只有一个胜者，另一方收到箱已占用；取消再分配保留两条历史 |
| 未复核、错箱、重复箱、超剩余、版本变化 | 各自拒绝；重复扫码保留原复核时间 |
| 复核后质量冻结、过期 | 过账再次检查并拒绝，不沿用旧复核放行 |
| 数量发货绕过、负库存调整、关闭控制 | 均拒绝；未发箱库存下限保持有效 |
| 第二箱出库失败 | 第一箱库存流水/余额、订单累计发货、箱及 SN 状态全部回滚 |
| 库存旧 ORM 缓存 | 一会话先读余额，另一会话增库存后提交，首会话扣减使用最新余额，通过 |
| 权限与插件挂载 | 9 个操作覆盖匿名、错权限、禁用角色/菜单、非职员写入及正确权限；真实插件注入测试确认 9 个操作只挂载一次 |
| 选定离线回归 | 最终 153 项通过，包含全部插件配置校验及依赖无环检查；存在既有 Pydantic `json_encoders` 弃用警告 |
| HTTP/MySQL 客户/BOM、ORM 分页、包装回滚 | focused 检查通过 |
| 前端 | 1260 个源文件比较一致；TypeScript 类型检查和生产构建通过；未做真实浏览器/扫码枪测试 |
| 批次效期 FEFO/召回兼容 | `validate_shelf_life_fefo_recall_rollback.py` 通过并回滚 |

`scripts/validate_hu_shipping_mysql.py` 自动创建随机命名的 `fba_hu_acceptance_<uuid>` 验收数据库，测试结束只清理本次创建的精确数据库，不修改配置的业务数据库。执行账号需有 CREATE/DROP DATABASE 权限；不得改为直接清空业务库。GitHub Actions 已增加此步骤，尚未远程执行。

复验命令：

```powershell
.\.venv\Scripts\python.exe scripts/validate_project_acceptance.py --profile focused --include-frontend --frontend-root F:\pythonProject\fastapi-best-architecture-ui-master
.\.venv\Scripts\python.exe scripts/validate_hu_shipping_mysql.py
```

第二条是仅本功能的独立 MySQL 验收。focused 不等于全域验收。

提示配置：新成功/必填/重试提示通过 `getConfigurableTip`，可在普通 `ui_tips` 字典中添加 `sales.hu.saved`、`sales.hu.created`、`sales.hu.verified`、`sales.hu.cancelled`、`sales.hu.posted`、`sales.hu.required`、`sales.hu.reasonRequired`、`sales.hu.pending` 等 key 的中英文值。未配置时使用双语默认文案；本期没有覆盖用户现有字典数据。新错误 key 支持 `api_errors` 字典覆盖，默认回退文件采用加载器实际使用的 `apiErrors.json` 命名空间。

未通过/受限项明确记录：

- 当前 Redis `127.0.0.1:6379` 未连接。完整 `register_app` 依赖 Redis，不能据此宣称完整应用启动或全路由检查成功；旧 Redis 初始化失败会 `sys.exit()` 且退出码为 0，不能把该退出码当成功证据。新接口通过不连接 Redis 的真实插件注入及真实路由角色测试验证。
- 额外执行旧 `validate_sales_delivery_otif_rollback.py` 未通过：复用历史演示订单、以当前时间签收后结果为 LATE，而脚本固定断言 OTIF。本期不改历史交期，也不把延期改判准时；需另做独立准时/延期夹具回归。
- 暂不支持托盘、拆/零箱、箱跨库移位、已发箱 RMA、箱级召回 UI；并未宣称所有 PRD 或全域生产验收完成。源码未提交或推送 Git。
