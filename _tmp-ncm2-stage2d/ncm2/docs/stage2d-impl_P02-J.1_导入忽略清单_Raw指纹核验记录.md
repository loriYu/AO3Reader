# P02-J.1 导入忽略目录 / 文件名清单 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`8b8e0373fde6c1fcf05fcddd03d144d91f26b4da`（= `origin/main`，开工前工作区干净）。
- NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 源码 / 测试 / 台账提交：`8e23fed6fa7d97f0213132746dfa49320b5eeefd`（父 = 基线 `8b8e0373`）。
- 本轮 Raw 核验记录提交：`d5064790fd733d8224a51d37c7d3433c49fda429`（父 = 台账提交 `8e23fed`）。
- 收口笔：`faa485b2478266e04e4a0cffa116e1471f43f9ef`（父 = Raw 记录 `d506479`，交付说明回填交付链 SHA，无业务改动）；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按固定提交 `8e23fed` 下载 Raw；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show 8e23fed:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer/ORM/Gateway/DB/Cloud；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 C2/C3/C4/C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务、产物发布、设备同步或导出；未削弱授权、审计、锁、路径守卫、ZIP 安全校验与 fail-closed。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `8e23fed6fa7d97f0213132746dfa49320b5eeefd` | 源码 / 测试 / 台账落地 | `ingest/ignore.py`、`ingest/service.py`、`ingest/archive/zip_extractor.py`、`test_ingest_ignore_j1.py`、映射表、3 份结果记录、交付说明 |
| （本记录提交） | Raw 核验记录 | 本记录；核验 9 个交付文件 |

## 三、逐文件核验结果（9/9 通过，提交 `8e23fed`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/ingest/ignore.py` | 200 | 2910 | 2910 | 2910 | 逐字节一致 | PASS |
| 2 | `src/ncm2/library/ingest/service.py` | 200 | 41345 | 41345 | 41345 | 逐字节一致 | PASS |
| 3 | `src/ncm2/library/ingest/archive/zip_extractor.py` | 200 | 10766 | 10766 | 10766 | 逐字节一致 | PASS |
| 4 | `tests/test_ingest_ignore_j1.py` | 200 | 10252 | 10252 | 10252 | 逐字节一致 | PASS |
| 5 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 67708 | 67708 | 67708 | 逐字节一致 | PASS |
| 6 | `docs/…P02-J.1…交付说明.md` | 200 | 6921 | 6921 | 6921 | 逐字节一致（收口笔终版，提交 `faa485b`） | PASS |
| 7 | `docs/…P02-J.1…Linux定向_result.txt` | 200 | 1447 | 1447 | 1447 | 逐字节一致 | PASS |
| 8 | `docs/…P02-J.1…full_regression.txt` | 200 | 671 | 671 | 671 | 逐字节一致 | PASS |
| 9 | `docs/…P02-J.1…windows_未运行记录.txt` | 200 | 929 | 929 | 929 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/ingest/ignore.py` | 2910 | `0f05870c49f020d098c81e01a13b1ac05ccd3704a1b93365fad5e4bd23fa2286` |
| `src/ncm2/library/ingest/service.py` | 41345 | `decc952847d55ab2e0345b2f470602feda59b4329f4abf06bfb2fcd42dd68ce6` |
| `src/ncm2/library/ingest/archive/zip_extractor.py` | 10766 | `c5af1f378efb68725ba2e42a809f411e572f81f2459238b70e94e6dfd74fdba2` |
| `tests/test_ingest_ignore_j1.py` | 10252 | `c07553ba5652604c9a064efabf9d1d6cfc31315bb3a7522e463233498d0266dd` |
| `docs/NCM2.0_新旧功能映射表.md` | 67708 | `4d15b615ed73a2703325cd0aec942dd9282b11ecbd53eecd440b93f2e05bb264` |
| `docs/…P02-J.1…交付说明.md`（收口笔终版 `faa485b`） | 6921 | `8af53b219ad4b7b08f2c6ea66024571097d644dfa7ba9ad8041b69a252c2f03b` |
| `docs/…P02-J.1…Linux定向_result.txt` | 1447 | `056063fdbea5d448a62bca8816b78c35b192f4cc98675fe401135f942907dcb6` |
| `docs/…P02-J.1…full_regression.txt` | 671 | `52ac1ddc0ae7be702acff01cfebfe3786d1af59e29f105db67b647ac5d54773a` |
| `docs/…P02-J.1…windows_未运行记录.txt` | 929 | `3429234e89271a55c9af884f0f3b8898a98388840868bab4e2bf326e4fc82b6d` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 9 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执通过只代表 P02-J.1 导入忽略清单迁入能力复核关闭，不代表 NCM 2.0 整体可用、不代表后续批次获准；不自行启动下一批。
