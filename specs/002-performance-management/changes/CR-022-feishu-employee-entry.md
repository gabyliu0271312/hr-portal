# CR-022 创梦绩效飞书独立入口

状态：本地已验证双向切换；无真实租户或生产验收，未部署。关联 [REQ-ENTRY-001/003/004](../requirements.md)、[身份与入口基线](../integration.md)。

## 用户确认的边界

- HR Portal 提供员工主数据和头像；绩效应用读取 OKR；新应用不建第二套员工库，不覆盖 Portal 账号的飞书绑定，不依赖给全员开 Portal 账号。
- 在职有效员工能进入本人绩效。未创建、停用或禁用 Portal 账号，在绩效侧按同一规则处理：能办绩效，不获得旧 Portal 的入口或权限。
- 2026-12-17 后台独立授权：右上角「后台管理」、新标签页与直接访问后台只认当前绩效内部有效管理权限。无 Portal 账号的飞书员工同样适用；项目管理员仅限有权项目；切换员工身份时不显示也不进入后台。旧 `performance.admin` 菜单不再赋权或打开应用切换资格。`performance.app` 仅保留原 Portal 入口，不影响独立员工登录。
- 复用已有左上角切换框。只列可以实际登录的应用，不显示置灰或点了才报无权的 Portal 项。两边均有资格时可以双向切换。展示不是授权，切换请求时必须再次核验目标资格。
- 新应用申请机器人发消息、按联系方式解析用户 ID 及下述 OKR 只读权限。应用间 open_id 不混用；员工身份只认权威花名册的唯一匹配，不按姓名猜测。不回写既有周期或工作流快照。

## 2026-12-15 T02/T03：OKR 随绩效登录（取代此前 OKR 由 Portal 应用提供的约定）

- `PERFORMANCE_OKR_PROVIDER=feishu` 时，独立登录一并申请 `okr:okr.content:readonly`。使用既有回调、一次性 state 和 PKCE，浏览器只收到绩效 JWT。会话凭证加密存入 `0341_perf_okr_sessions`，与应用、员工、工号、身份绑定和单次登录关联；退出或成功切回 Portal 时删除对应记录。凭证缺失不阻断绩效登录，不回退到其他身份。`PERFORMANCE_OKR_OFFLINE_ACCESS` 默认关闭，发布 `offline_access` 后才可开启，轮换不延长绩效会话。
- Portal 切换器及站内绩效深链：可独立进入的员工无论旧菜单是否存在，均通过带 Portal 鉴权的 `GET /api/v1/performance/auth/feishu/portal-url` 发起登录；回调重新核验同一有效账号，错人拒绝。独立入口和飞书外部浏览器入口保持匿名发起，不继承共享 Portal 账号。没有独立资格的原有菜单用户保留原入口，但仅 Portal 会话不能读取 OKR 正文。
- 本地验证：`test_performance_feishu_sso.py` 使用 SQLite 和模拟飞书，覆盖 HTTP/HTTPS、无 Portal 员工、同人核验、换人拒绝、隔离、失效和轮换。`AppSwitcher.spec.ts` 与 `performanceFeishu.spec.ts` 共 34 项通过，覆盖有/无菜单、深链及标签隔离。隔离主线增量 UI 检查 10 个文件新增 0 处，5 个 Vue 文件全量盘点仍有 9 处存量违规，`vue-tsc --noEmit` 与 Vite 临时目录构建通过。尚未在真实租户验收首次登录提示、续期与非管理员拒绝。

## 本轮开发与验收

| 任务 | 合同及验收 |
| --- | --- |
| T01 配置与兼容 | 新凭证、开关和回调互不覆盖旧变量。关闭新应用时原有 Portal、绩效通知及头像链不变，停止 OKR 读取，不回退到 Portal 身份。 |
| T02 员工登录 | 绩效应用独立取得并校验授权码、state 和身份，签发绩效会话。未建/停用 Portal 但员工有效时允许；身份冲突、无匹配、非有效员工拒绝。不得创建 Portal 用户或接受绩效令牌访问 Portal API。 |
| T03 切换入口 | 在原切换器中显示可登录应用；有效 Portal 绑定者可切换，无账号或停用不显示，停用后直接请求也拒绝。加载中、校验失败时不得先展示项。保留正常 Portal 入口；不修改页面信息架构。 |
| T04 绩效通知 | 新机器人按本应用 open_id 通知；员工未登录或没有启用 Portal 账号也可作为收件人。保留全局禁发、指定接收人、预览和身份切换隔离；不误投旧应用或其他员工。 |

开发配置：`PERFORMANCE_FEISHU_ENABLED`（默认关闭）、`PERFORMANCE_FEISHU_APP_ID`、`PERFORMANCE_FEISHU_APP_SECRET`、`PERFORMANCE_FEISHU_REDIRECT_URI`。`FEISHU_APP_*` 仍归原 Portal。工作台独立入口 `/performance/feishu/entry`；绩效 OAuth 浏览器回调 `/auth/performance/feishu/callback`；原 Portal 回调不变。开发环境不使用生产凭证、不实际发信，发布与真实租户审批、验收不在本轮范围内。

## 开发配置与验证

1. 开发数据库需升级到包含 `0337_perf_feishu_state` 的版本；迁移只新建绩效 OAuth 一次性 state、应用身份索引和刷新租约表，不迁移旧 Portal 用户、不修改历史快照。独立开关默认关闭，凭证只放后端。
2. 在同一开发站点配置工作台主页和上述 OAuth 回调；受控测试成员应同时落在应用可用范围和通讯录数据范围。HTTPS 前端与 API 应走同源反代，以便浏览器往返时保留回调校验 Cookie。
3. 开启后，拥有 `performance.authorization.manage` 权限的管理员可调用 `POST /api/v1/performance/auth/feishu/directory/refresh` 首次预热。返回 `matched`、`unmatched`、`verified_until`，不返回员工名单或凭证。后续由现有调度每六小时续期。未预热、匹配冲突、过期或离职均不允许以该身份登录；员工每次登录不遍历全员调用通讯录。不在测试时关闭绩效开关即可停止该入口和目录外部查询；关闭后通知恢复原投递链，**不等于禁发消息**。
4. 切换能力以 `/performance/auth/context` 的 `can_switch_to_portal` 和 `/auth/me` 的 `can_enter_performance_independently` 判定，后者不授予旧 Portal 菜单。员工本身不使用 Portal Token；实际切换时后端重新核实账号资格，随后用兑换凭证验证 `/auth/me`。

### 本地实测（无生产调用）

- Chrome、真实 FastAPI 登录/切换接口及 PostgreSQL 15.17 在本机隔离环境中联验。外部飞书 OAuth、目录与业务页面非鉴权数据使用测试替身。无 Portal 和 Portal 停用两名员工都成功进入工作台，左上角没有可切换列表，直接请求兑换均返回 403。
- 可登录 Portal 的员工在**没有旧 `performance.app` 菜单**时，成功从绩效切到 `/home`、再从 Portal 通过独立 OAuth 回到绩效。列表已展开时在临时数据库停用账号，真实兑换返回 403，绩效会话保留。另验证有旧绩效菜单的原路径。[开发浏览器切换器截图](../ui-blueprints/CR-022-T03-implemented-app-switcher.png)。
- 上述三张新表在 PostgreSQL 15.17 完成真实升级、降级及重新升级；另试从空库跑全量历史迁移，旧 `0051_move_automation_to_tools` 要求已有 `tools.hr` 种子而停止。未跳过迁移或伪造版本；不作为全量迁移通过证据。
- 最终五文件联合后端回归 135 项通过（SSO、应用切换、通知、定时刷新、旧登录/头像、富文本权限）；五文件通知专项 321 项通过，两组用例有重叠，不叠加。前端 8 文件 109 项定向回归通过，UI 检查 0 违规。原共享工作树因其他任务的测试报 TS2339；将本次改动单独移植到 `origin/main` 基线 `9d252c7c` 后，重新运行 `npm run build`，类型检查与 Vite 打包通过。该主线候选另复跑后端 135 项、前端切换/布局 37 项，均通过。旧未登录绩效书签仍走 Portal 登录并保留原地址；新应用的工作台和通知链接走显式绩效 OAuth 入口。
- 不使用真实凭证，未接真实飞书客户端扫码、未验证真实机器人送达或全员网络可达性。

### T02 页签标题：绩效入口、业务页与专属回调（2026-12-11，仅开发环境）

- 本站绩效入口、业务页以及 `/auth/performance/feishu/callback` 在 Vue 加载前即显示「创梦绩效」，路由就绪后保持。Portal 登录和旧飞书回调仍显示「HR 提效工具」；绩效后台仍取路由菜单名。未更改登录、会话、飞书授权站点或生产配置。
- 本机 Chrome 对实际构建产物暂停主 JS 后读取标题，再放行并读取路由就绪后的标题：独立入口、绩效回调、绩效评估页两次均为「创梦绩效」；Portal 登录和旧回调两次均为「HR 提效工具」；绩效后台周期页就绪后为「周期与项目」。API 使用本地替身。`npm run test -- src/stores/performanceFeishu.spec.ts src/layouts/PerformanceLayout.spec.ts src/components/app-switcher/AppSwitcher.spec.ts`：3 文件 45 项通过；`npm run build` 通过。

### T02 当前规则：飞书转交 Chrome 时隔离已有 Portal 会话（2026-12-11，仅开发环境）

- `open_in_browser=true` 的绩效业务链接以当前标签的绩效会话为准：已有则按原权限继续；没有则走独立 OAuth，即便 Chrome 同时登录了 Portal。标记不授权。普通 Portal 标签及无标记书签不变。
- 独立入口、员工登录、退出及 401 不删除或覆盖共享 Portal 令牌；当前标签不回落为共享管理员。显式切回 Portal 仍需兑换并核验目标，兑换结果只留在该独立标签。
- 双标签实测：本机隔离 Chrome 使用实际前端构建，同源模拟 OAuth 与 API。A 显示管理员；B 从带标记 `/performance/review` 独立授权回原地址，保留语言、周期 19、项目 42，刷新仍显示员工。B 未发送管理员令牌，A 无共享令牌变更事件、未自动刷新，手动刷新后仍以管理员身份通过 `/auth/me`。
- 本地 `npm run test -- src/stores/performanceFeishu.spec.ts src/stores/performanceProjectContext.spec.ts src/stores/identitySwitch.spec.ts src/layouts/PerformanceLayout.spec.ts src/components/app-switcher/AppSwitcher.spec.ts`：5 文件 65 项通过，覆盖授权拒绝、过期、退出和显式兑换。`npm run build` 通过。本次未改后端、未调用真实飞书、未操作生产。

### T02 前一版验证：飞书转交外部浏览器（2026-12-11，仅开发环境）

- 修复前，同一条带 `open_in_browser=true` 的工作台地址在无会话时复现跳到 Portal Login。修复后仅在无绩效及 Portal 令牌且目标为绩效业务路由、标记严格等于 `true` 时选择绩效独立入口；不改变授权或已有会话。无标记、标记为 `false`、普通 Portal 地址仍走原登录。
- 本地 Vitest 使用实际路由守卫、回调组件和登录 store，模拟飞书与后端响应：授权后返回原工作台，保留 `lang=zh-CN`、`cycle_id=19`、`project_id=42` 和锚点，仅建立绩效会话。已有 Portal 会话缺少绩效菜单时，带标记仍不能进入。
- 在 `hr-portal/frontend` 执行 `npm run test -- src/stores/performanceFeishu.spec.ts src/layouts/PerformanceLayout.spec.ts src/components/app-switcher/AppSwitcher.spec.ts`：3 个文件、41 项通过；`npm run build` 类型检查与 Vite 打包通过。本次未连接真实飞书或生产环境。
