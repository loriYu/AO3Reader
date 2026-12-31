# NCM2.0 UV-6 A1 R1 去重语义拆分与目录枚举 fail-closed · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `a9a02d0c47aaaca9445245753a1c6a6698ea3d7d`（= `origin/main`，A1 首版留证；开工前平齐）。
- 本批 R1 功能提交：`a9dd1b7e45512ee3e50be6e095bb2b5a3666e1fa`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 1 项 R1 定点修复。仅修 A1 扫描器与必要测试，不改其他生产模块、不改已通过批次；不启动 A2，不进 F-4c / G。
- 复核背景：ChatGPT 独立读取 A1 源码后判 FAIL，指出两处问题——①历史任务路径去重过宽（同一路径被旧任务永久挡住、其他任务类型被无条件阻止）；②递归目录枚举错误未可靠 fail-closed。本批仅对这两点定点修复。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 行数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文件指纹（R1 功能提交 `a9dd1b7`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 200 | 10875 | 10875 | 280 | `c2031394f060d8b6835698787051622b8e819b747a25b272f49f4ea87b69c8bf` | `44d44794ecf424e146a0d0bcd774f69bb7a2c997` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 200 | 16106 | 16106 | 455 | `6322459a344d6788b5b18f7ff1cf82f2879a1ee24583e94635df44fdcedabeaf` | `20d4bf603682a21a53d14022515d3e12b394c9c9` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `a9dd1b7`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/a9dd1b7e45512ee3e50be6e095bb2b5a3666e1fa/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/a9dd1b7e45512ee3e50be6e095bb2b5a3666e1fa/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py`

## 二、R1 修复点与落点

### 问题一：历史任务路径去重过宽 → 两套独立去重机制

| 修复要求 | 实现落点 |
| --- | --- |
| 历史 fingerprint 去重与活动任务路径去重拆分 | `_history_fingerprints()`（持久化历史指纹集合）与 `_active_import_paths()`（活动导入路径集合）两套独立机制，`scan()` 分别注入 `_classify_one` |
| 历史重复按完整 fingerprint 判断，不只按路径 | 历史集合元素为 `record.fingerprint`（`路径\|size\|int(mtime)`）；`_classify_one` 先按完整 fingerprint 命中即 `already` |
| fingerprint 去重利用仓储持久化记录，不只靠实例内存 | 历史集合来自 `repo.list()` 遍历持久化记录的 `record.fingerprint`；移除首版仅驻留实例内存的 `_history` 字典 |
| 活动任务去重仅检查活动状态的 import-books | `_active_import_paths()` 用 `repo.list_active()` 过滤 `task_type == "import-books"`，解析 `params.paths` |
| 已完成 / 已失败历史任务不按路径永久挡新版本 | 终态 / FAILED 记录不在活动集合；仅当完整 fingerprint 再次命中历史记录才判 `already`，新版本新 fingerprint 不被挡 |
| 其他任务类型不得无条件阻止导入扫描 | 活动集合跳过非 `import-books` 记录，其他类型任务的路径不进集合 |
| 保留 PENDING 候选登记、不入队、不 confirm、不调度 | 登记口径不变：`repo.create(task_type="import-books", source="watch", …)`，记录落 PENDING，不触发执行 |

### 问题二：递归目录枚举错误 fail-closed

| 修复要求 | 实现落点 |
| --- | --- |
| 可显式收集目录遍历错误的枚举实现 | `_walk()` 显式栈式 DFS：逐目录 `iterdir()`，不再依赖 `rglob` 生成器外层 `OSError` 兜底 |
| 根目录或任意子目录枚举失败都写入 errors | 每个目录 `iterdir()` 的 `OSError` 追加到 `errors`（携带目录与 `类型: 信息`）；根目录不存在另记一条错误 |
| 存在枚举错误整轮 `WatchScanReport.ok=False` | `ok=not errors`；只要 `errors` 非空即失败，不把不完整扫描报成功 |
| 不把不完整扫描报告为成功 | 枚举失败的子目录内容不参与判定，其余已枚举文件结果照常保留，但整轮状态仍为失败 |
| 单文件 stat / read 失败与目录枚举失败区分 | 单文件 stat / 可读失败仍按 `inaccessible` / `busy` 跳过，不计入目录枚举错误 |

## 三、新增隔离用例与任务书要求对应

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 `books`/`book_files` 正式资料表。

| R1 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| 同一路径、相同 fingerprint 的历史任务，扫描后不重复登记 | `test_history_same_fingerprint_not_reregistered` | PASSED |
| 同一路径大小 / 修改时间变化产生新 fingerprint 后允许生成新候选 | `test_new_version_new_fingerprint_rediscovered` | PASSED |
| 同一路径存在活动 import-books 任务时跳过 | `test_active_import_task_blocks_path` | PASSED |
| 同一路径只有已完成 import-books 历史任务时，新版本仍可被发现 | `test_finished_import_history_does_not_block_new_version` | PASSED |
| 同一路径只有其他任务类型时，不得错误阻止导入扫描 | `test_other_task_type_does_not_block` | PASSED |
| 根目录存在但子目录枚举失败，`ok=False` | `test_subdir_enum_failure_closed_with_partial_discovery` | PASSED |
| 扫描结果保留明确错误信息（目录 + 异常类型） | `test_enum_error_message_preserved` | PASSED |
| 部分文件已发现时，其他子目录发生枚举错误，整轮仍 `ok=False` | `test_subdir_enum_failure_closed_with_partial_discovery` | PASSED |
| 不得因异常静默丢失目录扫描错误 | `test_subdir_enum_failure_closed_with_partial_discovery` / `test_enum_error_message_preserved` | PASSED |

R1 新增用例合计 **7**；A1 测试文件累计 **18** 条（11 既有 + 7 新增）。

## 四、测试读数

| 项 | 读数 | 性质 |
| --- | --- | --- |
| A1 测试文件 | **18 passed**（`test_uv6_a1_watch_scanner.py`，2.58s） | 豆包隔离环境自测 |
| 相关回归（tasks / 既有 ingest 链 + A1，9 个测试文件） | **134 passed**（19.04s） | 豆包隔离环境自测 |
| 全量 | **2558 passed / 17 skipped / 0 failed**（311.47s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | A1 首版全量 2551 passed / 17 skipped；R1 +7 用例 = 2558，skipped 17 一致，0 failed | 无回归 |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端 | — |

> 读数口径：以上为豆包在隔离环境自测结果；**独立复核结论以 ChatGPT 源码复核为准**，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 五、本轮边界与未触碰项

- **未创建常驻监控线程、未创建周期定时器**：扫描器仍为单次 `scan()` 调用，无 `threading`/`Thread`/`QTimer`/`Timer`；无后台循环。
- **未接入真实监控目录**：目录路径由调用方传入；测试全部使用 `tmp_path` 隔离临时目录。
- **未执行真实导入**：未调用 `IngestService` / 入库 handler；候选记录仅登记为 PENDING，不 `confirm`、不入队、不调度、不执行副作用。
- **未绕过受控入口**：任务记录经既有 `TaskRepository` 受控仓储登记；执行前许可 / 授权门禁仍在 handler 层（`grant_tasks` 注入下 fail-closed），本服务不替换该门禁。
- **未连云端、未写正式资料库**：无 `requests`/云客户端引用；`books`/`book_files` 表零写入（测试断言计数为 0）。
- 生产模块改动仅限 A1 扫描器与本测试文件；未修改 `src/` 其他模块、`tests/` 其他文件、指纹台账及历史已通过批次。
- 未重开 F-4a / F-4b / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2；未启动 F-4c；未进入 G 类最终销账；UV-10 生产可信链与其他真实环境挂账未解除。

## 六、待复核与后续

- 待 ChatGPT 再次独立源码复核；复核通过前不宣布 A1 验收通过，不自行开始 A2（批量逐条重跑编排等）。
- 真实目录挂载、长驻线程、文件占用 / 移动边界、真实后端往返等仍归 UV-6 / UV-2 真实环境挂账，本批隔离结果不替代真机验收。
