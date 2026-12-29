# 单件 SN 序列号过站防跳站与关键件一对一装配绑定追溯 PRD V1.0

更新日期：2026-12-29 | 状态：已实现并验收（批次 12 · Alembic `i7s0n3w6k9p2`） | 归属插件：`production`（联动 `trace` / `operation_material` / `feeding` / `packaging`） | 接口前缀：`/api/v1/mes/serial-wip` | Alembic 版本：`i7s0n3w6k9p2`

---

## 1. 业务目标与适用场景

面向**电池顶盖、电机铁芯、壳体及精密离散装配产线**，补齐批次级管控之外的**单件（Piece-level SN）执行防错与正反向谱系闭环**：

1. **防跳站与防重复过站**：每个 SN 严格按工单冻结的工艺路线顺序（`sequence_no`）推进，`next_operation_id` 强锁定下一站；跳站、重复过已通过工序或对 `NG_HOLD` / `SCRAPPED` / `COMPLETED` 单件继续过站均硬拦截。
2. **关键件一对一装配防错与替代料联动**：关键子件（如防爆阀、极柱、盖板）启用 `serial_control=True` 时，过站放行前必须完成 `BOUND` 绑定；同一子件 SN 禁止重复装配至多个父件；支持批次子件效期/质检/Hold 门禁，并同步写入原生 `mes_trace_relation` 谱系边。
3. **工艺参数留痕与不良返工回流**：每次过站记录工艺参数（如激光焊功率、气密漏率）与设备/工位/操作员；判 `NG` 自动置 `NG_HOLD` 并冻结对应 `MaterialSerial`；返工回流指定前序站后允许换件解绑（留存历史 `UNBOUND_REPLACED`）并重新按序过站。
4. **全谱系正反向穿透**：输入父件 SN 或任意子件 SN，一次查穿在制状态、过站时间轴、当前/历史更换关键件以及下游装箱 HU 信息。

---

## 2. 数据模型（3 张新表，Alembic `i7s0n3w6k9p2`）

| 表名 | 用途 | 关键约束 |
| --- | --- | --- |
| `mes_wip_serial_unit` | 单件 SN 在制路由头状态（当前/下一工序、返工次数、`wip_status`） | `uk_mes_wip_serial_no(serial_no, deleted)` |
| `mes_wip_serial_pass_log` | 不可变单件过站、工艺参数与不良/返工/报废流水 | `uk_mes_wip_pass_no`、`uk_mes_wip_pass_idem` |
| `mes_wip_keypart_binding` | 关键件一对一/批次装配谱系（绑定与换件解绑留痕） | `uk_mes_wip_kp_no`、`idx_mes_wip_kp_comp_sn_status` |

---

## 3. REST 接口与权限定义（`docs/sql/serial_wip_permissions.sql`）

接口前缀 `/api/v1/mes/serial-wip`，权限挂于 `MesProduction`（ID `1860000000000000451..455`）：
- `mes:serial_wip:view`：单件在制看板、过站记录与全谱系穿透查看
- `mes:serial_wip:register`：工单单件 SN 批量赋码注册投产
- `mes:serial_wip:pass`：单件扫码过站防跳站与工艺参数登记
- `mes:serial_wip:bind`：关键件扫码一对一/批次装配绑定
- `mes:serial_wip:rework`：不良返工回流与换件解绑处置

---

## 4. 验收标准 `ACC-SNWIP-01..04`

| 编号 | 验收场景 | 通过判据 |
| --- | --- | --- |
| `ACC-SNWIP-01` | SN 赋码注册上限与防重 | 超出工单 `planned_quantity` 拦截（`SERIAL_WIP_EXCEEDS_PLANNED_QTY`）；重复 SN 拦截（`SERIAL_WIP_ALREADY_REGISTERED`）；首站自动指向工艺第 1 序 |
| `ACC-SNWIP-02` | 防跳站、防重过站与幂等 | 跳过未过前序报 `SERIAL_WIP_STATION_SKIP_FORBIDDEN`；重复过站报 `SERIAL_WIP_STATION_ALREADY_PASSED`；同 `idempotency_key` 幂等返回 |
| `ACC-SNWIP-03` | 关键件必绑与一对一防重 | 存在 `serial_control=True` 工序子件未绑定时过站拦截（`SERIAL_WIP_KEYPART_MISSING`）；同一子件 SN 二次绑给其他父件拦截（`KEYPART_SERIAL_ALREADY_BOUND`）；同事务写入 `mes_trace_relation` |
| `ACC-SNWIP-04` | NG 冻结、返工换件与谱系穿透 | 判 `NG` 自动置 `NG_HOLD` 阻断后续站；`rework_return` 回流至前序并递增 `rework_count`；`unbind_keypart` 强制原因并留存 `UNBOUND_REPLACED`；全谱系正反查可还原过站、换件历史与下游箱码 |
