# NCM2-P3-2 正文首段作者兜底接线 + 快照对照 · Raw 指纹核验记录

- 开工基线：代码 `9c40690c91e8ed57f4c58f0acd947789e7ef1bd9`；盘点台账 `6bd4e7eba6400e57bc7ea0accb6d1a41b7850953`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批提交：`a038a70329a8921e1c1343ee58230796e5a1ab91`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：5 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `a038a70`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 27101 | 27101 | 27101 | `552695c1967f` | OK |

## 测试文件（提交 `a038a70`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_2_author_body_fallback.py` | 200 | 8359 | 8359 | 8359 | `2af171012cf1` | OK |
| `tests/test_ncm2_p3_2_snapshot_parity.py` | 200 | 6884 | 6884 | 6884 | `c4cee1e55de2` | OK |

## 台账文档（提交 `a038a70`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-2_正文首段作者兜底与快照对照_交付说明.md` | 200 | 4988 | 4988 | 4988 | `872726bca708` | OK |
| `docs/stage2d-impl_NCM2-P3-2_正文首段作者兜底与快照对照_测试记录.txt` | 200 | 3378 | 3378 | 3378 | `7e1b09727182` | OK |

## 改动范围留痕

- 生产源码仅 `identify_service.py`：导入 `author_from_body`，`_suggest_one` 增加正文首段作者兜底分支；未改简介判定、完结扫描、规则引擎及既有 B2-a / B2-b/1 / B2-b/2 / P2-R1 / P2-R2 已通过实现。
- 未迁入 `parsers/txt.py` 五组正文头部规则（缺口 B）；未做物理落盘改名 / 远端稳定名；未接云端。
