# D8-8-R1 闭区间解析修正 · 交付说明

> 基线：NCM2 `578eaf4b7a1f63e77365472ec052ffee3f33a1f2`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`、`__pycache__`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：D8-8 复核整改（最小范围）。只修正区间文本解析纯函数与对应隔离测试；不新增筛选维度、不改 UI 写链路、不触云端。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停。

## 一、缺陷与定位

- 复核发现：`parse_range()` 对 `10-abc` 返回 `(10, None)`、对 `abc-10` 返回 `(None, 10)`，把无效闭区间降级成单边筛选；`10-`、`-10`、`10-20-30` 同类。UI 侧虽有非法登记，但解析层漏出了单边边界。
- 问题位置：`src/ncm2/library/range_filter.py` 闭区间分支；测试 `tests/test_ncm2_d88_range_filter.py`。
- 界面注册链路沿用既有 `_range_bounds()`：解析返回 `(None, None)` 即登记对应维度格式错误、不套边界；本批未改 `library_page.py`。

## 二、修复内容

### 2.1 源码改动（`range_filter.py`）

- 闭区间（``左-右``）分支改为两端分别解析，**任一端失败即整体返回 `(None, None)`**，不再把成功一端作为单边边界传入：
  - `10-abc`、`abc-10`、`10-`、`-10`、`10-20-30` 全部判为无效；
  - 非法区间不出 `min` / `max`；其余合法条件照常生效。
- 文档字符串补充闭区间两端必须都成功解析的口径。

### 2.2 NCM1 兼容性核对（`>1KB` / `<1KB`）

对照 NCM1 v0.4.207 `ui/pages.py::_parse_range_filter` 原始实现：

- 大小维度（`unit=True`）严格不等号 `>` / `<` **不做 ±1**；仅计数维度（`unit=False`）`>` 下界 +1、`<` 上界 -1。
- 当前 NCM2 实现与此一致：`>1KB → (1024, None)`、`<1KB → (None, 1024)`；计数维度 `>100 → 101`、`<100 → 99`。本项无需改动，已补显式回归测试锁定该口径。

### 2.3 测试补充（`test_ncm2_d88_range_filter.py`）

- 纯解析：`10-abc` / `abc-10` / `10-` / `-10` / `10-20-30` 整体无效（大小与计数维度均为 `(None, None)`）；大小维度 `>1KB` / `<1KB` 不偏移、计数维度保持 ±1。
- 界面：四个维度各取一例非法闭区间，断言 `BookQuery` 对应低 / 高边界均为 `None` 且登记该维度格式错误；非法区间与合法筛选组合时，合法条件照常命中、非法维度不出边界、不登记合法维度错误。

## 三、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

### 3.1 定向测试（66 passed）

- 新增 / 补强：`tests/test_ncm2_d88_range_filter.py` 20 例。
- 回归：`test_library_reader_d82.py`、`test_ui_library_d82.py`、`test_ui_app.py`、`test_ui_b5.py`。

结果：`66 passed in 14.62s`（见 `…_Linux定向_result.txt`）。

### 3.2 全量回归

结果：`1712 passed, 2 skipped, 107 warnings in 300.33s`（见 `…_full_regression.txt`）。
- 2 skipped 为既有 Windows 专用用例；107 warnings 为既有 SQLAlchemy / zipfile 告警，与本批无关。
- 基线全量 1708 passed / 2 skipped；本批新增 4 例，合计 1712 passed，无失败、无新增告警类别。

### 3.3 只读无副作用核验

- 仅改纯解析函数与测试；未调用 Writer、ORM 写路径、MetadataGateway、Cloud 适配器，未改 DB Schema / 调度器。
- 非法区间不产生任何单边 `BookQuery` 边界；合法筛选结果不受影响。

## 四、明确边界（本批不做）

- 不新增筛选维度；不做 FTS 全文检索、区间组合保存视图。
- 不做元数据写回 / 分类回填 / 完结状态回写；不触发清洗、归档、覆盖、删除。
- 未改其他已通过批次；未启动 B1 档2、广告 C2–C5、A26 后续回填、D11、E1–E4、watcher / 定时任务。
- 不连正式库、正式资料目录或真实云端；缤纷 S3 继续暂停，既有对象不动。

## 五、未完成项与下一步

- 候选3 剩余：统计首页 / 仪表盘卡片；待整理页正文预览入口是否补齐后续按蓝图评估。
- 候选2 写回部分仍停在未授权边界；候选4 闸门生产接入未授权。
- 下一步：等待 ChatGPT 独立复核；复核通过前不自行宣布完成、不启动下一批。

## 六、平台与留痕

- Windows / NTFS：本轮未运行，详见 `…_windows_未运行记录.txt`；Linux offscreen 结果不替代 Windows 验证。
- 既有 `dev/`、`logs/` 目录保留，未擅自删除；`__pycache__` 为本地缓存，未入库。
- 提交父子关系、固定 SHA 与 Raw 逐字节指纹见 `…_Raw指纹核验记录.md`。
