# NCM2-P3 收口核对与下一批定位 · Raw 指纹核验记录

- 开工基线：NCM2 当前 HEAD `7ea59aae81f2ee87b8e11bdaf707f1cdd7da5997`（P3-B-2-R2 Raw 留证）；上一功能提交 `c1c69aa5024b67ca9472058f33147361a8e01a37`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 本批台账提交：`897f642d4f423094aa73d4680f87a61a0cca0332`（main，已 push）；`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <HEAD>:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：2 个台账文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`all OK: True`。

## 台账文档（提交 `897f642`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-收口核对与下一批定位_只读盘点.md` | 200 | 27070 | 27070 | 27070 | `ffcf8b144af2` | OK |
| `docs/stage2d-impl_NCM2-P3-收口核对与下一批定位_只读盘点_记录.txt` | 200 | 3574 | 3574 | 3574 | `7a6269c5d0fd` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮为纯只读盘点，未改业务源码、未改测试；无生产源码 / 测试文件纳入本批提交。
- 测试基线：定向 38 passed（11.95s）；全量回归 2172 passed / 2 skipped / 0 failed（435.15s），与 R2 留证基线一致。
- 未接云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；RAR/7z/EPUB 等继续 unsupported；未解除生产授权、审计或安全门禁。
- Windows 行为未实测，结论不冒充 Windows 验收。
