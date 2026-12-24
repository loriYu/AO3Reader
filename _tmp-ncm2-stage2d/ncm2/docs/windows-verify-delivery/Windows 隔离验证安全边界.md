# Windows 隔离验证 · 安全边界说明

> 本说明逐条核对实际脚本源码得出；对应实现位于 `scripts/Run-WindowsVerify.ps1` 与 `scripts/verify_common.ps1`。这些是**隔离设计与静态/已完成回归结论**，不代表 Windows 本机实测通过；Windows 真实行为仍需在本机运行后由独立复核确认。

## 一、隔离边界（脚本如何保证不越界）

| 边界项 | 实现事实（源码依据） |
|---|---|
| 独立临时目录 | 隔离根 `$WorkRoot` 默认 `%TEMP%\ncm2-win-verify-<RunId>`；下含 `repo`、`.venv`、`data`、`logs`、`results` 五个期望子目录。 |
| 固定检出指定 SHA | `-BaselineSha` 默认 `1be266b65994f04c499dcf83f216d40d58144ac5`；checkout 后 `git rev-parse HEAD` 必须等于基线，否则退出码 3，不使用旧副本结果。 |
| 独立 Python 虚拟环境 | venv 位于隔离根 `.venv`，解释器 `Scripts\python.exe`；业务依赖与 pytest 均装入该 venv，不改动本机 Python 环境。 |
| 独立测试数据 | 环境变量 `NCM2_DATA_DIR` 指向隔离根 `data`；`QT_QPA_PLATFORM=offscreen`（离屏 UI）；`PYTHONPATH` 指向隔离仓库 `src`。 |
| 不使用正式数据库 / 书库 | 测试夹具读写隔离 `data` 内的临时库；脚本不读取、不定位、不写入 NCM 1.0 正式书库路径。 |
| 不连接云盘 | 脚本不含云盘连接逻辑；`requirements.txt` 中云端相关依赖（requests 等）处于注释状态。 |
| 不使用真实凭据 | 启动时清除已知凭据环境变量 `NCM_CLOUD_TOKEN`、`NCM_BARE_TOKEN`、`ONEDRIVE_TOKEN`、`BIFENGLY_SECRET`、`WEBDAV_PASSWORD`；脚本不读取或写入任何凭据。 |
| 不执行真实写操作 | 不执行真实上传、下载、删除、覆盖或迁移；测试中的"upload/download/delete/backup"等均为隔离夹具内的服务/测试名，不触达真实远端。 |

## 二、完整性与结果隔离（防旧结果混入、防误判）

| 核查项 | 实现事实 |
|---|---|
| 旧轮次结果不混入 | 每轮生成唯一 `RunId`；日志/结果落在 `logs\<RunId>`、`results\<RunId>`；汇总只读取本轮 `results\<RunId>`，不读取其他轮次目录。 |
| 严格核对 RunId | `Read-RoundResults` 逐文件核对 `run_id` 与当前 RunId 一致；不符记入错误并阻断。 |
| 严格核对分组清单 | 按本轮实际已执行分组（`ExecutedGroups.Keys`）作为 `ExpectedGroups`；每个已执行分组有且仅有一份有效结果，缺失/重复/未知分组均阻断。 |
| 结果状态与退出码校验 | `status` 仅允许 `passed`/`failed`/`blocked`；`exit_code` 必须为整数且落在 int 安全范围；严格规则：`passed=0`、`failed=正整数(>0)`、`blocked=-1`；未知状态、类型非法、越界、矛盾均阻断。 |
| failed/blocked / 完整性异常判整体失败 | 汇总除内存标志外，复核有效结果集中是否存在 `failed`/`blocked`（`HasFailedOrBlocked`）；任一失败、阻断或结果不可信，`overall_passed=false`，退出码 1。 |
| 失败结果保留不丢弃 | 合法的 `failed`/`blocked` 保留在结果集，不当作 JSON 损坏静默丢弃；仅不可信结果不进有效集合并阻断。 |
| 工作区完整性 | `git status --porcelain` 同时覆盖 tracked 改动与 untracked 文件；存在任何条目即退出码 5；不静默 `reset`/`clean`/`checkout --force`/`stash`。 |

## 三、现场保留与删除边界

| 核查项 | 实现事实 |
|---|---|
| 保留失败现场 | 失败默认保留隔离根；`-KeepOnFailure` 仅显式声明保留。 |
| 无自动递归删除 | 公共模块不含 `Remove-Item`；`Remove-VerifyWorkRootSafe` 校验通过也只返回 `retained`，`cleaned=false`、`retained=true`。 |
| 链接 fail-closed | 除根及后代递归扫描外，创建目录/写标记前逐级检查磁盘根到 WorkRoot 的现存父级链，以及 TEMP/TMP 本身与其父级链（`Test-AncestorPathLinks` / `Test-AncestorPathPresence`）。路径身份分四态：存在且可读、确认不存在、访问被拒绝或不可读、身份/类型不可确认。只有 `ItemNotFoundException`（确认不存在）才进入 Missing；`UnauthorizedAccessException`、`IOException`、`DirectoryNotFoundException`、其他读取/访问异常、Get-Item 未返回对象，以及 Attributes/LinkType 读取异常，全部归为不可访问或身份不确定并 fail-closed（退出码 6）。确认不存在仅允许出现在待创建的叶子段，已存在祖先之后不得再出现缺失层级；任一级为 Junction/SymbolicLink/其他 ReparsePoint 同样拒绝，不跟随链接。 |
| 两次扫描的限制 | 处置前复核会重读标记身份/路径/基线/结构并再扫一遍全部后代；两次扫描只能缩小检查→处置窗口（TOCTOU），**不能完全消除竞态**。当前实现无法保证不跟随链接删除外部目标，因此不提供自动删除。 |
| `-CleanupOnSuccess` 不降低安全要求 | 该开关仅触发安全校验与结构化记录，不删除任何目录/文件；不允许为清理方便绕过链接检查。 |

## 四、环境与适用范围

- 适用环境：Windows 10/11，PowerShell 5.1 或 7.x；普通用户权限；预装 Git、Python。
- 隔离根安全校验（规范化后按边界判断）：
  - **允许**：`%TEMP%`/`%TMP%` 下一层、叶名以 `ncm2-win-verify-` 开头的专用隔离目录；常见 Windows 默认 TEMP（`%USERPROFILE%\AppData\Local\Temp`、`%LOCALAPPDATA%\Temp`）下的专用目录可安全通过。
  - **拒绝**：临时根（TEMP/TMP）本身；临时根下普通目录及其任意层级子级（含专用目录内部子目录）；磁盘根目录；用户主目录本身、`LOCALAPPDATA` 本身、`Program Files`/`Program Files (x86)` 本身；锚点之下、但不在允许临时根内的子级；工程目录本身及其任意子级。
  - 路径比较前先做规范化（`GetFullPath` + 去尾部分隔符）；目录名前缀不能绕过工程目录/受保护锚点/磁盘根/身份校验；TEMP 与 TMP 分别完整校验、互不豁免；TEMP 与 TMP 互相嵌套时，位于嵌套临时根下的深层子级拒绝放行。
  - 祖先路径身份判定：存在且可读才进入链接检查；`UnauthorizedAccessException`、`IOException`、`DirectoryNotFoundException`、其他读取/访问异常、属性或链接类型读取异常、身份无法确认，一律拒绝运行；不以“路径不存在”的判断结果直接放行不可访问或身份不确定的路径。
- 复用隔离根：`-ReuseRepo` 仅复用根内仓库，仍会 fetch、checkout 基线并做完整性校验；复用时核对 RootId/路径/基线/结构，不要求标记中的 run_id 等于本轮 RunId；缺失/旧格式/不一致均拒绝复用，不删除、不覆盖既有目录。

## 五、明确未覆盖（不计为通过）

- Windows 本机实跑全部分组、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动与信号关闭、临时目录残留、检查→处置窗口竞态等兼容性，**均无本机实测证据**。
- Linux 隔离环境下的静态规则、AST 解析与行为回归**不冒充 Windows 实测**。
- 本轮材料完成不等于 G0 通过，不等于 NCM 2.0 可正式使用；不进入后续生产启用批次。
