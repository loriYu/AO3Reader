# NCM2.0 D-WIN 批次1C-R1 · Windows 实机定向验收 · Raw 指纹核验记录

- 开工基线：HEAD = origin/main = `f4d0467e8919ba4cd7e2c2e830797c5d0c5db3fc`；开工时本轮四份交付文档尚未提交。
- 本批功能提交：`52df6a92337e0e94ee11b0925d3eb195b8c5fa25`（main，已 push）；push 后 `origin/main` = `52df6a9…`，本地 HEAD 与远端平齐。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地 git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 前 12 位 / blob SHA / 字节一致）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 被验基线代码提交：`66d4b39245d3e555da91ff700dbd05dc2a6f518e`（本轮未改源码 / 测试 / 配置，仅核验本轮新增交付文档）。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，blob SHA 一致；`BAD 0`。

## 纳入核验文件（功能提交 `52df6a9`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | 行数 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|---|
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows实机定向验收_报告.md` | 200 | 12465 | 12465 | 132 | `b06a8e3b5590` | `facb9181df254ce220ffc59d9f780f01fa4bd49c` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows验收_A_signing结果.txt` | 200 | 5720 | 5720 | 66 | `90997d96528d` | `b5ec899cb2ecc6133ae8157b60b2cb12f5e94959` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows验收_B_context与1B专项结果.txt` | 200 | 2277 | 2277 | 29 | `e4529aa6cd4f` | `9a2c0352c91194f4386e77888d24f476a1999a0f` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows验收_C_boot邻近集成结果.txt` | 200 | 2660 | 2660 | 30 | `5af36351a609` | `6bf54bf8cbf88900cc87686ce97fc7f2030b961f` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。完整 SHA256 见验收报告 §7 与功能提交 `52df6a9` 对应 blob；行数为 LF 口径 `wc -l`。

## 改动范围

- 仅新增 1 份验收报告 + 3 份 pytest 结果日志；`src/ncm2/`、`tests/`、配置零改动。
- 未触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库与真实云端；未运行真实数据操作或正式发布操作。

## 测试结果（隔离自测，非独立验证）

- 环境：Windows 11 专业版 10.0.22000，非管理员；Python 3.13.16 / pytest 9.2.0 / pluggy 1.7.0；`QT_QPA_PLATFORM=offscreen`。
- A 组 `test_uv7b_signing.py`：54 passed / 4 skipped / 0 failed（7.31s）。
- B 组 `test_context.py` + `test_windows_file_acl.py` + `test_windows_write_order.py`：21 passed / 0 skipped / 0 failed（2.28s）。
- C 组 `test_d7_batch_d_r2_application_boot.py` + `test_ncm2_c1_app_integration.py` + `test_ui_app.py`：22 passed / 0 skipped / 0 failed（26.18s）。
- 合计 101 collected：97 passed / 4 skipped / 0 failed。4 个 skipped 为 POSIX 文件兜底专属（3）与 Linux Secret Service 专属（1），Windows 不适用。
- 以上为隔离环境自测结果，不等同于 ChatGPT 独立复核通过，也不等同于生产可用。

## 隔离红线与未处理项

- 仅使用 TEMP 隔离目录与测试生成秘密材料；真实 signing.bin 本轮前后未变（603B / 2026-12-30 11:09:34），六个真实数据目录今日零改动。
- 未实现 UV-10 生产可信链，未接入真实授权后端；未做程序打包 / 安装 / 回滚；未启动 F-4c，未进入 G。
- 仍 BLOCKED（未伪造通过）：Windows DPAPI 生产 happy path 真机验收；标准干净普通用户桌面创建时受控 DACL 落地复测；`WindowsCredentialStoreAdapter` / `LinuxSecretServiceStore` 状态仍 `LIVE_UNVERIFIED`。
- 本轮未测第二普通账户、企业级 / 多用户 / 跨机器场景；无人工篡改密封块的 `CryptUnprotectData` 失败实锤用例。
- 不重开已关闭批次；D-WIN 1C 是否关闭以 ChatGPT 独立复核结论为准。
