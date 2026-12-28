# B2-a 任务中心本地动作闭环 + B2-b 资料多选（本轮切片）交付说明

> 开工基线：NCM2 `6883466689e6a973165a077e322fc6e8938fb6c6`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`）。
> 交付提交：`eb06fae6af8e11da09aca11e85b6f662ae0ec76d`（已 push `origin/main`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停；生产授权挂账①未解除。
> 说明：本批为 B2 计划的连续施工切片。**B2-a 任务中心动作闭环完整落地**；**B2-b 本轮先落地资料列表真实多选**（复用既有批量写回链路）；NCM1 识别 / 命名引擎（作者署名提取、书名清理、简介清理、命名规则、版本标签、番外识别、文件名识别）与三作用域对照应用界面归入下一切片，见第六节未完成项。

## 一、开工基线与依据

- 开工前 `HEAD = origin/main = 6883466`，工作区干净；未回退任何已合入批次。
- 对照 NCM1 固定快照 `_tmp-ncm1-source-audit/source/novelcloud/`：
  - `ui/pages.py:3299 TasksPage`：取消任务 / 失败重试 / 查看详情 / 清理已结束 / 去待确认跳转，列表含「尝试」列；
  - `core/tasks.py:288 retry`、`:305 retry_many`：仅 FAILED / CANCELLED 可重排，受 `max_attempts` 约束；`:625` 在进入执行前 `attempts += 1`；`:437 list_tasks` / `:513,:600` 输出 `attempts`。
- 复用 NCM2 既有机制：任务仓储 / 调度器 / 状态机、审计前置意图闸门（`begin_intent → mark_started → complete_intent`）、`library/writer.py` 的 `preview_batch / apply_batch / undo` 批量写回、既有 `pending_service` 受控回写入口。
- 未另建绕过安全闸门的写入通道；所有写侧任务动作经既有准入与审计。

## 二、B2-a：任务中心本地动作闭环

### 2.1 服务层（`tasks/action_service.py`，新增薄编排层）

- `TaskActionService(repo, scheduler, *, audit=None)`：
  - **取消** `cancel(task_id)`：仅 `PENDING / QUEUED / RUNNING` 可取消；先置 `CANCEL_REQUESTED`（不等于已取消），经调度器 `request_cancel` 登记。
  - **失败重试** `retry_failed(task_id)`：**仅 `FAILED` 可重试**；`SUCCEEDED` 已提交成功副作用，拒绝重复执行（`TaskActionDeniedError`，无副作用）。重试以原 `task_type / params / context` 登记一条**新任务**并入队；旧失败记录保留为历史，不覆盖、不复活；新 context **剥离旧 `grant_id`**，不继承旧授权句柄。
  - **清理已结束** `clear_finished()` / **删除单条** `delete_record(task_id)`：仅删任务主表及其事件 / 日志 / 结果，**不删除书籍、正文文件或归档**；未完成 / 待恢复记录（`ACTIVE_STATUSES`）拒绝删除。
  - **详情** `detail(task_id)`：只读组装主记录 + 终态结果 + 事件 + 日志；消息 / 错误 / 摘要经既有 `security.audit_service.redact` 脱敏；输出含 `attempts` 尝试次数。
- **审计门禁 fail-closed**：审计服务未装配、意图未持久化（`handle.persisted` 假）、STARTED 未持久化（`mark_started` 假）→ 在任何副作用之前抛 `TaskActionDeniedError`；写库前阻断。闭环异常不掩盖业务结果，审计落 `pending_repair` 留痕。

### 2.2 仓储层（`tasks/repository.py`）

- 新增 `is_active_record(record)`：按 `ACTIVE_STATUSES` 判定未完成 / 待恢复。
- 新增 `delete_record(task_id)` / `clear_finished()`：先删子表（事件 / 日志 / 结果）并 `flush` 落盘，再删主表，避免外键约束在主表 DELETE 时仍命中子行；记录不存在抛 `TaskNotFoundError`。
- 新增 `bump_attempts(task_id)`：进入执行前尝试次数 +1，返回更新后次数。

### 2.3 调度器（`tasks/scheduler.py`）

- `_execute` 转入 `RUNNING` 后调用 `bump_attempts` 累计尝试次数；仅计数，不改变状态与副作用。并发上限、同类互斥、取消请求、异常落 FAILED 既有口径不变。

### 2.4 持久化补列（`tasks/models.py`、`db/database.py`）

- `TaskRecord` 新增 `attempts INTEGER DEFAULT 0 NOT NULL`。
- `_COLUMN_ADDITIONS["tasks"]` 登记补列迁移；`SCHEMA_VERSION` 17 → 18。既有旧库缺列由 `_migrate_column_additions` 逐条 `ALTER TABLE ADD COLUMN`，幂等、不写既有行、不清空数据；全新库由 `create_all` 直接建出。

### 2.5 界面（`ui/pages/tasks_page.py`、`ui/main_window.py`、`ui/trial_app.py`）

- 工具栏：详情 / 取消 / 重试 / 清理已结束，按所选行状态启停（可取消集 `pending/queued/running`，可重试集 `failed`）；未注入动作服务时按钮禁用，页面退化为只读。
- `TaskDetailDialog` 只读渲染事件 / 日志 / 终态结果 / 错误 / 尝试次数。
- 新增「去待确认」按钮，经 `goto_confirm` 信号由主窗口 `_goto_pending()` 切到待整理页（未装配待整理页时忽略）。
- 列表补「尝试」列；`TrialApplication` 暴露 `task_action` 句柄，`MainWindow` / `TasksPage` 透传。

### 2.6 与 NCM1 口径差异（明确记录）

- NCM1 重试**复用同一记录**（状态回 PENDING、`attempts` 累计在该记录上）；NCM2 既有重试模型为**登记新记录、旧失败记录保留为历史**。本批沿用 NCM2 既有新记录模型，`attempts` 为单条记录的进入执行次数；NCM1 `max_attempts` 上限口径本批未移植（NCM2 重试为新记录、指纹去重走既有 `submit` 链路）。
- NCM1 的「输入密码并继续」「用密码库全部试」压缩包密码续跑按钮属高风险后置专题，本批**未接入**。

## 三、B2-b（本轮切片）：资料列表真实多选

- `ui/pages/library_page.py`：选择模式由 `SingleSelection` 改为 `ExtendedSelection`；首列作为可勾选批量列，默认未勾选；`_checked_ids()` 读取勾选状态喂给「批量整理」信号；无勾选时回退当前行。
- 勾选结果复用既有 `writer.preview_batch / apply_batch / undo` 与主窗口 `_on_batch / _submit_batch / _batch_handler`（任务类型 `batch-metadata`，scope 白名单校验既有），**不另建写回通道**。
- 未改动批量预览 / 应用 / 撤销的准入、审计与事务口径。

## 四、安全边界与未削弱项

- 未接触 NCM1 正式数据库、正式资料目录；未执行任何真实云端操作；缤纷 S3 继续暂停。
- 未解除生产授权挂账①、`PolicyGate`、`ProtectedOperationEntry`、审计、fail-closed、试用根身份绑定；未借本批放宽任何写入守卫。
- 来源读取根放宽批次（commit `265ec41` / 指纹 `7d4cd6d`）继续暂停；其四项安全问题（外部来源身份边界、TOCTOU 检查后替换 / 导入期间修改、目录递归链接逃逸、失败分类落点）保留未解决，不得标记通过、不得用于生产。
- 未删除或覆盖现有试用数据；未改动已通过批次。

## 五、本批实际改动清单

### 5.1 新增源码

- `src/ncm2/tasks/action_service.py`：`TaskActionService`、`TaskActionDeniedError`。

### 5.2 修改源码

- `src/ncm2/tasks/models.py`：`TaskRecord.attempts` 列。
- `src/ncm2/tasks/repository.py`：`is_active_record / delete_record / clear_finished / _delete_children / bump_attempts`。
- `src/ncm2/tasks/scheduler.py`：执行进入前累计尝试次数。
- `src/ncm2/tasks/__init__.py`：导出 `TaskActionService / TaskActionDeniedError`。
- `src/ncm2/db/database.py`：`tasks.attempts` 补列迁移、版本 18。
- `src/ncm2/library/models.py`：`TaskView.attempts`（默认 0，向后兼容）。
- `src/ncm2/library/tasks_reader.py`：视图映射 `attempts`。
- `src/ncm2/ui/main_window.py`：`task_action` 透传、`goto_confirm → _goto_pending`。
- `src/ncm2/ui/pages/library_page.py`：扩展多选 + 勾选列。
- `src/ncm2/ui/pages/tasks_page.py`：动作工具栏、详情对话框、尝试列、去待确认信号。
- `src/ncm2/ui/trial_app.py`：装配并透传 `task_action`。

### 5.3 新增 / 修改测试

- `tests/test_b2_task_action.py`（新增 9 例）：取消开审计置 CANCEL_REQUESTED；重试登记新任务、旧记录保留、参数一致、不继承 grant_id；SUCCEEDED 拒绝重试无副作用；清理删终态保留 active；详情脱敏；审计缺失 fail-closed；执行进入累计 attempts；详情暴露 attempts；去待确认信号触发。
- `tests/test_b2_library_multiselect.py`（新增 3 例）：默认全不勾选；多选勾选 id 经批量信号发出；无勾选回退当前行。
- `tests/test_schema_migration.py`（新增 1 例）：旧库缺 `tasks.attempts` 列时 `create_all` 补列、旧行保留默认 0、版本推进到当前。

## 六、未完成事项与下一切片建议

1. **B2-b 识别 / 命名引擎（下一切片主项）**：按 NCM1 固定 SHA 逐文件取证迁入 `byline.py`（作者署名正则）、`naming.py`（清洗 / 版本标签 / 拼接）、`titleclean.py`（书名清理建议 + 风险分级）、`identify.py`（作者 / 书名 / 简介 / 番外 / 文件名识别，依赖 `cn_to_int` / `decode_mojibake` / `ParseResult` / `RuleStore classify`）；动手前先核对 NCM2 侧等价物是否齐备，不以模块名硬猜。识别结果先作为只读建议展示，用户勾选后才经既有 writer 写回；支持选中 / 全部 / 单包三作用域。
2. **原因细分枚举接线复核**：待整理原因九类归类在服务层 / UI 的完整接线深度待复核（B1 档 1 已落地归类，本批未改动）。
3. **完结扫描勾选回写与送入待整理**：完结扫描只读建议与受控回写入口已由 B1 档 2 落地；扫描结果勾选批量回写、送入待整理的界面闭环待在 B2-b 切片复核补齐。
4. **高风险后置（本批不排期）**：回收站 / 待删区 / 待删队列、一键定版 / 拆书 / 多卷合并 / 跨书撞名、清洗实写闭环与五级身份、云端上传 / 对账 / 账户、压缩包密码续跑、规则词典增删 / 导入导出 / ReDoS、CSV/JSON 导出、设置页、索引 / OPDS / 发布、设备同步、完整备份业务。

## 七、Windows 实机状态

- 当前环境仅 vm Linux 在线；本批全部测试在 Linux offscreen 完成，**未在 Windows 实机运行**。多选交互、文件锁、NTFS 长路径 / 大小写、原子替换语义在 Linux 验证后仍须 Windows 真机端到端验收，不得以 Linux offscreen 结果冒充 Windows 验收。
