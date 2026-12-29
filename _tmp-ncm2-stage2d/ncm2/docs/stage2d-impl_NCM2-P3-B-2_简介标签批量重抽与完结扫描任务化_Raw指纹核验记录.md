# NCM2-P3-B-2 简介/标签批量重抽编排 + G7 完结扫描任务化 · Raw 指纹核验记录

- 开工基线：NCM2 `e399bf3be97a0d962f6e57bf9492f6fbe8519d6e`（= `origin/main`）
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`fde1015077cd4d341c06912ca36b7241974d86ef`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`fde1015`），无未推送差异。

## 生产源码（提交 `fde1015`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/reextract_service.py` | 200 | 18946 | 18946 | 18946 | `04a25d429a0f` | OK |

## 测试文件（提交 `fde1015`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_b2_reextract_completion.py` | 200 | 19879 | 19879 | 19879 | `4b0ce860e4de` | OK |

## 台账文档（提交 `fde1015`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-2_简介标签批量重抽与完结扫描任务化_交付说明.md` | 200 | 9422 | 9422 | 9422 | `b120f1ccca91` | OK |
| `docs/stage2d-impl_NCM2-P3-B-2_简介标签批量重抽与完结扫描任务化_测试记录.txt` | 200 | 4464 | 4464 | 4464 | `f2fa0ee4fc50` | OK |

## 改动范围留痕

- G2 简介/标签批量重抽编排（只读候选 → 受控预览 → 受控写回，标签默认保护已有非空/人工结果）；G7 后台完结扫描任务化既有链路补齐与隔离验收。
- 未改五组 N1 正则及快照、章节识别正则、N1 末 20 章判定语义、番外判定语义、编码探测候选顺序。
- 不写库回填、不覆盖已有标签/平台、无新增批量回填/清洗/重抽任务；未新增或改动 UI；未接云端；未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停。
