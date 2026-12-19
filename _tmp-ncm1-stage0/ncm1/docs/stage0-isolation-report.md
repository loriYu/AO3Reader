# NCM 1.0 阶段 0 · 隔离准备验收报告（2026-12-20）

> 对应开工定稿 §22。本轮为阶段 0 隔离准备：新增隔离骨架代码与自动化测试，**未接生产上传链路、未写正式库、未连真实云盘写操作**。
> 结论：阶段 0 骨架项 5/6/7/8/9 已落地并通过自动化测试；项 1–4 的隔离库/配置/账户/云端目录以测试夹具验证，**真机隔离账户与隔离云端目录待真机环境准备**（本轮未连真实云盘）。

## 1. 基线与边界

- 正式库：`正式库目录\library.db`，基线 size `（大小已脱敏）` B，mtime `（基线时间已脱敏）`。SHA256 因库被另一进程占用本轮未能读取（占用状态），以 size/mtime 留档；阶段 1 起在可访问时补记 SHA256。
- 本轮未对正式库执行任何写入；未在真实云端正式目录上传/覆盖/删除/移动；未改正式账户配置；未删本地同步目录或云端资料。
- 运行环境：Windows，测试解释器 `python`（Python 3.13 / pytest 9.2）。

## 2. 实际修改文件清单

| 文件 | 类型 | 行数 | 职责 | 阶段 0 工作项 |
| --- | --- | --- | --- | --- |
| `app/novelcloud/core/guards.py` | 新增骨架 | 77 | 正式库路径规范化比对；命中清单拒绝启动；环境变量追加正式路径清单 | 项 5、8 |
| `app/novelcloud/core/single_instance.py` | 新增骨架 | 112 | Windows 命名 Mutex 单实例；第二实例拒绝；WAIT_ABANDONED 仅标记不授权恢复；非 Windows 退化占位 | 项 6 |
| `app/novelcloud/core/audit.py` | 新增骨架 | 72 | 上传前审计记录（账户 ID/目标目录/任务 ID/动作/结果）JSONL；密钥类字段脱敏 | 项 7 |
| `app/tests/test_stage0_guards.py` | 新增测试 | 122 | 守卫 / Mutex / 审计 / 隔离边界自动化用例 | 项 1–4、8、9 |

**未改动既有模块**：`app/novelcloud` 既有业务代码、`app/tests` 既有测试均未修改；新增三个骨架模块未被任何既有模块 import（已检索确认）。

## 3. 代码差异要点

### 3.1 正式库路径守卫（`core/guards.py`）

- `assert_not_prod_db(path, prod_paths=None)`：规范化（expanduser + resolve）后比对正式清单，命中抛 `ProdDatabaseGuardError`。
- 比对口径：路径相等，或位于正式库文件所在目录之内。
- 默认清单含已知正式库 `正式库目录\library.db`；可用环境变量 `NCM_PROD_DB_PATHS`（分号分隔）追加。
- 无"模式开关"绕过：隔离环境通过使用隔离路径满足，而非关闭守卫。

### 3.2 单实例 Mutex（`core/single_instance.py`）

- 名称：`Local\NCM_SingleInstance_NCM`（按用户会话隔离，不含秘密信息）。
- `CreateMutexW`；`ERROR_ALREADY_EXISTS(183)` 判定第二实例并立即关闭句柄、不留引用计数。
- `WAIT_ABANDONED(0x80)` 置 `abandoned` 标志：**不提供"直接恢复旧任务"接口**；旧任务恢复须先核查远端（§7.2.1 / T-INT-19）。
- 非 Windows 退化为占位文件锁；阶段 0 不承诺跨进程强一致保护。

### 3.3 上传前审计（`core/audit.py`）

- `UploadAudit.record(...)` 追加 JSONL：时间戳、account_id、target_dir、task_id、action、result、extra。
- extra 键名含 token/secret/password/passwd/pwd/credential/authorization 的值置 `***`；其余值复用 `logs.mask_text`。
- 骨架暂不接 Router 调用链（阶段 1/2 接线）；不写正式数据库。

## 4. 测试命令与结果

### 4.1 阶段 0 定向测试

命令：

```
python -m pytest app/tests\test_stage0_guards.py -q
```

结果：**9 passed in 1.06s**。

| 用例 | 验证点 | 结果 |
| --- | --- | --- |
| `test_isolation_db_path_passes_guard` | 隔离 tmp 库通过守卫 | 通过 |
| `test_prod_db_path_rejected` | 命中正式清单被拒 | 通过 |
| `test_prod_db_parent_dir_rejected` | 正式库目录内其他文件同样被拒 | 通过 |
| `test_default_prod_paths_nonempty` | 默认清单非空 | 通过 |
| `test_single_instance_second_instance_rejected` | 第一实例获取成功，第二实例拒绝 | 通过 |
| `test_mutex_reusable_after_release` | 释放后可再获取 | 通过 |
| `test_abandoned_flag_does_not_authorize_resume` | abandoned 不授权直接恢复旧任务 | 通过 |
| `test_upload_audit_records_fields_and_masks_secret` | 审计字段齐全；明文凭据不落盘 | 通过 |
| `test_isolation_config_and_db_outside_prod_list` | 隔离配置/库不命中正式清单 | 通过 |

### 4.2 全量回归

命令：

```
python -m pytest app/tests -q
```

结果：**768 passed, 1 failed, 104 warnings（68.32s）**。

唯一失败：`test_upload_name.py::test_renamed_book_goes_back_to_upload_queue`（改名后未重新排进待上传队列，`pending_files` 返回空）。

- **归属判定**：该用例位于 `library.update_book_info` / `pending_files` 既有链路；新增骨架模块未被任何既有模块 import（已检索），与阶段 0 改动无调用关联。判定为**既有基线失败**，不在阶段 0 扩大处理；列入遗留清单，交由阶段 1 前后核对。
- 警告均为既有 `datetime.utcnow()` DeprecationWarning，与本轮无关。

## 5. 隔离验证证据

### 5.1 正式库路径保护

- 自动化用例 `test_prod_db_path_rejected` / `test_prod_db_parent_dir_rejected` 验证：构造正式库样例路径，守卫抛 `ProdDatabaseGuardError` 拒绝启动。
- 正式库基线 size/mtime 见 §1；本轮脚本未对其执行写打开（除只读 size/mtime 查询）。

### 5.2 第二实例启动拒绝

- 用例 `test_single_instance_second_instance_rejected`：第一实例 `acquire() is True`；第二实例 `acquire() is False` 且 `is_second_instance is True`。
- 句柄在第二实例路径立即关闭，无残留引用计数（`test_mutex_reusable_after_release` 验证释放后可再获取）。

### 5.3 隔离账户与隔离目录

- 测试夹具以 `tmp_path` 建立独立 `data_root` / `config.json` / `Database`，用例 `test_isolation_config_and_db_outside_prod_list` 验证其不在正式清单。
- **真机隔离账户与隔离云端目录（前缀 `_ncm_test/`）尚未准备**：本轮未连真实云盘；该项留待阶段 1 真机验证前完成，须使用独立测试账户，不得复用正式账户。

### 5.4 正式库 / 正式云端未被触碰

- 正式库 size 未变（`（大小已脱敏）` B），mtime 未变（`（基线时间已脱敏）`）。
- 本轮无任何云端写调用；新增审计/守卫/Mutex 代码不含真实云端地址或上传动作。

## 6. 尚未完成事项与风险清单

| # | 事项 | 状态 | 保守处理 |
| --- | --- | --- | --- |
| L1 | 真机隔离测试账户与隔离云端目录 | 待准备 | 阶段 1 前完成；独立账户 + `_ncm_test/` 前缀；记录操作对象/结果/证据 |
| L2 | 守卫接入程序启动链路（AppContext/Database 构造前调用） | 未接线 | 骨架就位；阶段 1 接线时在打开数据库前调用 `assert_not_prod_db` |
| L3 | Mutex 接入启动入口 | 未接线 | 骨架就位；阶段 1 接入应用启动期，第二实例拒绝退出 |
| L4 | 审计接入上传前调用点 | 未接线 | 骨架就位；阶段 1/2 由 Router 上传前调用 |
| L5 | 既有基线失败 `test_renamed_book_goes_back_to_upload_queue` | 待核对 | 与本轮无关；阶段 1 前后复核对账，不冒充本轮修复 |
| L6 | 正式库 SHA256 基线 | 未取到（占用中） | 阶段 1 可访问时补记；期间以 size/mtime 核对 |
| L7 | 非 Windows 单实例为退化占位 | 已知限制 | 目标平台为 Windows；跨进程机制未实现前不承诺多实例安全 |
| L8 | v4 真机协议、Token 加密、续传依据 | 待阶段 1/2 真机 | 按定稿 §15 待实测项推进，无证据保持 unknown |

## 7. 阶段 0 验收结论

- 已完成：路径守卫、Mutex 骨架、审计骨架、隔离边界自动化测试；定向 9 项全过；全量回归除 1 项既有基线失败外全部通过。
- 未完成：真机隔离账户/目录、三处骨架的启动链路接线（属阶段 1 范围）。
- **阶段 0 不替代真机隔离验收**；进入阶段 1 前须补齐 L1/L6 并复核 L5。
