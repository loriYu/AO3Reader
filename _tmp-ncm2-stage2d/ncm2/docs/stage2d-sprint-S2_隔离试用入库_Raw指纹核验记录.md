# S-2 隔离试用入库形态 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`765776dfb2857ff89baecac97ff89d0d01a9495c`（= `origin/main`）。
- 提交链：
  - S-2-1 `2e8db11`（父 = `765776d`）：源码 / 测试（隔离试用形态 + S-1-R1 打开返回值校验）。
  - S-2-2 `51cf05c2e03d9d2ee283abaefcada85314830ab4`（父 = `2e8db11`）：台账 / 映射 / 矩阵 / 定向与全量结果 / Windows 未运行记录 / 交付说明。
  - 核验时 `HEAD = origin/main = 51cf05c`；本记录在收口笔提交后，最终一致性以收口笔回填为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `51cf05c` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Schema / Gateway / Cloud / 调度器；未连正式库、正式资料目录或真实云盘；未启动其他批次；缤纷 S3 继续暂停。

## 二、逐文件核验结果（15/15 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/config.py` | 200 | 3056 | 3056 | 3056 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/app.py` | 200 | 10224 | 10224 | 10224 | 逐字节一致 | PASS |
| 3 | `src/ncm2/ui/main_window.py` | 200 | 21845 | 21845 | 21845 | 逐字节一致 | PASS |
| 4 | `src/ncm2/ui/pages/detail_page.py` | 200 | 20389 | 20389 | 20389 | 逐字节一致 | PASS |
| 5 | `src/ncm2/ui/pages/import_page.py` | 200 | 15624 | 15624 | 15624 | 逐字节一致 | PASS |
| 6 | `src/ncm2/ui/trial_app.py` | 200 | 4690 | 4690 | 4690 | 逐字节一致 | PASS |
| 7 | `main.py` | 200 | 1946 | 1946 | 1946 | 逐字节一致 | PASS |
| 8 | `tests/test_detail_preview_ui.py` | 200 | 12581 | 12581 | 12581 | 逐字节一致 | PASS |
| 9 | `tests/test_ui_trial_import_loop.py` | 200 | 13114 | 13114 | 13114 | 逐字节一致 | PASS |
| 10 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 71354 | 71354 | 71354 | 逐字节一致 | PASS |
| 11 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 55376 | 55376 | 55376 | 逐字节一致 | PASS |
| 12 | `docs/…S-2…Linux定向_result.txt` | 200 | 572 | 572 | 572 | 逐字节一致 | PASS |
| 13 | `docs/…S-2…full_regression.txt` | 200 | 3827 | 3827 | 3827 | 逐字节一致 | PASS |
| 14 | `docs/…S-2…windows_未运行记录.txt` | 200 | 837 | 837 | 837 | 逐字节一致 | PASS |
| 15 | `docs/…S-2…交付说明.md` | 200 | 8652 | 8652 | 8652 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/config.py` | 3056 | `d2b2c7db88b1d0240c33765456ac52cea23361a11602f3323ac22907d1cf7da0` |
| `src/ncm2/ui/app.py` | 10224 | `1dec9b46aae96e872cacb572531cb73348eae4bcd581b8cce4de9dc0de7b8fbe` |
| `src/ncm2/ui/main_window.py` | 21845 | `64a551e6fde667024b41352d6e81b2b94921812c4e1ee559032f256b6dd83b7a` |
| `src/ncm2/ui/pages/detail_page.py` | 20389 | `dbf1987299c994a76bd7225d316b36e950ca889d0237b249ab6ef74637cb077d` |
| `src/ncm2/ui/pages/import_page.py` | 15624 | `22fb56b9c23d61691a59c042fd1ce5e7cc6031d0ad96d1acc8061db40989856b` |
| `src/ncm2/ui/trial_app.py` | 4690 | `78360711977155ac9e684802ef6e9d334e7455b66503a9ebf689bd0a33fa80af` |
| `main.py` | 1946 | `6efbc62f3656f8b70555dcf6129afb953daeffc98686c7d74e363e781e94663c` |
| `tests/test_detail_preview_ui.py` | 12581 | `135dd05bad05adfe30ce681be43e496ad4c117d597bfe5d6537f50153121997c` |
| `tests/test_ui_trial_import_loop.py` | 13114 | `d50af67c56680f2840e67658c9ed5c2d08928235780fa56bf009148ff9967235` |
| `docs/NCM2.0_新旧功能映射表.md` | 71354 | `3b302076dac934341d0d33561ea1fb71da7b7d0c0e8733bb67718483f03e673b` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 55376 | `24d93abdcf26987f1755429d0d09ac6584738f80e68b37bcffc2469ccd8b51ea` |
| `docs/…S-2…Linux定向_result.txt` | 572 | `b468384f3fbcef2a17b9818ce8241148ef049e59caad78cb050d143bcbbd3dc6` |
| `docs/…S-2…full_regression.txt` | 3827 | `5085de09329bb89da4ad8df08da31205eccda62372e876067afd59a5b7c30dab` |
| `docs/…S-2…windows_未运行记录.txt` | 837 | `abcc777b68fd7ef9994d7488b6e81e830bf65c6b90942912f8c30cf2ddc13838` |
| `docs/…S-2…交付说明.md` | 8652 | `d0c981ead0ef11cf33020de55acfa65c7e4ec6d04e1c584d40fdebf0130fe8e7` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 15 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表 S-2 隔离试用入库形态与 S-1-R1 打开返回值整改，不代表其他闭环或下一批完成，不自行启动下一批。
