# CR-005 原子任务

## 执行契约

前置：2026-10-20 用户明确要求基于已采集参数及拆解开发，缺失部分暂不像素还原；spec.md v1 冻结配置保存契约，不执行调度/发送。必读 Spec 002 START_HERE/baseline、ADR-001，Spec 012 START_HERE/UI/guardrails/A01/A02/A05/N00 及本目录 spec/ui-interaction。共享 models.py、api/performance.ts、tokens.css 仅串行局部追加；不得覆盖 PM-T003/PM-T007 改动。禁止修改权限注册、main.py、现有迁移、周期/项目/任务服务。

- [ ] CR-005-T01 规则持久化与接口
  - 类型：backend/API/migration；输入输出：spec.md v1，todo_task_rule 完整原子替换，其他字段不变。
  - 允许：backend/app/performance/notification_settings_router.py、models.py 中 PerformanceNotificationSetting；新增 backend/alembic/versions/0261_performance_todo_notification_rule.py；更新 backend/tests/test_performance_notification_settings.py。
  - 权限：沿用 performance.configuration.manage，403 拒绝；422 校验；事务/行锁/审计沿用现有服务。
  - Given 旧数据或空设置；When GET、规则 PATCH、旧开关 PATCH；Then 默认一致、重开保留、兄弟字段不变、重复无新审计、非法输入不写。
  - 命令：python -m pytest tests/test_performance_notification_settings.py；alembic heads；可用隔离数据库时 upgrade/downgrade 验证。
  - 2026-10-20 证据：主会话复跑 `python -m pytest tests/test_performance_notification_settings.py` → 19 passed，1 个 python_multipart 弃用警告；`python -m alembic heads` → 唯一 0261_performance_todo_notification_rule，down_revision=0260_performance_other_settings。已审阅 DTO、JSONB、PATCH 行锁/事务与审计差异。
  - 容器部署补验：本机 desktop-linux / APP_ENV=dev 中已验证隔离事务 Schema 的 PostgreSQL upgrade、旧行默认值、JSONB 写入回读、downgrade 保留行、重新 upgrade，最后整体回滚隔离 Schema。首次发现 JSON 默认值使用 sa.text 时冒号被识别为绑定参数，已在尚未应用的0261中改为字符串 server_default，复验通过。随后本机运行库0260→0261升级成功，frontend/backend镜像在Docker内构建并替换；健康接口200且DB正常、nginx -t通过、容器内19项测试通过（2个依赖弃用警告）；已部署前端资源与OpenAPI含todo_task_rule，匿名API401。
  - 未完成：登录用户通过真实UI→API→数据库→重开完整端到端验证；本任务保持未勾选。仅本机开发容器部署，未操作远程生产环境。

- [x] CR-005-T02 三态弹窗与页面接入
  - 类型：frontend；依赖 T01 契约，蓝图为 ui-interaction.md v1（用户本轮继续开发指令确认已有截图/拆解，缺失选项仅基础实现）。
  - 允许：frontend/src/components/performance/PerformanceTodoNotificationDialog.vue、PerformanceTimeField.vue、performanceTodoNotificationRule.ts 及同名 spec.ts；PerformanceNumberInput.vue/.spec.ts；PerformanceFormItem.vue；PerformanceNotificationRuleSummary.vue；PerformanceNotificationSettingsCard.vue/.spec.ts；views/performance/NotificationSettings.vue/.spec.ts；api/performance.ts 通知 DTO；styles/tokens.css 通知 token。
  - 禁止：改第三方库、日期时间组件、其他通知的编辑行为、PM-T007、路由和权限扩大。
  - 输入输出：已保存规则 → 独立草稿 → 当前分支校验 → confirm 事件 → 页面 PATCH；成功更新摘要、失败保留草稿、取消不写。
  - UI：/performance/settings/system/notifications；管理员入口及 U 操作；三态/加载/校验/错误/无权限；680px，自适应宽，token。PNG：ui-blueprints/CR-005-T02-implemented-todo-notification-daily.png（另附 specified/weekly/mobile）。
  - Given 已加载设置；When 编辑、切换、取消、确定、失败重试、刷新；Then 不早写、不串分支、不重复提交、重开一致。
  - 命令：npm test -- 对应通知/时间/数字 spec；npm run build；实际浏览器走查。
  - 2026-10-20 证据：8 个通知/控件 spec 共 39 passed；`npm --prefix hr-portal/frontend run build`（vue-tsc + vite）通过，只有 @vueuse PURE 注释移除警告；实际 Vite 5175 + Playwright 使用 API fixture 走查三态、多选、校验、时间浮层（2201）、失败保留/重试、刷新重开及390px窄屏无页面横向溢出，无 pageerror。保存请求仅含 todo_task_rule，未接真实DB。日态实际宽680px、高454px（含额外未接发送提示），周多选换行时482px。
  - 证据 PNG：../../ui-blueprints/ 下 CR-005-T02-implemented-todo-notification-{daily,specified,weekly,time-picker,mobile}.png（路径实际为 specs/002-performance-management/ui-blueprints/）。代码与API fixture验收完成，数据库联调不在本项通过声明内。

- [x] CR-005-T03 指定天数补采还原
  - 类型：frontend/UI；前置T02；用户2026-10-20授权根据补采JSON开发，蓝图为 ui-interaction.md 天数多选补采v2；Spec012 N000/N00通用合规，不更改数仓任务。
  - 必读：Spec002基线/ADR-001、本目录spec/ui-interaction、Spec012 START_HERE/UI/guardrails/A01/A02/A05/N000/N00。
  - 允许：frontend/src/components/performance/PerformanceSearchSelect.vue/.spec.ts、PerformanceTodoNotificationDialog.vue/.spec.ts；本目录现有文档及T03独立PNG。共享组件串行局部修改，默认行为兼容；不新增业务组件或依赖。
  - 禁止：后端、DTO、迁移、权限、路由、其他通知、PM-T007及其未提交变更；不改时间/周模式或触发发送；不主动部署。
  - 输入输出：既有规则草稿；常用选项1..100加已存范围外值；整行多选/反选、右侧对勾、已选标签删除；事件及PATCH结构不变。
  - UI：/performance/settings/system/notifications，指定模式首个下拉；240px滚动视口、32px选项步长、沿用token；选中后保持展开。超宽标签未采实，保留现有换行。独立PNG：../../ui-blueprints/CR-005-T03-implemented-todo-days-selected.png。
  - Given 首次或旧值打开；When 滚动至100、选多项/再次点击/删除标签/关闭重开/取消；Then 选项完整、草稿同步且不提前保存、旧值不丢。默认下拉与星期回归不变。
  - 测试：在既有PerformanceTodoNotificationDialog.spec.ts内覆盖SearchSelect变体与默认行为，并回归通知相关组件/页面spec；npm run build；实际Vite浏览器+API fixture，读取实际截图。后端/迁移测试不适用（无改动），真实DB登录E2E仍归T01，不以fixture冒充。
  - 完成定义：开发、组件回归、构建、浏览器、截图与证据均通过后主会话勾选；失败/未跑如实记录。
  - 2026-10-20 证据：`npm --prefix hr-portal/frontend test -- src/components/performance/PerformanceTodoNotificationDialog.spec.ts src/components/performance/PerformanceTimeField.spec.ts src/components/performance/performanceTodoNotificationRule.spec.ts src/components/performance/PerformanceNumberInput.spec.ts src/components/performance/PerformanceAudienceRuleEditor.spec.ts src/components/performance/PerformanceCalibrationConditionGroup.spec.ts src/components/performance/PerformanceNotificationSettingsCard.spec.ts src/components/performance/PerformanceNotificationMethodsCard.spec.ts src/components/performance/PerformanceNotificationDisableConfirm.spec.ts src/views/performance/NotificationSettings.spec.ts src/views/performance/CycleManagement.spec.ts` → 11 files / 84 passed；`npm --prefix hr-portal/frontend run build` → vue-tsc + vite通过（50.56s，仅现有@vueuse PURE警告）。首次新增测试的嵌套挂载点击失败，改为受控SearchSelect测试后复跑全部通过；真实弹窗状态同步由浏览器另验。
  - 真实Vite 5175 + Playwright + 隔离API fixture验证：1..100共100项，视口240px/行32px/总高3200px，scrollTop2960到100，右勾/标签/反选/删除/重开/取消不PATCH/确认仅todo_task_rule/刷新回显、旧0/150/365保留、周模式仍默认方框、390px页面不横溢；无pageerror。当前桌面浮层宽172.66px随字段宽度，未强锁源165px；未复制源虚拟列表内部实现。
  - 已生成并读取真实截图：../../ui-blueprints/CR-005-T03-implemented-todo-days-{selected,bottom,mobile}.png。未创建独立脚本或测试文档，未改后端/DB/权限/PM-T007；未部署本次更新，未提交推送；T01真实登录DB端到端仍未完成。

- [x] CR-005-T04 日期类型修正
  - 输入：用户2026-10-20明确第二个下拉为自然日/工作日，浮层与勾选样式沿用第一处；保留原单选契约，不推断为两个日期类型并存。
  - 必读：本目录spec/UI，Spec002基线/ADR-001、Spec012 UI/guardrails/A01/A02/A05/N000/N00。
  - 允许：PerformanceSearchSelect.vue、PerformanceTodoNotificationDialog.vue/.spec.ts、performanceTodoNotificationRule.ts/.spec.ts，api/performance.ts中通知DTO局部修改；backend/app/performance/notification_settings_router.py及tests/test_performance_notification_settings.py；本目录文档和T04独立PNG。共享文件串行局部编辑，保护角色配置等已有改动。
  - 契约：day_kind=calendar_day或working_day，默认calendar_day；JSONB已有字段兼容，无迁移；PATCH完整规则、审计/权限不变。仅保存日期类型，不计算工作日或发送。日/周模式无新增控件，原摘要不变。
  - UI：指定模式第二下拉，复用SearchSelect opt-in右勾；自然日/工作日单选，选中后关闭；相同行高、浮层皮肤和主题token，2项自适应高度；路由/角色不变。截图 ../../ui-blueprints/CR-005-T04-implemented-todo-day-kind.png。
  - Given旧calendar_day或新working_day；When切换/取消/确认/刷新重开；Then不提前写、准确提交回显与摘要；非法day_kind拒绝，旧默认兼容，第一多选/其他默认下拉不回退。
  - 验证：现有通知前端spec、后端通知pytest、npm run build、真实Vue浏览器+隔离API fixture和截图。真实登录DB E2E仍归T01，不主动部署；完成证据齐全后勾选。
  - 2026-10-20证据：`python -m pytest tests/test_performance_notification_settings.py -q` →24 passed /1 python_multipart警告；含两日期类型PATCH/GET、非法字符串/数组/null的422且不写、单改day_kind审计、同值幂等、旧开关不覆盖工作日。`npm --prefix hr-portal/frontend test -- src/components/performance/PerformanceTodoNotificationDialog.spec.ts src/components/performance/performanceTodoNotificationRule.spec.ts src/components/performance/PerformanceNotificationSettingsCard.spec.ts src/views/performance/NotificationSettings.spec.ts src/components/performance/PerformanceAudienceRuleEditor.spec.ts src/components/performance/PerformanceCalibrationConditionGroup.spec.ts` →6 files /55 passed；`npm --prefix hr-portal/frontend run build` →vue-tsc+vite通过（52.71s，仅现有@vueuse PURE警告）。
  - 实际Vite5175+Playwright+隔离API fixture：第二下拉只读、两项单选、唯一右勾、32px行/64px浮层/z-index2201；取消不PATCH；失败保留工作日草稿和旧摘要；重试仅PATCH todo_task_rule、刷新重开显示工作日；第一多选不变，390px无页面横向溢出，无pageerror。已生成并读取T04桌面与mobile两个独立PNG，未接真实登录DB。
  - 无新迁移或回填，不改已应用0261；未部署、未commit/push。部署需先后端支持working_day再更新前端；若已保存working_day，回滚旧后端会因旧响应DTO不识别枚举而失败，需兼容该值后再回滚。外部调度/工作日日历/真实通知仍未实现；其他会话角色配置和授权文案改动未覆盖。

- [x] CR-005-T05 时间浮层补采还原
  - 用户2026-10-20提供通知时间-浮层滚动与滚动条.json并要求完成开发；依赖T02，引用ui-interaction.md时间补采v4及Spec012 N000/N00通用检查。
  - 允许：PerformanceTimeField.vue/.spec.ts、styles/tokens.css局部新增语义token、本目录现有文档和T05独立PNG；不覆盖其他会话改动。禁止后端/DTO/迁移/权限/路由/其他业务/部署。
  - 契约：纯HH:mm不变；小时00..23、分钟00/30，保留旧配置非半点分钟；滚动不改变值，点击项仅更新编辑草稿，浮层保持展开（源点击行为未采实的本地约定）；外部点击/Esc关闭，禁用不可编辑。
  - UI：双70px列、240px视口、32px步长/30px行本体/208px尾白；8px原生滚动条、透明轨道、圆角滑块，悬停与键盘焦点可见、可拖动；复用Element Plus浮层/输入框，不重写定位/外部点击基础设施，无新依赖；源选中伪元素未采实，用本系统token标记选中。
  - 验证：TimeField和通知相关既有spec，npm run build；真实Vue+隔离API fixture验证两列滚轮/拖条/点击/重开/取消/失败/保存回显、Esc与窄屏；独立PNG ../../ui-blueprints/CR-005-T05-implemented-time-{panel,scrollbar,mobile}.png。后端和迁移测试不适用（无改动），真实登录DB仍归T01。
  - 完成定义：代码、测试、构建、实际浏览器、读取截图和证据齐全后勾选；未跑/失败如实记录。
  - 2026-10-20已验证：`npm --prefix hr-portal/frontend test -- src/components/performance/PerformanceTimeField.spec.ts src/components/performance/PerformanceTodoNotificationDialog.spec.ts src/components/performance/performanceTodoNotificationRule.spec.ts src/components/performance/PerformanceNotificationSettingsCard.spec.ts src/views/performance/NotificationSettings.spec.ts` →5 files /44 passed。首次对子组件setProps的测试写法报错已修正并复跑通过；最终`npm --prefix hr-portal/frontend run build` →vue-tsc+vite通过（1m3s，仅现有@vueuse PURE注释移除警告）；本次指定文件diff --check通过。
  - 真实Vite5175+隔离API fixture：两列70×240、30px行/32px步长/208px尾白，总高976/272、初始scrollTop320/0；独立滚轮736/32不改时间；可见Chromium中8px原生滑块拖动从736到0，值不变。headless覆盖式滚动条未命中，拖动通过结论仅来自可见浏览器。点击、键盘、Tab循环、Esc分层关闭、外部关闭、取消不PATCH、失败保留09:30/重试/fixture刷新回显、三态共用、旧09:05不取整、390px无页面横溢通过，无pageerror。T05三张实际PNG已生成并读取；外框142×246（源142×245.33，未强锁缩放小数边框）。未真实登录DB、未发送、未部署/提交/推送，保护其他会话改动。

- [ ] CR-005-T06 日报通知整体复用
  - 类型：frontend/API/migration；输入为用户2026-10-20要求及spec v2、UI v5；复用现有弹窗不复制正文，标题为编辑绩效进度日报通知。
  - 必读：Spec002基线/ADR-001、本目录spec/UI、Spec012 A01/A02/A05/N000/N00/U00与UI/guardrails/testing；无UCP。
  - 允许：PerformanceTodoNotificationDialog.vue/.spec.ts、PerformanceNotificationSettingsCard.vue/.spec.ts、performanceTodoNotificationRule.ts/.spec.ts、NotificationSettings.vue/.spec.ts；api/performance.ts通知段；notification_settings_router.py、test_performance_notification_settings.py、models.py仅PerformanceNotificationSetting；新增经协调的下一线性日报迁移；现有CR005文档与T06独立PNG。
  - 共享文件只串行局部修改，保护PM-T003/PM-T007/角色/项目与其他会话；禁止改既有迁移、权限、路由、第三方、周期/项目/任务服务、token、调度/发送；不主动部署/提交/推送。
  - 契约：progress_daily_rule独立JSONB，复用规则校验，默认daily/1/18:00/person/不屏蔽，其他字段同待办默认；GET/PATCH同接口、配置权限、200/403/422、完整替换/原子事务/审计。规则与开关及兄弟规则不相互覆盖；空设置GET不写，旧行迁移后默认一致。
  - UI：沿用680px三态和下拉/时间/错误/忙碌/焦点/窄屏行为，同一实例按目标传标题及规则；日报可编辑、环节启动仍禁用、无U不显示。独立PNG ../../ui-blueprints/CR-005-T06-implemented-progress-daily-{dialog,mobile}.png；关联N01通用合规。
  - Given旧设置/已保存两种独立规则；When打开日报、切换三态、取消、保存失败/重试、刷新重开、改待办/开关；Then仅日报规则按需变化，失败保留草稿和摘要，旧待办不受影响。
  - 测试：现有通知后端pytest、前端通知5spec、npm run build；隔离PostgreSQL事务Schema升/降/旧行/回读/回滚；真实Vue+API fixture浏览器走查及截图。真实登录DB链路另记未跑，不冒充通过。
  - 2026-10-20证据：后端`python -m pytest tests/test_performance_notification_settings.py -q` →42 passed、1 python_multipart弃用警告；前端通知5spec（TimeField/Dialog/rule/card/page）→49 passed。首次两轮卡片兄弟DOM不变断言未考虑新增可编辑按钮的saving禁用属性，修正比较并显式验证禁用/恢复后49项通过；未删除状态断言。
  - 实际Vite5175+Playwright+隔离API fixture：日报标题/默认18:00、三态共用、星期右勾多选、时间双列、取消无PATCH、失败保留草稿与旧摘要、重试仅PATCH progress_daily_rule、刷新回显、待办10:00未改、390px无页面横溢通过，无pageerror。两张T06独立PNG已生成并读取；真实登录DB未跑。
  - 构建：首次失败于其他会话OtherSettings.spec.ts的176/177/185行类型错误；所属会话修复后，本会话复跑`npm --prefix hr-portal/frontend run build`（vue-tsc+Vite）退出0，仅现有@vueuse PURE注释警告，未修改其测试。
  - 迁移：确认0265实际落盘与唯一head后新增0266_performance_progress_daily_rule，down_revision=0265_performance_reviewer_360_tags；`python -m alembic heads`唯一0266。APP_ENV=dev的本机backend容器内执行0266真实upgrade/downgrade：隔离事务Schema旧行默认18:00、新行默认、JSONB写入回读、待办规则不变、降级保留两行、再升级均通过；最终回滚并核验隔离Schema不存在，未迁移public。后端通知再跑42 passed/1警告，指定文件diff --check通过。
  - 未完成：真实登录UI→API→DB→重开端到端仍未验收，T06保持未勾选；代码、前端构建、API测试、UI fixture及隔离迁移已就绪，不等同共享发布已就绪。0265所属会话模型/router尚待合入；须由统一部署窗口确认全部改动就绪、先补实际库0266再重启应用，禁止缺列启动。未部署、提交、推送或发送。完成定义：真实持久化链路验收补齐后主会话勾选，不以fixture替代。

- [x] CR-005-N01 UI 合规与回归
  - 类型：acceptance；关联 Spec 012 N00/N000 通用规则，不更改该数仓 Spec 的领域任务状态。
  - 允许：本目录文档及 CR-005 独立 PNG。
  - 校验：复用壳/单选/下拉/数字/按钮；无新主色；10px 用 spacing-25；浮层高于弹窗；错误定位字段；窄屏不溢出；来源选项与暂定选项区分；无凭证/UCP/发送副作用。
  - 2026-10-20 证据：主会话已读取五张实际UI截图，修正纯时间宽度300px/右侧时钟与2201浮层；修正选择后残留必填错误。布局复用统一壳，新增2个语义token；未改全局主色/路由/权限/UCP/PM-T007。39项聚焦测试、构建及真实前端+模拟API浏览器走查通过。403加载、Portal无U按钮隐藏在组件测试覆盖；生产与实际DB未验收，不属于本次UI通过结论。

- [x] CR-005-T07 绩效选择框统一及周选择顺序持久化
  - 前置/权威：2026-10-27用户确认7项源交互、全绩效统一组件/token及刷新重开保序，明确要求开发验收；spec v3 / UI v6；Spec002基线/ADR001、Spec012 A01/A02/A05/N000/N00/U00/UI守则。
  - 允许：components/performance/*Select*.vue及共用标签、相关选择框调用与样式；tokens.css；通知Dialog/rule与backend/app/performance/notification_settings_router.py；现有前后端测试和必要新增组件测试；本目录现有文档及T07独立PNG。共享文件局部串行编辑，保留其他会话改动。
  - 禁止：生产/部署/提交推送、迁移、路由/权限/通知发送、普通checkbox和非绩效选择器、周期快照/API规则变更；days_before继续排序。
  - 契约：现有GET/PATCH和200/403/422、审计事务不变；仅weekdays改为保序去重；所有选择器保持业务值类型、禁用和搜索，普通列表右勾，组织树保留层级；单行 +N悬停可删除补位。
  - Given非自然顺序选择且超宽；When选择/删除/悬停/保存/刷新/重开；Then右勾、无左方框、单行、隐藏项计数和补位正确、周数组经UI→API→DB→GET→重开不重排。失败不写/不丢草稿、权限拒绝、旧值不丢、单选不回归。
  - 测试：新增共享选择器组件spec并回归绩效相关spec、后端通知pytest、vue-tsc+Vite；真实浏览器截图及本机开发PostgreSQL持久化验证（验后恢复原配置，不改结构）。独立PNG：../../ui-blueprints/CR-005-T07-implemented-select-overflow.png。
  - 停止：不部署；只撤销本任务局部变更，不整体回滚工作区或删除历史配置。完成定义：开发、组件/API、构建、真实UI与数据库链路及证据全部完成后勾选；未跑单列。

  - 2026-10-27完成证据：共享壳 `PerformanceSelectShell` 测量实际标签与计数宽度；`PerformanceSelectTag` 统一主框/悬停浮层/非交互测量副本；`PerformanceSearchSelect` 按值数组取标签，默认统一右勾。RoleMultiSelect/MultiSelect迁入共享组件，组织树选中标签保序，原生部门/人员/校准条件/复议/评级/矩阵下拉迁入共享入口；描述型/数值型Element选择器添加绩效专用token适配类，保留原值类型/描述和交互。执行人/指标/评估项/组织节点的专用样式消费同一选项token。普通checkbox与非绩效选择器未改。共享文档更新 frontend/docs/design-system.md 的“绩效选择框”章节。
  - 后端：`cd hr-portal/backend && DB_HOST=127.0.0.1 python -m pytest tests/test_performance_notification_settings.py -q` → **44 passed**，1条既有python_multipart弃用警告。覆盖待办/日报保序去重、GET重开、仅换序写审计、同值幂等、days_before仍排序、非法值/无权限拒绝；无需迁移。
  - 前端最终核心验收：`npm --prefix hr-portal/frontend test -- src/components/performance/PerformanceSearchSelect.spec.ts src/components/performance/PerformanceTodoNotificationDialog.spec.ts src/views/performance/NotificationSettings.spec.ts src/components/performance/PerformanceRoleMultiSelect.spec.ts src/components/performance/PerformanceRatingControl.spec.ts src/components/performance/PerformanceHrbpPermissionDialog.spec.ts --maxWorkers=2 --minWorkers=1` → **6 files / 54 passed**。宽度测量、+N预留、无+0、隐藏项/主项删除补位、resize不主动重排、旧值显示、禁用、单/多选、右勾、失败与重开均覆盖。
  - 扩展回归：通知/时间/校准条件/复议多执行人/评级/矩阵/人员范围/工作台/规则选择共**14 files / 90 passed**；流程模板TS+已有JS测试镜像、角色TS+JS、评级最终复跑**5 files / 111 passed**；选择器/HRBP/周期多模板/通知卡片复跑**4 files / 47 passed**。各组有重叠，不累计冒充独立用例数。同步的JS测试镜像只限本次受影响的角色、流程模板；SelfSummaryTask原有JS测试改用共享选择器事件，9文件集成复跑**208 passed**。
  - 构建：`npm --prefix hr-portal/frontend run build` → **vue-tsc + Vite退出0**，最终构建53.01s，仅@vueuse现有PURE注释警告。指定文件 `git diff --check` 通过。
  - 真实链路：现有Vite5175 + 临时本机API8013（当前源码，lifespan off，不执行startup/迁移）+ 本机APP_ENV=dev PostgreSQL127.0.0.1:5432，真实admin认证，浏览器仅转发/API传输，不mock成功响应。待办UI依次选[5,1,3,7,2,4,6]，日报选[3,1,6]；真实PATCH请求、服务返回、独立SQL查询JSONB数组、GET、刷新及重开均保持相同顺序；两条规则独立。验收finally通过API恢复原始两条配置，并GET逐字段比较一致；保留真实审计，未删证据。临时API进程已停止，既有服务不重启。
  - 实际浏览器：桌面1440×960与390×844主框32px、单行；桌面可见周五/周一/+5，悬停仅显示其余5项；隐藏项可删除、可见项删除后补位；窗口变大不主动重排。右侧选项勾选，无左方框；工作台Element状态筛选另验右侧16px勾选、12px右距及共享token。保存中取消/确定/关闭均禁用；503失败为刻意模拟，草稿保留且取消不写；成功持久化链路为真实API/DB。上述浏览器无pageerror。
  - 独立PNG（均已读取检查）：../../ui-blueprints/CR-005-T07-implemented-select-{overflow,checkmarks,mobile,element-adapter}.png。范围为组件及代表入口验收，不宣称每个绩效页面均完成手工穷举。
  - 全量回归限制：`npm --prefix hr-portal/frontend test -- src/components/performance src/views/performance src/layouts/PerformanceAdminLayout.spec.ts src/layouts/PerformanceLayout.spec.ts --exclude '**/*.spec.js' --maxWorkers=3 --minWorkers=1` → **119 files通过/10 files失败，938 tests通过/10失败**。10项用Vite pre-load插件在内存替换本次相关选择器为HEAD版本进行只读对照，工作区不改；**同样37通过/10失败**，确认不是本次选择器变更引入。保留不修范围外问题，不宣称全量全绿。
  - 对照复现的失败：AuthorizationManagementPanel（surface-card硬编码CSS断言）、LevelConfigEditor（负数归一化期望）、PerformanceHrbpScopeSummary（测试缺Pinia）、PerformanceListToolbar（filter事件次数）、PerformanceMetricDimensionCreateDialog（规则节点结构）、PerformanceMetricFieldCreateDialog（按钮计数）、PerformanceProjectTimeSettings（UUID fallback期望）、WorkflowNodeBasicFields（字段数量）、OtherPermissionSettings（旧保存按钮class）、SubjectVisibilitySettings（硬编码字体断言）。早期含旧JS镜像全量运行53失败，不能以该历史结果或排除JS后的结果互相替代；最终受影响JS镜像另有专项通过证据。
  - 边界：仅T07标记完成，T01/T06的历史整卡状态不借此次周选择链路补验整体勾选。未部署远程/本机容器、未commit/push、无新migration、未改权限/周期快照或发送；已有无关工作区变更保留。生产与逐页完整人工验收未运行，不属于本次通过结论。

- [x] CR-005-T08 环节启动通知弹窗像素还原
  - 用户授权：2026-11-18依据REA评估实现弹窗，暂不配置节假日设置；spec v4 / UI v7，适用Spec012 N000/N00/U00共享组件和状态规则。
  - 允许：新增PerformanceStageStartNotificationDialog.vue；NotificationSettings.vue/.spec.ts、PerformanceNotificationSettingsCard.vue/.spec.ts；tokens.css及必要的共享Popover宽度类型支持；本目录现有文档和T08独立PNG。
  - 输入输出：打开→不屏蔽草稿→单选切换→取消/关闭/Esc/确定结束草稿；不PATCH、不改摘要、不提示保存成功，重开重置。
  - 范围：现有路由、管理员U入口；680×214px、共享壳/表单/单选/提示/按钮、token，无新增依赖。禁止后端/API/迁移/日历/调度/权限扩大/周期快照/生产或部署。
  - Given设置已加载且具备U；When打开、切换、取消或确定、重开；Then布局匹配、草稿独立、无请求且摘要不变。无U隐藏；保存中不开放；原待办和日报入口保持正确。
  - 验证：既有页面/通知卡片/共享提示相关spec、类型检查及构建；实际Vue浏览器桌面与390px交互、计算样式与截图。持久化和后端测试不适用，本项不实现配置保存。
  - 独立PNG：../../ui-blueprints/CR-005-T08-implemented-stage-start-{dialog,mobile}.png。停止仅撤销本任务局部改动，不回滚其他变更。
  - 2026-11-18验收：通知页面、通知卡片、待办弹窗、共享信息提示、共享弹窗壳5个spec共53项通过；`npm --prefix hr-portal/frontend run build`类型检查及Vite构建通过，仅既有@vueuse PURE注释警告。本轮文件diff --check通过。
  - 实际Vite5175 + Chrome + 隔离API fixture：桌面680×214、标题72、正文62、标签24、单选22、按钮80×32且间距12，提示宽366；390px视口弹窗358×214，document.scrollWidth=390。切换→取消/确定→重开均复位不屏蔽，Esc关闭，无非GET请求、无pageerror；权限隐藏与忙碌拒绝由页面测试覆盖。两张独立实际PNG已读取核对。
  - UI局部样式使用显式业务类限定的global选择器命中Teleport壳，避免scoped deep未命中造成209px高度。共享Popover新增CSS字符串宽度支持，数字/auto默认行为回归通过。未配置节假日日历/持久化/发送，无后端、迁移、部署或提交推送；其他会话改动保留。

- [ ] CR-005-T09 待办、启动与进度日报接入通知调度（两批通知开发中的关联项）
  - 规则：北京时间；工作日按周一至周五，无节假日和调休表。沿用已保存规则及业务权限，不覆写历史配置，不追发启用前的通知。
  - 后端：沿用 `scheduled_jobs` / `job_runs`，通过 `0339_perf_lifecycle_notices` 业务投递队列幂等领取；派发前复核任务、收件人和权限。测试接收或仅预演不计真实送达。
  - 证据：数据库连接隔离下，7 个关联后端测试文件 1814 项通过、6 项跳过；后续通知配置与复议定向回归 110 项通过（与前项有重叠），通知设置与催办导航组件 32 项通过。后端编译及 Alembic 离线升降级 SQL 生成通过，唯一 head 为 `0340_perf_employee_grants`。本机 Docker 引擎不可连接，未做隔离 PostgreSQL 迁移、真实飞书投递或链接点击验收，保持未勾选。
  - 三处补齐：校准合并按直属上级/HRBP 分别带入变更名单；沟通执行人进入既有催办容器的本人待沟通任务列表；离职提醒按周期、离职评估人、HRBP 合并，同员工跨项目去重。复用投递记录标识，服务端校验收件人和当前权限；不新增迁移、页面或菜单。
  - 本轮后端：通知配置、复议生命周期、周期、项目、成员催办 5 个测试文件 1758 项通过、6 项跳过；FastAPI 路由参数校验、跨人/跨周期拒绝、跨项目汇总、任务转授/完成/逾期不可提交后的过滤已覆盖；编译和 OpenAPI 检查通过。
  - 本轮前端：项目管理、绩效评估、催办导航、催办组件 4 个测试文件 389 项通过；追加权限失效后清空旧列表用例，2 个催办相关文件复跑 65 项通过（有重叠，不累加）。Vite 构建通过，UI 规则检查 0 违规。
  - 主线基线 `744227e2` 上复验：后端 8 个文件 1861 项通过、6 项跳过；前端 4 个文件 398 项通过，TypeScript 与 Vite 构建通过，主线 UI 差异检查无新增违规。迁移仍为单一 head `0340_perf_employee_grants`，未新增迁移。
  - 端到端复验：本地 Vite + FastAPI（关闭 lifespan 和消息投递）+ 真实 Chromium。未登录时，校准直属上级、校准 HRBP、沟通执行人、离职 HRBP 四个入口均显示登录页，沟通入口的回跳参数已实查保留；团队成员、HRBP 成员、沟通任务三条实际 HTTP API 均返回 401。Docker 引擎不可用、隔离 PostgreSQL 未监听，健康检查 `db.ok=false`；未登录收件人，不计成功落地、筛选或办理验收。未发飞书消息、未触碰生产；本卡保持未勾选。
  - 卡片格式修正：新生成的绩效通知正文中，已有项目名和环节名统一加粗，标题维持纯文本；通用按钮及手动催办预览统一为「前往创梦绩效」，专用按钮、链接和发送规则不变。不重写已入队正文，旧通用按钮在发送时归一。后端关联回归 1745 项通过、5 项跳过，通知设置文件追加断言后复跑 75 项通过（与前项重叠）；前端催办预览与评估抽屉 135 项通过。预览组件仅改按钮文案，UI 全文件检查仍有 44 处既有样式违规。37 张样例离线校验通过，未部署或实发，不替代飞书客户端验收。
  - 2026-12-12 原生提及：在现有业务正文内按员工身份标记姓名，复用绩效专用应用解析已验证的 Open ID。在正常投递的专用应用单人私聊中，带有效人员数据时共享卡片构建器以 JSON 2.0 渲染蓝色原生 `@`；无法唯一解析、离职、身份切换、阻断或预览、仅发指定人、兼容 Portal 应用、群聊和旧队列不新增原生提及。不按姓名猜人，不补入原文未披露的 360° 评估人；不改变收件人、投递开关、调度去重、按钮或跳转，不新增发送链或迁移。两次受控私聊样例未观察到提及对象收到额外提醒，不代表飞书全场景静默；本次发布分支未实发，正式链路仍待验收。
  - 合并前复核：离职评估人和仅有历史快照绑定的操作人保留纯文本；同卡不同员工解析到同一 Open ID 时均不提及。额外的名片查找用独立保存点，查询失败保留原通知正文。查找结束后重新核对全局投递模式；若已切到限制模式，取消本次向原收件人发送。
  - 发布分支证据：在 `main` 基线 `8658f2c3` 上，飞书投递、通知配置、OKR、校准、复议生命周期、催办、周期、项目、评分差异通知、飞书 AI 通道和绩效单点登录 11 个测试文件共 1980 通过、6 跳过。额外的复议结果专项在发布分支和未修改基线均为 75 通过、4 失败（同四个测试的数据库夹具缺 `scalar`），未改该夹具。修改的 10 个 Python 文件均通过语法解析，OpenAPI 入口注册正常，Alembic 唯一 head 仍是 `0340_perf_employee_grants`。
  - 2026-12-14 到点入队：取项目实际启动与环节配置的较晚时刻，移除固定 3 分钟等待；保留分钟调度、30 分钟补偿、资格复核和已有队列。只合并同一有效时刻，按旧队列的收件人及任务去重；不补发、不启用旧通知。3 分钟仅保留为任务创建资格上限。原开发工作区通知及调度回归 501 项通过，1 项 PostgreSQL 专项未运行；覆盖 11:20:37 实际启动在 11:21 首轮入队、同时间合并、不同时间分批和旧合并记录不重放。无迁移、未实发或部署，本卡保持未勾选。
  - 同日正式业务通知口径见 PM-T008-T09：切换身份操作不再额外禁投；其中满足既有专用应用、全局模式与人员校验条件的正式通知，和本人操作应用相同的原生提及规则。显式预览、样例和测试汇总仍独立。
