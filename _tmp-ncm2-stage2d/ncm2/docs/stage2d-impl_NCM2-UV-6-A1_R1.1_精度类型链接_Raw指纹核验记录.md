# NCM2.0 UV-6 A1 R1.1 精度 / 任务类型 / 符号链接 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `949e185218c5f5f66397fd2884b6e657673a8ac6`（= `origin/main`，R1 留证；开工前平齐）。
- 本批 R1.1 功能提交：`403968fd6dc53602669f70b6b9a23c20a19d2f0a`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 1 项 R1.1 定点修复。仅修 A1 扫描器与必要测试，不改其他生产模块、不改已通过批次；不启动 A2，不进 F-4c / G。
- 复核背景：ChatGPT 读取 R1 固定提交源码和测试后，确认前两项原始问题已基本修复，另指出三个新边界问题——①fingerprint 修改时间精度截断到整数秒；②历史 fingerprint 去重未限定任务类型；③DFS 会跟随目录符号链接。本批仅对这三点定点修复。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 行数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文件指纹（R1.1 功能提交 `403968f`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 200 | 11898 | 11898 | 296 | `875b04ab79484c417e9f2c1450525f66861a9fd06fc377327d992176929cf3e8` | `1fd2ff7af4ea62d93428a19eb0d21c2c71fd0894` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 200 | 19638 | 19638 | 553 | `05d19013619c79e5651146abf5aab51dfcf8bac796eb6e158b2a30e921320349` | `b01a9de8172f1ee725ba08672b451326d1add725` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `403968f`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/403968fd6dc53602669f70b6b9a23c20a19d2f0a/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/403968fd6dc53602669f70b6b9a23c20a19d2f0a/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py`

### 与上一轮（R1 `a9dd1b7`）行数 / 字节差异对照

| 文件 | R1 字节 | R1 行数 | R1.1 字节 | R1.1 行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `watch_scanner.py` | 10875 | 280 | 11898 | 296 | +1023 字节 / +16 行 | 指纹改用 `st_mtime_ns` 并补注释；历史指纹集合加 `import-books` 类型过滤；`_walk` 增加符号链接不跟随分支；模块 docstring 补充去重与链接口径 |
| `test_uv6_a1_watch_scanner.py` | 16106 | 455 | 19638 | 553 | +3532 字节 / +98 行 | 新增 4 条隔离用例（精度、跨类型同指纹、外部链接、祖先循环链接）及一个 `_symlink_or_skip` 平台跳过辅助函数 |

行数按字节内换行符计数；增量与 `git diff --stat`（scanner +32 行变动、test +98 行新增）一致。

## 二、R1.1 修复点与落点

### 问题一：fingerprint 修改时间精度

| 修复要求 | 实现落点 |
| --- | --- |
| 使用高精度修改时间参与 fingerprint，优先 `st_mtime_ns` | `_classify_one` 用 `stat.st_mtime_ns` 构造指纹；`_fingerprint(path, size, mtime_ns)` 直接拼接纳秒值，不再 `int(mtime)` 截断 |
| 保持路径 + 大小 + 修改时间的既定语义 | 指纹三元组结构不变，仅修改时间字段由秒级改为纳秒级 |
| 同路径、相同大小、同一秒内改动产生不同 fingerprint | 同长度不同内容的文件，`mtime_ns` 不同即生成新指纹；旧历史记录不挡新版本 |
| 同一文件未改变重复扫描仍去重 | 未改动文件 `mtime_ns` 不变，指纹不变，既有 `already` 去重路径保持不变（由既有重复扫描用例覆盖） |

### 问题二：历史 fingerprint 限定任务类型

| 修复要求 | 实现落点 |
| --- | --- |
| 历史 fingerprint 去重只查询 import-books 任务 | `_history_fingerprints()` 遍历时增加 `record.task_type == IMPORT_TASK_TYPE` 过滤 |
| 其他任务类型相同 fingerprint 不阻止导入扫描 | 非导入任务的 fingerprint 不进历史集合；扫描时不会命中 `already` |
| 活动路径去重规则保持不变 | `_active_import_paths()` 仍只统计活动态 `import-books`，未改动 |

### 问题三：禁止递归跟随目录符号链接

| 修复要求 | 实现落点 |
| --- | --- |
| 不递归进入符号链接指向的目录 | `_walk` 在目录判读前先 `child.is_symlink()`：链接项记为 `ignored` 并跳过，不入栈、不作为文件判定 |
| 不扫监控目录之外的链接目标 | 链接目标路径不参与 `iterdir` / stat / 候选登记；外部目录文件不出现在 `discovered` |
| 防止指向祖先目录的循环链接无限递归 | 符号链接一律不入栈，循环回环无法重复入栈；扫描在有限步内结束 |
| 平台不支持符号链接时明确 skip | 测试辅助 `_symlink_or_skip` 捕获 `OSError` / `NotImplementedError` / `AttributeError` 后 `pytest.skip` 并注明原因，不伪造通过 |

## 三、新增隔离用例与任务书要求对应

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 `books`/`book_files` 正式资料表。

| R1.1 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| 同路径、相同大小、同一秒内改动产生不同 fingerprint，允许新版本被发现 | `test_same_size_same_second_new_mtime_ns_discovered` | PASSED |
| 同一文件未改变重复扫描仍去重 | 既有 `test_repeat_scan_history_no_duplicate`（未改动，继续覆盖） | PASSED |
| 其他任务类型相同 fingerprint 不阻止导入扫描（跨类型同指纹用例） | `test_other_task_type_same_fingerprint_does_not_block` | PASSED |
| 指向监控目录外部的符号链接目录不跟随 | `test_symlink_to_external_dir_not_followed` | PASSED |
| 指回祖先目录的循环链接不造成无限递归 | `test_symlink_to_ancestor_not_infinite` | PASSED |
| 不支持创建符号链接的平台明确标记跳过 | `_symlink_or_skip`（两链接用例共用；本 Linux VM 支持，未触发 skip） | — |

R1.1 新增用例合计 **4**；A1 测试文件累计 **22** 条（11 A1 首版 + 7 R1 + 4 R1.1）。

## 四、测试读数

| 项 | 读数 | 性质 |
| --- | --- | --- |
| A1 测试文件 | **22 passed**（`test_uv6_a1_watch_scanner.py`，4.53s） | 豆包隔离环境自测 |
| 相关回归（tasks / 既有 ingest 链 + A1，9 个测试文件） | **138 passed**（33.40s） | 豆包隔离环境自测 |
| 全量 | **2562 passed / 17 skipped / 0 failed**（682.01s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | R1 全量 2558 passed / 17 skipped；R1.1 +4 用例 = 2562，skipped 17 一致，0 failed | 无回归 |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端 | — |

> 读数口径：以上为豆包在隔离环境自测结果；**独立复核结论以 ChatGPT 源码复核为准**，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 五、本轮边界与未触碰项

- **未创建常驻监控线程、未创建周期定时器**：扫描器仍为单次 `scan()` 调用，无 `threading`/`Thread`/`QTimer`/`Timer`；无后台循环。
- **未接入真实监控目录**：目录路径由调用方传入；测试全部使用 `tmp_path` 隔离临时目录。
- **未执行真实导入**：未调用 `IngestService` / 入库 handler；候选记录仅登记为 PENDING，不 `confirm`、不入队、不调度、不执行副作用。
- **未绕过受控入口**：任务记录经既有 `TaskRepository` 受控仓储登记；执行前许可 / 授权门禁仍在 handler 层，本服务不替换该门禁。
- **未连云端、未写正式资料库**：无 `requests`/云客户端引用；`books`/`book_files` 表零写入。
- 生产模块改动仅限 A1 扫描器与本测试文件；未修改 `src/` 其他模块、`tests/` 其他文件、指纹台账及历史已通过批次。
- 未重开 F-4a / F-4b / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2；未启动 F-4c；未进入 G 类最终销账；UV-10 生产可信链与其他真实环境挂账未解除。

## 六、待复核与后续

- 待 ChatGPT 再次独立源码复核；复核通过前不宣布 A1 验收通过，不自行开始 A2（批量逐条重跑编排等）。
- 真实目录挂载、长驻线程、文件占用 / 移动边界、真实后端往返等仍归 UV-6 / UV-2 真实环境挂账，本批隔离结果不替代真机验收。
