# D8-9 待整理页只读预览 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`50fe165f3820819058dc4783aa97e5bd0196206b`（= `origin/main`）。
- 提交链：
  - D8-9-1 `ff194b6`（父 = `50fe165`）：源码 / 测试。
  - D8-9-2 `7219a185dc513faa2490d40c956ded2b3b35e9a6`（父 = `ff194b6`）：交付说明 / 定向与全量结果 / Windows 未运行记录 / 映射表 / 矩阵。
  - 核验时 `HEAD = origin/main = 7219a18`。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `7219a18` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / DB Schema / Gateway / Cloud / 调度器；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（9/9 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/ui/main_window.py` | 200 | 21682 | 21682 | 21682 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/pages/pending_page.py` | 200 | 14234 | 14234 | 14234 | 逐字节一致 | PASS |
| 3 | `tests/test_ui_pending.py` | 200 | 13828 | 13828 | 13828 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 70344 | 70344 | 70344 | 逐字节一致 | PASS |
| 5 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 53410 | 53410 | 53410 | 逐字节一致 | PASS |
| 6 | `docs/…D8-9…交付说明.md` | 200 | 6356 | 6356 | 6356 | 逐字节一致 | PASS |
| 7 | `docs/…D8-9…Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 8 | `docs/…D8-9…full_regression.txt` | 200 | 3747 | 3747 | 3747 | 逐字节一致 | PASS |
| 9 | `docs/…D8-9…windows_未运行记录.txt` | 200 | 740 | 740 | 740 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/main_window.py` | 21682 | `6c7fd80f3b73ab15f58678dc7cb1708cf09c238fefb8eef3d287b835361bd2df` |
| `src/ncm2/ui/pages/pending_page.py` | 14234 | `e8949b13c4b9559b05c966d4996225c03f8315e986bc842848bd40c6ba952f94` |
| `tests/test_ui_pending.py` | 13828 | `a717d78f321202ac20dfd1ed0adaf4aea367673baf3c33f91a20b1b49eee4f0f` |
| `docs/NCM2.0_新旧功能映射表.md` | 70344 | `ad2f916ce50bb9c6b17d904017c039251db652eb16e5c86a7ecf2d1d7730ebf0` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 53410 | `8b300ddfbaf9f676aa3280bc82ada5faf0503e79ce03240c7fc9c2ad633df239` |
| `docs/…D8-9…交付说明.md` | 6356 | `3fef163a3f1c777a70d20137f2bbf093e754b779db10e428c2241e1f97266550` |
| `docs/…D8-9…Linux定向_result.txt` | 100 | `bb1be8739d25db048a90320ab87cbe74b307eda94a05f7edfac9dcd4fbace763` |
| `docs/…D8-9…full_regression.txt` | 3747 | `9a6050b845ad59e024de6162f46c18d6f22084897f599d52788ef149fe562f15` |
| `docs/…D8-9…windows_未运行记录.txt` | 740 | `8b4a4df6590694d25828a3cc016b84dfeacacf283409a7ba4e559be0aa99c438` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 9 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表待整理页只读预览接入，不代表新增其他功能或下一批完成，不自行启动下一批。
