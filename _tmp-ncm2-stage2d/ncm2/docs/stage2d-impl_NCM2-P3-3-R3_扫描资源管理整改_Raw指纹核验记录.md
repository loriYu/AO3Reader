# NCM2-P3-3-R3 扫描资源管理整改 · Raw 指纹核验记录

- 开工基线：P3-3-R2 功能提交 `377f71fb845bb0026ddde8c76e779705ef465475`；P3-3-R2 Raw 记录 `9ef9b7749c090adcd4f19f88876b16215c9d4669`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`3d9f29f8aecb53bd77bcc68f631af1f0569f9327`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：7 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `3d9f29f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 28851 | 28851 | 28851 | `88bb59f7ee30` | OK |
| `src/ncm2/library/preview_service.py` | 200 | 12159 | 12159 | 12159 | `fec9ec15f4b7` | OK |

## 测试文件（提交 `3d9f29f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_3_import_wiring.py` | 200 | 13121 | 13121 | 13121 | `8da51586f538` | OK |
| `tests/test_ncm2_p3_3_r2_single_scan.py` | 200 | 7546 | 7546 | 7546 | `588496e44dda` | OK |
| `tests/test_ncm2_p3_3_r3_resource.py` | 200 | 8405 | 8405 | 8405 | `c8589c6c39df` | OK |

## 台账文档（提交 `3d9f29f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-3-R3_扫描资源管理整改_交付说明.md` | 200 | 5430 | 5430 | 5430 | `2e98bc5b09a5` | OK |
| `docs/stage2d-impl_NCM2-P3-3-R3_扫描资源管理整改_测试记录.txt` | 200 | 4575 | 4575 | 4575 | `ee439cb433ae` | OK |

## 改动范围留痕

- 章节标题 deque 末 20 有界；pending 单行缓存 256 字符上限；`scan_extra` 同一次扫描产出 head 样例 / 末 20 标题 / 尾部 2000 字；IdentifyService 移除对 `preview()` 的二次打开。
- 未重写五组正则；未改番外判定语义、章节识别正则、编码探测候选顺序；未扩大普通预览读取范围；未做物理改名 / 远端稳定名；未接云端；未接触 N1 正式库、正式资料目录或真实备份。
