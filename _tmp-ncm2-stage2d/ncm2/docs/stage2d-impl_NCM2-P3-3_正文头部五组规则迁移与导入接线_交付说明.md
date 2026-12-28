# NCM2-P3-3 · 正文头部五组识别规则迁移与 TXT 导入 / 待整理链路接线 · 交付说明

> 开工基线：NCM2 功能提交 `1bd14cac8ccfd6768b159dde6b00da4b929246f3`（P3-2-R1 修复）；盘点台账 `6bd4e7eba6400e57bc7ea0accb6d1a41b7850953`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/parsers/txt.py`）。
> 本批目标：把 NCM1 `parsers/txt.py` 的五组正文头部识别规则（`TITLE_PATTERNS` / `AUTHOR_PATTERNS` / `SUSPECT_AUTHOR_RE` / `NOT_A_NAME_RE` / `EXTRA_RE`）连同匹配 / 提取 / 优先级语义迁入 NCM2，并接入真实 TXT 导入期元数据提取与待整理识别链路。

## 一、结论（证据优先）

- 新增纯函数模块 `ingest/txt_meta.py`：五组规则的 pattern、flags、顺序、分组、匹配边界与 N1 固定快照逐项对齐；`extract_title_author` 复刻 N1 `parse_txt` 的标题 / 作者提取与作者核验（章标题 / 书名号 / 超长 >24 / 小标题排除）；`detect_extra` 复刻 N1 L299 的番外线索判定（末 20 章标题或正文尾部 2000 字命中番外类词）。
- 导入链路：`ingest/metadata.py` 的 `extract_meta` 接入正文头部规则候选——规则标题优先于通用首行兜底；正文作者仅在文件名 / sidecar 作者为空时采纳；已有值不被覆盖。
- 待整理链路：`identify_service.py._suggest_one` 复用只读预览通道取正文首尾样例，喂入 `FileParse.meta_title / meta_author / has_extra`；库内已有标题 / 作者受保护，正文候选只补空值；服务层把 N1 来源标记「正文」归一为既有口径「正文首段」。
- 识别引擎 `identify.py`：`parse.meta_author` 采纳前复用既有 `_valid_author` 合法性闸门，与文件名 / 正文首段等其他作者来源同一口径；未新增绕过 LibraryWriter / 准入 / 审计 / 乐观并发的写回通道。
- 纯函数层不读数据库、不访问文件 / Qt / 网络；本批只产出只读识别建议，不做正文删除、落盘改名、数据库写回或云端操作。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/ingest/txt_meta.py` | 新建：五组规则 + `_first_match` + `extract_title_author` + `detect_extra`，纯函数（HEAD_CHARS=20000、TAIL_CHARS=5000，对齐 N1） |
| `src/ncm2/library/ingest/metadata.py` | 导入期 `extract_meta` 接入正文头部规则：规则标题先于通用首行兜底；作者空值兜底；已有值不覆盖（+12 / -2 行） |
| `src/ncm2/library/identify_service.py` | 待整理链路：预览首尾样例喂入 `FileParse`；库内旧值保护；「正文」→「正文首段」来源标记归一；预览未装配 / 不可读时保守留空（+32 / -9 行） |
| `src/ncm2/library/ingest/identify.py` | `parse.meta_author` 采纳前过既有 `_valid_author` 闸门（+3 / -1 行） |
| `tests/test_ncm2_p3_3_txt_meta.py` | 新建：N1 固定快照规则 pattern / flags / 顺序 / 常量对照 + 固定语料输出对照 + 空值 / 边界纯函数用例（5 例） |
| `tests/test_ncm2_p3_3_import_wiring.py` | 新建：导入期 `IngestService` + 待整理 `IdentifyService` 隔离夹具真实链路用例（7 例） |

## 三、五组规则迁移清单（与 N1 `txt.py` L135–164 逐项对齐）

| 规则 | N1 位置 | N2 落点 | 对齐口径 |
| --- | --- | --- | --- |
| `TITLE_PATTERNS` | L135–138 | `txt_meta.TITLE_PATTERNS` | 2 条；`re.MULTILINE`；顺序不变；捕获组 1；标题 ≤60 字 |
| `AUTHOR_PATTERNS` | L139–147 | `txt_meta.AUTHOR_PATTERNS` | 2 条；`re.MULTILINE`；冒号后仅允许空格 / 制表符 / 全角空格（不用 `\s`，避免跨行抓入）；「某某著」仅认「著」结尾且名字不含空白 / 数字 / 标点 |
| `SUSPECT_AUTHOR_RE` | L150 | `txt_meta.SUSPECT_AUTHOR_RE` | 章 / 卷号 / 回 / 部 / 集 / 篇出现在作者名中即判无效；无 MULTILINE |
| `NOT_A_NAME_RE` | L153–156 | `txt_meta.NOT_A_NAME_RE` | 整串小标题或「简介 / 正文」子串命中即排除；真笔名带字样不误伤 |
| `EXTRA_RE` | L159 | `txt_meta.EXTRA_RE` | `番外 / 外传 / 后传 / 前传 / 特别篇 / 番外篇 / 小剧场` |

辅助语义对齐：`_first_match` 按规则顺序取首个非空捕获组；作者命中后剥尾部「著 / 作」；作者核验命中章标题 / 书名号《》〈〉/ 长度 >24 / 小标题任一即置空；`has_extra` = 末 20 章标题拼接命中 或 正文尾部 2000 字命中。

## 四、实际调用链

### 4.1 导入期（`IngestService`）

1. 编码探测 / 正文读取 / 章节识别沿用既有 N2 逻辑，本批未改动；
2. `metadata.extract_meta(path, body)`：文件名解析 → sidecar JSON → 正文头部规则候选 → 通用首行兜底；
3. 规则标题仅在文件名 / sidecar 无标题时补入；规则作者仅在文件名 / sidecar 无作者时补入；无效作者留空待人工；
4. 识别结果进入既有受控导入 / 待整理流程，未新增写回通道。

### 4.2 待整理（`IdentifyService`）

1. 只读预览通道 `PreviewService.preview(book_id)` 取正文首尾样例；预览未装配 / 不可读 / 读取失败时样例留空，不猜测、不绕过 PathGuard；
2. `extract_title_author(preview_head)` 得到正文标题 / 作者候选；库内 `old_title / old_author` 非空时对应候选置空，不覆盖；
3. `detect_extra([last_chapter], preview_tail)` 判定番外线索，随 `FileParse.has_extra` 传入识别引擎；
4. 引擎 `identify()` 按 N1 既有优先级合并：文件名优先，`meta_title / meta_author` 只补空值；`meta_author` 过 `_valid_author` 闸门；
5. 服务层把来源标记「正文」归一为「正文首段」；`author_from_body` 兜底分支与 P3-2-R1 的 `not ident.author and not old_author` 守卫原样保留。

## 五、测试要点（隔离 SQLite + 虚构夹具，真实生产链路）

- **快照对照**：从固定 SHA 的真实 N1 快照加载规则对象，比较五组规则 pattern / flags / 顺序 / HEAD_CHARS / TAIL_CHARS；固定语料上 N1 规则对象驱动的输出与 N2 纯函数逐项一致；不手写复制 N1 预期规则值。
- **导入期**：文件名无作者 → 正文作者被采纳；文件名已有作者 → 正文作者不覆盖；sidecar 标题 / 作者 → 正文候选不覆盖；章标题 / 书名号 / 小标题 / 超长作者 → 拒绝留空；「某某著」行作者被采纳。
- **待整理**：正文规则作者被建议采纳、来源「正文首段」；库内已有作者不被覆盖；只读验证库内原始作者未被改动。
- **边界 / 异常**：空串、纯空白、空章节列表、空尾部均返回空 / 否；规则在文件末尾 / 中间位置的匹配沿用既有 N1 文本窗口口径。
- **回归**：既有 P3-2 正文兜底、B2-b 识别引擎 / 服务 / UI、导入 pipeline / 归档 / 忽略等套件保持通过。

## 六、口径说明（与 N1 一致的既有行为，非缺陷）

- **文件名 stem 标题优先**：N1 `identify` 合并顺序为文件名优先，`meta_title` 只补文件名空标题；文件名 stem 永远非空，因此导入链路正文标题规则实际通常被 stem 顶掉——这是 N1 一致行为，本批不改动该优先级。
- **纯数字作者**：N1 `parse_txt` 作者核验本身不拒纯数字；纯数字 / 括号标签 / 违禁词等额外拒绝由 N2 识别引擎 `_valid_author` 闸门在待整理链路生效，导入链路保持 N1 口径，不在本批补闸门。
- **番外判定入参**：N1 传入 `chapters[-20:]`；N2 统计层仅持久化末章标题，`detect_extra` 入参为 `[last_chapter]`，规则与尾部 2000 字窗口语义对齐；章节标题列表的持久化不在本批范围。
- **导入链路番外判定**：N2 导入期不调用识别引擎，番外线索沿用 N2 引擎既有 `extra_hint / pure_extra` 规则；本批 `detect_extra` 供待整理链路 `parse.has_extra` 使用。

## 七、明确暂缓 / 禁止事项

- 不迁入五组规则之外的正文头部规则；不做物理落盘改名、目录重命名或远端稳定名；
- 不接云端，缤纷 S3 继续暂停；不解除授权、审计、PolicyGate、PathGuard、fail-closed；
- 不接触 N1 正式数据库、正式资料目录或真实云端数据；不重做已通过的 B2-a / B2-b/1 / B2-b/2 / P2-R1 / P2-R2 / P3-2 / P3-2-R1 逻辑；
- 不做简介回填、标签抽取、L2/L3 写回与云端闭环；人工裁决 UI、规则词库持久化 / 编辑 UI 不在本批。

## 八、测试与证据

- 定向 / 全量结果见同目录 `_测试记录.txt`；Raw 指纹核验见同目录 `_Raw指纹核验记录.md`。

## 九、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；offscreen 结果不冒充 Windows 端到端验收结论。
