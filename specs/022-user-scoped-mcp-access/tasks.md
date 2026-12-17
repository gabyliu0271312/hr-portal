# Tasks: 022 MVP 1｜本人授权查询合成花名册

**范围**：[规格](spec.md) 的 US1、US2（均为 P1），仅限[实施计划](plan.md)规定的合成验收。依次参照[调研决策](research.md)、[数据与状态](data-model.md)、[接入契约](contracts/access.md)、[工具契约](contracts/mcp.md)和[验收指南](quickstart.md)。

**执行规则**：任务路径从仓库根目录计算，链接从本文定位。未存在的文件是拟实施位置。勾选表示该项已验证，不代表上线。标记 `[P]` 的任务只有在同一并行组的共同前置完成后才可同时执行。当前仅拆分任务，不授权开发、生产操作、真实数据交付或新增测试脚本。

**首条明细的前提**：T018 挂载授权路由，T020 完成本人的授权管理，T024 接入工具并以无业务行的固定响应逐项验证身份、人员范围、字段用途、用量、单项撤销、全局及工具停止、审计提交与发送回执。任何一项缺失或失败，禁止向客户端交付第一条合成明细。US1 只开放普通查询；即使有 E，也须等 US2 验证批量路径后才能扩大额度。US1 可独立演示，不等于 MVP 1 通过。

## Phase 1：Setup｜锁定隔离环境

**目标**：复核开发基线，不接触任何现有数据源。对应 FR-07、22 / AC-13。

- [X] T001 核对 Git 状态、[hr-portal/CLAUDE.md](../../hr-portal/CLAUDE.md) 与 [hr-portal/backend/app/main.py](../../hr-portal/backend/app/main.py) 的初始化副作用；在本文证据栏记录实施基线、工作区冲突和隔离范围。不得复用常规启动流程或覆盖未提交修改。
- [X] T002 [P] 依据 [hr-portal/backend/pyproject.toml](../../hr-portal/backend/pyproject.toml) 在临时离线环境验证 Python 3.11、现有 FastAPI/HTTPX 与 Authlib 兼容性；将通过的授权依赖限定在验收依赖组，另行锁定隔离 MCP SDK 和 Inspector 版本。依赖冲突即停，不升级全站依赖。
- [X] T003 [P] 在 [hr-portal/backend/tests/mcp/sandbox.py](../../hr-portal/backend/tests/mcp/sandbox.py) 定义一次性 PostgreSQL 15、测试域 HTTPS、独立密钥、上海时钟与网络隔离配置；加载应用前验证本地目标、数据库身份和测试标记，拒绝真实配置、共享卷及未证明隔离的运行环境。

**完成条件**：T001 后才可并行 T002、T003。无目标库隔离证明、客户端无法离线运行或需要真实身份时，停止，不降级为共享环境。

## Phase 2：Foundational｜两条故事共用的保护措施

**目标**：先用合成身份和固定测试响应验证授权、交付及停止机制；此阶段不挂载可返回花名册的服务。对应 FR-01、03～05、07、11～12、21～22 / AC-01、07、11～13。

- [ ] T004 在 [hr-portal/backend/tests/mcp/test_isolation.py](../../hr-portal/backend/tests/mcp/test_isolation.py) 先验证缺标记、非本地目标、非合成批次或存在出网通道均在业务启动前被拒。用替身检测连接尝试，不向真实地址试连；断言无同步、通知、调度及常规应用 MCP 路由。
- [ ] T005 [P] 在 [hr-portal/backend/tests/mcp/fixtures.py](../../hr-portal/backend/tests/mcp/fixtures.py) 按指南构造 S1 的 T01～T06、隐藏与敏感哨兵字段、甲乙有限范围、管理和审计身份。原页面与 MCP 共用同一批记录；仅本夹具映射 `people.app:V` 和 `data.view:E`，不赋超管或无限制标签。
- [ ] T006 [P] 在 [hr-portal/backend/tests/mcp/test_delivery_guard.py](../../hr-portal/backend/tests/mcp/test_delivery_guard.py) 先写失败用例：缺资格、无 E 请求全量、超额、撤销、停止、缺配置、审计提交失败及发送中断；分别断言零交付或发送未知，不能按成功统计。
- [ ] T007 在 [hr-portal/backend/app/mcp/models.py](../../hr-portal/backend/app/mcp/models.py) 定义 Client、待确认请求、一次性授权码、Grant、凭据族、续查句柄和用户小时用量；引用现有 Portal 用户与角色，使用角色级默认关闭的接入属性。只在隔离库装配存储，不让常规 Role 查询依赖未迁移列，不生成生产迁移。
- [ ] T008 在 [hr-portal/backend/app/mcp/guard.py](../../hr-portal/backend/app/mcp/guard.py) 实现每请求加载有效账号、活跃角色显式资格、委托链、过期及撤销、平台与工具状态；拒绝切换身份、自报权限和隐式超管放行。统一实现原子撤销、资格收回和受控停止。全停阻断新授权、续期及新交付并尝试中止在途发送；工具停止联动列表及调用。保留本人撤销通道，状态不明拒绝，恢复不复活失效授权。
- [ ] T009 在 [hr-portal/backend/app/mcp/delivery.py](../../hr-portal/backend/app/mcp/delivery.py) 按数据模型锁定用户与小时窗口，复核当前授权后整页裁决；用量与 [hr-portal/backend/app/system/models.py](../../hr-portal/backend/app/system/models.py) 的去敏准备事件同事务提交后才可发送。与撤销、停止使用同一串行裁决机制。分记本页命中、占额、确认发送或未知，未知不退额、不重发；审计只追加、限权查阅，不可用时阻断新交付。
- [ ] T010 在 [hr-portal/backend/tests/mcp/sandbox.py](../../hr-portal/backend/tests/mcp/sandbox.py) 实现共用应用工厂，组装独立会话、受控时钟、模拟身份与测试策略。由 [hr-portal/backend/tests/mcp/conftest.py](../../hr-portal/backend/tests/mcp/conftest.py) 及本地持续运行模式分别调用。按指南验证回环 HTTPS、端口、信任证书和关闭流程。运行 T004、T006 验证隔离库回滚、独立拒绝日志与停止；不挂载查询路由。

**阻塞条件**：T004～T010 全部通过后才开始故事实施。凡身份、计量、审计或隔离无法证明，不能让业务行到达客户端。

## Phase 3：US1｜用自己的身份直接查花名册（P1）

**目标**：管理员在原角色矩阵授予接入，甲乙从个人设置自主连接，无需指标即可发现、了解并查询合成花名册。

**独立验收**：用全新 S1 和两名仅 V 的非超管账号查询 2026 年入职人员。甲按顺序收到 T01、T02、T03（2+1），乙收到 T02、T04（2），与同批原入口逐项一致。撤回 V 后旧页不可用。无需批量模式或 US2 的多端管理界面。

### 先验证契约

- [ ] T011 [P] [US1] 在 [hr-portal/backend/tests/mcp/test_access_contract.py](../../hr-portal/backend/tests/mcp/test_access_contract.py) 覆盖角色新增默认关闭、更新省略保留、C/U 鉴权、无资格拒绝、动态注册、回调精确匹配、模拟飞书唯一绑定、本人确认或取消、授权码单用、PKCE、资源校验、跨客户端兑换和续期拒绝、续期轮换、本人列表与单项撤销。测试不依赖 MCP 工具路由。
- [ ] T012 [P] [US1] 在 [hr-portal/backend/tests/mcp/test_tools_contract.py](../../hr-portal/backend/tests/mcp/test_tools_contract.py) 覆盖初始化、列工具、三个调用结构、权限空列表、无匹配、非法筛选、隐藏字段、他人游标、批次变化及错误响应不得泄露原值；按[边界矩阵](quickstart.md)先写 US1 各限制的低于、等于和超过上限用例，覆盖缩页续查和九类禁止能力（含临时指标、自主聚合、动态关联）。断言越界不执行业务操作、不泄露、不新增占额。
- [ ] T013 [P] [US1] 在 [hr-portal/backend/tests/mcp/test_roster_parity.py](../../hr-portal/backend/tests/mcp/test_roster_parity.py) 按人员编号、岗位、入职日期及来源顺序核对原入口与预期样本；区分 T05 日期排除与 T06 无权，覆盖无标签、仅中心、仅 E、吞掉非法条件、翻页途中撤权等负例。
- [ ] T014 [P] [US1] 在 [hr-portal/frontend/src/views/system/Roles.mcp.spec.ts](../../hr-portal/frontend/src/views/system/Roles.mcp.spec.ts) 和 [hr-portal/frontend/src/layouts/Default.mcp.spec.ts](../../hr-portal/frontend/src/layouts/Default.mcp.spec.ts) 验证角色勾选回显、个人设置指引、风险提示、拒绝与取消、本人授权列表、最近使用、撤销成功刷新和失败保留；不新增菜单或联动业务权限。

### 实施与集成

- [ ] T015 [P] [US1] 在 [hr-portal/backend/app/roles/schemas.py](../../hr-portal/backend/app/roles/schemas.py) 与 [hr-portal/backend/app/roles/router.py](../../hr-portal/backend/app/roles/router.py) 接入角色级 `mcp_access` 的详情、新建及更新；复用原 C/U 校验和同一事务，不修改菜单、业务操作码或其他角色授权。非验收装配不激活该能力。
- [ ] T016 [P] [US1] 在 [hr-portal/backend/app/data/router.py](../../hr-portal/backend/app/data/router.py) 提取原明细查询可共用的受限投影、人员范围与稳定排序，沿用范围过滤及字段保护，保留原页面输入输出。验证原入口回归，不为 MCP 另建人员库或全量查询分支。
- [ ] T017 [US1] 在 [hr-portal/backend/app/mcp/oauth.py](../../hr-portal/backend/app/mcp/oauth.py) 用已验证授权库实现资源和授权服务器发现、动态注册、授权请求及模拟飞书本人匹配，绑定会话、回调、目标资源、挑战和同意动作；禁止邮箱猜配、未确认签发及不安全重定向。
- [ ] T018 [US1] 在 [hr-portal/backend/app/mcp/oauth.py](../../hr-portal/backend/app/mcp/oauth.py) 完成授权码原子兑换、短期凭据、续期轮换与重用失效、客户端撤销；在 [hr-portal/backend/app/mcp/grants.py](../../hr-portal/backend/app/mcp/grants.py) 实现本人列表、最近使用及调用 T008 的单项撤销接口。凭据只存摘要，不以原登录令牌代替委托。在 T010 工厂独立挂载授权与本人管理路由，跑通 T011，不等待 T024。
- [ ] T019 [US1] 在 [hr-portal/frontend/src/api/roles.ts](../../hr-portal/frontend/src/api/roles.ts) 和 [hr-portal/frontend/src/views/system/Roles.vue](../../hr-portal/frontend/src/views/system/Roles.vue) 接入非菜单「MCP 接入」勾选项，沿用原保存权限、UiCheckbox 与设计令牌；只在隔离功能可用时展示，重开确认其与 V/E 互不联动。
- [ ] T020 [US1] 在 [hr-portal/frontend/src/layouts/Default.vue](../../hr-portal/frontend/src/layouts/Default.vue)、[hr-portal/frontend/src/components/mcp/McpAccessDialog.vue](../../hr-portal/frontend/src/components/mcp/McpAccessDialog.vue) 与 [hr-portal/frontend/src/api/mcp.ts](../../hr-portal/frontend/src/api/mcp.ts) 接入本人设置、地址、指引、风险告知和本人确认或取消。复用 UiDialogShell、UiTable、UiButton 和登录流程壳，展示本人授权、确认时间、期限、状态及最近使用，支持单项撤销确认与取消；失败保留原状态，成功刷新。验证资格失效仍可撤销。跑通 T014。
- [ ] T021 [US1] 在 [hr-portal/backend/app/mcp/roster.py](../../hr-portal/backend/app/mcp/roster.py) 实现 `synthetic.roster` 的可见性及字段用途裁决，调用 T016 的共用查询。只接受员工编号、岗位和入职日期的合法投影与约定条件；缺范围或未知用途拒绝，过滤后为空与拒绝明确分开。
- [ ] T022 [US1] 在 [hr-portal/backend/app/mcp/pagination.py](../../hr-portal/backend/app/mcp/pagination.py) 实现来源同步时间和内部键双降序、页长 1～2、只多取一行的续页判定。句柄绑定用户、授权、对象、字段、条件、模式、排序、权限摘要、批次和期限，每页重验。页长上限单独保存，只能保持或缩小；超额拒绝不扣额、不推进原位置，缩页成功后下调后继上限。禁止跨身份续读或返回内部键与全量人数。
- [ ] T023 [US1] 在 [hr-portal/backend/app/mcp/tools.py](../../hr-portal/backend/app/mcp/tools.py) 实现 `search_hr_data_objects`、`get_hr_data_object_detail`、`query_hr_records`，按契约校验输入，填充业务列、来源、期间、质量、分页和追踪信息；响应文本不得超出结构化授权结果。只启用普通查询，所有业务返回经过 T008、T009。
- [ ] T024 [US1] 在 [hr-portal/backend/app/mcp/transport.py](../../hr-portal/backend/app/mcp/transport.py) 接入 Streamable HTTP、初始化、通知、ping、工具发现及调用、认证挑战和错误分层；核验 Host、Origin、版本及契约各项请求限制。在 T010 隔离工厂追加工具路由，接入 T008、T009 和实际发送回执，禁用缓存与敏感日志。先以无业务行的固定响应及模拟计量事件通过文首全部检查和 T012 的禁止能力、请求及响应边界负例，留存通过证据后才接通 S1 行数据。
- [ ] T025 [US1] 运行 T011～T014 及 [specs/022-user-scoped-mcp-access/quickstart.md](quickstart.md) 的 US1 部分（步骤 1～4、6～8 的单端场景、普通边界和缩页续查）。用真实浏览器和本地 Inspector 验证两人独立连接、对账、最近使用、单项撤销、工具及全局停止与发送回执，记录去敏证据。

**检查点**：FR-01～14、17 禁止项、18～22 的单对象普通查询部分；AC-01、03、07 普通额度、08 单对象、10～13 及 AC-02、04、05 的适用部分。不得宣称多端、批量或真实飞书验收通过。

## Phase 4：US2｜控制读取量并随时停止交付（P1）

**目标**：同一用户的多端交付统一计量，允许独立撤销、停止及追踪。复用 US1 的查询和委托，不建立第二条明细路径。

**独立验收**：用新的隔离实例为甲建立两项授权、乙一项。按 09:00～10:00 固定场景验证甲累计 2→3→拒绝→5→拒绝→新窗 1，乙的 2 行独立。只剩 1 行时两个并发请求恰好成功一次；撤销甲第一项不影响第二项，收回最后资格后两端均拒绝。无需延续 US1 的会话或用量。

### 多端契约与故障验证

- [ ] T026 [P] [US2] 在 [hr-portal/backend/tests/mcp/test_grants_contract.py](../../hr-portal/backend/tests/mcp/test_grants_contract.py) 覆盖本人多授权列表、最近使用、他人引用与不存在的中性响应、重复撤销、停用后撤销、旧凭据续期失败、单项与全局停止以及恢复不复活已撤销授权。
- [ ] T027 [P] [US2] 在 [hr-portal/backend/tests/mcp/test_quota.py](../../hr-portal/backend/tests/mcp/test_quota.py) 按指南验证普通 2/3/4 与批量 4/5/6 行边界、无 E、E 不明、重复读取、换端换授权、重连改条件、小时切换及整页不足；以两个独立 PostgreSQL 会话验证首次建窗和最后 1 行的并发争用。
- [ ] T028 [P] [US2] 在 [hr-portal/backend/tests/mcp/test_audit_failures.py](../../hr-portal/backend/tests/mcp/test_audit_failures.py) 按指南控制查询中、准备提交前后及发送完成后的撤销，验证两种提交顺序；注入审计及计量故障、超时、断连与全停。断言准备失败零交付、未知不退额、失败不降级、普通用户不可查改审计、业务文本不触发写入或外发。
- [ ] T029 [P] [US2] 在 [hr-portal/frontend/src/components/mcp/McpAccessDialog.spec.ts](../../hr-portal/frontend/src/components/mcp/McpAccessDialog.spec.ts) 覆盖多端使用记录独立刷新、撤销一项保留其余、资格失效后仍可撤销和禁止新增连接。

### 多端联动与批量集成

- [ ] T030 [P] [US2] 基于 T020 的 [hr-portal/frontend/src/components/mcp/McpAccessDialog.vue](../../hr-portal/frontend/src/components/mcp/McpAccessDialog.vue) 验证多端独立状态：另一端操作后重新打开或刷新可看到最新状态，撤销一项不误清其他授权，跑通 T029。不重复创建列表或撤销流程。
- [ ] T031 [P] [US2] 在 [hr-portal/backend/app/mcp/tools.py](../../hr-portal/backend/app/mcp/tools.py) 与 [hr-portal/backend/app/mcp/delivery.py](../../hr-portal/backend/app/mcp/delivery.py) 开启受控 `bulk` 和普通额度后的 E 校验；显式全量缺 E 取数前拒绝。按当前 V/E 选择测试总上限 3 或 5，不能累加为 8；重读按实发行计，空页与拒绝不扣额。通过 T027 后才允许演示批量。
- [ ] T032 [US2] 在 [hr-portal/backend/app/mcp/grants.py](../../hr-portal/backend/app/mcp/grants.py) 和 [hr-portal/backend/app/mcp/guard.py](../../hr-portal/backend/app/mcp/guard.py) 复核 T008、T018 的跨端效果：撤销一项不影响另一项，收回最后资格或禁用账号影响所有端，单工具与全局停止、恢复均符合契约。只验证同一撤销实现，不再建设一套接口；通过 T026。
- [ ] T033 [US2] 用 T028 验证 [hr-portal/backend/app/mcp/delivery.py](../../hr-portal/backend/app/mcp/delivery.py) 和 [hr-portal/backend/app/mcp/transport.py](../../hr-portal/backend/app/mcp/transport.py) 在并发及故障下沿用 T009、T024 的提交与回执逻辑。按追踪号核对命中、占额、确认发送或未知及客户端独立实收；验证审计限权、去敏和全停中止尝试。
- [ ] T034 [US2] 在 [hr-portal/backend/tests/mcp/test_multi_client.py](../../hr-portal/backend/tests/mcp/test_multi_client.py) 用两项真实协议委托跑通跨端操作，核对换令牌、跨授权续页、重新授权不清零、撤权下一请求生效及并发时实际收包量；回归 T006 与 T026～T029。
- [ ] T035 [US2] 按 [specs/022-user-scoped-mcp-access/quickstart.md](quickstart.md) 步骤 5～8 在本地浏览器与客户端验证两端累计、撤销与停止，逐项比对正常实收和审计记录，登记故障与未知状态；不接受仅有单测的通过结论。

**检查点**：FR-03～05、11～12、19～22 / AC-07、10～13。限额仅为合成输入，禁止转换成生产默认策略。

## Phase 5：Polish｜联合验收与停止

- [ ] T036 [P] 在 [hr-portal/backend/tests/mcp/test_isolation.py](../../hr-portal/backend/tests/mcp/test_isolation.py) 回归普通装配无测试入口、无新增生产表依赖、无越界连接或业务写入；在独立隔离实例重跑原角色与花名册相关回归，检查诊断日志不含合成哨兵值和秘密。
- [ ] T037 [P] 按 [specs/022-user-scoped-mcp-access/quickstart.md](quickstart.md) 在另一全新隔离实例完成两名试用者的真实 PC 验收：各自独立连接、查询、解释范围、撤销并说明已取副本不能收回；登记浏览器、Inspector、协议版本、追踪号和去敏对账摘要。
- [ ] T038 在 [specs/022-user-scoped-mcp-access/tasks.md](tasks.md) 分层汇总 T025、T035～T037 证据及 SC-01～04、06 结果。验收结束关闭隔离入口、撤销测试委托并保留获准审计证据。未通过项保持未勾选，禁止据此启用真实接入。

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
| T002 离线依赖 | 2026-12-17 按批准的方案 A 分进程验证，[验收依赖组](../../hr-portal/backend/tests/mcp/pyproject.toml) 分开安装，不并入 Portal。Linux Python 3.11.18，FastAPI 0.114.2 / HTTPX 0.27.2 / cryptography 43.0.3 经匿名管道调用 Authlib 1.9.12 / cryptography 51.0.1，合成 S256 正确通过、错误拒绝。 | 同解释器冲突仍存在，不使用有安全公告的 1.6.12。独立 SDK 1.30.0 / HTTPX 0.29.0 导入通过；Node 24.24.0 / Inspector CLI 2.19.0 断网启动，受信 HTTPS 临时端口探针收到一次 initialize，固定 503 后客户端报错退出。仅验证依赖与传输可用性，不是 OAuth 流程或 MCP 互通验收。 |
| T003 隔离配置 | [sandbox.py](../../hr-portal/backend/tests/mcp/sandbox.py)；专用 WSL2 Debian bookworm，禁 Windows 盘和互操作。验收进程独立网络、PID、IPC、挂载空间，只读根、私有 tmpfs、无宿主共享挂载、非特权、仅 lo。缺标记、继承 DB_NAME 或 SECRET_BOX_KEY 在初始化前拒绝。 | 真实 PG 15.20，127.0.0.1:55432，S1 及实例身份核验成功，S2 拒绝；非超管、不可建库建角色、Asia/Shanghai。正常及异常退出清理通过。portal.test 独立证书（密钥 0600），临时回环 HTTPS 204，错域或未信任拒绝；443 及持续运行留 T010。未导入常规应用。 |
| Phase 1 复验（仅 T002、T003） | 2026-12-17：[隔离运行入口](../../hr-portal/backend/tests/mcp/run_phase1.sh) + [五组环境检查](../../hr-portal/backend/tests/mcp/phase1_checks.py)。前提是已预置上述 Linux 依赖的专用 WSL2 实例；在仓库根目录用 Git Bash 执行 `bash hr-portal/backend/tests/mcp/run_phase1.sh MCP022-FVkPY3mX`。只传入检查代码、沙箱模块与验收依赖清单，不运行普通 pytest 或 Portal。 | 脚本语法通过；空目标和非法目标均在启动 WSL 前退出（2）。两轮独立运行均 5/5：隔离预检、授权依赖与 SDK、HTTPS 与 Inspector 固定 503、PG15 S1 正常释放、S2 拒绝及异常清理。仅合成数据，无业务明细。只补充 Phase 1 证据，不抵扣 T004～T010，任务进度仍为 3/38。 |
| 代码与自动化 | 角色、查询、授权、并发、故障及原入口回归通过 | T004 及后续尚未执行 |
| 隔离 PostgreSQL / API | SC-02 同条件逐项一致率 100%；SC-03、04 越权和超额均为 0 | 未执行 |
| PC / MCP 客户端 | SC-01 独立完成 2/2；SC-06 审计可用时五类样本追踪覆盖率 100%，停止后新批准的交付为 0，在途按裁决顺序单独核对 | 未执行 |
| 部署 / 生产 | 不在本轮范围，不得推定通过 | 不执行 |

发现非合成来源、未授权数据、异常出网或不可追溯交付，立即停止相关验收、关闭隔离入口并保留证据。不得删除审计、绕过校验、改用真实飞书或共享数据库继续。
