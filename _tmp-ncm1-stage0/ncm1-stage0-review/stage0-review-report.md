# NCM 1.0 阶段 0 · 独立复核整改报告（2026-12-20）

> 对应独立复核意见 #1–#7。本轮不推翻现有方案、不重新设计架构、不扩大实施范围；
> 阶段 0 仍不接生产业务接线、不写正式库、不连真实云盘写操作。
> 本报告与证据包（`src/` 源码、`evidence/` 完整测试日志、哈希台账）配套使用。

## 0. 范围与安全边界自查（复核意见 #6）

本轮整改期间保持以下边界不变：

- 未修改正式生产数据库；未对正式书库执行任何写操作；
- 未对正式云端目录上传、覆盖、删除、移动；未删除本地同步目录或云端资料；
- 未修改正式账户配置；未启动阶段 1 正式业务接线；
- 未提前实现未经验证的真实上传恢复逻辑；
- 全部自动化测试使用 `tmp_path` 隔离夹具 / 隔离 `data_root`，不触碰 `<prod_data_root>`。

运行环境：Windows；解释器 `<venv-python>`（Python 3.13.18，pytest 9.2.0）；工作目录 `<app_root>`。

## 1. 复核意见逐条对照

| # | 复核意见 | 本轮结论 | 证据位置 |
| --- | --- | --- | --- |
| 1 | 正式库路径守卫：源码、清单加载、启动位置、开库前拦截、边界用例；未接生产链路时至少有真实启动入口隔离验证 | 已补边界用例 + 与真实启动顺序对齐的隔离引导验证；生产链路接线仍留阶段 1 | §2、`src/core/guards.py`、`src/core/bootstrap.py`、`src/tests/test_stage0_bootstrap_app.py` |
| 2 | Mutex 应用级验证：第一实例获取、第二实例业务前拒绝、不留句柄、正常/异常退出可重获、abandoned 不授权恢复；不得以两个同进程 `acquire()` 替代 | 已补跨进程子进程验证矩阵；同进程用例保留为单元层 | §3、`src/core/single_instance.py`、`src/tests/test_stage0_bootstrap_app.py`、`src/tests/_stage0_mutex_holder.py` |
| 3 | 独立测试账户 + 专用 `_ncm_test/` 云端目录；无法准备则如实标未完成 | **未完成**：本机无独立测试账户凭据，未建隔离云端目录；未写成已验收 | §4 |
| 4 | L5 失败核实：完整日志、断言/调用链、修改前基线比对；无基线记录不得直接认定既有失败；不得为全绿改业务逻辑 | **原因尚未最终确定，倾向既有缺陷**；未修改任何业务逻辑 | §5、`evidence/L5-failure-repro.log` |
| 5 | 真实源码 + 完整 diff/等效差异 + 实际测试命令及完整输出 | 七份源码 + SHA256 台账 + 三份完整日志 | §6、`src/`、`evidence/` |
| 6 | 安全边界保持不变 | 保持不变 | §0 |
| 7 | 四项整改说明、源码、启动入口证据、Mutex 异常退出证据、隔离账户盘点、L5 结论、更新后验收报告 | 见本报告 §2–§8 | 本文件 |

## 2. 正式库路径守卫（复核意见 #1）

### 2.1 源码与清单加载

- 源码：`src/core/guards.py`（77 行，SHA256 见 §6.1）。
- 清单来源：默认清单 `_DEFAULT_PROD_DB_PATHS` 内置已知正式库；环境变量 `NCM_PROD_DB_PATHS`（分号分隔）追加；`default_prod_paths()` 合并两者。
- 比对：`_normalize()` 走 `expanduser().resolve()` 规范化；`is_prod_db()` 判定路径相等，或位于任一正式库文件所在目录之内；`assert_not_prod_db()` 命中抛 `ProdDatabaseGuardError`，否则返回规范化路径。
- 无"模式开关"绕过：隔离环境通过使用隔离路径满足，而非关闭守卫。

### 2.2 启动调用位置（现状与顺序）

真实启动顺序见 `novelcloud.app.AppContext.__init__`：

1. `self.config = config or Config.load()`（加载配置）
2. `self.config.ensure_dirs()`（建目录）
3. `setup_file_logging(...)`（日志）
4. `self.db = Database(self.config.db_path)`（**打开数据库**）
5. `create_all()` 之后再装配 Vault / Safety / 各业务模块

**现状事实**：`guards.py` 尚未接入生产 `AppContext` 构造前的真实启动流程（全仓检索无生产模块 import 守卫，与初版 L2 一致）；生产接线属阶段 1 范围。

按复核意见允许的退路，本轮提供与真实顺序对齐的隔离引导骨架 `src/core/bootstrap.py`（`run_startup_preflight`）：

- 第一道：单实例锁（第 1 步之前，任何配置/账户/数据库/业务加载之前）；
- 第二道：`assert_not_prod_db(config.db_path)`（第 4 步 `Database(...)` 构造之前）；
- 守卫失败时回滚已获取的实例锁，避免句柄/锁泄漏。

### 2.3 边界用例覆盖

| 用例 | 覆盖边界 | 结果 |
| --- | --- | --- |
| `test_isolation_db_path_passes_guard` | 隔离 tmp 库通过守卫 | 通过 |
| `test_prod_db_path_rejected` | 正式库文件本身命中拒绝 | 通过 |
| `test_prod_db_parent_dir_rejected` | 正式库目录内其他文件命中拒绝 | 通过 |
| `test_relative_isolation_path_passes_guard` | 相对路径规范化后比对，隔离路径不命中 | 通过 |
| `test_parent_traversal_normalized_before_match` | `..` 折叠规范化后仍命中正式目录 | 通过 |
| `test_env_prod_paths_appended` | 环境变量追加清单生效 | 通过 |
| `test_symlink_target_resolves` | 符号链接解析到正式目标应命中 | **跳过**（当前 Windows 环境未开启符号链接创建权限，`OSError`；`_normalize` 已用 `resolve()` 具备解析能力，待有权限环境补跑） |
| `test_default_prod_paths_nonempty` | 默认清单非空，不依赖环境变量 | 通过 |

### 2.4 启动入口顺序隔离验证证据

`src/tests/test_stage0_bootstrap_app.py`：

- `test_preflight_passes_on_isolation_config`：隔离配置下引导通过，返回规范化库路径；
- `test_preflight_rejects_prod_db_before_database_opened`：伪正式库清单（落在 tmp 下，不触碰真实 `<prod_data_root>`）命中即抛 `ProdDatabaseGuardError`；断言前置校验**未创建/打开**该库文件（`not prod_db.exists()`），证明守卫在 `Database(...)` 构造之前；
- `test_mutex_check_precedes_guard`：顺序不可调换——第二实例场景第一道 Mutex 即拒绝，不会走到守卫。

## 3. 单实例 Mutex 应用级验证（复核意见 #2）

### 3.1 源码

- 源码：`src/core/single_instance.py`（112 行）。
- Windows 走 `CreateMutexW`，名称 `Local\NCM_SingleInstance_...`（按用户会话隔离）；`ERROR_ALREADY_EXISTS(183)` 判第二实例并立即 `CloseHandle`，不留引用计数；`WAIT_ABANDONED(0x80)` 仅置 `abandoned` 标志。
- 非 Windows 退化为占位文件锁（目标平台为 Windows）。

### 3.2 跨进程验证矩阵

第一实例由子进程 `src/tests/_stage0_mutex_holder.py` 承担，测试进程作为第二实例；不再以同进程两个对象直接 `acquire()` 作为应用级证据。

| 验证点 | 用例 | 结果 |
| --- | --- | --- |
| 第一实例成功获取锁 | `test_cross_process_second_instance_rejected_before_business`（holder 输出 `ACQUIRED`） | 通过 |
| 第二实例在加载账户/开库/业务流程前被拒绝 | 同上：第二实例 `acquire() is False`、`is_second_instance is True` | 通过 |
| 第二实例不持有 Mutex 句柄、不触发上传 | 同上：第二实例路径 `_handle is None`；holder/第二实例均不构造 `AppContext`、不调用 router/account | 通过 |
| 正常退出后锁可重新获取 | `test_mutex_reusable_after_clean_child_exit` | 通过 |
| 异常退出后 OS 回收、锁可重新获取 | `test_mutex_released_by_os_after_abnormal_child_exit`（`terminate()` 强杀，轮询窗口内 OS 释放后重获） | 通过 |
| abandoned 不自动恢复旧任务 | `test_abandoned_flag_does_not_authorize_resume`：无 `resume_old_task` 接口；旧任务恢复须先核查旧任务与远端状态 | 通过 |

### 3.3 残留竞态修复说明

首轮全量回归发现两个同进程旧例在全量串跑时失败：`run_startup_preflight` 守卫抛错时已获取的实例锁未回滚，句柄/锁泄漏到进程内，影响后续判断。已在 `bootstrap.py` 守卫异常路径 `inst.release()` 回滚；同进程旧例改用唯一 Mutex 名避免与默认名串扰。修复后全量回归失败集合收敛为仅 L5（见 §5）。

## 4. 隔离账户与云端测试目录（复核意见 #3）

**状态：未完成（未写成已验收）。**

- 本机仅有正式配置：`data_root = <prod_data_root>`，对应正式库；未发现独立测试账户凭据。
- 未在真实云端创建专用 `_ncm_test/` 隔离目录；本轮未连接真实云盘，未执行任何云端写操作。
- 现有 `tmp_path` 夹具仅证明本地测试隔离，**不能证明真实云端隔离**。
- 阶段 1 真机验收前须补齐：独立测试账户（不复用正式账户写操作、不改正式账户配置）、专用 `_ncm_test/` 目录、记录账户标识/隔离目录/权限范围。本项不要求本轮开发真实上传功能。

## 5. 全量测试失败核实：L5（复核意见 #4）

### 5.1 失败记录

- 用例：`tests/test_upload_name.py::test_renamed_book_goes_back_to_upload_queue`
- 完整日志：`evidence/L5-failure-repro.log`；全量日志：`evidence/stage0-full-regression.log`。
- 断言（`test_upload_name.py:73`）：`files = ctx.upload.pending_files(book_id)`，`assert files`，实际 `assert []`（返回空）。
- 调用链：`library.update_book_info(..., rename_local=True)` 改名并本地重命名 → 旧名云端 verified 位置未被置 stale → `upload.pending_files(book_id)` 返回空。

### 5.2 失败机制（现象层）

`_PENDING_SQL` 判定口径：当前版本文件**不存在**一条 `cloud + verified` 位置即排队；只判断"有无 verified 云端位置"，**不比对云端名与本地名是否一致**。改名后旧名云端 verified 位置仍在，故被判"已传"，不重新排队。

### 5.3 修改前基线比对

- 测试文件 `test_upload_name.py` 相对 `main` 基线**无差异**（`git diff main` 为空）。
- `upload.py` 工作区相对 `main` 的改动：新增上传中间态/补偿方法（`_set_upload_state`、`list_unfinished_uploads`、上传状态机持久化），**未改** `_PENDING_SQL` 与 `pending_files` 判定；`main` 基线的 `_PENDING_SQL` 与当前一致。
- `library.py` 工作区相对 `main` 的改动：仅 `set_rating` 档位口径，**未碰** `update_book_info` 与云端位置状态；`main` 基线 `update_book_info` 同样不写云端位置状态。
- 其余被改生产文件（`models.py`/`session.py`/`pipeline.py`/`app.py`/`version_update.py`）：仅新增上传状态列与迁移、版本复核防护，未触及位置状态或 pending 判定链。
- 阶段 0 新增骨架（`guards`/`single_instance`/`audit`/`bootstrap`）未被任何生产模块 import（全仓检索确认），不可能影响该链路。

### 5.4 分类标注

**原因尚未最终确定，倾向既有缺陷。**

- 倾向既有缺陷：判定链涉及的 SQL 与改名逻辑在 `main` 基线与当前工作区一致；本轮阶段 0 改动不触及该链路。
- 不能直接认定"已确认既有失败"：本地 `main` 为较早快照，工作区存在 NCM2 批次累积的未提交改动；历史归档测试日志均为定向子集，**未留存该用例修改前通过/失败的全量基线记录**，缺少"修改前通过 → 修改后失败"的直接证据，按复核口径不在无基线记录下定论。
- 本轮**未为让测试全绿而修改任何无关业务逻辑**；L5 保留失败状态，列入阶段 1 前后对账项。

## 6. 源码与差异台账（复核意见 #5）

### 6.1 源码清单与哈希

> 归档为脱敏副本：正式库路径、本地绝对路径、工程标识以占位符替代；下表哈希对应脱敏副本。

| 文件 | 行数 | 大小 | SHA256 |
| --- | --- | --- | --- |
| `src/core/guards.py` | 77 | 2481 B | `3631D570BCC2F629AAA3FCA85AFB4C8A8F98C527D24280513BC300E05088FFA0` |
| `src/core/single_instance.py` | 112 | 4103 B | `E0F8D70B8C62B5A8209EA84F51AD4A7DDB9123E9F0F082CDD558684C17B73258` |
| `src/core/audit.py` | 72 | 2550 B | `5FB9D4EAB22F61381766790F440D85CD56B9E4291053D982A7E9D72734196641` |
| `src/core/bootstrap.py` | 73 | 2925 B | `1DF045021B8A299635349BD1E103D46E695AD5A6A61CD6D7E5EC2C605B61BBD8` |
| `src/tests/test_stage0_guards.py` | 169 | 6148 B | `0BA1266516516DA3090475558B1E1979A5800C8A3AC0EDA5F24D730D8D6BF44E` |
| `src/tests/test_stage0_bootstrap_app.py` | 154 | 5559 B | `A89D3EA2D65AA7030D8C615AE51719C938E447DCAAAFBABAD7BA5F4D7BCA0E22` |
| `src/tests/_stage0_mutex_holder.py` | 44 | 1331 B | `8E57F5849964EB86DBA4B5ADA9E571914567306D685E768850E260B28C4E5067` |

### 6.2 等效源码差异说明

- 本轮阶段 0 新增：`bootstrap.py`、`test_stage0_bootstrap_app.py`、`_stage0_mutex_holder.py`；在既有骨架测试上补边界用例、唯一名隔离与异常回滚。
- 本轮阶段 0 **未修改任何已跟踪生产业务文件**。工作区相对 `main` 存在的一批已跟踪文件改动（`upload.py`/`library.py`/`models.py` 等）为 NCM2 批次累积的未提交改动，非阶段 0 产物；其中与 L5 链路相关部分已在 §5.3 逐项核对。
- 骨架为未跟踪（untracked）文件，`git diff` 不覆盖；等效差异以 §6.1 完整源码 + 哈希台账 + §6.3 测试输出提供独立复核。

### 6.3 测试命令与完整输出

定向（阶段 0 骨架 + 引导 + 跨进程验证）：

```
<venv-python> -m pytest tests/test_stage0_guards.py tests/test_stage0_bootstrap_app.py -q
```

结果：**19 passed, 1 skipped（1.85s）**；跳过项为符号链接权限受限用例。完整输出见 `evidence/stage0-targeted-baseline.log`。

全量回归：

```
<venv-python> -m pytest tests/ -q
```

结果：**778 passed, 1 failed, 1 skipped, 104 warnings（73.36s）**；唯一失败为 §5 的 L5。完整输出见 `evidence/stage0-full-regression.log`。

警告均为既有 `datetime.utcnow()` DeprecationWarning，与本轮无关。

## 7. 更新后的阶段 0 验收结论

### 7.1 已落地并通过自动化验证

- 正式库路径守卫（含相对路径/规范化折叠/环境变量/父目录边界）；
- 单实例 Mutex 跨进程应用级验证（第二实例业务前拒绝、正常/异常退出重获、abandoned 不授权恢复）；
- 上传前审计骨架（字段齐全、密钥类字段脱敏、明文凭据不落盘）；
- 与真实启动顺序对齐的隔离引导骨架及顺序验证。

### 7.2 仍未完成 / 遗留清单

| # | 事项 | 状态 | 阶段 1 前置 |
| --- | --- | --- | --- |
| L1 | 独立测试账户 + 专用 `_ncm_test/` 云端目录 | 未完成 | 进入阶段 1 真机验收前补齐，记录账户标识/目录/权限范围 |
| L2 | 守卫接入 `AppContext` 构造前真实启动链路 | 未接线（骨架就位，隔离顺序已验证） | 阶段 1 在 `Database(...)` 前调用 `assert_not_prod_db` |
| L3 | Mutex 接入应用启动入口 | 未接线（骨架就位，跨进程行为已验证） | 阶段 1 接入启动期，第二实例拒绝退出 |
| L4 | 审计接入上传前调用点 | 未接线（骨架就位） | 阶段 1/2 由 Router 上传前调用 |
| L5 | `test_renamed_book_goes_back_to_upload_queue` | 原因尚未最终确定，倾向既有缺陷；未改业务逻辑 | 阶段 1 前后对账；缺修改前全量基线留痕 |
| L6 | 正式库 SHA256 基线 | 未取到（占用中） | 库可访问时补记，期间以 size/mtime 核对 |
| L7 | 符号链接边界用例 | 跳过（环境无建链权限） | 有权限环境补跑；`resolve()` 解析逻辑已就位 |
| L8 | 非 Windows 单实例为退化占位 | 已知限制 | 目标平台 Windows，跨进程机制未实现前不承诺 |
| L9 | v4 真机协议、Token 加密、续传依据 | 待阶段 1/2 真机 | 按定稿待实测项推进，无证据保持 unknown |

### 7.3 准入口径

阶段 0 骨架的隔离自动化验证本轮补齐；**阶段 0 不替代真机隔离验收**。进入阶段 1 前须补齐 L1（隔离账户/目录）、L6（正式库 SHA256），并对 L5 给出基线对账结论。
