# 组托/拆托与扫托交付 PRD V1.0

日期：2026-09-30。F 盘 FastAPI/MySQL + Vue 项目；承接整箱交付，不创建第二份库存账。

## 1. 本期目标与边界

已入库整箱 → 组托 → 托码预览/查询 → 扫托分配 → 扫托或逐箱复核 → 一次发货 → 托/箱/客户签收追溯。

本期托内所有箱来自同一包装任务，因此物料、来源库位和批次一致；一托最多 100 箱，并受包装规格 `cartons_per_pallet` 限制。支持同一订单行一次选择多托及独立箱，展开后总箱数不超过 100。跨任务/混物料混批组托、跨库移托、部分托发货、托中增减箱、拆箱和退货不在本期。需要改组时先取消拣配、整托拆托，再创建新托。

## 2. 组托与拆托规则

- 沿用 HU 的 PALLET 类型和 `parent_hu_id`，托 HU 的任务只是来源锚点，不再录入产品扫描内容。托数量/容量由子箱合计，库存保护只计实际子箱，不再叠加托数量。
- 物料必须启用整箱交付控制。组托仅接受 STORED、独立 CARTON，任务已包装入库；箱当前质量、效期、SN、来源数量和库存对账均须通过。活动拣配占用、已发、已有父托和重复输入均拒绝。
- 组托与拆托不增加或扣减库存，不修改生产报工、任务累计包装数量或原箱内容。
- 创建托使用幂等键并核对原请求。创建时托为 STORED，子箱记录父托，子箱版本递增。原普通 HU 创建接口不再允许创建托或任意父子绑定，以免绕过控制。
- 拆托必须提供当前托版本、原因和幂等键；仅未发且未被拣配占用的 STORED 托可拆。子箱恢复独立箱且版本递增；原托标记 VOIDED，保留原数量和历史，不复用托码，不删历史。
- 同键重试返回原操作对应的托及其当前状态，不再次执行操作；例如旧组托请求在拆托后重试仍返回原 VOIDED 托，不重组。幂等键换参数拒绝。取消拣配不拆托，仅释放占用。

## 3. 扫托分配、复核与发货

- 原拣配 `hu_codes` 可输入箱码或托码。托码必须展开所有当前子箱；托与其子箱同时输入、重复托/箱、展开超 100 箱均拒绝。已在托内的箱不得绕过托进行单箱分配。
- 保存原输入码、每箱父托 ID/托码/托版本以及原箱版本、数量、仓位和批次。原箱式拣配记录保持兼容，新增字段为空。
- 扫本单托码会逐箱执行既有质量/版本检查，再给所有子箱记录复核时间；重扫不覆盖已复核时间。允许对已完整分配的托逐箱复核，但发货前仍要求全部子箱完成。
- 发货重新锁定来源任务、托和所有子箱，核对成员集合、托/箱版本、汇总量及全部质量门禁。任何子箱异常都阻止整托，不允许跳过异常箱。
- 库存流水和发货行仍按实际子箱生成；托不生成额外流水。子箱、SN、托状态和发货单在同一事务变为已发；失败整体回滚。并发抢托/抢箱只有一方成功，并发拆托与分配不得留下半组成员。
- 箱码与托码均能查询拣配/客户/发货/签收；每行保留实际箱码和分配时托码，拆托后的取消历史也可还原。

## 4. 页面与权限

销售管理 → 整箱交付新增托盘管理：分页托列表、箱码组托、按托码查询、子箱和组拆历史、二维码预览、带原因拆托。托码预览不是物理打印成功证明，本期不新增打印审计业务。

沿用 `erp:sales:view` 查看和 `erp:sales:shipment` 组拆/扫码/发货，物料控制仍需 `erp:sales:confirm`。新提示使用 `ui_tips` 可配置双语回退；错误使用 `api_errors` 可配置双语回退。

- `GET /api/v1/erp/sales/pallets`：分页 20，最大 100。
- `GET /api/v1/erp/sales/pallets/by-code/{code}`：当前子箱与最近 100 条组拆事实。
- `POST /api/v1/erp/sales/pallets/group`：箱码、可选托码、幂等键。
- `POST /api/v1/erp/sales/pallets/{id}/ungroup`：当前版本、原因、幂等键。
- 原拣配/扫码/发货/追溯 API 扩展支持托码，不新增平行发货入口。

## 5. 模型、迁移与并发

新增 `mes_packaging_pallet_operation`：托 ID、GROUP/UNGROUP、请求键、请求指纹、原因、操作人和不可变子箱快照。拣配头增加原输入码 JSON；拣配行增加可空的托 ID/码/版本。原 HU 层级字段复用，旧业务记录不回填或删除。

共享物料锁串行化组拆与箱交付，之后按任务 ID 和 HU ID 加锁；销售流先锁订单/订单行再进入物料锁。关键成员查询使用 MySQL 当前锁定读，不能依赖旧 ORM/重复读快照。唯一键/锁冲突返回 409，请求事务回滚。

## 6. 验收要求

真实 MySQL：双箱组托不增加库存；拆托再组保留历史；扫托展开和复核；重复输入/超量/占用/版本/质量/过期阻断；托内箱单独分配被拒绝；并发组托抢同箱、两订单抢托、拆托与分配竞争；第二子箱出库失败全部回滚；并发发货只扣一次；托码追到客户签收。新迁移冷建与已有表检查、角色权限、插件注册、旧整箱回归和前端类型检查/构建均需验证。

验收数据使用独立随机 MySQL schema 并清理，不修改真实业务数据。现场扫码枪、浏览器弱网、实物托一致性以及全域应用启动单独验收；不因本期通过而宣称全项目验收完成。

## 7. 本期实现与本地验收记录

2026-09-30 完成本期 PRD、模型、迁移、服务、4 个托管理 API、既有拣配/扫码/发货/追溯扩展、双语页面和可配置提示。销售管理 → 整箱交付可进行组托、查托、码预览、拆托、整托分配和复核。托预览不声称打印成功，普通箱标签 API 明确拒绝托。

实现文件：`production/model/packaging.py` 的不可变组拆事实、`sales/service/pallet_service.py`、`sales/service/hu_shipping_service.py`、`sales/schema/pallet.py`、`sales/api/v1/erp/hu_shipping.py`、`inventory/service/hu_stock_guard.py`，以及 `sales/views/pallet-manager.vue` 与 `hu-delivery.vue`。托成员使用共享物料锁及当前读；拆托允许清理质量/效期已异常但未占用的托，不要求问题箱先获质量放行。

本地验证结果：

- 200 项选定测试通过，含新托展开上限、成员与版本检查、普通创建绕过防护、双语和新增 4 API × 6 身份的角色测试。单元身份由测试替代，未验证真实 JWT 签名与登录。
- `scripts/validate_hu_shipping_mysql.py` 联动 `validate_pallet_delivery_mysql.py`：新表实际冷 DDL 和已有结构检查通过；原箱式交付回归通过；双连接组托抢同箱、两订单抢托、拆托与分配竞争均只有一方成功；第二箱出库失败，托/箱/SN/库存/订单/发货全部回滚；并发发货不重复扣账，托不产生额外流水。
- 真实 ASGI 路由 + MySQL：组托/查托/分页/拆托/拣配/扫托/发货/追溯 JSON 序列化、同键重试、422 参数检查、409 冲突通过。JWT 身份被替换，未运行完整中间件/Redis 登录环境。
- `validate_project_acceptance.py --profile focused --timeout 180` 六项检查通过：选定测试、托/箱 MySQL、客户/BOM HTTP/MySQL、ORM 分页、包装事务回滚、仓库基线。focused 不是 full 全域验收。
- 现有配置 MySQL 从 `u1h4s6p8q0r2` 升级至 `v2p5a7l9t1m3`，`validate_migration_head.py` 确认 current=head。只新增审计表、可空字段及外键，没有回填或删除旧业务记录。
- 前端两份 F 盘源码比较 1262 文件无差异，运行目录的类型检查及生产构建通过。验收夹具只在随机临时库落账，每次 finally 清理本次临时库；实际配置库的其它事务夹具均回滚。

未完成现场扫码枪、实物托盘、浏览器弱网/刷新恢复、用户角色数据范围隔离、GitHub Actions 远端 CI 或全项目所有 PRD 验收。2026-09-30 本地 Redis 6379 端口不可连接，完整应用启动/登录尚未验证。代码与 PRD 尚未提交/推送 Git。

补充工具边界：当前后端虚拟环境未安装 Ruff，本轮不宣称 Python lint 通过；上述选定 pytest、MySQL、迁移检查和前端检查的通过结论不依赖 Ruff。

复验命令（F 盘后端根目录）：

```powershell
.\.venv\Scripts\python.exe scripts/validate_project_acceptance.py --profile focused --timeout 180
.\.venv\Scripts\python.exe scripts/validate_migration_head.py
.\.venv\Scripts\python.exe scripts/validate_frontend_mirror.py --mirror F:\pythonProject\fastapi-best-architecture-ui-master
```

前端在 `F:\pythonProject\fastapi-best-architecture-ui-master` 运行 `pnpm -F @vben/web-antdv-next typecheck` 和 `pnpm -F @vben/web-antdv-next build`，前提是与主仓库 `frontend` 源码比较通过。后续按路线图进入 ECO PRD；本期不提前实现 ECO。
