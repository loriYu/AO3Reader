# NCM2-P3-B-3 识别 / 导入层标签与来源平台线索接线 · Raw 指纹核验记录

- 开工基线：NCM2 当前 HEAD `ae16a9e8cadfd797b3ccc2107c21c8cd9ddef2af`（= `origin/main`）；上一功能提交 `c1c69aa5024b67ca9472058f33147361a8e01a37`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`9d07450539f9c9daf2182f40e99ec4d5ef317691`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：下列 17 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`9d07450`），无未推送差异。

## 生产源码（提交 `9d07450`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/core/metadata_gateway.py` | 200 | 10356 | 10356 | 10356 | `9ca063567e3b` | OK |
| `src/ncm2/library/identify_service.py` | 200 | 52744 | 52744 | 52744 | `aa9c5bf0352e` | OK |
| `src/ncm2/library/ingest/metadata.py` | 200 | 6905 | 6905 | 6905 | `af85be0d52d2` | OK |
| `src/ncm2/library/ingest/models.py` | 200 | 6645 | 6645 | 6645 | `9422a201e1af` | OK |
| `src/ncm2/library/ingest/service.py` | 200 | 45258 | 45258 | 45258 | `caf9046b7921` | OK |
| `src/ncm2/library/tags.py` | 200 | 5100 | 5100 | 5100 | `305ff6a33c19` | OK |
| `src/ncm2/library/validation.py` | 200 | 5484 | 5484 | 5484 | `3e9e0f12d870` | OK |
| `src/ncm2/ui/pages/identify_page.py` | 200 | 40878 | 40878 | 40878 | `bb9594795e9d` | OK |

## 测试文件（提交 `9d07450`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_tags_group_preservation.py` | 200 | 4028 | 4028 | 4028 | `1a2f3fa2313a` | OK |
| `tests/test_ui_import_meta_edit_loop.py` | 200 | 12493 | 12493 | 12493 | `3c25a3e8b58b` | OK |
| `tests/test_ui_meta_edit_loop.py` | 200 | 5154 | 5154 | 5154 | `0b2e68279302` | OK |
| `tests/test_writer_metadata.py` | 200 | 9149 | 9149 | 9149 | `2eecae4847bc` | OK |
| `tests/test_writer_metadata_edit_loop.py` | 200 | 11636 | 11636 | 11636 | `4a4490938a14` | OK |
| `tests/test_ncm2_p3_b3_tag_platform_ui.py` | 200 | 7380 | 7380 | 7380 | `1e14879dfbb7` | OK |
| `tests/test_ncm2_p3_b3_tag_platform_wiring.py` | 200 | 18080 | 18080 | 18080 | `a60ca13a080f` | OK |

## 台账文档（提交 `9d07450`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-3_识别导入层标签平台线索接线_交付说明.md` | 200 | 9961 | 9961 | 9961 | `fb9efd4fe5dc` | OK |
| `docs/stage2d-impl_NCM2-P3-B-3_识别导入层标签平台线索接线_测试记录.txt` | 200 | 5613 | 5613 | 5613 | `1b38f8d232f4` | OK |

## 改动范围留痕

- 识别建议层新增只读标签 / 平台候选；受控回填复用既有 Writer / 准入 / 审计 / 乐观并发链路；同书标签 + 平台合并单次 `apply_edit`，避免二次写回推后 `updated_at` 致并发快照误判。
- 导入元数据在 sidecar 非空时透传、空字段才由标签体系 / 平台三级识别补入，抽取线索独立留痕；平台字段纳入可编辑白名单与撤销快照。
- 标签自由文本走 `normalize_manual` 归组，结构化 JSON 分组保留，未退回逐字符拆分；平台仅接受 16 个标准名或空串。
- 未改 tag_taxonomy / source_platform 词表、正则、分组顺序；未改 G4 / G5 查重版本比较（等 D11）、G6 自动分级打星、G8 byline、G9 落盘名 / 云端稳定名；未改 G7 与任务中心。
- 不写库自动回填、不覆盖已有标签 / 平台、无新增批量回填 / 清洗 / 重抽任务；未接云端；未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停。
