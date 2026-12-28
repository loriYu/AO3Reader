# S-2-R2 根目录身份绑定 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`0f31710c020ae0e8bde1708f9e00e147f469d2fc`（= `origin/main`，S-2-R1 收口笔）。
- 提交链：
  - S-2-R2-1 `189908c`（父 = `0f31710`）：源码 / 测试（根目录身份绑定 fail-closed + 回归用例）。
  - S-2-R2-2 `ae67a6e364956a5147bc072de88721bdb27b2df7`（父 = `189908c`）：台账 / 映射 / 矩阵 / 定向与全量结果 / Windows 未运行记录 / 交付说明。
  - 核验时 `HEAD = ae67a6e`；本记录在收口笔提交后，最终一致性以收口笔回填为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `ae67a6e` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Schema / Gateway / Cloud / 调度器 / 生产授权模型；未连正式库、正式资料目录或真实云盘；未启动其他批次；缤纷 S3 继续暂停。

## 二、逐文件核验结果（8/8 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 71948 | 71948 | 71948 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 56812 | 56812 | 56812 | 逐字节一致 | PASS |
| 3 | `docs/…S-2-R2…Linux定向_result.txt` | 200 | 463 | 463 | 463 | 逐字节一致 | PASS |
| 4 | `docs/…S-2-R2…full_regression.txt` | 200 | 451 | 451 | 451 | 逐字节一致 | PASS |
| 5 | `docs/…S-2-R2…windows_未运行记录.txt` | 200 | 809 | 809 | 809 | 逐字节一致 | PASS |
| 6 | `docs/…S-2-R2…交付说明.md` | 200 | 6138 | 6138 | 6138 | 逐字节一致 | PASS |
| 7 | `src/ncm2/config.py` | 200 | 6699 | 6699 | 6699 | 逐字节一致 | PASS |
| 8 | `tests/test_config_trial_isolation.py` | 200 | 10843 | 10843 | 10843 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/NCM2.0_新旧功能映射表.md` | 71948 | `be1e481214deafd30716c1ab5675aba504c36b2123f9ba3ffa25a9bb82a86f5c` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 56812 | `61dc10fa9ea103d0213dceed97c364e3101ff1042ddb855acd57e256be3a4093` |
| `docs/…S-2-R2…Linux定向_result.txt` | 463 | `0e5c16b72f4d88cea45dac61a116e83a55302b4de9d5d043dbdc9afca4973c43` |
| `docs/…S-2-R2…full_regression.txt` | 451 | `69b67c35eeafafd6eaa446d960d9a83f5c9207af8b03bd5c587e2eaacb39d29a` |
| `docs/…S-2-R2…windows_未运行记录.txt` | 809 | `4c6c167633d1115bc2ca1acf4fe4f94e7753b596bd5bbfe2982af0c444267683` |
| `docs/…S-2-R2…交付说明.md` | 6138 | `754c8d53798d8e42a4a72e08c41bcdd2d8d03d1db4a7531631495029c435a78e` |
| `src/ncm2/config.py` | 6699 | `07bb624604760843a67af082dc6a5713b35fc53d3502b2a6d7e6211c59300d81` |
| `tests/test_config_trial_isolation.py` | 10843 | `701b385b1d163fe8952f7b0bd3760928fd904066c2634031f3cb7a60aba50947` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 8 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表 S-2-R2 根目录身份绑定整改，不代表其他闭环或下一批完成，不自行启动下一批。
