# PM-001 原子任务：绩效角色、授权范围与动态身份规则

> 仅在对应规格和 UI 蓝图（如涉及 UI）确认后实施。任务完成必须有迁移、测试和审计证据。

- [x] PM-001-T01 建立绩效账号、静态角色和权限持久化模型
  - 前置任务：无。
  - 功能范围：设计并迁移绩效超级管理员、绩效管理员、绩效内部角色、权限和授权范围的数据模型；初始化唯一超级管理员账号。
  - 不修改范围：不实现周期、评价、校准或申诉业务页面。
  - UI 要求：如提供账号管理页面，先确认蓝图；否则仅实现受控初始化与后端管理契约。
  - 测试要求：迁移升级/回滚、唯一性、密码安全、超级管理员仅可管理绩效管理员账号。
  - 验收标准：超级管理员无法获得或调用其他绩效业务操作权限。

- [x] PM-001-T02 实现独立绩效管理员认证与绩效访问上下文
  - 前置任务：PM-001-T01。
  - 功能范围：支持独立用户名/密码登录、绩效管理员身份识别、HR Portal 用户入口权限与绩效内部角色的统一访问上下文。
  - 不修改范围：不实现飞书 SSO 和完整员工身份映射。
  - 测试要求：正确登录、错误密码、停用账号、Portal 无入口权限、独立账号越权访问。
  - 验收标准：后端 API 以访问上下文而非前端菜单判断权限。
  - 2026-12-17 T02/T03、CR-022 独立授权：移除 Portal 菜单对请求、预览、切换身份、异步催办的补权。项目设置使用内部角色权限和周期快照核对管理员工号，范围不用于前台数据授权。无表结构变更、无授权迁移，未删除旧菜单。
  - 本地证据：pytest（auth_context、feishu_sso、member_reminders、projects、cycles 定向）114 通过、1 警告；`test_internal_admin_and_configured_project_admin` 用 FastAPI、SQLite 和模拟飞书验证有/无 Portal、指定项目 200、同周期其他角色项目/无快照项目 403、停用角色及移除工号即时撤权。Vitest 后台入口、应用切换、路由、飞书会话及周期页去重 160 通过，vue-tsc 通过。隔离 Chromium 真实页面配模拟 API：四类管理员从右上角打开新标签，项目管理员只见周期与项目且不能直达角色页，撤权刷新及仅旧菜单拒绝。表格增量 0 违规；整文件 UI 检查 242 处硬编码均命中主线已有行。未验收真实租户、生产权限或部署。
  - PR #172 复核（2026-12-17）：`test_scoped_project_settings_permissions` 经 FastAPI 与 SQLite 验证模拟身份、前台管理视角、越权改授权字段均 403；候选、搜索、预览、冲突和排除遵循库内项目范围和本人回避。普通描述可保存，回读授权不变、员工审计为可信工号。`test_cycle_template_options_are_read_only_and_scoped`、`test_project_manager_reads_only_assigned_project_opening_flag` 验证模板、开关只读并拒绝越权。上述六个绩效测试模块（含 other_settings）定向 383 通过，身份切换控制另 26 通过，两轮共 4 警告、3 项依赖 PostgreSQL 的专项跳过。
  - 隔离分支 Chromium（本机模拟 API）：独立绩效与标签专属 Portal 在存在另一共享账号时均保持发起身份，普通 Portal 管理员可进入，旧菜单不能补权；项目管理员不能直达角色页，项目名称可编辑、范围锁定，仅读取本项目手动开通开关；仅周期管理可打开新建周期并选择模板，撤权刷新退出后台。与 #173 合并前后会话及路由文件一致。合并冲突解决后 Vitest 10 组 306 通过（含项目改名不回传授权字段、交接失败与重放），vue-tsc 通过，UI 与表格复用增量均为 0 违规。

- [x] PM-001-T03 实现周期快照授权输入与动态身份解析框架
  - 前置任务：PM-001-T01。
  - 功能范围：定义锁定前同步/人工调整、锁定后快照、离职状态实时同步的服务契约；解析被评估人、直属/间接上级、HRBP、校准人、360°评估人、项目管理员和申诉处理人的范围。
  - 不修改范围：不创建完整周期管理页面和评价记录。
  - 测试要求：锁定前变化、锁定后组织变化、离职状态更新、汇报链范围、HRBP 范围冻结。
  - 验收标准：原直属上级快照不因后续变化被改写。

- [x] PM-001-T04 实现对象级授权、结果发布转交和审计基础设施
  - 前置任务：PM-001-T02、PM-001-T03。
  - 功能范围：统一校验角色、范围、周期/节点状态和记录状态；支持 HRBP 将具体员工的发布任务转交给任意指定人员并立即生效。
  - 审计要求：记录转交人、接收人、原因、时间、原直属上级、员工、周期和处理前后状态；为校准、申诉、发布和邀请提供统一审计接口。
  - 测试要求：转交后接收人可处理、HRBP 不可直接发布、结果发布不可撤回、越权读写被拒绝。
  - 验收标准：审计可还原每次角色、范围、调整、发布和转交的责任链。

- [x] PM-001-T05 接入后续功能所需的角色规则与回归测试
  - 前置任务：PM-001-T04。
  - 功能范围：将本规格的可见性规则作为后续自评、上级评价、360°、校准、申诉、结果发布和项目考核制的授权验收基线。
  - UI 要求：后续任何新页面均须按 `ui-interaction.md` 先确认蓝图。
  - 测试要求：角色叠加、间接上级汇报链、360°名单可见性、校准调整审计、按人/按角色申诉处理人。
  - 验收标准：后续功能不得绕过 PM-001 的对象级授权服务。

## 授权配置界面增量（2026-10-20）

- [ ] PM-001-T06 授权配置双 Tab 与组件接入
  - 执行依据：用户明确要求直接按文字描述开发，复用高级组件与全局 token；未取得独立可视蓝图确认，不记为蓝图已确认。
  - 范围：既有 `/performance/settings/permissions/authorization` 路由接入专属页面；指定用户授权、按规则授权两个 Tab，工具栏、表格与分页壳；添加弹窗仅展示壳，不执行授权。
  - 复用：`PerformanceLineTabs`、`PerformanceContentSurface`、`PerformanceListToolbar`、`PerformanceManagementTable`、`PerformanceCreateButton`、`PerformanceButton`、`PerformancePermissionButton`、`PerformanceDialogShell`、`PerformanceFormItem`、`PerformanceSearchSelect` 与 `styles/tokens.css`。
  - 修改范围：`PerformanceAuthorizationConfiguration.vue/.spec.ts`、`PerformanceAuthorizationDialog.vue/.spec.ts`、路由中授权配置条目及本功能文档。
  - 禁止范围：不修改角色配置、鉴权、API、数据库、已启动周期快照；不写入模拟授权数据；不覆盖并行任务的路由或其他修改。
  - 契约：指定用户表头为选择用户、授权角色、更新人、最近更新时间、操作（仅编辑）；规则表头为用户范围、授权角色、更新人、最近更新时间、操作（编辑、删除）。搜索词分 Tab 保留；当前列表数据固定为空，不代表后端真实授权为空。导出/编辑/删除提示后续接入；弹窗选项及提交禁用。
  - 测试：Given 默认页面，Then 指定用户 Tab 与对应五列表头；When 切到规则 Tab，Then 展示规则表头和编辑/删除列；When 输入搜索词并切换，Then 各 Tab 独立保留；When 添加，Then 展示对应弹窗壳且不发送授权请求。
  - 已执行：授权配置页面 5 项、弹窗 2 项、角色配置 2 项、共享 Tab 8 项，共 17 项通过。命令：`npm.cmd --prefix hr-portal/frontend run test -- src/views/performance/PerformanceAuthorizationConfiguration.spec.ts src/components/performance/PerformanceAuthorizationDialog.spec.ts src/views/performance/PerformanceRoleConfiguration.spec.ts src/components/performance/PerformanceLineTabs.spec.ts`。
  - 已知基线：额外运行 `PerformanceListToolbar.spec.ts` 的既有断言失败（预期 filter 2 次，实际 1 次），本任务未修改该共享组件或测试。
  - 构建：最终 `npm.cmd --prefix hr-portal/frontend run build` 通过（exit 0）；仅有第三方 `@vueuse/core` 的 Rollup 注释警告。首次构建中的本页测试类型问题已修复，后续构建通过。
  - 待验收：真实应用截图、可视蓝图、权限态验证。现有 9222 浏览器端点无法连接，未取得真实应用截图；未取得完整 UI 证据前不勾选。
  - 后续独立范围：真实列表/查询/导出、授权与规则模型、候选项、弹窗字段及提交、编辑、删除确认/影响提示和后端审计；本任务不声称完整授权功能可用。
  - 2026-11-28 按规则授权增量（用户确认subject范围口径后接通，待数据库验收，仍不勾选）：最新用户决定覆盖本卡历史“仅壳/不改鉴权”边界，限定实现auth-rules CRUD/options/resolve-scope/export、0330迁移及实际角色消费。`auth_rule_service.py`统一预览与实时匹配；`auth_context.py`按可信员工身份合并规则角色（source=rule），不写手工RoleAssignment、不授予Portal入口。`projects_router._opening_role_grants`只为规则来源补充有效角色，并重验当前规则，手工授权撤销不会被旧上下文恢复。角色原功能键/对象权限不变，规则主体集合不是可管理数据集合。支持superior祖先链且防循环；sequenceLevel映射未确认，继续拒绝。字段值源走物理列合同；options缺字段503；匹配失败关闭规则授予但不撤销静态授权。前端规则逻辑拆入`PerformanceAuthRuleDialog.vue`（142行），原用户弹窗93行，表格用ManagementTable columns→UiTable；复用空态SVG、导出、条件编辑器及全局token。
  - 本轮证据：`pytest tests/test_performance_auth_rules.py tests/test_performance_auth_context.py tests/test_performance_user_authorization.py -q --tb=short`：79 passed/3 failed，三项仍为系统管理角色可编辑预期与当前接口400拒绝冲突；本轮未放宽系统角色保护。`pytest tests/test_performance_projects.py -k 'scope or navigation or opening' -q --tb=short`：156 passed/2 skipped。`pytest tests/test_app_identity_switch_control.py tests/test_performance_member_reminders.py tests/test_performance_auth_rules.py -q --tb=short`当次197 passed/1 failed（本地PostgreSQL连接拒绝，未重试；随后又新增5项规则拒绝测试，上述79 passed包含它们）。前端原页面/弹窗13 passed，vue-tsc通过，3处Vue UI检查0违规，完整build通过（44.53s，仅vueuse注释警告）。git diff --check通过。
  - 浏览器证据：本地Vite5174真实页面组件+隔离API fixture，已实际选范围/角色、POST保存、刷新名单、编辑重开保留人员、取消零写入、CSV下载、确认删除后空态，pageErrors=[]；明确不是实际PG后端联调。独立PNG已查看：`../../ui-blueprints/PM-001-T06-rule-empty-implemented-20261128.png`、`PM-001-T06-rule-form-implemented-20261128.png`、`PM-001-T06-rule-saved-implemented-20261128.png`。SQL测试覆盖创建/编辑/删除后下次授权读取、范围变化、角色停用、陈旧规则上下文拒绝、手工权限保留、身份冲突/离职/缺员工/坏规则/源不可用拒绝及151条导出。Docker Desktop不可连接、本地无PG监听，未执行真实PG迁移升降级/实际后端联调/部署；0330离线DDL通过，当前唯一head为并行任务0331（down=0330），未改其内容。REA报告见 ../../rea-extract/REA授权配置-按规则授权-添加规则-DOM与接口提炼与组件复用评估.md。
  - 2026-11-29全屏还原（用户明确批准）：覆盖前次普通DialogShell布局；使用UiFullScreenModal内置UiPageHeader、head右侧保存、无底栏，中间UiSurface白色规则容器。共享AudienceRuleEditor增加默认关闭的authorizationLayout与可配置addGroupLabel，不影响原调用方。3440×1313本地浏览器实测head56px、白色容器(1320,76,800,344)、组(1340,148,760,136)、条件行(1360,198,702,32)、角色块y338，与REA记录一致；默认部门/包含、空值0人、首组删除disabled、添加条件组文案对齐。全局token复用，唯一新增26px添加按钮高度token。45项定向测试通过，UI规则0违规，完整build通过46.50s；Vite真实组件+API fixture验证添加/删除组、人员/角色选择与保存原载荷，pageErrors=[]，1440/390无页面横向溢出。最终截图已查看：../../ui-blueprints/PM-001-T06-rule-fullscreen-implemented-20261129.png。未改后端/数据库、未部署提交推送，不将关键矩形匹配等同于所有状态图像diff验收。详情见ui-interaction本日纠正。

- [ ] PM-001-T07 管理角色停用后删除
  - 前置任务：PM-001-T01、PM-001-T04。
  - 功能范围：在既有管理角色列表的“更多操作”接入删除；启用角色的删除项置灰并提示“需要先停用角色，再进行删除”，仅停用的非系统管理角色允许打开确认弹窗并执行真实删除。
  - 代码交付物：`frontend/src/views/performance/PerformanceRoleConfiguration.vue/.spec.ts`、`frontend/src/api/performance.ts`、`backend/app/performance/role_configuration_router.py`、角色配置后端测试。
  - UI 要求：复用 Element Plus 下拉菜单、全局按钮 token 和 `PerformanceConfirmDialog`；标题“确定删除吗？”，内容“删除后，该角色将从角色管理页面移除”，按钮“保留/删除”；取消、Escape、加载态和错误态保持全局弹窗行为。涉及既有页面小范围交互，不新增页面蓝图；关联 PM-001 `ui-interaction.md` 与 Spec 012 N0001-N0005/N0008 危险操作检查。
  - API/权限：状态更新 `PATCH /api/v1/performance/permission-settings/roles/{role_id}/status`，删除 `DELETE /api/v1/performance/permission-settings/roles/{role_id}`；均要求 `performance.authorization.manage`，删除仅接受 `MANAGEMENT`、非系统且已停用角色；有授权关联时返回 409，资源不存在 404，状态/角色类型不合法 400。
  - 审计：状态启用/停用和物理删除分别写入 `PERFORMANCE_ROLE_ACTIVATED`、`PERFORMANCE_ROLE_DEACTIVATED`、`PERFORMANCE_ROLE_DELETED`；删除与审计在同一事务提交。
  - 测试要求：后端覆盖状态切换、启用删除拒绝、系统/评估角色删除拒绝、授权关联冲突、停用角色删除和权限门禁；前端覆盖启用置灰提示、停用后可删除、确认/保留和列表刷新；运行定向测试与前端构建。
  - 验收标准：启用角色不能删除且用户能看到先停用提示；停用自定义管理角色确认删除后列表移除；刷新列表不会恢复已删除角色；系统/评估角色不可删除；失败时弹窗可关闭且不会误删。
  - 完成定义：开发、UI 合规、测试和独立 PNG 验收证据齐全后才勾选。

## 任务依赖

```text
PM-001-T01 -> PM-001-T02
PM-001-T01 -> PM-001-T03
PM-001-T02 + PM-001-T03 -> PM-001-T04 -> PM-001-T05
```

## PM-001-T08 项目数据管理身份与真实来源统一

- [x] PM-001-T08：项目只选PROJECT_ADMIN/HRBP。用户确认项目管理员来自项目编辑administrators，HRBP来自所属周期HRBP权限管理PerformanceHrbpPermission，不增加自定义角色选项。
  - Required reading：Spec002入口/权限基线/PM001规格矩阵、PM003项目规格交互、Spec012通用UI门禁、execution-contract/task-card-template/acceptance-evidence、projects_router/auth_context/seed/role_configuration及现有项目测试。
  - Allowed：backend/app/performance/projects_router.py、backend/tests/test_performance_projects.py、PM001 spec/atomic-tasks。串行局部编辑，保留其他会话工作树；不新建脚本/报告/测试文档。
  - Contracts：沿用data_managers枚举（缺失默认HRBP，空数组不授权）、administrators现有姓名名单、周期HRBP人员/组织路径/不可见人员、最新项目成员快照；performance.project_admin/performance.hrbp内置管理角色启用态及function_permission_keys决定功能权限。项目勾选、人员来源和角色功能权限取交集，双角色合法范围取并集。cycle.manage管理员全局权限维持原边界。
  - Scope：进度performance.frontend.progress；成员列表/矩阵/周期统计performance.frontend.data-view；总览项目入口取上述已授权功能并集，仅有data-view时仍可发现项目但不返回进度。直连接口与列表统一。HRBP子部门按完整路径匹配，不可见人员在计数、分页、聚合前排除。次请求读取最新配置以兑现撤权。
  - Non-scope：项目配置、结果发布、催办、评价任务、授权配置壳、自定义角色授予、其他评估执行人；不宣称所有角色均完成。不做迁移、生产、快照重写或姓名到员工号迁移。
  - UI/API：无新页面/蓝图，既有响应契约与403/404拒绝语义；勾选回填沿用PM003-F01修复。后台读取角色数据库，不接受客户端身份声明。
  - Tests：允许/拒绝与单选/双选/空、撤权、角色停用/关闭功能、跨周期/越范围、不可见与子部门、管理员例外；现有项目后端回归和前端页面回归。真实API/SQL未运行不得记通过。
  - Stop：仅撤销本任务局部差异，不整包回滚。本卡限定后端数据读取闭环已完成，其他角色/动作不随本卡完成。

  - 已实现：统一项目data_managers、项目维护名单、周期HRBP范围和内置角色功能权限判断，覆盖总览/进度、成员列表、矩阵/周期统计。双来源合法范围并集，静态PROJECT授权不能替代项目勾选与人员来源；计数/分页/聚合前过滤HRBP范围。
  - 普通后端回归：backend目录 `.venv/Scripts/python.exe -m pytest tests/test_performance_projects.py tests/test_performance_auth_context.py tests/test_performance_role_configuration.py tests/test_performance_subject_visibility.py -q --tb=short`，285通过4个显式数据库项跳过；既有python_multipart弃用提示。
  - 独立真实SQL/API：backend目录 `DB_HOST=127.0.0.1 RUN_PERFORMANCE_DB_TEST=1 .venv/Scripts/python.exe -m pytest tests/test_performance_projects.py -k project_data_managers_isolated -q --tb=short`，1通过。认证访问上下文用依赖覆盖，可信员工映射/角色/周期/项目/成员/权限查询真实执行PostgreSQL；PATCH项目勾选→SQL读回→GET成员分页/矩阵/统计/总览，4人项目管理员切HRBP为2人；角色关闭数据功能后403/404、停用后总览不可见、调整组织范围/删除HRBP记录后即时撤权。使用隔离schema、隔离序列和外层事务，回滚后确认schema不存在；无生产/公共业务数据写入。
  - SQL环境限制：本地public仍缺既有template_ids/phase_id，首次验收在phase_id查询失败后回滚；后续仅在临时schema中补齐这两个既有模型列，再验收通过。未运行公共库迁移，不能据此宣称生产数据库已具备前置结构。
  - 前端回归：`npm --prefix ../frontend run test -- src/views/performance/PerformanceProjectSettingsPage.spec.ts src/views/performance/ProjectManagement.spec.ts src/components/performance/ProjectPerformanceMatrix.spec.ts`，3文件27通过；PM003-F01先前构建通过，T08本身无前端业务样式新增。目标git diff --check通过。
  - 验收状态：T08限定后端读取闭环完成，代码/单元/实际API-SQL及最终复核通过。未执行真实用户登录浏览器/生产验收，不代表所有绩效角色动作完成；本轮未提交推送或部署。PM003-F01视觉待验收标记不变。
  - 其他角色已核查但未纳入：员工/实线上级/校准人在当前项目任务链有实际授权；自定义管理角色function_permission_keys到通用permission_codes转换及人员授予配置仍未闭环；虚线上级/360评估人/指标评价人当前项目启动任务生成链未完整覆盖。不以角色目录或基础授权服务存在视为业务已完成，后续按独立任务接入。

  - 最终复核修复两项：周期管理员成员字段按真实actor解析，不冒充每行成员本人；仅data-view无progress仍可从总览发现项目，completion_nodes为空防止进度泄漏。独立SQL/API专项增加管理员入职日期可见、仅数据权限项目可发现/进度不返回的断言后再次1通过；普通后端整合285通过4跳过。无其他指定读取路径的已确认越权/人员范围泄漏。
  - 2026-12-07 HRBP 来源增量：重点关注、人员组维护和对象授权只认周期设置；移除花名册/动态指派兜底，保留独立管理员、上级和任务权限。`test_performance_management_scope.py` 用隔离 SQLite 验证对象授权的组织、个人/全局排除、跨周期、多 HRBP 和下一请求撤权；`test_performance_object_authorization.py`、`test_performance_snapshot_service.py` 覆盖人员组、重点关注与保留的独立身份。本次未做 PostgreSQL、真实登录及生产验收。
  - 2026-12-08 人员组成员接口：GET／POST／PATCH 按对象授权返回名单，周期管理员保留完整历史名单；项目组 PATCH 对新增成员复用 POST 的关联项目最新成员快照校验，不清理存量成员。重放至 `5d0c0fbd` 后保留主线已有的新增、删除、画像和审计逻辑。对象授权及共享结果定向回归 70 项通过，覆盖撤权、范围内分页、限范围追加响应、项目外拒绝且不落审计。未做真实登录或 PostgreSQL 验收。
  - PR #25 评审回归：无具名视角且具 `performance.cycles.manage` 的独立绩效管理员（`SYSTEM_ACCOUNT`）恢复人员组成员 GET（含手动组、项目规则组和周期规则组），维持规则型周期组仅移除（DELETE／PATCH）、系统账号不能写手动组、规则组不能追加、项目组受原写权限保护。手动组 PATCH 将明确提交的快照外存量成员按提交顺序保存，省略的范围外存量仍保留，新人仍须在原候选范围。具名 HRBP／项目管理员请求禁用后台旁路，只用已选角色和可信员工范围，指定项目时再收窄；拒绝不写入、不落审计。隔离后端定向回归（`python -m pytest tests/test_performance_object_authorization.py tests/test_performance_focus_groups.py tests/test_performance_auth_context.py tests/test_performance_management_scope.py -p no:cacheprovider -q --tb=short`）：134 通过，1 项需显式启用的 PostgreSQL 验收未运行。未做真实登录、部署或生产验收。

## PM-001-T09 指定用户角色授予/撤销与任务授权权限闭环（2026-11-04）

- [ ] PM-001-T09（进行中，用户明确批准）
  - 目标：原角色页增加“评估任务授权/转交”“校准任务授权”；指定用户授权可保存、重新读取/编辑、撤销，任务授权接口消费真实角色权限，撤权下次请求生效。
  - 阅读/复用：002基线、PM001规格/矩阵/交互/T06/T08、ADR001、012 UI门禁/N000/N00、execution-contract/task-card-template/acceptance-evidence；PerformanceRole/RoleAssignment/IdentityLink、原角色API、真实任务授权/审计链、共享选择器/弹窗/表格。
  - 修改：performance/role_configuration_router.py、projects_router.py、seed.py；frontend api/performance.ts及其已有JS镜像、原角色树/角色编辑页/授权配置页/授权弹窗和对应测试；本目录spec/ui-interaction/atomic-tasks。允许新增performance/user_authorization.py和tests/test_performance_user_authorization.py。共享文件串行局部编辑，保留既有未提交改动。
  - 合同：本轮仅指定已启用且有可信IdentityLink的Portal用户，授予非系统MANAGEMENT角色；不授予系统管理员/评估角色，不按姓名匹配、不创建账号或入口权。使用既有PORTAL_USER/GLOBAL作用域；GLOBAL是显式角色授权范围，不改周期人员或任务快照。批量添加只增选中角色；编辑/撤销仅作用于该用户的自定义GLOBAL管理角色，不改系统/ORG/PROJECT授权。撤销置is_active=false保留行和审计。角色停用/去掉权限键/撤销分配在下一请求失效。
  - API：原角色router下 /user-authorizations（GET分页搜索/POST添加）、/user-authorizations/options（GET可信用户及角色候选）、/user-authorizations/{user_id}（PUT替换本入口角色/DELETE撤销）；均要求performance.authorization.manage；参数422、未知404、角色或身份不可用409、无权403。用户行锁串行化同一人的添加/编辑/撤销，批量失败整事务无半写，审计同事务。
  - 权限：performance.frontend.authorize-evaluation-tasks / performance.frontend.authorize-calibration-tasks 分开判断；管理者代操作不得借progress扩权。原任务处理人/有效转交人/获准校准再授权沿既有对象规则，不因新建管理角色改变其流程身份。现有cycle管理员全局路径保持；新增自定义角色GLOBAL授权按显式功能点裁决，不自动给配置/评分/其他数据读取权。
  - UI：既有页面及两字段弹窗增量，无新增页面/信息架构；指定用户真实列表/搜索/分页/添加/编辑/确认撤销/错误重试；规则Tab保持未接入。选人/角色多选复用SearchSelect；提交失败不关闭、不伪成功；关闭清理旧异步结果。用户本轮要求DOM/API为主证据，不以截图替代接口与授权验证。
  - 测试：Given自定义角色含一种权限，When授予有效用户/保存读回/撤销，Then另一权限不放行、撤销后403且快照/答案不变；无权/停用/伪造/重复/失效身份拒绝；前端保存payload/失败保留/重开回显/撤销刷新。真实PG/API、DOM、定向测试和build分别记，不运行不得勾选。
  - 不做：规则授权、系统角色改权、人员来源接管、生产、提交推送；不改数据库模型/旧迁移，不批量授权存量角色。停止方式仅撤销本卡局部差异，不整包回滚。

  - 2026-12-09 单人授权对齐（覆盖本卡对应首轮限制）：保留原入口和 POST 写入 DTO；复用规则授权的全屏头部，人员仅单选、输入才搜索、选中收起，角色继续多选。候选查询按姓名/工号检索有效绑定用户，空关键词不出人员；既有授权配置权限即可授予启用的内置绩效管理员。列表、导出、编辑和撤销同一角色范围；不开放其他系统角色或规则授权，不迁移、不操作飞书或生产。
  - 后端证据：在 backend 运行 `.venv/Scripts/python.exe -m pytest tests/test_performance_user_authorization.py -q --tb=short -p no:cacheprovider`，最终人员 SQL 投影版本 37 passed、3 failed。三个失败与改动前一致：角色目录 PATCH 测试预期可编辑绩效管理员、项目管理员和 HRBP，实际返回 400「系统角色不可编辑」；本轮未修改该边界。限定本次授权成功/拒绝路径 11 passed，隔离 FastAPI + SQLite 覆盖关键词与同名工号、可授予/不可授予、保存回读、撤销审计、无权拒绝和保留独立账号及其他范围。
  - 前端证据：授权弹窗、共享选择器 `vitest run --maxWorkers=1 --minWorkers=1` 定向 29 passed，扩至人员选择器相关的 9 个测试文件 172 passed；改动的 4 个 Vue 文件 UI 规则检查 0 违规；`vue-tsc --noEmit` 和 Vite 临时目录构建均 exit 0。另一次运行中相邻模板工作流的使用提示测试未找到 `.usage-banner`，未单独确认改动前基线，本卡未修改该页面。
  - 浏览器证据：本地构建的 `/performance/settings/permissions/authorization`（1440×900、隔离 API）实测：全屏、空词不搜索，两次按工号选同名人员只保留最后一人，选择后仅收起下拉；评估角色置灰、管理角色可多选；仅一次 POST，载荷为单个 `user_id` 和两个 `role_ids`，列表回读后打开编辑锁定人员并回显两角色，无页面异常。已查看[实现截图](../../ui-blueprints/PM-001-T09-single-user-authorization-implemented-20261209.png)。浏览器模拟 API 与 SQLite 实际 SQL 分开验收，不代表真实登录、PostgreSQL 或生产验收；无迁移、未推送或部署，T09 整卡保留未勾选。
  - 2026-12-09 审查修复：候选和写入共用规范身份解析，冲突账号不能获权；完整工号优先并支持续查。PUT 才要求版本，过期编辑返回 409 且不写授权或审计；撤销只锁分配行，新增和编辑在提交前构造响应。添加和编辑都显示工号，窄屏保留人员标签，共享全屏壳接管键盘焦点。
  - 修复版验证：授权 API 42 passed、3 failed，仍为上文三个系统角色目录基线失败。隔离 FastAPI + SQLite 通过身份冲突、分页、过期编辑、保存回读回归；撤销锁范围只做 PostgreSQL 方言编译验证。授权弹窗和共享选择器 31 passed，类型检查通过，`check:ui-diff -- origin/main` 检查 7 个变更文件、0 新增违规，Vite 构建成功。
  - 修复版浏览器：Chromium（390×844，隔离 API）验证焦点进入/返回、Shift+Tab、Esc 分层、加载下一页、输入长关键词时保留已选工号，以及编辑带版本收到 409 后保留表单；无页面异常。已查看[窄屏实现截图](../../ui-blueprints/PM-001-T09-single-user-authorization-review-fixes-20261209.png)。未做真实 PostgreSQL 并发、生产登录或部署验收，T09 整卡仍未勾选。
  - 2026-12-09 白色容器对齐：飞书只读实测「选择用户」「授权角色」同处一张白卡，卡宽 800px、距页头 20px、内边距 20px、圆角 8px。添加/编辑复用规则授权所用的 `UiSurface` 和既有 token，不改接口及权限。授权弹窗 8 项回归通过，UI 门禁无新增违规，Vite 构建通过。Chromium（隔离 API）实测 1280px 下卡宽 800px、390px 下卡宽 350px，均无横向溢出，角色下拉可用键盘打开和关闭；已查看[桌面实现截图](../../ui-blueprints/PM-001-T09-single-user-authorization-white-surface-20261209.png)。
  - 2026-12-11 标签对齐：原位置、全屏壳、必填、搜索及保存行为不变；两字段启用共享 `PerformanceFormItem` 的全局标签 token，其他调用保持默认样式，不涉 UCP、数据库或权限。`vitest run --no-cache` 定向运行授权弹窗、共享选择器、授权列表三个测试文件，48 项通过（包含两个真实标签和必填标记）；两个改动 Vue 文件 `check-ui-rules.mjs --files` 0 违规。无独立浏览器视觉或生产验收，T09 整卡仍未完成。
  - 2026-12-11 主体纠正（用户确认，覆盖上文主体和不改模型约束）：复用 CR-022 实时花名册身份校验、`RoleAssignment` 与原授权 API。新增仅有效 `EMPLOYEE/GLOBAL`，使用花名册 ID 及工号双校验；现有 Portal、独立管理员、规则与其他作用域不迁移、不同 ID 空间不互相撤销。绩效会话逐请求读取，已有快照不回写。修改范围：员工身份查询、访问上下文、项目授权实时读取、角色授权路由/模型、原前端 API、授权表单/列表/角色详情、对应测试与本文档，不做新入口、外部系统或生产操作。
  - 迁移：`0339_perf_lifecycle_notices` 先独立合入 `main`（PR #113）；`0340_perf_employee_grants` 接 0339，仅增加列与约束，无旧数据回填。`alembic heads` 仅有 0340，0338↔0340 PostgreSQL 离线 SQL 均生成；有员工授权时旧约束会阻止降级，不删除授权证据。未执行真实 PostgreSQL 迁移或部署。
  - 主干基线复验：`pytest tests/test_performance_user_authorization.py tests/test_performance_feishu_sso.py -q --tb=short` 共 61 项通过、3 项既有系统角色 PATCH 失败（400「系统角色不可编辑」，非本次路径）。覆盖无 Portal 选人、碰撞/离职拒绝、新旧隔离、精确工号优先和分页、过期编辑拒绝、提交前回读、绩效会话逐请求授予与撤销、Portal 权限不变。前端授权弹窗/选择器/授权配置/角色配置 4 文件 78 项通过；`vue-tsc --noEmit`、Vite 构建通过，UI 本地门禁 0 新增违规。未做真实浏览器复验，T09 整卡未勾选。
  - 头像与姓名回显修正：选人和编辑回显复用 `PerformancePersonSelect`、`UiPersonAvatar` 与头像缓存；工号仅用于搜索、候选副信息和授权校验，不拼到已选姓名前。不改权限、写入、迁移或头像刷新任务。前端 4 文件 78 项、类型和 UI 检查通过；后端定向 5 项通过（隔离 SQLite 读取真实缓存记录），扩大复验 60 通过、5 失败（3 项系统角色 PATCH 返回 400、2 项委托测试夹具缺通知表）。未验收生产。

## PM-001-T11 授权/转交采集对齐修复（2026-11-09 用户确认）

- [ ] PM-001-T11 修复角色覆盖、原执行人选择、无原处理人决策、幂等恢复及记录定位
  - 2026-11-25用户确认三项修复（CR-007-F04）：仅改原记录页/ProjectManagement.spec、后端projects_router/test_performance_user_authorization及原文档。页内表体滚动且分页可见，10/20/50/100容量驱动切片与高亮页码；普通记录只取评估对应合法查看范围并排除calibration，保留沟通/复议，校准专页仍读原授权。不改DTO/模型/迁移/写权限/历史快照/审计。测试Given135条两Tab、多页高亮、真实评估及校准授权与撤销、校准单权及progress/data-view组合，When滚动/容量/查询，Then可访问所有行/分页且类型不混入、原权限和姓名状态保持。前端新增3项先失败后两文件97 passed，后端先5 failed/10 passed后定向297 passed/3 skipped/910 deselected及授权整文件32 passed；前端build exit0。独立Chromium真实Vue路由/API全部合成隔离，两Tab四档容量/下一页/双向滚动/900×520缩窗/高亮13→7页通过，pageErrors/writeRequests均空；3个20261125独立PNG已查看，精确命令与证据见CR-007本日段落。本次局部修复本地完成；真实PG/生产JWT/部署未运行，3跳过项不计通过，T11整卡不勾选。无commit/push/deploy，停止方式仅撤销本次局部差异。
  - Goal/type：现有授权/转交前后端闭环修复，不新增菜单、路由或批量写接口；以用户本轮评审后明确要求全部修复为依据。
  - Reading/prerequisites：Spec002基线、PM001 T04/T09、ADR001、REA原始脚本及其评审纠正、Spec012 START_HERE/A01/A02/A05/N0001/N0002/N0004/N0005/N1102-N1104、execution-contract/task-card-template/acceptance-evidence、HR Portal设计规范。原REA报告对授权/转交载荷及no_origin_reviewer_users的误读不作为开发权威。
  - Allowed：backend/app/performance/projects_router.py、project_service.py、backend/tests/test_performance_projects.py；frontend/src/api/performance.ts、PerformanceTaskDelegationDialog.vue、PerformanceDelegationStages.vue、PerformanceReminderPanel.vue/.spec.ts、ProjectAuthorizationRecords.vue、ProjectManagement.vue/.spec.ts、ProjectCalibrationAuthorization.vue；本目录atomic-tasks/ui-interaction及原REA报告纠正。允许组件目录新增PerformanceDelegationNoOriginChoice.vue、useTaskDelegationRequests.ts及对应代码测试，禁止创建独立脚本、报告或测试文档。
  - Shared files：后端代理独占router/service/tests，前端代理独占Dialog/Stages/ReminderPanel.spec及其抽取组件；主线程持有API/记录页/调用方/文档，串行集成验证，不并行编辑同文件。
  - Contract：task_map角色由实际冻结配置与处理人匹配动态返回，handler_name可选；单人同环节多处理人选择具体任务。AUTHORIZE空处理人要求no_origin_reviewer_authorize明确布尔，false返回skipped不建记录/不通知，未确认422；TRANSFER空处理人拒绝。真实接收人仍由现有快照候选与对象权限决定，不把被评估人作为候选。
  - Idempotency：保持既有项目/任务锁；可信actor+task+action+key全生命周期识别原操作，在当前操作权限/完成状态检查前恢复原结果，仅同原grantor可恢复；同key不同body拒绝409，不重放已撤销/替换记录。前端冻结完整body/key并保留成功结果，不确定结果显式重试未知项，关闭重开不丢原请求；不声称浏览器刷新可恢复。重复有效转交同接收人不得再次建记录/通知。
  - Records/batch：highlight_id为authorization_id，定位后使用audit row.id作为UI行键；实际UiTable高亮类滚动，正确页码/Tab。候选批量限制200，前端去重后按200拆请求；复用同快照候选读取，不重构逐任务提交。
  - UI：既有弹窗内部增加执行人复选和无原处理人确认，沿现有壳/确认/checkbox/radio/token；原路由与信息架构不变，不需新增完整蓝图。独立PNG目标 ../../ui-blueprints/PM-001-T11-implemented-delegation.png；未取得真实运行截图须明确未验收，不以组件测试代替生产。
  - API/database/permission：不迁移、不改历史人员快照/答案、无UCP；沿原对象权限和审计链，恢复幂等结果不增加写权限；不操作飞书生产/不生产部署。
  - Given/When/Then：隔级上级合法任务可见而不匹配handler拒绝；P1/P2同环节仅转交选中P1；无原任务未选不能确认、授权/跳过分别执行且skip不记成功；响应丢失/关闭重开/原记录被撤销或替换/原处理人失权后同key恢复，无第二记录/通知；body冲突拒绝；记录audit ID与authorization ID不同且目标在第二页仍定位；200/201候选分段不丢失。
  - Tests/commands：backend `.venv/Scripts/python.exe -m pytest tests/test_performance_projects.py -q --tb=short`；frontend `npx vitest run src/views/performance/ProjectManagement.spec.ts src/components/performance/PerformanceReminderPanel.spec.ts src/components/ui/UiTable.spec.ts`、新增composable代码测试、`npx vue-tsc --noEmit`、`npx vite build`；真实SQL/API与浏览器截图未运行记not-run，绝不假定通过。
  - Non-scope/stop：不做BPM/单请求批量写/来源组织负责人猜测/菜单权限扩张/生产/提交推送；停止仅撤销本卡局部差异。代码、测试、UI与证据齐全主线程复核后才勾选。
  - 2026-11-21 CR-007-F04名单入口/分组增量：Allowed扩展原FocusGroupPeopleDialog及其spec、PerformancePeopleGrouping.vue、PerformanceManagementTable/UiTable可选before-row和rowVisible、tokens.css；后端仅原校准GET和_calibration_people_groups，DTO新增people_groups。复用openAuthorization/PerformanceTaskDelegationDialog/useTaskDelegationRequests完整授权链，名单内primary按钮权限沿原行；两名单共享上级分组及冻结身份层级，搜索/折叠/取消/重开不扩大范围。既有文件串行局部编辑，无迁移/生产/新权限；保留并行沟通进度和360等差异。
  - 本增量Given/When/Then：有权名单按钮打开原完整弹窗并传规则/父来源；无权disabled、零候选/写请求，取消零写入；成功重读名单。两类名单hover不改变集合、选项点击分组再点取消；同名身份不合并，无上级单组，父组折叠子树，搜索保留匹配祖先且人数不变，关闭重开重置。原前端三个spec定向88 passed；后端projects/user_authorization按calibration/delegation/task_authorization/authorization_records筛选273 passed、2 skipped；npm前端build通过、git diff --check通过。真实Vite+隔离API浏览器验证3条原delegations请求携带r1及父ID21/22/23、模拟成功3→0、pageErrors=[]。三个独立20261121 PNG及精确命令/REA证据见CR-007本日记录；局部本地完成，真实JWT/PG/部署和整页像素一致未验收，T11整体不勾选。
  - Authorization-state boundary（2026-11-10用户按生产数据纠正）：AUTHORIZE与TRANSFER均不受任务完成、未开始、逾期或节点时间状态限制；只要任务未撤销、对象权限/角色/范围及校准专属规则允许即可变更处理关系。授权/转交不得重开任务、改提交/完成状态、答案或截止时间，也不得因任务已完成永久写read_only；被授权人/接收人的实际编辑和提交资格继续由原填写接口的任务状态、截止时间及逾期规则独立裁决。
  - Historical no-origin contract：已发起复议且当前快照没有任何对应任务、冻结执行配置及fallback均无法解析处理人时，以`task_id=-appeal.id`只读投影目标；候选接口不写入，确认True才在项目锁内创建空handler placeholder并沿原授权事务提交。False/未确认不物化。创建/幂等恢复返回真实正数task ID，批量候选返回请求负数alias；不对未发起复议成员造任务，不改快照。
  - Evidence（主线程复验）：后端`-k 'delegation or task_authorization or authorization_records'`48 passed/510 deselected；前端ProjectManagement34、ReminderPanel25、UiTable7，共66 passed；最终vue-tsc --noEmit通过；npm run build通过（Vite46.50s，保留第三方VueUse/Rollup警告）；git diff --check通过，仅LF/CRLF提示。
  - Broader regression：projects/auth_context/role_configuration三文件587 passed、5 skipped、6 failed；6失败均为`_communication_progress_detail`查询新增IdentityLink后旧Db夹具缺`scalars()`，与本轮授权测试无关，未修改沟通实现或伪装成全部通过。此前整文件新复议fixture缺datetime导入的2个error已修正，负数专测和最终定向均通过。
  - Not-run/limitations：未运行真实PG/API提交回读、真实并发或浏览器独立PNG；不声称生产生效。通知仍在commit前发送，同键已提交恢复不重发，但外部发送成功后数据库提交失败的跨系统exactly-once不在本卡保证范围。内存pending在浏览器刷新/组件销毁后不持久。整卡保持未勾选，待真实API/SQL/UI证据补齐；未提交、未推送、未部署。
  - 查看/操作分离增量（2026-11-10用户明确，覆盖T09原查看限制）：两个查看入口不因缺独立授权权限403，读取范围复用项目progress/data-view/对应授权功能合法范围并集，仍校验项目data_managers、真实身份和HRBP范围；写操作继续只用独立授权功能或原对象身份，禁止把查看范围传入写鉴权。成员管理task_map能力显式限制独立评估授权范围，更多菜单两按钮保持可见并disabled；校准列表保留allow_authorize冻结配置含义，新增can_authorize/can_revoke控制协助/撤销，任一批次包含操作范围外任务时禁用整行操作。原任务处理人/有效转交人/校准再授权独立流程入口不变。
  - 本增量Allowed：backend projects_router.py、test_performance_projects.py、test_performance_user_authorization.py；frontend api/performance.ts、PerformanceMemberMoreMenu.vue/.spec.ts、ProjectCalibrationAuthorization.vue、ProjectManagement.spec.ts；PM001 spec/ui-interaction/atomic-tasks及CR007原记录。串行局部修改，保留原有未提交变更；无新增脚本/报告/测试文档，无迁移/角色批量加权/身份绑定/生产操作。
  - 本增量验收：Given切换员工是合法项目管理员且有查看无授权功能，When查询真实授权审计/校准任务，Then200、can_authorize/can_revoke=false，绕过按钮POST/DELETE仍403且原记录ACTIVE；移出管理员名单后两个GET403。前端校准及成员菜单disabled不打开弹窗、不发写入请求；保留有权入口及键盘跳过禁用项。Spec012沿N0001/N0002/N0004/N0005，无新页面/蓝图；独立PNG尚未运行不得当完整UI验收。
  - 本增量证据：后端 projects/user_authorization/auth_context 定向`-k "task_authorization_view or calibration_authorization_view or member_task_options_disable or authorization_records or delegation or assigned_keys or project_data_manager"`：66 passed、1显式PG项skipped、569 deselected。既有SQLite隔离真实API测试扩展为未绑定Portal的切换EMPLOYEE身份：两GET200、授权记录可见/不可撤销、校准配置允许但操作能力false、两POST403、撤销其他人授权403且ACTIVE保持；移出名单两GET403。原授权人撤销仍沿既有对象权限，不因本轮改变。该证据不是PostgreSQL或生产验收。
  - 本增量前端：ProjectManagement.spec.ts（37）/PerformanceMemberMoreMenu.spec.ts（4）/PerformanceReminderPanel.spec.ts（25）/PerformanceReviewEvaluationDrawer.spec.ts（13）共79 passed；覆盖成员多选授权/转交按钮有权/无权、校准有记录但两按钮disabled且无候选/写请求、成员更多菜单禁用无事件，保留共享弹窗及详情回归。既有NONE分布选项旧断言与已确认新决策冲突，同步断言为可选，不改业务实现。`npm --prefix hr-portal/frontend run build`：vue-tsc与Vite通过（49.41s），保留VueUse PURE与大包提示；`git diff --check`通过，有LF/CRLF提示。后续新增测试夹具曾缺role_key/role_label及ProjectMember必填字段导致最终类型检查失败；已补齐，最终`npm --prefix hr-portal/frontend exec -- vue-tsc --noEmit -p hr-portal/frontend/tsconfig.json` exit0，测试数据修正后两文件41 passed；user_authorization独立9 passed。最终完整`npm --prefix hr-portal/frontend run build`已重跑通过，vue-tsc + Vite exit0（57.86s），保留第三方PURE/大包提示。
  - 本增量广泛回归：projects/user_authorization/auth_context三文件625 passed、5 skipped、6 failed；6失败均在`_communication_progress_detail`的IdentityLink查询旧Db夹具缺scalars，现有T11记录已列同类阻塞，本轮未改该沟通实现或掩盖失败。独立浏览器PNG、真实PG/生产验收未运行；本次无commit/push/deploy，T09/T11/F04整体状态保持未勾选。
  - 被评估人显示增量（2026-11-20用户要求，关联CR-007-F04）：授权及转交记录`reviewees`优先取任务关联的项目成员快照`display_name`；task ID批量查询，join条件为member_snapshot_id＋target_employee_no，限定project_id及原人员范围，保留有限范围下不返回审计整组姓名的保护。无姓名沿原审计/工号兜底；不改DTO、授权生产者、历史审计、人员快照或实时花名册。原任务权限、撤销逻辑及前端布局不变，无迁移/UCP/外部调用/新蓝图。
  - 本次Allowed/复用：backend/app/performance/projects_router.py、现有tests/test_performance_projects.py、tests/test_performance_user_authorization.py及本目录atomic-tasks/ui-interaction；复用原authorization-records GET和成员快照，未改前端业务代码。已读根/HR Portal规则、002入口/基线/PM001规格与交互/T11、ADR001、012 UI门禁和验收、execution-contract/task-card-template/acceptance-evidence；共享文件串行局部修改，未改其他工作。停止方式为撤销本增量局部差异，无生产/提交推送授权。
  - 本次Given/When/Then与证据：Given同工号分属两个项目及两个历史快照、旧审计reviewee_names存工号、缺姓名记录和范围外人员；When以完整范围/有限范围重复GET；Then授权及转交均返回各自任务快照姓名、不串项目/快照，缺姓名兜底及范围过滤正确，原审计/快照保持。隔离SQLite实际SQL与FastAPI读取通过；原真实权限allow/deny/撤权及授权转交回归一并运行：仓库根`hr-portal/backend/.venv/Scripts/python.exe -m pytest hr-portal/backend/tests/test_performance_user_authorization.py hr-portal/backend/tests/test_performance_projects.py -k "authorization_records or actual_task_delegation_endpoints or delegation" -q --tb=short`：50 passed、1077 deselected，保留python_multipart弃用警告。首次新增夹具违反任务唯一约束，两例失败，改为独立handler后上述最终重跑全部通过。
  - 本次前端证据：`npm --prefix hr-portal/frontend run test -- src/views/performance/ProjectManagement.spec.ts -t "authorization workspaces"`：5 passed、52按筛选未运行；覆盖真实表格渲染/记录定位/撤销/错误反馈。完整授权接口回归`hr-portal/backend/.venv/Scripts/python.exe -m pytest hr-portal/backend/tests/test_performance_user_authorization.py -q --tb=short`：16 passed；`npm --prefix hr-portal/frontend run build`：类型检查与Vite构建完成，exit 0；`git diff --check`通过（仅LF/CRLF提示）。未运行真实PostgreSQL、浏览器独立PNG、生产验收或部署，T11整卡状态保持未勾选。

  - 2026-11-28 授权及转交记录筛选增量（用户“按建议执行”确认，关联 CR-007-F04）：新增通用筛选原语 `PerformanceFilterPopover`/`PerformanceFilterActions`/`PerformancePersonFilterSelect`，复用 `PerformancePopover`/`PerformanceFormItem compact`/`PerformanceSearchSelect`/`PerformancePersonSelect`/`UiButton`/`PerformanceFilterButton`；授权记录页接入发起人/被授权人/被评估人/状态四字段，按钮按非空字段数显示“筛选 (n)”。后端 `authorization-records` 增加 `from_ids`/`to_ids`/`reviewee_user_ids`/`authorization_status` 筛选及 `employee-options` 人员搜索，记录补充发起人/被授权人/被评估人工号用于筛选；不改历史审计/快照/写权限/迁移，不新增路由或菜单。
  - 本次UI/交互：浮层宽348（max420）、字段298×62/块距16、页脚48/按钮60×28；第二字段标签按 Tab 区分（授权记录=被授权人，转交记录=被转交人，接口仍用 to_ids）；转交表头另将“授权环节”改为“转交环节”、“授权提交时间”改为“转交提交时间”，两 Tab 发起人列固定左侧、操作列固定右侧；人员控件 text 光标且仅输入后远程搜索，状态 pointer 点击下拉；确定重查、取消零请求、外部点击/Escape 关闭、清除保留浮层并重查；切 Tab 清除状态条件。既有页面局部增强，信息架构不变，无完整蓝图。
  - 本次Allowed：frontend `styles/tokens.css`、`PerformancePopover/PerformanceSelectShell/PerformanceSearchSelect/PerformancePersonSelect/PerformanceFormItem/PerformanceFilterButton/UiButton`、新增筛选原语及spec、`ProjectAuthorizationRecords.vue`、`api/performance.ts`、`ProjectManagement.spec.ts`；backend `projects_router.py`、`tests/test_performance_projects.py`、`tests/test_performance_user_authorization.py`；本目录 atomic-tasks/ui-interaction 与 `frontend/docs/design-system.md`。串行局部修改，保留既有未提交变更。
  - 本次Given/When/Then：Given有权查看授权记录；When填写四个筛选字段并确定；Then请求携带 `from_ids`/`to_ids`/`reviewee_user_ids`/`authorization_status`，表格只显示匹配记录，按钮计数为非空字段数；取消不请求；清除立即恢复全量且浮层不关闭；切换Tab后状态条件清空并重查。
  - 本次Evidence：前端新增4个组件spec 9 passed、API契约2 passed、ProjectManagement筛选/标签/固定列3 passed、SearchSelect15/MemberFilter21/Navigation6 passed；`npm run build` vue-tsc+Vite exit0；`check-ui-rules --files` 0违规。后端 `test_performance_user_authorization.py` 全文件33 passed；`test_performance_projects.py -k "authorization or delegation"` 66 passed、1 skipped。真实Chromium 3440×1313实测浮层348×394、字段298×62/间距16、chip24/圆角999/头像20、页脚48、按钮60×28，hover主按钮#336DF4/次按钮#F2F3F5/link文字#336DF4/激活筛选按钮保持#E1EAFF/选项0.08，与REA一致；pageErrors=[]；临时预览页已删除。底部浮层箭头修正为整体位于白卡上方（SVG y187..195、白卡顶194，中心与按钮中心对齐），已实测截图。
  - 本次Not-run：真实PostgreSQL/生产JWT、服务端分页（保留现有客户端分页与高亮定位）、生产部署未运行；T11整卡不勾选。附带修复既有`CalibrationSingleTask.spec.ts`的`get(...).exists()`类型错误以解除build阻塞，不涉及业务代码。
  - 本次停止方式：仅撤销本增量局部差异；不整包回滚、不提交/推送/部署。

## PM-001-T11-M01 成员详情管理入口与删除权限修复（2026-11-19用户批准）

- [ ] PM-001-T11-M01
  - Goal/type：修复项目管理共享只读抽屉误隐藏更多入口；删除操作接入角色功能和对象范围；既有UI/API权限修复。
  - Prerequisites/reading：PM001 spec/interaction/T11、002基线、012 UI门禁、execution-contract/task-card-template/acceptance-evidence、根及hr-portal CLAUDE；用户确认底部批量操作无权置灰、详情更多全部无权隐藏。
  - Allowed：backend performance/projects_router.py、management_scope.py、现有test_performance_projects.py/test_performance_user_authorization.py；frontend api/performance.ts、PerformanceMemberMoreMenu.vue/.spec.ts、PerformanceReviewEvaluationDrawer.vue/.spec.ts、ProjectManagement.vue/.spec.ts；本目录spec/ui-interaction/atomic-tasks。共享文件仅局部串行合并，保留其他会话修改。
  - Contract：原成员detail GET新增member_actions={can_remove:boolean,task_map:ProjectMemberTaskOption[]}，默认拒绝；仅项目管理endpoint提供，任务权限复用原授权服务、当前最新成员快照和原任务映射；删除同一功能及目标范围加锁前后验证，不传management_role也不能借查看权限扩权，原cycle管理员边界保持。无新接口/迁移/身份来源/通知。
  - UI：项目管理显式member-management，readonly仅限制内容编辑；团队结果不启用；全部无权隐藏更多，有权菜单内其他操作置灰；底部选择栏保持无权置灰。加载/错误/缺能力隐藏，重开/复制链接重新请求，删除确认切成员即清空。沿既有交互，不需新完整蓝图；独立PNG ../../ui-blueprints/PM-001-T11-M01-member-actions-implemented.png。
  - Test contract：Given合法管理员有/无对应功能或HRBP范围；When打开真实抽屉/重开链接/删除或授权；Then入口及底部状态正确、成功有审计、无权/范围外403且无写入；历史快照不可管理，切人旧确认不生效。现有菜单/抽屉/项目管理组件测试、后端真实API allow/deny与撤权、build、浏览器分别记录。
  - Non-scope/stop：不重写授权/转交/删除业务、不启用转移占位、不修改默认角色、不触碰报表并行改动或生产，不提交推送；仅撤销本卡差异即可停止。完整证据后主线程才勾选；未运行项如实记录。
  - 后端证据：backend下`.venv/Scripts/python.exe -m pytest tests/test_performance_user_authorization.py tests/test_performance_projects.py -k "member_actions or member_detail_empty or member_detail_task_map or member_delete_scope or remove_project_member or actual_task_delegation_endpoints or member_task_options_disable or delegation_idempotency or management_detail_denies or team_detail_shared" -q --tb=short`：33 passed、864 deselected；覆盖SQLite真实API撤权/停用/移出名单/HRBP范围与不可见/无management_role拒绝、最新任务与撤销、历史root DELETE409、加锁后撤权与范围收紧、团队共享详情无成员能力字段。主线程复核wrapper及删除权限差异、测试断言；无数据库迁移，未跑真实PostgreSQL/生产API/部署。整卡保留未勾选，仅开发与本地验证完成。
  - 前端补充：关闭并恢复同一成员链接重新请求撤权能力，3 passed、53按筛选未运行；不复用跨次详情缓存。整工作区`git diff --check`通过，仅LF/CRLF提示。
  - 前端证据：菜单/抽屉/ProjectManagement/Review四文件256 passed；`npm --prefix hr-portal/frontend run build` vue-tsc与Vite通过（43.59s），保留既有VueUse PURE提示。真实本地组件浏览器运行：有删除权显示更多、删除确认可打开/取消、全部无权隐藏、团队入口隐藏、底部两操作disabled；捕获脚本异常[]。独立PNG已保存并查看，仅受控数据组件运行，不代表生产或真实登录路由/API联调；REA导航场景因跳登录超时失败，随后CDP组件交互成功，二者证据分开。后端API测试另行补充。

## PM-001-T10 HRBP 不可见范围规则闭环（2026-11-06）

- [ ] PM-001-T10（代码及本地定向回归完成，真实数据库和负责人来源验收受阻）
  - 执行依据：用户批准整体修复本轮 REA 对照发现的问题；既有页面局部修复，不新增页面或重做信息架构。复用现有 840px 弹窗、条件组、人员/组织选择器、SVG 和设计 token。
  - 修改范围：后端 other_permission_settings_router/models/hrbp_scope_service/navigation_service/projects_router、project_service 的快照上级匹配及相应代码测试；前端 api/performance、AudienceRuleEditor、HrbpScopeDialog、HrbpInvisibleScopeSummary、OtherPermissionSettings、MetricLibrary、performanceConditionFields 及相应代码测试。新增单一 0295 迁移，不修改旧迁移。共享文件局部合并，保留其他会话改动。
  - 契约：原 GET/PATCH /performance/permission-settings/other 增加 hrbp_invisible_rules 条件组数组；组内 AND、组间 OR，employee/department/directLeader 仅 include/exclude，[] 显式清空。NULL 存量转换全局旧员工名单为等价规则；全局规则与独立 HRBP permission 不互相覆盖；PATCH 仅发送改变字段，审计包含完整规则。全局不可见按实时花名册计算，不改周期快照；项目新增 directLeader/superior 仅按周期快照完整汇报链匹配。
  - UI：HRBP 与指标库共用 MetricTemplateEmptyIllustration；HRBP 默认直属上级、允许零组、最后一条条件不可删除；项目至少一组。摘要展示原始 AND/OR 与操作符，保存失败保留草稿、再次打开读取完整规则。独立截图：../../ui-blueprints/PM-001-T10-hrbp-empty-implemented-20261106.png、PM-001-T10-hrbp-rules-reopen-implemented-20261106.png、PM-001-T10-metric-empty-shared-svg-20261106.png。已查看真实前端截图；浏览器请求由隔离 API fixture 接管，不代表真实数据库持久化验收。
  - 验收：Given 部门/直属上级/员工排除的多组规则，When 保存并重开，Then 字段/值/操作符/分组不丢；Given 全部删除，When 保存，Then [] 且回到空态；Given HRBP 及管理员叠加，Then 不可见只收紧 HRBP 路径、不撤销独立合法管理员或任务身份；Given 项目上级链含离职中间节点或环，Then 预览/启动使用快照且终止环路。
  - 主线程最终回归：backend 下 `.venv/Scripts/python.exe -m pytest tests/test_performance_other_permission_settings.py tests/test_performance_projects.py tests/test_performance_cycles.py -q --tb=short`：522 passed、6 skipped；frontend 下 `npm run test -- src/components/performance/PerformanceAudienceRuleEditor.spec.ts src/components/performance/PerformanceHrbpScopeDialog.spec.ts src/views/performance/OtherPermissionSettings.spec.ts src/views/performance/PerformanceMetricLibrary.spec.ts src/views/performance/PerformanceProjectSettingsPage.spec.ts src/components/performance/PerformanceSearchSelect.spec.ts`：77 passed。前端 vue-tsc 与生产构建通过；保留第三方 Rollup 注释警告、既有 python_multipart 弃用提示。
  - 浏览器：真实本地路由选择测试经理→PATCH 完整 directLeader 条件→刷新重开回显→删除最后组→PATCH []→空态；指标库同 SVG 宽 250px；page errors=[]。仅隔离测试数据，未写真实配置。
  - 迁移：0295_pm_hrbp_invisible_rules 接 0294_pm_person_info_guard，upgrade/downgrade SQL 与链头检查通过；未执行真实 DDL。真实本地 PostgreSQL 连接拒绝，额外 identity-switch 数据库闭环测试因此失败（同次运行其余 536 passed、6 skipped），不算通过。
  - 阻塞：org_tree.path 有同步，但组织同步链未填充 OrgNode.manager；通用开关仅对已有有效 manager 数据生效，空值/重名不猜测。负责人权威源字段需明确，禁止以直属上级冒充部门负责人。真实数据库迁移、真实 API/SQL 读回、负责人源数据及生产验收未完成，因此不勾选。
  - 非范围：无确认映射的飞书序列/序列职级/角色/人员名单等不伪造接入，不改现有职位族/职位类含义；不扩建组织同步链，不改历史快照、不操作生产、不提交推送。停止方式仅撤销本卡差异，不整包回滚。

## PM-001-T12 管理角色权限持久化修复（2026-11-23用户批准）

- [ ] PM-001-T12（代码、定向测试及受控浏览器验证完成；完整构建与生产验收分别记录）
  - Goal/type：修复启动seed覆盖已保存管理角色功能权限，以及绩效管理员编辑页强制全选；既有后端/前端Bug修复。
  - Prerequisites/reading：根与HR Portal规则、002启动入口/基线/PM001 spec与交互/T09/T11、ADR001、execution-contract/task-card-template/acceptance-evidence；012 START_HERE/spec/A01/A02/A05/N000/N00、UI交互/实施守则及测试验收。最新用户明确批准全部修复覆盖此前只定位边界。
  - Allowed/shared：backend/app/performance/seed.py、既有tests/test_performance_authorization_foundation.py/test_performance_user_authorization.py；frontend/src/views/performance/PerformanceRoleCreate.vue/.spec.ts；本目录spec/ui-interaction/atomic-tasks和独立实现PNG。文件串行局部编辑，保留其他会话所有变更；不新增脚本、报告或测试文档。
  - Contract：默认值仅用于缺失角色INSERT；重复seed不改既有名称/描述/function_permission_keys，[]及主动撤权必须保留。新角色默认不变、不批量恢复存量授权、不补回主动删除key；评估角色编码占用校验保留。既有GET/PATCH角色API、DTO/状态码及PERFORMANCE_ROLE_UPDATED同事务审计不变，写入仍需performance.authorization.manage。
  - UI：原角色编辑路由、树/checkbox、保存和错误反馈均复用；绩效管理员真实回显且前台可编辑，后台及名称继续禁用，项目管理员/HRBP/其他系统角色限制不变。小范围既有页面修复，无新信息架构、不需新完整蓝图；012数仓专属N02-N10不适用。独立PNG：../../ui-blueprints/PM-001-T12-role-permissions-reopen-20261123.png。
  - Given/When/Then：内置admin/project_admin/hrbp或自定义角色保存两项任务授权、单独撤销评估项、清空；重复完整绩效seed两次并expunge_all后，真实SQL与GET仍与保存值一致，描述保留，无额外角色更新审计；无权PATCH403且数据库不变。前端从接口读取未选→勾选保存→重开已选→撤销→重开未选，不凭角色名假全选。
  - Baseline/red：原后端foundation/role_configuration/user_authorization三文件35 passed；新增重复seed用例修复前6 failed（已有名称被重置），新增前端四角色保存重开用例修复前admin失败（数据库未选但页面强制选中）。修复后再次运行全部通过。
  - Backend evidence：仓库根`python -m pytest hr-portal/backend/tests/test_performance_authorization_foundation.py hr-portal/backend/tests/test_performance_role_configuration.py hr-portal/backend/tests/test_performance_user_authorization.py hr-portal/backend/tests/test_performance_auth_context.py -q --tb=short -p no:cacheprovider`：74 passed，保留python_multipart弃用警告。新增4个隔离SQLite真实FastAPI/SQL参数用例含完整seed、提交、缓存清理、读取和403；6个内存seed用例覆盖名称/描述/权限及空数组；未连接生产。
  - Frontend evidence：`npm.cmd --prefix hr-portal/frontend run test -- src/views/performance/PerformanceRoleCreate.spec.ts src/views/performance/PerformanceRoleConfiguration.spec.ts`：2文件12 passed。真实Vite源码组件+独立Chromium隔离API验证admin/project_admin/hrbp三类保存、刷新重开、撤销再重开，6次真实前端PATCH，pageErrors=[]；已生成并查看独立截图。仅组件运行及受控API，非真实登录/生产联调。
  - Build/limitations：首次`npm.cmd --prefix hr-portal/frontend run build`在其他会话修改中的PerformanceRichTextEditor.vue:348报TS2741（HTMLElement缺少HTMLDivElement.align）；最终重跑exit2，当前阻塞转为并行工作台组件WorkbenchLocalizedField.vue:28的emit重载TS2769，以及WorkbenchSettingEditor.vue:180/213的TS2322/TS2769（visibility_role不在payload类型中）。本卡未修改上述文件，不能宣称完整构建通过。最终定向后端74 passed、前端12 passed再次确认，前端断言补充系统角色名称及后台功能仍禁用。真实PostgreSQL及生产重启验收未运行，不把SQLite等同PostgreSQL。无模型/迁移/快照/任务/答案/对象鉴权/外部通知变更；本卡git diff --check通过（LF/CRLF提示）。
  - Stop/release：仅撤回本卡局部差异即可停止；不整包回滚。未commit/push/deploy；发布后已被旧代码清掉的授权需管理员在原角色页重新勾选保存，不从默认值猜测恢复。整卡完整证据齐全后主线程才勾选，不提升T09/T11或其他阶段状态。

## PM-001-T13 管理角色详情与角色内授权（2026-12-09 用户要求直接开发）

- [ ] PM-001-T13（角色配置代码与本地回归已验证，生产验收待完成）
  - 范围：管理角色列表进详情、角色信息/状态/编辑、按角色查看与撤销直接或规则授权；交互按本目录 `ui-interaction.md` 的 REA 样本实现。复用原角色配置、用户授权和规则授权能力，不新增菜单或重做全局授权页。
  - 契约：`GET /api/v1/performance/permission-settings/roles/{role_id}/authorizations` 先按角色与有效授权过滤，再将 `user`、`rule` 两类记录按更新时间合并分页。`DELETE .../authorizations/users/{user_id}` 仅软撤销该角色的 `PORTAL_USER/GLOBAL/GLOBAL` 记录，用户存在时重复撤销返回 `204`，沿用撤销审计。两接口需 `performance.authorization.manage`；不支持的角色返回 `404`。新增用户仍走追加接口，不携带替换版本；全局用户授权编辑仍需原 `expected_revision`。规则变更仍走原规则 ID 接口。
  - 验收：从原分页进入管理角色并返回；系统角色按角色代码判定页签；正确区分授权空态和查询失败；两种新增表单锁定当前角色；取消或失败不误删，成功后读回；同用户的其他角色、其他授权来源不受影响；未持配置权限拒绝访问。
  - 开发工作区回归证据（不作为 main 结果）：前端角色列表/详情、角色编辑、授权配置、共享授权表单及后台布局共 5 个 Vitest 文件、60 项通过（排除工作区临时 `.commit-check*` 副本）。后端 `test_performance_user_authorization.py -k role_local_authorizations` 定向重跑 3 项通过，覆盖合并分页、撤销隔离及权限拒绝；授权相关扩大回归 75 通过、3 个既有系统角色 PATCH 用例失败（预期 200、实际 400，改动前已复现）。后端使用隔离 SQLite，未验真实 PostgreSQL。
  - 开发工作区规范检查：新增页面/组件和授权表单等 9 个文件的定向 UI 检查为 0 违规；扩查包含存量共享/列表文件时仍报历史硬编码及旧 `el-table` 分支，未在本卡顺带迁移。任务范围 `git diff --check` 通过。该轮 `vue-tsc --noEmit` 无诊断，Vite 打包通过。
  - 浏览器验证：隔离 Chromium（1536×864，合成 API 数据）打开开发工作区的 Vite bundle，走通角色跳转与列表分页恢复、更多菜单禁用项、双表单角色输入锁定、授权删除确认/取消及空表；无写请求、无页面错误。实测返回 28×28、更多 32×32、状态标签高 20、页签高 48、禁用选择器高 32、确认气泡 297×133、空态插图 250×125、空表体高 244（单位 px）。独立合成截图：[角色信息](../../ui-blueprints/PM-001-T13-role-information-20261209.png)、[撤销确认](../../ui-blueprints/PM-001-T13-role-authorization-confirm-20261209.png)、[授权空态](../../ui-blueprints/PM-001-T13-role-authorization-empty-20261209.png)。单一 PC 视口关键指标实测，不等同全状态逐像素对比或生产联调。
  - 同视口视觉复验：1280×673 CSS px、DPR 1.5，逐像素比较授权空态业务区，裁掉导航和外壳，保留参考图内业务区水印。以任一 RGB 通道差值 >16 计，授权卡差异从 8.75% 降至 2.61%，空态表体从 10.53% 降至 0.98%。空态插图 250×125，左上坐标本地 (652,328)、参考 (652,327.96) CSS px。实测窄窗口横滚时操作列固定，1536px 宽窗口无横向溢出；更多菜单禁用项、两个表单锁定和撤销气泡均复验，无写请求和页面错误。[本地合成数据截图](../../ui-blueprints/PM-001-T13-role-authorization-empty-matched-viewport-20261209.png)。角色信息仅做 DOM 尺寸对比；更多菜单和双表单未做飞书同视口像素比对；该轮未采集规则授权行与停用角色删除。
  - 视觉修正回归：开发工作区 5 个前端文件 70 项通过（含共享 `UiTable`）；定向检查 8 个角色页面及组件为 0 违规。另查共享 `UiTable.vue` 仍有 12 处既有 CSS 尺寸违规，本次仅为该组件增加横向溢出状态，未改动这些样式。
  - 撤销确认同视口复测：1280×673 CSS px、DPR 1.5，使用飞书直接授权行气泡的已采截图及本地合成数据。正文与标题间隔 4px、按钮间距 12px、气泡离触发按钮 10px（参考 9.79px），箭头仍对准本地触发按钮中心。按气泡左上角对齐 445×199 物理像素，任一 RGB 通道差值 >16 的像素从 10.62% 降至 8.41%；按屏幕同坐标裁切则从 11.22% 降至 9.92%，均保留参考水印。[修正后本地合成截图](../../ui-blueprints/PM-001-T13-role-authorization-confirm-matched-viewport-20261209.png)。开发工作区角色与评估内容共 92 个定向测试通过，UI 检查及 Vite 构建通过；全局类型检查报未改动的评估内容测试中的 `get(...).exists()` 类型错误，无飞书或数据库写入。
  - 角色自身删除确认复测：实采已停用自定义角色详情头部「更多 → 删除」，为居中 420×158 CSS px 模态，非授权行的锚定气泡。复用共享确认框和既有 token；按钮 80×32、间距 12px、距底部 24px。隔离 Chromium 以合成数据复测（1280×673 CSS px、DPR 1.5）：在 630×237 的物理像素裁切区域内，以任一 RGB 通道差值 >16 计，按弹窗左上角对齐的差异为 8.42% → 4.63%，按固定屏幕坐标为 7.33% → 4.82%。[本地合成截图](../../ui-blueprints/PM-001-T13-role-detail-delete-confirm-matched-viewport-20261209.png)。开发工作区角色配置与共享弹窗 40 项通过，覆盖禁用、保留、Escape、失败留框及成功回原分页；UI 规则 0 违规，Vite 构建通过，全局类型检查仍受评估内容测试的既有 `get(...).exists()` 类型错误阻塞。飞书只打开确认并保留退出，隔离浏览器也无写请求。
  - 已停用状态复测：飞书详情浅红标签 48×20 CSS px，圆角 4px、内边距 6px、深红字 12px/20px；管理角色列表为 6×6 红色实心点，与文字间隔 8px，启用态为同尺寸绿点。隔离 Chromium（1280×673、DPR 1.5，合成数据）按元素左上角裁切，以任一 RGB 通道差值 >16 计：详情标签 97.78% → 17.82%，列表完整状态 34.05% → 22.55%，仅圆点 85.19% → 0%（修正后 81 个物理像素全部在阈值内）。剩余差异主要来自文字垂直偏移 1 个物理像素。同一列表页先前的加载遮罩截图不作为对比基准。[本地合成截图](../../ui-blueprints/PM-001-role-stopped-status-matched-viewport-20261209.png)。开发工作区角色配置与确认组件共 40 项通过，Vite 构建通过；标签相关组件规则 0 违规，列表原有规则违规 41 → 38，没有新增违规。仅视觉调整，不修改角色状态规则；飞书和隔离浏览器均未执行角色写入。
  - main 移植验证：角色配置、编辑、授权表单/配置、确认框、评估内容、`UiTable` 与绩效后台布局共 8 个 Vitest 文件、169 项通过；补齐共享 `UiButton` 红色描边变体后，角色配置、确认框、评估内容和 `UiButton` 共 4 个文件、116 项复测通过。`npm run check:ui-diff -- origin/main` 检查 25 个变更文件，0 新增违规；最终 `npm run build` 的 `vue-tsc --noEmit` 与 Vite 构建均通过。
  - main 后端验证：隔离 SQLite 的 `test_performance_user_authorization.py -k role_local_authorizations` 3 项通过；角色配置、用户授权、规则、权限上下文及授权基础扩大回归 122 通过、3 失败。3 项内置角色 PATCH 旧测试在移植前即失败（预期 200，实际 400），本卡不改系统角色规则。上述浏览器截图来自开发工作区，仅提交本地合成数据截图；main 未重跑同视口比对，未验证真实 PostgreSQL 或生产。
  - 基本信息「编辑」按钮复用：仅为本入口启用 `PerformanceIconAction` 的中性样式，保留授权与转交设置的默认蓝色样式及原编辑跳转。飞书自定义角色 DOM 与隔离 Chromium 本地复测（1280×673、DPR 1.5）一致：54×26 px、图标 14×14 px、间距 4 px、内边距 2×4 px、6 px 圆角、#1F2329、底线图标 SVG 路径一致。合成数据验证进入编辑并返回原分页，写请求和页面异常均为 0。角色配置、编辑和其他权限设置三文件 42 项通过；扩大至其他设置共 69 通过、3 失败，使用 main 原按钮复测仍为同三项失败。类型检查、Vite 构建及 UI 差分门禁通过；未执行生产部署。
  - 边界：不改权限定义、模型、迁移、已开始周期快照、外部系统或生产数据。停止时只撤回本卡差异。
