# 变更记录

用于记录已存在功能的跨功能调整、范围变更和不值得建立完整功能目录的小型需求。

命名格式：`CR-xxx-short-name/`。

每条变更至少说明：背景、影响范围、原行为、新行为、兼容性、测试要求、关联功能和验收结果。

- [CR-025 半年度历史绩效导入](CR-025-history-import/spec.md)：407 人、四入口、独立锁定快照和只读归档。[发布与导入交接](CR-025-history-import/handoff.md) · [开发与验证](CR-025-history-import/atomic-tasks.md) · [交互验收](CR-025-history-import/ui-interaction.md)。本地隔离验证，待完整验收；未部署、未导入生产。

- [CR-023 创梦绩效本人永久回避](CR-023-permanent-self-exclusion/spec.md)：管理与评价全角色、全周期回避，切换身份双重回避，校准按阶段排除自配对。[开发任务](CR-023-permanent-self-exclusion/atomic-tasks.md) · [交互约束](CR-023-permanent-self-exclusion/ui-interaction.md)。15 张任务卡本地隔离验收通过，未发布。

- [CR-022 创梦绩效飞书独立入口](CR-022-feishu-employee-entry.md)：全员独立登录与绩效通知；左上角仅显示可登录的应用，原 Portal 入口不变。本地真实浏览器/API/PostgreSQL 切换已验证，未部署。
- [CR-019 真实异步项目启动](CR-019-asynchronous-project-start/spec.md)：DOM共享确认弹窗、动态节点提示、STARTING持久任务/原子提交/恢复及保存校验已实现；定向后端1543项、前端97项、构建/UI检查与真实Vue截图通过；真实PostgreSQL迁移、并发和整链API未验收，未部署。
- [CR-018 筛选条件顺序与默认条件设置](CR-018-default-filter-condition-settings.md)：照搬飞书 32 键目录，弹窗/保存/回读/摘要及成员高级筛选消费已实现；定向前后端测试通过，真实 PostgreSQL 迁移与部署未执行，未勾选。
- [CR-016 周期成员高级筛选](CR-016-cycle-member-filters.md)：动态候选、列表/导出真实条件及权限快照保护已接入；本地前端88项、后端1295项及完整构建通过（后端另5 skipped）。未支持无安全数据源字段，整体未勾选、未部署。
- [CR-015 工作台公告与按周期知悉](CR-015-workbench-announcements.md)：角色多选与服务端可见性、中英文正文/图片、示例hover及按员工/公告/周期知悉已实现；前后端定向回归、实际Vue受控API页面验收通过，真实PostgreSQL迁移/并发阻塞，未部署。
- [CR-014 多项目校准任务工作区](CR-014-calibration-task-workspace.md)：首页、范围hover、全屏与任务级完成已实现；联合回归、构建、实际Vue页面验收通过，真实PostgreSQL迁移／并发阻塞，未发布。
- [CR-013 编辑限制与校准增量维护](CR-013-edit-policy-alignment.md)：代码、定向回归和构建完成；隔离数据库迁移/并发及真实浏览器全链路验收待完成，未发布。