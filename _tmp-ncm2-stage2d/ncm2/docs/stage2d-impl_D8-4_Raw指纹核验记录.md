# D8-4 全量迁移矩阵核对与规划 Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`89ed27edf0c2b3297a95feacefb3681b1822d982`（C1 R1 复核通过 HEAD）；本轮交付链 `da38893 → 9db8f75`，连续父子。
- 预期字节数与 SHA-256 以台账章节 6.39.4 为准（台账自身与本核验记录文档 blob 哈希不回填台账）。
- 核验环境：vm Ubuntu 22.04.5；Python 3.12.11；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按对应提交 SHA 下载 Raw 文件；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与台账预期字节数、SHA-256 比较；
  5. 用 `git show <对应SHA>:<文件路径>` 导出 Git blob，与下载文件逐字节比对；
  6. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改任何业务源码、测试或既有提交；未新增业务功能；未连接正式数据库、正式资料或真实云盘；缤纷 S3 继续暂停；未进入 C2 / C3 / D11。

## 二、提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `da38893cb920b99a2e418991f95adac2f7665a13` | `docs/NCM2.0_新旧功能映射表.md`、`docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` |
| `9db8f75e41cddfd2edb3cf3070e7dbd7bf4f6fd1` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 三、逐文件核验结果（3/3 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `docs/NCM2.0_新旧功能映射表.md` | `da38893` | 200 | 43671 | 43671 | 43671 | `fb186f57defc53eb2d44381ab1a802889f5f35becfcda42d10e0c4dfb4969a79` | `fb186f57defc53eb2d44381ab1a802889f5f35becfcda42d10e0c4dfb4969a79` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` | `da38893` | 200 | 34809 | 34809 | 34809 | `a6bbcf58f53871afdacc30e93160f81349bc77f90e42d9ffadf4832aeff5c6b7` | `a6bbcf58f53871afdacc30e93160f81349bc77f90e42d9ffadf4832aeff5c6b7` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 3 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `9db8f75` | 200 | 389769 | 389769 | 389769 | `5241b087992851ea9d3e4bd6a1c87efb02aaf2dd1a6f2feabbaa52e0274e303c` | `5241b087992851ea9d3e4bd6a1c87efb02aaf2dd1a6f2feabbaa52e0274e303c` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 四、当前 HEAD 下的追加复核

笔 2 `9db8f75` 为台账回填笔，未改动笔 1 的两个交付文件；在当前 HEAD `9db8f75` 下重新 `git show` 上述两个 blob，字节数与 SHA-256 与台账 6.39.4 预期值全部一致。台账文件自身 blob 指纹（第 3 行）仅作一致性记录，按口径不回填台账。

## 五、结论

- 3 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与台账预期 SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本轮为纯盘点 / 规划，不构成功能验收结论，不宣布 D8-4 或 NCM 2.0 整体通过，不自行销账挂账①，不进入 C2 / C3 / D11。

---

# D8-4 R1 依赖方向修正 Raw 字节与 SHA-256 独立核验记录

## 六、R1 核验范围与基线

- 任务书基线：`315d1f2716c9f1a9a4983ca5ee9a989c6b07ea0c`（D8-4 初版 HEAD）；R1 交付链 `f125984 → c5c2e89 → 笔3（本记录）`，连续父子。
- 本轮唯一业务交付文件为规划文档；台账为回填笔，本核验记录文档 blob 哈希不回填台账。
- 核验环境：vm Ubuntu 22.04.5；Python 3.12.11；网络直连 `raw.githubusercontent.com`。
- 核验方法同上：下载 Raw → 记录 HTTP / Content-Length / 实际字节 → 算 SHA-256 → 与 `git show <sha>:<rel>` blob 逐字节比对。
- 约束遵守：纯文档整改，未改业务源码、测试、数据库或既有已通过批次；未接通生产可信上下文、未解除 fail-closed；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停；未进入 C2 / C3 / D11。

## 七、R1 提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `f1259842939ac0063a997cb84e0a8f77be500292` | `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md`（R1 唯一改动文件） |
| `c5c2e899a0188fce8021ac0eb78de76b91269a2a` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 八、R1 逐文件核验结果（预期值，远端实测回填见第九节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` | `f125984` | 35460 | `1a1741ab731eaaa0bdd61374dd8493464af13f9d397624d226999284da64b26b` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `c5c2e89` | 395167 | `ff2f894925b68313d5525f6bbce60b287921017f3d8f133cd2197246b42cd09d` |

## 九、R1 远端 Raw 实测回填（2/2 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` | `f125984` | 200 | 35460 | 35460 | 35460 | `1a1741ab731eaaa0bdd61374dd8493464af13f9d397624d226999284da64b26b` | `1a1741ab731eaaa0bdd61374dd8493464af13f9d397624d226999284da64b26b` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `c5c2e89` | 200 | 395167 | 395167 | 395167 | `ff2f894925b68313d5525f6bbce60b287921017f3d8f133cd2197246b42cd09d` | `ff2f894925b68313d5525f6bbce60b287921017f3d8f133cd2197246b42cd09d` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 十、R1 结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮未实施任何功能；未将 D8-4 标记为通过；状态：待 ChatGPT 独立复核。
