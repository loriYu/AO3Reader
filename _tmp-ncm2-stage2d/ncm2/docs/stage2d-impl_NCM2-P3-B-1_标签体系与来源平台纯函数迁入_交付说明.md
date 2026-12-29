# NCM2-P3-B-1 · 标签规则体系（G1）+ 来源平台三级识别（G3）纯函数迁入 · 交付说明

> 开工基线：NCM2 主线 HEAD `b77420f19d8c5fa63d61351806c3bfcf1e3ed61b`（= `origin/main`，开工前 `git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3-4 只读盘点建议的第一批 G1 + G3，纯函数完整闭环交付，不拆分；本批不接服务、不接 UI、不写库。

## 一、结论（证据优先）

### 1. G1 标签规则体系完整迁入

- `TAXONOMY` 全量 156 条（9 个分组：性向 / 世界观背景 / 题材 / 文风氛围 / 亲密戏份 / 感情关系 / 体位视角 / 同人二次元 / 结局向），别名 `ALIAS` 328 条，`TAG_GROUP`、`GROUP_ORDER` 与 N1 逐项一致。
- `PATTERNS` 14 条正则（pattern / flags / 捕获组标签逐项对照一致），`BL_TAGS` 6 条；`NOISE_RE` / `BODY_RE` / `BRACKET_RE` / `SPLIT` / `_DOMAIN_RE` / `_NOISE_TOKEN_RE` / `_HAN_RE` / `_ENDING_MEME_RE` / `_ENDING_NEG_RE` / `_NEG_TAG_RE` / `ENDING_AMBIG_RE` / `SUM_RE` / `NOISE_LINE` 等正则常量与 `_CLASS_LINE_MIN=3` 全部对齐。
- 纯函数闭环：`extract_tags` / `summary_of` / `ending_ambiguous` / `normalize_manual` / `as_json` / `parse_json` 及全部私有辅助（`_class_line_segments` / `_norm` / `_drop_ad_lines` / `_tokens` / `_map_token` / `_clean_lines` / `_strip_inline_ad`）迁入。
- 特例保留：`he / be / oe` 从 `ALIAS` 弹出，只走词边界正则，`the / she / her / heart / hell / beer / sheet / roe / foe` 等普通英文单词不误判为结局向；结局向梗词（be 美学 / be 线 / be 系统）与否定说法（非 be / 不是 be）不命中；非西幻 / 不是性转 / 避雷女穿男等否定排除不命中标签。
- 广告 / 站点噪音规则复用既有 `rules.ad_diagnosis` 与 `library.ingest.completion_signals` 的纯函数，不在本模块复制第二套广告规则；`is_ad_line` / `is_body_ad_line` / `strip_ad_spans` / `clean_head` 作为 G1 依赖在新模块内按 N1 adclean 口径补齐为纯函数。

### 2. G3 来源平台三级识别完整迁入

- 16 个标准平台：废文 / 海棠 / Popo / 长佩 / 晋江 / 起点 / 番茄 / AO3 / Lofter / 刺猬猫 / 寒武纪年 / 书耽 / 白熊阅读 / 书旗 / 17K / 飞卢，别名表与 N1 逐项一致。
- 三级顺序：① 文件名方括号段 → 整文件名；② 压缩包名 / 上级目录名；③ 正文 tail → head 水印；命中即返回，不跨平台合并。
- 认不出返回空串（台账记「未知」）；不靠题材、作者名、文风硬猜。
- 既有 `normalize.normalize_platform`（9 站子集、`PlatformNorm` 签名与调用方）保持原样未改；本模块为独立、可测试的完整识别纯函数。

### 3. 与 N2 既有结构解析整合

- N2 `library.tags` 的 JSON 结构解析 / 容错 / 去重 / 序列化（`parse_tags` / `normalize_tags_text` / `serialize_tags` / `tags_to_text` / `tags_equal` / `merge_groups`）保持原样；本批 `parse_json` / `as_json` 提供 N1 兼容语义（空列表返回空串；dict / 字符串列表容错；缺 `g` 用 `TAG_GROUP` 补），未破坏既有调用方。
- 规则逻辑单点存放于 `library/ingest/tag_taxonomy.py` 与 `library/ingest/source_platform.py`，未散落复制到服务或 UI。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/ingest/tag_taxonomy.py` | 新增 G1 标签体系纯函数闭环：词表 / 别名 / 分组顺序 / 正则族 / 抽取与规整纯函数 / N1 兼容 JSON 序列化 |
| `src/ncm2/library/ingest/source_platform.py` | 新增 G3 16 站三级识别纯函数 `detect_source` 与别名表 |
| `tests/test_ncm2_p3_b1_tag_platform.py` | 新增 19 例：常量快照逐项对照、函数输出对照、HE/BE/OE 反例、边界语料、平台别名 / 优先级 / 未知不猜、副作用静态核验、既有 API 回归 |
| `docs/stage2d-impl_NCM2-P3-4_..._只读盘点.md` | §1.1 测试口径文字更正（见第六节），原始测试数字与结果未改动 |

## 三、N1 → N2 功能映射

### G1 `modules/tagging.py` → `library/ingest/tag_taxonomy.py`

| N1 符号 | N2 落点 | 状态 |
| --- | --- | --- |
| `TAXONOMY` | `tag_taxonomy.TAXONOMY` | 全量一致（156 条 / 9 组） |
| `ALIAS` / `TAG_GROUP` / `GROUP_ORDER` | 同名常量 | 一致（328 别名） |
| `PATTERNS` / `BL_TAGS` | 同名常量 | 14 条 / 6 条，pattern+flags 一致 |
| 全部 `NOISE_RE` … `NOISE_LINE` 正则常量 | 同名私有 / 公开常量 | pattern+flags 一致 |
| `extract_tags(head, original, summary)` | 同名函数 | 输出对照一致 |
| `summary_of(head, limit=300)` | 同名函数 | 输出对照一致；截取上限 300 不变 |
| `ending_ambiguous(head, summary)` | 同名函数 | 输出对照一致 |
| `normalize_manual(text)` | 同名函数 | 认识归体系、不认识放「其他」、20 字上限一致 |
| `as_json` / `parse_json` | 同名函数 | N1 兼容语义一致 |
| `is_ad_line` / `is_body_ad_line` / `strip_ad_spans` / `clean_head`（adclean 依赖） | 新模块内纯函数，复用 `ad_diagnosis` 常量 | 行为按 N1 adclean 口径补齐 |

### G3 `modules/source_platform.py` → `library/ingest/source_platform.py`

| N1 符号 | N2 落点 | 状态 |
| --- | --- | --- |
| `PLATFORM_ALIASES`（16 站） | 同名常量 | 一致 |
| `_BRACKET_RE` / `_match_text` | 同名私有 | 一致 |
| `detect_source(filename, archive_name, head, tail)` | 同名函数 | 三级顺序与输出对照一致 |

### 未迁入（本批边界外，留待后续批次接线 / 实现）

| N1 调用链 | 现状 |
| --- | --- |
| 入库 `extract_tags(head, original)` + `summary_of(head)`（N1 `library.py:2993-2994`） | 纯函数已就位；导入期 / 待整理链路接线属后续批次，本批未接 |
| 清洗 / 重抽对照 `extract_tags` / `summary_of`（N1 `library.py:2565-2570`） | 同上，未接 |
| 人工标签 `normalize_manual` 写回（N1 `library.py:2966`） | 纯函数已就位；受控写回门禁后接 |
| 文件名括号段抽标签（N1 `library.py:1830`） | 纯函数已就位；导入链路后续批次接 |
| `source_platform.detect_source` 接入元数据提取 | 纯函数已就位；既有 `normalize_platform` 归一保留，后续批次再评估合并 |

## 四、资源口径台账

| 项 | 口径 |
| --- | --- |
| 单本资料整体文件打开次数 | 本批为纯函数层，不打开正文文件、不读库、不触网络；服务接线未接入本批 |
| 标签最大保留数量 | 本批不涉及章节标题有界保留；标签输出按 N1 去重保序，无额外上限 |
| 简介截取上限 | 300 字符（`summary_of(limit=300)`，N1 原值未改） |
| 人工标签单条上限 | 20 字符（N1 原值未改） |
| 正文尾部样例 | 本批不涉及；尾部 2000 字符番外线索沿用 P3-3 既有口径 |
| 编码兼容 | 纯函数处理的是已解码字符串；不引入新的编码探测；编码候选顺序沿用既有 `decode_bytes` |

## 五、安全边界与 fail-closed 门禁

- 只迁纯函数与纯数据常量；未写数据库、未改资料元数据、未自动覆盖已有标签或来源平台、未新增批量回填 / 清洗 / 重抽任务。
- 未新增或改动 UI；未接入云端 / 网络 / 正式资料目录；未绕过 PathGuard / read_policy / Writer / 审计 / PolicyGate / 来源指纹复核等既有门禁。
- 新模块静态核验：仅 `json` / `re` 及既有 rules / ingest 纯函数依赖；无 `os` / `socket` / `http` / `urllib` / `sqlalchemy` / `orm` / `subprocess` 导入，无 `open()` 写文件调用。
- 未接触 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停。

## 六、P3-4 留证文字更正

P3-4《交付说明.md》§1.1 早期草稿写「未跑业务回归 / 本盘点不产生新的测试结论」，与随附《记录.txt》实际执行的只读回归（定向 76 passed / 10.10s，全量 2118 passed / 2 skipped / 0 failed / 380.86s）不一致。本批已将 §1.1 统一更正为「只读回归，未修改源码 / 测试」，原始测试数字与结果不改动、不虚报。《记录.txt》口径本就为只读回归，无需改动。

## 七、测试要点（隔离夹具，纯函数层）

- 常量：TAXONOMY / ALIAS / TAG_GROUP / GROUP_ORDER / BL_TAGS / PATTERNS / 全部正则逐项与 N1 固定快照比对。
- 函数：`extract_tags` / `summary_of` / `ending_ambiguous` / `normalize_manual` / `as_json` / `parse_json` 在 14 组边界语料上与 N1 输出逐字一致（空值 / 噪声 / 广告 / 否定 / 歧义 / 括号标签 / 简介超长 / 英文反例）。
- G3：16 站全部别名命中；文件名 > 包名目录 > 正文 tail > head 优先级冲突；未知题材 / 作者 / 文风不猜。
- 既有回归：`tags.py` 结构解析 API 与 `normalize_platform` 既有行为断言不变。

## 八、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。纯函数层无平台相关 API，Windows 行为差异留待后续 Windows 实机回归覆盖。
