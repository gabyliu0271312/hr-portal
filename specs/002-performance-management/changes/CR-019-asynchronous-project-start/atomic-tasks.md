# CR-019 原子任务与当前验收

权威合同和命令/证据见 [spec.md](spec.md)。2026-11-29 用户确认真实异步启动、按已采集DOM实施及不新增前端失败/重试；原始REA DOM为UI v1基准，早期说明PNG不作为实际设计。代码已实现，未部署；数据库验收未完成，不整卡勾选。

## 共同边界

- 必读：Spec002基线、PM-T003项目规则、HR Portal CLAUDE.md、执行/任务/验收/迁移协调模板及本CR spec。
- 复用 scheduled_jobs/job_runs/JOB_HANDLERS；禁止独立scheduler/历史表。actor与身份切换来源持久保存，原权限/通知控制不变。
- 不覆盖其他会话的 PerformanceProjectFlowSettings.vue/spec.ts；不修改历史迁移、生产数据或无关临时文件；不提交推送部署。
- 主协调负责迁移、后端、规格、最终验收；前端任务所有者只改下列前端文件，修改tokens与共享弹窗串行确认。代理不得自行勾选。

- [x] CR-019-T01 合同与DOM基准冻结
  - 输入：用户确认、原始REA DOM、实际模型/调度引擎。
  - 输出：DRAFT→STARTING→STARTED；原POST/DTO；每项目唯一job；成功同事务提交产物/状态/历史；失败后端记录不重试；中断恢复；按DOM复用共享弹窗。
  - 证据：spec §1–4；用户“符合，开始开发”；最终实现PNG。无独立新页面/权限或外部接入。

- [ ] CR-019-T02 持久异步启动与迁移
  - 前置：T01。
  - 允许：backend/app/performance/{models,project_service,projects_router,cycle_service,template_workflow_service}.py、backend/app/scheduler/{engine,handlers}.py；新0332迁移；tests/test_performance_project_start_async.py及受影响调度断言。
  - 已实现：原命令同事务受理；专用advisory lock、并发2、终态防重复；原核心commit=False；恢复handler；身份通知提交后finalize；配置冻结。
  - Given重复/并发请求或中断，When接受/恢复/执行，Then唯一任务、无重复产物；异常回滚且不标STARTED；权限403；已记录失败不重试。
  - 证据：后端主链1543 passed/6 skipped；最终增量37 passed。唯一head0332、downgrade遇STARTING拒绝；约束操作模拟测试通过。
  - 阻塞：真实PostgreSQL迁移往返、多进程锁与恢复未运行，Docker不可用/5432不通。

- [ ] CR-019-T03 保存期校验
  - 前置：T01；代码所有者与T02相同，串行改project_service，禁止并行覆盖。
  - 已实现：完整配置保存验证流程/结果查看/最终结果/开通策略、角色、有效人员、项目上级及校准；已完成DRAFT实际变更重新检查；保持中间草稿、同值历史回传和STARTED增量编辑规则。
  - Given配置不合法，When保存，Then当次拒绝；Given动态事实变化，When后台执行，Then保留最终一致性校验；无前端失败/重试流。
  - 证据：test_performance_projects.py/test_performance_cycles.py及新增专项通过；不重复实现启动产物。
  - 阻塞：真实保存API→启动→SQL跨层回读未验收。

- [ ] CR-019-T04 确认弹窗与状态回读
  - 前置：T01，原ProjectResponse status契约。
  - 允许：frontend/src/views/performance/CycleManagement.vue/spec.ts；components/performance/PerformanceConfirmDialog.vue/spec.ts、PerformanceProjectActions.vue、performanceProjectFilter.ts/spec.ts；composables/usePerformanceProjectStart.ts/spec.ts；styles/tokens.css。
  - 已实现：共享project-start外观、动态真实节点、取消零命令/确认防双击、读取真实STARTING、仅活动周期有STARTING时轮询、离页停止/过期响应丢弃、启动中操作冻结；不乐观假成功、不新增失败重试UI。
  - Given加载/切换/取消/双击/重开/完成，When操作，Then提示真实、零误发、状态回读且无过期覆盖。
  - 证据：4文件97 passed，最终文案75 passed/段距16 passed；UI规则0违规；build通过。
  - 真实Vue隔离页PNG：../../ui-blueprints/CR-019-T04-implemented-project-start-confirmation.png；已查看，CSS430×328、r8、按钮80×32、段距8，确认/取消各1事件。不是完整登录后真实API验收。
  - 阻塞：登录后的真实前后端启动链未验收。

- [ ] CR-019-T05 完整跨层验收
  - 前置：T02–T04；需可达PostgreSQL及迁移。
  - 未执行：真实迁移upgrade/downgrade、实际HTTP/SQL受理/后台完成/重开、并发锁和崩溃恢复；生产部署。
  - 回归说明：7项存量扩展测试在内存加载HEAD原router/engine后同样失败，已隔离为基线，不宣称扩展全绿；主链证据见spec。
  - 完成条件：上述阻塞解除并记录真实证据后由主协调勾选；测试、代码、PC、迁移、部署分别记录，不以单测冒充生产结论。
