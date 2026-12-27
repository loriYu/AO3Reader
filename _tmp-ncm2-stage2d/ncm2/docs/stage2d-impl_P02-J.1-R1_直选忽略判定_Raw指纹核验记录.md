# P02-J.1-R1 直选入口忽略判定 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`1ad27bc33e125ce7958f1749cd89387e32676454`（= `origin/main`，开工前工作区干净）。
- NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 源码 / 测试 / 台账提交：`2d2cdcec712fadb7cb3a9cf993964dcdf57a5275`（父 = 基线 `1ad27bc3`）。
- 本轮 Raw 核验记录提交：`34778e37e009a9638b419ea0eecba218d80bf16a`（父 = 台账提交 `2d2cdce`）。
- 收口笔：`9df291d0a3e22fb783b5d0b0b5fc1bc86235eccc`（父 = Raw 记录 `34778e3`，交付说明回填交付链 SHA，无业务改动）；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `2d2cdce` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show 2d2cdce:<文件>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 ZIP 安全逻辑 / Writer/ORM/Gateway/DB/Cloud；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动其他批次或下一批；未削弱授权、审计、锁、路径守卫、ZIP 安全校验与 fail-closed。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `2d2cdcec712fadb7cb3a9cf993964dcdf57a5275` | 源码 / 测试 / 台账落地 | `ingest/service.py`、`test_ingest_ignore_j1.py`、映射表、3 份结果记录、交付说明 |
| （本记录提交） | Raw 核验记录 | 本记录；核验 7 个交付文件 |

## 三、逐文件核验结果（7/7 通过，提交 `2d2cdce`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/ingest/service.py` | 200 | 41616 | 41616 | 41616 | 逐字节一致 | PASS |
| 2 | `tests/test_ingest_ignore_j1.py` | 200 | 12584 | 12584 | 12584 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 67855 | 67855 | 67855 | 逐字节一致 | PASS |
| 4 | `docs/…P02-J.1-R1…交付说明.md` | 200 | 4902 | 4902 | 4902 | 逐字节一致（收口笔终版，提交 `9df291d`） | PASS |
| 5 | `docs/…P02-J.1-R1…Linux定向_result.txt` | 200 | 1252 | 1252 | 1252 | 逐字节一致 | PASS |
| 6 | `docs/…P02-J.1-R1…full_regression.txt` | 200 | 1076 | 1076 | 1076 | 逐字节一致 | PASS |
| 7 | `docs/…P02-J.1-R1…windows_未运行记录.txt` | 200 | 894 | 894 | 894 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/ingest/service.py` | 41616 | `5004c9b2de3241205cadc407f94c98d1dc879d046ae95bf9e60b229ef5def292` |
| `tests/test_ingest_ignore_j1.py` | 12584 | `5616091c6da672e2a68cd2eb2d6b37dd808b7933a50e420d5a366531e4a35388` |
| `docs/NCM2.0_新旧功能映射表.md` | 67855 | `2bade8301ec7143a951892a74f0c19de0c14596c12c25255978663094d760d06` |
| `docs/…P02-J.1-R1…交付说明.md`（收口笔终版 `9df291d`） | 4902 | `6d37a93ecdf239a79dab24f419942fe6f02397f5df6d7b44ac51c03b69952bc6` |
| `docs/…P02-J.1-R1…Linux定向_result.txt` | 1252 | `d3e7a95049a4c18668f29ebfb76545c5fa5262a438fce11f9c1aecd78c4c45d2` |
| `docs/…P02-J.1-R1…full_regression.txt` | 1076 | `ac822e7725499835ab22b579154ef56ba0380c87511f813544f40d288568c82e` |
| `docs/…P02-J.1-R1…windows_未运行记录.txt` | 894 | `e2d59b6a2468c1d3195833b5eea7185b7e92482a6d909d1dea2b869d6b72a628` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 7 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执通过只代表 P02-J.1-R1 直选入口忽略判定收口修复复核关闭，不代表 NCM 2.0 整体可用、不代表后续批次获准；不自行启动下一批。
