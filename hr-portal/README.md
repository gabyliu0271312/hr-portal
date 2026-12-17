# HR 提效工具 — 权限管理与报表中台

> 单仓项目：FastAPI 后端 + Vue 3 前端 + PostgreSQL 15。一行 `docker compose up -d` 起来。

## 文档导航

| 文档                                                           | 内容                              |
| -------------------------------------------------------------- | --------------------------------- |
| [../specs/001-hr-permission-portal/spec.md](../specs/001-hr-permission-portal/spec.md)             | 功能规格（10 大类 FR + 7 用户故事）|
| [../specs/001-hr-permission-portal/plan.md](../specs/001-hr-permission-portal/plan.md)             | 实施计划与技术决策                |
| [../specs/001-hr-permission-portal/data-model.md](../specs/001-hr-permission-portal/data-model.md) | 数据库 schema                     |
| [../specs/001-hr-permission-portal/contracts/openapi-skeleton.md](../specs/001-hr-permission-portal/contracts/openapi-skeleton.md) | REST 接口骨架 |
| [../specs/001-hr-permission-portal/quickstart.md](../specs/001-hr-permission-portal/quickstart.md) | 部署手册（IT 小白可读）           |
| [../specs/001-hr-permission-portal/tasks.md](../specs/001-hr-permission-portal/tasks.md)           | 85 项实施任务清单                 |

## 快速开始

```bash
# 1. 复制并填写环境变量
cp .env.example .env

# 2. 启动
docker compose up -d

# 3. 验证
curl http://localhost:${FRONTEND_PORT:-8080}/api/v1/health
# 应返回 {"status":"ok",...}

# 开发环境如需从宿主机直接访问后端 /docs，显式叠加开发端口配置：
# docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
# 4. 打开前端
# 浏览器访问 http://localhost/
```

详细部署说明见 [quickstart.md](../specs/001-hr-permission-portal/quickstart.md)。

## API 暴露的生产更新

代码和 Compose 修改只在开发仓库完成、测试并推送，生产只拉取已发布版本后部署；不得在生产现场编辑源码、启动脚本或 Compose 文件。拉取前先检查当前分支及 `git status --short`，存在生产配置漂移时停止并核对，不使用强制覆盖或整份替换。

Nginx 已转发 `X-Forwarded-For`，后端必须通过 `FORWARDED_ALLOW_IPS` 仅信任实际代理地址。业务 IP 白名单仍填写调用方出口 IP，不填写 Nginx 容器 IP，也不使用 `*` 信任所有代理。

对于已运行的 Docker 部署，在拉取已发布版本后执行以下部署命令。代理地址由 Docker 元数据取得，通过本次 Compose 命令传入容器，不编辑生产 `.env` 或代码文件：

```bash
FRONTEND_CONTAINER="$(docker compose ps -q frontend)" &&
  test -n "$FRONTEND_CONTAINER" &&
  NGINX_IPS="$(docker inspect "$FRONTEND_CONTAINER" --format '{{range .NetworkSettings.Networks}}{{.IPAddress}},{{end}}')" &&
  NGINX_IPS="${NGINX_IPS%,}" &&
  test -n "$NGINX_IPS" &&
  FORWARDED_ALLOW_IPS="$NGINX_IPS" docker compose config --quiet &&
  FORWARDED_ALLOW_IPS="$NGINX_IPS" docker compose up -d --no-deps --no-build --force-recreate backend
```

以上命令仅重建后端容器，不重建前端或数据库、不切换镜像，后端启动仍执行既有迁移检查；适用于当前 `./backend:/app` 挂载源码的部署。未挂载源码的镜像部署应先构建或拉取对应发布镜像。

每次后端重新创建，都应使用该命令或由部署流水线注入同样的代理地址。前端重建后 IP 可能变化，需再次执行该命令刷新后端信任列表；只执行 `restart` 不会更新容器环境变量。不注入时默认仅信任 `127.0.0.1`，对外部代理头保持拒绝。

验证：后端容器中的 `FORWARDED_ALLOW_IPS` 等于当前 Nginx IP；调用方使用有效 AppID/AppSecret 拉取时，后端访问日志显示调用方真实 IP。开启 IP 白名单时，白名单内返回 200，非白名单或空白名单返回 403；关闭 IP 白名单时不限制来源 IP，但仍校验 AppID/AppSecret；错误凭证返回 401。不要将凭证粘贴到日志、工单或版本库。

### 服务器管理员：定位绩效校准请求

从浏览器网络面板的响应头取得 `X-Request-ID`。在服务器的 Compose 目录运行 `docker compose logs --timestamps --since 30m frontend backend | grep -F -- '<请求 UUID>'`（替换尖括号及内容）。Nginx 访问记录给出状态码和总秒数；后端的 `action` 标明业务操作，`stage_ms` 按毫秒拆分取锁、读取范围、读取结果、分布计算或提交等阶段。没有后端记录时，先核对时间窗、实例和网关状态，不能据此断言用户没有点击。

分布提示首次失败后重试，可用同一命令按 `operation_id` 查询后端：`first` 和 `retry` 共用操作编号，每次请求编号不同。浏览器控制台的 `request_trace` 只记录本地尝试，可区分超时、取消和过期响应，不上传。协助授权中的 `client_reported_index/size` 是客户端报告的项序号和批次大小，不代表写入数量；请求编号也不是业务审计或成功凭据。日志查询仅限服务器，不提供前端或 HTTP 查询入口。

## 数据库只读访问配置

数据库消费默认仅绑定本机 `127.0.0.1:5432`。要给外部 BI/SQL 客户端使用时，在 `.env` 设置：

```env
DB_PUBLIC_HOST=192.168.10.13
DB_PUBLIC_PORT=5432
```

重启数据库与后端后，系统生成的 JDBC/连接 URL 会使用该地址。每个数据库消费目标的“IP 白名单”开关开启时，会生成 PostgreSQL 账号级 `pg_hba.conf` 规则，仅白名单中的 IP 或 CIDR 可连接；开关关闭时不生成该目标的 IP 限制规则，但仍需数据库账号鉴权，并受网络端口、防火墙和安全组控制。每个只读账号默认最多 5 个并发连接，单条 SQL 和空闲事务默认 60 秒超时；PostgreSQL 会记录连接成功和断开日志，IT 可通过数据库容器日志或统一日志平台采集。服务器网络、端口放通、防火墙和安全组仍由 IT 统一管理。

## 服务器管理员：按条件查绩效审计（PostgreSQL 15）

请求是否到达、耗时多久，见上文「服务器管理员：定位绩效校准请求」。要核对谁在什么时间对哪个对象做了什么，用下面的审计查询；请求编号不是业务成功的凭据。普通正式提交的 `after_state.changed_field_ids` 只列变更字段标识，不记录评语；旧记录缺该键表示未记录，不代表没有变化。

绩效发送记录和标记完成记录不通过通用飞书通知查询接口提供。排查催办时，看 `feishu_notification_logs.result_snapshot` 中的 `delivery_state`，不要仅看作业或发送记录的 `status=success`。`blocked` 是未外发，`test_receiver` 是改投测试人，`failed` 是失败，`unknown` 是结果未确认；这些都不计入六小时去重。`accepted` 是飞书已受理，不代表员工已读。去重仍按任务判断；历史记录没有 `delivery_state` 时，只有正式接收人快照与成功结果匹配且有消息回执才计入，不回填历史。

沿用服务器现行轮转和审计保留策略，本次不设新的清理期限、不自动归档。上线前由运维核对 Docker 日志驱动、容量上限和可查时间窗。历史**回调运行日志**可能出现旧版的 `URL 验证成功 token=`：经批准后仅在受限终端以固定前缀做**计数**，不要回显匹配行、输入真实令牌或把日志传到外部。审计表里的凭据键筛查不能代替这一步。

仅在已批准的排查时间窗内，由服务器管理员通过堡垒机登录，在服务器本地使用 `psql -X -v ON_ERROR_STOP=1 'service=perf_audit_ro'`。`perf_audit_ro` 是示例服务名，须由 DBA 预配到核准库的本地 socket 或校验证书的 TLS 连接。用独立具名只读账号和受保护的认证文件（如权限 `0600` 的 passfile），不在命令、URL、工单中写密码。不要复用应用账号、超级用户、BI 账号，不开放新端口、前端、HTTP 或导出。

最小权限为目标库 `CONNECT`、目标 schema `USAGE` 和下列查询引用的审计列 `SELECT`；常规查询无需 `before_state`，凭据核查读取该列须另批。不得授予写入、DDL、表所有权或全库读权限。列授权不能隐藏 JSON 内的其他键：只能给已批准接触审计数据的管理员，不向业务角色授权。先核对 `\conninfo` 与 `\d+ public.performance_audit_events`；库、schema、列或不可变触发器不符就停止，不在现场补结构。

在同一 `psql` 会话粘贴以下示例，先改带时区的起止时间。可选条件留空表示不过滤，非空条件取交集；`actor_type` 和 `actor_ref`、`obj_type` 和 `obj_ref` 宜成对指定。工号保留前导零。`project_id` 是事件可证的数字 ID，不是项目编码；按项目编码可用 `obj_type=PERFORMANCE_PROJECT` 加对应 `obj_ref` 查直接对象事件。

```sql
\set t_from '2026-12-01 00:00:00+08'
\set t_to   '2026-12-02 00:00:00+08'
\set project_id ''
\set cycle_ref ''
\set event_kind ''
\set obj_type ''
\set obj_ref ''
\set actor_type ''
\set actor_ref ''
\set effective_no ''
\set target_no ''
\set cursor_at ''
\set cursor_id ''
\set page_size 50
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';
WITH audit AS (
  SELECT id, event_at, event_type, cycle_ref, subject_type, subject_ref, actor_type, actor_ref,
         CASE WHEN jsonb_typeof(after_state->'project_id') = 'number' THEN after_state->>'project_id'
              WHEN event_type = 'CALIBRATION_COMPLETED' AND subject_type = 'PERFORMANCE_PROJECT'
                   THEN subject_ref
              WHEN subject_type = 'PERFORMANCE_PROJECT' AND subject_ref = after_state->>'project_ref'
                   AND jsonb_typeof(after_state->'id') = 'number' THEN after_state->>'id' END AS project_id,
         CASE WHEN actor_type = 'PORTAL_USER' AND after_state #>> '{identity_switch,operator_user_id}' = actor_ref
                   THEN after_state #>> '{identity_switch,effective_employee_no}'
              WHEN subject_type = 'IDENTITY_SWITCH' AND event_type IN ('IDENTITY_SWITCH_STARTED','IDENTITY_SWITCH_ENDED')
                   THEN after_state->>'effective_employee_no'
              WHEN actor_type = 'EMPLOYEE' AND NOT (after_state ? 'identity_switch') THEN actor_ref END AS effective_no,
         CASE WHEN event_type IN ('PERFORMANCE_TASK_SUBMITTED','PERFORMANCE_TASK_DRAFT_SAVED',
                   'CALIBRATION_ADJUSTED','CALIBRATION_DRAFT_SAVED','CALIBRATION_DRAFT_DISCARDED',
                   'CALIBRATION_TASK_REVOKED','PROJECT_REVIEWEE_ADDED','PROJECT_REVIEWEE_REMOVED',
                   'REVIEWER_360_INVITED','REVIEWER_360_REVOKED','PERFORMANCE_RESULT_OPENED',
                   'PERFORMANCE_TASK_TRANSFERRED','PERFORMANCE_TASK_AUTHORIZED','PERFORMANCE_TASK_AUTHORIZATION_REVOKED',
                   'PERFORMANCE_TASK_REMINDER_REQUESTED','RESULT_PUBLICATION_TRANSFERRED') THEN employee_no END AS target_no
  FROM public.performance_audit_events
  WHERE event_at >= :'t_from'::timestamptz AND event_at < :'t_to'::timestamptz
)
SELECT id, event_at, event_type, project_id, cycle_ref, subject_type, subject_ref,
       actor_type, actor_ref, effective_no, target_no
FROM audit
WHERE (:'project_id' = '' OR project_id = :'project_id')
  AND (:'cycle_ref' = '' OR cycle_ref = :'cycle_ref')
  AND (:'event_kind' = '' OR event_type = :'event_kind')
  AND (:'obj_type' = '' OR subject_type = :'obj_type') AND (:'obj_ref' = '' OR subject_ref = :'obj_ref')
  AND (:'actor_type' = '' OR actor_type = :'actor_type') AND (:'actor_ref' = '' OR actor_ref = :'actor_ref')
  AND (:'effective_no' = '' OR effective_no = :'effective_no') AND (:'target_no' = '' OR target_no = :'target_no')
  AND ((:'cursor_at' = '' AND :'cursor_id' = '') OR (:'cursor_at' <> '' AND :'cursor_id' <> '' AND
       (event_at, id) < (NULLIF(:'cursor_at','')::timestamptz, NULLIF(:'cursor_id','')::bigint)))
ORDER BY event_at DESC, id DESC
LIMIT LEAST(200, GREATEST(1, :'page_size'::int));
```

下一页把上一页**最后一行完整的时间（含小数秒、时区）与 ID**设为两个游标，只重跑 `WITH … SELECT`，保持同一短事务及原筛选；查完立即 `ROLLBACK;`。不使用 `OFFSET`、`SELECT *`、`\copy` 或输出重定向。超时先缩小时间窗，不取消超时限制。

**如何读三类人员：**`actor_type/actor_ref` 是事件记录的操作者及其标识域（Portal 用户 ID、员工号、系统主体不能混用）；有可信切换记录时，这一对指实际 Portal 操作者。`effective_no` 是显式生效员工，非切换员工事件只沿用事件自己的员工主体，不反推 Portal 登录人。`target_no` 仅对写入点已确认的被操作员工事件取 `employee_no`；`IDENTITY_SWITCH_BUSINESS_WRITE` 是事务标记，不能把其工号当受影响员工，或按邻近时间与业务事件拼接。一个事件可能无项目、无单人对象或无法证明归属，均保留 NULL；带归属筛选的结果不是完整历史清单。查询不回显前后 JSON、答卷、理由、通知内容或凭据。

**凭据历史核查（单独批准、只数行）：**由 DBA 在同一受限终端、同样的只读短事务和超时下，用上述起止变量对 `before_state` / `after_state` 做键名筛查；不要输入任何真实凭据或搜索其值。以下只返回命中行数，不回显键值或原始记录：

```sql
SELECT count(*) AS possible_credential_rows
FROM public.performance_audit_events
WHERE event_at >= :'t_from'::timestamptz AND event_at < :'t_to'::timestamptz
  AND (before_state::text ~* '"(password|password_hash|session_token|access_token|refresh_token|token|secret|client_secret|app_secret|authorization)"[[:space:]]*:'
    OR after_state::text  ~* '"(password|password_hash|session_token|access_token|refresh_token|token|secret|client_secret|app_secret|authorization)"[[:space:]]*:');
```

计数按行不按键；占位、掩码也可能命中，零不证明未泄露（其他键、嵌入文本、备份与日志不在覆盖内）。只登记时间窗、条数与工单号。命中时停止扩大查询，通知安全负责人另批隔离核查、失效／轮换及备份影响评估，不截图、不粘贴样本。审计表是 **append-only**：迁移 `0171` 的触发器拒绝行级 UPDATE/DELETE；不以此代替数据库授权，不做 TRUNCATE、禁用触发器或回写历史。保留期限、法律保全、归档范围、加密访问及恢复验证均须数据负责人和安全负责人批准；未批准保持原状，不设自动清理。

## 项目结构

```
├─ backend/         FastAPI 后端
├─ frontend/        Vue 3 前端
├─ docker-compose.yml
├─ .env.example
└─ data/pg/         Postgres 数据卷（首次启动自动生成，已 gitignore）
```

## 当前实现状态

- [x] Phase 1 Setup（T001-T008）—— 项目骨架与一键启动
- [ ] Phase 2 Foundational —— 鉴权基础（待开发）
- [ ] Phase 3-7 —— 见 tasks.md