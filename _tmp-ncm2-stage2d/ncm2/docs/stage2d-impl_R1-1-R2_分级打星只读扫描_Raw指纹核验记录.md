# NCM2.0 · R1-1-R2 分级打星只读扫描（定向修复）· Raw 指纹核验留证记录

> 性质：独立留证（第三轮修复轮提交）。本记录自身 Git blob 不回填核验；功能文件以功能修复提交 SHA 下 Raw 为准。
> 功能分支：`feature/rating-scan-dryrun`（**未合并 `main`**，main 仍为 `21ecf270c8e4a21c12ca6e8e15b931791c4e53a9`）。
> 上轮基线：R1-1-R1 功能提交 `d77adebefeaa0734a241231ba49950de310bfc31`、留证 `d574fdcafa04f66759890907f5cf068db1e13a79`。
> 本轮修复提交：`77b4c8cee30f1bc46b9822c3622fd78463f8d3dc`。
> 环境：Linux 隔离 VM；Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；未连真实后端、未用真实凭据。
> 核验口径：按修复提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 修复轮功能文件指纹（提交 77b4c8c）

| 文件（git 跟踪完整相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- |
| `…/src/ncm2/library/rating_scan_service.py` | 200 | 23113 | 488 | `ac558f476a71f0a30ddf681d689efb4f4e97317f44b7e807455a72347247ec81` | `678b490f8354d15a2371322534f1fe5b2409d55d` | OK |
| `…/tests/test_rating_scan_service.py` | 200 | 17368 | 446 | `e3b2feac61d7645dbc4be2ec95fc1bf5925aaa624db946600693944bab5f5186` | `43e69ed6db5a7f8f73c0bd9d10d55583b6b51bb8` | OK |
| `…/docs/stage2d-impl_R1-1_…_Linux定向_result.txt` | 200 | 3222 | 47 | `a9c7bc63cc86472c5c9797507d8dd3e305937df9334b9d11e188c02d5e809991` | `e4acf50a210ac379c5545736f25f12f086899a5f` | OK |
| `…/docs/stage2d-impl_R1-1_…_full_regression.txt` | 200 | 1109 | 25 | `df6b498f116da3e4374d004c8a6c147b505f27bcc99b8b41ad126fa1ecb26af9` | `c7bd4b91c4346b315a84d268c83d01fadf67a238` | OK |
| `…/docs/stage2d-impl_R1-1_…_交付说明.md` | 200 | 8812 | 95 | `d8a832219eafba9f49082631abd9f14f94a38184f73f09648a13738bb3747a4c` | `2c7df473a5bef280176a2413e0c67ba10ebbf90f` | OK |

Raw 根：`https://raw.githubusercontent.com/loriYu/AO3Reader/77b4c8cee30f1bc46b9822c3622fd78463f8d3dc/<URL编码路径>`
核验汇总：5 文件全部 HTTP 200、逐字节一致、blob 一致，**BAD 0**。

## 2. 本轮修复项对照（第二轮审核三点）

1. **大文件整份全零判断**：新增 `_is_all_zero(p)` 分块流式扫描（块预算 `_ZERO_BLOCK=64KB`，不整本载入内存，遇首个非零字节即返回 False）。填零判定不再只看开头 64KB；只有确认整份文件都是 0x00 才判“正文填零损坏”。保留头尾样本机制，不扩大内存占用。新增 `test_large_head_zero_then_body_not_zero_filled`（开头 64KB 全零、后续有正文，不判填零）与 `test_large_all_zero_file_is_zero_filled_candidate`（真正全零大文件 >64KB 保留填零判定）。
2. **scan_one 待确认识别**：新增 `_row_by_id` 直查台账行（含待确认）；`scan_one` 区分真实不存在 / 存在但 `needs_confirm=True`（不参与定级扫描，返回明确待确认状态与原因，进人工复核层）/ 正常可扫描。批量 `scan()` 仍经 `_candidate_rows()` 排除待确认，既有规则未改。新增 `test_scan_one_distinguish_missing_pending_normal`，三种状态清楚区分并断言批量只纳入正常候选。
3. **零字节与短字数边界**：过短残篇判定后移到正文读取之后，且仅在存在非空正文样本（`body_nonempty=True`）时按 chars 触发；零字节空文件不凭可能过期 / 不可靠的 chars 元数据进入“过短残篇”自动待删档，保留“空文件(无正文)”独立原因并进人工复核。新增 `test_zero_byte_file_chars_zero_not_short_auto`（chars=0 零字节文件）。

## 3. 改动范围证明

- 相对 R1-1-R1 功能提交 `d77adeb`：改动服务源码、测试、两份日志与交付说明；`models.py` 本轮**未改动**（首轮纯新增的数据结构保持不变）。
- 未改配置、未改其他源码 / 测试；未夹带 `__pycache__/`、`dev/`、`logs/`、既有 UV-7A/7B 待复核设计稿。
- 服务内 session 仅 `select`（3 处）；无 `add/commit/delete`、无文件写、无 HTTP / 云端调用、无 Writer 实例化（grep 命中仅为模块注释）。
- 修复提交后功能分支已推远端；`origin/main` 仍为 `21ecf27…`，未合并。

## 4. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 范围 | 命令 | 结果 |
| --- | --- | --- |
| 定向 | `pytest tests/test_rating_scan_service.py -q` | 23 passed / 0 failed / 0 skipped（19 旧 + 4 新） |
| 相邻回归 | reader / 完结扫描 / 识别 / 作者回退 / 策略等 | 88 passed / 0 failed / 0 skipped |
| 全量 | `pytest -q` | 2607 passed / 17 skipped / 0 failed（484.26s / 约 8 分 04 秒） |

- 计数对照：R1-1-R1 全量 2603 + 本批新增 4 = 2607；17 skipped 为既有平台分支，非本批新增。
- warnings 为既有 zipfile 重名提示与 SQLAlchemy 弃用告警，非本批引入。

## 5. 只读与边界声明

- 不构造 Writer，不写 `books.rating` 及任何元数据；不写文件、不触云端；扫描前后库字段与文件字节 / 数量不变（用例内快照断言）。
- 未接通 UI、未做受控回填（apply 后置到受控写回批次，复用既有 Writer + 审计闸门）。
- 未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未操作正式数据库与用户资料，未做发布 / 安装 / 回滚；未引入企业级 / 多人 / 跨机器要求。
- 隔离 VM 无头无显示环境，本批为服务层 / 隔离单测口径，**不等于打包验证通过或用户试用可用**。
- 已关闭批次继续有效，不重开、不返工；UV-10、部署专题、F-4c 维持 BLOCKED。
- 本留证不构成 ChatGPT 独立复核结论；审核通过前不合并 main、不进入构建交付。
