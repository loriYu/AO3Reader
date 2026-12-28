# NCM2-P3-3 正文头部五组规则迁移与导入接线 · Raw 指纹核验记录

- 开工基线：NCM2 功能提交 `1bd14cac8ccfd6768b159dde6b00da4b929246f3`（P3-2-R1 修复）；盘点台账 `6bd4e7eba6400e57bc7ea0accb6d1a41b7850953`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批提交：`e938c2ffad773d223c935d612e4fb998aeffb3e9`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：8 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `e938c2f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/ingest/txt_meta.py` | 200 | 4314 | 4314 | 4314 | `f89522ab5d5c` | OK |
| `src/ncm2/library/ingest/metadata.py` | 200 | 5155 | 5155 | 5155 | `bb8aff32ece6` | OK |
| `src/ncm2/library/ingest/identify.py` | 200 | 34679 | 34679 | 34679 | `f6cad2be306b` | OK |
| `src/ncm2/library/identify_service.py` | 200 | 28501 | 28501 | 28501 | `36d373205503` | OK |

## 测试文件（提交 `e938c2f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_3_txt_meta.py` | 200 | 5674 | 5674 | 5674 | `9ecd46d7696a` | OK |
| `tests/test_ncm2_p3_3_import_wiring.py` | 200 | 8921 | 8921 | 8921 | `729db0616448` | OK |

## 台账文档（提交 `e938c2f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-3_正文头部五组规则迁移与导入接线_交付说明.md` | 200 | 8850 | 8850 | 8850 | `a7c6a6c67ebb` | OK |
| `docs/stage2d-impl_NCM2-P3-3_正文头部五组规则迁移与导入接线_测试记录.txt` | 200 | 5075 | 5075 | 5075 | `c8246b4c90b8` | OK |

## 改动范围留痕

- 生产源码：新增纯函数模块 `txt_meta.py`（五组规则 + 提取 / 核验 / 番外判定）；`metadata.py` 导入期接入正文头部规则兜底；`identify_service.py` 待整理链路接入预览样例与旧值保护；`identify.py` 的 `meta_author` 采纳前过既有 `_valid_author` 闸门。
- 未改动已通过的 B2-a / B2-b/1 / B2-b/2 / P2-R1 / P2-R2 / P3-2 / P3-2-R1 业务实现；未迁入五组规则之外的正文头部规则。
- 未做物理落盘改名 / 目录重命名 / 远端稳定名；未接云端，缤纷 S3 暂停；未接触 N1 正式库、正式资料目录或真实备份。
