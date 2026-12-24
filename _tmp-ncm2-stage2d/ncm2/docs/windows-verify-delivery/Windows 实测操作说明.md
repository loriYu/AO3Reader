# Windows 隔离验证 · 实测操作说明（普通用户照此操作）

> **这是一项隔离测试，不会替你升级或启用 NCM 2.0。** 脚本只在独立临时目录里运行本地隔离测试夹具和临时数据库；不连接任何云盘、不使用云端凭据、不读取或修改你的 NCM 1.0 正式书库，不执行真实上传/下载/删除/覆盖/迁移。
>
> **当前状态：脚本材料尚未经过 Windows 本机实测，本说明不等于测试通过，也不等于 NCM 2.0 可以正式使用。** 请先由独立复核确认本说明与脚本无误后，再在自己的 Windows 笔记本上运行。
>
> 本说明里的所有命令、参数、退出码均与实际脚本 `scripts/Run-WindowsVerify.ps1` 逐项核对一致；如发现说明与脚本不一致，以脚本为准并反馈复核，不要自行猜测命令。

---

## 0. 你需要先知道的几件事

| 项目 | 结论 |
|---|---|
| 测试性质 | 本地隔离 pytest 验证，不是生产验收，不启用 NCM 2.0 |
| 是否需要管理员权限 | **不需要**，普通用户身份即可 |
| 脚本默认产物位置 | 系统临时目录 `%TEMP%\ncm2-win-verify-<RunId>` |
| 固定检出代码基线 | `1be266b65994f04c499dcf83f216d40d58144ac5`（脚本会强制校验，不一致即停止） |
| 运行后是否自动删除目录 | **不会**。默认保留隔离根与全部日志/结果，需手动处理 |
| 运行失败是否会动你的正式资料 | 不会。所有写入都限制在隔离临时目录内 |

---

## 1. 运行前准备

### 1.1 Windows 版本

- 需要 **Windows 10 或 Windows 11**（Windows NT 10.0 及以上）。
- 查看版本：按 `Win + R`，输入 `winver`，回车；在弹出窗口查看"版本"。

### 1.2 PowerShell 版本

- 脚本兼容 **Windows PowerShell 5.1** 或 **PowerShell 7.x**；**不强制要求 7.4.6 这个精确版本**。
- 查看当前 PowerShell 版本，在 PowerShell 窗口执行：

```powershell
$PSVersionTable.PSVersion.ToString()
```

- 预期结果：显示 `5.1.xxxx` 或 `7.x.x`。
- 若版本号低于 5.1，先升级系统自带 PowerShell 或安装 PowerShell 7.x 后再继续。

### 1.3 需要你预先安装的依赖

脚本只负责在隔离目录内创建虚拟环境、安装业务依赖和 pytest；**以下两项需要你本机预先准备好**：

| 依赖 | 是否预装 | 查看命令 | 预期结果 |
|---|---|---|---|
| Git | 需预装 | `git --version` | 显示 `git version 2.xx...` |
| Python | 需预装 | `python --version` | 显示 `Python 3.x.x` |

- 在 PowerShell 中分别执行上面两条命令。
- 若提示"无法将……识别为 cmdlet"或"未找到命令"，说明该依赖未安装或未加入 PATH；请先安装并重新打开 PowerShell 再查。
- 下列内容**由脚本自行准备**，你无需手动安装：独立虚拟环境（venv）、`requirements.txt` 里的业务依赖、pytest。

### 1.4 不需要做的事

- 不需要管理员权限、不需要修改系统环境变量。
- 不需要预装 PySide6、SQLAlchemy、cryptography（这些进隔离 venv）。
- 不需要填写任何云盘地址、账号或密钥。

### 1.5 磁盘空间

- 脚本本身**不测量磁盘剩余空间**；隔离目录包含仓库副本、独立 venv（含 PySide6 等较大依赖）和临时测试数据。
- 建议在系统盘（`%TEMP%` 所在盘）**预留至少 2 GB 可用空间**；空间不足时会在创建 venv 或安装依赖阶段失败（退出码 4），不会占用你的正式资料。

### 1.6 检查能否访问 GitHub

- 脚本需要从 `https://github.com/loriYu/AO3Reader.git` 克隆代码。
- 检查网络连通性，在 PowerShell 执行：

```powershell
git ls-remote https://github.com/loriYu/AO3Reader.git HEAD
```

- 预期结果：输出一行 `HEAD` 对应的提交 SHA；不出现连接超时、认证失败。
- 若无法访问：先确认网络/代理，**不要**在脚本里填写任何凭据或绕过检查。克隆失败的处理见《Windows 异常停止与现场保留说明.md》。

### 1.7 确认当前运行的是正确版本的脚本

- 运行前确认你手上的脚本属于本轮交付（工具文件用途与校验值见《Windows 验证工具文件清单.txt》）。
- 固定代码基线以脚本内 `-BaselineSha` 默认值为准：`1be266b65994f04c499dcf83f216d40d58144ac5`；脚本检出后会再次比对 HEAD，不匹配即停止（退出码 3），不会使用旧副本结果。

---

## 2. 隔离验证范围（请先读完）

脚本在以下隔离边界内运行，**不会**越界：

- 使用**独立临时目录**作为隔离根（默认 `%TEMP%\ncm2-win-verify-<RunId>`）；常见默认 TEMP 位于 `%USERPROFILE%\AppData\Local\Temp` 或 `%LOCALAPPDATA%\Temp`，路径校验仅放行 TEMP/TMP 下一层、叶名带 `ncm2-win-verify-` 前缀的专用目录，同时拒绝临时根本身、临时根下普通目录及其任意层级子级、主目录本身、`LOCALAPPDATA` 本身、`Program Files`、工程目录及其子级；TEMP 与 TMP 分别完整校验，互相嵌套时的深层子级不放行。
- 在创建目录、写标记之前，脚本会逐级检查从磁盘根到隔离根的现存父级目录，以及 TEMP/TMP 本身与其上级目录。每一级按四态判定：存在且可读、确认不存在、访问被拒绝或不可读、身份/类型不可确认。**访问被拒绝、无法读取属性或链接类型、身份或类型无法确认（含 `UnauthorizedAccessException`、`IOException`、`DirectoryNotFoundException`、未返回对象）都会停止（退出码 6）**，不继续创建或写入；任一级是 Junction/符号链接等重解析点同样拒绝。确认不存在的目录仅允许出现在待创建的叶子段，不会借此跳过对上层已存在祖先的链接检查。
- 在该目录内**固定检出指定基线 SHA**，并强制校验 HEAD 与基线一致。
- 使用**独立 Python 虚拟环境**（隔离根下 `.venv`），不污染你现有的 Python 环境。
- 使用**独立测试数据**（隔离根下 `data`），环境变量 `NCM2_DATA_DIR` 指向它。
- 不使用你现有的 NCM 正式数据库；不读取或修改正式书库。
- 不连接小蓝云盘、不连接缤纷云 S3；不使用真实云盘凭据；脚本启动时会清除已知的云端凭据环境变量。
- 不执行真实上传、下载、删除、覆盖或迁移；不触碰你当前 NCM 1.0 正式资料。

> 醒目提示：**这是隔离测试，不会替你升级、启用或切换到 NCM 2.0。** 测试产物全部留在隔离临时目录内。

---

## 3. 运行步骤（按顺序执行）

> 工程目录指仓库内 `_tmp-ncm2-stage2d\ncm2` 这一层（`scripts`、`tests`、`src`、`requirements.txt` 所在目录）。

### 3.1 获取验证工具

- 从复核确认的 GitHub 固定版本获取脚本与说明；不要使用来源不明的副本。
- 本轮工具固定提交：`10e2398569664a5410459af207b5169e2942c801`；脚本 Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/scripts/`。旧提交（如 `f39a9286…`、`97a080d8…`、`bcacd20…`、`087c252…`、`bf5b559…`、`1cbee58…`、`eb6fbbb…`、`202591fe…`、`7d222a79…`、`d76b9675…`、`19b81160…`、`d2076edf…`、`a5c88c1c…`）为历史版本，不得作为当前可运行版本使用。
- 确保四个脚本文件位于工程目录的 `scripts\` 下：`Run-WindowsVerify.ps1`、`verify_common.ps1`、`test_windows_verify_isolation.ps1`、`check_windows_script_static.py`。

### 3.2 检查文件完整性

- 对照《Windows 验证工具文件清单.txt》核对文件是否齐全；SHA-256 校验值以该清单为准。
- 若清单中记录的哈希与本机文件不一致，**停止**，不要运行，先反馈复核。

### 3.3 打开 PowerShell

- 普通用户身份打开 PowerShell（无需管理员）。5.1 从开始菜单搜"Windows PowerShell"；7.x 可搜"PowerShell"或命令行 `pwsh`。
- 脚本兼容 5.1 与 7.x；本轮不要求特定版本。

### 3.4 进入工程目录

```powershell
cd <仓库路径>\_tmp-ncm2-stage2d\ncm2
```

- 把 `<仓库路径>` 替换为你本机实际存放仓库的位置；执行 `dir` 应能看到 `scripts`、`tests`、`src`、`requirements.txt`。

### 3.5 运行前检查（脚本自动完成）

脚本启动后会自动采集环境信息并检查 Git、Python 是否可用；缺少必需工具会直接退出（退出码 2），不执行测试。你也可以先按第 1.3 节手动确认。

### 3.6 启动隔离验证

最简运行（全部参数取默认值）。在已 `cd` 到工程目录的 PowerShell 窗口执行：

```powershell
# Windows PowerShell 5.1 会话：
powershell -ExecutionPolicy Bypass -File .\scripts\Run-WindowsVerify.ps1
# 若你用的是 PowerShell 7.x 会话，把上面的 powershell 换成 pwsh：
# pwsh -ExecutionPolicy Bypass -File .\scripts\Run-WindowsVerify.ps1
```

常用可选参数（均有默认值，可不加）：

| 参数 | 默认 | 作用 |
|---|---|---|
| `-BaselineSha` | `1be266b65994f04c499dcf83f216d40d58144ac5` | 强制校验的基线 SHA，不一致即退出 |
| `-WorkRoot` | `%TEMP%\ncm2-win-verify-<RunId>` | 隔离临时根目录；自定义路径须通过安全校验 |
| `-ReuseRepo` | 关 | 复用同一隔离根内的仓库（仍会 fetch、checkout 基线并做完整性校验）；每轮 logs/results 仍独立 |
| `-KeepOnFailure` | 关 | 失败时显式保留现场（失败默认也保留） |
| `-StopOnFirstFailure` | 关 | 首个失败组后停止；默认跑完剩余组以便一次收集全部失败 |
| `-CleanupOnSuccess` | 关 | 成功后仅做安全校验与结构化记录，**不触发自动递归删除** |
| `-PytestVersion` | 空 | 固定 pytest 版本；留空不锁版本（业务依赖仍取自 requirements.txt） |

示例（失败保留现场、首个失败即停）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-WindowsVerify.ps1 -StopOnFirstFailure -KeepOnFailure
```

### 3.7 等待测试完成

- 脚本依次执行定向分组（G0、G1、G2、G3、G4），最后执行全量（G5）；中途不要关闭窗口、不要手动删除隔离目录。
- 分组名称、pytest 命令、开始/结束时间和退出码都会写入本轮专属日志。

### 3.8 检查最终结果

- 结束后查看汇总输出；结果文件在本轮 `results\<RunId>\` 下：`summary.json`、`summary.txt`，以及各分组 `.json`、`cleanup.json`。
- `summary.txt` 会列出每组 `status / exit / passed / failed / skipped / errors`、未执行分组、结果完整性错误和处置状态。
- 整体是否通过看 `summary.json` 的 `overall_passed` 字段；**存在任一 failed/blocked 或结果完整性异常，整体都不会通过**。

### 3.9 保存日志和报告

- 完整日志在本轮 `logs\<RunId>\`，结果在 `results\<RunId>\`。
- 提交复核前，把本轮日志与结果整体保留（详见《Windows 实测结果回传说明.md》）。

### 3.10 把结果交给 ChatGPT 复核

- 按《Windows 实测结果回传说明.md》打包本轮 `logs`、`results` 和汇总，连同环境信息一起回传；不要只贴截图。

---

## 4. 退出码速查

| 退出码 | 含义 | 下一步 |
|---|---|---|
| 0 | 全部通过 | 仍需独立复核，不代表生产启用 |
| 1 | 存在失败分组、阻断或结果完整性异常 | 保留现场，按异常说明排查并回传日志 |
| 2 | 环境阻断：缺 Git / Python 等必需工具 | 安装对应依赖后重试 |
| 3 | 克隆 / checkout / 基线 SHA 校验失败 | 检查网络与基线，不使用旧副本 |
| 4 | venv / 业务依赖 / pytest 安装失败 | 检查网络与磁盘空间，保留 venv 日志 |
| 5 | 工作区完整性阻断：tracked 或 untracked 非空 | 在隔离根内排查，不 reset/clean/覆盖 |
| 6 | 隔离根配置阻断：路径不合法、祖先链访问被拒绝/不可读/身份不确定、发现链接重解析点、标记缺失或身份不一致 | 另选专用隔离目录，不删除/覆盖既有目录 |

各异常的详细处理与需保留的日志，见《Windows 异常停止与现场保留说明.md》。

---

## 5. 清理与恢复（务必先读）

- 默认**保留**隔离目录和全部测试结果，脚本**不做自动递归删除**。
- 即使加了 `-CleanupOnSuccess`，脚本也只做安全校验和结构化记录，**不会删除任何目录或文件**。
- 不要为了清理方便而绕过链接（Junction/SymbolicLink/重解析点）检查。
- 不要手动删除不确定的目录；是否清理、如何清理，先由独立复核根据实际目录和检查结果给出安全建议。

详见《Windows 隔离验证安全边界.md》与《Windows 异常停止与现场保留说明.md》。
