# NCM2.0 D-WIN 批次1C-R1 · Windows 最后两项定向补证报告（默认路径分支 + ACL 非允许主体访问位分支）

> 本轮仅补 ChatGPT 复核指出的两个既有缺口，不修改生产源码、不修改测试、不新增功能、不启动新开发批次。结论为隔离自测口径，不等同 ChatGPT 独立复核通过，也不等同生产可用；不自行宣布 D-WIN 1C 关闭。

## 1. 背景与本轮定位

承接上一轮《Windows 补充取证报告》（功能提交 `3e4fdac`，留证提交 `53a408a`）。ChatGPT 复核后仍指出两个缺口：

1. **DPAPI 默认路径选择分支未验收**：此前取证均显式传入 `fallback_dir`，未验证"不传 `fallback_dir`、由 `LOCALAPPDATA` 环境变量定位默认目录"这一分支。
2. **ACL 拒绝分支归属未拆分**：此前反例被拒，但未证明拒绝来自"非允许主体访问位"检查，还是"DELETE / WRITE_DAC / WRITE_OWNER 高危位"检查。

被验代码基线仍为 `66d4b39245d3e555da91ff700dbd05dc2a6f518e`；本轮未改 `src/`、`tests/`、配置。

## 2. 基线与实机环境

| 项 | 值 |
|---|---|
| 被验代码基线 | `66d4b39245d3e555da91ff700dbd05dc2a6f518e` |
| 开工 VM HEAD / origin/main | `53a408ab400a7b2231dae869fcaacc53596b5721`（平齐） |
| 操作系统 | Windows 11 专业版 10.0.22000（`win32`） |
| 运行用户 | `kefira\lori`，非管理员 |
| Python | 3.13.16（sandbox_runtime `bases/443d029c…/python.exe`） |
| 本轮是否跑 pytest | 否；经临时取证脚本直调被测后端 / ACL API，`PYTHONPATH` 指向隔离副本 `src/` |
| 桌面路径（系统重定向） | `D:\Desktop` |
| 应用默认生产存储路径 | `%LOCALAPPDATA%\NCM2`（`C:\Users\123\AppData\Local\NCM2`），本轮不得写入 |

## 3. 缺口一：DPAPI 默认路径选择分支

### 3.1 取证编排

- 进程内把 `LOCALAPPDATA` 重定向到专用隔离目录 `dwin1c2-appdata-f3373006`；
- **不传** `fallback_dir`、**不传** `fallback_enabled`，直接实例化 `WindowsCredentialStoreAdapter()`；
- 模拟生产条件：隔离目录下先建 `NCM2` 子目录（真实环境 `%LOCALAPPDATA%\NCM2` 本已存在）；
- 其余往返、篡改 fail-closed、副作用核查、恢复流程与上一轮一致。

### 3.2 路径分支断言（源码 `signing.py` `_state_dir()`，569-577 行）

| 项 | 实测值 |
|---|---|
| 重定向后 `LOCALAPPDATA` | `C:\Users\123\AppData\Local\Temp\dwin1c2-appdata-f3373006` |
| `adapter._state_dir()` | `…\dwin1c2-appdata-f3373006\NCM2` |
| 期望（隔离目录 / NCM2） | `…\dwin1c2-appdata-f3373006\NCM2` |
| 真实生产 NCM2 目录（不得写入） | `C:\Users\123\AppData\Local\NCM2` |
| 断言结果 | `_state_dir()` 落在隔离目录/NCM2，**不等于**生产目录；路径分支 PASS |

### 3.3 真实往返与篡改 fail-closed

| 步骤 | 实测结果 |
|---|---|
| 首次生成 + DPAPI 密封 | 通过；`issuer=3053a01d`、`key=b90d4d02`、`secret12=3947e10d5fb6` |
| 新实例重读往返 | 材料 `(secret, issuer_ref, key_id, format_version)` 一致（真实 `CryptUnprotectData` 往返） |
| 篡改密封块首字节 XOR | 仅限隔离路径密封块；备份 `.bak` |
| 篡改后 `read_existing()` | 抛 `SigningStoreUnavailableError: DPAPI CryptUnprotectData 失败：密封块不可解封 / 用户上下文或身份不一致` |
| 篡改后 `load()` | 同样抛 `SigningStoreUnavailableError`，fail-closed |
| 兜底材料 | 目录仅 `ncm2_signing.bin` + `.bak`，**无** `signing_material.json` |
| 生效后端 | `_effective_store is self`，**未退化** FileFallback / 其他后端 |
| 恢复备份 | 材料可读回一致 |

### 3.4 生产密封块与环境恢复

- 生产 `%LOCALAPPDATA%\NCM2\ncm2_signing.bin` 前后 `(存在, 字节, 纳秒时间戳)` 一致：`(True, 603, 1798600174522311600)`，未被改动。
- `finally` 已把进程内 `LOCALAPPDATA` 恢复为 `C:\Users\123\AppData\Local`；隔离 appdata 目录已清除。

## 4. 缺口二：ACL 非允许主体访问位分支

### 4.1 判定分支（源码 `win_acl.py` `_assert_exclusive_on_handle`，547-557 行）

- **BRANCH-1 高危位（549-552）**：主体为当前用户 / Administrators 时，若 `mask & _FORBIDDEN_MASK`（DELETE `0x010000` / WRITE_DAC `0x040000` / WRITE_OWNER `0x080000`）非零，抛"允许主体持有删除 / 改权限 / 改所有权位；fail-closed"。
- **BRANCH-2 非允许主体访问位（554-556）**：其他主体（Users / Everyone / 其他），若 `mask & _ACCESS_MASK` 非零，抛"非允许主体持有访问权限（Users / Everyone / 其他）；fail-closed"。

本轮要求：两条反例的拒绝必须来自 BRANCH-2，不得命中 BRANCH-1。

### 4.2 反例与 ACE 枚举记录

受控基线文件先经句柄存活期复核 + 建后收紧兜底（`verify_or_restrict_exclusive_acl_handle`），与基线 `happy.bin` 编排一致；再注入反例 ACE。反例使用具体访问位（非 generic 高位）。

**反例一：Everyone 只读（SID `S-1-1-0`，mask `0x0001 FILE_READ_DATA`）**

| ACE 主体 | SID | 原始 Mask | 归属 | 复刻判定 |
|---|---|---|---|---|
| 当前用户 | `S-1-5-21-4101211280-799079411-562374847-1001` | `0x0012019F` | owner/admins | allowed-owner（未命中高危位） |
| Administrators | `S-1-5-32-544` | `0x0012019F` | owner/admins | allowed-owner（未命中高危位） |
| Everyone | `S-1-1-0` | `0x00000001` | non-allowed | **BRANCH-2 非允许主体访问位** |

断言异常：`WindowsAclError: 非允许主体持有访问权限（Users / Everyone / 其他）；fail-closed` → 命中 BRANCH-2，PASS。

**反例二：BUILTIN Users 只写（SID `S-1-5-32-545`，mask `0x0002 FILE_WRITE_DATA`）**

| ACE 主体 | SID | 原始 Mask | 归属 | 复刻判定 |
|---|---|---|---|---|
| 当前用户 | `S-1-5-21-4101211280-799079411-562374847-1001` | `0x0012019F` | owner/admins | allowed-owner（未命中高危位） |
| Administrators | `S-1-5-32-544` | `0x0012019F` | owner/admins | allowed-owner（未命中高危位） |
| Users | `S-1-5-32-545` | `0x00000002` | non-allowed | **BRANCH-2 非允许主体访问位** |

断言异常：`WindowsAclError: 非允许主体持有访问权限（Users / Everyone / 其他）；fail-closed` → 命中 BRANCH-2，PASS。

### 4.3 取证过程如实说明（未掩盖）

- 首轮编排反例文件未先走建后收紧兜底，DACL 沿用了桌面父目录继承 ACE（admins 全权限 `0x1F01FF` 等），导致首条 admins ACE 命中 BRANCH-1 高危位分支，脚本按指令 `BRANCH_STOP` 停止。
- 补齐与基线 `happy.bin` 一致的"句柄存活期复核 → 收紧兜底 → 二次复核"编排后，受控 DACL 正确落地（owner/admins 受控 mask `0x0012019F`，不含 DELETE/WRITE_DAC/WRITE_OWNER），再注入反例 ACE，复测确认两条反例均落在 BRANCH-2。
- 该步骤为既有 API 的正确编排，未修改源码、未新增测试项、未扩大测试范围。

## 5. 分层口径

| 层次 | 本轮覆盖情况 |
|---|---|
| 源码 / 服务层实现 | 沿用基线 `66d4b39`；本轮未改代码 |
| 隔离测试（Windows 实机跑隔离用例/脚本） | 上一轮 97 passed / 4 skipped / 0 failed；本轮两项分支补证 |
| **DPAPI 默认路径分支** | **Windows 真机实测**：环境变量重定向 + 不传 `fallback_dir`，真实 DPAPI 往返 + 篡改失败 |
| **ACL BRANCH-2 访问位分支** | **Windows 真机实测**：SID / ACE 类型 / 原始 Mask 逐条枚举，拒绝归属非允许主体访问位检查 |
| 实际打包验证 | **未覆盖**：未出真实安装包、未做安装/卸载/升级 |
| 用户试用验收 | **未覆盖**：未做真实打包版本的 TXT/ZIP 导入与主要 UI 功能试用 |

## 6. 污染核查

| 核查对象 | 结果 |
|---|---|
| TEMP `dwin1c2-appdata-*` / `dwin1c2-acl-*` | 均已清除；仅保留脚本与日志副本 |
| 桌面 `dwin1c2*` 残留 | 无；桌面条目数 55（取证前后一致） |
| 生产 `%LOCALAPPDATA%\NCM2\ncm2_signing.bin` | 603B，2026/12/30 11:09:34，本轮前后未变 |
| `F:\NCM\data_ncm2`、`data`、`books`、`app` | 今日零改动 |
| 隔离副本 `signing.py` / `win_acl.py` | 去 CR 规范化后 SHA256 与基线 `66d4b39` 一致；`src/`、`tests/` 零改动 |
| 真实 DB / 云端 / 正式库 / 用户资料 | 未连接、未读写 |

## 7. 诚实边界与遗留限制

1. 适配器状态仍 `LIVE_UNVERIFIED`；本轮 DPAPI 验证发生在隔离目录、当前用户上下文，未在真实生产路径落地，未测跨机器、第二普通账户、企业级 / 多用户场景。
2. 段二反例证据来自 DACL 枚举 + 复刻判定归属；单用户机未做第二主体实际读取 / 修改实测，越权结论以 ACE 枚举为准。
3. 受控 owner/admins mask `0x0012019F` 不含高危位；本轮未单独构造"owner/admins 持有高危位"的反例去正向验证 BRANCH-1 触发条件（指令仅要求拆分两条非允许主体反例）。
4. 未实现 UV-10 生产可信链，未接真实授权后端；未做程序打包 / 安装 / 回滚；未启动 F-4c，未进入 G。

## 8. 本轮状态

- 两个缺口的补充取证在 Windows 实机完成：默认路径分支定位正确、真实往返与篡改 fail-closed；两条非允许主体反例确认命中 BRANCH-2 访问位分支。
- **隔离自测完成，等待 ChatGPT 独立复核**；D-WIN 1C 是否关闭、残余边界是否满足准入，以复核结论为准。
- 不重开已关闭批次；不自行进入 1C 后续专题、UV-10、部署专题、F-4c、G。
