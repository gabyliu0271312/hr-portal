# Tasks: 022 MVP 1｜本人授权查询合成花名册

**范围**：[规格](../spec.md) 的 US1、US2（均为 P1），仅限[实施计划](plan.md)规定的合成验收。依次参照[调研决策](research.md)、[数据与状态](data-model.md)、[接入契约](contracts/access.md)、[工具契约](contracts/mcp.md)和[验收指南](quickstart.md)。

## 交付状态

**2026-12-18｜MVP 1 已合入，限合成验收。** T001～T038 全部通过。功能提交 `07274d08` 经 [PR #184](https://github.com/gabyliu0271312/hr-portal/pull/184) 合入 `main`（`8e037064`，39 个文件）。38/38 指本轮任务，不是整个 022 的完成度。两名试用者独立验收与关闭证据见 T037、T038。

- **合入复核**：GitHub `table-reuse` 通过，UI 增量违规 0，Vue 类型检查通过，Vitest 12/12。Chrome 合成界面复核角色资格保存回显和本人撤销（`ev_040a49f64b6c6c2109bb68832b897df4c95fbdda390cd0a00cfe4cdf351920e3`）。隔离预检首次 SDK 导入超时，原时限复测 5/5；`serve-check` 启停正常。交付保护 33、授权 18、同源对账 21、固定响应 82、S1 明细 69、多端与故障 23、真实多客户端 2 项通过。各组有共用及条件跳过用例，不累加。
- **部署与生产验收**：由用户自行部署，未收到部署或生产验收结果。常规 Portal 不挂载 MCP、OAuth 或本人授权管理测试路由，常规前端不展示 MCP 入口。部署该版本不会开放真实查询；不得用合成构建开关或测试入口替代生产接入。
- **剩余工作**：真实花名册试点须另行确认外发政策及 015 边界、试点对象和角色、生产额度与审计留存，完成正式服务入口、真实身份委托、授权与用量持久化、来源查看/导出及人员字段权限对接，再验证客户端兼容、撤权、审计和停用。产品后续范围见[规格分期](../spec.md#分期与依赖)，不计入本轮已完成项。

**执行规则**：任务路径从仓库根目录计算，链接从本文定位。勾选表示该项已验证，不代表上线。标记 `[P]` 的任务只有在同一并行组的共同前置完成后才可同时执行。任务清单本身不授权开发、生产操作、真实数据交付或新增测试脚本。

**首条明细的前提**：T018 挂载授权路由，T020 完成本人的授权管理，T024 接入工具并以无业务行的固定响应逐项验证身份、人员范围、字段用途、用量、单项撤销、全局及工具停止、审计提交与发送回执。任何一项缺失或失败，禁止向客户端交付第一条合成明细。US1 只开放普通查询；即使有 E，也须等 US2 验证批量路径后才能扩大额度。US1 可独立演示，不等于 MVP 1 通过。

## Phase 1：Setup｜锁定隔离环境

**目标**：复核开发基线，不接触任何现有数据源。对应 FR-07、22 / AC-13。

- [X] T001 核对 Git 状态、[hr-portal/CLAUDE.md](../../../hr-portal/CLAUDE.md) 与 [hr-portal/backend/app/main.py](../../../hr-portal/backend/app/main.py) 的初始化副作用；在本文证据栏记录实施基线、工作区冲突和隔离范围。不得复用常规启动流程或覆盖未提交修改。
- [X] T002 [P] 依据 [hr-portal/backend/pyproject.toml](../../../hr-portal/backend/pyproject.toml) 在临时离线环境验证 Python 3.11、现有 FastAPI/HTTPX 与 Authlib 兼容性；将通过的授权依赖限定在验收依赖组，另行锁定隔离 MCP SDK 和 Inspector 版本。依赖冲突即停，不升级全站依赖。
- [X] T003 [P] 在 [hr-portal/backend/tests/mcp/sandbox.py](../../../hr-portal/backend/tests/mcp/sandbox.py) 定义一次性 PostgreSQL 15、测试域 HTTPS、独立密钥、上海时钟与网络隔离配置；加载应用前验证本地目标、数据库身份和测试标记，拒绝真实配置、共享卷及未证明隔离的运行环境。

**完成条件**：T001 后才可并行 T002、T003。无目标库隔离证明、客户端无法离线运行或需要真实身份时，停止，不降级为共享环境。

## Phase 2：Foundational｜两条故事共用的保护措施

**目标**：先用合成身份和固定测试响应验证授权、交付及停止机制；此阶段不挂载可返回花名册的服务。对应 FR-01、03～05、07、11～12、21～22 / AC-01、07、11～13。

- [X] T004 在 [hr-portal/backend/tests/mcp/test_isolation.py](../../../hr-portal/backend/tests/mcp/test_isolation.py) 先验证缺标记、非本地目标、非合成批次或存在出网通道均在业务启动前被拒。用替身检测连接尝试，不向真实地址试连；断言无同步、通知、调度及常规应用 MCP 路由。
- [X] T005 [P] 在 [hr-portal/backend/tests/mcp/fixtures.py](../../../hr-portal/backend/tests/mcp/fixtures.py) 按指南构造 S1 的 T01～T06、隐藏与敏感哨兵字段、甲乙有限范围、管理和审计身份。原页面与 MCP 共用同一批记录；仅本夹具映射 `people.app:V` 和 `data.view:E`，不赋超管或无限制标签。
- [X] T006 [P] 在 [hr-portal/backend/tests/mcp/test_delivery_guard.py](../../../hr-portal/backend/tests/mcp/test_delivery_guard.py) 先写失败用例：缺资格、无 E 请求全量、超额、撤销、停止、缺配置、审计提交失败及发送中断；分别断言零交付或发送未知，不能按成功统计。
- [X] T007 在 [hr-portal/backend/app/mcp/models.py](../../../hr-portal/backend/app/mcp/models.py) 定义 Client、待确认请求、一次性授权码、Grant、凭据族、续查句柄和用户小时用量；引用现有 Portal 用户与角色，使用角色级默认关闭的接入属性。只在隔离库装配存储，不让常规 Role 查询依赖未迁移列，不生成生产迁移。
- [X] T008 在 [hr-portal/backend/app/mcp/guard.py](../../../hr-portal/backend/app/mcp/guard.py) 实现每请求加载有效账号、活跃角色显式资格、委托链、过期及撤销、平台与工具状态；拒绝切换身份、自报权限和隐式超管放行。统一实现原子撤销、资格收回和受控停止。全停阻断新授权、续期及新交付并尝试中止在途发送；工具停止联动列表及调用。保留本人撤销通道，状态不明拒绝，恢复不复活失效授权。
- [X] T009 在 [hr-portal/backend/app/mcp/delivery.py](../../../hr-portal/backend/app/mcp/delivery.py) 按数据模型锁定用户与小时窗口，复核当前授权后整页裁决；用量与 [hr-portal/backend/app/system/models.py](../../../hr-portal/backend/app/system/models.py) 的去敏准备事件同事务提交后才可发送。与撤销、停止使用同一串行裁决机制。分记本页命中、占额、确认发送或未知，未知不退额、不重发；审计只追加、限权查阅，不可用时阻断新交付。
- [X] T010 在 [hr-portal/backend/tests/mcp/sandbox.py](../../../hr-portal/backend/tests/mcp/sandbox.py) 实现共用应用工厂，组装独立会话、受控时钟、模拟身份与测试策略。由 [hr-portal/backend/tests/mcp/conftest.py](../../../hr-portal/backend/tests/mcp/conftest.py) 及本地持续运行模式分别调用。按指南验证回环 HTTPS、端口、信任证书和关闭流程。运行 T004、T006 验证隔离库回滚、独立拒绝日志与停止；不挂载查询路由。

**阻塞条件**：T004～T010 全部通过后才开始故事实施。凡身份、计量、审计或隔离无法证明，不能让业务行到达客户端。

## Phase 3：US1｜用自己的身份直接查花名册（P1）

**目标**：管理员在原角色矩阵授予接入，甲乙从个人设置自主连接，无需指标即可发现、了解并查询合成花名册。

**独立验收**：用全新 S1 和两名仅 V 的非超管账号查询 2026 年入职人员。甲按顺序收到 T01、T02、T03（2+1），乙收到 T02、T04（2），与同批原入口逐项一致。撤回 V 后旧页不可用。无需批量模式或 US2 的多端管理界面。

### 先验证契约

- [X] T011 [P] [US1] 在 [hr-portal/backend/tests/mcp/test_access_contract.py](../../../hr-portal/backend/tests/mcp/test_access_contract.py) 覆盖角色新增默认关闭、更新省略保留、C/U 鉴权、无资格拒绝、动态注册、回调精确匹配、模拟飞书唯一绑定、本人确认或取消、授权码单用、PKCE、资源校验、跨客户端兑换和续期拒绝、续期轮换、本人列表与单项撤销。测试不依赖 MCP 工具路由。
- [X] T012 [P] [US1] 在 [hr-portal/backend/tests/mcp/test_tools_contract.py](../../../hr-portal/backend/tests/mcp/test_tools_contract.py) 覆盖初始化、列工具、三个调用结构、权限空列表、无匹配、非法筛选、隐藏字段、他人游标、批次变化及错误响应不得泄露原值；按[边界矩阵](quickstart.md)先写 US1 各限制的低于、等于和超过上限用例，覆盖缩页续查和九类禁止能力（含临时指标、自主聚合、动态关联）。断言越界不执行业务操作、不泄露、不新增占额。
- [X] T013 [P] [US1] 在 [hr-portal/backend/tests/mcp/test_roster_parity.py](../../../hr-portal/backend/tests/mcp/test_roster_parity.py) 按人员编号、岗位、入职日期及来源顺序核对原入口与预期样本；区分 T05 日期排除与 T06 无权，覆盖无标签、仅中心、仅 E、吞掉非法条件、翻页途中撤权等负例。
- [X] T014 [P] [US1] 在 [hr-portal/frontend/src/views/system/Roles.mcp.spec.ts](../../../hr-portal/frontend/src/views/system/Roles.mcp.spec.ts) 和 [hr-portal/frontend/src/layouts/Default.mcp.spec.ts](../../../hr-portal/frontend/src/layouts/Default.mcp.spec.ts) 验证角色勾选回显、个人设置指引、风险提示、拒绝与取消、本人授权列表、最近使用、撤销成功刷新和失败保留；不新增菜单或联动业务权限。

### 实施与集成

- [X] T015 [P] [US1] 在 [hr-portal/backend/app/roles/schemas.py](../../../hr-portal/backend/app/roles/schemas.py) 与 [hr-portal/backend/app/roles/router.py](../../../hr-portal/backend/app/roles/router.py) 接入角色级 `mcp_access` 的详情、新建及更新；复用原 C/U 校验和同一事务，不修改菜单、业务操作码或其他角色授权。非验收装配不激活该能力。
- [X] T016 [P] [US1] 在 [hr-portal/backend/app/data/router.py](../../../hr-portal/backend/app/data/router.py) 提取原明细查询可共用的受限投影、人员范围与稳定排序，沿用范围过滤及字段保护，保留原页面输入输出。验证原入口回归，不为 MCP 另建人员库或全量查询分支。
- [X] T017 [US1] 在 [hr-portal/backend/app/mcp/oauth.py](../../../hr-portal/backend/app/mcp/oauth.py) 用已验证授权库实现资源和授权服务器发现、动态注册、授权请求及模拟飞书本人匹配，绑定会话、回调、目标资源、挑战和同意动作；禁止邮箱猜配、未确认签发及不安全重定向。
- [X] T018 [US1] 在 [hr-portal/backend/app/mcp/oauth.py](../../../hr-portal/backend/app/mcp/oauth.py) 完成授权码原子兑换、短期凭据、续期轮换与重用失效、客户端撤销；在 [hr-portal/backend/app/mcp/grants.py](../../../hr-portal/backend/app/mcp/grants.py) 实现本人列表、最近使用及调用 T008 的单项撤销接口。凭据只存摘要，不以原登录令牌代替委托。在 T010 工厂独立挂载授权与本人管理路由，跑通 T011，不等待 T024。
- [X] T019 [US1] 在 [hr-portal/frontend/src/api/roles.ts](../../../hr-portal/frontend/src/api/roles.ts) 和 [hr-portal/frontend/src/views/system/Roles.vue](../../../hr-portal/frontend/src/views/system/Roles.vue) 接入非菜单「MCP 接入」勾选项，沿用原保存权限、UiCheckbox 与设计令牌；只在隔离功能可用时展示，重开确认其与 V/E 互不联动。
- [X] T020 [US1] 在 [hr-portal/frontend/src/layouts/Default.vue](../../../hr-portal/frontend/src/layouts/Default.vue)、[hr-portal/frontend/src/components/mcp/McpAccessDialog.vue](../../../hr-portal/frontend/src/components/mcp/McpAccessDialog.vue) 与 [hr-portal/frontend/src/api/mcp.ts](../../../hr-portal/frontend/src/api/mcp.ts) 接入本人设置、地址、指引、风险告知和本人确认或取消。复用 UiDialogShell、UiTable、UiButton 和登录流程壳，展示本人授权、确认时间、期限、状态及最近使用，支持单项撤销确认与取消；失败保留原状态，成功刷新。验证资格失效仍可撤销。跑通 T014。
- [X] T021 [US1] 在 [hr-portal/backend/app/mcp/roster.py](../../../hr-portal/backend/app/mcp/roster.py) 实现 `synthetic.roster` 的可见性及字段用途裁决，调用 T016 的共用查询。只接受员工编号、岗位和入职日期的合法投影与约定条件；缺范围或未知用途拒绝，过滤后为空与拒绝明确分开。
- [X] T022 [US1] 在 [hr-portal/backend/app/mcp/pagination.py](../../../hr-portal/backend/app/mcp/pagination.py) 实现来源同步时间和内部键双降序、页长 1～2、只多取一行的续页判定。句柄绑定用户、授权、对象、字段、条件、模式、排序、权限摘要、批次和期限，每页重验。页长上限单独保存，只能保持或缩小；超额拒绝不扣额、不推进原位置，缩页成功后下调后继上限。禁止跨身份续读或返回内部键与全量人数。
- [X] T023 [US1] 在 [hr-portal/backend/app/mcp/tools.py](../../../hr-portal/backend/app/mcp/tools.py) 实现 `search_hr_data_objects`、`get_hr_data_object_detail`、`query_hr_records`，按契约校验输入，填充业务列、来源、期间、质量、分页和追踪信息；响应文本不得超出结构化授权结果。只启用普通查询，所有业务返回经过 T008、T009。
- [X] T024 [US1] 在 [hr-portal/backend/app/mcp/transport.py](../../../hr-portal/backend/app/mcp/transport.py) 接入 Streamable HTTP、初始化、通知、ping、工具发现及调用、认证挑战和错误分层；核验 Host、Origin、版本及契约各项请求限制。在 T010 隔离工厂追加工具路由，接入 T008、T009 和实际发送回执，禁用缓存与敏感日志。先以无业务行的固定响应及模拟计量事件通过文首全部检查和 T012 的禁止能力、请求及响应边界负例，留存通过证据后才接通 S1 行数据。
- [X] T025 [US1] 运行 T011～T014 及 [specs/022-user-scoped-mcp-access/mvp1/quickstart.md](quickstart.md) 的 US1 部分（步骤 1～4、6～8 的单端场景、普通边界和缩页续查）。用真实浏览器和本地 Inspector 验证两人独立连接、对账、最近使用、单项撤销、工具及全局停止与发送回执，记录去敏证据。

**检查点**：FR-01～14、17 禁止项、18～22 的单对象普通查询部分；AC-01、03、07 普通额度、08 单对象、10～13 及 AC-02、04、05 的适用部分。不得宣称多端、批量或真实飞书验收通过。

## Phase 4：US2｜控制读取量并随时停止交付（P1）

**目标**：同一用户的多端交付统一计量，允许独立撤销、停止及追踪。复用 US1 的查询和委托，不建立第二条明细路径。

**独立验收**：用新的隔离实例为甲建立两项授权、乙一项。按 09:00～10:00 固定场景验证甲累计 2→3→拒绝→5→拒绝→新窗 1，乙的 2 行独立。只剩 1 行时两个并发请求恰好成功一次；撤销甲第一项不影响第二项，收回最后资格后两端均拒绝。无需延续 US1 的会话或用量。

### 多端契约与故障验证

- [X] T026 [P] [US2] 在 [hr-portal/backend/tests/mcp/test_grants_contract.py](../../../hr-portal/backend/tests/mcp/test_grants_contract.py) 覆盖本人多授权列表、最近使用、他人引用与不存在的中性响应、重复撤销、停用后撤销、旧凭据续期失败、单项与全局停止以及恢复不复活已撤销授权。
- [X] T027 [P] [US2] 在 [hr-portal/backend/tests/mcp/test_quota.py](../../../hr-portal/backend/tests/mcp/test_quota.py) 按指南验证普通 2/3/4 与批量 4/5/6 行边界、无 E、E 不明、重复读取、换端换授权、重连改条件、小时切换及整页不足；以两个独立 PostgreSQL 会话验证首次建窗和最后 1 行的并发争用。
- [X] T028 [P] [US2] 在 [hr-portal/backend/tests/mcp/test_audit_failures.py](../../../hr-portal/backend/tests/mcp/test_audit_failures.py) 按指南控制查询中、准备提交前后及发送完成后的撤销，验证两种提交顺序；注入审计及计量故障、超时、断连与全停。断言准备失败零交付、未知不退额、失败不降级、普通用户不可查改审计、业务文本不触发写入或外发。
- [X] T029 [P] [US2] 在 [hr-portal/frontend/src/components/mcp/McpAccessDialog.spec.ts](../../../hr-portal/frontend/src/components/mcp/McpAccessDialog.spec.ts) 覆盖多端使用记录独立刷新、撤销一项保留其余、资格失效后仍可撤销和禁止新增连接。

### 多端联动与批量集成

- [X] T030 [P] [US2] 基于 T020 的 [hr-portal/frontend/src/components/mcp/McpAccessDialog.vue](../../../hr-portal/frontend/src/components/mcp/McpAccessDialog.vue) 验证多端独立状态：另一端操作后重新打开或刷新可看到最新状态，撤销一项不误清其他授权，跑通 T029。不重复创建列表或撤销流程。
- [X] T031 [P] [US2] 在 [hr-portal/backend/app/mcp/tools.py](../../../hr-portal/backend/app/mcp/tools.py) 与 [hr-portal/backend/app/mcp/delivery.py](../../../hr-portal/backend/app/mcp/delivery.py) 开启受控 `bulk` 和普通额度后的 E 校验；显式全量缺 E 取数前拒绝。按当前 V/E 选择测试总上限 3 或 5，不能累加为 8；重读按实发行计，空页与拒绝不扣额。通过 T027 后才允许演示批量。
- [X] T032 [US2] 在 [hr-portal/backend/app/mcp/grants.py](../../../hr-portal/backend/app/mcp/grants.py) 和 [hr-portal/backend/app/mcp/guard.py](../../../hr-portal/backend/app/mcp/guard.py) 复核 T008、T018 的跨端效果：撤销一项不影响另一项，收回最后资格或禁用账号影响所有端，单工具与全局停止、恢复均符合契约。只验证同一撤销实现，不再建设一套接口；通过 T026。
- [X] T033 [US2] 用 T028 验证 [hr-portal/backend/app/mcp/delivery.py](../../../hr-portal/backend/app/mcp/delivery.py) 和 [hr-portal/backend/app/mcp/transport.py](../../../hr-portal/backend/app/mcp/transport.py) 在并发及故障下沿用 T009、T024 的提交与回执逻辑。按追踪号核对命中、占额、确认发送或未知及客户端独立实收；验证审计限权、去敏和全停中止尝试。
- [X] T034 [US2] 在 [hr-portal/backend/tests/mcp/test_multi_client.py](../../../hr-portal/backend/tests/mcp/test_multi_client.py) 用两项真实协议委托跑通跨端操作，核对换令牌、跨授权续页、重新授权不清零、撤权下一请求生效及并发时实际收包量；回归 T006 与 T026～T029。
- [X] T035 [US2] 按 [specs/022-user-scoped-mcp-access/mvp1/quickstart.md](quickstart.md) 步骤 5～8 在本地浏览器与客户端验证两端累计、撤销与停止，逐项比对正常实收和审计记录，登记故障与未知状态；不接受仅有单测的通过结论。

**检查点**：FR-03～05、11～12、19～22 / AC-07、10～13。限额仅为合成输入，禁止转换成生产默认策略。

**2026-12-18｜US2 隔离证据**（基线 a87feded + 工作区；仅 S1，不部署、不操作生产）

- T026～T029：固定响应 81 通过、4 明细专用跳过。新契约 23/23（授权 3、故障 12、额度 8）；Vitest 12/12（含多端对话框）。首次 18/20，统一 3/5 总上限后转绿。补测发现续页审计固定为 1，改由服务端游标记录提供页序，复测通过。回归 T006 所在套件 33、授权 18、同源对账 21、US1 明细 67 通过（18 固定专用跳过）；一次并行编辑脚本导致测试通过但退出非零，定稿重跑退出 0。
- T031～T033：显式批量无 E 或不明时无业务 SQL；仅 V、明确 E 分别按 3、5 整页裁决，跨授权、重连、改条件、重读均累计；撤回 E 再恢复不能续旧页。故障注入以独立审计连接按 trace 核对：撤销先完成为命中/占额/确认发送 2/0/0，准备先完成且发送成功 2/2/2、实收 2；计量或准备提交失败实收 0。ASGI 中断和全停取消均 2/2/未知，未收到完整响应，不推定网络实收、不退额。完成审计提交失败时客户端收到 2，仅有准备记录，后续阻断，不计为成功追踪。运行身份查改审计被拒，业务文本未产生额外写入或外发。
- T034：新库 PostgreSQL 15.20、受信 HTTPS、OAuth S256、Inspector 2.19.0 / HTTPX 0.27.2、MCP 2025-06-18，两场景 2/2。09:00 甲 A1 2/2（预期/实收，`3fe86aa349b643c9bd25b376a5349c60`），09:30 正常轮换后 A2 1/1（`a4a7eff8992e42b1a41a99fa1ba7b8da`）、乙 2/2（`242f5968cf1e47cb8bcfbb96cec08550`），09:31 超额 0/0（`6eb9c486b60c4ee183d9705d0b6d3388`），09:32 批量 2/2（`c324c34e00d04a4db89902445efd3fa6`），09:33 换条件 0/0（`f218aa9fa6e9420e8a10abdd2f4a1903`），10:00 收回 E 后 1/1（`cf14ded73ace4d46981e777917a24df5`），旧窗甲 5 乙 2 不变。另窗撤销、再授权未清零，双端并发最后一行 1/1（`4a8b3ccc6263479c9098650541485ed3`）与 0/0（`6738bbb4ddc241c8b144467c340a076f`）。跨授权游标、资格及账号失效、单工具停止和全停均 0 行；恢复不复活撤销项。

- T030、T035（US2 多端技术验收）：Windows Chrome / Chromium 159.0.8154.59，REA 独立临时配置、真实角色和本人接口、Inspector 2.19.0 及同一新库。合成管理 `ev_5695a59494b298022f6d1982246b1ff1508a941df33e412277a21ddbc06dff96`；A1 首次 S256 校验进程超时，未进入查询，未放宽验证，新授权通过 `ev_52b5184a31b8068e07a10ba9a5aac09e9ca56a843733c64ed6c6511800d43206`；乙 `ev_b4db3375b273caac651d8c115f48a271dc3519c5a958e0f15676fbc0455d8d63`；A2 的 22 步 `ev_b9c5109327df56e8625d33382172b5aaf7b87a069b3ee41022d5a9c30d9e2d18`，重开显示 09:32、撤销 A1 后 A2 有效。vue-tsc 通过，4 个 Vue 文件 UI 规则 0 违规。
- 浏览器联调逐页核对 Inspector 实收与独立审计，预期/实收：A1 2/2 `d3de96e52ded4b2eb5d07b227a08e144`，乙 2/2 `f1ba0b9f9f1e4fe290075a950dd2d965`，A2 重读 1/1 `c5a6bee09cce4eefb0dc72815b7dffdc`、批量 2/2 `4027e150e29846498d7d7b760082dc36`、新窗 1/1 `0c307df8985b415e8b20575e5392d457`。两次超额 `3a10fdcfb016456e8661182dc7d6682d`、`27606be49a5c4db380ae63044cf65c9a`，撤销后 401 `40403677491d47419b6208ae1b855437`，单停 `93c12a8785104492b0a2b11b032aeb15`，全停 `8d9df02b2d4b4972a1212f8e57ce135b` 均 0/0，撤销后续期失败，恢复未复活。管理关闭 `ev_e57109959c662cfe2ec44a2fb76d718393043b6bcd2f149cdb8e8d94ee1d6a15`：撤销事件 3、未撤销 0、无在途，关闭回执、退出 0、32109 拒绝连接。Phase 4 技术任务 10/10，累计 35/38。步骤 8 中两名试用者的独立操作与口述风险仍须 T037 另验，未认定 SC-01 或 MVP 1 通过。

## Phase 5：Polish｜联合验收与停止

- [X] T036 [P] 在 [hr-portal/backend/tests/mcp/test_isolation.py](../../../hr-portal/backend/tests/mcp/test_isolation.py) 回归普通装配无测试入口、无新增生产表依赖、无越界连接或业务写入；在独立隔离实例重跑原角色与花名册相关回归，检查诊断日志不含合成哨兵值和秘密。
- [X] T037 [P] 按 [specs/022-user-scoped-mcp-access/mvp1/quickstart.md](quickstart.md) 在另一全新隔离实例完成两名试用者的真实 PC 验收：各自独立连接、查询、解释范围、撤销并说明已取副本不能收回；登记浏览器、Inspector、协议版本、追踪号和去敏对账摘要。
- [X] T038 在 [specs/022-user-scoped-mcp-access/mvp1/tasks.md](tasks.md) 分层汇总 T025、T035～T037 证据及 SC-01～04、06 结果。验收结束关闭隔离入口、撤销测试委托并保留获准审计证据。未通过项保持未勾选，禁止据此启用真实接入。

**2026-12-18｜T036 通过，累计 36/38。** 仅 S1。常规入口与 Alembic 依赖静态核查：不挂测试路由、不引用 MCP 表；未启动含初始化与调度的整站。专用 WSL 独立实例中，原角色与花名册路由使用不注入 guard 的只读会话，角色响应无资格字段，甲乙同源范围及顺序正确，无 MCP 表 SQL；独立元数据、原角色无新增列。检查 MCP 查询和准备提交失败路径的进程连接、运行会话 SQL、故障跟踪日志和标准输出，未见越界、额外业务写入、合成哨兵或所测凭据泄露。`phase1` 5/5，`serve-check` 无查询路由、退出无残留；`access` 18、`parity` 21 通过（各跳过 2 条仅工具阶段用例）；`s1` 固定 82 通过/5 跳过，明细 69 通过/18 跳过，两阶段互补。Inspector 自动回归甲实收 2+1（`fa7d91dcc9c74bc1b1dcc794e76cbf53`、`8cb0b493d6124e649cc3e85b6110d362`），乙 2（`c148049b559247fa90f2ca9d4682d663`）。非 T037 人工试用。未部署、未操作生产。

普通 S1 关闭预演（非试用）：Chrome 159.0.8154.59，合成管理关闭空实例 `ev_89f24455b17af71557ee4ce87ee159cfebc8cd8f2a06430bd5224e8302eb716d`；未发起甲乙授权，未撤销项 0、撤销事件 0，关闭回执及进程退出 0，32109 拒绝连接。

### T038｜2026-12-18 最终结论：MVP 1 合成隔离验收通过（38/38）

| 成功标准 | 验收结果与证据 |
|---|---|
| SC-01 双人独立操作 | 通过。T037 两名试用者 2/2 完成连接、查询、核对、撤销和失效验证；已确认两人各自理解本人权限范围和已交付副本无法收回。 |
| SC-02 同源一致 | 通过。T025、T036 原入口同批对账，T037 甲 2+1、乙 2，3 页共 5 条获准结果逐项一致（100%），各自翻页遗漏、重复均为 0。 |
| SC-03 权限边界 | 通过。T025、T035、T036 适用权限负例全部通过；本轮样本未见越权记录、字段、候选或计数泄露，撤权后越权续读 0 次。 |
| SC-04 额度 | 通过。T034、T035 跨端、并发、重连、改条件均未突破 3/5 行合成总上限，无对应 E 的显式批量成功 0 次。 |
| SC-06 追踪与停止 | 通过。T025、T028、T033～T037 在审计可用时成功、拒绝、失效、超限、异常五类样本均可追踪（5/5）；正常确认发送与独立实收一致。故障注入中无法确认的发送保留占额、不补发，完成审计提交失败不算成功。停用范围内新批准交付 0。 |

代码与单测、隔离 PostgreSQL 与协议实测、PC 与客户端证据分层见上方 US2、T036 及下方验收记录。最终实例撤销事件 2、剩余有效授权 0，入口已关闭。SC-05 正式指标不在本轮范围。未部署、未操作生产，本结论不授权接入真实数据。

## 依赖与并行执行

**主路径**：Setup → 共同保护 → US1 普通查询 → US2 多端控制 → 联合验收。US2 复用 US1 的可运行协议与查询，但重新构造账号授权和窗口，不依赖先前场景的剩余状态。

以下每行中 `→` 表示完成前项再开始下一项；括号内用 `∥` 分隔的任务可以并行，全部完成后再汇合。不同执行者必须使用独立测试库或独立实例，不共享时钟和授权状态。

| 阶段 | 执行顺序与并行示例 |
| --- | --- |
| 环境 | T001 → (T002 ∥ T003) |
| 共同保护 | T004 → (T005 ∥ T006) → T007 → T008 → T009 → T010 |
| US1 | (T011 ∥ T012 ∥ T013 ∥ T014) → (T015 ∥ T016) → T017 → T018 → T019 → T020 → T021 → T022 → T023 → T024 → T025 |
| US2 | (T026 ∥ T027 ∥ T028 ∥ T029) → (T030 ∥ T031) → T032 → T033 → T034 → T035 |
| 联合验收 | (T036 ∥ T037) → T038 |

## 交付顺序与证据

先跑通普通查询与强制保护，再启用多端、批量和完整停止场景。契约用例先验证缺失行为，再完成实现和回归。首轮不含 US3、US4、候选搜索、指标、报表接入、工资、分摊或跨对象关联。不得用模拟响应代替最终浏览器、客户端及数据库证据。

| 验收层 | 成功与拒绝标准 | 当前证据 |
| --- | --- | --- |
| 实施基线 | T001：`commit/performance-loading` / `a87feded`，开工时 1831 项变更，无未合并条目。`main.py`、`data/router.py`、`pyproject.toml`、`package.json`、`Default.vue` 已有修改，保留并逐处核对。 | 已静态核对：常规启动会建表、初始化、加载动态表和索引、启动调度；父级 `tests/conftest.py:142` 会自动检查数据库。隔离测试不得加载以上流程，使用专用进程和独立数据库；未验证隔离前禁止启动。 |
| T002 离线依赖 | 2026-12-17 按批准的方案 A 分进程验证，[验收依赖组](../../../hr-portal/backend/tests/mcp/pyproject.toml) 分开安装，不并入 Portal。Linux Python 3.11.18，FastAPI 0.114.2 / HTTPX 0.27.2 / cryptography 43.0.3 经匿名管道调用 Authlib 1.9.12 / cryptography 51.0.1，合成 S256 正确通过、错误拒绝。 | 同解释器冲突仍存在，不使用有安全公告的 1.6.12。独立 SDK 1.30.0 / HTTPX 0.29.0 导入通过；Node 24.24.0 / Inspector CLI 2.19.0 断网启动，受信 HTTPS 临时端口探针收到一次 initialize，固定 503 后客户端报错退出。仅验证依赖与传输可用性，不是 OAuth 流程或 MCP 互通验收。 |
| T003 隔离配置 | [sandbox.py](../../../hr-portal/backend/tests/mcp/sandbox.py)；专用 WSL2 Debian bookworm，禁 Windows 盘和互操作。验收进程独立网络、PID、IPC、挂载空间，只读根、私有 tmpfs、无宿主共享挂载、非特权、仅 lo。缺标记、继承 DB_NAME 或 SECRET_BOX_KEY 在初始化前拒绝。 | 真实 PG 15.20，127.0.0.1:55432，S1 及实例身份核验成功，S2 拒绝；非超管、不可建库建角色、Asia/Shanghai。正常及异常退出清理通过。portal.test 独立证书（密钥 0600），临时回环 HTTPS 204，错域或未信任拒绝；443 及持续运行留 T010。未导入常规应用。 |
| Phase 1 复验（仅 T002、T003） | 2026-12-17：[隔离运行入口](../../../hr-portal/backend/tests/mcp/run_phase1.sh) + [五组环境检查](../../../hr-portal/backend/tests/mcp/phase1_checks.py)。前提是已预置上述 Linux 依赖的专用 WSL2 实例；在仓库根目录用 Git Bash 执行 `bash hr-portal/backend/tests/mcp/run_phase1.sh MCP022-FVkPY3mX`。只传入检查代码、沙箱模块与验收依赖清单，不运行普通 pytest 或 Portal。 | 脚本语法通过；空目标和非法目标均在启动 WSL 前退出（2）。两轮独立运行均 5/5：隔离预检、授权依赖与 SDK、HTTPS 与 Inspector 固定 503、PG15 S1 正常释放、S2 拒绝及异常清理。仅合成数据，无业务明细。只补充 Phase 1 证据，不抵扣 T004～T010，任务进度仍为 3/38。 |
| Phase 2 代码与自动化 | 2026-12-18，T004～T010 通过，累计 10/38。经批准扩展原隔离入口，在仓库根目录执行 `bash hr-portal/backend/tests/mcp/run_phase1.sh MCP022-FVkPY3mX phase2`。 | 33 项通过（Starlette 的 multipart 导入有 1 条弃用提示），原 Phase 1 回归 5/5。预检拒绝缺标记、继承配置、非回环网络或解析、非本地目标及非 S1。仅装配白名单模块，不加载常规应用和父级测试配置。独立元数据，原 roles 无新增列。 |
| 隔离 PostgreSQL 15 | S1 物理表共 6 行，原范围过滤不加日期时甲 T01/T02/T03/T05，乙 T02/T04。用固定回调模拟命中和发送，无业务行。 | 两个并发请求各拟占 2，合计仅占 2。撤销先提交不发送，准备先提交后撤销保留本次发送、后续拒绝。延迟约束触发器注入准备提交失败：占额回滚，独立拒绝记录发送 0；发送中断或完成审计失败保留占额、确认量未知。全停尝试中止，关闭撤销委托，运行账号不可读改删审计。未验证 OAuth、真实收包或 SC-02～04。 |
| 隔离 HTTPS | `bash hr-portal/backend/tests/mcp/run_phase1.sh MCP022-FVkPY3mX serve-check` 用持续运行入口自检并退出；同一入口 `serve` 为持续运行模式。 | 仅网络命名空间内 127.0.0.1:443。portal.test 信任校验成功，错域、未信任和重复占用拒绝；未挂载授权、本人管理及 MCP 路由（404）。关闭后 HTTPS、PG 端口释放、无残留任务。该模式只复验 Phase 2。 |
| Phase 3 后端及原入口 | 2026-12-18：复用 [隔离入口](../../../hr-portal/backend/tests/mcp/run_phase1.sh)，在仓库根用 `bash hr-portal/backend/tests/mcp/run_phase1.sh MCP022-FVkPY3mX access`，末参数分别换为 `parity`、`tools`、`phase2` 复验。各轮独立建库，各含同一组 7 项隔离检查。 | `access` 18 通过：原角色 C/U、矩阵保存与回滚、注册、会话绑定、模拟身份、Authlib S256 子进程、并发单次兑换、轮换重用失效和本人撤销。`parity` 21 通过：同源服务端对账，2026 年甲 T01/T02/T03（2+1）、乙 T02/T04（2），含撤权、受保护字段、缩页及批次。`phase2` 回归 33 通过。未以此认定客户端实收。 |
| Phase 3 前端 | T014 两组 Vitest 11/11，Vue 类型检查通过，4 个 Vue 文件 UI 规则检查 0 违规。T019、T020 仅 `VITE_MCP_SANDBOX=022-synthetic` 构建展示。 | 2026-12-18，Windows REA / Chromium 159.0.8154.59，7 组独立界面场景最终通过，无页面异常。[本地夹具](../../../hr-portal/frontend/scripts/mcp-browser-fixture.mjs) 使用真实 Vue 组件、临时浏览器配置及内存 Axios 适配器；不接 WSL，不能证明数据库持久化或浏览器 OAuth 互通。浏览器已退出，临时服务已停，42230 端口复核拒绝连接。 |
| T019 角色界面 | 默认关闭，勾选、保存、同页重开回显；保存时原菜单、V/E 和组织范围未变。无 C/U 时可见角色列表，无新建、编辑或启停操作。 | 保存回显 `ev_a9d76365be31a0f614447afdd6d894e7e910a352b725abe73861557ea0f6d06f`；只读 `ev_4df7e7ffd4be8b5f4cc004c6448801e64e79bae5fa1b024bdd186ea9c90299b2`。勾选仅指角色前端任务；实际角色 API 另见 T011，联调留 T025。 |
| T020 本人设置与授权界面 | 账号菜单可见地址、指引、风险、本人列表及上海时间。确认与取消分别回跳到本地模拟回调页；失效请求无同意按钮，关闭后清除请求参数。 | 个人设置 `ev_63d10d5832819d7dedf398c6994dbce2ecc17f79cf691309fa0957c6a83ab937`；确认与取消 `ev_9531362ad983e690f24c72c111d6177076afccbe4ea67325abbe9cb8eaa20865`；失效请求 `ev_d9e80fb082538b72db025795bff822a6c584b1e46cc987ff389720f08d212fdb`（首次定位匹配两个关闭按钮，改用底部文本按钮复验通过）。 |
| T020 单项撤销界面 | 首次模拟失败后提示并可重试，第 2 次刷新为已撤销。失去资格后隐藏地址，取消撤销仍有效且未调用删除，确认后仅调用一次，状态已撤销且操作按钮消失。 | 重试 `ev_df25b7133c50a4393a8191a03bfd23c296efa00653e97d2756a07cec45e926e5`；失去资格 `ev_f64928f203a5312dca36c26f351fbc2b7d42812a42f4fd16712e306415b135a4`。此处仅为独立组件交互，真实接口见下一行。 |
| Windows Chrome 协作联调 | 2026-12-18 按批准的[本机方案](quickstart.md)复用 Windows Chrome + WSL。127.0.0.1:32109 页面，限定操作管道，WSL 内受信 HTTPS。缺 Origin、跨站及直接请求 MCP 被拒。一次性管道自检：普通用户不能读角色，乙不能打开甲的请求，甲同意、兑换、Inspector 列工具、目录查询、最近使用、撤销后旧凭据 401，退出清理成功。 | 新实例 REA 实测：S1-乙 默认关闭→勾选→保存→重开已勾选 `ev_58983f72330c09a012d9288df4e7848ea45f54f9556558dcbf3e9bc9187757b3`；乙发起、模拟飞书确认、取消及回调校验 `ev_5333964e588790231b1d66c2a8c26453dbcb70f49ee3b68b54cceb29bf26a253`。2026-12-18，用户在乙的 Chrome 会话同意授权后，现场反馈连接成功、Inspector 已发现 3 个工具、已核对合成花名册目录、未读取明细。T020 通过：用户在同一会话核对 S1 Inspector、hr.read、有效状态及确认、到期、最近使用时间；确认撤销后显示已撤销，再检查原凭据返回 401。此为人工实测反馈，非 REA 录制。合成身份，不是生产登录；明细关闭。 |
| Phase 3 固定响应 | `tools` 81 通过、2 跳过。Inspector CLI 2.19.0 在 `portal.test:443` 通过受信 HTTPS、合成委托和 `tools/list` 列出三工具；客户端用测试侧已兑换的凭据，不代表浏览器授权互通。ASGI 固定响应覆盖禁止能力、请求/响应边界、限额、撤销、停止、提交失败及断连。 | 累计 22/38，Phase 3 为 12/15。T020 人工确认后重新跑 `tools`：81 通过、2 跳过、1 条 multipart 弃用提示。固定响应已验证身份、V 与人员范围、未知/受保护字段用途、用量、撤销、单工具及全局停止、审计提交和发送回执（含断连未知），未交付业务行。该轮 `rows_enabled=False`。 |
| S1 普通明细 T012、T024 | 2026-12-18，用户单独同意开启合成明细验收。`bash hr-portal/backend/tests/mcp/run_phase1.sh MCP022-FVkPY3mX s1`：同一份代码先固定响应 81 通过、4 项明细专用跳过，再新建隔离库 67 通过、18 项固定专用跳过，均仅有 multipart 弃用提示。首次 Inspector 入口重复启动退出码 1，改为单次调用 CLI 并经 stdin 传参后两轮通过。 | T06 筛选为空不占额；缩页 2→拒绝→1，禁止回扩；他人、批次变更、撤 V 及恢复后旧句柄均拒绝。普通入口、`tools` 和 `--live` 不开启明细。累计 24/38，Phase 3 为 14/15，T025 仍待双人浏览器联调。 |
| Inspector 实收与审计 | 受信 HTTPS，独立模拟身份、客户端注册、PKCE 兑换；Inspector CLI 2.19.0 实际列工具、查对象、读说明及按 2026 年入职日期查询，同批原入口服务端逐字段、逐页核对。甲 T01/T02 → T03，乙 T02/T04，3 页均与预期相符。每页 request→prepared→sent，命中＝占额＝发送确认＝客户端实收。 | 最近一轮追踪号：甲 2 行 `fe6ae4aa2f9e4c8d9a2ee57112c73a44`、1 行 `df2cac96744a4ed1a7cc738ff9170faf`；乙 2 行 `2c41b8592e8c47b1a6f9b8ad24cd7fa2`。两人独立用量 3、2。本轮授权为自动化测试驱动，不能替代浏览器。 |
| T025 浏览器协作（首轮及复验） | 新 S1 实例，REA 临时 Chromium，管理员通过原矩阵保存甲乙接入 `ev_656b34a91d73dfb7d73d5c4fd8aa6960f06a9af2b86482098b62dcb7af470afa`。乙独立登录、模拟确认、同意、实际 Inspector 查询，浏览器显示 T02、T04，岗位、日期、顺序正确，末页无下一页，未捕获业务截图。 | 乙 `ev_d7aaae98f287aca067153258aa6562e386d95794079533f31acd8683411ee30b`，实收 2 行，追踪号 `be2c3d2d80ad4b97aa2ce615e3c6fc17`。服务已自动关闭，32109 已释放。未见甲的浏览器明细实收记录，13:12 重启新实例，REA 配置甲乙资格 `ev_15f2ecf8e4e3fc825438d068f8e3552787c8c1344a608a93067de4540b0c1380`，乙再次验证仅 T02、T04 且为末页 `ev_35e383a149b5be434ff070dc6519afaf2a6f3fd3743d4216213fdddff9532b0c`；甲同实例由用户在 Chrome 人工确认通过。最新回归 access 18、parity 21、phase2 33 通过。 |
| T025 同批实收与撤销 | 2026-12-18，甲人工确认 T01、T02 → T03（末页），撤销后原凭据 401；乙由 REA 独立验证。桥接进程核对三页结果、准备占额与发送回执后输出去敏追踪号。 | 乙 2 行 `bfceb1b17e6d4777abf4aee83c34db03`；甲 2 行 `af8ea0494d904a84b45dc1ac29535e12`、1 行 `ee0c5fe703ee48cf9e2ab67e8a98f6a7`。已停止协作入口，32109 复核拒绝连接，专用实例剩余桥接及 PG 进程为 0；未采得该次退出的逐授权撤销回执。 |
| T025 停止与回执 | 独立 S1 重跑固定响应 81 通过、4 跳过，明细 67 通过、18 跳过（两阶段互补）。Inspector 甲 2+1、乙 2，各页实收＝占额＝确认发送；乙仍有 1 行额度时，停查询工具后列表仅余搜索和说明，Inspector 仍可读说明；全停后拒绝，恢复后三工具可发现。 | 页追踪号依次为 `5c7ebc77bb3c4422ae7335f80811f8ea`、`f2952fb2c8ca461da324558575a74dd7`、`f1fabdc13e23400a9bc59dccd60163be`。HTTPS 直调单停 NOT_AVAILABLE `dee2d553037e4166a14f89b1b9e64e41`、全停 503 `bcd75cd4829248d58475d4587cf15f7f`，均无明细，甲乙用量保持 3、2。Phase 3 15/15，累计 25/38。两账号协作不抵扣 T037 两名试用者独立验收。 |
| T037 双人 PC / MCP 客户端 | 2026-12-18 14:29（上海），全新普通 S1，Windows 10、Chrome 159.0.8154.59、Inspector CLI 2.19.0、MCP 2025-06-18。用户反馈“均符合预期”。三页核对一致，甲实收 2+1、乙实收 2；分别撤销后检查原凭据均 401、实收 0。收到说明：“代表登录用户的权限，撤销授权后，已经获取的数据无法收回”。用户确认这是甲、乙各自理解后的共同结论，SC-01 通过（2/2）。 | 甲 `4ea898322ca04f42aa1c308dd03f8f71`、`50d41110869949eaa9d294689bc8ffe5`，拒绝 `0785c18186264448b2c21f0307350e6e`；乙 `8e0b5ea17dd5495d815cad99dafa4606`，拒绝 `755dd7affd74410abfad354b542396b2`。 |
| T037 实例关闭 | REA 仅操作合成管理，未代替试用者查询或撤销。关闭时撤销事件 2、未撤销授权 0，无在途，进程正常退出 0，32109 拒绝连接。 | 接入资格回显 `ev_c27bc8551ba0181041c348ce4ded9696fe804f15a9e22ac84521a9ad08ee5ae4`；关闭 `ev_e99dc15fd1615cd5dabd5128f943dbeffa6da3fbe3335c014f9683556ed7082e`。 |
| 部署 / 生产 | 不在本轮范围，不得推定通过 | 不执行 |

发现非合成来源、未授权数据、异常出网或不可追溯交付，立即停止相关验收、关闭隔离入口并保留证据。不得删除审计、绕过校验、改用真实飞书或共享数据库继续。
