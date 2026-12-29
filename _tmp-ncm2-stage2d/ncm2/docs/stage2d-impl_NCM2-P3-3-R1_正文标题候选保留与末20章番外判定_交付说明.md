# NCM2-P3-3-R1 · 正文标题候选保留 + 末20章番外判定语义修复 · 交付说明

> 开工基线：P3-3 功能提交 `e938c2ffad773d223c935d612e4fb998aeffb3e9`；P3-3 Raw 记录 `9ad177b9d293b47805941f96e886d6b92a88af94`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/parsers/txt.py`）。
> 复核议题：P3-3 独立复核发现两处 N1 语义迁移缺口——①正文规则抽出的标题候选在导入期被文件名 stem 顶掉后局部丢弃，未作为独立候选保留；②番外判定只把最后一章标题喂入 `detect_extra`，不等价 N1 的 `chapters[-20:]` 末 20 章语义。

## 一、结论（证据优先）

### 缺口 A：正文规则标题候选导入期不可达

- `ExtractedMeta` / `IngestItemResult` 各增一个兼容增量字段 `meta_title`（默认空串），独立保存正文头部规则抽出的标题候选，不覆盖最终 `title`。
- `metadata.extract_meta` 无论最终标题是否采纳正文规则值，都把 `body_title` 写入 `meta_title`；最终标题优先级保持 N1 口径：sidecar > 文件名 > 正文规则 > 通用首行。
- 四条成功导入路径（新入库 / 候选 / 同路径更新 / 重复补来源）的 `IngestItemResult` 均带出 `meta_title`，供后续识别归组 / 待整理使用；待整理链路 `FileParse.meta_title` 仍由只读预览正文头部规则提取，库内已有标题受保护。
- 未把正文规则标题强行覆盖最终 title；未清空文件名 stem 或伪造输入。

### 缺口 B：末 20 章番外判定语义

- `PreviewService` 新增只读方法 `chapter_titles(book_id)`：复用既有章节扫描 `analyze_chapters`，经 PathGuard 复核后只读解码正文，返回按出现顺序识别出的章节标题列表；守卫 / 读取 / 解码 / 扫描任一失败返回空列表，不写库、不动文件。
- 新增只读方法 `body_tail(book_id, n=2000)`：返回正文尾部 2000 字（对齐 N1 `parse_txt` 的 `text[-2000:]` 番外线索窗口）；失败返回空串。
- `IdentifyService._suggest_one` 用真实章节标题列表 + 尾部 2000 字喂入 `detect_extra`；不再用最后一章重复填充章节样本，也不虚构章节列表；预览未装配 / 读取失败时章节样本为空，番外判定仅依赖尾部样例，保守不误报。
- `IdentifySuggestion` 增加兼容增量字段 `has_extra`（只读建议，不回写库），透传引擎 `ident.has_extra` 供链路测试与后续展示。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/ingest/models.py` | `ExtractedMeta.meta_title`、`IngestItemResult.meta_title` 增量字段（默认空串，旧调用方不感知） |
| `src/ncm2/library/ingest/metadata.py` | `extract_meta` 把 `body_title` 独立写入 `meta_title`，不覆盖最终 `title` |
| `src/ncm2/library/ingest/service.py` | 四条成功导入路径结果带出 `meta_title=meta.meta_title` |
| `src/ncm2/library/preview_service.py` | 新增只读 `_read_decoded` / `chapter_titles` / `body_tail`；复用 `analyze_chapters`；不写库 |
| `src/ncm2/library/identify_service.py` | 章节标题列表 + 尾部 2000 字接入 `detect_extra`；`IdentifySuggestion.has_extra` 增量透传 |
| `tests/test_ncm2_p3_3_import_wiring.py` | 新增 7 例：导入标题候选保留 3 例 + 待整理番外判定 4 例 |

## 三、N1 语义对齐点（`parsers/txt.py` L299 / L301-312）

- 番外判定：`EXTRA_RE.search(" ".join(chapters[-20:])) or EXTRA_RE.search(text[-2000:])`——真实末 20 章标题 ∨ 尾部 2000 字。
- 标题 / 作者提取：头部 `HEAD_CHARS=20000` 窗口；作者命中后剥尾部「著 / 作」，章标题 / 书名号 / 超长 >24 / 小标题任一命中即置空。本批未重写五组正则，未改 pattern、flags、顺序。

## 四、测试要点（隔离 SQLite + 虚构夹具，真实生产链路）

导入期（`IngestService`）：
- sidecar 标题 + 正文规则标题并存：最终 title 取 sidecar，`meta_title` 保留正文规则候选；
- 文件名 stem 标题 + 正文规则标题并存：最终 title 取 stem，`meta_title` 保留正文规则候选；
- 无正文标题规则命中：`meta_title` 为空（兼容既有行为）。

待整理（`IdentifyService`）：
- 番外标记在倒数第 20 章以内、不在最后一章：仍识别为含番外；
- 番外标记在末 20 章之外、尾部 2000 字未命中：不误判；
- 尾部 2000 字命中番外类词：识别为含番外；
- 本地文件缺失 / 预览失败：章节样本为空、尾部为空，保守返回 `has_extra=False`，不伪造样本。

既有保护保持不变：文件名作者优先级、数据库已有作者 / 标题保护、编码探测、章节识别、作者无效核验与导入回归均保留。

## 五、明确暂缓 / 禁止事项

- 不重写五组正则，不改其 pattern、flags、顺序；不改章节识别算法；
- 不做正文删除、物理落盘改名、目录重命名或远端稳定名；不接云端，缤纷 S3 暂停；
- 不解除授权、审计、PolicyGate、PathGuard、fail-closed；不接触 N1 正式库、正式资料目录或真实备份；
- 不重开 P3-2、P3-2-R1 及 P3-3 已通过的纯函数规则对照。

## 六、测试与证据

- 定向 / 全量结果见同目录 `_测试记录.txt`；Raw 指纹核验见同目录 `_Raw指纹核验记录.md`。

## 七、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；offscreen 结果不冒充 Windows 端到端验收结论。
