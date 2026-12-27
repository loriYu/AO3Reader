# S-2 · 隔离试用入库形态（含 S-1-R1 打开返回值整改）· 交付说明

> 冲刺盘点基线：`765776dfb2857ff89baecac97ff89d0d01a9495c`（开工前本地 = `origin/main`，工作区无跟踪改动）。
> 对照基线：NCM1 v0.4.207 固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> 前置盘点：`stage2d-sprint-可试用版本阻塞清单.md`（六目标分类、阻塞项分级、验收标准与批次估算）。
> 状态：本批为冲刺授权范围内施工批次，停在待 ChatGPT 独立复核。

## 一、本批新增 / 修复的用户可使用功能

### 1. S-1-R1 本地打开返回值校验（最小整改）

详情页「打开原文档 / 打开所在目录」在调用 `QDesktopServices.openUrl` 后：

- 校验返回值；返回 `False`（无可用默认程序或被系统拒绝）时弹明确失败提示。
- 调用抛异常时捕获并给脱敏失败提示，**不外泄原始异常串**，不把系统拒绝显示为成功。
- 保留既有 `PathGuard` 路径复核、缺失文件处理、隐私模式禁用外部打开。

### 2. S-2 隔离试用运行形态

新增一个**明确隔离、带界面标识**的本地试用运行模式，让用户能在独立环境导入自己的测试资料走通本地试用闭环：

- **独立存储**：独立 SQLite（`ncm2_trial.db`）与独立试用根目录，不连正式数据库、不访问正式资料目录。
- **复用既有流水线**：不另造导入实现，复用既有 `IngestService` / `build_import_handler` / 任务中心与既有导入链路；经既有 `PathGuard` 守卫、软链拒绝、扩展名分类、同路径同哈希幂等。
- **运行标识**：导入页顶部显示「隔离试用模式（非生产）」；启动方式为 `--trial` 或环境变量 `NCM2_RUNTIME_MODE=trial`；非法 / 未设置一律回退生产形态，不默认进入试用。
- **端到端闭环**：TXT → ZIP → 文件夹 → 任务结果 → 库记录 → 资料库列表 → 详情 → 元数据编辑保存 → 退出重建上下文重读。
- **隔离与 fail-closed 证据**：越界路径、软链逃逸、非支持格式拒绝；同路径同哈希幂等；试用根目录外无写入；生产形态注入生产绑定槽位仍拒绝提交，handler 注入生产 `grant_tasks` 即拒绝执行。

## 二、对应替代的 NCM1 真实功能

- NCM1 本地导入队列（`pages.py:2960`、`importer.py`）的本地 TXT / ZIP / 文件夹入队与批次结果回看；本批在隔离试用形态内打通其真实本地链路。
- NCM1 本地资料「打开目录 / 打开原文档」（`pages.py:220 / 2655 / 4994`、`library_widgets.py:1150`）的本地当前版本分支；S-1-R1 补齐系统打开失败的兜底口径。
- 本批**不替代**：生产形态新书入库授权闭环、待整理回写、广告清洗实写、删除工作流、云端副本（见阻塞清单 A–F）。

## 三、源码与测试改动

| 文件 | 改动 |
|---|---|
| `src/ncm2/config.py` | 新增运行形态常量 `RUNTIME_PRODUCTION` / `RUNTIME_TRIAL`、`resolve_runtime_mode()`（非法 / 未设回退生产）；`load_paths(mode)`：trial 用独立根目录与独立库文件名 `ncm2_trial.db`，production 维持 `ncm2.db`。 |
| `src/ncm2/ui/pages/import_page.py` | 构造新增 `runtime_mode`；`_submit_import` 分流：显式试用形态（或既有隔离测试夹具 `grant_tasks=None`）走既有隔离提交链；生产形态且已注入绑定槽位时拒绝提交并给「授权绑定未接通」提示；试用页顶部加非生产标识；提交逻辑收敛到 `_submit_trial`。 |
| `src/ncm2/ui/main_window.py` | 构造透传 `runtime_mode` 给导入页；默认生产形态。 |
| `src/ncm2/ui/trial_app.py` | 新增隔离试用装配：独立库 / 独立根目录，复用既有隔离执行入口（`isolated_test=True`）、IngestService、handler、任务中心、Reader/Writer/预览/待整理只读服务；不播种样例数据；不装配云端写入口。 |
| `src/ncm2/ui/app.py` | `run(..., runtime_mode=...)` 按形态路由到生产装配或试用装配；缺省读环境变量，非法回退生产。 |
| `main.py` | `main()` 识别 `--trial`，经 `app.run` 路由到试用形态；`create_application`（既有测试 / 生产装配入口）保持不变。 |
| `src/ncm2/ui/pages/detail_page.py` | S-1-R1：新增 `_open_local(url, title)` 校验返回值 / 异常并给脱敏提示；两个打开方法改调它。 |
| `tests/test_detail_preview_ui.py` | 成功用例返回 `True`；新增返回 False、抛异常（脱敏、不含秘密串）两例。 |
| `tests/test_ui_trial_import_loop.py` | 新增 5 例：TXT 导入→编辑→重启重读闭环；ZIP + 文件夹导入；隔离守卫（越界 / 软链 / EPUB / RAR / 目录外无写入 / 幂等）；生产 fail-closed（页面拒绝提交 + handler 抛 `GrantTaskError`）；隐私脱敏路径 / 文件名不外泄。 |

## 四、是否形成完整业务闭环

- **闭环性质**：隔离试用形态内的「本地导入 → 浏览 → 详情 → 元数据编辑保存 → 重启重读」本地闭环；入库受理经既有任务中心真实落库，失败任务留痕、不伪报成功。
- **不形成闭环**：生产形态新书入库（挂账①授权快照模型未定型）、待整理回写、广告清洗闭环、删除工作流、云端上传 / 下载 / 删除 / 对账；试用形态不接通这些链路。

## 五、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

环境：Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9；`PYTHONPATH=src`，工作目录 `_tmp-ncm2-stage2d/ncm2`。

- **定向**：107 passed（试用闭环、既有导入 / 入库流水线、归档解压、详情预览、启动装配与授权恢复相关用例），见 `…Linux定向_result.txt`。
- **全量**：1730 passed, 2 skipped, 107 warnings, **0 failed**（327.46s），见 `…full_regression.txt`。2 skipped 为既有 Windows 专用用例。

### 未验证环境

- Windows / NTFS **未运行**：试用根目录 / 独立库在 Windows 盘符、路径分隔符、文件锁定、中文目录名下的表现，以及 `--trial` 在 Windows 启动器上的实际装配待后续单独实测；详见 `…windows_未运行记录.txt`。Linux offscreen 结果不替代 Windows 验证。

## 六、安全 / 隐私 / 数据完整性风险

- 试用形态复用既有隔离执行入口豁免链（`isolated_test=True`）；**不关闭、不绕过**生产 `grant_tasks` / PolicyGate / D4–D7 闸门。生产装配链保持原样 fail-closed。
- 未连正式库、正式资料目录或真实云端；未执行上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复；缤纷 S3 继续暂停，既有对象不动。
- 隐私模式下路径 / 文件名 / 正文样例沿用既有脱敏口径；外部打开在隐私模式禁用。
- **残余风险 / 已知局限**：
  - 生产入库对象授权快照模型（挂账①）为结构性缺口：新入库对象受理前无 `book_id` / `file_id`，现有 `GrantObject` 身份模型无法在请求时刻定型；试用豁免链是过渡口径，生产解锁属后续单独授权里程碑。
  - 试用资料来源根仍收窄在试用根目录的 Library 内（沿用既有 ingest 口径）；不在本批放宽来源根。
  - RAR / 7z / EPUB / MOBI / PDF / AZW 等继续拒绝，不宣称支持。

## 七、明确边界（本批不做）

- 不解除任何既有 fail-closed 闸门；不接正式库、正式资料目录、真实云端；缤纷 S3 继续暂停。
- 不改 Writer、ORM、Schema、Gateway、Cloud、调度器；不启动 B1 档 2、广告 C2–C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务。
- 不播种 seed 样例数据冒充真实导入；试用资料由用户在试用根目录内选取。

## 八、当前 HEAD 与推送状态

- 提交父子链、固定 SHA、Raw 逐字节核验见 `stage2d-sprint-S2_隔离试用入库_Raw指纹核验记录.md`；HEAD 与 `origin/main` 一致性在收口笔回填。

## 九、下一批与距离可试用版本

- 本批后，用户可在隔离试用环境导入自己的测试资料，跑通本地浏览 / 详情 / 元数据编辑闭环。
- **剩余关键阻塞（需授权后开工）**：阻塞 B——待整理原因细分 / 完结回写 / 识别归组（B1 档 2）；阻塞 C——广告规则管理 → 诊断 → 预览 → 确认 → 清洗 → 结果验证闭环；阻塞 D——删除工作流；阻塞 E——云端副本与凭据迁移；阻塞 F——定版 / 拆书。
- 在上述阻塞解除前，试用版仍不能真实完成待整理决议回写、清洗实写、删除与云端同步。
