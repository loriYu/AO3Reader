# Windows 隔离验证 · 运行前检查清单

> 运行脚本前逐项打勾。任一"否"项未解决，不要启动隔离验证。本清单只覆盖运行前准备；测试中的异常处理见《Windows 异常停止与现场保留说明.md》。

## A. 系统与权限

- [ ] 操作系统为 Windows 10 / Windows 11（`winver` 查看，NT 10.0+）。
- [ ] 以普通用户身份运行，**未使用**管理员账户（脚本不需要管理员权限）。
- [ ] 本机磁盘（`%TEMP%` 所在盘）可用空间 ≥ 2 GB。

## B. 工具链

| 检查项 | 命令 | 预期 | 结果 |
|---|---|---|---|
| PowerShell 版本 | `$PSVersionTable.PSVersion.ToString()` | `5.1.xxxx` 或 `7.x.x` | ☐ |
| Git 已安装 | `git --version` | `git version 2.xx...` | ☐ |
| Python 已安装 | `python --version` | `Python 3.x.x` | ☐ |

- [ ] Git、Python 命令在当前 PowerShell 窗口可直接调用（未报"未找到命令/无法识别"）。
- [ ] 未在系统层面永久修改执行策略；如受限，仅用本次进程 `-ExecutionPolicy Bypass`。

## C. 网络与代码获取

- [ ] 可访问 GitHub：`git ls-remote https://github.com/loriYu/AO3Reader.git HEAD` 能返回一行 SHA，无超时/认证失败。
- [ ] 已从复核确认的固定版本获取脚本，未使用来源不明的副本。
- [ ] 确认固定代码基线：`1be266b65994f04c499dcf83f216d40d58144ac5`（脚本检出后会强制比对，不匹配即退出码 3）。

## D. 脚本文件完整性

- [ ] 工程目录 `scripts\` 下四个文件齐全：
  - [ ] `Run-WindowsVerify.ps1`
  - [ ] `verify_common.ps1`
  - [ ] `test_windows_verify_isolation.ps1`
  - [ ] `check_windows_script_static.py`
- [ ] 文件 SHA-256 与《Windows 验证工具文件清单.txt》一致；不一致则停止并反馈复核。

## E. 正式数据与云盘（确认隔离前提）

- [ ] 本次运行**不需要**填写任何云盘地址、账号、Token、Secret、密码。
- [ ] 未在当前 PowerShell 会话预置小蓝/缤纷/OneDrive/WebDAV 等凭据环境变量（脚本启动时也会清除已知凭据变量）。
- [ ] 明确：脚本不读取、不修改 NCM 1.0 正式书库，不执行真实上传/下载/删除/覆盖/迁移。

## F. 预期行为确认（避免误解）

- [ ] 知晓这是**隔离测试**，不会升级、启用或切换到 NCM 2.0。
- [ ] 知晓脚本默认**保留**隔离目录与全部日志/结果，不会自动递归删除。
- [ ] 知晓本轮材料**尚未在 Windows 本机实测**；即便脚本运行通过，也仍需独立复核，不等于 G0 通过、不等于可正式使用。
- [ ] 知晓测试中途若失败/中断，优先保留现场，不手动删除不确定目录、不跳过检查继续。

## G. 不允许的事项（运行前确认）

- [ ] 不连接真实云盘、不使用真实凭据。
- [ ] 不触碰正式书库与正式数据库。
- [ ] 不修改 NCM 业务源码；不解除任何 fail-closed 阻断。
- [ ] 不为了跑通而跳过基线校验、工作区完整性校验或链接检查。
