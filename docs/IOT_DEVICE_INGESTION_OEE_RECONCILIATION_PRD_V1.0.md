# 设备与电子秤数据接入、生产事件与 OEE 对账 PRD V1.0

更新日期：2026-12-29 | 对应路线图：批次 9（对标项 H） | 归属插件：`equipment`（联动 `production`） | 接口前缀：`/api/v1/mes/iot`

## 1. 业务目标与首期范围

建立面向 PLC 计数器、电子秤与产线运行信号的**统一采集适配层 → 原始事件幂等/乱序/断线补发/计数器重置留痕与重放 → 设备采集与人工报工 OEE 对账**闭环。

首期硬性原则：
- **四要素留痕**：每条接入事件必须落库 `device_time`（设备时间）、`received_time`（接收时间）、`source_event_id`（来源事件 ID）和不可变 `raw_payload`（原始 JSON）。
- **严格幂等与重放**：同 `(endpoint_id, source_event_id)` 重复上报直接幂等返回原记录不重复累加；支持按事件 ID 安全重放字段映射（递增 `replay_count`）。
- **乱序 / 断线补发 / 计数器重置识别**：
  - `device_time` 早于该采集点历史最大设备时间 → 自动标记 `out_of_order = true`。
  - `received_time - device_time > 60s` → 自动标记 `late_arrival = true`（断线补发）。
  - 累计计数模式（`CUMULATIVE`）下若当前值小于上一条设备时间之前的累计值 → 自动标记 `counter_reset_detected = true` 并以当前值计入增量 `delta_value`，绝不产生负数跳变。
- **绝不将设备计数等同于合格报工**：对账单并列展示设备原始计数、称重合计、设备停机分钟数、以及工单人工报工良品/不良品数量；存在差异时必须填写差异说明（`IOT_RECONCILE_REASON_REQUIRED`）方可核销确认。

## 2. 数据模型（3 张表，Alembic `f4i7o0t5d8e3`）

| 表名 | 用途 | 关键约束 |
| --- | --- | --- |
| `mes_iot_device_endpoint` | 设备/电子秤采集点与 JSON 字段映射配置 | `uk_mes_iot_endpoint_code` |
| `mes_iot_raw_event` | 不可变原始事件台账（含设备时间、接收时间、幂等键、乱序/补发/重置标记与重放计数） | `uk_mes_iot_event_source` |
| `mes_iot_oee_reconciliation` | 设备采集与工单人工报工 OEE 对账单 | `uk_mes_iot_reconcile_no` |

## 3. 权限定义（`docs/sql/iot_device_ingestion_permissions.sql`）

挂载于 `MesEquipment` 下（ID `1860000000000000411..415`）：
- `mes:iot:view`：设备采集与对账查看
- `mes:iot:endpoint`：采集点映射配置
- `mes:iot:ingest`：设备事件接入
- `mes:iot:replay`：原始事件重放
- `mes:iot:reconcile`：采集与报工 OEE 对账

## 4. 验收规则 `ACC-IOT-01`

1. 模拟设备/电子秤按配置 `field_mapping` 与 `scale_factor` 正确解析计数、称重与停机事件，留存原始 JSON 与双时间戳。
2. 同 `source_event_id` 重复推送严格幂等（不重复入账）；支持乱序、断线补发与累计计数器重置识别，且重放事件保留幂等性。
3. OEE 对账单正确汇总设备计数与人工报工良品/不良品差异；有差异且无说明时拦截，填写原因后完成对账闭环。
