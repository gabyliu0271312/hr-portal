# CR-011 原子任务

## CR-011-T01 已完成评估抽屉与飞书交互对齐

- 状态：代码、定向测试、构建和脱敏本地视觉验收完成；生产及真实业务 API 验收未执行
- 前置：无。参考 REA Evidence：页面/侧栏 `ev_d4e5063d…`、DOM 与 React 组件 `ev_62cbd340…`、已完成内容 `ev_743eb247…`。
- 代码交付物：`PerformanceDrawerShell.vue`、`PerformanceReviewEvaluationDrawer.vue`、`PerformanceReviewPersonHeader.vue`、`Review.vue` 及对应测试。
- 非交付物：模板 DTO/数据库、权限规则、周期/项目快照、后端 API、360/校准列表和生产。
- UI：在 `ui-interaction.md` §1 与 Spec 012 N000 原则下保持既有信息架构；修正抽屉宽度、手柄、遮罩、头部/页签、内容层级、链接状态和窄视口。独立验收截图：`specs/002-performance-management/ui-blueprints/CR-011-T01-implemented-evaluation-drawer.png`、`specs/002-performance-management/ui-blueprints/CR-011-T01-implemented-evaluation-drawer-mobile.png`。
- 测试：Drawer shell 组件；抽屉详情组件；Review 页面；Vue TS 类型检查和 Vite build；尝试本地浏览器。
- Given/When/Then：Given 用户获准查看一个已完成评价，When 在成员列表打开行，Then 右侧非遮罩抽屉显示受后端授权的任务/人员和只读模板答案；When 拖动左缘，Then 热区/最小宽度/视口边界/重新打开缓存正确；When 复制地址后新开或重载页面，Then 同任务详情可恢复；When 关闭，Then 回到原节点列表且清除抽屉 URL 状态；When 任务不获准，Then API 错误态不泄漏答案。
- 实际验收：`npm --prefix hr-portal/frontend test -- --run src/components/performance/PerformanceDrawerShell.spec.ts src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/components/performance/PerformanceReviewPersonHeader.spec.ts src/views/performance/Review.spec.ts` → **71 passed**；`npm --prefix hr-portal/frontend run build` → **vue-tsc + Vite 通过**。
- 脱敏本地 Vite + Chrome + 受控 API 夹具：打开真实成员行，默认宽 1000、mask=false；距边缘 +15px 悬停颜色品牌蓝；拖动宽至 1100，刷新恢复宽度和 `drawer_tab`；390px 窄屏抽屉宽 390px，`document.documentElement.scrollWidth=390`；关闭清除抽屉 URL 参数；pageerror 0。截图：上述桌面与移动截图。
- 未执行/未声称：真实登录态、真实本地后端 API/数据库任务授权和快照数据、生产/部署；UI 夹具不构成后端权限/数据验收。
- 完成证据完整度：组件、页面、构建和截图验收已完成；生产与真实 API 验收超出本任务及本地环境，因此保留不执行状态。

## CR-011-T02 采集实现方式一致性补齐

- [x] 状态：前端采集实现一致性补齐与本地验收完成；下列真实后端/生产/翻译未知项不计为完成。
- 前置：CR-011-T01 本地展示基线；用户本轮明确要求采用采集实现方式。
- 必读：CR-011 spec 二次明确节、ui-interaction、Spec 002/012 UI 门禁、REA 保留脚本证据。
- 允许修改：PerformanceDrawerShell.vue/.spec.ts、PerformanceReviewEvaluationDrawer.vue/.spec.ts、Review.vue/.spec.ts、composables/usePerformanceDrawerResize.ts；上述 CR-011 文档及独立 `CR-011-T02-*` 截图。
- 契约：仅前端；模板任务 DTO/API/项目快照/权限/事务保持不变；rootReviewId 仅是本地获授权任务 ID 的 URL 表达。
- 交付：鼠标文档级拖动+50ms节流、初始宽度与缓存分离、Lockr命名空间/语言分栏、300ms缩窗防抖、200/300ms退出进入、无ESC关闭、rootReviewId/activeTab同步。
- 非目标：飞书未知服务端实现或翻译服务、后端重构、迁移、生产、commit、push；其他未提交改动保护。
- UI：既有信息架构的小范围交互修正，不新增独立蓝图；`ui-interaction.md` §4 作为确认行为，按 Spec 012 N000/N11 自检。
- Given/When/Then：打开已完成任务→初始/缓存宽度正确；鼠标移入热区后拖动→body坐标公式和50ms更新正确；拖动结束/关闭/卸载→清理监听/计时器；缩窗→300ms后适配；按ESC→保持详情；关闭按钮→200ms后销毁；刷新分享→同任务和节点引用页签。
- 验收：对应组件/页面单测、Vue类型检查+Vite构建、本地真实浏览器与脱敏API夹具；权限拒绝/异步竞态回归保留。独立截图 `ui-blueprints/CR-011-T02-implemented-exact-drawer.png`。
- 停止与回退：停止本地开发服务；仅移除本任务未提交增量，不整体回滚工作区/已部署版本。真实后端和生产未运行即明确未验收。

### CR-011-T02 当前验收结果

- 最终定向回归：`npm --prefix hr-portal/frontend test -- --run src/components/performance/PerformanceDrawerShell.spec.ts src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/components/performance/PerformanceReviewPersonHeader.spec.ts src/views/performance/Review.spec.ts` → **73 tests passed**。
- 共享回归：抽屉、详情、人员头部、项目流程/分布/对比/指标抽屉、校准条件、模板渲染、评估页 → **134 tests passed**。
- 构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc + Vite passed**。
- 浏览器（Vite + Chrome，受控 API）：默认宽1000、mask false；document mousedown/mousemove/mouseup拖动1100；写入 `{data:{"resizable-drawer-perf-drawer":{"zh-CN":1100,"en-US":1000}}}`；节点 activeTab=summary刷新恢复；ESC不关闭；390px视口 document 宽390；关闭后约200ms销毁；pageerror=0。截图：`ui-blueprints/CR-011-T02-implemented-exact-drawer.png`、`ui-blueprints/CR-011-T02-implemented-exact-drawer-mobile.png`。
- 未运行：后端/真实数据库/生产验收、飞书真实翻译后端；不得将本地夹具浏览器结果描述为授权或生产数据验收。

## CR-011-T03 人员头部空间与关闭按钮对齐

- [x] 状态：本轮头部差异已修复，组件回归、类型检查/构建及本地PC/窄抽屉/手机浏览器验收完成。
- 来源：同一飞书1000px抽屉实测，信息容器可用宽884px；工具栏仅在姓名首行；关闭按钮24×24、top=16；复制按钮26px高、top=16；复制后竖线两侧16px边距。
- 允许修改：PerformanceReviewPersonHeader.vue/.spec.ts、PerformanceDrawerShell.vue/.spec.ts 和本CR-011文档、独立CR-011-T03截图。保留其他富文本/模板未提交变动。
- 契约：仅既有Header DOM/CSS；person/profile_fields来源、权限裁剪、翻译/复制/关闭事件不变；无API、数据库、权限和生产操作。
- UI：姓名＋工具栏放在信息区首行，基本信息次行用满头像右侧空间；单字段不作flex缩小，超出按整行末尾省略；关闭按钮顶齐、16px图标/24px点击区；分隔线只在复制与关闭之间。390px不产生页面横向溢出，窄屏允许工具栏自然换行。
- Given/When/Then：完整资料/长字段/空权限字段→同一有序资料行；1000/720px抽屉→资料行不受工具栏列挤压，字段自然宽；复制按钮和关闭top相等；竖线在复制右侧、关闭左侧；翻译/复制/关闭事件保留；普通配置抽屉不受evaluation样式影响。
- 验收：相关组件/Review测试、构建、真实Vite＋Chrome受控API夹具测量和独立截图CR-011-T03-implemented-header-pc.png、CR-011-T03-implemented-header-narrow.png、CR-011-T03-implemented-header-mobile.png。真实业务库/生产不作为本轮已验收。

### CR-011-T03 验收证据

- 定向测试：`npm --prefix hr-portal/frontend test -- --run src/components/performance/PerformanceReviewPersonHeader.spec.ts src/components/performance/PerformanceDrawerShell.spec.ts src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/views/performance/Review.spec.ts` → **76 passed**。
- 扩展回归：头部/公共抽屉/详情、项目流程/分布/对比/指标抽屉、校准条件、模板渲染、Review，共10文件 → **142 passed**；已有表格测试存在未注册loading指令警告，不影响通过。
- 构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc + Vite通过**；首次发现新增测试使用get().exists()类型错误，已改find().exists()后通过。
- 真Vue页面＋Chrome＋脱敏受控API：1000px抽屉profile宽884px（修前635px），720px抽屉profile宽604px（修前355px）；J3自然宽约12.55px，各字段display:inline不同比缩；复制top16px与关闭top16px，关闭24×24；竖线height约14.4px、左右16px边距，位于复制之后；390px页面scrollWidth390px；关闭仍能退出、pageerror0。
- 视觉截图已读取检查：`CR-011-T03-implemented-header-pc.png`、`CR-011-T03-implemented-header-narrow.png`、`CR-011-T03-implemented-header-mobile.png`。
- 不适用/未运行：无数据库/API/迁移变更，未重测真实业务库授权；未部署、commit、push；其他富文本和模板未提交改动未修改/撤销。

## CR-011-T04 白卡剩余高度与基本信息分隔线复用

- [x] 状态：白卡高度、间距、吸顶页签与基本信息共享分隔线已完成本地实现及验收。
- 来源：飞书白卡min-height:auto、flex:1 1 0%，祖先页签height:100%/flex填满；页签48px，白卡距视口底12px，padding12px 20px；长内容随内容撑高、抽屉外层滚动。
- 分隔线：飞书四条profile竖线同样为inline-block、border-left1px solid #bbbfc4、透明背景、height12px、margin2px 8px、vertical-align:text-bottom。DPR1.5下实测边框约0.67px。本地原先同循环生成但使用1px背景块且未封装组件。
- 允许修改：PerformanceReviewEvaluationDrawer.vue/.spec.ts、PerformanceReviewPersonHeader.vue/.spec.ts、PerformanceSelfSummaryHeader.vue/.spec.ts；新增PerformanceProfileSeparator.vue/.spec.ts；现有设计系统/CR-011文档、独立CR-011-T04截图。
- 契约：仅UI；profile_fields权限和顺序、template schema/answers、API及各按钮事件不变；不改公共PerformanceLineTabs本体、不操作业务库/生产。
- 交付：抽屉作用域内line-tabs/content/pane/section/card纵向flex高度链；短内容填满、长内容撑开和sticky页签；加载/错误/空参考保持原语义；两个既有头部复用一个竖线组件。
- Given/When/Then：500/673/900高视口短内容→白卡底距12px；长内容→抽屉滚动且末尾可达；参考页签→同高度策略；四条线→同组件/宽高/边框/基线；隐藏字段→不补分隔线；DPR1/1.5及390/720/1000宽无页面溢出。
- 验收：组件与模板/头部/抽屉/Review回归、vue-tsc+Vite、真实Vite+Chrome受控API测量；独立截图CR-011-T04-implemented-card-fill.png、CR-011-T04-implemented-card-long.png、CR-011-T04-implemented-profile-separators.png。
- 非目标：数据库/迁移/权限/任务状态、模板或任务重建、部署、commit/push。其他未提交改动不覆盖。

### CR-011-T04 验收证据

- 定向组件/页面测试：6文件 **86 passed**；最终扩展回归（共享分隔线、两种头部、详情、公共页签/抽屉、模板渲染、Review、ProjectManagement）9文件 **131 passed**。现有表格loading指令stub警告仍有，不影响通过。
- 构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc + Vite通过**；格式检查 `git diff --check` 无错误。
- 真Vue＋Chrome＋脱敏受控API：500/673/900px视口短内容白卡分别358.5/531.5/758.5px，top129.5px、bottom距视口12px；页签48px；白卡padding12px 20px，无固定px最小高度。
- 参考已完成内容同样填满且无多余滚动；修正引用容器min-height:100%嵌套引起的额外overflow。长内容70行可滚到末尾，scrollHeight1830/clientHeight431，滚到底白卡bottom距视口约12px；页签top69.5/height48，不被公共sticky负偏移裁切。
- 分隔线：四处均是PerformanceProfileSeparator组件，包括直属上级/入职边界；height12px、margin2px 8px、border-left1px #bbbfc4、透明背景、top48px。150%缩放时四条均border约0.666667px；两种头部共享组件，隐藏字段不产生多余竖线。
- 手机390px视口document.scrollWidth390，参考白卡底距12px；pageerror0。截图：CR-011-T04-implemented-card-fill.png、CR-011-T04-implemented-card-long.png、CR-011-T04-implemented-profile-separators.png、CR-011-T04-implemented-card-mobile.png，已读取检查。
- 无API、权限、数据库、迁移变更；真实业务库/生产未验收，未部署、commit/push。公共PerformanceLineTabs.vue未修改，样式覆盖仅作用于详情抽屉。

## CR-011-T05 项目管理成员列表与详情加载优化（2026-11-21）

- [ ] 状态：代码、单元/组件回归和前端构建完成；真实PostgreSQL/API、实际页面PNG与前后耗时验收未完成，保持未勾选。
- Goal：缩短既有成员首屏与单人详情等待，保持范围、排序、快照、匿名及动作权限语义。
- Type：backend/frontend/API；用户在只读评估后明确要求实施全部优化。
- Required reading：Spec002入口及七份基线、PM001权限与次请求撤权约束、本CR规格/交互/任务、Spec012通用UI门禁、execution-contract/task-card-template/acceptance-evidence。
- Allowed modifications：backend/app/performance/{projects_router,management_scope,member_reminders,comparison_service}.py；既有tests/test_performance_{projects,management_scope,member_reminders,comparison_runtime}.py；frontend/src/views/performance/ProjectManagement.vue/.spec.ts、ProjectManagementNavigation.spec.ts；components/performance/PerformanceReviewEvaluationDrawer.vue/.spec.ts；api/performance.ts、performanceManagementContext.spec.ts；本CR现有三文件。共享projects_router仅局部编辑，与并行催办任务划分段落，保留scheduler/batch-reminder等他人改动。
- Forbidden/non-scope：不新建脚本/报告/测试文档，不改模型/迁移/索引、权限口径、快照内容或业务状态，不操作生产、不提交推送。performance.js实际不存在，不生成镜像。
- Input/output contract：overview新增include_statistics=true默认兼容；false省略统计计算但保持范围响应结构。成员接口响应结构不变；默认/姓名数据库分页，计算列全局排序；view=drawer/content_loaded既有协议不变。内部read_context/result_context及tasks/nodes/active_by_task/actor仅复用后端已验证数据。
- Source/cache/transaction：最新成员快照仍权威；读入口显式开启session.info请求缓存，完整身份+项目/周期+功能分键，返回范围副本；写操作独立重新裁决。无跨请求缓存、同一AsyncSession并发或额外提交。
- UI：既有信息架构调整，不新增蓝图；见ui-interaction第7节，沿用共享抽屉/页签。实际PNG未取得，因此本卡未完成真实UI验收。
- Given/When/Then：授权项目跨页→count/limit/排序及字段并集正确，空项目不做行补充；HRBP隐藏/跨项目/撤权→过滤在计数分页前且下请求拒绝；轻量overview→不调用统计/开通计算；当前页签→只hydrate必要模板，切复议恢复正文；详情更多菜单→复用成员/任务/节点/actor且仍独立授权；匿名/草稿/历史→既有裁剪保留；前端切范围/身份→不回填旧响应。
- Evidence（实际执行）：backend目录 `.venv/Scripts/python.exe -m pytest tests/test_performance_projects.py tests/test_performance_management_scope.py tests/test_performance_member_reminders.py tests/test_performance_comparison_runtime.py -q --tb=short` → **1382 passed, 5 skipped**，仅现存python_multipart弃用警告；跳过项不记为通过。隔离SQLite实际SQL分页/范围专项24 passed，非PostgreSQL执行计划或生产性能证据。
- Frontend evidence：`npm --prefix ../frontend test -- src/views/performance/ProjectManagement.spec.ts src/views/performance/ProjectManagementNavigation.spec.ts src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/api/performanceManagementContext.spec.ts --silent` → **172 passed**；`npm --prefix ../frontend run build` → **vue-tsc+Vite exit0**，保留既有VueUse PURE与chunk体积提示。`git diff --check`通过。
- Failures resolved：首轮后端旧数据库替身不支持计数分页/最新snapshot；已更新并回归。并行催办fixture缺有效授权空列表、前端mock参数索引类型错误由对应会话修复后整合通过，不以忽略失败收口。
- Blocked/not-run：本机仅5173监听且HTTP200，后端8000/8080和PostgreSQL5432无监听；真实登录API、业务数据量下的SQL耗时/查询计划、浏览器点击至首行/姓名/正文时间、PC/窄屏截图未验收。无迁移；未部署、未commit/push。
- Stop/rollback：仅撤销本卡局部增量，不整体回滚共享工作树；部署回退需按既有版本发布流程另行授权。
- Definition of done：代码/自动化已完成；真实SQL/API与UI/耗时证据齐全后主代理才可勾选，本轮不提升总体生产完成状态。

### 2026-12-01 成员详情首请求减负

- 成员列表和矩阵沿用共享抽屉、当前页签按需取正文。未处于进行中的项目不查动作授权和最新成员快照；没有有效待办时抽屉不预载催办依赖；不可见的直属上级不查询姓名；与终评无关的抽屉页签不读取复议冻结结果。360°仍按该环节全部候选任务判断；有待办时仍由原逻辑验证催办资格。
- 打开/重开（含分享链接）均重新向服务端查询当前权限，不跨次缓存正文、个人资料或更多菜单能力，按 PM-001 保留次请求撤权。接口、布局、历史快照及写操作复核不变。
- 后端 `test_performance_projects.py`、`test_performance_member_reminders.py`、`test_performance_member_filters.py`：1491 通过、5 跳过、1 条既有依赖弃用警告；覆盖待办/完成、不可见上级、非进行中项目及终评冻结结果按需读取。前端 8 文件 288 项通过（含同一链接/矩阵成员重开与换快照），完整构建通过。按用户要求不采集，未运行真实业务数据库/API、浏览器截图和前后耗时对比；不勾选整卡。无迁移、提交、推送或部署；停止仅撤销本轮局部增量。

### 2026-12-11 成员点击至正文可读／可写专项

- 管理抽屉请求 `include_actions=false`；仅当前快照、进行中项目返回延迟动作标记。展开更多时请求独立 `GET /projects/{project_id}/members/{employee_no}/actions?root_review_id=…`，按原查看／删除／任务授权分别裁决，不接受行上的动作数据。旧详情调用默认仍返回原格式；操作、保存和提交仍独立鉴权。
- 团队及关注结果详情在同一范围解析器内限定项目、员工及冻结上级链；列表和聚合仍用原全范围。上级评估与校准的矩阵／报表从名单点人使用现有精确工号接口，一次查询，未唯一匹配则不跳转。
- 填写页用 `view=edit&defer_references=true` 选择按需投影，当前表单、本人草稿、版本和锁定状态优先；未展示的参考不组装正文，显示时重校权限，保留匿名与历史字段裁剪。跨页编辑先用 `view=draft-check` 取资格、版本和草稿标记，不跨路由缓存评价正文。先发布兼容服务端，再发布新版前端；本轮未发布。
- 控制实验：内存 SQLite、同一环境 2,000 名合成直属下属、同一目标项目/人员；先预热两轮，交替执行原全范围和新精确范围各 20 次，每次清 ORM identity map。仅团队授权范围步骤：原路径 P50/P95 = **174.83/384.16 ms**，精确路径 **13.27/17.25 ms**。不含浏览器、网络、其余详情组装，不能外推到所有菜单或生产。另以 60 组单人/列表交集对照验证团队/关注权限等价。
- 开发验收：`pytest tests/test_performance_projects.py tests/test_performance_management_scope.py tests/test_performance_snapshot_service.py -q` 最终 **1427 通过、6 跳过、1 个依赖弃用警告**；管理动作 ASGI+SQLite 单项另验通过，含错项目／错快照／不在 HRBP 范围的 404。填写页、评估页及抽屉三个完整 Vitest 文件 **526 通过**，包括独立填写首载 1 次详情 GET、抽屉编辑 1 次轻量资格 GET + 1 次完整 GET、丢弃草稿只增版本化 DELETE，不跨次缓存。项目管理／管理 API／菜单的专项和矩阵点人回归亦通过，套件有重叠，不累加。最终 `npm --prefix hr-portal/frontend run build`（vue-tsc + Vite）通过。UI 静态规则在已有写态样式仍报告 60 项硬编码，本轮未改这些样式。
- 非生产端到端待验：同角色、任务、数据规模和网络，冷开/重开分组，按「点击到反馈／Read 真实正文或权威空态／Write 首个可编辑字段」测 P50/P95。目标 P95 分别 100/500/800 ms，非实测结果。无数据库迁移、生产操作或发布；不勾选整卡。

## CR-011-T07 「更多参考」统一运行时接入（2026-12-01）

- [ ] AC1–AC3：将 T06 的单环节入口接入既有模板参考链，依赖 PM-T004-T05-F42、当前节点快照和 T06 历史权限。关闭引用即停止展示；无迁移和发布操作。真实业务验收未执行。
- 改动边界：既有读投影、前端参考组件和本 CR。管理端新增来源校验，复用项目成员数据查看权限；不改原任务/结果接口的授权，不改模板保存和结果发布逻辑。
- 契约：沿用 `more_reference_units` 与页签键 `reference-more_reference`。有权读取的管理页签附 `management_reference_source`（当前项目、成员快照行和管理角色）；新只读 GET 与原任务 GET 复用历史候选及独立页。已启用但无授权来源的子项不发历史请求。
- 验收：已用模板保存、同步、移除后重读生效节点；非来源环节不串入；不同配置下验证页签/区块顺序、子项关闭及无权空态；原历史列表与详情验证员工、周期及发布绑定；Read/双屏/全屏/结果页共用渲染、双屏保留原编辑器。
- 后端：在 backend 目录执行 `.venv/Scripts/python.exe -m pytest tests/test_performance_projects.py tests/test_performance_template_workflow.py tests/test_performance_reference_detail.py -q --tb=short` → 1551 通过、6 跳过，含 SQLite 真实查询和授权拒绝，不等同于 PostgreSQL 验收。
- 前端：在 HEAD `7cee165e` 加本轮前端增量的隔离副本运行 `npm test -- src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/components/performance/PerformanceTemplatePreviewStep.spec.ts src/views/performance/SelfSummaryTask.spec.js src/views/performance/Review.spec.ts src/views/performance/PerformanceReferenceDetail.spec.ts --testTimeout 30000 --silent` → 486 通过。共享工作树同组用例出现 10 个导航/状态断言失败及筛选夹具异常，未改并行功能；不将共享回归记为通过。
- 本地 Chrome + 合成 HTTP 夹具：Read、Write 全屏、Write 双屏和本人结果区块均显示启用项、隐藏关闭项、无页面横向溢出；授权历史 1 次 GET，无权 0 次，写请求和页面异常均为 0。补齐筛选预设夹具响应后复验通过；截图见交互 §8。UI 规则检查 0 违规，`npm --prefix frontend run build`（hr-portal 目录）通过。真实登录、PostgreSQL 业务数据与生产未验收。
- 项目管理修复（AC2–AC3）：以 SQLite 合成数据和注册后的 ASGI GET 验证 HRBP／项目管理员可读同一成员已开通摘要及独立详情、按角色裁剪人员字段。无当前绩效任务、跨成员、未开通、发布绑定不符、错误管理角色/周期、权限撤销及配置关闭均拒绝。后端 `test_performance_projects.py` 与 `test_performance_reference_detail.py` 共 1241 通过、5 跳过。
- 管理端前端证据：抽屉、独立详情、项目管理、管理上下文四套共 196 项通过，覆盖按需取数、新标签链接、换签换周期及拒绝后清除旧数据；构建通过，UI 检查 0 违规。扩大至 `Review.spec.ts` 时出现 10 项失败，以未修改 HEAD `75ae265a` 对照确认失败用例相同。未做本次管理入口的真实浏览器账号联调、PostgreSQL 或生产验收；未部署。

### AC3 成员列表 Read／Write 参考区收敛（2026-12-03）

- 范围：Spec 002 / T07 AC3，保留已确认的 [CR-009 填写工作区](../../ui-blueprints/CR-009-T01-write-modes-v1.md)。仅调整 `PerformanceLineTabs`、`PerformanceReviewEvaluationDrawer`、`SelfSummaryTask` 及既有组件测试；复用参考正文、历史卡、权限和 API 契约。仅撤销本节局部增量即可停止；不回滚其他工作区改动。
- 成功/拒绝：从上级评估成员列表按既有状态进 Read 或 Write。全屏、双屏、窄屏复用参考正文实例；选择的参考项、原编辑器和底栏行为保留，纯切换不额外读历史或发写请求。关闭的子项不渲染；无历史来源不请求；切换任务后的读取以新响应为准。
- 原开发工作树定向前端：`npm --prefix hr-portal/frontend test -- src/views/performance/SelfSummaryTask.spec.js src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/components/performance/PerformanceSplitWorkspace.spec.ts src/views/performance/PerformanceReferenceDetail.spec.ts src/router/performanceTaskRoutes.spec.ts --no-cache --silent` → 5 文件、293 项通过。UI 规则检查 0 违规。
- 原开发工作树的本地 Chromium 从实际成员列表进入，用合成 HTTP 数据分别核验 Read、Write 全屏／双屏及 390px 窄屏回退：页签均 48px，卡片内边距 16×20px、圆角 8px、卡间距 12px，无页面横向溢出。长内容可滚到末项；Write 切屏与缩放保留正文和编辑器实例，Read/Write 各仅 1 次授权历史 GET，0 写请求、0 页面异常。合成截图在本机 `%TEMP%/CR-011-T07-reference-{read,full,split,narrow}.png`（非真实业务数据）。
- 原开发工作树构建：`npm --prefix hr-portal/frontend run build` 通过（`vue-tsc` + Vite，退出码 0），仍有既有 `#__PURE__` 提示。
- 主分支基线 `03daf19d` 隔离复验：上述五套加 `PerformanceReviewer360Preview.spec.ts`，共 6 文件、314 项通过；UI 规则检查 0 违规，`git diff --check`、`vue-tsc` 和 Vite 构建通过。浏览器夹具没有在该基线上重跑。
- 本轮不修改 API、权限、数据库、迁移或外部系统。真实账号/API、PostgreSQL 及生产未验收，不勾选整卡；未部署。

### T06 AC2–AC3 / T07 AC3：上级评估「更多参考」显示进行中记录（2026-12-03）

- 上级评估 Read／Write 共用原只读 GET 与记录卡；当前及其他有权处理的同员工进行中任务按周期去重，本次优先。进行中只下发周期元信息，已开通摘要、独立详情与周期选择继续只走原发布校验。未开始、无权、撤销、已提交及校准锁定任务不作为进行中记录。
- 仅现有查询、前端类型及组件、对应测试和本 CR 文档变更。保留原填写工作区、模板子项开关及管理端范围；无写操作、迁移或部署。需要停止时只撤销本轮增量，不影响历史详情。
- 本地复验：后端 6 项通过（含实际 SQLite 候选查询、未开通详情拒绝和校准锁定）；前端原五套 293 项通过（含只返回进行中时不显示空态、Read／全屏／双屏和无未发布详情链接）。UI 规则检查 0 违规，`git diff --check`、`vue-tsc` 和 Vite 构建通过。真实业务账号、PostgreSQL 与生产未验收，不勾选整卡。
- 主分支基线 `015c910b` 隔离复验：后端 6 项、前端 293 项通过，UI 规则检查 0 违规，`git diff --check`、`vue-tsc` 和 Vite 构建通过。

### T06 AC2–AC4 / T07 AC2–AC3：进行中详情复用原 Read，并接入校准成员

- 进行中使用现有 Read 任务标识，不占用 `opening_id`；与已开通卡共用结构，显示「详情」和「绩效：--」。原独立详情页按 `read_task_id` 嵌入共享 Read 正文，保留阶段状态和可读内容，隐藏写入、催办等动作。旧发布历史查询与跳转不变。
- 校准沿用原任务授权及项目、环节、阶段、成员快照；在当前节点快照启用时只接本次未开通周期，不赋予往期查询能力。HRBP／项目管理员、本人结果沿用既有范围及配置。关闭快照子项停止展示；需要回退时只撤销本节增量，不改权限、填写工作区、草稿、提交、迁移和历史记录。
- 原开发工作树：后端 11 项和前端 322 项定向用例通过，UI 规则、类型检查、构建通过；评估页扩大回归及单独复跑有两项团队／关注结果的报表筛选断言失败（多发一次筛选请求），不在本轮修改范围。未跑本轮 Chromium、真实业务账号/API、PostgreSQL 或生产验收，不勾选整卡；未部署。
- 主分支基线 `a7cd14c5` 隔离复验：前端 5 套共 504 项、后端 11 项（含 SQLite）通过，报表筛选失败未复现；UI 规则 0 违规，`git diff --check` 通过。

### T06 AC2–AC4 / T07 AC1–AC3：按个人开通状态统一更多参考（2026-12-18）

- 基线 `533b27da`。来源环节配置与角色分别校验，绩效沟通不继承上级配置；项目管理和团队查看使用成员只读来源，团队历史逐项目校验。已开通与进行中互斥，摘要不含未开通评分。停用沿用来源模板子项开关，无迁移。
- 后端 `test_performance_projects.py`、`test_performance_reference_detail.py`、`test_performance_auth_context.py` 定向 145 通过（1 条警告），含 SQLite、ASGI、提交后未开通、开通后仍有待办、模板关闭、本人回避和撤权拒绝。前端 10 套定向 616 通过，UI 增量检查 0 违规，类型检查与构建通过。
- 提交前复核：沟通转交按有效处理人、虚线上级按实际字段角色、本次已开通任务按来源可见环节；校准不新增本次开通详情。验证跨周期模板关闭、开通后无可见评级、团队身份映射缺失和参数越界。Chrome 合成接口验证切换员工时草稿保存失败留页，重试成功再同页跳转。
- 本机 Chrome 合成 API 实点进行中与已开通详情：新页无 opener，URL 无凭证，没有触发登录请求；1280px 上下卡 x=148、宽 984px，390px 上下卡 x=26、宽 338px；另测团队与 HRBP 进行中详情。未验证真实飞书租户、真实项目四入口、PostgreSQL 或生产，不勾选整卡。

## CR-011-T08 成员详情的截止与开通提示（2026-12-04）

- [ ] 本地实现与定向验收完成，真实账号/API 与 PostgreSQL 未验收。依据用户确认方案及本 CR 的 AC1–AC3、交互 §10；原抽屉、页签和 360° 提示为视觉基线，不另建页面或蓝图。
- 边界：现有 `projects_router.py`、前端绩效 API 类型、共享评估详情抽屉及其项目管理／团队入口、相应既有测试、本 CR。只读 DTO 从开通记录及流程快照派生 `opening_method`（`manual`/`automatic`/`null`）与 `is_final_evaluation`；截止时间和提交状态沿用当前页签。无写入、权限、迁移、外部系统或发布改动；回退仅撤销本卡增量。
- 验收：过期前后自动切换、切签用本环节时间、已提交／未配置／无任务不误报。人工开通与逾期未提交同时出现，正常开通原文不变；历史缺姓名降级，未开通不显示；团队超范围仍拒绝。
- 前端：`npm --prefix hr-portal/frontend test -- src/components/performance/PerformanceReviewEvaluationDrawer.spec.ts src/views/performance/ProjectManagement.spec.ts src/components/performance/PerformanceReviewer360Preview.spec.ts --no-cache --silent` → 226 通过；`Review.spec.ts` 定向团队／关注入口 4 通过。`npm --prefix hr-portal/frontend run build` 通过；相关 Vue 文件 UI 规则 0 违规。
- 后端：`hr-portal/backend/.venv/Scripts/python.exe -m pytest hr-portal/backend/tests/test_performance_projects.py -k 'member_opening_metadata or team_detail_shared_response or management_detail_defaults_latest' -q --tb=short` → 6 通过；整文件 1299 通过、5 跳过、3 失败。内存对照移除本轮生产代码增量后，仍复现原有两项 360° 策略断言及一项「更多参考」`project.status` 夹具错误，未修改这些用例的业务口径。
- 主分支基线 `425928dd` 隔离复验：前端定向 230 项、后端定向 6 项通过，UI 检查 0 违规。后端整文件仍为 1299 通过、5 跳过、3 失败；三项失败均在未修改的同一主分支上复现。未操作部署。
- Chromium 桌面合成数据：姓名 `rgb(51, 112, 255)`、警示底色 `rgb(255, 243, 229)`，GMT+8 时间和双提示共存、黄条位于空态上方，页面异常 0。已检查独立截图 `%TEMP%/cr-011-t08-lNoZnW/CR-011-T08-implemented-result-notices.png`；非真实业务账号或生产证据。
- AC5 终评锁定非空态修复：两个确认入口使用当前终评页签的截止时间切换锁定／提交提示，保留原只读正文、空态、其他入口和写入限制。主分支基线 `023a1b95` 上定向运行 `PerformanceReviewEvaluationDrawer.spec.ts`、`Review.spec.ts`：325 项通过；`npm run check:ui-diff -- HEAD` 新增违规 0 处。未作真实账号或生产验收。

## CR-011-T09 提示条姓名统一展示（2026-12-04）

- [x] 依据本 CR 的 AC1–AC2 和交互 §11，只调整既有提示的姓名样式，无新页面或蓝图。
- 边界：复用 `PerformanceMemberIdentity`、`PerformancePromptNotice` 和 `PerformanceReviewCompletionNotice`。原提示条接受纯文本或在前端分离的「前文／姓名／后文」，不解析整句或拼 HTML。开通、提交、复议调用方继续使用原数据和可见性。无 API、权限、数据库或外部系统变更。
- 开发工作区 Chromium 合成数据：普通与带编辑操作的提示条在 280px 下仅姓名为绩效蓝，长姓名省略并保留全名，正文色不变；修改全局颜色 token 后两个场景同步变化。未使用真实账号或部署。
- 主分支隔离复验：Vitest 运行 `PerformanceMemberIdentity.spec.ts`、`PerformanceReviewEvaluationDrawer.spec.ts`、`Review.spec.ts`、`ProjectManagement.spec.ts`，424 项全部通过；`npm run build` 通过；6 个相关 Vue 文件 UI 规则检查 0 违规，`git diff --check` 通过。隔离版 Chromium 同样验证 280px 下的姓名截断、全名、全局 token 更新及编辑按钮保留。
