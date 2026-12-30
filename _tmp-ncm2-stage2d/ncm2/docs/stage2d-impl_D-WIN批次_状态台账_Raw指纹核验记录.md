# NCM2.0 D-WIN 批次 · 状态台账 · Raw 指纹核验记录

- 功能提交：`6da4a728baf87ba05e538cf6f0115826ff99a3fb`（main，已 push）；push 后 `origin/main` 与本地 HEAD 平齐。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件逐字节比对（字节数 / SHA256 前 12 位 / blob SHA）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 结论：1 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，逐字节 IDENTICAL；`BAD 0`。

## 纳入核验文件（功能提交 `6da4a72`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_D-WIN批次_状态台账.md` | 200 | 5342 | 5342 | `0d1e5dfcde21` | `37beef553fe34aafb6c656495978ff07eb34a89a` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 改动范围

- 仅新增 D-WIN 批次状态总台账：登记批次0 / 1A / 1B 已关闭、1C 待开工；记录 1B R4/R5 提交链、独立复核 PASS 依据与仍 BLOCKED 的未验证项。
- 源码：**零改动**；未改 1B 已通过的 FileFallback 时序 / 共享代码，未触 DPAPI、Adapter、`context.py`、`app.py`、1C 门禁。
