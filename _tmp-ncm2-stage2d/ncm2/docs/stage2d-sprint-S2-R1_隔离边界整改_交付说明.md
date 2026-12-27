# S-2-R1 · 隔离边界整改 · 交付说明

> 复核基线（开工前本地 = `origin/main`）：`c8bf2cc142758f2cd54b51f7fb90c118c9e6030b`。
> 对照基线：NCM1 v0.4.207 固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> 前置：S-2 隔离试用入库形态已交付；ChatGPT 独立复核判定 S-2 不通过，发现三项隔离边界缺陷。本批只修这三项并补回归测试。
> 状态：本批为冲刺授权范围内最小整改，停在待 ChatGPT 独立复核；不自行宣布通过，不启动下一批。

## 一、复核发现的三项缺陷与修复方式

### 缺陷 1：生产模式导入分流 fail-open

- **问题**：`ImportPage._submit_import` 旧条件为 `if self._is_trial or self._grant_tasks is None`，导致生产形态下只要 `grant_tasks` 未注入就会误入试用提交入口；`grant_tasks=None` 被当作试用判据。
- **修复**（`src/ncm2/ui/pages/import_page.py`）：
  1. 只有显式 `runtime_mode == RUNTIME_TRIAL` 才调用试用提交入口。
  2. `runtime_mode == RUNTIME_PRODUCTION` 时，无论 `grant_tasks` 是否注入，都不得调用 `_submit_trial`。
  3. 生产形态必须经过正式授权入口；当前生产授权尚未接通，一律明确拒绝入库并给「当前非隔离试用形态…授权绑定未接通」提示。
  4. 非法 `runtime_mode` 拒绝，不得按试用模式处理。
  5. 不再以 `grant_tasks=None` 作为进入试用模式的判断依据。
  6. 既有测试夹具需要隔离提交时，显式构造 trial 模式，不再依赖生产模式的隐式豁免。

### 缺陷 2：生产 / 试用数据根目录未彻底分离

- **问题**：`config.py` 生产 `_resolve_root()` 与试用 `_trial_default_root()` 都读取 `NCM2_DATA_DIR`，同一环境变量可能让生产与试用指向同一根目录。
- **修复**（`src/ncm2/config.py`）：
  1. 生产继续使用 `NCM2_DATA_DIR`，既有解析行为保持不变。
  2. 试用改用独立环境变量 `NCM2_TRIAL_DATA_DIR`；未设置时使用固定独立默认目录 `data_ncm2_trial`（`Path.home()/data_ncm2_trial`）。
  3. 试用模式不读取 `NCM2_DATA_DIR` 作为目录来源。
  4. 试用目录与生产目录经规范化（`resolve(strict=False)`，跟随软链）后做不相交检查：相同、互为父子目录、软链解析后重叠，均拒绝启动。
  5. 路径检查失败抛 `TrialPathConflictError`，fail-closed，不自动改用生产目录。
  6. 生产原有路径解析行为未改变。

### 缺陷 3：外部注入 Context 的实际路径未校验

- **问题**：`build_trial_application(context=...)` 直接使用 `ctx.paths`，未核验其是否为隔离试用路径；只靠调用方承诺 context 隔离。
- **修复**（`src/ncm2/ui/trial_app.py` + `src/ncm2/config.py`）：
  1. 新增 `validate_trial_paths(paths, *, prod_root=None)`：装配前强制校验。
  2. 数据库必须是试用库名 `ncm2_trial.db`，不能指向生产库 `ncm2.db`。
  3. Library / Archive / Temp / Database / logs / db_path 全部必须落在试用根目录内。
  4. 与生产根规范化后不相交；任一目录越界、重叠或解析失败，立即拒绝装配。
  5. `build_trial_application` 在 `attach_database()` 之前调用该校验；不信任外部 context 承诺。

## 二、新增 / 调整的测试

新增 `tests/test_config_trial_isolation.py`（15 例）：

**导入分流（4 例）**
- production + `grant_tasks=None`：拒绝，`scheduler.submit` 调用次数 0。
- production + `grant_tasks=object()`：拒绝，`scheduler.submit` 调用次数 0。
- trial + `grant_tasks=None`：正常走试用提交，入队 1 次。
- 非法 `runtime_mode`：拒绝，不走试用提交，入队 0 次。

**根目录分离与不相交（7 例）**
- 两个变量设置成相同路径：试用启动拒绝。
- 试用目录位于生产目录内部：拒绝。
- 生产目录位于试用目录内部：拒绝。
- 软链接形成路径重叠：拒绝。
- 仅设置 `NCM2_DATA_DIR`：试用仍使用独立默认目录 `data_ncm2_trial`，不读生产变量。
- 仅设置 `NCM2_TRIAL_DATA_DIR`：生产路径不受影响。
- 两个独立不相交目录：trial 正常加载、库名为试用库名。

**Context 路径校验（4 例）**
- 生产库名路径：拒绝。
- 数据库路径越出试用根：拒绝。
- 软链逃逸（Library 软链指向库外）：拒绝。
- 外部 context 指向生产根：`build_trial_application` 拒绝装配。

**既有夹具显式化**：`test_ui_import_d83.py` 默认显式 trial，生产 fail-closed 用例显式传 `RUNTIME_PRODUCTION`；`test_ui_import_meta_edit_loop.py` 装配显式 trial；`test_ui_trial_import_loop.py` 夹具同时设置生产 / 试用两个独立临时根，避免落到 home 默认目录。

**保留的真实链路回归**：既有 TXT / ZIP / 文件夹导入闭环、退出重建上下文重读、越界路径拒绝、软链逃逸拒绝、重复导入幂等、非支持格式拒绝、试用目录外无写入、生产模式 fail-closed、失败任务不伪报成功、隐私脱敏有效，均在全量回归中通过。

## 三、隔离与生产闸门仍然有效的证据

- 生产形态页面分流：无论 `grant_tasks` 是否注入，production 与非法形态均不创建入库任务（分流 4 例断言 `submit` 调用 0 次）。
- handler 注入生产 `grant_tasks` 时仍抛 `GrantTaskError` 拒绝执行（沿用 S-2 `test_ui_trial_import_loop.py` 用例）。
- 根目录不相交检查在装配层 fail-closed：相同 / 父子 / 软链重叠均抛 `TrialPathConflictError`，不回退生产目录。
- 外部 context 越界 / 生产库 / 软链逃逸在装配前被拒绝，`attach_database()` 不被调用。
- 未连正式库、正式资料目录或真实云端；未触发上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复；缤纷 S3 继续暂停，既有对象不动。

## 四、源码与测试改动清单

| 文件 | 改动 |
|---|---|
| `src/ncm2/config.py` | 新增 `TrialPathConflictError`；试用 / 生产库名常量；`_norm` / `_within` / `_overlap` / `_check_trial_disjoint` / `_build_paths`；`validate_trial_paths()`；`_trial_root()` 只读 `NCM2_TRIAL_DATA_DIR`；`load_paths(trial)` 先做不相交检查；production 分支行为不变。 |
| `src/ncm2/ui/pages/import_page.py` | 分流仅 trial 放行；生产 / 非法一律拒绝；注释明确不以 `grant_tasks` 是否注入判试用 / 生产。 |
| `src/ncm2/ui/trial_app.py` | 装配前调用 `validate_trial_paths` 校验外部注入 context。 |
| `tests/test_config_trial_isolation.py` | 新增隔离边界 15 例（分流 4 + 根目录 7 + context 4）。 |
| `tests/test_ui_import_d83.py` | 夹具显式 trial；生产 fail-closed 用例显式 production。 |
| `tests/test_ui_import_meta_edit_loop.py` | 装配显式 trial。 |
| `tests/test_ui_trial_import_loop.py` | 夹具同时设置独立生产 / 试用临时根。 |

未改：PreviewService、Writer、ORM、Schema、Gateway、Cloud、调度器、生产授权模型。

## 五、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

环境：Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9；`PYTHONPATH=src`，工作目录 `_tmp-ncm2-stage2d/ncm2`；跑前清理 `__pycache__`。

- **定向**：59 passed（隔离边界 + 既有导入 / 入库链路 + S-1-R1 打开用例 + 装配用例），0 failed，见 `…Linux定向_result.txt`。
- **全量**：1745 passed, 2 skipped, 107 warnings, **0 failed**（329.37s），见 `…full_regression.txt`。2 skipped 为既有 Windows 专用用例，与 S-2 基线一致。

### 未验证环境

- Windows / NTFS **未运行**：试用根 / 独立库在 Windows 盘符、路径分隔符、文件锁定、中文目录名，以及重解析点（软链）重叠判定上的表现待后续单独实测；详见 `…windows_未运行记录.txt`。Linux offscreen 结果不替代 Windows 验证。

## 六、安全 / 隐私 / 数据完整性风险与残余局限

- 试用形态复用既有隔离执行入口豁免链（`isolated_test=True`）；不关闭、不绕过生产 `grant_tasks` / PolicyGate / D4–D7 闸门。
- **残余风险（挂账①）**：生产入库对象授权快照模型为结构性缺口——新入库对象受理前无 `book_id` / `file_id`，现有 `GrantObject` 身份模型无法在请求时刻定型；试用豁免链是过渡口径，生产解锁属后续单独授权里程碑，本批不擅自拍板。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续拒绝，不宣称支持。

## 七、明确边界（本批不做）

- 不解除任何既有 fail-closed 闸门；不接正式库、正式资料目录、真实云端；缤纷 S3 继续暂停。
- 不改 Writer、ORM、Schema、Gateway、Cloud、调度器；不启动 B1 档 2、广告 C2–C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务。
- 不重开 S-1-R1（openUrl 返回值 / 异常处理已通过，未改动）。

## 八、当前 HEAD 与推送状态

- 提交父子链、固定 SHA、Raw 逐字节核验见 `stage2d-sprint-S2-R1_隔离边界整改_Raw指纹核验记录.md`；HEAD 与 `origin/main` 一致性在收口笔回填。

## 九、下一批与距离可试用版本

- 本批仅收紧 S-2 隔离边界，不新增业务能力。隔离试用链路在边界收紧后仍可真实导入、保存、退出重建重读。
- 剩余关键阻塞（需授权后开工）：阻塞 B——待整理原因细分 / 完结回写 / 识别归组（B1 档 2）；阻塞 C——广告规则管理 → 诊断 → 预览 → 确认 → 清洗 → 结果验证闭环；阻塞 D——删除工作流；阻塞 E——云端副本与凭据迁移；阻塞 F——定版 / 拆书。
