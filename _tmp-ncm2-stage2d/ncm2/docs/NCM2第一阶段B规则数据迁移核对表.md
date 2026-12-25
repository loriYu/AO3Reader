# NCM2 第一阶段 B 规则数据迁移核对表

> 任务编号：NCM2-P1-B-IMPLEMENT
> NCM1 固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`modules/rules.py`、`modules/adlexicon.py`）
> NCM2 基线：`f5bc14e2ff55a579c5a625cc880438d984df67fe`
> 核对口径：规则数量、ID、名称、目标、表达式、替换值、优先级、启用语义逐项比对；词典条目逐条比对；不以"完全一致"概括，给出可复核字段。

## 1. 规则数量核对

| 项 | NCM1 | NCM2 本批 | 结论 |
| --- | --- | --- | --- |
| 内建规则条数 | 7 | 7 | 一致 |
| 规则集版本 | `RuleStore` 内建默认（持久化到 rules.json） | `rules-p1-b-1`（代码内建只读常量） | 版本留痕口径沿用，清单摘要可重复计算 |
| 清单摘要 | `rules.json` 持久化 | `rule_digest()`（规则名清单 SHA-256） | 一致口径 |

## 2. 规则逐条字段核对

> 字段：id / name / target / pattern / replacement / enabled / priority。来源：NCM1 `modules/rules.py` `DEFAULT_RULES`；NCM2 `src/ncm2/rules/constants.py` `DEFAULT_RULES`。

| # | ID | 名称 | 目标 | 优先级 | 启用 | 替换值 | 表达式（NCM1 = NCM2） |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | r_site_suffix | 去掉网址后缀 | filename | 10 | True | "" | `(?:www\.)?[A-Za-z0-9\-]+\.(?:com|net|org|cn|cc|xyz|top|info|me|la)` |
| 2 | r_site_bracket | 去掉【某某小说网】类站点标签 | filename | 20 | True | "" | `【[^】]{0,12}(?:网|书屋|书城|论坛|社区|首发|下载)】` |
| 3 | r_pipe_category_prefix | 去掉丨分类丨 / \|分类\| 前缀 | filename | 15 | True | "" | `^\s*[丨|｜]\s*[^丨|｜]{1,40}?\s*[丨|｜]\s*` |
| 4 | r_favorites_prefix | 去掉「1.1万收藏」/「1.1万收藏 +」前缀 | filename | 12 | True | "" | `^\s*\d+(?:\.\d+)?\s*(?:万|千|百)?\s*收藏\s*(?:\+|＋)?\s*[-—–·:：、]?\s*` |
| 5 | r_genre_bracket_head | 去掉书名开头的题材标签（【快穿】/〔快穿〕等） | filename | 11 | True | "" | 题材词集：快穿/穿书/娱乐圈/向哨/哨向/无限流/重生/穿越/系统/末世/星际/ABO/全息/机甲/修仙/仙侠/玄幻/武侠/校园/电竞/直播/种田文?/豪门/宫廷/宫斗/悬疑/刑侦/甜宠/爽文/虐文/万人迷/无CP/双性/生子/女尊/兽人/异能/位面/网游/竞技/职场/短篇/团宠 |
| 6 | r_genre_bracket_tail | 去掉书名结尾的题材标签（【快穿】/〔快穿〕等） | filename | 11 | True | "" | 同上题材词集，尾括号定位 |
| 7 | r_chapter_space | 章节号规范（全角数字→半角） | chapter | 30 | True | `\1\2\3` | `^(第)\s*([０-９]{1,6})\s*([章节回])` |

### 2.1 字段一致性结论

- 7 条规则的 `id / name / target / pattern / replacement / enabled / priority` 与 NCM1 固定版本逐字段相等（见 `tests/test_ncm2_p1b_rules_data.py` A3 用例）。
- 执行顺序由 `engine.enabled_rules` 按 `(priority, id)` 稳定排序，与 NCM1 `enabled_rules` 一致。
- 规则目标语义：`filename` 规则只作用文件名，`chapter` 规则只作用章节标题；`target="all"/None` 目标在筛选时纳入。
- 备注：`r_chapter_space` 的名称沿用 NCM1 原文（"章节号规范（全角数字→半角）"）；其 replacement `\1\2\3` 实际仅规整章号两侧空格，**不做全角→半角数字转写**，全角数字原样保留。该名称与行为的出入为 NCM1 既有遗留，本批不改写名称、不擅自补转写。

## 3. 三类词典逐项核对

> 来源：NCM1 `modules/rules.py` `DEFAULT_LEXICON`；NCM2 `src/ncm2/rules/constants.py` `DEFAULT_LEXICON`。

### 3.1 version（版本标记词，17 条）

| # | NCM1 | NCM2 |
| --- | --- | --- |
| 1 | 精校版 | 精校版 |
| 2 | 精校 | 精校 |
| 3 | 修订版 | 修订版 |
| 4 | 校对版 | 校对版 |
| 5 | 典藏版 | 典藏版 |
| 6 | 珍藏版 | 珍藏版 |
| 7 | 完整版 | 完整版 |
| 8 | 全集 | 全集 |
| 9 | 合集 | 合集 |
| 10 | 未删减 | 未删减 |
| 11 | 完整精校 | 完整精校 |
| 12 | 精排 | 精排 |
| 13 | 精排版 | 精排版 |
| 14 | 番外全 | 番外全 |
| 15 | V2 | V2 |
| 16 | V3 | V3 |
| 17 | V4 | V4 |

### 3.2 status（状态词，9 条）

| # | NCM1 | NCM2 |
| --- | --- | --- |
| 1 | 完结 | 完结 |
| 2 | 已完结 | 已完结 |
| 3 | 全本 | 全本 |
| 4 | 完本 | 完本 |
| 5 | 连载中 | 连载中 |
| 6 | 连载 | 连载 |
| 7 | 未完结 | 未完结 |
| 8 | 太监 | 太监 |
| 9 | TJ | TJ |

### 3.3 quality（质量词，6 条）

| # | NCM1 | NCM2 |
| --- | --- | --- |
| 1 | 无广告 | 无广告 |
| 2 | 去水印 | 去水印 |
| 3 | 无弹窗 | 无弹窗 |
| 4 | 纯净版 | 纯净版 |
| 5 | 无水印 | 无水印 |
| 6 | 无乱码 | 无乱码 |

### 3.4 词典归类口径

- `engine.classify(token, lexicon)`：子串包含、忽略大小写；命中任一词典值返回该类别（version/status/quality），未命中返回 `None`。
- 归类遍历顺序为词典声明顺序（version → status → quality），与 NCM1 `classify` 一致；同词命中多类时返回先遍历到的类别。

## 4. 广告词表核对

### 4.1 来源与口径

- NCM1 `RuleStore.ad_keywords` 初始为空列表；广告词由用户手工补充或 `ad_gen` 规则生成确认后持久化到 rules.json；`adlexicon.py` 负责额外关键词/正则注入与命中判定。
- 本批 NCM2 `DEFAULT_AD_KEYWORDS = ()`（内建默认空）；`adlexicon.py` 提供进程内存态 `set_extra_ad_keywords / set_extra_ad_patterns` 注入接口，默认不注入任何额外词。

### 4.2 一致性

| 项 | NCM1 | NCM2 本批 | 结论 |
| --- | --- | --- | --- |
| 内建默认广告词 | 空 `[]` | 空 `()` | 一致 |
| 额外词命中方式 | 子串包含、忽略大小写 | 子串包含、忽略大小写 | 一致 |
| 额外正则编译 | 编译失败丢弃，忽略大小写 | 编译失败丢弃，忽略大小写 | 一致 |
| 持久化 | rules.json 落盘 | 不持久化（L2 范围） | 范围裁剪，见 §6 |

## 5. 规则族与置信度核对

### 5.1 正文规则族（`match_body_rule` 判定顺序，对齐 NCM1 `adclean.py`）

| 规则族 | 判定顺序 | 置信度（NCM1） | 本批映射 |
| --- | --- | --- | --- |
| nav | 导航菜单残留 | low | low |
| signoff | 署名/制作组短行 | high | high |
| homophone | 谐音/拆字群号 | high | high |
| strong | 强信号引流/版权/网址 | high | high |
| market | 作者营销/预收/求票/入V上架 | low | low |
| extra | 额外手工词 | low | low |

### 5.2 本批补充的诊断族置信度（NCM1 原六族之外，诊断展示层扩展）

| 诊断族 | 来源 | 置信度 | 说明 |
| --- | --- | --- | --- |
| head_label | 书头来源/下载/出处标签 | high | 书头标签行 |
| head_ad | 书头广告整行 | high | 书头广告行 |
| author_note | 作者碎碎念/作话 | low | 作话保留口径 |
| site_meta | 站点元信息统计 | low | 简介/文头统计 |
| sentence | 宽表广告句 | high | 简介/书头尾宽表 |

> 说明：NCM1 `_RULE_CONFIDENCE` 原始仅 strong/homophone/signoff/nav/market/extra 六族；本批为诊断展示需要补充 head_label/head_ad/author_note/site_meta/sentence 映射，不改变 NCM1 既有六族的 high/low 口径。

## 6. 不一致项与处理结论

| # | 差异项 | NCM1 行为 | 本批处理 | 结论 |
| --- | --- | --- | --- | --- |
| 1 | 简介前缀站点元信息剥离 | `clean_summary` 先 `strip_meta_prefix` 剥 `_PREFIX_PATTERNS` 开头站点串 | 未迁入 17 条前缀正则 | 范围裁剪，归后续简介专题 |
| 2 | 书头纯符号行判定 | `is_ad_line` 叠加 `_symbol_ratio > 0.5` 纯符号行 | 诊断不叠加该判定 | 范围裁剪（completion_scan 书尾垃圾未迁） |
| 3 | 书尾垃圾行判定 | 叠加 `is_junk_line`（completion_scan） | 未迁入 | 范围裁剪，归 L2/完结专题 |
| 4 | 简介 changed 短路口径 | `if not dropped and not trimmed and prefix_stripped == original: return original, False` | 本批按 `cleaned_suggestion != stripped` 计算 | 诊断口径差异，已登记 |
| 5 | adlexicon 变量名 | `_EXTRA` / `_EXTRA_PATTERNS` | 改名 `_EXTRA_AD_KEYWORDS` / `_EXTRA_AD_PATTERNS` | 语义对齐，仅命名调整 |
| 6 | 规则持久化 | `RuleStore` load/save/export/import/upsert/delete，rules.json 落盘 | 未实现 | L2 范围，本批不做持久化编辑 |
| 7 | 自定义章节标题正则 | `chapter_title_patterns` 取 target=chapter_title 启用规则 | 未迁入 | 依赖持久化规则，归 L2 |

## 7. 留痕数据（本轮实际计算）

- 规则集版本：`rules-p1-b-1`
- 规则 ID 清单：`r_site_suffix, r_site_bracket, r_pipe_category_prefix, r_favorites_prefix, r_genre_bracket_head, r_genre_bracket_tail, r_chapter_space`
- 清单摘要（rule_digest）：`7146dbc2ac85b6e16b17857cd3626f1bed4462afffc1392938eb7fee8ec56675`
- 词典计数：version=17，status=9，quality=6
- 内建默认广告词：空 `()`
