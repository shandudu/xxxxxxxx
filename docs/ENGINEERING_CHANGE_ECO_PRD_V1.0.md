# ECO 工程变更审批、生效与在制影响 PRD V1.0

日期：2026-09-30。F 盘 FastAPI/MySQL + Vue；承接 GitHub 对标路线图批次 3。

## 1. 目标与首期边界

按产品启用 ECO 管控 → 从当前默认 ACTIVE BOM 与 STANDARD 工艺复制两个 DRAFT 新版本 → 在原有 BOM/工艺编辑页修改 → 提交完整工程差异与快照 → 不同人员审批 → 到期显式生效 → 在制影响登记与旧版保留确认。

一张 ECO 对应同产品的一组 BOM + STANDARD 工艺及可选工序物料计划，不原地覆盖旧版，不自动替换在制工单、MRP 建议、APS 结果或库存。未来日期只是最早可生效时间，须点击生效；实际生效时间不回溯。首期不做自动定时发布、多级会签、文件/PDM、跨产品变更、REWORK 工艺变更、自动重建工单或财务重算。

## 2. 产品管控与不可绕过的门禁

- 产品 ECO 开关默认关闭，旧数据沿用原流程。启用需要独立 `mes:eco:policy` 权限；有未取消 ECO 或已生效历史时不能关闭，避免绕过审批。
- 开关启用后，普通 BOM/工艺的激活、默认切换、停用被阻止，须走 ECO。ECO 关联目标即使开关关闭，也不能通过普通发布接口发布。
- 普通编辑仍只允许 DRAFT。ECO 目标只在 ECO DRAFT 状态可改；提交、批准后冻结目标 BOM、工艺及工序物料分配，防止“审批后换内容”。目标不得改产品归属。复制独立版本不等于获准发布。
- 所有编辑/发布入口共享产品锁并当前读主记录；不能先读 DRAFT 再在冻结后继续写。默认版本切换同样串行化。

## 3. 单据与审批

- 创建：提供当前默认源 BOM/工艺 ID、新编码与版本、原因、最早生效时间、幂等键；源须同产品 ACTIVE/default，工艺为 STANDARD。原子复制两个目标及建 ECO，失败无半份新版本。
- DRAFT → SUBMITTED：验证目标 BOM/工艺及可选分配计划，记录源/目标完整工程快照、逐字段差异、哈希与提交人。源有 ACTIVE 分配计划时，目标必须已有完整 DRAFT 计划；不可偷偷丢弃工序物料分配。不自动复制旧行 ID 的计划。
- SUBMITTED → APPROVED：审批人不得等于提交人，须具有 `mes:eco:approve`；校验未漂移，记录意见、操作者、时间。超级管理员也不绕过自审批限制。
- SUBMITTED → DRAFT（驳回）：原因必填，解除目标编辑冻结；上次提交快照及审批事实保留在追加式动作审计中。允许修订后重新提交，版本递增。
- DRAFT/SUBMITTED/APPROVED → CANCELLED：原因必填，目标标记 INACTIVE，保留全部版本和历史，不删除或复用编码；已 APPLIED 不可撤销。
- 所有状态动作带 expected_version、幂等键；审计键全局唯一。同键原参数重试不重复动作，换参数返回 409；缺少真实操作者身份拒绝。

## 4. 生效、在制与计划影响

- APPROVED → APPLIED 仅到最早日期后允许；重新锁产品、源/目标/计划并比较提交快照，验证当前源仍是唯一默认。旧源保持 ACTIVE、内容及工时不变，只撤默认；两个目标一起 ACTIVE/default，已有目标计划一起 ACTIVE。
- 目标生效起点设实际应用时间，不用过去的预约时间回写历史。BOM、工艺、计划、ECO、动作审计和影响清单同一事务提交，任何一步失败全部回滚。
- 生效时当前读捕获引用旧源 BOM 或旧源工艺的 DRAFT/RELEASED/IN_PROGRESS 工单，及未释放的旧 BOM 生产建议。单次最多 1000 条影响，超限拒绝并提示需专门分批方案，不截断后声称完整。
- 在制工单只提供 KEEP_OLD 确认（有权限、理由、幂等键），不重建或覆盖原 BOM/工艺/需求/分配/工时快照。已有 RELEASED/IN_PROGRESS 不自动停线；旧 DRAFT 工单放行前须确认该 ECO 影响，且不能改用新版本混搭。
- 旧 MRP 建议提供 REPLAN_ACK 确认，表示已知需重新计划，不等于已重算或获准沿旧 BOM 释放。中央工单创建门禁拒绝受控产品的非当前默认 BOM/标准工艺，因此旧建议必须另行取消/重算；本期不自动生成新建议。
- 工单创建统一校验两个版本 ACTIVE、同产品、有效期（planned_start_at 或当前时间），并与生效共享产品锁；手工、MRP、返工、补货创建不能漏过。非 STANDARD 工艺不由本 ECO 发布，但新工单仍遵守 BOM 与日期门禁。
- 生效影响查询使用 NOWAIT 当前锁定读；忙碌工单/建议返回可重试 409，不等待形成与生产领料的反向锁死锁。审批快照与实时影响预览分别展示，预览不冒充生效事实。

## 5. 页面、接口与权限

入口：生产执行 → ECO 工程变更标签页。产品管控、源版本选择、新版复制单、分页列表、单据快照/差异、提交/驳回/批准/取消/生效、分页在制影响与确认。新版本内容在现有 BOM/工艺/工序物料计划页编辑；页面显示目标 ID，提供明确操作提示。

新权限 `mes:eco:view/create/submit/approve/apply/policy/impact`，不复用生产执行权限授予工程审批。首期沿用菜单角色 RBAC，不宣称已实现部门/产品行级隔离。超级管理员可进入，普通角色需显式授权；提供权限菜单 SQL，不自动给全员审批权。

API 根 `/api/v1/mes/eco`：

- GET/PUT `/policies/{material_id}`，PUT `{required}`。
- GET `/changes?page&size&status&material_id`；POST `/changes` 创建。
- GET `/changes/{id}`：头、最新提交快照、差异、最近 100 条动作。
- POST `/changes/{id}/{submit|approve|reject|cancel|apply}`：`{expected_version,idempotency_key,reason}`。
- GET `/changes/{id}/impacts?page&size`：生效事实，含未确认总数；GET `/changes/{id}/impact-preview?page&size`：实时在制/建议预览。
- POST `/changes/{id}/impacts/{impact_id}/confirm`：`{decision,reason,idempotency_key}`。

分页默认 20，最大 100；状态/决策使用固定枚举。新提示沿用 `ui_tips`、错误沿用 `api_errors` 的中英文可配置回退。不自动覆盖用户字典配置。网络结果不确定时保留原请求键，禁止更换参数后盲重试。

## 6. 模型与迁移

新增 `mes_engineering_policy`、`mes_engineering_change`、`mes_engineering_action`、`mes_engineering_impact`；归 production 插件，配置单独 eco API 前缀，避免重复注册或依赖环。变更包含源/目标外键、状态、版本、预约/实际生效时间、操作者、原因、审批快照及哈希；动作带幂等键/指纹和不可变 payload；影响用 entity_type/entity_id 与不可变来源快照保留工单/建议事实。

迁移接在 `v2p5a7l9t1m3` 后，真实冷 DDL 与已有 ORM 表结构兼容检查；不改旧业务记录，非空新表不允许降级删除。与已有新版本配套表一起提交代码，不生成 PostgreSQL 特有逻辑。

## 7. 验收与边界

验证正常链路、审批分离、冻结所有编辑入口、缺少分配计划拦截、有效期/当前版本创建门禁、旧工单及工时未改、旧计划不混搭、驳回再提交、幂等重试、双人编辑/提交竞争、双 ECO 默认竞争、生效/建工单竞争、故障回滚、真实 ASGI+MySQL 序列化和权限拒绝。

使用独立随机 MySQL schema，finally 只清理本次测试 schema；不删除用户文件或批量目录。现有业务 MySQL 只升级结构，数据夹具不留在真实库。前端两份 F 盘源码同步比较，再类型检查与构建；保留旧箱/托交付回归。现场审批职责、浏览器弱网、真实 JWT/Redis、远端 CI 和 full 全域验收另列，不以 focused 代替。

## 8. 使用与本地执行记录（2026-10-01）

入口为「生产执行 → ECO 工程变更」。先准备同产品的唯一默认 ACTIVE BOM 和 STANDARD 工艺，再启用产品 ECO 管控；不能先启用开关、再尝试用普通激活接口初始化版本。源存在 ACTIVE 工序物料计划时，复制新版后在现有计划页面创建对应目标 BOM/工艺的完整 DRAFT 分配计划，再提交。

普通角色由管理员手工运行 `docs/sql/engineering_change_permissions.sql` 初始化七个权限按钮，再分别授予角色；本轮未在业务库执行该 SQL、未自动分配角色。保留生产页面及物料/BOM/工艺查看权限，新版编辑还需对应原编辑权限。提交人与批准人必须是不同真实账号，不能用同一管理员账号自审批。权限 SQL 对父菜单、同名/权限冲突和旧设置做前检，不覆盖已有设置；失败需在同一连接回滚，不使用 `mysql --force`。

本地验证证据：

- 376 项选定测试通过，覆盖新增 ECO 的 102 项 schema/插件/RBAC 测试及 56 项集中守卫测试，并保留旧包装、销售、BOM、工艺、工序物料计划回归。存在既有 Pydantic `json_encoders` 弃用警告，不宣称零警告。
- `scripts/validate_engineering_change_mysql.py` 在独立随机 schema 真实冷建四张新表并二次校验，通过提前生效拒绝、源旧效期复制、复制第二步失败回滚、过期 ORM 编辑/建单竞争、冻结、自审批拒绝、驳回再提交审计、NOWAIT 忙工单、写入后故障回滚和两个 ECO 生效竞争；只一套新默认，旧工单工程/需求/分配/工时快照未改。
- 同脚本通过三条旧工单/MRP 影响确认、旧 MRP 禁止混搭、当前新版工单创建和真实 ASGI + MySQL 序列化、403 拒绝及非法分页 422。身份验证被测试身份替换，不代表真实 JWT/Redis 验收。
- `scripts/validate_engineering_permissions_mysql.py` 在自增与显式 ID 两类临时表执行权限 SQL，首次插入七条、重复零条、重复父菜单拒绝；测试了数据库与连接排序规则不同的场景。只清理本次生成的精确测试 schema，未改业务角色或菜单。
- focused 八项检查纳入新 ECO 与权限 SQL 验证，并保留箱托并发交付、HTTP/MySQL 分页、ORM 分页和包装回滚。所有业务夹具回滚或精确清理；不是 full 全域验收。
- 本地 MySQL 结构升级至唯一 Alembic head `w3e6c8o0a2p4`，不写旧业务数据。前端最终类型检查和生产构建通过，两份 F 盘源比较 `files=1264 mismatches=0`。

本轮修复了 MySQL Boolean 反射兼容、复制继承旧截止日期、禁用 autoflush 时激活/默认状态被当前读覆盖、工艺编码点号规则不一致及权限 SQL 排序规则冲突。GitHub Actions 已增加本批检查但未推送/运行；本轮未提交 Git、未删除用户文件。

未验收的边界：真实 JWT/Redis 登录、浏览器弱网及现场审批交互、1000 条影响上限的真实大数据量场景、远端 CI 和 full 全项目验收。普通角色未授权时按钮仍可见，但独立后端权限拒绝读写；前端按钮隐藏属于后续体验优化。MRP 重算仍须显式走原流程，本期影响确认不自动重算。
