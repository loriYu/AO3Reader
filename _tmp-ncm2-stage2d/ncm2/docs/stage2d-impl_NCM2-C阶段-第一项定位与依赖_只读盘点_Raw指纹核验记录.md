# NCM2 C 阶段第一项定位与依赖 · Raw 指纹核验记录（方案丙）

- 开工基线：NCM2 HEAD `446ea22187b61dddbb227096543255cd216769f4`（P3-B-3-R2 Raw 留证）；上一功能提交 `be61e483c48b931603e98b78052ce1ca76ff5279`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 本批台账提交：`39b81f791be76d9bbf4da2005e31b99b71f4328c`（main，已 push）；`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <HEAD>:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：2 个台账文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`。

## 台账文档（提交 `39b81f7`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-C阶段-第一项定位与依赖_只读盘点.md` | 200 | 10911 | 10911 | 10911 | `d79d87d78050` | OK |
| `docs/stage2d-impl_NCM2-C阶段-第一项定位与依赖_只读盘点_记录.txt` | 200 | 3910 | 3910 | 3910 | `3a47462591cc` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮为方案丙纯只读定位/盘点，未改业务源码、未改测试；无生产源码 / 测试文件纳入本批提交。
- 测试基线：定向 7 套件 93 passed（23.26s）；全量回归 2212 passed / 2 skipped / 0 failed（430.04s），2 skipped 为既有 Windows 专用用例。
- 未接云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；RAR/7z/EPUB/MOBI/PDF/AZW 继续 unsupported；未解除生产授权、审计或安全门禁。
- Windows 行为未实测，结论不冒充 Windows 验收。
