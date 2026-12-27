# S-2-R1 隔离边界整改 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`c8bf2cc142758f2cd54b51f7fb90c118c9e6030b`（= `origin/main`，S-2 收口笔）。
- 提交链：
  - S-2-R1-1 `b0e8847`（父 = `c8bf2cc`）：源码 / 测试（分流仅 trial、根目录分离不相交、外部 context 路径校验 + 回归用例）。
  - S-2-R1-2 `6a67d4f5bec4a28b5f323db50fd83b1a8f1a3bdd`（父 = `b0e8847`）：台账 / 映射 / 矩阵 / 定向与全量结果 / Windows 未运行记录 / 交付说明。
  - 核验时 `HEAD = 6a67d4f`；本记录在收口笔提交后，最终一致性以收口笔回填为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `6a67d4f` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Schema / Gateway / Cloud / 调度器；未连正式库、正式资料目录或真实云盘；未启动其他批次；缤纷 S3 继续暂停。

## 二、逐文件核验结果（13/13 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 71719 | 71719 | 71719 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 56319 | 56319 | 56319 | 逐字节一致 | PASS |
| 3 | `docs/…S-2-R1…Linux定向_result.txt` | 200 | 494 | 494 | 494 | 逐字节一致 | PASS |
| 4 | `docs/…S-2-R1…full_regression.txt` | 200 | 445 | 445 | 445 | 逐字节一致 | PASS |
| 5 | `docs/…S-2-R1…windows_未运行记录.txt` | 200 | 926 | 926 | 926 | 逐字节一致 | PASS |
| 6 | `docs/…S-2-R1…交付说明.md` | 200 | 9715 | 9715 | 9715 | 逐字节一致 | PASS |
| 7 | `src/ncm2/config.py` | 200 | 5860 | 5860 | 5860 | 逐字节一致 | PASS |
| 8 | `src/ncm2/ui/pages/import_page.py` | 200 | 15560 | 15560 | 15560 | 逐字节一致 | PASS |
| 9 | `src/ncm2/ui/trial_app.py` | 200 | 4977 | 4977 | 4977 | 逐字节一致 | PASS |
| 10 | `tests/test_config_trial_isolation.py` | 200 | 7904 | 7904 | 7904 | 逐字节一致 | PASS |
| 11 | `tests/test_ui_import_d83.py` | 200 | 17254 | 17254 | 17254 | 逐字节一致 | PASS |
| 12 | `tests/test_ui_import_meta_edit_loop.py` | 200 | 12493 | 12493 | 12493 | 逐字节一致 | PASS |
| 13 | `tests/test_ui_trial_import_loop.py` | 200 | 13194 | 13194 | 13194 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/NCM2.0_新旧功能映射表.md` | 71719 | `a8e72c467325e7556d63ebeb576ff7c7049707f7f58c1f77fa2b59f4cfb53255` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 56319 | `c2d4fa4eb2bbcdb74aaf8626e3dcc746ef17c8f53a88934c43d0911557631dcb` |
| `docs/…S-2-R1…Linux定向_result.txt` | 494 | `93a4961503172e8959c4578e2578ee8739f42b521c1d33f88820cec1f2ad62d7` |
| `docs/…S-2-R1…full_regression.txt` | 445 | `15453350c56792475797842ed9c74ec5d0a31f94822abc44803c39f7769ab8e8` |
| `docs/…S-2-R1…windows_未运行记录.txt` | 926 | `133624421f39e2299be394d028458aa1bbf5923e8684040f67a5ad0bb947ba88` |
| `docs/…S-2-R1…交付说明.md` | 9715 | `0c14b7397c861843715080f4771fcc55262896deffa10d412eb4514110400396` |
| `src/ncm2/config.py` | 5860 | `263fe370a36cf914d93bff87265627d7dd8db53101d0135494ccc09aa29792e9` |
| `src/ncm2/ui/pages/import_page.py` | 15560 | `89066f1cedde0eb71ca70c98ae085afa19de2a962a1ade96790b9ecf6e438827` |
| `src/ncm2/ui/trial_app.py` | 4977 | `0e13a7145bd9fde2bbcd70fd3211fe8c3d7f8139b5a0798e240ef3272377db50` |
| `tests/test_config_trial_isolation.py` | 7904 | `be0f288057501fe52b5e87fa3816b1a46fc62f33db6a5e308468951ccb607b0d` |
| `tests/test_ui_import_d83.py` | 17254 | `422dc205e47dad069ffb118dc53186e2741f9fcb5b4ec26790c94862b718a43a` |
| `tests/test_ui_import_meta_edit_loop.py` | 12493 | `44ff27269ff1c56a99cbedc238603470771c85ed0b9ca128f7e03c214b74f513` |
| `tests/test_ui_trial_import_loop.py` | 13194 | `10c85e99505aa441a6e18e5ca12e36c58f2c3ba5e7c50d21cc58439c609784e4` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 13 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表 S-2-R1 隔离边界整改，不代表其他闭环或下一批完成，不自行启动下一批。
