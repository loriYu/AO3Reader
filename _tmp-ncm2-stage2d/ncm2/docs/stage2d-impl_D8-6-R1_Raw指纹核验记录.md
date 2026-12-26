# D8-6-R1 本地正文预览隐私脱敏 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`6539e9a172bdfb04fe65ac2b53d823b75f79a088`（= origin/main，D8-6 最终 HEAD）。
- 本轮交付链：`6539e9a → e9e5496（业务提交）→ c4ed19f（文档/结果）→ 11ebef8（收口笔，父 = c4ed19f）`；最终 HEAD `11ebef8164e7149cdf13d0056a893899599241f5`。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按最终 HEAD `11ebef8` 下载 Raw 文件（源码 / 测试在业务提交 `e9e5496` 后未再改动，其 blob 与最终 HEAD 逐字节一致，已用 `git rev-parse <sha>:<file>` 核对两提交 blob 相同）；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show 11ebef8:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改 PreviewService / Writer / ORM / 正式 DB / Cloud；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开已通过批次。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `e9e54964bfcb93f7b1b9e8dda8ac4fafab5afedf` | 业务提交 | 源码 2、测试 1 |
| `c4ed19fbdc0d87f9116fc1c91ec1c479562e5511` | 文档 / 结果提交 | 文档矩阵、映射表、3 份结果记录、交付说明 |
| `11ebef8164e7149cdf13d0056a893899599241f5` | 收口笔（回填交付链 SHA，无业务改动） | 交付说明 |

## 三、逐文件核验结果（9/9 通过，最终 HEAD `11ebef8`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/ui/pages/detail_page.py` | 200 | 17821 | 17821 | 17821 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/presentation.py` | 200 | 9539 | 9539 | 9539 | 逐字节一致 | PASS |
| 3 | `tests/test_detail_preview_ui.py` | 200 | 7697 | 7697 | 7697 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 65578 | 65578 | 65578 | 逐字节一致 | PASS |
| 5 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 50015 | 50015 | 50015 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-impl_D8-6-R1_本地正文预览隐私脱敏_Linux定向_result.txt` | 200 | 712 | 712 | 712 | 逐字节一致 | PASS |
| 7 | `docs/stage2d-impl_D8-6-R1_本地正文预览隐私脱敏_full_regression.txt` | 200 | 11523 | 11523 | 11523 | 逐字节一致 | PASS |
| 8 | `docs/stage2d-impl_D8-6-R1_本地正文预览隐私脱敏_windows_未运行记录.txt` | 200 | 759 | 759 | 759 | 逐字节一致 | PASS |
| 9 | `docs/stage2d-impl_D8-6_本地正文预览_交付说明.md` | 200 | 19698 | 19698 | 19698 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/pages/detail_page.py` | 17821 | `5e07accc03ff247887e8965ea8769a5006a4ae428b8e91db695eacf04e44f788` |
| `src/ncm2/ui/presentation.py` | 9539 | `f934ea28342adebc9eee57c18f362cb6cf24d9af70c2466b119e112b85349ab8` |
| `tests/test_detail_preview_ui.py` | 7697 | `8fe9b4e9ed101587f14e558106a71ef65109a9868acce9ba15319780a4ca6910` |
| `docs/NCM2.0_新旧功能映射表.md` | 65578 | `0a94dfb7a47e0f4a8a85cf40ab599b7f9b7198946b896778107c746beb742c5a` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 50015 | `25ad0231e3b2afda81217b1254c53e3fe886f74d503854ec657fe7d705ae00f7` |
| `…R1…Linux定向_result.txt` | 712 | `e15caf5e74cc2f723393d261dae038d6638ebac1b4c9fbafedb82ca788f5cb36` |
| `…R1…full_regression.txt` | 11523 | `f528a7e580dfc2ca54678f20903a0b9e3d7631111e958d9dd38b3e258ffe0b95` |
| `…R1…windows_未运行记录.txt` | 759 | `acb21361885025a2421f4a4e9563a1b2948d7f1f61af2389f991dc1442226338` |
| `…交付说明.md` | 19698 | `d054df8574c2bdb6291e241c31fbaff9d10cf31a00d408cbfacb130162dae95f` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 五、结论

- 9 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本批通过只代表 D8-6-R1 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①。
