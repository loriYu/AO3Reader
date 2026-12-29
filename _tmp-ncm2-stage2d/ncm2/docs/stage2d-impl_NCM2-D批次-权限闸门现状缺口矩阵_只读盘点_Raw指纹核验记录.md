# NCM2 批次 D 权限闸门现状缺口矩阵 · Raw 指纹核验记录（只读盘点）

- 开工基线：NCM2 HEAD `3ba20c35241dcd7fde3ab7197b8f7b2de4f245e7`（C 阶段方案丙定位 Raw 留证）。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 本批台账提交：`6c1523c356fdd7ea6e7cafb73857f243e2d72c13`（main，已 push）；`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <HEAD>:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：2 个台账文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`。

## 台账文档（提交 `6c1523c`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D批次-权限闸门现状缺口矩阵_只读盘点.md` | 200 | 18079 | 18079 | 18079 | `a8035c1372a2` | OK |
| `docs/stage2d-impl_NCM2-D批次-权限闸门现状缺口矩阵_只读盘点_记录.txt` | 200 | 5168 | 5168 | 5168 | `28d42625868b` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮为方案只读盘点，未改业务源码、未改测试；无生产源码 / 测试文件纳入本批提交。
- 测试基线：定向 11 套件 282 passed（40.90s）；全量回归 2212 passed / 2 skipped / 0 failed（434.72s），2 skipped 为既有 Windows 专用用例。
- 未接云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；RAR/7z/EPUB/MOBI/PDF/AZW 继续 unsupported；未解除生产授权、审计或安全门禁；未授予 E1–E4 开发或执行许可。
- Windows 行为未实测，结论不冒充 Windows 验收。
