# D8-1 第一批 · 待整理业务能力迁移 —— 交付说明（待独立复核）

> 基线：NCM2 `95d041cf26207ec3dfffa2d8cafd89c83a4ffc70`（推送前本地与 origin/main 一致）。
> NCM1 参考基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：功能整合第一批，把 NCM1「待整理」能力迁入 NCM2，由真实隔离库业务服务驱动，作为独立一级页签。本批只做核心闭环；高级动作列入功能映射表「待后续整合」，不实现、不简化替代。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布本批 / D8 整体通过，不销账 UV-5，不进入第二批，不开始后续功能迁移。

## 一、交付边界（本批做 / 不做）

**已做**：待确认列表、原因 / 完结筛选、刷新、单条 / 批量确认、候选同书 / 不同书人工决议、重复与版本候选区分、版本比较字段（大小 / 字数 / 章节数 / 末章）、残留原因保留、空态 / 错误 / 阻断提示、确认与决议经既有授权 + 审计门禁 fail-closed。

**未做（列入映射表待后续整合）**：一键定版、整组拆书、同名跨书判定、本地优先记忆、页内联编辑元数据、删除 / 退回等破坏性更多操作。详见 `stage2d-impl_D8-1_待整理迁移_功能映射.md` 第三节。

## 二、变更文件清单与逐项 diff 说明

### 2.1 源码（新增）

| 文件 | 类型 | 说明 |
|---|---|---|
| `src/ncm2/library/pending_service.py` | 业务编排服务 | `PendingService`：只读查询（`list_pending / list_versions_for / list_candidates`）+ 受控动作（`confirm_books / resolve_candidate`）；审计前置 `_open_intent`、闭环 `_close_intent`；异常 `PendingDeniedError`。不连真实云盘、不碰正式库。 |
| `src/ncm2/ui/pages/pending_page.py` | UI 页签 | `PendingPage`：原因 / 完结下拉、刷新、勾选列表、版本 / 文件线索区、确认与候选决议按钮；状态 / 空态 / 错误 / 阻断文案；信号 `pending_changed`。数据全部来自注入的 `PendingService`，无静态演示数据。 |

### 2.2 源码（修改）

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/library/orm.py` | `BookFileRow` 与 `BookVersionRow` 各追加三列：`chars`(Integer, default 0)、`chapter_count`(Integer, default 0)、`last_chapter`(String(400), default "")。仅展示线索，不据此自动定版。 |
| `src/ncm2/library/ingest/versioning.py` | 四个 record 函数（`record_initial / record_other_path / record_change / record_uncertain`）与 `_make_row` 增加可选 `chars / chapter_count / last_chapter` 关键字参数透传，默认 0 / 0 / ""，旧调用方兼容。 |
| `src/ncm2/library/ingest/service.py` | `_process_one` 在章节解析后统计：字数＝去空白字符数，章节数＝`signal.chapter_count`，末章＝信号证据末条标题；四个落库方法签名加三关键字参数并透传至文件行 / 版本留痕。 |
| `src/ncm2/library/models.py` | 末尾追加只读视图模型 `CandidateSummary / PendingFileEntry / PendingVersionEntry / PendingItem`；原因常量五类、决议常量 `CANDIDATE_DECISION_SAME / DIFFERENT`。 |
| `src/ncm2/db/database.py` | `SCHEMA_VERSION` 13 → 14，注释标明新列用途。 |
| `src/ncm2/ui/pages/__init__.py` | 导出 `PendingPage`。 |
| `src/ncm2/ui/main_window.py` | 新增 `_PAGE_PENDING=4` 与导航项「待整理」（置于「资料」后，一级页签）；构造参数 `pending_service=None`；未装配服务时隐藏导航项；切页刷新、纳入隐私 / 准入结论刷新遍历。 |
| `src/ncm2/ui/app.py` | 注入 `PendingService(db, audit=self._audit)` 并传入 `MainWindow`。仅三行新增，保持原 CRLF 行尾。 |

### 2.3 测试（新增 / 修改）

| 文件 | 类型 | 用例 |
|---|---|---|
| `tests/test_pending_service.py` | 新增 | 19 例：服务层列表 / 筛选 / 原因推导 / 版本字段 / 重读刷新 / 单条与批量确认 / 残留原因保留 / 不动正文 / 缺书报告 / same-different 决议 / 拒绝覆盖既有决定 / 无效决议 / 审计 None 阻断 / 意图未持久化阻断 / STARTED 未持久化阻断 / 决议审计缺失阻断 / actor 非空 / 空选择拒绝。 |
| `tests/test_ui_pending.py` | 新增 | 8 例：加载真实行 / 原因筛选 / 空态 / 版本区字段 / 确认后刷新 / 页面决议 / 审计缺失阻断状态 / 主窗口导航含待整理。 |
| `tests/test_schema_migration.py` | 修改 | 追加 1 例 `test_pending_version_compare_columns_present`：断言三列在 `book_files / book_versions` 存在。既有 9 例保留未改。 |

### 2.4 文档 / 日志（本批交付物，非源码、非 UI 原型）

| 文件 | 说明 |
|---|---|
| `docs/stage2d-impl_D8-1_待整理迁移_功能映射.md` | NCM1→NCM2 能力映射：已迁入 / 待后续整合 / 不兼容与边界。 |
| `docs/stage2d-impl_D8-1_待整理迁移_Linux_result.txt` | 服务 + UI 定向组结果。 |
| `docs/stage2d-impl_D8-1_待整理迁移_schema_result.txt` | schema 定向组结果。 |
| `docs/stage2d-impl_D8-1_待整理迁移_full_regression.txt` | 全量回归结果。 |
| 台账章节 6.32 | 本批交付链、指纹与边界回填（随台账提交）。 |

### 2.5 文件性质归类（对应任务书第 5 点）

- **源码**：`pending_service.py`、`pending_page.py`；`orm / versioning / ingest service / models / database / main_window / app.py / pages/__init__` 中业务逻辑与接线。
- **测试**：`test_pending_service.py`、`test_ui_pending.py`、`test_schema_migration.py` 新增用例。
- **文档 / 日志**：映射表、本交付说明、三份 `_result.txt / _full_regression.txt`；台账章节。
- **UI 原型判定**：本批页面由真实隔离库服务驱动，不是静态原型；`prototype-ui/` 既有目录未在本批改动。

## 三、测试与结果

### 3.1 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 测试均使用隔离 SQLite、临时目录、虚构资料；未连接真实云盘、未操作正式库 / 正式资料。

### 3.2 定向组结果

- 服务 + UI：`pytest tests/test_pending_service.py tests/test_ui_pending.py -v` → **27 passed / 0 failed**（3.29s）。逐用例见 `stage2d-impl_D8-1_待整理迁移_Linux_result.txt`。
- schema：`pytest tests/test_schema_migration.py -q` → **10 passed / 0 failed**（1.72s）。见 `stage2d-impl_D8-1_待整理迁移_schema_result.txt`。

### 3.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1221 passed / 2 skipped / 0 failed**（121.70s）。全量见 `stage2d-impl_D8-1_待整理迁移_full_regression.txt`。
- 对比基线：F5 交付时 1193 passed / 2 skipped；本批新增 28 例（19 服务 + 8 UI + 1 schema 列断言），合计 1221，吻合。
- 2 个 skipped 为既有 Windows 专用路径用例（`test_d6_audit_service.py:391/396`），Linux 按设计跳过，非本批引入。
- 既有偶发时序 flaky（`test_scheduler.py`、`test_d5_three_paths_chain.py`）与本批代码路径无交集；本批全量留证 0 failed。

### 3.4 各新增用例实际结果

| 用例 | 结果 |
|---|---|
| `test_list_pending_excludes_confirmed` | PASSED |
| `test_reason_derivation` | PASSED |
| `test_filter_by_reason_and_completion` | PASSED |
| `test_version_compare_fields_present` | PASSED |
| `test_list_pending_refreshes_from_real_db` | PASSED |
| `test_confirm_single_clears_pending_when_no_residual_reason` | PASSED |
| `test_confirm_keeps_residual_completion_unknown` | PASSED |
| `test_confirm_batch_keeps_residual_reason_and_keeps_candidate_pending` | PASSED |
| `test_confirm_does_not_touch_body_files` | PASSED |
| `test_confirm_missing_book_reports_not_found` | PASSED |
| `test_resolve_candidate_same_and_different` | PASSED |
| `test_resolve_candidate_refuses_to_override_existing_decision` | PASSED |
| `test_resolve_candidate_invalid_decision` | PASSED |
| `test_confirm_blocked_when_audit_service_missing` | PASSED |
| `test_confirm_blocked_when_intent_not_persisted` | PASSED |
| `test_confirm_blocked_when_started_not_persisted` | PASSED |
| `test_resolve_blocked_when_audit_missing` | PASSED |
| `test_confirm_requires_actor` | PASSED |
| `test_confirm_empty_selection_rejected` | PASSED |
| `test_page_loads_real_pending_rows` | PASSED |
| `test_filter_by_reason` | PASSED |
| `test_empty_state` | PASSED |
| `test_version_panel_shows_compare_fields` | PASSED |
| `test_confirm_selected_refreshes_list` | PASSED |
| `test_resolve_candidate_from_page` | PASSED |
| `test_confirm_blocked_when_audit_missing_shows_status` | PASSED |
| `test_main_window_nav_includes_pending` | PASSED |
| `test_pending_version_compare_columns_present` | PASSED |

## 四、隔离运行启动方式

- 工程目录：`_tmp-ncm2-stage2d/ncm2/`。
- 环境：`PYTHONPATH=src`；无显示环境加 `QT_QPA_PLATFORM=offscreen`。
- 启动隔离桌面版：`python main.py`（`--seed` 仅向隔离库写入内置样例便于浏览，默认不播种）。
- 隔离数据目录由既有路径配置 / `NCM2_DATA_DIR` 覆盖；默认不连接正式库与云端。
- 浏览路径：主窗口左侧一级导航「待整理」→ 原因 / 完结筛选 → 勾选条目「确认选中」；选中带候选条目可「确认为同书 / 不同书」。版本 / 文件线索在下方分区展示。

## 五、边界与未决项（如实记录，不伪成功）

- 仅隔离 SQLite、隔离临时目录、虚构资料、模拟场景；不连小蓝云盘 / 缤纷云，不使用真实凭据；不碰正式数据库、正式资料目录，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。
- 未改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁。
- **历史既有库新列补全迁移未验证**：三列对全新隔离库由 `create_all()` 建出；既有项目老库的列补全迁移脚本不在本批验证范围，后续批次核定。
- **Windows 未运行**：本批全部证据来自 Linux offscreen；Windows 结果不以 Linux 结果替代，既有 Windows 未运行记录继续保留。
- 未接入真实云端操作；缤纷 S3 暂停，不新上传 / 分流 / 迁移 / 自动备份 / 对账修复 / 删除已有对象；旧任务账户 ID 不绕过该策略。
- 观察项（非本批引入，不销账）：SQLAlchemy 2.1 SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-5、UV-7 及历史挂账继续保留。
- 本批是否通过由 ChatGPT 独立复核决定；不自行销账，不进入第二批。
