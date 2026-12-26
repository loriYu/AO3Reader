# NCM2-P2 简介前缀剥离 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`4dfc1c9394b80b4b6ab5b572312a9a3750c85f3c`（= origin/main，D8-7-R1-R1 最终收口）。
- NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`；快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/adclean.py` 27381 字节，SHA-256 `275ea2e4d15f620c550451315469a7df3aebff96d87b8a51faec400c09d3f1e3`。
- P2 源码/测试落地提交：`e5fda8e7c9c7fe8545c3a59105c783bb0470cd88`（本轮核对 `git diff e5fda8e HEAD` 对两文件均为空，源码/测试未再改动）。
- 本轮台账/结果提交：`11988906a4c44671517dfbc57bffca95f0cf3898`（父 = 基线 `4dfc1c9`）。
- 本轮 Raw 核验记录提交：`3d636257e75fcacace5907cd37eb9fb49eec5035`（父 = 台账提交 `1198890`）。
- 收口笔：`3f20f63df6ff8318ccb9c5ab350ebb93c36d1f8d`（父 = Raw 记录 `3d63625`，交付说明回填交付链 SHA，无业务改动）；最终 HEAD `3f20f63` 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 源码/测试按固定 P2 提交 `e5fda8e` 下载 Raw；本轮台账/结果文档按本轮 HEAD 下载 Raw；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show <sha>:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer/ORM/Gateway/DB/Cloud/导入流水线；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开 D8-1～D8-7、P1-B、A26 R1–R8。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `e5fda8e7c9c7fe8545c3a59105c783bb0470cd88` | P2 源码/测试落地（固定快照） | `rules/ad_diagnosis.py`、`test_ncm2_p1b_ad_diagnosis.py` |
| `11988906a4c44671517dfbc57bffca95f0cf3898` | 本轮台账/结果提交 | 映射表、专题矩阵、3 份结果记录、交付说明首版 |
| `3d636257e75fcacace5907cd37eb9fb49eec5035` | Raw 核验记录 | 本记录首版；核验 8 个交付文件 |
| `3f20f63df6ff8318ccb9c5ab350ebb93c36d1f8d` | 收口笔 | 交付说明回填交付链 SHA；本记录同步回填最终交付链与说明终版指纹；无业务改动 |

## 三、逐文件核验结果（8/8 通过）

### 3.1 P2 源码/测试（固定提交 `e5fda8e`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/rules/ad_diagnosis.py` | 200 | 26146 | 26146 | 26146 | 逐字节一致 | PASS |
| 2 | `tests/test_ncm2_p1b_ad_diagnosis.py` | 200 | 18324 | 18324 | 18324 | 逐字节一致 | PASS |

### 3.2 本轮台账/结果（最终 HEAD `3f20f63`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 3 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 67192 | 67192 | 67192 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 51665 | 51665 | 51665 | 逐字节一致 | PASS |
| 5 | `docs/…NCM2-P2…Linux定向_result.txt` | 200 | 1100 | 1100 | 1100 | 逐字节一致 | PASS |
| 6 | `docs/…NCM2-P2…full_regression.txt` | 200 | 701 | 701 | 701 | 逐字节一致 | PASS |
| 7 | `docs/…NCM2-P2…windows_未运行记录.txt` | 200 | 881 | 881 | 881 | 逐字节一致 | PASS |
| 8 | `docs/…NCM2-P2…交付说明.md` | 200 | 5843 | 5843 | 5843 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/rules/ad_diagnosis.py` | 26146 | `a9ec1786aef05ce49436dcb970969bc0380da3dbb6fa99c46a82d975700a72e4` |
| `tests/test_ncm2_p1b_ad_diagnosis.py` | 18324 | `c0b86a2f843d3b9e94493333b6a4665825ba26be9d26bea36a4252c2d8102612` |
| `docs/NCM2.0_新旧功能映射表.md` | 67192 | `78d510e9dfc1f2e3626a5f15cb7dea92d098e374184a9f7a0b0660a8ec073ea6` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 51665 | `270efaee41f928f35033f2a4b3b4196ffbb5afeb7b3a4260eea59d3048448982` |
| `…NCM2-P2…Linux定向_result.txt` | 1100 | `75e9e5179ff375fb67d643a7267b51c8ac2d78fe8b862fdc858a6af6e9570ce0` |
| `…NCM2-P2…full_regression.txt` | 701 | `d8c8ac482e5b2be4766222f5cf68b6c5f3a3a03d3dea4eb42a511530c52f1cee` |
| `…NCM2-P2…windows_未运行记录.txt` | 881 | `b72c0f5beec3ca1b4acc20605aaa98e31f89b502b6eb0203e1023446442173d0` |
| `…NCM2-P2…交付说明.md` | 5843 | `0ad1bc486e925c908ed66ff136cb65df922669b3ebc8d5609e6d651838d1cb98` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 8 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执通过只代表 P2 简介前缀剥离只读诊断能力复核关闭，不代表 NCM 2.0 整体可用、不代表简介写回清洗已获授权；不销账挂账①。
