# 历史标题标签恢复 · 只读调查报告与可恢复性盘点

> 任务编号：NCM2-TAG-RECOVERY-INV（**只读调查 / 可恢复性盘点，不实现回填、不写正式库、不连正式资料目录**）
> NCM2 开工基线 HEAD：`3d5316b025523d462c7ca42029e856a6e3640e42`（开工前核对 `HEAD == origin/main`，0 ahead / 0 behind，工作区干净）。
> 本轮（复核补证）复核前 HEAD：`fca9cdcbb37c01081516bb4c3574fcfed3ad799b`（= `origin/main`，0 ahead / 0 behind）；补证提交以实际最新 HEAD 为准，不覆盖他人提交。
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（脱敏快照 `_tmp-ncm1-source-audit/`）。
> 配套隔离测试：`tests/test_ncm2_tag_recovery_investigation.py`（10 例，临时 SQLite + 临时夹具，不落真实库；纯测试内模拟函数，未接生产服务，见 §7）。

---

## 0. 一句话结论

- 标题规范化时被剥掉的**民间写法标签**（CP 向、H1、缓读、高效文、重填文等），在 NCM1 内部**没有落进书名/作者/简介/标签任何业务字段**；它们唯一稳定留在本机的线索是 **原始文件名**（`book_files.original_name`），其次可能残留在**归档 ZIP 内旧条目名**和**历史整库备份快照**里。
- 本环境**拿不到真实 NCM1 旧数据库、归档库与历史备份**（见 §1.3），因此**无法在本轮实测各类标签的真实恢复率与数量**；下列可恢复性判断以源码链路证据 + 隔离夹具验证为准，真实样本统计必须等后续能访问正式库后另行实测，不得以隔离测试结果冒充真实恢复率。
- 下一阶段可做的安全闭环是：**只读**从原始文件名/归档条目抽取候选标签 → 关联到具体书籍 → 出对照预览（原简介 / 拟恢复标签 / 恢复后简介，标签置首行）→ 用户逐本或批次确认 → 才写回简介首行；书名、作者全程不动，回填前留原始内容与证据、可撤销。

### 0.1 证据分级（全文统一口径）

| 标记 | 含义 |
| --- | --- |
| **【源码证实】** | 在 NCM1 固定 SHA 或 NCM2 当前 HEAD 源码中逐文件读到的事实，附文件与行号 |
| **【源码推断】** | 由源码链路推导、但未在真实数据上验证的判断 |
| **【隔离测试】** | 仅在临时 SQLite / 临时夹具上验证过的逻辑，不代表真实资料 |
| **【未验证假设】** | 缺少可访问来源，待拿到真实库/归档/备份后核实，不得当成结论 |

---

## 1. 调查范围、基线与可达性限制

### 1.1 本次只读核查的对象

1. NCM1 源码：标题规范化、文件名清理、元数据提取、导入入库、归档、候选与历史留痕相关实现。
2. NCM2 当前台账模型：现有书名/作者/简介/标签/文件名/候选/版本/操作记录字段。
3. 仓库内可访问的真实样本与备份（见 §1.3 结果）。

### 1.2 已核对的源码落点（NCM1，固定 SHA `eaa36658`）

| 环节 | 文件 | 关键事实 |
| --- | --- | --- |
| 文件名括号解析 | `modules/identify.py` `BRACKETS` L19–L34；`parse_filename` L489–494（收进 `groups`）、L616–636（逐段 `rules.classify`） | 实测 **9 种**成对括号（非此前稿误写的 11 种）：（）、()、【】、[]、［］、〈〉、『』、「」、〔〕；只把归类为 version/status/quality 的片段转成 `ident.version_tags / status_tags / quality_tags`；**未归类的括号片段不进入任何落库字段**（详见 §1.4.1 代码段） |
| 标签词表分类 | `modules/rules.py` `DEFAULT_LEXICON` L12–19；`RuleStore.classify` L251–258 | 内置词表只收 version（精校/完整版…）、status（完结/连载…）、quality（无广告/去水印…）三类；`classify` 为子串包含匹配、未命中返回 `None`；**CP 向 / H1 / 缓读 / 高效文 / 重填文不在词表内** |
| 已知标签入库 | `modules/tagging.py` `extract_tags` L335–349；`_map_token` L300–327；`summary_of` L393–415 | 仅当括号片段命中内置 ALIAS/PATTERNS 才映射进 `book.tags`；未命中 token 被丢弃；`summary_of` 简介来自正文书头，**不来自文件名括号标签** |
| 候选表 | `modules/models.py` `Candidate` L281–294（`field` L288） | 候选 `field ∈ {title, author, completion, summary}`；**文件名括号标签不进候选表** |
| 原始文件名留痕 | `modules/pipeline.py` L316–320；`modules/library.py` `add_file` L483–512 | `original_name = decode_mojibake(path.name)` 写入 `book_files.original_name`（L503 一带截断 400 字符）；`current_name` 为清洗后命名；`version_tag` L496、`quality_flags` L497 落到文件行 |
| 归档内命名 | `modules/archiver.py` L590；L955–958 | 归档条目名优先 `current_name`，`current_name` 为空才回退 `original_name`；`zf.write(src, arcname=inner)`；即**归档内通常已是清洗后名** |
| 整库备份 | `modules/sysbackup.py` `backup_software_data` L18–57 | 只读 `sqlite3 backup` 复制 `library.db` 到 staging，连同 `rules.json/imported.json/config.json` 打包 `software_backup_<stamp>.zip`；文件级快照，含当时所有字段 |
| 标题/作者规范化前备份 | `docs/资料管理器项目交接.md` L26 / L35 | 历史上做标题/作者批量规范化前，另存过 `library-*-before-title.db` 与 `archive_index-before-title-*.json` 备份 |

### 1.3 真实数据可达性（限制声明，务必先看）

在仓库范围内做了全量检索：

- 无任何 `*.db / *.sqlite / *.sqlite3`；无 `archive_index.json`、`rules.json`、`*before-*` 备份快照；
- 无正式资料库、正式归档 ZIP 库；`samples/zip_import/` 仅为导入测试夹具（1 个含「瓶邪」前缀的小样）；`research/bookorbit/` 为另一开源项目调研，与本库无关。

**结论【源码证实】**：本轮调查在代码层完成了链路盘点，但**没有访问到 NCM1 正式库、归档库或历史备份**。因此：

- 无法统计「真实有多少本书丢过标签」「每类标签各剩多少可恢复 / 需人工确认 / 无法恢复」；
- 凡涉及真实命中率、数量分布、多来源冲突比例的判断，当前均为 **【未验证假设】**，须在取得只读访问后补实测；
- 本报告给出的分类、口径与下一阶段方案，是基于源码证据的**可恢复性设计前提**，不是已落地的恢复结果。

### 1.4 复核补证：固定 SHA 实际源码段（含行号）

> 下列代码段均取自 NCM1 固定 SHA `eaa36658` 脱敏快照；NCM2 段取自当前复核前 HEAD `fca9cdc`。行号为读取时文件实际行号，非报告转述。**【源码证实】**。

#### 1.4.1 NCM1：括号解析与未命中词表内容的去向

`modules/identify.py` `BRACKETS`（L19–L34）实测 9 个 `re.compile`，依次为：

```python
BRACKETS = [
    re.compile(r"（([^（）]{0,120})）"),   # L20
    re.compile(r"\(([^()]{0,120})\)"),    # L21
    re.compile(r"【([^【】]{0,120})】"),   # L22
    re.compile(r"\[([^\[\]]{0,120})\]"),  # L23
    re.compile(r"［([^［］]{0,120})］"),  # L25
    re.compile(r"〈([^〈〉]{0,120})〉"),   # L27
    re.compile(r"『([^『』]{0,120})』"),   # L29
    re.compile(r"「([^「」]{0,120})」"),   # L31
    re.compile(r"〔([^〔〕]{0,120})〕"),   # L33
]
```

注意：**〈〉在 NCM1 属标签括号**（L27 已入 `BRACKETS`），不是书名号；书名号兜底正则 `BOOK_TITLE_RE` 只认《》。此前测试把 〈〉整体当书名号移除属过度排除，已在隔离测试修正（§7）。

`parse_filename` 收括号内容（L489–494）：

```python
for pattern in BRACKETS:
    for match in pattern.finditer(stem):
        content = match.group(1).strip()
        if content:
            groups.append(content)
    stem = pattern.sub(" ", stem)
```

逐段分类（L616–636）：仅 version/status/quality 进 `ident` 三类标签；其余先尝试卷/部正则，**仍不命中则丢弃**，不进任何落库字段：

```python
for content in groups:
    category = rules.classify(content)
    if category == "version":
        ident.version_tags.append(content)
    elif category == "status":
        ident.status_tags.append(content)
    elif category == "quality":
        ident.quality_tags.append(content)
    else:
        volume = VOLUME_RE.search(content)
        if volume:
            ident.volume_label = content[:40]
            ident.volume_index = cn_to_int(token) or 0
        elif PART_RE.search(content):
            ident.volume_label = content[:40]
            ident.volume_index = {...}
        # 番外/外传不再单独识别，括号里的「番外」按普通标签丢掉
```

**核实结论【源码证实】**：未命中词表的括号内容，既不进 `title/author/summary/tags`，也不进 `Candidate`；`ident.summary` 在文件名解析链路从不赋值，`ident.candidates` 也不在 `parse_filename` 填充。唯一随文件行留存的原始线索是 `original_name`。

#### 1.4.2 NCM1：词表分类与标签/简介抽取

`modules/rules.py` `DEFAULT_LEXICON`（L12–19）三类：

```python
DEFAULT_LEXICON = {
    "version": ["精校版", "精校", "修订版", "校对版", "典藏版", "珍藏版", "完整版",
                "全集", "合集", "未删减", "完整精校", "精排", "精排版", "番外全",
                "V2", "V3", "V4"],
    "status": ["完结", "已完结", "全本", "完本", "连载中", "连载", "未完结", "太监", "TJ"],
    "quality": ["无广告", "去水印", "无弹窗", "纯净版", "无水印", "无乱码"],
}
```

`RuleStore.classify`（L251–258）子串包含匹配，未命中返回 `None`：

```python
def classify(self, token: str) -> str | None:
    token = token.strip()
    for category, values in self.lexicon.items():
        for value in values:
            if value and value.lower() in token.lower():
                return category
    return None
```

`modules/tagging.py`：`extract_tags`（L335–349）对 head/original/summary 抽 token，经 `_map_token`（L300–327）只映射内置 ALIAS/PATTERNS，未命中丢弃；`summary_of`（L393–415）从正文 head 抽简介，**不来自文件名括号标签**。

#### 1.4.3 NCM1：表结构与落库 / 归档 / 备份

`modules/models.py`（`database-schema/models.py`，与 modules 平级）：

- `Book` L108–153：`title/author/summary/tags/series/completion` 等；**无原始标题历史快照表**。
- `BookFile` L216–249：`version_tag` L231、`quality_flags` L232、`original_name` L236、`current_name` L237、`is_current`。
- `Candidate` L281–294：`field` L288（取值 title/author/completion/summary），无标签类字段。

`modules/pipeline.py` L316–320：

```python
file_id = self.ctx.library.add_file(
    content_id, parse, ident, final_path, final_path.name,
    original_name=decode_mojibake(path.name), source_ref=...,
    is_current=is_current, compare_note=compare_note,
)
```

`modules/library.py` `add_file` L483–512：`version_tag="、".join(ident.version_tags)` L496、`quality_flags="、".join(ident.quality_tags)` L497、`original_name=original_name[:400]` L503、`current_name=current_name[:400]` L504。

`modules/archiver.py`：条目名 L590 `file_row.current_name or file_row.original_name or path.name`；打包 L955–958 `zf.write(src, arcname=inner)`。

`modules/sysbackup.py` `backup_software_data` L18–57：以只读 URI 打开 `library.db` 做 `src.backup(dst)` 到 staging，复制 `rules.json/imported.json/config.json`，打包 `software_backup_<stamp>.zip`。

#### 1.4.4 NCM2：生产源码现状（区分「已有骨架」与「已接通生产功能」）

**【源码证实】ORM 定义**（`src/ncm2/library/orm.py`）：

- `BookRow` L81–103：`title/author/summary/tags/series/completion/rating/...`；**无 `original_title`，无独立标题历史表**。
- `MetadataOpRecord` L106–127：`before_json/after_json/field_changes/status/expected_updated_at/undone_at`，与 `books` 写回同事务落库。
- `BookFileRow` L130–152：`source_path/original_name/chars/chapter_count/last_chapter`；**无 `current_name/version_tag/quality_flags/is_current` 字段**。

**【源码证实】原始文件名落库**（`src/ncm2/library/ingest/service.py`）：`original_name=path.name` 出现在 L182/L225/L266/…/L444 等登记路径；`_register_source` L423–454 落 `original_name=path.name`。NCM2 侧同样保留原始文件名，但无清洗后命名字段。

**【源码证实】字段白名单与写回骨架**：

- `src/ncm2/library/validation.py`：`EDITABLE_FIELDS` L34（`{title, author, completion, tags, summary, rating}`）；`filter_editable` L125–127 白名单兜底过滤。
- `src/ncm2/library/writer.py` `LibraryWriter`：`preview_edit` L99–127（只读校验 + 差异 + 并发快照，不落库）；`apply_edit` L140–231（经安全执行入口 `_entry`，传 `AuthorizationBinding`、乐观并发 `expected_updated_at`，缺绑定 fail-closed 拒绝）；`apply_batch` L267–（强制 scope 白名单，生产形态缺 binding fail-closed）；`undo` L390–439（核验记录 `status=ok`、未撤销后经入口恢复 before 快照）。writer 本身不直接写 row/record，落库在入口适配器事务内。
- `src/ncm2/core/metadata_gateway.py`：`update_book` L73–140（事务内白名单兜底、乐观并发、before/after 快照、写 `MetadataOpRecord(status="ok")`）；`apply_undo` L142–203（核对当前行仍与 after 一致后恢复 before、记 `undone_at`、另写 undo 记录）。

**骨架 / 已接通 / 未接入 区分（务必准确）**：

| 能力 | 现状 |
| --- | --- |
| 元数据预览只读、确认写回、留痕、受控撤销 | **已接通生产骨架/实现**：writer + gateway + MetadataOpRecord，经授权绑定/审计/乐观并发/白名单，fail-closed |
| 字段白名单、写入保护、审计留痕 | **已接通**：`filter_editable` + 入口事务 + 操作记录 |
| 从原始文件名抽取候选标签、候选-书籍关联、标签回填简介 | **尚未接入**：本批为只读调查，未新增候选提取/预览 UI/回填调用；§7 测试内 `extract_candidates/build_preview_summary` 是**测试自包含模拟函数**，不是生产实现 |
| 词表命中自动分类 | **生产未实现**；本批测试也未迁入词表归并（见 §3.2 注） |

---

## 2. 标签在各来源中的留存情况（逐来源盘点）

### 2.1 NCM1 数据库字段

| 来源字段 / 表 | 是否可能残留被剥标签 | 依据 | 证据等级 |
| --- | --- | --- | --- |
| `books.title` | 否。规范化后为清洗后书名，前缀标签已剥离 | `identify._clean_title`；`library.add_file` 写入清洗结果 | 【源码证实】 |
| `books.author` | 否。作者名经 `clean_author` 去分隔符 | `identify.clean_author`；`models.AuthorRow` | 【源码证实】 |
| `books.summary` | 否。简介来自正文书头/元数据抽取（`meta_summary` / `tagging.summary_of`），文件名括号标签不进简介 | `identify.py` 简介抽取段；`tagging.py` | 【源码证实】 |
| `books.tags`（JSON） | **仅部分**。命中内置 TAXONOMY 的标签进；民间写法（CP 向/H1/缓读/高效文/重填文）未命中，通常不在 | `tagging.extract_tags`；`rules.DEFAULT_LEXICON` | 【源码证实】 |
| `book_files.original_name` | **是，最稳定的本机线索**。原始文件名完整留存，含全部括号前缀 | `pipeline.py` 写入 `original_name`；`library.add_file` L504 | 【源码证实】 |
| `book_files.current_name` | 否。清洗后命名 | 同上 | 【源码证实】 |
| `book_files.version_tag / quality_flags` | 仅词表内版本/质量词；民间标签不在 | `library.add_file` L499–500 | 【源码证实】 |
| `candidates` 候选表 | 否。不含标签类字段 | `models.CandidateRow.field ∈ {title, author, completion, summary}` | 【源码证实】 |
| 标题历史快照表 | **不存在**。NCM1 schema 无 `raw_title` / 标题版本历史表；标题旧值只能靠整库备份或归档索引找回 | 通读 `models.py` 全部表定义 | 【源码证实】 |

### 2.2 原始文件 / 归档文件

| 来源 | 标签留存可能性 | 依据 | 证据等级 |
| --- | --- | --- | --- |
| 原始 TXT 文件名（导入时留存） | 高。标签本就写在文件名上，`original_name` 保留 | 见 §2.1 | 【源码证实】 |
| 文件夹名 / 目录层级 | 未在 NCM1 落库为独立字段；仅体现在本地/云端路径，本轮不可达 | 无对应台账列 | 【源码推断】 |
| ZIP 包内条目名 | **不确定**。归档条目优先 `current_name`，只有 `current_name` 为空才回退 `original_name`；历史上部分包可能保留旧名（交接文档 L38：「ZIP 包内条目名仍是旧名」） | `archiver.py` L590/L955；交接文档 L35/L38 | 【源码证实】+【未验证假设】（真实归档条目名需解压核对） |
| 本地归档目录 / 历史备份 ZIP | 整库 `software_backup_*.zip` 与 `library-*-before-title.db` 可能含旧标题/旧文件名；本环境不可达 | `sysbackup.py`；交接文档 L26/L35 | 【未验证假设】 |
| `archive_index.json` | 交接文档 L35 记录其随规范化同步过 title/author，但 `inner_name` 未动；旧索引备份 `archive_index-before-title-*.json` 可能留旧名 | 交接文档 L35 | 【未验证假设】 |

### 2.3 NCM2 当前台账可复用字段

【源码证实】（复核前 HEAD `fca9cdc`，行号见 §1.4.4）：

- `BookRow`：`title / author / summary / tags / series / completion`；**无 `original_title`，无独立候选历史表**。
- `BookFileRow`：`source_path / original_name`（导入链路 `library/ingest/service.py` L182/L225/L444 等落 `original_name=path.name`），即 NCM2 侧同样保留了原始文件名；无清洗后命名字段。
- `MetadataOpRecord`：元数据变更留痕，含 `before_json / after_json / field_changes / expected_updated_at / undone_at`；Writer 与 gateway 已接通「预览只读 → 确认写回 → 留痕 → 受控撤销」生产骨架（`library/writer.py`、`core/metadata_gateway.py`；`EDITABLE_FIELDS = {title, author, completion, tags, summary, rating}`）。
- `ArchiveEntryRow`：归档条目索引镜像（归档路径、源哈希、版本链）。

> 下一阶段标签回填到 `summary` 首行，可复用 Writer/gateway 的预览/留痕/撤销骨架；`title`、`author` 不参与本次回填。**注意：标签候选提取与回填链路尚未接入**，上述复用指既有写回/留痕/撤销能力，不代表本批已实现标签回填。

---

## 3. 逐类标签可恢复性分类

### 3.1 分类口径

- **可以直接恢复**：有明确原始证据（原始文件名/归档旧名/备份旧值），证据与书籍可一一对应。
- **可以推断恢复（需人工确认）**：有较强线索，但标签类型/归属需人工判断，或存在歧义。
- **无法恢复**：缺少可靠来源，任何字段都查不到痕迹。
- **存在歧义**：括号内容可能是书名正文一部分，不能自动当标签处理。

### 3.2 点名标签分类表

| 标签类别 | 典型写法 | 本机是否落业务字段 | 主要残留来源 | 初步可恢复性 | 证据等级 / 备注 |
| --- | --- | --- | --- | --- | --- |
| **CP 向标签** | `【瓶邪】`、`[黑花]`、CP 配对名 | 否；未命中内置 TAXONOMY，`tags` 通常无 | ① `original_name`；② 归档 ZIP 旧条目名；③ 历史 DB 备份 | **可推断恢复（需人工确认）**：文件名能给出配对名，但「这是 CP 向标签而非书名主体」需人工判；CP 名与正文角色的对应无法自动保证 | 【源码证实】未入词表；【隔离测试】可从夹具文件名抽出「瓶邪」；真实命中率【未验证假设】 |
| **H1** | `[H1]`、`〔H1〕` | 否；源码词表无此写法 | ① `original_name`；② 归档旧名；③ 备份 | **可推断恢复（需人工确认）**：缩写含义（作者/系列/等级/版本）不能仅凭字面自动定性 | 【源码证实】词表无；【未验证假设】其真实含义须人工或词表补充 |
| **缓读** | `[缓读]`、`（缓读）` | 否 | ① `original_name`；② 归档旧名；③ 备份 | **可推断恢复（需人工确认）**：阅读节奏/难度类民间标记，归类需人工 | 同上 |
| **高效文** | `[高效文]`、`（高效文）` | 否 | ① `original_name`；② 归档旧名；③ 备份 | **可推断恢复（需人工确认）**：与质量词相邻但不在内置 quality 词表内 | 同上 |
| **重填文** | `[重填文]`、`（重填文）` | 否 | ① `original_name`；② 归档旧名；③ 备份 | **可推断恢复（需人工确认）**：含义（重填/重修版本）需人工确认 | 同上 |
| **其他括号分类标记** | 版本/状态/质量词（精校版、完结、无广告…） | **部分已在 `tags` 或文件行 `version_tag/quality_flags`** | `book.tags`；`book_files.version_tag/quality_flags` | **定性偏可直接恢复（词表内）**：词表命中部分本就留痕；若已丢失，可由 `original_name` 复核 | 【源码证实】；**本批隔离测试未实现词表命中自动归并**，所有候选一律标人工确认，待下一阶段接入词表后再验证自动分类 |
| **站点/广告前缀** | `【某某小说网】`、网址后缀 | 通常已被规则清洗；不入标签 | ① `original_name`；② 备份 | **不属于本批恢复对象**；站点前缀归广告清洗闭环（A25/C2–C5）处理 | 【源码证实】`rules.py` 站点后缀规则 |
| **书名号内括号 / 书名正文括号** | `《浮生六记（补注本）》` | 属书名主体 | 文件名 | **歧义，不自动提取**：不得因有括号就判定为标签 | 【隔离测试】夹具验证书名号内括号不被抽出 |

### 3.3 数量统计（当前不可给出）

- 本轮**无法**给出每类标签「明确证据 / 需人工确认 / 无法恢复」的真实计数。
- 取得正式库只读访问后，统计口径建议：按 `book_files.original_name` 全量扫描括号片段 → 与 `books.tags` / 文件行已有标签比对 → 未覆盖者列为候选，再按词表命中 / 未命中 / 歧义分桶计数。

---

## 4. 对任务书十个实际问题的回答

### 4.1 这些历史标签究竟还剩多少可以恢复？

**无法给出真实数量**（正式库不可达）。源码层面：词表内版本/状态/质量词本就留有 `tags`/文件行痕迹，恢复确定性较高；民间写法标签（CP 向/H1/缓读/高效文/重填文）只在原始文件名等有限来源里留有线索，能找回多少取决于原始文件名是否完整留存、归档条目是否保留旧名、是否存在历史备份。

### 4.2 每种标签分别有多少明确证据、多少需人工确认、多少无法恢复？

当前为 **0 真实样本统计**。分类定性见 §3.2：点名的五类民间标签均落在「可推断恢复、需人工确认」；词表内标记偏「可直接恢复」；书名正文括号为歧义、不自动处理。真实分桶数量待只读实测。

### 4.3 标签主要保存在什么地方？

按可靠性排序：① **原始文件名**（`book_files.original_name`，本机台账留痕，最稳定）；② **归档 ZIP 内旧条目名**（可能保留旧名，需解压逐条核对）；③ **整库 / 规范化前备份快照**（`software_backup_*.zip`、`library-*-before-title.db`、`archive_index-before-title-*.json`，文件级历史）；④ 已入库 `tags` / 文件行版本质量词（仅词表内部分）。

### 4.4 能否把标签准确对应回具体书籍？

- 经 `book_files.book_id → books` 关联，文件名候选可挂到具体书籍；`original_name` 与文件行同属一条记录，对应关系在台账内是确定的。
- 风险：一本书有多文件/多版本时，须按当前版本与文件记录核对，避免把旧版文件名标签错挂到当前版；【隔离测试】验证了候选与 `book_id` 一一对应、不错配到其他资料。

### 4.5 是否存在多个来源互相冲突的情况？

**存在可能，当前未实测**：原始文件名、归档条目名、备份旧值、现有 `tags` 之间，标签写法或归属可能不一致（例如归档已是清洗后名、文件名仍带标签）。冲突处理原则：以证据来源和时间先后标注，冲突项送人工确认，不自动取舍。

### 4.6 哪些可安全自动提取，哪些必须人工确认？

- **下一阶段候选层（仍不写库）可自动做的**：从 `original_name` 抽取括号片段、排除书名号《》内括号、生成对照预览。
- **本批未实现、需后续接入的**：按词表命中自动归类为 version/status/quality。本批隔离测试**未迁入 NCM1 词表、未实现自动分类**，测试内所有候选一律标 `manual`；报告此处的「词表命中归类」是后续设计前提，不是已验证的生产能力。
- **必须人工确认**：民间写法标签的定性与归类、CP 向判定、缩写（H1 等）含义、书名号内/长句/含标点的歧义括号、多来源冲突项。
- 自动提取只产出候选与证据，**未经确认不回填**。

### 4.7 原简介是否可以完整保留，并把恢复标签放在简介第一行？

可以。预览口径：`标签行（顿号分隔）+ 空行 + 原简介正文`；原简介正文原样保留、不截断不覆盖；原简介为空时只留标签行。【隔离测试】验证：恢复后简介包含完整原简介、标签在首行；无候选时简介不变。

### 4.8 如何确保标题和作者完全不受影响？

- 本次回填只写 `summary`；`title`、`author` 不在变更字段内。
- 复用 Writer 字段过滤（`filter_editable`）与变更留痕；预览阶段不落库。【隔离测试】验证预览前后库内 `title/author/summary/tags` 均未改变。

### 4.9 恢复失败或误判能否撤销并恢复原状？

可。复用 `MetadataOpRecord` 的 `before/after` 留痕与受控撤销（`undone_at`）；回填前保留原始简介与来源证据，误判可回退到回填前值。前提：下一阶段接入时走既有授权/审计/写入保护，不另造绕过通道。

### 4.10 下一阶段实际实施需要哪些数据和技术条件？

- **数据条件**：正式库只读访问（核对 `original_name`、现有 `tags`、多版本/多文件记录）；归档包只读列举与条目名核对；历史备份快照可访问性确认。
- **技术条件**：候选抽取纯函数（括号边界 + 书名号内排除 + 歧义判据）、候选-书籍关联、对照预览视图、确认与批量剔除接口、回填留痕与撤销、证据来源标注；复用现有 Writer / 审计 / 版本身份骨架。

---

## 5. 风险与无法恢复的情况

1. **原始文件名未留存**：若 `original_name` 为空且归档/备份也无旧名，标签 **无法恢复**，不得凭题材或作者名补标签。
2. **标签在所有来源都被清洗后名覆盖**：归档内已是 `current_name`、备份已被清理，则只剩无法追溯的缺口。
3. **歧义误判**：把书名正文括号（书名号内、长句、含标点）当成标签，会污染简介；必须人工确认。
4. **多版本错挂**：旧版文件名标签被挂到当前版，须按版本核对。
5. **缩写含义不明**：H1 等缩写无可靠词表时，只能列候选交人工，不自动定性。
6. **证据冲突无优先级**：来源间不一致时不自动选边，送人工裁决。

---

## 6. 下一阶段实施方案（仅设计，不在本批实施）

> 边界：本批不启动提取回填、不改真实简介、不接广告 C2。下列为后续批次的设计前提，须经独立复核与准入后实施。

1. **只读来源盘点**：扫描 `book_files.original_name`，必要时只读列举归档条目名、核对备份；按 `book_id` 关联书籍与版本。
2. **候选提取**：抽取括号片段；排除书名号《》内括号（注意 〈〉在 NCM1 是标签括号，不是书名号，不整体移除）；标注证据来源（`original_name` / 归档旧名 / 备份）；词表命中与未命中分桶；歧义项单独标记。
3. **候选-书籍关联**：按当前版本与文件记录挂接；多文件/多版本标注版本线索，避免错挂。
4. **恢复预览**：展示原简介、拟恢复标签、恢复后简介（标签置首行，原简介完整保留）、所用来源与歧义标记；标题/作者只读展示、不可改。
5. **人工确认**：逐本确认/取消；批次预览后允许剔除个别项；未确认不写回。
6. **受控回填**：确认后只写 `summary` 首行；写前留原始简介、来源证据、规则/确认记录；过授权、审计与写入保护。
7. **保护与撤销**：回填前后版本关系留痕；误判可撤销回退；重复处理可识别已回填内容，避免重复堆叠标签行。
8. **单本 / 批量**：批量逐本记录成功/失败/跳过，不虚报整批成功；失败留场不半截入库。

### 6.1 与既有批次的依赖关系

- 复用批次 B 本地元数据写回骨架（Writer / `MetadataOpRecord` 留痕撤销）、批次 C 版本身份与归档只读视图；
- 安全前置复用 04 闸门、07 版本身份、审计与路径守卫；
- 与广告清洗闭环（A25 / C2–C5）**相互独立**：本专题处理「历史标题标签回简介」，广告闭环处理「正文/简介广告清洗」，不共用回填写回链路；
- 导入流水线当前不触发广告诊断，与本专题互不影响。

---

## 7. 隔离测试证据（仅隔离逻辑，非真实恢复率）

文件：`tests/test_ncm2_tag_recovery_investigation.py`，临时 SQLite + 临时夹具，10 例。

**证据边界【隔离测试】**：`extract_candidates()` / `build_preview_summary()` 是**测试文件内自包含的模拟纯函数**，未调用任何 NCM2 生产服务，也未接入生产的候选提取、书籍关联、预览视图或回填链路。本批只验证隔离模拟口径，**不代表生产候选提取、真实版本核对、真实关联或回填链路已接通**，也不代表真实资料的恢复率；真实命中率/数量须待取得正式库只读访问后另行实测。

| 用例 | 验证点 | 结果 |
| --- | --- | --- |
| `test_candidates_linked_to_book_original_name` | 候选来自 `original_name`，关联到正确 `book_id`，不错配 | PASS |
| `test_unknown_colloquial_tags_marked_manual` | H1/缓读/高效文/重填文 作为候选，全部标人工确认，不自动归并 | PASS |
| `test_book_title_body_bracket_is_ambiguous_not_tag` | 书名号《》内「补注本」不被当标签 | PASS |
| `test_angle_bracket_label_is_candidate_not_book_mark` | 〈〉是标签括号：独立 〈瓶邪〉 抽出；《》内〈补注本〉反例不抽 | PASS |
| `test_no_original_name_no_guessed_candidate` | 缺 `original_name` 时不臆造候选 | PASS |
| `test_preview_keeps_title_author_summary_intact` | 预览只生成新简介字符串；库内 title/author/summary/tags 不变 | PASS |
| `test_preview_preserves_leading_trailing_whitespace_and_newlines` | 原简介首尾空白、内部换行逐字节保留，不用 `.strip()` 后丢失内容 | PASS |
| `test_preview_empty_summary_keeps_tag_line` | 原简介为空时只留标签行，无多余空行 | PASS |
| `test_preview_full_retain_when_no_candidate` | 无候选时简介与原简介一致，不追加空标签行 | PASS |
| `test_old_version_tags_not_attached_to_current_book` | 多文件/多版本：未经过版本核对，旧版文件名标签不自动挂到当前版 | PASS |

**括号覆盖核对**：测试 9 种括号模式与 NCM1 `identify.BRACKETS`（L19–L34）逐一对齐，无遗漏；此前稿「11 种括号」系误写，实测为 9 种（见 §1.4.1）。

**测试结果（本轮补证，Linux 云主机 vm）**：

- 隔离测试 **10 passed**；定向回归 **108 passed**（writer/ingest/database/schema/归档后端子集 + 本批隔离用例）；全量回归 **1461 passed, 2 skipped, 0 failed**（复核前 Linux 基线 1458 passed + 本轮新增 3 例；2 skipped 为 Windows 专用用例）。104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败。
- **Windows（KEFIRA 本地 PC，2026-12-26 补测，历史结果保留不改写）**：固定基线 `ae27250`，本地 clone 副本；当时 A26 隔离测试 **7 passed**，writer/ingest/database/schema/归档后端子集合计 **202 passed**；整体 **209 passed, 2 failed, 1 warning**。2 个 failed 为符号链接特权 `OSError WinError 1314`（无 `SeCreateSymbolicLinkPrivilege`，需管理员/开发者模式），setup 阶段建链失败、非业务断言失败、非本批代码回归；1 warning 为 zipfile 重复名夹具告警。明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。
- **未覆盖**：Windows 侧未装 PySide6，Qt/UI/D6-D 独立进程组与 base 全量未在 Windows 复跑；Linux 全量结果仅对 Linux 环境负责，不用 Linux 结果冒充 Windows 通过。

**版本与基线口径（§4 核对）**：

- Windows 补测在 `ae27250ec787d229073ef188bf747f6cd836bda9` 上执行；最终交付收口为 `fca9cdcbb37c01081516bb4c3574fcfed3ad799b`。两笔之间为文档收口/台账提交，**被测业务源码与测试文件在 `ae27250` → `fca9cdc` 之间 blob 一致**（映射表、矩阵文档未变）；本轮补证在 `fca9cdc` 之上继续，测试文件为本轮修改后版本。
- Windows 的 2 个权限失败继续记为环境限制、非回归，不改成 PASS；真实库/归档/备份不可达的限制保留，隔离结果不冒充真实恢复率。

环境：Linux 为 Debian/Ubuntu x86_64 / Python 3.12.11 / pytest 9.2.0；Windows 为 Windows-11 10.0.22000 AMD64 / Python 3.13.16 / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 未安装；均 `QT_QPA_PLATFORM=offscreen`、`PYTHONPATH=src`。

---

## 8. 未验证假设与后续待核实清单

| # | 事项 | 当前状态 | 待办 |
| --- | --- | --- | --- |
| 1 | 真实库中 `original_name` 完整留存率 | 【未验证假设】 | 取得只读访问后全量统计 |
| 2 | 归档 ZIP 内条目名是否保留旧名、保留比例 | 【未验证假设】 | 只读解压抽样核对 |
| 3 | 历史备份快照是否存在、是否含旧标题/旧名 | 【未验证假设】 | 定位备份目录并核对可用性 |
| 4 | CP 向/H1/缓读/高效文/重填文 的真实出现频次与含义 | 【未验证假设】 | 实测 + 必要时补词表，人工定性 |
| 5 | 多来源标签冲突的实际比例与类型 | 【未验证假设】 | 只读比对后分类 |
| 6 | 一本多文件/多版本的标签错挂风险 | 【源码推断】 | 按版本身份核对链路设计时验证 |

---

## 9. 边界声明

- 本轮未修改任何书籍标题、作者、简介或文件名；未回填标签；未移动/重命名/删除/覆盖任何文件；未执行批量更新或自动修复；未操作云端；未改动 NCM1 资料。
- 未实施：旧资料重扫、清洗预览写回、单本/批量清洗、原始内容保护恢复的生产链路（对应 A25 C2–C5）；未做简介重抽、书尾垃圾行、命名清理、byline/titleclean。
- 不削弱既有授权、审计、fail-closed 与写入保护。

**本批到此停止；等待 ChatGPT 独立复核本调查报告与源码证据。** 复核通过后，再决定标签提取、预览、人工确认与回填的后续批次；在此之前不启动回填开发。

---

## 10. A26-R1：生产只读候选提取、书籍关联与只读预览（本轮实施记录）

> 本节承接 §6 实施方案第 1–4 步；R1 只落地**生产只读**服务与预览对象，**不执行任何回填**。历史调查结论（§1.4、§3、§7）保持不变，本节单独标注 R1 的已实现 / 未实现 / 未验证边界。

### 10.1 基线与固定参考

| 项 | 值 |
| --- | --- |
| NCM2 开工基线 HEAD | `d91b14f8e119fcbc21f4fe1345712a6fe2ef18b8`（= `origin/main`，0 ahead / 0 behind，工作区干净） |
| NCM1 固定参考 SHA | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（括号定义、词表口径来源，固定不漂移） |
| 性质 | 生产只读候选提取 + 书籍关联 + 只读预览；不写库、不调 Writer 确认写回 / 撤销、不连正式库 / 云端 |

### 10.2 生产落点（源码证实）

- `src/ncm2/library/tag_recovery_service.py`（新增）：
  - 纯函数：`classify_lexicon(token)`（词表分桶）、`extract_candidates(original_name)`（括号抽取）、`build_preview_summary(existing_summary, tags)`（预览简介拼装）。
  - 服务类 `TagRecoveryService(db)`：`preview_batch(book_ids=None)`（单本 / 批次只读预览）、`preview_for_book(book_id)`（单本预览）；内部 `_current_version` / `_resolve_version` / `_matches` 做版本身份核对。
- `src/ncm2/library/models.py`（追加）：A26-R1 只读数据结构 `TagCandidate` / `TagRecoveryPreview` / `TagRecoveryBatchResult`，及版本归属、词表分桶、复核状态、预览状态常量。
- `tests/test_tag_recovery_service.py`（新增）：装配真实 `Database` + 隔离 SQLite 夹具，直接调用上述生产服务（**非测试内模拟函数**）。

### 10.3 提取与归属规则（保守口径）

1. **括号覆盖 9 种**（对齐 NCM1 `identify.BRACKETS`）：（）、()、【】、[]、［］、〈〉、『』、「」、〔〕。**〈〉是标签括号，不是书名号**；书名号兜底只认《》，《》整体先移除，其内部括号不抽。
2. **来源证据**：候选仅来自 `BookFileRow.original_name`（导入时留存的原始文件名）；不凭题材、作者名或正文猜测标签。
3. **版本归属（先核对身份，再归属；指纹优先于路径，R1-R3 收口）**：
   - 双方 SHA256 均非空：**必须 SHA256 相同**才匹配；指纹不一致时即使 `source_path` 相同也判不匹配，路径不能覆盖明确的指纹冲突；
   - 至少一方 SHA256 缺失：才允许降级使用双方非空且完全相同的 `source_path` 匹配；
   - 匹配到当前版本留痕（`status=current`，`relation≠uncertain`）→ `current`；不匹配当前版时，再核对历史版本留痕（`status=historical`），匹配上才 `historical`；
   - 无当前版本留痕、`relation=uncertain`、指纹与路径都无法可靠匹配 → `unverified`，候选**不自动挂当前版**，交人工确认。
4. **词表分桶**：词表取值复制自 NCM1 `eaa36658 modules/rules.py DEFAULT_LEXICON`（version / status / quality 三类，子串包含、忽略大小写）；命中记录对应 category，未命中 `unclassified`。**所有候选 `review=manual`**，民间写法（CP 向 / H1 / 缓读 / 高效文 / 重填文等）不自动定性。
5. **歧义保守判定**：空括号丢弃；长度 > 24 标歧义；含句读 / 分隔标点（`。！？!?，,、；;：:…·`）标歧义；残留书名号标歧义。短字符串（如 H1）不因长度被排除。
6. **预览标签过滤（R1-R2 收口）**：`candidates` 明细保留全部候选（current / historical / unverified，含歧义项）及其来源文件、版本归属、歧义原因；**只有版本归属明确为 `current` 且非歧义的候选**才进入 `preview_tags`（去重保序），`proposed_summary` 仅由 `preview_tags` 拼装。historical / unverified / 歧义项一律不进入当前简介预览，避免 UI 把候选明细误当成确定恢复结果。
7. **预览拼装**：标签置简介首行（顿号分隔、去重保序），空一行后接原简介正文；**不做 `.strip()`**，首尾空白、内部换行、特殊字符逐字节保留；可进预览标签为空时，拟恢复简介保持原简介不变。预览只生成字符串，不落库。
8. **批次隔离**：逐本独立预览；单本异常记入该本 `status=error`，不拖垮整批；不存在的书记 `not_found`；不把整批伪装成功。

### 10.4 已实现 / 未实现 / 未验证（务必区分）

| 类别 | 事项 |
| --- | --- |
| **本轮已实现（生产只读）** | 读真实 `BookFileRow.original_name` 的候选提取；关联真实 `book_id` / `file_id` 并保留来源文件名与版本归属；9 种括号正反例；《》内括号排除、独立〈〉保留；词表命中 / 未命中分桶；单本与批次只读预览；预览对象区分 `candidates`（全部明细）与 `preview_tags`（仅 current 且非歧义、可进入当前简介）；历史版 / 待核实 / 歧义候选留明细但不进拟恢复简介；批次逐本隔离 |
| **R2 已实现（只读预览 UI，仍不写回）** | 桌面只读预览页 `TagRecoveryPage`：单本查看与批次浏览；展示原书名 / 作者 / 原简介 / 拟恢复标签 / 拟恢复简介；候选明细展示原始文件名、文件来源、`file_id`、版本归属、分类、歧义原因、人工确认状态；明确分桶当前版可预览 / 历史版 / 待核实 / 歧义；当前版非歧义候选可在内存中勾选排除并即时重算预览；批次逐本处理、单本异常隔离；页面醒目标注“尚未写入资料库”；勾选 / 排除仅在内存形成预览选择，不写库、不调 Writer |
| **本轮未实现（不在 R1/R2 范围）** | 受控回填（只写 summary 首行）；Writer 确认写回与撤销调用；人工确认提交后的写回界面；归档旧名 / 历史备份来源接入；词表自动定性（民间写法仍一律人工确认）；重复回填识别与堆叠防护 |
| **未验证（本环境不可达）** | 真实库 `original_name` 留存率与各类标签真实数量 / 命中率；归档 ZIP 条目名、历史备份可用性；多来源冲突实际比例；多版本错挂实际风险。以上均为【未验证假设】，隔离夹具结果不代表真实旧库恢复率 |

### 10.5 测试证据边界（R1）

文件：`tests/test_tag_recovery_service.py`，临时 SQLite + 虚构夹具，**21 例**，直接装配真实 `Database` 调用生产服务 `TagRecoveryService`。
R2 追加 `tests/test_tag_recovery_ui.py`，临时 SQLite + 同一套隔离夹具，装配**真实生产服务** `TagRecoveryService` 与**真实 UI 页面** `TagRecoveryPage`（非测试内模拟服务 / 模拟页面），**12 例**。

**证据边界【生产服务隔离测试】**：用例在隔离夹具上验证生产服务的提取、关联、版本归属、预览拼装与只读不变量；**不连接正式 NCM1/NCM2 资料库、正式资料目录或云端**，不代表真实资料的恢复率，也不代表回填 / 撤销链路已接通。

| 覆盖方向 | 要点 |
| --- | --- |
| 9 种括号正反例 | 9 种成对括号各抽一标签；《》内括号排除、独立〈〉保留；《》内〈〉反例不抽 |
| 歧义与标点 | 超长、句末 / 分隔标点、普通逗号顿号均标歧义；空括号丢弃；嵌套括号剥壳去重；同文件重复标签去重 |
| 词表分桶 | 词表命中分 status / quality；民间写法全落 `unclassified` 且人工确认 |
| 缺名 / 不完整名 | 缺 `original_name`、空名、纯文本无括号、残缺括号不臆造、不崩 |
| 多文件 / 多版本归属 | 当前版 / 历史版 / 待核实归属；无留痕、uncertain、指纹路径都不匹配均 `unverified`；历史版与待核实候选留明细、不进当前预览 |
| 指纹 / 路径冲突匹配（R1-R3） | 双方 SHA 相同、路径不同按内容指纹归 current；路径相同但 SHA 不同（current / historical 均如此）判指纹冲突、归 `unverified`，不误判 historical；一方 SHA 缺失、路径相同降级路径匹配；双方 SHA 缺失、路径不同 `unverified` |
| 预览标签过滤（R1-R2） | 仅 current 且非歧义进入 `preview_tags`；历史版 H1/重填文、待核实缓读 / 高效文 / CP向、当前版歧义项均不进 `proposed_summary`；当前版无候选、历史版有候选时简介保持原简介不变；当前 / 历史同标签不改变当前版归属 |
| 多来源冲突 / 关联 | 两来源文件分别保留 `file_id` 与原文件名；候选 `book_id` 正确、不错配其他书；跨文件同标签去重、来源明细保留 |
| 简介保留 | 原简介为空 / 首尾空格 / 连续换行 / 特殊字符逐字节保留；预览前后库内 `title/author/summary/tags` 不变 |
| 批次容错 | 不存在的书 `not_found`；单本异常 `error`，其余条目照常；批次预览后无 `MetadataOpRecord` 新增 |
| R2 只读预览 UI | 单本 / 批次浏览；当前版可预览与历史版 / 待核实 / 歧义分桶；明细 file_id / 原始文件名 / 版本归属 / 来源 / 确认状态正确；内存排除当前版候选后预览回到原简介、重新勾选恢复；历史版独有标签保持原简介；原简介首尾空格 / 连续换行 / 特殊字符逐字节保留；预览前后库内 `title/author/summary/tags` 与 `MetadataOpRecord` 不变；页面不持有 Writer / 撤销入口；主窗口注入服务才挂导航、未注入隐藏；单本异常兜底不崩 |

**测试结果（Linux 云主机 vm，R4-R1 收口口径）**：R1 服务层定向 **21 passed**；R3 回填 / 撤销编排定向 **37 passed**；R2/R2-R1/R2-R2/R4/R4-R1 UI 定向 **45 passed**（R2 基线 12 + R2-R1 新增 6 + R2-R2 新增 2 + R4 新增 15 + R4-R1 新增 10）；服务 + UI + 回填编排合计定向 **103 passed**（另历史调查批次 10 例自包含模拟，与生产链路分开）；全量回归复跑 **1564 passed, 2 skipped, 0 failed**（2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败）。本轮全量首次出现 1 个调度器并发时序用例 `test_scheduler.py::test_concurrent_limit_one` 失败（3.0s 等待阈值内未进入 succeeded）；本轮 diff 未触碰 `src/ncm2/db`、`src/ncm2/tasks`、scheduler 任何代码，在基线 `711e156` 独立 worktree 单跑该用例 3 次均通过，清陈旧 `__pycache__` 后整组复跑 9 passed，判定为环境负载下的偶发时序抖动，非本轮业务改动引入；复跑全量 **0 failed**。环境：Debian/Ubuntu x86_64 / Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.10，`QT_QPA_PLATFORM=offscreen`、`PYTHONPATH=src`。

**Windows**：R1 生产服务、R2 预览 UI 与 R3 回填 / 撤销编排测试本轮**均未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 结果冒充 Windows 通过。历史 Windows 记录（`stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`，调查批次）保留不改写。

### 10.6 R1-R2 复核修复：版本归属过滤

独立复核发现 R1 首版 `preview_for_book()` 汇总首行标签时未过滤版本归属，导致 historical / unverified 候选也进入 `proposed_summary`。R1-R2 收口：

- `TagRecoveryPreview` 新增 `preview_tags` 字段，与 `candidates`（全部明细）明确区分；`proposed_summary` 仅由 `preview_tags` 拼装。
- 进入预览的条件收紧为：`version == current` **且** `ambiguous == False`；historical / unverified / 歧义项只留明细、带版本归属与歧义原因，不自动提升为确定标签。
- 未放宽版本身份判断；重复候选继续保留来源明细，当前预览标签去重保序。
- 回归用例覆盖：b1 仅当前版瓶邪进预览、历史版 H1/重填文不进；b2 缓读、b3 高效文、b5 CP向（unverified）不进；b4 当前 / 历史同标签不改归属；b6 当前版无候选、历史版有候选时简介不变；b7 当前版歧义项留明细不进预览。

### 10.7 R1-R3 复核修复：SHA 与路径冲突口径

独立复核发现 `_matches()` 原逻辑为 SHA 相同 **OR** 路径相同，存在同一路径文件被替换、SHA 已变化时仍被误判为同一版本的问题。R1-R3 收口：

- 双方 SHA256 均非空时，以 SHA256 为准：必须相同才匹配；指纹不一致，即使 `source_path` 相同也判不匹配，路径不能覆盖明确的指纹冲突。
- 仅当至少一方 SHA256 缺失时，才降级到双方非空且完全相同的 `source_path` 匹配；指纹与路径都无法可靠匹配时归 `unverified`，不放宽现有核验标准。
- 回归用例：b8 current 路径同 / SHA 不同 → unverified；b9 historical 路径同 / SHA 不同 → 不误判 historical、归 unverified；b10 一方缺 SHA、路径同 → 降级路径匹配归 current；b11 双方缺 SHA、路径不同 → unverified；既有历史版隔离、歧义过滤、简介保留用例继续通过。

### 10.8 R1-R3 边界声明

- 本轮未修改任何真实书籍标题、作者、简介、标签或文件名；未执行回填、批量更新或自动修复；未调用 Writer 确认写回 / 撤销；未连接正式库 / 正式资料目录 / 云端；未上传、下载、删除、覆盖或迁移任何对象；未改动既有授权、审计、fail-closed 与写入保护；未启动 A25 广告 C2。
- R1-R3 到此停止，等待 ChatGPT 独立复核；复核通过前不开发人工确认写回、受控回填或 UI，不启动广告 C2，不扩大范围。

### 10.9 R2 只读预览 UI 与人工确认流程（先只读，不写回）

R1-R3 生产只读候选提取 / 关联 / 版本隔离 / 预览服务已通过独立复核并关闭，R2 在此之上接入桌面只读预览层。

**生产落点（源码证实）**
- `src/ncm2/ui/pages/tag_recovery_page.py`（新增）：`TagRecoveryPage`，构造注入真实 `TagRecoveryService` 与可选展示控制器；左侧批次书目列表 + 右侧详情；候选明细表格 + 原简介只读区 + 拟恢复简介只读区。
- `src/ncm2/ui/pages/__init__.py`：导出 `TagRecoveryPage`。
- `src/ncm2/ui/main_window.py`：新增可选注入参数 `tag_recovery_service`；导航项“标签恢复”，服务未装配时条件隐藏；页面加入栈并纳入隐私模式刷新遍历。
- `src/ncm2/ui/app.py`：用隔离库 `db` 构造 `TagRecoveryService(db)` 并传入主窗口。

**UI 口径（保守只读）**
- 进入当前简介预览的候选仍由服务层口径决定：`version == current` 且 `ambiguous == False`；历史版 / 待核实 / 歧义候选只在明细展示，勾选框禁用，不可进入当前简介。
- 页面勾选 / 排除只在内存中形成本页预览选择；排除当前版候选后复用 `build_preview_summary` 在内存重算拟恢复简介，不落库；被排除标签不出现在该本最终预览。
- 原简介逐字节保留；书名、作者、`tags` 全程不动；“确认候选”仅代表确认预览内容，页面不持有 Writer / 撤销入口，醒目标注“尚未写入资料库”。
- 批次逐本独立展示候选与风险；单本异常记入该本条目并兜底，不用批次整体成功掩盖单本失败。

**R2 未实现 / 未验证**
- 未实现：受控回填写回、Writer 确认写回与撤销、人工确认提交后的落库界面、归档旧名 / 历史备份来源接入、词表自动定性（民间写法仍一律人工确认）。
- 未验证：真实库 `original_name` 留存率与各类标签真实数量 / 命中率；归档 ZIP 条目名、历史备份可用性；以上为【未验证假设】，隔离夹具结果不代表真实旧库恢复率。

**R2 边界声明**
- 未连接正式库 / 正式资料目录 / 云端；未修改任何真实书籍标题、作者、简介、标签或文件名；未执行回填 / 批量更新；未调用 Writer 写回或撤销；未改动既有授权、审计、fail-closed 与写入保护；未开发回填 / 确认写回 UI；未启动 A25 广告 C2。
- R2 到此停止，等待 ChatGPT 独立复核；复核通过前不开发回填链路、不接归档旧名 / 备份来源，不扩大范围。

### 10.10 R2-R1 复核修复：预览页隐私脱敏与勾选显示同步

独立复核对 R2 预览页给出暂不通过，定位三处展示层缺陷；本轮只修这三处，不扩大功能范围。

**复核发现与收口**
- 原简介未脱敏：`_render_detail()` 直接把 `entry.original_summary` 平铺到原简介视图，未走现有 `_mask()`。收口后原简介展示文本经 `_mask()`；内存条目与库内原简介保持原样，脱敏不反写业务对象。
- 拟恢复简介未脱敏：原先由 `build_preview_summary` 拼接后直出。收口后先在内存生成完整原始预览串，再对**最终展示字符串**应用 `_mask()`；隐私关闭时保持原拼接结果、原简介部分逐字节保留，隐私开启时原简介与标签均遵守脱敏规则。
- 勾选后“拟恢复标签”文字不同步：`_toggle_candidate()` 原先只刷新拟恢复简介视图，漏刷标签列表。收口后抽出统一辅助 `_refresh_preview_views(entry)`：标签列表与拟恢复简介同源刷新，勾选 / 取消勾选两处同时增删；隐私开启时标签列表一并脱敏。
- 脱敏复用项目现有 `redact_extended` 与 `PresentationController` 真实行为，未自造测试专用脱敏规则；`_entries`、候选对象与预览计算结果仍保留原始内容，脱敏文本不回写内存业务对象或数据库。
- 既有约束保持不变：历史版 / 待核实 / 歧义候选仍不可勾选、不进入当前预览；未放宽版本身份判断。

**回归用例（真实 `TagRecoveryService` + 真实 `TagRecoveryPage` + 隔离 SQLite，无测试内模拟服务）**
- 隐私关闭：原简介原样展示，空格 / 换行 / 特殊字符不丢；拟恢复简介保持原始拼接结果。
- 隐私开启：原简介、拟恢复简介中的原简介与标签均经脱敏，明文不进入视图；内存条目与 `active_tags_for` / `preview_summary_for` 仍为原始结果。
- 隐私开启后切回关闭：展示恢复为原始完整内容。
- 隐私开关切换前后：库内 `title / author / summary / tags` 与 `MetadataOpRecord` 计数不变。
- 勾选 / 取消勾选后：拟恢复标签文字与拟恢复简介保持一致；取消后简介回到原简介，重新勾选后两处同时恢复。
- 历史版 / 待核实 / 歧义候选仍不可勾选、不进预览（沿用 R2 既有断言）。

**R2-R1 边界声明**
- 未调用 Writer 写回或撤销；未新增数据库字段或持久化预览选择；勾选状态未保存到文件 / 数据库 / 任务记录；未改动 R1 已通过的候选提取、版本归属、指纹匹配规则；未接归档旧名或备份快照来源；未进行真实资料回填，未连接正式数据库 / 正式资料目录 / 云端；未开发预览 UI 之外的回填 / 确认写回 UI；未启动 A25 广告 C2；未顺手重构无关页面或安全模块。
- R2-R1 到此停止，等待 ChatGPT 独立复核；不自行宣布 A26-R2 关闭，不启动下一批。

### 10.11 R2-R2 复核修复：清空操作的信息残留

独立复核对 R2 预览页给出暂不通过，定位“清空”按钮未清掉书名、作者、拟恢复标签三个展示控件；本轮只修这一处残留，不扩大范围。

**复核发现与收口**
- `_clear()` 原先只清了候选表、资料列表、原简介、拟恢复简介、统计与状态，未清 `title_label` / `author_label` / `proposed_tags_label`，导致清空后上一本资料的标题、作者、标签残留在界面。
- 收口后“清空”同时清空上述三个控件，并继续清空原简介、拟恢复简介、候选表、资料列表、统计信息、状态信息，以及 `_entries` / `_excluded` / `_current_id` 等页面内存状态；清空后不残留上一本的标题、作者、标签或简介。
- 清空不调用 Writer、不写数据库、不产生 `MetadataOpRecord`；隐私模式开启或关闭时清空结果一致。既有脱敏逻辑与勾选同步逻辑保持不变。

**回归用例（真实 `TagRecoveryService` + 真实 `TagRecoveryPage` + 隔离 SQLite，无测试内模拟服务）**
- 加载含书名 / 作者 / 简介 / 候选标签的 b1，确认各控件已有内容后，通过实际“清空”按钮点击触发（非直接调用内部 `_clear()`）；断言书名、作者、拟恢复标签、原简介、拟恢复简介、候选表、资料列表、统计、状态全部清空，`_entries` / `_excluded` 清空、`_current_id` 为 None。
- 隐私关闭与隐私开启两种模式分别验证清空行为一致；清空前后库内 `title / author / summary / tags` 与 `MetadataOpRecord` 计数不变。

**R2-R2 边界声明**
- 未改动 R1 生产候选提取、版本归属、指纹匹配逻辑；未改动已通过的脱敏与勾选同步逻辑；未调用 Writer 写回或撤销；未做真实资料回填；未连接正式数据库 / 正式资料目录 / 云端；未启动 A25 广告 C2；未顺手重构无关页面。
- R2-R2 到此停止，等待 ChatGPT 独立复核；不自行宣布 A26-R2 关闭，不启动下一批。

### 10.12 R3 受控回填与撤销编排（服务层，先隔离验证）

R2 已通过独立复核并关闭。本轮在 R1 只读候选服务与 R2 只读预览 UI 之上，把“只读预览、人工选择”推进到受控回填与撤销编排。按交付范围决策，本轮**仅交付服务层编排 + 隔离 SQLite 测试**；R2 只读预览页暂不接回填 / 撤销按钮，UI 接线留后续批次。

**复用既有安全骨架（不另造平行写回体系）**
- `ProtectedOperationEntry`：授权核验、执行前审计意图持久化、模式 / 版本栅栏、批次上下文与许可分发；
- `MetadataGateway`：隔离库事务内写入、乐观并发快照核验、字段白名单兜底、before / after 快照留痕与撤销冲突检测；
- `MetadataOpRecord`：前后快照、可撤销标记、撤销动作本身留痕；
- `LibraryWriter`：通用受控撤销、操作记录查询与兼容许可签发；
- `TagRecoveryService`：写入前二次只读核对（版本归属、允许候选、原简介快照）；`build_preview_summary`：标签置首行、原简介逐字节保留（不 `strip`）。

**生产落点（源码证实）**
- `src/ncm2/library/tag_recovery_writer.py`（新增）：`TagRecoveryWriter`，单本 / 批量回填编排、二次核对、重复去重、撤销委托与记录查询。
- `src/ncm2/library/models.py`：追加操作类型常量 `OP_TAG_RECOVERY = "tag_recovery"`。
- `tests/test_tag_recovery_writer.py`（新增）：隔离 SQLite + 虚构夹具，调用真实生产链路，无测试内模拟函数冒充生产写回。

**回填规则（保守受控）**
- 恢复标签置简介首行；原简介正文逐字节保留；只改 `summary` 一个字段，不改 `title / author / tags / original_name` 及其他无关字段。
- 允许标签 = 预览允许集合 `preview_tags`（`version == current` 且非歧义）；历史版 / 待核实 / 歧义 / 未核实候选一律拒绝回填；用户排除（未勾选）的标签不进入回填集合。
- 写入前二次核对，任一不满足即拒绝该本、不自动覆盖：`book_id` 与文件关联仍有效；当前文件版本归属仍符合预览结果；原简介仍与预览快照一致；确认标签仍属允许回填候选；乐观并发快照无冲突（预览后被其他操作修改即拒绝）。
- 单本 / 批量：逐本独立记录成功 / 跳过 / 冲突 / 拒绝 / 失败；批量带已确认预览范围白名单（`scope`）闸门；部分成功不得显示为整批成功；批量失败不自动重试，避免重复写入。
- 撤销：复用通用受控撤销，仅恢复本次操作修改的简介；写入后简介又被其他操作修改时撤销拒绝覆盖并报冲突；不用整本旧记录覆盖当前记录；撤销动作本身留可靠记录。
- 编排层刻意**不走**通用 `LibraryWriter._normalize_draft` 的简介校验路径——该路径会对简介做 `strip`，剥掉原简介首尾空白；本层用纯函数拼装新简介后，以 `changes={"summary": new_summary}` 交统一入口分发，编排层不持有数据库会话做写操作。

**测试证据边界（R3）**：真实 Writer / entry / 网关 / 授权审计骨架 + 隔离 SQLite + 虚构夹具，覆盖任务书 15 条场景：单本正常回填、多本批量回填、排除项不写入、历史 / 待核实 / 歧义 / 未核实候选拒绝、原简介空值 / 普通文本 / 首尾空格 / 多段换行逐字节保留、书名作者及其他字段不变、重复执行不重复堆叠标签、预览后简介被改拒绝、预览后版本归属变化拒绝、单本失败不影响其他、写入成功可撤销、撤销遇后续修改拒绝覆盖、审计记录不可用拒绝危险写入、授权屏障未通过拒绝、写入与撤销前后记录完整一致。

**未实现 / 未验证**
- 未实现：R2 预览页回填 / 撤销按钮接线、人工确认提交后的落库界面、生产环境写入放行；归档旧名 / 历史备份快照来源接入；词表对民间写法自动定性（仍一律人工确认）。
- 未验证：真实库 `original_name` 留存率、各类标签真实数量 / 命中率；隔离夹具结果不代表真实旧库恢复率。

**R3 边界声明**
- 未连接正式旧库、正式资料目录、小蓝云盘或缤纷 S3；未执行任何真实资料回填或真实撤销；未解除现有生产授权屏障；隔离 SQLite 测试结果不宣称生产写入已获准；未为让 UI 按钮可用而绕过 Writer / 授权 / 审计机制；未接归档旧名 / 历史备份来源；未启动 A25 广告 C2；未顺手重构无关页面或安全模块。
- R3 到此停止，等待 ChatGPT 独立复核；复核通过前不自行宣布 A26 全部完成、不开发真实回填生产放行、不接归档旧名 / 备份来源，不启动下一批。


### 10.13 R3-R1 复核修复：单本回填强制绑定已确认预览快照

R3 服务层编排已接通，但独立复核发现 `apply_recovery()` 的 `expected_summary` / `expected_updated_at` 均允许缺省为 `None`，缺省时只在不为 `None` 时才比对，等于允许调用者不带任何预览快照直接回填，无法强制保证回填对应用户实际确认过的那次预览；且缺省时会回退到当前库快照，属于用当前内容冒充预览快照。本轮只修这一处，不扩大范围、不接 UI。

**修复落点（源码证实）**
- `src/ncm2/library/models.py`：追加冻结数据类 `RecoverySnapshot(book_id, original_summary, updated_at, allowed_tags)`，承载一次已确认预览的稳定快照。
- `src/ncm2/library/tag_recovery_writer.py`：
  - `prepare()` 仍返回只读预览；新增 `capture(preview)` 由本次预览构造快照，调用方先 `prepare` 再 `capture`，随回填一并传入；业务层不得用当前库内容反推冒充快照，也不得重新预览后把新当前状态当作此前确认过的预览。
  - `apply_recovery(..., snapshot=...)`：快照要素 fail-closed 校验——`snapshot` 缺失、`book_id` 与目标不一致、`original_summary` 为 `None`、`updated_at` 为空或 ISO 格式无效，一律拒绝回填、不留痕；不回退用当前数据库内容作为预览快照。
  - 比对以快照为准：当前简介与快照原简介完全一致、当前 `updated_at` 与快照一致；候选仍属 `current` 且非歧义；所选标签同时落在实时允许集合与快照允许集合内。任一不一致拒绝写入并要求重新预览、重新确认。事务内原有 `expected_updated_at` 乐观并发检查保留（`snapshot.updated_at` 透传网关），未弱化。
  - 重复执行去重短路（所选标签已在简介首行）先于快照冲突比对：该短路不产生任何变更，避免幂等重提被误判为冲突；非法标签已在允许集合校验环节被拒，不会借此放行。
  - 批量 `apply_batch(..., scope=...)`：白名单闸门保留不削弱；`scope` 每本条目为 `RecoverySnapshot`，同时绑定预览时原简介、`updated_at`、`book_id` 与当时允许候选集合；不能只验证 `book_id` 在 scope 中。缺简介 / 时间快照的条目在单本核对环节独立拒绝，其他本结果独立。

**测试（隔离 SQLite + 虚构夹具，真实生产 Writer / Service / LibraryWriter / ProtectedOperationEntry / MetadataGateway）**：快照缺失拒绝、缺原简介快照拒绝、缺更新时间快照拒绝、两者都缺拒绝、快照时间格式无效拒绝、快照 book_id 不一致拒绝、预览后简介被改拒绝、预览后 `updated_at` 变化拒绝、预览后版本归属变化拒绝、批量缺某本简介快照时该本拒绝且其余独立、拒绝路径不产生目标资料写入也不伪造 `MetadataOpRecord`；既有单本正常回填 / 撤销 / 重复执行 / 去重 / 身份字段保留 / 空简介 / 首尾空格换行等用例同步改为先 `prepare` 取快照、再携带同一份快照执行。

**R3-R1 边界声明**
- 未改动已通过的简介拼接与逐字节保留逻辑、历史版 / 待核实 / 歧义候选拒绝规则；未绕过 `ProtectedOperationEntry` / `MetadataGateway`，未放宽授权或审计要求；未接 UI、未在 R2 页面加回填按钮；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未启动广告 C2。
- 本轮没有任何真实资料写回；隔离 SQLite 结果不宣称生产写入已获准。R3-R1 到此停止，等待 ChatGPT 独立复核，不自行宣布 R3 通过，不启动下一批。


### 10.14 R3-R2 复核修复：预览与 RecoverySnapshot 捕获时序一致

R3-R1 已强制回填绑定预览快照，但独立复核发现 `capture(preview)` 取更新时间的时机不正确：`TagRecoveryPreview` 本身不带 `updated_at`，`capture` 又单独查库取时间，预览与快照不是同一时刻的数据——预览后资料被改、`updated_at` 已变时，`capture(old_preview)` 会把旧预览的简介 / 标签与新时间拼成快照，可能误判用户确认过修改后的资料。本轮只修这一时序问题，不扩大范围、不接 UI。

**修复落点（源码证实）**
- `src/ncm2/library/models.py`：`TagRecoveryPreview` 增加 `updated_at` 字段（ISO 串，缺省 `None`），与 `original_summary` / `preview_tags` 同属一份只读预览。
- `src/ncm2/library/tag_recovery_service.py`：`preview_for_book()` 在读取 `BookRow` 的**同一数据库会话**内取 `row.updated_at` 转 ISO 串，随 `original_summary` / `preview_tags` 一并进入预览结果；不在预览完成后再单独查库补填，也不用当前时间或调用时库时间冒充预览时间。`NOT_FOUND` / `ERROR` 分支不带更新时间。
- `src/ncm2/library/tag_recovery_writer.py`：`capture(preview)` 只从传入预览对象构造 `RecoverySnapshot`，`updated_at` 来自预览自身携带的预览时更新时间，不再重新查库；预览状态非成功、资料 ID 无效或缺少更新时间时返回 `None`，不生成可用于回填的有效快照；`book_id` / `original_summary` / `allowed_tags` / `updated_at` 全部来自同一份预览对象，不允许部分字段来自预览、部分来自当前库。

**回填二次校验保留**：`apply_recovery()` 继续核对当前简介与快照原简介一致、当前 `updated_at` 与快照一致、候选仍属 `current` 且非歧义、所选标签同时落在实时与快照允许集合；`MetadataGateway` 事务内 `expected_updated_at` 乐观并发检查仍然有效，未为适配新模型放宽任何拒绝条件。批量 `apply_batch()` 每本使用各自预览生成的快照，不在批量预览结束后统一读库时间补齐。

**测试（隔离 SQLite + 虚构夹具，真实 Service / Writer / LibraryWriter / Entry / MetadataGateway）**：正常预览 `updated_at` 与库记录一致；预览后库内时间变化、`capture(old_preview)` 保留旧时间；旧快照交回填被拒；只改其他字段并推进时间（简介未变）旧预览回填仍被拒；`capture` 不访问数据库（桩替换 `db.session` 即抛错）；预览失败 / 缺更新时间不生成有效快照；完整 prepare→capture→apply 流程成功；批量各本时间来自各自预览不交叉；既有简介逐字节保留、历史版 / 歧义 / 撤销冲突 / 审计失败 / 授权失败用例全部保留。

**R3-R2 边界声明**
- 未改动已通过的标签提取、版本归属、指纹匹配规则，未改动简介拼接与逐字节保留逻辑；未绕过 `ProtectedOperationEntry` / `MetadataGateway` / `LibraryWriter`，未放宽授权或审计；未接 UI、未加回填按钮；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未启动广告 C2。
- 本轮没有任何真实资料写回；隔离 SQLite 结果不宣称生产写入已获准。R3-R2 到此停止，等待 ChatGPT 独立复核，不自行宣布 R3 通过，不启动下一批。

### 10.15 R4：受控回填 / 撤销 UI 接入与受控操作界面

R3-R2 受控回填 / 撤销编排服务已通过复核，本轮把该服务接入既有只读预览页 `TagRecoveryPage`，使用户可在页面完成单本 / 批量标签选择、回填前差异预览、明确确认后受控回填、逐本结果查看、历史记录查看与符合条件者受控撤销；全程复用 R3 已通过的 `TagRecoveryWriter`，不另造平行写回体系。本轮只做 UI 接入与应用接线，不放宽生产授权屏障。

**接入落点（源码证实）**
- `src/ncm2/ui/pages/tag_recovery_page.py`：页面构造新增可选 `writer`（`on_recover_single` / `on_recover_batch` / `on_undo` 回调参数保留给未来生产入队，本轮不传回调、走 writer 直调分支，与既有 `RecordsPage` 未注入回调时同构）。新增回填按钮组（确认回填本 / 批量回填所选 / 刷新回填记录）、回填结果表（资料 / 状态 / 是否变更 / 原因说明）、历史回填记录表（时间 / 资料 / 变更摘要 / 状态 / 可撤销）与撤销按钮。
  - 快照绑定：单本回填与批量收集均由当前内存预览条目经 `writer.capture(entry)` 生成本次 `RecoverySnapshot`；快照字段全部来自用户当前看到的这份预览，确认之后不重新 `prepare` 替代已确认内容。批量每本使用各自预览生成的快照，不在批量预览结束后统一读库时间补齐。
  - 确认流程：回填前展示原简介与回填后完整差异，提示原简介逐字节保留、标签置于简介首行；取消确认不调用写回入口、不产生写入。批量逐本独立结果，成功 / 跳过 / 冲突 / 拒绝 / 失败分列，部分成功不显整批成功，失败不自动重试。
  - 撤销：记录区列出可撤销历史操作（时间、资料、修改前简介、状态、可撤销标记），撤销前展示将恢复的简介；撤销仅调用 `writer.undo(op_id)`，遇后续修改由 writer 拒绝覆盖并展示冲突原因，页面不直接改库。
  - 准入态：writer 未装配 / 准入不可用时回填与撤销按钮禁用并明确提示，不显示虚假成功；授权缺失、审计不可用、屏障未通过均由 writer 内部 entry 拒绝，UI 不绕过。清空、切换资料、刷新隐私状态时结果表 / 记录表 / 内存缓存同步清空，不残留旧资料内容；展示文本沿用既有 `_mask()` 脱敏，不反写业务对象或库内数据。
- `src/ncm2/ui/main_window.py`：主窗口构造新增 `tag_recovery_writer` 可选参数，传入 `TagRecoveryPage(writer=...)`；服务仍按是否注入条件挂导航。
- `src/ncm2/ui/app.py`：在 `TagRecoveryService` 之后构造 `TagRecoveryWriter(db, service, entry=entry, writer=self.writer, grant_service=grant_service)`，复用既有 entry / LibraryWriter / 授权骨架，随 `tag_recovery_writer` 传入主窗口。

**测试（隔离 SQLite + 虚构夹具，真实 `TagRecoveryPage` / `TagRecoveryWriter` / `TagRecoveryService` / `LibraryWriter` / `ProtectedOperationEntry`，非测试模拟）**：单本预览与标签选择；单本确认成功回填（身份字段不变）；取消确认不写库；预览后简介变化拒绝；预览后更新时间变化拒绝；批量各本使用独立快照；批量部分成功逐本独立展示、不伪装整批成功；批量失败不自动重试、失败本不留第二条记录；历史版 / 待核实 / 歧义候选不进入回填范围；隐私开关下结果与记录脱敏；成功回填后可撤销恢复原简介；撤销遇后续修改拒绝覆盖；授权缺失 UI 不绕过、不显示成功；审计失败 UI 不显示成功；清空 / 切换资料 / 刷新隐私后无残留。既有只读预览、历史版 / 待核实 / 歧义拒绝、撤销冲突、审计失败、授权失败用例全部保留。

**R4 边界声明**
- 未改动已通过的标签提取、版本归属、指纹匹配规则与简介拼接逐字节保留逻辑；未绕过 `ProtectedOperationEntry` / `MetadataGateway` / `LibraryWriter`，未放宽授权或审计要求；未在 UI 层直连数据库写入；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未解除生产授权屏障；隔离 SQLite 结果不冒充生产写入获准；未接归档旧名 / 历史备份来源；未启动广告 C2。
- 本轮没有任何真实资料写回。R4 到此停止，等待 ChatGPT 独立复核，不自行宣布 A26 全部完成、不开发真实回填生产放行、不启动下一批。

### 10.16 R4-R1 复核修复：受控回填 / 撤销界面准入不可用状态 fail-closed

R4 接入后独立复核发现：`tag_recovery_page.py` 的 `_apply_action_states()` 把 `ENTRY_UNAVAILABLE`（准入闸门未装配）与准入允许一并视为可操作（`state == ENTRY_UNAVAILABLE or is_entry_enabled(state)`），导致闸门未装配时回填 / 撤销按钮仍可进入操作流程。Writer 执行层虽仍会拒绝未授权操作，但 UI 不应把明知准入不可用的入口开放给用户。本轮只修这一准入状态判定，不扩展功能、不重做 R3 服务层。

**修复落点（源码证实）**
- `src/ncm2/ui/pages/tag_recovery_page.py`：新增 `_action_allowed()`，仅当 Writer 已装配且准入状态明确为 `enabled` 才放行；`unavailable`（闸门未装配）/ `disabled`（受控或决策不可取得）/ `hidden`（拒绝）一律不可操作。`_apply_action_states()` 按该判定启用 / 禁用按钮，`hidden` 按既有规则隐藏入口，其余不可用态可见但禁用，并给出对应只读提示；`entry_state` 调用包异常兜底为 `disabled`，上下文异常不按允许处理。三个处理函数（单本回填 / 批量回填 / 撤销）保留执行前检查：除 Writer 未装配判断外，再经 `_action_allowed()` 复核准入，不能只依赖按钮 enabled 状态；不可用时直接提示并返回，不调用写回入口。
- 未改动 `ProtectedOperationEntry`、审计、许可、锁、模式栅栏、`MetadataGateway`、`LibraryWriter` 既有安全机制；未将 `unavailable` 转换为 `enabled`，未通过 `isolated_test` / `legacy` 或其他方式绕过准入；预览提取、版本归属、快照捕获、简介拼接、回填、撤销业务逻辑保持不变。

**测试（隔离 SQLite + 真实 Page / Writer / Service / Entry，桩闸门仅提供准入结论）**：Writer 未装配三按钮禁用；Writer 已装配但闸门未装配（unavailable）三按钮禁用；准入决策不可取得（gate 返回 None）三按钮禁用；准入明确拒绝（DENIED → hidden）入口隐藏且禁用；受控不放行（RESTRICTED）可见但禁用；准入明确允许且 Writer 装配才启用；直接调用处理函数在 unavailable / denied 态均不写库、不留痕；隐私切换与页面刷新后按钮态保持正确。既有成功回填、撤销、授权失败、审计失败用例保留（授权 / 审计用例注入允许桩闸门放行 UI，再由 Writer 执行层拒绝）。

**R4-R1 边界声明**
- 未连接正式数据库 / 正式资料目录 / 云端，未执行真实资料回填或撤销，未解除生产授权屏障；隔离 SQLite 结果不冒充生产写入获准；未启动广告 C2。
- 本轮没有任何真实资料写回。R4-R1 到此停止，等待 ChatGPT 独立复核，不自行宣布 A26 完成，不启动下一批。

### 10.17 R5：归档旧名与历史备份来源专项调查（只读，未实施接入）

> 基线 `a62c26a2e051410196aebd38924e809df77dc880`。本轮只做只读源码 / 台账梳理与接入规划，**不新增业务代码、不改动 R3/R4 已通过的回填与撤销逻辑**；不扫描、不读取用户真实归档文件，不连接正式库 / 目录 / 云端。

#### 10.17.1 调查目的

现有历史标签恢复只依赖 `book_files.original_name`（R1/R2 已接入只读预览，R3/R4 受控回填与撤销已通过复核）。本轮补充评估另外两类证据是否仍存在、能否回连到当前资料、能否补充恢复被标题规范化剥离的括号标签：

1. **本地归档 ZIP** 保留的旧条目名、原始文件名及包内索引；
2. **NCM1 历史数据库备份**（规范化前的库快照、旧版索引 JSON）及其关联记录。

#### 10.17.2 已确认存在的证据来源（源码 / 台账证实，非真实数据）

| # | 来源 | NCM2 / NCM1 落点（源码证实） | 留存内容 | 证据等级 |
| --- | --- | --- | --- | --- |
| A | 当前库原始文件名 | NCM2 `BookFileRow.original_name`（`library/orm.py` L145）；入库链路 `ingest/service.py` L182/L225/L444/L485 落 `original_name=path.name` | 导入时留存的原始文件名，含全部括号前缀；R1 已接入候选提取 | 【源码证实】 |
| B | 当前库文件指纹与版本留痕 | NCM2 `BookFileRow.sha256/size/source_path`（L143–144）、`BookVersionRow`（`orm.py` L489–507，唯一约束 `(book_id, sha256, size)`）、`ArchiveEntryRow`（L164–177，`source_sha256/archive_sha256/archive_path/parent_entry_id/version_id`） | 跨版本、跨来源回连的内容指纹与版本链 | 【源码证实】 |
| C | NCM1 归档包内索引（真源） | NCM1 `archiver.py` L976–986：包内索引条目存 `book_id/title/author/completion/category/letter/archive/files`；`files[*]` 存 `file_id/inner_name/size/sha256/format/is_current/content_kind`（L963–973）；L1305 明确包内索引与包内文件是同一次原子写落盘，**包内索引是唯一真源** | 归档 ZIP 内条目名 `inner_name`、文件指纹、版本归属标记 | 【源码证实】（快照口径；真实包未解压核对） |
| D | NCM1 归档外部索引缓存 | NCM1 `archive_index.json`，由包内索引重建（`archiver.py` `rebuild_index` L1302 起）；**外部 JSON 只是快查缓存，丢失可由包内索引重建** | 快查用 title/author/inner_name 副本，非身份真源 | 【源码证实】 |
| E | NCM1 整库软件数据备份 | NCM1 `sysbackup.py` L18–56：`sqlite3 backup` 只读复制 `library.db` 到 staging，连同 `rules.json/imported.json/config.json` 打包 `software_backup_<stamp>.zip` | 备份时点 books/book_files/file_locations/candidates/changes 等全字段快照；**不含 Library 正文文件** | 【源码证实】 |
| F | NCM1 标题规范化前备份 | 交接文档 L26/L35：标题/作者批量规范化前另存 `library-*-before-title.db` 与 `archive_index-before-title-*.json` | 规范化前的旧标题 / 旧名快照（可能仍含被剥标签的旧标题） | 【交接记录】（文件本身本环境不可达） |

#### 10.17.3 当前无法访问或无法确认的来源

仓库内全量检索结论（与 §1.3 一致并复核）：**无任何 `*.db / *.sqlite / *.sqlite3`、无 `archive_index.json`、无 `*before-*` 备份快照、无正式归档 ZIP 库**；`samples/` 仅为导入夹具。

| 来源 | 可达性 | 缺什么证据 | 结论 |
| --- | --- | --- | --- |
| NCM1 正式运行库 `library.db` | 不可达（本机 `F:\NCM\data`，不入库） | 只读副本或只读只读访问 | 当前无法读取真实 books/book_files 行 |
| 历史归档 ZIP 库 | 不可达（本机归档目录 / 挂载盘） | 真实 ZIP 路径与解压授权 | 包内条目名保留比例、是否仍为旧名，未解压实测 |
| `software_backup_*.zip` 软件备份 | 不可达 | 备份文件本身 | 是否仍存在、可打开、字段完整，未核实 |
| `library-*-before-title.db` 规范化前库快照 | 不可达 | 备份文件本身 | 旧标题 / 旧名留存比例、与现书能否回连，未核实 |
| `archive_index-before-title-*.json` | 不可达 | 备份 JSON | 旧索引缓存是否存在、与包内索引是否一致，未核实 |
| 云端旧副本 / 备份盘对象 | 不可达，且本轮禁止连接云端 | 账号与访问授权 | 云端是否留旧名文件，未核实 |

> 以上均为【未验证假设】，在取得只读访问前不得据此给出真实恢复率、数量分布或冲突比例。

#### 10.17.4 各来源关联键与可靠性

**关键前提：NCM1 与 NCM2 是两套独立数据库，`book_id / file_id` 为各自生成的 uuid，跨库不能直接相等**；跨库回连只能内容指纹优先、路径降级，书名 / 作者仅作辅助核对线索。

| 来源 | 可用关联键（由强到弱） | 可靠性 | 风险与降级 |
| --- | --- | --- | --- |
| A 当前库 original_name | `book_id → book_files` 同库直连；`file_id`、`sha256`、`source_path`；`BookVersionRow` 当前/历史版归属 | 高。同库事务留痕，SHA 可核 | 仅当前入库后留存；入库时已被清洗的部分不在此列 |
| B 归档 ZIP 包内索引 | ① `sha256`（文件内容指纹，跨库主键）；② `source_path`（降级匹配）；③ `title + author`；④ `size/chars/chapter_count/last_chapter` 辅助；`inner_name` 本身不含身份键 | 高：SHA 双方齐备且一致才判匹配（复用 R1 `_matches` 保守口径）；中：仅标题作者辅助线索 | 指纹匹配口径（与 R1 `_matches` 一致）：双方 SHA 均非空且一致 → 允许按指纹匹配；双方 SHA 均非空但不一致 → 明确判指纹冲突、结果 `unverified`，禁止再以相同路径、文件名、题名或作者覆盖该冲突；至少一方 SHA 缺失 → 仅当双方非空且路径完全一致时才允许降级路径匹配；题名、作者、大小、章节数只能作辅助证据 / 人工核对线索，不得单独覆盖明确的 SHA 冲突；所有冲突候选继续留在明细，不进入当前简介拟恢复标签、不允许自动回填；同名不同书、重复文件、跨版本错挂须人工裁决；包内索引 `book_id` 不可用于跨库 |
| C 归档 ZIP 内条目名 | 依附于包内索引回连到具体书；条目名本身只作标签线索，不作身份键 | 依赖 B 的回连可靠性 | 历史包条目名优先 `current_name`，仅空时回退 `original_name`（NCM1 `archiver.py` L590/L955）；部分包可能仍是旧名，需抽样实测 |
| D 外部索引 JSON | 仅作辅助；真源为包内索引，外部缓存可重建、可能滞后 | 低，不单独作为回连依据 | 与包内索引不一致时以包内索引为准 |
| E 软件备份 / F 规范化前库快照 | 备份内 `sha256 + title/author + size` 回连现书；备份内 `original_name/current_name` 成对保留旧 / 新名 | 中：快照时点明确，字段全；但跨库无公共主键 | 备份可能已被清理、损坏、缺 WAL；快照时点晚于部分规范化则旧名已不在；乱码 / 编码需换编码重试 |
| 多来源交叉 | 同一标签在 A/B/E 同时命中 → 交叉验证；仅单一来源命中 → 单源线索 | 交叉命中可信度高于单源 | 来源间冲突不自动选边，送人工裁决（沿用 R3 歧义 / 冲突 fail-closed） |

**不可靠 / 禁止用作回连依据的键**：跨库 `book_id/file_id` 相等假设；仅文件名或扩展名；`mtime`；路径字符串在无 SHA 时单独定性。

#### 10.17.5 接入现有 A26 服务的具体方案（规划，本批不实施）

复用 R1–R4 已通过的链路，不另造平行写回体系：

1. **候选提取复用**：继续用现有 `extract_candidates()` 括号解析与歧义判定；新增来源只作为候选的 `evidence` 标签（`original_name` / `archive_entry` / `legacy_backup` / `backup_index`），不改提取规则与词表口径。
2. **版本归属与指纹匹配复用**：跨库 / 跨版本回连先按 `_matches`：双方 SHA 齐备必须一致；齐备但不一致判指纹冲突归 `unverified`，路径 / 文件名 / 题名 / 作者不得覆盖；仅至少一方缺 SHA 且双方路径完全一致才降级路径匹配；再按 `_resolve_version` 判 current / historical / unverified；历史版、待核实、歧义候选只留明细，不进拟恢复简介。
3. **候选结构扩展**：在现有 `TagCandidate` 上增加来源标识与交叉命中标记；同一标签多来源时分别列证据，不合并丢弃；冲突项单独标注。
4. **只读扫描先行**：取得旧库 / 归档 / 备份只读访问后，先只读枚举与比对，不出写回；候选来源扩展为归档旧名、历史备份。
5. **回填 / 撤销沿用既有受控链路**：一旦进入写回，仍走 R3 `TagRecoveryWriter` 快照绑定、二次校验、乐观并发、留痕撤销，与 R4 准入 fail-closed；不放宽 SHA、路径冲突、版本归属、歧义候选的 fail-closed 规则。
6. **不触碰的边界**：不在 UI 直接调库写；不绕过 `ProtectedOperationEntry/MetadataGateway/LibraryWriter`；不接归档旧名 / 备份来源作为自动放行依据。

#### 10.17.6 真实恢复率目前能否测量

**结论：当前不可测量。** 任务书要求分桶统计：原始文件名候选、归档旧名候选、历史备份候选、多来源交叉验证候选、无法确认或证据冲突候选；且不得把词表命中数量冒充真实恢复率，不得把候选数量冒充成功恢复数量。

- 本环境无任何真实旧库 / 归档 / 备份可读，上述分桶在真实数据上的数量、占比、交叉命中率、冲突比例**均无法实测**；现有隔离夹具（`samples/`、自包含模拟用例）只能验证逻辑口径，不构成真实恢复率。
- 缺少的证据：① 真实现库 `original_name` 完整留存率；② 归档 ZIP 内旧名留存与可解压比例；③ 规范化前备份是否存在、可打开、字段完整；④ 各来源跨库回连成功率；⑤ 多来源冲突实际类型与比例。
- 测量前置：取得上述只读访问后，按五个分桶分别计数，"成功恢复"只能统计经人工确认且受控回填成功的数量，候选数、词表命中数单列，不计入成功。

#### 10.17.7 下一批最小实现范围与风险

**最小范围（待复核与取得只读访问后再开）**
1. 只读：对可访问的归档旧名 / 备份来源做只读枚举与回连，候选标注来源与交叉命中；
2. 只读预览：在现有预览页区分来源展示，不触发写回；
3. 仍走既有受控回填 / 撤销与准入闸门，不新增写回入口；
4. 恢复率分桶报表（只读统计，候选与成功分开计数）。

**主要风险**
- 跨库无公共主键：一方缺 SHA 时仅可在双方路径完全一致时降级路径匹配，题名 / 作者 / 大小 / 章节数只能作辅助核对线索，不能覆盖明确的 SHA 冲突；存在同名不同书、重复文件、跨版本错挂，须人工裁决；
- 历史包条目名可能已是清洗后名，旧名留存比例未知；
- 备份可能已被清理 / 损坏 / 晚于部分规范化，旧名不在快照内；
- 编码乱码、路径变化、外部索引滞后于包内索引；
- 证据冲突若无优先级，须人工裁决，不自动选边。

#### 10.17.8 R5 边界声明

- 本轮为只读调查：未读取真实归档文件、未连接正式资料库 / 正式资料目录 / 云端，未上传 / 迁移 / 删除 / 覆盖任何云端对象；未改动 R3/R4 已通过的写回与撤销逻辑，未降低 SHA、路径冲突、版本归属及歧义候选的 fail-closed 规则；未启动广告 C2。
- 本轮没有任何真实资料写回。R5 到此停止，等待 ChatGPT 独立复核本调查报告与源码证据，不自行宣布 A26 全部完成，不启动下一批。

### 10.18 R6：真实历史来源全量取证与恢复潜力调查（只读，未接入、未回填）

> 基线 `50cf915d26086a94ed1270245a8798ceb3e36bcb`。本轮在本机对 NCM1 真实运行库、归档 ZIP、库快照、历史版本台账与改名记录做**只读**取证；NCM2 本地库为空，跨库关联在本机不具备计算条件。全程以 SQLite `mode=ro`、`zipfile` 只读方式打开，未修改 NCM1/NCM2 正式数据库，未连接云端，未执行任何回填 / 撤销 / 清理。报告内书名、作者、路径按隐私口径脱敏，仅保留规模、表计数、字段名与抽样 SHA 前缀作为可复核依据。

#### 10.18.1 取证范围与读取方式

依次核验：NCM1 当前库及历史字段、原始导入文件名与导入记录、归档 ZIP 及包内 / 外部索引、整库与操作前快照、标题规范化前索引、历史版本台账 CSV、改名 / 缺口记录，以及 NCM2 本地现有资料。所有计数均来自只读查询；脚本为临时只读探查，未进入仓库业务代码。

#### 10.18.2 各来源实际可用性与规模（本机实测）

| # | 来源 | 本机位置（脱敏） | 存在 / 可读 | 实测规模 | 可用关联键与字段 |
| --- | --- | --- | --- | --- | --- |
| A | NCM1 当前库 `library.db` | `…\NCM\data\Database\library.db` | 可读（`mode=ro`，伴随 `-shm`，`-wal` 长度 0 已 checkpoint） | 约 1.06 GB；books 47261（未删 45212 / 已删 2049）；book_files 51760；file_locations 150470；candidates 159088；changes 0；book_contents(main) 47261 | `book_files.content_id → book_contents.content_id → book_contents.book_id → books.book_id`（files.content_id 不直接等于 books.book_id）；`sha256 / size / original_name / current_name / source_path`；`books.title/author/tags/title_source/summary` |
| B | 归档 ZIP 包内索引（真源） | `…\NCM\data\Archive\<完结未知/未完结/已完结>\*.zip` 内 `_包内索引.json` | 可读（`zipfile` 只读抽样） | 341 个 ZIP，约 15.84 GB（已完结 147 / 未完结 52 / 完结未知 142）；外层索引 42148 条目、42605 文件 | `file_id / inner_name / size / sha256 / is_current / content_kind`；`book_id/title/author/completion/category/letter/archive`；L5 仅抽样：个别抽样包内正文 SHA 前缀 `b10ac5ad…` 与包内索引一致，**非全量核验**，抽样范围与未核验范围见 §10.18.8 |
| C | 归档外部索引缓存 | `…\NCM\data\Archive\archive_index.json` 及历史快照 | 可读 | 当前索引 updated_at 2026-12-21；历史快照 `before-clean119` / `before-clear-history`（2026-12-02）、`before-title`（2026-12-07，32571 条目）；`_backup` 另存 dedup/drop/fill 三份 2026-12-04 快照 | 由包内索引重建的快查缓存，非身份真源；与包内索引不一致时以包内索引为准 |
| D | 数据库操作前 / 整库快照 | `…\NCM\data\Backup\library-20261209-…db`；`…\NCM\data\Database\backup\…`；`…\NCM\data\Database\library_before_*.db` | 可读（静态副本，无伴随 WAL） | 最早 2026-12-09 快照 733 MB（32224 books / 34851 files）；2026-12-12 两份 889 MB；2026-12-13~12-18 共 9 份 919 MB 快照 | 快照时点全字段副本；与当前库按 `book_id` 对齐比对 title / 文件指纹 |
| E | 历史版本台账 CSV | `…\NCM\data\历史版本清单_2762总表.csv`（含 119 同 SHA、2643 不同 SHA 两份分表） | 可读 | 2762 条；历史文件名 / 历史 SHA 全备；2699 条同时具备归档 ZIP 与包内名、且在外部归档索引中有记录（**仅 L1**；未验证 ZIP 存在性、包内条目存在性与正文 SHA，见 §10.18.8）；云端路径仅 57 条；本地路径 2761 条但本地文件实际存在均为“否” | 当前 / 历史文件名、当前 / 历史 SHA、归档 ZIP、归档包内名、云端路径、本地路径、SHA 是否相同 |
| F | 改名 / 缺口 / 导入记录 JSON | `…\NCM\data\Backup\*.json`；`…\NCM\data\Database\imported.json` | 可读 | `bracket-rename` 149（副本去重改名）、`name-gap` 225、`risky-names` 225、`name-align` 301、`user-titles` renamed（人工标题清理 old→new）；`imported.json` 917（早期导入原始绝对路径 / 大小 / mtime） | old→new 标题对照、原始导入路径；`imported.json` 以原始路径 / 大小 / mtime 为键，**不能直接回连 book_id**，仅作弱线索 |
| G | NCM2 本地现有资料 | `…\NCM\data_ncm2\Database\ncm2.db`、`Library\`、`Archive\` | 可读，但为空 | 库 184 KB；`books / book_files / book_archive_entries / metadata_op_records` 计数均为 0；Library、Archive 目录无文件 | 本机无 NCM2 现有资料可与 NCM1 关联；NCM2 真实资料在云端，本轮禁止连接 |

**归档 ZIP 条目核验分五层（本轮计数严格分层标注，不得跨层推定）**：

1. **L1 外部索引有记录**：`archive_index.json`（或历史快照）中存在对应 book_id / 条目名记录；
2. **L2 对应 ZIP 文件存在**：索引所指归档路径下的 `.zip` 文件在磁盘上存在；
3. **L3 ZIP 可打开**：压缩包未损坏、可被 `zipfile` 正常读取目录；
4. **L4 包内条目实际存在**：ZIP 内 `_包内索引.json` 列出的目标 `inner_name` 条目真实位于包内；
5. **L5 条目正文 SHA 与索引一致**：解出该条目正文，其 SHA256 与包内索引记录一致。

> 下文凡称"索引标记存在"，仅指 L1；不得写成"正文条目已验证存在"（L4）或"正文 SHA 已核验一致"（L5）。2699 条历史版本记录本轮只核验到 L1；L2–L5 的覆盖范围与抽样结论见 §10.18.8。

#### 10.18.3 标题在各历史阶段的真实变化（反向比对）

以当前库一条未删资料的典型链路为例（书名 / 作者已脱敏）：

- 原始导入文件名（`original_name`）：`《书名》作者：作者名（标签1 标签2 …）.txt`
- 规范化后文件名（`current_name` / 归档 `inner_name`）：`书名 - 作者名.txt`
- 当前标题（`books.title`）：`书名`

实测跨阶段差异：

- 文件级 joined 48680 条；`original_name` 含括号 44366，`current_name` 含括号 145，`title` 含括号 8；`original_name` 有括号而 `current_name` / `title` 均无括号 44222 条。即绝大多数括号内信息在规范化文件名 / 标题阶段被剥离，仅原始文件名保留。
- 快照比对：2026-12-09 最早快照与当前库 common 32164 本，**title 变化 0**；仅快照有 60 本、仅当前有 15097 本（增量导入）。说明 12-09 之后标题未再批量改动，标题规范化在 12-07 之前已完成；**库快照里的 title 不比当前更原始**，被剥离的原始信息只留在 `original_name`、归档条目名与历史台账里。
- `original_name` 与 `current_name` 不一致 48057 条（文件级），规范化改名为普遍动作而非个别特例。

#### 10.18.4 从真实数据反向归纳的信息类别（不预设词表）

括号及文件名内信息按真实分布归纳为以下类别；其中部分不属于标签，恢复时必须区分，不得把所有括号内容一律当标签。

| 类别 | 真实出现的示例（词面归纳，非固定词表） | 处置倾向 |
| --- | --- | --- |
| 题材 / 世界观背景 | 现代、古代、穿书、快穿、重生、系统、校园、娱乐圈、星际、豪门世家、修真仙侠、玄幻、无限流、末世、同人、短篇、武侠、宫廷 | 候选标签，进人工确认 |
| 感情 / 关系定位 | 强强、情有独钟、年下、年上、破镜重圆、先婚后爱、天作之合、青梅竹马、暗恋、骨科、1V1、NP、双性、生子、美攻强受 | 候选标签，进人工确认 |
| 文风 / 氛围 | 甜文、爽文、轻松、正剧、狗血、沙雕、小甜饼、高H、HE | 候选标签；HE 类结局词另见下 |
| 设定标记 | ABO、GL、BL、系统、穿书 | 候选标签 |
| 结局 / 连载状态（completion，非标签） | 完结、HE、连载中 / 更 N | 归入完结状态字段，不作为题材标签回填 |
| 来源 / 引流词（平台或推广，非题材标签） | 废文、晋江VIP、晋江独家、番茄、独家首发、红推、小推、推荐、推 | 不恢复为标签；来源平台另由 `source_platform` 类字段承载 |
| 受攻属性长描述（属性线索） | “…受×…攻”式长句，含攻受定位 / 性格 / 关系 | 可作属性线索，结构松散，须人工确认，不自动拆分 |
| 剧情简介式描述（简介噪声） | “一个……的故事”式整句剧情梗概 | 属简介内容，不进入标签 |
| 原名说明（标题历史） | “原名：xxx” | 属书名历史信息，需单独判断，不并入分类标签 |
| 噪声 / 无意义字符 | 零宽字符、解压密码、集数 / 版本号、重复副本序号 `(1)`、盘符误识别（如“本地磁盘（e:）”） | 清洗剔除，不作标签 |

> 括号内完整串高度长尾：实测不同完整括号串约 4.8 万种，长度 >20 字的长括号串约 9899 条；不能靠枚举词表覆盖，需保留原文与差异证据后再归纳。

#### 10.18.5 跨来源关联规则（沿用 R5-R1 已通过口径）

跨库 / 跨版本回连严格沿用 A26-R5-R1 规则，不因真实数据接入而放宽：

1. 双方 SHA256 均非空且一致：允许按指纹匹配。
2. 双方 SHA256 均非空但不一致：明确判指纹冲突、结果 `unverified`；禁止再以相同路径、文件名、题名或作者覆盖该冲突。
3. 至少一方 SHA256 缺失：仅当双方非空且路径完全一致时，才允许使用既有 `_matches()` 降级条件做路径匹配。
4. 题名、作者、大小、章节数只能作为辅助证据 / 人工核对线索，不得单独覆盖明确的 SHA 冲突。
5. 冲突候选继续留在明细，不进入当前简介拟恢复标签，不允许自动回填。

本机实测指纹完备性：NCM1 文件级 SHA 全部非空；同 SHA 多文件 117 组（同内容重复文件，需按版本 / 重复裁决）。归档索引文件 SHA 与抽样正文 SHA 一致。

#### 10.18.6 真实恢复潜力统计（严格区分三态）

本轮只做只读发现，**未做人工确认、未执行回填**；统计按“候选发现 / 人工确认 / 受控回填成功”三态分列，候选数、词表命中数不计入成功恢复。各数字的关联键、归并方式与未留存口径见 §10.18.11。

| 口径 | 数量（本机实测） | 说明 |
| --- | --- | --- |
| 候选发现：`original_name` 含可提取括号（书级，未删） | 40898 本 | 文件级口径 44366 条；括号信息在规范化后 title / 文件名中已剥离 |
| 书级 `tags` 覆盖情况（未删全量） | `tags` 非空 41799 本、空 3413 本；其中含括号且 `tags` 为空 3003 本 | 已结构化标签与文件名候选的重合 / 缺口需后续逐本比对；3003 为本轮潜在待人工确认池 |
| 多文件 / 多 SHA 书（书级） | 3300 本 | 全部为多 SHA，属版本 / 重复文件，需版本归属裁决 |
| 人工确认 | 0 | 本轮未进行人工确认；NCM1 `candidates` 表 159088 条 `confirmed` 均为 0（author 62841 / title 59673 / completion 36574） |
| 受控回填成功 | 0 | 本轮无任何回填；不宣称已恢复任何正式资料 |
| 跨库关联到 NCM2：成功 / 未验证 / 冲突 / 无法关联 | 本机不可计算 | NCM2 本地库与正文 / 归档均为空；待 NCM2 导入真实资料后，按 §10.18.5 规则用 SHA 指纹落地核验 |

#### 10.18.7 现有 A26 实现可利用的来源与待补能力

**可直接复用（R1–R4 已通过）**：括号解析与歧义判定、版本归属（current/historical/unverified）、SHA 优先指纹匹配与路径降级、只读预览与候选 / 拟恢复标签分离、R3 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销、R4 准入 fail-closed。

**接入新来源时需要补的能力（规划，本批不实施）**：

1. 归档 ZIP 包内索引只读解析：读取 `inner_name / sha256 / archive`，与外层缓存索引交叉核对；
2. 历史版本台账 CSV 只读导入：当前 / 历史文件名、SHA、归档条目、本地 / 云端路径作为辅助线索；
3. 跨库 SHA 关联比对：待 NCM2 有真实资料后，按 §10.18.5 出匹配成功 / 冲突 / 未验证 / 无法关联分桶；
4. §10.18.4 类别归纳：题材 / 关系 / 文风 / 设定 / 状态 / 来源引流 / 属性描述 / 噪声分流，原名说明单独标记；
5. 候选 `evidence` 来源标识（`original_name / archive_entry / legacy_backup / backup_index`）与交叉命中标记。

#### 10.18.8 当前仍无法恢复 / 无法核实的原因

- **跨库关联缺 NCM2 侧数据**：本机 NCM2 为空库，无法在本机计算 NCM1↔NCM2 真实关联成功率、SHA 冲突比例与可回连数量；NCM2 真实资料在云端，本轮禁止连接。
- **本地正文多已不在**：历史版本台账 2762 条中本地文件实际存在均为“否”，历史正文主要落在归档 ZIP 或云端。归档侧核验分层如下：2699 条（台账中有归档 ZIP + 包内名）本轮**仅核验到 L1 外部索引有记录**；L2（ZIP 文件存在）、L3（ZIP 可打开）、L4（包内条目实际存在）、L5（正文 SHA 与索引一致）**未做全量核验**。L5 仅做个别抽样：抽取个别包内条目解出正文，其 SHA 前缀 `b10ac5ad…` 与包内索引一致；该抽样只覆盖这一个（批）条目，**未覆盖其余 2699 条所指条目、也未覆盖其余 341 个归档包的条目与正文**，不能据此推定全量归档条目可读、正文完整或 SHA 一致。全量 L2–L5 核验属后续接入归档来源时的能力，本轮未实施。
- **长描述 / 原名 / 简介噪声边界模糊**：受攻属性长句、剧情简介式描述、原名说明与噪声混杂，需人工确认，规则不自动定性。
- **快照未保留更原始 title**：操作前快照 title 与当前一致，规范化前的原始标题只能回溯到原始文件名与归档条目，不存在更早期的独立标题版本库。
- **早期导入记录关联键弱**：`imported.json` 仅存原始路径 / 大小 / mtime，不能直接回连 book_id。

#### 10.18.9 后续安全回填所需最小条件

1. NCM2 已有对应资料，并经 SHA（或一方缺 SHA 时的路径完全一致）可靠关联，冲突 / 未验证候选不进入回填；
2. 信息类别经规则初分后，标签类候选经人工确认；状态、来源引流、简介噪声、原名说明不混入标签；
3. 回填仍走 R3 `TagRecoveryWriter` 快照绑定、二次校验、乐观并发、留痕撤销，与 R4 `ProtectedOperationEntry` 准入闸门；授权绑定 / 审计 / 锁 / 模式屏障 / `MetadataGateway` / `LibraryWriter` 齐备，缺一即 fail-closed；
4. 不解除生产授权屏障；隔离 SQLite 与本机只读探查结果不冒充生产写入获准。

#### 10.18.10 R6 边界声明

- 本轮为只读调查：未修改 NCM1 / NCM2 正式数据库，未执行标题 / 简介 / 归档回填，未做批量清理、归档修改或资料删除；未进行任何云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未扫描之外的真实文件，未影响 NCM1 正常使用。
- 未改动 R3 / R4 已通过的写回与撤销逻辑，未降低 SHA、路径冲突、版本归属及歧义候选的 fail-closed 规则；未新增业务代码或测试（临时探查脚本不进入仓库）；未启动广告 C2。
- 本轮没有任何真实资料写回，未宣称恢复任何正式资料。R6 到此停止，等待 ChatGPT 独立复核取证数字、来源清单与分类口径。

#### 10.18.11 统计数字计算口径附录（可复核性说明）

**留存情况说明**：R6 探查在 Windows 本机以临时只读脚本 / 命令完成，脚本未进入仓库；VM 侧未留存对应探查脚本、SQL 文本或命令历史。下表中，表连接链路可从 NCM1 固定参考源码快照（`eaa36658…`，`database-schema/models.py`）复核；具体筛选条件、括号正则、去重归一规则等原始计算过程**未留存，无法在 VM 侧独立复算**，已逐项标注，不得为使数字看起来合理而补造公式或规则。

| # | 报告数字 | 可从表结构 / 业务逻辑恢复的口径 | 原始计算过程未留存、无法独立复算的部分 | 可复算性结论 |
| --- | --- | --- | --- | --- |
| 1 | 文件级 joined **48680** 条 | 关联键：`book_files.content_id = book_contents.content_id`，再经 `book_contents.book_id = books.book_id` 归到书籍；`book_files.content_id` 不直接等于 `books.book_id`。计数以 `book_files` 每行（`file_id`）为单位，不按文件内重复行重复计数。 | 实际查询是 inner / left join、是否过滤已删书、是否剔除番外（`kind=extra`）、是否过滤 `parse_state`，原始脚本未留存；无法在 VM 侧重算该行数。 | 关联键可复核；48680 具体筛选范围不可独立复算。 |
| 2 | `original_name` 含括号 **44366** 条（文件级） | 在上述 joined 文件行中，统计 `original_name` 文本内出现括号字符的行；括号承载的即被规范化剥离的附加信息。 | 括号字符集的精确正则（全角 / 半角、是否含 `《》`、`〈〉`、`[]`、`()` 等）、是否区分书名号与标签括号，原始脚本未留存。 | 字段与方向可复核；括号判定正则不可独立复算。 |
| 3 | 书级候选 **40898** 本（未删，原始文件名含括号） | 文件行按 `book_id` 归组，组内任一文件 `original_name` 含括号即计该书一本候选；范围为未删书。 | 组内是否只取 `is_current` 版本、是否排除番外 / 重复副本，原始脚本未留存。 | 归并方向可复核；版本 / 副本过滤规则不可独立复算。 |
| 4 | 不同完整括号串约 **4.8 万种** | 从文件名抽出括号内完整串，按文本去重后计种数。 | 抽取后是否去除首尾空白、是否做大小写 / 全半角归一、括号外杂质是否剔除，去重键规则未留存；原文用“约”，为近似计数。 | 去重意图可复核；归一与去重键规则不可独立复算。 |
| 5 | 长度 >20 字长括号串约 **9899** 条 | 对括号内文本按长度筛出长串。 | 长度口径（字符数 / 字节数、是否计入括号本身、空白是否计入）、>20 是否含边界，原始脚本未留存。 | 筛选意图可复核；长度口径不可独立复算。 |
| 6 | 多文件 / 多 SHA 书 **3300** 本 | 按 `book_id` 分组，组内 `distinct sha256` 个数 ≥2 判为多 SHA；报告注明该 3300 本全部为多 SHA（无多文件单 SHA 组）。 | 空 SHA 串是否计入 distinct、同内容重复文件是否先合并，原始脚本未留存。 | 分组判断条件可复核；空值 / 重复处理规则不可独立复算。 |
| 7 | 台账 ↔ 归档索引 **2699** 条 | CSV 行同时具备归档 ZIP 名与包内名，且在外部归档索引（`archive_index.json`）中有匹配条目；对应核验层级为 §10.18.2 定义的 **L1**，不含包内条目存在性与正文 SHA 核验。 | 匹配键是包内名精确匹配、还是 `book_id + inner_name` 联合匹配，原始脚本未留存。 | 关联到索引层这一结论可复核；具体匹配键不可独立复算。 |
| 8 | 12-09 快照 ↔ 当前库 title 变化 **0**（common 32164 本） | 按 `book_id` 内连接快照库与当前库，比较双方 `books.title`；common 为两侧都存在的 book_id，仅快照 60、仅当前 15097 为两侧差集。 | 比较前是否做繁简 / 空白归一（还是按原文逐字比较），原始脚本未留存。 | 比较键与差集口径可复核；是否归一比较不可独立复算。 |

> 补充：§10.18.6 中 `tags` 非空 41799 / 空 3413、含括号且 `tags` 空 3003、同 SHA 多文件 117 组，口径分别为书级 `tags` 字段非空判定、书级候选与 `tags` 空的交集、文件级按 `sha256` 分组出现多 `file_id` 的组数；上述同样受限于原始脚本未留存，仅口径方向可复核。

> 复算边界：后续若要独立复算上述数字，只能对现有只读副本以只读方式重跑；本轮未在 VM 侧重算，也未为对齐旧数字而调整任何规则。探查脚本若后续补录进仓库，应同时留存 SQL / 正则 / 归一规则文本，方可实现可独立复算。

### 10.19 R7：真实归档与历史备份来源只读取证及接入准备（只读，未接入、未回填）

> 基线 `d36de11e80da852b2af5ce8a8915040f5471000e`。本轮在本机（Windows KEFIRA）对 NCM1 历史归档 ZIP、整库 / 快照备份、改名记录做**只读**核验与接入评估；VM 侧 NCM2 为空库，跨库 NCM1→NCM2 关联率在本机不具备计算条件。全程以 SQLite `file:…?mode=ro` 只读打开、`zipfile` 内存流读取目录与正文，**不解压到正式资料目录、不重打包、不覆盖、不删除、不迁移**；对压缩炸弹 / 异常压缩比 / 路径穿越 / 符号链接 / 异常文件名采取隔离防护。本轮未修改 NCM1/NCM2 正式数据库，未连接云端，未接触缤纷 S3，未执行任何回填 / 撤销 / 清理。报告内书名、作者、路径按隐私口径脱敏，仅保留规模、表计数、字段名与抽样 SHA 前缀作为可复核依据。

#### 10.19.1 取证范围与读取方式

依次核验：① 341 个历史归档 ZIP 逐包存在性、可打开性、目录读取、包内条目与正文指纹；② `software_backup_*.zip` 整库备份、`library-*-before-title.db` 规范化前快照、`_staging_*` 暂存库、改名 / 缺口 JSON 是否保留规范化前标题、原始文件名、作者、简介及标题历史；③ 归档条目 / 备份记录与 NCM1 当前资料的关联（沿用 R5-R1 指纹优先口径）；④ 可靠来源接入现有 A26 候选提取体系的方案。所有计数来自只读探查；临时探查脚本落在本机临时工作区，未进入仓库业务代码。

#### 10.19.2 341 个归档 ZIP 逐包核验结果（L1–L5）

五层口径沿用 §10.18.2：**L1** 外部索引有记录 / **L2** ZIP 文件存在 / **L3** ZIP 可打开并读目录 / **L4** 包内对应条目实际存在 / **L5** 条目正文 SHA256 与索引记录一致。逐包只读核验结果：

| 核验项 | 实测结果 |
| --- | --- |
| 归档 ZIP 总数 / 合计字节 | 341 个，合计 15,841,169,795 字节（约 15.84 GiB） |
| 完结状态分布 | 完结未知 142 / 已完结 147 / 未完结 52 |
| L2 ZIP 文件存在 | 341/341 存在 |
| L3 ZIP 可打开并读目录 | 341/341 可打开，**0 损坏 / 0 不可读** |
| 包内索引重复条目 | 2 个包 `_包内索引.json` 存在重复条目：`完结未知\I.zip`、`已完结\I.zip` |
| 包内索引书籍数 / 外部索引书籍数 | 包内索引合计 42,256 书；外部 `archive_index.json` 42,148 书（差 108，包内 / 外层缓存不一致时以包内索引为准） |

> 逐包结论为“整包可打开读目录”；L4/L5 是**条目级**结论，不等同于整包所有条目都存在或正文都一致（见 §10.19.3 / §10.19.4）。

#### 10.19.3 历史版本台账 2,762 条五层核验分布

台账 `历史版本清单_2762总表.csv` 共 2,762 条。本轮严格按“台账指定归档 ZIP 的包内索引 + 该 ZIP 包内成员名”比对（v3 口径）：L4 判定不跨包借用其他归档条目；另设 NFKC / 去空格 / 去 `(n)` 副本后缀的宽松归并，**仅作辅助标签、不提升层级**，实测宽松归并 **0 条额外命中**，即 L3 未达并非后缀或空格差异，而是条目确已不在当前重打包包内。

| 最高达标层级 | 条数 | 口径说明 |
| --- | --- | --- |
| **L5** 正文 SHA 与包内索引一致 | 674 | 包内条目存在且流读正文 SHA256 与包内索引记录一致（核验明细见 §10.19.4） |
| **L3** 包可打开、条目不在当前重打包包 | 1,969 | 对应 ZIP 可打开，但台账所指 book / 条目在该包包内索引与成员名中均不存在；旧正文只能从云端或其他副本找，本轮禁连云端 |
| **L1** 归档 ZIP 缺失 | 119 | 台账所指归档 ZIP 在磁盘上不存在，最高停 L1 |
| 合计 | 2,762 | L5 674 + L3 1,969 + L1 119 |

辅助索引命中情况：2,762 条中外部索引有记录 2,738（24 条不在外部索引）；book 在**任一其他**包的包内索引中出现 2,753；在全归档任一包都无记录 9 条。跨包命中只说明同名书在其他归档包留过条目，不构成台账指定包内条目存在（L4）的证据。

> 与 R6 口径衔接：R6 §10.18.2 / §10.18.8 记录的“2,699 条”是台账中同时具备归档 ZIP + 包内名、且在外部归档索引有记录的子集，当时仅核验到 L1；本轮推进为对台账全量 2,762 条逐包核验，层级分布以本表为准。

#### 10.19.4 正文 SHA256 核验数量、通过、冲突与未核验范围

对达到 L4 的条目（674 条主记录）逐条流读正文、计算 SHA256 与包内索引核对：

| 核验结果 | 数量 |
| --- | --- |
| 流读正文并与包内索引比对 | 674 条 |
| 正文 SHA 与包内索引一致（L5 通过） | 674 |
| 正文 SHA 与包内索引冲突 | 0 |
| 缺指纹 / 读错 / 超限 | 各 0 |
| 其中正文 SHA 与台账历史版本 SHA 相同 | 59 |
| 归档当前版本已更新（正文 SHA 与台账历史 SHA 不同） | 615 |
| 674 条 L4 记录去重后书籍数 | 488 本（同 book 多番外 / 副本文件，对应包内文件 1,454 个） |

**未核验范围（不得推广为全量验证）**：

- 1,969 条 L3 条目在当前重打包包内无正文条目，无正文可做 SHA 核验；
- 119 条 L1 归档 ZIP 缺失，正文不可达；
- 除上述 674 条主记录外，其余包内条目未逐一流读正文 SHA；
- 本轮 SHA 核验范围仅限本机可访问的归档包，未包含云端副本。

#### 10.19.5 历史备份实际可用性与规范化前数据证据

**NCM1 当前库基线**（`library.db`，`mode=ro`）：books 47,261、book_files 51,760（文件 SHA 全部非空）、book_contents 47,261、file_locations 150,470、candidates 159,088、**changes 0**；summary 非空 47,256。

**数据库快照 / 暂存库**：

| 备份 / 快照 | 可用性 | 规范化前证据 |
| --- | --- | --- |
| 最早快照 `library-20261209-151100-before-chugui-apply.db` | 可读（静态副本） | 32,224 书 / 34,851 文件；与当前库 common 32,164：**title 差异 0、author 差异 0**、summary 差异 464、`original_name` 列表差异 3,654；仅快照 60、仅当前 15,097（增量导入） |
| 各可读备份库 | 可读 | `original_name` 保留带括号原名 2.1 万–3.1 万条；`title` 基本已剥离（当前库 title 含括号 18，其余快照多为 1–2） |
| 两侧 `changes` 表 | 均为 0 | 库内**无标题修改历史记录**；标题历史只能靠原始文件名、归档条目、改名 JSON 反推，不存在独立的标题变更流水表 |
| 3 个 `_staging_20261217_142008 / 142026 / 142111` 暂存库 | **只读打开失败**：`attempt to write a readonly database` | 未取得正文证据，不推定为有效备份；后续需在可写隔离副本或确认其 WAL / 权限状态后再核 |

**整库软件备份 `software_backup_*.zip`（共 6 个）**：

- 5 个可读（12-13 / 14 / 16 / 17 / 20）；1 个 `software_backup_20261215_170702.zip`（41.5 MB）**BadZipFile 损坏**；
- 可读包内部为 4 个条目：`config.json / imported.json / library.db / rules.json`；
- 最新 12-20 包内 db 副本只读打开验证：46,843 书 / 55,596 文件 / 原名含括号 29,144；
- 其余 4 份结构同构、db 解压约 876.6 MB，**本轮未逐一解包核验**，不推定其正文完整。

**改名 / 缺口 / 导入记录 JSON**：

| 文件 | 可用性与关联强度 |
| --- | --- |
| `ncm-user-titles-20261209-121415.json` | dict `{report, backup}`；`report.renamed` 每条 `{book_id, old, new}`，明确旧→新标题映射，可按 book_id 回连 |
| `ncm_name_gap_detail.json` | 225 条，含 `orig`（原始文件名带括号） |
| `bracket-rename` 149 / `name-align` 301 / `risky-names` / `name-gap` 225 | 改名 / 缺口线索，按各自键回连 |
| `imported.json` | 917 条，以原始路径 \| 大小 \| mtime 为键，**无 book_id**，属弱关联线索，不能直接回连书籍 |
| `cloudreve-meta-backup`（6 份） | 云端元数据库（`file_metadata / task_queue / upload_sessions / drive_props`），**非正文库**；PendingDelete / Temp 下原始文包属用户已舍弃，不纳入本轮取证结论 |

#### 10.19.6 归档条目 / 备份记录 ↔ NCM1 当前库关联统计（R5-R1 口径）

对 §10.19.4 去重后的 488 本 L5 书籍，按 R5-R1 指纹优先口径与 NCM1 当前库关联：

| 关联结果 | 数量 | 口径 |
| --- | --- | --- |
| `fingerprint_match`（双方 SHA 非空且一致） | 475 | 归档条目与当前库文件指纹一致 |
| `book_not_in_current`（当前库无对应书） | 13 | 归档条目在当前库找不到对应；其中 10 本当前已删 |
| SHA 指纹冲突 | 0 | 双方非空但不一致的冲突为 0 |
| 路径降级匹配 | 0 | 本轮无“一方缺 SHA + 路径完全一致”的降级命中 |
| unmatched | 0 | 未匹配上的其他情形 0 |

**NCM1→NCM2 关联率本机不可计算**：本机 NCM2 库与正文 / 归档均为空；NCM2 真实资料在云端，本轮禁止连接。对未来 NCM2 关联只能评估技术条件（SHA 指纹 / 一方缺 SHA 时路径完全一致 / 题名作者大小章节数仅辅助），不给出关联率数字。

#### 10.19.7 多来源交叉印证与冲突统计

- **多来源印证**：归档条目与当前库指纹一致 475 本，构成“归档旧条目 ↔ 当前库”相互印证；备份库 `original_name` 与归档 `inner_name`、当前库 `original_name` 的字符串证据可交叉比对（本轮未对全部 488 本做三源字符串逐条核对）。
- **指纹冲突**：L5 流读正文 SHA 与包内索引冲突 0；归档 ↔ 当前库 SHA 冲突 0。
- **无法关联 / 缺正文**：13 本归档条目当前库无对应（10 已删）；1,969 条旧归档条目已不在当前重打包包，旧正文待云端或其他副本核实，本轮不可达。

#### 10.19.8 归档 / 备份可提供的新增历史标题信息

在不预设词表、不自动定性的前提下，可靠来源可补充的原始字符串证据：

1. 备份 / 当前库 `original_name` 中被规范化剥离的带括号原名（2.1 万–3.1 万条）；
2. 改名 JSON 明确的旧→新标题映射（`user-titles` `{book_id, old, new}`）；
3. 归档 `inner_name` / 历史台账文件名保留的历史文件名；
4. 快照与当前库 summary 差异 464 条（属简介差异，非标签证据，不并入标签候选）。

信息类别沿用 §10.18.4 反向归纳结果；归档 / 备份只补充原始字符串与差异证据，不把括号内容一律当标签，题材 / 关系 / 文风 / 设定 / 状态 / 来源引流 / 属性描述 / 简介噪声 / 原名说明 / 噪声的分流与人工确认口径不变。

#### 10.19.9 接入现有 A26 候选提取体系的方案（复用 R1–R4，不另建绕过流程）

**可直接复用（R1–R4 已通过）**：括号解析与歧义判定、版本归属（current / historical / unverified）、指纹优先 `_matches` 与路径降级、只读预览与候选 / 拟恢复标签分离、R3 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销、R4 `ProtectedOperationEntry` 准入 fail-closed。

**待补的只读来源层（规划，本轮不实施生产接入）**：

1. 归档包内索引只读解析：读 `inner_name / sha256 / size / is_current / content_kind`，与外层缓存索引交叉核对；
2. 历史版本台账 CSV 只读导入：当前 / 历史文件名、SHA、归档条目、本地 / 云端路径作辅助线索；
3. 备份库 / 改名 JSON 只读读取：`original_name`、`old→new` 映射、`orig` 原名；
4. 候选 `evidence` 来源标识：`original_name / archive_entry / legacy_backup / backup_index`，并保留原始标题、原始文件名、来源类型、来源记录标识与指纹证据；
5. 多来源一致可提高证据可信度，但仍须人工确认；多来源冲突单独展示，不自动择一、不互相覆盖。

**安全约束（接入时不得突破）**：

- 不把归档 / 备份中的全部括号文字变成标签；不覆盖原简介，不破坏书名与作者；
- 未来任何回填仍走 R3 `TagRecoveryWriter` 快照绑定、二次校验、乐观并发、留痕撤销，与 R4 准入闸门；授权绑定 / 审计 / 锁 / 模式屏障 / `MetadataGateway` / `LibraryWriter` 齐备，缺一即 fail-closed；
- 不另建绕过现有安全机制的恢复流程；隔离 SQLite 与本机只读探查结果不冒充生产写入获准。

**本轮源码落点**：本轮不改 `src/ncm2/` 业务代码；归档层级判定 / 条目指纹比对原型仅落在隔离测试 `tests/test_a26_r7_archive_source_probe.py`（测试内自包含纯函数 + 临时 ZIP 夹具）。未来若将原型迁入生产模块，须先说明必要性、影响文件与安全边界，并复用现有服务与写回链路。

#### 10.19.10 仍无法验证的事项与后续必要条件

- **4 份旧整包 db 未逐一解包核验**：结构同构但正文完整性未逐一核对；
- **3 个 `_staging_20261217` 库只读打开失败**：未取得正文证据，需在隔离副本确认 WAL / 权限后再核；
- **1,969 条旧归档条目不在当前重打包包**：旧正文只能从云端或其他副本找，本轮禁连云端；
- **NCM1→NCM2 关联率不可算**：NCM2 空库，待 NCM2 导入真实资料后按 R5-R1 出匹配成功 / 冲突 / 未验证 / 无法关联分桶；
- **改名 JSON 弱关联**：`imported.json` 无 book_id，需经指纹 / 路径兜底，不能凭路径 / 大小 / mtime 直接回连；
- 后续接入归档来源前，需完成全量 L5 核验或在报告中明确抽样边界；备份正文库需逐一只读核验。

#### 10.19.11 统计口径与可复核性说明

- 本轮数字来自 Windows 本机临时只读探查脚本（落在本机临时工作区，未进入仓库）；VM 侧无真实数据副本，探查脚本 / SQL / 命令历史未留存。表连接与字段链路可从 NCM1 固定参考源码快照（`eaa36658…`，`database-schema/models.py`）复核；具体筛选条件、括号正则、去重归一规则未留存的部分，按 §10.18.11 口径如实标注“原始计算过程未留存，无法独立复算”，未为使数字合理而补造公式。
- 隔离夹具测试（§10.19.9 对应文件）只验证临时 ZIP / 内存对象上的安全判定逻辑，不代表生产归档解析链路已接通、不代表真实归档条目可读或正文完整、不代表恢复率。

#### 10.19.12 R7 边界声明与停止状态

- 本轮为只读调查与接入准备：未修改 NCM1 / NCM2 正式数据库，未执行标签 / 标题 / 简介回填，未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用。
- 未改动 R1–R6 已通过的候选提取、预览、受控回填、撤销、准入与指纹 / 路径 / 版本归属 fail-closed 规则；未放宽任何安全规则；未启动广告 C2。
- 本轮通过只代表历史来源核验与接入准备完成，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**。R7 到此停止，等待 ChatGPT 独立复核。

### 10.20 R8：归档与历史备份来源接入现有历史标签候选服务（只读接入、候选关联与预览，未回填）

> 基线 `9086f469a700b15fda346d372c470707fba39375`（R7 最终 HEAD）。本轮把 R7 已核验的归档 ZIP 包内索引、历史版本台账 CSV、备份库 `original_name`、`user-titles` 旧→新标题映射、`name-gap` / `bracket-rename` / `name-align` 改名记录，接入现有 `TagRecoveryService` 候选提取体系。本轮只做只读来源接入、候选关联与预览，**不执行任何回填**；未修改 NCM1 / NCM2 正式数据库，未连接云端或缤纷 S3，未上传 / 删除 / 覆盖 / 迁移归档文件，未绕过 R3 Writer 与 R4 `ProtectedOperationEntry`，未开放生产写入，未改变已通过的 SHA / 版本归属 / 歧义拒绝规则，未启动广告 C2。

#### 10.20.1 接入范围与来源类型

本轮读取器覆盖的外部历史来源（与 R7 §10.19 取证范围对齐）：

| 来源类型常量 | 展示文案 | 读取器 / 来源 |
| --- | --- | --- |
| `SRC_ARCHIVE_ENTRY` | 归档条目 | `read_archive_zip`：归档 ZIP 包内索引 `_包内索引.json` 条目名、`file_id`、`sha256`、`is_current`、题名 / 作者、归档包定位 |
| `SRC_ARCHIVE_LEDGER` | 历史台账 | `read_ledger_csv`：历史版本台账 CSV（book_id / 书名 / 作者 / 历史文件名 / 历史 SHA / 归档 ZIP / 包内名 / 行号） |
| `SRC_BACKUP_ORIGINAL` | 备份原名 | `read_backup_db`：备份 SQLite 以 `mode=ro` 只读打开，取 `original_name` / 指纹 / 路径 / 题名 / 作者 |
| `SRC_RENAME_USER` | 改名记录 | `read_rename_json(kind="user")`：`user-titles` `report.renamed` `{book_id, old, new}` 旧→新映射 |
| `SRC_RENAME_GAP` | 改名缺口 | `read_rename_json(kind="gap")`：`name-gap` 原名线索 |
| `SRC_RENAME_BRACKET` | 括号改名 | `read_rename_json(kind="bracket")`：`bracket-rename` 记录 |
| `SRC_RENAME_ALIGN` | 名称对齐 | `read_rename_json(kind="align")`：`name-align` 记录 |

**未接入的弱关联**：`imported.json` 以原始路径 | 大小 | mtime 为键、无 `book_id`，属 R7 §10.19.5 已确认的弱关联线索，本轮**不提供读取器、不作可靠书籍关联**；`risky-names` 等仅作线索、不单独成候选来源。

#### 10.20.2 落地架构（方案 1：内存只读读取器，不新增持久化层）

- **读取器现场解析临时 / 外部文件，产出内存标准证据记录** `LegacySourceRecord`，交现有 `TagRecoveryService` 处理；**不新增 ORM 表、不建中间层持久化库、不写入外部来源、不改资料库结构**。
- **流式按需读取**：归档 ZIP 只打开目录并读取包内索引 JSON 条目，不解压正文、不把整包加载进内存；备份 SQLite 以 `file:…?mode=ro` 只读打开；CSV / JSON 只读解析。
- 解析错误（损坏归档、缺索引、JSON / CSV 解析失败等）收集到 `errors`，不静默丢弃、不臆造关联；重复条目显式检出，不静默去重。
- 每条内存证据记录保留：来源类型、来源记录 ID、原始字符串、来源文件指纹、来源路径、归档核验层级（L1–L5）、是否当前版、来源定位（归档包 / 文件 / 行号）、来源侧书籍标识（仅辅助，不用于跨库可靠归并）。

#### 10.20.3 候选关联规则（复用 R1 / R5-R1 保守口径，不另造规则）

服务层新增静态方法 `_match_legacy`，按既有指纹优先口径判定外部记录与本书库内文件的关联依据：

| 关联依据常量 | 判定条件 | 版本归属 |
| --- | --- | --- |
| `MATCH_FINGERPRINT` | 双方 SHA 非空且一致 | 指纹 / 路径降级一致且当前版 → `current` |
| `MATCH_PATH_FALLBACK` | 至少一方 SHA 缺失，且双方非空路径完全一致 | 同上 → `current` |
| `MATCH_CONFLICT` | 双方 SHA 非空但不一致；路径 / 题名 / 作者不得覆盖该冲突 | 一律 `unverified` |
| `MATCH_AUXILIARY` | 仅题名相同，作辅助线索，不足以可靠归并 | `unverified` |
| `MATCH_UNMATCHED` | 其余情形，无法可靠关联 | `unverified` |

`_legacy_version` 归属口径：冲突 → `unverified`；旧版记录（`is_current=False`，如改名旧名）→ `historical`；指纹 / 路径降级一致且当前版 → `current`；其余 → `unverified`。历史版本不冒充当前版本；题名 / 作者 / 大小 / 章节数仅作辅助线索，不能覆盖明确 SHA 冲突。

冲突、未关联、历史版、歧义候选一律保留在候选明细并标注依据，被既有 `preview_tags` 过滤排除，**不进拟恢复简介**；多来源冲突分别保留证据、单独展示，不自动择一、不互相覆盖。

#### 10.20.4 服务层与 UI 改动

- **`library/models.py`**：追加 `SRC_*` 来源类型、`MATCH_*` 关联依据、`LEVEL_L1..L5` 层级常量；`TagCandidate` 追加 5 个可空默认字段 `source_record_id / source_sha256 / match_basis / source_level / source_locator`。回填链路（writer）只消费 `preview_tags / original_summary / updated_at`，新增字段不破坏既有写回与撤销编排。
- **新建 `library/legacy_sources.py`**：`LegacySourceRecord` 数据类 + 四个只读读取器 + `collect_read_errors`；不依赖 Qt，纯函数 / 读取器可直接隔离单测。
- **`library/tag_recovery_service.py`**：`__init__` 增可选 `legacy_records` 参数；库内文件候选之后追加外部来源候选；新增 `_match_legacy / _legacy_version`。
- **`ui/pages/tag_recovery_page.py`**：候选表由 9 列扩为 12 列，新增「记录 ID / 关联依据 / 层级 / 指纹」四列；补来源类型与关联依据展示映射；记录 ID 取 `source_record_id or file_id`，指纹展示前缀，层级空显示 `—`；展示文本仍走现有 `_mask()` 脱敏，内存条目与库内原简介保持原样、不回写。

#### 10.20.5 接入程度与未接线边界

本轮落地的是**只读来源读取服务、服务层可选证据装配点、关联判定与 UI 证据明细展示**。应用装配层（`app.py` / 主窗口）尚未调用读取器把真实外部文件解析结果注入 service：`legacy_records` 默认为空，现有库内原始文件名候选链路行为不变。

真实外部来源的应用装配接线（读取器 → service 注入）需在 NCM2 具备可隔离访问的真实资料 / 归档副本后再接；本轮本地 NCM2 为空库，真实归档 / 备份 / 云端不可达，不产生生产归档解析成功率或标签恢复率。隔离夹具测试只验证临时 ZIP / CSV / 备份 SQLite / 内存对象上的解析与关联判定逻辑，**不代表生产归档解析链路已接通、不代表真实归档条目可读或正文完整、不代表恢复率**。

#### 10.20.6 隔离测试覆盖

新增 `tests/test_a26_r8_legacy_sources.py` 14 例（隔离 SQLite + 临时 ZIP / CSV / 备份夹具 + 虚构记录，真实生产服务 / 读取器 / 页面链路，非测试模拟函数）：

- 损坏 ZIP 报错不强行读条目；缺索引报错；重复条目显式检出不静默去重；归档索引解析并携带层级；台账 CSV 解析；`user-titles` 旧→新映射解析；备份 SQLite 只读解析；
- 指纹一致 current 候选进入预览；SHA 冲突不被路径覆盖；一方缺 SHA 路径完全一致降级；多来源冲突分别留证不合并；历史版不挂当前版；未关联标 `unverified`；服务只读无写回。

既有规则回归：service 21、writer 37、UI 45、R7 隔离原型 6 例全部复跑通过。

#### 10.20.7 仍无法验证的事项与后续必要条件

- **真实外部来源接线未接**：读取器 → service 注入留待 NCM2 有可隔离访问的真实资料 / 归档副本后；接线前不得宣称归档 / 备份来源已进入候选提取。
- **生产恢复率不可测**：本地 NCM2 空库，跨库 NCM1→NCM2 关联率、冲突比例待 NCM2 导入真实资料后按 R5-R1 出分桶；隔离夹具结果不冒充生产恢复率。
- **旧整包 db / staging 库 / 1,969 条旧归档条目**沿用 R7 §10.19.10 挂账，本轮未取得新正文证据；弱关联 `imported.json` 不接入。
- 未来任何回填仍须走 R3 `TagRecoveryWriter` 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门；授权绑定 / 审计 / 锁 / 模式屏障 / `MetadataGateway` / `LibraryWriter` 齐备，缺一即 fail-closed。

#### 10.20.8 R8 边界声明与停止状态

- 本轮为只读来源接入与候选关联预览：未修改 NCM1 / NCM2 正式数据库，未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用。
- 未改动 R1–R7 已通过的候选提取、预览、受控回填、撤销、准入与指纹 / 路径 / 版本归属 fail-closed 规则；未放宽任何安全规则；未启动广告 C2。
- 本轮通过只代表归档 / 历史备份来源的只读接入准备在服务层落地，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；R8 到此停止，等待 ChatGPT 独立复核。

### 10.21 R8-R1：归档层级闸门 / 台账历史归属 / 分组展示与未关联独立分组（复核整改，只读，未回填）

> 开工基线 `6a1f3057114c958f03bccd8cdc8c2d1e5e98ebe4`（R8 最终 HEAD）。ChatGPT 对 R8 独立复核结论为暂不通过，提出三处 fail-closed 缺口；本轮只针对 R8 做 R1 整改，不扩大范围、不启动下一批。整改仍为只读来源接入、候选关联与预览，**不执行任何回填**；未修改 NCM1 / NCM2 正式数据库，未连接云端或缤纷 S3，未上传 / 删除 / 覆盖 / 迁移归档文件，未绕过 R3 Writer 与 R4 `ProtectedOperationEntry`，未开放生产写入，未改变已通过的 SHA / 路径冲突 / 版本归属 / 歧义 fail-closed 规则，未启动广告 C2。

#### 10.21.1 问题一：归档 L4 未经 L5 核验不得进入当前版预览

**复核指出**：`read_archive_zip()` 将索引记录标为 L4，但 `_legacy_version()` 原先未按 `source_level` 限制当前版资格；L4 仅证明归档索引存在对应条目，不能单独证明正文 SHA 已核验。

**整改口径**（`tag_recovery_service.py` `_legacy_version` 归档分支）：

- 归档条目（`SRC_ARCHIVE_ENTRY`）旧版记录（`is_current=False`）归 `historical`；
- 当前版归档条目**必须同时**满足 `source_level == L5` 且 `match_basis == fingerprint`（双方 SHA 非空且一致），才允许归 `current` 进入拟恢复简介；
- 仅有 L4 / L3 / L1 / 空层级，或路径降级、题名辅助线索，即使索引中的 SHA 字段与库内 SHA 相同，一律归 `unverified`，不进当前版预览；
- **索引中的 SHA 字段本身不算 L5 核验凭据**：L5 必须来自 R7 §10.19.4 那种流读正文后回算 SHA256 并与索引一致的核验结果；
- 复用 R7 已完成的 674 条 L5 核验结果时，必须通过明确的记录身份（`record_id` / `book_ref`）与指纹对应关系接入，不能仅凭文件名或数量推定；
- 指纹冲突记录无论层级如何，一律 `unverified`，冲突证据保留在本书明细。

#### 10.21.2 问题二：历史台账 CSV 强制标记为历史来源

**复核指出**：`read_ledger_csv()` 读取的是历史文件名、历史 SHA 和历史归档信息，但 `LegacySourceRecord.is_current` 原先继承默认 `True`，导致历史台账被默认当成当前版。

**整改口径**（`legacy_sources.py` `read_ledger_csv`）：

- 台账记录强制 `is_current=False`，明确归历史来源；
- 历史台账即使历史 SHA 与当前文件 SHA 相同，也不得仅凭这一点把历史文件名中的标签挂到当前版，归 `historical`；
- 如未来存在可证明的当前版本台账记录，必须有明确的当前版本字段或独立可信证据，不得猜测；本轮未臆造当前版台账记录。

#### 10.21.3 问题三：分组单列展示与未关联记录独立分组

**复核指出**：原页面只有一张候选表，未落实“明细留证并分组单列”；服务层还会把所有外部记录添加到每本书的候选中，未关联记录看似归属每本书。

**整改口径**（服务层 `tag_recovery_service.py` + UI `tag_recovery_page.py`）：

- **服务层剥离**：`preview_for_book()` 中 `match_basis == unmatched` 的记录不再进入本书 `candidates`；新增 `legacy_unmatched()` 批次级方法，遍历库内全部书，对所有书都未可靠关联的记录归入独立未关联证据分组，候选 `book_id=""`、`version=unverified`、`match_basis=unmatched`，保留全部证据字段。
- **候选表四组分组**：正常关联当前版、历史版本、指纹冲突、证据不足 / 待核实分别分组渲染，每组前插跨列分组标题行；冲突记录保留双方证据分别展示，不自动合并、不择一；历史版本与当前版本分开。
- **独立未关联分组**：新增 `unmatched_table`，跨本展示未关联记录的标签 / 原始文件名 / 来源 / 记录 ID / 关联依据 / 层级 / 指纹 / 来源定位；未关联记录不归属任何单本。
- **来源定位**：候选与未关联明细均保留 `source_locator`（归档包名 + 条目 / 来源文件名 / CSV 行号 / JSON 记录位置）、来源记录 ID、原始名称、匹配依据、核验层级和 SHA；指纹展示前缀，层级空显 `—`。
- **脱敏与只读**：所有展示文本继续走现有 `_mask()` 脱敏；内存业务对象与库内原简介保留原始内容，脱敏不反写。分组只是展示与证据整理，**不增加回填、自动修复或自动合并行为**。

#### 10.21.4 改动文件与未越界边界

- 业务源码（3 个）：`src/ncm2/library/tag_recovery_service.py`（L5 闸门重写、未关联剥离、`legacy_unmatched()`）；`src/ncm2/library/legacy_sources.py`（台账 `is_current=False`）；`src/ncm2/ui/pages/tag_recovery_page.py`（分组常量 / 判定、`unmatched_table`、行填充与未关联刷新、清空残留）。
- 隔离测试（2 个）：`tests/test_a26_r8_legacy_sources.py`；`tests/test_tag_recovery_ui.py`。
- **未改动**：`models.py`（复用既有常量与字段）、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

#### 10.21.5 隔离测试覆盖与回归结果

新增 / 改写定向回归用例覆盖复核要求的全部情形：

- L4 同 SHA 不进预览；可信 L5 同 SHA 才进预览；L4 SHA 冲突仍保留冲突证据；归档路径降级保持待核实；
- 台账同 SHA 仍归历史版、不进当前版预览；
- 未关联记录不归属本书、进入独立未关联分组（`book_id=""`）；来源定位与证据字段留证；
- 分组标题行与四组分列；未关联表定位列展示；隐私开时候选与未关联明细脱敏；只读无写回、Writer 未装配时回填 / 撤销入口保持禁用。

**Linux（云主机 vm）**
- A26 定向：service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 17 = **130 passed**。
- 全量回归：**1591 passed, 2 skipped, 0 failed**（2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**：本轮 R8-R1 隔离测试未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 实测，历史 Windows 记录保留不改写。

#### 10.21.6 仍无法验证的事项与后续必要条件

- 真实外部来源应用装配接线仍未接：读取器 → service 注入留待 NCM2 有可隔离访问的真实资料 / 归档副本；接线前不得宣称归档 / 备份来源已进入候选提取。
- 生产恢复率不可测：本地 NCM2 空库，跨库 NCM1→NCM2 关联率、冲突比例待 NCM2 导入真实资料后按 R5-R1 出分桶；隔离夹具结果不冒充生产恢复率。
- 旧整包 db / staging 库 / 1,969 条旧归档条目沿用 R7 §10.19.10 挂账；弱关联 `imported.json` 仍不接入。
- 未来任何回填仍须走 R3 `TagRecoveryWriter` 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门；授权绑定 / 审计 / 锁 / 模式屏障 / `MetadataGateway` / `LibraryWriter` 齐备，缺一即 fail-closed。

#### 10.21.7 R8-R1 停止状态

- 本轮为复核整改：未修改 NCM1 / NCM2 正式数据库，未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用。
- 未改动 R1–R7 已通过部分，未放宽任何安全规则；未启动广告 C2。
- 本轮通过只代表 R8 三处复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；R8-R1 到此停止，等待 ChatGPT 再次独立复核。

### 10.22 R8-R2：L5 真实核验凭据结构 / 单本候选来源定位列（复核整改，只读，未回填）

> 开工基线 `9777bc59350c4f23056d96361b418876bad76fa5`（R8-R1 收口 HEAD）。ChatGPT 二次复核仍暂不通过，剩两项最小整改：① L5 不能只信 `level` 字段，必须绑定真实核验凭据；② 单本候选表补齐来源定位列。本轮只做 R8-R2 最小整改，不扩大范围、不启动下一批；仍为只读来源接入、候选关联与预览，未回填、未连云端 / 缤纷 S3、未绕过 R3 Writer 与 R4 准入、未开放生产写入、未改变既有 fail-closed 规则、未启动广告 C2。

#### 10.22.1 L5 必须绑定真实核验凭据，`level` 字段单独不可信

**复核指出**：`_legacy_version()` 原先只检查 `record.level == L5` 与 `basis == fingerprint`；`level` 是普通可赋值字段，测试可手工构造 L5 记录，并未证明其来自 R7 真实正文流读 SHA 核验。

**整改口径**（`legacy_sources.py` 新增 `ArchiveL5Proof`，`tag_recovery_service.py` 收紧准入）：

- 新增不可变凭据结构 `ArchiveL5Proof`，至少绑定：归档包身份 `archive_id`、归档条目身份 `entry_ref`（`record_id` / `book_ref` 等效稳定身份）、索引 SHA `index_sha256`、正文流读回算 SHA `body_sha256`、核验结果 `verified`。
- `LegacySourceRecord` 增可选字段 `l5_proof`，缺省 `None` 即无可信 L5 凭据。
- 归档条目进入当前版 `current` 须**同时**满足：`verified=True`；凭据 `entry_ref` 对应记录 `record_id` 或 `book_ref`；`body_sha256 == index_sha256` 且非空；记录指纹 `sha256` 与 `index_sha256` 一致；关联依据为 `fingerprint`（与 NCM2 当前文件 SHA 一致）；`level=L5` 仅作留证层级，不作为可信依据。
- 不得仅凭文件名、数量、题名或人工填入的 L5 字段建立可信关系；凭据身份不匹配、正文 / 索引 SHA 不一致、记录指纹与索引不一致、核验标记失败，一律 `unverified`。
- **R7 674 条流读核验结果尚未形成可用的稳定身份映射接入**：读取器 `read_archive_zip` 目前不构造 `l5_proof`，这些归档记录保持 `unverified`，如实记为待接入，不宣称已经复用 R7 核验结果。

#### 10.22.2 单本候选表补齐来源定位列

**复核指出**：`_UNMATCHED_COLUMNS` 有来源定位列，但 `_CAND_COLUMNS` 与 `_append_candidate_row()` 未展示 `source_locator`。

**整改口径**（`tag_recovery_page.py`）：

- 候选表在「指纹」与「确认状态」之间新增「来源定位」列，与未关联表使用一致定位语义：归档包名及条目、CSV 文件名及行号、JSON 文件及记录位置、备份 DB 文件名等实际定位信息。
- 定位字段继续经现有 `_mask()` 脱敏；列索引随新列顺延（确认状态列由 11 调整为 12）。
- 候选与未关联明细定位口径一致；分组仅展示与证据整理，不增加回填 / 自动修复 / 自动合并行为。

#### 10.22.3 改动文件与未越界边界

- 业务源码（3 个）：`src/ncm2/library/legacy_sources.py`（`ArchiveL5Proof` + `l5_proof` 字段）；`src/ncm2/library/tag_recovery_service.py`（`_l5_proof_trusted` 可信校验 + 归档准入收紧）；`src/ncm2/ui/pages/tag_recovery_page.py`（候选表定位列）。
- 隔离测试（2 个）：`tests/test_a26_r8_legacy_sources.py`；`tests/test_tag_recovery_ui.py`。
- **未改动**：`models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

#### 10.22.4 隔离测试覆盖与回归结果

新增 / 改写定向回归：

- 反向：手工 `level=L5` 无凭据不进预览；凭据身份不匹配、正文 ≠ 索引 SHA、记录指纹 ≠ 索引 SHA、`verified=False` 均不进预览；
- 正向：有效凭据 + 当前库 SHA 一致才进当前版预览；
- 候选行与未关联行均展示来源定位；隐私开启时候选与未关联的标签、指纹、定位均脱敏，内存业务对象保留原始内容；只读无写回、Writer 未装配时入口禁用。

**Linux（云主机 vm）**
- A26 定向：service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 22 = **135 passed**。
- 全量回归：**1596 passed, 2 skipped, 0 failed**（2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**：本轮 R8-R2 隔离测试未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 实测，历史 Windows 记录保留不改写。

#### 10.22.5 仍无法验证的事项与停止状态

- R7 674 条 L5 结果的稳定身份映射接入、真实外部来源装配接线仍待 NCM2 具备可隔离访问副本后；接线前不得宣称归档 / 备份来源已进入可信候选提取。
- 生产恢复率不可测：本地 NCM2 空库，跨库 NCM1→NCM2 分桶待导入真实资料后按 R5-R1 出；隔离夹具结果不冒充生产恢复率。
- 未修改 NCM1 / NCM2 正式数据库，未回填 / 撤销，未重打包 / 覆盖 / 删除 / 迁移归档，未接触缤纷 S3；未改动 R1–R7 已通过部分，未放宽安全规则；未启动广告 C2。
- 本轮通过只代表 R8-R2 两项复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；R8-R2 到此停止，等待 ChatGPT 再次独立复核。

### 10.23 R8-R2-R1：L5 凭据密封核验器 / 归档包身份一致性（复核整改，只读，未回填）

> 开工基线 `e623a19aca9f811391796e67d7aaaeed8f46c390`（R8-R2 收口 HEAD）。ChatGPT 对 R8-R2 最终复核仍暂不通过，单本候选来源定位列已通过；剩余缺口集中在 L5 凭据真实性：① 公开可构造的 `ArchiveL5Proof` 不能自证可信，必须由受控核验器真实开包流读生成；② 服务层补归档包身份一致性校验，拒绝跨包移植。本轮只做 R8-R2-R1 最小整改，不扩大范围、不启动下一批；仍为只读来源接入、候选关联与预览，未回填、未连云端 / 缤纷 S3、未绕过 R3 Writer 与 R4 准入、未开放生产写入、未改变既有 fail-closed 规则、未启动广告 C2。

#### 10.23.1 可信 L5 凭据只能由受控核验器真实流读生成

**复核指出**：`ArchiveL5Proof` 虽为 frozen dataclass，但调用方可直接实例化并填入 `verified=True`、`index_sha256`、`body_sha256`；服务层只比对字段一致性，无法区分“真实核验结果”与“手工声明对象”。

**整改口径**（`legacy_sources.py` + `tag_recovery_service.py`）：

- **密封区分产物与手工对象**：凭据新增内部密封值 `_sealed`，由模块私有令牌参与 SHA256 计算；公开构造的凭据密封为空。服务层以 `hmac.compare_digest` 重算密封值比对，手工对象密封为空必然不通过。`verified=True`、字段相等、dataclass 不可变都不再作为真实性依据。
- **唯一可信生成路径 `ArchiveL5Verifier`**：装配时对归档条目实际打开指定 ZIP 条目、按条目名唯一定位、分块流式读取正文、实时回算 SHA256，与索引记录 SHA 比对通过后才生成密封凭据。
- **核验失败一律不出凭据**：归档包不可读；条目缺失、重复（无法唯一定位）或身份不明；正文读取失败 / 条目损坏；正文回算 SHA 与索引 SHA 不一致；记录归档包身份与本包不一致；索引 SHA / 条目名为空——均返回 `None`，不产生可信凭据。
- **服务层闸门顺序**：先校验密封（核验器产物），再校验归档包身份一致、条目身份对应记录、正文 SHA == 索引 SHA、记录指纹 == 索引 SHA；任一不满足返回 `unverified`。
- **R7 674 条结果仍待接入**：稳定身份映射尚未完成，读取器默认不构造核验凭据；对应记录全部保持 `unverified`，如实记为待接入，不伪造可信 L5，不宣称已经复用。

#### 10.23.2 归档包身份一致性（拒绝跨包移植）

- 归档记录新增 `archive_id`（包名 / 稳定包标识），读取器从归档包名填入。
- 凭据 `archive_id` 必须与记录实际来源的归档包身份一致；即使条目 ID、条目名、SHA 完全相同，把一个 ZIP 的核验凭据挂到另一个 ZIP 的记录上，包身份不匹配即拒绝，不允许跨包移植。
- 缺失包身份、身份不匹配、包身份无法确认时，均不进入当前版预览。

#### 10.23.3 已通过部分保留

- 单本候选表“来源定位”列（上一轮 R8-R2 已通过）保留：候选与未关联明细使用一致定位语义（归档包名及条目、CSV 文件名及行号、JSON 文件及记录位置、备份 DB 文件名），继续走 `_mask()` 脱敏。
- 历史台账强制 `is_current=False`、未关联记录独立分组、当前版 / 历史版 / 冲突 / 待核实四组分列、隐私脱敏与只读边界均保留不变。

#### 10.23.4 改动文件与未越界边界

- 业务源码（2 个）：`src/ncm2/library/legacy_sources.py`（密封凭据结构、`archive_id` 字段、`ArchiveL5Verifier` 受控流读核验器）；`src/ncm2/library/tag_recovery_service.py`（密封校验 + 归档包身份一致性闸门）。
- 隔离测试（2 个）：`tests/test_a26_r8_legacy_sources.py`；`tests/test_tag_recovery_ui.py`。
- **未改动**：`models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

#### 10.23.5 隔离测试覆盖与回归结果

新增 / 改写定向回归：

- 手工直接构造 `ArchiveL5Proof(verified=True)`（字段全对、无密封）不可信；
- 真实隔离 ZIP → 核验器流读正文、实时回算 SHA、比对通过生成密封凭据 → 进当前版预览（正向路径，不手工构造可信凭据）；
- 正文被替换 / 损坏 → 核验失败；索引 SHA ≠ 正文 SHA → 拒绝；条目身份不一致 → 拒绝；归档包身份不一致（跨包移植）→ 拒绝；重复条目 / 无法唯一定位 → 拒绝；缺失条目 → 拒绝；无真实核验凭据的 L5 记录一律不进拟恢复简介。
- UI 唯一可信 L5 记录由真实隔离 ZIP 经核验器生成；候选行与未关联行均展示来源定位，隐私开启时定位 / 标签 / 指纹脱敏；历史版 / 未关联 / 只读用例保留。

**Linux（云主机 vm）**
- A26 定向：service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 26 = **139 passed**（14.00s）。
- 全量回归：**1600 passed, 2 skipped, 0 failed**（167.29s，107 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2-R1 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

#### 10.23.6 仍无法验证的事项与停止状态

- R7 674 条 L5 结果的稳定身份映射接入（包身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）形成后再接线；读取器 → service 的应用装配接线待 NCM2 具备可隔离访问副本。
- 生产恢复率不可测：本地 NCM2 空库，跨库 NCM1→NCM2 分桶待导入真实资料后按 R5-R1 出；隔离夹具结果不冒充生产恢复率。
- 未修改 NCM1 / NCM2 正式数据库，未回填 / 撤销，未重打包 / 覆盖 / 删除 / 迁移归档，未接触缤纷 S3；未改动 R1–R7 已通过部分，未放宽安全规则；未启动广告 C2。
- 本轮通过只代表 R8-R2-R1 两项复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；R8-R2-R1 到此停止，等待 ChatGPT 再次独立复核。



### 10.24 R8-R2-R1-R1：废除伪密封 / 包内容身份核验（复核整改，只读，未回填）

> 开工基线 `f5c18f47388d7c456b317769baf7f7b459742619`（R8-R2-R1 收口 HEAD）。ChatGPT 对 R8-R2-R1 复核仍暂不通过：来源定位列、真实 ZIP 流读与 SHA 回算路径已确认；剩余两项：① 上一轮的 `_VERIFIER_SECRET` 是公开源码固定常量、`_seal_proof` 是可导入普通函数，调用方可读取密钥自行生成合法密封值，伪造凭据通过校验；② `archive_id` 仅用文件名，不能区分同名但内容不同的归档包。本轮只做 R8-R2-R1-R1 最小整改，不扩大范围、不启动 A26 下一批；仍为只读接入、候选关联与预览，未回填、未连云端 / 缤纷 S3、未绕过 R3 Writer 与 R4 准入、未开放生产写入、未改变既有 fail-closed 规则、未启动广告 C2。

#### 10.24.1 废除硬编码密钥密封，改为进程内 fail-closed 签发边界

**复核指出**：单进程 Python 架构下不存在能防御已拥有本机代码执行权限调用方的不可伪造边界——调用方可以读到任意模块常量、调用任意函数、改任意对象字段。继续用硬编码密钥 / 私有函数 / SHA 混淆只是制造“不可伪造”假象，不是真实安全边界。

**整改口径**（`legacy_sources.py` + `tag_recovery_service.py`）：

- **删除旧攻击路径**：移除源码硬编码的 `_VERIFIER_SECRET`、可导入的 `_seal_proof` 与 `_proof_is_sealed`，不再保留任何可被读取复用的固定密钥或公开密封算法；模块内不存在上述符号（定向回归断言其已移除）。
- **不再换另一个硬编码密钥**：不新增任何固定常量参与凭据判定。
- **朴素 fail-closed 签发边界**：外部调用方直接 `ArchiveL5Proof(...)` 构造的对象，内部签发标记 `_issued` 为假，服务层一律不采信为可信 L5；唯一把 `_issued` 置真的路径是受控核验器 `ArchiveL5Verifier` 在同一受控调用链中，实际打开 ZIP 条目、流式读正文、实时回算 SHA 并与索引 SHA 比对通过后，在模块内部生成凭据。
- **边界如实标注**：该边界只区分“核验器同一调用链产物”与“外部手工声明对象”，**不宣称能防御已经可以修改本机代码 / 反射改哨兵的恶意进程**；后者属本机安全域，超出本模块能力，不夸大、不假装。
- **服务层闸门**：先校验签发标记（核验器产物），再校验归档包内容身份一致、条目身份对应记录、正文 SHA == 索引 SHA、记录指纹 == 索引 SHA；任一不满足返回 `unverified`。

#### 10.24.2 归档包身份改用整包内容流式 SHA256

- **包身份取内容而非文件名**：核验器构造时对归档包分块流式计算整包 SHA256（64KB 分块，不把大型归档整体读入内存），作为本次核验的包身份；凭据绑定该包内容身份、条目身份、索引 SHA 与正文回算 SHA。
- **服务层一致性校验**：记录所属归档包内容身份必须与凭据包身份一致；同名不同内容的 ZIP 包内容身份必不同，凭据不能互相移植；包身份缺失或无法计算时一律 `unverified`。
- **归档被替换后旧凭据失效**：包内容身份绑定内容，核验后归档被替换（重打包为另一套正文），包内容身份改变，旧凭据与重新读取得到的新包身份不匹配，服务层不予采信。
- **读取器同步**：`read_archive_zip` 产出的归档记录 `archive_id` 同样填整包流式 SHA256，保证与核验器口径一致。

#### 10.24.3 已通过部分保留

- 单本候选表“来源定位”列、历史台账强制历史、未关联记录独立分组、当前版 / 历史版 / 冲突 / 待核实四组分列、隐私脱敏与只读边界均保留不变。
- R7 674 条 L5 结果仍未形成稳定身份映射接入；读取器默认不构造核验凭据，对应记录全部保持 `unverified`，如实记为待接入，不伪造可信 L5，不宣称已经复用。

#### 10.24.4 改动文件与未越界边界

- 业务源码（2 个）：`src/ncm2/library/legacy_sources.py`（移除密封令牌 / 密封函数；`_hash_file_stream` 流式包身份；签发标记；`ArchiveL5Verifier` 包内容身份流读核验）；`src/ncm2/library/tag_recovery_service.py`（签发标记 + 包内容身份一致性闸门）。
- 隔离测试（2 个）：`tests/test_a26_r8_legacy_sources.py`；`tests/test_tag_recovery_ui.py`。
- **未改动**：`models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

#### 10.24.5 隔离测试覆盖与回归结果

新增 / 改写定向回归：

- 旧攻击路径失效：模块不再暴露 `_VERIFIER_SECRET` / `_seal_proof` / `_proof_is_sealed` 符号；
- 直接构造 `ArchiveL5Proof`（含 `verified=True`）签发标记为假，不可信；
- 真实隔离 ZIP → 核验器实际开包、流读正文、计算包 SHA 与正文 SHA 后，同一调用链才产生有效候选（正向路径，不手工构造可信凭据）；
- 归档核验后被替换，旧凭据包身份不再匹配，拒绝进入当前版预览；
- 包不可读 / 无法打开 → 包身份为空，fail-closed 不出凭据；条目重复 / 缺失 / 身份不明、正文损坏 / 被替换、索引 SHA ≠ 正文 SHA、条目身份不符、同名不同内容跨包移植、条目身份不符继续 fail-closed；
- 同名不同内容 ZIP（同文件名、不同正文）之间移植凭据必须拒绝；
- UI 唯一可信 L5 记录由真实隔离 ZIP 经核验器生成；候选行与未关联行展示来源定位，隐私开启时定位 / 标签 / 指纹脱敏；历史版 / 未关联 / 只读用例保留。

**Linux（云主机 vm）**
- A26 定向：service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 29 = **142 passed**（15.32s）。
- 全量回归：**1603 passed, 2 skipped, 0 failed**（164.63s，107 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2-R1-R1 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

#### 10.24.6 仍无法验证的事项与停止状态

- R7 674 条 L5 结果的稳定身份映射接入（包内容身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）形成后再接线；读取器 → service 的应用装配接线待 NCM2 具备可隔离访问副本。
- 生产恢复率不可测：本地 NCM2 空库，跨库 NCM1→NCM2 分桶待导入真实资料后按 R5-R1 出；隔离夹具结果不冒充生产恢复率。
- 未修改 NCM1 / NCM2 正式数据库，未回填 / 撤销，未重打包 / 覆盖 / 删除 / 迁移归档，未接触缤纷 S3；未改动 R1–R7 已通过部分，未放宽安全规则；未启动广告 C2。
- 本轮通过只代表 R8-R2-R1-R1 两项复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；R8-R2-R1-R1 到此停止，等待 ChatGPT 再次独立复核。


### 10.25 R8-R2-R1-R1-R1：核验后归档文件替换失效修复（复核整改，只读，未回填）

R8-R2-R1-R1 独立复核确认：旧硬编码密封路径已删除、进程内签发边界已如实收缩、整包内容 SHA256 已接入。本轮复核指出两个剩余缺口：

1. **核验器存在"先算身份、后打开读取"的替换窗口**：旧实现在构造时先 `open(path)` 算整包 SHA，`verify()` 再以 `ZipFile(path)` 第二次打开；两次独立打开之间文件可能被替换，导致用文件 A 的身份 SHA 为文件 B 签发凭据。
2. **服务层未复核归档当前磁盘身份**：`_l5_proof_trusted()` 仅比较 `proof.archive_id` 与 `record.archive_id` 两个内存缓存旧字符串，归档文件在核验后被替换时旧凭据仍可能被接受。

本轮只修这两个缺口及其必要测试，不扩大范围。

#### 10.25.1 核验器同一文件句柄消除替换窗口

- `ArchiveL5Verifier.__init__` 不再提前打开文件计算包身份，`archive_id` 属性返回最近一次成功核验绑定的包身份；构造时不产生可被替换的中间 SHA。
- `verify(record)` 在**同一个** `open(zip_path, "rb")` 句柄上完成：先 `seek(0)` 分块（64KB）流式读完整包计算包身份 SHA256，再 `seek(0)` 交 `zipfile.ZipFile(raw)` 解析同一份内容；条目唯一定位后流读正文回算 body SHA。
- 句柄在打开后绑定当时的底层 inode，句柄内不会因路径被替换而跳到新文件；用于签发凭据的包身份 SHA 与实际被打开读取的是同一份归档。句柄在 `finally` 关闭。
- 包身份无法计算、条目重复 / 缺失 / 身份不明、正文读取失败、索引 SHA ≠ 正文 SHA、记录包身份与本包身份不一致时，一律返回 `None`，不签发可信凭据。

#### 10.25.2 服务层凭可靠路径复核归档当前磁盘身份

- L5 最终准入闸门在既有校验（签发标记、`verified`、包身份内存一致、条目身份对应、正文 SHA == 索引 SHA、记录指纹 == 索引 SHA）之后，新增**磁盘当前身份复核**：
  - 取 `record.path`（归档文件实际路径）；仅含文件名 / locator 的字符串不算路径证据，路径为空即 fail-closed；
  - 用公开流式哈希 `hash_archive_file(path)` 重新计算归档当前磁盘内容 SHA256；计算失败 / 返回空串一律拒绝；
  - 当前磁盘 SHA 必须同时等于 `proof.archive_id` 与 `record.archive_id`，三方一致才放行；任一缺失 / 不一致均 `unverified`。
- 复用既有 `LegacySourceRecord.path` 字段，**未扩大数据模型**；`read_archive_zip` 产出的归档记录 `path = str(zip_path)`，作为服务层复核的可靠归档路径。不把内存缓存的旧 SHA 当作当前文件身份。

#### 10.25.3 已通过部分保留

- R8-R2-R1-R1 废除伪密封、进程内 fail-closed 签发边界、整包内容身份（非文件名）口径保留；
- 手工构造 `ArchiveL5Proof(verified=True)` 不可信、旧密钥 / 密封函数符号已移除；
- 来源定位列、定位语义一致、`_mask()` 脱敏、历史版本隔离、未关联独立分组、只读边界保留；
- 同名不同内容跨包移植、条目身份不符、索引 SHA ≠ 正文 SHA、重复 / 缺失条目继续 fail-closed。

#### 10.25.4 改动文件与未越界边界

- 业务源码（2 个）：`src/ncm2/library/legacy_sources.py`（核验器同句柄签发；`hash_archive_file` 公开流式身份接口；`read_archive_zip` 记录填归档实际路径）；`src/ncm2/library/tag_recovery_service.py`（L5 闸门新增磁盘当前身份复核）。
- 隔离测试（2 个）：`tests/test_a26_r8_legacy_sources.py`；`tests/test_tag_recovery_ui.py`（UI 夹具补可靠路径与签发后回填包身份）。
- **未改动**：`models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读；未连接 NCM1 / NCM2 正式库、正式资料目录或云端；未接触缤纷 S3。

#### 10.25.5 测试覆盖与回归结果

新增 / 改写用例均经服务层最终准入 `preview_for_book("b1")` → `_legacy_version` → `_l5_proof_trusted` 判定，不只测辅助哈希函数或新建核验器：

- 正向：真实隔离 ZIP 经核验器流读、计算包 SHA 与正文 SHA，文件未变化 → 有效凭据进入当前版预览；
- 反向（核验后归档变化）：核验后替换 ZIP 内容，保留原 record 与旧 proof → 拒绝；核验后删除 ZIP → 拒绝；核验后 ZIP 变为坏字节不可读 → 拒绝；
- 反向（路径缺失）：`record.path` 为空（仅留 locator 文件名）→ 拒绝，不把缓存 SHA 当当前文件身份；
- 同名不同内容 ZIP 之间移植凭据（填 B 包真实路径、挂 A 包凭据）→ 服务层重算 B 包磁盘身份与凭据 A 包身份不符，拒绝；
- 原有手工构造凭据、伪造 `verified=True`、索引 SHA ≠ 正文 SHA、重复条目 / 缺失条目 / 身份不符、L4 同 SHA 不进预览、历史台账同 SHA 仍历史、未关联不归属本书、只读无写回用例继续通过。

**Linux（云主机 vm）**
- A26 定向：service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 32 = **145 passed**（15.21s）。
- 全量回归：**1606 passed, 2 skipped, 0 failed**（166.70s，107 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2-R1-R1-R1 隔离与回归测试本轮**未在 Windows 运行**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

#### 10.25.6 仍无法验证的事项与停止状态

- R7 674 条 L5 结果的稳定身份映射接入（包内容身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）尚未形成，相关记录继续保持 `unverified`，不宣称已复用、不伪造可信 L5；映射形成后再接线。
- 生产恢复率不可测：本地 NCM2 空库，跨库 NCM1→NCM2 分桶待导入真实资料后按 R5-R1 出；隔离夹具结果不冒充生产恢复率。
- 未修改 NCM1 / NCM2 正式数据库，未回填 / 撤销，未重打包 / 覆盖 / 删除 / 迁移归档，未接触缤纷 S3；未改动 R1–R7 已通过部分，未放宽安全规则；未启动广告 C2。
- 本轮通过只代表 R8-R2-R1-R1-R1 两项复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；R8-R2-R1-R1-R1 到此停止，等待 ChatGPT 再次独立复核。





