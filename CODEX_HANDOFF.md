# python+fastapi（MES+ERP）— Codex 历史对话交接文档

- **时间跨度**：`2026-07-30 22:25` ~ `2026-10-01 08:08`
- **历史会话概况**：共 8 个对话线程、累计约 198 轮对话（其中最后 1 个主线长对话共 123 轮，覆盖从核心闭环对齐到财务、模具、包装、箱托交付及 ECO 工程变更的完整演进）。
- **唯一主代码目录（F 盘）**：
  - **后端主仓库**：`F:\pythonProject\fastapi_best_architecture`（Git 仓库根目录，内含 `backend/` 与同步跟踪的 `frontend/`）
  - **独立运行前端目录**：`F:\pythonProject\fastapi-best-architecture-ui-master`（Vben Admin Monorepo，主应用 `apps/web-antdv-next`）
  - **Git 远端**：`origin` 指向用户仓库 `https://github.com/shandudu/xxxxxxxx.git`（分支 `main`）；原开源上游已重命名为 `upstream`。
- **历史废弃目录警告**：`C:\Users\7\Documents\python+fastapi` 为早期误建的独立 SQLite 单体版 MVP，**F 盘项目已完全不引用它**；后续接力严禁向 C 盘目录写代码。

---

## 1. 项目概览与业务架构

本项目基于 `fastapi_best_architecture`（后端）与 `Vben Admin / antdv-next`（前端）插件化体系，演进为一套覆盖**基础主数据 → 计划排程 → 供应链与仓储 → 生产制造 → 全面质量与售后 → 包装箱托交付 → 设备模具与人员资质 → 成本与财务总账**的 MES + ERP 一体化系统。

### 1.1 技术栈与分层架构

- **后端**：Python 3.12、`uv` + `.venv`、FastAPI、Pydantic v2、SQLAlchemy 2.0 异步模式（`mysql+asyncmy`）、Alembic 增量迁移、MySQL 8（库名 `fba`）、Redis、Granian ASGI、内置 JWT/RBAC/数据权限/操作日志与插件加载机制。分层：`API → Schema → Service → CRUD → Model → Database`。
- **前端**：Vue 3.5 + TypeScript + Vite 8 + Ant Design Vue + pnpm Monorepo（`apps/web-antdv-next`），插件页面自动发现（`src/plugins/<name>/views/...`），支持中英文国际化及可配置双语业务字典。

### 1.2 业务架构演进全貌

1. **地基主数据层**：仓库/库区/库位三层树（`Warehouse → Area → Location`）、物料分类/单位/主数据、供应商（分类/联系人/供货物料）、客户（分类/联系人/地址）、设备分类/台账、标准工序、工作中心、批次/SN/追溯编码与关系底座。
2. **工程定义与变更层**：版本化 BOM（草稿/生效/停用/复制/防成环/多层展开/需求计算）、版本化工艺路线（标准工时计算）、工序物料计划（`operation_material`）、**ECO 工程变更**（新版复制/差异对比/审批冻结/成套生效/旧工单影响确认）。
3. **计划与供应链层**：销售订单 → MPS/MRP 净需求展开 → 采购/生产计划下达 → 销售 ATP/CTP 交期评估与 MRP 联动重算 → 销售交付与 OTIF → 供应商交期协同与采购 OTIF → 安全库存/补货点/自动补货建议。
4. **车间执行、资源与包装交付层**：生产工单（冻结 BOM/Routing 快照）→ 领料/退料/余料退回/物料差异/执行看板 → APS 有限产能排程（班次/日历/负荷/甘特图/派工）→ 车间班组与工位终端 → 生产异常 Andon → 人员技能/证书/排班准入拦截 → 设备运维/备件领用/停机扣减 APS 产能/OEE-MTBF-MTTR → 模具全生命周期（穴位/上下模/报工冲次/保养拦截/成本）→ 完工品扫码包装/返包/扫码追溯/找箱 → 整箱分配/组托拆托/扫码发货复核。
5. **全面质量与售后层**：检验项目/抽样方案/模板/标准 → IQC/过程检/FQC 终检门禁（批次 `HOLD`）→ NCR/MRB 处置 → 返工任务联动生产工单与复检 → CAPA/8D 改善闭环 → 客户投诉与 RMA → 退款/换货/维修/报废售后执行 → 质量 SLA 运营驾驶舱 → 批次效期/FEFO/召回 → SQM 供应商整改 SCAR 与评分 → 供应商准入/审厂/样品承认/PPAP/AVL 采购拦截。
6. **成本、财务与平台治理层**：生产成本核算与产品/客户毛利 → 移动平均库存计价 → AR/AP/自动开票/三单匹配/收付款计划/银行对账 → 财务月结关账/库存盘点/税务台账/现金流预测 → 成本中心/预算控制/费用报销 → 固定资产全生命周期/采转固/财税双账折旧/移动扫码离线盘点与审批 → 统一预警中心（`/monitor/alerts`）与中英双语可配置字典。

---

## 2. 已完成模块与阶段清单

所有核心业务模块均已挂载在 `MES 制造管理`（`/mes`）或对应 ERP/监控菜单下，并配齐 PRD（`F:\pythonProject\fastapi_best_architecture\docs\`）与增量迁移。

| 阶段 / 模块 | 核心后端能力（插件/表/API） | 前端入口与能力 | 数据库 / 权限 / 测试状态 |
|---|---|---|---|
| **基础主数据与追溯** | `warehouse`（仓/区/位树、批量生成）、`material`（分类/单位/物料）、`supplier`（`/api/v1/erp/supplier`）、`customer`（`/api/v1/erp/customer`）、`equipment`（分类/台账/状态机）、`trace`（编码规则/Lot/SN/拆并批/正反向追溯） | `/mes/warehouse`、`/mes/material`、`/mes/equipment`、`/mes/trace`、供应商/客户三栏页；已接入国际化 | MySQL 表与菜单权限已建；均已通过插件单测与 `vue-tsc`/构建 |
| **BOM 与工艺工程** | `bom`（版本/复制/防成环/展开/需求计算）、`routing`（`operation`/`work_center`/`routing`/`routing_operation`）、`operation_material`（工序投料计划） | `/mes/bom`、`/mes/operation`、`/mes/work-center`、`/mes/routing`、工序物料页 | 42+ 单测通过；已修复 `size<=200` 分页与废弃外键 |
| **采购/库存/生产/销售闭环** | `purchasing`（PO/分批收货/退供）、`inventory`（余额/流水/调整/调拨/退料）、`production`（工单快照/领料/执行/实耗/报工/余料退回/差异/看板）、`sales`（多行 SO/发货/质量门禁）、`demo`（双闭环演示与 `DEMO-*` 真实业务数据） | 采购、库存、生产执行、销售、制造演示中心页 | 65+ 核心表入库；双闭环真实 MySQL 事务验证通过；已导出 `seed_business_demo_data.sql` |
| **MPS/MRP、APS 与车间终端** | `planning`（MPS/MRP 展开、计划单下达、ATP/CTP 自动重算）；`scheduling`（班次/日历/前后向排程/负荷/派工 + `shopfloor` 班组/工位/签到/开工自动建执行记录） | `/mes/planning`、`/mes/scheduling`、车间终端（`plugins/shopfloor`） | Alembic 增量迁移；83~113+ 项测试与真实事务回滚通过 |
| **设备运维、绩效与模具** | `maintenance`（点检/保养/报修/停机扣减 APS 产能/备件领用/费用凭证 6602-2202/停机成本）；`performance`（OEE/A-P-Q/MTBF/MTTR/节拍/Pareto）；模具生命周期（台账/穴位/上下模/冲次累计/保养拦截/成本） | 设备运维、`/mes/performance`、模具工作台 | 均完成 MySQL 迁移升降级、事务回滚与前端构建验收 |
| **质量、售后与供应商治理** | `quality`：检验标准/IQC-FQC 门禁 → NCR/MRB → 返工工单/RETEST → CAPA/8D → 客诉/RMA → 售后执行（退/换/修/报废）→ SLA 驾驶舱；**SQM**（SCAR/评分/采购阻断）；**供应商准入/PPAP/AVL** | 质量管理多页签工作台（返工/CAPA/RMA/售后/运营驾驶舱）、SQM、供应商生命周期工作台 | 均完成 Alembic 迁移、MySQL 回滚验证及权限菜单同步 |
| **Andon、交付 OTIF、补货与效期** | 生产异常 `Andon`（停机/缺料/质量派工升级）；销售 `ATP/CTP`（`/erp/sales/promise`）；销售 OTIF（`/erp/sales/delivery`）；采购 OTIF（`/erp/purchasing/delivery`）；安全库存/自动补货（`/mes/inventory/replenishment`）；批次效期/FEFO/过期冻结/复检/召回（`shelf-life.vue`） | 对应前端看板与工作台；销售发货支持自动 FEFO | 均已通过 MySQL 回滚验证、迁移升降级与前后端构建 |
| **人员资质与排班准入** | 工种/技能等级/证书有效期预警/工作中心与工序岗位授权/复用 APS 班次排班/开工与报工自动资质拦截 | 人员资质与排班管理工作台 + 准入预检 | 172 表结构校验通过；提交 `c59c3e9` 已推 `origin/main` |
| **成本核算与财务闭环** | `costing`（成本期间/料工费与质量损失/工单结转/产品客户毛利）；`finance`（移动平均计价/AR-AP/凭证/自动开票/三单匹配/收付款计划/银行对账/月结关账/库存盘点/税务台账/现金流预测/成本中心/预算 80%-100% 预警/费用报销/固定资产全生命周期/采转固/财税双账折旧/移动扫码离线盘点与照片审批） | `plugins/costing`、`plugins/finance`（含响应式移动端 Web/PDA 扫码盘点与 `localStorage` 离线同步） | MySQL 迁移与多轮回滚验证通过；已修插件标签与 Snowflake SQL |
| **平台治理与双语字典** | 统一预警中心（`GET /api/v1/monitors/alerts`，聚合 5 类风险）；372 个接口权限扫描；双语可配置字典（`sys_dict_data` 扩展中英文长文本、`getDictText` 变量替换、`ui_tips`/`api_errors` 首批 73 条） | `/monitor/alerts`、字典管理页；首批 6 个模块已切入可配置双语提示 | 整项目验收 `validate_project_acceptance.py` 曾达 `checks=25`；双语字典提交 `b34b1e1`/`154d11d` 已推送 |
| **包装、箱托交付与 ECO（最新未提交）** | `production/packaging`：包装规格/任务/箱码 HU/Lot-SN 扫码/称重失效与版本锁/防重锁/封箱/标签打印预览/检验放行/返包闭环/扫码追溯/扫码找箱；**整箱分配与扫码发货**；**组托拆托与扫托交付**；**ECO 工程变更** | `plugins/packaging`、销售管理 → 整箱交付、生产执行 → ECO 工程变更 | **Turn 110–123 全部本地实测通过（最新 376 项测试 + 8 项专项 + 前端构建 + 本机 MySQL 已建新表），但均尚未 `git commit / push`** |
| **ERP+MOM 统一单账本内核（2026-12 新增）** | `erp_kernel`（18 张表）：移动类型引擎 + Mini-OBYC + Mini-ACDOCA、混合正领/倒冲/欠料补冲、边角料 `531` 回收、零在制结案、往来对账/三单匹配/`2202` 暂估/多对多核销/账龄、遗留单据幂等桥接、利润表/资产负债表/工单差异分析、月结 5 项体检与 `4103` 自动结转损益关账 | `plugins/erp-kernel`（6 大工作台页签，已与运行目录字节级对齐） | 已随安全还原点提交至本地 `14dbb3c`（未 push） |
| **Batches 4–12 深化闭环（2026-12-28~29）** | eSOP/FAI（`a7e9s2o4p6f8`）、委外加工（`b8s3u5b7c9n1`）、采购 RFQ（`c9r4f6q8a2b3`）、替代料审批（`d2s5u8b3m6n9`）、巡检 SPC（`e3s6p9c4q7r2`）、IoT 设备接入与 OEE 对账（`f4i7o0t5d8e3`）、制造报价与毛利回看（`g5q8u1o6t9m4`）、机台扫码上料闭环（`h6f9e2d5c8a1`）、**单件 SN 过站与关键件一对一追溯（`i7s0n3w6k9p2`）** | `esop.vue`、`subcontract.vue`、`rfq.vue`、`substitute.vue`、`spc.vue`、`iot.vue`、`quotation.vue`、`feeding.vue`、`serial-wip.vue`（均已双目录同步） | 全部通过 435 项离线单测 + 11 套 MySQL 8 回滚 + 前端 9,498 模块构建，已提交并同步 Git |

---

## 3. 关键运行环境、启动方式与开发约定

### 3.1 环境依赖与配置要点

- **后端 Python**：通过项目 `.venv` + `uv` 管理（依赖由 `uv.lock` 锁定，执行 `.\.venv\Scripts\uv.exe sync --locked`）。
- **数据库（MySQL 8）**：
  - 本地连接：`127.0.0.1:3306`，库名 `fba`，配置位于 `F:\pythonProject\fastapi_best_architecture\backend\.env`（`DATABASE_TYPE='mysql'`，密码与 `TOKEN_SECRET_KEY` 等敏感项已脱敏，保留在本地 `.env` 中，**禁止提交到 Git**）。
  - Docker Compose（`docker-compose.yml`）已统一切换为 MySQL 8（服务名 `fba_mysql`）与 `fba_redis`。
- **Redis**：本机 `127.0.0.1:6379`，旧 Windows 服务名 `rediszt3`（版本偏旧，曾报 RESP3 `HELLO` 错误，需 Redis 6/7 或在 `backend/database/redis.py` 显式 `protocol=2`；当前最新几轮提示本机 Redis 未连接，完整启动后端前需先拉起 Redis）。
- **前端 Node/pnpm**：必须使用 **Node.js 22.18+ 或 24+**（旧版 v20.11.0 构建会报 `node:util` 缺失）及 `pnpm`（`11.9.0`）；由于独立运行前端目录无 `.git`，安装依赖遇到 `lefthook` 报错时需加 `$env:CI="true"`。

### 3.2 常用启动与验收命令

```powershell
# 1. 后端启动（F 盘主仓库，任选一种）
cd F:\pythonProject\fastapi_best_architecture
$env:UV_CACHE_DIR="$pwd\.uv-cache"
.\.venv\Scripts\uv.exe run fba run
# 或无 reload 单 worker 启动 / PyCharm 直接运行 backend\run.py：
.\.venv\Scripts\fba.exe run --host 127.0.0.1 --port 8000 --no-reload --workers 1
# 地址：API http://127.0.0.1:8000/api/v1 | Swagger http://127.0.0.1:8000/docs

# 2. 数据库增量迁移（已有数据库严禁运行 fba init！）
cd F:\pythonProject\fastapi_best_architecture
.\.venv\Scripts\fba.exe alembic current
.\.venv\Scripts\fba.exe alembic upgrade

# 3. 前端启动（独立运行目录，代理指向 http://localhost:8000）
cd F:\pythonProject\fastapi-best-architecture-ui-master
pnpm dev:antdv-next
# 默认访问 http://localhost:5173（若端口占用可能顺延至 5175）

# 4. 常用自动化验证
cd F:\pythonProject\fastapi_best_architecture
.\.venv\Scripts\python.exe scripts\validate_project_acceptance.py --include-frontend
.\.venv\Scripts\python.exe scripts\validate_mes_erp_mysql.py
```

### 3.3 硬性开发约定

1. **严禁对已有库执行 `fba init`**：`fba init` 会尝试删表重建并因物理外键中途报错导致业务数据丢失；一切库结构变更必须走 **Alembic 增量迁移**，且验证 `upgrade → downgrade → upgrade`。
2. **所有新功能遵循「先 PRD → 后代码 → 实库事务回滚验证 → 前端 typecheck/build」**：PRD 统一存放在 `F:\pythonProject\fastapi_best_architecture\docs\`，并同步登记至 `docs/PRD_IMPLEMENTATION_ACCEPTANCE_MATRIX_V1.0.md`。
3. **两份前端目录一致性**：Git 仓库内 `F:\pythonProject\fastapi_best_architecture\frontend` 与运行目录 `F:\pythonProject\fastapi-best-architecture-ui-master` 必须保持同步（已加入构建前差异检查，受检 1,256 个文件需保持一致）。
4. **插件规范**：
   - `plugin.toml` 的 `tags` 只能使用框架允许的白名单值：`agent, ai, auth, mcp, notification, other, payment, storage, task`（禁止自定义 `manufacturing`/`erp`/`finance`/`costing`）。
   - 每个新插件需同时具备 MySQL/PostgreSQL 及 **Snowflake 主键模式**的初始化/销毁 SQL，否则全量启动会校验失败。
   - SQLAlchemy dataclass 模型字段：带默认值的字段严禁排在无默认值必填字段之前。
5. **库存与单据会计口径**：生产报工已记库存入账；包装放行/整箱/组托仅更新箱托可用状态与追溯关系，**严禁重复增减库存**；整箱发货复用既有出库流水。
6. **Git 安全红线**：禁止提交任何真实 `.env` 文件；不要误提交本地既有的 `backend/.env.example` 删除记录和 `scripts/__pycache__/`。

---

## 4. 踩过的坑与关键修复记录

1. **工作区混淆事故（C 盘 vs F 盘）**：历史上 Codex 曾两次误把业务/认证代码写到 `C:\Users\7\Documents\python+fastapi`（SQLite 单体），引发 8000 端口冲突（Granian 报 `WinError 10013`）及两套实现分叉。后续已全量适配并补齐至 F 盘 MySQL 插件架构，务必始终确认工作目录为 F 盘。
2. **公共分页把 ORM 对象提前转成 `dict`（提交 `0c88754`）**：`backend/common/pagination.py` 中 `paginated_data.model_dump()` 将分页 `items` 递归转为 `dict`，导致客户、供应商、物料、BOM、工艺路线列表大面积报 500（`'dict' object has no attribute '...'`）。已改为 `model_dump(exclude={'items'})` 保留原始 ORM 项。
3. **插件校验阻断后端启动（提交 `40eb6b4`）**：`costing`、`finance` 使用非法 `tags` 且缺少 MySQL Snowflake SQL，导致 `backend/run.py` 启动 worker 退出码 1。已修正标签、补齐 4 个 SQL 并新增 `backend/tests/plugin/test_plugin_config.py` 启动回归。
4. **Windows GBK 控制台输出崩溃**：Rich 打印 Emoji 导致 `UnicodeEncodeError`，使 `fba run` 崩溃；`backend/cli.py` 与 `backend/utils/console.py` 已注释原 Emoji 改为纯文本，且 `backend/run.py` 已补齐 Swagger/API 地址打印。
5. **物理外键遗留与 `fba init` 破坏**：旧字段 `mes_operation.default_work_center_id` 及其废弃外键 `fk_mes_operation_default_work_center` 曾阻断删表。已通过增量迁移 `8f3c9a7d2b11` 定向清理（保留其余 146 个正常物理外键），并修正 `fba alembic` 使用当前 `.venv` 执行。
6. **前端常见踩坑**：
   - 插件菜单组件路径必须写 `/plugins/<name>/views/index`（不带 `.vue`），此前漏写 `/plugins` 导致 404。
   - 后端分页硬上限 `size <= 200`，前端禁止发 `size=500`（已修复 `operation-material` 页改为 200 自动翻页）。
7. **MES 核心业务一致性审计修复（提交 `b7d3028` / `9e2f3b0`）**：
   - 修复批次拆并数量不守恒与源批次未关闭；
   - 修复补货重算漏识别 `FIRM` 建议导致重复下单；
   - 修复维修费用过账后仍可领料及幂等键跨工单串单、近 30 天停机跨边界统计偏差；
   - 修复同一检验单超量建多张 NCR、部分让步接收提前放行整批、Andon 终态可再派工/升级、报工缺幂等键；
   - 修复 MySQL `DATETIME` 秒精度导致 AVL 刚批准时偶发不可立即采购（提交 `2713018`）；
   - 修复包装称重后继续扫码旧称重未失效、多箱首箱封箱提前标整单已装箱、扫码连点与未知结果重试幂等键丢失、快速切任务旧请求覆盖新状态等问题。

---

## 5. 最新进度与后续待办事项（下一步接力重点）

### 5.1 当前精确停靠状态（截至 2026-10-01，第 123 轮）

- **远端 `origin/main` 最新已推提交**：`0c88754`（Turn 108，公共分页修复）。
- **F 盘本地大量最新成果尚未提交 Git（Turn 110–123）**，涵盖：
  1. 3 批包装与工程质量加固（称重失效/SN 防重锁、40 份 PRD 验收矩阵、业务 CI、标签预览二维码打印、两份前端 1,256 文件对齐、多箱状态与箱码历史）；
  2. 包装不合格返包闭环（含新表迁移）、装箱扫码追溯、扫码找箱；
  3. GitHub 头部 MES/ERP 对标 9 大路线图（`docs/GITHUB_MES_ERP_BENCHMARK_ROADMAP_V1.0.md`）；
  4. **路线图已落地 3 批**：
     - 整箱分配 → 扫码复核 → 发货 → 客户签收追溯（`docs/HU_PICKING_SHIPMENT_PRD_V1.0.md`）
     - 组托/拆托 → 扫托展开子箱 → 复核发货 → 客户签收追溯（`docs/PALLET_GROUP_SCAN_DELIVERY_PRD_V1.0.md`）
     - **ECO 工程变更**（`docs/ENGINEERING_CHANGE_ECO_PRD_V1.0.md`，`docs/sql/engineering_change_permissions.sql`，376 项测试 + 8 项专项检查 + 前端构建通过，本机 MySQL 已升级新表）。
  5. **2026-12 业财一体内核与文档整理**：
     - 新增 `erp_kernel` 统一单账本内核（Phase 1–4 + Bridge，详见 `docs/ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md`），Alembic head 已推进至 `z6k9m2p4r7s8`；
     - 完成独立代码审查并修复全部 17 项跨插件 P0/P1/P2 问题（权限空值拦截、JWT 登出吊销、折旧/对账/包装/ECO/效期锁序与 SQLSTATE 映射）；
     - 新增文档总目录 `docs/README.md` 并重写 `README.zh-CN.md`，`erp_kernel` 已接入 `validate_project_baseline.py` 与 `validate_project_acceptance.py`。
  6. **2026-12 路线图批次 4：eSOP + 首件放行（FAI）**：
     - 新增受控 eSOP 版本库、工单下达冻结快照、操作员确认、首件审批/例外放行（SoD）与 `ProductionExecution`/`Shopfloor` 双入口开工门禁（`docs/ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md`、`docs/sql/esop_fai_permissions.sql`），Alembic head 推进至 `a7e9s2o4p6f8`。
  7. **2026-12 同事务直写闭环（`KernelAutoSyncService`）**：
     - 将现有 `PurchasingService.create_receipt`、`ProductionService`（`release_order`/`issue_material`/`return_material`/`report_completion`）、`SalesService.create_shipment`（含 `HuShippingService`）、`InventoryService`（调拨/调整/报废）全部直接挂接 `erp_kernel` 同事务原子直写，共享 `BRIDGE:{org_id}:...` 幂等键并提供 `POST /bridge/sync-opening-balances` 期初库存一键对齐。
  8. **2026-12 路线图批次 5：委外加工闭环（Subcontracting）**：
     - 新增 5 张委外业务表、供应商保管库存守恒、加工费暂估 `Dr 5001 / Cr 2202`、同事务直写 `erp_kernel`、零余料结案门禁与权限 SQL（`docs/SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md`、`docs/sql/subcontracting_permissions.sql`），Alembic head 推进至 `b8s3u5b7c9n1`。
  9. **2026-12 路线图批次 6：采购询比价 RFQ 与比价定点**：
     - 新增 6 张 RFQ/报价/定点/转单表、多版本报价自动归档、跨币种/单位标准化比价、SQM/OTIF/AVL 联查与准入拦截、强制依据定点快照、分批转 PO 及权限 SQL（`docs/PURCHASING_RFQ_QUOTATION_PRD_V1.0.md`、`docs/sql/rfq_permissions.sql`），Alembic head 推进至 `c9r4f6q8a2b3`。
  10. **2026-12 路线图批次 7：替代料审批、MRP 缺料缓解与实际投料追溯**：
     - 新增 3 张替代料/工单冻结/MRP 缓解表并扩展 `mes_material_issue_line.substitute_approval_id`，实现单向替代与 SoD 审批、客户/质检/效期门禁、MRP 共享库存防重用、实际替代领耗与 `erp_kernel` 同步及原料-成品追溯（`docs/SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md`、`docs/sql/substitute_material_permissions.sql`），Alembic head 推进至 `d2s5u8b3m6n9`。
  11. **2026-12 路线图批次 8：巡检控制计划、过程采样与 SPC 异常处置**：
     - 新增 4 张 SPC 控制计划/子组/逐样本/告警表，实现规格限与控制限分离、样本不足诚实拦截、Xbar-R/I-MR 控制图与 Cp/Cpk、失控自动触发 QUALITY Andon 及异常处置（`docs/IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md`、`docs/sql/spc_ipqc_permissions.sql`），Alembic head 推进至 `e3s6p9c4q7r2`。
  12. **2026-12 路线图批次 9：设备与电子秤数据接入、生产事件与 OEE 对账**：
     - 新增 3 张采集点/原始事件/OEE 对账表，实现字段映射、双时间戳原始载荷留痕、幂等重放、计数器重置/乱序/补发识别与设备计数 vs 人工报工差异核销（`docs/IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md`、`docs/sql/iot_device_ingestion_permissions.sql`），Alembic head 推进至 `f4i7o0t5d8e3`。
  13. **2026-12 路线图批次 10：制造报价、BOM/工艺成本估算与实际毛利回看（10/10 路线图全部完成）**：
     - 新增 2 张客户制造报价与数量阶梯表（与采购 RFQ 彻底分离），实现 BOM/工艺五项成本估算快照、修订升版、SoD 审批转销售订单及 `erp_kernel`/`WorkOrderCost` 实际毛利差异回看（`docs/MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md`、`docs/sql/manufacturing_quotation_permissions.sql`），Alembic head 推进至 `g5q8u1o6t9m4`。
  14. **2026-12 路线图批次 11 + 全仓 4-Agent 并行深度审查修复 + Wave 1 P2 加固**：
     - 新增 3 张工位料槽/在机挂料/流水表并扩展 `mes_material_consumption.feeding_id`，实现 6 重扫码防错门禁、双卷 FIFO 自动扣料、`BACKFLUSH_OP` 自动联动与零双扣、换卷 `splice`、尾料 `unload`/`262`、跨工单 `262+261` 双单转挂、IoT 低料脉冲预警及主管 SoD 特批覆盖（`docs/SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md`、`docs/sql/feeding_permissions.sql`），Alembic head 推进至 `h6f9e2d5c8a1`；
     - 完成 4-Agent 独立全仓深度代码审查并闭环修复全部 P0/P1 及 Wave 1 P2 加固项（详见 `docs/FULL_REPO_CODE_REVIEW_REPORT_V1.0.md`），同时补齐 `docs/sql/legacy_plugin_permissions.sql`。
  15. **2026-12 路线图批次 12：单件 SN 过站防跳站与关键件一对一装配绑定追溯**：
     - 新增 3 张单件在制/过站流水/关键件绑定表（`docs/SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md`、`docs/sql/serial_wip_permissions.sql`），实现 SN 批量赋码防超上限、严格按冻结工艺序防跳站/防重/幂等、关键件 1:1 SN 与批次效期/冻结门禁、同步 `TraceRelation`、不良 `NG_HOLD` 冻结/返工回流/换件历史留痕及下游 HU 反查，Alembic head 推进至 `i7s0n3w6k9p2`。

### 5.2 下一步接力优先级清单

1. **【在线环境与权限导入验证】**
   - 非超级管理员联调时，按 `docs/MES_ERP_DEPLOYMENT_CHECKLIST.md` 指引导入 `docs/sql/*.sql` 下的 11 份幂等权限脚本并配置角色授权。
   - 拉起本机 Redis（`127.0.0.1:6379`），执行完整后端启动、在线路由权限扫描 `scripts/validate_route_permissions.py` 与浏览器端到端验收。

2. **【细节增强与现场硬件联调】**
   - 推进 `docs/FULL_REPO_CODE_REVIEW_REPORT_V1.0.md` 第 4 节剩余低风险细节项（`quality_service.py` 多处置顺序与多行 RMA 累退上限、`maintenance_service.py` 备件费用贷方科目、`finance_service.py` 预算并发锁/AR-AP 关账校验/盘点软删过滤）。
   - 双语业务字典第二期延续：剩余旧业务页面硬编码提示及静态文案分批迁移。
   - 现场硬件/并发实测：真实扫码枪、电子秤/PLC IoT 接入、标签打印机出纸、多连接高并发压测。
