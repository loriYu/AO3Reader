# NCM2-P3-B-2-R2 标签写回绑定已确认预览候选 · Raw 指纹核验记录

- 开工基线：NCM2 功能提交 `cd9c576bf5a1711f148bf83a938f0fd68a3d8773`；Raw 留证 `fd3256bc1165df879e52ebc163bff430f4cfdc32`（= `origin/main`）
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`c1c69aa5024b67ca9472058f33147361a8e01a37`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`c1c69aa`），无未推送差异。

## 生产源码（提交 `c1c69aa`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/reextract_service.py` | 200 | 20810 | 20810 | 20810 | `9b6cf9efd3d1` | OK |

## 测试文件（提交 `c1c69aa`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_b2_reextract_completion.py` | 200 | 31583 | 31583 | 31583 | `4481c815be69` | OK |

## 台账文档（提交 `c1c69aa`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-2-R2_标签写回绑定预览候选_交付说明.md` | 200 | 6410 | 6410 | 6410 | `95050f34e7a5` | OK |
| `docs/stage2d-impl_NCM2-P3-B-2-R2_标签写回绑定预览候选_测试记录.txt` | 200 | 4375 | 4375 | 4375 | `5b4809dc05dc` | OK |

## 改动范围留痕

- 标签写回绑定预览快照候选：快照候选非空、传入标签与快照一致、实时重扫与快照一致；任一不一致拒绝并要求重新预览；写回采用快照候选，不采信调用方自填标签串。
- `override_tags=True` 仅放开已有非空标签保护，不构成绕过预览候选确认的授权；`override_tags=False` 继续严格保护；`TAG_SAME` / `TAG_EMPTY` 不产生无意义写回。
- 未改 tag_taxonomy / source_platform 词表、正则、分组顺序；未改五组 N1 正则及快照、章节识别正则、N1 末 20 章判定语义、番外判定语义、编码探测候选顺序；未改 G7 与任务中心。
- 不写库回填、不覆盖已有标签 / 平台、无新增批量回填 / 清洗 / 重抽任务；未新增或改动 UI；未接云端；未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停。
