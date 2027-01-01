# NCM2.0 · R1-1-R1 分级打星只读扫描（定向修复）· Raw 指纹核验留证记录

> 性质：独立留证（第二次修复轮提交）。本记录自身 Git blob 不回填核验；功能文件以功能修复提交 SHA 下 Raw 为准。
> 功能分支：`feature/rating-scan-dryrun`（**未合并 `main`**，main 仍为 `21ecf270c8e4a21c12ca6e8e15b931791c4e53a9`）。
> 首轮功能提交：`1b1b85ecb32f008bbf04ae06b082b140466e1777`；首轮留证：`fcdc05c34f9655916c783704c608eb0990c94f2f`。
> 本轮修复提交：`d77adebefeaa0734a241231ba49950de310bfc31`。
> 环境：Linux 隔离 VM；Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；未连真实后端、未用真实凭据。
> 核验口径：按修复提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 修复轮功能文件指纹（提交 d77adeb）

| 文件（git 跟踪完整相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- |
| `…/src/ncm2/library/rating_scan_service.py` | 200 | 20102 | 436 | `c01e0d2443b81a4f8ce5dacda6036e23b870e10b0a0813a6b4beb2da3fc45a8b` | `6d9ed48fdaff92d079f7063c7108f8bb030b1e29` | OK |
| `…/tests/test_rating_scan_service.py` | 200 | 14129 | 374 | `d9b904b1cb97d2213a0aff0c96e34087231754355f3a5cb25cef10382c7a485e` | `aa04f5f0a7d3a6835805620b945a21219252696f` | OK |
| `…/docs/stage2d-impl_R1-1_…_Linux定向_result.txt` | 200 | 2648 | 42 | `9a552a4f9bbf47768ad4042781fe3908c31e9e2b59784f189afae61b66948c33` | `80c4cbefc4fbe9020af3764fed6a79fc7101db38` | OK |
| `…/docs/stage2d-impl_R1-1_…_full_regression.txt` | 200 | 994 | 22 | `3ecba27ffe009ab4e9ea7afe83640461773c24866f94505f44a6eb465bca5cda` | `0921ed09f001a89e5e53b79317e11ec6b4ed9bfd` | OK |
| `…/docs/stage2d-impl_R1-1_…_交付说明.md` | 200 | 7346 | 85 | `d16ea04b1d52cbc2a65f5838d6707816e23b97a4c2a017e5a94280a1fabfe4f6` | `fa532922c2ffe81c6e610149cea5aa571823de48` | OK |

Raw 根：`https://raw.githubusercontent.com/loriYu/AO3Reader/d77adebefeaa0734a241231ba49950de310bfc31/<URL编码路径>`
核验汇总：5 文件全部 HTTP 200、逐字节一致、blob 一致，**BAD 0**。

## 2. 本轮修复项对照（审核五点）

1. **scan_one 副本识别**：单本扫描改为经 `_all_ledgers()` 取全库在册候选并同 SHA256 聚合；正本选择（有本地路径优先，其次 book_id 序）与批量共用 `_pick_duplicate_keeps`。新增 `test_scan_one_detects_duplicate_copy_across_library`。
2. **头尾采样**：`_read_bounded` 分段读开头 64KB / 结尾 16KB，尾部取自真实末尾；不整本入内存；编码判定复用 `decode_bytes`，尾部按探测编码解码。新增 `test_large_file_tail_sample_read_from_real_end`（>64KB，尾部含共享上传标识）。
3. **空文件 / 填零区分**：零字节记“空文件(无正文)”，不按填零损坏压档；非空全零保留填零损坏。新增 `test_zero_byte_file_not_treated_as_zero_filled`、`test_all_zero_file_is_zero_filled_candidate`。
4. **缺正文分层**：无记录 / 路径缺失 / 策略拒绝 / 读取失败，`readable=False` 且无硬损坏证据时保守 `UNRATED / SUSPECT / REVIEW`，不标 auto，记录原因。新增 `test_missing_local_path_…`、`test_nonexistent_local_path_…`、`test_policy_rejected_path_…`。
5. **只读边界**：未引入 Writer、数据库写回、文件写入或云端调用；未改既有字段与其他批次；保留原有 12 用例。

## 3. 改动范围证明

- 相对首轮功能提交 `1b1b85e`：改动 `rating_scan_service.py`、`test_rating_scan_service.py` 与三份文档；`models.py` 本轮**未再改动**（首轮纯新增 49 行保持不变）。
- 未改配置、未改其他源码 / 测试；未夹带 `__pycache__/`、`dev/`、`logs/`、既有 UV-7A/7B 待复核设计稿。
- 修复提交后功能分支已推远端；`origin/main` 仍为 `21ecf27…`，未合并。

## 4. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 范围 | 命令 | 结果 |
| --- | --- | --- |
| 定向 | `pytest tests/test_rating_scan_service.py -q` | 19 passed / 0 failed / 0 skipped |
| 相邻回归 | reader / 完结扫描 / 识别服务 / 作者回退 | 54 passed |
| 全量 | `pytest -q` | 2603 passed / 17 skipped / 0 failed（488.19s） |

- 计数对照：首轮全量 2596 + 本批新增 7 = 2603；17 skipped 为既有平台分支，非本批新增。
- warnings 为既有 zipfile 重名提示与 SQLAlchemy 弃用告警，非本批引入。

## 5. 只读与边界声明

- 服务内 session 仅 `select` 读取；无 `add/commit`、无文件写、无云端 / HTTP 调用；`_RE_URL` 等正则仅用于水印样本匹配。
- 未接通 UI、未做受控回填（apply 后置到受控写回批次，复用既有 Writer + 审计闸门）。
- 未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未操作正式数据库与用户资料，未做发布 / 安装 / 回滚；未引入企业级 / 多人 / 跨机器要求。
- 隔离 VM 无头无显示环境，本批为服务层 / 隔离单测口径，**不等于打包验证通过或用户试用可用**。
- 已关闭批次继续有效，不重开、不返工；UV-10、部署专题、F-4c 维持 BLOCKED。
- 本留证不构成 ChatGPT 独立复核结论；审核通过前不合并 main、不进入构建交付。
