# CR-025｜发布与导入交接

**本次仅按要求提交到 main；完整业务验收未通过，未部署、未写入生产。** 提交基线为 `b31bc073`，与上次生产版本不同，不能直接将 main 的全部差异作为本次生产更新。 先看[基线与规则](spec.md)、[验证缺口](atomic-tasks.md)。下列命令是后续实施指引，不是生产授权。代码发布、真实数据预检、正式开通和回退各自经批准后执行；不得串成无人复核的一键任务。

## 1. 先隔离发布范围

1. 在开发环境重新核对现场版本、分支和数据库版本。上次线上为 `1934963 / 0342_perf_grade_column`，本地 `commit/performance-loading` 的 HEAD 为 `a87feded`，还有大量并行修改和未跟踪文件。**不要整体发布本地工作树、整文件覆盖线上或将当前分支与线上直接做全量回退。** 从实际发布基线建立独立开发分支，按[任务卡文件和函数清单](atomic-tasks.md)只移入本次增量，审查差异，走版本推送和标准发布。临时验证副本不是发布包。
2. 特别检查 `projects_router.py`：保留生产成员分页、`include_progress`、`filter_keys`、导出、360 和查询优化，只在原成员操作判定叠加历史只读。`cycles_router.py` 不顺带调整 `project_settings_context`。`cycle_aggregate_dimensions.py`、`review_relations_router.py` 在本地可能显示未跟踪，但生产提交已有，分别核对原文件，仅加写保护，不能删文件。`calibration_workspace_service.py` 只移入历史日期筛选和排序。新增脚本、共享判断和测试均须纳入版本，核对镜像内 `scripts` 可用。
3. 本次没有 DDL。不要把并行的 `0343_master_field_relations` 带入本次，不运行未经审批的 `upgrade head`、降级或旧迁移修补。先在与实际生产结构一致的脱敏环境，使用待发镜像完成导入、[四入口真实登录和权限测试](ui-interaction.md)、核验、回退及重导。没有通过不要合入 main 或发布。复查批次以外的旧项目功能及同起始时间的其他参考周期。
4. 发布获批后，按原部署流程更新后端并检查健康状态；确认运行版本、容器文件及数据库版本，不在生产现场粘贴或修改 Python 源码。导入前记录独立备份和恢复演练凭据，冻结本批配置及文件，避开年度项目成员调整窗口。再次核对源周期 21、项目 53/55、快照 19 和已有开通数；与基线不同先解释，不能为了过校验改生产数据。

## 2. 准备两份受控文件

- 数据负责人从方案所列飞书视图导出完整 UTF-8 CSV（可带 BOM，逗号分隔，换行评语按标准 CSV 引号转义）。列顺序不限，列名必须精确：`工号,姓名,绩效周期,重点工作,自评-绩效等级,自评-做得好的,自评-待改进的,终评-绩效等级,终评-做得好的,终评-待改进的`。允许附带全空的 `员工,直属上级,HRBP`。工号不可数值化；禁止用表格工具重存导致补零丢失、公式求值或评语截断。导出若为 xlsx 不可只改后缀。
- 权限负责人另备 UTF-8 JSON，结构 `{"admins":[],"hrbps":[]}`，仅这两个键，数组元素都是审批通过的工号字符串。空名单只能预检。项目管理员可看整个项目中未被回避的人员（最多 50 名管理员）；HRBP 须在年度周期有已配置的非空范围。逐个复核这些范围应用于半年度 407 人后的可见人员、不可见人员和角色实际 `data-view` 权限，不以预检名单人数代替权限验收。不得照搬测试项目管理员。
- 评语公开证明、权限审批、真实操作人和批次值留在受控变更单。文件仅限执行人可读、放在仓库外；CSV 走 stdin，不传聊天或日志。下例 `CSV` 与 `ACCESS` 是宿主机路径，`remote` 是后端容器中新建的临时目录。操作结束只清理本次临时副本，原件按敏感数据留存制度处理。

## 3. 只读预检（先做，人工复核后停止）

在经批准的 Linux 主机 Bash 中先设置 `CSV`、`ACCESS` 为上面两份文件的绝对路径。下列函数供同一会话复用，临时目录仅用于权限文件；数据库预检只读。不要开启 `set -x`。

```bash
cd /opt/hr-portal/hr-portal || exit 1
git rev-parse --short HEAD
docker compose ps
docker compose exec -T backend python -m scripts.import_performance_history --help
run_h1() (
  set -eu
  test -r "${CSV:?请输入受控 CSV 路径}" && test -r "${ACCESS:?请输入权限 JSON 路径}" || exit 1
  remote=$(docker compose exec -T backend mktemp -d /tmp/cr025.XXXXXXXX)
  [[ "$remote" == /tmp/cr025.???????? ]] || exit 1
  trap 'docker compose exec -T backend rm -f -- "$remote/access.json"; docker compose exec -T backend rmdir -- "$remote"' EXIT
  docker compose cp "$ACCESS" "backend:$remote/access.json"
  docker compose exec -T backend python -m scripts.import_performance_history "$@" --access "$remote/access.json" < "$CSV"
)
run_h1 preflight
```

核对 `status=preview`、`matched + fallback = 407`、名单人数和两组分档。`fallback` 表示从实时花名册补齐的人数，非错误；由 HR 在受控环境复核补齐人员身份和组织。保存完整 `batch` 值和文件校验信息。若出现 `already_imported`，转只读核验，不重复开通。脚本不输出人员明细，来源有冲突时由有权人员在受控环境核对；不跳过、不删行凑数、不手工放宽档位校验。数据、来源或审批名单变更须重新预检、审批。

## 4. 经单独批准写入并复核

**仅当授权范围和完整评语对本人公开均确认，且恢复条件具备时才执行。** `ACTOR` 是可追溯的真实操作标识（最长 64 字符），`BATCH` 必须来自已审批的本次预检，不是文件名或任意说明。CLI 参数是审计信息，不代替主机访问控制和审批。会话已断开时先重做第 3 节。

```bash
run_h1 apply --actor "${ACTOR:?缺少操作标识}" --confirm "${BATCH:?缺少已审批批次}" --publication-approved
```

无论返回 `imported`、`already_imported`，还是终端断线、提交状态不明，都先独立核验，不能盲目重跑。核验不需要源文件：

```bash
cd /opt/hr-portal/hr-portal || exit 1
docker compose exec -T backend python -m scripts.import_performance_history verify
```

比对 `verified`、`batch`、`project_id`、`inventory` 和导入审计。再通过获准的只读 SQL 会话做独立聚合，不输出原文、工号或姓名：

```sql
BEGIN READ ONLY;
SELECT p.id, p.status, p.evaluated_count,
       (SELECT count(*) FROM performance_result_openings o WHERE o.project_id=p.id) AS openings,
       (SELECT count(*) FROM performance_node_tasks t WHERE t.project_id=p.id AND t.status <> 'completed') AS other_tasks
FROM performance_projects p WHERE p.id IN (53,55) OR p.project_ref='history:2026:h1';
SELECT count(*) AS source_people FROM performance_authorization_snapshot_people WHERE snapshot_id=19;
SELECT n.node_id, opt.item->>'code' AS grade, count(*) AS total
FROM performance_node_tasks t JOIN performance_project_node_snapshots n ON n.id=t.node_snapshot_id
LEFT JOIN LATERAL jsonb_array_elements(n.config #> '{template,content,0,items,0,options}') AS opt(item)
  ON opt.item->>'id'=t.answers->>(n.node_id || '_rating')
WHERE t.cycle_ref='cycle:history:2026:h1' GROUP BY 1,2 ORDER BY 1,2;
SELECT event_type, count(*) FROM performance_audit_events
WHERE cycle_ref='cycle:history:2026:h1' GROUP BY 1;
ROLLBACK;
```

对账标准：归档 407 人；work 400（等级空）、self 400、final 404 且两者无空档位，逐档与[基线](spec.md)一致；1,204 条完成，其他状态 0，开通 404。确认 7 位缺自评仍有正常结果，3 位缺终评未开通。检查任务与消息日志，本批新增待办、催办、开通推送、复议、校准均为 0；年度数据和开通版本与执行前一致。角色页面计数要扣除本人及权限范围外人员，不能用管理员页面必须显示 407 来放宽权限。复测四入口、刷新重开，记录版本、批次、对账、审批、验收人和时间，不留敏感截图。

## 5. 停止与回退

预检失败、超时、锁冲突、身份不确定或授权差异均先停。写事务异常应整体回滚，连接中断先 `verify` 和查审计。若发现越权或错误公开，立即按事故流程隔离受影响访问、保留证据并报告；回退无法收回已读内容。不要仅撤代码而让开通数据继续存在。

**只有回退另获批准，且已复核批次与所有后续依赖时**，用含迁移模块的版本执行：

```bash
cd /opt/hr-portal/hr-portal || exit 1
docker compose exec -T backend python -m scripts.import_performance_history rollback --actor "${ACTOR:?缺少操作标识}" --confirm "${BATCH:?缺少原导入批次}"
```

成功应返回 `rolled_back`；再次核验应提示未找到本批，重跑上面的只读 SQL 确认目标消失、来源未变、导入和回退审计均保留。若有数据漂移、其他授权、复议、人员组、项目经理、备注等后续数据，工具拒绝自动删除；转人工评审，不删除依赖或审计来强行回退，不降级数据库。重导需要重新预检及批准。
