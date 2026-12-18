# CR-016 周期成员高级筛选

- 日期：2026-11-26。
- 状态：实施中，未验收。用户在逐项 REA 采集后明确要求“直接整理后完成开发”；本记录整理已有交互和安全实施边界，不把未实现字段或未运行验收写成完成。
- 关联：CR-007-F17 原成员筛选预留；PM-001 快照、具名管理角色与字段可见规则。

## 范围与来源

入口：绩效前端 → 项目管理 → 周期概览 → 成员列表 → 筛选。只接周期成员，项目/评估/校准/自定义 provider 不扩展本次合同。
复用 _cycle_member_rows / _authorized_member_rows / _project_member_rows 的授权与最新项目成员快照，不新建查询权限链。无迁移、无业务写入、无通知、无外部数据请求；飞书采集数据不导入本地业务库。

REA 已确认：锚定筛选浮层、所有/任意、增删条件、清除、取消、确定；人员搜索后出候选，姓名及部门副标题；部门含子与所属部门精确；序列分别含子/精确；职级和评级支持多选全选；日期区间；当前雇佣状态等于/不等于，其余已采条件包含/不包含；环节及评级来自配置而非固定名称。
参考字段清单：直属上级、上级、HRBP、部门、所属部门、职级、序列含子、序列精确、管理者、人员、人员组、入职日期、当前雇佣状态、人员类型、当前周期结果、历史结果、校准结果变更、所属项目、环节状态。
该清单不是本地已有数据能力的证明。无安全来源的字段不通过静态菜单暴露，必须记录缺口。实时身份仅用于身份展示，不能覆盖人员/组织历史快照；“当前雇佣状态”如缺独立实时安全查询则不开放。

## 冻结跨层合同

- GET /api/v1/performance/project-management/cycles/{cycle_id}/members/filter-options，query 可选 key / keyword。
- 返回 {fields:[{key,label,kind,operators:[{value,label}],options:[{value,label,subLabel?,color?,children?}]}]}。
- kind 为 person / organization / select / date；人员无搜索词时不返回候选，搜索候选限定授权数据。字段和选项由后端提供；前端不拼19项静态列表。
- 原 members / members/export 新增可选 filters JSON 字符串：{logic:"and"|"or",conditions:[{key,op:"in"|"not_in"|"eq"|"ne",values:string[]}]}。
- 无条件与旧请求一致；最多30条件、每条100值；未知字段/操作符/无权字段/非法日期或值统一422 INVALID_MEMBER_FILTER。日期区间两项 YYYY-MM-DD，包含端点，空值不命中正向与反向条件，避免推断隐藏值。
- 筛选只缩小原权限结果；行字段不可见不参与该条件，无论正反向；AND/OR均不得反推隐藏字段。
- 必须先授权、再过滤、再计数排序分页；列表和导出使用相同条件，但导出仍额外校验原导出权限。
- 评级 key 沿本地 rating:* 配置，值为本地真实option ID。环节 key 为 stage:*，名称来自项目流程快照，禁止使用参考站ID及硬编码节点列表。
- UI只提交有值的条件；日期不完整/倒序时不作为有效条件且不阻止确认（2026-11-27实采v2覆盖）；取消不应用草稿；重开复制已应用值；应用/清空后回第一页并清理勾选。
- 保存条件按可信用户、周期和管理角色服务端持久化（2026-11-27实采v2覆盖）；换周期/角色/身份清除应用筛选及缓存，未完成旧请求不可回填。

## 2026-11-27 实采修订 v2（本轮实施依据）

用户明确要求全部以实采 DOM、接口为准，并授权修复既有弹窗。覆盖上文 v1 的“不持久化”和“半填日期阻止应用”约束；其余授权、快照和列表/导出同条件约束不变。属于既有弹窗修复，不新增页面或页面流，不另起完整蓝图。

- 实采本机目录：`C:/Users/gaby.liu/AppData/Local/Temp/rea-member-filter-detail-94zz0sqo`；69–92 是序列/当前历史结果的选择、应用、请求响应、重开和恢复证据。保存创建/必填/重名/回填/删除/恢复见45–56，日期/HRBP见57–64。
- 布局708宽，字段/操作符/值240/100/280，控件32高、间距8，顶部已存条件与保存条件、底部添加/清除/取消/确定，删除图标复用。新增空条件自动展开字段级联；环节状态/当前周期绩效结果/历史周期绩效结果为动态分组；环节名使用配置原名，不追加状态。360反馈/复议等枚举以本地对应环节规则生成，不能硬编码全环节四态。
- 序列区分精确/含子，树节点身份使用本地快照体系；当前结果沿rating:*稳定ID；历史结果同时绑定历史周期与指标，不读取当前组织关系改写历史。HRBP使用快照关系且受字段权限限制。
- 日期使用双月范围控件；半填、倒序未提交为有效筛选（不得引入原站没有的阻止提交弹窗）。本地HTTP仍沿YYYY-MM-DD合同，不为复刻原站时间戳改变既有日期业务语义。
- DTO增量：field.kind允许sequence，field.group?:string[]用于字段级联路径，option.children递归、avatarUrl?/subLabel?；现有filters={logic,conditions:[{key,op,values:string[]}]}保持兼容。
- 条件持久化合同：GET/POST `/performance/project-management/cycles/{cycle_id}/members/filter-presets`，DELETE同路径`/{preset_id}`；列表`{items:[{id,name,filters}]}`，创建`{name,filters}`返回同一条目。名称1–500字；空条件/非法字段422 INVALID_MEMBER_FILTER，重名409 MEMBER_FILTER_NAME_EXISTS。按可信actor、周期、具名management角色隔离，删除越权404；回填后仍走当前授权字段验证。新增独立迁移，不挪用列偏好表。
- 缓存仅用于当前周期/身份/角色，预取字段减少点击等待；上下文切换失效，旧请求不能回填。外部点击丢弃草稿，内部Teleport选择器、日期和命名浮层不误关外层。
- 测试：字段分组/树/状态、历史权限/候选、日期、保存CRUD隔离与重名；前端缓存/自动展开/取消/外部关闭/应用/回填/删除；定向pytest与Vitest、build、UI规则扫描、本地真实Vue浏览器及独立PNG。数据库迁移未实测不得声明完成。
- 单链协调：用户明确要求不使用双head或新增merge。保留另一线程`0326_performance_manager_standard`不改，本轮尚未应用的筛选迁移顺延为`0327_member_filter_presets`，依赖`0326_performance_manager_standard`。Alembic ScriptDirectory读取迁移图，断言唯一head为`0327_member_filter_presets`通过；本次增量为线性链，仓库已有历史merge不改。仅验证迁移图，未执行数据库upgrade/downgrade，不据此提升真实数据库验收状态。

## 2026-11-27 六项复核修订 v3

用户确认历史周期问题是字段菜单没有该入口，并要求修复全部六项；本轮仍归CR-016-T01/T02/T03，不新增页面、迁移或权限。以当前/历史周期各自快照配置的完整评级档位和配置顺序为候选，不得按授权成员实际命中的档位裁剪；授权成员只决定匹配与计数。历史周期排除当前后按现有逐周期授权读取，不以开始日期先后判断是否可用；无授权或无评级配置不得生成可执行条件。字段菜单保留“历史周期绩效结果”根组，无可用历史字段时展示不可选择的“暂无可用周期”，不伪造字段key、默认不放开关闭项目权限。

原站补采确认：保存条件使用12px `FilelinkSaveOutlined`；已存条件使用12px普通`DownOutlined`（不是选择框的粗箭头）；所有/任意默认68×28带框、12字号、6圆角；候选行右侧使用12px实心`ListCheckBoldOutlined`，底部全选仍保留方框复选框。前端复用现有DownOutlinedIcon，保存与点勾抽为共享SVG组件，禁止Unicode字符或嵌套按钮替代。

v3验证：前端筛选20项+共享选择器15项+项目管理81项，合计116 passed（26.54s）；UI规则扫描本轮6个组件0违规；vue-tsc+Vite构建通过（3909模块45.71s），既有VueUse PURE/bundle提示。后端线程四组1351 passed/5 skipped/1 warning（41.34s）；主线程独立复跑筛选80 passed/1 warning（13.68s）及前端筛选20 passed（13.09s）。完整配置候选、配置顺序、日期为空/同日/更晚周期独立授权、closed和不同actor拒绝有回归；未扩大既有STARTED项目授权。浏览器受控API验证七档及说明、12px点勾、全选checkbox、历史根无授权空态、授权后三级历史评级按ID应用通过；截图`ui-blueprints/CR-016-T02-v3-rating-options.png`与`ui-blueprints/CR-016-T02-v3-history-entry.png`已读取。是合成API的真实Vue组件证据，不是用户现场真实JWT/PostgreSQL整链或全像素一致性证明。本轮无新迁移、无生产操作、无commit/push。

等级候选文案修正：用户明确“绩效等级后接等级名称，不是等级描述”。当前与历史评级共用候选转换，等级标识仍用code/label，右侧subLabel优先name、兼容本地code+label格式中的label；不再读取description，无名称时不回退长描述。筛选专项84 passed/1 warning（13.10s）；新增覆盖name/label/description同时存在、旧格式、仅描述以及历史候选。此次未自动commit/push。

日期弹层层级修正：原日期popup与外层筛选使用相同z-index，现仅将日期子层调整为`calc(var(--performance-popover-z-index) + 1)`，不改变其他弹窗层级。本地真实Vue受控API浏览器测得外层2301/日期2302，两个日期单元的elementFromPoint均命中日期层，真实鼠标选中2026-11-01至2026-12-01后筛选仍打开且按日期区间正确应用。应用回显截图`ui-blueprints/CR-016-T02-v4-date-layer-applied.png`，不将该已收起日历截图冒充展开层级截图。筛选专项21 passed（13.52s），UI扫描0违规；未commit/push或部署。

## UI 交互基准 v1（历史记录，冲突以v2/v3为准）

沿现有页面与已逐项确认的飞书浮层交互，不改页面信息架构。PerformancePopover 作壳，PerformanceSearchSelect / OrganizationTreeSelect / DateTimeField 作值控件；UiButton 作操作。新增条件行独立组件。
界面布局：顶部“符合以下 [所有/任意] 条件”；中部多行“字段 / 操作符 / 值 / 删除”；底部添加条件、清除已选内容、取消、确定。加载/失败可重试/无可用字段/禁止状态有可见反馈；禁用状态不得显示假成功。
DOM+computedStyle原始本地证据：临时 rea-rating-network-1795689749280.json。评级候选14字号/22行高/400字重，标签与说明并列、全选7；浮层实测280 CSS px，但坐标采样存在浏览器缩放，不能据整页截图换算硬编码。UI尺寸优先已有同语义token，缺失按业务token命名增补。
独立实现PNG预期：ui-blueprints/CR-016-T02-cycle-member-filters.png；未生成前不宣称真实UI或像素一致验收。

## 原子任务

- [ ] CR-016-T01 安全候选与服务端过滤。
  - 前置：上述DTO、已有权限与快照边界；必读002基线/PM-001/执行契约。
  - 允许：backend/app/performance/projects_router.py、member_filters_service.py、schemas.py（仅必要内部字段），backend/tests/test_performance_member_filters.py及必要既有测试。
  - 输出：候选API，列表/导出filters；安全动态选项与ID；支持字段/缺口明确。
  - Given授权项目/成员及字段；When include/exclude AND/OR 查询；Then分页计数导出一致且隐藏字段不泄露，非法422、无权403/404沿原路径。
  - 测试：pytest定向纯规则/真实HTTP/授权范围；无迁移upgrade/downgrade不适用。禁止改历史数据和生产。
- [ ] CR-016-T02 筛选浮层与真实接入。
  - 前置：T01合同；本次采集交互与用户“直接完成开发”指令。UI基准为本记录v1，尚无独立新HTML蓝图确认，不把参考截图冒充本地实现。
  - 允许：frontend/src/api/performance.ts，components/performance/ProjectMemberListPanel.vue、PerformanceMemberFilter*.vue及必要测试；styles/tokens.css仅精确新增本卡token，保留已有变更。
  - 输出：动态条件/搜索/树/日期/评级、多选全选、应用/取消/清除、错误/空/加载态，列表导出filters；具名角色范围不变。
  - Given已应用条件；When草稿取消/重开/确定/切身份；Then取消不查询、重开原值、确定回第一页、导出同条件、旧响应无效。
  - 测试：Vitest组件/API/ProjectManagement回归，build，UI规则扫描；真实Vue页面验证与独立PNG。012 N00读取/复用/状态检查，仓库菜单/UCP检查不适用。
- [ ] CR-016-T03 联合验收与证据。
  - 主线程检查diff、测试、构建、真实UI、未实现字段；本地合成API/真实API/数据库/生产分别记录。只在证据闭环后勾选。

## 2026-11-30 全入口接入修订 v5（实施中，尚未验收）

用户已明确授权按本节规则完成全部开发。本节覆盖原“仅周期成员”范围及评估过程中误写的“分析Tab切换释放”。本次沿原页面、布局和筛选弹窗接入，不新增信息架构或完整页面蓝图；UI继续使用v2/v3及既有共享组件/token。无新增迁移、通知或生产操作。

- 覆盖：项目管理HRBP/项目管理员的周期/项目概览，上级评估，校准单任务/多任务指定范围及全部人员，绩效沟通，团队及关注结果。仅在现有总览接入，不为关注结果或沟通新增总览/分析Tab。
- 生命周期：成员列表/矩阵分析/统计报表共用analysis已应用条件，切换保留并双向生效；总览独立overview条件，同菜单内与分析Tab切换各自保留；切顶部工作台/绩效评估/项目管理、左侧叶菜单、身份/周期/具名管理角色/项目/任务范围时释放草稿与已应用条件。已保存命名方案不删除，返回不自动恢复已应用条件。
- 总览：仅department_path/hrbp/is_manager/current_employment_status，无空值默认行，不继承analysis条件；前后端都限定白名单，预设回填不能夹带其他字段。
- 数据：先求入口原授权范围，再过滤，后计数/聚合/排序/分页；列表、矩阵、统计、对比、人数下钻及已有导出同条件。历史比较保持历史侧独立鉴权。当前雇佣状态读取独立live字段的最近同步有效值，不回退冻结状态，不覆盖快照；缺失/未知不匹配正反向。管理者复用当前判定标准。所有候选值受同一入口及字段权限约束。
- 合同：沿现有filters JSON与422 INVALID_MEMBER_FILTER；新增管理/result/任务filter-options适配；命名方案复用可信owner/周期/具名角色存储，每次按入口重新校验字段及授权；不以客户端提交的人员集合授权。filters纳入数据缓存键，范围切换废弃旧请求。

- [ ] CR-016-T04 后端全入口筛选与安全候选。
  - 前置/必读：本节、CR016 v2/v3、PM001权限快照、execution-contract。允许backend/app/performance/projects_router.py、member_filters_service.py、必要既有服务及测试；保护模型、迁移、业务答案、生产和并行校准增量。共享router单写者，校准函数保留他人已实现逻辑。
  - 输入输出：既有GET加可选filters；管理/result/workbench analysis增加filter-options；通用filter-presets按来源授权适配既有保存表，字段及错误沿原合同。
  - 验收：Given各入口原权限与含隐藏字段/未知live值人员；When筛选、聚合、分页、候选、导出及历史比较；Then返回权限交集且计数/明细一致，无默认过滤、越权拒绝、无快照写入。pytest既有member_filters/management_scope/projects/calibration_workspace专项；迁移不适用。
- [ ] CR-016-T05 前端工作区共享状态与全入口接入。
  - 前置：T04合同、本节已确认交互；允许frontend/src/api/performance.ts、相关views/performance、components/performance共享筛选/成员/矩阵/报表/完成率/评估/结果/校准组件、必要composable及既有测试、styles/tokens.css精确增量。不改变业务权限、原指标计算、其他设置或生产。
  - 分工：工作区父级与API一位owner；公共筛选/成员/矩阵/报表/总览一位owner；校准文件等待并行CR014-F07释放，禁止同文件并写。
  - 验收：Given同入口应用条件；When切三个analysis Tab；Then同条件；When切overview再返回；Then两组独立保留；When切顶部或左侧/身份/周期；Then释放且旧响应无效。取消不应用，保存方案持久化不随释放删除。既有Vitest、vue-tsc/Vite、UI规则及实际Vue独立PNG验证；蓝图沿原既有交互，无新整页设计。
- [ ] CR-016-T06 联合回归与证据收口。
  - 主线程检查真实diff、前后端定向及扩展回归、构建、UI规则与实际页面请求和状态；本地合成API、真实登录/数据库、生产分别记录，未执行不算通过。独立实现图命名CR-016-T05-workspace-filters-implemented.png，未生成前不宣称UI验收完成。无自动commit/push/deploy；停止仅撤销本轮精确增量。

## 2026-11-30 实施证据（本地代码/测试/构建，尚未整卡验收）

- 前端：新增 `usePerformanceWorkspaceFilters`（analysis/overview 两组状态，按 scope 与身份重置）、`PerformanceWorkspaceFilter`（复用原弹窗/按钮，总览关闭默认行）；`ProjectMemberListPanel` 支持受控 `filters`/`update:filters`、筛选候选与命名方案 provider，项目优先于周期数据且项目导出携带同条件；`ProjectPerformanceMatrix`/`ProjectStatisticsReportPanel` 支持受控筛选、上下文与候选，筛选变化重载且人数下钻/统计/对比/导出同条件；`CompletionRatePanel`、`PerformanceResultScopeView`、`PerformanceReviewContent`、`PerformanceReviewScopeAnalysis`、沟通列表及校准单任务/全部人员接线；`PerformanceMemberFilter` 支持 `presetProvider` 与 `defaultConditions`，命名方案组件支持外部 provider。
- 状态生命周期：切换成员/矩阵/报表保留同一 analysis 条件；总览使用独立 overview 条件；顶部应用、左侧菜单、身份/周期/角色/项目/任务范围变化重置（组件卸载或 scope watcher），已保存命名方案不删除。
- 后端：管理/结果总览与按部门完成率消费总览四字段白名单并在聚合/开通候选前过滤；工作台任务人员与分析（含 `filter-options`）接入 filters；自评终评对比接入 filters；新增 `/project-management/filter-options`、`/result-views/{kind}/filter-options`、通用 `/filter-presets`（GET/POST/DELETE，按来源重新鉴权并按当前 schema 过滤不可用方案）；项目成员导出/非快路径已消费 filters。
- 测试实跑：前端 `ProjectManagement.spec.ts` 84 passed；`Review.spec.ts` 186 passed；校准目录 8 文件 61 passed；筛选/矩阵/报表组件 70 passed；`npm run build`（vue-tsc+Vite）通过；改动 Vue/TS 文件 UI 规则 0 违规。后端 `test_performance_member_filters.py` 96 passed（含新增通用候选白名单与命名方案用例）；`test_performance_management_scope.py`+`test_performance_calibration_workspace.py` 52 passed；`test_performance_projects.py` 相关子集 225 passed。
- 未执行/风险：真实 PostgreSQL 迁移与升级未执行（本轮无迁移）；真实 JWT 登录→API→PG 整链、实际浏览器页面与独立 PNG 未完成；生产未部署未操作。项目成员在“无数据查看权限、仅有任务授权”的兜底分支仍不消费 filters，管理页正常路径不受影响；通用命名方案按 owner/周期/角色共享存储，不同来源同名方案会冲突，列表会按当前入口 schema 过滤不可用项。任务 T04/T05/T06 保持未勾选。

## 2026-12-01 评估侧栏筛选回归修复（T04/T05/T06 局部）

- 上级评估：页面进入时会预取筛选项；已授权请求原来因未声明 `key` 触发 `NameError`。工作台分析端点显式接收现有可选 `key`，保留字段校验、候选搜索及分析授权。生产提供的日志只记录了沟通 403；上级评估 500 在本地代码中确认，未用生产堆栈复核。
- 绩效沟通：保留原筛选 URL、响应与前端交互。仅筛选选项和 review 来源命名方案分流到沟通任务；候选、筛选应用、计数和分页复用 `/people` 的有效任务处理人范围、任务对应成员快照及逐人字段规则，评级沿用沟通列表的最终有效结果并按选项 ID 匹配。不把沟通节点加入矩阵、统计、对比授权，也不改变开通、提交或通知流程。
- 本地回归：`pytest` 运行 `test_performance_member_filters.py`、`test_performance_management_scope.py`、`test_performance_projects.py`、`test_performance_calibration_workspace.py`：1380 通过，5 跳过，1 项既有弃用警告；`vitest run` 运行 `Review.spec.ts` 与 `PerformanceMemberFilter.spec.ts`：213 通过。`npm --prefix hr-portal/frontend run build` 首轮受并行任务新增的 Vitest 断言类型不兼容阻塞，断言改用兼容写法后复跑通过（vue-tsc＋Vite，3995 模块；既有 VueUse 注解警告）。隔离 SQLite 的实际 HTTP 测试不等同于生产验收。
- 验收边界：FastAPI HTTP＋隔离 SQLite，覆盖有权请求、跨项目／阶段拒绝、撤销及转交、不可见字段的反向筛选、命名方案及无额外分析授权。前端未改布局、组件或 API 合同；补跑 UI 规则检查发现未改动的 `PerformanceReview360FeedbackPanel.vue` 有一处既有硬编码颜色，本次不改样式。无新蓝图、迁移或外部系统变更。真实登录、PostgreSQL、浏览器与生产部署未验收，T04/T05/T06 不整卡勾选。

## 2026-12-03 共享报表筛选修复（T05/T06 局部）

- 共享报表复用成员筛选按钮和弹层，只在控件区域恢复鼠标事件；新范围首个有效报表展示后才显示筛选，同范围刷新保留工具栏，无候选提供方不显示旧占位按钮。校准单任务、指定任务和全部被校准人给矩阵及报表透传各自成员列表的同范围命名方案；不改授权和接口。
- 开发工作区浏览器验收：Chrome 1440×1000，实际构建的项目管理路由，使用拦截的合成 API 数据。延迟报表首请求时按钮不显示；成员列表应用条件→矩阵→报表保持筛选；实际点击报表按钮可回显和修改，统计、下钻及返回成员列表都携带对应 `filters`；清空后矩阵无 `filters`，切具体项目后条件清空。无页面脚本错误。[报表筛选回显截图](../ui-blueprints/CR-016-T05-workspace-filters-implemented.png)。
- 自动化：`ProjectManagement.spec.ts` 新增三页签双向条件和范围重置；`ProjectStatisticsReportPanel.spec.ts` 覆盖首加载、同范围刷新、旧响应和无筛选入口；校准单任务覆盖三页签条件及同范围命名方案。基于 `main`（`9d111d25`）的发布版本回归 12 文件、401 项全通过；开发工作区原先失败的团队／关注结果筛选预取两项均通过。vue-tsc＋Vite 构建通过，UI 规则检查 0 违规。
- 无新页面、迁移、API、统计口径或权限修改；未做真实登录、真实后端或 PostgreSQL 验收，未操作或部署生产。T05/T06 不整卡勾选。

## 2026-12-03 项目管理周期成员筛选五项修复（T01/T02/T03，联测 T04–T06）

- [x] 本轮五项局部修复与本地验收。入口为绩效前端 → 项目管理 → 周期/项目的成员列表；复用现有筛选浮层、组织树和选人组件。原全入口任务不据此勾选。
- 上期职级（旧取数口径，快照来源由下文 2026-12-07 修订覆盖）：按当前周期开始时间选择严格更早的最近一个周期，开始时间并列取较大周期 ID；所有人共用此周期。成员列、候选、筛选和导出原读取该期已开通结果的职级快照。无快照、空值或冲突留空，不逐人回退，不补写历史，不修改绩效沟通等其他只读入口。
- 部门：两字段的树仅来自当前授权且字段可见的成员快照；`department_path` 沿用全路径及 `/` 边界祖先匹配，`department` 用 `org:<全路径>` 精确匹配。`filters` 的结构与 AND/OR 语义不变。旧预设裸名唯一映射时只转换回填值，不改存量；歧义或无法定位时保留原值并要求重选，不能直接执行。名单、候选和导出带同一具名管理角色，保留逐人字段规则、导出权限及总览只读白名单。
- 直属上级：候选接口允许 `key=direct_supervisor` 配合重复 `selected_values`（每批最多 50 个，无关键词）精确回查当前授权成员的上级快照，未授权不返回。应用与预设仍只存工号，标签回显姓名，缺名显示「人员信息不可用」。清除只清各行取值（含未填完日期），保留字段、操作符、顺序及所有/任意；取消不生效，确定后提交无筛选条件的名单请求。
- 隔离发布版本：后端筛选、管理范围及校准工作区共 162 通过（FastAPI＋隔离 SQLite，基线 `da44316a` 至本次提交前的 `ac72640e` 未改后端）；基于 `ac72640e` 的 `PerformanceMemberFilter.spec.ts`＋`ProjectManagement.spec.ts` 129 通过、1 失败（列偏好 403 后仍存在表头，同一断言在未改动的 `main` 基线 `a7cd14c5` 独立复现）。vue-tsc＋Vite 构建通过，改动 Vue 文件 UI 规则 0 违规。
- 开发工作树的本地 Chrome/Vite 使用隔离合成接口：验收多个职级候选、预设回显上级姓名、不同分支同名部门树、具名角色与组合请求、清除保留行且取消/确定分别生效，0 页面错误。[实现截图](../ui-blueprints/CR-016-T02-member-filter-corrections.png)。无新增导航、菜单、迁移或外部接口；真实登录、PostgreSQL 与生产未验收，本次不执行部署。

## 2026-12-04 项目管理筛选补齐（T04–T06 局部）

- 入口：项目管理 → 周期或项目概览 → 成员列表。现有选择器接入 HRBP、上级、当前雇佣状态、人员类型、人员组、校准结果变更；总览独立启用 HRBP 和当前雇佣状态，不扩大白名单。两种二值字段沿用等于/不等于和单选；人员类型、人员组仍多选。无新页面、样式、迁移或外部服务。
- 先取原授权成员；HRBP 候选和匹配原走成员快照关系，已由下述 2026-12-07 规则替代。雇佣状态只读独立 `live_employment_status`，不另设字段权限，不回退历史值。上级沿直属汇报链，不扩大原直属上级或人员类型的字段权限。
- 人员组沿周期和关联项目、可信身份及每组查看权限，只匹配有权成员；无可见组不下发字段。候选、应用、预设回显/创建均按当前权限重验，无权组不能用否定条件绕过。筛选 API 沿用原 DTO，管理候选/预设以 `member_list=true` 区分成员入口。
- 校准比较进入校准前的正式结果与校准阶段最后一次正式提交后的结果，`B → A → B` 为「否」，无正式校准或结果不可比较不参与正反向匹配；不把草稿、复议或流程结束后的改动当作校准结果。
- 2026-12-07 口径修正（T04 局部）：正式共享结果审计明确记录校准前无结果（空对象）时，校准阶段首次正式填入命中「是」；仅提交空白字段、缺失最新提交审计或无法确认基线时不参与匹配。独立主线基线 `fed2222f` 上，成员筛选、共享结果、有效结果及管理权限 4 个 pytest 文件共 230 通过（FastAPI＋隔离 SQLite，既有依赖弃用警告 1 项），覆盖列表/导出、反向筛选、草稿、空白提交、过期审计和首尾恢复原值；未部署、未做生产复验。
- 2026-12-08 复核（T04 局部）：比较前按终评冻结模板识别富文本字段，仅这类字符串去除 HTML 判空；评级 ID 原样比较。历史字段类型不明且差异可能只是空白标记时（包括列表中只增删普通或转义的 HTML 空占位），不把这种差异判为变化或相同；其他可确认的变化仍计入。空列表、空标签仍为空，`0` 和 `false` 保留为有效值。空基线无有效正式结果或无法核对最新提交时不参与匹配。共享结果与名单/导出筛选定向 pytest 37 通过，覆盖尖括号评级、空富文本及正反向筛选；未做生产验收。
- 含本次字段的完整成员筛选表达式不向矩阵或报表继承，不拆 AND/OR；原有共享条件继续共享。沿用 CR-016 既有浮层交互；012 N00 复用检查适用，数据仓库页面、导航及 UCP 检查不适用。
- 隔离发布版本（基于 `main` 的 `7e6f5cbf`）：成员筛选、管理范围、共享结果、有效结果专项 pytest 共 214 通过（FastAPI＋隔离 SQLite，2 项既有警告）；项目管理、共享筛选和管理 API 三组 Vitest 共 150 通过；`vue-tsc` ＋ Vite 构建通过，改动 Vue 的 UI 规则 0 违规。覆盖名单/导出、总览/组织完成率的过滤范围、不可见组及预设撤权、两项单选和混合条件的页签隔离。真实浏览器、PostgreSQL 和生产验收未执行，不整卡勾选。

## 2026-12-07 周期 HRBP 统一来源（T04–T06 局部）

- 项目管理总览和成员列表先按原功能权限取得可见成员，再按成员冻结部门匹配所属周期 HRBP 设置（完整路径含子部门、逐人扣除个人与全局不可见规则）。没有可见成员命中的配置不出现在候选。花名册关系只保留为独立主数据和历史展示，不作为筛选来源。
- 姓名搜索、已选/预设回显、包含/不包含、名单和导出、总览与部门完成率共用该口径。成员可同时命中多位 HRBP；包含匹配任一选中人，不包含要求该成员有已解析的 HRBP 且未匹配任何选中人。维护原 DTO、字段显示权限和先鉴权后筛选的边界；撤销后下一次候选回查不再解析已失效工号。
- 授权规则见 [PM-001](../features/PM-001-role-and-authorization/spec.md#47-hrbp)，新复议多人派单见 [PM-T004-T02-F38](../features/PM-T004-template-create/atomic-tasks.md)。无新页面、接口或迁移。
- 本地验收：`test_performance_member_filters.py` 使用 FastAPI＋隔离 SQLite 验证总览/成员候选、同部门多 HRBP、预设保存及精确回显、正反向条件、名单/JSON 导出/XLSX、总览及部门完成率范围、跨周期和撤权。后端扩大回归 1884 通过、6 跳过、2 失败（共享报表环节筛选断言、统计 HTTP 测试缺 `permissions` 查询参数），不计整组通过。前端筛选/预设/范围定向 Vitest 80 通过；同三文件全跑 159 通过、1 失败（折叠菜单与固定页签层级，测试读到 `NaN`）。未执行真实登录浏览器、PostgreSQL 或生产验收，不整卡勾选。
- 最终定向复跑：HRBP、复议、重点关注、催办、授权相关后端用例 480 通过、1 跳过；另一次定向复跑覆盖实际 XLSX 响应、复议通知入队与催办，210 通过。跳过项不计通过。
- 2026-12-07 原工作区同范围扩大复跑（不使用测试缓存）：后端 11 个 pytest 文件 **1889 通过、6 跳过、0 失败**（81.69 秒）；前端 `PerformanceMemberFilter.spec.ts`、`ProjectManagement.spec.ts`、`performanceManagementContext.spec.ts` 共 **160 通过、0 失败**（39.10 秒）。上次失败的报表环节筛选、统计 HTTP 和折叠菜单层级用例均通过。层级用例改为从 `tokens.css` 读取头部层级值，未改样式；统计接口不新增 `permissions` 参数。
- 基于 `main` 的 `91c4aa45` 隔离复跑：HRBP、复议、重点关注、催办、授权专项 **479 通过、1 跳过**；同 11 个后端测试文件扩大回归 **1864 通过、6 跳过、3 失败**；同 3 个前端测试文件 **158 通过、0 失败**。未修改的基线也复现相同 3 项：360° 邀请／确认的超期可编辑策略断言，以及管理抽屉更多参考用例的夹具缺 `project.status`。不计后端扩大回归整组通过。
- 验收边界：后端 6 项需显式启用隔离数据库或 PostgreSQL 验收，未执行且不计通过。本轮未做真实登录浏览器或生产验收，未部署；T04–T06 不整卡勾选。

## 2026-12-07 项目管理分析页签与复用入口筛选对齐（T04–T06 局部）

- 按用户确认，覆盖 2026-12-04 条目中“按 `member_list` 区分”和“不向分析页签继承”的旧口径。同周期、项目和管理角色内，成员列表、矩阵分析、统计报表复用同一筛选组件、字段与候选、已存方案及生效条件；切换身份或范围时清除条件。总览仍使用独立状态和原白名单。`member_list` 保留为既有请求参数，不再决定分析页签字段；原预热协议不变。
- 矩阵、统计、对比及其人数下钻对各自原授权范围应用完整 `filters`，不拆 AND/OR，不改指标公式、成员权限或导出权限。下钻继承父页条件，保留关键词搜索，移除只重复搜索的「筛选」按钮。人员组按周期、项目及组权限重验；历史评级按对应入口逐周期鉴权，不可用条件按既有规则拒绝。
- 复用入口：上级评估分析名单与矩阵、报表对齐最新成员快照，保留其他任务状态及非分析节点原范围；团队／关注结果补齐可选历史评级，候选、方案和实际筛选走同一入口的历史授权；校准名单、矩阵、统计和下钻补齐管理者、实时雇佣状态取值，未知、不可见值不命中正反向条件。未给沟通、360° 或催办新增分析入口或授权。
- 本地回归：后端成员筛选、管理范围、项目、校准、共享结果五文件，1,532 通过、5 跳过、1 项既有 `python_multipart` 弃用警告（FastAPI＋隔离 SQLite）。前端项目管理、矩阵、报表、共享筛选四文件，193 通过；`vue-tsc`＋Vite 构建通过，改动 Vue 的 UI 规则 0 违规，`git diff --check` 通过。
- 本机 Chrome／Vite（合成 API，非真实登录）：从成员列表选择「人员组或所属部门」预设，验证矩阵、统计、两路下钻和返回名单的请求使用同一完整表达式，报表浮层正确回显、两路下钻无重复筛选按钮，无页面脚本错误。[报表筛选回显截图](../ui-blueprints/CR-016-T05-management-shared-filters.png)。未做真实 PostgreSQL、真实登录或生产验收；无迁移、提交、推送或部署。T04–T06 不整卡勾选。

## 2026-12-10 项目管理矩阵轻量筛选（T04 局部）

- 项目管理矩阵与人数下钻先按原角色和项目鉴权，再复用统计报表的字段投影和请求内批量读取。不带 `filters` 时不进入筛选路径；筛选表达式、校准变更口径、结果计算与接口不变。无前端、迁移或外部系统变更。
- 本地 FastAPI＋隔离 SQLite 回归确认：项目管理员选择「校准环节是否有结果变更＝是」时只加载筛选所需字段，命中人数与下钻一致；无命中返回空矩阵。独立主线基线上，成员筛选、管理范围和共享结果共 239 通过，项目矩阵／报表／筛选子集 134 通过。未部署，未验证生产 PostgreSQL 或请求耗时；不据此勾选整卡。

## 2026-12-10 共享成员筛选与分页读取（T04 局部）

- 项目管理、管理者评估、绩效校准、团队／关注人员结果继续独立解析原有授权范围，再复用最小字段读取；矩阵和统计先确定命中范围再计算。项目管理及团队／关注结果的分页列表先按原字段和顺序筛选、排序，只在原授权范围内构建当前页的展示行。分析下钻的默认顺序和姓名排序也采用两阶段读取，依赖完整行的其他下钻排序保持原路径。
- 结果沟通保留逐任务可见性，未选评级或历史职级条件时不加载对应数据；360° 邀请确认保留既有任务名单，不新增筛选或分析页签。修正团队结果总览与按部门完成度带筛选时的范围解包，沿用原总览白名单。API、字段权限、校准变更判定口径、导出权限、UI 和数据库结构不变。
- 回归：成员筛选、管理范围、校准工作台、项目四文件共 1,556 通过、5 项隔离数据库验收跳过；成员身份扩展文件 60 通过、5 失败，5 个同名失败均在未修改的 `38a1e5ad` 基线复现。`git diff --check` 通过。
- 本机 FastAPI＋隔离 SQLite，新增 500 名合成人员，姓名条件命中 1 人；新旧版本交替执行，每接口每版本预热 1 次、计时 12 次。按成员列表、矩阵、统计顺序，项目管理 P50 为 1,775.65→61.15、1,214.93→42.26、1,700.83→97.89 ms；团队结果 P50 为 715.99→32.61、767.00→36.23、1,014.13→58.59 ms。六组响应 JSON 内容一致。团队授权结果由测试夹具提供，未测真实登录、生产 PostgreSQL、网络或其他菜单的性能；未提交、推送或部署，不据此勾选整卡。

## 2026-12-11 成员搜索与催办读取（T04 局部）

- 搜索继续使用原周期、项目和人员范围；仅在最新项目成员快照中取工号、姓名和判定部门可见性必需的字段。按原排序返回最多 50 行，不组装评级、进度、操作项。不可见部门不能用作命中关键词；逐人角色不同的入口继续向后取候选，避免隐藏部门命中占用名额。
- 催办列表求总数、补当前页两步只在本次读取请求内复用项目成员及其来源人员快照；不同快照相同工号不共用姓名。发送、后台任务重新校验权限与可投递性，不共享此缓存。
- 本地证据：`test_performance_member_filters.py`、`test_performance_member_reminders.py` 覆盖范围、最新快照、包含通配符的字面搜索、姓名分页、快照复用和投递边界。隔离 SQLite 单项目候选阶段对照（2,004 条成员、按工号片段命中 1 人，预热后各 25 次，固定权限、旧路径沿用测试夹具的简化成员构行）：SQL 各 1 条，返回应用行数 2,004 → 1，P95 6,926 ms → 88 ms。此项不含完整 HTTP、鉴权、头像或生产 PostgreSQL，不作为线上延迟或倍数承诺。

## 2026-12-18 共用筛选读取性能（T04–T06 局部，未发布）

- 方案及字段：保留原身份、角色、周期、项目及任务范围校验。管理入口空方案不组装成员；普通方案按字段定义复验，旧部门名称仅投影可见部门及路径，人员组仍按可见范围校验。结果、评估及校准方案沿用各自的字段与历史权限检查。
- 候选：固定或已配置选项、无关键词且无选中 ID 的人员候选不读取成员行。单字段动态查询复用字段投影和请求内可见性读取，保留常用候选预热、已选人员精确回显和头像范围。前端只合并同身份、同范围、同参数的在途读取；当前页签准备字段，不为团队总览并发加载未打开的分析字段。同一管理范围概览刷新不再因响应对象替换重建筛选提供器。
- 验证：本地 FastAPI/SQLite 筛选专项 237 项通过（含原失败的评估人快照用例），前端筛选与入口回归 276 项通过。隔离 Chromium 使用真实共享组件和模拟接口，同时挂载两个同范围入口，首次打开、取消、重开通过，默认配置、字段及方案各请求一次。
- 发布前复查：快照用例的数据库替身仅为项目鉴权所需的三列角色查询返回空结果，保留拒绝人员查询及 403、422 断言。人员组添加弹窗复用 `PerformanceFocusGroupOptions` 类型；人员组组件 35 项通过，弹窗 UI 规则 0 违规，`npm run build`（`vue-tsc --noEmit && vite build`）通过。隔离 Chromium 验证模拟上级候选传入规则编辑器、取消及重开，选项只读一次，未提交人员变更。
- 未验收生产 PostgreSQL、真实登录切换与端到端耗时；不据此勾选整卡。无迁移，停止仅撤销本轮增量。

## 停止及回滚

仅撤销本卡精确增量，保留所有用户已有未提交文件；不执行git reset、不改权限配置、数据库、任务答案或审计。无自动commit/push/deploy。

## 实施与验收证据

### 2026-12-07 项目管理上期职级快照来源修订（CR-016-T01 局部）

- 用户确认：按严格早于当前周期开始时间的最近一个周期（同开始时间取较大周期 ID），按工号读取该期各项目最新参评成员快照里的职级，不要求生成或开通绩效结果。未参评、无快照、职级为空或多份有效快照不一致时留空；不读实时花名册、不逐人回退、不写历史。
- 项目管理成员列、候选、筛选和导出共用取值；角色、成员范围、字段可见性、导出权限及只读入口保持不变。无 UI、接口合同、迁移或外部依赖变更。
- 开发工作树本地回归：成员筛选、管理范围和项目三组 pytest 1476 通过、5 跳过。未执行真实 PostgreSQL、已登录浏览器或生产部署验收，不整卡勾选。

### 2026-12-01 筛选弹窗提前准备

- 共享筛选在页面就绪并确定范围后准备字段、默认条件与已存方案；弹层关闭时保留已存条件组件，但不渲染条件行。首次点击若预取已完成，直接显示字段和默认行；未完成或失败沿用加载提示与重试，人员候选仍按输入加载。
- 默认配置按登录及切换身份合并读取，短时内存缓存 30 秒；本端保存成功直接采用服务端回值并更新组件，下次打开使用新配置，较早的在途读取不覆盖保存结果。已存条件仍按页面范围读取和更新，不做跨身份缓存；已应用条件、API 与权限不改。
- 前端回归含打开前取数、同页重开无重复请求、保存后默认条件更新、迟到 GET 不覆盖、身份/范围及权限拒绝；8 文件共 288 项通过，构建及界面规则检查通过。按本轮要求不采集，不将本地回归作为实际页面耗时或生产验收。

### 2026-11-27 v2 实施验收（优先于下方历史记录）

- 代码：字段三级级联与动态环节原名、当前/历史评级；序列精确/含子树；HRBP受权限快照候选；用户级条件保存/重名/回填/删除确认；中文双月日期范围；空白新增自动展开、复用垃圾桶图标、外部点击丢弃、身份上下文失效、字段预取。保留本地稳定ID和既有filters结构，不导入参考站业务ID。
- 前端自动化：`npx vitest run src/components/performance/PerformanceMemberFilter.spec.ts src/views/performance/ProjectManagement.spec.ts src/components/performance/PerformanceSubjectVisibilityEditor.spec.ts --reporter=dot` → **99 passed / 3 files，22.68s，exit0**，筛选专项16项。项目管理部分存量测试仍有jsdom XHR AggregateError stderr，不冒充无告警运行。
- UI规则：筛选主组件、字段级联、条件预设、取值、日期范围5个Vue → **0违规**。`npm run build` → **vue-tsc+Vite通过，3903模块，38.92s**；既有VueUse PURE和bundle尺寸提示保留。
- 本地真实Vue受控API浏览器验证：708外宽、240/100/280三列、32控件高、48×28确认按钮；历史三级菜单704宽且修复动态扩宽；新增自动展开、历史评级按ID应用、保存与回填、中文双月范围280宽且点击子层不误关、选择2026-11-01至2026-12-01应用并重开回显、外部点击无额外apply均已观察。受控API不是已登录整页真实后端或PostgreSQL证据。截图已生成并读取：`ui-blueprints/CR-016-T02-v2-history-cascade.png`、`ui-blueprints/CR-016-T02-v2-date-range.png`；初版截图保留但不作为最终像素基准。
- 后端线程最终报告：四组`test_performance_member_filters.py / test_performance_management_scope.py / test_performance_projects.py / test_performance_subject_visibility.py` → **1340 passed / 5 skipped / 1 warning，32.34s，exit0**；警告为既有python_multipart弃用。覆盖历史周期独立授权、预设身份/角色/周期隔离、权限撤销后重放、真实SQLite HRBP配置normalize→成员行→HTTP allow/deny。HRBP新增字段可配置注册，不扩大默认授权，前端配置入口原本动态渲染field_options，无须静态新增。阶段文案统一待完成/已完成/已逾期/未开始，360额外已拒绝，复议无未开始；序列文案完整对齐实采。
- 迁移：唯一head`0327_member_filter_presets`图验证通过；后端测试真实执行隔离SQLite0327 upgrade→插入→downgrade，原周期数据保留。**真实PostgreSQL未监听、未执行持久库迁移**；不声明数据库或生产可上线。任务整体仍不勾选，原因是持久数据库与完整真实登录API联合验收未完成。

### 已实现范围（2026-11-26，历史记录）

- 后端：projects_router.py 与 member_filters_service.py 接通周期候选、列表与导出；有筛选时对完整授权结果过滤后计数分页，无筛选保留原SQL分页；内部真实评级/上级ID不进入公共DTO。
- 实际支持：人员、直属上级、所属部门精确、部门全路径含子、职族/职类/序列精确、职级/上期职级、入职日期闭区间、人员类型、所属项目，以及按已有配置产生的rating:*、stage:*。
- 明确缺口：祖先上级、HRBP、管理者、人员组、历史周期评级、校准变更、序列含子尚无完整安全数据链，本轮不暴露。当前雇佣状态的live_employment_status存在live or frozen回退，不能权威区分实时与历史，本轮也不暴露；不把缺失能力记作完成。
- 字段options公开in/not_in，服务端保留eq/ne单值兼容；日期in/not_in必须两项起止日期，闭区间含端点；空值及不可见字段均不命中正反向条件。UI字段/候选来自filter-options响应，没有静态19项假功能。
- 前端：PerformanceMemberFilter / PerformanceMemberFilterValue 复用Popover/SearchSelect/OrganizationSelect/DateTimeField/RatingTag/Checkbox/UiButton；周期成员面板持有已应用条件，应用回第一页、清勾选、列表及导出同参，换身份/周期清空。UI扫描所改三Vue 0违规。已有表面板存量样式本轮同值token化，测试的源码断言相应改为token引用。
- 独立真实组件验收：本地Vite5178、隔离页面挂载真实Vue组件和受控候选API，选项ID应用事件{logic:and,conditions:[{key:rating:demo,op:in,values:[a]}]}已观察；DOM浮层宽708 CSS px。实现PNG `ui-blueprints/CR-016-T02-cycle-member-filters.png` 已生成并读取。这是局部组件合成数据证据，不是整页真实登录、真实API或像素完全一致证明；整页路由实际访问重定向到登录，未绕过登录验收。
- 自动化：最终Vitest筛选7项+项目管理81项共 **88 passed**（22.92s，exit0），覆盖列表与导出条件一致。完整构建 **vue-tsc+Vite通过**（3887模块，53.48s，exit0），仅既有VueUse PURE提示。首轮build曾缺OrganizationNode.level，已修复；同值token化后原两条硬编码源码断言失败，按token语义修正后最终整组重跑通过。
- 后端主线程独立复跑：`PYTHONPATH=hr-portal/backend DB_HOST=127.0.0.1 DB_PORT=1 hr-portal/backend/.venv/Scripts/python.exe -m pytest hr-portal/backend/tests/test_performance_member_filters.py hr-portal/backend/tests/test_performance_management_scope.py hr-portal/backend/tests/test_performance_projects.py -q --tb=short` → **1295 passed / 5 skipped / 1 warning（44.91s，exit0）**。新增筛选文件47项；警告为既有python_multipart弃用，跳过不计通过。非人员候选取消100截断，人员搜索保留100上限。本地替身/SQLite/HTTP测试不替代真实PostgreSQL和生产验收。
- 未验收：真实JWT登录→真实后端→PostgreSQL、生产部署、大周期性能、19字段完整功能、全浮层像素差、UI完整蓝图版本独立确认。无迁移/通知/业务数据改写/commit/push/deploy。

任务保持未勾选；本地有限字段闭环不等于原需求全部字段交付。
