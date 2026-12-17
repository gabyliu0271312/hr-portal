# CR-025｜四入口交互与验收

沿用现有路由、布局和组件，未新增页面、交互流程或前端代码，无需新增蓝图。接口下列路径均相对 `/api/v1/performance`，复用原 DTO，不增加可绕过权限的历史查询接口。每行都要在待发布版本上以实际登录身份完成允许和拒绝测试，记录 HTTP 状态、脱敏响应、界面结果和刷新重开结果。

| 入口与身份 | 允许与预期 | 必测拒绝与边界 |
|---|---|---|
| `/performance/review`，有权评估目标的当前评估人 | 打开配置了绩效参考的年度任务 → 绩效信息 → 详情。`GET /tasks/{task_id}/performance-reference` 的 `records` 包含同为 1 月起始、6 月结束的已开通记录；详情 `/performance/review/reference-detail` 调同路径加 `/{opening_id}`，只读显示授权内容。 | 同结束、晚结束、未到开通时间、没有有效终评、任务对象不一致、本人及切换双重回避均不可见。替换任务或开通 ID 不得越权。 |
| `/performance/project-management`，获批项目管理员、HRBP 分别测试 | `GET /navigation` 按身份给周期；选择半年度，`GET /project-management/cycles/{cycle_id}/members`、`/project-management/statistics`、`/project-management/comparison` 按同一可见范围返回。年度成员列表按半年度历史评级筛选，核对筛选、分布及下钻一致。 | 未授权、超范围、不可见人、本人无数据。换管理身份或省略管理角色参数不得扩大范围。无终评者保留成员但不能当成 0 档。不得出现可用的增删成员、催办、改评、授权、再开通、导出或写备注操作，直调写接口仍拒绝。 |
| `/performance/review`，当前有效校准任务的校准人 | 在允许的校准阶段查看同一目标的绩效信息和详情，沿用任务参考接口，按校准人字段可见性显示，保留本期进行中信息。 | 管理身份不能冒充校准人，任务不可用、模板未配、目标越权、回避或已撤权时不得读取。不会产生历史校准任务或凭空获得历史分析权限。 |
| `/performance/workbench` → `/performance/review`，本人 | 由本人角色、项目成员、已生效开通共同控制。`GET /review/navigation` 及 `GET /workbench/projects/{project_id}/results`，结果 `regions` 用原生只读模板展示七项；无工作和自评者仅展示实际内容。年度和半年度同起始时在办周期优先。 | 未开通者不显示历史结果，直链 `404 RESULT_NOT_FOUND`。其他员工、非员工身份不可读他人内容。无填写、提交、复议按钮和新增待办；只读复议检查 `404 RECONSIDERATION_NOT_CONFIGURED` 应静默隐藏，不报加载失败。 |

统一状态：加载、空态、错误重试、键盘焦点和返回路径沿用原组件；无授权时不可用错误提示泄露内容。切换身份、项目或刷新后不能残留前一人的数据。若实际前端仍渲染可操作按钮、访问错误或状态错误，阻断发布，按原组件修复后复测。

## 现有证据与限制

[H04 Chrome 组件实测截图](H04-readonly-components.png)：本地 Vite + 真实 Chrome，合成历史摘要验证详情链接，隔离 PostgreSQL 投影验证三个 `PerformanceTemplateRenderer` 无可编辑控件，包含七项与换行。截图上方摘要和下方模板是两个独立样例，不用于上下文或等级一致性验收。热更新 WebSocket 被隔离策略阻止，未影响 DOM 断言。**没有完成真实登录、整页路由跳转、四入口 API 联调、身份切换和重开验收，不得用此图替代。**
