# NCM2.0 UV-6 A1 R1.3 空监控目录参数 fail-closed · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `a0bf972b66f58fd8a450112afb45dec1c451a227`（= `origin/main`，R1.2 留证；开工前平齐）。
- 本批 R1.3 功能提交：`b664bb9da700c3a9fb0ff15c7ec6498ecac738ca`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 1 项 R1.3 定点修复。仅修 A1 扫描器与必要测试，不改其他生产模块、不改已通过批次；不启动 A2，不进 F-4c / G。
- 复核背景：ChatGPT 读取 R1.2 固定提交扫描器及测试后，确认 R1.2 两项通过，另发现入口参数问题——`Path(str(raw or ""))` 会把 `""`/`None` 落到当前工作目录 `.`，可能意外扫描程序工作目录。本批仅对该问题定点修复。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 行数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文件指纹（R1.3 功能提交 `b664bb9`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 200 | 12804 | 12804 | 309 | `c839caaae5b2f39de4f10cbdb14c9d24e93c7f956db450ecc5a27dbd3292d7fc` | `b9a6e96ba5cc0da93d7737544cf98684ae9b6d52` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 200 | 22561 | 22561 | 632 | `e2c74cc7a9bf95812dc739edd66eebbae363a3e621d2873f9c43ead842d54fa6` | `715b2dab7d8fe943eb64dfc1a92775256ec82301` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `b664bb9`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/b664bb9da700c3a9fb0ff15c7ec6498ecac738ca/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/b664bb9da700c3a9fb0ff15c7ec6498ecac738ca/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py`

### 与上一轮（R1.2 `25f4895`）行数 / 字节差异对照

| 文件 | R1.2 字节 | R1.2 行数 | R1.3 字节 | R1.3 行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `watch_scanner.py` | 12322 | 302 | 12804 | 309 | +482 字节 / +7 行 | `scan()` 开头增加空 / 空白目录项校验分支与注释；模块 docstring 补无效目录项口径 |
| `test_uv6_a1_watch_scanner.py` | 21214 | 597 | 22561 | 632 | +1347 字节 / +35 行 | 新增参数化空目录项用例（`""` / `None` / `"   "`）与一条无效+合法目录组合用例 |

行数按字节内换行符计数；增量与 `git diff --stat`（scanner +9 行变动、test +35 行新增）一致。

## 二、R1.3 修复点与落点

| 修复要求 | 实现落点 |
| --- | --- |
| 构造 Path 前验证原始目录项 | `scan()` 先取 `text = "" if raw is None else str(raw)`，再判 `text.strip()` |
| None、空串、纯空白视为无效 | `not text.strip()` 命中即无效；正常路径内部空格不受影响 |
| 无效项不转成 `Path(".")`、不进 `_walk` | 命中后 `continue`，不构造参与枚举的有效目录，不调用 `_walk` |
| 无效项记入 errors，整轮 `ok=False` | 记错误「监控目录为空或纯空白，拒绝作为扫描目录: …」；`errors` 非空使 `ok=False` |
| 一个无效项不阻断其他合法目录 | 循环内逐项处理，无效项 `continue` 后继续扫描后续合法目录；但整轮保留失败状态 |
| 正常绝对 / 相对路径行为不变 | 非空白路径仍走原符号链接 / 存在性 / 枚举流程，未改动 |

## 三、隔离用例与任务书要求对应

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 `books`/`book_files` 正式资料表；断言以候选记录数与报告状态为准，不依赖开发者机器真实当前工作目录内容。

| R1.3 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| `scan([""])` 不扫当前工作目录、无候选、`ok=False` | `test_empty_or_blank_watch_dir_rejected`（参数化 `""`） | PASSED |
| `scan([None])` 不扫当前工作目录、无候选、`ok=False` | 同上（参数化 `None`） | PASSED |
| `scan(["   "])` 不扫当前工作目录、无候选、`ok=False` | 同上（参数化 `"   "`） | PASSED |
| 无效项 + 合法临时目录：合法仍扫描，整轮 `ok=False`，错误保留无效原因 | `test_invalid_dir_does_not_block_legal_dir` | PASSED |

R1.3 新增用例合计 **4**（参数化 3 条 + 组合 1 条）；A1 测试文件累计 **27** 条（11 A1 首版 + 7 R1 + 4 R1.1 + 1 R1.2 + 4 R1.3）。

## 四、测试读数

| 项 | 读数 | 性质 |
| --- | --- | --- |
| A1 测试文件 | **27 passed**（`test_uv6_a1_watch_scanner.py`，5.43s） | 豆包隔离环境自测 |
| 相关回归（tasks / 既有 ingest 链 + A1，9 个测试文件） | **143 passed**（36.12s） | 豆包隔离环境自测 |
| 全量 | **2567 passed / 17 skipped / 0 failed**（705.05s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | R1.2 全量 2563 passed / 17 skipped；R1.3 +4 用例 = 2567，skipped 17 一致，0 failed | 无回归 |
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
