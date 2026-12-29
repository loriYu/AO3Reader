# NCM2-P3-B-2-R1 标签覆盖白名单缺口定点修复 · Raw 指纹核验记录

- 开工基线：NCM2 功能提交 `fde1015077cd4d341c06912ca36b7241974d86ef`；Raw 留证基线 `76fd695b57a89de4d0dd27ce718b792279961204`（= `origin/main`）
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`cd9c576bf5a1711f148bf83a938f0fd68a3d8773`（main，已 push）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：6 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`cd9c576`），无未推送差异。

## 生产源码（提交 `cd9c576`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/reextract_service.py` | 200 | 19628 | 19628 | 19628 | `2c682a82a6e1` | OK |
| `src/ncm2/library/tags.py` | 200 | 4708 | 4708 | 4708 | `a08a7be2c345` | OK |

## 测试文件（提交 `cd9c576`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p3_b2_reextract_completion.py` | 200 | 26371 | 26371 | 26371 | `86c19a13d868` | OK |
| `tests/test_tags_group_preservation.py` | 200 | 3953 | 3953 | 3953 | `2b2f479fb76c` | OK |

## 台账文档（提交 `cd9c576`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P3-B-2-R1_标签覆盖白名单缺口修复_交付说明.md` | 200 | 7941 | 7941 | 7941 | `445d37a2a1ee` | OK |
| `docs/stage2d-impl_NCM2-P3-B-2-R1_标签覆盖白名单缺口修复_测试记录.txt` | 200 | 5154 | 5154 | 5154 | `f2c0f3104fa9` | OK |

## 改动范围留痕

- 白名单条件：`scope()` 按简介 / 标签独立判断，`protected` 标签候选纳入白名单待显式覆盖；进入白名单不等于自动覆盖，`override_tags=False` 仍严格保护已有非空标签。
- `merge_groups` 结构化解析标签 JSON，修复序列化标签被逐字符切分的碎片标签缺陷；自由文本编辑口径不变。
- 未改 B1 迁入的 tag_taxonomy / source_platform 词表、正则、分组顺序；未改五组 N1 正则及快照、章节识别正则、N1 末 20 章判定语义、番外判定语义、编码探测候选顺序。
- 不写库回填、不覆盖已有标签 / 平台、无新增批量回填 / 清洗 / 重抽任务；未新增或改动 UI；未接云端；未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停。
