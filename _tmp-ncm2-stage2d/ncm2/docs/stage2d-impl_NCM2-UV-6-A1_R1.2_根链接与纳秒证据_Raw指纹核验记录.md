# NCM2.0 UV-6 A1 R1.2 根目录符号链接与纳秒测试证据 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `46248f88991339d99f8532f33b37598791d28fae`（= `origin/main`，R1.1 留证；开工前平齐）。
- 本批 R1.2 功能提交：`25f489557b9ab0ce2f2de76c3b7720c9822fae85`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 1 项 R1.2 定点修复。仅修 A1 扫描器与必要测试，不改其他生产模块、不改已通过批次；不启动 A2，不进 F-4c / G。
- 复核背景：ChatGPT 读取 R1.1 固定提交扫描器、测试及留证后，确认三项修复主体通过，另指出两点——①监控根目录本身为符号链接时仍会被 `is_dir()` 跟随；②纳秒用例未严格断言同大小、同整数秒。本批仅对这两点定点处理。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 行数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文件指纹（R1.2 功能提交 `25f4895`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 200 | 12322 | 12322 | 302 | `47a6c83c1a5f135c960b2d36f11175cc581b9c3aa4d17d3226195e301da66f0d` | `ea4c496fadeae98bb696f7ced2e76dafe4f8db2d` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 200 | 21214 | 21214 | 597 | `1d140aeea1102d384118eae671a0f3cbe059649e7aa2da0189755c617f8ba25a` | `ee4b2874856cca317439c1903b6240f40edb9104` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `25f4895`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/25f489557b9ab0ce2f2de76c3b7720c9822fae85/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/25f489557b9ab0ce2f2de76c3b7720c9822fae85/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py`

### 与上一轮（R1.1 `403968f`）行数 / 字节差异对照

| 文件 | R1.1 字节 | R1.1 行数 | R1.2 字节 | R1.2 行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `watch_scanner.py` | 11898 | 296 | 12322 | 302 | +424 字节 / +6 行 | `scan()` 进入 `_walk` 前增加根目录 `is_symlink()` 拒绝分支及可区分错误；模块 docstring 补根目录链接口径 |
| `test_uv6_a1_watch_scanner.py` | 19638 | 553 | 21214 | 597 | +1576 字节 / +44 行 | 新增 1 条根目录外部链接用例；纳秒用例严格化（同大小 / 同秒 / 纳秒不同断言 + 显式 `utime`） |

行数按字节内换行符计数；增量与 `git diff --stat`（scanner +8 行变动、test +52 行变动）一致。

## 二、R1.2 修复点与落点

### 问题一：监控根目录符号链接拒绝跟随

| 修复要求 | 实现落点 |
| --- | --- |
| 进入 `_walk()` 前明确检查根目录是否为符号链接 | `scan()` 在 `is_dir()` 判断之前先 `directory.is_symlink()` |
| 根目录是符号链接时不进入链接目标 | 命中链接直接 `continue`，不调用 `_walk`、不枚举目标内容 |
| 返回明确、可区分的错误，不伪装成功扫描 | 记错误「监控目录为符号链接，拒绝跟随链接目标: …」；`errors` 非空使整轮 `ok=False` |
| 普通真实目录扫描行为不变 | 非链接目录仍走原 `_walk` 枚举流程，未改动 |
| 子目录 / 文件符号链接不跟随规则保持 | 既有 `_walk` 内 `is_symlink()` 跳过分支未改动 |

### 问题二：纳秒级测试严格验证同秒、同大小

| 修复要求 | 实现落点 |
| --- | --- |
| 记录首次扫描时的 `st_size` 与 `st_mtime_ns` | 改造后用例先取 `old_st`，记录 `old_size` / `old_ns` |
| 修改内容后字节长度完全相同 | 覆盖写两段等长中文内容，断言 `new_st.st_size == old_size` |
| 显式设置新 mtime_ns：不同但同一整数秒 | 按 `same_second = old_ns // 1e9` 计算 `new_ns`，`os.utime` 显式落盘，不依赖自然写入时间 |
| 显式断言大小相同、整数秒相同、纳秒不同 | 三条断言：`st_size` 相等、`mtime_ns != old_ns`、`mtime_ns // 1e9 == old_ns // 1e9` |
| 证明新 fingerprint 不同、允许新候选 | 二次扫描产生新候选记录，历史记录不挡，`already` 不命中 |

## 三、隔离用例与任务书要求对应

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 `books`/`book_files` 正式资料表。

| R1.2 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| 根目录传入指向外部目录的符号链接，外部 TXT 不入队 | `test_root_symlink_to_external_dir_not_accepted` | PASSED |
| 报告明确表明根链接未被接受，不伪装普通成功扫描 | 同上（`ok=False`、`discovered=()`、`repo.list()=0`、错误含「符号链接 / 拒绝跟随」） | PASSED |
| 同大小、同秒、纳秒不同的严格证据 | `test_same_size_same_second_new_mtime_ns_discovered`（改造严格化） | PASSED |
| 不依赖自然写入恰好落在同一秒的偶然条件 | 显式 `utime` 落新 `mtime_ns`，同秒由计算保证 | PASSED |
| 平台不支持符号链接时明确 skip | `_symlink_or_skip` 捕获 `OSError` / `NotImplementedError` / `AttributeError` 后 `pytest.skip` 注明原因 | 本 Linux VM 支持，未触发 skip |

R1.2 新增用例 **1**；A1 测试文件累计 **23** 条（11 A1 首版 + 7 R1 + 4 R1.1 + 1 R1.2）。

## 四、测试读数

| 项 | 读数 | 性质 |
| --- | --- | --- |
| A1 测试文件 | **23 passed**（`test_uv6_a1_watch_scanner.py`，4.71s） | 豆包隔离环境自测 |
| 相关回归（tasks / 既有 ingest 链 + A1，9 个测试文件） | **139 passed**（35.04s） | 豆包隔离环境自测 |
| 全量 | **2563 passed / 17 skipped / 0 failed**（705.67s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | R1.1 全量 2562 passed / 17 skipped；R1.2 +1 用例 = 2563，skipped 17 一致，0 failed | 无回归 |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端；支持创建符号链接 | — |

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
