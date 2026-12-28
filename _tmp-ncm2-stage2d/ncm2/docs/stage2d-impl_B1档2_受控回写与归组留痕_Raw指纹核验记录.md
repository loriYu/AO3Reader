# B1 档 2 受控回写与归组留痕 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`0b74d73633d6ed6302a6829a4a0720fd51c8eb17`（= `origin/main`，开工前工作区干净）。
- NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 源码 / 测试 / 台账提交：`223bfae887b1b0b01abcea3ebe46a127b6a643b8`（父 = 基线 `0b74d73`）。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `223bfae` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show 223bfae:<文件>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Gateway / DB Schema / Cloud / 调度器 / 生产授权模型；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动其他批次或下一批；未削弱授权、审计、锁、路径守卫、fail-closed；RAR/7z/EPUB/MOBI/PDF/AZW 继续 unsupported。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `223bfae887b1b0b01abcea3ebe46a127b6a643b8` | 源码 / 测试 / 台账落地 | 3 处源码、2 个新增测试、2 份映射矩阵、3 份结果记录 |
| （本记录提交） | Raw 核验记录 | 本记录；核验 11 个交付文件（含交付说明收口笔终版） |

## 三、逐文件核验结果（11/11 通过，提交 `223bfae` / 收口笔 `511c5bc`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/pending_service.py` | 200 | 21759 | 21759 | 21759 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/pages/pending_page.py` | 200 | 16762 | 16762 | 16762 | 逐字节一致 | PASS |
| 3 | `src/ncm2/ui/trial_app.py` | 200 | 5276 | 5276 | 5276 | 逐字节一致 | PASS |
| 4 | `tests/test_pending_completion_grouping_b1.py` | 200 | 13785 | 13785 | 13785 | 逐字节一致 | PASS |
| 5 | `tests/test_ui_pending_completion_e2e_b1.py` | 200 | 6712 | 6712 | 6712 | 逐字节一致 | PASS |
| 6 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 72365 | 72365 | 72365 | 逐字节一致 | PASS |
| 7 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 58407 | 58407 | 58407 | 逐字节一致 | PASS |
| 8 | `docs/…B1档2…Linux定向_result.txt` | 200 | 180 | 180 | 180 | 逐字节一致 | PASS |
| 9 | `docs/…B1档2…full_regression.txt` | 200 | 357 | 357 | 357 | 逐字节一致 | PASS |
| 10 | `docs/…B1档2…windows_未运行记录.txt` | 200 | 1024 | 1024 | 1024 | 逐字节一致 | PASS |
| 11 | `docs/…B1档2…交付说明.md`（收口笔终版，提交 `511c5bc`） | 200 | 9553 | 9553 | 9553 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/pending_service.py` | 21759 | `2db868cd718282e9957003c89248f64211a1f2fc326bec445db251a3dde2cf07` |
| `src/ncm2/ui/pages/pending_page.py` | 16762 | `9775a9ca1bb6e2f74f80ac1f38a84b9107a58f14f6fc4bdbd88e2354ad55401f` |
| `src/ncm2/ui/trial_app.py` | 5276 | `abaad9421c0e47cfb77a4370c7c87612644f57995f1165c37c30b5b6b1053351` |
| `tests/test_pending_completion_grouping_b1.py` | 13785 | `9c652c0fccdb6a012d1b31610013ca5f3a59dd058db52bc50ad9f7726d250456` |
| `tests/test_ui_pending_completion_e2e_b1.py` | 6712 | `73b75c751e86f64ea460e99cba21a20aa4afa81853b8d401b67ecf5942549fd1` |
| `docs/NCM2.0_新旧功能映射表.md` | 72365 | `97b58ca715b033b7c3b7e2dac77b652f15b6e8c78381165c393c1b3e5b231e6d` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 58407 | `1bcec77758aa464827cc10994f71d84e4dc91643cab1cda506d2470b4d17510f` |
| `docs/…B1档2…Linux定向_result.txt` | 180 | `ef8f681620537f8f1444a28e0ef2817f759fc0082f51173f8d4ffca47204c1bc` |
| `docs/…B1档2…full_regression.txt` | 357 | `b338a0b943d4902c1f9a304944bd35139975880cf8009ca6ed4dfe210b2fe30c` |
| `docs/…B1档2…windows_未运行记录.txt` | 1024 | `14cf951e41ac91728ab860997ad4124bfd01aec50b3410c01f7aef2218812b9b` |
| `docs/…B1档2…交付说明.md`（收口笔终版，提交 `511c5bc`） | 9553 | `c1799a6bbf3fe48524fd2a4606ff2e2f7656cb97fef1341067acfd3deb4a8935` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 11 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 交付说明终版（收口笔回填 SHA 后）指纹见第四节末行。
- 状态：停在待 ChatGPT 独立复核；本回执通过只代表 B1 档 2 受控完结回写与归组免查重对留痕迁入，不代表 D11 分组对照 / 拆书 / 留版决策或生产放行完成，不代表 NCM 2.0 整体可用；不自行启动下一批。
