# NCM2.0 UV-6 A2 R2 批量失败条目异常信息脱敏 · Raw 指纹核验记录

- 复核背景：A2 R1（功能提交 `84bfa503cab4819f55c926ff3a0fa78756ca2581`）定版识别与单项异常隔离已通过；仅发现 `_batch_failed()` 返回的异常原因未经脱敏。本轮只修这一项，不扩大范围。
- 本批 R2 功能提交：`328cfdefea0eeb39dd0311f53f957a0416729d4c`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」A 类第 2 项 R2。未改 A1，未重开其他已通过批次。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行符计数。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、唯一修复点

`TaskActionService._batch_failed()`：异常原因在返回调用方前经既有 `redact()`（`security/audit_service.py`）脱敏，不另造脱敏规则。

- 保留：`task_id`、`phase`（阶段标识）、`type(exc).__name__`（异常类型）；
- 脱敏：异常消息文本 `redact(exc)`；
- 分类不变：仍记 `outcome="failed"`，不伪装 skipped / success；
- 未改单任务 `retry_failed()` 行为；未重构 `_process_one()`；未改定版类型识别、审计门禁、任务状态与重试语义。

改动前后关键行：

```python
# 改动前
"reason": f"[{phase}] {type(exc).__name__}: {exc}",
# 改动后
"reason": f"[{phase}] {type(exc).__name__}: {redact(exc)}",
```

`redact()` 既有规则（保守口径）：凭据 / 令牌键值对（`access_key / secret_key / password / passwd / token / credential / authorization` 等号 / 冒号）与邮箱替换为 `<redacted>`，键名保留。

## 二、交付文件指纹（R2 功能提交 `328cfde`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py` | 200 | 20418 | 20418 | 450 | `1bcadce0d56f8739d91d98df829b96d08c13127f15f09b0fc3df672e096e5fb9` | `b7aeef77eaa17739a1242a037bf4ce0ed958513e` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py` | 200 | 20465 | 20465 | 568 | `ce3ad202f8223085cab8c4918de33509a394565f8708fd26f535c0c81dd5ec80` | `b1a7bbc9af7c7ee38cbbea0f7ddd426cf5aff8ca` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `328cfde`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/328cfdefea0eeb39dd0311f53f957a0416729d4c/_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/328cfdefea0eeb39dd0311f53f957a0416729d4c/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py`

### 与基线 `84bfa50` 字节 / 行数对照

| 文件 | 基线字节 | 基线行数 | R2 字节 | R2 行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `action_service.py` | 20309 | 449 | 20418 | 450 | +109 字节 / +1 行 | `_batch_failed` 原因改走 `redact(exc)` + docstring；逻辑仅一行 |
| `test_uv6_a2_retry_many.py` | 18342 | 508 | 20465 | 568 | +2123 字节 / +60 行 | 新增脱敏参数化回归 4 例（token / password / secret_key / 普通文本） |

`git diff --stat 84bfa50…328cfde`：2 文件，+63 / -2 行。

## 三、回归用例与任务要求对应

| R2 任务要求 | 测试方法 | 结果 |
| --- | --- | --- |
| `token=secret123` 脱敏 | `test_retry_many_failed_reason_redacted`（参数化 `token=secret123`） | PASSED |
| `password=secret456` 脱敏 | 同上（`password=secret456`） | PASSED |
| `secret_key=secret789` 脱敏 | 同上（`secret_key=secret789`） | PASSED |
| 普通错误文本保留可读 | 同上（「归档包损坏，无凭据」，不插 `<redacted>`） | PASSED |
| 原始秘密不出现、对应位置 `<redacted>` | 断言 `secret not in reason` 且 `"<redacted>" in reason` | PASSED |
| 相位与异常类型仍保留 | 断言 `phase == "read_record"`、`"RuntimeError" in reason`、`"[read_record]" in reason` | PASSED |
| 单项仍 failed，后续普通任务正常重试 | 断言该条 `failed`，后续条目 `success` 且有 `new_task_id` | PASSED |
| 汇总数量与 results 一致 | `_assert_summary_matches_results` | PASSED |

## 四、测试读数

| 项 | 命令 | 读数 | 性质 |
| --- | --- | --- | --- |
| A2 测试文件 | `python3 -m pytest tests/test_uv6_a2_retry_many.py -q` | **17 passed**（4.94s） | 豆包隔离环境自测 |
| 相关回归（A1 扫描器 / tasks / 动作 / 归档 / writer batch / ingest 链，11 个测试文件） | `python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_b2_task_action.py tests/test_tasks.py tests/test_task_entry_integration.py tests/test_task_recovery_runtime.py tests/test_archive_task.py tests/test_writer_batch_scope.py tests/test_writer_batch_task.py tests/test_ingest_pipeline.py tests/test_ingest_ignore_j1.py tests/test_ingest_innext_a.py -q` | **154 passed**（22.09s） | 豆包隔离环境自测 |
| 全量 | `python3 -m pytest tests/ -q` | **2584 passed / 17 skipped / 0 failed**（364.39s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | R1 全量 2580 passed / 17 skipped；本批新增 4 例脱敏参数化 → 2584，skipped 17 不变，0 failed | 无回归 | — |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；非 root；未连真实后端 | — | — |

> 读数口径：以上为**豆包在隔离环境自测**结果，不是 ChatGPT 独立验证；独立复核结论以 ChatGPT 源码复核为准，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 五、本轮边界与未触碰项

- 只修改 `src/ncm2/tasks/action_service.py` 与 `tests/test_uv6_a2_retry_many.py`；未改其他生产模块、其他测试文件及既有留证。
- 未新增任务类型 / handler / 线程 / 定时器 / 后台循环；未重构 `_process_one()`；未改定版识别、审计门禁、任务状态与单任务重试语义。
- 未接云端、未执行真实导入、未写正式资料库；未启动 F-4c / G；未重开 A1 及其他已通过批次。

## 六、待复核与后续

- 待 ChatGPT 再次独立源码复核；复核通过前不宣布 A2 验收通过，不自行开始 A2 之后的后台行为。
- 定版类批量合并语义仍挂账：待 N2 迁入独立定版任务链路后，在真实类型上回填合并任务数 / 书目数与批量提交；当前 `merged_tasks / merged_books` 恒 0。
