# D7-IN-2 R1/R2/R3 定向补修 交付说明（待独立复核，未验收）

> 批次性质：D7-IN-2（ZIP 安全受理与解压）首版经 ChatGPT 独立复核**暂不通过**后的定向补修。
> 本轮只修复核点名的三项问题，不进入 D7-IN-3，不扩大任务范围。
> 源码/测试提交：`ec2b1a6b420a8173c11aca5717d60b7530b974e7`，父提交
> `04b4d5d540225c20730d62dff2ad27c85818a135`（IN-2 首版台账笔）。
> 安全边界：本轮仅读写隔离临时目录与隔离 SQLite；不连真实云盘、不写正式库、不恢复小蓝
> S4、不触碰缤纷云、不执行正式迁移 / 上传 / 删除 / 覆盖；未修改 D5/D6 已批准的授权与
> 安全机制；生产可信链仍按挂账① fail-closed，未临时放行。

## 一、复核驳回项与修复对照

| # | 复核驳回问题（首版现状） | 修复位置 | 修复实现 |
|---|---|---|---|
| R1 | 先按元数据 `file_size` / `compress_size` 预检，再 `zf.read(info)` 一次性载入整条；**实际解压输出未受硬限制** | `archive/zip_extractor.py` `_stream_extract` / `extract_zip` | 改为分块流式 `stream.read(CHUNK_SIZE)` 读、逐块 `out.write` 写；逐块累计实际解压字节 `actual`；单文件实际输出超 `max_entry_bytes`、整包实际累计超 `max_total_bytes` 即抛 `_EntryLimit` 整包中止；超限前删除半成品目标；元数据声明值预检保留但不替代实际计数 |
| R2 | 条目读取 / 解压异常捕获范围不全，CRC / 流截断 / 意外 EOF / 不支持算法可能未被分类，异常可能逃出 `_ingest_archive()` 中断批次 | `archive/zip_extractor.py` `_ENTRY_READ_ERRORS` / `_classify_entry_error`；`service.py` `_ingest_archive` | 明确覆盖 `BadZipFile`（含 CRC 不符）、`EOFError`、`RuntimeError`（解压流错误）、`NotImplementedError`（不支持算法）、`OSError`、`LargeZipFile`；区分条目级 `failed` 与整包级 `ArchiveError`；条目失败删半成品、不阻断其余合规条目；`service.py` 外层新增 `except Exception` 兜底记 failed，异常不逃出中断 `import_paths()` 批次；`finally` 整体清理临时目录 |
| R3 | 无归档内目标路径唯一性检查，不同条目规范化后可能指向同一目标，逐条写入静默覆盖 | `archive/zip_extractor.py` `seen_targets` | 规范化目标路径以 `rel.lower()` 建立归档内唯一性集合；完全重复、`./` 规范化相同、大小写折叠冲突一律记入 `skipped` 拒绝，不共用落地文件、不被分别记成独立产物 |

## 二、实际解压字节如何被硬限制（R1）

1. **分块读写**：`CHUNK_SIZE = 64 KiB`，`_stream_extract` 在 `zf.open(info)` 的流式句柄上循环 `read(CHUNK_SIZE)`，不再调用 `zf.read(info)` 整条目入内存；单次缓冲区与内存峰值受分块大小约束。
2. **逐块实际计数**：每读入一块 `actual += len(chunk)`，计数对象是**实际从流读出并写出的字节**，不是条目元数据 `file_size`。
3. **两道实际限额**：
   - 单文件：`actual > limits.max_entry_bytes` → `_EntryLimit`（单文件实际输出超限）；
   - 整包：`running_total + actual > limits.max_total_bytes` → `_EntryLimit`（整包实际输出超限）。
4. **超限中止与清理**：抛 `_EntryLimit` 前 `target.unlink(missing_ok=True)` 删半成品；`extract_zip` 置 `truncated=True`，已落临时目录产物**不进入入库流水线**；`service.py` 把整包记 `STATE_FAILED`，临时目录随 `finally` `rmtree` 清理，不留半成品进库。
5. **元数据预检保留**：`file_size` / `compress_size` 预检作为快速拦截（声明明显超限直接 skipped / truncated），但明确**不替代**上面的逐块实际计数；两道检查并存。

## 三、CRC / 截断 / 不支持算法异常如何处理（R2）

| 异常类别 | 捕获类型 | 归类 | 处理 |
|---|---|---|---|
| CRC-32 校验失败 | `zipfile.BadZipFile`（`Bad CRC-32 for file ...`） | 条目级 `failed` | 删半成品，记原因“条目 CRC 校验失败或损坏”；同包其余合规条目继续 |
| 解压流错误 / 压缩数据损坏 | `RuntimeError`（deflate 解压 `invalid code lengths set` 等） | 条目级 `failed` | 记原因“解压流错误”；不伪装成功 |
| 意外 EOF / 截断 | `EOFError` | 条目级 `failed` | 记原因“条目压缩数据意外截断” |
| 不支持压缩算法 | `NotImplementedError`（`That compression method is not supported`） | 条目级 `failed` | 记原因“不支持的压缩算法” |
| 读取 / IO 错误 | `OSError`、`zipfile.LargeZipFile` | 条目级 `failed` | 记原因“条目读取失败” |
| 中央目录 / EOCD 不可读、非 ZIP 格式 | `ArchiveError`（`BadZipFile` / `OSError` 在构造期抛出） | **整包级失败** | `service.py` 记 `STATE_FAILED`，无条目产物入库 |
| 未预期异常 | 其余 `Exception` | 整包兜底 | `service.py` `except Exception` 记 failed，不逃出并中断整个批次 |

安全可继续时，单条目损坏降级为跳过该条目、其余合规条目按既定策略处理；无法安全继续（整包不可读）时整包失败、不入库。

## 四、重复目标路径如何拒绝（R3）

- 去重键：`rel.lower()`（规范化相对路径 + 大小写折叠），在解压前判定。
- 命中冲突的条目记入 `skipped`，原因“归档内重复目标路径：…（大小写折叠后冲突）”；**首条已落地产物保留**，冲突条目不写盘、不登记。
- 覆盖三类冲突：完全重复条目名；`./a.txt` 与 `a.txt` 规范化后相同；`A.txt` 与 `a.txt` 在大小写不敏感文件系统上折叠相同。

## 五、测试证据（`tests/test_ingest_archive.py`，本轮新增 13 例）

隔离临时目录 + 隔离 SQLite；除手工字节包外，样本均为真实可被 `zipfile` 写出 / 读回的字节序列。

| 新增用例 | 覆盖点 | 实测结果 |
|---|---|---|
| `test_stream_actual_entry_limit_aborts` | 真实 DEFLATE 条目流式逐块累计，实际输出超单文件上限即抛 `_EntryLimit`，半成品删除 | passed |
| `test_stream_actual_total_limit_aborts` | 整包实际累计超限：传入接近上限的 `running_total`，当前条目实际输出触发整包限额，半成品删除 | passed |
| `test_over_limit_package_no_rows_and_temp_cleanup` | 超限整包无 `BookRow` / `BookFileRow`，临时目录无半成品残留 | passed |
| `test_declared_size_mismatch_treated_as_failed` | 元数据大小造假（声明与实际不符）：解压层 CRC / 一致性校验失败，条目记 failed、不落地 | passed |
| `test_crc_error_member_failed` | 中央目录可读、条目 CRC 不符 → 条目级 failed，含 CRC 原因，不落地 | passed |
| `test_unsupported_algorithm_member_failed` | 手工构造 method=99 条目 → 读取期真实抛 `NotImplementedError`，记“不支持的压缩算法” | passed |
| `test_deflate_corruption_member_failed` | 翻转 deflate 压缩流首字节 → 条目级 failed（解压流错误） | passed |
| `test_corrupt_member_keeps_valid_one` | 单条目损坏不阻断同包合规条目：坏条目 failed，好条目 extracted | passed |
| `test_truncated_central_directory_is_package_failure` | 砍尾 40 字节致中央目录 / EOCD 损坏 → 整包级 `ArchiveError` | passed |
| `test_bad_archive_does_not_block_next_package` | 批次内坏包 failed 不阻断后续其他 ZIP 受理入库 | passed |
| `test_duplicate_exact_name_rejected` | 完全重复条目名：只留首条，重复条目录 skipped，前条内容不被替换 | passed |
| `test_dot_normalized_path_collision_rejected` | `./甲.txt` 与 `甲.txt` 规范化冲突，拒绝后者 | passed |
| `test_case_fold_collision_rejected` | `A.txt` / `a.txt` 大小写折叠冲突，拒绝后者，不共用落地文件 | passed |

### 测试构造限制（如实记录，不冒充覆盖）

- **声明大小与实际不符的样本**：Python 标准库 `zipfile` 解压层会对 CRC-32 / 条目大小做一致性校验；手工把 `file_size` 改小而保留真实压缩数据时，会先在解压层抛 `BadZipFile`（CRC 不符），到不了 extractor 的实际计数分支。该场景在本轮被归为条目级损坏 failed；实际逐块计数硬限额由前两个 `_stream_extract` 单元用例直接在流式层真实触发 `_EntryLimit` 证明，集成层用例证明超限无入库与清理。
- **不支持算法（method=99）**：标准库 `writestr` 在写入期即拒绝未知压缩方法，无法用内存 API 造出“中央目录含 method=99”的包；本轮用手工拼装 ZIP 字节流（local header + central directory + EOCD）真实构造，读取期由标准库抛 `NotImplementedError`。
- **加密条目**：沿用首版限制，标准库 `writestr` 重置 `flag_bits`，内存无法构造真实加密 ZIP；加密判定仍以桩对象单测覆盖 `is_encrypted_member`，真实加密包端到端分支留后续补测。
- 既有 IN-1 28 例、IN-2 首版 22 例断言口径继续沿用；两处限额用例的原因文案随新实现更新（“单文件上限”“总量”），判定口径未下调。

## 六、分组回归读数（本轮真实运行，日志见同目录 `stage2d-impl_D7-IN-2R123_*_result.txt`）

| 分组 | 实际数量 / 通过 / 失败 / 跳过 |
|---|---|
| 编译 / 导入 | `IMPORT_OK` 75 modules（Python 3.12.11） |
| ingest 定向（pipeline 28 + archive 35） | 63 passed，0 failed，0 skipped |
| 非 UI base（排除 Qt / UI / D6-D 独立进程组） | 615 passed，0 failed，0 skipped |
| Qt 三路径独立进程（`test_d5_three_paths_chain.py`） | 19 passed，0 failed，0 skipped |
| UI 三文件独立进程 | 8 + 5 + 12 = 25 passed，0 failed，0 skipped |
| D6-D 三文件独立进程 | 15 + 7 + 13 = 35 passed，0 failed，0 skipped |

base 615 = 首版基线 602 + 本轮归档新增 13；既有 IN-1 28 例全绿，无回归。

## 七、明确局限与未接通项（不冒充已完成，挂账不销账）

- **RAR / 7z / tar / gz 解压未接通**：仅识别留痕；`/usr/bin/unar` 等外部后端尚未在条目限额、路径穿越、软链与隔离目录约束下完成校验，本批不接入，不为过测试接入未经审计的外部解压后端。
- **生产可信链未接通**：handler 仍受挂账①阻断，`grant_tasks` 注入即 fail-closed；本批未伪造 HOME/OFFICE 模式、授权来源或确认凭证。
- **TOCTOU 沿用已知局限**：解压产物复核未做 inode / mtime 快照比对；归档条目在读取前未做二次快照。
- **临时目录崩溃残留**：进程被强杀后的目录清理归既有任务恢复专题，本轮未覆盖。
- **重复路径去重未登记失败条目键**：条目解压失败（failed）时其目标键不进 `seen_targets`；因失败条目无落地文件，后续同名条目再试不会造成覆盖，残留影响仅为重复尝试一次，留待后续专题评估。
- **未做章节结构解析、版本自动归并、完整广告规则精洗**；`body_cleaned` 口径沿用 IN-1。
- **挂账延续**：D5 十项挂账、D3 未验证项、D7 UV 清单继续保留，本批未销账；未连接真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云。

## 八、结论

本批仅完成 D7-IN-2 复核点名的三项定向补修（流式实际字节限额、条目异常分类收口、归档内路径去重）与回归；**不代表 D7-IN-2 验收通过，不代表 D7 通过或 NCM 2.0 正式可用**。等待 ChatGPT 再次独立复核；复核通过前不进入 D7-IN-3，不开展云端业务、章节解析、版本归并或其他 D7 子任务。
