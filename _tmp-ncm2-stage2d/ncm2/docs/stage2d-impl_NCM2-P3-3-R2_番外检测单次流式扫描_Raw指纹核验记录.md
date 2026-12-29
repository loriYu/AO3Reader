# NCM2-P3-3-R2 番外检测单次流式扫描 · Raw 指纹核验记录

- 开工基线：P3-3-R1 功能提交 `882e31fe283931d1e5301a98b961db282748c489`；P3-3-R1 Raw 记录 `7f9b9277441e364270fa1d5972d6205dff656449`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`377f71fb845bb0026ddde8c76e779705ef465475`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：7 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `377f71f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 29312 | 29312 | 29312 | `6f6fdf5027e8` | OK |
| `src/ncm2/library/ingest/completion.py` | 200 | 9715 | 9715 | 9715 | `3368cd2ae543` | OK |
| `src/ncm2/library/preview_service.py` | 200 | 11387 | 11387 | 11387 | `a00ef44ffa5a` | OK |

## 测试文件（提交 `377f71f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_3_import_wiring.py` | 200 | 13012 | 13012 | 13012 | `396c9144e232` | OK |
| `tests/test_ncm2_p3_3_r2_single_scan.py` | 200 | 7371 | 7371 | 7371 | `670a4aa1142c` | OK |

## 台账文档（提交 `377f71f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-3-R2_番外检测单次流式扫描_交付说明.md` | 200 | 5872 | 5872 | 5872 | `3b949dc15dbd` | OK |
| `docs/stage2d-impl_NCM2-P3-3-R2_番外检测单次流式扫描_测试记录.txt` | 200 | 4649 | 4649 | 4649 | `9a43b1b89a90` | OK |

## 改动范围留痕

- 删除 `PreviewService._read_decoded` / `chapter_titles` / `body_tail` 三个整本读取入口；新增 `scan_extra` 单次打开、一次顺序扫描，章节标题与尾部 2000 字符同源返回。
- `IdentifyService._suggest_one` 对同一本书只调用一次 `scan_extra`；章节行匹配复用 `completion.match_chapter_line`。
- 未重写五组正则；未改 R1 标题候选保留与优先级；未改章节识别算法；未做物理改名 / 远端稳定名；未接云端；未接触 N1 正式库、正式资料目录或真实备份。
