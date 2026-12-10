# CR-005 评估角色统一接入

- 状态：部分实现；对象级闭环待验收
- 关联：PM-001、PM-T003、PM-T004

## 目标与边界

绩效后台「角色配置 → 评估角色」持久化七种系统预置角色：被评估人、实线上级、虚线上级、直属项目上级、360°评估人、校准人、指标评价人。评估角色与后台管理角色分表视图、共用角色目录但不能混用静态授权；角色名、`is_active`、模板标签或前端置灰都不是评价权的证明。角色表不得给预置评估角色配置全局后台权限或无范围的账号授权。

| 角色 | 目录编码 | 成员来源 | 实际授权范围 |
| --- | --- | --- | --- |
| 被评估人 | assessment.reviewee | 员工本人 | 锁定周期/项目人员快照中本人任务 |
| 实线上级 | assessment.line_manager | 从组织架构中获取 | 锁定汇报链；节点只使用模板勾选的直属、隔 1 级、隔 2 级、隔 3 级及以上；多级同时勾选时逐人生成任务 |
| 虚线上级 | assessment.dotted_manager | 从组织架构中获取 | 暂无可信关系字段；先持久化、预留接口，没有对象关系返回时拒绝生成任务/评价授权，不人工指定 |
| 直属项目上级 | assessment.project_manager | 在周期中导入 | 每位被评估人员工编号对应一个不同于本人的项目上级员工编号；两者必须在同周期快照，不可用项目管理员代替；有对应节点而无映射时项目不得启动 |
| 360°评估人 | assessment.reviewer_360 | 通过 360 邀请添加 | 被邀请的被评估人、项目评价节点和时间范围；确认节点仅为所选上级管理增删名单，不是审批门槛 |
| 校准人 | assessment.calibrator | 在项目配置中指定 | 项目校准阶段的规则匹配到的人员及被评估人范围，不能默认全项目 |
| 指标评价人 | assessment.metric_evaluator | 在添加指标时指定 | 被评估人及其一条指定指标；指标改派不在本次范围，预置指标字段定义不等于可评分绑定 |

七角色应复用 `performance_roles` 的稳定码作为业务目录，授权事实仍来自快照、具体关联和项目节点任务；不要求登录账号获得全局静态角色。旧的 `DIRECT_MANAGER`/`INDIRECT_MANAGER` 对象授权仍有效，但不能用“间接上级可查看”替代模板隔级评价任务。旧 `executor_label` 仅用于兼容展示，未来决策应取稳定码与节点选项。已启动项目不静默重建/重算任务。

## 六列表格

评估角色 Tab 依次展示「角色类型、描述、如何指定角色成员、状态、更新人、操作」；七行均为「系统预置角色、已启用、--」，操作展示编辑和停用两个真正禁用按钮，复用全局禁用 token。管理角色 Tab 保留原来的「角色、描述、状态、更新人、最近更新时间、操作」、搜索、新建、导出和更多操作。

- 后端周期逐人映射接口：`PATCH /api/v1/performance/cycles/{cycle_id}/people/project-managers`，请求 `{reason, people:[{target_employee_no, manager_employee_no}]}`；仅 `performance.cycles.manage`，未知/重复/自身编号为 422，已有启动项目为 409，周期不存在为 404。`GET /people` 回读 `project_manager_employee_no`；项目启动在周期行锁内冻结关系，补建只读项目成员快照。该接口可供后续导入 UI 调用，但未确认蓝图前不新增复杂 UI。

## 360°邀请与确认统一任务框架（2026-11-20）

- 本轮用户明确要求修复邀请首页空态和模板驱动，并将确认环节接入沟通式六列人员表、模板填写、完成后侧栏及公共提示/催办；完成口径经用户选择为“以正式提交为准”。详细任务与证据见 [PM-T004-T05-F41](../features/PM-T004-template-create/atomic-tasks.md) 和对应 ui-interaction 运行态小节。
- 两真实task_kind接入原template-task GET/draft/submit，名单按source_task_id授权且通过名单版本防止旧列表提交；服务端生成正式快照，默认查看快照、编辑读取最新名单。默认邀请与人工来源分离，名单增量不完成任务，多确认处理人独立提交；不新增评估审批门槛或撤销确认。
- 复用CR-008工作区、CR-010表格/侧栏、CompletionNotice及成员催办预览/六小时去重。确认六列按实际字段权限裁剪。周期删除策略缺口仍默认拒绝，不扩建配置、不物理删除历史；本节不表示CR-005-T05周期三开关全部完成。
- 本地验证：后端三文件1088 passed/5 skipped，前端六文件426 passed，vue-tsc+Vite构建和diff检查通过；独立Vite5181真实Vue路由与隔离API验证邀请空态/填写/提交、确认未开始/六列/填写/提交返回侧栏，pageerror与未匹配API均0，截图见F41任务证据。真实数据库持久化/双事务并发、实际通知、生产部署及提交推送未执行，完整任务仍保留未勾选。

## 2026-11-20 360°邀请优化契约（用户确认）

- 用户要求完成REA评估的全部优化，并明确选择“草稿可删，生效后受控”：本人可移除自己尚未正式提交的非默认草稿；系统默认不可删；已生效邀请仅在周期 `allow_delete_360=true`、模板确认节点真实处理人、节点开放时窗内、评价未提交时可撤销。已提交评价保留，草稿评价历史保留，不物理删除任务。该规则区分草稿编辑与评价撤权，不将确认设为评价审批门槛。
- 复用原邀请 GET/candidates/POST/DELETE 与 template-task draft/submit；POST 单人/批量添加及DELETE草稿移除只持久化来源任务私有JSONB增量，不创建evaluation任务。正式提交在同一周期/项目/来源任务锁与名单版本校验下合并增量、复验候选策略及额度、生成/撤销任务并记审计；其他处理人名单增量不得被覆盖，普通answers不能注入名单。
- DTO沿现有字段新增 `is_draft`、`inviter_ref`、`effective_limit`、`invite_disabled_reason`、候选 `relationship`；`version`涵盖正式任务/审计与当前来源任务草稿内容；名单增删不修改表单answer_version（避免自动保存与选人冲突），提交和表单保存沿既有版本合同。自愿评价不入邀请名单、不占额度。系统默认不可删，最终逐行can_revoke由后端推导。
- 额度取主上限LIMIT与启用的二次上限LIMIT的最小值，SUGGESTED只提示；总人数与额度人数分开，默认排除沿现有项目设置。最少人数维持建议，不擅自变成提交硬门槛。候选查询、增量添加、正式提交共同消费模板“是否允许邀请其他评估环节执行人”规则；普通员工不因此被排除，角色事实沿冻结节点与真实处理人，不把中文标签作为权限。
- UI沿已采集的原页面局部调整：编辑入口保留真实SearchSelect、人员标签无额外操作列、默认中性灰/可删浅蓝及×、按邀请人固定四类空组、按关系保留两个同事类并按真实关系扩展。新增达到有效硬上限时搜索禁用和共享确认弹窗。只读详情保持只读，通过真实编辑入口进入填写，不将查看权提升为写权。周期既有评估设置原位增加一个默认关闭的删除开关，保存/重开复用原周期API，不新增独立页面或复杂配置流程。
- 原有已生效邀请不自动退回草稿，已启动项目不重算历史关系、不删除审计。项目默认邀请时机需沿真实邀请/确认提交或无邀请节点的评估开始规则，既有历史任务保留。前置环节完成开关由运行任务读写共同执行。
- 本轮不包含匿名设置、智能推荐算法、真实通知、生产迁移/部署、提交推送；不创建脚本、调研报告或测试文档，扩展现有代码测试与任务/UI记录。周期删除开关新增物理布尔列与单头新迁移，迁移验证证据独立记录。
- 实施结果：草稿来源任务私有增量、正式提交生效、两层LIMIT取min、模板其他执行人候选策略、前置完成条件、稳定来源码及受控撤销已接入；自愿任务被正式邀请时复用ID/答案并记was_voluntary，撤销未提交邀请还原原自愿权限。新启动项目有邀请/确认时默认人员随首个正式提交生效，无对应节点仍启动时生成未来开放任务；历史无新策略标记项目不补算。周期allow_delete_360默认false，沿原创建/PATCH/GET与审计持久化。
- 本轮验证：后端projects983 passed/5 skipped（代理实际执行）、cycles74 passed/1 skipped（主线程）；前端邀请关联六文件467 passed、周期52 passed，最终InvitePanel31 passed再验；主线程vue-tsc+Vite构建通过，既有第三方警告保留。真实Vue+受控API验证达限/删除恢复/四分组/390px无溢出，周期真实页面开关验证通过；两张实现图与详细命令记录见PM-T004-T05-F41-V2。迁移0318接0317单头及正反SQL生成通过，Docker/本地PG不可用，真实迁移/新连接持久化/双事务并发未跑，T05/T06不整卡勾选，不宣称已部署。

## 2026-11-20 360°共享框架修复（F41-V3，覆盖过期一律拒绝的旧记录）

- 用户确认：邀请/确认沿普通任务全局/周期逾期策略，未正式提交可保留一次补交，提交后共享提示和截止前再编辑完整接入。默认名单/搜索/草稿均不算正式提交；完成态只读快照与view=edit最新名单保持。详情/总览/参考入口/名单与所有写入口统一策略，不仅解除前端disabled。
- 来源补交不放开已生效邀请的逾期撤销、不放开目标评价截止后新派发任务，其他角色/前置条件/冻结范围/双版本/最终锁不变。校准与复议保持独立特例，不扩新周期配置或迁移。
- 邀请表格依本轮目标DOM计算样式还原（独立外壳、auto列宽、分类600、24px行高/24px标签/12pxSVG），提示为一段正文满宽自然换行；模板与运行共用Body和共享渲染框架。禁用搜索无hover提示图层，仅现有not-allowed光标，上限主动弹窗仍保留。详细任务/验收沿PM-T004-T05-F41-V3，V2截图不代表本轮像素级验收。
- V3后端完整projects+overdue回归1025 passed/5 skipped，保留既有python_multipart警告；真实Vue共享任务路由验证窗内提交/完成提示/再次编辑，以及逾期确认取消零写/确认一次后锁定。目标同宽1321px分类148.5px（邀请人）/109px（关系）、单行55px、tag24px/close12px，最终两张V3截图已查看；390px无溢出，pageerror=0。真实PostgreSQL持久化/双事务并发仍not-run，不据此宣布生产验收或整卡完成。

## 2026-11-20 再次编辑删除与确认额度补充（F41-V4，用户最新决定）

- 合法编辑时本人可以移除自己已生效且对方未提交评价的邀请，达上限仍显示删除，移除后恢复搜索；此项覆盖旧版“本人只能删草稿”的口径，不受周期确认上级删除开关限制。系统默认/已提交评价不删除；确认上级撤销其他来源仍沿原周期开关/真实任务/时窗控制。DELETE继续写增量，正式提交在锁内复验撤销并保留历史。
- 确认任务不受两层人数上限约束，原配置不改，候选/POST/submit与前端共同按task_kind消费；本人邀请任务仍执行配置额度。只读只显示名单，搜索与邀请说明完全隐藏。详细契约及证据见F41-V4，不以此扩大其他环节权限或自动部署。
- V4验证：主线程后端projects+overdue1056 passed/5 skipped、前端六文件575 passed、vue-tsc+Vite构建exit0（48.36s）、diff-check通过；实际Vue受控API验证达限删除恢复/read仅名单/确认超限搜索，pageerror=0，两张V4图已查看。共享上级评估新增真实控件回归未发现可确证业务代码bug，部署编辑故障仍待现场URL与接口许可/字段readonly事实；真实PG持久化/双事务并发未执行，未部署或提交推送。

## 2026-11-20 上限弹窗与共享补交修复（F41-V5，覆盖目标截止禁止新增旧规则）

- 用户确认上限弹窗不能自动消失，名单刷新/自动保存不清除；该实例Esc/遮罩不关闭，须主动“我知道了”确认，切任务或离开仍销毁。共享弹窗新增默认true的dismissible选项，仅此实例设false，不改变其他确认/取消框。
- 用户明确邀请、确认及评价统一使用普通环节共享逾期一次提交：合法来源提交不再因评价节点已截止拒绝新增评价任务，任务保存原评价起止时间，实际评价权限沿其全局/周期策略和已提交状态裁决。覆盖V3/V4不准目标截止后新增任务的相反历史记录，不延长节点、不绕过身份/前置/最终锁/版本，不改变校准复议特例与其他来源撤销规则。提交成功沿原完成页；旧服务错误中文反馈，草稿保留。
- 验证：后端projects+overdue1056 passed/5 skipped，前端InvitePanel/ConfirmDialog/SelfSummaryTask221 passed；真实Vue+受控API验证自动保存/遮罩/Esc均不关闭上限确认框，主动确认及共享逾期确认后仅一次提交并到view=1完成态，pageerror=0，两张V5图已查看。真实数据库持久化/并发/生产未执行，详细构建与命令见F41-V5。

## 2026-11-21 周期360策略与成员列开发增量

- 本轮用户逐项确认历史兼容、项目启动匿名冻结、正式提交评估人去重含自愿、未达限仅自愿正文仍匿名、all无身份豁免、描述值分组门槛、周期有效邀请提示与服务端分场景列偏好，并确认其提供的新建周期截图为360配置区v1。详见[原交底本轮确认](CR-005-360-development-handoff.md)；该确认仅覆盖本轮配置区及既有组件增量。
- 已实现周期两个严格配置对象的创建/PATCH/回读/审计、新项目匿名快照/复制清理、统一匿名白名单投影（管理/参考/员工结果及复议冻结返回边界）、反馈实时超量提示、自愿放弃锁后复验、评估率撤销/旧快照过滤及去重完成聚合。沿现有模板内容授权，不扩大查看/编辑权限、不回填历史。
- 成员页返回稳定列schema与有序账户偏好GET/PUT，保留允许/默认/锁定/排序集合、行级字段权限、动态环节状态、全量排序后分页与当前有序列导出；服务端可信账户/员工/场景/周期/项目/角色节点隔离，保存失败保留前端草稿。缺可信HRBP/独立实时雇佣状态来源不添加allowed列，不硬编码目标样本25列。
- 后端三文件1219 passed/6 skipped，前端六文件379 passed，vue-tsc+Vite构建通过；新增最终用例结果见PM-T004原子任务。三张实际Vue组件隔离PNG已查看（周期/匿名/列抽屉），pageerror0。0318→0319→0320唯一head及正反SQL生成通过，真实PG迁移/新连接持久化/双事务并发与认证端到端未执行，Docker daemon不可用。CR-005-T05/T06保持未勾选，无生产、通知、commit/push或部署。

## 360°周期规则与冲突解决

- 2026-11-06 开发交底与证据索引：[360°周期配置、结果可见性与成员列设置交接](CR-005-360-development-handoff.md)。包含原始证据纠错、待补采状态和待确认契约；不是新增实施授权或完成验收。

周期加载含 360°节点的模板时展示并持久化「360˚ 匿名评估」「允许删除被评估人的 360° 评估人」「向收到过多 360° 邀请的评估人显示提示说明」。删除默认关闭；开启后还须是模板确认节点选中的上级，在该节点开放时间内操作。草稿算未提交，可以删除；已提交不可删除。删除应撤销可操作权并保留审计与草稿历史，不得清除已提交评价。与 PM-001 原“邀请不得撤销”“锁定后指派固化”矛盾之处，以本条新确认规则为准；周期内邀请增量记录独立于锁定人员关系，不能解除快照全表保护触发器。

## 实施门禁与现状

- 已落地代码：七行角色目录迁移、幂等种子、管理/评估分类列表、评估 Tab 六列与禁用按钮、四层实线快照执行人解析并供项目启动/补建复用；虚线无数据时任务解析拒绝；模板任务读写入口要求当前周期可信员工编号严格匹配处理人（包括开发预览不能代写）。另新增周期逐人项目上级映射的后端导入/回读、项目成员冻结字段和 `PROJECT_MANAGER` 节点任务解析（没有映射则拒绝启动）。两项迁移已在本地库执行回滚→重升，尚未在独立隔离库验证；周期导入 UI 未确认蓝图，不按本条宣布完整授权或生产部署。
- 未完成：项目上级导入 UI 与并发/隔离库验收、指标实例级绑定与授权、校准阶段规则物化、360 周期三开关（匿名、删除默认、超量提示）及评价时窗核验的用户侧确认、现用模板任务读写统一对象级授权、旧历史项目任务过渡。当前的七个 `assessment.*` 稳定码只在目录查询和排除静态后台授权中使用；运行时任务尚未消费这些目录码，因此**不能声称七角色统一授权已接通**。
- 新增周期 360 设置和逐人导入交互必须先按 `START_HERE.md` 制作绩效 UI 蓝图并得到明确确认；审批实施计划不等于审批未绘制的蓝图。未确认之前不开发该类新 UI。保护其他任务的未提交文件，不顺手改项目校准规则 UI。

- 验证记录（2026-10-19，本地开发环境）：Alembic 单头 `0258_performance_cycle_project_managers`，两项迁移已在本地库分别 downgrade→upgrade→current 通过，库中 7 行预置角色、0 条静态授权/权限关联；后端相关 pytest 201 项通过（1 条第三方库弃用警告）；前端角色页 6 项通过，`npm.cmd run build` 通过（仅 Rollup 第三方注释警告）。模板流程页面扩大回归 49 项中 5 项失败（尚未确认原因；该文件存在同期修改），独立 UI 截图和真实浏览器路径未完成；`alembic check` 因仓库既有动态/业务表元数据差异返回非零。不得因此勾选全部任务。

- UI 合规自检：已阅读 Spec 012 `ui-interaction.md`、`ui-implementation-guardrails.md` 与 N000 通用约束；评估角色仍在原角色配置路由，不新增交互信息架构，复用已有列表、分页和全局禁用色，不引入 UCP/数仓配置，也无破坏性操作。Spec 012 的数据仓库专属 N02-N10 不适用；绩效专属独立浏览器截图未取得，UI 最终验收未完成。

## CR-005-T03 周期评估关系管理 · UI 蓝图 v1

- **状态：v1 已获用户确认并实现，本地验证完成，发布门禁未完成**。每成员每周期一个直属项目上级；同批或与已保存映射不一致时，整批不写关系，提示 Excel 实际行号。已启动项目的写入保护、权限和既有任务派发不变。不做行级编辑或删除，不操作生产。本节取代前文“导入 UI 未确认”的历史状态。
- **视觉与入口**：[蓝图 v1](../ui-blueprints/CR-005-T03-cycle-review-relation-v1.html) / [蓝图 PNG](../ui-blueprints/CR-005-T03-cycle-review-relation-v1.png) / [实现截图](../ui-blueprints/CR-005-T03-implemented-cycle-review-relation.png)。在「周期与项目 → 设置」的「人员组管理」下新增「评估关系管理」；全屏路径 `/performance/settings/cycles/:cycleId/review-relation-manage?tab=pdt_manager`，导入记录同路径加 `view=log`。入口、路由和服务端均复用 `performance.cycles.manage`，不新增 Portal 菜单叶子或角色权限。复用全屏壳、白卡、表格、分页、筛选和绩效弹窗组件，360° 导入共用文件拖放区。
- **数据与接口**：基础路径 `/api/v1/performance/cycles/{cycle_id}/review-relations`，GET 列表、GET `/template`、POST `/import`（字段 `file`）、GET `/logs`、GET `/export`。项目名称和双方角色只用于展示、筛选、导出；同一成员可归入多个业务项目，但上级必须相同。工号优先，其他身份仅用本地可信信息唯一匹配周期快照；不按姓名猜人。新迁移 `0336_cycle_review_relations` 将可选展示详情挂在既有周期映射上，旧映射缺字段留空。导入与项目启动使用同一周期锁，成功才写关系和审计；记录不提供原始文件下载。旧 PATCH 的请求和授权不变，更换上级时同事务清理过时的展示详情，不改历史审计或冻结快照。
- **下载与筛选**：模板保留采集样本的 12 列、三行布局和合并单元格，填写须知采用本地单上级、冲突整批拒绝及角色不派发规则。表格支持项目、项目成员、项目上级筛选，取消不应用草稿。导出按已应用筛选读取当前周期全部匹配关系，不受分页限制，服务端生成「直属项目上级评估关系.xlsx」。空结果为可打开的空工作簿；非空按 v1 列序导出项目简中名、英文名、成员姓名、工号、角色、上级姓名、工号、角色。工号以文本存储，不导出邮箱或用户 ID。
- **本地验证（2026-12-09）**：`test_performance_cycles.py` 120 通过、1 跳过，FastAPI＋隔离 SQLite 覆盖持久化回读、五接口权限、跨周期、冲突行号与整批拒绝、锁定和旧 PATCH；用 openpyxl 校验模板、空表、非空筛选全量及工号文本类型。项目启动及项目回归 1370 通过、5 跳过。前端定向 4 文件 80 项通过；Chrome 用真实 Vue 路由＋隔离 API 验证确定筛选、第二页导出参数、实际下载、冲突后重试、记录跳转与返回、无周期管理权限直达拒绝，图为实现而非蓝图。浏览器夹具不等于真实数据库端到端；Alembic 单头及离线升降 SQL 通过，本机 PostgreSQL 不可用，真实迁移及双事务并发未运行，未提交、推送或部署。
- **构建与 UI 门禁**：12 月 9 日独立 Vite 构建通过，完整构建在当时的工作区受同期评估内容测试的 TS2339 阻塞。新增和复用组件定向 UI 检查 0 违规；两个存量周期文件的旧样式违规未新增。
- **提交基线复验（2026-12-10）**：基于已合并 PR #77 的 `5c11ab54`，前端完整构建（`vue-tsc` 与 Vite）通过，定向 5 文件 158 项通过，后端周期和项目回归 1487 通过、6 跳过；Alembic `0336_cycle_review_relations` 单头，`0335 ↔ 0336` 离线升降 SQL、定向 UI 检查及 `git diff --check` 通过。未运行真实 PostgreSQL 迁移或并发验收，未推送或部署。

## 独立任务（未完成不得勾选）

- [ ] CR-005-T01 预置角色持久化与角色配置页：迁移升级/回滚/重升、无权拒绝、两 Tab 分页搜索、六列、全局禁用 token、重开读取、独立 UI 验证截图；变更只限角色模型/种子/API/列表/测试/迁移。
- [ ] CR-005-T02 统一执行人解析与授权门面：模板四层实线、虚线空范围、项目启动和补建一致，登录员工身份、目标任务、节点时间和状态逐次校验；不使用中文标签扩权；补充历史快照和越权测试。
- [ ] CR-005-T03 周期逐人项目上级导入：v1 列表、筛选、模板、导入、记录及全量匹配导出已实现并完成本地定向验证，沿用既有逐人映射、项目冻结与缺映射拒绝启动；仍待隔离 PostgreSQL 迁移、真实写库回读及并发验收，不做行级编辑或删除。
- [ ] CR-005-T04 校准阶段与指标绑定：明确校准规则具体员工来源并物化阶段作用域；指标仅到单条指标，缺少指标实例时禁止假授权；覆盖跨人/跨项目/跨指标拒绝。
- [ ] CR-005-T05 360 周期设置与邀请生命周期：蓝图确认后实施三项设置、邀请/删除 API、确认节点操作人/时间校验，草稿删除与提交并发、匿名与提示条件、审计和读回验证。
- [ ] CR-005-T06 总体验收：前后端、迁移隔离库、真实应用 UI→API→数据库→刷新回读、无权限/异常/历史项目、实际 UI 截图证据齐全后才能声称统一接入完成。

## 2026-10-27 角色身份与项目校准联动调整

本节更新前述“校准阶段规则尚未物化”的代码现状，不表示 CR-005 全部任务或生产验收完成。

### 本轮契约与边界（CR-005-T02 / T04 校准部分）

- 保留模板各节点现有执行人选项及固定执行人规则。新写入节点携带 `executor_role_code`，七种评估身份定义由 `assessment_roles.py` 同时供角色种子、模板规范化和项目运行时使用；显示名不再作为新节点的权限依据。旧节点在读取/新项目启动时规范化，既有项目任务不重算。
- 校准节点稳定身份为 `assessment.calibrator`，`PROJECT_CONFIGURED` 仅表示具体成员来源为项目规则，不是新角色。项目启动校验所需稳定码确实存在于启用的系统评估角色目录。
- 同一个校准解析器用于草稿预览和项目启动：校准人条件组组内 AND、组间 OR，范围限定在本项目被评估人中；直属、隔级和全部下级关系来自周期快照。重叠规则和阶段的总分配人数按被评估人员工编号去重，空白默认规则不得被计为已分配。
- `POST /api/v1/performance/projects/{project_id}/calibration-preview` 接收现有 `ProjectPayload`，不写业务数据，只允许管理当前项目的调用者访问；无权限 403，规则/人员引用无效 422。返回按模板 `node_id` 索引的 `role_code/evaluated_count/assigned_count/unassigned_count/phases[{phase_id,assignments[{handler_ref,employee_no,allow_authorize}]}]`。已启动项目返回冻结分配，不按实时花名册重算。
- 项目启动冻结校准节点的分配、继承的终评内容及不可修改设置；每个阶段、校准人、被评估人生成独立 `calibration` 任务。任务新增 `phase_id`，唯一约束包含该阶段标识。校准人不是全局静态授权，不新增无范围的角色授权记录。
- 对象授权请求可携带 `project_id/node_id/phase_id`；带有这些范围的校准必须匹配真实项目节点任务和冻结分配，禁止退回周期级宽泛授权。任务读写入口复用可信员工身份映射与对象授权服务；跨人、项目和阶段拒绝。现有模板任务表单承接校准任务，修改审计记录包含项目、节点、阶段及前后答案。
- 阶段时窗按稳定阶段 ID 读取，不能退化成整个校准环节的聚合窗口；校准提交不因普通填报逾期策略获得无限补提机会。已启动项目禁止修改校准人员规则、增删阶段或补建校准范围；时间调整沿用现有阶段时间合同，不重算身份或任务。
- 本轮不增加管理角色到执行人选项，不实现360°邀请生命周期、指标实例授权、新的评分计算/结果合成算法或授权他人校准的完整操作流程。`allow_authorize` 随冻结分配保留，但不以该标记凭空创建他人权限。历史无阶段任务不自动升级，不能将本轮写成全部校准业务完成。

### 修改范围与验收记录

- 业务修改限定绩效角色目录/种子、模板DTO/服务、项目服务/路由、对象授权与授权门面、绩效模型、新增迁移、前端现有模板流程/项目流程/API/任务入口、对应既有测试及本变更记录。不修改报表、数据仓库、生产数据库或其他任务的校准阶段时间实现。
- 迁移：`0274_performance_calibration_task_phase` → `0273_org_hierarchy_standard_fields`；旧任务 `phase_id=''`，不改变既有处理人。已在独立本地库 `pm_calibration_acceptance_20261027` 的无业务数据既有结构上验证 upgrade → downgrade → upgrade。存在带阶段标识的校准任务时 downgrade 明确拒绝，不删除任务以强行回退。未执行当前业务库或生产迁移，也未声称验证全部历史迁移从零建库。
- 后端定向回归 496 项通过、2 项真实数据库用例在普通运行中按标记跳过（其中本轮校准用例另在隔离库执行通过），1 条第三方弃用警告；现有及补充测试涵盖稳定码/类型同步、范围包含排除、直属/隔级、循环关系、重复覆盖、未知人员、空白规则、阶段任务、防串权、不可修改字段、已启动项目拒绝改规则。命令见 `tests/test_performance_template_workflow.py`、`tests/test_performance_projects.py`、`tests/test_performance_role_configuration.py`、`tests/test_performance_object_authorization.py`、`tests/test_performance_feature_authorization.py`。
- 独立 PostgreSQL 用例 `test_calibration_postgres_preview_start_scope_and_reopen` 已通过：真实规则预览 → 项目启动 → SQL 查询两阶段任务 → 冻结分配读回 → 对象授权 → HTTP GET/PATCH → SQL 答案与审计；HTTP 跨人404、跨项目403；跨阶段重复任务存在时降级拒绝。全部数据位于外层回滚事务，认证上下文与可信员工解析用受控测试身份，非生产登录验收。
- 前端定向测试 89/89：项目流程19、条件组8、模板流程50、项目阶段时间12。`npm --prefix hr-portal/frontend run build` 已通过（第三方 Rollup 注释警告不影响构建）。
- Chrome真实组件交互已验证：五个执行人选项保持不变，选择360°后显示同步，分配统计显示真实接口结果而非规则条数；无页面异常。独立截图 `../../ui-blueprints/CR-005-T04-implemented-calibration-role-linkage.png`。浏览器使用实际Vue组件与受控接口夹具，不冒充真实登录→业务库的全链路验收。
- CR-005-T02/T04/T06 仍不整卡勾选：指标实例授权、360°生命周期、历史项目过渡及全量真实登录验收不在本轮交付；生产发布另行批准。上线顺序为先执行0274迁移，再更新后端与前端；停止本轮能力应停止新项目启动而非删除历史任务。

## 2026-10-29 执行人判据统一收敛（CR-005-T02 运行时消费）

### 症状与根因

绩效前台「绩效评估 → 我的绩效 → 员工自评」在评估型环节执行人设为「被评估人」时，主区域渲染为成员列表/矩阵分析/统计报表表格，与「填写工作总结」的表单逻辑不一致。

根因是运行期存在三套判据：模板配置与内容设置读 `executor_role_code`，项目启动派发、完成度统计、评估页分类、催办权限、字段可见性读 `executor_types`，评估页渲染与工作台待办读 `task_kind`。`task_kind='evaluation'` 同时表示「自评」和「评估他人」，渲染层无法区分，自评因此进入评估他人的成员工作区。

### 统一契约

- 唯一角色判据：`executor_role_code`。后端 `assessment_roles.node_role_code()` 与前端 `performanceExecutorOptions.nodeRoleCode()` 为同构实现，解析顺序为角色码 → 固定环节类型（工作总结/360 邀请/结果查看=被评估人，校准=校准人）→ `executor_types` 回退。所有下游只调用该函数，不再自行解释标签或类型。
- `executor_types` 降级为执行细节：实线上级取哪几级、结果复议取 HRBP 还是指定人员；不得用于角色分类。
- `task_kind` 只决定任务表单入口（`evaluation`/`calibration` → template-task，`work_summary` → self-summary），不参与角色判断。
- 结果复议处理节点没有评估角色码，保持按 `executor_types`（HRBP）与 `executor_config.roles`（指定人员）解析处理人；指定人员现在会实际生成任务，此前只解析 HRBP。

### 消费点

| 层 | 位置 | 收敛后判据 |
| --- | --- | --- |
| 模板保存归一 | `template_workflow_service.normalize_workflow_nodes` | 角色码，评估型节点不再按中文标签回写类型 |
| 项目启动/补建派发 | `project_service._resolve_node_handlers` | 角色码；实线上级按级别链、项目上级按周期映射、虚线/360/指标评价人保持空范围、复议按 HRBP/指定人员 |
| 项目上级校验 | `project_service` 启动/补建 | `node_role_code == assessment.project_manager` |
| 完成度统计 | `projects_router._completion_node_key` | 角色码：被评估人=自评，360=360 反馈，管理者=上级评估 |
| 评估页分类 | `projects_router._review_node_category` | 角色码：被评估人→我的绩效，360/指标评价人→给他人的评估，管理者→我团队的绩效 |
| 参考内容催办 | `projects_router._reference_tabs` | 管理者角色码或校准环节 |
| 字段可见性 | `subject_visibility_service.resolve_subject_visibility_role` | 角色码映射七种评估身份，HRBP 按执行类型兜底 |
| 工作台待办 | `projects_router.workbench_tasks` + `Workbench.todoHref` | 返回角色码；待完成/已完成统一进入对应评估子菜单，不直达表单（2026-11-09 用户新要求，见 CR-007-F07） |
| 评估页渲染 | `PerformanceReviewContent` / `Review` | 评估型环节且非被评估人才进入成员工作区；自评走表单卡与只读表单 |
| 模板显示 | 模板流程设置、模板内容设置 | 角色码判断实线上级，标签仅展示 |

### 覆盖角色与环节

- 角色：被评估人、实线上级、虚线上级、直属项目上级、360°评估人、校准人、指标评价人，以及结果复议的 HRBP/指定人员。
- 环节：工作总结、评估型（自评/360/管理者/指标评价人）、360 邀请、360 确认、校准、结果沟通、结果查看、结果复议处理。

### 变更文件

- 后端：`app/performance/assessment_roles.py`、`project_service.py`、`projects_router.py`、`subject_visibility_service.py`、`template_workflow_service.py`、`tests/test_performance_projects.py`。
- 前端：`api/performance.ts`、`components/performance/performanceExecutorOptions.ts`、`PerformanceReviewContent.vue`、`views/performance/Review.vue`、`Workbench.vue`、`PerformanceTemplateContentSettings.vue`、`PerformanceTemplateWorkflowSettings.vue`、`Review.spec.ts`。

### 验证记录（2026-10-29，本地开发环境）

- 后端 `pytest tests/test_performance_*.py`：853 passed / 38 skipped / 3 failed。3 项失败在未应用本轮改动的 HEAD 版本上同样失败：`test_performance_cycles.py` 两项因本地花名册缺 `standard_position` 列返回 503，`test_rescheduled_project_overview_and_timeline_read_current_settings` 期望 `pending` 但既有实现返回 `in_progress`；均非本轮引入，未修改。
- 模板工作流 229/229、项目 289/289（除上述既有失败）通过；角色配置、对象授权、功能授权、身份上下文、快照、可见性、逾期策略 67 passed / 1 skipped。
- 前端 `vue-tsc --noEmit` 通过；`Review.spec.ts` 22/22、`PerformanceTemplateWorkflowSettings.spec.ts` 54/54、项目/模板内容等定向 spec 通过；新增两条断言覆盖「自评不进成员工作区」与「管理者评估仍进成员工作区」。
- 已确认既有遗留 `.spec.js` 文件失败与本轮无关：同一组文件在未应用前端改动的 HEAD 版本上失败数相同。
- 未完成：真实浏览器登录 → 项目 → 评估页端到端截图验收；生产部署。不得据本地测试声称生产已生效。

## 2026-10-30 360° 邀请节点生命周期（CR-005-T05 邀请/删除 API 部分）

本节记录 360° 邀请列表/邀请/撤销的首轮实现与本地验收，不表示 CR-005 整卡完成；周期三开关、匿名评估、智能推荐与生产部署均不在本轮。

### 契约与边界

- 邀请增量不再写锁定授权快照：数据库触发器 `trg_performance_dynamic_identities_locked_guard` 禁止锁定快照变更动态身份，实现改为"项目 + 360°评估节点 + 被评估人 + 处理人"的 `PerformanceNodeTask` 作为可操作事实，`REVIEWER_360_INVITED/REVOKED` 审计事件保留来源与生命周期，符合"邀请增量独立于锁定人员关系、不解除快照全表保护"。
- 邀请节点按稳定角色码定位：只选择 `node_role_code == assessment.reviewer_360` 的 evaluation 节点，不再取项目内第一个 evaluation 节点；未配置时邀请/撤销返回 409 `REVIEWER_360_NODE_NOT_CONFIGURED`。
- 调用者必须是当前项目成员快照中的被评估人员工编号；无员工身份映射 403 `EMPLOYEE_IDENTITY_REQUIRED`，非本项目成员 403 `PROJECT_MEMBER_REQUIRED`。
- 候选人范围按节点 `invite_executor_scope = ALL` 从锁定周期快照全员取数，排除被评估人本人与离职人员（优先 `live_employment_status`）；不再错误限制为本项目成员。
- 上限：`maximum_invite_mode = LIMIT` 时提交超量返回 422 `INVITE_LIMIT_REACHED`；`exclude_default_invite_from_limit` 控制默认邀请是否占用额度；列表返回 `second_prompt_enabled/second_prompt_count/second_prompt_mode` 供提示，额度边界由后端强制。
- 默认邀请：项目启动事务内按冻结快照 `direct_supervisor_employee_no` 为每个被评估人创建直属下属的 360° 评估任务，同时写 `source_type=DEFAULT` 审计；不写动态身份表，不改变既有任务生成规则。
- 撤销：草稿（未提交）任务删除并撤销可操作权；已提交返回 409 `INVITE_ALREADY_COMPLETED`，保留评价与审计；重复撤销 404。
- 来源三类由审计事件区分：自己邀请（来源操作人=被评估人）、系统默认邀请（`source_type=DEFAULT`）、自愿评估（其他来源）；事件按 `project_id` 重放，避免同周期多项目串数据。
- 前端：邀请列表直接挂入 `Review.vue` 节点内容区（`PerformanceReviewContent.vue` 在 `node_type == reviewer_360_invite` 时渲染），复用 `PerformanceListToolbar/PerformanceButton/PerformanceDrawerShell/ProjectMemberColumnDrawer` 与表格五件套，不新增页面、不新建表格组件。

### 代码与 API

- 新增 `backend/app/performance/review_360_invites_router.py`：`GET/POST /api/v1/performance/review-360/invites/projects/{project_id}`、`GET .../candidates`、`DELETE .../{employee_no}`；已在 `main.py` 挂载。
- 修改 `backend/app/performance/project_service.py`：项目启动事务补默认直属下属邀请任务与 `DEFAULT` 审计。
- 前端新增 `components/performance/PerformanceReview360InvitePanel.vue`，修改 `api/performance.ts` 与 `PerformanceReviewContent.vue`。
- 未改数据库 schema、未新增迁移、未放宽任何触发器。

### 验证记录（2026-10-30，本地开发环境）

- 本地开发库新建测试周期（IMMEDIATE 锁定）与项目：默认邀请生成 26 个评估任务与 26 条 `DEFAULT` 审计；被评估人列表返回 26 条「系统默认邀请」，上限/二次提示字段回读正确。
- API 实测：手动邀请 4 人 → 3 成功 1 超限拒绝（默认邀请已排除额度）；再邀 1 人 → 422 `INVITE_LIMIT_REACHED`；列表 26 默认 + 3 自己邀请；撤销一条默认邀请 → 任务删除、列表 25+3、重复撤销 404；被邀请人 `review/overview` 在「给他人的评估」出现该节点与任务，模板任务详情 200 且 `executor_role_code=assessment.reviewer_360`，撤销后详情 404。
- 早前同链路另测：来源「自己邀请」、候选人 618 人（周期全员减本人）、项目间列表隔离、`reviewer_360_invite` 节点被评估人可见。
- 后端定向回归 `tests/test_performance_projects.py`、`tests/test_performance_snapshot_service.py`：314 passed / 5 skipped。
- 前端 `npm run build`（含 `vue-tsc --noEmit`）通过（仅第三方 Rollup 注释警告）。
- 验收临时数据已清理；不可变审计事件按系统约束保留在本地开发库。本地模板 77 的脏标签按原值恢复，未作为代码修复。
- 未完成：真实浏览器登录→页面→API 截图验收；生产部署；周期三开关与匿名评估；智能推荐按用户决定不做。

## 2026-10-30 评估人侧「360°反馈（自愿评估）」列表与自愿评估（CR-005-T05 补充）

生产模板没有独立 360 邀请节点，只有 360°评估节点 + 「允许自愿评估」开关；REA 复核飞书页面后，本轮补齐评估人侧列表与自愿评估发起，邀请节点流程保持不变。

### REA 证据（飞书 360°反馈页，2026-10-30 复核）

- 页面标题「360°反馈（自愿评估）」，右上「自愿评估」按钮；搜索成员、筛选、「N 个结果」、「1 列被隐藏」。
- 表格列：姓名、360° 评估状态、评估类型、360° 评估关系、360° 评估截止时间、序列。
- 空态文案：「暂无 360˚ 评估邀请，可以自愿评估其他同事」。
- 「自愿评估」对话框：说明「你可以自愿评估其他同事，为 Ta 本次绩效提供更加全面的 360˚ 评估信息」、搜索「搜索要评估的同事」、按钮「前往评估」「取消」。

### 实现

- 新增 `backend/app/performance/review_360_feedback_router.py`：
  - `GET /api/v1/performance/review-360/feedback/projects/{project_id}`：当前员工在该项目 360° 节点上的评估任务（含评估类型、360° 评估关系、截止时间）。
  - `GET .../candidates`：本项目的被评估人（排除本人、离职），供对话框搜索。
  - `POST .../voluntary`：为当前员工创建一条评估任务（handler=本人、target=选定同事），写 `REVIEWER_360_VOLUNTEERED` 审计（source_type=VOLUNTARY）；重复发起幂等返回已有任务。
- 约束：必须为周期成员且可映射员工号；节点必须为 `assessment.reviewer_360`；`allow_voluntary_evaluation` 未开启 403；节点未开始 409；已截止且未开启「逾期自愿评估」409；不能评估自己 400；目标必须在本项目被评估人中。
- 自愿评估不占用被评估人的邀请名额，不写锁定快照，不影响邀请/默认邀请账目。
- 修正：邀请设置按 360°评估节点读取（与项目流程设置 UI 的 `first360NodeKey` 一致），不再依赖“第一个带 invite 的节点”。
- 前端新增 `PerformanceReview360FeedbackPanel.vue`，在 `PerformanceReviewContent` 的 360°评估节点优先渲染；点击行或「前往评估」复用现有模板任务路由打开评估表单。

### 验证（本地开发环境，2026-10-30）

- 评估人（非被评估人）列表初始为空且 `allow_voluntary_evaluation=true`；候选人仅返回本项目被评估人。
- 自愿评估发起成功（task 813），列表回读 1 条：状态待评估、评估类型「自愿评估」、关系「同事」、截止时间正确；重复发起返回同一任务。
- 自我评估返回 400 `CANNOT_EVALUATE_SELF`；该任务出现在评估人 overview 的「给他人的评估」节点。
- 被评估人邀请列表无自愿评估记录；在已存在自愿评估的情况下，手动邀请仍按 3 人额度成功，撤销正常，证明不占用邀请名额。
- 后端 `tests/test_performance_projects.py`、`tests/test_performance_snapshot_service.py` 314 passed / 5 skipped；前端 `npm run build` 通过。
- 临时验收数据已清理（不可变审计事件保留）；本地模板 77 脏标签按原值恢复。
- 未完成：真实浏览器登录截图验收、生产部署、匿名评估与周期三开关。

## 2026-10-30 成员表与 360°反馈表对齐飞书表格规范

REA 复核飞书成员列表（evidence `ev_e7649ce…6895b`）：406 个结果、每页 50 行、9 页；分页为「上一页 + 页码 + 下一页 | 50 条/页 | 跳至 N 页」；表头 `position: sticky; top: 20px` 随页面滚动，没有表格内纵向滚动条；横向滚动条隐藏；左侧勾选列与姓名列固定。

### 改动

- `PerformanceManagementTable`：
  - 新增 `scroll-mode`（`inner` 默认 / `page`）：`page` 模式取消 `max-height`，表头 sticky 到滚动容器顶部，隐藏纵向/横向滚动条（保留滚动能力），`el-table` 与 inner-wrapper 改为可见溢出；
  - 分页改为飞书样式：上一页/页码（7 页以上省略号）/下一页 + 每页条数 + 跳至 N 页，移除“共 N 条”文案。
- `ProjectMemberListPanel`：成员表使用 `scroll-mode="page"`；勾选列改为 el-table 真实多选（含全选）；姓名列固定左侧（224px）；移除卡片 `overflow:hidden` 以免破坏 sticky。
- `PerformanceReview360FeedbackPanel`：启用同一公共表格分页（本地分页、每页 50），排序改为整表排序后切页；成员表与 360 表使用同一表格组件与分页形态。
- 配套更新 `ReviewRuleTable.spec.ts` / `ReviewQuestionTable.spec.ts` 的分页断言。

### 验证（本地，2026-10-30）

- `vue-tsc --noEmit` 与 `npm run build` 通过；
- 绩效模块 `.spec.ts` 132 个文件、1058 项测试中 1057 通过；唯一失败为 `PerformanceSegmentedControl` 的分段控件颜色断言（与本轮表格改动无关）。
- 未完成：部署后的真实浏览器视觉验收（表头吸附、滚动条隐藏、50 行分页）。

### 2026-10-30 补充：列宽标准、sticky 与滚动条

- 新增 `performanceTableColumns.ts`：按飞书采集值统一列宽（选择 40、姓名 224、评级/评估率/状态/类型/关系/直属上级 144、序列 104、职级 124、入职日期 134、部门 224、截止时间 168），成员表与 360 表共用；
- 公共表格新增 `fit` 开关（默认 true 兼容既有页面），成员表与 360 表传 `fit=false`，列宽固定、容器不足时横向滚动；
- `page` 模式只隐藏纵向滚动条，保留横向滚动条；
- sticky 表头增加非 scoped 兜底规则，解除 `.el-table`/`.el-table__inner-wrapper` 的 overflow 限制，表头相对内容区吸附；
- 验证：`vue-tsc`、`npm run build` 通过；绩效 `.spec.ts` 1055/1058 通过，3 项失败为并行会话的 token/CSS 断言（PerformanceSegmentedControl、PerformanceReferenceContentDrawer、PerformanceTemplateManagement），与本轮表格改动无关。
- 未完成：部署后的真实浏览器视觉验收。

### 2026-10-30 补充二：表头吸附（方案 B）与排序表头细节

- 根因：表头 sticky 与 `PerformanceLineTabs` 的 sticky 标签栏在同一滚动容器内，标签栏 `z-index:30`、吸附后覆盖滚动区顶部约 40px，表头 `z-index:3` 被完全遮住；
- 方案 B：移除项目管理页与评估工作区标签栏的 `sticky`（标签栏随内容滚动），与飞书“导航不在滚动容器内”结构一致；
- 表格 page 模式表头吸附位置改为 `top:20px`、`z-index:20`，并加底部 1px 分隔阴影；
- 表头单元格增加 hover 背景 `#f5f6f7`；
- `PerformanceSortHeader` 改为 inline-flex，排序箭头紧跟文字（8px），不再 `space-between` 拉开；箭头区域增加提示：未排序「点击降序」、降序「点击升序」、升序「取消排序」；
- 同步更新 ProjectManagement/Review 的 sticky 断言；
- 验证：`vue-tsc`、`npm run build` 通过；绩效 `.spec.ts` 1054/1058 通过，4 项失败均为并行会话的 token/弹窗断言，与本轮表格改动无关。

### 2026-10-30 补充三：sticky 遮罩、勾选框对齐与批量操作条

REA 复核（evidence `ev_d4d7e379…351d8`、`ev_7efd3ae7…35a3`）确认飞书实现：

- 表头之上有 `position: sticky; top:0; z-index:19; height:20px; background:#fff` 的白色遮罩，盖住表头与顶部之间 20px 缝隙；
- 表头与表体勾选框同在 12px 内边距下对齐；表头勾选框为全选/半选状态；
- 勾选后底部出现操作条：`授权他人处理`、`转交他人处理`（outlined primary）、`已选择 N 条`、`清除`（text），位于分页之后，间距 30px；
- 选中行整行浅灰高亮。

实现：公共表格 page 模式增加 sticky 遮罩；修正表头 `th` 双重内边距（12+12）为单层 12，勾选框与表头文字对齐；新增 `showSelectionBar` 与 `#selection-actions` 插槽，成员表提供两个操作按钮（本轮不接业务逻辑），`清除` 调用 el-table `clearSelection`；新增选中行高亮。

验证：`vue-tsc`、`npm run build` 通过；绩效 `.spec.ts` 1054/1058 通过，4 项失败为并行会话的 token/弹窗断言，与表格无关。

### 2026-10-30 补充四：按飞书结构修正遮罩、勾选框与操作条

实测（用户页面脚本）暴露三处与飞书结构不一致：

- 遮罩位于表格内部（汇总/工具栏之下），滚动时工具栏与汇总先进入 0–20px 带，遮罩尚未吸附，导致内容漏出；
- 表头与行内勾选框水平相差 12px（Element Plus 选择列盒模型与自定义 padding 叠加）；
- 批量操作条位于文档流末尾，需要滚动到底部才出现。

按飞书结构调整：

- 遮罩移到卡片第一个子元素，`sticky top:0; z-index:19; height:20px; margin:0 -20px`，全宽覆盖卡片顶部；卡片上内边距改为 0，由遮罩提供 20px 顶部空间（成员表与 360 表一致）；
- 选择列 th/td 统一盒模型：单元格 padding 归零，`.cell` 左内边距 12px（`!important`），复选框 margin 0，表头与行内勾选框同起点；
- 批量操作条改为 `position: sticky; bottom: 0; z-index: 21`，勾选后从内容区底部吸附滑出（带 0.2s 位移动画），不需要滚动到表格末尾。

验证：`vue-tsc`、`npm run build` 通过；ProjectManagement/Review 相关 40 项测试通过。

### 2026-10-30 补充五：page 模式改为飞书同构原生表格

为避免 Element Plus 内部结构导致的反复偏差，`PerformanceManagementTable` 的 `scroll-mode="page"` 在传入 `columns` 时改用飞书同构实现，不再使用 el-table：

- 表头与表体为两张独立 table，表头 `position: sticky; top: 20px; z-index: 20`，位于卡片顶部的 20px sticky 白色遮罩之下；
- 选择列为自绘复选框（复用 `PerformanceCheckbox` 的 UD 结构），表头全选/半选、行内单选，表头与行内同盒模型（单元格 12px 内边距），天然对齐；
- 列宽来自 `performanceTableColumns` 标准（40/224/144/144/104/124/134/224），固定姓名列用 sticky left，表体横向滚动、表头 JS 同步；
- 排序表头复用 `PerformanceSortHeader`（箭头紧贴文字、hover、状态提示）；
- 批量操作条 `sticky bottom:0`，全宽覆盖卡片内边距，勾选后滑出；
- 行点击、空态插槽、分页（页码/跳页/条页）保持原有契约。

成员表与 360°反馈表均改为传 `columns` + `#cell` 插槽；其他 15 个使用方仍走原 el-table 分支（inner 模式），不受影响。

验证：`vue-tsc`、`npm run build` 通过；ProjectManagement/Review 40 项通过；绩效 `.spec.ts` 1054/1058 通过（4 项为并行会话 token/弹窗断言）。

### 2026-10-30 补充六：按需横向滚动条、固定操作条与气泡提示

- 横向滚动条改为飞书式：隐藏原生滚动条（`scrollbar-width:none` + `::-webkit-scrollbar`），在表格底部提供自定义横滚条，悬停/滚动时出现、空闲 1 秒淡出，支持拖动与点击轨道，并随页面吸附在可视区底部；选中操作条出现时上移避让；
- 批量操作条改为 `position: fixed`，按表格内容区左右边界计算 left/right，底部滑入，表格内留 30px 占位；
- 排序提示改为 Teleport 到 body 的深色气泡 tooltip（未排序「点击降序」、降序「点击升序」、升序「取消排序」）；
- 排序箭头激活色按实测改为 `#646a73`，未激活暂用 `#BBBFC4`（待飞书实测确认）；
- 验证：`vue-tsc`、`npm run build` 通过；SortHeader/ProjectManagement/Review 42 项通过。

### 2026-10-30 补充七：sticky 吸附基准与弹窗宽度

- 实测：滚动容器 `padding-top:20px`，sticky 偏移相对内容区计算，遮罩停在与可视区顶部相差 20px 处，造成 20px 缝隙；已改为遮罩 `top: calc(-1 * 容器padding)`、表头 `top: calc(20px - 容器padding)`，通过 `--performance-table-container-padding` 变量在成员表与 360 表传递；
- 批量操作条右侧曾用 `window.innerWidth`（含滚动条宽度），比卡片窄约 17px；改为读取卡片 `getBoundingClientRect` + `document.documentElement.clientWidth`，并用 ResizeObserver 监听卡片与表格根节点，弹窗宽度始终与白色容器一致。

### 2026-10-31 补充：表格宽度、表头分隔线与选中态对齐飞书

按 REA 采集（成员表表体 `width:max-content;min-width:100%`，表头 `table-layout:fixed`，表头容器无阴影、单元格有下边框，选中行无底色）：

- 表头与表体均改为 `width:100%; min-width: <列宽和>`，大屏自动铺满，窄屏按列宽横向滚动，两表同布局保持列对齐；
- 表头容器去掉 `box-shadow`，仅保留单元格 `border-bottom`；新增表头 `border-top`，还原「N 个结果」与表头之间的分隔线；
- 移除选中行常驻底色（保留选中类名，与飞书 `ud__table-row-selected` 一致），补充行 hover `#f5f6f7`（固定列同步生效）；el-table 分支同步移除选中底色。
- 验证：`vue-tsc`、`npm run build` 通过；ProjectManagement/Review 40 项通过。

### 2026-10-31 补充：工具栏搜索框拉伸与间距对齐

飞书成员列表工具栏为「搜索 flex-1 + 筛选/导出固定宽靠右，间距 12px」，整行与表格内容左右对齐。

- `PerformanceListToolbar` 新增 `gap` 属性（默认 8，其他页面不变）；
- 成员表与 360 表工具栏改为 `search-fill` + `search-width="100%"`、`gap=12`，搜索框拉伸填满，筛选/导出靠右并随卡片宽度对齐；
- 移除 `ProjectMemberListPanel` 的 `searchWidth` 属性及评审页传入的 `calc(100% - 88px)`，两种模式共用同一套拉伸逻辑。
- 验证：`vue-tsc`、`npm run build` 通过；ListToolbar/ProjectManagement/Review 41 项通过。

### 2026-10-31 补充：行光标与飞书一致

飞书采集到每个数据行都带 `cursor-pointer`（`basic-table-row cursor-pointer`），姓名列员工卡片继承该光标。原生表格行改为始终 `cursor: pointer`（项目管理与绩效评估一致），行点击行为不变。

### 2026-10-31 补充：搜索框激活态与聚焦色 token

飞书实测（点击聚焦搜索框）：蓝框不在内部 input 上，而在外层 `ud__select__selector.ud__select__selector-focus` 上 —— `1px solid rgb(51,109,244)`（#336DF4）、`boxShadow: none`、`outline: none`。此前采集到的 `rgb(208,211,214)`（#D0D3D6）是未聚焦的默认边框色。

- `PerformanceSearchInput` 聚焦改为 `border-color: var(--performance-field-border-focus)`、`outline: 0`、`box-shadow: none`；
- `--performance-control-focus-border` 定为实测色 `#336df4`，其他下拉/输入控件的聚焦边框随之对齐。
- 验证：`vue-tsc`、`npm run build` 通过；ListToolbar/ProjectManagement/Review 41 项通过（该轮焦点色为灰色版本，已由下条记录修正）。

### 2026-10-31 补充：冻结列分隔线（修正为真实生效）

飞书 `.ud__table-cell-fix-left::after` 默认 `display:none`，仅当容器带 `ud__table-ping-left`（横滚 `scrollLeft > 0`）时 `display:block; opacity:1`；线为 `1px #BBBFC4` + 三段 2% 阴影，表头 `top:-1px`。定位到三处差异：

1. `.feishu-cell` 的 `overflow:hidden` 把画在 `right:-1px` 的分隔线与阴影整条裁掉 → 冻结列单元格改为 `overflow:visible`，文本截断仍由 `.feishu-cell__content` 与排序表头自身的省略号负责；
2. 360° 反馈成员表 `tableColumns` 未设 `fixed`，冻结列与分隔线都不存在 → 补 `fixed: column.key === 'name'`，与项目管理成员表一致；
3. 表头分隔线飞书为 `top:-1px` → 表头补 1px 上移。

`is-ping-left` 由 `updateHscroll` 在 `body.scrollLeft > 0` 时挂到表格根节点，`scrollLeft` 归零即移除，与飞书一致。

### 2026-11-03 补充：恢复 Tab 吸附 + 表头锁定基准对齐飞书采集参数

REA 专项复核飞书成员列表滚动锁定（evidence `ev_bec1df…`，登录态非无头捕获）：

- 飞书三层 sticky 链（滚动容器内自顶向下）：Tab `ud__tabs pt-6 sticky z-30`（top:0）→ 遮罩 `sticky top:56px z-19` → 表头 `.ud__table-header` `sticky top:76px z-20`；表格容器 `height: calc(100% - 84px)` 证明 Tab 区固定高 84px，表头锁在 76px（与 Tab 底差 8px）→ **这正是"锁定的表头与选项卡之间漏出底部灰色容器"的根因**。
- 本地方案 B（2026-10-30 补充二）因旧证据表头 `top:20px` 移除 Tab sticky，与新采集结构不符 → 恢复。

改动（仅成员列表链，其他 page 模式使用方不受影响）：

- `PerformanceLineTabs`：sticky 时 `top: 0`（对齐飞书，原 `-inset` 负偏移）、禁 wrap 换行（`flex-wrap: nowrap; overflow: hidden`），Tab 区保持固定高；
- `ProjectManagement`：成员列表所在 `PerformanceLineTabs` 恢复 `sticky` prop；
- `PerformanceManagementTable`：page 模式表头 `top` 改为 `var(--performance-table-sticky-top, 0px)`，默认 0px 等价现状（360°/reminder/授权记录不受影响）；
- `ProjectMemberListPanel`：设 `--performance-table-sticky-top: var(--performance-tab-area-height)`（本地 Tab 区高 60px = padding-top 12 + tab 36 + margin-bottom 12），遮罩 `top: calc(sticky-top - 20px)` = 40px；
- `tokens.css`：新增 `--performance-tab-area-height: 60px`，表头/遮罩基准单源。

本地表头直接锁 60px（Tab 区底），相比飞书 76px/84px 的 8px 漏出直接消除灰色间隙。

验证：LineTabs 8、ProjectManagement 21（含新增 sticky 基准断言）、ReminderPanel 16、Review 59、AuthorizationConfiguration 5 项通过；`vite build` 通过。工作区 5 个 settings/模板 spec 的 ElSelect 递归失败为改动前基线（stash 验证一致），与本次无关。

### 2026-11-10：公共表格滚动、工具栏与分页回归修复

- 用户授权：根据5个飞书网址实测结果统一调整全局组件；不涉及接口、权限、数据库、提交、发布或生产操作。
- 新实测修正旧结论：组织架构页有独立sticky表头和左右固定列；管理角色有右固定操作列；人员组有数据/空态采用单表内部横滚且不纵向吸顶。搜索框存在成员页剩余空间填充与后台定宽两种真实形态，不将所有页面强制改为填充。
- UiTable：默认单表横滚；显式stickyHeaderTop或maxHeight时共用同一模板生成独立头体；按表体可用宽度统一两表宽度和横向scrollLeft；左右固定列按实际列宽计算，修复选择列造成的测量索引错位及右固定列多加40px；空态内容按可视宽度居中。
- PerformanceManagementTable：配置列在page/inner模式均复用UiTable，现有el-table-column插槽继续保持业务契约；吸顶不再由page隐式开启，不再写死top=0；成员/360/催办显式传业务偏移，组织树显式启用吸顶。分页与工具栏、表格viewport共用容器宽度。其余人员组/授权记录等page消费者默认不额外吸顶。
- Toolbar：search-fill采用flex:1 1 0、min-width:0、width:auto；固定模式仍定宽；left/actions分组继承统一gap并防止操作按钮收缩。调用点去除重复100%宽度和12px参数；默认/紧凑/人员组搜索宽度token化，控件间距使用page-gap-toolbar-items。
- 分页：旧PerformancePagination改为UiPagination适配，保留原page-change契约且不重复容量选择；UiPagination支持隐藏容量及窄容器换行。Element Plus全局样式消费相同表格/分页token，保留各业务原有滚动、树形、排序与编辑契约；移除全局强制cell内容可见溢出规则，恢复截断。未逐页迁移165处el-table实例或矩阵/报表专用HTML表格。
- 自动化：最终扩大回归20文件239项通过（UiTable14、Toolbar8及组织树、周期、Review、人员组、指标字段、角色、授权和工作台等）。更宽回归另有模板页既有断言要求line-tabs-ink为字面#1456f0，而HEAD已为var(--color-primary)；未修改该业务配色。ProjectManagement单跑33通过/1失败：校准授权NONE选项禁用断言与并行业务变更不符，未改业务规则或隐藏失败；新增成员表sticky传递断言通过。
- 浏览器：本地Vite实际Vue组件+隔离60行数据，700/980/1600px容器均验证头体列对齐、scrollLeft同步、左选择/姓名及右操作固定、工具栏/viewport/分页同宽、外层无横向溢出，三段控件间距均12px；内滚maxHeight=200、scrollHeight=3060、scrollTop=160，头体clientWidth均1510；超宽空态居中；隐藏列后定宽搜索224px。实际ProjectManagement.vue+隔离API数据：50行、viewport/toolbar/pager宽930px，外层scrollTop=400后表头y=108、top=32px，Tab y=56/h60、mask y=88/h20，表头命中可见且列对齐、页面无横向溢出。
- 已查看本地截图：hr-portal/.tmp/table-unification-page-20261110.png、hr-portal/.tmp/table-unification-project-members-20261110.png；仅本地组件验收，不是生产业务数据或生产验收。
- 构建：npm --prefix hr-portal/frontend run build 的vue-tsc及Vite通过，保留第三方VueUse PURE注释警告；git diff --check通过（仅行尾转换警告）。未做全仓全量测试、全部业务页真实浏览器遍历或生产部署验收，不据此声称全部业务入口已逐页通过。

### 2026-11-10：前端项目管理人员组弹窗专项接入

- REA 专项 URL：`/perf/management/v2/7654423719619710195/7340285661313974274/all-projects/focus-people-group`；实测模型为全屏弹窗内「工具栏 + 独立表头 + 表体内部横纵滚动 + 外置分页」，不是 page 模式自然增长。
- 共享组件优化：`PerformanceManagementTable` 新增 `fitAvailableHeight`，在不套白卡 surface 的情况下按弹窗剩余高度测量表体，监听窗口尺寸和数据/列变化；保留 `scroll-mode=inner` 的固定高度内滚契约。
- 前端人员组弹窗：改用 `PerformanceListToolbar`，搜索宽度使用 `--search-input-width-wide`（292px），控件间距走全局 token；表格改为 `scroll-mode=inner` + `fit-available-height`；姓名195px和操作102px继续通过既有fixed配置冻结。本轮不新增序号/虚线上级列，不改变成员业务数据契约。
- 真实隔离数据浏览器验收：1280×720、1280×600、1680×950、900×600 均通过；表体独立滚动、分页可见、横滚后操作列固定、头体列对齐；末页少量数据自然收缩，空组 total 重置为0；搜索/翻页/每页20条均重新请求并保持分页可达。
- 测试：`FrontFocusGroupManagementDialog.spec.ts` 6项、`UiTable.spec.ts` 15项、Toolbar/周期/催办/人员组聚焦回归通过；专项回归4文件74项通过，最终扩大回归7文件106项通过。20文件239项为上一轮共享组件统一的验证记录，非本轮结果。最终vue-tsc与Vite构建通过；实现验收时未提交、未推送、未部署。

### 2026-11-10：人员组弹窗容器层级与全局设计 token 复用

- 不新增组件：继续复用 `UiFullScreenModal/UiPageHeader`、`PerformanceLineTabs`、`UiSurface`、`PerformancePromptNotice`、`UiButton` 和已有共享表格/分页。白卡由 UiSurface 的 all 圆角、0最小宽度和 spacious padding 参数表达，不再通过 Tabs 整体刷白模拟白卡。
- 容器恢复为灰底页面→透明紧凑Tabs→12px间隔→独立圆角白卡；页面外层左右24px、白卡内部24px，提示条/工具栏/表格/分页左起点48px。提示条与工具栏、工具栏与表格各间隔16px。保留上一轮表体内滚、fitAvailableHeight及左右固定列，不改接口和权限。
- token：复用既有 spacing、ui-page-background、ui-surface-*、color-line-divider；补充全局页面content inset、Tabs内容间距、spacious白卡padding、紧凑Tabs规格和页头边框入口。全局默认Tabs几何仍为ink top33/divider top35；页头默认旧分隔线不变。移除弹窗重复背景、圆角、提示条及操作链接硬编码样式。
- 浏览器：实际弹窗组件+隔离分页数据，1280×720/1280×600/1680×950/900×600验证外24+内24、Tab高46且位于白卡外、卡片顶部y122、提示条y146/h40、工具栏y202、表头y250、灰底#f5f6f7、白卡r8；四视口分页可见、头体对齐、横滚同步。截图 `hr-portal/.tmp/focus-group-shared-surface-20261110.png` 已查看，仅本地组件证据，不是生产验收。
- 验证：扩大回归10文件121项通过；最终聚焦5文件36项通过；最终 `npm --prefix hr-portal/frontend run build` 的vue-tsc与Vite通过（44.27s，既有VueUse PURE警告保留）。未提交、未推送、未部署；并行业务修改不纳入本轮范围。

### 2026-11-11：后台人员组人数入口复用全局页面容器

- 目标入口：绩效后台→人员组管理→人数→人员列表，对应 `FocusGroupPeopleDialog`；同组件的变更记录人员明细入口共同消费本轮修复。仅调整视觉容器与滚动归属，不改人数入口API、搜索/分页数据模式、权限或字段契约。
- REA 实际点击给定后台周期级人员组22人按钮：人员列表使用灰底#f2f3f5、外层padding20px 24px 24px、独立白卡padding24px/r8；搜索框填充剩余空间、筛选80px/间距12px；表格单表横滚、姓名左固定、无操作列，表头不纵向吸顶。1280×600下页面外层scrollTop293可达分页，表格viewport纵向hidden；不能套用前端人员组弹窗的表体内滚模型。
- 复用：继续UiFullScreenModal/UiPageHeader，启用既有page内容滚动；嵌入UiSurface（all圆角/min-width0/spacious padding），工具栏改用PerformanceListToolbar search-fill，保留PerformanceManagementTable page模式及UiPagination。颜色、字号、间距、圆角均消费现有全局token，无新增组件或独立设计体系；移除旧白底通铺、局部gap8、字号/行高/表头覆盖。
- 真实组件浏览器验收（22人隔离数据）：1280×600、1280×720、1680×950、900×600均保持白卡x24/y76、表格x48/y178、内外各24px、搜索与筛选间距12px；页面无横向溢出，表格横滚300后姓名保持x48。小屏滚动页面可达分页，表头随页面滚走，表格没有独立纵滚。截图 `hr-portal/.tmp/admin-focus-count-shared-surface-20261111.png` 已查看，不代表生产验收。
- 自动化：专项真实组件用例覆盖共享页头/白卡/填充搜索/page模式/姓名固定/翻页/搜索回第一页/清除/空态/加载禁用/错误/返回，原loadFn契约保留；8文件45项通过。`npm --prefix hr-portal/frontend run build` 的vue-tsc和Vite通过（54.81s，保留既有VueUse PURE警告）。本轮3文件diff-check通过；全工作区另有并行校准文件行尾空白，不修改。未commit、push或部署。

### 2026-11-11：矩阵人员数量钻取共享容器接入

- REA：针对用户提供的 matrix?drilldown URL 补采1280×600及1280×400，确认全屏灰底#f5f6f7、页面外留白20px、独立白卡r8/内留白20px/有投影；白卡纵滚，表体max-height:max-content无独立纵向限高，头体分离同步横滚且姓名左固定，不纵向吸顶。真实钻取当前命中4人，未对飞书生产注入或修改记录。
- 接入：MatrixPeopleDialog复用UiFullScreenModal/UiPageHeader、UiSurface（all/min-width0/shadow）、PerformanceListToolbar search-fill、PerformanceManagementTable/UiPagination。白卡承接纵滚，保留独立头体的max-content配置，使用已有背景、padding、圆角、投影和工具栏间距token，不新增组件或第二套设计体系。保留既有6列、钻取参数、远程排序分页、评级、评估率及人员详情权限，不扩大字段范围。
- 修复首次以modelValue=true挂载未加载的问题，watch启用immediate；UiTable补充窗口resize测量及卸载清理，避免可视表头宽度在窗口变更后未刷新，ResizeObserver保留。
- 测试：现有ProjectPerformanceMatrix.spec.ts新增真实数量点击→完整弹窗用例，覆盖初次请求、分页/搜索/排序/容量均携带原level/rating过滤、详情允许/拒绝、空态、错误和返回；UiTable.spec.ts新增resize宽度刷新及卸载用例。最终专项5文件45项通过。扩大到ProjectManagement.spec.ts时统计报表预览“模拟数据”断言失败，涉及当前并行统计报表改动，未修改或隐藏该失败。
- 浏览器：真实Vue矩阵弹窗+隔离50行数据，在1280×600、1280×400、1680×950、900×600均验证白卡x20/y76、表格x40、白卡可纵滚至分页、表头随卡片滚走、表体无独立纵滚、头体列与可视宽度一致、横滚同步、姓名固定、搜索/筛选间距12px、页面无横向溢出。截图hr-portal/.tmp/matrix-drilldown-shared-surface-20261111.png已重采并查看，仅本地组件证据。
- 构建：最终npm --prefix hr-portal/frontend run build的vue-tsc与Vite通过（47.34s，既有VueUse PURE警告保留）；本轮文件diff-check通过。未commit、push或部署，并行后端/统计报表/色值token改动保留、不纳入本轮。

### 2026-11-18：CR-005-T04 后台校准分配详情

- 用户确认范围：依据本轮 REA DOM、接口和截图评估完成开发还原。入口为后台周期与项目→项目设置→流程设置→查看校准详情，保留当前节点 ID 与编辑中的流程配置；只读详情不保存配置、不生成或重算任务。关联 T04 的详情子项，未将整卡或 T06 总体验收勾选完成。
- UI：复用 UiFullScreenModal/UiPageHeader、UiSurface、UiTable、人员身份、选择器、工具栏、分页与安全 CSV 导出组件。新增校准详情组装、分组行、筛选、未分配人员名单与紧凑姓名列表组件；UiTable 仅新增可选 row 插槽，默认单元格行为保持。消费已有全局颜色、字体、间距与容器 token；44px 分组行、55px 人员行等使用领域局部尺寸，不修改全局表格基线。
- 只读接口：POST /api/v1/performance/projects/{project_id}/calibration-details，沿用 ProjectPayload、_can_manage_project、403/422；复用 calibration_preview 与 project_audience。返回阶段/规则来源、分配、被评估人工号及人员展示字段。草稿按当前配置和周期快照计算，启动后读取冻结分配和项目成员分类，排除 report-only。历史缺少 rule_sources 返回 null，前端按阶段展示；虚线上级缺数据返回 null，界面显示 --，不推造关系。
- 浏览器证据：实际 Vue 组件配合隔离的 407 人/25 校准人接口数据，实测头部56、摘要72、表头47、分组44、人员55px，首条人员行y240；筛选浮层348×238px；每次展开追加5人、筛选应用、未分配5人名单、搜索、返回及CSV内容通过。1280px、390px页面无横向溢出，宽表在表格内横滚。实现截图：[CR-005-T04-implemented-calibration-details-20261118.png](../ui-blueprints/CR-005-T04-implemented-calibration-details-20261118.png)，已查看；受控数据和文字头像不代表飞书真实人员或照片的像素比对。
- 前端验证：npm --prefix hr-portal/frontend exec -- vitest run --root hr-portal/frontend src/components/performance/PerformanceProjectFlowSettings.spec.ts src/components/ui/UiTable.spec.ts src/components/performance/PerformanceExportButton.spec.ts，3文件67项通过；npm --prefix hr-portal/frontend run build 的 vue-tsc 与 Vite 通过（49.62s），保留已有 VueUse PURE 注释警告。本轮文件 git diff --check 通过。
- 后端验证：backend 现有 .venv、PYTHONPATH 指向 backend，pytest tests/test_performance_projects.py -q -k calibration_details 为12 passed；扩大 -k "calibration or audience or report_only or evaluator_preview" 为180 passed、2 skipped。跳过项需要显式数据库验收开关和隔离库，不当作通过；已有 python_multipart 弃用警告保留。
- 验收限制：本地 Docker daemon 不可用，8000端口未监听，未完成真实登录→业务库→重新读取的端到端验收；无数据库迁移、无生产部署、无commit/push。+N 的飞书点击/悬浮行为、飞书原始导出格式及人员名单完整筛选面板未取得完整证据，本地采用姓名溢出提示、安全CSV及人员过滤，不宣称这些细节已逐像素验收。
- UI合规：已读 Spec012 ui-interaction/ui-implementation-guardrails；不涉及数仓、UCP或破坏性操作。未改变项目配置权限，不影响前台校准工作台、任务授权或结果修改流程。
- 2026-11-18 二维导出调整：按用户要求改为每位被评估人一行，依次导出工号、姓名、入职时间、公司级组织、一级部门、二级部门、三级部门、HRBP、校准规则，以及按阶段顺序动态增加的第一阶段校准人/第二阶段校准人等列。保留安全CSV下载组件、当前筛选和快照数据来源；无筛选时包含未分配人员，缺值为--，同阶段多人及重叠规则去重合并，规则注明阶段与编号；历史缺规则来源明确说明。详情DTO补充hire_date/company_org/department_2/department_3/hrbp_name，HRBP优先按同周期快照工号解析姓名，未引入迁移或实时花名册读取。前端PerformanceProjectFlowSettings/PerformanceExportButton两文件51项通过，后端calibration_details定向12项通过（保留python_multipart弃用警告），vue-tsc通过；覆盖三阶段、空阶段、未分配、重复分配、筛选、人员字段和启动后快照边界。浏览器验证页已无挂载组件，本轮未取得实际下载复验，不将自动化结果称为真实业务库端到端通过。
- 2026-11-18 页头定位复核：上一轮独立组件验收未携带项目设置父页样式。导入实际 PerformanceProjectSettingsPage 样式并复现嵌套 DOM 后，确认父页 `.project-settings-page :deep(.full-screen-modal-header)` 将校准详情及人员名单的共享页头一并改成 sticky，叠加全屏壳56px顶部预留，造成页头y56、摘要y112、表头y205。改为直接子级选择器 `.project-settings-page > :deep(.full-screen-modal-header)` 后，项目设置自身页头仍为sticky，嵌套详情/人员页恢复共享absolute定位：页头y0/h56、摘要y56、表头y149；人员页正文y56。未改全局页头组件或token。真实组件、实际父页CSS及隔离数据验收截图：[CR-005-T04-calibration-header-nested-fix-20261118.png](../ui-blueprints/CR-005-T04-calibration-header-nested-fix-20261118.png)，已查看；不是业务库全链路验收。本轮 vue-tsc --noEmit 通过，PerformanceProjectFlowSettings/UiFullScreenModal 两文件52项通过，git diff --check通过。
