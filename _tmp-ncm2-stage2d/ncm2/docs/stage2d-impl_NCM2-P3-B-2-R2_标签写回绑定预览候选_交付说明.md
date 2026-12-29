# NCM2-P3-B-2-R2 · 标签写回绑定已确认预览候选 · 交付说明

> 开工基线：NCM2 功能提交 `cd9c576bf5a1711f148bf83a938f0fd68a3d8773`；Raw 留证 `fd3256bc1165df879e52ebc163bff430f4cfdc32`（= `origin/main`，开工前 `git fetch` 核对 local HEAD = origin/main，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3-B-2（G2 简介/标签批量重抽 + G7 后台完结扫描任务化）复核后定点修复；只修标签写回候选绑定缺口，不扩大施工范围。

## 一、结论（证据优先）

### 1. 已确认缺陷

`scope()` 已把 `new_tags` 保存进预览白名单快照，但 `apply()` 在 `override_tags=True` 时，没有核对调用方传入的 `chosen_tags` 是否等于快照中的 `new_tags`，也没有要求它与当前重新抽取的 `fresh.new_tags` 一致。调用方可以利用某本书的有效预览白名单，写入预览时未展示、未确认的另一组标签。

### 2. 本批修复（最小改动，仅服务层标签写回复核）

`library/reextract_service.py` 的 `apply()` 在标签写回前新增三道候选绑定校验（按标签集合 `(g, t)` 归一比对）：

- 快照候选非空：`snap["new_tags"]` 为空则拒绝，要求重新预览；
- 传入候选一致：`chosen_tags` 必须与快照 `new_tags` 同集合，否则拒绝「传入标签与已确认预览候选不一致」；
- 实时重扫一致：当前重新扫描的 `fresh.new_tags` 必须与快照候选同集合，否则拒绝「预览后标签候选已变化」，要求重新预览。

校验通过后，写回采用快照保存的候选 `snap["new_tags"]`，不再直接采信调用方传入的标签串。

### 3. 边界与既有口径保留

- 仅凭 `book_id` 在白名单中不再允许任意标签内容写入；`override_tags=True` 只表示允许覆盖已有非空标签，不构成绕过预览候选确认的授权。
- `override_tags=False` 继续严格保护已有非空标签；`TAG_SAME` / `TAG_EMPTY` 继续不产生无意义写回或覆盖。
- 结构化 JSON 标签及原分组保留，未退回逐字符拆分（`merge_groups` 结构化解析为 R1 既有修复，本批未改）。
- 简介候选仍沿用现有人工修改复核规则，未误伤简介编辑能力。
- 来源 SHA256 / 字节数、旧简介 / 旧标签、`updated_at`、Writer、`METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、乐观并发与 fail-closed 全部保留，未放宽。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/reextract_service.py` | `apply()` 标签写回前新增快照候选非空 / 传入一致 / 实时重扫一致三道绑定校验；写回采用快照候选；`apply` 文档字符串补充绑定口径 |
| `tests/test_ncm2_p3_b2_reextract_completion.py` | 新增 R2 用例 A–F；补 `BODY_B` 语料、`_tag_pairs` / `_rewrite_source` 辅助 |

> 本批未改 `tags.py`、`identify_service`、`CompletionBatchService`、`CompletionScanService`、`PendingService`、`writer.py` 既有业务逻辑；未改 G7 任务中心任何实现。

## 三、N1 → N2 功能映射（R2 定点修复）

| 项 | N1 口径（固定 SHA `eaa36658`） | N2 落点 | R2 状态 |
| --- | --- | --- | --- |
| 写回绑定预览候选 | 回填只能落此前确认过的候选，不能借有效白名单写入未确认内容 | `ReextractService.apply()` 标签绑定快照 `new_tags`，并与实时重扫一致 | R2 修复；此前只验 book_id 与旧值 |
| 显式覆盖授权 | 覆盖已有非空标签须明确授权；授权不等于替换候选 | `override_tags=True` 仅放开保护，仍受候选绑定校验 | 对齐 N1 保守口径 |
| 标签无变化 / 为空 | `same` 不重复写、`empty` 不得覆盖 | `TAG_SAME` / `TAG_EMPTY` 既有分支保留 | 未改 |
| 简介人工编辑复核 | 人工改候选须重判四态 | 简介分支既有 `intro_clean.judge` 复核 | 未改，未误伤 |

### 未迁入（本批边界外，沿用 B-2 / R1 结论）

| N1 调用链 | 现状 |
| --- | --- |
| G2 结果接入新 UI 批量勾选页 | 服务层已就位；UI 接线属后续批次，本批未新增或改动 UI |
| 导入期入库时自动 `extract_tags` / `summary_of` | 纯函数就位；导入链路后续批次接 |
| 归档包内条目 / 云端副本重抽 | 本批仅本地当前版本；无可核验凭据记跳过 |

## 四、安全边界与 fail-closed 门禁

- 写回统一经 `METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、Writer 与乐观并发复核；审计不可用、授权不成立、来源指纹无法确认时 fail-closed。
- 预览与实际写回使用同一批用户明确确认的范围（白名单快照）；不以当前列表 / 查询结果冒充已确认集合；标签候选同样绑定快照，不得用实时新候选或调用方自填候选替代。
- 不绕过 PathGuard / read_policy；未扩大正式环境权限；未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / PDF / MOBI / AZW 等格式保持 unsupported。
- 未自动覆盖已有标签 / 来源平台；未新增批量回填、清洗、重抽任务；未新增或改动 UI；未改 G7 与任务中心；未解除任何生产安全门禁，不改变生产授权挂账状态。

## 五、测试要点（隔离夹具）

- R2 用例：A 正常流程（候选 A + override=True 写回 A，库内标签与快照一致）；B 传入被替换的 B 拒绝、库内标签不变；C 快照候选与实时重扫漂移拒绝；D 来源重扫结果变化（正文换为另一套标签）拒绝并要求重新预览；E 默认保护（候选一致、override=False 仍不覆盖）；F scope 外 book_id 仍拒绝。
- 所有拒绝用例核对数据库最终值，不只看返回状态。
- 既有 R1 A–F、结构化 JSON 分组保留与自由文本编辑兼容用例全部继续通过；既有 N1 固定 SHA 对照套件（B1）与全量回归保留。

## 六、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。服务层无平台相关 API，Windows 行为差异留待后续实机回归覆盖。
