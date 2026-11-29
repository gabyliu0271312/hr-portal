# CR-019 真实异步项目启动

状态：代码实现与本地定向验收完成；真实 PostgreSQL 迁移、并发恢复及登录后完整 API 链路未验收，未部署。2026-11-29 用户明确确认真实异步启动、UI 依据 REA DOM、保存时校验、不新增前端启动失败/重试流程，并要求开始开发。

## 1. 已确认范围

入口：绩效管理后台 → 周期与项目 → 项目设置 → 操作 → 启动。

- 复用 `PerformanceConfirmDialog`，按原始 REA DOM 实现 `project-start` 外观。
- 保留 `POST /api/v1/performance/projects/{id}/start` 和 `ProjectResponse`，不新增确认预览字段、不新增重试接口。
- 持久状态：`DRAFT → STARTING → STARTED`；列表及详情返回真实状态。前端不乐观假成功。
- 可确定的配置问题在保存时拒绝；保留后台执行必需的人员、快照、并发占用、时间及执行人一致性校验，不删除安全边界。
- 运行异常只记录既有后台日志及运行历史；项目保持 STARTING，无前端启动失败/重试状态，已记录失败不自动或手动重试。
- 不更改项目启动的快照、节点、成员、任务、通知和身份授权的既有业务效果，不操作飞书或生产数据。

## 2. 后端合同

### 接口与事务

1. 原权限检查 `_can_manage_project` 保留；未授权 403，配置未完成/非法状态 409。
2. `request_start` 按周期 → 模板 → 项目顺序加锁，并刷新项目。DRAFT 时仅做受理检查，不在请求中生成启动产物。
3. `STARTING`、一条 `ScheduledJob` 和 `PERFORMANCE_PROJECT_START_REQUESTED` 审计同事务提交后才派发。重复 STARTING/STARTED 请求返回现状态、不重置 job/不再次派发。
4. `kind=performance_project_start`（25 字符），`business_id=project.id`，`cron=手动触发`，待执行时 enabled=true；payload 保存原 actor 和身份切换通知来源。复用 `(kind,business_id)` 唯一约束。
5. handler 复用 `start_project(commit=False, background=True)`。启动产物、STARTED、成功 JobRun、job disabled 同事务提交；handler 不拥有提交或历史落库。
6. engine 使用稳定 namespaced advisory transaction lock，经专用连接覆盖执行、回滚及独立失败历史提交。终态、disabled 或项目非 STARTING 均不执行；通用 run-now/retry 入口也无法绕过。
7. 新增路径并发上限 2，取得 slot 后才获取锁连接，防止恢复批量任务耗尽连接池。
8. 出错时回滚业务产物，以原 engine 写失败历史、更新 last_* 并禁用 job，项目仍 STARTING；后台 logger 记录异常，不发送前端失败 DTO。
9. 身份切换受控通知恢复持久化 SwitchCall；仅成功提交后 finalize，finalize 异常只日志，不反转 STARTED 或追加失败启动历史。既有通知安全控制不变。

### 恢复

- 立即 date job 只是加速；派发不可用时记录日志，不把已受理事务误报为失败。
- engine 启动后显式恢复 enabled、STARTING、无 success/failed 历史的项目任务，包含进程中断后没有任何运行历史的任务。
- `performance_start_recovery` 通过现有 scheduled_jobs/job_runs/handler 每分钟协调待执行任务；不另建 scheduler、任务历史或 cron loop。
- 进程中断与“已经记录失败”分开：前者恢复未完成意图，后者禁止重试。

### 冻结与历史

- STARTING 项目拒绝编辑、删除；周期删除/设置更新及模板 workflow 更新有启动中保护。
- 同周期被评估人占用检查同时考虑尚无成员产物的 STARTING 项目配置，避免被其他项目重复占用。
- STARTING 不视为 STARTED，不能提前进入评估任务、结果和管理数据读取的既有授权路径。
- 不回填或重写旧项目/人员历史快照。

## 3. 保存时校验

- 各步骤继续使用已有 payload/rules/flow_settings/时间/分布选项和手动开通策略校验，未完成的中间草稿不要求填写未来步骤。
- 配置完成保存补充共用 `_validate_workflow_readiness`：流程存在、恰好一个结果查看节点、至少一种开通方式、恰好一个最终结果；保存和启动共用同一判据。
- 完成保存验证时间、分布完整性、启用执行人角色、有效被评估人、所需直属项目上级映射及校准分配完整性。
- 已完成 DRAFT 的实际流程/模板变更再次完整校验；同值历史回传、无关修改和已启动项目的现有增量编辑规则不被全面重新校验破坏。
- 后台保留动态最终检查，避免保存后时间变化、人员占用或基础数据变化造成不一致。

## 4. UI 合同与 DOM 证据

用户确认的原始 REA DOM 为设计基准。早期 `CR-019-T01-project-start-confirmation.png` 为说明草图，不作为目标 UI 或实现验收证据。

| 项目 | 实采/实现基准（CSS px） |
| --- | --- |
| 卡片宽 / 圆角 | 430 / 8 |
| 内边距 / 图标 | 24 / 24×24 橙色警示 |
| 标题 | 16 / 600 / 24 |
| 正文 | 14 / 400 / 22，缩进40，圆点缩进14 |
| 段距 | 前两段后各8；不是按类名 `!mb-4` 推断4 |
| 按钮 | 80×32、圆角6、间隔12，取消左/确定右 |
| 主按钮 | `--color-primary-hover`（实值 #1456f0），不是默认 action-primary 的 #3370ff |
| 文案 | 真实逾期节点名按 order 排序，以中文逗号分隔并整体加「」；不硬编码采集样例的八个名字 |

标题「确定要启动这个项目吗？」；三条说明保留原意。项目详情 GET 与所属周期模板 workflow GET 提供真实节点名称、顺序及 node_times；系统起止节点不误计，手动开通结果节点不误报自动开始。加载未完成或错误时不能确认，不展示伪造提示名单。

取消不发启动请求；确认防重复，使用 start 响应的真实 STARTING/STARTED。仅当前活动周期包含 STARTING 时每2秒回读；切换周期、进入编辑、离页、卸载后停止并丢弃过期响应。没有失败或重试流程；传输错误不冒充已受理。STARTING 隐藏重复启动、禁用编辑/复制/删除，支持状态筛选。

所有新增视觉值通过 tokens.css，复用已有共享弹窗、警示图标和权限操作组件。未更改另一会话的 PerformanceProjectFlowSettings 文件。

## 5. 验收证据

### 自动测试

- 后端主链/保存/调度回归：`python -m pytest tests/test_performance_project_start_async.py tests/test_performance_projects.py tests/test_performance_cycles.py tests/test_performance_comparison_config.py tests/test_quality_dependency_hardening.py tests/test_performance_member_reminders.py -q` → **1543 passed, 6 skipped**；随后补充并发限流及成功提交后通知测试。
- 最终增量：`python -m pytest tests/test_performance_project_start_async.py tests/test_quality_dependency_hardening.py -q` → **37 passed**。包括重复受理、同事务状态/job/审计、权限拒绝、冻结、恢复、终态/锁保护、成功原子提交、失败历史、迁移约束模拟、提交后通知及并发上限。
- 前端4文件定向 Vitest → **97 passed**；文案修正相关2文件 **75 passed**；最终段距修正后弹窗 **16 passed**。
- `npm run build` 完成，含 Vue 类型检查；后续调整仅文案和 token 段距。
- 修改的3份 Vue UI 规则检查：**0违规**。
- 扩展回归中7项存量失败以 git HEAD 原始 router/engine 在内存加载后复测，仍同样失败：成员身份测试的模拟 DB 缺 execute/scalar、旧调度测试模拟 session 缺 scalar；不是本次引入，未擅自扩修。扩展套件不宣称全绿。

### 实际渲染

独立本地浏览器页挂载真实 Vue `PerformanceConfirmDialog`，使用受控样例数据，不调用真实启动、不操作飞书。点击确认/取消各触发1次。最终测得宽430、高328、圆角8、段距0/8/8、按钮80×32、主按钮 rgb(20,86,240)。

实现证据：`ui-blueprints/CR-019-T04-implemented-project-start-confirmation.png`，已打开查看。截图中的八个节点仅为视觉验收样例，不是生产动态名单实现。

### 迁移/未执行

- `0332_performance_project_starting` → down_revision `0331_performance_role_bilingual`，`alembic heads` 唯一 head。
- 仅放宽项目 check constraint，未新增调度表、历史表或状态列；downgrade 遇 STARTING 明确拒绝，不擅自降级数据。
- 约束升级/降级操作模拟测试通过；**真实 PostgreSQL upgrade/downgrade、行锁/多进程竞争、重启恢复及登录后实际 API/SQL 未验收**。本机 Docker daemon 不可用、localhost:5432 不可达。
- 未 commit、push、部署或发送真实通知。上线须先执行0332，再部署后端/前端，并补真实数据库验收；不能把本地单测提升为生产结论。

## 6. 采集结论纠正

最初自写 CDP 网络脚本没有持续 recv 事件，生成的空网络记录不能证明“弹窗零接口调用”或“内存缓存”。Performance Resource Timing 只证明请求 URL/initiatorType/时间，不能补证请求方法、payload 或响应体。已观察到目标状态待启动→启动中→已启动，但未实证目标内部队列或缓存算法。本次基于状态交互与本地事务事实优化，不据此另造缓存系统或宣称解决所有慢弹窗。
