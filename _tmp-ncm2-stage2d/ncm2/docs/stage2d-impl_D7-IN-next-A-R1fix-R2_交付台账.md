# NCM 2.0 · D7 IN-next-A R1fix-R2 交付台账（标题归一规则统一·定向收口）

> 性质：本台账是 IN-next-A 的**最后一项定向整改**记录，不是新批次，不扩大 D7 范围。
> R1fix 台账见 `stage2d-impl_D7-IN-next-A-R1fix_交付台账.md`（历史记录不覆盖、不改写）。
> 本批**未自行宣布验收通过**，提交链与材料交 ChatGPT 独立复核。

## 一、整改背景与唯一事项

ChatGPT 独立复核确认：R1fix 的 A（免查重身份透传真实入库链路）、C（章节按原文顺序识别乱序 / 跳号 / 重复）已通过；B 标题归一已参与查重，但发现 `normalize.py` 与 `dedupe.py` 各自维护一套标题括号 / 归一规则，存在分叉。本轮**只修 B 的规则一致性**，不重做已通过的 A、C，不进入版本留痕 / 异常核查 / 云端批次。

### 复核指出的分叉（源码事实，改动前）

| 维度 | `normalize.py`（展示归一） | `dedupe.py`（查重归一） |
|---|---|---|
| 装饰括号集合 | 《》〈〉「」『』【】[]（）() | 仅《》〈〉「」『』（缺【】[]（）()） |
| 空白 | 压单空格（保留可读空格） | 去掉全部空白 |
| 大小写 | 不转小写 | `.lower()` |
| 尾分隔符 | 有 `_TITLE_SUFFIX` 去除 | 无 |

### 统一方案（改动后）

- 括号集合上收到 `normalize.py` 常量 `_TITLE_DECOR_BRACKETS`，查重侧与展示侧**同源**，不再各写一份。
- 抽取共享纯函数 `match_normalize_title(raw)`（查重匹配用）：去共享装饰括号 → 去全部空白 → 转小写；`dedupe.lookup` 直接导入复用，删除本地分叉的 `_BRACKETS` / `_WS` / `_norm_title`。
- `normalize_title(raw)`（展示 / 留痕线索）复用同一括号集合，保留压单空格、去尾分隔符与原始大小写；其输出只作候选快照线索，不覆盖 `books.title`。
- 口径边界：仅去除包裹性装饰括号；**不删除标题内部其他标点或实质字符**（如间隔号 `·` 保留），不扩大为“所有标点全删”。
- 作者归一仍由 `dedupe._norm_author`（`clean_author` + 去空白 + lower）本地处理；作者约束不变：待入库有作者时必须作者归一相等才判题名作者候选。

### 双出口口径说明（避免误读）

- **匹配侧**（`match_normalize_title`）：待入库标题与既有标题都走同一函数，去全部空白、转小写，严格对齐；两侧处理一致。
- **展示侧**（`normalize_title`）：压单空格、保留原大小写，供候选记录留痕与阅读，不参与匹配比对。
- 两者括号集合同源；空白 / 大小写差异只在匹配侧严格归一，展示侧不丢弃可读信息。

## 二、源码改动文件（源码 / 测试笔）

| 文件 | 增 / 删 | 说明 |
|---|---:|---|
| `src/ncm2/library/ingest/normalize.py` | 16 / 3 | 抽取共享 `_TITLE_DECOR_BRACKETS` 括号常量；新增 `match_normalize_title`；`normalize_title` 复用同一括号集合 |
| `src/ncm2/library/ingest/dedupe.py` | 6 / 14 | 导入 `match_normalize_title`；删除本地分叉括号 / 空白 / 标题归一规则；修正注释（仅去共享装饰括号、对齐空白与大小写，不删内部标点 / 实质字符）；作者归一保留本地 |
| `tests/test_ingest_innext_a.py` | 93 / 0 | 新增归一一致性服务层 / 纯函数用例；文件合计 **41 例**（原 29 + 新增 12） |

- 源码 / 测试笔完整 SHA：`069ddaa24c3882615abdda3f789780f389fbbc75`
- 父 SHA：`9436752c86618ed401a82b4cfc1df1425857f5cd`
- 合计 **3 文件，+115 / −17**（逐文件 numstat 见 `git show --numstat 069ddaa`）。

## 三、共享归一函数调用路径（实际经过的代码路径）

- 入库编排：`IngestService.import_paths` → `_ingest_file` → `_process_one`（路径守卫 → 读字节 → 指纹 → 编码回收 → `extract_meta` → 完结识别 → 章节线索 → 查重 → `_persist` / `_record_candidate`）。
- 查重标题比对：`_process_one` 会话内取既有来源身份 → `dedupe.lookup(session, sha256, title, author, self_book_id=...)` → `match_normalize_title(title)` 与 `match_normalize_title(row.title)` 逐项比对；哈希命中 `duplicate`；归一标题相等且作者约束通过 → `candidate`（`title_author` / `title_only`）；否则 `new`。
- 展示归一落候选快照：`metadata.py` 调 `normalize.normalize_title(title)` 写入候选归一快照；`books.title` 仍为原始标题。
- 同源性断言：`test_dedupe_uses_shared_normalize_function` 校验 `dedupe.match_normalize_title is normalize.match_normalize_title`（同一引用），杜绝两套规则再次分叉。

## 四、新增测试清单（12 例，服务层链路 + 纯函数）

### 经真实 IngestService 入库链路（非纯函数单测）
1. `test_match_normalize_unified_bracket_whitespace_case[全角圆括号]`：`北岸来信` ↔ `北岸（来信）` 归一后命中题名作者候选。
2. `…[半角圆括号]`：`北岸来信` ↔ `北岸(来信)`。
3. `…[全角方括号]`：`北岸来信` ↔ `【北岸来信】`。
4. `…[半角方括号]`：`北岸来信` ↔ `[北岸来信]`。
5. `…[书名号]`：`北岸来信` ↔ `《北岸来信》`。
6. `…[空白]`：`北岸来信` ↔ `北 岸 来信`。
7. `…[大小写]`：`Beian Letter` ↔ `BEIAN LETTER`。
8. `test_unified_normalize_diff_author_not_candidate`：括号归一相同但作者不同（张三 ↔ 李四）→ 不进入题名作者候选；作者约束在统一规则下仍生效。
9. `test_match_normalize_semantic_characters_not_overwritten_on_ingest`：含间隔号 `·` 的标题入库后 `books.title` 保留原始值，归一值不覆盖正式元数据。
10. `test_raw_title_not_overwritten_after_candidate`：候选命中后两本原始标题（`《北岸来信》`、`北岸（来信）`）原样落库，归一结果 `北岸来信` 不作为原始标题入库。

### 纯函数 / 同源性
11. `test_match_normalize_preserves_semantic_characters`：间隔号等实质标题字符不被当作装饰括号删除。
12. `test_dedupe_uses_shared_normalize_function`：dedupe 查重侧引用与 normalize 共享同一纯函数；多组样例两侧归一结果相等。

> 既有 29 例全部保留并复跑；反向核验口径沿用 R1fix：撤掉共享规则后，全角 / 半角圆括号、方括号差异用例在旧 dedupe 本地集合（缺这些括号）下应转红，证明新增用例真实覆盖分叉。

## 五、测试结果（实际运行）

### Linux（vm）Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1

| 分组 | 结果 |
|---|---|
| ingest 定向（pipeline + archive + innext_a + migration + database） | **124 passed**, 0 failed, 1 warning |
| base（排除 7 个独立进程文件） | **663 passed**, 0 failed, 1 warning |
| Qt 三路径链 | **19 passed** |
| UI 三文件 | **25 passed** |
| D6-D 三文件 | **35 passed** |
| 编译 / 导入 | **IMPORT_OK 76 modules**，0 失败 |

### Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定 `069ddaa`；Win NT 10.0.22000 AMD64 / Python 3.13.16 / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 未安装）

| 分组 | 结果 |
|---|---|
| `test_ingest_innext_a.py`（41 例） | **41 passed** in 9.89s |
| `test_schema_migration.py` + `test_database.py` | **14 passed** in 3.75s |
| 归档定向（ingest_archive + archive + archive_service + archive_task） | **86 passed**, 1 warning in 13.24s |
| `test_ingest_pipeline.py` + `test_ingest_archive.py` | **67 passed, 2 failed**, 1 warning in 9.91s |

- 2 个 failed 为软链夹具用例（`test_symlink_file_to_outside_root_rejected` / `test_symlink_dir_to_outside_not_recursed`），setup 阶段建链失败：探针 `SYMLINK_FAIL Administrator privilege required for this operation`（WinError 1314 / HRESULT 80070005 无 SeCreateSymbolicLinkPrivilege，需管理员 / 开发者模式）。环境权限限制，非本批代码回归，沿用 R6 / R1fix 同一口径；对应拒绝 / 不递归逻辑在 Linux 验证。
- **Windows 未覆盖（不冒充跨平台通过）**：Qt / UI / D6-D 独立进程组、base 全量（副本未装 PySide6）。本轮不要求重装 PySide6，未覆盖项继续标注。

## 六、安全边界与未触碰项

- 全部在隔离库 / 隔离资料目录实施；未写正式库、未操作约三万本正式资料。
- 未连小蓝云盘、未恢复 S4、未碰缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕 `GrantedTaskService`，未新增生产直写回退；生产可信链继续 fail-closed。
- 候选 / 归一 / 章节线索均可撤销；未自动合并、删除或覆盖原始资料；章节扫描只读不回写完结状态。
- 未修改已验收的 D5 / D6 机制；未新增 RAR / 7z / tar / gz 解压后端。
- D5 十项挂账、D3 未验证项、D7 UV-1～10 继续保留，本轮不销账。

## 七、风险台账与未决项（沿用首轮 / R1fix，未销账）

| 编号 | 风险 / 边界 | 现状与处置 |
|---|---|---|
| R-A3-1 | 旧版完整标题 / 作者 / 平台词库未对齐（仓库无旧版规则词库源码） | 归一仅落地现有规则可复核的最小口径；完整词库对齐待后续专题，未臆造规则 |
| R-A3-2 | 别名冲突（一个别名命中多标准名）裁决规则未实现 | 待后续专题 |
| R-MIG-1 | 无真实降级脚本；伪旧库范式 | 真实历史 Schema 逐列一致与降级回滚属未验证 / 设计边界 |
| R-WIN-1 | Windows 覆盖不全：Qt / UI / D6-D / base 全量未跑；软链夹具受特权限制 | Windows 日志已明确标注，不冒充跨平台通过 |
| R-G2-1 | 题名 FTS / 百万级索引未做；候选对照 UI 未做 | 本批隔离库内遍历 + 归一比对；百万级索引 / UI 归后续专题 |
| R1fix-NOTE | 再处理场景下，同路径不同哈希的版本对照 / 版本留痕未纳入本批 | 版本最小留痕 / 同版跳过 / 版本比较定版线索仍属 D7 后续批次 C，本轮不做 |
| R1fix-R2-NOTE | 展示归一（压单空格、不 lower）与匹配归一（去全部空白、lower）为两套出口 | 括号集合同源；差异仅在展示可读性与匹配严格度，已在台账第一节说明；后续如要求展示侧也 lower，需另行评估 |

## 八、提交链与 Raw

- 源码 / 测试笔：`069ddaa24c3882615abdda3f789780f389fbbc75`（父 `9436752c86618ed401a82b4cfc1df1425857f5cd`，3 文件 +115 / −17）。
- 日志笔（Linux 6 份 + Windows 1 份 result txt）：`46ddf8241591583780c6e6d2d25af165ce6f84e9`（父 `069ddaa2…`，7 文件 +90 / −0）。
- 本台账：在日志笔之后独立提交，SHA / 父 SHA / numstat 以 `git log origin/main` / `git ls-remote origin main` 为准。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；源码 / 测试固定 `069ddaa`，已核验 HTTP 200 + 字节一致：`normalize.py` 4744、`dedupe.py` 5242、`test_ingest_innext_a.py` 27979。中文文件名 Raw 需 percent-encode。

## 九、本地与远端状态

- 工作区已跟踪改动清空；未跟踪项仅 `__pycache__/`、`dev/`（本地调试 / 缓存，不入库）。
- 历史 R1/R2/R3/R4/R5/R6、首轮 IN-next-A 与 R1fix 提交链保留，未回退。
