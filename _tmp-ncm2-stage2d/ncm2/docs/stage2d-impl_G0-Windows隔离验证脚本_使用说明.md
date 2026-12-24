# G0 Windows 隔离验证脚本 · 使用说明

> 本轮交付只代表 **Windows 验证工具准备完成**，不代表 Windows 测试通过，不代表 G0 通过。
> 待复核通过前，不要在本机运行有待复核的脚本；用户在 Windows 本机实际运行并回传日志后，再由 ChatGPT 按固定 SHA 的 GitHub Raw 独立复核测试结果。
> UV-10、D5-2、UV-7、C1–C4 等既有挂账全部保留；本轮不进入 G1/G2/G3，不部署，不开放生产写路径。

## 1. 交付物

| 文件 | 说明 |
|---|---|
| `scripts/Run-WindowsVerify.ps1` | Windows 本机隔离验证启动脚本（PowerShell，兼容 5.1 / 7.x） |
| `scripts/verify_common.ps1` | 公共安全函数模块：安全根校验、RootId 根身份标记读写与核验、后代链接递归扫描、本轮结果收集与完整性校验、未执行组推导、现场处置编排（只校验与记录，不自动递归删除）；主脚本与回归脚本共用同一份实现 |
| `scripts/test_windows_verify_isolation.ps1` | 真实函数行为回归脚本（pwsh 下可跑，不跑业务 pytest，直接调用公共模块真实函数） |
| `scripts/check_windows_script_static.py` | 静态检查 + AST 解析 + 行为回归入口 |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 本说明 |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 静态检查 / AST / 回归原始输出记录（非 Windows 实测） |

固定代码基线：`1be266b65994f04c499dcf83f216d40d58144ac5`。
脚本检出后会把 `git rev-parse HEAD` 与该 SHA **逐字符精确比对**，不一致立即停止，不使用旧副本结果。

## 2. 运行前请先阅读（不静默执行高风险操作）

脚本只做：克隆/检出基线、建独立 venv、按基线内 `requirements.txt` 装依赖、跑本地隔离 pytest。
执行前请先打开 `scripts/Run-WindowsVerify.ps1` 通读：确认它没有写入云端凭据、正式书库路径或生产写路径。
脚本不读取用户全局云盘配置，不注入任何 token/账号环境变量。

## 3. 如何启动

在 Windows 本机打开 PowerShell（普通用户即可，无需管理员），进入脚本所在工程目录后调用：

```powershell
# 工程目录：仓库根\_tmp-ncm2-stage2d\ncm2
powershell -ExecutionPolicy Bypass -File .\scripts\Run-WindowsVerify.ps1
```

`-ExecutionPolicy Bypass` 仅对本次进程生效，不修改系统执行策略。

常用参数（均有默认值，可直接裸跑）：

| 参数 | 默认 | 作用 |
|---|---|---|
| `-BaselineSha` | `1be266b65994f04c499dcf83f216d40d58144ac5` | 强制校验的基线 SHA，不一致即退出 |
| `-WorkRoot` | `%TEMP%\ncm2-win-verify-<RunId>` | 隔离临时根目录；自定义路径须通过安全校验 |
| `-ReuseRepo` | 关 | 复用同一隔离根内的仓库（核对 RootId/路径/基线/结构，仍 fetch、checkout 基线 + 完整性校验）；每轮 logs/results 仍独立 |
| `-KeepOnFailure` | 关 | 失败时保留现场（失败默认也保留，此参数显式声明） |
| `-StopOnFirstFailure` | 关 | 首个失败组后停止；默认跑完剩余组以便一次收集全部失败 |
| `-CleanupOnSuccess` | 关 | 成功后仅触发安全校验与结构化记录，**不触发自动递归删除**；隔离根与日志默认保留待手动处理 |
| `-PytestVersion` | 空 | 固定 pytest 版本；留空不锁版本（业务依赖仍严格取自 requirements.txt） |

示例（失败保留现场、首个失败即停）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-WindowsVerify.ps1 -StopOnFirstFailure -KeepOnFailure
```

## 4. 是否需要管理员权限

**不需要。** 脚本只在用户 `%TEMP%` 下建目录、建 venv、跑测试；不写 `Program Files`、不改注册表自启、不安装系统服务、不请求提权。

## 5. 隔离身份与本轮专属目录（结果隔离）

**身份分两层**（标记 `.ncm2-verify-marker` 内分别记录）：

- **RootId**：隔离根的稳定身份，新建时生成一次，跨多轮复用保持不变；复用时核对 RootId、规范化路径、基线 SHA、目录结构。
- **RunId**：单轮运行身份，每轮独立生成（时间戳 + GUID 后缀）；复用轮次只刷新标记内的最近一轮 RunId，不改 RootId/路径/基线/结构。

每轮日志与结果落在本轮 RunId 专属子目录，**汇总只读本轮结果**，不读取其他轮次的 `results`/`logs`：

```
%TEMP%\ncm2-win-verify-<RunId>\
├── .ncm2-verify-marker   # 专用身份标记：root_id(稳定)、run_id(最近一轮)、路径、基线、期望子目录
├── repo\                 # 克隆的仓库，检出到基线 SHA
├── .venv\                # 独立虚拟环境（与用户现有 Python 环境隔离）
├── data\                 # 隔离临时 SQLite 数据根（NCM2_DATA_DIR 指向此处）
├── logs\<RunId>\         # 本轮环境信息、依赖清单、各组 pytest 原始日志
└── results\<RunId>\       # 本轮各组结果 JSON、summary.json/summary.txt、cleanup.json
```

- **结果隔离**：上一轮的分组 JSON 不会混入本轮 `summary`；读取结果时逐文件核对 `run_id` 与本轮 RunId 一致，旧轮次文件即使被放入当前目录也会被拒绝并记入错误。`-StopOnFirstFailure` 中断时，未执行的分组在 summary 中标为 `not_run_groups`，不计通过、不继承旧轮次结论。
- **复用不串结果**：`-ReuseRepo` 复用同一根时，新轮次新建独立 `logs/<RunId>`、`results/<RunId>`；旧轮次目录原样保留，不被覆盖、并入或删除；复用不继承旧轮次测试结果。
- **分组 JSON 元数据**：每份记录 `run_id`、`started_at`、`finished_at`、`exit_code`、`command`、`log`、`passed/failed/skipped/errors`。
- **结果读取完整性**：`Read-RoundResults` 逐文件校验 `run_id` 与本轮一致、必要字段（`run_id/group/status/exit_code/log`）齐全；JSON 解析失败、缺 `run_id`、`run_id` 不匹配、必要字段缺失一律记入 `result_read_errors` 并阻断最终汇总通过，**不静默丢弃任何结果文件**；任一完整性异常都不会生成 `overall_passed=true`。
- **结果目录枚举 fail-closed**：结果目录不存在、不是目录、无法读取、无法枚举，一律返回 `Ok=false` 并记入明确 Errors；枚举不使用 `SilentlyContinue` 静默忽略异常；本轮已有已执行分组但结果目录为空（无任何有效结果）也阻断。
- **分组一一对应核对**：读取函数接收本轮实际已执行分组清单（`ExpectedGroups`，来自主脚本 `ExecutedGroups.Keys`）；每个已执行分组必须有且仅有一份有效结果——**缺失结果、同一分组重复多份、清单外未知分组**均阻断；未执行分组不在清单内，不要求有结果文件，仍由 `not_run_groups` 单独记录，不误判为缺失。
- **目录/分组异常记录**：缺失/重复/未知分组分别记入 `MissingGroups`/`DuplicateGroups`/`UnknownGroups`，与文件层错误一并进入 `result_read_errors` 阻断汇总。
- **状态与退出码语义校验**：`status` 仅允许 `passed`/`failed`/`blocked`；`exit_code` 必须为整数类型且落在 int 安全范围（拒绝字符串/浮点/空值/越界）；状态与退出码严格不重叠——`passed` 退出码 0、`failed` 退出码为正整数(>0)、`blocked` 退出码为 -1；未知状态、类型非法、越界、状态与退出码矛盾一律记入错误并阻断。越界整数先判范围再收窄，不因类型转换异常中断汇总。合法的 `failed`/`blocked` 结果保留在结果集（不当作 JSON 损坏丢弃），汇总另据结果集复核是否存在 failed/blocked，不只依赖内存中的 `OverallFailed`；任一失败、阻断或状态不可信都不生成 `overall_passed=true`。
- **处置时机**：脚本**不执行自动递归删除**。即使全部通过且显式加 `-CleanupOnSuccess`，公共模块也只做 fail-closed 校验与结构化记录，校验通过返回 `retained`，隔离根与日志保留待用户手动处理。
- **保留时机**：任一失败、环境阻断、中断退出、校验被拒或复核异常，隔离根整体保留，便于复核现场；外部目标内容不会被删除。
- 测试夹具自身使用 pytest `tmp_path`/临时数据库，不读写 NCM 1.0 正式书库与正式资料。

## 6. 工作区完整性校验

`git checkout <BaselineSha>` 后执行 `git status --porcelain`，**tracked 改动与 untracked 未跟踪文件同时检查**：

- 存在任何条目即阻断（退出码 5），不执行 pytest；
- 脚本**不** `reset` / `clean` / `checkout --force` / `stash`，不覆盖用户已有文件；
- 检出 HEAD、`status --porcelain` 原始输出与最终判断均写入 `environment.txt`。

## 7. 处置边界与防绕过（公共模块 `verify_common.ps1`）

- **默认根**：必须位于系统 `%TEMP%` 下；目录名使用专用前缀 `ncm2-win-verify-`。
- **自定义 `-WorkRoot` 校验**：拒绝磁盘根目录、用户主目录、`Program Files`、工程目录以及非专用隔离目录；规范化路径后比对前缀边界，不允许路径别名/拼接绕过。
- **专用标记**：隔离根写 `.ncm2-verify-marker`，记录稳定 `root_id`、最近一轮 `run_id`、规范化路径、基线、期望子目录结构。
- **后代链接递归扫描**：处置前枚举隔离根全部后代目录与文件，逐个检查 `ReparsePoint` 属性与 `LinkType`，至少覆盖 SymbolicLink、Junction 与其他 ReparsePoint；**不跟随链接**进入其目标目录。任一后代为链接、或无法枚举/无法判断类型，整体拒绝处置。
- **处置前复核**：复核时重读标记，核对 `root_id`、路径、基线、期望子目录结构，并对**全部后代做第二次完整链接扫描**（不只重查根目录与标记）；任一身份变化、结构变化、出现链接、属性未知或复核异常，即 fail-closed 拒绝，保留现场交人工处理。
- **竞态口径**：两次扫描只能缩小“检查 → 处置”之间的 TOCTOU 窗口，**不能完全消除竞态**；因无法提供不跟随 ReparsePoint、不删外部目标的可靠删除实现，本轮取消自动递归清理，不做“保证绝对安全”的承诺。
- **链接绕过**：根自身或内部任一 Junction / SymbolicLink 均拒绝复用与处置；外部目标内容不会被递归删除。
- **处置状态结构化记录**：处置结果写入 `cleanup.json` 与 `summary.json` 的 `cleanup` 字段，`action` 枚举为 `absent`（根不存在）/ `rejected`（fail-closed 拒绝）/ `retained`（校验通过保留现场）/ `failed`（复核异常兜底）/ `not-requested` / `pending`；另含 `reason`、`cleaned`（恒 `false`）、`retained`；拒绝或失败时明确记录原因，**不会静默吞掉后报告处置成功**。
- 安全根检查、根身份核验、链接扫描、处置编排全部在公共模块内，主脚本与行为回归调用同一份实现，不存在两套近似逻辑。

## 8. 如何中断

- 控制台按 `Ctrl+C` 中断当前 pytest 进程。
- 中断后隔离根**不会**被自动删除；脚本未注册开机/退出自动处置钩子。
- 重新运行生成新的 RunId 与独立目录；如需复用旧隔离根，加 `-ReuseRepo`（仍须通过标记身份与完整性校验）。

## 9. 日志保存在哪里

均在 `<WorkRoot>\logs\<RunId>\` 与 `<WorkRoot>\results\<RunId>\`：

| 文件 | 内容 |
|---|---|
| `environment.txt` | RootId、RunId、OS 版本/平台/架构、PowerShell 版本、git/python 版本、检出 HEAD、基线校验、`git status --porcelain` 原始输出与完整性判断、WorkRoot |
| `venv-packages.txt` | venv 内冻结的包清单（SQLAlchemy / PySide6 / cryptography / pytest 实际版本） |
| `<分组>.log` | 命令、开始时间、pytest 完整原始输出（`--tb=long` 保留失败堆栈）、结束时间、退出码；输出以追加方式写入，不覆盖前面的命令与时间 |
| `<分组>.json` | run_id、status、退出码、passed/failed/skipped/errors、起止时间、命令、日志路径、缺失文件 |
| `summary.json` / `summary.txt` | RootId、RunId、基线 SHA、HEAD、整体通过标志、是否提前停止、本轮已执行分组、未执行分组清单、结果读取错误清单、处置状态 |
| `cleanup.json` | 处置动作（absent/rejected/retained/failed/not-requested/pending）、拒绝或失败原因、`cleaned`（恒 false）、`retained` 布尔；未请求处置时为 `not-requested` |

## 10. 如何确认测试基线 SHA

1. 脚本克隆后执行 `git checkout <BaselineSha>`；
2. 读取 `git rev-parse HEAD` 并与 `-BaselineSha` 逐字符比对；
3. 相等才继续装依赖、跑测试；不等直接退出（退出码 3），不产出测试结论；
4. 检出 HEAD 同时写入 `environment.txt` 与 `summary.json`。

回传结果时请一并附上 `environment.txt` 与 `summary.json`，供复核确认运行的就是基线 `1be266b`。

## 11. 退出码约定

| 退出码 | 含义 |
|---|---|
| 0 | 全部通过 |
| 1 | 存在失败分组 |
| 2 | 环境阻断：缺 Git / Python 等必需外部工具 |
| 3 | 克隆 / checkout / 基线 SHA 校验失败 |
| 4 | venv / 业务依赖 / pytest 安装失败 |
| 5 | 工作区完整性阻断：tracked 或 untracked 非空 |
| 6 | 隔离根配置阻断：路径不合法、标记缺失或身份不一致 |

## 12. 失败时如何保留现场

- 失败默认不删除 `<WorkRoot>`；`<分组>.log` 含完整堆栈与环境信息，`<分组>.json` 记录退出码与计数。
- 请勿在失败后手动修改临时副本源码或放宽测试再跑；如发现缺陷，先回传失败用例、日志与现场路径，按门禁流程处理。
- 脚本不因 Windows 环境缺组件而跳过依赖假报通过：缺 git/python、venv/依赖/pytest 安装失败均中止并返回非零退出码。

## 13. 测试分组

| 分组 | 覆盖范围 |
|---|---|
| `G0_d5_d6_security` | D5/D6 授权链、入口契约、路径/哈希/许可/闸门/上下文/启动韧性 |
| `G1_d7_a_to_f` | D7 A–F：导入、归档、云端隔离、Vault、删除、备份恢复、任务/库/读端 |
| `G2_production_gate` | 生产闸门 / fail-closed / 装配引导与可信模式 |
| `G3_g0_new` | G0 新增四笔测试（D5-6 / D5-9 / D5-10） |
| `G4_qt_ui` | Qt/PySide6 UI 与隐私展示链路（offscreen 离屏运行） |
| `G5_full_suite` | 全量 `tests/`（最后执行） |

分组间允许少量文件重叠；全量组最后单独执行。分组清单已在静态检查侧与 `tests/` 实际文件逐一比对，87 个测试文件全部归入分组，无遗漏。

## 14. 禁止边界（脚本与运行口径）

- 不连接小蓝云盘、缤纷云、小蓝 S4；不使用真实云端凭据。
- 不接触 NCM 1.0 正式书库与正式资料；不执行真实上传/下载/删除/覆盖/迁移。
- 不解除任何生产 fail-closed；不修改已验收 D5/D6 安全规则；不放宽测试断言。
- 不把 Linux 测试结果记作 Windows 结果。

## 15. 静态检查 / AST / 回归口径

本轮检查分三层，原始记录见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`：

- **静态规则**：基线 SHA、分组清单一致性、pytest 调用形式、隔离变量、危险动作扫描、结果隔离、完整性、处置边界（公共模块函数、后代递归链接扫描、不跟随、处置前复核、不自动递归删除、处置状态结构化、结果读取完整性阻断）、日志完整性规则断言。
- **AST 解析**：环境提供 PowerShell 7.4.6 便携解析器时，用 Parser API 对主脚本、公共模块、回归脚本三个文件做语法解析，0 parse errors；解析器不可用时该层标注未完成，不声称语法验证通过。
- **行为回归**：`test_windows_verify_isolation.ps1` dot-source 公共模块，直接调用真实函数（安全根、根身份、链接扫描、`Read-RoundResults`、`Get-NotRunGroups`、处置编排），不另写近似筛选逻辑，覆盖：
  - 旧轮次六组结果不混入本轮 summary（真实 `Read-RoundResults`）；本轮失败结果保留；未执行组由真实 `Get-NotRunGroups` 推导为 not-run；旧结果文件保留不删；
  - 结果完整性：旧轮次结果放入当前目录、缺 `run_id`、`run_id` 不匹配、JSON 格式损坏、必要字段缺失五类异常均被识别并记入错误，`Ok=false` 阻断通过；合法本轮结果仍被收集，磁盘异常文件不删；旧轮次独立目录文件原样保留；
  - 目录与分组完整性：正常完整目录 `Ok=true`；空目录、目录不存在、已执行分组缺结果、同组重复、清单外未知分组均 `Ok=false` 阻断；未执行组无文件不误判缺失；不可枚举目录在 Linux 不可靠模拟时标 SKIP；
  - 状态/退出码语义：`passed/0`、`failed/正整数(>0)`、`blocked/-1` 合法保留；`passed/非零`、`failed/0`、`failed/-1`、`blocked/非-1`、未知 `status`、字符串 `exit_code`、越界整数、缺 `exit_code` 均 `Ok=false` 阻断；合法 failed/blocked 保留在结果集，汇总复核结果集存在 failed/blocked；
  - 连续两轮复用：同一 RootId 不变、两轮 RunId 不同，第二轮 summary 不混入第一轮结果，第一轮文件保留；
  - 脏仓库（含未跟踪文件）被拒绝；合法根校验通过但保留现场（`retained`，`cleaned=false`），目录与日志未被自动删除；
  - 根自身链接 / 后代 Junction / 后代 SymbolicLink / 内部嵌套链接均拒绝且外部目标保留；缺标记 / RootId 不符 / 路径不符 / 子目录缺失或被替换为非目录均拒绝；处置前复核重扫全部后代。
  - 本轮 Linux 回归统计：**PASS=98 / FAIL=0 / SKIP=4**。
  - Junction 为 Windows 专有概念，Linux 环境无法可靠创建，对应用例标 **SKIP（环境未支持）**，不伪造通过；SymbolicLink 用例在 Linux 实测通过。
  - 不可枚举目录 / 类型未知、处置前窗口竞态替换两类分支在单次调用内不可外部触发，标 SKIP，由静态规则与代码审查覆盖；其中目录不可枚举用例在 Linux 因权限可被穿透读取，同样标 SKIP，保留 Windows 专用验证项。

以上均为 Linux/隔离环境下的静态与模拟回归，**不冒充 Windows 实测**；脚本能否在 Windows 正确解析与运行、各分组兼容性如何，须以本机实跑结果为准。
