# NCM2-P3-B-1 标签体系 + 来源平台纯函数迁入 · Raw 指纹核验记录

- 开工基线：NCM2 `b77420f19d8c5fa63d61351806c3bfcf1e3ed61b`（= `origin/main`）
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`b14d1a0ec4d842b1a2586acdda64bc7b9cdc872d`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：6 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。

## 生产源码（提交 `b14d1a0`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/ingest/tag_taxonomy.py` | 200 | 23163 | 23163 | 23163 | `43b608026581` | OK |
| `src/ncm2/library/ingest/source_platform.py` | 200 | 3205 | 3205 | 3205 | `c0963ab41c32` | OK |

## 测试文件（提交 `b14d1a0`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_b1_tag_platform.py` | 200 | 12169 | 12169 | 12169 | `e1720477da95` | OK |

## 台账文档（提交 `b14d1a0`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-1_标签体系与来源平台纯函数迁入_交付说明.md` | 200 | 9333 | 9333 | 9333 | `8c4c1850b80f` | OK |
| `docs/stage2d-impl_NCM2-P3-B-1_标签体系与来源平台纯函数迁入_测试记录.txt` | 200 | 4064 | 4064 | 4064 | `9e4c972aef1b` | OK |
| `docs/stage2d-impl_NCM2-P3-4_P3阶段剩余未迁功能_只读盘点.md`（§1.1 口径更正） | 200 | 27104 | 27104 | 27104 | `fce2d0b7de1b` | OK |

## 改动范围留痕

- G1 标签体系纯函数闭环与 G3 16 站三级识别纯函数迁入；未改五组 N1 正则及快照、未改番外判定语义、章节识别正则与编码探测候选顺序。
- 纯函数层不写库、不覆盖已有标签 / 平台、无批量回填 / 清洗 / 重抽任务；未新增或改动 UI；未接云端；未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停。
