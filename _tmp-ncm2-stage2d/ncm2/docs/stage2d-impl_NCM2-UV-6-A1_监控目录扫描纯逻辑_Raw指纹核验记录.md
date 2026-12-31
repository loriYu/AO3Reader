# NCM2.0 UV-6 A1 监控目录扫描纯逻辑 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `8acf1d0d0b44f4b32d879763343fe0729ec3a267`（= `origin/main`，F-4b R1 文档修正；开工前平齐）。
- 本批功能提交：`bdc0ed4002910fd23208a045eab59ae0a3aa6367`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 1 项（UV-6 盘点裁定）。本轮只完成 A1：监控目录扫描纯逻辑；不启动 A2，不扩展其他后台行为。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 行数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文件指纹（功能提交 `bdc0ed4`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 200 | 8985 | 8985 | 234 | `f2211983aeac0c49141bdf1514566f872b7d7f4095ae589f09158d31e0bd6501` | `0c31ec46ad0c5b4b507536a2caeb4188fefe727d` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 200 | 9673 | 9673 | 289 | `53fed92f55c6941bb5e83c751b9725e1f63b3997e8417ea73d529ea20bd55e44` | `920a6d668fefe4c661f3c526906245366d64d545` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `bdc0ed4`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/bdc0ed4002910fd23208a045eab59ae0a3aa6367/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/bdc0ed4002910fd23208a045eab59ae0a3aa6367/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py`

## 二、N1 对照证据（只读盘点结论，NCM1 v0.4.207 源码副本）

| N1 行为 | N1 源码位置 | N2 A1 落点 |
| --- | --- | --- |
| 单次扫描 + 大小稳定判定 | `modules/importer.py` `scan_once` L243-304（稳定判定 L267-281） | `WatchScanner.scan` / `_stabilization_reason` |
| 历史指纹去重（路径+大小+mtime） | `modules/importer.py` `is_imported` L57-81 | `_history` 指纹表（内存态，不落文件） |
| 活动任务源路径去重 | `modules/importer.py` `_active_sources` L98-123 | `_existing_source_paths`（活动 / 历史记录一并去重） |
| 可读性检查 | `modules/importer.py` `_is_readable` L230-236 | `_is_readable`（open(rb) 读 1 字节） |
| 受理后缀 / 忽略清单 | `constants.py` `ARCHIVE_EXTS`/`NOVEL_EXTS` L8-9、`IGNORED_*` L11-12 | 对齐 N2 当前入库流水线：`.txt`/`.zip`；`.json` sidecar 单独跳过；忽略清单复用 `ingest.ignore.is_ignored_path` |

## 三、测试用例与任务书要求对应

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 `books`/`book_files` 正式资料表。

| 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| 正常文件扫描 | `test_normal_file_scanned_and_registered` | PASSED |
| 文件大小未稳定时不入队 | `test_unstable_file_not_enqueued` | PASSED |
| 文件稳定后允许生成任务记录 | `test_stable_file_registers_record` | PASSED |
| 历史重复文件不重复入队 | `test_repeat_scan_history_no_duplicate` | PASSED |
| 已有活动任务不重复入队 | `test_existing_task_source_not_repeated` | PASSED |
| 文件不可读时安全跳过 | `test_inaccessible_file_skipped` | PASSED |
| 扫描目录不存在 / 扫描失败明确返回失败 | `test_missing_directory_reports_failure` | PASSED |
| 多次扫描结果一致 | `test_repeat_scan_results_consistent` | PASSED |
| 不发生真实导入 / 正式库写入 / 云端操作 | `test_no_real_ingest_no_formal_db_write` | PASSED |
| 附加：未支持格式 / sidecar / 忽略目录跳过 | `test_unsupported_and_sidecar_and_ignored_skipped` | PASSED |
| 附加：ZIP 属当前受理格式 | `test_zip_accepted` | PASSED |

新增用例合计 **11**（`test_uv6_a1_watch_scanner.py`）。

## 四、测试读数

| 项 | 读数 | 性质 |
| --- | --- | --- |
| 新增 A1 用例 | **11 passed**（`test_uv6_a1_watch_scanner.py`） | 豆包隔离环境自测 |
| 相关回归（tasks / 既有 ingest 链 + A1） | **117 passed / 1 warning**（8 个既有测试文件 + A1 新文件，24.56s） | 豆包隔离环境自测 |
| 全量 | **2551 passed / 17 skipped / 0 failed**（712.94s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | F-4b 全量基线 2540 passed / 17 skipped；本批 +11 用例 = 2551，skipped 17 一致，0 failed | 无回归 |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端 | — |

> 读数口径：以上为豆包在隔离环境自测结果；**独立复核结论以 ChatGPT 源码复核为准**，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 五、本轮边界与未触碰项

- **未创建常驻监控线程、未创建周期定时器**：扫描器为单次 `scan()` 调用，无 `threading`/`Thread`/`QTimer`/`Timer`；无后台循环。
- **未接入真实监控目录**：目录路径由调用方传入；测试全部使用 `tmp_path` 隔离临时目录。
- **未执行真实导入**：未调用 `IngestService` / 入库 handler；候选记录仅登记为 PENDING，不 `confirm`、不入队、不调度、不执行副作用。
- **未绕过受控入口**：任务记录经既有 `TaskRepository` 受控仓储登记；执行前许可 / 授权门禁仍在 handler 层（`grant_tasks` 注入下 fail-closed），本服务不替换该门禁。
- **未连云端、未写正式资料库**：无 `requests`/云客户端引用；`books`/`book_files` 表零写入（测试断言计数为 0）。
- 受理后缀对齐 N2 当前流水线；未把 N1 历史上受理的 epub/mobi/rar 等未支持格式提前纳入。
- 未重开 F-4a / F-4b / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2；未启动 F-4c；未进入 G 类最终销账；缤纷云 S3 继续暂停，Cloudreve / WebDAV 继续冻结，UV-10 生产可信链未解除。

## 六、待复核与后续

- 待 ChatGPT 独立源码复核；复核通过前不宣布 A1 验收通过，不自行开始 A2（批量逐条重跑编排等）。
- 真实目录挂载、长驻线程、文件占用 / 移动边界、真实后端往返等仍归 UV-6 / UV-2 真实环境挂账，本批隔离结果不替代真机验收。
