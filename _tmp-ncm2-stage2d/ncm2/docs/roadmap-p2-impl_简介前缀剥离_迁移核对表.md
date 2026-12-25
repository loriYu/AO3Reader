# NCM2 P2 简介前缀元信息剥离 —— 迁移核对表

> 批次：NCM2-P2-IMPL（简介前缀站点元信息剥离）
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> NCM2 工作起点 HEAD：`ea6d27aedf2276885c5123be80301b5d307a22e1`
> 参照源码：NCM1 `modules/adclean.py` `_PREFIX_PATTERNS`（L70–L99，15 条）、`strip_meta_prefix`（L102–L111）、`clean_summary`（L485–L553）

## 1. 逐条正则对照（15 条，顺序 / 表达式 / flags 逐字一致）

| 序号 | NCM2 迁入正则（pattern） | flags | 与 NCM1 一致性 |
| --- | --- | --- | --- |
| 1 | `^\s*[\[［【][^\]］】\n]{1,14}[\]］】]\s*` | — | 一致 |
| 2 | `^\s*《[^》\n]{1,60}》\s*(?=作者\s*[:：]|[\[［【])` | — | 一致 |
| 3 | `^\s*作者\s*[:：]\s*[^【\n，,。；;]{1,20}\s*` | — | 一致 |
| 4 | `^\s*(?:晋江\|番茄\|起点\|纵横\|掌阅\|长佩\|海棠)\s*(?:VIP\s*)?\d{4}[-年/]\d{1,2}(?:[-月/]\d{1,2}日?)?\s*(?:完结\|连载中\|正文完结)?\s*` | `re.I` | 一致 |
| 5 | `^\s*(?:评分\|字数\|章节\|收藏\|点击\|推荐)\s*[:：]\s*\S{1,20}\s*` | — | 一致 |
| 6 | `^\s*\d{1,4}[-年/]\d{1,2}(?:[-月/]\d{1,2}日?)?\s*(?=晋江\s*VIP)` | `re.I` | 一致 |
| 7 | `^\s*晋江\s*VIP\s*\S{0,20}\s*` | `re.I` | 一致 |
| 8 | `^\s*(?:本书名称\|本书作者)\s*[:：]\s*[^\n]{0,60}?(?=\s*(?:本书作者\|本书简介\|文案\|内容简介\|简介)\s*[:：]\|\n\|$)` | — | 一致 |
| 9 | `^\s*(?:总书评数\|当前被收藏数\|营养液数?\|文章积分\|文章进度\|全文字数\|是否出版\|签约状态)\s*[:：]\s*[^\s，。；]{0,24}\s*` | — | 一致 |
| 10 | `^\s*(?:本书简介\|作品简介\|本文文案\|文案\|內容簡介\|内容简介\|备注)(?:\s*[-—]{1,2})?\s*[:：]?\s*` | — | 一致 |
| 11 | `^\s*(?:文案\|内容简介\|简介)\s*[:：]\s*` | — | 一致 |
| 12 | `^\s*【[^】\n]{0,60}?(?:新文\|完结\|全文完\|正文完\|收藏\|入V\|预收)[^】\n]{0,40}】\s*` | — | 一致 |
| 13 | `^\s*【[^】\n]{0,14}】\s*` | — | 一致 |
| 14 | `^\s*【[^】\n]{0,40}?(?:双男主\|主受\|主攻\|1\s*[Vv]1\|[Ss][Cc]\|HE\|BE\|OE\|甜宠\|娱乐圈\|团宠\|穿越\|重生\|未来\|微\s*H\|正剧\|弱攻强受\|美攻强受\|虫族\|校园\|互攻\|强强\|年下\|年上)[^】\n]{0,40}】\s*` | — | 一致 |
| 15 | `^[\s，、。；:：\-—·]+` | — | 一致 |

核对方式：本地读取 NCM1 固定 SHA 快照 `adclean.py`，`exec` 其 L70–L111 片段（仅依赖 `re`，剥离相对导入），与 NCM2 `_PREFIX_PATTERNS` 逐条比对 `pattern` 字符串与 `flags`；15/15 一致。测试用例 `test_prefix_matches_ncm1_snapshot_when_present` 在快照存在时重复该比对。

## 2. 剥离函数语义对照

| 项 | NCM1 `strip_meta_prefix(text, rounds=30)` | NCM2 `strip_meta_prefix(text, rounds=30)` | 一致性 |
| --- | --- | --- | --- |
| 输入规范化 | `(text or "").replace("\r", "").lstrip("\ufeff")` | 同左 | 一致 |
| 循环上限 | `max(1, rounds)` 轮 | 同左 | 一致 |
| 单轮动作 | 顺序遍历 15 条，每条 `pat.sub("", value, count=1)` | 同左 | 一致 |
| 停止条件 | 一轮结束 `value == before` 即 `break` | 同左 | 一致 |
| 重复前缀 | 多轮反复剥离，直到无变化 | 同左 | 一致 |

## 3. 诊断链路接入对照（NCM1 `clean_summary` → NCM2 `diagnose_summary`）

| 环节 | NCM1 行为 | NCM2 接入后行为 | 一致性 |
| --- | --- | --- | --- |
| 前缀剥离时机 | 首步 `prefix_stripped = strip_meta_prefix(original)`（L496） | `diagnose_summary` 入口 `prefix_stripped = strip_meta_prefix(stripped)` | 一致 |
| 句级诊断输入 | 基于剥离后文本 `SPLIT_RE.split(prefix_stripped...)`（L497） | 同左 | 一致 |
| 短路判未改动 | `not dropped and not trimmed and prefix_stripped == original`（L541） | `not dropped and not trimmed and prefix_stripped == stripped` | 一致（`stripped` 即 `original.strip()`，对齐 NCM1 L553 `body != original.strip()` 比较口径） |
| 有删除/裁剪/剥前缀 | `body != original.strip()`（L553） | `body != stripped` | 一致 |
| 不足 6 字退回 | 退回空串、`changed=True`（L549–551） | 既有 P1-B 口径保留 | 一致 |
| 建议截断 | 400 字截断、尾标点规整（L552） | 既有 P1-B 口径保留 | 一致 |

## 4. 摘要（rule_digest）口径复核

- 前缀剥离正则属诊断规则族；P1-B 既定 `compute_rule_digest` 仅纳入内建规则七字段、三类词典与本次诊断额外传入的广告词/正则，既有诊断族正则（`AD_SENTENCE`/`SITE_META`/`HOMOPHONE_AD`/`CODE_SPAN`/`INLINE_AD` 等）均未纳入摘要。
- 本批前缀正则保持同一口径，**不纳入** `compute_rule_digest`；未改动 `RULE_SET_VERSION`，不以版本号掩盖摘要范围。
- 未破坏 P1-B 不可变 `DiagnosisContext` 快照、完整 `rule_digest` 与并发诊断隔离。

## 5. 明确未迁入（本批边界）

- 书尾垃圾行判定（`completion_scan.is_junk_line`）；
- 文件命名清理（byline / titleclean / 规则表落盘）；
- 广告词库持久化、规则 CRUD / 启停 / 管理 UI；
- 已入库资料重新扫描、清洗预览、单本/批量清洗与写回；
- 简介重抽服务（带 DB 读 + 本地 `UPDATE books.summary` 写回的完整链路）；
- L2 本地写回、L3 云端闭环。
