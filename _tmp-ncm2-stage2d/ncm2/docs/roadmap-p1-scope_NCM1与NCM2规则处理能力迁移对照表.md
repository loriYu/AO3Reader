# NCM 1.0 与 NCM 2.0 规则处理能力迁移对照表

> 任务编号：NCM2-ROADMAP-P1-SCOPE（实施前范围核实，不是编码授权）
> NCM1 固定版本：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`；NCM2 基线：`58942f85e4ac0b1db1dc8b52f4fe7525f1e8b6cd`。
> 状态口径（本轮专用五档）：**已完整迁入** / **部分迁入** / **仅有展示或数据** / **尚未迁入** / **不适用**（必须给源码依据）。
> 定级纪律：页面/数据/接口存在不等于业务能力已迁入；规划文档、UI 占位、接口占位、未验证功能不得标完成。

## 1. 对照表

| # | 功能 | NCM1 实际行为（源码依据） | NCM2 当前实现（源码依据） | 差异 | 状态 | 证据定位 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 内置正则规则集 | `DEFAULT_RULES` 7 条，字段 `id/name/target/pattern/replacement/enabled/priority`，按 `(priority,id)` 排序 | 仅有 `RULE_SET_RULES` 4 条规则名（`body_line_normalize`/`trailing_whitespace`/`blank_line_compress`/`summary_collapse`），用于摘要留痕；无 pattern/replacement/target/priority | NCM2 是留痕用名称清单，不含可执行规则表达式与目标/优先级 | 仅有展示或数据 | NCM1 `modules/rules.py:21`；NCM2 `library/clean_service.py:58/61/80` |
| 2 | 默认分类词典 | `DEFAULT_LEXICON` 三类：`version`/`status`/`quality` 词表 | 无任何词典常量 | 整套词典未迁入 | 尚未迁入 | NCM1 `modules/rules.py:12`；NCM2 `src/ncm2/` 全局检索无 `lexicon`/`DEFAULT_LEXICON` |
| 3 | 广告词表与运行期注入 | `ad_keywords` 子串兜底 + `adlexicon` 额外正则；`hit_extra_ad` 子串/正则命中 | 无广告词、无注入表、无命中判定 | 广告词识别未迁入 | 尚未迁入 | NCM1 `modules/rules.py:233`、`modules/adlexicon.py`；NCM2 全局检索无 `adlexicon`/`ad_keywords` |
| 4 | 规则持久化（规则库文件/原子写/默认迁移） | `RuleStore` 读写 `rules.json`，临时文件原子 `replace`，`_migrate_defaults` 按 `DEFAULTS_REVISION=4` 增量补默认、不回补用户删除 | 无规则表 / rules.json / 规则存储 | 规则落盘与升级迁移未迁入 | 尚未迁入 | NCM1 `modules/rules.py:133/144/165/183`；NCM2 无对应存储 |
| 5 | 规则 CRUD / 启停 / 优先级排序 | `enabled_rules` 按 `(priority,id)` 排序；`upsert_rule`/`delete_rule`；启停开关 | 无规则增删改、无启停、无优先级模型 | 规则编辑能力未迁入 | 尚未迁入 | NCM1 `modules/rules.py:271/291/309` |
| 6 | 规则库导入导出 | `export`/`import_from` 后端方法存在；**主界面未接导入导出按钮** | 无 | NCM1 自身即半接线，非完整功能 | 不适用 | NCM1 `modules/rules.py:317/328`；`ui/pages.py` 规则页无导入导出入口（源码依据：无调用点） |
| 7 | 正则合法性 / ReDoS 校验 | `check_pattern`：空串、长度≤300、语法、嵌套/分支量词、`.*.*`、字符集量词重复 | 无正则校验 | 校验器未迁入 | 尚未迁入 | NCM1 `modules/rules.py:118` |
| 8 | 规则逐条应用（替换 + 截断保护） | `apply(text,target,max_len=20000)` 按启用顺序逐条 `re.sub`，超长截断保护 | `ingest/clean.py` 仅换行/行尾空白/空行/首尾规整，无规则表达式替换 | 规则引擎执行未迁入 | 尚未迁入 | NCM1 `modules/rules.py:277`；NCM2 `library/ingest/clean.py:21` |
| 9 | 规则变更回调 / 设备脚本联动 | `on_changed` → `_notify` 重新注入 `adlexicon` 并通知手机脚本；回调失败有兜底 | 无变更回调；设备同步属独立专题 | 联动未迁入 | 尚未迁入 | NCM1 `modules/rules.py:196`；`tests/test_mobile_rule_prompt.py` |
| 10 | 广告识别规则族（书头/正文/简介/书尾） | `HEAD_AD`/`BODY_AD_STRONG`/`BODY_AUTHOR_MARKET`/`BODY_NAV`/`HOMOPHONE_AD`/`INLINE_AD`/`CODE_SPAN`/`LABEL_SPAN`/`SITE_META`/`AUTHOR_NOTE`/`normalize_digits` 等 | 无广告/引流/水印/联系方式/软广规则；模块注释明示这些归后续批次 | 广告规则族未迁入 | 尚未迁入 | NCM1 `modules/adclean.py:16/40/47/59/114/133/150/154/159/215/235/244/273/281`；NCM2 `library/ingest/clean.py` 头部局限说明 |
| 11 | 规则置信度与默认裁决 | `_RULE_CONFIDENCE` high/low；`DEFAULT_DROP_RULES` 默认删除族 | 无置信度分级、无默认删除族 | 诊断裁决口径未迁入 | 尚未迁入 | NCM1 `modules/adclean.py:329/340` |
| 12 | 只读广告诊断（定位行号/规则/置信度/上下文） | `diagnose_body` 返回 `line_no/rule/confidence/line/context`，只读不落库 | `ReviewService.add_item` 接收调用方传入的 `target_ref/note`，疑点由上游传入；**无机器诊断自动定位** | 复核台骨架在，机器诊断未接 | 部分迁入 | NCM1 `modules/adclean.py:343`；NCM2 `library/review_service.py:129/137` |
| 13 | 正文片段级清理 | `clean_body` 返回 `(正文, 删行数, 抠片段数, 被删原文列表)`；长句不整行删、只抠片段；作话保留 | `clean_body` 仅排版规整，不识别广告、不删片段、无删行/片段计数 | 正文广告清理未迁入；排版规整已部分迁入 | 部分迁入 | NCM1 `modules/adclean.py:382`；NCM2 `library/ingest/clean.py:21` |
| 14 | 书头清理 | `clean_head` 只剥开头广告行，遇长剧情即停手 | 无书头广告清理 | 未迁入 | 尚未迁入 | NCM1 `modules/adclean.py:419` |
| 15 | 简介广告清理 | `clean_summary` 按句判广告、夹心剥正文、不足 6 字退回、截断；返回是否改动 | `clean_summary` 仅空白压缩并截断到 2000，不判广告 | 简介广告清理未迁入；空白规整已部分迁入 | 部分迁入 | NCM1 `modules/adclean.py:485`；NCM2 `library/ingest/clean.py:32` |
| 16 | 正文清理编排（dry_run/备份/留存护栏/原子替换/回滚） | `BodyCleanService`：默认 dry_run、备份目录、大小+SHA256 双校验、60% 留存护栏、2000 字门槛、UTF-16 跳过、临时文件原子替换、哈希回刷失败还原 | `CleanService`：入队/预览/写回/幂等键/审计/身份快照/恢复骨架已备；底层清洗仅排版；**无备份目录、无留存比例护栏、无校验回滚正本** | 编排与留痕骨架部分迁入；备份护栏/撤销保护未迁入 | 部分迁入 | NCM1 `modules/body_clean.py:32/70/74/210/226`；NCM2 `library/clean_service.py:135/153/197/243/464` |
| 17 | 人工裁决重建（保留/删除/段内编辑） | `apply_review(text, decisions)`：键为 1-based 行号，值 `drop`/`keep`/`{edit:新文本}`，段内重建 | `ReviewService`：勾选/结论/写回/快照脱敏已备；**无段内划选编辑、无按行裁决重建** | 复核勾选骨架部分迁入；裁决重建未迁入 | 部分迁入 | NCM1 `modules/body_clean.py:373`；NCM2 `library/review_service.py:147/178/219` |
| 18 | 云端闭环同步（取回→清洗→重传→归档替换→删旧云） | `clean_and_sync` 单本闭环，任一步失败保留旧云端/旧归档，不做半套；`clean_and_sync_many` 批量隔离 | 生产闸门阻断云端写/删/覆盖；未实现闭环重传、归档替换、旧云删除 | 受挂账①生产闸门阻断，未迁入 | 尚未迁入 | NCM1 `modules/body_clean.py:439/591`；NCM2 闸门审计门禁 |
| 19 | 简介重抽（候选/重抽/四态/勾选回填） | `IntroCleaner`：候选识别、本地→归档取源、`re_extract` 重抽、四态 `empty/same/changed/still_ad`、勾选回填、全量默认不落地 | 无简介重抽服务 | 未迁入 | 尚未迁入 | NCM1 `modules/intro_clean.py:40/44/56/75/89/101/117/147` |
| 20 | 文件名规范与版本标签剥离 | `naming.build_name`/`sanitize`/`strip_version_tags`/`versioned_name`；版本标签只入库不进文件名 | `metadata._parse_filename` 拆分书名/作者；`normalize` 标题/作者归一为候选线索，不覆盖原始值；**无规范文件名生成、无版本标签剥离规则** | 文件名拆分与归一候选部分迁入；规范命名与标签剥离未迁入 | 部分迁入 | NCM1 `modules/naming.py`；NCM2 `library/ingest/metadata.py:24`、`library/ingest/normalize.py:18` |
| 21 | 书名清洗建议（风险分级） | `titleclean.clean_title` 返回建议书名/改动说明/风险 `low/mid/high`；**主程序未 import**，仅脚本入口调用 | 无 | NCM1 自身为未接线遗留模块 | 不适用 | NCM1 `modules/titleclean.py`；`scripts/title_clean_batch.py`；主链路无 import 调用点 |
| 22 | 文内署名提取 | `byline.extract_author_byline`（作者：/著/by 三模式，`_BAD_NAME` 排除）；**主程序未 import**，仅测试覆盖 | 无 | NCM1 自身为未接线遗留模块 | 不适用 | NCM1 `modules/byline.py`；`source/` 内除模块自身外无引用；`tests/test_byline.py` |
| 23 | 标签分类词体系与正文抽取 | `TAXONOMY` 11 组 + `ALIAS`/`PATTERNS` + `extract_tags`/`summary_of`；结局向存疑判定 | `tags.py`：旧 JSON 结构解析/容错/去重/序列化/20 字上限；人工标签归 `其他`；**不移植整套 taxonomy、无正文标签抽取** | 标签结构处理部分迁入；分类词库与抽取未迁入 | 部分迁入 | NCM1 `modules/tagging.py`；NCM2 `library/tags.py:1/24` |
| 24 | 入库后/重整理阶段标签简介批量回填 | `library.apply_tags` 与批量重打，遍历书目回填标签与空简介 | 入库期 `extract_meta` 产出 tags 候选；无入库后批量重打/简介回填 | 入库候选部分迁入；批量回填未迁入 | 部分迁入 | NCM1 `modules/library.py:2993/3146`；NCM2 `library/ingest/service.py:287/546` |
| 25 | 广告规则生成（启发式提炼候选正则/关键词） | `ad_gen.generate_ad_rule`：通配化、≥2 中文锚点、原文自测命中、语法校验，退化关键词；人工确认后入库 | 无规则生成 | 未迁入 | 尚未迁入 | NCM1 `modules/ad_gen.py`；`tests/test_ad_lexicon.py:25` |
| 26 | 完结扫描复用广告口径剥书尾垃圾 | `completion_scan.is_junk_line` 调 `hit_extra_ad` + `adclean` 规则族 + `normalize_digits` | `completion.detect_completion` 结尾关键词三值；`analyze_chapters` 章节结构只读线索；**未复用广告规则族剥书尾垃圾行** | 保守完结探测部分迁入；垃圾行剥离未迁入 | 部分迁入 | NCM1 `modules/completion_scan.py:126/132/136`；NCM2 `library/ingest/completion.py:1/35` |
| 27 | 规则版本留痕 | `DEFAULTS_REVISION` 记录默认规则集版本 | `RULE_SET_VERSION` + `rule_digest()`（规则名清单 SHA-256）留痕；规则清单变更须递增版本 | 版本留痕口径部分迁入；规则集本体不在 | 部分迁入 | NCM1 `modules/rules.py:115`；NCM2 `library/clean_service.py:58/80` |

## 2. 分类汇总

### 2.1 已完整迁入
**无。** NCM2 当前不存在可执行的 NCM1 规则处理业务能力。

### 2.2 部分迁入（9 项）
| # | 功能 | 已落地部分 | 缺口 |
| --- | --- | --- | --- |
| 12 | 只读广告诊断定位 | 复核台条目/勾选/写回骨架 | 机器诊断自动定位未接 |
| 13 | 正文片段级清理 | 排版规整（换行/空白/空行） | 广告识别、片段删除、删行/片段计数 |
| 15 | 简介广告清理 | 空白压缩截断 | 广告句判定、夹心剥正文、不足 6 字退回 |
| 16 | 正文清理编排 | 入队/预览/写回/幂等/审计/恢复骨架 | 备份护栏、留存比例、校验回滚正本 |
| 17 | 人工裁决重建 | 勾选/结论/写回/快照脱敏 | 段内划选编辑、按行裁决重建 |
| 20 | 文件名规范与版本标签剥离 | 书名/作者拆分、归一候选线索 | 规范文件名生成、版本标签剥离规则 |
| 23 | 标签分类词体系与抽取 | JSON 结构解析/序列化/去重 | 整套 taxonomy、别名归一、正文抽取 |
| 24 | 标签简介批量回填 | 入库期候选产出 | 入库后批量重打、简介回填 |
| 26 | 完结扫描广告口径 | 保守结尾关键词三值、章节结构线索 | 书尾垃圾行广告口径剥离 |
| 27 | 规则版本留痕 | 规则版本号 + 清单摘要留痕 | 规则集本体 |

### 2.3 仅有展示或数据（1 项）
| # | 功能 | 说明 |
| --- | --- | --- |
| 1 | 内置正则规则集 | NCM2 仅 4 条规则名清单用于摘要留痕，无可执行表达式/目标/优先级 |

### 2.4 尚未迁入（13 项）
#2 默认分类词典；#3 广告词表与注入；#4 规则持久化；#5 规则 CRUD/启停/优先级；#7 ReDoS 校验；#8 规则逐条应用；#9 变更回调/设备联动；#10 广告识别规则族；#11 置信度与默认裁决；#14 书头清理；#18 云端闭环同步（受挂账①阻断）；#19 简介重抽；#25 广告规则生成。

### 2.5 不适用（3 项，NCM1 自身未接线/半接线）
| # | 功能 | 源码依据 |
| --- | --- | --- |
| 6 | 规则库导入导出 | NCM1 后端方法存在，主界面无入口；非完整功能 |
| 21 | 书名清洗建议 | NCM1 `titleclean.py` 主程序未 import，仅脚本入口 |
| 22 | 文内署名提取 | NCM1 `byline.py` 主程序未 import，仅测试覆盖 |

## 3. 关键差异结论

1. **规则引擎本体未迁入**：NCM2 现有 `clean-v1` 只是留痕规则名清单，不含 NCM1 7 条正则规则、三类词典、广告词表、规则持久化与编辑链路。
2. **清洗动作停留在排版骨架**：正文/简介/书头的广告识别与片段删除未迁入；`ingest/clean.py` 头部已明示局限，不冒充完整精洗。
3. **编排与复核骨架先行、底层动作后置**：CleanService 与 ReviewService 具备任务编排、幂等、审计、脱敏、恢复骨架，但底层可执行清洗规则与人工裁决重建未接。
4. **写回与闭环被门禁阻断**：云端重传、归档替换、旧云删除受挂账①生产闸门阻断；备份/留存护栏/回滚正本等撤销保护亦未迁入。
5. **遗留未接线模块不得计入迁移范围**：byline/titleclean/规则导入导出在 NCM1 即未进主链路，迁入前须先决策是否接线。
