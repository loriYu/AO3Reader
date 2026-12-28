# NCM2-P3-2-R1 正文作者兜底保护已有作者 · Raw 指纹核验记录

- 开工基线：功能提交 `a038a70329a8921e1c1343ee58230796e5a1ab91`；Raw 记录 `87bdd8ca6966678a0a229399ad2690f542f0a2ed`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批提交：`1bd14cac8ccfd6768b159dde6b00da4b929246f3`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `1bd14ca`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 27145 | 27145 | 27145 | `8def22ff5166` | OK |

## 测试文件（提交 `1bd14ca`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_2_author_body_fallback.py` | 200 | 10112 | 10112 | 10112 | `754030da9eef` | OK |

## 台账文档（提交 `1bd14ca`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-2-R1_正文作者兜底保护已有作者_交付说明.md` | 200 | 3230 | 3230 | 3230 | `542983cce3dd` | OK |
| `docs/stage2d-impl_NCM2-P3-2-R1_正文作者兜底保护已有作者_测试记录.txt` | 200 | 2728 | 2728 | 2728 | `259d804e360d` | OK |

## 改动范围留痕

- 生产源码仅 `identify_service.py`：正文兜底分支条件增加 `not old_author`；未改 `author_from_body` 纯函数、命名引擎、titleclean、快照对照规则。
- 未迁入 `parsers/txt.py` 五组正文头部规则（缺口 B / P3-3）；未做物理落盘改名 / 远端稳定名；未接云端。
