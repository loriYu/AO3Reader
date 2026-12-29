# NCM2-P3-3-R4 超长行跨块丢弃状态修复 · Raw 指纹核验记录

- 开工基线：P3-3-R3 功能提交 `3d9f29f8aecb53bd77bcc68f631af1f0569f9327`；P3-3-R3 Raw 记录 `d5d106ecea2543802f9b7ba56fd8af7987808bf6`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`3f80f29`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填。

## 生产源码（提交 `3f80f29`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/preview_service.py` | 200 | 14043 | 14043 | 14043 | `18d36aea164f` | OK |

## 测试文件（提交 `3f80f29`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_3_r4_discard_state.py` | 200 | 6876 | 6876 | 6876 | `594b45611f06` | OK |

## 台账文档（提交 `3f80f29`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-3-R4_超长行跨块丢弃状态修复_交付说明.md` | 200 | 5030 | 5030 | 5030 | `6041b20c10ad` | OK |
| `docs/stage2d-impl_NCM2-P3-3-R4_超长行跨块丢弃状态修复_测试记录.txt` | 200 | 4555 | 4555 | 4555 | `22c996b6e319` | OK |

## 改动范围留痕

- 扫描器新增 `discard` 丢弃状态：超长行进入丢弃状态后跨块持续忽略同一行后缀，直到下一换行；pending 按剩余容量分段追加，严格上限 256 字符（测试钩子 `last_pending_max` 记录峰值）。
- 未重写五组正则；未改番外判定语义（末 20 章 ∨ 尾部 2000 字）、章节识别正则、编码探测候选顺序；未扩大普通预览读取范围；未做物理改名 / 远端稳定名；未接云端；未接触 N1 正式库、正式资料目录或真实备份。
