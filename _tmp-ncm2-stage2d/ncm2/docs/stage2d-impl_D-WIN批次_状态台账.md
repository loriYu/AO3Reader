# NCM2.0 D-WIN 批次 · 状态台账

> 本台账登记 D-WIN（Windows 实机加固）各批次的关闭状态、提交链与未验证项。
> 口径：只登记已落地并经独立复核的结论；未实际执行的验证一律如实标记 BLOCKED / 未验证，不伪报通过。
> 源码基线：1C 功能提交 `b2f836bd3ce331981e3e4ff030d89de9679030d0`，Raw 留证提交 `ecf66224378470c9dd0d8b4efdf2f4aa742e02e3`（main，已 push）；本台账写入时 tracked 工作区干净，无未推送差异。

## 一、批次状态总表

| 批次 | 范围 | 状态 | 功能提交 | Raw 留证 | 独立复核 |
|---|---|---|---|---|---|
| 批次0 | 验收隔离：隔离子目录身份校验 fail-closed、重解析点防护（仅脚本/环境） | 已关闭 | `74023f7…` | `6ae260c…` | 已通过 |
| 批次1A | Windows 测试平台分支修正：symlink 能力探测 SKIP、NTFS POSIX 位分支、审计 fail-closed 降级断言、file URL 规范化比较 | 已关闭 | `7a5f872ade1c2606407cd825a412a440f7aacdff` | `ca73a04efcb6702761d09988d33c7c01d4ea2514` | 已通过 |
| 批次1B | FileFallbackSigningStore Windows NTFS ACL/DACL 独占保护（时序收口 + 创建句柄不共享） | **已关闭** | R4 `df2d581a47462d2335ba0a0b889fcbbe9059c3cf`；R5 `3a342b11792ad86434fd9a40ba0700649f0ab51b` | R4 `21f375de12fa9a63664e2e38706abd6c810d145d`；R5 `db62863b43b6978bff0083e8e431ca7d10125bb1` | **PASS，正式关闭** |
| 批次1C | DPAPI 密封块 ACL、WindowsCredentialStoreAdapter 兜底接缝、装配层后端可信状态 fail-closed 门禁（口径 B） | **已复核通过 / CLOSED** | `b2f836bd3ce331981e3e4ff030d89de9679030d0` | `ecf66224378470c9dd0d8b4efdf2f4aa742e02e3` | **已通过**（随 1C-R1 一并复核关闭） |
| 批次1C-R1 | 装配门禁先判后端状态后持久化（未验收首选被拒前不 load、零持久化副作用）、Linux Secret Service 兜底一致性（只读探测 / 损坏 fail-closed / 来源不混淆） | **已复核通过 / CLOSED** | `66d4b39245d3e555da91ff700dbd05dc2a6f518e`；三轮补证 `52df6a9`、`3e4fdac`、`7c1f93c` | `b67fecb4497bc96d96828343fbf0fa0eea2bc340`；留证 `9864723`、`53a408a`、`2f0e98b` | **已通过**（三轮 Windows 实机取证：实机定向验收、DPAPI 篡改 fail-closed + 桌面 DACL、默认路径 + ACL 访问位分支） |

## 二、批次1B 关闭依据（ChatGPT 独立复核结论：PASS）

关闭范围仅限 FileFallbackSigningStore 的 Windows NTFS 独占保护；不重开 R1–R5，不做顺手重构。

1. **R4 · 秘密写入前 ACL 收紧与复核时序**
   - 创建句柄在存活期内先完成 ACL 收紧（verify/restrict）与二次复核，复核通过后才写入秘密信封内容；收紧或复核失败立即 fail-closed，不写入秘密。
   - ACL 操作基于同一创建句柄，消除 close 后按路径重开的 TOCTOU 窗口。
   - POSIX 0o600 / 0o077 原有路径与判定保持不变。

2. **R5 · 创建句柄不共享**
   - `open_exclusive_secret_file()` 的 `CreateFileW` 共享模式由 `FILE_SHARE_RWX` 改为 `FILE_SHARE_NONE = 0x00000000`。
   - 在创建时受控 DACL 可能回退为父目录继承 ACL 的环境中，ACL 收紧与复核完成前，其他进程无法打开、修改或删除该空文件。
   - CREATE_NEW、句柄上 ACL 收紧与二次复核、ACL 通过后才写秘密的现有时序保持不变。

3. **独立复核确认**：R4/R5 固定提交源码修改范围准确；新增 share mode 测试符合目标；未发现安全门禁被攻破。

### 2.1 1B 测试留档（交付时记录，非本轮独立复测）

- Windows 定向（`test_windows_file_acl.py` 7 例 + `test_windows_write_order.py` 6 例）：**13 passed in 4.66s，退出码 0**。
- Windows 回归（`test_uv7b_signing.py` + `test_context.py` + `test_d4_grant_entry.py`）：**73 passed / 3 skipped / 5 failed**；5 个 FAILED 为 1C 既定 UNVERIFIED 装配门禁归因用例（DID NOT RAISE），不经 FileFallback ACL 复核，非 1B 回归。
- Linux 回归：**79 passed / 8 skipped，退出码 0**（新增 share 用例在 Linux skip）。

### 2.2 1B 仍 BLOCKED / 未验证项（保留历史现场，不覆盖不删除）

- 标准干净普通用户桌面下，创建时受控 DACL 直接落地复测：**未验证**。
- 另一普通 Windows 账户实际 open 读 / 改 / 替换 / 删除秘密文件实测：**BLOCKED**（本机仅 lori 启用，Guest 为内置来宾 S-1-5-32-546 拒绝本地登录）。
- 口径：不要求第二普通账户实测，不扩展企业级 / 多用户安全模型；ACL 无法收紧时必须 fail-closed，不得伪装成通过。

## 三、批次1C 交付范围与测试留档（已复核通过关闭）

归属：D-WIN 批次1C，独立施工 / 独立测试 / 独立交付；不改动已通过的 1B FileFallback 时序 / 共享代码。

### 3.1 交付内容

1. **装配层状态门禁（口径 B）**：`context.attach_production_signing_store` 对 `NOT_IMPLEMENTED` / `LIVE_UNVERIFIED` / 未识别状态一律 fail-closed 拒绝挂载为可信生产凭据，仅 `LIVE_VERIFIED` 放行；门禁只读后端类上的 `IMPLEMENTATION_STATUS`，不采信实例覆写伪装；退化到兜底时按生效后端状态判定并标记类型，不把兜底材料伪标为 DPAPI / Secret Service 已验收。
2. **signing 状态模型**：三态常量与 `STATUS_LIVE_VERIFIED` 前移；FileFallback 标 `LIVE_VERIFIED`；Windows / Linux 适配器加 `_effective_store` 生效后端接缝；DPAPI 不可用且显式启用兜底时退化 FileFallback，既有密封块解封失败 / 损坏不退化。
3. **DPAPI 密封块 ACL**：密封块落地复用 1B 句柄时序（独占句柄 → ACL 复核 / 收紧 → 通过后写密封记录 → 关闭；任一环节失败关闭句柄、清半成品并 fail-closed）。
4. **测试分类修正**：#29 限 Linux；#30 拆分 Keychain 恒 fail-closed 与 Windows 平台分支；新增 5 例门禁专项假后端与用例（拒 UNVERIFIED / 拒 NOT_IMPL / 拒未识别 / 放行 VERIFIED / 实例覆写不采信）；兜底放行例补 FileFallback 类型断言。

### 3.2 测试结果

- **Linux**（Python 3.12 / pytest 9.2.0 / offscreen）：signing+context **60 passed / 2 skipped**；邻近 D 链 **187 passed**；app 集成 **16 passed**；全量 **2405 passed / 17 skipped / 0 failed（504.92s）**。
- **Windows**（win32，Python 3.13.16 / pytest 9.2.0；`kefira` 普通 Medium 非管理员，Win11 10.0.22000；TEMP 新隔离目录）：signing 套件 **50 passed / 4 skipped / 0 failed（7.93s）**；context + 1B 专项 **21 passed（2.54s）**；app boot 邻近 **22 passed（38.40s）**。1B 基线 5 例 DID NOT RAISE 归因用例在门禁落地后转为 fail-closed 通过。

### 3.3 1C 仍 BLOCKED / 未验证项（不伪报通过）

- Windows DPAPI 真实生产 happy path 真机验收：**未验证**；`WindowsCredentialStoreAdapter` / `LinuxSecretServiceStore` 状态仍标 `LIVE_UNVERIFIED`，不构成放行依据。沙箱隔离 TEMP 下两例 Windows 适配器跨重启 / 跨进程用例通过，不等同真机 DPAPI 验收。
- 标准干净普通用户桌面创建时受控 DACL 直接落地复测：**未验证**（沿用 1B 口径）。
- 第二普通账户实际读 / 改 / 替换 / 删除实测：**不要求**，不扩展多用户 / 企业级安全模型。
- 门禁为临时验收要求，非永久禁止 Win/Linux 生产运行；Win/Linux 分别验收，不互相代替；不得用 mock / 环境变量 / 改状态伪造 `LIVE_VERIFIED`。

### 3.4 范围边界

- 未改 DPAPI 之外适配器、既有 D4-D7 授权 / 审计 / 执行前复核门禁、`app.py` 源码；未增加第二用户测试或企业级安全模型。
- 未触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库、真实云端；未运行完整 G0-G5。

### 3.5 批次1C-R1 复核修复（门禁时序 + Linux SS 兜底一致性）

- **问题一 · 装配门禁顺序**：原 `attach_production_signing_store` 先 `store.load()` 后判后端状态，`LIVE_UNVERIFIED` 后端在被拒前可能已自建 / 写入持久凭据。R1 改为先确定本次实际采用后端及其可信状态，再执行持久化装配；未验收首选被拒前不调 `load()`（零持久化读取 / 写入）。
- **问题二 · Linux SS 兜底一致性**：`LinuxSecretServiceStore.load()` 在 SS 返回材料时直接返回，显式兜底也可能不进兜底。R1 拆出只读 `read_existing()`（不 `create_item`）；既有材料损坏 / 身份校验失败 fail-closed，不静默兜底掩盖；未兜底首次落库拆入 `_provision_first_time()`；生效来源按实际后端标记，SS 与 FileFallback 不混淆。
- **测试结果**：Linux signing+context **64 passed / 2 skipped**；D4-D7 邻近 **665 passed / 2 skipped**；app 集成 + context + 隔离 **69 passed**；全量 **2409 passed / 17 skipped / 0 failed（494.50s）**。Windows 定向回归**待补跑**（施工窗口设备离线），未伪报通过。
- **提交链**：功能 `66d4b39245d3e555da91ff700dbd05dc2a6f518e`；Raw 留证 `b67fecb4497bc96d96828343fbf0fa0eea2bc340`（3 文件 BAD 0）。

## 四、边界与红线（1B / 1C 继续生效）

- 不连接 / 不触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库、真实云端。
- 不执行真实上传、下载、删除、覆盖、迁移、对账、清理；缤纷 S3 暂停，既有对象原样保留。
- 不降低 D 链安全要求；不绕过授权、审计、锁定、PathGuard 与 fail-closed。
- 1C 不顺手重构 1B；不扩大到第二用户或企业级安全模型。1C / 1C-R1 已由 ChatGPT 独立复核通过并关闭，不重开；上述边界对后续 D-WIN 项继续生效。
