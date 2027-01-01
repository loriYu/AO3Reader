# NCM2.0 · R1-1-R3 分级打星只读扫描（定向修复）· Raw 指纹核验留证记录

> 性质：独立留证（第四轮修复轮提交）。本记录自身 Git blob 不回填核验；功能文件以功能修复提交 SHA 下 Raw 为准。
> 功能分支：`feature/rating-scan-dryrun`（**未合并 `main`**，main 仍为 `21ecf270c8e4a21c12ca6e8e15b931791c4e53a9`）。
> 上轮基线：R1-1-R2 功能提交 `77b4c8cee30f1bc46b9822c3622fd78463f8d3dc`、留证 `2c01a82203aa5fc698d9d529ecd43faf413094de`。
> 本轮修复提交：`b2fe50f55823084c0c9af96eca28138c723406f9`。
> 环境：Linux 隔离 VM；Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；未连真实后端、未用真实凭据。
> 核验口径：按修复提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 修复轮功能文件指纹（提交 b2fe50f）

| 文件（git 跟踪完整相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- |
| `…/src/ncm2/library/rating_scan_service.py` | 200 | 23963 | 499 | `8289a79058770d6c80ef3c4ca2c2eb01a852cf1941fb0b6648904c9ea2559fa6` | `a34381db5d80dd0320662e731d8da3516a713231` | OK |
| `…/tests/test_rating_scan_service.py` | 200 | 18423 | 469 | `96dd5c36df71cb1738d209cd9e85061a1cc48138b953b6e07aa47081038ff383` | `01a0cb3cb25b28249bf36fa0f41af39a192027c7` | OK |
| `…/docs/stage2d-impl_R1-1_…_Linux定向_result.txt` | 200 | 3391 | 49 | `51323dd5f65d53da962f7759484658f0fcc6e4a5f0557b7a4c449d8c173d6a75` | `3752e9671ad3b890ef2b4096da113066ca0f19d0` | OK |
| `…/docs/stage2d-impl_R1-1_…_full_regression.txt` | 200 | 1108 | 25 | `fddbdb9ea300e7fe52ccf290da57f3d2c18ab678c281f73b737251586bbe8f62` | `4abb6e5f5f1bdb99d8a837a4caf51bfbfcc43f5f` | OK |
| `…/docs/stage2d-impl_R1-1_…_交付说明.md` | 200 | 9824 | 101 | `52bdf03b710fa2a6c50d7556d3f2d03ed399a01fd38fae476849e12832027cfb` | `3d89c7f3a0682d757f75a9ae4f3d656059cc4602` | OK |

Raw 根：`https://raw.githubusercontent.com/loriYu/AO3Reader/b2fe50f55823084c0c9af96eca28138c723406f9/<URL编码路径>`
核验汇总：5 文件全部 HTTP 200、逐字节一致、blob 一致，**BAD 0**。

## 2. 本轮修复项对照（第三轮审核一项）

**完整性检查失败时证据未知，不自动待删**：原先读完文件头就把“非空正文”证据置为成立；若随后 `_is_all_zero(p)` 因 OSError/RuntimeError 中途失败、异常被外层捕获，证据状态仍留在“已确认非空”，后续可能凭 `chars < SHORT_CHARS` 追加“过短残篇”并进入 AUTO_DELETE。

修复为三态证据模型：
- **已确认非空正文**：全零判定完成且确认非零（`body_confirmed=True`），方可按 chars 判过短残篇；
- **已确认整份全零**：`_is_all_zero` 返回 True，落“正文填零损坏”；
- **完整性检查未完成（未知）**：`_is_all_zero` 抛 OSError/RuntimeError，记“正文完整性检查失败: …”原因，`body_confirmed` 保持 False，不判过短、不自动待删，保守进人工复核层。

新增 `test_integrity_check_failure_not_auto_delete`：文件头读取成功、`_is_all_zero` 经 monkeypatch 模拟 OSError、`chars=100`（<1500）；断言不进 AUTO_DELETE、进 SUSPECT/REVIEW、`readable=False`、无“过短残篇”“正文填零损坏”原因、证据位置含“完整性检查失败”。

## 3. 改动范围证明

- 相对 R1-1-R2 功能提交 `77b4c8c`：改动服务源码、测试、两份日志与交付说明；`models.py` 本轮**未改动**。
- 未改其他定级规则：编码救回 / 乱码 / 填零 / 副本 / 书名存疑等分支判定与既有行为保持一致；未改配置、未改其他源码 / 测试。
- 未夹带 `__pycache__/`、`dev/`、`logs/`、既有 UV-7A/7B 待复核设计稿。
- 服务内 session 仅 `select`；无 `add/commit/delete`、无文件写、无 HTTP / 云端调用、无 Writer 实例化（grep 无命中）。
- 修复提交后功能分支已推远端；`origin/main` 仍为 `21ecf27…`，未合并。

## 4. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 范围 | 命令 | 结果 |
| --- | --- | --- |
| 定向 | `pytest tests/test_rating_scan_service.py -q` | 24 passed / 0 failed / 0 skipped（23 旧 + 1 新） |
| 相邻回归 | reader / 完结扫描 / 识别 / 作者回退 / 策略等 | 88 passed / 0 failed / 0 skipped |
| 全量 | `pytest -q` | 2608 passed / 17 skipped / 0 failed（316.48s / 约 5 分 16 秒） |

- 计数对照：R1-1-R2 全量 2607 + 本批新增 1 = 2608；17 skipped 为既有平台分支，非本批新增。
- warnings 为既有 zipfile 重名提示与 SQLAlchemy 弃用告警，非本批引入。

## 5. 只读与边界声明

- 不构造 Writer，不写 `books.rating` 及任何元数据；不写文件、不触云端；扫描前后库字段与文件字节 / 数量不变（用例内快照断言）。
- 未接通 UI、未做受控回填（apply 后置到受控写回批次，复用既有 Writer + 审计闸门）。
- 未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未操作正式数据库与用户资料，未做发布 / 安装 / 回滚；未引入企业级 / 多人 / 跨机器要求。
- 隔离 VM 无头无显示环境，本批为服务层 / 隔离单测口径，**不等于打包验证通过或用户试用可用**。
- 已关闭批次继续有效，不重开、不返工；UV-10、部署专题、F-4c 维持 BLOCKED。
- 本留证不构成 ChatGPT 独立复核结论；审核通过前不合并 main、不进入构建交付。

## 6. 合并前行数复核（第四轮审核后）

第四轮审核通过后、合并 main 前，对提交 `b2fe50f` 下各功能文件行数做了二次复核（`git show` 与远端 Raw 双通道，换行符数与 `splitlines` 一致，末行均有换行符、无尾随空行）：

| 文件 | 字节 | 行数（复核） | 本表 §1 行数 | 结论 |
| --- | --- | --- | --- | --- |
| `rating_scan_service.py` | 23963 | 499 | 499 | 一致，未改动 |
| `test_rating_scan_service.py` | 18423 | 469 | 469 | 一致，未改动 |
| `…_Linux定向_result.txt` | 3391 | 49 | 49 | 一致，未改动 |
| `…_full_regression.txt` | 1108 | 25 | 25 | 一致，未改动 |
| `…_交付说明.md` | 9824 | 101 | 101 | 一致，未改动 |

复核未发现表内行数与实际 Raw 不一致；service 行数以 `b2fe50f` commit 下 Raw 为准为 499。本节为留证补充，未改功能代码、未重跑全量测试。
