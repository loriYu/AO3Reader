# NCM2-P3-2 · 正文首段作者兜底接线 + 识别规则 N1 快照对照 · 交付说明

> 开工基线：代码 `9c40690c91e8ed57f4c58f0acd947789e7ef1bd9`；盘点台账 `6bd4e7eba6400e57bc7ea0accb6d1a41b7850953`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 本批范围：缺口 A（`author_from_body` 服务接线）+ 缺口 D（byline / naming / titleclean / 识别引擎 N1 固定快照级对照测试）。

## 一、结论（证据优先）

### 1.1 缺口 A：正文首段作者兜底已接通

- `IdentifyService._suggest_one` 在文件名识别未得到有效作者时，复用既有只读 `PreviewService` 取正文开头样例，调用 `ingest.identify.author_from_body` 做兜底；命中后写入 `proposed_author`，`author_source` 标记为 **「正文首段」**（与 N1 `library.py:1813` 字符串一致）。
- 文件名作者优先级不变：文件名已认出作者时，正文首段作者不得覆盖；预览服务未装配、来源不可读或读取失败时保守保留原作者，不猜测、不绕过 PathGuard。
- `extract_author_byline`（N1 自身零调用方的遗留纯函数）**未**强行加入扫描序列，保持纯函数已迁入状态。
- 受控链路不变：建议只读；预览 / 应用 / 撤销仍走既有 `LibraryWriter`、准入、乐观并发快照、来源指纹与审计。

### 1.2 缺口 D：N1 固定快照级对照测试已补齐

- 新增 `tests/test_ncm2_p3_2_snapshot_parity.py`：从固定 SHA 的真实 N1 快照加载 `byline.py` / `naming.py` / `titleclean.py`（`re` 注入后 exec），并对 `identify.py` 做 AST 符号 / 字段 / 规则常量清单对照；未手写复制 N1 预期规则值。
- 对照覆盖：
  - byline：`_AUTHOR_COLON` / `_AUTHOR_ZHU` / `_BY_INLINE` / `_BAD_NAME` 的 pattern + flags，及 `extract_author_byline` 9 组样例输出；
  - naming：`MAX_BASE_LEN`、`INVALID_CHARS_RE` / `SPACE_RE` / `VERSION_TAG_RE` pattern + flags，及 `sanitize` / `authors_to_text` / `strip_version_tags` / `build_name` / `versioned_name` 多组输出；
  - titleclean：`KEEP_TAGS` / `TAG_WORDS`（114 词）、`_PREFIX_RE` / `_BY_RE` / `_TAIL_RE` / `_BOOK_MARK` pattern + flags，及 `clean_title` 12 组 `(书名, 作者)` 输出；
  - 识别引擎：60 个函数符号集合、`Identity` 字段清单、大写规则常量清单 N1↔N2 一致；引擎函数行为由既有隔离测试覆盖，本批未改动已通过业务实现。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/identify_service.py` | 导入 `author_from_body`；`_suggest_one` 增加正文首段作者兜底分支（+13 行，1 行导入调整） |
| `tests/test_ncm2_p3_2_author_body_fallback.py` | 新增：兜底采纳 / 文件名作者不被覆盖 / 正文无作者保留原值 / 无效作者拒绝 / 预览失败安全降级 / 只读不改库 / 预览→应用→重启读取→撤销闭环 |
| `tests/test_ncm2_p3_2_snapshot_parity.py` | 新增：byline / naming / titleclean / identify 引擎 N1 快照对照 |

生产源码除上述服务接线外零改动；未改 `intro_clean` / 简介判定 / 完结扫描 / 规则引擎 / 既有 B2-a、B2-b/1、B2-b/2、P2-R1、P2-R2 已通过实现。

## 三、A 链路测试要点（隔离 SQLite + 虚构夹具，真实生产服务）

- 文件名无作者、正文首段有「作者：xxx」→ 采纳正文作者，来源「正文首段」；
- 文件名已有作者 → 正文作者不覆盖；
- 正文无作者 → 保持原作者 / 空值；
- 简介小标题、纯数字、超长作者 → 既有合法性口径拒绝；括号标签由 `author_from_body` 切分剥离，不属拒绝情形；
- 文件缺失 / 预览不可读 → 安全降级，不产生虚假作者；
- 建议全程只读，正文与数据库不被修改；
- 预览 → 应用 → 新会话重启重读 → 撤销，库内最终状态与撤销结果均经断言。

> 说明：章标题 / 卷号不入作者的 `SUSPECT_AUTHOR_RE` 属下一批缺口 B（`parsers/txt.py` 五组规则）迁入范围，本批不新增该保护；测试未把章标题拒绝作为本批断言。

## 四、明确暂缓 / 禁止事项（本批未触碰）

- 不迁入正文头部 `TITLE_PATTERNS` / `AUTHOR_PATTERNS` / `SUSPECT_AUTHOR_RE` / `NOT_A_NAME_RE` / `EXTRA_RE` 五组规则（留给下一批 B）；
- 不做物理落盘改名、目录重命名或远端稳定名；
- 不接云端，缤纷 S3 继续暂停；不解除授权、审计、PolicyGate、PathGuard、fail-closed；
- 不接触 N1 正式库、正式资料目录或真实备份。

## 五、测试与证据

- 定向 / 全量结果见 `_测试记录.txt`；N1 快照对照证据见 `test_ncm2_p3_2_snapshot_parity.py`；Raw 指纹核验见 `_Raw指纹核验记录.md`。

## 六、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；offscreen 结果不冒充 Windows 端到端验收结论。
