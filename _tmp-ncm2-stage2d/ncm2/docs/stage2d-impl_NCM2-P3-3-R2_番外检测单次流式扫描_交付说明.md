# NCM2-P3-3-R2 · 番外检测单次流式扫描 · 交付说明

> 开工基线：P3-3-R1 功能提交 `882e31fe283931d1e5301a98b961db282748c489`；P3-3-R1 Raw 记录 `7f9b9277441e364270fa1d5972d6205dff656449`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/parsers/txt.py`）。
> 复核议题：R1 为番外检测新增的 `chapter_titles` / `body_tail` 两个方法各自 `p.read_bytes()` 一次性读取并解码整本正文，`IdentifyService._suggest_one` 随后各调一次，每本资料待整理扫描完整读取至少两遍，与 PreviewService 既有受限读取设计冲突。

## 一、结论（证据优先）

### 1. 单次打开、一次顺序扫描，章节标题与尾部窗口同源

- `PreviewService` 删除 `_read_decoded` / `chapter_titles` / `body_tail` 三个整本读取入口，新增只读方法 `scan_extra(book_id) -> (list[str], str)`：一次打开文件，按 64KB 块顺序读取增量解码，同一次扫描内收集章节标题、维护正文尾部 2000 字符，一次返回。
- `IdentifyService._suggest_one` 对同一本资料只调用一次 `scan_extra`，章节标题列表与尾部 2000 字样例来自同一次扫描；不再有第二遍整本读取 / 解码。
- 章节标题为短行元数据，按出现顺序全部保留；末 20 章切片仍由 `detect_extra` 按 N1 语义 `chapters[-20:]` 完成；正文文本只累计尾部 2000 字符，扫描过程中不把整本正文载入内存。

### 2. 编码探测口径与既有受限预览一致

- 头部 64KB 样例走既有 `decode_bytes` 候选顺序探测（BOM → UTF-8 严格 → GB18030 / UTF-16 / latin-1），流内后续字节按探测到的编码用增量解码器逐块解码，非法字节以替换符兜底。
- 不改变既有编码识别语义；头部样例不足以判定的边界在本批如实留档（见第五节）。
- 章节行匹配规则复用 `completion.match_chapter_line`（从 `analyze_chapters` 抽出，正则、短行排除规则与顺序不变），不重复实现规则。

### 3. 保守降级边界

- 路径守卫复核拒绝 / 文件缺失 / 是目录 / 编码探测失败 / 解码失败 / 读取失败：`scan_extra` 返回 `([], "")`；调用方不得把空样本当作「无番外」的可信证据，不构造虚假章节标题或尾部样本。
- 未新增读取权限；PathGuard / read_policy / 来源路径约束原样保留；普通正文预览（`preview`）的既有限制读取行为未改动。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/ingest/completion.py` | 抽出可复用的 `match_chapter_line(line)`；`analyze_chapters` 循环改走该匹配，规则 / 顺序不变 |
| `src/ncm2/library/preview_service.py` | 删除三个整本读取入口；新增 `scan_extra` + `_scan_one_pass` 单次流式扫描（头部探测编码 → 增量解码 → 章节行收集 → 尾部 2000 字符窗口） |
| `src/ncm2/library/identify_service.py` | 待整理链路改调一次 `scan_extra`，章节标题与尾部样例同源；注释留痕 |
| `tests/test_ncm2_p3_3_import_wiring.py` | 既有 3 例直接调用改走 `scan_extra`，断言口径不变 |
| `tests/test_ncm2_p3_3_r2_single_scan.py` | 新增 7 例：单次打开 / 字节读尽、大文件尾部窗口、GB18030、UTF-8、缺失文件、空文件、服务层单次调用 |

## 三、N1 语义对齐点（`parsers/txt.py` L299）

- 番外判定：`EXTRA_RE.search(" ".join(chapters[-20:])) or EXTRA_RE.search(text[-2000:])`——末 20 章标题 ∨ 尾部 2000 字，本批未改判定语义，未改 `detect_extra` 与 `EXTRA_RE`。
- 五组规则（`TITLE_PATTERNS` / `AUTHOR_PATTERNS` / `SUSPECT_AUTHOR_RE` / `NOT_A_NAME_RE` / `EXTRA_RE`）pattern、flags、顺序本批未触碰。

## 四、测试要点（隔离 SQLite + 虚构夹具，真实生产链路）

- 单次打开：计数包装 `Path.open`，断言 `scan_extra` 全程打开 1 次、累计读取字节数等于文件实际字节；章节标题与尾部样例正确。
- 大文件（60 章）：章节标题按序保留全部 60 条，末 20 章切片位置正确；尾部 ≤2000 字符且等于原文 `body[-2000:]`；扫描不累计完整正文。
- 编码回归：UTF-8 章节标题 / 尾部正确；GB18030 正文经既有探测口径解码出章节标题；BOM（utf-8-sig）增量解码器不残留 BOM。
- 保守降级：文件缺失、空文件均返回 `([], "")`，不误报番外。
- 服务层：`IdentifyService.suggest` 对同一本书只触发一次 `scan_extra`。
- 既有回归：导入期标题候选保留 / 作者保护 / 五组规则快照对照 / 完结扫描 / 识别服务全部通过。

## 五、明确边界与暂缓事项

- 编码探测按头部 64KB 样例判定，与既有受限预览同一口径；若头部样例无法区分候选编码，流内后续字节按探测结果增量解码、非法字节替换符兜底，不静默改写编码识别结论。
- 章节标题列表全量保留（短行元数据），末 20 章切片仍在 `detect_extra`；未在扫描侧截断标题列表，避免改变 N1 `chapters[-20:]` 的可观察语义。
- 不重写五组正则；不改 R1 已修复的标题候选保留与优先级；不改章节识别算法；不做正文删除、物理落盘改名、目录重命名或远端稳定名；不接云端；不解除授权 / 审计 / PolicyGate / PathGuard / fail-closed；不接触 N1 正式库、正式资料目录或真实备份；不重开 P3-2 / P3-2-R1 / P3-3 / P3-3-R1 已通过项。

## 六、测试与证据

- 定向 / 全量结果见同目录 `_测试记录.txt`；Raw 指纹核验见同目录 `_Raw指纹核验记录.md`。

## 七、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；offscreen 结果不冒充 Windows 端到端验收结论。
