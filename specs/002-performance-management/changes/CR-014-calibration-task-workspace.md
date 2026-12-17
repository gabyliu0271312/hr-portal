# CR-014 多项目校准任务工作区

- 日期：2026-11-22。
- 状态：业务代码、本地联合回归、构建及实际Vue页面验收已完成；真实PostgreSQL迁移／并发仍受本机环境阻塞，未发布。蓝图v1及其三项历史政策经展示后，用户再次要求“完成全部开发”，按确认推进。
- 关联：CR-005、CR-007、CR-010、CR-013；REA评估见 `../rea-extract/REA绩效校准-多项目多阶段多规则-首页与全屏工作区评估.md`。
- 蓝图：`../ui-blueprints/CR-014-calibration-task-workspace-v1.md`、同名HTML；计划PNG不能替代实现截图。

## 2026-12-11 校准范围姓名读取

`list_scopes` 先按原任务授权与项目范围确定可见组，再按精确的（来源人员快照 ID，引用工号）去重，分批读取姓名。任务排序、各组人员的来源与历史姓名不改；无可见组不发姓名查询。不使用跨请求缓存，不从实时花名册补历史姓名。本地 SQLite 验收见 `test_performance_calibration_workspace.py::test_list_scopes_reads_only_referenced_snapshot_names_in_first_seen_order`。

## 已确认需求

同周期当前校准人可处理多个项目、多阶段和多条规则任务。首页状态筛选与按项目分组的四列表格，范围hover及全屏任务导航沿REA结构；成员、矩阵和统计复用公共组件，不建新结果引擎。完成按当前业务校准任务，而非同阶段全部责任；物理成员任务和业务范围任务不能混同。任务序号稳定，人员和任务计数分开。

范围与人员字段沿周期／项目冻结快照、来源规则、未撤销物理任务和有效授权链，角色使用可信当前身份。首页与全屏共用范围展示，后者追加冻结说明。空态复用 `/performance-no-submit.svg`。

原校准业务任务完成后锁终评，校准在自身窗口仍可继续提交；缺结果提示不阻断，强制分布阻断，建议分布不阻断。授权子任务独立，不顺带完成父任务。规则A完成不完成重叠规则B，物理结果仍共享。

三项历史策略按蓝图执行：旧完成无法证明当前规则来源时不伪造规则完成、保留原锁；新增成员产生未完责任，业务任务恢复待校准但保留旧成员完成事实；删除来源沿现有有效物理任务锁定政策，不借迁移更改解锁语义。

## 共享契约

- `GET /performance/review/calibration-tasks?cycle_id=N` → `{tasks,pending_member_count}`。`pending_member_count` 定义为未显式完成业务任务（含逾期）覆盖成员，按 `(project_id,member_snapshot_id,employee_no)` 去重；同项目跨规则／阶段不重复、跨项目分别计数。这是本地明确契约，本次实采不能单独证明飞书是否包含未重叠的逾期成员。tasks每条含 `scope_key,project_id,project_name,node_id,node_name,phase_id,source_rule_id,task_number,scope_label,rule,people_options,status,start_at,end_at,member_count,can_complete,read_only,history_ambiguous`。rule使用既有flow结构或null，people_options在任务顶层。status为pending/completed/overdue；scope_key服务端权威引用，非授权凭证。
- 原 `GET /performance/workbench/tasks/{node_id}/people`、`distribution-tips` 接受 `scope_key`，成员过滤先于人数、排序及分页；原project_id/phase_id继续校验与范围相符。
- 工作台进页加载分布，点击「完成校准」只读 `GET /performance/projects/{project_id}/calibration-completion/missing-results`，查询传 `node_id`、`scope_key` 和可选 `phase_id`；返回 `{missing_result_count,completed,started}`。只查合法范围内的正式结果，批量读取，不查分布、不生成版本。沿用原 `POST …/confirm`，工作台只传 `{scope_key}`。旧 `POST …/preview` 及同时携带 `node_id`、`scope_version` 的确认请求保留原校验。
- 完成返回原PerformanceCalibrationCompletion及distribution_tips、blocked_reason等。只使用正式结果版本，草稿不作为已完成。
- 当前工作台业务阻断为结构化409（`detail.code`、`detail.completion`）；强制分布违规直接返回最新明细。任务失效404、只读403、非法参数422。旧确认请求保留原错误格式及 `CALIBRATION_SCOPE_CHANGED`。
- 项目锁串行，完成事实、审计及必要后置同事务；沿原锁序。授权组key以最小授权记录形成稳定引用：key仍有效时按最新合法范围校验和提交，不因数据变化本身拒绝；key已失效时404，不扩大范围或重试阶段全量。
- 规则级完成持久化由唯一新迁移提供，不复制物理任务／正式答案；ANY终评锁和ALL前置判断明确区分。新增持久化和消费者由T02单一owner维护，不并行创建迁移head。

## 非范围及权限边界

不更改项目启动的同周期被评估人占用规则，不使用实时组织重算历史范围；不开放管理全量API后前端过滤；不新增权限中心、任务引擎、评分引擎或调度系统。无生产SQL、真实通知发送、commit、push或部署。

## 原子任务

各任务仅主线程验收后可勾选。共同必读：START_HERE、蓝图v1、REA评估、CR010/013相关规则、项目CLAUDE、Spec012 N00通用UI规范。未执行／环境不可用必须标not-run／blocked。

- [x] CR-014-T01 规格、范围合同和蓝图
  - 允许：本文件、changes/README、蓝图及REA评估相关小节、roadmap。
  - 输出：需求与DTO/错误/权限/历史策略对齐，无未确认的相互矛盾业务规则。
  - 验收：用户决定与实采／本地建议区分；蓝图已确认；PNG标planned而非implemented。
- [ ] CR-014-T02 后端聚合、范围完成与迁移
  - 允许：backend/app/performance/{models,projects_router,calibration_service,calibration_completion_service,reviewer_360_task_service}.py；新增calibration_workspace_service.py；必要依赖消费者需主线程确认；backend/tests相关用例；唯一新alembic迁移。
  - 禁止：旧迁移、生产、全项目重建；shared models/router由此任务独占。
  - 输出：上述API；规则完成独立、共享正式结果、授权链过滤、legacy提示和旧锁保留。
  - Given A/B重叠、跨项目／阶段与授权，When完成A，Then仅A完成，终评按现行锁定，B仍可在窗口内校准；分页与计数范围一致。
  - 验证：backend/.venv/Scripts/python.exe -m pytest tests/test_performance_calibration_workspace.py tests/test_performance_shared_results.py -q；现有项目定向回归；alembic heads、隔离DB upgrade/downgrade/upgrade与并发回滚。
  - 阻塞：真实数据库不可用时不声明迁移／持久化全链路验收完成。
- [x] CR-014-T03 首页、规则hover与API适配
  - 允许：frontend/src/components/performance/calibration下薄组件／spec、api/performanceCalibration.ts、必要RuleSummary小扩展和tokens追加。
  - 共享：不改T04的Review/原api；跨任务消息协调DTO。
  - 输出：首页四状态、分组、固定编号、同款空态、标题／条件hover，权限错误可重试。
  - Given两项目两阶段多规则，When筛选四状态，Then匹配任务、空项目隐藏、编号稳定，hover不溢出。
  - 验证：相应Vitest、build；独立PNG CR-014-T03-implemented-calibration-home.png。
- [x] CR-014-T04 全屏导航、成员、分析与原入口集成
  - 允许：新calibration组件、ProjectMemberListPanel必要scope/provider小扩展；Review.vue、原api DTO、router由主线程串行持有；公共report禁示例prop由主线程维护。
  - 输出：路由恢复、任务范围切换、成员分页／排序／列配置、原详情／编辑／催办真实上下文，矩阵与统计仅合法API数据，无mock回退。
  - Given切范围或身份，When旧请求后返回，Then不覆盖新范围；跨项目成员可打开正确详情，不能跳至另项目数据。
  - 验证：Review及新组件Vitest、分析纯适配测试、build；独立PNG CR-014-T04-implemented-calibration-workspace.png。
- [ ] CR-014-T05 任务级预检、完成与分布阻断
  - 允许：现有完成服务、范围解析和路由局部、校准组件／API及必要的公共确认／分布组件隔离变体，关联既有测试；不动迁移、授权政策、规则计算、通知或生产。
  - 最新用户确认：单／多任务复用进页加载的分布；分布未就绪暂不开放入口，失败复用页面重试。点击「完成校准」只请求一次 `missing-results`，静默防重且不改变按钮外观，成功即显示完整弹窗，失败才提示重试。关闭强制阻断后刷新页面分布。弹窗内「确定」只提交 `{scope_key}`；服务端按当前身份和任务在原锁内校验最新状态，批量读取权限与正式结果，关闭自动开通时不读取项目的开通数据。旧版带节点的确认仍校验版本。
  - Given预检后数据变化，When当前任务确认，Then最新状态允许则直接完成；最新强制违规返回409及当前分布，任务失效404、只读403、尚未开始409；不回退阶段全量；重复提交已完成任务无重复写入。缺结果或建议违规不阻断。
  - UI：沿已确认的单／多任务布局和 600px 确认壳。仅列违规条件，同一考核项只展示一次规则名；无警告时展示完成说明，缺失人数独立高亮。取消在左、确定在右，强制阻断只显示「继续校准」。点「确定」立即关窗并静默防重，不显示处理中或成功提示；只有服务端确认完成，或同一范围只读核对已完成，才原地刷新并隐藏完成入口。最新强制违规沿用原阻断弹窗，其他失败通过原错误提示恢复，不自动重发写请求。人数下钻未采集，不定义名单行为；不影响校准期内的编辑权限。
  - 后端：`test_performance_calibration_workspace.py`、`test_performance_shared_results.py` 共 **31 passed**（SQLite／ASGI，1 条既有 multipart 弃用提示）。覆盖最新强制阻断不写入、缺结果可完成、任务隔离、重复写幂等及旧无key版本校验。
  - 前端：校准目录、公共分布与确认组件及 `Review.spec.ts` 共 **11 文件 277 passed**；`vue-tsc`＋Vite 构建通过，UI 检查 **0 违规**。范围隔离回归仅放行共享只读筛选字段元数据，成员和分析仍按校准范围请求。
  - PC：本地实际 Vue 路由＋隔离 Chrome＋受控 API。四种首屏组合、600px 对话框、等待时无弹窗、点击不重复请求页面分布、最新409原弹窗切换、成功留在同页且待校准变0均通过。浏览器两次确认分别模拟409与成功，均只传 `{scope_key}`；无页面脚本异常。通用身份上下文未配置夹具，未验证真实身份认证。弹窗实现截图（受控夹具，用于核对弹窗，不作为页头版式验收）：[CR-014-T05-latest-state-completion-implemented.png](../ui-blueprints/CR-014-T05-latest-state-completion-implemented.png)。
  - 体感优化复验：后端专项 **32 passed**，共享分布与正式结果解析补跑 **65 passed**。SQLite/ASGI 的缺绩效查询分别覆盖 1、2 人，均 7 条 SQL；旧预检仍可访问，新查询不执行分布、版本摘要或逐人结果读取。前端联合 **11 文件 277 passed**，迟到结果用例修正类型后定向复跑通过，`vue-tsc`＋Vite 构建通过，UI 检查 **0 违规**。本地 Chrome 单／多任务各 5 次，夹具设 40 ms 响应延迟，点击至完整弹窗 DOM 分别为 49–57 ms／51–62 ms，点击后两次动画帧回调的观测值分别为 73–79 ms／74–86 ms；均只发缺绩效查询，无全量预检或分布请求。另验证慢请求等待提示、最新409原弹窗阻断、成功原地刷新。测试使用受控响应，不代表真实数据库或生产耗时。
  - 静默等待复验：前端联合 **10 文件 267 passed**；全屏忙态隔离补跑 **3 文件 36 passed**，覆盖模拟等待 800 ms 无提示、不改按钮外观、重复点击只发一次、成功显示完整弹窗、失败后点击重试，实际提交仍防退出。前端类型检查通过，UI 检查 **0 违规**。
  - 主线隔离复验：Vitest **11 文件 276 passed**；校准与共享结果 **32 passed**，项目分布与终评解析 **86 passed**（SQLite／ASGI）；`vue-tsc`＋Vite 构建通过，UI 检查 **0 违规**。不纳入并行的单任务页头版式及通用截止时间改动。
  - 确认链路复验（独立主线候选）：前端 **11 文件 280 通过**，覆盖成功回包前留窗、关窗后才通知刷新、失败／强制阻断留窗、规则名去重及左取消右确定。后端专项 **35 通过**；项目／授权回归 **390 通过、2 项数据库验收跳过**。SQLite 1／2 人范围的缺绩效请求均 8 条 SQL，确认均 10 条 SELECT（不含写入），不代表生产耗时。UI 检查 **0 违规**。本轮未重新采集，既有截图仅作历史证据。
  - 请求关联复验：校准工作区与共享结果两套 `pytest` 共 **91 通过**（SQLite／ASGI）。分布首次读取和重试使用不同请求编号、相同操作编号；完成确认可按编号查锁和提交耗时，业务阻断保留原错误码。响应及日志断言覆盖非法／重复编号、脱敏和 HTTP 500。无新增页面、日志查询 API 或数据库迁移。服务器查询示例见 [HR Portal README](../../../hr-portal/README.md#服务器管理员定位绩效校准请求)。未回放生产首次失败／重试样本。
  - 2026-12-12 即关窗增量（以上留窗及提交防退出结果为历史证据）：基于 `64751c15` 的独立分支运行 `vitest run src/components/performance/calibration --maxWorkers=1 --minWorkers=1 --cache=false --silent` → **8 文件、86 通过**，其中共享完成组件 20 项。覆盖双击只写一次、回包前无弹窗／无完成事件、409 HARD、403/404、写结果未知只读核对及跨身份／范围迟到回包。修改组件的 `check-ui-rules.mjs --files` 检查 **0 违规**。未改父组件或 API；多任务成功后刷新分布仍可能出现原有加载提示（`CalibrationScopeContent.vue`），不是提交处理中提示。未做本轮浏览器、真实 API 或生产验收。
  - 未验收：真实 PostgreSQL 并发／事务回读、真实 JWT、生产。无新增迁移或生产部署；保留 T05 未勾选及历史验收记录。
- [ ] CR-014-T06 联合验收与记录
  - 允许：相关测试与本文件证据；不以未执行命令报通过。
  - 输出：定向pytest/Vitest、vue-tsc+Vite、git diff --check；本地真实Vue浏览器的正常／空／错误／任务切换／完成分支，与受控API夹具和真实SQL分开标注。
  - 验证：完成状态持久化、重开、规则增删、权限允许／拒绝、并发／事务回滚；未覆盖不得勾选。

- F02后续修复最终验证：实际Vue同视口受控API测得普通任务行46.67px、项目行43.67px；本地插槽已显式消费公共表格行样式。范围文字与任务行pointer；侧栏整项66px、4px蓝色左竖条、整项点击/键盘；全部被校准人复用成员/矩阵/统计三页签并隐藏完成/分布；强制分布入口可点击，阻断只显示继续校准，时间窗仍由服务端拒绝写入。定向4文件174 passed；`npm --prefix hr-portal/frontend run build` → vue-tsc及Vite通过；既有VueUse注释提示保留。实际页面脚本错误0，未提交/推送。

## F01 DOM还原与单任务范围回归修复（2026-11-22）

- 用户明确：本轮新增首页／全屏选择流程只用于当前周期、当前身份的多条合法业务校准任务；单任务保留已实现的直接成员工作区。完成确认交互原保留要求已由2026-11-23用户最新决定覆盖：单、多任务共用完成组件，HARD阻断均展示分布明细且仅允许继续校准，见F05。
- 模式依据未筛选的完整任务集合，包含已完成与逾期；不能用项目数、被校准人数、物理任务数或当前状态筛选结果判断。初次任务加载期间显示加载态，避免单任务先闪现新首页；伪造范围引用仍拒绝，不回退到唯一有效任务。
- 多任务首页按重新实采DOM纠正：32px相连分段筛选、14/22文字、左右16px内距；标题在白卡外，公共白卡四边20px内距、r8、既有阴影，筛选至表格16px。页面内容外边距20px，保持导航→白卡→表格两层边界。
- 范围hover以文字自身为锚点，不用整列宽度；新范围展示场景局部对齐标题字重600／顶部4px、字段标签26px、条件间距6px、人员标签左2右8及20px头像。旧规则配置摘要／其他分段控件默认样式不变，不全局改浮层边框或定位引擎。
- 影响：前端calibration组件、原公共review内容组合、Segmented/RuleSummary的隔离变体、必要tokens和测试。无数据库／权限／后端写入合同变化；不自动commit/push。
- 验收：单任务pending/completed/overdue原UI、原确认、scope参数；多任务筛选只剩一条不切模式；无权限及身份切换旧请求均有回归保护。实际Vue＋受控API、1280px视口下验证白卡x280／表格x300、padding20px、分段高32px、筛选至表格16px；hover锚点与文字宽度相等、标题600／margin4px 0 8px、条件gap6px、字段高26px、人员padding0 8px 0 2px。单任务直接成员及原确认、多任务筛选不切模式，pageerror=0。
- 本轮实现PNG：`ui-blueprints/CR-014-F01-implemented-multi-task-home.png`、`CR-014-F01-implemented-scope-hover.png`、`CR-014-F01-implemented-single-task.png`。均来自实际Vue组件与受控API，不是生产或真实数据库验收。

## F03 全屏统一白色底板与吸附修复（2026-11-22）

- 范围：仅多任务全屏的当前任务及全部被校准人视图；单任务直接评估页保持原交互和公共组件默认样式。无后端、权限或迁移变更。
- 新增薄容器 `CalibrationContentSurface.vue`，复用UiSurface：右侧独立滚动区左右20px；白色底板r8、无阴影、`min-height:calc(100% - 24px)`，内容区padding `0 20px 20px`。任务标题、分布、页签和成员／分析均在同一底板内。短内容铺满最小高度，长内容自然增长，不使用固定内容高度。
- PerformanceLineTabs新增隔离embedded属性，配合sticky使用时相对右侧滚动区top0、顶部20px白色带、z-index沿公共规则；不改变默认负20px吸附策略。成员表头使用76px场景偏移，避免与56px页签带重叠。
- ProjectMemberListPanel新增embedded变体；矩阵与统计透传PerformanceSurfaceCard的embedded属性。校准全屏关闭重复padding、圆角、背景和阴影；其他项目管理／结果页及单任务使用默认外观。全部被校准人不再在白底上增加成员卡片。
- 最终回归：`npm --prefix hr-portal/frontend test -- src/components/performance/calibration src/components/performance/PerformanceLineTabs.spec.ts src/components/performance/ProjectStatisticsReportPanel.spec.ts src/components/performance/ProjectPerformanceMatrix.spec.ts src/views/performance/Review.spec.ts` → **12文件251 passed**。覆盖原单任务、任务切换、嵌入属性及公共页签默认行为。既有jsdom scrollTo／stub提示保留。
- 最终构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc及Vite通过，3832模块，41.24s**。此前新增测试对get().exists()的类型错误已修正再复验；仅既有VueUse PURE注释提示。
- 实际Vue＋受控API，1280×673、DPR1.5：右侧滚动区x300/y76/左右padding20；白底x320/y76/宽940/r8/无阴影；内容x340；短内容白底573px、滚动区597px；30人成员长内容白底增长2048px。滚动420px后页签白带y76，与左首卡y76一致，页签带高56px、top0、padding-top20px。
- 聚合成员、矩阵和统计实测：内部不再增加卡片，成员padding0/r0/无阴影；矩阵及报表padding0/r0/透明/无阴影，x340；报表滚动吸附同为y76。400px无页面横向溢出，pageerror=0。
- 独立实现证据：`ui-blueprints/CR-014-F03-implemented-task-white-surface.png`、`CR-014-F03-implemented-sticky-tabs.png`、`CR-014-F03-implemented-aggregate-white-surface.png`，来自实际Vue受控API，非生产数据库验收。截图仅辅助，尺寸与吸附结论依据DOM和computed style。
- `git diff --check`通过；未commit、push或部署。

## F04 遮挡层、页头、折叠控件及固定底部留白（2026-11-22）

- 用户授权：修复页签与表头间漏出、默认蓝色返回、校准前收起控件差异、全屏右侧多余关闭按钮、底部没有固定留白五项；不修改业务任务、API、权限、完成校准规则或单任务原工作流。
- 目标DOM补采：页签sticky top0／高56px／z30，另有20px白色遮挡层top56px／z19／左右margin -20px，表头top76px／z20。F03隐藏embedded的card-sticky-mask导致间隙透出；现仅恢复该变体遮挡层，其他成员列表默认规则保留。
- 页头继续复用UiDialogShell和UiButton；业务返回入口局部消费深色及中性hover tokens，28px高、16px字／24px行高、padding 2px 4px，页头左16px右20px。UiDialogShell新增默认true的showClose，校准全屏显式false，返回／Escape及busy保护保留，普通及嵌套确认弹窗仍有关闭按钮。
- 侧栏收起按钮：默认rgba(0,0,0,.65)／无阴影，hover蓝色／4px 0 6px rgba(31,35,41,.03)；16×40、r0 6 6 0、原SVG及居中定位保留。项目分组收起同次修复：复用PerformanceExpandButton的table变体，16×16按钮、padding3、10×10目标ExpandDownFilled路径，收起旋转-90度，项目名不再与图标共用文字按钮。button/navigation默认变体不改。
- CalibrationContentSurface新增不滚动外框，padding-bottom24px，滚动区高度为扣除底部留白后的可用高度；白底min-height100%滚动区，内部padding-bottom20px仍保留。适用于当前任务／全部人员的成员、矩阵、统计。旧失效提示选择器已独立为calibration-scope-unavailable，避免新div外框误命中旧24px四边padding。
- 回归：`npm --prefix hr-portal/frontend test -- src/components/performance/calibration src/components/ui/UiDialogShell.spec.ts src/components/performance/PerformanceLineTabs.spec.ts src/components/performance/ProjectPerformanceMatrix.spec.ts src/components/performance/ProjectStatisticsReportPanel.spec.ts src/views/performance/Review.spec.ts` → **13文件254 passed**；涵盖单任务保护、关闭显隐与Escape、busy、分组独立折叠、路由及公共分析兼容性。初轮Review中旧断言要求默认蓝色及固定像素，已按补采规格改为tokens和默认无阴影断言后复验通过；未将初轮失败记为通过。
- 实际Vue／隔离Chrome＋受控API，1280×673、DPR1.5：返回x16／68×28／默认深色，关闭按钮不存在；成员滚动420px后tabs y76、mask y132／20px、表头y152，在y132／142／151逐点elementFromPoint均命中遮挡层。短成员、30人聚合、矩阵、长报表及报表滚动到底均保留24px底部区域；矩阵／报表滚动区y76，报表页签吸附y76；400px无页面横向溢出、pageerror=0。
- 实施PNG：`ui-blueprints/CR-014-F04-implemented-header-bottom-gap.png`、`CR-014-F04-implemented-sticky-mask.png`、`CR-014-F04-implemented-report-bottom-gap.png`，均已查看，来自实际组件受控API，非生产数据或生产验收。早期矩阵夹具未提供rating_columns导致空态，补齐合法评级数据后验证真实矩阵／报表容器通过。
- 最终构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc＋Vite通过，40.15s，exit0**，涵盖最终失效提示选择器与局部样式修正；仅既有VueUse PURE注释提示。`git diff --check`通过。公共弹窗测试 `src/components/ui/UiDialogShell.spec.ts` 为本地既有未跟踪文件，本轮补充默认关闭／隐藏关闭／Escape用例，交付时须与相关修复一并纳入。未commit、push或部署。

## F05 单、多任务完成与分布提示一致性（2026-11-23）

- 用户明确要求单任务也打开强制分布阻断弹窗、展示分布明细、仅允许“继续校准”，完成校准保持两边一致；覆盖F01原确认交互保留要求。单任务直接成员工作区与多任务首页／全屏导航保持原结构，本轮属既有交互局部修复，不新增整页蓝图。
- 实现：CalibrationSingleTask直接组合现有CalibrationTaskCompletion，删除独立预检／确认／全局阻断提示；两边共用缺结果可确认、授权任务说明、HARD阻断、版本确认、409重新预检、未完成响应不报成功、busy与旧请求隔离。刷新同一scope对象也清理旧预检，避免沿用刷新前权限及范围版本。
- 提示：PerformanceReviewContent首次挂载加载分布，携带node.scope_key进入既有范围后端；失败显示错误并可重试，范围／阶段／项目／身份切换或卸载时隔离旧响应。既有taskDistributionTips增加可选scopeKey，不改变无key调用合同。没有新增后端、数据库、权限或结果计算链。
- 验收：`npm --prefix hr-portal/frontend test -- src/views/performance/Review.spec.ts src/components/performance/calibration --cache=false --silent` → **9文件236 passed**。单任务用例使用真实PerformanceReviewContent与共享完成组件，仅替换成员表格，覆盖首次范围提示、失败重试、阻断明细与唯一继续按钮、取消不写、缺结果成功、授权说明、409重预检、过期响应。共享组件另覆盖SOFT可确认、未完成响应拒绝成功及同scope权限刷新。首次联合回归发现Review旧文案断言失败，按统一文案更新并补首次提示API mock后复验通过。
- 构建：最终`npm --prefix hr-portal/frontend run build` → **vue-tsc与Vite通过，3832模块，48.38s，exit0**；仅既有VueUse PURE注释提示。`git diff --check`通过。无本轮真实浏览器截图、真实SQL/API或生产验收；历史T02/T05/T06的PG阻塞保持不变，未commit、push或部署。

### F05 确认提示统一增量（2026-11-27）

- 用户确认：普通、缺结果及授权任务统一标题“确定要完成校准嘛”；缺结果显示“有N名员工没有绩效结果”；不再显示授权任务专属说明。删除原通用锁定说明，避免统一后向授权任务承诺父任务锁定；后端完成及锁定规则不变。
- 交互：建议分布存在SOFT违规时，完成弹窗直接复用页面现有PerformanceDistributionTips及同一任务分布响应，沿用完整规则、符合状态、当前／目标人数、增减方向、取整和展开收起逻辑；仍提供取消／确定，不因SOFT违规阻断。HARD阻断标题、分布明细及仅“继续校准”保持不变。无新蓝图、API、数据库、权限或生产操作。
- 实现：共享CalibrationTaskCompletion及既有CalibrationTaskCompletion.spec.ts、CalibrationSingleTask.spec.ts、Review.spec.ts。`npm.cmd --prefix hr-portal/frontend test -- src/components/performance/calibration src/views/performance/Review.spec.ts --silent` → **9文件253 passed**；覆盖统一普通／授权提示、缺结果、SOFT明细增减与可确认、HARD阻断、409、范围切换。UI规则检查0违规，git diff --check通过，仅既有换行告警。`npm.cmd --prefix hr-portal/frontend run build` → **vue-tsc与Vite通过，3906模块，43.45s**，仅既有VueUse PURE注释告警；未执行真实浏览器、真实API／SQL或生产验收，不提升历史PG阻塞任务状态。

## F06 单任务分析范围与白卡内页签修复（2026-11-27）

- 标题间距补充：单任务校准白卡与上方截止时间恢复普通评估模块相同的 `--spacing-4`（16px）间距；仅校准 tabbed 场景覆盖被清零的 review-body margin-top，白卡内部 padding、分布提示／页签顺序及吸顶偏移不变。`npm --prefix hr-portal/frontend test -- src/components/performance/calibration/CalibrationSingleTask.spec.ts src/components/performance/PerformanceLineTabs.spec.ts --silent` → **2 文件 20 passed**；修改 Vue UI 规则 0 违规，定向 diff check 通过。本增量未做浏览器／生产验收，未提交推送部署。

- 用户确认：单任务直接成员工作区保留；强制／建议分布提示在三个选项卡上方，两者在同一个白色容器内。页签吸顶时，其下方分隔线与左侧周期选择器下方分隔线水平对齐；成员表头在页签下方。
- 关联 CR-014-T04。复用 CalibrationScopeAnalysis、performanceCalibrationApi.members 与现有 scope_key 成员接口，替代单任务误走的通用 review analysis（该接口不接受 calibration 节点）。Content 通过可选成员 provider 与分析插槽保留普通评估默认行为；项目、周期、scope、phase、身份变化隔离旧实例／旧请求。403 不回退、不扩大范围，不改后端权限或结果计算。
- PerformanceTabbedSurface 增加 contained 变体及 before-tabs 插槽，仅校准启用：同一白卡内依次分布提示、吸顶页签、成员／分析内容，移除重复内卡。页签和成员表头共用对齐偏移 token；普通评估／结果页与多任务全屏布局不变。统计关闭示例及无范围合同的管理报表评论，避免 report-note 请求再次触发权限错误。
- 自动回归：`npm --prefix hr-portal/frontend test -- src/components/performance/calibration src/components/performance/PerformanceLineTabs.spec.ts src/views/performance/Review.spec.ts --silent` → **10 文件 272 passed**。涵盖精确 scope 参数、matrix/report 路由、403 不回退、身份／范围迟到响应隔离、三页签同分隔线及白卡内提示顺序、allowComments=false。首次联合回归有 1 项旧 taskPeople 调用断言失败，已更新为校准 members scope 合同后复验通过。
- 本地真实 Vue＋隔离浏览器＋受控 API：40 人长列表，强制分布提示与页签同白卡，提示底 y276／页签顶 y292；滚动 400/800/1400px 后左右分隔线均 y52、偏差 0，页签可点击，成员表头 y85.67 位于页签底 y65 下方。真实矩阵及统计可切换，仅请求带 scope_key 的校准 people 数据；统计滚动后分隔线偏差 0，最终无 report-note 请求和评论按钮。短矩阵本身不够长时不强制产生吸顶，保持正常文档流。
- UI 规则：4 个修改 Vue 文件 **0 违规**。无数据库迁移、后端改动、生产写入或生产发布；生产页面当前诊断浏览器未登录，真实生产 JWT／SQL／发布后验收 **not-run**。历史 T02/T05/T06 的 PG 阻塞状态不变。最终 `npm --prefix hr-portal/frontend run build` → **vue-tsc 与 Vite 通过，3909 模块、42.99s**；仅既有 VueUse PURE 注释告警。`git diff --check` 通过，仅换行提示。

### F05 完成逾期策略与全局警告弹窗增量（2026-11-27）

- 用户确认：已经逾期的任务允许执行“完成校准”；尚未开始继续遵循现有工作台空态／无入口，不允许预检绕过开始时间。该规则只调整完成标记，不改变逾期后的校准结果编辑／正式提交时间窗。
- 普通确认沿既有`PerformanceConfirmDialog`的`calibration-completion`变体显示全局橙色警告图标；正文删除固定任务范围说明，必要时显示缺结果及SOFT建议分布。HARD违规仍由原UiDialogShell阻断，只有“继续校准”；不改变分布策略。
- 后端预检／确认时间政策去除结束时间阻断、保留开始时间阻断；工作台原始`can_complete`同步允许逾期范围打开完成入口。只读授权、范围授权、scope版本冲突、HARD规则事务内重查均保留。没有新增迁移／API，不放宽结果提交端的时间策略。
- 验收：后端校准工作区与共享结果 **27 passed**；前端校准完成、单任务及公共确认弹窗 **33 passed**；UI规则检查校准完成组件0违规，`git diff --check`通过。全局PerformanceConfirmDialog自身含有的旧硬编码色值使其独立规则检查报告10项既有违规，本次未触碰这些样式。`npm run build` → **vue-tsc与Vite通过，3906模块，52.56s，exit0**，仅既有VueUse PURE注释告警。未执行真实数据库／浏览器／生产验收，不部署。

## F07 校准公共能力补齐（2026-11-30）

- 授权：用户要求完成专项评估列出的全部修复，覆盖单任务、多任务具体任务和全部被校准人。沿已确认蓝图v1及现有页面，不新增页面或评分引擎；本次不提交、推送、部署、操作生产或发送通知。
- 共享合同：GET `/performance/review/calibration-analysis/{analysis_kind}`；`cycle_id`、`scope_keys`（合法scope key的JSON非空数组）必填。kind为matrix/matrix-members/statistics/comparison/statistics-members/comparison-members/members/filter-options；matrix-members携带matrix_level/matrix_rating及可选matrix_bu（空串为空BU），矩阵追加indicators/indicatorKey/indicatorLabel用于动态切换；指标、分组、历史、钻取、分页、排序沿现有公共分析参数，`filters`沿公共成员筛选JSON合同，filter-options支持key/keyword。服务端重新验证当前身份的每个scope，任一失效整次拒绝、不回退全量；按项目去重成员，仅取有效任务与当前项目冻结成员快照交集。历史侧独立解析该身份历史周期合法校准范围；无资格不扩大权限。返回沿公共矩阵、报表、对比、ProjectMemberPage及筛选候选DTO；成员追加真实task_id/node_id/phase_id/scope_key和can_view_detail。非法范围404、无资格403、非法参数422、量表或重复成员冲突409沿既有规则。
- 数据真源：复用服务端正式有效结果、冻结量表与公共聚合/筛选/钻取函数。评级保留完整配置、标识、顺序与颜色，零值不删档；双轴各自量表；部门/团队/序列层级、BU、热区与自评/历史沿公共口径。筛选先于统计、计数、排序、分页，钻取复验相同范围及筛选，不使用管理全量接口或前端裁剪作为权限边界。
- [x] CR-014-F07-T01 后端范围分析与筛选闭环。允许projects_router.py、calibration_workspace_service.py及现有calibration_workspace/management_scope/projects/member_filters测试；禁止模型、迁移、评分算法及完成服务。Given合法/伪造/撤销/跨身份scope，When读取分析、筛选和钻取，Then完整量表、计数一致、详情任务正确、历史独立鉴权、拒绝不回退。运行定向pytest及扩大相关回归；无真实PG不得提升历史PG任务状态。
- [x] CR-014-F07-T02 前端详情与筛选接入。允许校准Workspace/ScopeContent/SingleTask/AllPeople、ProjectMemberListPanel、PerformanceReviewContent、PerformanceMemberFilter/Value/Presets及既有spec，必要共享Ui壳可选合同由主线程审查；api/performanceCalibration.ts、CalibrationScopeAnalysis和主Review由主线程持有，禁止并行修改。补齐全屏/抽屉层级、真实点击、合法详情标记、scope筛选候选，不走管理候选/预设接口；原普通入口默认不变。独立实现PNG：ui-blueprints/CR-014-F07-T02-member-detail-implemented.png。
- [x] CR-014-F07-T03 公共分析适配与联合验收。主线程维护api/performanceCalibration.ts、CalibrationScopeAnalysis、共享分析必要扩展及既有测试，删除校准前端简化聚合的正式使用。补齐完整量表、分析钻取→原详情、筛选、层级、BU、自评/历史与热区；成员真实任务ID不得由root/id猜测。Given切范围/身份/筛选，When旧响应返回，Then不覆盖新范围；空/错/权限明确且不放假数据。独立实现PNG：ui-blueprints/CR-014-F07-T03-analysis-implemented.png。执行Vitest、pytest、vue-tsc+Vite、修改Vue UI检查、diff检查及真实Vue受控API浏览器；真实JWT/PG/生产单列not-run。
- 共享文件串行集成；不新建脚本、报告或测试文档，仅更新既有规格和测试。停止仅撤回F07增量，不回滚无关代码和历史数据。只有主线程完成代码、测试及UI证据核验后勾选，阻塞项如实记录。

### F07 实现与验收证据（2026-11-30）

- 后端：新增 `/review/calibration-analysis/{kind}` 与 `analysis_scope`/`history_analysis_scope`/`filtered_analysis_scope`，复用公共聚合、成员筛选和名单投影；默认公共DTO不变，校准分析追加完整量表与真实任务上下文。定向 `pytest tests/test_performance_calibration_workspace.py tests/test_performance_member_filters.py tests/test_performance_management_scope.py` → **147 passed、1 既有 python_multipart 弃用警告、55.23s**（SQLite/ASGI，非真实PostgreSQL）。覆盖完整量表零值、不同X/Y量表、多指标、BU含空串、自评/历史、筛选先于计数/分页、矩阵/统计/对比钻取、撤销授权、跨项目重复成员409、伪造scope拒绝不经管理全量。
- 前端：校准三入口统一 `scopeMembers`/`scopeFilterOptions`/分析provider；成员列表真实点击保留服务端 `task_id`，`can_view_detail=false` 拒绝；“全部被校准人”不再前端全分页聚合。全屏覆盖选择器提高特异性后低于详情抽屉，未调整全局层级。删除已被公共分析链替代的 `calibrationScopeAnalysis.ts`。
- 自动化：`npm --prefix hr-portal/frontend test -- src/components/performance/calibration src/components/performance/ProjectPerformanceMatrix.spec.ts src/components/performance/ProjectStatisticsReportPanel.spec.ts src/components/performance/PerformanceMemberFilter.spec.ts src/components/performance/ProjectMemberListPanel.spec.ts` → **11 文件 131 passed**；另 `PerformanceCalibrationWorkspace.spec.ts + Review.spec.ts + ProjectPerformanceMatrix.spec.ts` → **223 passed**（含单、多任务及全部人员真实公共列表点击、迟到响应隔离、筛选透传）。UI 规则检查改动Vue **0 违规**；`git diff --check` 无空白错误（仅CRLF提示）。
- 构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc + Vite 通过，3976 模块，1m22s，exit 0**；仅既有 VueUse PURE 注释告警。
- 实际Vue浏览器（受控API夹具、1440×900）：全屏工作区 overlay `z-index:100`、详情抽屉 `2200`，点击具体任务成员行后抽屉可见且内容为原绩效评估详情，pageerror=0 → `ui-blueprints/CR-014-F07-T02-member-detail-implemented.png`；矩阵完整渲染 S/A/B/C/D 五档（零人数档保留），评估维度选择器正确显示「绩效评级」，pageerror=0 → `ui-blueprints/CR-014-F07-T03-analysis-implemented.png`。
- 未执行（not-run）：真实登录JWT→API→PostgreSQL回读、生产部署与真实通知；完整前端/后端全量套件仅运行上述定向范围。本次未提交、推送或部署。
- 协作边界：同一工作区并行存在 CR-016 筛选全入口增量，本卡保留其全部改动未回退，仅合并恢复 `performanceFilterTypes.ts` 原有导出以解除构建失败。

### 单任务校准页头 DOM 对齐（2026-12-02，T04/T05 前端增量）

- 用户确认「待校准：N 人」是标题下方说明，不是标题标签。单任务直接工作区按实采 DOM（`ev_64ab4d815543715b7861539bdaf308f186f575ddcbd5669d7e5f452f8a405b42`）排列「校准范围／截止时间／待校准人数」；完成后标题旁有独立「已校准」标签，说明保留并显示 0 人。未完成时人数取现有 `pending_member_count`，范围取 `scope_label`，`end_at` 复用北京时间格式化到分钟。
- 复用 `UiTag`、现有页头插槽和完成态／说明 token；单任务的说明插槽替代默认截止时间，避免显示两次。完成写入、权限、数据库与接口合同不变；不新增页面或独立蓝图，不提升 T05/T06 整体验收状态。

- 竖线补采：对同一已完成任务的成员列表页签，只读 Chrome CDP DOM/CSS 核对两条分隔线；说明行及竖线 `padding: 0`，竖线 `margin: 0 8px`、`height: 0.9em`（基准字号 14px）、`border-left: 1px solid rgba(31, 35, 41, 0.15)`；DPR 1.5 的实际几何为 0.6667 × 12.59375 CSS px。仅调整 `CalibrationSingleTask.vue` 的说明行和竖线样式，沿用现有 token。不改状态、人数或提交。
- 用隔离 Chrome（DPR 1.5）载入本地实际样式与 token 的最小 DOM 夹具，两条竖线的几何、颜色、间距及内边距均匹配。未刷新或写入飞书页面，未部署。

- 后续用户确认：单任务及多任务校准首页标题下方，已到期（含恰好到期）或剩余超过 36 小时时显示完整北京时间 `YYYY-MM-DD HH:mm（GMT+8）`；未到期且剩余不超过 36 小时时显示 `X 小时 Y 分钟后`。校准表格与任务侧栏保留原格式，页头状态标签和待校准人数不变。与其他评估环节共用规则，验收见 [CR-007「评估页头到期时间格式统一」](CR-007-frontend-cycle-navigation.md#评估页头到期时间格式统一2026-12-02)。

### T04/T05 分布规则来源与展示分组修复（2026-12-04）

- 用户确认修复：当节点选择「统一配置规则」时，来源校准规则里保存的分布不得覆盖节点统一规则。生产只读核对为统一规则有 1 条强制与 3 条建议条件，实际任务接口仅返回来源规则里的强制条件；该来源数据最初如何写入未证实，不做历史数据清理。共享 `distribution_summary` 按模式选取；缺省按 `UNIFIED`，`BY_CALIBRATION_SCOPE` 保留原来源匹配及缺省回退。同一服务供提示、完成与授权分布摘要复用，响应合同、人数门槛、取整、权限、HARD 阻断与 SOFT 只提示均不变。
- 条件分组：单任务和多任务工作区顶部的强制／建议分区分别按响应中的规则条目显示一次标题，各等级条件逐行保留自身公式、当前／目标人数及状态；分别配置的规则不因同名合并。完成弹窗继续只展示不符合的条件。沿既有蓝图 v1，不新开页面、不新增数据表或迁移、不改生产。回撤仅限本次代码增量，不撤销历史任务、证据或设置。
- 后端：`pytest test_performance_calibration_workspace.py test_performance_projects.py test_performance_shared_results.py -q --tb=short -k 'calibration or distribution'` → **333 passed，2 skipped**（不计通过），覆盖统一模式忽略已保存的专属规则、1 HARD＋3 SOFT 同一响应、建议不阻断及范围模式原行为。项目＋工作区两文件扩大回归 **1333 passed，5 skipped，3 failed**；用改前的分布函数在同一工作区复跑仍出现相同 3 项（360 编辑权限 2 项、管理抽屉夹具缺 `status` 1 项），未改动这些业务。
- 前端：`npm --prefix hr-portal/frontend test -- src/components/performance/PerformanceDistributionTips.spec.ts src/components/performance/calibration src/views/performance/Review.spec.ts --cache=false --silent` → **10 文件 282 passed**；`npm --prefix hr-portal/frontend run build` 通过，UI 规则检查 0 违规。隔离 Chrome 用真实 Vue 组件和合成数据核对一个标题三行、状态独立、弹窗仅违规、展开收起及 400px 无水平溢出；[实现截图](../ui-blueprints/CR-014-T04-implemented-distribution-grouping.png)。适用 Spec012 通用 N000/N00 检查，无数仓或 UCP 专属改动。
- 生产复验、真实 PostgreSQL 及部署未执行；不提升 T05/T06 历史整体验收状态。

## 验收记录

2026-11-22，本地代码开发与前端验收完成，真实PostgreSQL迁移／并发尚未验收，未发布。

### 实现文件与链路

- 后端：新增 `app/performance/calibration_workspace_service.py`，修改 `calibration_completion_service.py`、`calibration_service.py`、`models.py`、`projects_router.py`、`reviewer_360_task_service.py`；新增 `tests/test_performance_calibration_workspace.py` 和迁移 `0322_pm_calibration_rule_completion.py`。
- 前端：新增 `api/performanceCalibration.ts`、`components/performance/calibration/` 下首页、侧栏、范围、工作区、完成、分析、全部人员组件及相应用例；修改 `Review.vue/spec.ts`、原API上下文类型、RuleSummary、ProjectMemberListPanel、公共报表示例开关、UiDialogShell和tokens。Review移除旧阶段级完成UI，scope接口由专属API适配。
- 完成标记写入 `performance_node_tasks.calibration_rule_completions`（nullable JSONB）；物理答案与正式结果不复制。原完成字段保留ANY终评锁，ALL前置通过明确helper核对规则责任。
- 页面沿 `/performance/review`，query `calibration_open/calibration_scope/calibration_tab/calibration_filter`；全部人员只从合法scope成员接口逐页取齐后按项目＋员工去重，无批量完成。任何后页失败不返回伪全量；身份／周期旧请求隔离。
- 分析复用原矩阵／统计组件，从合法API成员做只读派生；缺失自评／历史字段显示明确原因，不虚构数据，关闭该场景的示例入口。原报表内部已有高级筛选等能力边界保持，不宣称外部系统全部分析子交互均被复刻。

### 已通过

- 后端实施代理最终报告：四文件全量 **1169 passed、5 skipped、1条既有multipart弃用提示**。新增专项文件包含14项，用真实SQLite与ASGI覆盖列表→预检→确认→重开、规则独立完成、ANY锁／ALL前置、合法范围分页、授权父链来源／只读保护、legacy、新成员重开、事务失败回滚、迁移历史保护。跳过项不记通过。
- 主线程最终联合命令：`npm --prefix hr-portal/frontend test -- src/views/performance/Review.spec.ts src/components/performance/calibration src/components/performance/ProjectStatisticsReportPanel.spec.ts src/components/performance/PerformanceCalibrationRuleSummary.spec.ts src/components/performance/ProjectMemberListPanel.spec.ts src/components/ui/UiDialogShell.spec.ts` → **10文件206 passed**。包含范围参数、四状态、真实范围触发点击／键盘、返回恢复、身份竞态、完成版本冲突、全部人员去重与跨项目详情。既有jsdom window.scrollTo与个别stub警告不影响通过。
- 组件owner后续收尾定向：8文件30 passed，覆盖header-start公共插槽、嵌套Escape及busy防退出等；不得与联合数直接相加当去重总数。
- 最终 `npm --prefix hr-portal/frontend run build` → **vue-tsc与Vite通过，3827模块，40.02s**；仅既有VueUse PURE注释提示。先前测试夹具缺必填profile字段造成的构建失败已补齐后复验，不冒称首次即通过。
- 实际Vite 5173＋隔离Chrome、受控API夹具：两项目四任务、四状态、同款空态、范围进入全屏、成员scope参数、强制阻断、确认仅s2、其他规则保持overdue、嵌套Escape不关全屏、400px无页面横溢、pageerror=0。确认payload实录形如 `{node_id:'calibration',scope_key:'s2',phase_id:'p1',scope_version:'v1'}`。
- 补充实际页面验证：矩阵从scope数据渲染，report tab渲染无示例，全部人员正常显示结果，伪造scope显示拒绝，500加载失败提示可见，pageerror=0。测试定位角色曾误用button导致超时，修正为tab后通过，不属于产品失败。
- 实现截图（实际Vue＋受控API，不是HTML计划图）：`ui-blueprints/CR-014-T03-implemented-calibration-home.png`、`CR-014-T03-implemented-calibration-empty.png`、`CR-014-T04-implemented-calibration-workspace.png`、`CR-014-T05-implemented-calibration-completion.png`。主线程已查看全屏截图核对返回／时间／侧栏同行／灰底白成员区。
- `git diff --check`通过；本轮测试对根 `.vite/vitest/results.json` 的副作用已恢复原内容，既有临时文件保留。

### 迁移与未完成验收

- 唯一Alembic head：`0322_pm_calibration_completion`，down_revision=`0321_pm_pre_lock_adjustment`。离线PostgreSQL upgrade SQL已检查为仅新增nullable JSONB；有规则完成历史时拒绝有损downgrade，单测通过。
- **blocked**：真实隔离PostgreSQL upgrade/downgrade/upgrade、事务锁并发与真实前后端→PG→重开。本机127.0.0.1:5432不可连接，Docker daemon不可用；没有访问生产或借用非隔离数据库。SQLite回读与夹具浏览器不能替代这部分。
- 未执行：生产登录／真实飞书送达、commit、push、部署。发布前需在获准隔离PG完成迁移及并发验收，再通过常规开发版本推送部署；不在生产现场打补丁。
- T02/T05/T06因PG相关验收未完成保持未勾选，含义是代码已交付但整体验收有环境阻塞，不是尚未实现这些功能。

### UI合规自检

已阅读Spec012 ui-interaction与guardrails，应用通用N00规则，不涉及数仓专属页面、UCP或可视化建模。复用现有布局、token、表格、popover、DialogShell、成员／评级／评估率与空态资源；未新增业务菜单／权限中心或平行引擎。实现PNG与本版蓝图已关联，真实PG限制如上。
