# CR-025｜开发任务与验收证据

2026-12-17 · [方案](spec.md) / [交接](handoff.md) / [四入口](ui-interaction.md)。本地代码已实现，任务尚未完成发布验收，以下不勾选。验收以真实版本、权限、接口、数据库与页面重开一致为准。

## 任务与移植边界

共同前置：002 START_HERE、权限与数据模型、工作流、CR-011 评估参考、CR-014 校准、CR-016 成员筛选、CR-023 本人回避、011/012 交互及数据边界。复用原生权限、结果版本、审批审计与现有路由。不改飞书源、UCP、旧迁移、前端页面或年度配置。路径以下均相对 [backend](../../../../hr-portal/backend/)。共享文件按函数合并，不能整文件覆盖线上实现。

- [ ] **H01 评估与校准参考。** 输入：已授权当前任务、被评对象、历史开通 ID。`app/performance/projects_router.py` 的 `_task_performance_reference`、`_performance_reference_records`，`reference_detail_router.py` 的 `_reference_detail`，`calibration_workspace_service.py` 的 `filtered_analysis_scope`。给定同起始、半年先结束的有效结果，年度参考必须能看到并打开只读详情；同结束、未开通、他人任务、越权校准不能读取。用 `tests/test_performance_projects.py`、`test_performance_calibration_workspace.py` 验证。待整页和真实任务验证。
- [ ] **H02 归档权限和只读。** 依赖固定项目、周期标识，`app/performance/history_archive.py`、`navigation_service.py`、`management_scope.py`；`projects_router.py` 的 `_self_summary_task`、`read_my_project_results`、`_management_matrix_scope`、`_project_member_rows`、`_can_manage_project`、`_can_manage_project_like_overview`、`_resolve_project_data_scope`、`_report_project_scope`、`put_project_management_report_note`、`_build_review_overview`；`reconsideration_service.py`、`project_service.py`、`cycles_router.py`、`cycle_aggregate_dimensions.py`、`review_relations_router.py`。给定已开通成员、获批管理员或 HRBP，只能看各自允许范围；未开通、无管理权限、写操作及普通归档项目不得因本批放开。覆盖 `tests/test_performance_management_scope.py`、`test_performance_history_import.py`。待身份切换、成员筛选和报表真实数据联调。
- [ ] **H03 一次性迁移。** 依赖 H02 只读边界及原生七档。`scripts/import_performance_history.py`、`scripts/performance_history_forms.py`、`tests/test_performance_history_import.py`、`tests/test_performance_history_forms.py`。输入 CSV、权限 JSON、操作人、批次和公开确认；输出非明细摘要和原生记录。给定合成 407 人，按方案数量写入，可核验、同批重跑无新增；输入冲突、缺公开确认、审计失败、错批次和后续依赖须阻断。待正式结构演练、真实文件预检和审批。
- [ ] **H04 联合验收与发布。** 依赖 H01–H03。研发复查逐段差异和发布构建，HR 复核匹配、等级、授权及公开依据，验收人员走[四入口矩阵](ui-interaction.md)，运维依[交接](handoff.md)留存备份、批次、审计、对账与回退证据。发生越权、待办通知、源数据变化、对账不符或页面失败即停，不以本地通过替代生产验收。

## 本地结果（不得相加）

| 范围 | 结果与限制 |
|---|---|
| 当前开发工作树，迁移和表单 | 7 通过，1 个 `python_multipart` 弃用提醒。真实本地 PostgreSQL 15，随机独立 schema、现有 ORM 建相关表、使用 0321 快照锁触发器。合成 406 人源快照 + 1 人模拟实时花名册补齐，另有 HRBP 范围和不可见人。不是生产 610 人真实匹配。 |
| 数据写入和失败路径 | 407 成员、400 工作、400 自评、404 终评、1,204 完成、404 开通、无未完成任务、生命周期通知表 0。已测参数拒绝、注入审计失败后整批回滚、同批幂等、指纹及开通版本、无自评的结果读取、复议隐藏及拒绝、后续授权阻止回退、正确回退保留源项目、人员、HRBP 及两条审计。模拟花名册已注册实体列，未实测生产动态反射。 |
| 开发工作树扩展回归 | 首跑 1,851 通过、6 失败、6 跳过。周期维度额外查询所致 1 项已修复并单测通过；其余 5 项在 `auth_context.project_settings_context` 处失败，涉及邀请、入职时间、快照筛选、校准和周期头像的 HTTP 测试替身。本轮未改该鉴权逻辑，未宣称工作树全绿。最后的归档直链与无具名角色范围测试单跑通过。 |
| 生产提交的本地隔离副本 | 从 `git archive 1934963` 提取后端，按上述函数移入最小增量及专项测试，保留线上原有逻辑。最终十组 **1,875 通过、0 失败、6 跳过、1 个弃用提醒**（195.85 秒）。上述 5 项失败未复现。跳过为项目 5 项、周期 1 项，均需显式本地数据库验收或已迁移 PostgreSQL；本次专项 PostgreSQL 用例实际运行。没有直接连接生产，也不是已提交的发布分支。 |
| main `b31bc073` + CR-025 | 独立工作树逐段移入增量后重新跑十组，1,874 通过、4 失败、6 跳过、2 个警告（multipart 弃用、旧迁移转义）。专项 PostgreSQL 测试已运行。单独从未加 CR-025 的 `b31bc073` 导出后端，4 项均同样失败：邀请导入、入职时间、快照筛选、校准单规则 HTTP 测试的替身无法处理 `auth_context.py:509` 角色查询。没有更改鉴权或跳过失败项。主分支提交不代表四入口验收通过。 |
| 交接命令 | 4 个 Bash 片段经 Git Bash `-n` 语法检查；4 条只读聚合在隔离库 `verify` 事务实跑，按节点从题目选项还原档位，与方案逐档相同。未执行现场 Docker 命令。 |
| 浏览器 | [合成组件证据](H04-readonly-components.png)通过，未跑完整登录、四入口 E2E、生产镜像和前端构建。 |

## 复测入口

在后端目录使用项目虚拟环境。专项用例只允许独立本机临时 PostgreSQL（127.0.0.1，数据库 postgres，用户 cr025，允许创建临时 schema），通过安全环境提供 `CR025_TEST_PORT` 和 `CR025_TEST_PASSWORD`。不提供端口会跳过该用例；不要复用生产或业务库。Git Bash：

```bash
python -m scripts.import_performance_history --help
python -m pytest -q -rs tests/test_performance_{history_import,history_forms,projects,cycles,calibration_workspace,reference_detail,management_scope,auth_context,other_permission_settings,member_filters}.py --tb=short
```

## 未过门禁

- 无新增数据库版本，故没有本次 DDL 升降级。隔离空库重放旧迁移时遇到菜单种子、动态列前置条件，以及创建绩效项目时周期表不存在；未完成从空库升级至 0342，未改旧迁移或伪造版本。项目默认 schema 检查也拒绝了停在 0144 的库。上述 ORM 隔离用例不代表已通过完整迁移验收。下一步在已按正式链迁移的脱敏副本上补跑六项数据库验收及批次回退。
- 生产现状可能发生变化，需在实际待发分支重验，尤其防止将并行授权、导出或其他迁移夹入发布。真实 407 人匹配、授权名单、原始评语公开依据、数据备份、全链路页面、版本推送、部署、生产导入与验收均未完成。
