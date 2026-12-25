# D8-3 / C1 R1：未知状态完整展示与最近任务确定化 —— 交付说明（待独立复核）

> 基线：C1 交付 HEAD `227cc6b39fc6f6e2f2fe4752ecea8f86d7a221c6`（推送前本地与 origin/main 一致、工作区干净）。
> 性质：C1 复核整改，主体实现保留，不推倒重做；本轮只修两个问题——① 结果回看静默隐藏未知真实状态；② “看上一批结果”取最近任务缺确定性排序。不改 D4–D7 安全机制，不改 D8-1 Schema 13→14 迁移，不改 D8-2 已验收成果，不连正式库 / 正式资料 / 真实云盘。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布本批 / D8-3 整体通过，不销账挂账①，不进入 C2 / C3 / D11。

## 一、本轮问题与整改结论

### 1.1 未知真实状态被静默隐藏（缺陷一）

**整改前**：`ImportResultDialog._group()` 收集了全部状态条目，但展示只遍历固定的 `_GROUP_ORDER`；不在已知集合内的真实状态既不分组头也不显示条目，被静默丢弃。

**整改后**：

- 已知状态继续按 `_GROUP_ORDER` 既有顺序展示。
- 不在已知状态列表中的真实状态按首次出现顺序追加在已知分组之后，分组头显示**原始状态值**（如 `custom_unknown（2）`），条目名称 / 标题 / 作者 / 原因按真实记录展示。
- 未知状态不映射为成功、失败或任何已知状态；不补造任务记录或状态。
- 隐私模式下名称 / 标题 / 作者 / 原因继续经 `mask_label` 脱敏；状态原值本身不属于资料标识，保留展示。

### 1.2 最近导入任务选择不确定（缺陷二）

**整改前**：`_show_last_result()` 直接取 `tasks[-1]`，而 `TaskRepository.list()` 仅按 `created_at` 升序、无次排序键；同刻任务的次序依赖数据库未声明顺序，重复查询可能不一致。

**整改后**：

- 导入页侧新增确定性排序 `_ordered_tasks()`：按 `created_at` 升序，同刻以 `task_id` 兜底；“最近一条”取排序后列表末位。任务表展示与回看选择共用同一排序。
- 未改动 `TaskRepository.list()` 的全局业务排序，避免影响其他任务页面。
- “看上一批结果”仅取最近一条；该任务尚无终态结果时**不回退**到更早批次，提示真实（“该导入任务尚未产生终态结果”），不误显其他批次结果。

## 二、变更文件清单与逐项 diff 说明

### 2.1 源码（修改）

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/ui/pages/import_page.py` | `ImportResultDialog` 新增 `_ordered_groups()`：已知状态按 `_GROUP_ORDER` 顺序，未知真实状态按首次出现顺序追加、标签保留原始值；`_build_ui` 改走有序分组。`ImportPage` 新增 `_ordered_tasks()`：`(created_at, task_id)` 稳定排序；`_show_last_result()` 与 `refresh()` 均经该排序；最近任务无结果保持不回退。 |

### 2.2 测试（修改，既有断言未删 / 未放宽）

| 文件 | 用例变化 |
|---|---|
| `tests/test_ui_import_d83.py` | 新增 4 例：未知状态原样展示（含原始状态值、真实条目、已知标签在前、未知未并入已知计数）；未知状态隐私脱敏；最近任务无结果不回退到更早批次；同刻任务重复查询结果一致、按 task_id 兜底。既有 11 例全部保留。 |

### 2.3 文档 / 日志（本批交付物）

| 文件 | 说明 |
|---|---|
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_交付说明.md` | 本说明。 |
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_Linux定向_result.txt` | 定向组 `-v` 结果。 |
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_full_regression.txt` | 全量回归结果。 |
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_windows_未运行记录.txt` | Windows 未运行如实记录（环境未接入，不以 Linux 替代）。 |
| 台账章节 6.38 | 本批交付链、指纹与边界回填（随台账提交）。 |

## 三、测试与结果

### 3.1 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- 全部使用隔离 SQLite、临时目录、虚构资料；未连接真实云盘，未操作正式库 / 正式资料。

### 3.2 定向组结果

- C1 新测试 + 既有 ingest / UI 定向组：**154 passed / 0 failed**（27.58s；较 C1 的 150 新增 4 例）。逐用例见定向日志。

### 3.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1273 passed / 2 skipped / 0 failed**（230.65s；较 C1 的 1269 新增 4 例）。全量见 `_full_regression.txt`。
- 2 个 skipped 为既有 Windows 专用路径用例，Linux 按设计跳过，非本轮引入。
- 本轮无 schema 变更，`schema_version` 保持 14。

## 四、边界与未实现项（如实记录，不造数）

- 未接通挂账①生产授权绑定；生产形态仍 fail-closed，不在无授权绑定下创建入库任务。
- RAR / 7z / iso / tar / gz / bz2 / xz、EPUB / MOBI / PDF / AZW 维持 unsupported；未新增解压 / 解析后端。
- 未迁入重复查重（D11）、四项高级版本动作、广告清洗与规则词库（C2）、批量写操作与云端动作分组（C3）；未新增自动清洗 / 自动查重 / 自动批量修改，未新增云端上传 / 下载 / 删除 / 覆盖 / 迁移 / MOVE。
- 未改 D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 缤纷 S3 继续暂停（不上传、不分流、不迁移、不自动备份、不对账修复、不删已有对象），本轮不触发真实云端操作。
- 观察项（非本轮引入，不销账）：SQLAlchemy 2.1 SADeprecationWarning；既有 zipfile 重复名 UserWarning；挂账①、UV-5、UV-7 及历史挂账继续保留。
- 本批是否通过由 ChatGPT 独立复核决定；不自行销账，不进入 C2 / C3 / D11。
