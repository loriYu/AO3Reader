# B1 档 2-R1 审计误报修复 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`919debbb31a47da3fe0f475aa9103d6fa645fbd8`（= `origin/main`，B1 档 2 收口）。
- NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 源码 / 测试 / 台账提交：`c4ccfe6e9641f6d1243cc6701e02b4c5fef240d2`（父 = 基线 `919debb`）。
- E2E 夹具二进制写入提交：`27ba53ca97315c9a4776e999a20e7c9d47d5a71c`（父 = `c4ccfe6`）。
- 文档 / 结果记录提交：`003c9a860fe90fe41b8a062336b06ee1a43e837c`（父 = `27ba53c`）。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按提交 `003c9a8` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show 003c9a8:<文件>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Gateway / DB Schema / Cloud / 调度器 / 生产授权模型；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动其他批次或下一批；未削弱授权、审计、锁、路径守卫、fail-closed。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `c4ccfe6` | 源码 / 测试 / 台账落地 | `pending_service.py`、`test_pending_completion_grouping_b1.py`、两份映射矩阵 |
| `27ba53c` | E2E 夹具可移植性适配（仅测试） | `test_ui_pending_completion_e2e_b1.py` |
| `003c9a8` | 文档 / 结果记录 | 4 份 Linux/Windows 结果记录、本批交付说明（收口笔前版本） |
| `8e3f6e5` | 交付说明收口笔（无业务改动） | 交付链 SHA 回填，交付说明终版 |
| （本记录提交） | Raw 核验记录 | 本记录 |

## 三、逐文件核验结果（10/10 通过；源码/测试/台账/记录提交 `003c9a8`，交付说明收口笔终版 `8e3f6e5`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/pending_service.py` | 200 | 22247 | 22247 | 22247 | 逐字节一致 | PASS |
| 2 | `tests/test_pending_completion_grouping_b1.py` | 200 | 16691 | 16691 | 16691 | 逐字节一致 | PASS |
| 3 | `tests/test_ui_pending_completion_e2e_b1.py` | 200 | 6822 | 6822 | 6822 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 72501 | 72501 | 72501 | 逐字节一致 | PASS |
| 5 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 58976 | 58976 | 58976 | 逐字节一致 | PASS |
| 6 | `docs/…R1…Linux定向_result.txt` | 200 | 584 | 584 | 584 | 逐字节一致 | PASS |
| 7 | `docs/…R1…full_regression.txt` | 200 | 593 | 593 | 593 | 逐字节一致 | PASS |
| 8 | `docs/…R1…windows_定向_result.txt` | 200 | 657 | 657 | 657 | 逐字节一致 | PASS |
| 9 | `docs/…R1…windows_full_regression.txt` | 200 | 4661 | 4661 | 4661 | 逐字节一致 | PASS |
| 10 | `docs/…R1…交付说明.md`（收口笔终版，提交 `8e3f6e5`） | 200 | 7366 | 7366 | 7366 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/pending_service.py` | 22247 | `97e3d7f98ed4f79fe393af857c0f2167b7ba4c64679722f68767db9db2463b33` |
| `tests/test_pending_completion_grouping_b1.py` | 16691 | `3e54fc41ad0585859bcec5645e9d904ba4d39c9a2a7f538da22e2f52e3c4dc78` |
| `tests/test_ui_pending_completion_e2e_b1.py` | 6822 | `7402cf47953a072432522633183040e3009377b30c9f2146da953cfb336c6952` |
| `docs/NCM2.0_新旧功能映射表.md` | 72501 | `fce0fc01604395763d763d200e34cc863d79a39e635ec16a2d1e758a0111afa5` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 58976 | `4ce90b677e698a8a15123baa46ec8a56abefc942de7cd554b8acca35cf1c3cb2` |
| `docs/…R1…Linux定向_result.txt` | 584 | `c848e79b81d59a69f20c062950194f882009a54b5afba9ee22705164b65f7569` |
| `docs/…R1…full_regression.txt` | 593 | `76992a592796ee5ae5edfadc35ec80c43efeb9fa9976f254b3706221705515c8` |
| `docs/…R1…windows_定向_result.txt` | 657 | `cb33cc70afbd6a9218ee577e21a0fb528fcc3d95852f01b2c80bb6e5b2e09a10` |
| `docs/…R1…windows_full_regression.txt` | 4661 | `94b3021b2837a05115ff8747c6918279ff91755c2d334d074ed085e70bb2b6de` |
| `docs/…R1…交付说明.md`（收口笔终版，提交 `8e3f6e5`） | 7366 | `2e15fdcc8e8aec3de2384924d0afa06e17781bf459b20987f1f652ece49c7ae2` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录；交付说明收口笔终版指纹见文末补记。

## 五、结论

- 10 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执通过只代表 B1 档 2-R1 审计误报整改的源码 / 测试 / 台账 / 记录留痕一致，不代表 NCM 2.0 整体可用或生产放行；不自行启动下一批。
