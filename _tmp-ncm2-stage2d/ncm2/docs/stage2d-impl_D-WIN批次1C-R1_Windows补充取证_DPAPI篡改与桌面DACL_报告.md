# NCM2.0 D-WIN 批次1C-R1 · Windows 补充取证报告（DPAPI 篡改 fail-closed + 桌面受控 DACL）

> 本轮为 D-WIN 1C 定向验收的**缺口补充取证**，不修改生产源码、不修改测试、不新增功能、不启动新开发批次。结论为隔离自测口径，不等同 ChatGPT 独立复核通过，也不等同生产可用；不自行宣布 D-WIN 1C 关闭。

## 1. 背景与本轮定位

承接上一轮《D-WIN 批次1C-R1 · Windows 实机定向验收报告》（功能提交 `52df6a9`，留证提交 `9864723`）。ChatGPT 独立复核确认 97 passed / 4 skipped / 0 failed，Windows 隔离回归通过，但 D-WIN 1C 尚不能关闭，残留两个验收缺口：

1. **DPAPI 真实生产持久化路径未验收**：上一轮仅 TEMP 密封块 happy path，缺人工篡改密封块后真实 `CryptUnprotectData` 失败的实锤用例。
2. **标准干净普通用户桌面下创建时 DACL 生效未验收**：上一轮仅在 TEMP 路径验证。

本轮只针对这两个缺口在 Windows 实机补取证；基线代码仍为 `66d4b39245d3e555da91ff700dbd05dc2a6f518e`，未改 `src/`、`tests/`、配置。

## 2. 基线与实机环境

| 项 | 值 |
|---|---|
| 被验代码基线 | `66d4b39245d3e555da91ff700dbd05dc2a6f518e` |
| 开工 VM HEAD / origin/main | `986472353d0cb952287c9f2c574b156a8fd375b4`（平齐） |
| 操作系统 | Windows 11 专业版 10.0.22000（`win32`） |
| 运行用户 | `KEFIRA\Lori`，非管理员 |
| Python | 3.13.16（sandbox_runtime `bases/443d029c…/python.exe`） |
| 本轮是否跑 pytest | 否；经两个临时取证脚本直调被测后端 / ACL API，`PYTHONPATH` 指向隔离副本 `src/` |
| 界面 | 本轮不启动 GUI；`QT_QPA_PLATFORM=offscreen` |
| 桌面路径（系统重定向） | `D:\Desktop`（非 `%USERPROFILE%\Desktop`） |
| 应用默认生产存储路径 | `%LOCALAPPDATA%\NCM2`（`C:\Users\123\AppData\Local\NCM2`），本轮不得写入 |

## 3. 隔离路径可行性只读核查（任务一）

开工前只读核对 `signing.py` / `win_acl.py` 现有接缝，确认可在不触碰生产资料的前提下隔离取证：

- **DPAPI 路径重定向**：`WindowsCredentialStoreAdapter(fallback_dir=<独立临时目录>)` 在 `_state_dir()` 中优先采用 `fallback_dir`，密封块落 `<fallback_dir>/ncm2_signing.bin`；`fallback_enabled` 默认 `False`，不启用文件兜底。默认生产路径 `%LOCALAPPDATA%\NCM2` 仅在 `fallback_dir is None` 时使用。
- **DACL 路径无关**：`open_exclusive_secret_file` / `verify_or_restrict_exclusive_acl_handle` / `assert_windows_owner_exclusive_acl` 接受任意路径，可作用于桌面专用随机目录；不要求固定在 TEMP。
- 结论：两个缺口均可安全隔离到独立临时路径取证；**未发现必须触碰生产 signing.bin 或真实用户资料才能验证的环节**。

## 4. 缺口一：DPAPI 篡改密封块真实解封 fail-closed

### 4.1 执行条件

- 独立临时密封块目录：`C:\Users\123\AppData\Local\Temp\dwin1c-dpapi-ef23bdaf`（与生产路径 `%LOCALAPPDATA%\NCM2` 不同，已断言）。
- 材料由适配器首装生成，未注入既有秘密；适配器 `fallback_enabled=False`。

### 4.2 实测步骤与结果

| 步骤 | 行为 | 实测结果 |
|---|---|---|
| 首次生成 + 密封 | `WindowsCredentialStoreAdapter(fallback_dir=dir).load()` 经真实 `CryptProtectData` 密封落盘 | 通过；`issuer=2a4ad5e9`、`key=742a3418`、`secret12=7dd77e2f8fec` |
| 新实例重读往返 | 第二个新实例 `load()` 解封同一密封块 | 材料 `(secret, issuer_ref, key_id, format_version)` 与首次生成一致（真实 `CryptUnprotectData` 往返） |
| 篡改密封块复制品 | 备份 `.bak`；解码 `sealed_b64`，首字节 XOR `0xFF` 后重新编码写回临时密封块 | 篡改完成，仅限临时目录副本 |
| 篡改后只读探测 | 新实例 `read_existing()` | 抛 `SigningStoreUnavailableError: DPAPI CryptUnprotectData 失败：密封块不可解封 / 用户上下文或身份不一致`（fail-closed） |
| 篡改后装载 | 新实例 `load()` | 同样抛 `SigningStoreUnavailableError`（fail-closed，未放行） |
| 失败后副作用核查 | 列目录 / 查兜底材料 / 查生效后端 | 目录仅 `ncm2_signing.bin` + `.bak`；**未生成** `signing_material.json`（无文件兜底材料）；`_effective_store is self`（**未退化**为其他后端） |
| 恢复原始备份 | 用 `.bak` 覆盖回密封块，新实例重读 | 材料与首装一致（原始测试材料未被失败流程覆盖，可恢复） |

### 4.3 失败结果定性

- 解封失败由真实 DPAPI `CryptUnprotectData` 拒绝（密文字节被翻转，DPAPI 完整性校验不通过），非 mock、非接缝伪造。
- 失败路径**未自动生成替代密钥**、**未覆盖原始测试材料**、**未退化为文件兜底或其他后端**。
- 临时密封块与生产密封块路径严格区分：取证目录在 TEMP；生产 `%LOCALAPPDATA%\NCM2\ncm2_signing.bin` 本轮前后未变（见 §7）。

## 5. 缺口二：标准干净普通用户桌面下创建时受控 DACL 生效

### 5.1 执行条件

- 桌面专用随机目录：`D:\Desktop\dwin1c-acl-41c96ab0`（另快照目录 `dwin1c-acl-snap-5542c5a8`）；不触碰桌面任何既有条目。
- 当前普通用户 `KEFIRA\Lori`，非管理员；未改动桌面父目录或任何既有文件的 ACL。

### 5.2 实测步骤与结果

| 步骤 | 行为 | 实测结果 |
|---|---|---|
| 创建受控秘密文件 | `open_exclusive_secret_file`（`CREATE_NEW`、`FILE_SHARE_NONE=0`）独占创建 → 写测试字节 → `verify_or_restrict_exclusive_acl_handle` 句柄存活期复核 + 收紧兜底 + 二次复核 | 通过 |
| 按路径复查 | `assert_windows_owner_exclusive_acl` 按路径重开复查 | 通过（owner=当前用户；DACL 受保护、隔离继承；无非允许主体访问 ACE） |
| 桌面文件 ACL 文本快照 | `icacls` 读取受控文件 | `KEFIRA\Lori:(R,W)`、`BUILTIN\Administrators:(R,W)`；无 Everyone / Users / Authenticated Users 显式 ACE |
| 反例 Everyone 读 | 追加 Everyone 允许读 ACE 后复查 | 抛 `WindowsAclError`（fail-closed，拒绝） |
| 反例 Users 写 | 追加内置 Users 允许写 ACE 后复查 | 抛 `WindowsAclError`（fail-closed，拒绝） |

### 5.3 反例拒绝的归类说明（诚实标注）

- 两条反例均被独占边界校验拒绝（`WindowsAclError`），原始消息为“允许主体持有删除 / 改权限 / 改所有权位；fail-closed”。
- 本轮反例文件未先走过句柄收紧兜底，断言在高危位（DELETE / WRITE_DAC / WRITE_OWNER）检查环节即拒绝；“非允许主体访问位”分支未与该分支单独拆开标注。反例被拒这一结论成立，具体 ACE 分支归类以源码判定为准，本轮不做超出观测的推断。

### 5.4 父目录与清理

- 桌面父目录 `D:\Desktop` ACL 取证前后一致，仍全部为继承(I)，未新增/移除显式 ACE。
- 取证前后桌面条目数均为 55，清单 diff 0 行；无 `dwin1c*` 残留。
- 专用目录已删除：受控 ACE 不含 DELETE 位，脚本初轮 `shutil.rmtree` 遇 `PermissionError WinError 5`；随后以文件属主身份 `icacls /grant 当前用户:F` 后删除文件与目录，复核专用目录不存在。
- DPAPI 临时目录在取证后同样授权清除，TEMP 下无 `dwin1c-dpapi-*` / `dwin1c-acl-*` 残留。

## 6. 真机实测与隔离模拟分层

| 层次 | 本轮覆盖情况 |
|---|---|
| 源码 / 服务层实现 | 沿用基线 `66d4b39`；本轮未改代码 |
| 隔离测试（Windows 实机跑隔离用例） | 上一轮 97 passed / 4 skipped / 0 failed（见上一轮报告） |
| **本轮补充：真实 DPAPI 往返 + 篡改解封失败** | **Windows 真机实测**：`crypt32` 真实 `CryptProtectData` / `CryptUnprotectData`；密封块在独立 TEMP 目录 |
| **本轮补充：桌面受控 DACL 创建落地 + 反例拒绝** | **Windows 真机实测**：`advapi32` 真实 ACL 读取/复核；文件位于真实桌面 `D:\Desktop` 专用目录 |
| 实际打包验证 | **未覆盖**：未出真实安装包、未做安装/卸载/升级 |
| 用户试用验收 | **未覆盖**：未做真实打包版本的 TXT/ZIP 导入与主要 UI 功能试用 |

> 单用户机器无法切换到第二主体身份 `open` 文件；“不可信主体无法读取/修改”的证据来自 DACL 枚举（除所有者 + Administrators 外无持访问权的允许 ACE），不是第二账户实测。

## 7. 污染核查

| 核查对象 | 结果 |
|---|---|
| 生产 `%LOCALAPPDATA%\NCM2\ncm2_signing.bin` | 603B，2026/12/30 11:09:34，本轮前后未变 |
| `data_ncm2_trial`、`F:\NCM\data_ncm2`、`F:\NCM\data`、`F:\NCM\books`、`F:\NCM\app` | 今日零改动 |
| 隔离副本 `src/`、`tests/` | 相对基线 `66d4b39` 规范化 diff 退出码 0（零改动） |
| 真实 DB / 云端 / 正式库 / 用户资料 | 未连接、未读写 |
| TEMP 专用取证目录 | 均已清除；仅保留取证脚本与日志副本 |

## 8. 诚实边界与残余未决

1. DPAPI 适配器状态仍为 `LIVE_UNVERIFIED`；本轮往返与篡改失败均发生在**独立 TEMP 目录、当前用户上下文**下，不等同生产路径 `%LOCALAPPDATA%\NCM2` 落地验收，也不等同跨机器、跨账户验收。
2. 本轮未测：第二普通账户、企业级 / 多用户 / 跨机器场景；未对生产路径密封块做篡改（红线禁止触碰生产 signing.bin）。
3. 桌面 DACL 证据来自真实桌面专用目录的 ACL 枚举与复核；未做第二主体实际读取/修改实测；反例 ACE 分支归类未单独拆解（§5.3）。
4. 本轮未实现 UV-10 生产可信链，未接真实授权后端，未做程序打包/安装/回滚；未启动 F-4c，未进入 G。
5. 被验对象基线指纹（blob / 字节 / 行数 / SHA256）沿用基线 `66d4b39`，见上一轮验收报告 §7，本轮不重复列示。

## 9. 本轮状态

- 两个缺口的补充取证在 Windows 实机完成：DPAPI 篡改 fail-closed、桌面受控 DACL 落地与反例拒绝，均有日志与脚本附件留档。
- **隔离自测完成，等待 ChatGPT 独立复核**；D-WIN 1C 是否关闭、残余边界是否满足准入，以复核结论为准。
- 不重开已关闭批次；不自行进入 1C 后续专题、UV-10、部署专题、F-4c、G。
