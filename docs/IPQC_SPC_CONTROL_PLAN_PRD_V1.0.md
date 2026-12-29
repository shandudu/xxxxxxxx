# 巡检控制计划、过程采样与 SPC 异常处置 PRD V1.0

更新日期：2026-12-29 | 对应路线图：批次 8（对标项 G） | 归属插件：`quality`（联动 `production` Andon） | 接口前缀：`/api/v1/mes/spc`

## 1. 业务目标与首期范围

补齐过程巡检（IPQC）与统计过程控制（SPC）闭环：**巡检控制计划（规格限与控制限分离）→ 定时/逐样本子组采集 → Xbar-R / I-MR 控制图计算 → 样本不足诚实提示（拒绝生成虚假 Cp/Cpk）→ 失控/超规自动联动 Andon 告警与异常处置**。

首期核心设计原则：
- **逐样本独立建表**：每组巡检子组（`mes_spc_subgroup`）包含 `n` 条逐样本实测值（`mes_spc_sample_reading`），绝不将普通单条检验结果拼凑成时间序列。
- **规格限与控制限严格分离**：工程规格 `USL / LSL / Target` 与统计控制限 `UCL_X / CL_X / LCL_X / UCL_R / CL_R / LCL_R` 分别存储、分别判定（超规触发 `SPEC_OUT_OF_TOLERANCE`，失控触发 `WE1_*` / `WE4_RUN_8_SAME_SIDE`）。
- **诚实能力指数门禁**：当已采子组数 `< min_subgroups_for_capability` 时，接口明确返回 `capability_status = 'INSUFFICIENT_SAMPLES'` 且 `cp / cpk / pp / ppk = null`，绝不输出虚假过程能力指数。
- **异常联动处置**：超规或 SPC 判异自动写入 `mes_spc_alert`，并在启用 `auto_trigger_andon` 时同事务创建 `QUALITY` 类 `ProductionAndonEvent`，支持后续异常处置关闭及关联 NCR。

## 2. 数据模型（4 张表，Alembic `e3s6p9c4q7r2`）

| 表名 | 用途 | 关键约束 |
| --- | --- | --- |
| `mes_spc_control_plan` | 巡检控制计划（物料/工序/设备、图表类型、子组大小、频次、规格限与控制限分离字段） | `uk_mes_spc_plan_code_deleted` |
| `mes_spc_subgroup` | 过程采样时间序列子组（子组序号、采样时间、均值 `x_bar`、极差/移动极差 `r_value`、判异结果） | `uk_mes_spc_subgroup_no` |
| `mes_spc_sample_reading` | 子组内逐样本实测值与单点超规标记 | `uk_mes_spc_reading_idx` |
| `mes_spc_alert` | SPC 失控/超规告警单（关联自动创建的 Andon 事件与可选 NCR，记录处置闭环） | `uk_mes_spc_alert_no` |

## 3. 权限定义（`docs/sql/spc_ipqc_permissions.sql`）

挂载于 `MesQuality` 下（ID `1860000000000000401..405`）：
- `mes:spc:view`：SPC 与巡检查看
- `mes:spc:plan`：巡检控制计划维护
- `mes:spc:sample`：过程子组采样录入
- `mes:spc:calculate`：控制限与能力指数测算
- `mes:spc:alert`：SPC 异常处置

## 4. 验收规则 `ACC-SPC-01`

1. 规格限（USL/LSL）与统计控制限（UCL/CL/LCL）分离保存；创建控制计划时校验 `USL > LSL` 及 `XBAR_R` 子组大小 `2..10`。
2. 样本子组不足（`< min_subgroups_for_capability`）时返回 `INSUFFICIENT_SAMPLES` 且 `cp/cpk/pp/ppk` 全为 `None`。
3. 达到最小子组数后基于标准 Shewhart 常数（`A2/D3/D4/d2`）准确计算控制限与 `Cp/Cpk/Pp/Ppk`，支持锁定控制限。
4. 录入超规或失控子组（Rule 1 超出 UCL/LCL、Rule 4 连续 8 点同侧）时自动生成 `SpcAlert` 并同事务创建 `QUALITY` Andon 事件，支持关闭处置。
