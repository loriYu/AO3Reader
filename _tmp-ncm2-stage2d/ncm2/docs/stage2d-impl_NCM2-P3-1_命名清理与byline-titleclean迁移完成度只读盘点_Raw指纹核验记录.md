# NCM2-P3-1 命名清理与 byline / titleclean 迁移完成度只读盘点 · Raw 指纹核验记录

- 基线：代码 `9c40690c91e8ed57f4c58f0acd947789e7ef1bd9`（与 `git ls-remote origin main` 一致）
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批台账文档提交：`6bd4e7eba6400e57bc7ea0accb6d1a41b7850953`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`；中文路径按 RFC 3986 百分号编码请求。
- 结论：**本批源码 / 测试零改动**，仅新增盘点报告与记录文档；两份文档 Raw 均 HTTP 200，字节数与 SHA256 一致。本记录自身 blob 不回填。

## 台账文档（提交 `6bd4e7e`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-1_命名清理与byline-titleclean迁移完成度只读盘点.md` | 200 | 17902 | 17902 | 17902 | `9c406eada92e` | OK |
| `docs/stage2d-impl_NCM2-P3-1_命名清理与byline-titleclean迁移完成度只读盘点_记录.txt` | 200 | 3564 | 3564 | 3564 | `04e37e48d490` | OK |

## 未改动源码 / 测试留痕

- 本批为只读盘点，未修改 `src/ncm2/`、`tests/` 任何文件；基线 HEAD 即上表代码 `9c40690`。
- 盘点引用的 N2 落点（未改动，供复核定位）：
  - `src/ncm2/library/ingest/recognition.py`（byline 纯函数）
  - `src/ncm2/library/ingest/identify.py`（身份引擎 / `author_from_body`）
  - `src/ncm2/library/ingest/naming_rules.py`（规范命名）
  - `src/ncm2/library/ingest/title_clean.py`（书名清理建议）
  - `src/ncm2/library/identify_service.py`（识别 / 简介受控链路）
  - `src/ncm2/ui/pages/identify_page.py`（识别 / 简介 / 完结扫描 UI）
