# D8-7 元数据编辑持久化闭环 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`a13814d7cfe1e52c03591a75c35b39294f658e22`（= origin/main，D8-6-R1 最终 HEAD）。
- 本轮交付链：`a13814d → f5dfaf6（业务提交：隔离库 E2E 测试）→ d4dcbea（文档 / 结果提交）→ 5d646ce（交付链回填收口笔）`；最终 HEAD `5d646ce76dfde489d6609f928cd50b2d3b95c373`。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按最终 HEAD `5d646ce` 下载 Raw 文件（测试在业务提交 `f5dfaf6` 后未再改动，其 blob 与最终 HEAD 逐字节一致；文档 / 结果在 `d4dcbea`，交付说明经 `5d646ce` 回填交付链 SHA）；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show HEAD:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改 Writer / ORM / Gateway / DB / Cloud；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开已通过批次。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `f5dfaf6d74a35cd2e4f51f3ad7d2927781be0cc1` | 业务提交 | 测试 2（服务层 + UI 端到端） |
| `d4dcbeaece9b7393514adaaa37f3dfead4d4ca37` | 文档 / 结果提交 | 文档矩阵、映射表、3 份结果记录、交付说明 |

## 三、逐文件核验结果（8/8 通过，最终 HEAD `5d646ce`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `tests/test_writer_metadata_edit_loop.py` | 200 | 11500 | 11500 | 11500 | 逐字节一致 | PASS |
| 2 | `tests/test_ui_meta_edit_loop.py` | 200 | 5154 | 5154 | 5154 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 66196 | 66196 | 66196 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 50417 | 50417 | 50417 | 逐字节一致 | PASS |
| 5 | `docs/stage2d-impl_D8-7_元数据编辑持久化闭环_Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-impl_D8-7_元数据编辑持久化闭环_full_regression.txt` | 200 | 3667 | 3667 | 3667 | 逐字节一致 | PASS |
| 7 | `docs/stage2d-impl_D8-7_元数据编辑持久化闭环_windows_未运行记录.txt` | 200 | 858 | 858 | 858 | 逐字节一致 | PASS |
| 8 | `docs/stage2d-impl_D8-7_元数据编辑持久化闭环_交付说明.md` | 200 | 12380 | 12380 | 12380 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_writer_metadata_edit_loop.py` | 11500 | `986f09a0d075478f8d7edfbdc3ccd9fd5656adca3f31f13a0370d4deb63f9fbd` |
| `tests/test_ui_meta_edit_loop.py` | 5154 | `2c0d128dcae8be7326838001245f799656149a2789c40d089b4f938403cee4f1` |
| `docs/NCM2.0_新旧功能映射表.md` | 66196 | `b6919b92a31aa9324d325976b7d786b52538059f33cf0a552accba6400bcda6e` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 50417 | `93132ee7801e30bbb9e26895d88aa030a05d823172dec97e8b9cf3780e187b57` |
| `…D8-7…Linux定向_result.txt` | 100 | `326e42e3690c053a7e74b2068551fc4fc4e63271f20e3fa39e6e8e04e4fe9a80` |
| `…D8-7…full_regression.txt` | 3667 | `b0c7c8c55d76bcd58f0c0b1b2d1d65927c9796832ee30359eacc2bc0fcb877b0` |
| `…D8-7…windows_未运行记录.txt` | 858 | `d448443f0cf512eb04e2bb5b791360da045b0d174f737b19f2cb46455bd33917` |
| `…D8-7…交付说明.md` | 12380 | `38490664b978f212a4ed0fbc452f4cde9d95c2e5ad8ba09d5c9dc51da9c3f831` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 五、结论

- 8 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本批通过只代表 D8-7 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①。
