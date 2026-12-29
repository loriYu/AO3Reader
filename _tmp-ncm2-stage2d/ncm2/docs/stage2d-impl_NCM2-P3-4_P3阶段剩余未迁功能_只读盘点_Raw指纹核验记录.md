# NCM2-P3-4 P3 阶段剩余未迁功能只读盘点 · Raw 指纹核验记录

- 开工基线：P3-3-R4 功能提交 `3f80f29`；P3-3-R4 Raw 记录 `d5312b42e303a5c36baa5bd2e961c6600bbab0e1`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批台账提交：`92cb23aeb10bf01dc81086ad4939b50578601af8`（盘点报告 + 测试记录）；编号修正提交 `f1ebac5818b4bdeb48bf9631866c1f1d6e98ea7e`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。Git 远端 blob 与本地 HEAD 另经 `git fetch` 后 `origin/main` blob 比对一致。
- 结论：2 个台账文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。

## 台账文档（提交 `f1ebac5`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-4_P3阶段剩余未迁功能_只读盘点.md` | 200 | 26563 | 26563 | 26563 | `37fc09269538` | OK |
| `docs/stage2d-impl_NCM2-P3-4_P3阶段剩余未迁功能_只读盘点_记录.txt` | 200 | 4288 | 4288 | 4288 | `0b9deee812b5` | OK |

## 核验留痕

- 本轮为纯只读盘点，未改业务源码、未改测试；无生产源码 / 测试文件纳入本批提交。
- 测试基线：定向识别四套件 76 passed；全量回归 2118 passed / 2 skipped / 0 failed（380.86s），与 R4 留证一致。
- 未重写五组 N1 正则；未改番外判定语义、章节识别算法、编码探测候选顺序；未做物理改名 / 远端稳定名；未接云端；未接触 N1 正式库、正式资料目录或真实备份。
- Windows 行为未实测，结论不冒充 Windows 验收。
