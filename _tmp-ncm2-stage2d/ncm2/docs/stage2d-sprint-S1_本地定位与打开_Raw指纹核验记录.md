# S-1 本地资料定位与打开 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`1eea6a2da7f00e8673ced221d67e20536ad3146f`（= `origin/main`）。
- 提交链：
  - S-1-1 `396cada`（父 = `1eea6a2`）：源码 / 测试。
  - S-1-2 `fdf420da19b472ab11e63f8c208be12d99fdd290`（父 = `396cada`）：阻塞清单 / 交付说明 / 定向与全量结果 / Windows 未运行记录 / 映射表 / 矩阵。
  - 核验时 `HEAD = origin/main = fdf420d`；本记录在收口笔提交后，最终一致性以收口笔回填为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `fdf420d` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Schema / Gateway / Cloud / 调度器；未连正式库、正式资料目录或真实云盘；未启动其他批次。

## 二、逐文件核验结果（10/10 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/preview_service.py` | 200 | 6889 | 6889 | 6889 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/pages/detail_page.py` | 200 | 19856 | 19856 | 19856 | 逐字节一致 | PASS |
| 3 | `tests/test_detail_preview_ui.py` | 200 | 10772 | 10772 | 10772 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 70807 | 70807 | 70807 | 逐字节一致 | PASS |
| 5 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 54078 | 54078 | 54078 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-sprint-可试用版本阻塞清单.md` | 200 | 13130 | 13130 | 13130 | 逐字节一致 | PASS |
| 7 | `docs/…S-1…Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 8 | `docs/…S-1…full_regression.txt` | 200 | 3747 | 3747 | 3747 | 逐字节一致 | PASS |
| 9 | `docs/…S-1…windows_未运行记录.txt` | 200 | 776 | 776 | 776 | 逐字节一致 | PASS |
| 10 | `docs/…S-1…交付说明.md` | 200 | 5504 | 5504 | 5504 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/preview_service.py` | 6889 | `44412dfe85b38a31ccf066a0bc986823ec16afe3e7fcf4d9d15603b8edda3374` |
| `src/ncm2/ui/pages/detail_page.py` | 19856 | `8b7f8b97fbe654d927e0580746cba3f0078c94eef0a0c7116998c1335b302d55` |
| `tests/test_detail_preview_ui.py` | 10772 | `5278729a9c984008e06cff2bf644290af6538db1a5bf1f8409a706930c7c5a05` |
| `docs/NCM2.0_新旧功能映射表.md` | 70807 | `56fc13d179366a0a0f34dd1e310ab80f3a8ef466d11f8590c76ea7e507822839` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 54078 | `0b28832e6806d1573fc393e4fb34525d17695636d45f7bc449b603aa0863fcbe` |
| `docs/stage2d-sprint-可试用版本阻塞清单.md` | 13130 | `a12eeee0f6538900794c155fd75589b68f9785a38c12612cdcaa4bfaf777107b` |
| `docs/…S-1…Linux定向_result.txt` | 100 | `8adbbd1e9ae58d3c5a92fdc7ab7827510416aaa3fdaf9fa511fc67f4d9a74567` |
| `docs/…S-1…full_regression.txt` | 3747 | `77e18f71c015b7888ffc48e9c9aeda38404cc81117d37175bb0a55cefdd3e9aa` |
| `docs/…S-1…windows_未运行记录.txt` | 776 | `9f14da5cf51dd360c3a1ada7cca7fdc05fb12cd979434efc22e3b7bbc5b74216` |
| `docs/…S-1…交付说明.md` | 5504 | `322dec544f0c7e69ce269e9bc27f814f29d45ae6a8fcd6d79020b458af1d0918` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 10 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表 S-1 本地资料定位与打开这一本地只读动作闭环，不代表其他闭环或下一批完成，不自行启动下一批。
