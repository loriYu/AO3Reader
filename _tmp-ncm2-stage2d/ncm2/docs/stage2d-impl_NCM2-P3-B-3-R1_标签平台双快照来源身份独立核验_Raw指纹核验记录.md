# NCM2-P3-B-3-R1 标签 / 平台合并写回双快照来源身份独立核验 · Raw 指纹核验记录

- 开工基线：NCM2 Raw 留证提交 `6b7aaffe7d25f08f9951fe7ed82eb65355f827c1`（= `origin/main`）；B-3 功能提交 `9d07450539f9c9daf2182f40e99ec4d5ef317691`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`cd475ac5043920fce9b34b181209c945cc767bdb`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：下列 4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`cd475ac`），无未推送差异。

## 生产源码（提交 `cd475ac`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 53413 | 53413 | 53413 | `ef9d10816c63` | OK |

## 测试文件（提交 `cd475ac`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_b3_tag_platform_wiring.py` | 200 | 23952 | 23952 | 23952 | `57aab3f792f8` | OK |

## 台账文档（提交 `cd475ac`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-3-R1_标签平台双快照来源身份独立核验_交付说明.md` | 200 | 6722 | 6722 | 6722 | `1c0b1c5a5fcc` | OK |
| `docs/stage2d-impl_NCM2-P3-B-3-R1_标签平台双快照来源身份独立核验_测试记录.txt` | 200 | 4466 | 4466 | 4466 | `d40606e47494` | OK |

## 改动范围留痕

- `_apply_meta()` 来源身份复核段：删除原 `used_snap` 单选（标签快照存在即代表平台快照），改为 `_identity_matches` 闭包；标签快照、平台快照分别与当前实时来源身份（SHA256 / size）独立比对，任一不可信整本拒绝本次合并写回，不产生部分写入。
- 未删除平台指纹字段、未放宽 SHA256 / size 双比对、未改成只校验候选内容；标签 / 平台候选双绑定、旧值复核、`updated_at` 乐观并发、单次 `apply_edit`、`METADATA_WRITE` / `ProtectedOperationEntry` / `PolicyGate` / Writer / 审计前置 fail-closed / PathGuard / read_policy 全部保留。
- 未改 tag_taxonomy / source_platform 词表、正则、分组顺序；未改识别逻辑、导入流程、UI；未改 G4 / G5 查重版本比较（等 D11）、G6 自动分级打星、G8 byline、G9 落盘名 / 云端稳定名；未进入 C 阶段。
- 未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / MOBI / PDF / AZW 等格式保持 unsupported。
