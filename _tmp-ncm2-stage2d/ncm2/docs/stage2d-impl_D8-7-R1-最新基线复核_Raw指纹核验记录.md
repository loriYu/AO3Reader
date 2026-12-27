# D8-7-R1 最新基线复核 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 复核基线：`d7a5ba534ff47a4116a73f2a7d6660c5a5307852`（= `origin/main`，B1-R1 收口）。
- 复核文档 / 结果提交：`bd7056063d841a53a25a9e330c78baef469fef2c`（父 = `d7a5ba5`；仅台账 / 矩阵 / 结果记录，无业务 / 生产源码 / 用例改动）。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `bd70560` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show bd70560:<文件>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：本批未改 Writer / ORM / DB Schema / Gateway / Cloud / 导入流水线 / 对话框 / 主窗口装配；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（7/7 通过，提交 `bd70560`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `tests/test_ui_import_meta_edit_loop.py` | 200 | 12450 | 12450 | 12450 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 69311 | 69311 | 69311 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 52514 | 52514 | 52514 | 逐字节一致 | PASS |
| 4 | `docs/…最新基线复核_Linux定向_result.txt` | 200 | 682 | 682 | 682 | 逐字节一致 | PASS |
| 5 | `docs/…最新基线复核_full_regression.txt` | 200 | 436 | 436 | 436 | 逐字节一致 | PASS |
| 6 | `docs/…最新基线复核_windows_未运行记录.txt` | 200 | 908 | 908 | 908 | 逐字节一致 | PASS |
| 7 | `docs/…最新基线复核_交付说明.md`（回填前版本） | 200 | 7076 | 7076 | 7076 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_ui_import_meta_edit_loop.py` | 12450 | `d77d20efcd7acda3a4310a60826f10c5f40b6cdc08c56dbbff4601e41ff35841` |
| `docs/NCM2.0_新旧功能映射表.md` | 69311 | `e6c84752f6cb3953d0c0f8d4305833803057120735c401dda822248c5a2b0fe3` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 52514 | `6c88a151f2f110b07e895a588eb8d1a2aaf552adf6c345b8312eec8e10b1952b` |
| `docs/…最新基线复核_Linux定向_result.txt` | 682 | `4e87414a80bb698be9092f718ce2a34255f3f48bedd43eebb320730b615fc40f` |
| `docs/…最新基线复核_full_regression.txt` | 436 | `093f9193fb9c50f151d341828f9135a49edce0aaffc15299f6f31380a4b4fcb0` |
| `docs/…最新基线复核_windows_未运行记录.txt` | 908 | `0a080280d7c264f2a1b97d33ea4bba263f71bf04067f419be638c8bf10192e15` |
| `docs/…最新基线复核_交付说明.md`（回填前版本） | 7076 | `3272663d4e59efd87b1778f327f6035ed9479df5d1231c4c3e7775b214897e01` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 7 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 贯通用例 `test_ui_import_meta_edit_loop.py` 在复核基线 `d7a5ba5` 与文档提交 `bd70560` 内容未变（12450 字节，`d77d20ef…`）；本批未改动生产源码与用例。
- 交付说明回填本批提交 SHA 后的终版（收口笔 `6cbc640`）已按收口提交 Git blob 核验：7297 字节，SHA-256 `a86b37b12a7b956af25574d2001c3fd640e4236a01153eb4d9d87069f63405e0`，逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表既有贯通证据在最新基线上复跑通过，不代表分类回填 / 完结自动写回完成，不自行启动下一批。
