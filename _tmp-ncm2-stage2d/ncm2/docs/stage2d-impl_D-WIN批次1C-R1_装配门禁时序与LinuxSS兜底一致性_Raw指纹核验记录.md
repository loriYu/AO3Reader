# NCM2.0 D-WIN 批次1C-R1 · 装配门禁先判后端状态后持久化 + Linux SS 兜底一致性 · Raw 指纹核验记录

- 开工基线：HEAD = origin/main = `c3f690dbe4aa0304ac2d446157efc8cb85ae54ec`（1C 台账回填后平齐）；开工时 R1 改动仅在本地工作区，未提交、未推送。
- 本批功能提交：`66d4b39245d3e555da91ff700dbd05dc2a6f518e`（main，已 push）；push 后 `origin/main` = `66d4b39…`（本地 HEAD 与远端平齐）。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件逐字节比对（字节数 / SHA256 前 12 位 / blob SHA / `cmp` IDENTICAL）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，`cmp` 逐字节 IDENTICAL，blob SHA 一致；`BAD 0`。

## 纳入核验文件（功能提交 `66d4b39`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 29414 | 29414 | `395f3fa97091` | `37b313bb166b328f0d30209e098ea37ddf74456b` | OK |
| `src/ncm2/security/signing.py` | 200 | 34839 | 34839 | `261436c81c9b` | `50785cbad1c83861c9778fcd51d8d9e3e1c6a593` | OK |
| `tests/test_uv7b_signing.py` | 200 | 45782 | 45782 | `497abe9dc460` | `96b4e4b11e9b670d727a6eabe8c124d5ed0af8d8` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 改动范围（相对 1C 本体）

- **门禁顺序修正（`context.attach_production_signing_store`）**：先确定本次实际采用后端及其可信状态，再执行持久化装配。`LIVE_UNVERIFIED` / `NOT_IMPLEMENTED` 首选后端在被拒绝前不调用 `load()`，不产生 DPAPI 自建密封块 / Secret Service 首次落库等持久化副作用；未识别状态保守 fail-closed。
- **只读探测接缝（基类 `read_existing()`）**：不新建、不落库、不产生持久化副作用；既有材料解封 / 身份校验通过返回材料；损坏 / 身份不符 / 读取异常 fail-closed 透传，不退化为兜底掩盖错误；遗留未验收材料存在也拒绝，不退化兜底。显式启用兜底时先构造 `FileFallbackSigningStore` 并校验 `LIVE_VERIFIED` 后才 `load()`。
- **Linux Secret Service 兜底一致性**：拆出 `read_existing()`（只读 `search_items`，不 `create_item`）；后端缺失 / DBus 不可达 / 钥匙环缺失或锁定返回 `None`；既有条目损坏 / 身份校验失败 fail-closed。未兜底首次落库拆入 `_provision_first_time()`，不可达由其捕获包装成 `UnavailableError`；生效来源按实际后端标记，不把 SS 材料标成 FileFallback（反之亦然）。
- **Windows DPAPI 适配器**：同步接入 `read_existing()` 只读探测，既有密封块损坏不兜底绕过。
- **测试**：新增 2 例（遗留材料存在拒绝、探测损坏透传）；既有拒用例补 `load_calls==0` 断言；兜底放行例补 `read_existing` 计数与 FileFallback 类型断言。

## 测试结果

- **Linux**（Python 3.12 / pytest 9.2.0 / offscreen）：
  - signing + context：**64 passed / 2 skipped**。
  - 邻近 D 链（D4 / D5 / D6 / D7 全量）：**665 passed / 2 skipped**。
  - app 集成 + context + trial 隔离 + 上下文事件：**69 passed**。
  - 全量：**2409 passed / 17 skipped / 0 failed（494.50s）**。
- **Windows**：**待补跑**。施工窗口内 Windows 设备离线，隔离副本未能同步本轮三文件并执行定向回归；此项未通过不代表通过，待设备恢复后按 1C 口径在 TEMP 隔离目录补跑 `test_uv7b_signing.py` / `test_context.py` / 1B ACL·时序·share mode 专项与 app boot 邻近用例。

## 隔离红线与未处理项

- 仅使用隔离临时目录与测试生成秘密文件；未触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库与真实云端。
- POSIX 0o600 / 0o077 路径不变；未改 DPAPI 之外适配器、既有 D4-D7 授权 / 审计 / 执行前复核门禁、`ui/app.py` 源码；未增加第二用户测试，未扩展企业级 / 多用户 / 跨机器安全模型。
- 仍 BLOCKED（未伪造通过）：Windows DPAPI 真实生产 happy path 真机验收；标准干净普通用户桌面创建时受控 DACL 直接落地复测。Windows adapter / Linux SS 状态仍标 `LIVE_UNVERIFIED`，须对应平台真机验收后才允许作为可信生产凭据装配。
- 未在本批处理：1B 已关闭项不重开；第二普通账户实测。
