# NCM2.0 F-4a R7 验收矩阵与剩余项盘点 · Raw 指纹核验记录

- 本轮性质：只读盘点，`src/ncm2/**`、`tests/**` 零改动；仅新增矩阵文档。
- 本批文档提交：`cdb50108f803cff00019892e7892485abcf618b6`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按文档提交 `cdb5010` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：1 个纳入核验文件 Raw 为 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `cdb5010`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-F-4a-R7_验收矩阵与剩余项盘点.md` | 200 | 13977 | `178d04f945354ea13dc7f1c243b18ff0a87d607f291b5637bd315ede2b0af77f` | `c156534dae88e7a742ba85c57c0178cef8f9c267` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 矩阵：`https://raw.githubusercontent.com/loriYu/AO3Reader/cdb50108f803cff00019892e7892485abcf618b6/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4a-R7_%E9%AA%8C%E6%94%B6%E7%9F%A9%E9%98%B5%E4%B8%8E%E5%89%A9%E4%BD%99%E9%A1%B9%E7%9B%98%E7%82%B9.md`

## 环境与边界

- Linux 隔离：R6 基线读数见矩阵 §5（定向 145 / 相关回归 201 passed·2 skipped / 全量 2530 passed·17 skipped·0 failed）。
- Windows junction/reparse point、真实后端、真实磁盘损坏、4b 验收报告、4c 程序版本标记/回滚继续按矩阵 §3 / §4 挂账，不在本轮解除。
- 本记录为只读留痕，不替代 ChatGPT 独立复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
