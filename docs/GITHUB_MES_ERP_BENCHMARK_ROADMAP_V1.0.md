# GitHub MES / ERP 对标与功能路线图 V1.0

调研日期：2026-09-30。对象：F 盘 FastAPI / MySQL 后端及 Vue 前端当前工作区，包括此前尚未提交的包装功能。

## 1. 结论与调研口径

本项目已有订单、MRP、生产执行、质量、供应商、追溯、财务、设备和人员资质等业务代码。下一阶段优先补齐现场操作与跨模块联动，再扩展独立模块。

优先顺序建议：包装箱托仓储交付 → 工程变更 ECO → 电子作业指导与首件放行。需要立即扩展新的 ERP 业务时，委外加工、采购询比价和制造报价也有价值。

本文是对标调研及迭代建议，不代表新增功能已经实现。现状判断来自本地模型、服务、接口、前端和需求文档检查，没有重新执行全项目验收；“已有”表示找到业务入口，“未发现”表示在检查范围未找到独立实现。

GitHub Stars 为本次访问页面显示的近似值，随时间变化；不据此判断生产成熟度，也不是全 GitHub 排名。远端能力以维护者仓库与官方文档为依据，未部署对方系统验证。

## 2. 对标项目

| 项目 | 页面显示 Stars | 本次参考方向 | 证据边界 |
| --- | ---: | --- | --- |
| [Odoo](https://github.com/odoo/odoo) | 约 54.8k | 工程变更、容器库存、条码仓储、委外 | 官方产品文档可能覆盖不同版本/发行版；不把文档中的全部功能视作社区仓库已有代码 |
| [ERPNext](https://github.com/frappe/erpnext) | 约 39.7k | 委外、替代料、询价报价、工序与质检联动 | 功能细节另引用官方文档 |
| [Dolibarr](https://github.com/Dolibarr/dolibarr) | 约 7.7k | ERP/CRM、订单与库存的业务入口组织 | 用作 ERP 广度对照，不把它作为高阶 MES 依据 |
| [qcadoo MES](https://github.com/qcadoo/mes) | 943 | 中小制造企业的生产管理与模块组织 | README 明确区分社区/商业版，部分集成和高级能力属于商业版 |
| [WebErpMesv2](https://github.com/SMEWebify/WebErpMesv2) | 219 | 制造报价、技术附件、图纸与业务单据联动 | 补充行业参考，规模小于前三个 ERP 项目，功能声明来自 README |
| [OpenMES](https://github.com/Mes-Open/OpenMes) | 148 | 平板工位体验、逐步操作、离线队列、MQTT | 补充现场参考，不把 README 的离线/集成声明视作已验证的交付保证 |

## 3. 本项目已有基础与缺口

| 领域 | 检查到的本地基础 | 值得补的能力 |
| --- | --- | --- |
| BOM/工艺 | BOM 版本、生效日期、复制、比较；工单保存 BOM/工艺版本快照 | 变更申请、审批、生效策略和受影响工单处理 |
| 现场执行 | 工位签到、派工、执行开完工、前序工序门禁和资质校验 | 受控指导书、确认记录、首件批准、执行参数与证据 |
| 包装/交付 | 扫码装箱、称重、检验、返包、历史、找箱；销售发货按数量/批次扣库存 | 箱托归属、拣配、扫码复核、箱与发货单关联、防重复发箱 |
| 质量 | 检验项目、模板、采样计划、数值结果、NCR/CAPA | 定时巡检、控制计划、过程数据采集和 SPC |
| 采购/供应商 | 采购订单、收货、交期承诺、采购 OTIF、SQM、AVL | 询价单、报价版本、比价、定点审批和采购转单 |
| 生产供应链 | 领退料、工序耗料、MRP、采购/生产建议 | 委外供应商库存与核销、工程批准的替代料 |
| 设备 | 维修、停机、Andon、OEE、模具管理 | 采集点映射、事件接入、自动采集与人工业务对账 |

检查入口：

- `backend/plugin/bom/model/bom.py`、`bom_item.py` 和 `service/bom_service.py`。
- `backend/plugin/routing/model/routing.py`、`routing_operation.py`。
- `backend/plugin/production/model/production.py`、`execution.py` 和 `service/execution_service.py`。
- `backend/plugin/scheduling/service/shopfloor_service.py`、`workforce_service.py`。
- `backend/plugin/production/service/packaging_service.py`、`api/v1/mes/packaging.py`。
- `backend/plugin/sales/service/sales_service.py`、`model/sales.py`。
- `backend/plugin/quality/model/quality_standard.py`。
- `backend/plugin/purchasing/service/purchasing_service.py`、`backend/plugin/supplier/model/supplier.py`。
- `docs/FINISHED_GOODS_SCAN_PACKAGING_PRD_V1.0.md`、`SHOPFLOOR_DISPATCH_TERMINAL_PRD_V1.0.md`、`MPS_MRP_MODULE_PRD_V1.0.md`。

## 4. 推荐功能及首期范围

### A. 包装箱托 → 扫码拣配 → 发货复核

类型：已有需求的跨模块补齐。优先级：高。工作量：大，分期实施。

参考 Odoo 的 [物理容器与包装规格区别](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/inventory/product_management/configure.html)、[条码库存操作](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/barcode/setup/operation_types.html) 和 [嵌套包装](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/inventory/product_management/configure/pack_in_pack.html)。借鉴容器、内容、库位、业务单据的关联方式。

现场流程：销售待发货 → 分配可用箱 → 扫码复核产品/批次/数量 → 发货过账 → 箱状态与签收关联 → 客诉按箱追溯。

首期实现整箱发货：新增箱与发货行关联、拣配单、扫描复核记录，防重复分配/发箱，校验客户和订单物料、剩余数量、质量隔离、过期与召回状态。随后再做组托/拆托及扫托展开，最后处理拆箱与部分箱发货。

关键前置规则：本项目生产报工已经产生库存，`release_to_stock` 当前链接原库存流水并更新箱状态。因此必须先明确包装管理产品的可发库存口径，建立箱内数量与账面库存对账。启用包装交付控制的产品，销售直发入口也要执行相同门禁。发货只生成一次出库流水，组托不增加库存，不能另做一份容器库存账而任其与现有库存脱节。

验收案例：两个箱分配同一订单，第一箱重扫不增加数量；隔离箱、过期箱及已发箱被拒绝；剩余量不足不能整箱发出；发货箱合计与出库流水一致；不同订单并发争用同一箱仅一方成功。

### B. 工程变更 ECN/ECO → BOM/工艺审批生效

类型：在已有版本能力上增加独立业务闭环。优先级：高。工作量：中到大。

参考 Odoo 官方 [工程变更单](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/plm/manage_changes/engineering_change_orders.html) 的变更版本与生效流程；这里只借鉴产品设计，不认定该能力全部存在于社区仓库。

流程：变更申请 → 新版 BOM/工艺草稿 → 差异比较 → 工程/质量审批 → 影响分析 → 指定生效 → 关联任务处理。

首期增加变更单、审批事实、版本关联和影响清单。复用 BOM 比较与工单快照，分别处理未下达工单、已领料工单和在制工单。旧工单保留原快照；需要切换的工单走显式重算及审批。生效必须协调默认 BOM、工艺版本、MRP 和未执行建议。

验收案例：换料审批后新工单用新版本，已开工工单仍能还原旧版；被拒绝变更不影响生产；延期生效和撤销可追溯；并发生效不会出现两个默认版本。

### C. 电子作业指导书 → 首件放行 → 工位执行

类型：现场深化。优先级：高。工作量：中。

参考 [ERPNext 工序与检验模板联动](https://docs.frappe.io/erpnext/operation)、[OpenMES 的逐步工位操作](https://github.com/Mes-Open/OpenMes) 及 [WebErpMesv2 的技术附件管理](https://github.com/SMEWebify/WebErpMesv2)。

流程：工艺绑定受控指导书 → 下达工单冻结版本 → 操作员查看并确认 → 首件检验/批准 → 批量执行 → 关键参数与完工证据。

首期支持 PDF/图片指导书版本、工序/物料适用范围、执行确认和首件放行记录。确认与检验门禁要接到通用生产执行入口和派工入口，避免只在页面按钮处控制。变更后的指导书不能替换历史执行证据；保存执行时使用的版本。首件放行的作用域需明确为工单/工序，后续再细化班次、换模和设备重启。

验收案例：未确认指导书或首件未批准时不能开始批量执行；新版发布不改旧工单证据；异常授权有原因与操作人记录；禁用人员仍不能操作。

### D. 委外加工 → 发料 → 回厂检验 → 余料核销 → 结算

类型：新 ERP/MES 业务模块。优先级：按实际是否外协决定。工作量：大。

参考 [ERPNext 委外](https://docs.frappe.io/erpnext/subcontracting) 及 Odoo 社区仓库中实际存在的 [委外门户控制器](https://github.com/odoo/odoo/blob/19.0/addons/mrp_subcontracting/controllers/portal.py)。

适合热处理、电镀、喷涂、外协装配。首期先支持一段委外工序：加工服务采购、发出自有原料、供应商保管库存、分批回厂、检验、实耗/损耗/余料结算及加工费归集。供应商 SQM/AVL 资格继续控制准入。

关键规则：材料发给供应商时仍是本企业资产；委外未回数量可核对，退料/损耗各自有依据；不把普通原料采购收货冒充委外收货。与普通工单的内部耗料口径统一。

### E. 采购询价 RFQ → 多供应商报价 → 比价定点 → 采购订单

类型：新采购前置流程。优先级：中高。工作量：中。

参考 [ERPNext RFQ](https://docs.frappe.io/erpnext/request-for-quotation) 和 [供应商报价比较](https://docs.frappe.io/erpnext/supplier-quotation)。

首期实现内部询价与录入报价，不依赖供应商门户。由 MRP/采购申请带出物料数量，记录报价有效期、币种、单位、税价、MOQ、交期和付款条件；将 SQM/采购 OTIF/AVL 纳入比较。授权人员说明选择依据并转单，保留当时价格与选择快照。

验收重点：同币种与单位换算后才比较；失效报价、未获准供应商不得转单；已转数量可追踪，重复转单不超额。该流程与已有供应商质量评分互补。

### F. 替代料审批 → MRP 缺料缓解 → 实际投料追溯

类型：新物料规则，并与计划/生产联动。优先级：中高。工作量：中到大。

参考 [ERPNext Item Alternative](https://docs.frappe.io/erpnext/item-alternative)。本地 `MPS_MRP_MODULE_PRD_V1.0.md` 已把替代料列为后续范围，现有可选 BOM 行不等于替代关系。

首期建立有方向的替代关系、换算比例、生效期、产品/工艺适用范围与审批。计划展示可替代供应，生产冻结本次批准的替代方案，领料及耗料按实际材料记录，并在原料到成品追溯中展开。

验收重点：不能默认双向替代；客户限制、质检状态、有效期和单位必须满足；同一份替代库存不能同时覆盖多条缺料；BOM 理论需求与实际替代耗料分别可还原。

### G. 巡检控制计划 → 过程采样 → SPC → 异常处置

类型：质量深化。优先级：中。工作量：中到大。

本地已有检验标准和数值结果，可作为入口。SPC 是本次差异分析提出的扩展建议，不宣称上述每个开源项目均已实现。

先建立采样时点、工序/设备关联和逐样本结果，再选定一种控制图，随后联动告警/Andon/NCR。现有一条检验项目数值不直接当作完整时间序列或子组样本。规格上下限和统计控制限需分别保存，统计样本不足时展示不足，不生成虚假的能力指数。

### H. 设备/电子秤数据接入 → 生产事件 → OEE 对账

类型：系统集成。优先级：有硬件后提升。工作量：大，先做小范围适配。

参考 [OpenMES README 中的 MQTT 接入方向](https://github.com/Mes-Open/OpenMes)。

首期可选一台电子秤或一条产线，用 HTTP/消息接入适配层收事件，保存设备时间、接收时间、来源事件 ID 和原始数据，完成字段映射、幂等与重放；再连接称重或运行/停机事件。用模拟设备可验软件协议，物理采集仍需实机验收。

后续协议适配按现场设备选择。计数器重置、乱序、断线补发和人工修改要有对账规则，不能直接把设备计数等同于合格报工数量。

### I. 制造报价 → 材料/工时/外协估算 → 销售订单 → 实际毛利回看

类型：新销售前置流程。优先级：定制加工企业中高。工作量：中到大。

参考 [WebErpMesv2 的制造报价与成本估算](https://github.com/SMEWebify/WebErpMesv2) 和 [ERPNext 销售报价](https://docs.frappe.io/erpnext/quotation)。

首期建立客户报价版本、BOM/工艺估算快照、数量阶梯和审批后转订单。复用已有工单成本与客户毛利，回看当初估价与实际成本差异。与 E 的采购询价分别建单，不能共用一个没有买卖方向的报价表。

## 5. 建议实施批次与验收门槛

| 批次 | 首期交付 | 主要复用 | 完成后应可演示 |
| --- | --- | --- | --- |
| 1 | 整箱分配、扫码发货复核、统一发货门禁、箱库存对账 | packaging / sales / inventory / trace | 装箱检验后按箱发货，同箱不能重复发货，账实数量一致 |
| 2 | 组托/拆托及扫托发货 | 批次 1 的箱交付记录 | 扫一个托码展开子箱，隔离子箱能阻断交付 |
| 3 | ECO 审批、生效与在制影响清单 | bom / routing / production / planning | 新旧版本并行且历史可还原 |
| 4 | 指导书版本、工位确认、首件放行 | shopfloor / execution / quality | 操作员按版本执行，首件未批准时被阻止 |

委外、询比价、制造报价按企业实际业务排入后续；替代料和 SPC 需各自专门 PRD；硬件接入按现场设备准备情况推进。

每批先完成具体 PRD，再做模型/迁移/服务/API/双语页面、权限与实际 MySQL 回归。涉及库存或审批要覆盖重复请求与真实并发；现场操作须补浏览器及扫码设备验收。此前 focused 验收不能替代新增链路验收。

## 6. 当前不宜重复建设的模块

MRP、ATP/CTP、OTIF、NCR/CAPA、供应商准入/评分、资产折旧、设备维修、模具和人员资质已有业务入口，应先检查实际完整度及联动缺口。已有的工序顺序与人员资质门禁也应复用。

多工厂/多公司/多币种虽是成熟 ERP 常见方向，但牵涉库存归属、财务账簿和数据隔离，先单独定义组织模型。它们不能通过增加一个筛选字段就算完成。

## 7. 调研边界与下一步

本次仅新增此调研文档，未修改业务代码、执行数据库迁移或提交 Git。推荐下一项具体 PRD 为《整箱分配与扫码发货复核》，以现有包装和销售链路为基底。

## 8. 后续实施状态（2026-10-01）

第 7 节是调研当时的操作记录，不是当前代码状态。调研后的三批已分别实现：

- 批次 1：[整箱分配与扫码发货复核](HU_PICKING_SHIPMENT_PRD_V1.0.md)，含统一出库门禁、库存保护和交付追溯。
- 批次 2：[组托/拆托与扫托交付](PALLET_GROUP_SCAN_DELIVERY_PRD_V1.0.md)，含完整托展开、成员快照、竞争防护和客户签收追溯；本地 200 项选定测试及 focused/MySQL 验证通过。
- 批次 3：[ECO 审批、生效与在制影响](ENGINEERING_CHANGE_ECO_PRD_V1.0.md)，含产品管控、提交后冻结、不同人员审批、BOM/标准工艺/分配计划原子发布及旧工单/MRP 影响确认；376 项选定测试、真实 MySQL 并发/冷迁移/回滚、权限 SQL、focused 八项及前端检查通过。MRP 只登记需重算，不自动重算；旧工单快照不重写。
- 批次 4（2026-12-28）：[电子作业指导书（eSOP）与首件放行（FAI）](ESOP_FIRST_ARTICLE_INSPECTION_PRD_V1.0.md)，含受控版本库、同作用域单生效互斥、工单下达冻结不可变快照、操作员确认、首件审批/驳回/例外放行（强制 SoD）与 `ProductionExecution`/`Shopfloor` 统一开工硬拦截；Alembic head=`a7e9s2o4p6f8`。
- 批次 5（2026-12-28）：[委外加工闭环（Subcontracting）](SUBCONTRACTING_CLOSED_LOOP_PRD_V1.0.md)，含供应商保管库存守恒、SQM 准入、发外协料 `261` / 回厂 `109` + 加工费暂估 `Dr 5001/Cr 2202` + `101` / 退料 `262` / 核准报废 `551` 同事务直写 `erp_kernel` 与零余料结案门禁；Alembic head=`b8s3u5b7c9n1`。
- 批次 6（2026-12-28）：[采购询比价 RFQ 与比价定点](PURCHASING_RFQ_QUOTATION_PRD_V1.0.md)，含多版本报价自动归档、跨币种/单位标准化比价、SQM/OTIF/AVL 联查与准入拦截、强制依据定点快照及分批转标准采购订单；Alembic head=`c9r4f6q8a2b3`。
- 批次 7（2026-12-29）：[替代料审批、MRP 缺料缓解与实际投料追溯](SUBSTITUTE_MATERIAL_APPROVAL_PRD_V1.0.md)，含单向替代与 SoD 审批、客户/质检/效期门禁、MRP 共享库存防重用测算、工单冻结快照、实际替代领耗与 `erp_kernel` 同步及原料-成品批次追溯；Alembic head=`d2s5u8b3m6n9`。
- 批次 8（2026-12-29）：[巡检控制计划、过程采样与 SPC 异常处置](IPQC_SPC_CONTROL_PLAN_PRD_V1.0.md)，含规格限与控制限分离、逐样本子组时间序列、样本不足诚实提示、Xbar-R/I-MR 控制图与 Cp/Cpk、失控自动联动 Andon 及异常处置；Alembic head=`e3s6p9c4q7r2`。
- 批次 9（2026-12-29）：[设备与电子秤数据接入、生产事件与 OEE 对账](IOT_DEVICE_INGESTION_OEE_RECONCILIATION_PRD_V1.0.md)，含采集点映射、双时间戳原始事件留痕、严格幂等/重放、计数器重置/乱序/补发识别及设备计数 vs 人工报工对账；Alembic head=`f4i7o0t5d8e3`。
- 批次 10（2026-12-29）：[制造报价、BOM/工艺成本估算与实际毛利回看](MANUFACTURING_QUOTATION_MARGIN_PRD_V1.0.md)，含独立客户制造报价版本、BOM/工艺五项成本估算快照、数量阶梯、SoD 审批转销售订单及实际毛利回看；Alembic head=`g5q8u1o6t9m4`。
- 批次 11（2026-12-29）：[工位/机台扫码上料、工序级 BOM 防错与报工自动消耗闭环](SHOPFLOOR_MATERIAL_FEEDING_CONSUMPTION_PRD_V1.0.md)（Phase 1+2 全量落地），含料槽配置、在机料位池、不可变流水、6 重扫码防错门禁、FIFO 跨卷自动扣料、`BACKFLUSH_OP` 自动联动与零双扣、换卷接续、尾料 `262` 退料、跨工单 `262+261` 双单转挂及 IoT 低料脉冲预警；Alembic head=`h6f9e2d5c8a1`。
- 批次 12（2026-12-29）：[单件 SN 序列号过站防跳站与关键件一对一装配绑定追溯](SHOPFLOOR_SERIAL_WIP_KEYPART_GENEALOGY_PRD_V1.0.md)，含 3 张新表、防跳站/防重/幂等、关键件一对一 SN 与批次门禁、`TraceRelation` 谱系同步、NG 冻结/返工回流/换件留痕及 HU 反向穿透；Alembic head=`i7s0n3w6k9p2`。

全部十二批对标路线图模块（A–I + 统一单账本内核 + 机台扫码上料闭环 + 单件 SN 过站与关键件谱系）均已完成本地代码实现与验证；现场扫码、物理设备实机联调与在线 Redis 权限扫描待拉起生产依赖后执行。
