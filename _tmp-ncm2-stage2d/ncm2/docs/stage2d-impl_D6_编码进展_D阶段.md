# NCM 2.0 · D6-D 编码进展记录（待独立复核，未交付验收）

> 状态：**D6-D 经独立复核，主体实现通过；末轮（第三轮）仅修两个尚未脱敏的 UI 显示出口
> （来源平台下拉框、搜索框已输入内容），编码 + 定向测试 + 分组回归完成，待 ChatGPT 最终
> 独立复核**。本记录不代表 D6 整体验收通过；在独立复核批准前，不进入 D6 后续阶段。
>
> 历史轮次：首轮三态 / 脱敏；第二轮异常 / 原因旁路与隐私开关入口；本轮（末轮）平台下拉
> 与搜索框显示脱敏。各轮均不重做三态准入、不扩大 D6-D 范围。
>
> **生产模式来源边界（延续挂账①，未越界）**：生产装配链 `ui/context.py` 仍以固定
> `SecurityContext(mode="local", ...)` 装配，未创建 / 注入 `ModeRegistry`；`ui/app.py`
> 构造 `GrantedTaskService` 未传 `mode_registry`，也未向 `MainWindow` 注入
> `PresentationController`。本轮不编造真实 HOME/OFFICE 模式来源，不把固定 local 当成
> 已接通统一上下文；依赖尚未开放来源的 UI 状态按「闸门未装配」降级保持现状（见第三节），
> 不伪造准入结论。
>
> 红线遵守：不重做 D5 授权模型；不改 ONCE / max_uses=1；不改 D6-A 审计持久化门禁；
> 不改 D6-B 版本栅栏与并发定序；不改 D6-C 二次确认凭证 / 防重放 / 模式代际绑定；不改
> PolicyGate 安全策略；不销账 D5 十项挂账；不接真实云盘、不写正式库、不触碰缤纷云；不执行
> 正式资料迁移 / 上传 / 删除 / 覆盖；不新增完整 UI 设计阶段，不扩大为全面 UI 重构。

## 一、本轮改动文件清单

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/ui/presentation.py` | 新增模块 | 呈现层最小接线：准入三态 → 入口呈现态映射 + 隐私脱敏纯函数 + `PresentationController` |
| `src/ncm2/ui/main_window.py` | 增量修改 | 构造接收可选 `presentation`；向四个页面 / 两个对话框透传；`set_privacy_mode()` 统一刷新 |
| `src/ncm2/ui/pages/library_page.py` | 增量修改 | 列表行 / tooltip / 统计脱敏；编辑 / 批量按钮按准入结论设可见 / 可用 |
| `src/ncm2/ui/pages/detail_page.py` | 增量修改 | 详情字段脱敏；编辑按钮按准入结论设可见 / 可用 |
| `src/ncm2/ui/pages/tasks_page.py` | 增量修改 | 任务名 / 结果摘要 / 错误信息 / 统计脱敏（只读页，无操作入口） |
| `src/ncm2/ui/pages/records_page.py` | 增量修改 | 资料列 / 变更摘要 / 撤销确认弹窗文案脱敏；撤销按钮按准入结论设可见 / 可用；统计脱敏 |
| `src/ncm2/ui/dialogs.py` | 增量修改 | 编辑对话框预览差异行、批量对话框顶部计数与预览行脱敏 |
| `tests/test_d6_d_ui_presentation.py` | 新增测试 | D6-D 定向 13 例（三态 + fail-closed + 闸门未装配 + 隐私多入口 + 切换一致性） |

未改动（核对确认）：`src/ncm2/security/**`（策略矩阵 / 闸门 / 上下文提供者 / 授权 /
确认凭证 / 入口执行层）、`src/ncm2/library/**`（reader / writer / models / seed）、
`src/ncm2/tasks/**`（编排 / 仓库 / 调度）、数据库迁移与表结构。

## 二、三态 visibility 真实接线位置（D-1）

### 2.1 呈现态枚举与映射（`presentation.py`）

- 入口呈现态四档：`ENTRY_ENABLED`（可见可操作）/ `ENTRY_DISABLED`（可见禁用）/
  `ENTRY_HIDDEN`（隐藏不可见且不可操作）/ `ENTRY_UNAVAILABLE`（闸门未装配，保持现状）。
- `evaluate_entry(decision)`（`presentation.py:46`）只读安全层 `PolicyDecision`：
  - `decision is None`（决策不可取得 / 上下文不可用 / 解析失败）→ `ENTRY_DISABLED`（fail-closed）；
  - `DENIED` / `is_denied` → `ENTRY_HIDDEN`；
  - `RESTRICTED` → `ENTRY_DISABLED`（受控不放行，可见但禁用，不转允许）；
  - `allowed` 且 `ALLOWED` → `ENTRY_ENABLED`；
  - 其余保守 `ENTRY_DISABLED`。
- `is_entry_enabled(state)` / `is_entry_visible(state)`：仅 `enabled` 可操作；`hidden` 不可见。

### 2.2 控制器（`PresentationController`）

- `decide(...)`（`presentation.py:103`）：闸门已装配时直接调 `PolicyGate.decide()`，不接收
  调用方传入的模式 / 授权覆盖参数；闸门未装配返回 `None`。
- `entry_state(...)`（`presentation.py:124`）：闸门未装配 → `ENTRY_UNAVAILABLE`；已装配 →
  经 `evaluate_entry` 映射。
- 准入动作 / 类别 / 范围在页面接线处显式标注：本地元数据写入口对应
  `Action.METADATA_WRITE` / `Category.LOCAL`；单条 `Scope.SINGLE`，批量 `Scope.SELECTED`，
  撤销 `Scope.SINGLE`。

### 2.3 页面入口接线（真实控件，非颜色 / 文案降级）

| 页面 | 控件 | 接线位置 | 准入动作 |
| --- | --- | --- | --- |
| `library_page.py` | `edit_btn`（编辑选中） | `_apply_entry_states()` `:233` | METADATA_WRITE / LOCAL / SINGLE |
| `library_page.py` | `batch_btn`（批量整理） | `_apply_entry_states()` `:239` | METADATA_WRITE / LOCAL / SELECTED |
| `detail_page.py` | `edit_btn`（编辑信息） | `_apply_entry_states()` `:55` | METADATA_WRITE / LOCAL / SINGLE |
| `records_page.py` | `undo_btn`（撤销选中记录） | `_apply_entry_states()` `:89` | METADATA_WRITE / LOCAL / SINGLE |

- 入口辅助 `_apply_entry(button, state)`（`library_page.py:45`）：`unavailable` 直接返回保持
  现状；否则按 `is_entry_visible` / `is_entry_enabled` 设 `setVisible` / `setEnabled`。
- **诚实边界（控件覆盖范围）**：本批 UI 现有操作入口均为本地元数据写（`METADATA_WRITE`，
  HOME / OFFICE 矩阵均 ALLOWED）；`RESTRICTED`（OFFICE `LOCAL_DESTRUCTIVE` / OFFICE
  `CLOUD_READ` / HOME `CLOUD_DELETE`）与 `DENIED`（OFFICE 云端写 / 下载）动作在现有 UI
  无对应控件。三态到 `disabled` / `hidden` 的映射由控制器层测试覆盖（见第四节）；UI 层覆盖
  `enabled` 与 fail-closed 两种真实按钮联动。未开放的远端适配器动作不在本轮补 UI 入口。

## 三、失败关闭（fail-closed）与闸门未装配降级

- **上下文不可用**：`LocalModeProvider(available=False)` 时闸门决策为拒绝结论，入口呈现态
  非 `enabled`，真实按钮不可用（定向测试 `test_context_unavailable_fail_closed`）。
- **决策缺失 / 解析失败**：`evaluate_entry(None)` → `disabled`，不被当作「无需核验」放行。
- **闸门未装配（挂账①）**：`PresentationController(gate=None)` → `entry_state` 返回
  `unavailable`，页面入口辅助直接返回、不额外禁用既有本地浏览 / 编辑入口。这是已知依赖降级：
  真实 HOME/OFFICE 统一上下文提供者开放后，由 `app.py` 注入可信 `PolicyGate`；在此之前 UI
  不伪造准入结论，最终准入仍以执行层 D5 / D6-C 当场核验兜底。
- 未在 UI 层自行推导权限：所有启用 / 禁用 / 隐藏判定均来自控制器调用闸门所得决策；UI 不把
  受限状态转换成允许。

## 四、隐私显示模式覆盖的 UI 入口（D-2）

### 4.1 脱敏口径（`presentation.py`）

| 方法 | 隐私开启占位 | 覆盖字段 |
| --- | --- | --- |
| `title()` | 资料条目 | 标题 |
| `author()` | 作者隐藏 | 作者 |
| `series()` | 系列隐藏 | 系列 |
| `tags()` | 标签隐藏 | 标签 |
| `summary()` | 简介隐藏 | 简介 |
| `platform()` | 来源隐藏 | 来源平台 |
| `mask_label()` | 资料整理任务 | 任务名 / 记录名等含书名或 book_id 的标签 |
| `change_summary()` | 变更详情已隐藏 | 变更前后值摘要 |
| `stat_line()` | 资料若干 | 列表 / 任务 / 记录 / 批量预览计数 |

### 4.2 多入口覆盖清单

- **资料列表**（`library_page.py`）：标准行标题 / 作者、紧凑行作者 / 系列 / 平台、**tooltip
  （紧凑行旁路）**、统计计数；隐私开启后完结状态 / 分级一并隐藏。
- **详情页**（`detail_page.py`）：标题 / 作者 / 系列 / 平台 / 标签 / 简介；完结 / 分级 / 标记
  隐藏；时间戳保留。
- **任务列表**（`tasks_page.py`）：任务名、结果摘要、错误信息、统计计数；错误代码保留。
- **操作记录**（`records_page.py`）：资料列、变更摘要、统计计数；**撤销确认弹窗文案**
  （`QMessageBox.question` 旁路）不含书名 / book_id。
- **编辑对话框**（`dialogs.py` `EditBookDialog`）：预览差异行不暴露 before / after 具体取值，
  保留字段名。
- **批量对话框**（`dialogs.py` `BatchEditDialog`）：顶部计数通用化、预览行书名 / book_id /
  理由脱敏、统计计数通用化。
- **导航 / 窗口标题 / 按钮文案**：既有表达（资料 / 任务中心 / 操作记录 / 编辑资料 / 批量整理）
  已为通用资料管理表达，未携带书名。

### 4.3 不改变底层数据

- 脱敏只作用于展示层文案；`BookDetail` / `BookSummary` / `TaskView` / 记录对象、数据库行、
  任务 `params_json`、授权对象均不被改写。
- 任务名在提交链按既有规则生成（含 book_id）落库；隐私脱敏只在任务列表展示层做，不落库
  改写任务参数。
- 编辑表单回填保持原值（编辑所需）；预览差异值在隐私开启时脱敏。

### 4.4 切换与刷新一致性

- `MainWindow.set_privacy_mode(enabled)`（`main_window.py:120`）：先置控制器开关，再遍历
  四个页面调 `refresh_presentation()`；已打开页面立即脱敏，后续 `refresh()` 同一规则。
- 定向测试覆盖：开启后全列表 / tooltip 无明文；关闭后刷新恢复明文，不残留脱敏占位
  （`test_privacy_toggle_refresh_consistency`）。

## 五、专项测试覆盖（`tests/test_d6_d_ui_presentation.py`，13 例）

### 5.1 三态与 fail-closed

1. `test_home_metadata_write_allowed_entry_enabled`：HOME `rw`，METADATA_WRITE/SINGLE
   → `enabled`，编辑 / 批量 / 撤销按钮可见可用。
2. `test_office_cloud_upload_denied_entry_hidden`：OFFICE `CLOUD_UPLOAD` → `hidden`，
   不可用且不可见。
3. `test_restricted_action_entry_disabled`：OFFICE `LOCAL_DESTRUCTIVE`（RESTRICTED）→
   `disabled`，可见不可用。
4. `test_context_unavailable_fail_closed`：`available=False` → 入口非 `enabled`，三个真实
   按钮不可用。
5. `test_no_gate_keeps_entry_status_unavailable`：闸门未装配 → `unavailable`，保持现状。

### 5.2 隐私多入口与一致性

6. `test_privacy_off_shows_plaintext`：隐私关闭，列表 / tooltip 展示明文（基线）。
7. `test_privacy_on_redacts_list_tooltip_and_stats`：隐私开启，列表行 / tooltip / 计数无明文。
8. `test_privacy_toggle_refresh_consistency`：开启 → 脱敏；关闭 → 刷新恢复明文。
9. `test_privacy_on_detail_redacted`：详情页标题 / 作者 / 平台 / 标签脱敏。
10. `test_privacy_on_tasks_redacted`：任务列表任务名 / 摘要不含 book_id / 书名。
11. `test_privacy_on_records_redacted`：记录资料列 / 摘要 / 撤销弹窗文案脱敏。
12. `test_privacy_batch_dialog_redacted`：批量对话框顶部 / 预览行无书名 / book_id。
13. `test_privacy_edit_dialog_preview_redacted`：编辑对话框预览行无 before / after 明文。

测试断言真实控件（按钮 `isEnabled` / `isHidden`、行文案、tooltip、对话框预览行、弹窗文案），
不只测脱敏工具函数。既有 UI 行为回归由 `test_ui_app.py`（8）/ `test_ui_b5.py`（5）/
`test_ui_preview_consistency.py`（12）保留，未删减断言。

## 六、分组回归（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9）

| 分组 | 命令口径 | 结果 |
| --- | --- | --- |
| D6-D 定向 | `pytest tests/test_d6_d_ui_presentation.py -q` | **13 passed** |
| D4/D5/D6 相关（15 文件） | 见 `..._thread_result.txt` | **176 passed** |
| 全量非 UI（排除 Qt 三路径 / UI 三文件 / D6-D 定向） | 见 `..._base_result.txt` | **552 passed** |
| Qt 三路径独立进程 | `pytest tests/test_d5_three_paths_chain.py -q` | **19 passed** |
| UI 独立进程 `test_ui_app.py` | 见 `..._ui_app_result.txt` | **8 passed** |
| UI 独立进程 `test_ui_b5.py` | 见 `..._ui_b5_result.txt` | **5 passed** |
| UI 独立进程 `test_ui_preview_consistency.py` | 见 `..._ui_preview_consistency_result.txt` | **12 passed** |
| 编译 / 导入检查 | `compileall src/ncm2/ui` + 主窗口 / 控制器导入 | **IMPORT_OK** |

原始日志：`docs/stage2d-impl_D6-D_UI三态隐私接线_{directed,thread,base,qt3paths,ui_app,ui_b5,ui_preview_consistency,compile_import}_result.txt`。

## 七、未完成项与依赖挂账

1. **生产统一上下文提供者未开放（延续挂账①）**：`ui/context.py` 固定 `local/rw`，未建
   `ModeRegistry`；`app.py` 未注入 `PolicyGate` / `PresentationController`。本轮三态接线
   在测试装配中注入真实 `PolicyGate` 验证；生产链路待挂账①开放后由统一上下文提供者接注册表
   并注入，本轮不越界编造模式来源。
2. **RESTRICTED / DENIED 动作无现有 UI 控件**：现有入口仅本地元数据写；受控 / 拒绝动作的
   入口呈现待对应功能入口落地时再接，控制器映射已就绪。
3. **远端适配器未开放**：`CLOUD_UPLOAD` / `CLOUD_SYNC` / `CLOUD_MOVE` / `CLOUD_DELETE`
   在 `ACTION_TO_KIND` 映射 `None`，本批不补云端 UI 入口。
4. 其余 D5 挂账（归档取源字节只读凭证直签、多对象批量 max_uses=1、跨进程 / 跨机器分布式
   并发、悬挂 issued 主动回收、preview_digest 重算、Qt/PySide6 混跑 EXIT=3 根因、D4→D5
   逐行 diff、writer 空变更早退、其他 batch-metadata 绕过入口核查）原样保留，未在本轮销账。

## 八、环境边界声明

- 本轮所有测试在隔离临时库 / 隔离 journal 下执行；**未连接真实云盘，未写正式数据库，
  未触碰缤纷云**；未执行正式资料迁移 / 上传 / 删除 / 覆盖。
- D6-D 完成不代表 D6 整体完成；仍须按原定 D6 验收要求完成阶段核验。本轮提交后等待
  ChatGPT 最终独立复核，未经明确批准不进入下一阶段。

---

## 九、第二轮定向收口：隐私旁路修复明细（复核驳回后）

### 9.1 本轮改动文件清单

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/ui/presentation.py` | 增量修改 | 新增通用错误占位 `PRIVACY_ERROR="操作未能完成，请稍后重试"`、空值兜底 `_FALLBACK_REASON="未知原因"` 与错误脱敏接口 `error_text(detail)`：隐私关闭返回原文（空值回退兜底），隐私开启固定返回通用提示，不携带异常 / 原因任何片段 |
| `src/ncm2/ui/pages/library_page.py` | 增量修改 | 读取异常分支：隐私开启走 `error_text`，关闭保留原 `读取资料失败：{exc}` 诊断 |
| `src/ncm2/ui/pages/tasks_page.py` | 增量修改 | 读取异常分支同上；任务中心错误消息由 `mask_label` 改走 `error_text`（错误类文本） |
| `src/ncm2/ui/pages/records_page.py` | 增量修改 | 读取异常分支同上；撤销回调异常 `str(exc)`、隔离旧链 `result.reason` 隐私开启走 `error_text`，关闭保留原诊断 |
| `src/ncm2/ui/dialogs.py` | 增量修改 | 编辑预览 invalid `change.reason`、保存回调异常 `str(exc)`、写回失败 `result.reason`、批量预览 `entry.reason` 均按隐私开关接入脱敏；拆分 `_clear_saved_preview()`（只清固化快照，不覆盖提示文案），invalid / 不存在分支保留脱敏错误提示 |
| `src/ncm2/ui/main_window.py` | 增量修改 | 未注入控制器时兜底创建无闸门纯隐私控制器（准入仍 `unavailable` 降级，不伪造模式来源）；新增最小化 `privacy_toggle`（`QCheckBox`「隐私模式」）正式开关入口，`toggled` 接 `set_privacy_mode`；`set_privacy_mode` 同步控件勾选态（`blockSignals` 防回环） |
| `tests/test_d6_d_privacy_leak_closure.py` | 新增测试 | 旁路定向 15 例（三页面读取异常 / 编辑校验原因 / 单条保存异常 / 写回失败 reason / 批量 reason / 撤销回调异常 / 任务中心错误消息 / 开关开 / 开关关，含隐私关闭诊断保留对照） |

### 9.2 旁路接线位置（真实控件 / 真实页面与对话框）

- **页面读取异常**：`library_page.refresh()` / `tasks_page.refresh()` /
  `records_page.refresh()` 的 `except Exception` 分支；条件为 `self._pres is not None
  and self._pres.privacy_enabled`，仅隐私开启时替换文案，关闭态保留原「读取资料 / 任务 /
  记录失败：{exc}」前缀诊断。
- **编辑对话框**：`EditBookDialog._render_preview()` invalid 分支（`change.reason`）；
  `_on_save()` 回调 `except`（`str(exc)`）；隔离旧链 `apply_edit` 失败（`result.reason`）。
- **批量对话框**：`BatchEditDialog._on_preview()` 预览行 `entry.reason`，隐私开启不追加，
  关闭态（控制器存在且隐私关闭）原样追加。
- **记录页撤销**：`_on_undo()` 回调 `except`（授权链路异常）与隔离旧链 `undo` 失败
  （`result.reason`）；确认弹窗文案仍走 `mask_label` 脱敏。
- **任务中心**：`tasks_page.refresh()` 错误消息列走 `error_text`，错误代码保留。
- **隐私开关入口**：`MainWindow.privacy_toggle`（`objectName="PrivacyToggle"`），勾选
  触发 `set_privacy_mode(True)` 遍历四页 `refresh_presentation()`；取消恢复明文。

### 9.3 失败关闭与诊断保留口径

- 隐私开启：错误 / 校验原因 / 异常串 / 写回失败 reason 统一替换为 `PRIVACY_ERROR`，
  不含书名、路径、book_id、具体内容；不造成虚假成功——失败分支仍回到待预览 / 拒绝路径，
  保存 / 预览 / 授权 / 任务提交逻辑未改。
- 隐私关闭：保留原有错误诊断信息（前缀文案 + 原始异常 / reason）；无控制器装配时兜底
  控制器 `privacy=False`，同样走原诊断。
- 未改保存 / 预览 / 授权 / 任务提交逻辑；未改底层资料、数据库内容、任务参数、授权对象。

### 9.4 第二轮分组回归（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9）

| 分组 | 结果 |
| --- | --- |
| 本轮定向（`test_d6_d_privacy_leak_closure.py` 15 例 + 首轮 `test_d6_d_ui_presentation.py` 13 例） | **28 passed** |
| D4/D5/D6 相关（15 文件，同首轮口径） | **176 passed** |
| 全量非 UI（排除 Qt 三路径 / UI 三文件 / D6-D 两份） | **552 passed** |
| Qt 三路径独立进程（`test_d5_three_paths_chain.py`） | **19 passed** |
| UI 独立进程 `test_ui_app.py` | **8 passed** |
| UI 独立进程 `test_ui_b5.py` | **5 passed** |
| UI 独立进程 `test_ui_preview_consistency.py` | **12 passed** |
| 编译 / 导入检查 | **IMPORT_OK** |

原始日志：`docs/stage2d-impl_D6-D_隐私旁路收口_{directed,thread,base,qt3paths,ui_app,ui_b5,ui_preview_consistency,compile_import}_result.txt`。

### 9.5 未完成项与依赖挂账（延续，未销账）

1. 生产统一上下文提供者未开放（挂账①）：`context.py` 固定 `local/rw`，未建 `ModeRegistry`，
   `app.py` 未注入 `PolicyGate` / `PresentationController`；本轮隐私脱敏不依赖准入闸门，
   准入闸门仍可 `None`，未据此提前解决挂账①，也未放宽 D6-C fail-closed。
2. RESTRICTED / DENIED 动作无现有 UI 控件；远端适配器未开放（云端动作映射 `None`）。
3. 其余 D5 挂账（归档取源字节只读凭证直签、多对象批量 max_uses=1、跨进程 / 跨机器分布式
   并发、悬挂 issued 主动回收、preview_digest 重算、Qt/PySide6 混跑 EXIT=3 根因、D4→D5
   逐行 diff、writer 空变更早退、其他 batch-metadata 绕过入口核查）原样保留。

### 9.6 第二轮环境边界声明

- 全部测试在隔离临时库 / 隔离 journal 下执行；**未连接真实云盘，未写正式数据库，
  未触碰缤纷云**；未执行正式资料迁移 / 上传 / 删除 / 覆盖。
- 本轮为 D6-D 定向收尾，不代表 D6 整体完成；提交后等待 ChatGPT 独立复核，未经明确批准
  不进入 D6 后续阶段，不宣布 D6 整体完成。

---

## 十、末轮（第三轮）定向收口：平台下拉与搜索框显示脱敏

### 10.1 本轮改动文件清单

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/ui/pages/library_page.py` | 增量修改 | ① `_reload_platforms()`：隐私开启下拉显示 `platform()` 占位，真实平台值保留在 `itemData`，筛选条件不变；② 新增 `_apply_search_echo()`：搜索框隐私开启切 `QLineEdit.Password` 回显，关闭回 `Normal`，不清空搜索文本；`refresh_presentation()` 与构造时同步应用 |
| `tests/test_d6_d_privacy_platform_search.py` | 新增测试 | 末轮定向 7 例（平台关闭实名 / 开启脱敏 / itemData 与筛选有效 / 搜索密码回显 / 普通回显 / 文本与结果跨切换一致 / 多次切换刷新不错乱） |

### 10.2 接线位置与口径

- **平台下拉**（`library_page.py` `_reload_platforms`）：`addItem(label, p)`，`label` 隐私开启取
  `self._pres.platform(p)`（复用既有脱敏接口，不另造规则），`itemData` 恒为真实平台值 `p`；
  已选项按 `itemData` 匹配保留，重建下拉时 `blockSignals` 防递归。隐私关闭恢复原始平台名。
- **搜索框**（`library_page.py` `_apply_search_echo`）：仅切 `echoMode`，`search_edit.text()`
  与 `_build_query().keyword` 不变；隐私开启 `Password`，关闭 `Normal`；构造与
  `refresh_presentation()` 各应用一次，刷新 / 切换后状态一致。
- 未改搜索条件、筛选结果、平台筛选逻辑；未改底层资料、数据库内容、任务参数、授权对象。

### 10.3 末轮分组回归（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9）

| 分组 | 结果 |
| --- | --- |
| D6-D 定向（首轮 13 + 旁路 15 + 本轮 7） | **35 passed** |
| D4/D5/D6 相关（15 文件，同首轮口径） | **176 passed** |
| 全量非 UI（排除 Qt 三路径 / UI 三文件 / D6-D 三份） | **552 passed** |
| Qt 三路径独立进程 | **19 passed** |
| UI 独立进程 `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | **8 / 5 / 12 passed** |
| 编译 / 导入检查 | **IMPORT_OK** |

原始日志：`docs/stage2d-impl_D6-D_平台搜索脱敏_{directed,thread,base,qt3paths,ui_app,ui_b5,ui_preview_consistency,compile_import}_result.txt`。

### 10.4 未完成项与依赖挂账（延续，未销账）

1. 生产统一上下文提供者未开放（挂账①）：本轮脱敏不依赖准入闸门，未提前解决挂账①，未放宽
   D6-C fail-closed。
2. RESTRICTED / DENIED 动作无现有 UI 控件；远端适配器未开放。
3. 其余 D5 挂账原样保留（同 9.5）。

### 10.5 末轮环境边界声明

- 全部测试在隔离临时库 / 隔离 journal 下执行；**未连接真实云盘，未写正式数据库，
  未触碰缤纷云**；未执行正式资料迁移 / 上传 / 删除 / 覆盖。
- 本轮为 D6-D 末轮定向收尾，不代表 D6 整体完成；提交后等待 ChatGPT 最终独立复核，未经
  明确批准不进入 D6 后续阶段，不宣布 D6 整体完成。
