# NCM2-P3-3-R1 正文标题候选保留 + 末20章番外判定修复 · Raw 指纹核验记录

- 开工基线：P3-3 功能提交 `e938c2ffad773d223c935d612e4fb998aeffb3e9`；P3-3 Raw 记录 `9ad177b9d293b47805941f96e886d6b92a88af94`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批提交：`882e31fe283931d1e5301a98b961db282748c489`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：8 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `882e31f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 29345 | 29345 | 29345 | `48b5485b4d02` | OK |
| `src/ncm2/library/ingest/metadata.py` | 200 | 5219 | 5219 | 5219 | `69ebaf76cf34` | OK |
| `src/ncm2/library/ingest/models.py` | 200 | 6174 | 6174 | 6174 | `e1377fb4422d` | OK |
| `src/ncm2/library/ingest/service.py` | 200 | 44697 | 44697 | 44697 | `1bd0b8aa3a59` | OK |
| `src/ncm2/library/preview_service.py` | 200 | 9981 | 9981 | 9981 | `c37c533fac44` | OK |

## 测试文件（提交 `882e31f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_3_import_wiring.py` | 200 | 13012 | 13012 | 13012 | `432121efa99b` | OK |

## 台账文档（提交 `882e31f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-3-R1_正文标题候选保留与末20章番外判定_交付说明.md` | 200 | 5590 | 5590 | 5590 | `df2d0a374986` | OK |
| `docs/stage2d-impl_NCM2-P3-3-R1_正文标题候选保留与末20章番外判定_测试记录.txt` | 200 | 3913 | 3913 | 3913 | `dc99783d7961` | OK |

## 改动范围留痕

- 缺口 A：`ExtractedMeta` / `IngestItemResult` 增量字段 `meta_title`；`metadata.extract_meta` 独立保留正文规则标题候选，不覆盖最终 `title`；四条成功导入路径结果带出该候选。
- 缺口 B：`PreviewService` 只读新增 `chapter_titles`（复用 `analyze_chapters`）与 `body_tail`（尾部 2000 字）；`IdentifyService` 用真实末 20 章标题 + 尾部 2000 字接入 `detect_extra`；`IdentifySuggestion.has_extra` 增量透传。
- 未重写五组正则、未改章节识别算法；未做物理落盘改名 / 远端稳定名；未接云端；未接触 N1 正式库、正式资料目录或真实备份。
