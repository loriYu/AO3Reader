# D8-5-R2 内置规则只读浏览 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`fe7a32ff9174ff9f4f7652f6c2a977f55197b618`（= `origin/main`）。
- 提交链：
  - R2-1 `16cc1817298ce605f7d1438b8753093876f79899`（父 = `fe7a32f`）：源码 / 测试 / 映射表。
  - R2-2 `8e17fc35c06a73c623ef500b271bc84d0752439b`（父 = `16cc181`）：交付说明 / 定向与全量结果 / Windows 未运行记录。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改完结扫描服务、任务调度器、UI 扫描链路、Writer/ORM/DB Schema/Gateway/Cloud；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（R2-1 提交 `16cc181`，7/7 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/ui/pages/rules_catalog_page.py` | 200 | 10412 | 10412 | 10412 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/pages/__init__.py` | 200 | 699 | 699 | 699 | 逐字节一致 | PASS |
| 3 | `src/ncm2/ui/main_window.py` | 200 | 21627 | 21627 | 21627 | 逐字节一致 | PASS |
| 4 | `tests/test_ncm2_d85_r2_rules_catalog.py` | 200 | 5647 | 5647 | 5647 | 逐字节一致 | PASS |
| 5 | `tests/test_ui_app.py` | 200 | 4192 | 4192 | 4192 | 逐字节一致 | PASS |
| 6 | `tests/test_ui_b5.py` | 200 | 5517 | 5517 | 5517 | 逐字节一致 | PASS |
| 7 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 69859 | 69859 | 69859 | 逐字节一致 | PASS |

## 三、R2-1 Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/pages/rules_catalog_page.py` | 10412 | `ad6cd4b16f7f537d092ce0dc774d919f5891c6485be53169af02437ed449e66d` |
| `src/ncm2/ui/pages/__init__.py` | 699 | `af49f2b5f4316db5b021f459d482d181e010433b701dace570d613de83682655` |
| `src/ncm2/ui/main_window.py` | 21627 | `31b86ba9df7cd1e99756f9ed83fa1a282e094a7027a8355332ebd21a51c19eec` |
| `tests/test_ncm2_d85_r2_rules_catalog.py` | 5647 | `f9dc0625354fa8746b9bbb039621f71d102a6895899b33a5b8561eff2de4b260` |
| `tests/test_ui_app.py` | 4192 | `6bc21c391558b4dc4ea2e1c9293ead29bcc694dd88e36e98730470eef8125d51` |
| `tests/test_ui_b5.py` | 5517 | `0561a45756c16b10cb38e9eb31ea654f7089a3744633edbc06084cce111500c0` |
| `docs/NCM2.0_新旧功能映射表.md` | 69859 | `014b2db5f63780968374e9bbaf916ce0365faf8a24b82f41295212667491b677` |

## 四、逐文件核验结果（R2-2 提交 `8e17fc3`，4/4 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 8 | `docs/…D8-5-R2…交付说明.md` | 200 | 8581 | 8581 | 8581 | 逐字节一致 | PASS |
| 9 | `docs/…D8-5-R2…Linux定向_result.txt` | 200 | 7177 | 7177 | 7177 | 逐字节一致 | PASS |
| 10 | `docs/…D8-5-R2…full_regression.txt` | 200 | 3747 | 3747 | 3747 | 逐字节一致 | PASS |
| 11 | `docs/…D8-5-R2…windows_未运行记录.txt` | 200 | 1008 | 1008 | 1008 | 逐字节一致 | PASS |

## 五、R2-2 Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/…D8-5-R2…交付说明.md` | 8581 | `c5c1891bf8ec4ef11791cdc0ea63940c9297d258a55b6b63e14e8d41f07fc17a` |
| `docs/…D8-5-R2…Linux定向_result.txt` | 7177 | `e53064c0f0b240f8298bda597fea9042f405da3ea9ba2a269514d3cd79b959f3` |
| `docs/…D8-5-R2…full_regression.txt` | 3747 | `fc6bc8e487dd958a1b3ff3cded5e2c67c4c02ada64ab924d5761193e544abe57` |
| `docs/…D8-5-R2…windows_未运行记录.txt` | 1008 | `09ce7260152e5d949ac9519cf5915d4b7ceae4084f5d8acc93361c804226613a` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 六、结论

- R2-1 7 个文件、R2-2 4 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表内置规则 / 词典只读浏览能力迁入，不代表规则编辑、词典增删、导入导出或测试实验室完成，不自行启动下一批。
