# 离散制造 ERP + MOM 一体化平台

基于 [FastAPI Best Architecture](https://github.com/fastapi-practices/fastapi_best_architecture)（后端）与 Vben Admin 5 / Vue 3 / Ant Design Vue（前端）构建的插件化 **ERP + MOM（MES / WMS / QMS）一体化制造管理系统**。

> **核心特色**：内置借鉴 SAP S/4HANA 思想的统一单账本内核 `erp_kernel`（移动类型引擎 + Mini-OBYC 自动科目矩阵 + Mini-ACDOCA 统一日记账），并通过 **`KernelAutoSyncService` 与现有采购/库存/生产/销售同事务直写焊死**——业务单据与物理库位/线边仓/虚拟在制（WIP）/财务总账科目在同一数据库事务内要么一起成功、要么一起回滚，从底层彻底消灭“MES 与 ERP 月底在制对不上”。

---

## 总体架构

```mermaid
flowchart TB
    subgraph BIZ["业务执行层（逻辑清晰分层）"]
        WMS["WMS 仓储/线边仓<br/>采购收货 · 调拨 · 发货/箱托"]
        MES["MES 车间执行<br/>工单 · 正领/倒冲 · 报工 · 边角料"]
        QMS["QMS 全面质量<br/>IQC/FQC · NCR/CAPA · 判废"]
    end

    KERNEL["erp_kernel 统一移动与过账引擎<br/>同事务直写 · 幂等防重 · 确定序行锁 · 禁止删除仅红冲"]

    subgraph LEDGER["单一真相源（Single Source of Truth）"]
        SWL["stock_wip_ledger & balance<br/>物理库位 + 虚拟 WIP 库位"]
        UJ["universal_journal (Mini-ACDOCA)<br/>借贷平衡统一财务与成本日记账"]
    end

    OUT["实时视图与月结<br/>在制看板 · 往来对账/核销 · 利润表 · 资产负债表 · 工单差异 · 4103 损益结转"]

    WMS --> KERNEL
    MES --> KERNEL
    QMS --> KERNEL
    KERNEL --> SWL
    KERNEL --> UJ
    SWL --> OUT
    UJ --> OUT
```

---

## 业务模块地图

| 业务域 | 核心插件 / 能力 |
| --- | --- |
| **统一单账本内核** | `erp_kernel`：移动类型引擎、混合领料/倒冲与欠料补冲、边角料 `531` 回收、零在制结案、往来月结对账/三单匹配/`2202` 暂估核销/账龄、遗留单据幂等桥接、三大报表与月结 5 项体检及 `4103` 自动结转 |
| **基础主数据与工程** | `warehouse`、`material`、`supplier`、`customer`、`equipment`、`bom`（含单向替代料审批与工单冻结）、`routing`、`operation_material`、ECO 工程变更、批次/SN 追溯（`trace`） |
| **计划与供应链** | `sales`（制造报价与实际毛利回看 / SO / ATP-CTP / OTIF / 箱托交付）、`planning`（MPS / MRP / 替代料缺料缓解）、`purchasing`（询比价 RFQ 定点 / PO / 收货 / 采购 OTIF / 委外加工闭环）、`inventory`（余额 / 补货 / 效期 FEFO / 召回） |
| **制造与车间执行** | `production`（工单 / eSOP 与首件放行 FAI / 工位机台扫码上料 6 重防错与 FIFO 自动扣料 / 单件 SN 过站防跳站与关键件 1:1 装配追溯 / 报工 / 包装 / 返包）、`scheduling`（APS 有限产能排程 / 车间终端 / 人员资质准入）、Andon 异常 |
| **质量与售后** | `quality`：IQC/IPQC/FQC 门禁、巡检控制计划与 Shewhart SPC（Cp/Cpk + 失控自动触发 Andon）、NCR/MRB、返工联动、CAPA/8D、客诉 RMA、售后执行、SLA 驾驶舱、SQM 与 PPAP/AVL |
| **设备、模具与绩效** | `maintenance`（点检保养报修/停机/备件成本）、模具全生命周期、`equipment/iot`（设备与电子秤原始事件接入、幂等重放与 OEE 人工对账）、`performance`（OEE / MTBF / MTTR） |
| **成本、财务与治理** | `costing`（成本与毛利）、`finance`（AR/AP/三单匹配/银行对账/月结/税务/现金流/预算/固定资产与离线盘点）、统一预警中心与双语字典 |

---

## 快速启动

### 环境要求
- **Python 3.12**（`uv` + `.venv`）
- **MySQL 8.0+**（库名 `fba`，配置位于 `backend/.env`）
- **Redis 6/7+**（完整在线启动与权限扫描需要）
- **Node.js 22.18+ / 24+** 与 **pnpm 11+**

### 1. 数据库增量迁移（已有库严禁执行 `fba init`）
```powershell
cd F:\pythonProject\fastapi_best_architecture
.\.venv\Scripts\fba.exe alembic current
.\.venv\Scripts\fba.exe alembic upgrade --revision head
```

### 2. 启动后端 API
```powershell
cd F:\pythonProject\fastapi_best_architecture
.\.venv\Scripts\fba.exe run --host 127.0.0.1 --port 8000 --no-reload --workers 1
# API: http://127.0.0.1:8000/api/v1  |  Swagger: http://127.0.0.1:8000/docs
```

### 3. 启动前端（独立运行目录，与主仓库 `frontend/` 保持字节一致）
```powershell
cd F:\pythonProject\fastapi-best-architecture-ui-master
pnpm dev:antdv-next
```

---

## 常用验收命令

```powershell
cd F:\pythonProject\fastapi_best_architecture

# 1. 静态基线检查
.\.venv\Scripts\python.exe scripts\validate_project_baseline.py --repository-only

# 2. 离线核心回归测试
.\.venv\Scripts\python.exe scripts\validate_project_acceptance.py --profile offline --timeout 180

# 3. erp_kernel 真实 MySQL 事务回滚验证（无污染）
.\.venv\Scripts\python.exe scripts\validate_erp_kernel_mysql.py

# 4. 迁移头与双前端目录一致性校验
.\.venv\Scripts\python.exe scripts\validate_migration_head.py
.\.venv\Scripts\python.exe scripts\validate_frontend_mirror.py --mirror F:\pythonProject\fastapi-best-architecture-ui-master

# 5. 前端类型检查与生产构建（在运行目录执行）
cd F:\pythonProject\fastapi-best-architecture-ui-master
pnpm -F @vben/web-antdv-next run typecheck
pnpm -F @vben/web-antdv-next run build
```

---

## 文档导航

- **[docs/README.md](docs/README.md)**：全部 63 份架构、PRD、审查与验收文档分类总目录
- **[docs/ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md](docs/ERP_KERNEL_UNIFIED_LEDGER_PRD_V1.0.md)**：`erp_kernel` 统一单账本内核 PRD（含四阶段能力、18 张表、API 与验收边界）
- **[docs/GLOBAL_ROADMAP_EXECUTION_SUMMARY_V1.0.md](docs/GLOBAL_ROADMAP_EXECUTION_SUMMARY_V1.0.md)**：Batches 1–12 + 单账本内核全局实施总览与验收台账
- **[docs/FULL_REPO_CODE_REVIEW_REPORT_V1.0.md](docs/FULL_REPO_CODE_REVIEW_REPORT_V1.0.md)**：全仓 4-Agent 并行深度代码审查与 P0/P1/P2 修复闭环报告
- **[docs/PRD_IMPLEMENTATION_ACCEPTANCE_MATRIX_V1.0.md](docs/PRD_IMPLEMENTATION_ACCEPTANCE_MATRIX_V1.0.md)**：PRD 实现与验收矩阵
- **[CODEX_HANDOFF.md](CODEX_HANDOFF.md)**：项目完整演进历史、踩坑记录与交接说明

---

## 致谢与许可证

底层脚手架基于 [FastAPI Best Architecture](https://github.com/fastapi-practices/fastapi_best_architecture) 与 [Vben Admin](https://github.com/vbenjs/vue-vben-admin)，遵循 [MIT License](./LICENSE)。
