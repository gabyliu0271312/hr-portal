# CR-023 本人永久回避开发任务

2026-12-16｜[业务规格、接口与 AC](spec.md) · [交互契约](ui-interaction.md)｜T01–T15 本地隔离验收通过，未发布。复选框表示本地验收结果；范围与证据见[当前进度](#当前进度)。

## 交付顺序

| 阶段 | 交付物 | 进入下一阶段的条件 |
| --- | --- | --- |
| 1：T01 → T02 | 可信双身份、同一套最终否决策略 | 普通、切换、失效、全量、空集及个人用途契约可测 |
| 2：T03 → T04 → T05 → T06 → T07 | 管理成员、操作、结果、任务、统计和文件 | 从名单到直达、操作与聚合不存在回避缺口，个人端不误伤 |
| 3：T08 → T09 → T10 | 校准分配、办理与授权 | 自校准不生成，合法任务不被会话裁剪误删或代办 |
| 4：T11 → T12 | 催办与通知 | 从受理到派发、回执均可复核 |
| 5：T13 → T14 → T15 | 页面状态、身份切换与整体验收 | AC01–11 全部有证据；不得分入口上线 |

上表是建议串行顺序；每卡“依赖”是最少前置。共享文件同一时间只允许一张卡修改，特别是 `projects_router.py`、`member_service.py`、`authorization_service.py`、`test_performance_projects.py`。先核对其他未提交改动，再按函数精确合并；出现并行变化先停下核对。

## 每张卡共同遵守的契约

- 开工：读 [START_HERE](../../START_HERE.md) 指定基线、[权限模型](../../permission-model.md)、本变更三份文档、卡内所列文件和对应测试；UI 另读根 AGENTS、Spec 012 UI 门禁及 HR Portal 规则。核对实际分支和工作区，声明卡号、依赖、AC、允许范围、停止方式。入口清单以当前路由和后台调用为准，不只按页面名检索。
- 文件简写：后端业务文件相对 `hr-portal/backend/app/performance/`，未写后缀的模块补 `.py`；`P` 仅指 `projects_router.py` 中该卡接口族和同源辅助函数。`B(名)` 代表 `hr-portal/backend/tests/test_performance_名.py`；`S` 为 `hr-portal/backend/tests/test_app_identity_switch_control.py`。前端 `F` 为 `hr-portal/frontend/src/`，`V` 为其 `views/performance/`，`C` 为其 `components/performance/`。花括号表示逐个展开。PNG 相对 `specs/002-performance-management/ui-blueprints/`。
- 仅允许修改卡内列出的模块、对应测试与本卡证据；除明确列出的新文件或截图外不新建文件。未列出的业务模块、通用登录/切换、数据库结构、迁移、调度框架、飞书客户端、全局投递开关、生产配置与历史数据禁止修改。发现遗漏入口、必须改共享契约或文件越界，先补充卡范围并确认再继续。
- T01–T12 为后端卡，UI 只按交互契约约束响应，不改页面。T13–T14 只处理客户端已有状态，不改服务端授权。T15 只验证。所有卡无迁移、无 UCP、无新对外协议；T11–T12 只用隔离投递替身。任何权限判断不明都不得按全量放行。
- 测试命令：在 `hr-portal/backend`，每个 `B(名)` 执行 `.venv/Scripts/python.exe -m pytest -q tests/test_performance_名.py --tb=short`，名替换为卡内实际值，可合并多个路径；`S` 执行 `.venv/Scripts/python.exe -m pytest -q tests/test_app_identity_switch_control.py --tb=short`。在 `hr-portal/frontend` 执行前端卡列出的命令，另执行 `node scripts/check-ui-rules.mjs --files <本卡实际改动的Vue文件>` 和 `npm run build`。测试须补本卡断言，不能只跑旧用例。
- 每卡完成条件：下列 G/W/T（给定/操作/预期）与对应 AC 均满足；覆盖成功、拒绝、空态、上下文过期及原功能回归。写入卡补并发、回滚、幂等、审计与重新打开验证；读取卡比对原始响应和源数据。记录 diff、合成样本、命令、实际通过/失败/跳过、真实 API/SQL 或页面证据、阻塞与未覆盖项。未运行不算通过；只有主验收人复核后可勾选。单卡失败停止交付，不用关闭回避或降级数据库处理。

## 第一阶段 · 授权基础

- [x] **CR-023-T01 解析真实操作者和有效员工**｜后端身份｜依赖：无｜R01–03、R08 · AC01–02
  - 读 [PM-T008](../../features/PM-T008-user-identity-switch/spec.md)、[CR-022](../CR-022-feishu-employee-entry.md) 及 `../identity_switch/context.py`、`snapshot_service`、`models`。允许：`auth_context`、B(auth_context)、B(feishu_sso)、S。
  - 输入：可信会话、当前周期、绑定及原操作者 ID。输出：仅服务端可用的 A/B 员工身份或拒绝；不得增加 A 的角色、返回原操作者工号或改变个人登录资格。明确无映射、歧义和失效路径。
  - G 同员工多账号、A→B、B 直登、历史周期和失效会话；W 分别解析；T 真实身份可区分、同人去重、异常不可回退。证据：身份矩阵和敏感字段检查。

- [x] **CR-023-T02 统一最终否决策略**｜授权契约｜依赖：T01｜R01、R03、R06、R08 · AC01、03、05、10
  - 允许：`authorization_service`、`management_scope`、`feature_authorization`、P 的 `_project_data_scope` 与请求缓存；仅此卡可新增 `self_exclusion.py` 作为授权层共享策略；B(management_scope)、B(object_authorization)、B(feature_authorization)。
  - 输入：A/B、用途、原合法范围、真实对象。输出：查询条件、集合与单对象判定同义；保留角色和原全量语义；个人用途须由服务端真实关系证明。列出路由、服务、后台及缓存调用点与后续卡归属，在本卡证据内回填，漏项不得通过。
  - G 全量、有限、空集、跨角色合并和仅含 A/B；W 比较三种判定及缓存重用；T 结果一致、不补权，项目管理员字段不变，未知用途拒绝。证据：真值表及实际查询结果。

## 第二阶段 · 业务入口

2026-12-17｜T03/T04 · AC03 方案 A 增量：`test_performance_projects.py::test_draft_admin_own_audience` 使用合成身份、FastAPI 与内存 SQLite，覆盖限定范围内预览、保存重读、重复参评、普通周期管理权限及切换身份拒绝、启动后回避。相关后端用例 71 通过，`PerformanceProjectSettingsPage.spec.ts` 71 通过。Chromium 隔离挂载真实设置页，模板和组织设置使用替身，名单直连本地接口：搜索 A 加入、保存重开 2 人，移除 A、保存重开 1 人。未做生产验收。

PR #169 复核（T03/T04 · AC03）：全局授权同时校验类型和引用；既有草稿预览与冲突检查使用已保存的限定范围；新建计数使用规范化配置；已启动项目按快照预览，不再校验回传的空脱敏条件；打开或取消启动不把草稿名单回写周期列表。后端定向 71 项、前端项目设置/周期管理/启动 3 套件 163 项、`vue-tsc --noEmit` 及 UI 增量检查通过。Chromium 隔离实测：草稿添加和移除后分别重开为 2、1 人，启动弹窗打开及取消时两个列表均保持 1 人；已启动项目仅显示另一人的快照明细。

- [x] **CR-023-T03 成员查询、详情与候选**｜后端读｜依赖：T02｜R01–03、R05、R07 · AC01–04
  - 允许：P 成员列表/详情/筛选/搜索/动作与评估人员预览、`member_service`、`member_columns_service`、`member_filters_service`、`focus_groups_router`、`focus_group_members_router`、`authorization_service` 的人员组范围、`cycles_router`、`review_relations_router`；B(management_scope)、B(member_filters)、B(focus_group_member_filters)、B(focus_groups)、B(projects)。
  - 输入：具名/未具名项目、周期、人员组、关键词、条件与页码。输出：在查询、去重、候选和分页之前裁剪，关联行、人数和历史筛选同源。只处理绩效对象，不删通用员工目录项。
  - G A/B 在首页、C 在下一页；W A→B 分页、搜工号、按组下钻和直达；T C 前移，无空洞、无 A/B 或关联详情，组内仅 A/B 时为空。证据：请求、响应与数据库对照。

- [x] **CR-023-T04 成员维护与批量写保护**｜后端写｜依赖：T03｜R01、R03、R05、R08 · AC03、11
  - 允许：P 成员变更与评估关系写入口、`member_service`、`focus_group_members_router`、`focus_groups_router`、`review_relations_router`、`review_relations_service`、`project_service` 相关保存逻辑；B(projects)、B(focus_groups)、B(cycles)。
  - 输入：实际新增/移除/替换差异及导入目标。输出：仅写有权变更的对象，保存裁剪后的名单不删除隐藏成员；不按当前会话重建全项目名单。
  - G 组含 A/B/C；W A→B 修改 C、显式删除 A、并发提交旧名单；T C 允许、A/B 受保护，拒绝时成员快照、后续任务及通知无越界变化。证据：保存前后与重开对比。

- [x] **CR-023-T05 团队、关注、历史与结果动作**｜后端结果｜依赖：T02、T03｜R01–03、R05–06 · AC02–05
  - 允许：P 结果视图、结果开通、复议、引用及个人结果，`result_view_scope`、`reference_detail_router`、`result_service`、`shared_result_service`、`reconsideration_service`、`reconsideration_result_service`、`okr_router`；B(reference_detail)、B(reconsideration_lifecycle)、B(shared_results)、B(okr_provider)、B(projects)。
  - 输入：团队/关注人员、管理者或个人、结果 ID 与历史周期。输出：多来源合并后再回避，详情、开通及复议处理独立复核；先鉴权再加载引用和 OKR，保留飞书原可见性。
  - G A 同属关注组与项目且已开通；W 通过管理、历史引用、个人端分别访问并尝试开通/处理复议；T 管理读写拒绝，个人只得原允许结果，可申请但不可自办。证据：角色对照、拒绝时无外部读取和无写入。

- [x] **CR-023-T06 工作台任务与个人动作分流**｜后端任务｜依赖：T02｜R01、R03、R05–06 · AC03、05、10
  - 允许：P 导航、待办、评估人员、模板任务及草稿/提交、`navigation_service`、`review_router`、`self_summary_service`、`review_360_feedback_router`、`review_360_invites_router`、`reviewer_360_task_service`、`reviewer_360_policy_service`、`reviewer_360_import`；B(projects)、B(detail_fields)、B(subject_visibility)。
  - 输入：任务 ID、节点、身份关系。输出：卡片、角标、评估清单、详情与写权限一致，个人动作按合法本人任务明确放行，非校准任务不套用方案 D。
  - G A 同时自评、评价 C 且有受托入口；W 查看待办，保存、删除草稿、提交、发起邀请与自愿评价；T 合法个人及对 C 的任务保留，管理本人任务拒绝且不变更状态。证据：任务矩阵与重开结果。

- [x] **CR-023-T07 统计、矩阵、下钻与导出一致**｜后端聚合｜依赖：T03、T05、T06｜R02、R05、R07 · AC04、10–11
  - 读 [CR-016](../CR-016-cycle-member-filters.md)、[CR-021](../CR-021-member-workbook-export.md)。允许：P 总览/统计/对比/矩阵/分析/分布提示/导出，`comparison_service`、`cycle_aggregate_dimensions`、`member_export_data`、`member_export_workbook`；B(comparison_runtime)、B(member_filters)、B(projects)。
  - 输入：可见集合与原字段、历史、导出权限。输出：先裁剪再聚合，完成率、360°率、等级、均值、提示、下钻、CSV 及三类工作簿同源，不改正式业务计算。
  - G AC04 样本；W 切换身份、只改隐藏分数、导出并解析全部表；T 1/3 与 1/2 正确，隐藏分数不影响可见摘要，空分母、无导出权限不泄漏。证据：SQL/响应/文件逐项核对。

## 第三阶段 · 校准与代理

- [x] **CR-023-T08 校准规则分配与阶段跳过**｜后端流程｜依赖：T02、T04｜R04、R09 · AC06、11
  - 读 [CR-013](../CR-013-edit-policy-alignment.md)、[CR-019](../CR-019-asynchronous-project-start/spec.md)。允许：`calibration_service`、`project_service`、`member_service`、`cycle_stage_service`、P 校准预览与启动；B(projects)、B(project_start_async)、B(calibration_workspace)。
  - 输入：原阶段规则和快照。输出：在 `match_calibration_rule` 等匹配源按处理人和目标剔除自配对，`resolve_calibration`、增量增删、冻结来源、任务和流转一致；查看者回避只影响预览输出。无人工状态、无迁移。
  - G 单人自校准、A/C 同校准、重复来源、多阶段和无效配置；W 不同操作者预览、启动、重试及增删成员；T 相同正式分配，只有自配对导致的无任务自然跳过，保留前值，后续正常，缺配置仍拒绝。证据：逐阶段来源/任务/结果/事件及回滚比对。

- [x] **CR-023-T09 校准工作区与完成确认**｜后端读写｜依赖：T07、T08｜R03–05、R07 · AC06–07、10
  - 读 [CR-014](../CR-014-calibration-task-workspace.md)。允许：`calibration_workspace_service`、`calibration_completion_service`、P 校准查询、调整、分析与完成；B(calibration_workspace)、B(projects)。
  - 输入：原始及授权任务、阶段、范围键。输出：预加载和直接查询同样回避；缺失结果、分析、预览、锁内确认只涉及合法任务，不代写隐藏任务或整组完成标记。
  - G C 可校准 A/D；W A→C 预览、调整并完成，再由 C 直接登录，另测预览后撤权；T A 的任务仍在、D 可处理，旧确认不能越权。证据：按任务锁前后、重复和并发请求、真实处理人再打开。

- [x] **CR-023-T10 授权、转交与记录**｜后端代理｜依赖：T06、T09｜R01、R03、R05、R08 · AC03、08
  - 允许：P 授权/转交/候选/批次/撤销、`task_authorization_service`、`authorization_service` 的授权与审计读取、`feature_authorization`；B(projects)、B(feature_authorization)、B(object_authorization)、B(calibration_workspace)。
  - 输入：任务、实际接收人、原授权链及批次。输出：发起、承接、再授权、撤销与记录投影均验证被评估人；保留既有禁止接收自评估逻辑，审计原文不改。
  - G 混合批次包含 A/B/D；W A→B 搜索、按记录 ID 查询、撤销、重放并尝试只读或二次授权；T 只展示 D，不能整批撤回隐藏任务或从历史回执恢复姓名。证据：批次前后明细、审计和通知次数。

## 第四阶段 · 异步与通知

- [x] **CR-023-T11 同步与异步催办**｜后端执行｜依赖：T05、T09、T10｜R03、R05、R07–08 · AC09–10
  - 允许：P 催办预览、单条、批量、作业查询、`member_reminders`、`batch_reminders`；B(member_reminders)、B(projects)、S。
  - 输入：受理会话、选择条件和任务。输出：以被评估人为键过滤后分组，冻结与现权取交集，派发重验双身份，回执/轮询同样隔离。禁止只按接收人过滤。
  - G C 评价 A/B/D；W A→B 全选并分别模拟撤权、会话过期、重试；T 合法时只催 D，失效不发、不重复、其他会话不得读回执。证据：队列、派发替身、去重与状态 API。

- [x] **CR-023-T12 管理消息逐收件人重算**｜通知适配｜依赖：T07、T10、T11｜R03、R05–07 · AC05、09–10
  - 读 [通知规则](../CR-005-todo-notification-rule/spec.md)。允许：`notification_schedule`、`lifecycle_notifications`、`notification_people`、`notification_delegation`、`notification_results`、`comparison_notification_service`；B(feishu_notifications)、B(comparison_notifications)、B(notification_settings)。
  - 输入：定时/人工事件与业务收件人。输出：日报生成和发送刷新、授权、对比及进度卡片均重新裁剪；个人待办及结果开通保持原规则。无真实外发。
  - G 同一项目两个收件人、混合角色；W 构建正文、派发前刷新并模拟失败；T 正文及链接独立、无隐藏对象差额，个人提醒正常，全局模式与去重不变。证据：脱敏卡片载荷和投递替身调用。

## 第五阶段 · 页面与验收

- [x] **CR-023-T13 管理页面与上下文切换**｜前端｜依赖：T07、T10–T12｜R03、R05、R07–08 · AC03–04、08–10
  - 允许：`F/api/performance.ts`、`F/stores/identitySwitch.ts`、`V/{ProjectManagement,ProjectManagementReminder,ProjectAuthorizationRecords,ProjectCalibrationAuthorization,FocusPeopleManagement}.vue`、`C/{ProjectMemberListPanel,MatrixPeopleDialog}.vue` 及本卡列出测试。按交互契约管理页面逐项验证，仅修必要状态，不在前端推导 A/B 或二次过滤。
  - G 已打开详情、选中人员、导出或轮询中；W 切换、退出、改角色、返回并让旧请求迟到；T 无旧人数、选中项或敏感闪现，空态、拒绝及原确认正常。证据：`CR-023-T13-management-scope.png` 和实际响应。
  - `npm run test -- src/stores/identitySwitch.spec.ts src/views/performance/ProjectManagement.spec.ts src/views/performance/ProjectManagementNavigation.spec.ts src/views/performance/FocusPeopleManagement.spec.ts`

- [x] **CR-023-T14 工作台、校准与个人端回归**｜前端｜依赖：T09、T12、T13｜R03–06、R08 · AC02、05–07、10
  - 允许：`V/{Workbench,Review,SelfSummaryTask,PerformanceReferenceDetail}.vue`、`C/{PerformanceResultScopeView,PerformanceReviewContent}.vue`、`C/calibration/{CalibrationAllPeople,CalibrationScopeContent,CalibrationTaskHome,CalibrationTaskCompletion}.vue` 及本卡测试。按交互契约复用原布局和组件，不新增跳过按钮。
  - G 同用户有个人、管理和校准任务；W 切换视角、打开历史侧栏、调整并刷新；T 合法本人任务保留，失权无缓存，个人完成不替代全局状态。证据：`CR-023-T14-review-scope.png` 与真实接口、重开结果。
  - `npm run test -- src/views/performance/Workbench.spec.ts src/views/performance/Review.spec.ts src/views/performance/PerformanceReferenceDetail.spec.ts src/components/performance/calibration/CalibrationTaskHome.spec.ts src/components/performance/calibration/CalibrationScopeContent.spec.ts src/components/performance/calibration/CalibrationTaskCompletion.spec.ts`

- [x] **CR-023-T15 跨入口验收与发布门禁**｜集成验收｜依赖：T01–T14｜R01–09 · AC01–11
  - 只允许在已有 B(management_scope)、B(projects)、B(calibration_workspace)、B(member_reminders)、S 补集成断言，以及回填本卡和 `../../roadmap.md`；不改业务实现。缺陷退回原卡。
  - G 隔离 PostgreSQL 中新建多角色、多项目、双周期合成样本；W 逐条运行 AC01–11，按 T02 清单检查所有路由、调用方、缓存及后台消费者；T 页面 → 实际 JWT/API → 数据库/任务 → 重新打开一致，权限仅减不增，未授权写零副作用。另留 `CR-023-T15-switched-history.png`，不可复用前两卡截图。
  - 后端：`.venv/Scripts/python.exe -m pytest -q tests/test_performance_*.py tests/test_app_identity_switch_control.py --tb=short`（Git Bash）。前端：`npm run test -- src/views/performance src/components/performance src/stores/identitySwitch.spec.ts`、`npm run build`。记录基线失败与新增失败，不以聚焦测试替代真实验收。
  - 证据按 AC 记录允许/拒绝、SQL/API、PC、通知替身、未运行与阻塞；迁移不适用，部署与生产验收独立标注。仅本地通过不代表发布完成。

### T10 / T13 补充回归（2026-12-18，CR-007-F07，AC08）

- [ ] 用户确认：校准授权、评估授权与转交仅跳过接收人本人任务。范围：`C/PerformanceTaskDelegationDialog.vue`、`C/PerformanceReminderPanel.spec.ts`、`V/ProjectManagement.spec.ts`。沿用服务端逐任务候选与拒绝；验证混合批次、仅本人、其他任务无资格、指定人员与实际请求一致。
  - 本地：修改前 3 个用例复现，修改后上述两个 Vitest 文件 168 通过；`test_performance_projects.py -k 'delegation or task_authorization'` 67 通过。Vite 生产构建（write:false）通过。
  - 真实 Chromium + 合成数据、模拟 API：三种操作输入 mark 选中任务 11 的被评估人，只提交 12、13；指定人员 E1/E2 后切换接收人为 E1，人数由 2 变 1，只提交 E2 的任务 12，`selected_employee_nos=["E2"]`。未做登录态联调、真实 SQL 回读、部署或生产验收。

### T03 / T13 补充回归（2026-12-18，AC01、03、10）

- [ ] 修正业务角色误过滤与无关配置保存：后台人员组关注人、上级条件使用周期管理角色目录；前台人员组筛选只取当前组可见成员的直属上级及添加人；项目管理员筛选复用项目已显示身份。人员组保护不可见规则、成员；项目保护含隐藏目标的校准配置，允许其他配置独立保存。沿用原交互，不增加身份豁免。范围：人员组两路由、项目更新、对应前端 API、筛选及规则组件和现有回归用例。
  - 后端：隔离运行 `test_performance_focus_group*.py` 和 `test_performance_projects.py`，`-k 'focus_group or project_flow or project_settings or draft_admin_own_audience or delegation or task_authorization or project_calibration_rule'`，121 通过（含上轮授权用例），1 项真实数据库回滚验收未启用，1 项 multipart 依赖弃用提示。人员组用 FastAPI 测试客户端和替身会话验证改名、独立条件合并、隐藏成员保留及伪造写入 403；组内候选验证权限、越组排除和不同主体同编号。项目路由及服务用内存 SQLite 保存结果开通设置并重新查询，校准目标原值完整、重开仍回避，删除、覆盖和注入受保护配置均 403。
  - 前端：`PerformanceProjectSettings`、`FocusPeopleGroupCreate`、`PerformanceAudienceRuleEditor`、`FocusGroupMemberAddDialog`、`FrontFocusGroupManagementDialog`、`PerformanceProjectSettingsPage`、`performanceManagementContext` 七个 Vitest 文件 168 通过；Vite 生产构建 `write:false` 通过（564 项，依赖注解警告）。
  - 本地真实 Chromium + 合成数据、模拟接口：关注人、直属上级、上级可搜索同一身份并保存，员工条件无该候选；重开无可编辑规则的组、改名确认只回传可见成员且 scope 为 null；周期搜索返回空时仍能选已展示管理员筛选；前台组内上级、添加人选择后确认，核对角色、项目、组和成员筛选请求。未做真实登录态联调、PostgreSQL 回读、部署或生产验收。

  - 主线 `92aa65fc` 独立提取复测：保留主线后台身份限制，新增角色目录仅对直接登录且无具名管理角色的周期管理员返回。前端上述九套 347 通过，生产构建 `write:false` 通过，真实 Chromium 合成接口确认三种操作只提交任务 12、13。后端上述范围 120 通过、1 跳过，`test_focus_group_switched_editor_preserves_hidden_members` 和 `test_detail_followees_respect_selected_management_scope` 两项旧用例在未改动主线上也失败：后台身份门禁已拒绝切换或具名角色，不放宽该门禁。

## 当前进度

截至 2026-12-16，15/15 在原开发工作区完成本地隔离验收，未部署、未验收生产。下列接入点、T15 和 PC 证据来自原开发工作区，包含并行开发的其他改动，不代表仅提取 CR-023 后的分支结果。不同层次测试有重合，不合并计数。

### 独立提交分支复核（基于主线 425f9016）

- 仅提取 CR-023，保留主线人员组权限、关联项目候选限制和审计主体。未纳入原工作区的系统角色编辑及无关回归修复。
- 前端：Vitest 定向复测 T13、T14 全部测试文件及催办面板、授权记录 API、布局与切换对话框，14 个文件 547 项通过。`vue-tsc --noEmit` 与 Vite 构建分别通过。`check-ui-rules.mjs --ui-diff HEAD` 在提交前检查 7 个变更源文件，新增违规 0；六个 Vue 文件全文件扫描有 10 处主线既有违规。

- 后端：同 T15 专库命令首跑 3840 通过、12 失败、3 警告。仅调整周期创建回读和催办身份测试，确认冲突或不完整身份在投递前被拒绝，合法切换仍可催办其他员工。复测原失败的四个文件（`comparison_config`、`member_reminders`、`snapshot_service`、`user_authorization`）307 通过、7 失败、1 警告。剩余 7 项均在未修改的主线单独复现：周期锁定查询模拟缺 `all` 1 项、锁定快照后插入人员 1 项、系统角色编辑契约 3 项、SQLite 委托夹具缺通知表 2 项。未改无关策略或迁移，未再次全量合跑，未在独立分支重做 PC 验收。

### 接入点与本地证据

- T01–T02（AC01–03、05、10）：`auth_context.resolve_performance_viewers` 解析真实与有效身份，`self_exclusion` 统一工号、任务和单对象判断。项目原始角色与最终对象范围分离，按上下文、项目、周期及功能隔离请求缓存。B(auth_context)、B(management_scope) 的内存 SQLite 覆盖普通身份、A→B、退出、停用操作者、无映射、全量/有限/仅本人范围。
- T03–T04（AC01–04、11）：项目成员、周期、人员组、评估关系与配置预览/保存接入。B(projects) 的 `test_project_settings_preserve_hidden_targets_on_save` 验证回显不含本人、原样保存不删除隐藏工号、显式越界不调用保存；`test_project_settings_hide_targets_not_calibrators` 验证校准人和目标分开过滤。
- T05–T07（AC02–05、10–11）：团队与关注结果、历史来源和详情、开通、工作台、360°、统计矩阵与导出共用对象范围。B(reference_detail) 验证历史来源与直达都在结果加载前拒绝 A/B；B(projects) 的 `test_self_exclusion_statistics_ignore_hidden_grades` 验证普通 1/3、切换 1/2、改变隐藏评分后可见分布不变、仅剩回避对象时为零。实际文件对照见下方 AC04、10。
- T08–T09（AC06–07、10–11）：`calibration_service` 在规则匹配时剔除自配对，冻结来源保留内部跳过依据；预览、办理和完成按会话裁剪。B(calibration_workspace) 验证自配对、多人、增量、来源隐藏、切换不能代办隐藏任务；B(shared_results)、B(project_start_async) 验证完成与启动。强制分布、并发与实际时序见下方 AC06、07。
- T10（AC03、08）：授权、转交、再授权、撤销、批次投影按任务目标复核，接收资格仍按原规则。B(user_authorization) 通过 FastAPI 测试客户端和 SQLite 验证实际授权、未参评接收人、角色变更、撤权、切换记录读取；认证依赖为测试替身，不是实际 JWT。
- T11–T12（AC05、09–10）：成员催办、批量任务、回执、通知生成与消费按对象和业务收件人复验。B(member_reminders) 的 `test_batch_status_only_owner_and_no_task_ids` 以 SQLite 查询验证双身份、当前与冻结范围交集、快照变动和非所有者拒绝。飞书投递仅使用替身，未真实外发。
- T13–T14（AC02–10）：管理页面选择、详情、授权、催办链接与迟到响应按上下文失效，工作台与个人任务保留原入口。按两卡命令合并并设 `--testTimeout=20000`：10 个测试文件 453/453 通过；6 个 Vue 文件 UI 规则检查 0 违规，`npm run build` 成功。交互约束 v1，无新页面或流程。

### T02 调用点复核

- 原范围 / A / A→B：全项目 ABCD → BCD / CD；HRBP ABC → BC / C；仅 AB → B / 空；原空始终空。只有经任务类型、处理人和被评估人三项复核的个人用途可保留有效员工本人；C 作为处理人不等于 C 作为目标。
- T03–04：项目与周期响应、人员组及评估关系经 `projects_router`、`cycles_router`、`focus_groups_router`、`focus_group_members_router`、`review_relations_service`；读缓存键含身份、周期，项目范围另含项目与功能。T05–07：`result_view_scope`、`reference_detail_router`、`authorization_service`、`navigation_service`、360 路由与工作台任务；管理聚合、下钻和工作簿复用同一范围。T08–10：规则冻结、校准工作区与完成、任务委托与撤回分开验证对象和接收人。T11–12：`member_reminders`、`batch_reminders`、`lifecycle_notifications`、`notification_schedule` 及人员、授权、结果、对比通知。T13–14：身份版本、旧响应丢弃、页面状态清理和回执刷新。无新增调度链或旧数据分支。

### T15 隔离验收证据（2026-12-16）

- 数据库：本机独立 PostgreSQL 16.14，按历史版本补齐空库缺少的菜单、动态实体列及元数据、周期和人员组基础表、停用创建人，实际 `alembic upgrade head` 到唯一 `0341_perf_okr_sessions`。没有修改迁移、stamp 或降级；不等于裸空库能直接升级。CR-023 本身无迁移。以该库复制的专库运行 `RUN_PERFORMANCE_DB_TEST=1 .venv/Scripts/python.exe -X utf8 -m pytest -q --postgres-acceptance tests/test_performance_*.py tests/test_app_identity_switch_control.py --tb=short -rs`：3811 通过、0 失败、0 跳过，342.19s，2 条弃用警告（multipart、SQLite datetime）。含专库保护的校准启动、私有草稿版本冲突、保存重开与审计。7 项原失败修复了模拟会话/查询与 PM-001-T12 系统角色受限编辑，未开放锁定字段。
- PC：另建 ORM 初始化的 PostgreSQL 库，加载动态花名册，在回环地址使用实际 FastAPI 路由、JWT、Vue 构建包和全新 Chrome 会话；只用合成数据，关闭启动调度和对外网络。与上述正式迁移验证分开。A/B 为项目管理员，C 为评估人和校准人，D 为其他成员，E 为可接收授权的未参评员工。2026 进行中，2025 同时含历史可管理项目与归档项目。

| 验收项 | 操作及实际结果 |
| --- | --- |
| AC01、02 | A 直登见 B/C/D，B 直登见 A/C/D，A→B 只见 C/D。两周期再切 HRBP（原范围不含 D），A 见 B/C、B 见 A/C、A→B 仅见 C；缺组织编码时拒绝 403，不回退全量。项目管理员历史及归档同样回避。归档 `members/{employee_no}/detail` 对 A、B、C 分别 404、404、200。B(reference_detail) 核对敏感查询前拒绝；B(object_authorization)、B(projects)、B(reconsideration_results) 核对未发布拒绝、已发布结果按冻结版本和字段读取。 |
| AC03、11 | A→B 搜甲乙各为 0；`page_size=1` 三页为 D、C、空。本人详情/操作 404，合法 C/D 均 200。删除 A/B 均 403，重放其授权均 404；成员、成员快照、任务、项目、授权、审计、调度任务七表逐行有序摘要前后一致。三个原项目快照各保留 A/B/C/D。另用专库和 JWT 在 A→B 会话并发 PATCH 人员组：将可见 C 换为 D 返回 200，同时提交旧名单 A/B/C 返回 403；API 重开为 D，新数据库会话查得 A/B/D。 |
| AC04、10 | A/C 完成时，工作总结、终评进度及矩阵 A 为 1/3、A→B 为 1/2；统计中 5 星人数均 1，5 星下钻仅 C。仅 A/B 项目在 A→B 下列表、矩阵、统计均为 0。两周期三种导出 `members/assessment/changes` 实际解析 1/4/2 个表，变更样本无变更行，无权 C 三种均 403。仅变动隐藏 A/B 评分，三类文件全部单元格及批注与概览、矩阵、统计全量响应逐项相等，随后还原合成分值。 |
| AC05 | A→B 的 A/B 总结 GET 分别 404/200。Chrome 从待办进入 B 的工作总结，编辑触发 PATCH `answers/version` 200，重读文本一致，数据库版本为 2。S 验证提交和操作者审计；B(projects) 覆盖自评、邀请、开通与复议流程。 |
| AC06、07 | 正式规则 C 校准 A/C/D，分配只有 A/D；B(calibration_workspace) 覆盖全空自配对、下一阶段仍有他人、多来源合并、增量、缺配置。A→C 只可开 D，A 的任务返回 404；C 直登可开两条。两次并发确认同一版本均 200，仅一条完成审计，库中仅 D 已完成；跨范围及旧版本 409。C 直登重开 1/2 后可完成 A。另一组强制 5 星人数 ≤0，切换与直登提示人数 1/2，均拒绝确认 409，两任务完成时间均空。 |
| AC08 | C 将 A/B/D 同批授权给 E，重复 D 请求复用原记录。A→B 记录仅显示 D，不可整批撤销；按 A/B/D 筛选分别 0/0/1，整批 DELETE 404，三条授权仍 ACTIVE，授权审计仅三条。B(user_authorization)、B(projects)、B(calibration_workspace) 覆盖转交、只读、撤权和再授权。 |
| AC09 | B(member_reminders) 的 `test_batch_dispatch_applies_both_exclusions_before_grouping`、`test_batch_dispatch_records_revocation_as_skipped_before_transport`、`test_batch_owner_revalidates_switched_target` 覆盖派发前过滤、撤权、会话失效；B(notification_settings) 的 `test_daily_recipient_excludes_reviewee_before_aggregation_and_refresh` 核对收件人重算。S 验证 500 条计划、替身 2 次、原接收者零投递及幂等。未真实外发。 |
| T13–T15 | [管理名单](../../ui-blueprints/CR-023-T13-management-scope.png)、[乙的个人总结保存](../../ui-blueprints/CR-023-T14-review-scope.png)、[切换后历史周期](../../ui-blueprints/CR-023-T15-switched-history.png) 为三张独立实拍。空范围显示“0个结果 / 暂无成员”；退出重开恢复 3 人，无遗留选中项。 |

- 前端：T15 命令加 `--testTimeout=20000 --silent --maxWorkers=3 --minWorkers=1 --no-color --reporter=dot`，196 文件 2914 项通过，0 失败，无未处理异常。先前 22 项涉及的测试已按实际契约修正，周期管理递归异常在两次扩大回归未复现。合跑期间补强过期跳转与新会话竞争保护，单独复测受影响的 34 项，最终构建 `npm run build -- --outDir <隔离目录>` 成功，使用该产物完成以下撤销检查。`git diff --check` 按 CRLF 口径通过。临时服务与数据库均已停止。
- AC10 追加复测：实际切换会话在其他请求中撤销后，原实现虽拒绝旧凭证，却会以原身份重载同一统计页。`identitySwitch.ts` 在失效时保持旧页面卸载，按身份版本退出至工作台。最终构建下 Chrome 按请求实例区分撤销前的筛选响应与撤销后请求：DELETE 204，统计 GET 410，未以 A 重发，显示撤销提示且无旧统计。切换存储、布局、对话框 3 文件 34 项通过，覆盖延迟返回、失效及随后新切换。

### 修复前基线（不计入最终结果）

- 后端定向：身份、启动、授权与历史详情 123 通过；含回执、双身份、配置与工作台的聚焦回归 129 通过；团队/关注/催办和授权持久化回归 316 通过，均有 1 条警告。AC04 四人统计另行复测通过。
- 后端扩大回归：T15 命令加 `-k 'not test_postgres_identity_switch_closed_loop' --tb=line --disable-warnings`，3745 通过、7 失败、44 跳过、1 未选、2 警告。失败为周期对比配置 2 项（模拟结果缺 `all`）、在离职状态同步 2 项（模拟会话缺 `scalar`）、系统角色编辑 3 项（期望 200、实际 400）。不通过修改系统角色策略消除失败。此轮启动后调整了团队/关注空集判断并补充 AC04，用 `.venv/Scripts/python.exe -m pytest -q tests/test_performance_{projects,snapshot_service,member_reminders,management_scope,reference_detail,other_permission_settings,comparison_runtime}.py --tb=line --disable-warnings` 复测，1793 通过、6 跳过、1 警告。
- 前端按 T15 命令加 `--testTimeout=20000 --silent`：2891 通过、22 失败（13 个测试文件），另有周期管理选择器递归更新异常。失败用例依赖检查未发现直接或静态导入链引用此次修改的六个组件；没有实施前完整基线，不能据此宣称全量通过。
- 初次因 Docker 引擎不可用而无法连接 PostgreSQL，后改用仅监听回环地址的专用 PostgreSQL 完成上述验收。无存量数据处理、未部署、未验收生产。禁止按入口部分发布。
