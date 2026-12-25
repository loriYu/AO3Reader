# D8-2 · 复核整改 R1：聚合口径一致性与统计穿透 —— 交付说明（待独立复核）

> 基线：NCM2 `6a87c1b662e3997114b05940ce55b4334437c7bd`（推送前本地与 origin/main 一致）。
> 上一轮 D8-2 交付链：`6617ce4 → b5ae729 → c969996 → 3bb944e → 6a87c1b`。
> 性质：D8-2 复核整改，只修本轮两项缺陷——① chars/size/chapters 聚合口径在展示、SQL 筛选、SQL 排序三处不一致；② 统计数字只有服务方法、没有可点击入口。不改 D4–D7 安全机制，不改 D8-1 Schema 13→14 迁移，不连正式库 / 正式资料 / 真实云盘。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布本批 / D8 整体通过，不销账 UV-5，不进入 D8-3。

## 一、本轮问题与整改结论

### 1.1 聚合口径不一致（缺陷一）

**整改前**：`_aggregate()`（展示）取当前有效版本（CURRENT）生成 chars / size / chapters；但 `_apply_filters()`（SQL 区间筛选）与 `_order_expressions()`（SQL 排序）用 `_version_max()` 对全部历史版本取最大值。用户看到的值与筛选、排序实际采用的值不一致。

**统一业务口径（展示 / 筛选 / 排序三处同一套规则）**：

chars、size、chapters 三个字段取值顺序：

1. 当前有效版本：`status = current` 的版本行；多条 CURRENT 异常记录时，按 `created_at` 降序、`version_id` 降序取首条；
2. 无 current 版本时，回退最新观测版本：`created_at` 降序、`version_id` 降序首条；
3. 仍无版本行时，回退文件留痕：`created_at` 降序、`file_id` 降序首条；
4. 都没有则 0。

**落地方式**：

- SQL 层：`_current_value(版本列, 文件回退列)` 标量子查询，`coalesce(current, latest, file_sub, 0)`；current / latest / file_sub 三层都带上述稳定 `ORDER BY`；区间筛选与排序表达式统一调用它。
- Python 层：`_aggregate()` 与 SQL 同一稳定次序：版本行先按 `created_at / version_id` 倒序再取 current 首条；文件留痕先按 `created_at / file_id` 倒序再取首条回退；不依赖数据库未声明顺序。
- `seq`（版本条目数）口径不变：仍为该书版本留痕条数（`_version_count()`），**不伪称 NCM1 `update_seq` 更号**；不删除历史版本记录，不修改用户既有版本决策；多条 CURRENT 仅在展示取值上定序，不回写或改写既有版本状态。

### 1.2 统计数字无入口（缺陷二）

**整改前**：`LibraryReader.statistics()` 服务方法既有，但 UI 从未消费；上一轮只提供了 `open_library_with_filters()` 穿透接口，没有可点击的统计卡片。

**落地方式**：在资料页顶部新增一行可点击统计 chips，数据全部来自真实 `statistics()` 查询：

- 维度：全部（total）、完成状态（已完结 / 未完结 / 未知，by_completion）、星级（by_rating + `RATING_LABELS`）、来源平台（by_platform，平台名经 `_pres.platform()` 脱敏）。
- 点击 chip 调 `apply_filters(filters)`，把对应条件套用到资料列表，展示全部符合条件的分页结果，不是只显示数字或弹窗。
- 资料页 `refresh()` 时一并重算统计；返回资料页后统计数字与数据库查询结果一致。
- 统计读取失败：单独兜底显示失败文案，不伪造空成功；隐私模式下平台名脱敏，计数不显示明文。
- 未新增独立统计首页 / 仪表盘，不改动既有一级导航索引。

## 二、变更文件清单与逐项 diff 说明

### 2.1 源码（修改）

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/library/reader.py` | `_version_max()` 替换为 `_current_value(col, fallback_file_col=None)`：current → latest（created_at/version_id 倒序）→ 文件留痕（created_at/file_id 倒序）→ 0 的标量子查询；三层子查询均带稳定 `ORDER BY`；chars / size / chapters 的区间筛选与排序表达式统一改走 `_current_value`；`_aggregate()` 版本行 / 文件留痕按同一倒序取首条；`statistics()` 的 by_rating 对空 rating 归一到 0（空值兜底，不崩）；`seq` 仍用 `_version_count()`，未改。 |
| `src/ncm2/ui/pages/library_page.py` | 顶部新增统计条容器 `_stat_layout` 与 chips 列表；新增 `_refresh_stat_strip()`：取 `statistics()` 重建 chips、点击套筛选、失败兜底、隐私脱敏；`refresh()` 接线先刷新统计条再刷新列表；既有 13 列表格、筛选 / 排序 / 分页 / 列管理 / 信号与准入按钮保留。 |

### 2.2 测试（修改，既有断言未删 / 未放宽）

| 文件 | 用例变化 |
|---|---|
| `tests/test_library_reader_d82.py` | 8 例口径 / 定序用例：当前版本压过更大历史版本（展示 + 区间筛选）；无 current 回退最新观测版本（展示 + 筛选）；无 current 回退排序一致；chars / size / chapters 升降序按当前值；跨分页排序稳定；无版本记录多文件留痕取较新文件（展示 + 筛选 + 排序）；多条 CURRENT 取较新版本（展示 + 筛选 + 排序）；文件留痕同刻按 file_id 降序兜底；重复查询结果一致。helper `_version` / `_file` 增加 `created_at` 参数。 |
| `tests/test_ui_library_d82.py` | 新增 6 例统计穿透用例：chips 文案与真实统计一致；点击完结 / 未知状态 / 来源 chip 过滤出对应结果；refresh 后统计条不变、总数与库一致；空库统计条显示「全部 0」。 |

### 2.3 文档 / 日志（本批交付物）

| 文件 | 说明 |
|---|---|
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_交付说明.md` | 本说明。 |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_Linux定向_result.txt` | 服务 + UI 定向组 `-v` 结果。 |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_full_regression.txt` | 全量回归结果。 |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_windows_未运行记录.txt` | Windows 未运行如实记录（环境未接入，不以 Linux 替代）。 |
| 台账章节 6.35 | 本批交付链、指纹与边界回填（随台账提交）。 |

## 三、口径一致性测试覆盖（对应复核要求）

构造数据：同一本书两个以上历史版本，历史版本 chars / size / chapters 均大于当前版本，当前版本不是最大值版本；另构造无 CURRENT 版本的资料。

断言覆盖：

1. 列表显示当前版本对应值（非历史最大值）。
2. 字符数区间筛选与显示值一致。
3. 文件大小区间筛选与显示值一致。
4. 条目数区间筛选与显示值一致。
5. chars / size / chapters 升序、降序均按列表实际展示值排序。
6. 无 CURRENT 版本时，回退规则稳定，筛选 / 排序 / 展示一致。
7. 跨分页结果顺序稳定，无重复、无遗漏。
8. 多条文件留痕（无版本记录）：展示、区间筛选、升降序使用同一文件记录；同刻按 file_id 降序兜底。
9. 多条 CURRENT 版本异常数据：展示、筛选、排序选中同一条记录（created_at 较新者）；重复查询结果一致。

## 四、测试与结果

### 4.1 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- 全部使用隔离 SQLite、临时目录、虚构资料；未连接真实云盘，未操作正式库 / 正式资料。

### 4.2 定向组结果

- D8-2 服务 + UI：`pytest tests/test_library_reader_d82.py tests/test_ui_library_d82.py -v` → **33 passed / 0 failed**（reader 17 + UI 16，4.93s）。逐用例见定向日志。
- D8-1 迁移 / 待整理 + 既有 reader / UI 装配 / 隐私脱敏适配回归：`pytest tests/test_schema_migration.py tests/test_pending_service.py tests/test_ui_pending.py tests/test_library_reader.py tests/test_ui_app.py tests/test_d6_d_ui_presentation.py tests/test_d6_d_privacy_leak_closure.py -q` → **86 passed / 0 failed**（11.29s）。

### 4.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1258 passed / 2 skipped / 0 failed**（141.32s）。全量见 `_full_regression.txt`。
- 对比基线 D8-2 交付 1244 passed / 2 skipped；本轮累计新增 14 例（reader 8 + UI 6），合计 1258，吻合。
- 2 个 skipped 为既有 Windows 专用路径用例，Linux 按设计跳过，非本轮引入。
- 既有偶发时序 flaky（`test_scheduler.py`、`test_d5_three_paths_chain.py`）与本轮代码路径无交集；本轮全量留证 0 failed。

### 4.4 本批无 schema 变更

- 本轮只调整读取聚合口径与 UI 统计条，未新增数据库列；`schema_version` 保持 14，未改动 D8-1 已通过的 Schema 13→14 迁移逻辑；无迁移失败 / 重试改动。

## 五、边界与未实现项（如实记录，不造数）

- **统计维度覆盖**：本批统计 chip 覆盖 total / 完成状态 / 星级 / 来源平台。标签、格式、同步状态维度当前 `statistics()` 未提供聚合来源，**未造统计 chip**，列入后续项；不伪造统计值。
- **统计入口形态**：chips 挂在资料页顶部；NCM2 当前无独立统计首页 / 仪表盘，未新增独立导航页。其他页面到资料页的导航沿用既有一级导航。
- **区间筛选控件未铺**：服务层区间查询已支持并有测试；工具栏区间上下限输入仍为后续项（沿用上一轮边界）。
- **大数据量性能未压测**：分页为 SQL LIMIT/OFFSET，十万 / 百万级分页性能列入后续验证。
- **Windows 未运行**：本轮证据均来自 Linux offscreen；不以 Linux 结果替代 Windows，既有 Windows 未运行记录继续保留。
- 未改 D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁。
- 缤纷 S3 继续暂停（不上传、不分流、不迁移、不自动备份、不对账修复、不删已有对象）；当前阶段新上传只走小蓝云盘，本轮亦不触发真实云端操作。
- 观察项（非本轮引入，不销账）：SQLAlchemy 2.1 SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-5、UV-7 及历史挂账继续保留。
- 本批是否通过由 ChatGPT 独立复核决定；不自行销账，不进入 D8-3。
