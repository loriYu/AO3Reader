# D8-7-R1-R1 编辑入口信号贯通 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`1eacea1892019b2db77c796bb85fade30ec18bc6`（= origin/main，D8-7-R1 最终 HEAD，已冻结）。
- 本轮交付链：`1eacea1 → f254ca1（业务提交：信号驱动贯通测试）→ bca3678（文档 / 结果提交）→ e437a04（Raw 记录首版）→ ef8af17（收口笔：交付说明回填）→ f64ed56（Raw 回填）→ 56e053c（收口笔：交付说明回填）→ 925614e（Raw 记录收口）→ 114d554（收口笔：交付说明终版回填）`；最终 HEAD 以 `git rev-parse HEAD` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按最终 HEAD 下载 Raw 文件（业务测试在业务提交 `f254ca1` 后未再改动；文档 / 结果在 `bca3678`；交付说明经收口笔回填交付链 SHA，其 blob 为收口版本）；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show HEAD:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改 Writer / ORM / Gateway / DB / Cloud / 导入流水线 / 对话框 / 主窗口装配；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开 D8-1～D8-7、P1-B、A26 R1–R8。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `f254ca1f22803ef8e3d6b5ba595d27c4115f84af` | 业务提交 | 信号驱动贯通 E2E 测试 1 例 |
| `bca3678326885d7bbd1731d72408d144de3f4d13` | 文档 / 结果提交 | 映射表、专题矩阵、3 份结果记录、交付说明首版 |
| `e437a0448d4fd97288e763ddec6844e4e74a270f` | Raw 核验记录 | 本记录首版；核验 7 个交付文件 |
| `ef8af17e34840a7539326d202525210557370c9b` | 收口笔 | 交付说明回填交付链 SHA；无业务改动 |
| `f64ed56147a8a22232e7f2a40b2c9671f33fbab5` | Raw 回填 | 回填最终字节与指纹；无业务改动 |
| `56e053c2d1c57b7ed40ff5e3ba39a9372d6fa711` | 收口笔 | 交付说明回填最终交付链 SHA；无业务改动 |
| `925614e979179805926ce89aaa9823fd5df307c2` | Raw 记录收口 | 本记录终版；无业务改动 |
| `114d5549e105b52ca8afc787d9baa23d13a72851` | 收口笔 | 交付说明终版回填提交链；无业务改动 |

## 三、逐文件核验结果（7/7 通过，HEAD 见 git rev-parse HEAD）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `tests/test_ui_import_meta_edit_loop.py` | 200 | 11525 | 11525 | 11525 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 66691 | 66691 | 66691 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 51236 | 51236 | 51236 | 逐字节一致 | PASS |
| 4 | `docs/stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_Linux定向_result.txt` | 200 | 460 | 460 | 460 | 逐字节一致 | PASS |
| 5 | `docs/stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_full_regression.txt` | 200 | 427 | 427 | 427 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_windows_未运行记录.txt` | 200 | 918 | 918 | 918 | 逐字节一致 | PASS |
| 7 | `docs/stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_交付说明.md` | 200 | 7283 | 7283 | 7283 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_ui_import_meta_edit_loop.py` | 11525 | `0f4001f617a20eb5e9a9090fb96b0d3253075251be3d9593156d3043b86c27b6` |
| `docs/NCM2.0_新旧功能映射表.md` | 66691 | `f7e184ce21ee187dd10b78715be2c056d6bc68d39214e06867d2bbaff3302472` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 51236 | `4c69de9d799828fd4559e997f90164d743a22d9811af719aa6f6122a3d9a6f10` |
| `…D8-7-R1-R1…Linux定向_result.txt` | 460 | `ec2ba3f8d31e262803f2a73dd6aaebb2ff7124ea0a2d0f08237176f620e943ac` |
| `…D8-7-R1-R1…full_regression.txt` | 427 | `adfd46314105db47abe0243ec8f4f13c2345200ea1636b19be9ebc5d6a8721b9` |
| `…D8-7-R1-R1…windows_未运行记录.txt` | 918 | `2aa2c37b7f00a37f40de127f67a87cddd16216dbade14b5d79102c60b5aacc89` |
| `…D8-7-R1-R1…交付说明.md` | 7283 | `1fbf6e683c4d0cd59451f1580617d689a99e34f6e02e6119f608150d3a089d62` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 7 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 最终复核；本批通过只代表 D8-7-R1-R1 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①。
