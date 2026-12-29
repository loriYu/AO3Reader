# NCM2-P3-B-3-R2 快照来源大小缺失 / 无效值核验 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `1f4db25552a5f8628e4b17cd176db3bb2b600565`（= `origin/main`，R1 Raw 留证提交）；R1 功能提交 `cd475ac5043920fce9b34b181209c945cc767bdb`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`be61e483c48b931603e98b78052ce1ca76ff5279`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：下列 4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`be61e48`），无未推送差异。

## 生产源码（提交 `be61e48`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 54038 | 54038 | 54038 | `6f8814fb0b99` | OK |

## 测试文件（提交 `be61e48`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_b3_tag_platform_wiring.py` | 200 | 28189 | 28189 | 28189 | `f43fe9c0947c` | OK |

## 台账文档（提交 `be61e48`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-3-R2_快照来源大小缺失无效核验_交付说明.md` | 200 | 5817 | 5817 | 5817 | `1e77f7f77c66` | OK |
| `docs/stage2d-impl_NCM2-P3-B-3-R2_快照来源大小缺失无效核验_测试记录.txt` | 200 | 4195 | 4195 | 4195 | `8c3f32012c76` | OK |

## 改动范围留痕

- 标签 / 平台快照归一化：缺失 `source_size` 保留为 `None`，不再默认伪装成有效 `0`；身份闭包 `_identity_matches` 先判 size 有效性（缺失 / None / 非整数 / 布尔 / 负数拒绝，明确整数 0 允许），再与实时 SHA256 / size 精确比对。
- R1 双快照独立核验、候选双绑定、旧值复核、`updated_at` 乐观并发、单次 `apply_edit`、`METADATA_WRITE` / `ProtectedOperationEntry` / `PolicyGate` / Writer / 审计前置 fail-closed / PathGuard / read_policy 全部保留；未删除指纹字段、未放宽比对、未改成只校验候选内容。
- 简介（summary）链路归一化不在本批范围；未改 tag_taxonomy / source_platform 词表、正则、分组顺序；未改识别逻辑、导入流程、UI；未改 G4 / G5 / G6 / G8 / G9；未进入 C 阶段。
- 未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / MOBI / PDF / AZW 等格式保持 unsupported。
