# NCM2.0 UV-6 A1 R1.4 当前工作目录误扫描回归测试补强 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `642fbe3d57cbc5576f1d0d8ea662de42b8b297ab`（= `origin/main`，R1.3 留证；开工前平齐）。R1.3 生产源码修复已确认正确，**本轮只补测试，不改生产代码**。
- 本批 R1.4 测试提交：`ec1ab8d824882babc7ebf5f9ec420f09f95050a4`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 1 项 R1.4 测试补强。唯一允许修改文件为 `tests/test_uv6_a1_watch_scanner.py`；未改 `src/`、其他测试文件及既有留证。
- 补强背景：R1.3 空目录项 fail-closed 已由生产源码修复；本轮补回归测试，真正构造「当前工作目录中存在可发现文件」的条件，证明空参数不会退化为扫描 cwd，并以 spy 断言无效参数未触发 `_walk`。
- 核验口径：按测试提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文件指纹（R1.4 测试提交 `ec1ab8d`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 200 | 23536 | 23536 | 654 | `7984935e0286e0e8b20261815bc794af0a0e281260b768bc62add82bb3d65435` | `e833ed30a7e816e4c7383ffe3852be4765953e38` | OK（逐字节 `cmp` 一致） |

Raw 地址（测试提交 `ec1ab8d`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/ec1ab8d824882babc7ebf5f9ec420f09f95050a4/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py`

### 生产源码未改动核验

`git diff b664bb9… ec1ab8d… -- src/` 为空（0 字节）；扫描器 blob 与 R1.3 一致：

| 文件 | 字节 | 物理行数 | SHA256 | Git blob SHA |
| --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 12804 | 309 | `c839caaae5b2f39de4f10cbdb14c9d24e93c7f956db450ecc5a27dbd3292d7fc` | `b9a6e96ba5cc0da93d7737544cf98684ae9b6d52` |

### 与 R1.3 测试文件行数 / 字节差异对照

| 文件 | R1.3 字节 | R1.3 行数 | R1.4 字节 | R1.4 行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `test_uv6_a1_watch_scanner.py` | 22561 | 632 | 23536 | 654 | +975 字节 / +22 行 | 空目录项参数化用例补强：`monkeypatch.chdir` 隔离 cwd、cwd 放置可受理 TXT、`_walk` spy 计数与更明确的错误信息断言 |

物理行数按字节内换行符计数；增量与 `git diff --stat`（+25 行 / -3 行）一致。

## 二、补强点与落点

| 补强要求 | 实现落点 |
| --- | --- |
| 切换测试当前工作目录到隔离临时目录 | 参数化用例注入 `monkeypatch`，`monkeypatch.chdir(tmp_path)` |
| 在 cwd 直接放置可受理 `.txt`，构造可被发现的条件 | `_touch(tmp_path, "当前工作目录可发现.txt")` |
| 覆盖 `""` / `None` / `"   "` 三种输入 | 既有 `@pytest.mark.parametrize("bad", ["", None, "   "])` 保留并强化 |
| 断言 `ok=False`、`discovered=()`、无新增记录、错误信息完整 | 四条断言保留，错误信息改为完整串「监控目录为空或纯空白，拒绝作为扫描目录」 |
| spy/mock 断言无效参数未触发 `_walk` | 包装 `scanner._walk` 为 `spy_walk` 计数；扫描后断言 `walked == []` |
| 保留「无效项 + 合法临时目录」组合用例 | `test_invalid_dir_does_not_block_legal_dir` 未改动：合法目录仍出候选，整轮 `ok=False`，错误原因保留 |

**spy 有效性反证**：隔离环境单独跑过对照——合法目录路径下 `_walk` 被调用 1 次、产生 1 条候选；空输入下调用 0 次。确认 spy 确实挂接成功，`walked == []` 不是空断言走过场。

## 三、隔离用例与任务书要求对应

隔离环境：临时目录 + 隔离 SQLite + `monkeypatch.chdir`；不连云端、不写 `books`/`book_files` 正式资料表；不依赖开发者机器真实 cwd 内容。

| R1.4 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| `scan([""])` 不扫 cwd、无候选、`ok=False` | `test_empty_or_blank_watch_dir_rejected`（参数化 `""`） | PASSED |
| `scan([None])` 不扫 cwd、无候选、`ok=False` | 同上（参数化 `None`） | PASSED |
| `scan(["   "])` 不扫 cwd、无候选、`ok=False` | 同上（参数化 `"   "`） | PASSED |
| 无效参数未触发 `_walk`（spy 断言） | 同上（`walked == []`） | PASSED |
| 无效项 + 合法目录：合法仍出候选、整轮失败、错误保留 | `test_invalid_dir_does_not_block_legal_dir` | PASSED |

本轮未新增用例条数；A1 测试文件累计 **27** 条（11 A1 首版 + 7 R1 + 4 R1.1 + 1 R1.2 + 4 R1.3）。

## 四、测试读数

| 项 | 命令 | 读数 | 性质 |
| --- | --- | --- | --- |
| A1 测试文件 | `python3 -m pytest tests/test_uv6_a1_watch_scanner.py -q` | **27 passed**（5.58s） | 豆包隔离环境自测 |
| 相关回归（tasks / 既有 ingest 链 + A1，9 个测试文件） | `python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_tasks.py tests/test_ingest_pipeline.py tests/test_ingest_ignore_j1.py tests/test_ingest_innext_a.py tests/test_task_entry_integration.py tests/test_b2_task_action.py tests/test_archive_task.py tests/test_writer_batch_task.py -q` | **143 passed**（36.43s） | 豆包隔离环境自测 |
| 全量 | `python3 -m pytest tests/ -q` | **2567 passed / 17 skipped / 0 failed**（639.50s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | R1.3 全量 2567 passed / 17 skipped；本轮仅补强现有用例、未增条数，全量保持 2567，skipped 17 一致，0 failed | 无回归 | — |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端 | — | — |

> 读数口径：以上为**豆包在隔离环境自测**结果，不是 ChatGPT 独立验证；独立复核结论以 ChatGPT 源码复核为准，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 五、本轮边界与未触碰项

- **未改生产源码**：`src/` diff 为 0；未重构扫描器，未调整任何生产判定逻辑。
- **未创建常驻监控线程、定时器或后台循环**：无 `threading`/`Thread`/`QTimer`/`Timer`。
- **未接入真实监控目录**：测试使用 `tmp_path` 与 `monkeypatch.chdir` 隔离目录。
- **未执行真实导入**：未调用 `IngestService` / 入库 handler；候选记录仅登记为 PENDING。
- **未连云端、未写正式资料库**：无 `requests`/云客户端引用；`books`/`book_files` 表零写入。
- 未修改其他测试文件、指纹台账及历史已通过批次；未重开 F-4a / F-4b / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2；未启动 F-4c；未进入 G；UV-10 等真实环境挂账未解除。

## 六、待复核与后续

- 待 ChatGPT 再次独立源码复核；复核通过前不宣布 A1 验收通过，不自行开始 A2（批量逐条重跑编排等）。
- 真实目录挂载、长驻线程、文件占用 / 移动边界、真实后端往返等仍归 UV-6 / UV-2 真实环境挂账，本批隔离结果不替代真机验收。
