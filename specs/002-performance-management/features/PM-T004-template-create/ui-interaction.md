# PM-T004 流程设置交互说明

## PM-T004-T05-F44 评估内容设置分组

- 复用「添加内容」抽屉现有开关和权限边界，开启时可进「设置分组」。弹窗包含说明区、两列分组卡、可搜索多选、正文底部添加入口与独立取消/确定栏。名称必填；确定只应用当前编辑稿，取消或关闭不应用。
- 两组不显示删除，三组及以上每组显示删除，删回两组后全部隐藏。候选从原抽屉数据与选择限制派生，不进行逐组请求。飞书样本的新增行曾自动带出标签，但未确认生成口径，本轮不固化样本或推断项目分组规则。
- 视觉基准：REA 两组 `ev_5639cf9ec01890dad71092f47bda4136c7bcedd695e4c27a3b7a1c585e07b361`、三组/下拉 `ev_7346a562b78054f135c0a1fc2fb3726832ae932d8078874301ec4a1a836dd2cf`。现有 T05 路径局部还原，未新增页面/权限/接口/迁移，未接员工侧可见性；「查看示例」使用本地说明气泡，未采原示例内容。

## PM-T004-T05-F43 添加内容抽屉的展开与操作位

- 头部复选位、内容列和右侧操作位跨题型共享。编辑图标仅在卡片悬停或键盘焦点进入时出现，位于展开箭头左侧；展开箭头固定最右，展开只切换方向；面板右缘锚定视口，随根滚动槽实际宽度自动补偿，列表单独预留滚动槽避免箭头横移。按钮使用相同的中性图标色、独立 hover 底色，展开不持续高亮。保留锁定策略。
- 展开时显示卡片描述（如有）、从标题列起的虚线和详情。卡片头部描述只占一行，超宽时省略，不能因换行撑高头部或移动卡片头部的复选框。详情按项顺序复用共享题项渲染器：工作总结/文本富文本框、评分评级等级控件、自定义标签的题名与说明、复选区和补充说明框。未勾标签显示「勾选标签后填写」。详情仅预览，不改变候选的勾选及答案。全部展开针对可见候选。已勾选、未勾选、禁用候选的复选框共用标题行左列，在列内横向居中、在标题（含展开描述）区域内垂直居中，不随详情高度或勾选状态偏移。
- 批量按钮补采：飞书同一按钮的 DOM 中，「全部展开」为 `ExpandOutlined`（斜向外扩），「全部收起」为 `MinimizeOutlined`（斜向内收）；均为 24×24 SVG 视框、实显 14×14，路径以 `currentColor` 填充。使用共享文字按钮和现有图标尺寸 token，文案、图标与 `aria-expanded` 同步；单卡箭头不变。定向 CDP 两态记录 SHA-256：`0d21587f45588edeb7c59560df2a2cbb8b6430da624d8f434dda2b6503991f88`；采集后恢复原折叠状态。
- 悬停分区：卡片任一区域悬停时，普通候选主标题使用 B500 蓝色，描述保留 N600 灰色，受选用范围限制的候选保持禁用色。头部文字沿用浏览器原生文字光标；复选框和按钮各自保留控件光标。展开后的只读题项（包含题名和控件）显示禁止光标，题项之外的留白不显示禁止光标。不改变控件交互或其他预览模式。
- 视觉基准：抽屉折叠、展开与未选态见 REA `ev_4d31369d72f382ae154d733fa3087601d3f54e9dcfc7efe114914f002fdb23b4`、`ev_700a11a3fbb3d533e6ccd8035988df1d29b949b3d8905a4048fdb859387f0d72`、`ev_10e1e97d473eedcbc318dc58a91fbd38b1f1d196947f320fa4d80f9b50d29034` 与新模板 `ev_ccee96ed94ff26e3d33aab6c8a999bd54517535c13b8c2386363dcc23157caaf`。卡片 hover 边线转蓝；卡片与补充框随原生缩放对齐边线，不写死分数像素。卡宽随容器变化，预留 8px 滚动槽。
- 已选态补采：抽屉题项的 `pointer-events: none` 禁止试填；同模板编辑弹窗可临时勾选，REA `ev_f99b4cff05f116b59da9e075ae7ff88ed96a4c4abe26874a34252ab81a0c84c9` 为编辑预览证据，不是抽屉内勾选。已选后占位换成一条共用工具栏（32px）及每个标签的色块（24px）和独立补充框（空白输入区最小 30px）。抽屉用既有默认勾选配置渲染，复用布局但不显示删除操作，保持只读；编辑预览、员工填写和保存契约不变。飞书编辑已取消，勾选和取消观察窗内无同源写请求。

## PM-T004-T05-F42 校准更多参考设置与模板预览

- 在原「选择参考内容」抽屉勾选并确认「更多参考」。点击组标题时，右栏显示「内容设置 → 页面名称」；点击子项或按 Enter/Space，右栏显示「更多参考设置 → 名称／显示开关／说明」。关闭项在编辑区保留，以 0.5 透明度和不可见图标标记；尝试关闭最后一项时，保留勾选并提示「至少开启一项」。名称去除首尾空白后须为 1–100 字符；非法时聚焦该项且不发送 PATCH。
- 「下一步」保存后，模板预览使用已保存的组名、子项名称和开关，只渲染开启项及示例表头、占位文案，不展示编辑控件或实际员工数据。切换参考页签不再次请求配置。绩效说明不承诺跨周期授权。
- 跨环节复用：现有入口直接配置的「更多参考」共用中栏三项、标题竖线、右栏及预览组件，各环节独立保存。非法名称定位到对应环节和子项：普通环节打开「配置参考内容」，结果查看留在原结果页，保留参考区域顺序。引用其他环节不递归带入来源环节的「更多参考」；不新增入口或变更权限。
- 视觉以飞书实际 DOM／计算样式为准（REA `ev_4398867dd3103447d0e02aaf50e255b891f6320c8a425363454437acacb39f7f`，1280×673，DPR 1.5）。本地同视口复测：抽屉宽 680px、内距 24px；卡片内距 12×16px、圆角 6px；组圆角 4px、选中边框 2px `#3370ff`、组标题 18/26px 600；表头 `#f2f3f5`、内距 12px、14/22px 600，示例行高 45px；右栏 320px、输入高 31.33px、复选框 16×16px。组宽随共享中栏变化，本地 590px、采集样本 592px，未固定为样本宽度。
- 标题竖线补采：飞书编辑区三项及预览区可见项均为 `#3370ff`、2×16px，24px 标题行内顶部相距 4px，距文字 8px。编辑区关闭项的竖线随内容降至 0.5 不透明度；预览仍只显示开启项。本地 Chromium 已按计算样式验证。
- [首轮编辑验收图](../../ui-blueprints/PM-T004-T05-F42-implemented-more-reference-editor.png) · [首轮预览验收图](../../ui-blueprints/PM-T004-T05-F42-implemented-more-reference-preview.png)。两图为竖线补齐前的本地向导和隔离 HTTP 样例，仅作验收留证，不用于推断目标 DOM；不代表真实数据库或生产验收。既有向导内局部改动，无新页面蓝图。

## CR-005-T05-C01 动态环节状态中文显示修复（2026-11-21）

- 成员列表动态stage:*列复用PerformanceTaskStatus显示待完成/已完成/已逾期/已拒绝及共享圆点；缺值或未知编码显示--，不推定完成状态。导出使用同一中文标签，保留后端编码与排序规则。属现有字段展示修复，无新蓝图/API/迁移/权限变化。
- 两页面spec215 passed、类型与生产构建通过；实际Vue隔离数据浏览器验证pageerror0，独立实现图CR-005-T05-C01-implemented-chinese-stage-status-20261121.png已查看，不代表生产部署。

## CR-005-T05-U01 周期 360° 设置展示修复（2026-12-03）

- 匿名开关下只保留一段说明，和邀请提示一样在同段末尾提供「查看示例」。两者复用 840px 模态壳、关闭和「知道了」，只展示随应用发布的固定示意图，不读取实际评估人或发送业务请求。探索基线：REA `ev_ec75313c33e6f14c1bd5f9e5fbc1beafc19d4c4720c64c2c0089ad8a7bbdddc5`；两项描述选项的标题和图取自已留存的周期页静态证据。
- 匿名下限浮层说明结果总人数与按评估关系人数的区别；「显示」「隐藏」各有独立示意浮层，可通过 hover 或键盘聚焦打开，不改变选中值。共享单选在可用状态用 pointer，禁用时仍不可操作；两处步进框数字左对齐，沿用既有整数范围和空值校验。
- 删除说明仍以本地已确认的上级时窗、本人再编辑例外、非默认且未提交规则为准，不照搬目标页面较宽的权限说明。取消匿名第二段说明不改变项目启动冻结；不改匿名结果字段、周期接口、数据或授权。既有表单局部调整，适用 Spec 012 N00/N11，无新页面或蓝图。

## CR-005-T05 周期360设置与匿名/成员列交互 v1（2026-11-21 用户确认）

- 用户确认本轮新建周期截图为设置区v1：多模板中任一evaluation稳定角色为assessment.reviewer_360时原位显示三组checkbox；流程加载中/失败禁保存并提供重试，切换旧请求不得覆盖当前选择。移除最后360模板只隐藏并保留配置；匿名/提示默认关闭，下限独立switch打开默认3、关闭0，整数1～99；提示数量0～99、超过N才提示，中文内容非空白且≤5000字。周期语言仍zh-CN。
- 匿名新项目启动冻结、历史项目保留原行为；删除和提示为实时周期策略。描述文案区分本人合法再编辑可移除自己的有效未评价邀请和确认上级受周期开关/时窗限制，默认/已提交不可删。匿名all无结果查看身份例外，reviewee仅被评估人；未达人数门槛仅显示匿名自愿正文，无自愿显示限制提示，员工结果区同样保留限制原因。
- 参考/结果继续用readonly公共Renderer，display_key承载匿名展开状态、不包含真实任务ID；后端先裁剪正文和身份，匿名无身份浮层及身份排序。内容维度和已获准关系取真实响应形成筛选，人员类型缺可信字段只保留全部，不造数据；员工结果保持F40简洁独立外壳。
- 成员列分别消费columns/allowed/default/locked/sort；空搜索/分页不重算允许集合，用户拖序不因评级刷新丢失。多锁定列顶部且不可取消，取消不写；确定等服务端成功才应用关闭，失败保留草稿并可重试，重开恢复账户/员工/场景/周期/项目/角色节点隔离的偏好，迟到响应不串身份。缺可信来源字段不进入allowed，不硬编码25列或加入360聚合评级。
- Spec012 N00/N11适用，复用tokens、PromptNotice/UiCheckbox/UiSwitch/UiDrawerShell/UiSortableList/UiTable/TemplateRenderer，无新页面或UCP。三张实际组件独立PNG及测试/迁移限制见atomic-tasks本轮卡；组件受控验收不代表真实登录API/数据库或所有状态像素完成。


## F41 上限确认持续与共享逾期提交 V5（2026-11-20 用户确认）

- 用户明确上限弹窗必须主动确认后关闭；同任务的名单复制回写、自动保存和busy变化不关闭弹窗。仅“我知道了”确认关闭；该实例通过共享弹窗可选dismissible=false禁止Esc/遮罩取消，其他弹窗默认行为保持。切换真实项目/来源任务/目标人员/节点或离开页面不保留旧上下文弹窗。
- 用户再次明确所有环节沿共享逾期一次提交逻辑，覆盖V3/V4“目标评价截止后不得派发”的旧保护：来源邀请/确认任务合法提交时，不因目标评价已截止返回REVIEWER_360_EVALUATION_WINDOW_CLOSED；新增评价任务保留该评价节点原始available_at/due_at，不改为当前时间、不延长截止。评价任务本身沿普通evaluation的全局/周期逾期策略决定填写/提交，逾期首次提交共用确认弹窗并提交后锁定。来源任务仍重验真实处理人、当前策略、前置、最终锁和双版本，不允许第二次逾期提交。
- 正式提交成功沿现有共享跳转/完成内容/read名单，失败保留草稿；旧服务仍返回窗口错误码时显示中文原因，不在底栏泄露内部枚举。仅消除此专属拦截，不放开校准/复议或逾期确认上级撤销他人已生效邀请。
- 原页面局部修复，无新信息架构或迁移；复用PerformanceConfirmDialog/SelfSummaryTask与普通任务状态判断，扩展现有测试和实际Vue受控交互证据。
- 实际Vue共享页验证：上限框在自动保存后持续，Esc/遮罩不关闭，主动确认后再提交触发共享逾期确认；确认前零提交，确认后一次提交，view=1完成只读内容且无搜索/编辑，pageerror=0。实现图PM-T004-T05-F41-v5-limit-ack-20261120.png、PM-T004-T05-F41-v5-overdue-completed-20261120.png已采集并查看，仅受控API与示例数据。后端1056 passed/5 skipped，前端221 passed；真实PG/并发/部署未执行。

## F41 360°再次编辑、确认不限额与只读名单 V4（2026-11-20 用户确认）

- 本轮用户明确覆盖V2/V3本人有效邀请不可删的限制：任务处于合法编辑状态时，本人自己正式邀请且评价未提交的人员可移除，不依赖周期确认上级删除开关；系统默认和已提交评价不可删除。达到人数上限只禁用添加，合法删除始终可用，删后额度减少并恢复搜索。移除仍存私有草稿增量，正式提交时同事务复验来源/评价提交状态再撤销，保留历史答案与审计；不修改他人任务完成状态。
- 360°确认任务不受主/二次邀请人数上限限制。名单DTO追加来源task_kind，确认返回effective_limit=null，前端不从原配置重算硬上限；候选、POST和正式提交执行同一规则，保留身份、时间、模板候选和目标评价窗口等独立限制。被评估人邀请任务的配置额度不变。
- 只读（read）状态仅展示已邀请列表、分组及人员，不显示搜索、添加标题、人数提示/上级HRBP说明或删除按钮；共享完成提示/编辑入口仍由外层框架控制。点击编辑后显示最新名单和操作区，合法达限时搜索灰但删除可用。
- 共享上级评估进行中无法编辑的部署反馈单独追踪实际入口和API事实；不凭列表状态或查看权强开字段，不将受控测试称为部署现场修复。现有测试新增12例真实控件覆盖上级pending/submitted/use/discard/view1→编辑与两类360编辑→view=edit→候选，最终SelfSummaryTask168 passed；未发现可确证入口业务bug，部署状态仍unknown。
- 本轮实际Vue+隔离API走查达限可删/删后恢复、确认超限可搜索、read仅名单通过，pageerror=0。两图PM-T004-T05-F41-v4-limit-delete-20261120.png和PM-T004-T05-F41-v4-readonly-roster-20261120.png已采集并查看。主线程后端联合1056 passed/5 skipped、前端六文件575 passed、vue-tsc+Vite通过（48.36s），真实数据库持久化/并发/生产not-run。

## F41 360°共享任务与DOM还原 V3（2026-11-20 用户确认，覆盖V2冲突规则）

- 用户要求邀请/确认完整沿普通环节共享任务框架：详情、总览、参考填写入口、名单/候选/草稿增删、表单草稿和正式提交均使用当前全局/周期逾期策略。未正式提交在共享策略允许下保留一次逾期补交；搜索、默认名单、保存草稿不消耗次数，首次逾期正式提交后所有写入口锁定。周期仅EVALUATION范围不关闭邀请/确认，ALL才命中。校准/复议原特例不改变。
- 截止前提交后共用真实提交人/时间与“可在截止前继续编辑”CompletionNotice，编辑沿原view=edit与当前名单读取；只读提交快照、真实权限和最终锁不变。过期或策略中途关闭不得由前端解锁。来源补交与目标评价派发时窗分开，目标评价截止后不新增任务；已生效邀请撤销仍严格限制原节点时窗，不能随补交放宽。
- 邀请说明为标题后的一整段正文，包含配置最少建议、有效上限、当前额度、达到限制和上级/HRBP说明，达到实际文本容器宽度再自然换行。无独立limit块、硬编码换行或无依据的内容宽度；模板/运行复用同一InviteBody，模板配置的独立提示条仍走原PromptDisplay与真实换行配置。
- 目标计算样式：说明14/21、标题600、正文#646A73，说明至搜索8px、搜索高32px、名单上距24px、标题至分组6px、分组32px高至表格8px。表格独立外壳1px #DEE0E3/6px圆角/裁剪，table auto布局、宽calc(100%+2px)/margin-1px、行高24px、td padding15px12px/垂直居中，分类600/nowrap。108px是声明宽度，按邀请人长分类可撑宽（目标实测148.5px），不强锁fixed布局。普通单行行高55px由内容决定。
- 人员标签24px高、padding0 8px 0 2px、内内容22px、20px头像/姓名间距4px、姓名上限200px截断、12px关闭SVG；默认灰rgba(31,35,41,.1)、可删浅蓝rgba(51,112,255,.12)，关闭图标rgba(76,136,255,.6)与hover沿目标。身份/离职/组别继续复用既有组件，不全局改变成员样式或伪造头像。
- 搜索禁用只沿共享disabled/not-allowed光标；用户明确不要hover文字、tooltip、额外提示图层。达到人数上限时主动弹出的共享确认框仍保留。错误/版本冲突沿现有错误和重读，不用悬浮提示替代。
- 本轮沿既有页面/工作区/组件局部修复，无新信息架构/迁移；Spec012 N00/N11与既有设计token适用。实现截图独立保存PM-T004-T05-F41-v3-dom-table-20261120.png与PM-T004-T05-F41-v3-shared-completion-20261120.png且已查看。最终同宽1321px按邀请人分类148.5px/四行55px/表221px，关系109px/三行55px/表166px，tag24px/close12px，正文一段自然换行、390px无页面横向溢出；局部字体token对齐目标，不修改全局成员基线。实际共享路由窗内submit→完成提示→edit→搜索恢复、逾期确认取消零写/确认一次写后锁定、禁用hover无tooltip均通过，pageerror=0。配置/运行同源和普通任务回归由既有测试证明；实际数据库与受控浏览器证据分开。

## F41 360°邀请运行优化 V2（2026-11-20 用户确认）

- 用户基于本轮REA的DOM/接口/截图要求完成全部优化，删除规则明确选择“草稿可删，生效后受控”；保留原工作区和信息架构，不新建整页蓝图。沿Spec012 N0001/N0002/N0004/N0005/N11复用现有token和共享控件。
- 原填写页SearchSelect可搜索、鼠标或Enter单人添加到云端草稿，候选副标题显示部门/真实关系；只读侧栏无写权，不根据查看权开放搜索，编辑仍走真实任务填写入口。选人/删除只修改草稿，正式提交才生成/撤销评估任务；取消与重开保留已存草稿。
- 说明使用服务端额度count和有效规则，名单标题使用total。达到主LIMIT与启用二次LIMIT中最小值时禁用搜索，刚到达时共享PerformanceConfirmDialog显示标题“已达 360° 评估人邀请数量上限”、动态人数/默认排除说明和唯一“我知道了”。SUGGESTED不禁用。
- 名单左分类108px、右人员标签换行，灰底分类/1px边框、单元格15px12px、标签间距8px；20px共享成员身份头像与姓名，只有服务端can_revoke且当前可编辑才显示×，默认中性灰、可删浅蓝，无独立撤销操作列。本人自己的非默认私有草稿可移除；已生效仅周期删除开关和确认上级/时窗/未提交评价同时成立时可撤销；默认与已提交评价保留。
- 按关系默认不同上级同事/相同上级同事，按真实返回关系追加其他组，不伪造虚线关系；按邀请人固定系统默认邀请/自己邀请/上级邀请/HRBP 或其他人邀请，空组显示暂无人员，切换只改变分组。
- 周期原新建/编辑表单的评估设置内加入默认关闭的“允许删除被评估人的 360° 评估人”开关和说明；复用现有switch-field与保存/错误保留/回读，不增加新页面。该开关仅控制已生效评价撤权，本人私有草稿移除不受其限制。
- loading/busy时禁止重复增删；失败保留名单、显式重试；409保留并要求重新读取；切任务丢弃迟到响应，正式提交必须带当前名单version。桌面/双屏/窄屏保持无页面横向溢出。
- 实现证据：`../../ui-blueprints/PM-T004-T05-F41-invite-runtime-v2-20261120.png`、`PM-T004-T05-F41-cycle-delete-policy-20261120.png`已采集并查看。实际Vue+隔离合成API验证4→5额度/7→8总数、上限弹窗和disabled、删除草稿恢复search、四邀请来源组；390px无横向溢出，pageerror=0；最终搜索/主体均712px，分类首列不换行。周期页默认关闭及点击开启通过，pageerror=0。实际截图、测试、真实数据库迁移验收分别记录，不将受控API等同真实数据库。


## F41 复议详情与截止前再编辑（2026-11-16 用户确认，覆盖 F40 冲突规则）

- 确认来源：用户提供 Ardot `746981016187965 / 17:1776` 待处理提示条与飞书 alice.xiao 已处理详情，明确每次正式提交立即生效、不等截止；角色分类来自后台模板，HRBP/指定人员等不可固定，随后要求完成全部开发修复。本节作为该既有界面的已确认交互版本 V1，不新增独立页面或视觉体系。
- 路径：项目管理成员列表、绩效评估的团队/关注人员结果成员列表 → 共享详情侧栏；首次处理及侧栏再编辑统一进入 CR-010-F21/F21-T01 的完整 template-task 工作区，保留全屏/双屏和草稿选择。团队/关注入口携带真实任务、项目、周期、员工、节点及 return_entry=team/focus、原成员快照和来源页签；提交后回原入口、成员和复议页签，取消沿浏览器返回恢复原抽屉。失败保留输入。
- 2026-11-19 四项修复（用户确认）：处理中标题“复议处理中”、处理人、处理截止时间分三行左对齐；本人有实际任务写权限且未截止时，标题行右侧显示编辑，沿现有任务检查/草稿选择跳转。非本人按后端逐任务 can_remind 在处理人姓名右侧同行显示 PerformanceReminderButton text（14px铃铛＋“催办”文字，gap4、padding2px4px），接既有确认/预览/6小时去重/反馈链；本人可编辑时不显示催办，不由结果查看权推导催办资格。变更记录从复议正文移至外层卡片标题右侧，复用上级评估的 PerformanceChangeHistory 与弹窗；空历史不显示、切人/切页签清理旧弹窗。保持后端鉴权、历史/正式结果/草稿及快照语义。既有页面小修，不新建蓝图，Spec012 N00/N11适用。
- 本轮受控验收：5文件388项回归及类型/构建通过；真实Vite路由＋隔离Chrome/合成API，团队编辑→完整工作区→提交返回原成员复议Tab、关注入口同行催办→确认→取消、标题同行历史弹窗、本人处理中编辑/无催办通过。三行文字x均520px，处理人及催办y均214.5px，pageerror=0，无通知POST。独立截图 `../../ui-blueprints/PM-T004-T02-F41-implemented-team-edit-20261119.png`、`PM-T004-T02-F41-implemented-handler-remind-20261119.png`、`PM-T004-T02-F41-implemented-pending-layout-20261119.png`、`PM-T004-T02-F41-implemented-title-history-20261119.png` 已读取；不冒充真实后端/数据库或生产验收。
- 有效且未撤回的申请才出现复议 Tab，名称来自项目生效模板；未处理白卡显示信息提示条“复议处理中”、每个有效处理人的角色分类/display_name/单任务催办、处理截止时间。填写态提示标题为“处理人”，下一行显示角色分类和真实姓名，不显示催办。
- 已提交侧栏显示真实提交人和提交时间，截止前且有实际任务写权限时显示“你可在…前继续编辑”和编辑入口；截止后入口消失，服务端拒绝保存/提交/丢弃草稿。项目管理查看权不提升为处理权；有效授权沿既有判断，真实提交人不得取同步任务的原 handler。
- 正式提交立即替换复议有效结果；草稿不影响正式结果。原最终结果 Tab 显示复议申请时冻结的正式结果（含此前已生效校准），复议 Tab 结果区显示最新正式复议结果；不修改历史终评答案或开通记录，不全局撤销正式结果覆盖。
- 复议详情展示申请理由、累计调整前后差异、按次正式提交变更记录。字段按稳定身份和重复实例匹配，保留显式清空、评级选项标题及只读可见性。历史复议缺少可信基线继续明确拒绝，不猜造。
- 员工完成态补齐（2026-11-17 用户要求完成修复）：员工本人“我的绩效 → 查看绩效结果”使用后端已有 `closed_at` 优先显示绿色成功提示，标题独立一行“已完成”，正文“你的复议已于 {北京时间 YYYY-MM-DD HH:mm}（GMT+8） 处理完成，最终结果如下”。时间取真实最近正式处理的 `closed_at`，不硬编码样例时间。完成提示整块替换原复议中卡，等待处理说明、编辑/撤回及右上发起复议入口均不渲染，不新增复议详情入口；状态刷新至完成时关闭已打开的员工编辑/撤回弹窗。下方仍用原只读结果渲染链，不改变处理人权限或全局节点状态。复用 `PerformancePromptNotice` success 与 `formatDisplayDateTime`，仅局部将文本容器覆盖为 block 以保持两行结构与窄屏左对齐。REA依据 `ev_59366a12ae6d3ecf5447a66bc5f13ac59edc07c4682fc4b65ea51ff86b272c81`；既有页面小修，适用Spec012 N00/N11，无新信息架构/蓝图。组件受控实现截图 `../../ui-blueprints/PM-T004-T02-F41-implemented-employee-completion.png` 与 `../../ui-blueprints/PM-T004-T02-F41-implemented-employee-completion-mobile.png` 不冒充完整页面或真实API/数据库证据。
- 首次处理后员工申请仍不可编辑/撤回/重发；本次只放开实际处理人的截止前再编辑。多人共用正式结果与版本，旧版本提交409，保留原输入并提示刷新。复用既有审计记录每次实际操作者/时间/前后值，不新增消息/表单引擎。
- Loading/error/403/404/409：加载结束前不出现可写操作，加载失败可重试；无查看权限不泄露内容，无处理权限只读，旧版本/截止中途失效保留输入且拒绝写入。原工作总结/校准/360交互保持。
- F41 结果调整区 DOM 对齐（2026-11-16 用户要求）：真实飞书 `结果调整` DOM 及计算样式实采；结果调整标题和内容组标题复用蓝色2×16px竖线/16px600/24px共享标题，不再展示“调整前/调整后”双栏和字段拼接标题。按section/重复实例分组，组内字段按目标反向显示；灰底#F5F6F7、padding16、radius4，组间32；组内首行标题后12px，后续字段前20px/1px #DEE0E3分隔线/后20px。文本采用同一行删除线#621C18+红底rgba(245,74,69,.1)与新增绿底rgba(52,199,36,.1)，相同文本不重复；评级使用配置档位胶囊（44×24）与14px箭头、两侧12px间距。仅调整主区呈现，历史弹窗/接口/权限/持久化不变。新实现截图 `../../ui-blueprints/PM-T004-T02-F41-implemented-adjustments-dom.png`，非此前双栏截图。
- F41 变更记录弹窗 DOM 对齐（2026-11-16 用户要求）：按真实页面 DOM 还原 800px 弹窗、72px标题区、24px左右内距、20px头像与提交人/分隔线/环节名两行元信息、字段名称及灰底差异容器、折叠收起状态与底部80×32确认按钮。展开测得435px、收起214px，正文内容采用既有行内删除/新增组件，键盘Enter、鼠标折叠、关闭及390px无横向溢出已验证。新增截图 `../../ui-blueprints/PM-T004-T02-F41-implemented-history-dom.png`，无后端/API/历史数据结构变化。
- 处理列表动态评级补齐（2026-11-17 用户授权完成修复）：复用既有 `ProjectMemberListPanel`、动态列设置和 `PerformanceRatingTag`，API继续 `rating_columns + ratings`；列名/稳定key/选项来自申请时冻结且已裁剪的复议schema，包含只读可见评级，隐藏项不出列，不改变普通评估任务排除只读题的合同。待首次处理显示冻结原值，正式change/keep后显示任务正式结果，私有草稿不参与；保持只隐藏填写页调整区，不清空列表已有可信评级。查询保留项目/节点/成员快照/处理人约束并要求未撤回真实申请，撤销任务排除；旧申请无可信基线继续409、不回退当前终评。分页和搜索空结果保留当前授权任务范围内的动态列集合，逐行不填补其他申请不可见字段。真实Vite `/performance/review?project_id=3&node=appeal&cycle_id=1` +隔离合成API实测待处理行同时显示年度绩效B/价值贡献A，无管理三页签，pageerror=0；截图 `../../ui-blueprints/PM-T004-F41-implemented-reconsideration-list-20261117.png` 已读取，不冒充真实数据库/生产证据。现有页面数据修复，无新信息架构/蓝图，Spec012 N00/N11适用。
- F41 验收图目标：`../../ui-blueprints/PM-T004-T02-F41-implemented-reconsideration.png`；仅真实实现运行图可作为实现证据，受控 API 与真实数据库证据分别记录。

## F40 结果复议处理统一工作区（2026-11-10 用户确认；提交后锁定及返回规则由 F41 覆盖）

- 复用既有 CR-008 工作区 v1、共享成员表格和 TemplateRenderer；处理列表不再显示“成员列表/矩阵分析/统计报表”页签，不改变上级评估、校准和360节点。
- 处理页与模板预览共用固定内容结构：标题 → 复议理由标题/安全只读正文 → 保持/变更选择 → 条件结果区，均在同一白卡。保持仅隐藏结果区，不新增解释文案或空态；变更显示模板投影及可信原值。show_result_and_modify=false隐藏选择及结果，实际按keep处理。
- 复议局部设置保存到复议节点自身calibration_settings，复用校准投影算法但不借校准节点配置；已使用模板结构/写权限锁继续生效。必填、隐藏、只读、标题、提示和字段顺序由同一模板规则控制，不注入固定反馈说明。
- 申请时冻结员工实际已开通正式结果，不改历史终评/开通规则；keep继续用冻结值，change仅覆盖允许调整字段。选择变化自动保存，草稿/版本/失败保留沿现有机制；关闭后选择及结果均只读，无继续编辑入口。
- 用户明确选择“提交即关闭”和整合澄清“处理后全部锁定”：首个处理人成功提交后全部协作任务完成，员工edit/withdraw/resubmit也禁止；F39截止后可撤回仅限处理未关闭。前端消费服务端can_edit/can_withdraw/can_submit，不建立另一套状态规则。
- 提交成功返回 `/performance/review?project_id=...&node=...&cycle_id=...` 的复议人员表格页，清除详情任务/员工/抽屉/view参数并沿原缓存失效刷新列表；不再按return_view=page留在任务只读详情。保持/变更均相同，提交失败保留输入不跳转；校准和其他节点返回行为不变。
- 复用错误态：版本冲突409保留输入；RECONSIDERATION_CLOSED停止写入并提示刷新；来源不可用/冲突409明确拒绝，不猜历史基底；加载错误不显示提交栏。
- 实现PNG：`../../ui-blueprints/PM-T004-T02-F40-implemented-keep.png`、`PM-T004-T02-F40-implemented-change.png`、`PM-T004-T02-F40-implemented-mobile.png`；1440×900/390×844真实Vite路由+受控API已检查理由在白卡、按钮可用、keep/change联动、提交刷新只读，无横向溢出、pageerror=0。非真实数据库/生产证据；迁移和持久化验收仍阻塞，详见F40任务。

## CR-013 已使用模板的分字段编辑（2026-11-06）

以 [CR-013](../../changes/CR-013-edit-policy-alignment.md) 覆盖本文件相冲突的旧整块锁定口径。真实周期引用使流程结构、节点增删排序、执行人及数据写入配置保持禁用；显示设置、工作总结/评分评级/自定义文本/自定义标签的内容名称、填写题名称和提示仍可修改。内容名称不等同流程节点名称，显示设置不放开 mode、required、allowModify、题型、选项、绑定及排序。前后端使用相同叶子白名单，合法文案/显示更新局部同步使用者展示，历史答案不改；失败保留输入。沿用原页面、共享内容库及环节级设置组件，不新增页面信息架构；CR-013-T05 单独记录实现态 PNG、API/落库/重开证据。


## 模板配置完成状态（PM-T004-T03-F01，2026-10-29 用户确认）

- 绩效模板创建接口保存基本信息时写入 `DRAFT`，列表显示“待完成配置”，启用按钮使用共享按钮的 `disabled` 状态；操作处理函数同步拒绝启用。
- 中途返回、保存基本信息或保存流程/内容草稿均不标记完成。向导最终预览步骤点击“保存”时，通过既有 metadata PATCH 提交 `configuration_completed=true`，后端在同一事务内将 `DRAFT` 转为 `inactive` 并记录前后状态审计；失败时留在当前页，允许重试。
- `inactive` 显示“待启用”，前置圆点为 `6×6px`、`border-radius:50%`、`#1456F0`，复用现有 `--performance-line-tabs-ink` 色值。`active` 继续显示“已启用”与原绿色圆点。
- 待启用可启用；已启用可停用，停用后回到待启用。重新保存已启用模板不自动停用。草稿不得通过 status PATCH 绕过配置完成步骤，返回 409 `PERFORMANCE_TEMPLATE_CONFIGURATION_INCOMPLETE`。
- 迁移仅扩大状态约束；保留原 `active/inactive` 数据、数据库默认值与指标模板创建行为。旧数据没有完整向导完成标记，不能据已有 inactive 值追溯判断是否中途退出；不自动重分类。
- 范围为原列表与向导的小修复，沿用原信息架构及用户本次 SnapSpec，不创建整页蓝图。未部署生产；真实数据库与浏览器验收分别记录在任务证据中。

## Result reconsideration shared executor configuration (PM-T004-T02-F34)

- `result_reconsideration` uses the shared multi-role executor configuration component; existing executor nodes retain their current component props and legacy fields.
- The default configuration contains only `HRBP`. At least one role must remain selected.
- Roles are `REAL_LINE_MANAGER`, `HRBP`, `DEPARTMENT_HEAD`, and `SPECIFIED_PERSON`. Real-line levels are `DIRECT_MANAGER` and `LEVEL_1_MANAGER`; department levels are `CURRENT_DEPARTMENT`, `PARENT_DEPARTMENT`, and `LEVEL_1_DEPARTMENT`.
- Specified people are persisted by `employee_no` and rendered by `display_name`. The search/source API is reserved for the roster integration task and is not implemented here.
- The template stores rules only. Ordinary manager, HRBP, and department resolution is performed later from the cycle roster/snapshot; this task does not generate runtime tasks or alter cycle snapshots.
- Implemented-state evidence: `../../ui-blueprints/PM-T004-T02-F34-implemented-result-reconsideration-executors.png`.

## Result reconsideration dispatch fallback (PM-T004-T02-F38)

- 模板流程画布、模板内容设置左侧阶段列表、模板预览左侧阶段列表对 `result_reconsideration` 统一显示业务执行人“复议处理人”；三处均消费绩效执行人领域的同一展示函数。其他环节也统一按稳定 `executor_role_code` 和 `executor_types` 展示，实线上级展开为已配置层级，不能各页面直接拼接 `executor_label`。
- 周期与项目 > 流程设置 > 结果复议处理的兜底人员使用 `PerformancePersonSelect`，支持多选、清空、回显和禁用；新写入保存为 `handler_employee_nos: string[]`，旧单值 `handler` 仅读取兼容。
- 复议提交时先解析模板多角色执行人；只要解析出一人即使用模板结果。只有模板处理人集合为空时，才从项目设置读取兜底人员，并按项目启动人员快照过滤和去重；两者都为空返回 `RECONSIDERATION_FALLBACK_NOT_CONFIGURED`。
- 不新增页面、菜单、迁移或平行任务链；任务、通知、审计和重试沿用既有复议派发链路。


## 已确认范围

- 路由：`/performance/settings/templates/create?step=workflow`；编辑已有模板时携带 `template_id`。
- 默认角色：绩效管理员；仍需服务端权限校验。
- 节点名称和顺序以附件为准：项目启动、评估型环节、绩效结果查看环节、项目结束；可新增工作总结环节、360°邀请环节、360°确认环节、校准环节、结果沟通环节。绩效结果查看环节是流程内置节点，不出现在加号弹层可新增列表。
- 点击节点显示右侧配置；点击加号打开节点类型选择；新增节点后自动选中；可删除业务节点，系统起止节点不可删除。
- 新增节点类型“结果复议处理”使用 `result_reconsideration`。它只出现在“绩效结果查看环节”后的加号弹层中，且该弹层只显示这一项；添加后相关连接器保留连线但不显示加号，删除后恢复。其他加号不得展示或插入该节点。
- “可添加环节”弹层固定宽度 `313px`，高度由当前可选项数量自然撑开；动态隐藏已添加节点后不得保留原多选项高度。“结果复议处理”的单项专属弹层遵循同一规则，最后一个 StageCard 不保留 `8px` 底间距。
- 弹层通过定位层跟随当前加号：主体左边缘固定在加号右边缘 `10px` 处。左侧使用目标原始 `8×16px` SVG 箭头，箭头只有两个离散位置：中心距弹层顶部 `16px`，或中心距弹层底部 `16px`；下方空间可容纳弹层时使用顶部箭头，下方不足时切换为底部箭头，禁止在二者之间连续移动。箭头中心始终指向加号中心，弹层在空间不足时通过限制高度和内部滚动避让流程画布可视边界；动态高度、画布/窗口滚动和窗口尺寸变化后必须重新计算，禁止固定 `top/left`。
- 上一步和下一步必须存在；下一步保存成功后进入内容设置，上一步保存草稿后返回基本信息。
- 保存走真实接口，不带版本号；接口失败保留输入并允许重试。
- 已被周期使用时，锁定流程和数据写入相关字段，仅开放参考/提示内容；周期数量由接口返回。
- Header 是模板创建/编辑向导的共享组件；流程设置页仅传入当前步骤状态。Header 高度为 `56px`，左侧区域为 `x=16,width=209px`；步骤导航独立水平居中（目标范围 `x=459~821px`）；右侧按钮组固定右对齐，距右侧 `20px`，上一步与下一步均为 `80×32px`，两按钮间距 `12px`（目标位置分别为 `x=1088` 与 `x=1180`）。下一步使用填充色 `#245BDB`，上一步使用 `#EFF0F1` 填充与 `#D0D3D6` 边框；步骤文案根据当前步骤分别使用当前、已完成、未到达三种颜色状态。窄屏时保持 Head 不横向溢出，内容区独立纵向滚动。
- 右侧选中节点面板顶部使用公共标准标题组件：内容宽度约 `319px`、高度 `48px`、`padding:12px 20px`、系统字体 `16px/600/24px`、文字颜色 `rgba(0,0,0,.65)`，底部边框 `0.666667px solid rgba(31,35,41,.15)`。标题显示节点类型的标准名称（例如 `评估型环节`），不读取用户在“环节名称”输入框中修改后的自定义名称；编辑框仍保留用户自定义名称。
- 右侧面板外层宽度保持 `320px`；面板滚动条不得挤占内部内容宽度，内部内容区域应保持约 `319.3333px`，同时保留滚动能力。
- 右侧标准标题栏与表单滚动区域同级：面板外层使用 `overflow:hidden`，标题栏保持静态 `48px` 高度；仅表单区域使用 `overflow:auto`，右侧表单向下滚动时标题栏不移动。

## 已确认提示条参数

已有周期时使用 `Div.flex` SnapSpec：`1200×40px`、`padding:0 16px`、背景 `#E1EAFF`、正文 `#1F2329`、链接 `#1890FF`、系统字体 14/22、信息/关闭 SVG 均为 `16×16px`。详见蓝图第 6.1 节。

## 像素测量依据

详见 [`ui-blueprints/PM-T004-template-flow-settings.md`](../../ui-blueprints/PM-T004-template-flow-settings.md)。该文件定义 CSS px/device px 坐标、节点矩形、header、画布和右面板边界。

## 未确认项

流程节点 `StageCard` 的 280×38 参数究竟用于画布节点还是加号菜单项、流程 SVG path、连接线/加号几何、加号菜单布局，以及保存接口最终合同仍未确认；在确认前不得猜测或进入正式 UI 编码。

## Component reuse decision (PM-T004-T02-F15)

- The workflow node name and description fields are shared across node types and are implemented by `WorkflowNodeBasicFields.vue` within the performance domain.
- The compact 28x16 boolean control is implemented by `PerformanceSwitch.vue` and reused by the template basic-information calculation setting and the workflow final-result setting.
- Node-specific executor, evaluation-type, and final-result rules remain in the workflow configuration view; no new API field or persistence enum is introduced by this refactor.
- Fixed evaluation defaults are executor-specific: `被评估人` and `实线上级` normalize to `SINGLE`, while `360°评估人` normalizes to `MULTI`; all three disable both evaluation choices. `被评估人` and `360°评估人` additionally force `include_final_result` off, disable its switch, and expose the captured restriction popover. `实线上级` keeps that switch editable; when enabled, the 263px helper text reads `设置了最终绩效结果的环节必须在评估内容中添加评估型问题`. Switching to an executor without a confirmed fixed rule restores the current single/off editable defaults.
- `虚线上级` keeps evaluation type editable but forces `include_final_result` off and disables that switch. Hovering or focusing its switch wrapper reuses the same measured restriction popover with `执行人为虚线上级时无法开启此功能。`.

## Executor selector restoration (PM-T004-T02-F16)

- The executor field uses a custom combobox matching the captured `ud__select__selector` structure rather than a native `<select>`.
- Normal state is `263.333px x 32px` with `padding: 1px 11px`, `border-radius: 6px`, and `#D0D3D6` border; open/focus state uses the captured blue border.
- The selected item and search layer are both `220px x 28px`; the arrow area is `12px x 28px` with `8px` left margin and the captured `DownBoldOutlined` path.

## Real-line manager checkbox restoration (PM-T004-T02-F26)

- The `实线上级` executor displays four manager-level options in a `263.333px x 136px` panel placed `8px` below the executor selector. The panel uses `12px` padding, an `#F8F9FA` background, and a `6px` radius.
- Each option row is `22px` high with an `8px` row gap. The custom checkbox is `16px x 16px`, vertically centered in the row, with an `8px` control-to-label gap.
- Unchecked controls use a white background, a `0.666667px solid #8F959E` border, and a `4px` radius. Checked controls use `#0442D2`, a transparent border, and the captured centered `12px x 12px` white check SVG.
- Existing `executor_types` array binding and locked-field behavior remain unchanged; this task introduces no DTO, persistence, permission, or executor-rule change.

## 360° invitation executor configuration (PM-T004-T02-F27)

- The section is rendered only when the selected evaluation node executor is `360°评估人`. Its shared compact switch defaults off. Turning it on reveals `全部执行人` and `部分执行人`, defaulting to `全部执行人`.
- `部分执行人` candidates are the deduplicated first-level `executor_label` values of other evaluation nodes. The current node is always excluded; another 360° node remains eligible. Deleting a source node or changing its executor automatically removes stale selections.
- Invitation state belongs to the current node. Turning the switch off or temporarily changing that node to another executor preserves its values and restores them when returning to `360°评估人`; newly created nodes always use the fresh off/`ALL`/empty defaults.
- Empty-partial validation is evaluated across all 360° nodes. A single invalid node blocks next; when every 360° node is invalid, only the first reports `请选择允许邀请的执行人角色`. If any 360° node is off, uses all executors, or has a selected partial role, another partial node may remain empty.
- The inline validation text uses `#F54A45`, system font `14px/400/22.001px`, aligns with the role selector, and begins `1.333px` below it. The selector keeps its normal `#D0D3D6` border. The error-state panel is `263.333×156px`.
- Persistence uses `allow_invite_other_executors`, `invite_executor_scope`, and `invite_executor_types` in `GET/PATCH /performance/templates/{template_id}/workflow`. The backend canonicalizes candidates and validation and writes an immutable workflow audit event in the same transaction.
- Implemented-state evidence: [`PM-T004-T02-F27-implemented-360-invite-executors.png`](../../ui-blueprints/PM-T004-T02-F27-implemented-360-invite-executors.png). The screenshot was captured from the rebuilt local production container at the workflow route with the 360° executor, enabled switch, and partial scope visible.

## Empty partial-invitation candidate behavior (PM-T004-T02-F28)

- When `部分执行人` has no candidate roles, the selector remains enabled and may receive focus. It is not replaced by a disabled field and no empty-state copy is introduced.
- Clicking the empty selector may retain its internal open state, but must not mount a listbox, dropdown shell, option row, or “暂无数据” popover. Since no popup exists, `aria-expanded` is omitted and the control retains the normal `#D0D3D6` border.
- When candidates later become available, the existing dropdown, blue open border, positioning, role selection, and removable-tag behavior continue unchanged.
- This rule is presentation-only. Candidate derivation, cross-node validation, persisted invitation fields, and API behavior remain those defined by PM-T004-T02-F27.
- Implemented-state evidence: [`PM-T004-T02-F28-implemented-empty-candidate-no-popup.png`](../../ui-blueprints/PM-T004-T02-F28-implemented-empty-candidate-no-popup.png). The production-container capture shows the empty selector after click with no dropdown or empty-state overlay.

## Result-communication executor reuse (PM-T004-T02-F29)

- Result-communication nodes reuse `PerformanceExecutorSelect` and the real-line manager checkbox panel already used by evaluation nodes. No second executor selector or checkbox implementation is introduced.
- Their primary executor list is intentionally limited to `实线上级` and `虚线上级`. A new result-communication node defaults to `实线上级` with `直属上级` selected.
- The shared dropdown width continues to follow the `263.333px` selector. Its height is content-driven rather than fixed: short lists end after the rendered options, while longer lists are capped at `165.333px` and become scrollable.
- Selecting `实线上级` exposes the same four manager levels and preserves that node's checked levels while temporarily switching to `虚线上级`; selecting `虚线上级` hides the level panel.
- Evaluation-only controls remain absent: result-communication nodes do not render evaluation type, 360° invitation configuration, or the final-result switch.
- Legacy result-communication values outside the supported two-option set are normalized to the real-line default during workflow hydration and serialization. The existing workflow payload fields are reused, with no DTO, migration, permission, or API-path change.
- Implemented-state evidence: [`PM-T004-T02-F29-implemented-result-communication-executor.png`](../../ui-blueprints/PM-T004-T02-F29-implemented-result-communication-executor.png). The rebuilt production-container capture shows the result-communication panel and the open executor dropdown containing exactly the two allowed options.

## Work-summary fixed executor reuse (PM-T004-T02-F30)

- Work-summary nodes display a required `环节执行人` field with a non-editable neutral tag whose canonical executor is `{ type: 'SUBJECT', label: '被评估人' }`; no combobox or dropdown is rendered.
- Executor codes and labels live in `performanceExecutorOptions.ts`. The evaluation-node selector and work-summary fixed field consume the same subject definition so future backend mapping does not depend on duplicated display strings.
- Presentation is split into reusable layers: `PerformanceExecutorTag.vue` renders an executor token and exposes its stable type through `data-executor-type`; `WorkflowFixedExecutorField.vue` composes the label, required mark, and tag and accepts alternate labels/required states for later fixed-executor nodes.
- New work-summary nodes and loaded/saved legacy work-summary nodes normalize to `executor_label='被评估人'` and `executor_types=['SUBJECT']` using existing workflow fields. No DTO or endpoint is added.
- Measured runtime geometry is `271×54px` for the field, `70×22px` for the title, and `68×24px` for the tag. The tag uses `rgba(31,35,41,.1)`, a `4px` radius, `6px` horizontal padding, and system `14px/22px` typography.
- Implemented-state evidence: [`PM-T004-T02-F30-implemented-work-summary-executor.png`](../../ui-blueprints/PM-T004-T02-F30-implemented-work-summary-executor.png).

## 360-invitation fixed executor and previous-node setting (PM-T004-T02-F31)

- `reviewer_360_invite` consumes the same canonical `{ type: 'SUBJECT', label: '被评估人' }`, `WorkflowFixedExecutorField.vue`, and `PerformanceExecutorTag.vue` used by work-summary nodes. No invitation-specific executor tag or label mapping is allowed.
- When the invitation node has an immediately preceding business node, render “设置执行人需完成上一环节任务” with a default-off shared switch. When it is the first business node, the complete setting row is absent and serialization normalizes the value to `false`.
- `PerformanceSwitchSettingRow.vue` owns the semibold label, optional information anchor, and shared `PerformanceSwitch.vue`. `PerformanceInfoPopover.vue` owns the reusable InfoOutlined icon, hover/focus delay, collision-aware fixed positioning, Teleport, border/shadow, and arrow. The existing “允许邀请其他评估环节执行人” row must migrate to the same components instead of retaining page-local tooltip code.
- The row is `263.333×22px`; the label is `196×22px` at system `14px/600/22.001px`; the `16px` info icon follows after `4px`; the `28×16px` switch follows after `8px`. The new tooltip text is `上一环节的执行人完成环节任务后，当前环节的执行人才可以完成此任务`.
- Tooltip runtime measurements: about `124ms` open delay, `420×69.333px`, preferred top placement, about `10px` anchor gap, `16px` viewport collision margin, and the captured `16×8px` bottom arrow aligned to the information-icon center.
- Persistence adds `require_previous_node_completion: boolean` to the existing workflow GET/PATCH JSONB contract. It defaults to `false`; only a non-first `reviewer_360_invite` node may retain `true`. No database migration or endpoint is introduced.
- This task does not claim runtime enforcement. Cycle workflow snapshots, task generation/status, and task-entry blocking remain a separate later task.
- Implemented-state evidence: [`PM-T004-T02-F31-implemented-360-invite-prerequisite.png`](../../ui-blueprints/PM-T004-T02-F31-implemented-360-invite-prerequisite.png). Because the local production preview redirects unauthenticated access to login, this artifact is an isolated visual render of the implemented component state; executable component tests provide the DOM, interaction, and persistence evidence.

## 360-confirmation shared executor field (PM-T004-T02-F32)

- `reviewer_360_confirm` uses the same `WorkflowExecutorField.vue` as result-communication and evaluation nodes. The shared component owns the required label, `PerformanceExecutorSelect`, and the real-line manager checkbox panel; node-specific views only configure its option sets and locked state.
- Its primary executor options are exactly `实线上级` and `虚线上级`, matching result communication. New and unsupported loaded values normalize to `实线上级` with `直属上级` selected.
- When `实线上级` is selected, 360-confirmation exposes exactly `直属上级`, `隔 1 级上级`, and `隔 2 级上级`. It never renders or persists `隔 3 级上级及以上`; duplicate and unsupported level codes are removed by frontend hydration/serialization and backend normalization.
- Selecting `虚线上级` hides the manager-level panel while retaining valid node-scoped level values for a later switch back. Evaluation-only controls remain absent.
- Persistence reuses `executor_label` and `executor_types` in the existing workflow GET/PATCH JSONB contract. No DTO field, migration, permission, API route, runtime task behavior, or external-system integration is added.
- Acceptance evidence: focused Vitest covers shared-component rendering and both node integrations; backend pytest covers canonical save/read values; `vue-tsc --noEmit` and the production build verify compilation. Independent implemented-state PNG: [`PM-T004-T02-F32-implemented-360-confirmation-executor.png`](../../ui-blueprints/PM-T004-T02-F32-implemented-360-confirmation-executor.png). The authenticated route remains login-guarded, so the PNG is an isolated render of the implemented component state and executable tests remain the interaction/persistence authority.

## Calibration fixed executor placeholder (PM-T004-T02-F33)

- `calibration` reuses `WorkflowFixedExecutorField.vue`, the same shared fixed-executor composition used by work-summary and 360-invitation nodes. It renders a required `环节执行人` field with the neutral tag `在项目配置时指定`; no selector or manager-level panel is shown.
- The template API reserves the stable executor pair `{ type: 'PROJECT_CONFIGURED', label: '在项目配置时指定' }` in the existing `executor_types` / `executor_label` fields. New nodes, legacy loaded values, and saved payloads normalize to this pair.
- This is a template-level placeholder only. Actual calibrator selection belongs to the later project-configuration API and runtime calibration task flow; this task does not implement that selection or task assignment.
- Acceptance evidence: focused Vitest covers new and hydrated calibration nodes; backend pytest covers canonical API normalization; `vue-tsc --noEmit`, production build, Docker replacement, and isolated implemented-state PNG verify the contract.

## Calibration reason setting (PM-T004-T02-F35)

- Only `calibration` nodes render this section. It follows the fixed executor field and reuses `PerformanceSwitchSettingRow.vue` / `PerformanceSwitch.vue` for the semibold “填写调整原因” label and compact switch.
- New calibration nodes default the switch on with shared active color `#1456F0`. The `271px`-wide helper text “在校准时调整评分或评级结果，需填写原因” uses system `14px/400/20px`, `#646A73`, and a `4px` top gap.
- When enabled, the section renders the shared `PerformanceCheckbox.vue` with an `8px` top gap. Its checkbox-only `label` is the first child and the independent “必填” text span is the immediately following sibling, fixed `8px` to the right; the control is `16×16px` with a `4px` radius and `#8F959E` unchecked border. `WorkflowExecutorField.vue` consumes the same checkbox component for manager-level options.
- Turning the reason switch off hides the checkbox and clears `calibration_reason_required`; turning it back on restores the canonical unchecked state. Locked workflow fields disable both controls through the existing lock rule.
- The existing workflow GET/PATCH JSONB contract adds `calibration_reason_enabled` and `calibration_reason_required`. Only calibration nodes may retain these flags; disabled and non-calibration nodes normalize required to `false`. No database migration, endpoint, permission, UCP, external-system, or runtime-calibration behavior is introduced.

## 员工结果复议生命周期（PM-T004-T02-F39）

- 状态：业务规则来自用户本轮描述及 2026-11-10 明确答复“截止后仍然可以撤回”；V1 展示后用户要求“完成修复”，沿此版本实施；尚未完成验收，不标记完成。
- 角色与入口：员工本人；绩效评估 → 我的绩效 → 查看绩效结果；沿用 `/performance/review` 结果子菜单，不增加菜单或路由。
- 蓝图 V1：[PM-T004-T02-F39-employee-reconsideration-v1.html](../../ui-blueprints/PM-T004-T02-F39-employee-reconsideration-v1.html)；独立蓝图截图：[PM-T004-T02-F39-blueprint-v1.png](../../ui-blueprints/PM-T004-T02-F39-blueprint-v1.png)。截图仅为设计证据，不是实现验收。
- 未发起且处于截止窗口内时，右上角显示 32×32 更多按钮；hover / 键盘聚焦打开约 243×58 菜单，显示“发起复议”和北京时间截止时间。提交成功后更多按钮立即隐藏；撤回后仅在截止前恢复入口，截止后不恢复。菜单 hover 复用全局 token。
- 点击发起或编辑打开 840px 自适应弹窗，复用 PerformanceDialogShell、PerformancePromptNotice、PerformanceRichTextEditor（task-entry）；提示条取 `appeal_prompt_content`，富文本占位取 `appeal_reason_instruction`，编辑回填原理由。确定/取消和关闭遵循已有弹窗组件；空理由不可提交，保存失败保留输入并展示错误。
- 发起成功在结果内容最上方展示浅蓝“复议中”框，带编辑、撤回；编辑按钮使用采集的 12×12 `EditOutlined` SVG，撤回按钮使用采集的 12×12 `RedoOutlined` SVG，颜色继承 `#245BDB` 对应全局 active token，图标与文字间距 4px。其他结果与参考区域排序、内容来源及历史结果版本保持不变。截止前可编辑；截止后编辑仍显示但 disabled。不得自行增加处理人已打开、保存草稿或提交后不可编辑/撤回的限制。
- 撤回使用 420px PerformanceConfirmDialog，警告图标，标题“是否确定撤回？”，取消/确定。取消不改变页面或数据；成功隐藏复议框；失败保留原框并可重试。截止前撤回后可再次发起，截止后撤回后不可再次发起。撤回资格不复用首次提交时间窗口。
- 编辑沿用本轮待办，不重复派发；撤回使本轮处理任务失效并停止尚未投递通知，保留历史和审计；再次发起产生新一轮有效任务，旧任务不可重新处理。已发出的外部消息不承诺物理撤回；通知失败仍沿既有重试及全局投递控制。文案不得将通知入队伪称为已送达。
- 加载中不显示可操作入口；复议状态读取失败展示重试，不能静默当作未发起。保存中防重复操作；跨过截止时间的发起/编辑由后端拒绝并刷新权限，撤回仍可用；并发旧版本冲突保留用户输入并提示刷新。无结果、无身份或非本人不得读取/操作，沿用绩效内部鉴权，不接 Portal 菜单 CRUD 权限。
- 实现验证（2026-11-10）：复用真实 Review/共享组件和受控示例数据，鼠标更多菜单→发起→富文本输入→提交显示复议中→模拟截止后→打开撤回确认均通过，无page-errors；菜单鼠标移动关闭过早问题已修复。截图 [填写弹窗](../../ui-blueprints/PM-T004-T02-F39-implemented-reconsideration.png)、[截止后撤回确认](../../ui-blueprints/PM-T004-T02-F39-implemented-expired-withdraw.png)。前端85 tests、build通过；后端50复议专项通过。此证据不连接真实DB/API/通知，不证明部署；数据库upgrade/downgrade与持久化闭环仍blocked，详见atomic-tasks F39。
- 局部修正（2026-11-10 用户最新要求）：提交后隐藏更多入口，撤回后截止前恢复；以采集 SVG 替换字符图标，不变更页面信息架构/API/迁移。聚焦 `PerformanceResultReconsideration.spec.ts` + `Review.spec.ts` 共87 tests通过（11+76，仍有既有360 jsdom XHR stderr）；`git diff --check` 通过。原V1“已发起仍显示菜单”行为被本条最新规则替代，原截图仅保留为历史证据。
- 复议处理结果覆盖、最终反馈和处理页重构不属于本次范围；正式开发共享 DTO、版本、任务关联和迁移事务契约见本功能 atomic-tasks F39，按项目锁→申请/任务锁顺序执行。F38 中一次性/不可编辑条款被本次用户明确规则替代，而非扩大 F36 的后台提示配置范围。

- 结果查看未开通补充（2026-11-10）：结果查看节点不显示待完成/未开始/已逾期状态标签，其他节点不变。收到404 RESULT_NOT_FOUND时，复用 `performance-not-started.svg`（120×121）及原流程节点review-panel居中布局，文案“暂未开通结果”，不出现复议入口或去完成按钮；网络/服务异常独立错误+重试，成功无内容不当作未开通。详情及93项聚焦测试见CR-010-F13后续记录。此为小范围原位调整，无新蓝图/API/迁移。

## Result-reconsideration appeal prompt (PM-T004-T02-F36)

- Only `result_reconsideration` nodes render “发起复议提示” after the shared executor field. The helper copy is “此提示内容将在被评估人填写复议理由时展示”; the full-width `263.333×32px` edit button uses the captured `14×14px` edit icon.
- The editor is a `600px` modal titled “发起复议提示”, naturally `352px` high at the captured full viewport and capped to the viewport with a scrollable body. It contains required “提示文案” and “填写说明” fields with a measured `20px` form-item gap.
- Both fields reuse `PerformanceCountedTextarea.vue`: initial `552×49.333px`, `min-height:49.333px`, vertical-only resizing, `overflow:auto`, system `14px/22px`, `6px` radius, normal `#D0D3D6` border and focused `#1456F0` border. Each count suffix stays inside its own textarea at `right:9px; bottom:9px`, uses `#EFF0F1`, and follows vertical resizing.
- New and legacy result-reconsideration nodes default `appeal_prompt_content` to “如果你不认可本次绩效结果，请详细说明复议原因并提供事实依据” with `current/1500`, and `appeal_reason_instruction` to “请输入复议理由” with `current/1000`. Save commits both trimmed drafts; Cancel, mask click, and Close discard both. Empty save restores their defaults.
- The existing workflow GET/PATCH JSONB adds `appeal_prompt_content` and `appeal_reason_instruction`; no migration or endpoint is added. Both remain editable when a template is already used, consistent with `editable_scope.reference_and_prompt_content=true`.
- Blueprint: [`PM-T004-T02-F36-appeal-prompt.html`](../../ui-blueprints/PM-T004-T02-F36-appeal-prompt.html). Implemented-state evidence: [`PM-T004-T02-F36-implemented-appeal-prompt.png`](../../ui-blueprints/PM-T004-T02-F36-implemented-appeal-prompt.png).
- Follow-up measured V2 blueprint/evidence: [`PM-T004-T02-F36-appeal-prompt-v2.html`](../../ui-blueprints/PM-T004-T02-F36-appeal-prompt-v2.html) and [`PM-T004-T02-F36-implemented-appeal-prompt-v2.png`](../../ui-blueprints/PM-T004-T02-F36-implemented-appeal-prompt-v2.png).
- Follow-up preview correction: the setting uses a `20px` top gap from the executor field, a title/helper visual gap of `0px` through the measured `8px` row gap plus `-8px` helper margin, and a right-aligned `36×22px` “预览” button (`top:-2px`, `right:0`, `#3370FF`). Hover opens a Teleport-to-body preview after `118ms`; pointer leave hides it immediately. The preview now matches the captured composition: an inner `600×333.601px` modal wrapped by `zoom:70%` (outer result about `420×234px`), with an `absolute; inset:0; z-index:10` non-interactive overlay over the modal. The modal uses measured header/body/footer sections, a `552×39.9702px` blue information notice (`#F0F4FF`, `16px` info icon, `9px 0 9px 16px` padding), followed by the measured `552.024×97.9048px` read-only preview textarea (`请输入复议理由`, `4px 11px` padding, `0.952381px #D0D3D6` border, `6px` radius, `resize:vertical`, `overflow:auto`) and 80×32px action buttons. The outer preview remains right-aligned to the button, clamped to `16px` viewport padding, with `8px` radius, `#DEE0E3` border and the captured three-layer shadow. Its notification description derives labels from the shared `executor_config`; configured prompt content is shown in the notice.
- Implemented-state preview evidence: [`PM-T004-T02-F36-implemented-appeal-preview.png`](../../ui-blueprints/PM-T004-T02-F36-implemented-appeal-preview.png).

## Result-view subject confirmation (PM-T004-T02-F37)

- `result_view` reuses the same canonical `{ type: 'SUBJECT', label: '被评估人' }`, `WorkflowFixedExecutorField.vue`, and `PerformanceExecutorTag.vue` as work-summary nodes. The field remains required and non-editable.
- Directly below the executor field, render `PerformanceSwitchSettingRow.vue` with label `需要被评估人确认绩效结果`; its shared `PerformanceSwitch.vue` defaults off and uses the captured `8px` label-to-switch gap.
- The existing workflow field `subject_confirm_required: boolean` is the sole persistence contract. It defaults to `false`, may retain `true` only for `result_view`, and is normalized to `false` for every other node type.
- Existing GET/PATCH workflow JSONB is reused. No route, database migration, permission, UCP, external-system, cycle snapshot, or runtime confirmation-task behavior is introduced.

## 360°邀请填写内容操作入口修复（PM-T004-T05-F02，2026-10-21）

- 用户确认 `D:/乐逗/Desktop/360°邀请环节.txt` 中的唯一加号按钮为“添加提示”，复用已有功能即可。
- 仅当 `node_type=reviewer_360_invite` 且当前为 `fill / 配置填写内容` 时，空内容操作栏和已有内容底栏仅显示“添加提示”。复用 `PerformanceTemplateOperateBar.vue` 单 action，保持54px高度与全宽居中操作项，不渲染第二个操作项或分隔线。
- 点击沿用 `handleContentAction('add-prompt')` 打开 `PerformancePromptModal.vue`；复用原有字段、必填校验、确定和取消行为，不打开“选择评估内容”抽屉。
- 参考Tab、360°确认、执行人为360°评估人的 evaluation 及其他节点保持原行为；保留已有内容，不修改内容类型规则、GET/PATCH、JSONB、权限、周期快照或数据库迁移。
- 本次仅修复操作入口。既有 `handlePromptSave` 只关闭弹窗，尚未持久化提示；本次不扩展提示存储契约，不宣称提示保存落库或重开回显。
- 验证：页面定向 Vitest 27/27通过；覆盖空/已有内容的单按钮、提示必填校验、确认事件与关闭、取消、邀请参考入口及其他360节点回归。`npm --prefix hr-portal/frontend run build`（vue-tsc+vite）通过，存在VueUse PURE注释及大chunk告警。扩展三文件回归67/68，共享抽屉另一组未提交改动的源码断言失败，本任务未修改其文件；向导有既有jsdom XHR日志。已隔离Docker构建并仅替换本地frontend容器；本次使用采集实测公共内容宽度 `792px`、Tab外层 `800px`、标题hover `2px solid #3370FF`、内容块hover `1px dashed #3370FF`及公共选中 `inset 0 0 0 2px #3370FF`。运行镜像 `sha256:35b6176249016bbfea73cfa4a9dca2817f3f404b0c66aed1841d78d0acd30b38`，running/restarts=0，网络 `hr-portal_default`，页面HTTP200；运行CSS已核验公共宽度与邀请选中态样式。后端、数据库、Gotenberg容器未替换。未执行浏览器截图或真实保存重开验收，非生产部署。
- 采集的邀请预览主体固定为 `792×408px`：白底、圆角4px、内边距上24px/左右24px；内容区不可操作（`pointer-events:none`），外层悬浮显示 `1px dashed #3370FF` 边框。预览依次展示标题“通过「搜索」添加 360° 评估人”、说明“已邀请 0 人，除系统默认邀请外，仍需邀请至少 5 人。上级和 HRBP 也可以给员工邀请 360° 评估人。”、32px搜索占位框“搜索成员”、列表标题“已邀请列表：当前共 0 人”、默认选中的“按关系”/“按邀请人”分组，以及四行空表格“相同上级同事/不同上级同事/虚线上级/直属下级”。表格左列约109px、每行52px、右侧为空。这里是模板预览，不接搜索、邀请人员、列表加载或邀请规则接口。
- 预览标题栏为58px高、下方12px间距；底部操作区使用 `sticky; bottom:8px`，顶部1px分隔线，内层操作栏54px高，仅保留“添加提示”。空/已有内容状态均复用现有提示弹窗入口；采集示例中的0人和至少5人仅为展示文案，不转化为后端约束。
- 验证：内容设置页面定向 Vitest 28/28通过；覆盖预览文案、四行表格、不可交互、单提示按钮、打开提示弹窗、Tab/其他节点回归。前端类型检查和生产构建通过；构建存在既有VueUse PURE注释及大chunk告警。
- UI合规：Spec 012 N0001/N0002/N0004/N0005；复用既有按钮和提示弹窗，不新建组件体系或信息架构；N1102-N1104在本记录及交付说明中记录。没有新增接口错误态或权限行为。

## 内容 item 选择事件与360°确认复用（PM-T004-T05-F05，2026-10-21）

- 360°邀请预览点击选择只作用于主体 item 区；标题不响应选择，不能与主体同时显示实线选中。主体直接复用 `PerformanceContentSelectionFrame.vue` 的 root 选中态；取消页面独立维护的标题选中样式。
- 配置内容 item 的点击由共享 `PerformanceContentRenderer.vue` 截断事件冒泡，不得让外层卡片标题/root同时变为选中；360°确认环节的已配置内容继续复用 `PerformanceConfiguredContentBlock.vue → PerformanceAssessmentConfiguredPreview.vue → PerformanceContentRenderer.vue`，无需复制内容编辑器或另造确认专属行为。
- 验证：前端定向 Vitest 50/50通过，前端类型检查与生产构建通过。未执行登录态实际页面截图或真实API保存重开；本次不替换容器。

## 工作总结 item 设置分组修复（PM-T004-T05-F03，2026-10-21）

- 用户确认：工作总结环节 → 配置填写内容 → 选择工作总结 item，右侧“内容设置”面板不显示“显示设置”分组，最顶部直接显示“填写设置”（在此环节填写/在此环节隐藏）；仅填写模式显示后续“必填项设置”。
- F03 原实现将非 rating 的自定义 item 一并按此规则处理；用户后续在 F04 明确纠正：自定义文本型 item 需要顶部“显示设置/隐藏名称”，不应与工作总结 item 混同。评分评级 item 仍显示“显示设置/隐藏名称”和“必填项设置”。整体 root 的隐藏描述、允许添加多个保持不变。
- 仅移除非 rating 的空 fieldset，不更改设置值、事件或持久化契约。沿用现有蓝图和控件，关联 Spec 012 N0001/N0002/N0004/N0005/N1102-N1104，无禁止项。

## 自定义文本 item 隐藏名称恢复（PM-T004-T05-F04，2026-10-21）

- 工作总结环节 → 配置填写内容 → 自定义文本型 item：顶部显示“显示设置”，下方复用 `PerformanceCheckbox.vue` 展示“隐藏名称”，再展示既有“填写设置”和条件必填设置。
- 勾选时立即隐藏该 item 的题目名称和附属必填星号，取消时恢复；不隐藏整个题目、输入区、内容块名称或其他 item 名称。值归属当前 item，沿用 `items[].settings.hideName`，默认 false，保存与重开需保持一致。
- 工作总结类型 item 仍遵循 F03；评分评级保持原行为。标签型自定义 item 和其他环节不因本次文本题修复改变。沿用 T05 蓝图和公共控件，不新增整页蓝图。
- 实现：当前选中item按item.questionType优先、兼容content.questionType、缺省text分类；仅custom-text增加显示组。名称联动通过renderer条件class隐藏整条label（含星号），输入区、内容块标题和其他item仍保留。hideName复用现有normalize/serialize/API JSONB，不新增字段。
- 验证：block/renderer/layers/checkbox/page五文件Vitest87/87通过，覆盖多题隔离、公共checkbox、文本/tag/工作总结/rating和mock保存重开。真实页面PNG、真实API/数据库保存重开尚未执行；员工填报和只读结果页不在本次范围。UI自检N0001/N0002/N0004/N0005/N1102-N1104，无新设计体系、权限或禁止项。

- 容器验证：2026-10-21在现有Docker多阶段构建内编译并仅替换本地frontend；镜像 `sha256:561d35b19b604a3d7d4b226c9abb51f0b5cc8cbaa7edb9ef8781a3d37d0a30e2`，running/restarts=0，nginx配置有效，端口8080。页面及模板JS/CSS均HTTP200，已从HTTP资源核验custom-text、hideName及隐藏label的CSS；未登录API401。后端/数据库/Gotenberg未替换。没有实际登录态交互截图或真实保存重开证据，不将静态资源验证冒充UI验收。

## 页面标题选择与名称保存（PM-T004-T05-F06，2026-10-21）

- 本次用户确认优先于F02/F05旧记录：配置填写内容标题可以选中，hover为1px虚线、选中为2px实线；标题与内容root、item、邀请预览主体互斥。统一复用PerformanceContentSelectionFrame与tokens.css的hover-outline/hover-outline-offset/selected-shadow，不保留标题独立实线hover层。切换环节或Tab清空选中；hover不切换选中目标。
- 选中标题后，右侧“内容设置”展示必填“页面名称”：label为14px/600/22px、下间距8px，红色必填SVG为8px；输入复用PerformanceTextField的feishu-input，高30px、padding 4px 8px 4px 11px、宽随272px面板内容区。标题支持点击及Enter/Space选择。
- 页面名称独立于流程环节名称和内容块名称。现有workflow GET/PATCH新增可选content_page_name:string|null，缺省/null使用node.name；仅fill页使用该值，reference/adjustment与固定result_view标题“绩效结果”不变。显式名称trim后1–100字符，空白不能保存，定位到出错节点和输入框；保存失败保留输入，父向导不跳转。
- 值保存在既有nodes JSONB，GET重新打开回显；流程设置再次保存需保留。旧客户端省略新字段保留存量值，显式null恢复默认。沿用performance.configuration.manage权限、审计事务和已使用模板409 TEMPLATE_WORKFLOW_LOCKED，不改历史周期快照或新增migration。
- UI合规关联Spec012 N0001/N0002/N0004/N0005/N1102-N1104；沿用T05三栏蓝图，不新增整页蓝图或设计体系。实现态PNG目标../../ui-blueprints/PM-T004-T05-F06-implemented-page-name.png，未取得不作为完成证据。
- 追加确认：选中内容块root或题目item时，右侧“内容设置”标题下同一根公共分隔线保持可见，不被固定定位的设置表单遮住；标题/root/item切换不重复生成分隔线，不改变互斥选中、表单或保存行为。
- 最终验证：前端五文件106/106、后端页面名称专项20/20和完整workflow129/129通过；前端build含类型检查通过。先前测试源码读取和类型断言错误已修复。浏览器实际交互/PNG及真实DB保存重开未执行，F06保留未勾选；未更新容器或部署。

## 环节独立内容与统一能力（PM-T004-T05-F07，2026-10-21）

- 用户明确：题目名称、提示、选项及显示/填写/必填设置均由各环节独立维护，不属于共享定义变更。选择已有内容只复制初始结构；节点content是局部权威，content_library仅种子及旧binding补齐来源，不用局部副本覆盖已有库。
- 不修改已启动周期快照、生效时机或已使用模板锁定逻辑；本次不建立“模板修改不影响已启动周期”的新约束。允许修改后的生效策略留既有逻辑及后续前端控制任务。
- 环节root/item能力和题型字段矩阵集中声明，保持现有启用范围，不凭通用化自动开放其他环节新设置。自定义题按item.questionType优先、块级兼容、缺省text；配置卡片和员工端均正确区分标签/文本。
- 编辑内容保留原settings、未知字段和局部选项；评级资料异步返回仅补缺失定义，不覆盖已保存的label/hint/options/settings。模板GET/PATCH保持原路径和JSONB协议。
- 员工schema新增hide_name/default_all：隐藏名称在编辑/只读字段组件中生效；标签默认全部只初始化无答案的可编辑任务，新添加重复实例使用默认值，显式空答案和历史只读答案不重置。UI组件复用现有checkbox、rating、rich-text，不新建页面或设计体系。
- 最终整合验证：前端七文件Vitest117/117、后端workflow/projects284/284（129+155）、前端vue-tsc+vite build通过；git diff --check通过。后端有既有python_multipart弃用警告，构建有VueUse PURE注释和大chunk提示。测试覆盖同ID环节独立、库种子不覆盖、评级异步刷新、显式空值、标签item优先、编辑保存保留settings、员工编辑/只读隐藏名及默认标签不覆盖空答案。尚未执行登录态浏览器/独立PNG、真实API/数据库保存重开和全仓回归，F07不勾选。遵循Spec012 N0001/N0002/N0004/N0005/N1102-N1104，未引入禁止项；不改锁定/快照/生效时机。

## 自定义文本 root 移除填写设置（PM-T004-T05-F08，2026-10-21）

- 用户最新确认：填写设置需要保留在 item 部分，移除的是自定义文本内容块 root 部分的“填写设置/允许添加多个”。root 仅保留“显示设置/隐藏描述”；item 继续显示“填写设置/在此环节填写、在此环节隐藏”、显示设置和必填项设置。
- root 能力通过集中规则判断：当内容块全部为自定义文本题时关闭 `allowMultiple` 的展示；混合文本/标签、自定义标签、工作总结和评分评级不改变原能力。item 的 `custom-text.mode` 恢复为 true。
- 只移除 root 配置入口，不清除或强制转换既有 `rootSettings.allowMultiple`；item `settings.mode` 与其他设置原样保留。无 API、权限、数据库迁移、周期快照、UCP 或外部系统变更。
- 验证：五文件定向 Vitest 106/106通过（block12/page37/renderer16/layers35/员工模板renderer6），覆盖纯文本 root 无填写组、item 填写/隐藏切换、混合与标签/工作总结/rating回归、修改隐藏描述时保留历史allowMultiple、mock保存重开。`git diff --check`通过；前端build运行中。本次不执行浏览器截图、真实 API/数据库验收或部署。
- UI 合规：已读 Spec 012 UI 规范，关联 N0001/N0002/N0004/N0005/N1102-N1104；沿用 T05 已确认蓝图和公共控件，无信息架构或设计体系变更、无禁止项。

## 自定义标签题 root/item 显示配置（PM-T004-T05-F09，2026-10-21）

- 工作总结环节的自定义标签题 root 仅保留显示设置/隐藏描述，不显示填写设置/允许添加多个。自定义文本及标签混合块也沿用此 root 规则，本确认覆盖 F08 对标签和混合块的旧例外；工作总结和评级不变。
- item 顶部为显示设置，依次显示公共复选框“隐藏名称”“隐藏描述”（间距8px），其后保留填写设置和条件必填项设置。隐藏名称仅移除题目名及星号，隐藏描述仅移除 item.hint 的描述，不影响 root 描述、标签选项、补充提示或答案；两项独立，默认不隐藏，切换item/环节不串值。
- 使用集中 custom-tag 能力与现有 settings.hideName/hideDescription，workflow GET/PATCH和JSONB不变；员工标签schema补充 description/hide_description 并沿用 hide_name，共享字段组件在编辑/只读时应用。只补兼容字段，不改已启动快照/锁定/生效时机、权限、迁移或外部系统。
- 验证：最终前端五文件109/109、后端projects/workflow288/288通过（1个既有python_multipart弃用提示）；初次前端运行73/74，旧测试误把新显示开关作为必填开关，已修正选择器并加入保存/mock重开显隐断言。首次build被新增测试的隐式any阻断，修正后 `npm.cmd --prefix hr-portal/frontend run build`（vue-tsc+vite）exit0，有既有VueUse PURE提示。git diff --check通过；真实浏览器/独立PNG、真实数据库/API保存重开与部署未执行，F09保持未勾选。
- UI合规：Spec012 N0001/N0002/N0004/N0005/N1102-N1104；沿用T05蓝图/公共checkbox/token，无新设计体系或禁止项。

## 评分评级按规则配置可选等级（PM-T004-T05-F10，2026-10-21）

- 工作总结环节→配置填写内容→评分评级 item，显示设置/隐藏名称与必填项设置/必填保持原样；下方新增“按规则配置可选等级”公共 PerformanceSwitch，默认关闭。仅rating能力levelRules=true渲染此入口，root/文本/标签不增加该项，其他环节启用范围不变。
- 开启后显示272px说明，使用全局14px/21px与#646A73对应token：“当满足条件时，当前评估题仅可选如下规则配置的可选项，当不满足所有规则时，当前评估题可选任意选项。”下方8px为272×32px“添加规则”按钮，复用PerformanceButton，使用虚线#D0D3D6边框、#EFF0F1底、6px圆角、蓝色文字及用户提供的原始14×14 GanttsetOutlined SVG。开关在标签右侧8px，组间距24px，颜色/字号/字体/间距/圆角均消费全局tokens.css。
- 独立PerformanceRatingLevelRuleSettings.vue只负责此功能块，通过v-model接现有item settings更新链路；新增可选items[].settings.levelRulesEnabled，默认false，开关/隐藏名称/必填互不覆盖，关闭只收起说明/按钮，不删除历史或未知设置。已有workflow GET/PATCH和JSONB保存/重开沿用，不加migration或后端执行逻辑。
- 本次不开发规则弹窗、规则条件模型、等级过滤执行；“添加规则”点击仅用现有ElMessage.info提示“添加规则弹窗暂未开放”，不写数据或创建dialog，不宣称打开开关即可限制等级。
- UI合规：沿用T05已确认蓝图和本次SnapSpec，属于小范围增补，无新整页蓝图/设计体系；Spec012 N0001/N0002/N0004/N0005/N1102-N1104。真实浏览器/独立PNG与真实API数据库重开尚未执行，不将组件测试冒充真实页面验收。
- 验证：最终前端六文件Vitest114/114、后端workflow/projects290/290通过（131+159）；覆盖公共开关/按钮、显隐/消息/无dialog、false/true保存重开、内容编辑保留settings、原有设置和题型回归。首轮build因测试get().exists()类型错误失败，修正后最终 `npm.cmd --prefix hr-portal/frontend run build`（vue-tsc+vite）exit0，有既有VueUse PURE注释提示。git diff --check通过；后端有既有python_multipart弃用提示。未执行真实浏览器/独立PNG、真实API数据库重开或部署，F10保持未勾选。

- 容器更新：用户授权后完成本地frontend容器内生产构建和替换，运行镜像 `sha256:10b15538af97850b0ccc83d5bdd2b18ccbb9cc42ab869725716bb8f1aae8c957`，running/restarts=0、nginx配置检查成功。页面/JS/CSS HTTP200；容器运行资源核验开关字段、原始图标、中文提示与按钮CSS及全局token，未登录workflow API401。backend/db/gotenberg容器ID与启动时间不变，无迁移；保留回退标签 `hr-portal-frontend:before-rating-level-rules-20261021`。仅本地更新，不代表生产发布或实际登录态UI/数据库验收，F10完整验收仍未勾选。

## 评分评级允许不了解与内容跳过（PM-T004-T05-F11，2026-10-21）

- 工作总结环节的评分评级root保留显示设置、移除填写设置，新增评估设置及公共checkbox“评估时允许选择「不了解」”；说明为“开启后，若评估人选择「不了解」，则会跳过该评估内容中的所有问题。”，使用既有token、14px/22px和4px上间距。item显示/必填/F10开关不变。
- 用户确认按公共组件逻辑实现：content.settings.allowUnknown是唯一配置来源，PerformanceRatingControl统一根据allowUnknown临时生成不了解（id=__unknown__）且去重；配置预览与员工端仅透传原始options与flag，无各自追加选项，不污染真实等级定义和统计选项。
- 模板沿现有workflow GET/PATCH JSONB保存；员工schema仅将rating开关透传allow_unknown，默认false。选择不了解仅跳过当前内容当前实例必填；被跳过的其他输入只读且保留答案，评级控件可切回正常选项并恢复校验。其他内容/重复实例照常校验；服务端禁止未允许的sentinel，返回400 VALIDATION_FAILED，使用原事务与权限，不改快照/结果开放/统计口径。
- 验证：前端6文件101/101、后端projects/workflow294/294通过（既有python_multipart弃用提示），覆盖默认/开关/取消、标签与下拉、保存/mock重开、只读不了解文案、禁止伪造、内容/实例隔离、切回恢复校验及原答案保留。构建：`npm.cmd --prefix hr-portal/frontend run build`（vue-tsc+vite）exit0，有既有VueUse PURE注释提示；未执行实际浏览器/独立PNG、真实API数据库重开或部署，F11未勾选。
- UI合规：Spec012 N0001/N0002/N0004/N0005/N1102-N1104；已读基线/T05蓝图，复用原checkbox/rating组件和全局token，无新整页结构/设计体系/禁止项。

- 容器更新（F11）：用户授权后在Docker内完成frontend生产构建和替换，镜像 `sha256:f126be3ee2c1be7fff952240c16f71dcb1abcda3779947001986ad3e12f3d333`，frontend running/restarts=0，nginx -t成功，页面HTTP200；运行资源包含模板allowUnknown/公共评级与跳过代码，未登录workflow API401。backend/db/gotenberg镜像、ID、启动时间未变，网络保持hr-portal_default；旧镜像回退标签`hr-portal-frontend:before-rating-unknown-20261021`。仅本地容器更新，未部署生产；真实登录态/数据库保存重开/PNG未执行，F11保持未勾选。

## 360°邀请与确认统一任务运行态（F41，2026-11-19）

- 用户确认：邀请首页尚未正式提交时沿其他本人填写节点显示共享未填写空态和“去完成”，系统DEFAULT邀请不使本人任务完成；未开始沿统一未开始图标/标识。
- 确认首页未开始不展示人员表；开始后复用绩效沟通的任务人员表，默认姓名、360°邀请确认状态、截止时间、360°评估率、序列、职级六列，序列/职级服从现有可见性。全员完成后仍保留表格；未完成人员进入公共模板工作区，已完成打开公共侧栏。
- 邀请/确认填写均复用SelfSummaryTask、TemplateRenderer和统一底栏；页面名称、提示及参考内容沿后台模板，运行名单作为受控reviewer_360内容元素显示，配置态固定预览继续非交互。真实名单按关系/邀请人切换，不伪造人员关系。
- 2026-11-20 用户修订：配置预览、向导与运行名单共用 `PerformanceReviewer360InviteBody`，采用左侧分类、右侧人员的两列表格，固定四类关系空行并按真实关系补充其他分类，不再使用独立管理表头。移除搜索右侧“搜索添加”、选人抽屉与批量确认；输入只查询候选，鼠标选择或回车确认当前候选即单人添加，保留任务/名单版本、busy和409重读保护。
- 2026-11-20 参考区操作修复：普通参考页签从后端取得真实目标任务的 `can_fill`、`task_kind/task_id/project_id/employee_no/phase_id`；本人或可写受权人有权且任务可填写时显示“去完成”，否则仅在统一催办鉴权允许时显示“催办”。去完成前等待当前草稿保存，失败留在原工作区；全屏、双屏与侧栏共用入口。只读、转交原人、撤销、未开始、已完成、最终锁及跨范围无权时不开放填写，逾期沿既有补提规则。360参考保留多人聚合/匿名及评估率浮层催办，不以任意评估人任务生成本人入口；确认来源的催办仍限绑定360节点，不因能查看参考扩权。
- 添加名单只创建邀请增量，不完成邀请或确认任务；仅底部正式提交完成当前处理人的任务并记录名单快照。已完成查看快照，再编辑明确读取最新名单，名单变化不自动撤销其他确认；并发名单版本变化时保留界面并提示重新读取，不能自动提交旧名单。
- 顶部提交人/北京时间/截止前编辑复用CompletionNotice，确认提交不显示为结果开通。列表评估率、填写参考及侧栏催办沿已有MemberReminderDialog、预览、六小时去重和反馈，来源绑定当前确认任务；不额外定义发送器。
- 当前周期删除策略尚未落地，服务端逐项返回不可撤销及原因，运行态禁用删除且API拒绝；不因列表或模板选中上级扩张权限。确认不是被邀请人接受/拒绝，也不作为360评价审批门槛。无新页面/信息架构/视觉方案，复用CR-008与CR-010现有交互；独立实现PNG及验证结果见atomic-tasks F41。

## 360°邀请与确认共享填写内容（PM-T004-T05-F12，2026-10-21）

- 用户最新确认：将邀请环节现有填写内容提炼成 `PerformanceReviewer360Content.vue`，在 `reviewer_360_invite` 和 `reviewer_360_confirm` 的fill Tab共用；覆盖F02关于确认环节入口保持原样的旧边界。共享原有标题、搜索/邀请列表非交互预览、54px单“添加提示”操作栏及样式，不复制确认专属实现。
- 组件props接收页面标题、标题/root选中态、操作栏显隐和actions；`select-heading`、`select-root`、`action`事件沿用页面互斥选择和 `handleContentAction('add-prompt')` 打开 `PerformancePromptModal`。存量配置内容继续走原共享渲染链，已有内容时公共底栏仍只有一个“添加提示”。参考Tab及其他节点不变。
- 选择两环节预览root后，右侧显示“暂无可配置内容”；没有选择内容、切换环节/Tab后仍显示“暂未选择内容”。选择标题仍显示原页面名称表单，标题/root/item互斥，不新增可配置字段。
- 复用现有workflow DTO和提示弹窗；不增加提示持久化、人员搜索/邀请、实际360确认任务或API能力，无权限、迁移、UCP和快照变更。
- 验证：页面45、ConfiguredContentBlock15、ContentRenderer17、AssessmentContentLayers36，共113/113通过；前端build（vue-tsc+vite）通过，既有VueUse PURE注释提示；git diff --check通过。组件DOM验证覆盖共享组件接入、空态文案、标题/root/item互斥、空/已有内容单提示入口、切Tab及非360节点回归。未执行真实浏览器截图、真实API数据库验收或容器替换，不宣称生产已更新。
- UI自检：已阅读Spec012交互与实施守则，N0001/N0002/N0004/N0005/N1102-N1104适用检查完成；沿用T05蓝图及公共控件，无新设计体系、信息架构或禁止项。

## 评估型环节填写项三态配置（PM-T004-T05-F15，2026-10-22）

- 本次按用户最后澄清实现评估型环节的执行人上下文能力矩阵：仅当 `node_type=evaluation` 且执行人为 `360°评估人` 或 `直属/直接上级` 时，开放四类已有内容（工作总结、评分评级、自定义文本、自定义标签）的内容设置。两种执行人均支持工作总结 Root 隐藏描述/允许添加多个；工作总结 Item 三态填写/隐藏/查看；评分评级 Item 隐藏名称/必填/按规则配置可选等级；自定义文本 Item 隐藏名称/三态填写/隐藏/查看/必填；自定义标签 Item 隐藏名称/隐藏描述/三态填写/隐藏/查看/必填；四类内容 Root 均支持隐藏描述。仅 360°评估人的评分评级 Root 额外支持“评估时允许选择不了解”，直属/直接上级不开放该项。其他评估执行人上下文不自动开放这组能力。
- 该能力沿用已有内容选择器、`PerformanceWorkSummaryRootSettings`、`PerformanceWorkSummaryItemSettings`、评级规则组件和 workflow JSONB/settings 保存回显，不操作具体模板实例，不新增 API、数据库、权限或周期快照规则。三态查看后续读取边界仍以已确认的员工端读取契约为准。
- 本轮补充：评估型环节自定义文本/标签 Item 的显示设置与填写设置并列独立；填写模式切换为“隐藏”或“查看”时，仅隐藏必填项设置，保留隐藏名称/隐藏描述配置及其值，不因 `mode` 改写显示设置。

## 结果复议处理填写内容展示（PM-T004-T05-F14，2026-10-22）

- 用户采集的 `ReviewContent` 展开态为 800×174，白底圆角 4px；标题区高 56px，左侧“复议理由”为 16px/600/24px，2×14px `#3370FF` 竖线；右侧按钮 24×24px。正文区高 102px，内边距 12px 24px，左侧浅灰说明块 284×54px（内边距 16px），文案“这里展示被评估人发起复议时填写的内容”。仅为模板预览，不读取员工实际申诉记录。
- 在 `result_reconsideration` 的 fill Tab 顶部保留与普通内容模块一致的页面标题区（复用 `PerformanceTemplateSectionCard`）；下方固定复议理由展示区复用 `PerformanceAssessmentPreviewHeader`、`PerformanceExpandButton`、`PerformanceContentSelectionFrame` 和底部 `PerformanceTemplateOperateBar`。收起按钮必须使用 `PerformanceExpandButton` 的既有 `hoverOnly`/regular icon 样式，不为复议区复制底色或 hover CSS。收起仅隐藏固定说明区，不删除已配置内容，选中与页面标题/内容块互斥。配置内容为空或已有内容时只保留一处底部操作栏。底部按钮种类沿用当前 `summaryActions`，第二段采集被截断，不能据此发明复议特定操作或认定像素级验收已完成。
- 页面标题、已有内容及参考 Tab 不变；无 API/持久化/权限/迁移/周期快照/UCP 更改。悬浮与选中沿用公共 1px 蓝色虚线/2px 实线 token，采集中的 `hidden` 边界层不可直接复制为常显遮罩。Spec 012 合规检查关联 N0001/N0002/N0004/N0005、N1102-N1104。

## Result-view content correction (PM-T004-T05-F01, 2026-10-21)

候选保留工作总结、评分评级、自定义三种内容。2026-11-12 用户确认方案 A，取代原“仅终评节点自身 fill 内容”的限制：以唯一 `include_final_result=true` 节点为身份基准，执行人角色及具体级别集合相同的填写环节均可作为结果内容来源，包括结果沟通；配置选项顺序不影响匹配，不按显示名称或运行时实际人员碰巧相同来放宽。无唯一终评时不放开；纯提示、参考及全部 item 隐藏的块不可作为填写来源。来源保留本环节设置；校准/复议继承的终评内容不扩展。

- 其他内容复选框置灰，复用 `PerformanceCheckbox`、`PerformanceInfoPopover` 的 disabled-action 及全局 token。显示提示“仅可选择终评环节执行人「直属上级」填写的内容”；实线上级从现有 manager-level options 动态生成具体级别，多级用顿号连接。受限模式不允许在结果查看节点新建或修改来源内容，普通节点保留原编辑/新建行为。
- 选中 result_view 后显示唯一“配置查看内容”Tab；区域标题为“绩效结果”，不是流程节点自定义名称。按采集还原18/600/26标题、16px/24px内边距、4px圆角、1px分隔、40px空态上下内边距、14/22灰色说明及54px双操作栏；区域悬浮显示蓝色虚线边框，顶部保留原始16px横向拖拽图标。该固定区域当前不新增拖拽排序协议。
- “添加其他参考内容”在同一查看Tab下复用参考内容抽屉，保存到独立 reference slot；不得覆盖 view 内容，也不增加参考Tab。已有内容支持回显与移除。
- API继续使用原 workflow GET/PATCH、content/content_bindings/content_library。支持仅 bindings 的内容回显；后端在修改记录与审计前拒绝非法 view 来源，返回422 `TEMPLATE_WORKFLOW_INVALID`、动态 message 与 result_view node_id。无view配置的旧数据兼容，不更改其他节点slot行为。
- 2026-11-12 修复范围补充员工结果读取：沿冻结项目节点配置按相同身份规则解析来源，只读取同项目、周期、人员快照和被评估人的有效已提交来源任务，保留答案白名单及 allowView 裁剪；不改变最终评分、结果开通、校准/复议业务、项目历史快照或数据库结构。结果页内容来源与最终结果计算来源分离，旧终评来源调用保持兼容；不回写既有快照。

## 结果查看标签题允许查看（PM-T004-T05-F13，2026-10-22）

- 结果查看 `view` slot 的工作总结、评分评级、自定义文本、自定义标签四类 item 均显示公共“允许查看”复选框；缺省兼容为允许。关闭后保留当前 item 的显示配置并叠加不可查看蒙层，重新开启恢复。Root 同样显示“允许查看”，开启后显示“隐藏描述”。
- Item 显示配置按题型复用：工作总结仅允许查看；评分评级允许查看/隐藏名称；自定义文本允许查看/隐藏名称/隐藏描述；自定义标签允许查看/隐藏名称/隐藏描述。非结果查看节点不新增这组 allowView 配置。
- 配置区仍显示已关闭题的灰态和锁图标，允许重新选中恢复，不能把关闭的题从配置 DOM 删除；保存沿用 workflow JSONB/settings，局部显示设置和 allowView 值独立保留。
- 2026-10-25 追加确认：结果查看 item 的 `allowView=false` 不得切换为通用 `mode=hidden` 或重绘内容结构；保持与允许查看时相同的只读内容渲染，仅通过共享 `PerformanceUnavailableOverlay` 叠加不可查看蒙层与隐藏图标。该渲染状态由公共内容 renderer 消费，后续结果查看内容类型可复用，配置项仍沿用现有 `items[].settings.allowView`。
- 员工results接口兼容评级列表，并追加只读contents（task_id/form_schema/answers）；以项目result_view和终评节点快照为准，只有已完成终评、来源合法且allowView不为false的标签题可返回；后端白名单裁剪答案，隐藏名称/描述不以仅前端CSS作为边界。未开通、身份/成员不匹配沿用404 RESULT_NOT_FOUND；不修改结果开通、历史快照或生效策略。
- 结果沟通环节复用直属上级评估的四类内容能力：Root 隐藏描述/工作总结允许添加多个；工作总结、文本、标签 Item 支持填写/隐藏/查看与必填；评分评级 Item 支持隐藏名称、必填和按规则配置可选等级，不开放“不了解”。该规则由 `result_communication` stage rule 驱动，不依赖具体模板实例。
- 员工结果页复用PerformanceTemplateRenderer的readonly模式展示标签和说明，旧接口无contents时仍正常显示评级；空态/失败态沿用现有文案。实际浏览器/数据库重开证据未获得前，F13保持未勾选，不声称部署完成。

- F13验证：前端四文件104/104、后端workflow/projects320/320通过；前端build（vue-tsc+vite）最终exit0、git diff --check通过。覆盖共享checkbox、隐藏双项独立/重选保留/保存mock重开、员工只读结果、拒绝访问、合法来源/任务/题目/答案裁剪及富文本清洗。既有VueUse PURE注释与python_multipart弃用提示未修改；实际浏览器/PNG、真实数据库/API持久化验收未执行，F13保持未勾选，无部署。

## 标签题维护描述与提示带入（PM-T004-T05-F17，2026-10-23）

- 选择标签题时，将目录的名称与题目描述复制到当前 item.label/item.hint，各标签 prompt 继续保存为 options[].placeholder；题目描述不是标签说明，也不是答案。环节已保存的局部内容仍独立，不随目录更新覆写。
- 新建/编辑预览的题目描述位于题目名称下、标签复选框上，14px/400/22px、#646A73、上间距4px，自然换行，不固定44px高度；无描述不渲染空段落。
- 勾选标签后，各标签下方空富文本区显示其独立提示，14px、24px行高；标签行最小高24px，与编辑区间隔4px。宽度跟随原预览区域，不写死491/473/457px；单一顶部工具栏和自然增高逻辑不变。提示不写入试填答案，输入后隐藏占位提示。
- 旧 options 缺少 placeholder 时仅按同名标签补目录提示；已有局部提示和显式空字符串不被目录覆盖。取消勾选/重开及多标签内容隔离沿用现有逻辑。
- 验证：layers40/page49/renderer17/block18共124项通过，包含选择→配置confirm→无目录mock重开，缺失旧提示/局部覆盖/输入后提示消失；前端vue-tsc+vite构建通过（既有VueUse PURE注释提示），diff检查通过。没有登录态浏览器尺寸实测、独立PNG、真实数据库/API重开或部署证据，不声称像素级验收；无API、权限、迁移、员工端或快照改动。

## 统一富文本内核与标签输入（PM-T004-T05-F18，2026-10-23）

- 2026-11-23链接增强：直接粘贴http/https/mailto安全网址自动超链接，保留HTML可见文档标题和空链接的title/data-title纯文本；已有标题或用户选择的显示文字不自动覆盖。光标/选区进入同一链接时工具栏高亮，普通文字时取消；弹层回填和编辑原href。裸飞书文档链接先显示可点击URL，再按本人用户授权异步取标题，无权限/失效/错误保留URL，查询期间正文发生变化则不替换；支持原插入操作undo/redo。沿现有布局，无新蓝图，三variant共用。FEISHU_DOCUMENT_TITLE_ENABLED默认关闭，需新增0324迁移、飞书用户metadata与邮箱scope、私有加密密钥及重登；不读正文、不改文档权限。Renderer67/67、backend69/69、Chrome真实组件+受控标题响应27项通过，PNG `../../ui-blueprints/PM-T004-T05-F18-implemented-link-title-20261123.png` 已查看；真实授权/PostgreSQL/生产未验收，完整合同与部署边界见CR-010-F06链接增强小节。

- 2026-11-23拼音占位补漏：组合输入开始即隐藏默认提示，未确认拼音不与提示重叠；组合期间不重建DOM、不发布中间答案；取消后若仍为空恢复提示，确认中文后保持隐藏。default/task-entry/tag共用实现，Renderer 56/56、真实Chrome CDP IME 43项检查通过；截图 `../../ui-blueprints/CR-010-F06-implemented-ime-placeholder-20261123.png` 已查看，非OS输入法/生产人工验收。

- 用户确认配置预览与实际填写的标签样式一致：单外框/顶部共享工具栏/各标签独立紧凑输入区；不是把既有实现差异一律当变体保留。两处统一调用 `PerformanceTagRichTextInput`，工作总结、文本与标签编辑均调用 `PerformanceRichTextEditor`；移除旧局部引擎与员工端execCommand实现。普通文本default/task-entry维持现有尺寸场景，宽度由调用容器决定，不固定采集宽度、不改变实际填写页面宽度。
- 统一 `pre-wrap/overflow-wrap:anywhere/min-width:0/grid minmax`，中文、英文、数字、链接及列表在容器内自然换行与增高，不用overflow:hidden裁切。提示在空编辑器显示、输入后消失；HTML白名单清洗和语义格式回显共用，旧纯文本/段落/列表兼容。链接使用弹层且限制http/https/mailto。
- 单一标签工具栏作用于当前焦点/选区的标签，移除后回退有效标签；答案仍按原tags/notes独立存储，兼容旧note，不串题；预览试填仍不进入配置confirm。readonly保留禁写DOM；结果只读展示链路保持原白名单清洗。
- 浏览器证据：真实Chromium挂载实际组件与现有样式的隔离fixture，55/55检查通过，包含320/491/860宽度与配置弹窗约492px外框，五类长文本、scrollWidth不超过clientWidth、文字不越界、输入节点identity不变、提示不重叠。独立截图 `../../ui-blueprints/PM-T004-T05-F18-implemented-rich-wrap.png` 为实际组件隔离验证，不是登录态业务页面或真实数据库验收。早先fixture选择器误选背景框的失败已修正，仅最终通过结果作为证据。
- 测试采用真实Teleport验证配置编辑节点稳定；旧Teleport测试替身会导致节点重建，不据此修改业务弹窗。定向回归与最终build结果见F18任务。无API、迁移、权限、历史快照、部署或提交推送。
- 2026-11-23 用户确认公共编辑稳定性优化：中文组合提交后按真实字符偏移继续输入；局部格式保留选区与选区外格式，关闭格式对后续输入生效；键盘空列表Enter退出列表，列表转换保留光标；粘贴拆成顶层行且保留前后正文、末尾换行和来源单项列表，光标停在粘贴末端；无选区链接用URL作可见文字，跨段链接按行分开。输入、删除、组合、格式、列表、换行、粘贴和链接统一undo/redo，最大100条，HTML字符串及自动保存接口不变。编辑区补多行textbox/只读/可访问名称；编辑与只读共享清洗，旧样式转语义格式。实现、测试失败项、浏览器性能及未执行边界见 [CR-010-F06补充](../../changes/CR-010-result-communication-calibration-display.md#13-cr-010-f06-公共富文本空态换行校验与保存修复2026-11-01)；独立截图 `../../ui-blueprints/CR-010-F06-implemented-rich-text-editing-20261123.png`，既有页面内修复，无新信息架构/新蓝图。

## 标签题共享业务渲染与员工视角（PM-T004-T05-F19，2026-10-23）

- 用户确认配置态保留hidden/不允许查看题的灰态管理入口，员工视角完全隐藏；差异只在后台选择/拖拽/工具栏包装，题目业务渲染共用。布局宽度随容器，合理紧凑布局不改变名称、描述、提示、必填、答案和查看权限含义。
- 编辑弹窗与配置区/员工端共用PerformanceTemplateFieldRenderer，root统一PerformanceAssessmentPreviewHeader；移除弹窗手写标签复选区和配置区对公共标签底框的深度重写。目录补缺的预览与确定使用同一规范化结果，显式空提示、局部设置及未知字段保留，available-only条目编辑结果不能静默丢失。
- 历史设计曾要求配置页员工视角入口提交当前节点草稿至只读管理 API，再使用员工 TemplateRenderer；该配置页入口及管理 API 已被 2026-10-23 的最新确认废止，不作为后续实现依据。员工正式页面的可见性裁剪与只读渲染仍保留。
- 员工身份接口必须在服务端移除hidden题定义、选项和对应答案；名称/描述隐藏时原文不返回，也不得通过placeholder绕回。后台配置管理员有权读取完整定义不等于员工有权访问管理接口；沿用现有权限拒绝。
- mode=view属于只读业务状态，不是布局变体；只读题不生成默认答案、不校验必填、不接受客户端改写。真实来源仅当前项目/周期被评估人唯一work_summary中已提交的同内容；未提交/不合法来源不能用草稿或伪造预览答案替代。历史快照与已有锁定策略不改变。

## 取消内容设置页员工视角预览（2026-10-23 用户确认）

- 内容设置页所有流程环节均不显示“员工视角预览”按钮，不进入员工预览态，不发起 `POST /performance/templates/{template_id}/content-preview`。
- 内容配置、结果查看、mode=view 的只读展示和员工正式页面保持独立；本次仅移除配置页临时员工预览入口，不删除正式员工结果展示能力。
- 后端 content-preview 管理接口与其专用 schema 已移除；内容设置页仍通过 workflow GET/PATCH 保存配置。
- 本次针对所有环节统一移除整条前端预览分支（含按钮、预览态、请求、加载/错误状态），而非仅在结果查看节点做 `node_type` 门控；生产构建不得保留该入口文案与请求调用。

## 统一提示变体与混合内容条目（PM-T004-T05-F20，2026-10-23 用户确认）

- 自定义/评分评级的“添加”共用“填写项/提示项”菜单。自定义沿现有填写项逻辑；评分评级新增同样的自定义填写项，保留原评估项，三种条目在同一列表中拖拽排序。
- 新建自定义填写项（含评分评级中复用的填写项）时，“填写题类型”仅提供“文本型填写题”和“标签型填写题”，默认文本型；不再提供“单选组”。已保存的单选题按原类型和选项回显，不自动转换或清理。结果复议专用的“保持原结果／变更结果”单选控件不变。
- 公共提示表单单一维护字段、默认值和校验；独立弹窗与内嵌变体共用，宽度由所在容器决定。标题可选，提示内容必填最多2000字，保留颜色与适用被评估人范围。
- 页面级提示作为当前slot内容块，复用同层内容保存、编辑、删除和拖拽；内嵌提示随所属内容草稿确认/取消与保存重开。两层均保留顺序，不因选择其他内容丢弃提示。
- 原评估项、新增填写项、提示项使用items.kind=rating|fill|prompt，旧缺省kind沿原行为；页面提示type=prompt、items=[]、prompt={title,content,color,scope}。沿用workflow JSONB和局部内容权威，未知字段保留，不裁剪混合items；提示不作为答案字段、必填题、评分题或终评来源。
- 按钮默认透明；菜单hover引用全局token（rgba(31,35,41,.08)），边框/圆角/阴影沿popover token。采集65×69为菜单参考，不能作为提示表单宽度。
- 沿用T05布局和本轮确认，不新增整页蓝图。Spec012 N0001/N0002/N0004/N0005/N1102-N1104适用；独立PNG目标../../ui-blueprints/PM-T004-T05-F20-implemented-mixed-prompts.png。无迁移、权限、历史快照、评分算法、UCP或部署变更，实际验证见F20任务记录。

- 2026-10-23实现验收记录：公共 `PerformancePromptForm` 由独立弹窗和内嵌条目共同消费；菜单通过 `PerformanceItemAddMenu` 复用，菜单使用全局 hover token 并以 Teleport 避免滚动容器裁切；`PerformanceSortableList` 同时承载评级/填写/提示。定向前端157/157、后端workflow/projects392/392、前端build和diff检查通过。未执行登录态浏览器、独立PNG、真实数据库重开和员工端提示展示，F20保持未勾选。

- 2026-10-25提示组件修订（以本次用户追加确认为准）：颜色悬浮提示沿用Teleport/body和公共popover层级；外部提示底色必须与相应悬浮示例的浅色底完全相同，复用`PerformancePromptNotice`导出的唯一色彩/图标定义，不能直接用色块的饱和颜色铺底。图标使用勾选颜色，内层符号白色；标题16px/600/24px、内容14px/400/22px沿用主/次文本色。`showIcon`默认false，保留既有保存/重开。
- 页面级提示不显示收起按钮，且不受旧expanded值影响。提示底色框与实际工作总结输入框左右边界及宽度一致，而非与整张792px卡片同宽；共用`--performance-readonly-item-padding-inline`及`--performance-content-item-border-width`。配置卡片中的所有条目统一同一内缩，不以有无右侧配置能力决定布局宽度；编辑弹窗仍随父容器。
- 点击页面级或内嵌提示时，右侧内容设置复用`PerformanceWorkSummaryItemSettings`的prompt变体：顶层“允许查看”（默认true）；开启时在与结果查看标签题相同的灰色嵌套框内展示“仅在填写时显示”（默认false）。关闭允许查看收起子项但保留子项值；管理画布保留灰态提示以便重新开启。两项保存在当前`prompt.allowView/onlyWhenFilling`，与showIcon、颜色和未知字段一起沿既有workflow JSONB保存。不同环节、提示和两种层级不串值；不将此配置验收冒充员工运行态提示/周期范围解析已完成。
- 本轮验证：前端6文件190/190，后端workflow183/183；完整vue-tsc+vite通过（VueUse既有PURE注释提示）。真实Chromium隔离挂载实际组件，792px容器下工作总结输入框/页面提示/内嵌提示均左50px、宽740px；620px容器下均左50px、宽568px。浅底与hover notice相同、图标为所选色、无收起按钮、父子勾选恢复/提示隔离和tooltip2201高于modal2200均通过，无pageerror。独立PNG：`../../ui-blueprints/PM-T004-T05-F20-implemented-prompt-view-settings.png`，已查看；这是实际组件隔离证据，不是登录态业务页面或真实数据库回读。无迁移、容器替换、生产部署或提交推送。

### F01 历史验收记录

- 验证：最终前端八组定向Vitest 131/131，后端workflow pytest 108/108，前端类型检查和生产构建通过。补齐view旧副本覆盖来源和普通节点同ID干扰binding-only来源的回归。前端向导测试输出既有jsdom XHR AggregateError日志（用例仍通过），构建有VueUse PURE注释警告，后端有Starlette弃用警告。本地Docker前后端镜像构建与容器替换通过，数据库和Gotenberg容器未替换；Alembic当前版本与head均0266。容器路由HTTP200、未登录API401，后端启动期间短暂502后恢复。浏览器跳转登录，未取得F01实际页面PNG，也未完成真实API保存重开验收；不得将登录页或目标图作为实现截图。F01保留未勾选。


## 已加载评分评级 item 标题字体统一（PM-T004-T05-F21，2026-10-25）

- 真实Chromium计算样式确认根因为字号/行高不一致，不是字体族：原评级item为16px/600/24px，同容器的工作总结、文本、标签item为14px/600/22px。
- 仅`configured-card`变体内的评级item标题改用`--font-size-md`、`--performance-input-line-height`；保持600字重及原字体继承。原失效的直接子strong选择器替换为实际header/strong层级。旧缺省kind和显式rating均适用；内容块主标题、编辑弹窗预览、评级选项、必填/隐藏逻辑与间距保持原样。
- 前端3文件105/105通过（renderer24/block24/page57），完整vue-tsc+vite通过，有既有VueUse PURE注释提示；独立真实组件Chromium验证五类item的fontFamily/fontSize/fontWeight/lineHeight相同，均14px/600/22px，root和editor-preview仍16px/600/24px，无pageerror。独立PNG：`../../ui-blueprints/PM-T004-T05-F21-implemented-rating-item-typography.png`，已查看；不是登录态业务页截图。
- UI合规N0001/N0002/N0004/N0005/N1102-N1104；沿用T05蓝图，无信息架构或新设计体系。纯样式修复，无API、持久化、权限、迁移、周期快照或UCP影响；后端/数据库验收不适用。未替换容器、部署、commit或push。


### 提示取消允许查看的右上角标识（PM-T004-T05-F20，2026-10-25追加确认）

- `prompt.allowView=false`时，页面级及内嵌提示均在内部底色框右上角显示复用的`PerformanceVisibleLockIcon`按钮外观；恢复允许查看或旧值缺省时隐藏。与左侧showIcon独立，关闭颜色图标不影响隐藏标识。
- 标识绝对定位在提示框内，top=4px、right=8px、按钮24px/图标16px，沿用公共spacing/icon token。文本预留右侧空间，按钮不独立响应点击、不抢焦点或阻断配置选择，沿用其他模块的状态标识行为；不改JSONB/权限或员工运行态。
- 4文件Vitest159/159、完整vue-tsc+vite通过；初次build的两处测试get().exists()类型错误已修复后复验。真实Chromium验证两层标识的内部定位、预留空间、显隐/重新选择，无pageerror；独立PNG `../../ui-blueprints/PM-T004-T05-F20-implemented-prompt-hidden-marker.png`已查看，为实际组件隔离截图，非登录态页面。UI自检N0001/N0002/N0004/N0005/N1102-N1104，无新设计体系/禁止项；无API/数据库迁移、容器替换、部署或提交推送。


## 标签题配置预览外观与只读交互分离（PM-T004-T05-F22，2026-10-25）

- 用户确认配置区标签勾选框与弹窗预览外观一致，但配置画布仍不可试填。公共PerformanceCheckbox新增可选readonly（默认false）：沿正常颜色展示已选/未选，原生input仍disabled，拒绝change发出，命中交给外层item选择；disabled仍优先展示原灰态。
- PerformanceTemplateFieldRenderer新增可选previewOnly（默认false），仅由PerformanceContentRenderer显式开启。不可编辑的配置预览使用readonly勾选框；其他不可编辑场景保持disabled灰态，员工可编辑/只读结果与弹窗试填不因此开放或关闭。
- PerformanceTagRichTextInput仅editable且非displayOnly时添加is-editable，蓝色hover/focus边框仅此状态启用。不可编辑的内部填写框保持原灰色边框，不影响外层PerformanceContentSelectionFrame的蓝色虚线hover/实线选中；不改答案、默认选中、工具栏、布局、API/JSONB/权限/快照。
- 验证：组件及内容设置6文件179/179通过，SelfSummaryTask.spec.js/Review.spec.ts另38/38通过；完整vue-tsc+vite、diff检查通过（既有VueUse PURE提示）。Chromium实际组件隔离验证未选框两处同为白底#FFFFFF/边框#8F959E，已选样式等待动画稳定后两处同#0442D2；配置input仍disabled，可编辑预览input可操作，普通disabled仍#EFF0F1。配置内部hover前后边框均#DEE0E3，外层仍蓝色虚线，点击checkbox区域只选item不勾选；内部contenteditable=false，可编辑预览仍蓝色hover，无pageerror。独立截图 `../../ui-blueprints/PM-T004-T05-F22-implemented-tag-preview-states.png`已查看，非登录态页面/真实数据库证据。
- UI合规N0001/N0002/N0004/N0005/N1102-N1104；沿T05已确认蓝图做局部修复，无新设计体系/禁止项。不涉及后端/数据库验收、迁移、权限、周期快照、UCP；未替换运行容器、部署、commit或push。


## 绩效题目标题全局token与单一公共样式（PM-T004-T05-F23，2026-10-25）

- 本次用户确认以已加载的自定义标签型填写题item标题为基准，工作总结/评分评级/自定义文本item统一；不能各题型复制一套字体逻辑。完整卡片复核发现前三种继承details的#646A73而标签明确#1F2329，F21只统一字号/行高不足，本节取代其“字体四项一致即全部一致”的验收范围。
- 在全局tokens.css定义`--performance-item-title-font-family/font-size/font-weight/line-height/color`，分别引用`--font-sans`、`--font-size-md`、600、22px、`--color-text-primary`。global.css仅一份`.performance-item-title`消费这五项token；RichTextField label（工作总结/文本）、ContentRenderer评级strong、TemplateFieldRenderer题头（标签等）统一添加公共类，删除旧局部字号/字重/行高/颜色定义和覆盖。后续只改全局语义token，不按题型写重复样式。
- 原标签题头的strong继续font:inherit，布局/display/间距/必填标记不并入公共类；明确隐藏/禁用状态按原规则保留。原details仍为次文本灰色，不把整个内容容器改成主文本色。页面/内容块标题、描述、提示项和评级选项不使用此item标题角色。
- 验证：5文件179/179通过（renderer29/block24/TemplateRenderer15/Layers54/page57），员工填写/结果/Checkbox另42/42；完整vue-tsc+vite及diff检查通过，有既有VueUse PURE提示。初次静态CSS测试因Vitest CSS raw处理读空失败，改用项目已有readFileSync方式后全组通过。
- 真实Chromium挂载完整ConfiguredContentBlock，四类item的fontFamily相同、14px/600/22px/#1F2329，details仍#646A73；临时仅在浏览器覆盖五项token为monospace/18px/500/28px/#AA2266，四类标题全部同步，内容块主标题和描述的计算样式完全不变。恢复token后独立PNG `../../ui-blueprints/PM-T004-T05-F23-implemented-global-item-title-tokens.png`已查看，无pageerror；为真实组件隔离证据，不是登录态页面/数据库验收。
- UI合规N0001/N0002/N0004/N0005/N1102-N1104，沿已确认T05蓝图，无新组件体系或禁止项；同步frontend/docs/design-system.md。无API/JSONB/权限/迁移/周期快照/UCP变化，后端/数据库验收不适用；未替换容器、部署、commit或push。


## 校准工作总结 item 内容设置（PM-T004-T05-F24，2026-10-26 用户确认）

- 校准沿唯一终评节点fill内容及绑定补全加载；保留来源结构，叠加当前校准节点独立权限。无唯一终评/可用内容时不回退其他节点。
- 复用PerformanceConfiguredContentBlock、PerformanceWorkSummaryItemSettings及能力表；calibration-item分派目前仅开放工作总结普通item，其他三块与提示/root不开放；不复制面板、控件或整份来源内容。
- 三个填写方式均显示且禁用，选中值与对应终评item一致；必填值与终评一致且禁用，必填区仅fill模式显示；hidden/view仅隐藏必填区，不清除required。允许修改独立展示且默认勾选，不改变继承值或显隐。
- calibration_settings按校准节点/content_id/item_id保存allowModify覆盖。省略字段兼容旧工作流调用，显式空对象清空；刷新/Tab/节点切换/保存重开统一重新解析来源并叠加覆盖。来源和内容库不写校准权限；来源删除项不再参与渲染，保留覆盖不产生孤立内容。
- 继续隐藏新增/编辑/删除/移动入口，并禁用拖拽；item选择和页面名称设置继续可用。已使用模板沿原workflow锁定禁用允许修改，服务端沿原409/权限校验。
- 样式复用320px面板及全局16px控件/token；全局Radio补禁用灰色选中态，不使用蓝色选中禁用态。复用PerformanceInfoPopover显示信息图标，说明文案仅表达已确认规则“填写方式及必填项设置与终评环节保持一致”，不声称为来源tooltip原文。
- 本轮仅配置持久化，不声称运行时校准答案修改已实现；无需迁移、不修改历史周期快照。独立实现截图及测试结果记录在F24任务。


## 校准继承显示与配置权限分离（PM-T004-T05-F25）

- 校准不开放某类设置面板，不代表忽略其终评显示配置。显示解析与编辑能力判断分开：块级hideDescription/allowMultiple及所有非提示item的mode/required/hideName/hideDescription均按终评内容设置区呈现。
- 复用原内容块/renderer；校准root设置继续不可配置，评级/自定义文本/标签继续不出现右侧设置面板，仅工作总结普通item沿F24配置允许修改。允许多条恢复既有预览入口，不新增实际答案或结构编辑行为。
- 校准工作总结/自定义文本/标签及评级块内填写项保留view模式，不再因未开放编辑权限归一化成fill；提示沿既有逻辑，不改变源内容筛选、终评来源权威及覆盖持久化。
- 验收须比较终评与校准相同内容的预览状态，覆盖隐藏描述开关、多个入口、hidden/view、隐藏名称和描述、评级选填星号、Tab切换/保存重开；同时确认其他三类无设置面板。独立实现截图与测试证据见F25任务。


## 校准引用设置及隐藏项保留（PM-T004-T05-F26，2026-10-26 用户确认）

- 在校准工作总结item“填写设置”标题下、信息图标前增加单独一行“引用设置”，与“填写设置”共享14px/600/22px字体规则；InfoPopover内容精确替换为“以下配置为在上级评估环节中的对应设置，不可修改”。
- 校准来源与结果查看的可选性分开：校准沿唯一终评fill源内容及绑定补全，保留所有有效内容块及其提示项，包括整块均hidden；结果查看继续使用原“至少一个非隐藏item”的筛选，不扩大公开范围。参考内容仍不纳入校准调整内容。校准页标题上方固定展示常规信息提示“绩效校准人修改评估内容后会产生修改记录”，与实际校准填写页复用同一提示语义。
- 隐藏item在配置预览中保留原灰态/隐藏标识且可点选，右侧只读回显hidden，保留终评required值但不显示必填区；allowModify仍按F24独立保存，不重写终评mode。其他三块仍只继承显示、不开放配置。
- 验证inline/binding两种来源、标题字体及tooltip精确文案、全隐藏内容点选/Tab切换/保存重开、校准提示和结果查看限制；独立截图及结果见F26。


## 校准允许修改的禁用联动（PM-T004-T05-F27，2026-10-26 用户确认）

- 继承mode为fill且模板未锁定时，“允许修改”可操作；mode为hidden/view时置灰禁用，沿PerformanceCheckbox全局disabled及已有token，与其他禁用选项采用同一灰态体系，不写校准专用颜色。
- 禁用只限制操作，不清空原allowModify勾选值，不改mode/required；来源恢复fill后恢复可操作，模板锁定仍优先禁用。组件更新入口同样阻止禁用状态的变更事件。
- 隐藏内容仍按F26显示在校准配置区，但不再允许在hidden/view状态切换“允许修改”；不改终评、结果查看或其他内容类型的配置权限。


## 引用提示同行与未允许修改灰底（PM-T004-T05-F28，2026-10-26 用户确认）

- 引用设置标题与信息图标同一行，图标紧随文字，沿原InfoPopover，移除独立图标行；标题字体不变，同行间距4px。
- 校准工作总结item的allowModify=false时，富文本框（工具栏及内容区）整体使用performance-review-readonly-surface，与“在此环节查看被评估人的填写结果”同底色；仍显示填写题富文本结构、工具栏、hint/richText，不改成readonly结果占位，不改变mode/required或隐藏标识。
- 仅由内容块派生readonlySurface渲染标识，经既有preview/itemSettings链路传给共享renderer，标识不参与配置保存；其他环节和内容类型不启用该灰底。恢复勾选后按原显示状态恢复底色，view模式沿原查看结构，hidden的F27禁用联动不变。
- 验证标题/图标实际同行、工具栏与内容区背景等于查看结果token、结构仍不同、切换/保存重开保持及源内容不污染；独立截图和证据见F28。


## 校准三类内容设置（PM-T004-T05-F29，2026-10-26 用户确认）

- 自定义标签型：显示设置隐藏名称/隐藏描述；填写设置含引用设置、三态填写方式、必填和允许修改；mode/required只读继承终评，hidden/view时允许修改按F27禁用；allowModify=false时标签填写框及标签选项容器均使用performance-review-readonly-surface。
- 自定义文本型：显示设置隐藏名称；填写设置含引用设置、三态填写方式、必填和允许修改；mode/required只读继承终评；allowModify=false时富文本填写框使用同一灰底，保留富文本结构。
- 评分评级：显示设置隐藏名称；必填项设置从终评继承且禁用；评级设置含允许修改和按规则配置可选等级，二者可在校准独立配置，模板锁定时沿既有锁定规则禁用。评级不显示填写方式引用单选。
- 三类覆盖均按content_id/item_id隔离，进入校准时复用终评来源，不将readonlySurface等本地预览标识写入终评或API；其他阶段和内容类型保持既有能力。


## 校准四类内容root显示设置（PM-T004-T05-F30，2026-10-26 用户确认）

- 校准工作总结、评分评级、自定义文本、自定义标签四类内容均支持选中root，右侧仅显示“显示设置/隐藏描述”。不显示允许添加多个、不了解或允许查看等其他root设置。
- root隐藏描述初始继承终评，修改仅写入校准节点`calibration_settings[content_id].settings.hideDescription`，保存/重开恢复，终评源内容与item配置不改变。
- root与item选择互斥，root修改即时影响中间内容块描述；继续复用PerformanceWorkSummaryRootSettings、共享tokens和既有内容块选择框。

## 结果查看参考内容展示统一（PM-T004-T05-F32，2026-10-27 用户确认）

- 绩效结果查看的“添加其他参考内容”与普通环节“配置参考内容”继续使用同一个“选择参考内容”抽屉；确认后统一按来源环节分组展示，复用只读 `PerformanceConfiguredContentBlock` 和既有查看设置。结果主内容 `view` 与参考 `reference` 保持独立。
- 来源环节引用只保存既有引用关系及 `reference_settings.content_settings` 的本地显示覆盖；来源表单内容由现有来源解析读取，不复制到结果查看节点。重新打开后按来源关系及局部覆盖重建展示。取消已选项仍通过同一抽屉完成。
- 相邻来源环节卡片之间使用 `var(--spacing-4)`（16px）留白；单个来源组内部继续沿用现有内容卡片结构。空来源沿用“该环节尚未配置内容”提示。
- 仅调整现有模板内容设置页；无 API、数据库、权限、审计、周期快照、UCP 或新蓝图改动。沿用 T05 已确认蓝图和 Spec 012 N0001/N0002/N0004/N0005/N1102-N1104；不引入禁止项。

- F32 实现验收（2026-10-27）：真实 Chrome / 1920×1080 已验证两个入口相同来源分组及只读内容块，相邻来源卡片 bounding-box 间距均为 16px；root/item 显示设置经重选、实际前端 PATCH 和页面重载 GET 后保持，来源与主结果独立。页面错误及控制台错误均为 0。独立截图：[PM-T004-T05-F32-implemented-reference-content.png](../../ui-blueprints/PM-T004-T05-F32-implemented-reference-content.png)，已打开核对。API 均为本地拦截夹具，不代表真实后端/数据库或生产验收。

## 模板内容横向手柄与区域排序（PM-T004-T05-F33，2026-10-27 用户确认）

- 保留原PerformanceDragHandle及非模板调用，新PerformanceHorizontalDragHandle统一顶部横向六点；仅模板内容块及其内容编辑抽屉替换。横向指手柄外观，排序方向仍上下。
- 结果主区与来源参考组可上下混排；普通参考组可排序；主区内部内容及抽屉题目沿既有排序。参考来源内部不重排、不编辑；校准继承结构仍不可拖。取代F01“主结果固定且不新增排序协议”的旧约定。
- content_region_order仅保存result_view外层展示顺序；result与reference:<引用content_id>分离标识。view/reference内容仍独立，旧数据默认result在前；新增参考末尾，取消删除对应key，重选保留当前顺序。显式数组必须完整、不重复且仅包含当前区域，错误沿422 TEMPLATE_WORKFLOW_INVALID；旧客户端省略时服务端保留有效现有顺序并追加新区域。
- 复用PerformanceSortableList，不新增拖动引擎。父/子列表只处理所属手柄和所属行，鼠标抓取与键盘排序均隔离；拖动不触发标题选择、展开或内容编辑。保持参考卡片16px间距、只读灰态与现有查看设置，已使用模板沿原锁定。
- 沿用已确认PM-T004-T05三栏蓝图和Spec012 N0001/N0002/N0004/N0005/N1102-N1104；实际实现独立截图为../../ui-blueprints/PM-T004-T05-F33-implemented-horizontal-drag.png。不改菜单、权限、周期、UCP或生产。


- F33 实现验收（2026-10-27）：新增 `PerformanceHorizontalDragHandle`，只在绩效模板内容设置页及内容抽屉启用；原 `PerformanceDragHandle` 和其他调用不变。结果主区、参考来源组及普通参考配置均使用真实横向手柄，结果与参考组可混排，顺序写入 `result_view.content_region_order`，view/reference 内容归属保持独立。Chrome 实测拖动、PATCH、GET 重开、普通参考入口及嵌套拖动隔离通过；截图：[PM-T004-T05-F33-implemented-horizontal-drag.png](../../ui-blueprints/PM-T004-T05-F33-implemented-horizontal-drag.png)。

## 模板root悬浮与选中统一（PM-T004-T05-F34，用户确认）

- 仅模板内容设置及其内容编辑抽屉的横向手柄调整显隐：默认隐藏，对应root hover/selected显示，键盘聚焦和拖动期间保持可达；原纵向组件与非模板调用不变。内层root/item悬浮不激活祖先手柄；已选root可保持手柄。
- 结果查看内部内容块恢复既有hover四按钮操作栏，禁用首末移动边界；编辑继续走受限终评内容选择、删除只移除本地view内容，不改变源定义。参考内部仍不开放编辑结构；锁定不新增可写权限。
- 主结果与两入口的参考来源组外层复用公共root虚线hover/实线selected。点击区域标题/空白激活外层并显示当前节点页面名称（同一content_page_name）；不新增参考独立标题覆盖或修改来源环节名称。点击内部内容root/item只显示对应查看设置，区域/内容互斥；按钮和手柄不冒泡改选。
- 沿用F33区域顺序与view/reference保存链；无API/数据库/权限/周期/UCP变化。独立实现截图PM-T004-T05-F34-implemented-root-hover-selection.png；真实API/数据库验收需与本地浏览器夹具区分。

- F34 实现验收：6文件147项定向测试、vue-tsc/Vite构建通过；真实Chrome验证默认隐藏/hover/选中/focus手柄、单区域完整边框、结果hover操作栏实际移动/编辑选择/移除、参考两入口页面名称切换，以及键盘/鼠标排序和PATCH→GET重开，源定义不变、页面及控制台错误0。截图：[PM-T004-T05-F34-implemented-root-hover-selection.png](../../ui-blueprints/PM-T004-T05-F34-implemented-root-hover-selection.png)，已打开核对。浏览器API为本地内存夹具，真实服务/数据库/生产未验收；不新增API或独立参考名称字段。

## 多填写项删除按钮右对齐（PM-T004-T05-F35，2026-10-29）

- 模板内容设置页“添加内容”弹窗中的工作总结、评分评级、自定义文本型及自定义标签型填写题，添加到两项及以上时，各项删除按钮固定在卡片标题栏右侧，不占用横向拖拽手柄预留的中间列；单项时仍不显示删除入口。
- 仅修正共享弹窗操作区的网格列定位；保留横向手柄、排序和删除事件，不改内容 DTO、保存链路、权限、数据库或其他页面布局。
- 组件/页面定向 Vitest 137/137、前端类型检查和生产构建通过；实际浏览器位置和截图未执行，不以 jsdom 断言冒充像素验收。

## 评级等级描述与共享浮层（PM-T004-T05-F36，2026-10-29 用户确认）

- 新建评分评级弹窗与添加后的内容配置预览，等级标签显示评估题维护的等级代号；悬浮详情显示“代号胶囊＋等级名称＋等级描述”，代号底色取该等级颜色，胶囊与评估题管理“配置等级描述”共用 `PerformanceRatingTag`。
- 旧模板已有 `content.options` / `item.options` 缺少 `code/name/description/color` 时，按等级 `id` 或 `code` 从当前评估题逐字段补缺；不覆盖本地已有名称、标签和显式空描述，不改为整组替换，也不删除显式空数组。
- 模板侧浮层统一使用共享 `PerformancePopover`：实测尺寸定位、上下翻转、水平避让、滚动/resize 重定位、Escape 关闭、`16×8px` 箭头随方向翻转并指向触发目标；外观仅消费 `tokens.css` 的 `--performance-popover-*`。`PerformancePromptPopover` 已迁移；`PerformanceInfoPopover` 随其并行空态改动单独迁移，本轮不抢占该文件。
- 评估项下拉继续以固定定位挂载 body 并使用同一层级 token，避免被弹窗滚动容器裁切；本次不改变其选项内容或选择行为。
- 不涉及权限、数据库迁移、周期快照、UCP 或部署；不覆盖并行 021 主数据改动。

## 内容定义跨环节共享：节点只存引用（PM-T004-T05-F37，2026-11-03 用户确认）

- 用户上报：在自评环节修改同一评估内容的名称/描述后，上级评估环节再添加该内容时仍是旧快照。用户确认采用方案 C “节点只存引用，彻底对齐飞书”，本记录取代 F07 “节点content是局部权威、不用局部副本覆盖已有库”的旧口径，并取代 F36 “旧模板 options 只补缺失、不整组替换”的等级合并口径。
- 新口径：`content_library` 是唯一权威定义；节点 `content` 退化为“库定义 + 本环节设置”的投影，`content_bindings` 是节点对内容的引用；环节级设置（root/item 显示与填写、`content_slot`、提示 `allowView|onlyWhenFilling`、`calibration_settings`、`reference_settings`）仍按节点独立保存。
- 跨环节同步：编辑内容写入内容库后立即投影到所有引用该内容的节点，保存时再次按库投影；重新打开后各环节定义一致，环节级设置各自保留。结果查看内容仍引用终评内容，不在查看环节写库，但会读取终评的真实定义。
- 评级等级：`content.options` 变为题库快照兜底，`resolveRatingOptions` 以评级题库等级为准（顺序/数量/代号/名称/描述/颜色），题库改名或增删等级后所有引用环节同步；渲染层“条目自身等级优先、块级兜底”的展示语义保留（`mergeRatingOptions`）。
- 后端兼容：节点 `content` 仍持久化为投影（运行期消费方直接读取），历史数据中节点副本比库新时读取以节点为准回填库（自愈）后再投影；写入优先级为 显式 `content_library` > 已存库/节点填写内容（仅补缺口）。不新增字段、迁移、API 或权限变更，不改已使用模板锁定与历史周期快照。
- 验证：前端 `PerformanceTemplateContentSettings` 83/83、`performanceRatingOptions` 7/7、渲染器与抽屉 105/105；后端 `test_performance_template_workflow` 235/235、`test_performance_projects` 386/386；vue-tsc 仅剩既有 spec 类型断言告警。真实登录态浏览器与真实数据库保存重开未执行，不作为完成证据。

## 360°结果查看与只读内容复用（PM-T004-T05-F40，2026-11-12）

- 依据本轮REA目标模板`/perf/admin/templates/7703786341502307621/4`及用户逐项确认，沿既有模板预览和员工`/performance/review`结果区原位修复，无新页面/整页蓝图。模板详情通过`template_groups/{id}/detail`的readTemplates/ref指向来源；实际浏览器证据`ev_606b3ba717ba6610567386f2848027738980c38402bfedd0270163df9c8522f6`确认顶部与人员三角联动，`ev_0cf12c93034d8eeaf602601490252274a0fe43d94a3a0fccd5457800ca617e83`确认结果查看引用配置结构。
- 结果区保留独立360外壳：标题+展开全部按钮，条目内为三角按钮+公共PerformanceMemberIdentity sm头像姓名；无关系/部门/提交时间、筛选、排序、详情/表格切换。该最新确认优先于采集中时间字段及旧组件占位；普通360参考页签的统计/筛选/外置头像布局保留。
- 逐人独立默认收起；点击单人按钮仅改变该人，顶部按钮依据所有人员状态展开或收起全部；键盘可达，aria-expanded与实际状态一致，列表更换不能继承其他结果的展开状态。
- 内容走统一readonly TemplateRenderer：模板预览使用公共contentToSections预览值，真实员工使用API返回schema和答案，不注入“这里展示用户填写的内容”假答案。复用普通结果引用的root/item名称、描述、题型、提示与显隐投影；不存在内容时沿已有空态。
- 引用显示设置显式覆盖源显示设置、未配置继承，源mode=hidden仍不展示；整引用allowView=false不显示其标题、内容和评估人。两处入口按本环节reference_settings.content_settings处理，不复制固定360题目。
- 真实员工仅显示后端裁剪的已提交且未撤销360任务，每人各自form_schema/answers，不拼接答案字典；头像沿系统姓名fallback，不新建头像获取服务。错误/未开通/无权限继续沿Review已有状态。
- UI合规关联Spec012 N0001/N0002/N0004/N0005/N1102-N1104，复用tokens、MemberIdentity、展开控件和TemplateRenderer，不建立新设计体系。独立实现PNG目标`../../ui-blueprints/PM-T004-T05-F40-implemented-result-reviewer360.png`；测试/浏览器/真实数据库证据分开记录。

## 填写页 OKR 原生提及（PM-T004-T05-F38，2026-12-12）

- 复用填写页原有 OKR 参考区和共享 `PerformancePopover`；不新增绩效入口或布局蓝图。O 和 KR 中能唯一对应的 `@姓名` 是无底色蓝色按钮，原文顺序、进度和权重不变；点击在姓名附近打开飞书官方 `UserProfile`，不替换成聊天链接。首次点击进入名片授权提示，另开飞书授权页，不离开表单；授权后返回点击「授权完成，重试」。关闭、切换人/周期或隐藏参考页签时卸载名片，失败不阻塞填写。模板预览、无法确定身份和未配置时保持普通文字，不请求名片。
- UI 检查对应 Spec 012 N0001/N0002/N0004/N0005；本地 Chrome 用合成数据点验两处蓝字、原位授权提示和 Esc 关闭。此证据不代表真实飞书名片已弹出，生产凭授权账号验收。

## 上级评估360°参考运行态修复（F39，2026-11-13）

- 用户明确要求修复生产问题2，沿既有上级评估填写页与已完成详情原位接通，不新增页面或蓝图。普通360参考保留统计/筛选/详情与表格外壳，运行态使用真实逐人schema和答案，不能以角色等同匿名而整页清空，也不注入预览值或伪造关系/部门/邀请方式。
- 任务与管理详情的参考DTO增加kind=reviewer_360、reviewers和expected_count；后端统一按本环节reference_settings裁剪，未配置引用、整引用关闭或无可见内容不返回人员答案。只读取同项目/周期/人员快照/员工/来源节点的有效已提交任务；草稿、未提交和撤销答案不返回。上级评估进入详情时保留当前环节引用上下文，不误用最新沟通环节配置。
- 多人独立展开和只读渲染、全局展开/收起、详情与表格切换；部分提交仍展示有效已提交部分，无数据展示“暂无可查看内容”。现有模板预览行为保留，员工结果页和结果开通逻辑不变；无迁移或快照回写。
- 2026-11-13追加用户要求：普通360参考人员姓名下显示`关系 | 末级部门 | 来源`，relationship/department/source_label为reviewer可选字段。关系按被评估人视角，从冻结人员直属链计算直属上级、隔级上级、相同上级同事、不同上级同事、直属下级；用户重复的同上级同事按既有同/不同上级分类处理。部门复用organization_leaf取评估人末级部门。来源优先任务VOLUNTARY，否则读取同周期/被评估人/项目/来源节点/评估人邀请审计，区分系统默认邀请、自己邀请、上级邀请、HRBP或其他人邀请、自愿评估；缺少可信证据不猜补。元数据只在有可见内容且当前页签加载时查询，不改变懒加载与权限边界。卡片和表格共用同一副文案；顶部数字保持人数统计，hover浮层逐人显示头像和display_name，不只显示头像。模板预览保留示例，不读取生产人员；员工结果页不追加这些元数据。
- 2026-11-19追加用户确认：成员详情运行态“已评估 N/M”直接复用成员列表的`PerformanceEvaluateRatioPopover`，展示同一标题、已评估/未评估分组、人员标签、离职说明及未评估分组右侧的铃铛图标+文字催办；删除ReferenceContent中预览下方独立outline催办。运行态不再使用原深色已评估浮层，模板预览保留原统计/关系浮层。催办沿用reference事件、员工/节点/来源任务上下文，受can_remind、final_result_locked及ratio.invite_stage限制。
- 详情DTO追加可选`evaluate_ratio`，与成员列表共享后端`_evaluate_ratio_payload`组装；详情使用当前合法来源任务及当前冻结人员快照，包含已评估和未评估名单，人员去重且任一有效正式提交计为已评估，completion为去重人员比例；既有expected_count仍保留任务数兼容语义。答案继续仅返回completed且submitted_at非空的有效任务。未配置/关闭引用、全部内容隐藏或content_loaded=false不下发ratio名单；无任务返回0/0空态，零提交仍提供真实pending名单，不读取或伪造未提交答案。不新增匿名策略、权限或历史快照写入。
- 验证与限制见atomic-tasks.md F39追加记录。实际组件隔离PNG为`../../ui-blueprints/PM-T004-T05-F39-implemented-runtime-360.png`，元数据与悬浮姓名PNG为`../../ui-blueprints/PM-T004-T05-F39-implemented-reviewer-metadata.png`，使用合成人员，不是生产页面；真实登录态/API数据库联调和生产验收未执行。

## 模板预览360°反馈真实root与只读展示（PM-T004-T05-F39，2026-11-06）

- 上级评估环节的360°反馈参考页签保留REA专用的统计信息、筛选、详情/表格切换、人员卡片和展开/收起外壳；特殊格式不能替代来源内容。
- 展开区按来源`contents`顺序展示真实root名称和描述，并复用普通参考内容相同的`contentToSections(..., { readonly:true })`与`PerformanceTemplateRenderer(mode='readonly')`。root名称不再被员工关系替代，员工关系固定作为人员卡片维度单独传入。
- root描述遵循`content.settings.hideDescription`；item名称遵循`items[].settings.hideName`；`mode=hidden`不渲染；其余题型沿公共只读组件展示占位答案、评级或标签，不出现可编辑输入。删除固定两个匿名占位条目的`entryCount`实现。
- REA几何继续使用591.3px详情区、24px水平内缩、16/12px条目内边距、0.666667px虚线分隔、#F5F6F7背景；内容高度由真实root/item自然决定，不写死244.7px。
- 追加交互修复：顶部收起/展开按钮、头像旁三角按钮、头像右侧非灰色信息主体共用同一`expanded`状态；默认展示REA完整“收起详情”SVG，收起后使用REA完整“展开详情”SVG。人员行取消额外“直属上级”标题，头像第一行与描述下一行同左缘。
- 三个筛选器默认灰底黑字，打开/hover为浅蓝底蓝字；每个触发器有`aria-expanded`，下拉只展示带勾选的“全部”，同一时刻只保留一个打开。
- 统计行固定为`已评估 N/M：关系 R`；`N/M` hover浮层展示“已评估: N”及已评估人员头像，关系数 hover浮层展示关系人员头像。两者复用Popover基础设施但分别挂载独立实例；N/M和关系人员列表作为独立props，后续接真实接口数据不混淆。
- 表格视图严格对齐REA：切换后默认收起；工具栏使用原始表格图标；菜单项包含16px视图图标与12px选中勾；表格宽591px、表头46px、人员行57px、展开列0px；行三角按钮绝对定位在x+2px，与26px头像保持2px间距；数据行hover两列背景为#EFF0F1。顶部按钮、行三角和整行空白点击共用expanded；展开详情渲染为表格第二行，展开行实际高度约245px，内容项高度约125/120px。
- 验证：本轮组件与模板预览25/25、表格/公共renderer/投影回归74/74、vue-tsc+Vite生产构建通过；本地浏览器实测基础表格591.3×103、表头46、人员行57、展开列0、按钮/头像间距2、hover两列rgb(239,240,241)，填充展开态表格591.3×348、展开行245、内容项125/120；真实登录态业务页截图和目标模板本地验收仍待补，不将夹具DOM作为完整页面验收。

## OKR 周期和可见权限（PM-T004-T05-F38，2026-12-15）

- 填写、评估抽屉、管理详情和结果页使用 `okr_periods` 展示起止日期均落入绩效周期、已开始、状态正常且符合白名单的周期，目录不按正文可见性或填写状态筛选。按实际开始日期从新到旧排列，统一显示 `YYYY.MM~YYYY.MM`，例如 `2026.11~2026.12`。默认选中目录第一期，即使该期没有可见正文，也不自动跳到有内容的旧期。下拉和左右箭头允许切到空周期，不跨评估范围。
- 保留绩效对象、模板与自愿评估权限，不能扩大查看人飞书权限。正文沿用创梦绩效登录，不再提供独立授权链接；`session_required` 提示从飞书重新进入创梦绩效，接口异常可重试，不自动跳转或丢弃草稿。切换身份或无可见正文不展示目标。可选名片授权独立，模板预览仍为骨架。
- 周期选择器常驻，无匹配周期时显示「暂无可选周期」并禁用。选中空周期时用 `MetricTemplateEmptyIllustration` 和「暂无 OKR 内容」，不残留前一期目标。「OKR 详情」始终靠右。Chrome 实测 631/792 两种宽度，最新一期为空但旧期有内容、两期均有内容、全空、无匹配周期四态均保持选择器宽 216、年月不截断及详情右对齐；[年月倒序与切换截图](../../ui-blueprints/PM-T004-T05-F38-okr-month-descending.png)。
