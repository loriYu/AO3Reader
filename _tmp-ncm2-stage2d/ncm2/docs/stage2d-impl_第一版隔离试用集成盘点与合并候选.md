# 第一版隔离试用 · 集成盘点与合并候选（R-merge-1）

> 性质：只读集成盘点产物。以既有《总体实施蓝图 V1.0》与 `NCM2.0_新旧功能映射表`、`NCM2.0_第二阶段专题覆盖矩阵` 为依据，对照已通过批次（D8、S-1、S-2、C2-C5、B1 档 2）清点第一版可实际操作的隔离试用能力。本文件不重新规划路线，不把隔离试用版宣布为正式替代 NCM1，不构成生产放行结论。
> 隔离口径：仅隔离 SQLite、隔离临时 / 试用目录、虚构数据；不连正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；生产授权挂账①未解除。

## 0. 基线与测试口径

- 代码基线：`4e0c06c05204864e540e662aba81778f8ade3363`（父 `26fab4e35a2c6286b5ee06f50efeffeb6ccb0a29`）；文档交付提交为基线之上的 docs 提交，最终 HEAD 以推送后 `git rev-parse` 为准；提交链见 §7。
- Linux 环境：Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1，offscreen，隔离 tmp_path。
- 本轮全量：**1822 passed, 2 skipped, 0 failed**（469.63s）；2 skipped 为既有 Windows 专用用例。Windows / NTFS 本轮未复测，不以 Linux 结果替代。
- 入口：`main.py` → `ui/app.py:run()`；`--trial` 路由到 `ui/trial_app.py:run_trial()`；装配对象 `build_trial_application()`。

## 1. 十类目标功能现状映射

| # | 目标能力 | 既有实现入口（源码事实） | 关键隔离测试 | 状态 |
|---|---|---|---|---|
| 1 | 首次启动与隔离环境初始化 | `context.py:AppContext`、`config.py:load_paths(RUNTIME_TRIAL)`、`validate_trial_paths`、`attach_database`（建表）；试用独立根 / 独立库文件名，不读 `NCM2_DATA_DIR` | `test_config_trial_isolation.py`、`test_ui_trial_import_loop.py::test_trial_isolation_guards`、`test_ui_trial_import_loop.py::test_production_import_failclosed` | 隔离贯通；默认不播种样例数据，`--seed` 仅向隔离库写内置样例供内测 |
| 2 | TXT / ZIP / 文件夹导入 | `library/ingest/service.py:IngestService.import_paths`（枚举分类、路径守卫、编码探测、指纹、查重、版本留痕）；`handler.py:build_import_handler`，收尾只读广告诊断钩子 | `test_ui_trial_import_loop.py::test_trial_txt_import_edit_restart_loop`、`::test_trial_zip_and_folder_import`、`test_ingest_pipeline.py`、`test_ingest_archive.py` | 隔离贯通；RAR / 7z / tar / gz / bz2 / xz 仍标 unsupported，不落正式记录 |
| 3 | 资料库浏览、搜索、筛选、详情 | `ui/pages/library_page.py`（关键词 / 完结 / 来源 / 区间筛选 / 排序 / 统计条）、`library/reader.py:LibraryReader`；`ui/pages/detail_page.py` 详情只读汇总 | `test_ui_library_d82.py`、`test_library_reader_d82.py`、`test_detail_preview_ui.py` | 隔离贯通；页面只读浏览，不内置批量改 / 删入口 |
| 4 | 元数据编辑与重启持久化 | `library/writer.py:LibraryWriter`、编辑对话框预览 / 留痕 / 撤销；经 M5b 执行入口；`AppContext` 装配后重建上下文重读一致 | `test_ui_meta_edit_loop.py::test_edit_save_then_list_and_detail_consistent`、`test_writer_metadata_edit_loop.py`（标题 / 作者 / 完结 / 标签 / 简介 / 分级回环与白名单兜底）、`test_ui_trial_import_loop.py::test_trial_txt_import_edit_restart_loop` | 隔离贯通；非法取值 / 空变更 / 并发快照冲突拒绝并保留原件 |
| 5 | 待整理、完结确认与版本（候选）决策 | `library/pending_service.py:PendingService`（单条 / 批量确认、完结回写、候选 same / different 决议、免查重对）、`ui/pages/pending_page.py`；准入审计前置 fail-closed | `test_pending_service.py`、`test_pending_completion_grouping_b1.py`、`test_ui_pending.py`、`test_ui_pending_completion_e2e_b1.py`、`test_ui_pending_scan_b1.py` | 隔离贯通；候选不自动合并 / 覆盖，人工决议保留 |
| 6 | 正文预览、归档浏览与版本历史 | `library/preview_service.py:PreviewService`（当前版本 TXT 首尾样例，只读不落库）、`library/archive_service.py` / `archive_probe.py`、`reader.py:HistoryReader`；`ui/pages/archive_page.py`、详情页历史 / 归档只读渲染 | `test_preview_service.py`、`test_ui_preview_consistency.py`、`test_ui_archive_d85.py`、`test_ui_c2_history.py`、`test_history_reader_c2.py` | 隔离贯通；归档为只读核验，未核验条目标 unverified，不冒充已核验 |
| 7 | 广告诊断、预览、裁决、清洗与恢复 | `library/ad_clean_service.py:AdCleanService`（只读重扫、差异预览、取消、受控确认单本 / 批量、备份保护与还原）、`ui/pages/ad_clean_page.py`；导入收尾只做只读诊断留痕 | `test_c2c5_ad_clean_service.py`、`test_c2c5_r3_ui_loop.py`（含 `test_trial_real_clean_and_restore_via_build_trial` 真实导入→清洗→恢复，断言磁盘字节 / 库状态 / SHA256 / size） | 隔离贯通；自动诊断不改正文 / 简介；新增规则不自动清洗旧资料；批量确认须逐本预览白名单 |
| 8 | 本地文件定位与打开 | 详情页「打开原文档 / 打开所在目录」经 `PreviewService.local_path` + `PathGuard` 复核后 `QDesktopServices.openUrl`；返回值 / 异常脱敏处理，不伪报成功 | `test_detail_preview_ui.py`（含打开返回 False / 抛异常三例） | 隔离贯通；仅本地当前版本文件 / 所在目录；归档包内条目与云端副本打开分支后置 |
| 9 | 异常处理、隐私保护与审计拒绝 | `ui/presentation.py:PresentationController` + `redact_extended` 脱敏；`security/policy_gate.py:PolicyGate`、`security/entry_point.py:ProtectedOperationEntry`；不可用 / 拒绝 / 未授权 fail-closed，uncertain 不显示成功 | `test_d6_d_privacy_leak_closure.py`、`test_d6_d_privacy_platform_search.py`、`test_ui_c2_r2_privacy.py`、`test_policy_gate.py`、`test_d6_entry_audit_gate.py`、`test_c2c5_r3_ui_loop.py::test_unavailable_admission_blocks_write` | 隔离贯通；隐私模式脱敏覆盖文本 / tooltip / 异常 / 状态栏，切换与刷新后持续有效 |
| 10 | 正常退出与重新启动 | `TrialApplication.close()` 停调度器 + 关上下文；`tasks/recovery.py` 启动归位、`recovery_recheck` 重检未完成意图，不自动重放副作用；重启后重读诊断 / 清洗 / 元数据状态 | `test_c2c5_r3_ui_loop.py::test_restart_reload_keeps_written_state`、`test_ui_trial_import_loop.py::test_trial_txt_import_edit_restart_loop`、`test_task_recovery_runtime.py`、`test_recovery.py` | 隔离贯通；不确定状态保守拒绝，不自动重放副作用 |

## 2. 从干净环境启动说明（隔离试用）

1. 准备 Python 3.12 虚拟环境，安装依赖：`pip install -r requirements.txt`（SQLAlchemy / PySide6 / cryptography）。
2. 工程根目录 `_tmp-ncm2-stage2d/ncm2/`，入口 `main.py`；隔离试用启动：`python main.py --trial`。
3. 试用数据根由 `NCM2_TRIAL_DATA_DIR` 覆盖；试用形态**不读** `NCM2_DATA_DIR`，与生产根不相交（`validate_trial_paths` 越界 / 重叠即拒绝）。
4. 试用默认不播种样例数据；在试用 Library 目录内选取自有测试资料，经「导入」页提交 TXT / ZIP / 文件夹。如需内置样例供内测浏览，可显式加 `--seed`（仅写隔离库，不连正式目录）。
5. 不带 `--trial` 时按 `NCM2_RUNTIME_MODE` 解析，非法 / 未设回退生产形态；生产装配链保持既有 fail-closed，试用豁免不带入生产。
6. 退出：关闭窗口触发 `close()`，调度器停止、上下文关闭；重启后从同一隔离库重读状态。

> 说明：仓库当前**无可分发的打包安装包 / 二进制产物**；第一版可启动产物即上述源码入口与 `build_trial_application()` 装配链。打包 / 版本发布属后续发布专题，本轮不虚构安装包。

## 3. 已迁移（隔离试用可操作）功能清单

- 隔离库 / 路径守卫 / 哈希指纹 / 任务中心 / 执行入口与审计骨架基础层。
- 本地 TXT / ZIP / 文件夹入库：编码探测、查重幂等、版本留痕、单条失败不阻断、软链与越界拒绝。
- 资料列表关键词 / 完结 / 来源 / 区间筛选、排序、统计概览、列宽 / 列序 / 列可见性持久化。
- 元数据编辑（标题 / 作者 / 完结 / 标签 / 简介 / 分级）预览、受控写回、留痕撤销、非法值与空变更拒绝、重启持久化。
- 待整理：原因归类、完结状态受控回写、候选 same / different 人工决议与免查重对、残留原因重算不清空。
- 正文当前版本预览、归档副本只读核验、版本历史与归档条目只读浏览。
- 广告闭环：规则词库持久化与诊断、只读重扫、差异预览、drop / keep / edit 裁决、受控单本 / 批量清洗、备份保护与受控还原、导入后只读诊断留痕。
- 本地当前版本文件 / 所在目录定位打开；隐私脱敏；审计 / 准入拒绝 fail-closed；启动恢复与重启重读。

## 4. 未迁移 / 后置 / 阻断清单（如实标注，不在本轮打通）

- **生产写入放行（挂账① / UV-10）**：生产统一上下文提供者、新入库对象授权快照模型未定型；生产写路径继续 fail-closed，试用内存豁免不代表生产口径。
- **真实云端链路**：E1 对账 / E2 上传补缺 / E3 删除 / E4 Vault·清洗·复核·身份快照均为隔离 Mock 演练；真实远端连通、凭据、上传-回读-核验-补缺未验证。
- **未支持格式**：RAR、7z、tar、gz、bz2、xz；归档包内条目解包打开、云端副本下载打开分支后置。
- **检索性能**：精确相等 + 归一已迁；百万级 FTS / 索引化模糊匹配、分页 / 排序 / 统计性能后置（D11 / 检索专题）。
- **设置与外观专题**：设置页、软件备份节奏 / 保留天数 / 通知、外观模式切换配置项未落地；`core/backup_storage.py` 仅占位协议，本地快照备份编排见 D7-F5。
- **标签恢复真实外部来源接线**：R1–R4 服务层 / 预览 UI / 受控回填撤销已就位，R8 仅落地只读读取器与可选装配点；真实归档 ZIP / 备份库 / 台账 CSV 尚未注入 service，真实恢复率未实测。
- **旧版遗留名修正（A24）**：云端 MOVE + 本地改名 + 台账回写未实现，属破坏性 / 远端动作，后置授权 + 审计 + 回滚保护专题。
- **后台任务与并发**：定时检查 / 失败重试 / 续跑 / 监控目录 / 拆分子任务；跨进程 / 跨机器分布式调度线性化未验证（UV-7）。
- **规则运营**：规则误判反馈回流、规则导入导出、词库编辑运营界面不在 C2-C5 闭环范围。
- **平台遗留**：Windows / NTFS 14 例既有遗留（软链非提权 8、审计 journal 5、QUrl 归一化 1）待 Windows 环境复测；本轮未在 Windows 运行。

## 5. 自动化与贯通测试记录

- 定向 / 关联（本轮复核）：待整理服务 23 例、完结归组 15 例、待整理 UI 15 例、待整理 E2E 1 例、待整理扫描 1 例、完结扫描 11 例；广告服务 27 例 + 广告 UI 闭环 25 例；导入 / 列表 / 详情 / 预览 / 归档 / 历史 / 隐私 / 准入各套件沿用既有隔离用例。
- 全量：1822 passed, 2 skipped, 0 failed（Linux offscreen）。
- 关键贯通断言均落到真实数据库行、磁盘字节、文件指纹 / 大小与审计事件，不只断言按钮状态或提示文字。
- 本轮新增：`test_pending_service.py` 中 `confirm_books` 全成功 / 全缺失 / 部分缺失 / 事务异常 / 审计闭环异常 5 类审计 outcome 用例。
- 测试命令与计数明细：`stage2d-impl_R-merge1_测试记录.txt`。

## 6. 合并候选评估

- **建议范围**：当前 `main` 可作为「隔离试用第一版」候选合并基线，供独立复核；合并内容仅限隔离试用形态内的本地浏览 / 整理 / 诊断 / 受控写回链路与既有测试。
- **不得随合并放行**：生产写入、真实云端、缤纷 S3、正式资料目录；任何单项测试通过不等于批次或整体验收通过。
- **前置条件**：待 ChatGPT 独立复核本轮 `confirm_books` 审计 outcome 分流与既有 R1/R2/R3 链路；Windows 实测遗留另行补测。

## 7. 提交链记录

- 代码基线：`4e0c06c05204864e540e662aba81778f8ade3363`（`fix(ncm2): confirm_books 批量审计 outcome 按逐本结果分流`），父 `26fab4e35a2c6286b5ee06f50efeffeb6ccb0a29`。
- 本轮文档交付为基线之上的 docs 提交，父提交即 `4e0c06c`；最终 HEAD 以推送后 `git rev-parse` 为准。
- 上游：`26fab4e`（B1档2-R1 复核补强文档回填）→ `0393528`（事务中断审计断言补强）→ `ec9d474`（C2-C5-R3-R1 准入透传与预览白名单）→ `9098f8a`（C2-C5-R3 装配闭环）→ `91e9a3d`（R2 回读核验）→ `f4c9cf8`（R1 服务层整改）。
- 本盘点通过不代表生产放行或 NCM1 替代。

## 8. 边界与停手

- 未连正式库 / 正式资料目录 / 真实云端；未执行上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复；缤纷 S3 保持暂停。
- 未重开已通过的 D8、S-1、S-2、C2-C5、B1 档 2；未解除生产授权挂账①。
- 完成后停手，等待 ChatGPT 独立复核；不启动下一批功能迁移。
