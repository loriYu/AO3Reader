# G0 Windows 隔离验证脚本 · 使用说明

> 本轮交付只代表 **Windows 验证工具准备完成**，不代表 Windows 测试通过，不代表 G0 通过。
> 等用户在 Windows 本机实际运行并回传日志后，再由 ChatGPT 按固定 SHA 的 GitHub Raw 独立复核测试结果。
> UV-10、D5-2、UV-7、C1–C4 等既有挂账全部保留；本轮不进入 G1/G2/G3，不部署，不开放生产写路径。

## 1. 交付物

| 文件 | 说明 |
|---|---|
| `scripts/Run-WindowsVerify.ps1` | Windows 本机隔离验证启动脚本（PowerShell，兼容 5.1 / 7.x） |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 本说明 |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | Linux 侧静态结构/清单/路径检查记录（非 Windows 实测） |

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
| `-WorkRoot` | `%TEMP%\ncm2-win-verify-<时间戳>` | 隔离临时根目录 |
| `-ReuseRepo` | 关 | 复用上一临时目录的仓库（仍 fetch 并强制 checkout 基线校验） |
| `-KeepOnFailure` | 关 | 失败时保留现场（失败默认也保留，此参数显式声明） |
| `-StopOnFirstFailure` | 关 | 首个失败组后停止；默认跑完剩余组以便一次收集全部失败 |
| `-CleanupOnSuccess` | 关 | 成功后自动清理临时目录；默认成功也保留供复核 |
| `-PytestVersion` | 空 | 固定 pytest 版本；留空不锁版本（业务依赖仍严格取自 requirements.txt） |

示例（失败保留现场、首个失败即停）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-WindowsVerify.ps1 -StopOnFirstFailure -KeepOnFailure
```

## 4. 是否需要管理员权限

**不需要。** 脚本只在用户 `%TEMP%` 下建目录、建 venv、跑测试；不写 `Program Files`、不改注册表自启、不安装系统服务、不请求提权。

## 5. 脚本创建与删除的临时目录

默认在 `%TEMP%` 下新建独立目录（不复用历史 `ncm2-win-check` 旧副本）：

```
%TEMP%\ncm2-win-verify-<时间戳>\
├── repo\            # 克隆的仓库，检出到基线 SHA
├── .venv\           # 独立虚拟环境（与用户现有 Python 环境隔离）
├── data\            # 隔离临时 SQLite 数据根（环境变量 NCM2_DATA_DIR 指向此处）
├── logs\            # 环境信息、依赖清单、各组 pytest 原始日志
└── results\         # 各组结果 JSON 与汇总 summary.json / summary.txt
```

- **删除时机**：仅当全部通过且显式加 `-CleanupOnSuccess` 时才清理整个临时目录。
- **保留时机**：任一失败、环境阻断、中断退出，临时目录整体保留，便于复核现场。
- 测试夹具自身使用 pytest `tmp_path`/临时数据库，不读写 NCM 1.0 正式书库与正式资料。

## 6. 如何中断

- 控制台按 `Ctrl+C` 中断当前 pytest 进程。
- 中断后临时目录**不会**被自动删除；脚本未注册开机/退出自动清理钩子。
- 重新运行会新建带时间戳的独立目录；如需复用旧目录，加 `-ReuseRepo`。

## 7. 日志保存在哪里

均在 `<WorkRoot>\logs\` 与 `<WorkRoot>\results\`：

| 文件 | 内容 |
|---|---|
| `logs\environment.txt` | OS 版本/平台/架构、PowerShell 版本、git/python 版本、检出 HEAD、WorkRoot |
| `logs\venv-packages.txt` | venv 内冻结的包清单（含 SQLAlchemy / PySide6 / cryptography / pytest 实际版本） |
| `logs\<分组>.log` | 每组 pytest 原始完整输出（`--tb=long` 保留失败堆栈）、命令、开始时间、退出码 |
| `results\<分组>.json` | 每组退出码、passed/failed/skipped/errors、命令、日志路径 |
| `results\summary.json` / `summary.txt` | 基线 SHA、HEAD、整体通过标志、各组计数汇总 |

## 8. 如何确认测试基线 SHA

1. 脚本克隆后执行 `git checkout <BaselineSha>`；
2. 读取 `git rev-parse HEAD` 并与 `-BaselineSha` 逐字符比对；
3. 相等才继续装依赖、跑测试；不等直接退出（退出码 3），不产出测试结论；
4. 检出 HEAD 同时写入 `logs\environment.txt` 与 `results\summary.json`。

回传结果时请一并附上 `environment.txt` 与 `summary.json`，供复核确认运行的就是基线 `1be266b`。

## 9. 失败时如何保留现场

- 失败默认不清理 `<WorkRoot>`；`logs\<分组>.log` 含完整堆栈与环境信息，`results\<分组>.json` 记录退出码与计数。
- 请勿在失败后手动修改临时副本源码或放宽测试再跑；如发现缺陷，先回传失败用例、日志与现场路径，按门禁流程处理。
- 脚本不因 Windows 环境缺组件而跳过依赖假报通过：缺 git/python、venv/依赖/pytest 安装失败均中止并返回非零退出码。

## 10. 测试分组

| 分组 | 覆盖范围 |
|---|---|
| `G0_d5_d6_security` | D5/D6 授权链、入口契约、路径/哈希/许可/闸门/上下文/启动韧性 |
| `G1_d7_a_to_f` | D7 A–F：导入、归档、云端隔离、Vault、删除、备份恢复、任务/库/读端 |
| `G2_production_gate` | 生产闸门 / fail-closed / 装配引导与可信模式 |
| `G3_g0_new` | G0 新增四笔测试（D5-6 / D5-9 / D5-10） |
| `G4_qt_ui` | Qt/PySide6 UI 与隐私展示链路（offscreen 离屏运行） |
| `G5_full_suite` | 全量 `tests/`（最后执行） |

分组间允许少量文件重叠；全量组最后单独执行。分组清单已在 Linux 侧与 `tests/` 实际文件逐一比对，87 个测试文件全部归入分组，无遗漏。

## 11. 禁止边界（脚本与运行口径）

- 不连接小蓝云盘、缤纷云、小蓝 S4；不使用真实云端凭据。
- 不接触 NCM 1.0 正式书库与正式资料；不执行真实上传/下载/删除/覆盖/迁移。
- 不解除任何生产 fail-closed；不修改已验收 D5/D6 安全规则；不放宽测试断言。
- 不把 Linux 测试结果记作 Windows 结果；Linux 侧仅做静态结构检查，不冒充 Windows 实测。

## 12. 本轮静态检查口径

Linux 隔离环境未安装 PowerShell 解析器，本轮静态检查仅覆盖：参数/路径结构、分组清单与实际测试文件一致性、基线校验逻辑、临时目录与隔离变量设置、危险操作（云端凭据/正式库/生产写路径）扫描。检查原始记录见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。脚本能否在 Windows 正确解析与运行，需以本机实跑结果为准。
