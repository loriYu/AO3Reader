# D7-IN-1R2b UTF-8 快捷分支可信度补修说明

> 状态：待独立复核，未验收。本轮仅处理「UTF-8 快捷分支绕过可信度检测」一项，不重做 R1/R3/R4/R5。
> 安全边界：未连真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云；生产可信链仍按既有 fail-closed 处理，未临时放行。

## 一、提交链（固定 SHA）

| 笔别 | 完整 SHA | 父提交 SHA | 范围 |
| --- | --- | --- | --- |
| 源码 / 测试 | `c743f1489cd94f5e254260a4bbe7c57e083a23e9` | `182a379027042b57b9480f77834ec4bd7995af30` | 1 源码 + 1 测试 |
| 台账 / 日志 | 本笔（提交后回填） | `c743f1489cd94f5e254260a4bbe7c57e083a23e9` | 本说明 + 5 份回归日志 |

相对基线 `182a379`：2 文件，59 插入 / 5 删除（源码 `encoding.py` 15 行、测试 49 行）。

### 源码固定 SHA raw 链接（`c743f148`）

- `src/ncm2/library/ingest/encoding.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c743f1489cd94f5e254260a4bbe7c57e083a23e9/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/encoding.py
- `tests/test_ingest_pipeline.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c743f1489cd94f5e254260a4bbe7c57e083a23e9/_tmp-ncm2-stage2d/ncm2/tests/test_ingest_pipeline.py

## 二、问题与修复

### 复核发现

`encoding.py` 两条 UTF-8 快捷返回路径在解码成功后直接置 `reliable=True`，未经过 `_assess_reliable()`：

1. UTF-8 BOM 分支（`data[:3] == b"\xef\xbb\xbf"`）；
2. 普通 UTF-8 严格解码成功且无替换符分支。

合法 UTF-8 字节序列中即使含大量 NUL / 异常控制字符，也会被直接判为可信正文；可读率门槛未覆盖全部编码分支。

### 修复位置（`src/ncm2/library/ingest/encoding.py`）

- BOM 分支：解码后调 `_assess_reliable("utf-8-sig", text_bom, text_bom.count("�"))` 取可信度，不再硬编码 `reliable=True`。
- 普通 UTF-8 分支：调 `_assess_reliable("utf-8", text_utf8, 0)` 取可信度。
- 口径：UTF-8 严格解码成功只说明字节符合编码规则，不证明正文可读；门槛沿用既有 GB18030/UTF-16 档（≥0.60），未降低 GB18030 / UTF-16 / Latin-1 既有门槛；未删除控制字符、未自动修改原始文件。

低可信 UTF-8 结果沿用现有 `STATE_UNRELIABLE` 处理（`service.py:201-209`，本批未改）：不写 books / book_files，保留 SHA256、路径、大小、编码与原因，`needs_confirm=True`，不静默丢弃原始字节。

## 三、新增测试（`tests/test_ingest_pipeline.py`）

测试样本均为**真正通过 UTF-8 严格解码**的字节序列（NUL / 控制字符是合法 ASCII UTF-8），不以解码失败的乱码样本代替：

| 测试名称 | 断言 | 结果 |
| --- | --- | --- |
| `test_utf8_bom_normal_reliable` | 正常带 BOM UTF-8 正文 → `STATE_INGESTED`，`encoding="utf-8-sig"`，`encoding_reliable=True` | passed |
| `test_utf8_with_nul_marked_unreliable` | 合法 UTF-8 + 200 个 NUL → `STATE_UNRELIABLE`，`encoding="utf-8"`，`encoding_reliable=False`，`needs_confirm=True`，保留 SHA/大小/原因，两表 0 记录 | passed |
| `test_utf8_bom_with_control_chars_marked_unreliable` | BOM + 异常控制字符序列 → `STATE_UNRELIABLE`，`encoding="utf-8-sig"`，`encoding_reliable=False`，两表 0 记录 | passed |

既有 `test_utf8_text_reliable`（正常 UTF-8 可信）保留；GB18030 / UTF-16 / Latin-1 既有门槛与用例未改。

## 四、分组回归结果（隔离环境，本轮实测）

| 分组 | 结果 | 日志 |
| --- | --- | --- |
| ingest 定向（`test_ingest_pipeline.py`） | 28 passed（25 + 新增 3） | `stage2d-impl_D7-IN-1R2b_ingest_result.txt` |
| base 非 UI | 580 passed | `stage2d-impl_D7-IN-1R2b_base_result.txt` |
| Qt 三路径（独立进程） | 19 passed | `stage2d-impl_D7-IN-1R2b_qt3paths_result.txt` |
| UI 三文件（独立进程） | 8 + 5 + 12 = 25 passed | `stage2d-impl_D7-IN-1R2b_ui_result.txt` |
| D6-D 三份（定向，独立进程） | 15 + 7 + 13 = 35 passed | `stage2d-impl_D7-IN-1R2b_d6d_result.txt` |
| 全模块导入编译 | IMPORT_OK，70 modules | `stage2d-impl_D7-IN-1R2b_compile_import_result.txt` |

## 五、未接通与边界（延续上一批，未改动）

- 生产可信链受挂账①阻断：ModeRegistry / ContextProvider / PolicyGate 未装配，新入库对象授权快照模型未定型；handler 在 `grant_tasks` 注入下 fail-closed，不回退无授权直跑。
- 本轮未开始：ZIP/RAR 解压、章节结构解析、版本自动归并、云端业务、旧库迁移。
