# NCM2-P3-3-R3 · 扫描资源管理整改 · 交付说明

> 开工基线：P3-3-R2 功能提交 `377f71fb845bb0026ddde8c76e779705ef465475`；P3-3-R2 Raw 记录 `9ef9b7749c090adcd4f19f88876b16215c9d4669`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/parsers/txt.py`）。
> 复核议题：R2 独立复核发现三个资源管理问题——①章节标题用普通 list 全量累积，未按只保留末 20 条要求收口；②pending 单行缓存无长度上限，无换行 / 超长单行可能持续增长；③`_suggest_one` 先 `preview()` 再 `scan_extra()`，同一文件实际打开两次。

## 一、结论（证据优先）

### 1. 章节标题有界保留末 20 条

- `scan_extra` 章节标题容器改为 `deque(maxlen=20)`，每发现真实章节标题按原文出现顺序加入，超过 20 条自动淘汰最早标题；返回结果保持 FIFO 顺序。
- `detect_extra` 的 N1 判定语义不变：`EXTRA_RE.search(" ".join(chapters[-20:])) or EXTRA_RE.search(tail[-2000:])`；未虚构标题、未重复最后一章、未重读正文补齐样本。

### 2. pending 单行缓存有界

- 单行缓存上限 `SCAN_PENDING_MAX = 256` 字符（章节标题短行既有规则 ≤30 字符，256 留足余量）；缓存内无换行且超出上限时，该行剩余内容直接丢弃到下一个换行，不参与章节判定。
- 正常短章节标题识别不受影响；跨 64KB 块的章节标题仍由增量解码器拼回后识别；整行正文 / 整本正文不累计进 pending。

### 3. 合并 IdentifyService 文件读取

- `scan_extra` 单次扫描同时产出三类结果：开头受限样例（`HEAD_CHARS=800` 字符，读取预算 `HEAD_BYTES=64KB` 不变）、末 20 条章节标题、尾部 2000 字符；返回 `(titles, tail, head)` 三元组。
- `IdentifyService._suggest_one` 不再调用 `preview()` 二次打开同一本文件；头部规则（标题 / 作者候选）、正文首段作者兜底、番外线索全部来自这一次扫描结果。
- 普通详情正文预览 `preview()` 保持原样，既有限制读取行为、展示口径与编码识别未改动；未扩大读取权限。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/preview_service.py` | 标题 deque 末 20 有界；pending 256 字符上限；`scan_extra` 扩为三元组并在同一次扫描内产出 head 样例；常量留痕 |
| `src/ncm2/library/identify_service.py` | 待整理链路改读 `scan_extra` 三元组，移除对 `preview()` 的二次打开；头部规则 / 作者兜底 / 番外判定共用同一次扫描结果 |
| `tests/test_ncm2_p3_3_import_wiring.py` | 既有番外用例适配三元组与末 20 有界口径 |
| `tests/test_ncm2_p3_3_r2_single_scan.py` | 既有单次扫描用例适配三元组与末 20 有界口径 |
| `tests/test_ncm2_p3_3_r3_resource.py` | 新增 10 例：末 20 保留顺序、末 20 内 / 外番判定、pending 有界、跨块标题、suggest 整体单次打开、GB18030 / BOM 回归、缺失 / 守卫拒绝降级 |

## 三、资源口径台账

| 项 | 口径 |
| --- | --- |
| 单本资料整体文件打开次数 | 待整理链路 1 次（`scan_extra` 单次打开顺序扫描）；普通详情预览 `preview()` 仍为独立入口，未并入本批 |
| 章节标题最大保留数量 | 20（deque 有界，FIFO 淘汰最早标题） |
| pending 单行缓存上限 | 256 字符；超限丢弃该行剩余至下一换行 |
| 正文尾部最大保留字符数 | 2000 字符 |
| 开头样例字符上限 | 800 字符（`HEAD_CHARS`），读取预算 64KB（`HEAD_BYTES`） |
| 编码兼容 | 头部 64KB 走既有 `decode_bytes` 候选顺序（BOM / UTF-8 / GB18030 / UTF-16 / latin-1）；增量解码器逐块解码；非法字节替换符兜底；候选顺序未改 |

## 四、测试要点（隔离 SQLite + 虚构夹具，真实生产链路）

- 60 章正文只保留末 20 条，顺序正确（第 41 章 → 第 60 章）；
- 番外标记在末 20 章以内：识别 `has_extra=True`；在末 20 章之外且尾部未命中：不误判；
- 超长无换行单行：pending 不增长为整行正文，短标题仍识别，头尾样例不丢；
- 章节标题跨 64KB 块（读取块压到 120 字节）仍正确识别；
- `suggest()` 整体文件打开次数统计为 1，head / titles / tail 同源产出；
- UTF-8 / GB18030 / BOM 编码回归；文件缺失、PathGuard 拒绝保守返回 `([], "", "")`；
- R1 正文标题候选、作者保护、五组 N1 规则快照对照继续通过。

## 五、明确边界与暂缓事项

- 不改五组正则及其 N1 快照；不改末 20 章 / 尾部 2000 字番外判定语义；不改章节识别正则与优先级；不改编码探测候选顺序。
- 不扩大普通正文预览读取范围；不做正文删除、物理落盘改名、目录重命名或远端稳定名；不接云端；不解除授权 / 审计 / PolicyGate / PathGuard / fail-closed；不接触 N1 正式库、正式资料目录或真实备份；不重开 P3-2 / P3-2-R1 / P3-3 / P3-3-R1 / P3-3-R2 已通过项。

## 六、测试与证据

- 定向 / 全量结果见同目录 `_测试记录.txt`；Raw 指纹核验见同目录 `_Raw指纹核验记录.md`。

## 七、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；offscreen 结果不冒充 Windows 端到端验收结论。
