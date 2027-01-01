# NCM2.0 · R1-1 分级打星只读扫描 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；功能文件以功能提交 SHA 下 Raw 为准。
> 功能分支：`feature/rating-scan-dryrun`（**未合并 `main`**，main 停在 `21ecf270c8e4a21c12ca6e8e15b931791c4e53a9`）。
> 功能提交：`1b1b85ecb32f008bbf04ae06b082b140466e1777`
> 基线：`fc32f13821ec19c7bede6349d02bff69916d465a`；盘点总表提交 `824828e8…` / 留证 `21ecf270…`。
> 环境：Linux 隔离 VM；Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；未连真实后端、未用真实凭据。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 功能文件指纹（功能提交 1b1b85e）

| 文件（git 跟踪完整相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/models.py` | 200 | 22810 | 713 | `ad321706ce8e0edb3f3da98d7e8bb6f31c952a56fe3e508e8ed5938d696d7cf5` | `8ec0fa67fafb9250da0f0855ff9369ad40e836d7` | OK |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/rating_scan_service.py` | 200 | 17061 | 366 | `70c77ab815818739d7e9226d6afbdeda115f5d6dbc4c63b883fe0ee0dfd8d663` | `a1e0f3b98b03b29eebc1e36c8bab201b1b84ecde` | OK |
| `_tmp-ncm2-stage2d/ncm2/tests/test_rating_scan_service.py` | 200 | 9397 | 270 | `318dc828a71a4c9520dc9db946936f2d1c2827a2f3e8e419d09af971aa51f39b` | `72b0865579cb86965360b936615fb0fefbdf0dd3` | OK |
| `…/docs/stage2d-impl_R1-1_分级打星只读扫描_Linux定向_result.txt` | 200 | 1832 | 38 | `cc52c1b1a285f173a2270dcc954f63f55187412814ad3e5b3899558e55ee4e81` | `97be12654a1235b376ed8a4eaed5a7f976963a06` | OK |
| `…/docs/stage2d-impl_R1-1_分级打星只读扫描_full_regression.txt` | 200 | 975 | 22 | `35faf8569f08b5a5495c3c3f5f0d995117079c95737cca8a559e0e4c184f8e68` | `508df11b14266a85442f51562ff2adfd99c117a5` | OK |
| `…/docs/stage2d-impl_R1-1_分级打星只读扫描_交付说明.md` | 200 | 5895 | 73 | `53a3668b79328daf90e685dfc276b226eb758c7ac2dade05733837869c34c6fd` | `d2d13033c5b16a9e3e79a8dbc6521a322b78f253` | OK |

Raw 根：`https://raw.githubusercontent.com/loriYu/AO3Reader/1b1b85ecb32f008bbf04ae06b082b140466e1777/<URL编码路径>`
核验汇总：6 文件全部 HTTP 200、逐字节一致、blob 一致，**BAD 0**。

## 2. 改动范围证明

- `models.py` 相对 main（`21ecf27`）**纯新增 49 行**：评分处置 / 分层 / 副本标记常量 + `RatingScanResult` dataclass；无删除、无改动既有行（`git diff --stat 21ecf27 1b1b85e -- models.py` = 49 insertions, 0 deletions）。
- 新服务 `rating_scan_service.py`、新测试 `test_rating_scan_service.py`、三份文档为本批新增。
- 未改配置、未改既有其他源码 / 测试；未夹带 `__pycache__/`、`dev/`、`logs/`、既有 UV-7A/7B 待复核设计稿。
- 提交后功能分支 `feature/rating-scan-dryrun` 已推远端；`origin/main` 仍为 `21ecf27…`，未合并。

## 3. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 范围 | 命令 | 结果 |
| --- | --- | --- |
| 定向 | `pytest tests/test_rating_scan_service.py -q` | 12 passed / 0 failed / 0 skipped |
| 相邻回归 | reader / 完结扫描 / 识别服务 / 作者回退 | 54 passed |
| 全量 | `pytest -q` | 2596 passed / 17 skipped / 0 failed（489.65s） |

- 全量基线 2584 passed + 本批新增 12 = 2596，计数一致；17 skipped 为既有平台分支，非本批新增。
- warnings 为既有 zipfile 重名提示与 SQLAlchemy 弃用告警，非本批引入。

## 4. 只读与边界声明

- 本批服务为 dry-run：不构造 Writer，不写 `books.rating` 及任何元数据；不写文件、不触云端；用例快照断言扫描前后库字段与文件字节 / 数量不变。
- 未接通 UI、未做受控回填（apply 后置到受控写回批次，复用既有 Writer + 审计闸门）。
- 未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未操作正式数据库与用户资料，未做正式发布 / 安装 / 回滚；未引入企业级 / 多人 / 跨机器要求。
- 隔离 VM 无头无显示环境，本批结果为服务层 / 隔离单测口径，**不等于打包验证通过或用户试用可用**；真实可运行版本须在 Windows 本机复测。
- 已关闭批次继续有效，不重开、不返工；UV-10、部署专题、F-4c 维持 BLOCKED。
- 本留证不构成 ChatGPT 独立复核结论；审核通过前不合并 main、不进入构建交付。
