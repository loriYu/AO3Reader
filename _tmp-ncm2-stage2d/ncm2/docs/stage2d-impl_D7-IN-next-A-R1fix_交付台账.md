# NCM 2.0 · D7 IN-next-A 复核整改（R1fix）交付台账

> 性质：本台账是 IN-next-A 独立复核后的**定向整改**记录，不是新批次，不改变原定 D7 范围。
> 首轮交付台账见 `stage2d-impl_D7-IN-next-A_交付台账.md`（历史记录不覆盖、不改写）。
> 本批**未自行宣布验收通过**，提交链与材料交 ChatGPT 独立复核。

## 一、整改背景与三处缺口（复核结论 → 修复）

| 编号 | 复核发现的缺口 | 修复（源码事实，可核对行号） |
|---|---|---|
| A | 免查重对未接入真实入库调用：`dedupe.lookup` 的 `self_book_id` 仅在单元测试中传参，服务层查重调用未透传当前待入库资料的既有身份，排除对在真实链路不生效 | `service.py` `_process_one` 查重会话内按 `display`（source_path）查 `BookFileRow` 取得既有 `book_id` 作为 `self_book_id` 传入 `dedupe.lookup`；查不到既有身份传 `None`（保守：不套用任何排除对）。`dedupe._is_distinct` 严格限定在当前主体 ↔ 该既有书之间，不扩大为全局免查重 |
| B | 标题归一未完整参与查重：查询按原始 `books.title == title` 过滤，括号 / 空白 / 标点差异归一后相等但原始不等的书查不出来；归一值只存进候选记录 | `dedupe.lookup` 遍历既有 `BookRow`，在 Python 内以归一标题（去装饰括号、压掉全部空白、小写）比对；原始标题保留在 `books.title`。作者约束保留：待入库有作者时必须作者归一相等才判题名作者候选；待入库缺作者才走 `title_only` |
| C | 章节顺序检测先排序再判断：`numbers_sorted = sorted(numbers)` 后再判重复 / 跳号，乱序（编号回退）识别不到，`chapter_numbers` 输出排序后序列 | `completion.analyze_chapters` 的 `numbers` 保留**原文出现顺序**：重复按集合去重判断；乱序按原文相邻编号回退（`curr < prev`）判断；跳号（缺号）仅在排序后的编号集合上比较相邻差；`chapter_numbers` 输出原文顺序 tuple |

### 调用链（A / B / C 实际经过的代码路径）

- 入库编排：`IngestService.import_paths` → `_ingest_file` → `_process_one`（路径二次守卫 → 读字节 → 指纹 → 编码回收 → `extract_meta` → 完结识别 → `analyze_chapters` 线索 → 查重 → `_persist` / `_record_candidate`）。
- 查重：`_process_one` 会话内取既有来源身份 → `dedupe.lookup(session, sha256, title, author, self_book_id=...)` → 哈希命中 `duplicate`；否则归一标题 + 作者约束比对 → `candidate` / `new`。
- 章节线索：`analyze_chapters(body)` 产出 `CompletionSignal`（state / reason / chapter_count / chapter_numbers / evidence / tail），只接入结果留痕，**不回写** `books.completion`。

## 二、源码改动文件（源码 / 测试笔）

| 文件 | 增 / 删 | 说明 |
|---|---:|---|
| `src/ncm2/library/ingest/completion.py` | 30 / 14 | 章节编号保留原文顺序；乱序 / 重复 / 跳号分流；`chapter_numbers` 原文顺序；原因区分三类结构问题 |
| `src/ncm2/library/ingest/dedupe.py` | 30 / 26 | 归一标题参与匹配；作者约束保留；自身跳过与免查重限定两本；空标题早退 |
| `src/ncm2/library/ingest/service.py` | 11 / 1 | 查重会话取既有来源身份并透传 `self_book_id` |
| `tests/test_ingest_innext_a.py` | 176 / 0 | 新增 11 例服务层 / 边界用例，文件合计 **29 例** |

- 源码 / 测试笔完整 SHA：`4a900cf90173acafc370c39ebc0ec290e4060257`
- 父 SHA：`0c2c8120b27499290f86b9a926411e4cc9c69b98`
- 合计 **4 文件，+247 / −41**（逐文件 numstat 见 `git show --numstat`）。

## 三、新增测试清单（11 例，服务层 + 边界）

### A 免查重对接真实入库链路
1. `test_service_distinct_pair_excludes_on_reingest`：再处理场景同路径既有身份作为 self 透传；已登记 A↔B 对后 B 不再被列候选，自身旧记录不与自己比对。
2. `test_distinct_pair_only_scoped_to_registered_pair`：免查重对只作用于已登记两本；第三本同名同作者不在对中，仍正常列候选。
3. `test_distinct_pair_different_identity_not_exempted`：身份不匹配时，A-B 对不能豁免未登记进对的第三书，不被错误放行。

### B 归一标题参与查重（保留作者约束）
4. `test_normalized_title_variants_match_candidate`：书名号 / 空白差异归一后标题相等、作者相同 → 题名作者候选；原始标题保留在结果。
5. `test_normalized_title_diff_author_not_candidate`：归一标题相等但作者不同 → 不判候选（作者约束未被标题相同突破）。

### C 章节顺序检测
6. `test_chapter_continuous_no_partial`：编号连续 1,2,3 不报结构存疑，`chapter_numbers == (1,2,3)`。
7. `test_chapter_missing_number_flagged_jump`：缺章 1,3 → partial，原因含「跳号」。
8. `test_chapter_out_of_order_keeps_original_sequence`：乱序 1,3,2 → partial，`chapter_numbers == (1,3,2)` 原文顺序不排序，原因含「乱序」。
9. `test_chapter_duplicate_number_flagged`：重复编号 1,2,2 → partial，原因含「重复」，顺序保留。
10. `test_chapter_mixed_number_formats_ordered`：中文 / Chapter / 阿拉伯混合编号归一后连续，不报存疑。
11. `test_chapter_unclear_stays_unknown`：仅零散章节标题、无完结 / 未完标记 → 保留 unknown，不武断完结。

> 既有 18 例全部保留并复跑；反向核验：撤掉 self 透传后例 1 转红、退回原始标题比对后例 4 转红，证明新增用例真实覆盖缺口。

## 四、测试结果（实际运行）

### Linux（vm）Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1

| 分组 | 结果 |
|---|---|
| ingest 定向（pipeline + archive + innext_a + migration + database） | **112 passed**, 0 failed, 1 warning |
| base（排除 7 个独立进程文件） | **651 passed**, 0 failed, 1 warning |
| Qt 三路径链 | **19 passed** |
| UI 三文件 | **25 passed** |
| D6-D 三文件 | **35 passed** |
| 编译 / 导入 | **IMPORT_OK 76 modules**，0 失败 |

### Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定 `4a900cf`；Win NT 10.0.22000 AMD64 / Python 3.13.16 / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 未安装）

| 分组 | 结果 |
|---|---|
| `test_ingest_innext_a.py` | **29 passed** in 7.59s |
| `test_schema_migration.py` + `test_database.py` | **14 passed** in 4.60s |
| 归档定向（ingest_archive + archive + archive_service + archive_task） | **86 passed**, 1 warning in 20.43s |
| `test_ingest_pipeline.py` + `test_ingest_archive.py` | **67 passed, 2 failed**, 1 warning in 12.59s |

- 2 个 failed 为软链夹具用例（`test_symlink_file_to_outside_root_rejected` / `test_symlink_dir_to_outside_not_recursed`），setup 阶段建链失败：探针 `SYMLINK_FAIL 80070005`（WinError 1314 无 SeCreateSymbolicLinkPrivilege，需管理员 / 开发者模式）。环境权限限制，非本批代码回归，沿用 R6 / 首轮同一口径；对应拒绝 / 不递归逻辑在 Linux 验证。
- **Windows 未覆盖（不冒充跨平台通过）**：Qt / UI / D6-D 独立进程组、base 全量（副本未装 PySide6）。

## 五、安全边界与未触碰项

- 全部在隔离库 / 隔离资料目录实施；未写正式库、未操作约三万本正式资料。
- 未连小蓝云盘、未恢复 S4、未碰缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕 `GrantedTaskService`，未新增生产直写回退；生产可信链继续 fail-closed。
- 候选 / 归一 / 章节线索均可撤销；未自动合并、删除或覆盖原始资料；章节扫描只读不回写完结状态。
- 未修改已验收的 D5 / D6 机制；未新增 RAR / 7z / tar / gz 解压后端。
- D5 十项挂账、D3 未验证项、D7 UV-1～10 继续保留，本轮不销账。

## 六、风险台账与证据边界（沿用首轮，未销账）

| 编号 | 风险 / 边界 | 现状与处置 |
|---|---|---|
| R-A3-1 | 旧版完整标题 / 作者 / 平台词库未对齐（仓库无旧版规则词库源码） | 归一仅落地现有规则可复核的最小口径；完整词库对齐待后续专题，未臆造规则 |
| R-A3-2 | 别名冲突（一个别名命中多标准名）裁决规则未实现 | 待后续专题 |
| R-MIG-1 | 无真实降级脚本；伪旧库范式 | 真实历史 Schema 逐列一致与降级回滚属未验证 / 设计边界 |
| R-WIN-1 | Windows 覆盖不全：Qt / UI / D6-D / base 全量未跑；软链夹具受特权限制 | Windows 日志已明确标注，不冒充跨平台通过 |
| R-G2-1 | 题名 FTS / 百万级索引未做；候选对照 UI 未做 | 本批隔离库内遍历 + 归一比对；百万级索引 / UI 归后续专题 |
| R1fix-NOTE | 再处理场景下，同路径不同哈希的版本对照 / 版本留痕未纳入本批 | 版本最小留痕 / 同版跳过 / 版本比较定版线索仍属 D7 后续批次 C，本轮不做 |

## 七、提交链与 Raw

- 源码 / 测试笔：`4a900cf90173acafc370c39ebc0ec290e4060257`（父 `0c2c8120b27499290f86b9a926411e4cc9c69b98`，4 文件 +247 / −41）。
- 日志笔（Linux 6 份 + Windows 1 份 result txt）：`5ab6674ae0baa620a2c57cfaea08920fbee1830a`（父 `4a900cf9…`，7 文件 +84 / −0）。
- 本台账：在日志笔之后独立提交，SHA / 父 SHA / numstat 以 `git log origin/main` / `git ls-remote origin main` 为准。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；源码 / 测试固定 `4a900cf`，已核验 HTTP 200 + 字节一致：`completion.py` 9309、`dedupe.py` 5399、`service.py` 30385、`test_ingest_innext_a.py` 23308。

## 八、本地与远端状态

- 工作区已跟踪改动清空；未跟踪项仅 `__pycache__/`、`dev/logs/`（本地调试 / 缓存，不入库）。
- 历史 R1/R2/R3/R4/R5/R6 与首轮 IN-next-A 提交链保留，未回退。
