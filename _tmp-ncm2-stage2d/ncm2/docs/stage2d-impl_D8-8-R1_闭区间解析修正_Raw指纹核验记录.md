# D8-8-R1 闭区间解析修正 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`578eaf4b7a1f63e77365472ec052ffee3f33a1f2`（= `origin/main`）。
- 提交链：
  - R1-1 `bc77a77`（父 = `578eaf4`）：源码 / 测试修正。
  - R1-2 `b4dba210082e41a2c762f61b118dd01310455df4`（父 = `bc77a77`）：交付说明 / 定向与全量结果 / Windows 未运行记录。
  - 核验时 `HEAD = origin/main = b4dba21`。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `b4dba21` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / DB Schema / Gateway / Cloud / 调度器 / `library_page.py`；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（6/6 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/range_filter.py` | 200 | 3355 | 3355 | 3355 | 逐字节一致 | PASS |
| 2 | `tests/test_ncm2_d88_range_filter.py` | 200 | 8954 | 8954 | 8954 | 逐字节一致 | PASS |
| 3 | `docs/…D8-8-R1…交付说明.md` | 200 | 4731 | 4731 | 4731 | 逐字节一致 | PASS |
| 4 | `docs/…D8-8-R1…Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 5 | `docs/…D8-8-R1…full_regression.txt` | 200 | 3747 | 3747 | 3747 | 逐字节一致 | PASS |
| 6 | `docs/…D8-8-R1…windows_未运行记录.txt` | 200 | 1146 | 1146 | 1146 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/range_filter.py` | 3355 | `e95c6ac57635036292bf426bc681e870cf66d5fe222576a61db4d69cb9f3af41` |
| `tests/test_ncm2_d88_range_filter.py` | 8954 | `40eb8a1bb15038b83c48da7765840dd345e80fd85a176ee99d00ec3e9c80bac3` |
| `docs/…D8-8-R1…交付说明.md` | 4731 | `44f9d66f208543774caecc497bad072c7ba947416c1361232a839aac5ed9e727` |
| `docs/…D8-8-R1…Linux定向_result.txt` | 100 | `825457ea46047ec7b861f090ad6bd51534451a798949022bc4d5cc2bb78d1a15` |
| `docs/…D8-8-R1…full_regression.txt` | 3747 | `1ea899102e82b53abe820de1fab96e28bf2e83913bf8d1c78d80775606d61f9b` |
| `docs/…D8-8-R1…windows_未运行记录.txt` | 1146 | `e2829f05302c4cc0d7fdc5bf96924c82cffd81533bbdce6a296ad6ea208719a8` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 6 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表闭区间解析缺陷整改，不代表新增功能或下一批完成，不自行启动下一批。
