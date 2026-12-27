# D8-8 资料列表区间筛选 · 交付说明

> 基线：NCM2 `430daacf7d1ce766298c8d81aa963a6dad3bc14c`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`、`__pycache__`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：D8-4 候选3「资料浏览与预览补齐」第一项——资料列表四维度区间筛选控件。**本地只读筛选**：只组装查询条件走既有 `LibraryReader` 只读查询，不调用 Writer、不写回任何元数据、不触云端。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停。

## 一、开工基线与定位

- 开工前 `HEAD = origin/main = 430daac`，工作区干净；未回退旧基线，未覆盖 D8-7、D8-5 R1/R2、B1、B1-R1、P02-J.1 等已合入内容。
- 定位依据：《stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md》§4 候选3「资料浏览与预览补齐」（区间筛选与统计卡片可独立成小批）；《NCM2.0_新旧功能映射表.md》P01；R2 台账「下一步」记录的遗留项「资料列表区间筛选控件」。
- 候选排序核对：候选2（识别归组 / 原因细分 / 完结扫描后台化）剩余部分为**本地写回**（分类回填、重识别对照、勾选回写、完结状态回写），属 B1 档2，未获授权，本批停在授权边界不开工；候选4（闸门生产接入）高风险前置，未授权。候选3 为本地只读 / 轻交互、风险低，其中统计卡片穿透 chips 与详情正文预览已由既有批次落地，剩余缺口即本批区间筛选控件。
- 直接对照 NCM1 固定快照 `_tmp-ncm1-source-audit/source/novelcloud/`：`ui/pages.py:405 FILTER_SPECS`（四列 number 规格）、`ui/pages.py:819 _ask_number_filter`（版本前缀剥离）、`ui/pages.py:913 _parse_range_filter`（区间语法与单位换算）。

## 二、落地位置

### 2.1 新增 / 改动源码

- 新增 `src/ncm2/library/range_filter.py`：纯函数 `parse_range(text, *, size_unit=False) -> (low, high)`，不接触数据库 / 文件 / 云端。
  - 语法对齐 NCM1 `_parse_range_filter`：单值 `1000`；闭区间 `1000-5000`；下界 `>=100` / `>100`；上界 `<=500` / `<500`；非单位维度严格不等号 `>` / `<` 按 NCM1 口径 ±1；千分位逗号剥离；下界大于上界时交换。
  - 仅文件大小维度（`size_unit=True`）接受字节单位后缀 `B / KB / MB / GB`（`K / M / G` 同义），1024 进制换算；计数维度（字数 / 章节 / 版本）误带单位后缀解析失败，不伪造数值。
  - 解析整体失败（空串以外的不可识别写法、计数维度误带单位）返回 `(None, None)`，调用方按「不限制」处理。
- `src/ncm2/ui/pages/library_page.py`：
  - 工具栏新增第二行区间输入：字数、大小、章节、版本四个 `QLineEdit`，占位符标明写法；输入变化触发既有 `_on_filter_changed` 重置页码并刷新。
  - `_build_query()` 经 `_range_bounds()` 解析后填入既有 `BookQuery` 区间字段；版本列解析前剥离 `v/V` 前缀（对齐 NCM1 版本列处理）。
  - 不可识别的区间条件登记到 `_invalid_ranges`，不套用任何区间边界，状态行提示「区间格式未识别：…」；其余合法条件照常生效。

### 2.2 NCM1 列区间 ↔ NCM2 查询字段对照

| NCM1 列（`FILTER_SPECS`） | NCM1 键 / 单位 | NCM2 `BookQuery` 字段 | 映射决策 |
|---|---|---|---|
| 4 字符 | `chars`，number，无单位 | `chars_min` / `chars_max` | 直接映射，计数维度拒带单位 |
| 5 文件大小 | `size`，number，`unit=True` | `size_min` / `size_max` | 直接映射，接受 KB/MB/GB 1024 进制 |
| 6 版本 | `seq`，number，无单位，剥 `v/V` | `seq_min` / `seq_max` | 直接映射，版本前缀剥离 |
| 7 条目 | `chapters`，number，无单位 | `chapters_min` / `chapters_max` | 直接映射，计数维度拒带单位 |

映射口径：
- 四维度与 NCM1 一一对应，未新增 NCM1 不存在的区间维度；单位换算因子与 NCM1 一致（1024 进制）。
- 区间比较在既有 SQL 层按「当前版本优先」口径取值（`reader.py` 既有 `_current_value` / `_version_count`），与列表展示列同源，不在 Python 层过滤当前页。
- 解析失败不伪造边界；不把自由文本关键词当作结构化区间条件。

## 三、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

### 3.1 定向测试（62 passed）

- 新增 `tests/test_ncm2_d88_range_filter.py`（16 例）：
  - 纯解析：单值 / 闭区间 / `>=` / `<=` / `>` / `<` / 大小单位 KB·MB·GB / 计数维度拒单位 / 上下界交换 / 非法与空输入 / 千分位；
  - 界面命中：字数下界、大小闭区间（带单位）、章节上界、版本下界、多区间叠加、版本 `v` 前缀剥离；
  - fail-closed：非法区间输入三条全部保留、不套边界、查询字段为 `None`；
  - 接线：`_build_query` 四个维度边界正确落位；只读刷新后重新从隔离库读取，条目数与字段不变。
- 回归：`test_library_reader_d82.py`、`test_ui_library_d82.py`、`test_ui_app.py`、`test_ui_b5.py`（列表 / 筛选 / 导航链路）。

结果：`62 passed in 14.04s`（见 `…_Linux定向_result.txt`）。

### 3.2 全量回归

结果：`1708 passed, 2 skipped, 107 warnings in 297.95s`（见 `…_full_regression.txt`）。
- 2 skipped 为既有 Windows 专用用例；107 warnings 为既有 SQLAlchemy / zipfile 告警，与本批无关。
- 基线全量 1692 passed / 2 skipped；本批新增 16 例，合计 1708 passed，无失败、无新增告警类别。
- 既有调度器并发用例在全量首跑曾出现偶发时序失败，隔离复跑通过；本批未改动调度器 / 并发代码，该偶发与本批无关，如实记录不抹平。

### 3.3 只读无副作用核验

- 本批仅新增纯解析函数与列表页查询条件组装；未调用 Writer、MetadataGateway、Cloud 适配器，未新增 ORM 表 / 字段。
- 测试重新从隔离 SQLite 读取，台账条目数、字符数、章节数保持不变；未触发归档、清洗、版本覆盖、云端上传 / 下载 / 对账。
- 既有导航精确列表断言未受影响（本批未新增导航常驻项）。

## 四、明确边界（本批不做）

- 不做区间筛选的持久化记忆、不做区间组合保存视图；不新增 NCM1 不存在的筛选维度。
- 不做 FTS 全文检索；不做统计首页 / 仪表盘卡片新建（既有统计 chips 穿透沿用）。
- 不做任何元数据写回、分类回填、重识别对照、完结状态回写；不触发清洗、归档、覆盖、删除。
- 不连正式库、正式资料目录或真实云端；缤纷 S3 继续暂停，既有对象不动。
- 未启动 B1 档2（A08 分类回填、A17/D9 重识别对照、apply_results / send_to_pending 写回）、广告 C2/C3/C4/C5、A26 后续回填、D11、E1–E4、watcher、定时任务；未重开已通过批次。
- RAR/7z/EPUB/PDF/MOBI/AZW 等继续 unsupported。

## 五、未完成项与下一步

- 候选3 剩余：统计首页 / 仪表盘卡片（穿透接口 `open_library_with_filters` 已备，卡片未挂载）；正文预览在 D8-6 详情页已落地，待整理页预览入口是否补齐后续按蓝图评估。
- 候选2 写回部分仍停在未授权边界；候选4 闸门生产接入未授权。
- 下一步：等待 ChatGPT 独立复核；复核通过前不自行宣布完成、不启动下一批。

## 六、平台与留痕

- Windows / NTFS：本轮未运行，详见 `…_windows_未运行记录.txt`；Linux offscreen 结果不替代 Windows 验证。
- 既有 `dev/`、`logs/` 目录保留，未擅自删除；`__pycache__` 为本地缓存，未入库。
- 提交父子关系、固定 SHA 与 Raw 逐字节指纹见 `…_Raw指纹核验记录.md`。
