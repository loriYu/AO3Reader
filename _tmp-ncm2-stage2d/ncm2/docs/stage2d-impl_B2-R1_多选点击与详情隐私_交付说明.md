# B2-R1 资料多选点击冲突 + 任务详情隐私脱敏 · 交付说明

> 开工基线：NCM2 `911dfa322375184b24ed52293b7300b4ab0dd051`（B2 台账提交，已 push `origin/main`）。
> 交付提交：`0119c4840ef9109b854c55d6eb004b15480eff5b`（已 push `origin/main`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停；生产授权挂账①未解除。
> 范围：仅按复核结论做两项定点修复，不重新规划、不扩大范围；不重做 B2-a / B2-b 已通过能力。

## 一、复核结论与两项缺陷

1. **资料多选点击冲突**：`library_page.py` 的 `table.itemClicked` 接 `_on_item_clicked`，首列同时承担复选框功能；原实现无条件按 book_id 发 `book_selected`，导致点勾选也跳详情。
2. **任务详情隐私展示不完整**：任务列表已走 `PresentationController` 脱敏，但 `TaskDetailDialog` 未完整复用同一套呈现规则；任务名 / 说明 / 事件 / 日志 / 错误 / 摘要与 `result.detail` 嵌套结构直接展示原始内容。

## 二、修复对照与源码位置

### 2.1 多选点击守卫（`src/ncm2/ui/pages/library_page.py`）

- `_on_item_clicked(item)`：
  - `item is None` 直接返回（空守卫）。
  - `self.table.column(item) == 0`（首列勾选列）直接 `return`：只改变勾选状态，**不触发 `book_selected`、不开详情**。
  - 其余内容列点击仍按既有行为取 `_ROLE_BOOK_ID` 并 `emit(book_selected)`，打开详情。
- 勾选状态存于各行首列 item 的 `checkState`，`ExtendedSelection` 切换焦点不改动 `checkState`；`_checked_ids()` 遍历首列 checkState 收集真实勾选。
- 批量整理 `_on_batch()` 仍先取 `_checked_ids()`，无勾选回退当前行；批量预览 / 应用 / 撤销继续复用既有 `library/writer.py` 的 `preview_batch / apply_batch / undo` 链路，未另建绕过安全闸门的写入通道。

### 2.2 详情隐私呈现（`src/ncm2/ui/pages/tasks_page.py`）

- 模块级 `_mask_node(pres, value)`：递归脱敏展示副本。
  - 控制器为 `None` 或隐私关闭 → 原样返回；
  - dict 保键、逐值递归；list 逐元素递归；str 走 `pres.mask_label`；非字符串原样保留。
- `TaskDetailDialog` 新增 `presentation` 入参；新增 `_label / _error / _summary` 三个呈现方法，分别转发 `pres.mask_label / error_text / summary`，未注入控制器时退化为原值字符串。
- `_render(detail)`：
  - 任务名、说明、事件消息、日志消息 → `mask_label`；
  - 错误消息 → `error_text`；结果摘要 → `summary`；
  - `result.detail` 经 `_mask_node` 递归脱敏后以缩进 JSON 渲染；
  - 仅变换交给界面的副本，**不回写数据库原始记录**。
- `_show_detail` 构造对话框时传入 `presentation=self._pres`；对话框每次打开新建，重开时读取最新隐私开关状态。

### 2.3 服务层明细递归脱敏（`src/ncm2/tasks/action_service.py`）

- 新增静态 `_redact_node(value)`：dict / list / 字符串叶子递归，字符串叶子过既有 `security.audit_service.redact`（凭据键值对 / 邮箱 / 令牌 → `<redacted>`），非字符串原样保留。
- `detail["result"]["detail"]` 由透传原始 JSON 改为经 `_redact_node` 处理；只变换交付给界面的副本，不写回 DB。

## 三、最小改动范围

- 修改：`tasks/action_service.py`、`ui/pages/library_page.py`、`ui/pages/tasks_page.py`。
- 新增测试：`tests/test_b2_r1_detail_privacy.py`；扩充 `tests/test_b2_library_multiselect.py` 4 例。
- 未改：任务状态机、调度器并发互斥、仓储删除 / 清理 / 重试入队、审计 fail-closed 闸门、`writer` 批量写回、准入与授权链路。
- 未新增绕过安全机制的写入通道；未改其他已通过批次。

## 四、测试证据

- 定向回归：`test_b2_task_action.py + test_b2_r1_detail_privacy.py + test_b2_library_multiselect.py + test_schema_migration.py` = **35 passed**；加 `test_scheduler.py` = **44 passed**。
- 全量回归：**1854 passed, 2 skipped, 0 failed**（444.81s）。
- R1 新增 11 例（多选 7 含新增 4、详情隐私 4）；覆盖：复选框点击不开详情、内容格开详情、焦点切换不丢勾选、批量提交真实集合、隐私开启不泄露任务名/错误/事件/日志/嵌套明细、隐私关闭正常展示、库原始记录未改写、开关切换后重开生效。
- 既有 flake `test_scheduler.py::test_concurrent_limit_one`：隔离单跑 3 次 2 过 1 失败（等待窗内 B 未终态），全量本轮通过；判定为既有并发时序抖动，非本批改动引入，详见测试记录第三节。

## 五、未实测与未完成项

- **Windows 实机未实测**：本机仅 Linux 离屏 offscreen；Windows 真实打包版端到端验收、隐私开关在原生窗口的交互表现待实机复测。
- B2-b 延后切片（本轮 R1 不排期）：NCM1 作者署名提取 / 书名清理 / 简介清理 / 命名规则 / 版本标签 / 番外识别 / 文件名识别引擎，选中 / 全部 / 单包三作用域对照应用界面，待整理原因细分接线复核，完结扫描勾选批量回写 UI。
- 暂停批次：来源读取根放宽继续暂停，四项安全问题（外部来源身份边界、TOCTOU 检查后替换 / 导入期间修改、目录递归链接逃逸、失败分类落点）保留未解决，不得用于生产。

## 六、安全边界

- 未接触 NCM1 正式数据库、正式资料目录；未执行正式云端操作；缤纷 S3 继续暂停。
- 未解除生产授权挂账①、PolicyGate、ProtectedOperationEntry、审计、fail-closed、试用根身份绑定。
- 未删除或覆盖现有试用数据；未重做已通过批次；未启动下一批。

## 七、交付留证

- 代码提交：`0119c4840ef9109b854c55d6eb004b15480eff5b`。
- Raw 指纹核验：见 `stage2d-impl_B2-R1_多选点击与详情隐私_Raw指纹核验记录.md`（5 文件 HTTP 200、字节与 SHA-256 逐字节一致）。
- 测试记录：见 `stage2d-impl_B2-R1_多选点击与详情隐私_测试记录.txt`。
