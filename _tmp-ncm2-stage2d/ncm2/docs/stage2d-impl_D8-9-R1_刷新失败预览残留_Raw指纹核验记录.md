# D8-9-R1 刷新失败预览残留修正 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`2cfab61a2716209c2390ebb3732484b061db1e20`（= `origin/main`）。
- 提交链：
  - D8-9-R1-1 `145fb0a`（父 = `2cfab61`）：源码 / 测试。
  - D8-9-R1-2 `2ff213f4132138a6ec08c5711052863b5c8f477b`（父 = `145fb0a`）：交付说明 / 定向与全量结果 / Windows 未运行记录 / 映射表 / 矩阵。
  - 核验时 `HEAD = origin/main = 2ff213f`；本记录在收口笔提交后，最终一致性以收口笔回填为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `2ff213f` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 `PreviewService` / Writer / ORM / DB Schema / Gateway / Cloud / 调度器；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（8/8 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/ui/pages/pending_page.py` | 200 | 15142 | 15142 | 15142 | 逐字节一致 | PASS |
| 2 | `tests/test_ui_pending.py` | 200 | 17029 | 17029 | 17029 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 70469 | 70469 | 70469 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 53664 | 53664 | 53664 | 逐字节一致 | PASS |
| 5 | `docs/…D8-9-R1…Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 6 | `docs/…D8-9-R1…full_regression.txt` | 200 | 3747 | 3747 | 3747 | 逐字节一致 | PASS |
| 7 | `docs/…D8-9-R1…windows_未运行记录.txt` | 200 | 760 | 760 | 760 | 逐字节一致 | PASS |
| 8 | `docs/…D8-9-R1…交付说明.md` | 200 | 5584 | 5584 | 5584 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/pages/pending_page.py` | 15142 | `3b42f78998dfe79c27dde1365258cfb722460b13ec22d1e937eef589fd150aa6` |
| `tests/test_ui_pending.py` | 17029 | `88800c2f9b8e7df0846d0059880858cad01e397f4d26897c1386f5266bc8ad83` |
| `docs/NCM2.0_新旧功能映射表.md` | 70469 | `a89d89793978889b70a0d44d23e4413cc9902a38d8e2a16a11f568fed682aba5` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 53664 | `e7689942fd7c629886dc1e7e23f55a3dfd0c7f16102a856fef2f3d5775c6a9e9` |
| `docs/…D8-9-R1…Linux定向_result.txt` | 100 | `4f1212fad4639264b4dfb986ef17adef9f16d99ecb3cc7dd85031135db30ec21` |
| `docs/…D8-9-R1…full_regression.txt` | 3747 | `e9d7cc131464801493087456290d2ca675edfa1a1a7e8aff3a4da20df638327e` |
| `docs/…D8-9-R1…windows_未运行记录.txt` | 760 | `7efb8b7cab42904546a18e6278266f425438fc1b03a6d91ecb52cc918c4af645` |
| `docs/…D8-9-R1…交付说明.md` | 5584 | `8a53515db75ccd0c802be6a340a9b7b7666a2df475cd51531189576c43734736` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 8 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表 D8-9-R1 刷新失败预览残留缺陷整改，不代表新增其他功能或下一批完成，不自行启动下一批。
