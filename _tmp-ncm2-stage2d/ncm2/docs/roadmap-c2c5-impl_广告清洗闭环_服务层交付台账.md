# C2–C5 广告清洗闭环 · 服务层交付台账（阶段一：编排服务）

> 状态：**服务层编排已落地并通过隔离 / 全量回归；UI 复核页、导入时自动诊断留痕、UI E2E 与 Windows 实测为下一阶段切片。本批不宣告通过，等待独立复核。**

## 1. 依据与范围

- NCM1 固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 对照源码：`modules/adclean.py`（正文 / 书头 / 简介诊断）、`modules/body_clean.py`（备份护栏、原子替换、回读核验、失败还原、残留比例护栏）。
- 本阶段落地：
  - C2 已入库资料只读重扫（单本 / 批量），记录命中规则、位置、片段、简介诊断与规则集版本 / 摘要；扫描只读，不改正文 / 简介 / 文件。
  - C3 差异预览：留痕原始摘要、清洗候选、命中片段；诊断命中不等于已清洗。
  - C4 人工确认受控写回：确认后才写；简介经既有 `LibraryWriter` / `MetadataGateway` / 审计 / 乐观并发；正文经统一执行入口原子替换；逐本独立结果，批量可剔除个别对象；重复确认幂等。
  - C5 保护恢复：写回前原件备份并回读核验大小 / SHA-256；写回 / 留痕失败按备份还原并复核；支持从备份还原；身份指纹冲突拒绝覆盖。

## 2. 改动清单（服务层）

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/orm.py` | 新增 `ad_scan_results` 表 `AdScanRow` 与状态常量（previewed/rejected/written/failed/restored）；正文原件不入库，只存原件 / 清洗后 / 备份的指纹与大小、备份路径、裁决、操作者与时间戳。 |
| `src/ncm2/db/database.py` | `SCHEMA_VERSION` 15 → 16（`create_all` 补建新表，无补列迁移）。 |
| `src/ncm2/library/models.py` | 新增操作类型 `OP_AD_CLEAN`。 |
| `src/ncm2/rules/ad_diagnosis.py` | 新增纯函数 `clean_body_by_diagnosis()`：按诊断裁决重建正文，默认高置信族整行删、低置信族抠夹缝片段，未命中行原样保留；返回清洗后正文、删行数、片段数、被删行样本。 |
| `src/ncm2/library/ad_clean_service.py` | 新增 `AdCleanService`：`scan_books` / `list_scans` / `get_scan` / `preview` / `cancel` / `confirm` / `confirm_batch` / `restore`；复用 `RuleDiagnosisService`、`LibraryWriter`、`ProtectedOperationEntry`、`MetadataGateway`。 |
| `tests/test_c2c5_ad_clean_service.py` | 8 例隔离测试（真实装配链路，非测试模拟函数）。 |

## 3. 安全边界与 fail-closed 口径

- 扫描 / 预览只读：不写正文、不回写简介、不动文件；新增规则只参与后续诊断，规则变更不自动改写历史资料。
- 确认前二次核对：资料存在、有来源文件、库内指纹与盘上字节指纹都与扫描时一致；任一不符拒绝并提示重新扫描。
- 护栏：UTF-16 保守跳过；长文本（>2000 字）清洗后不足原文 60% 判疑似误杀拒绝；清洗后正文为空拒绝替换。
- 备份：写回前复制原件到隔离归档目录，回读大小 + SHA-256 与正本一致才放行；备份校验不一致即删备份并拒绝写回。
- 写回：简介经元数据受控网关事务写回；正文经入口原子替换；回读哈希不符按备份还原；留痕失败若正文已写则按备份还原，结果记 uncertain，不伪报成功。
- 取消 / 拒绝不落清洗结果；已写回记录不可取消，恢复走 `restore`。
- 未连接正式库、正式资料目录或真实云端；缤纷 S3 保持暂停；未解除生产授权挂账①。

## 4. 测试结果

### Linux（Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1，offscreen）

- 定向：`tests/test_c2c5_ad_clean_service.py` **8 passed**（隔离库 + 真实 entry / writer / gateway / 审计骨架）。
- 全量：清 `__pycache__` 后全量回归 **1774 passed, 2 skipped, 0 持续性失败**；其中 `test_archive_service.py::test_concurrent_archive_same_target_at_most_one_wins` 全量并跑时出现 1 例并发时序偶发失败，单跑与整文件（35 passed）均通过，归档服务不在本批改动范围，判为已知并发 flaky、非本批回归；未为过测试放宽任何闸门或路径守卫。

### Windows / NTFS（Win11 22H2，Python 3.13.16 / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 6.12.1，非提权用户态，offscreen）

- 检出同步到本批 HEAD `68cc826d066f85752fbb45d280c3ead0d05774df` 后实测。
- 定向：`tests/test_c2c5_ad_clean_service.py` **8 passed**（NTFS，本批新增用例无失败）。
- 全量：**1760 passed, 2 skipped, 14 failed**；14 例全部为既有平台遗留分类，本批未新增 Windows 回归：
  - A 软链 / 隔离边界非提权 8 例（`test_config_trial_isolation` 4、`test_d7_f5_backup_restore_rollback::test_restore_rejects_symlink_escape` 1、`test_ingest_pipeline` 软链 2、`test_ui_trial_import_loop::test_trial_isolation_guards` OSError 1）——非提权用户无法创建符号链接所致。
  - B 审计 journal 目录项持久化 5 例（`test_d6_audit_service`）。
  - C QUrl 归一化夹具期望值 1 例（`test_detail_preview_ui::test_open_source_file_and_dir_opens_local`）。
- 上述遗留失败不隐瞒，也未为过测试削弱 fail-closed 闸门、路径守卫或审计机制；Linux 结果不冒充 Windows 验证。
- 覆盖：扫描只读留痕；新规则参与下一次诊断；取消不写入；确认后正文 + 简介持久化、重启重读一致；身份指纹冲突拒绝；备份还原；重复确认幂等；批量逐本独立结果、缺白名单整批拒绝。

## 5. 尚未落地（下一阶段切片，不冒充已完成）

- 复核预览 / 确认 / 取消 / 还原的 Qt 页面与主窗口接线（服务层已备，UI 未接入）。
- 导入流水线在落库后自动触发诊断留痕（当前由 `scan_books` 对已入库资料按需重扫）。
- 经真实导入链路 + 实际 UI 操作的端到端贯通测试；隐私模式正文片段脱敏在 UI 层的复核。
- 规则误判反馈回流、词典增删、规则导入导出、测试实验室（沿用 C1 遗留口径，不在本批）。

## 6. 复用与未改动

- 复用既有诊断上下文、规则摘要、元数据写回、审计意图 / 事件、路径守卫、指纹哈希与隔离库事务；未另造平行写回体系。
- 未改 Writer、ORM 既有表结构（仅新增表）、Schema 既有列、Gateway、Cloud、调度器、生产授权模型；未重开已通过的 D8 / S-1 / S-2 / B1 批次。

---

# C2–C5-R1 服务层缺陷集中整改（基线 `edeb12e57398a1f44f9eeda875a6531e7824a74d`）

> 状态：**10 项复核缺陷已在隔离服务层整改并补故障注入回归；本批不宣告 ChatGPT 独立复核通过，等待复核。** 未接正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停，生产授权挂账①未解除。

## 7. 缺陷与修复位置

| # | 复核缺陷 | 修复位置（相对 `src/ncm2/`） | 回归测试 |
| --- | --- | --- | --- |
| 1 | 取消状态不可逆；REJECTED 不得再 confirm，其他入口不得让已取消记录重新写回 | `library/ad_clean_service.py` `confirm()` 状态白名单仅 `AD_SCAN_PREVIEWED`；`restore()` 仅放行 WRITTEN / FAILED / RESTORED | `test_rejected_cannot_confirm` |
| 2 | 锁定扫描时规则集；preview / confirm 核对当前规则集版本与摘要，不一致拒绝并要求重扫，不得用新规则处理旧记录 | `rules/service.py::RuleDiagnosisService.current_rule_signature()`；`library/ad_clean_service.py::_rules_stale()`；`preview()` / `confirm()` 接入一致性闸门 | `test_stale_rules_reject_preview_and_confirm` |
| 3 | 简介并发保护：扫描存简介 `updated_at` 快照；confirm 用该快照做乐观并发，不重读当前 `updated_at` 冒充快照 | `library/orm.py` `AdScanRow.summary_updated_at`；`ad_clean_service.py::_scan_one` 落快照；`confirm()` 以快照作 `expected_updated_at` | `test_summary_concurrent_change_rejected` |
| 4 | 正文 / 简介写回一致性：简介已提交而正文 / 回读 / 指纹 / 状态任一失败，补偿恢复简介原值；补偿也失败返回不确定并留痕，不伪报成功 | `ad_clean_service.py::_compensate_summary()`；confirm 各失败分支先还原正文、再补偿简介，按还原 / 补偿结果区分 FAILED / UNCERTAIN | `test_summary_rolled_back_when_body_write_fails`、`test_summary_compensation_failure_reports_uncertain` |
| 5 | 指纹与状态更新原子一致：状态更新失败并还原正文时，同步恢复库内文件指纹 / 大小 / `body_cleaned` | `ad_clean_service.py::_refresh_fingerprints(..., body_cleaned=...)`；留痕失败分支指纹回滚到原件快照 | `test_mark_written_failure_restores_body_and_fingerprints` |
| 6 | 自动还原必须上报真实结果：备份读取失败 / 指纹不符 / 写入异常不得吞掉，恢复失败不标记已恢复 | `ad_clean_service.py::DiagnosisRestoreError`；`_restore_from_backup()` 抛错；`_attempt_restore()` 返回可追踪原因 | `test_auto_restore_reports_backup_read_failure` |
| 7 | 手动 restore 完整核验：写入后回读正本字节，SHA-256 / 大小与备份一致才标 RESTORED；库内指纹与实际正本一致；`body_cleaned` 按快照还原，不无条件 True | `ad_clean_service.py::restore()` 回读核验 + 指纹以实际回读字节为准；`original_body_cleaned` 快照列 | `test_restore_readback_verifies_fingerprints`、`test_restore_write_failure_not_marked_restored`、`test_manual_restore_missing_backup_failed` |
| 8 | 非 UTF-8 指纹一致：清洗后指纹按实际写入 `cleaned_bytes` 计算，不用 UTF-8 重编码估算；覆盖 UTF-8 / UTF-8-SIG / GB18030；UTF-16 继续保守拒绝 | `ad_clean_service.py::_mark_written(..., cleaned_bytes=...)`；`_refresh_fingerprints` 以实际字节为准 | `test_gb18030_fingerprint_matches_disk`、`test_utf8sig_fingerprint_matches_disk`、`test_utf16_body_rejected` |
| 9 | 空列表语义：`scan_books([])` 返回空结果，`None` 才全库，单 ID 只扫指定资料 | `ad_clean_service.py::scan_books()` 三分支 | `test_scan_empty_list_none_and_single_id` |
| 10 | 修复裁决动作：edit 真正应用裁决文本；keep 对命中规则做片段清理；未命中规则的正常正文不擅自清洗 | `rules/ad_diagnosis.py::_normalize_decisions()` + `clean_body_by_diagnosis()` edit / keep 分支；兼容旧字符串裁决形状 | `test_decisions_drop_keep_edit_outputs` |

## 8. R1 改动清单

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/orm.py` | `AdScanRow` 新增 `summary_updated_at`（简介 updated_at 快照，可空）、`original_body_cleaned`（扫描时刻清洗标记快照，默认 0）。 |
| `src/ncm2/db/database.py` | `SCHEMA_VERSION` 16 → 17；`_COLUMN_ADDITIONS["ad_scan_results"]` 补上述两列；缺列才 ADD COLUMN，幂等。 |
| `src/ncm2/rules/service.py` | 新增 `current_rule_signature()`：返回与正文无关的当前规则集版本 / 摘要，口径与 `diagnose_text` 落库 digest 一致。 |
| `src/ncm2/rules/ad_diagnosis.py` | 新增 `_normalize_decisions()`；`clean_body_by_diagnosis()` 兼容 `{line_no: 动作}` 与 `{line_no: {"action", "text"}}` 两种形状；edit 以裁决文本替换（空文本保留原行）。 |
| `src/ncm2/library/ad_clean_service.py` | 状态 / 快照 / 规则集闸门；简介补偿与失败定级；还原结果上报；指纹回滚；实际字节指纹；空列表语义；restore 回读核验。 |
| `tests/test_c2c5_ad_clean_service.py` | 新增 15 例故障注入 / 一致性回归（见上表）。 |

## 9. R1 测试结果

### Linux（Python 3.12 / pytest 9.2.0 / SQLAlchemy 2.1.x / PySide6 6.12.x，offscreen，隔离 tmp_path）

- 定向：`tests/test_c2c5_ad_clean_service.py` **23 passed**（既有 8 例 + R1 新增 15 例）。
- 关联套件：writer 元数据 / 预览一致性、gateway、path guard、试用隔离、schema 迁移、database 共 **86 passed**。
- 全量：**1789 passed, 2 skipped, 0 failed**；未为过测试放宽软链 / 审计 fail-closed / 路径守卫。

### Windows / NTFS

- 本轮 **未运行** Windows 定向 / 全量实测（本批在 Linux 云主机施工，未同步 Windows 检出）；Linux 结果不冒充 Windows 验证。上一轮既有 14 例 Windows 平台遗留分类（软链非提权 8、审计 journal 5、QUrl 归一化 1）仍待 Windows 环境复测确认，本批未改动相关闸门。

## 10. R1 未接通 / 未解决项（如实标注）

- `AdCleanService` 尚未在 `app.py` / 主窗口装配；生产写入放行仍挂账①；隔离测试夹具未接通 grant / audit 持久化链。
- 复核 Qt 页面、导入落库后自动诊断钩子、UI E2E、隐私脱敏 UI 复核归下一阶段切片（#1148）。
- 规则误判反馈回流、词典 / 规则导入导出、测试实验室不在本批范围。

---

# C2–C5-R2 自动恢复正本回读核验（基线 `f4c9cf850a6c732a24ac9e75bbc1a443e813ea90`）

> 状态：**自动恢复后的正本回读核验已补齐并补回归测试；本批不宣告通过，等待独立复核。** 范围仅限自动恢复核验与必要回归测试，未重写 C2-C5 服务，未改生产授权模型，未接正式库 / 正式目录 / 云端。

## 11. R2 问题与修复

- **问题**：R1 的自动恢复 `_restore_from_backup()` 在受控写入成功后，只凭 `_write_body()` 返回值认定恢复成功，缺少正本回读核验；写入接口即使伪报成功，也不能证明原文件真的恢复成备份内容。
- **修复**（`src/ncm2/library/ad_clean_service.py::_restore_from_backup()`）：保留既有备份读取、备份指纹 / 大小核验、受控写入逻辑；写入成功后重新经受控读取链路 `_read_current_bytes()` 读回目标正本，实际字节 SHA-256 与大小同时与备份预期一致才认定恢复成功。回读异常、指纹不符、大小不符、写入异常均抛 `DiagnosisRestoreError`；`_attempt_restore()` 不把任何失败转成 `None`。`confirm()` 各失败分支继续按真实恢复结果区分 FAILED / UNCERTAIN。
- **未改动**：手动 `restore()` 既有回读核验、正文 / 简介补偿、指纹回滚、规则集锁定、PathGuard / ProtectedOperationEntry / 授权 / 审计闸门均保留。

## 12. R2 回归测试（`tests/test_c2c5_ad_clean_service.py`，新增 4 例）

| 测试名 | 覆盖场景 | 断言要点 |
| --- | --- | --- |
| `test_auto_restore_success_verified_by_readback` | A 自动恢复正常：备份正确、写入成功、回读字节一致 | 恢复核验通过 + 简介补偿通过 → outcome `failed`（已安全恢复），非 UNCERTAIN；正本字节=原件；note 无核验不一致 / 回读失败痕迹 |
| `test_auto_restore_fake_success_detected` | B 写入接口假成功：返回成功但正本未恢复成备份内容 | 回读核验判失败 → outcome `uncertain`；note 含「核验不一致」；正本≠原件；状态 FAILED |
| `test_auto_restore_readback_error_recorded` | C 写入成功后正本回读异常 | 回读异常上抛 → outcome `uncertain`；note 含「回读失败」；状态 FAILED |
| `test_auto_restore_size_mismatch_detected` | D 写入成功但正本字节大小与备份不符 | 回读短字节判指纹 / 大小不符 → outcome `uncertain`；note 含「核验不一致」；状态 FAILED |

E（确认失败状态）由 B / C / D 共同覆盖：恢复未通过核验时 `confirm()` 不返回已安全恢复的 FAILED，一律 UNCERTAIN 并保留可追踪原因。

## 13. R2 测试结果

### Linux（Python 3.12 / pytest 9.2.0 / SQLAlchemy 2.1.x / PySide6 6.12.x，offscreen，隔离 tmp_path）

- 定向：`tests/test_c2c5_ad_clean_service.py` **27 passed**（R1 23 + R2 新增 4）。
- 关联套件：writer / gateway / path guard / 试用隔离 / schema 迁移 / database / 诊断规则共 **175 passed**。
- 全量：**1793 passed, 2 skipped, 0 failed**（R1 基线 1789 + R2 新增 4）；未为过测试放宽软链 / 审计 fail-closed / 路径守卫。

### Windows / NTFS

- 本轮 **未运行** Windows 定向 / 全量实测；Linux 结果不冒充 Windows 验证。既有 14 例平台遗留分类待 Windows 环境复测。

---

# C2–C5-R3 服务装配与使用闭环（基线 `91e9a3d9911f03dbe5fc645b8f330a3d2614241e`）

> 状态：**AdCleanService 已装配进主程序 / 试用链，新增 AdCleanPage 真实接线闭环，导入后只读诊断钩子与资料库 / 详情页入口贯通，隔离 E2E 与全量回归通过；本批不宣告通过，等待独立复核。** R1/R2 服务层写回逻辑未重开、重写或顺手修改；未接正式库 / 正式目录 / 真实云端；缤纷 S3 继续暂停；生产授权挂账①保持未解除。

## 14. R3 范围与装配

- **应用装配**：生产 `ui/app.py` 与试用 `ui/trial_app.py` 分别复用既有 `db`、`RuleDiagnosisService`、`LibraryWriter`、`ProtectedOperationEntry`、`paths`、`HashService`、`grant_service` 装配 `AdCleanService`；诊断服务与规则词库仓储同源；不另造平行写入体系。服务未注入时 `MainWindow` 不挂载“广告清洗”导航、不构造页面，不显示不可用写入口。准入三态沿用 `PresentationController` 的 enabled / disabled / hidden / unavailable 约定；unavailable、审计不可用、授权不可用一律不被当作允许。
- **只读服务补充**：`AdCleanService.latest_scan_for_book(book_id)` —— 只读取某本最新扫描记录（按 `scanned_at` / `scan_id` 降序），无则 `None`；不触发扫描、不写库、不改状态。除此外 R1/R2 服务逻辑零改动。
- **导入收尾只读诊断**：`ingest/handler.py` 的 `build_import_handler(..., post_diagnosis=None)` 增加可选只读钩子；仅对本次 `ingested / duplicate / candidate` 且 `book_id` 非空的条目调用；钩子只跑 `scan_books` 留痕，不调用 confirm / confirm_batch / restore。诊断异常 try/except 隔离，不回滚已成功导入，只在任务结果留脱敏记录（异常类别 + 短信息，不带正文 / 路径）。`IngestService` 不反向依赖 AdCleanService，钩子在装配层 / 任务收尾注入。
- **入口贯通**：`LibraryPage` 新增“广告清洗选中”按钮与 `ad_clean_requested(book_id)` 信号；`DetailPage` 新增“广告清洗”按钮与 `ad_clean_requested()` 信号；`MainWindow` 接线后 `open_book(book_id)` 定位该书最新扫描记录，无记录不自动扫描。

## 15. R3 页面（AdCleanPage）行为

- 单本扫描（按 book_id）、批量扫描（勾选重扫）、扫描全部资料；扫描记录列表与历史结果由 `list_scans()` 从服务重读，刷新 / 重启不依赖界面内存。
- 命中规则、置信度、片段、上下文、正文 / 简介诊断与清洗前后差异对照；每项诊断提供 默认 / drop / keep / edit 裁决，edit 可填替换文本。
- 确认本 / 批量确认 / 取消 / 按备份恢复，全部经服务层既有受控入口；批量 `scope` 严格取当前列表中已加载的 scan_id 集合，空 / 缺失由服务层整批拒绝；逐本独立结果，success / denied / failed / uncertain 分档展示，uncertain 不显示为成功，部分失败不伪装整批成功。
- 隐私模式经 `PresentationController` / `redact_extended` 脱敏：正文、广告原文、本地路径、备份路径、指纹与敏感诊断一律占位；tooltip / 异常提示 / 状态栏不旁路原文；切换隐私、刷新、重开后脱敏持续有效。

## 16. R3 隔离 E2E 测试（`tests/test_c2c5_r3_ui_loop.py`，共 17 例）

| 测试名 | 覆盖场景 | 断言要点 |
| --- | --- | --- |
| `test_window_mounts_ad_clean_when_service_injected` | 服务注入后主窗口挂载清洗导航与页面 | 导航含“广告清洗”；`ad_clean_page` 非 None |
| `test_window_hides_ad_clean_when_service_none` | 服务未注入不挂载入口 | 导航无“广告清洗”；`ad_clean_page` 为 None |
| `test_trial_assembles_ad_clean_page` | 试用链装配真实服务与页面 | `app.ad_clean_service` 与窗口页面非 None；导航含入口 |
| `test_import_post_diagnosis_leaves_readonly_record` | TXT 真实导入后自动诊断留痕 | 仅产生 1 条 `previewed` 扫描、无备份；正文字节未变、简介未被清洗建议覆盖 |
| `test_import_diagnosis_failure_does_not_rollback` | 诊断失败不回滚导入 | 任务终态 `succeeded`；结果留脱敏 `ad_diagnosis.error`；库内仍有导入条目 |
| `test_page_single_scan_preview_and_confirm_writes` | 单本扫描 → 预览 → drop 确认写回 | 结果 success 且 changed；磁盘正文变化；`BookFileRow` sha256/size 与磁盘字节一致；扫描行 `written`；简介=清洗后简介且≠原简介 |
| `test_page_cancel_does_not_write` | 取消不写回 | 正文字节未变；扫描行 `rejected` |
| `test_page_batch_independent_results` | 多本批量重扫 + 逐本结果 | 2 条独立结果、book_id 各自对应；2 条扫描行 `written` |
| `test_page_batch_empty_scope_rejected` | 空 scope 整批拒绝 | 无勾选时批量确认不落库；全部记录仍 `previewed` |
| `test_page_restore_readback_consistent` | 备份恢复回读核验 | 恢复后正本字节=原件；扫描行 `restored`；`BookFileRow` sha256/size 与原件一致 |
| `test_page_privacy_masks_body_paths` | 隐私模式脱敏 | 正文视图为占位；备份路径 / 广告原文不出现在标签、简介、明细各列 |
| `test_page_open_book_locates_latest` | 入口定位最新记录 | `open_book` 选中记录与 `latest_scan_for_book` 一致 |
| `test_page_refresh_rereads_real_state` | 刷新重读真实状态 | 清空内存后 `refresh()` 从服务重读 1 条记录 |
| `test_restart_reload_keeps_written_state` | 重启后重读真实清洗状态 | 同一隔离库重建服务后，最新记录仍 `written` |
| `test_library_and_detail_entry_targets_book` | 资料库 / 详情页入口 book_id 正确 | 详情页按钮触发后页面定位到该书最新 scan_id |
| `test_unavailable_admission_blocks_write` | 准入不可用拒绝危险写回 | 闸门未装配 => 写回按钮 disabled；`_action_allowed()` 为 False |
| `test_decisions_drop_keep_edit_outputs` | drop / keep / edit 裁决收集与落库 | keep 收集为 `{action: keep, text: ""}`；edit 收集为 `{action: edit, text: ...}`；确认后 `decision_json` 落库含 edit 动作与文本 |

> 裁决 keep 的正文清洗口径、批量部分成功 / 部分失败的逐本判定、UNCERTAIN 失败分类、备份不可读 / 指纹错误 / 恢复写入失败等故障注入，由 R1/R2 服务层用例覆盖；页面只按服务层返回的 outcome 独立渲染，不二次改写成功 / 失败结论。

## 17. R3 测试结果

### Linux（Python 3.12 / pytest 9.2.0 / SQLAlchemy 2.1.x / PySide6 6.12.x，offscreen，隔离 tmp_path）

- 定向：`tests/test_c2c5_r3_ui_loop.py` **17 passed**。
- 关联套件：`test_c2c5_ad_clean_service.py`（R1/R2 27 例）、`test_ui_app.py`、`test_ui_trial_import_loop.py` 共 **40 passed**。
- 全量：**1810 passed, 2 skipped, 0 failed**（R2 末基线 1793 + R3 新增 17）；未为过测试放宽软链 / 审计 fail-closed / 路径守卫。

### Windows / NTFS

- 本轮 **未运行** Windows 定向 / 全量实测；Linux 结果不冒充 Windows 验证。既有 14 例平台遗留分类待 Windows 环境复测。

## 18. R3 未接通 / 未解决项（如实标注）

- 生产写入放行仍挂账①：ModeRegistry / 上下文提供者 / PolicyGate 未装配，新入库对象授权快照模型未定型；隔离试用夹具豁免不作为生产口径。
- 规则词库 CRUD、规则导入导出、规则误判反馈回流、测试实验室不在本批范围。
- 缤纷 S3 保持暂停；本轮未触发任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复。
- Windows / NTFS 实测待后续环境复测。

# C2–C5-R3-R1 准入装配透传与批量预览白名单（基线 `9098f8ab722d61bc607952df8836735b7048b16f`）

> 状态：**仅修复独立复核发现的两处缺陷——MainWindow 未把真实 `policy_gate` 透传给 PresentationController；批量确认白名单未要求逐本真实预览。R1/R2/R3 已通过的服务层写回 / 备份 / 恢复逻辑未重开、重写或顺手修改；本批不宣告通过，等待独立复核。** 未接正式库 / 正式目录 / 真实云端；缤纷 S3 继续暂停；生产授权挂账①保持未解除。

## 19. R3-R1 缺陷一：MainWindow 准入装配透传

- **问题**：`MainWindow` 构造时 `self._pres = presentation if presentation is not None else PresentationController()`，调用方传入的 `policy_gate` 在兜底创建控制器时被丢弃，准入退化为无闸评估。
- **修复**：未显式传入 `presentation` 时改为 `PresentationController(policy_gate)`；显式传入 `presentation` 仍以其为准。生产 `app.py` 继续使用 context 真实装配的 `policy_gate`，不用测试假对象、不自行推导 ALLOWED；生产 `unavailable / denied / restricted` 继续 fail-closed。
- **试用隔离闸门**：`build_trial_application()` 内装配**仅限隔离试用范围**的内存提供者 `LocalModeProvider(mode="home", authorization="rw", available=True)` + 真实 `PolicyGate`，透传给 `MainWindow`；闸门对象只留在试用装配，不外泄到生产装配。试用写回仍经既有 `ProtectedOperationEntry` 执行层当场核验，未直接启用按钮、未绕过 PresentationController 或 Entry；`LOCAL_WRITE / METADATA_WRITE` 执行层校验保留，未削弱服务层安全检查。
- **边界**：生产 `app.py` 仍从 `self.context.get("policy_gate")` 取闸；AdCleanService R1/R2 写回、备份、恢复代码零改动。

## 20. R3-R1 缺陷二：批量预览白名单

- 页面新增独立 `self._previewed: set[str]` 与只读钩子 `previewed_scan_ids()`。
- 只有 `_load_preview()` 真实调用 `svc.preview(scan_id)` 并成功返回非 None、成功呈现预览后，该 scan_id 才入列；preview 抛异常、返回 None、记录不存在均不入列。
- 仅出现在 `list_scans` 列表、仅被勾选、刷新重读，都不取得预览资格；新扫描产生新 scan_id，不继承旧记录资格；预览加载失败不取得资格。
- 批量确认时，勾选集合必须全部属于已预览白名单；只要有一条尚未预览，**整批拒绝**，不静默剔除后继续写回；传入 `confirm_batch` 的 `scope` 与勾选集合完全一致，且每个 ID 都在白名单内。

## 21. R3-R1 新增测试（`tests/test_c2c5_r3_ui_loop.py`，本批 8 例；文件累计 25 例）

| 测试名 | 覆盖场景 | 断言要点 |
| --- | --- | --- |
| `test_main_window_propagates_policy_gate_to_presentation` | 真实 gate 透传 | `window._pres._gate is gate`（对象身份一致） |
| `test_gate_decision_drives_ad_page_admission` | 真实决策驱动入口 | home/rw 允许 => `_action_allowed()` True；无闸门 unavailable => False；ro 只读 denied => False |
| `test_batch_rejected_when_not_all_previewed` | 未全预览整批拒绝 | 两本只开第一本预览，勾选两本批量确认被拒；两本字节不变；行仍 `AD_SCAN_PREVIEWED` |
| `test_batch_allowed_after_all_previewed` | 全预览后放行 | 先拒（一本未预览）；再开第二本，白名单=2；批量确认 success，2 行 `AD_SCAN_WRITTEN` |
| `test_refresh_does_not_grant_preview_eligibility` | 刷新不赋予资格 | refresh 后白名单不变；新建页面白名单为空 |
| `test_failed_preview_not_whitelisted` | 异常 / 不存在不入列 | 不存在 scan_id 不入列；preview 抛异常不入列（finally 还原） |
| `test_library_entry_targets_latest_scan` | 资料库入口定位 | 资料库选中首行 `_on_ad_clean()`，定位到 `latest_scan_for_book("b1")` 记录；详情页入口由 R3 既有 `test_library_and_detail_entry_targets_book` 覆盖 |
| `test_trial_real_clean_and_restore_via_build_trial` | 真实试用装配贯通 | `build_trial_application([])` 真实导入 TXT → 等待终态 → 诊断留痕 → 打开预览 → drop 确认清洗：断言磁盘正文真实变化、`AD_SCAN_WRITTEN`、BookFileRow sha256/size=实际字节；再经恢复入口还原原件：断言字节=原件、`AD_SCAN_RESTORED`、文件指纹 / 大小=原件。未用 `_AllowGate` 等假准入对象代替真实试用装配 |

## 22. R3-R1 测试结果

### Linux（Python 3.12 / pytest 9.2.0 / SQLAlchemy 2.1.x / PySide6 6.12.x，offscreen，隔离 tmp_path）

- 定向：`tests/test_c2c5_r3_ui_loop.py` **25 passed**（含本批 8 例；试用贯通 1 例单独通过）。
- 关联套件：`test_c2c5_ad_clean_service.py`、`test_ui_app.py`、`test_ui_trial_import_loop.py` **40 passed**；`test_policy_gate.py`、`test_d6_d_ui_presentation.py`、`test_tag_recovery_ui.py` **105 passed**。
- 全量：**1818 passed, 2 skipped, 0 failed**（R3 末基线 1810 + 本批 8）；未为过测试放宽软链 / 审计 fail-closed / 路径守卫 / 指纹校验。

### Windows / NTFS

- 本轮 **未运行** Windows 定向 / 全量实测；Linux 结果不冒充 Windows 验证。既有 14 例平台遗留（软链非提权 8、审计 journal 5、QUrl 归一化 1）待 Windows 环境复测。

## 23. R3-R1 未接通 / 未解决项（如实标注）

- 生产写入放行仍挂账①：ModeRegistry / 上下文提供者 / PolicyGate 生产装配未定型；试用内存提供者豁免仅限隔离试用形态，不作为生产口径。
- 规则词库 CRUD、规则导入导出、规则误判反馈回流、测试实验室不在本批范围；未扩到上述功能。
- 缤纷 S3 保持暂停；本轮未触发任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复。
- Windows / NTFS 实测待后续环境复测。
