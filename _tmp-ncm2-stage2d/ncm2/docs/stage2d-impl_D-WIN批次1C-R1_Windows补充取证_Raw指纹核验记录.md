# NCM2.0 D-WIN 批次1C-R1 · Windows 补充取证 · Raw 指纹核验记录

- 开工基线：HEAD = origin/main = `986472353d0cb952287c9f2c574b156a8fd375b4`；开工时本轮四份交付文档尚未提交。
- 本批功能提交：`3e4fdac2b7b23b1a8e71d72ed31cdcf1ae55c718`（main，已 push）；push 后 `origin/main` = `3e4fdac…`，本地 HEAD 与远端平齐。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地 git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 前 12 位 / blob SHA / 字节一致）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 被验基线代码提交：`66d4b39245d3e555da91ff700dbd05dc2a6f518e`（本轮未改源码 / 测试 / 配置，仅核验本轮新增交付文档）。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，blob SHA 一致；`BAD 0`。

## 纳入核验文件（功能提交 `3e4fdac`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | 行数 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|---|
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows补充取证_DPAPI篡改与桌面DACL_报告.md` | 200 | 10330 | 10330 | 125 | `0099fcabee8b` | `bb3296b41880e6411646a5bfd19077a05edf08d6` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows补充取证_DPAPI篡改与桌面DACL_输出日志.txt` | 200 | 4708 | 4708 | 75 | `c6a383200c08` | `6ec14257b77b03966e92ca2e47763149e1fc5778` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows补充取证_临时脚本_probe.py` | 200 | 7851 | 7851 | 195 | `690f1075a5af` | `9499693eae956c04e0fccaf99a94c38754fb6a5d` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows补充取证_临时脚本_snapshot.py` | 200 | 1855 | 1855 | 57 | `6e27d57a4546` | `15f69c4a2ad85edfb5f8203e715669005e087b57` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。完整 SHA256 见下节与功能提交 `3e4fdac` 对应 blob；行数为 LF 口径 `wc -l`。

## 完整 SHA256

| 文件 | 字节 | 行数 | SHA256 |
|---|---|---|---|
| 报告.md | 10330 | 125 | `0099fcabee8bd76264925d88f6ba15293fb919557deb0642f3cc54fd041076bf` |
| 输出日志.txt | 4708 | 75 | `c6a383200c08c062824584583ffd6b59c1a6c12b571eae78513474d1ffa1ae7f` |
| probe.py | 7851 | 195 | `690f1075a5af23b1bb0cf01ff30559d8fab09a8d9c571a57c1b681e604bd4feb` |
| snapshot.py | 1855 | 57 | `6e27d57a4546c7b343350d13ec6ce591b78961c2b10d9d91cddd7b8709e4f6f4` |

## Raw URL（按功能提交 `3e4fdac` 固定，中文已编码）

- 报告：`https://raw.githubusercontent.com/loriYu/AO3Reader/3e4fdac2b7b23b1a8e71d72ed31cdcf1ae55c718/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E8%A1%A5%E5%85%85%E5%8F%96%E8%AF%81_DPAPI%E7%AF%A1%E6%94%B9%E4%B8%8E%E6%A1%8C%E9%9D%A2DACL_%E6%8A%A5%E5%91%8A.md`
- 日志：`https://raw.githubusercontent.com/loriYu/AO3Reader/3e4fdac2b7b23b1a8e71d72ed31cdcf1ae55c718/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E8%A1%A5%E5%85%85%E5%8F%96%E8%AF%81_DPAPI%E7%AF%A1%E6%94%B9%E4%B8%8E%E6%A1%8C%E9%9D%A2DACL_%E8%BE%93%E5%87%BA%E6%97%A5%E5%BF%97.txt`
- probe.py：`https://raw.githubusercontent.com/loriYu/AO3Reader/3e4fdac2b7b23b1a8e71d72ed31cdcf1ae55c718/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E8%A1%A5%E5%85%85%E5%8F%96%E8%AF%81_%E4%B8%B4%E6%97%B6%E8%84%9A%E6%9C%AC_probe.py`
- snapshot.py：`https://raw.githubusercontent.com/loriYu/AO3Reader/3e4fdac2b7b23b1a8e71d72ed31cdcf1ae55c718/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E8%A1%A5%E5%85%85%E5%8F%96%E8%AF%81_%E4%B8%B4%E6%97%B6%E8%84%9A%E6%9C%AC_snapshot.py`

## 改动范围

- 仅新增 1 份补充取证报告 + 1 份输出日志 + 2 份临时取证脚本副本（供复核复现追溯，不构成产品代码）；`src/ncm2/`、`tests/`、配置零改动。
- 未触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库与真实云端；未运行真实数据操作或正式发布操作；本轮未跑 pytest（直调被测后端 / ACL API 的临时脚本取证）。

## 本轮取证结果（隔离自测，非独立验证）

- 环境：Windows 11 专业版 10.0.22000，用户 `KEFIRA\Lori`（非管理员）；Python 3.13.16；桌面重定向至 `D:\Desktop`。
- DPAPI 段：独立 TEMP 目录 `dwin1c-dpapi-ef23bdaf` 内真实 `CryptProtectData` / `CryptUnprotectData` 往返一致；篡改临时密封块首字节后 `read_existing()` 与 `load()` 均抛 `SigningStoreUnavailableError` fail-closed；未生成兜底材料、未退化 FileFallback、未覆盖原始材料、备份恢复可读回一致。
- DACL 段：桌面专用随机目录 `dwin1c-acl-41c96ab0`（快照目录 `dwin1c-acl-snap-5542c5a8`）内创建时受控 ACE 落地复查通过；`KEFIRA\Lori:(R,W)` + `BUILTIN\Administrators:(R,W)`，无 Everyone/Users/Authenticated Users 显式 ACE；Everyone 读 / Users 写反例均 `WindowsAclError` 拒绝；父目录 ACL 前后全继承、条目数 55 不变、专用目录已清除。

## 隔离红线与未处理项

- 仅使用 TEMP 隔离目录、真实桌面专用随机目录与测试生成秘密材料；生产 signing.bin（603B / 2026-12-30 11:09:34）本轮前后未变，六个真实数据目录今日零改动。
- 适配器状态仍 `LIVE_UNVERIFIED`；DPAPI 往返与篡改失败仅在独立 TEMP 目录、当前用户上下文下验证，未在生产路径 `%LOCALAPPDATA%\NCM2` 落地，未测跨机器、第二普通账户、企业级 / 多用户场景。
- 反例拒绝落在高危位（DELETE / WRITE_DAC / WRITE_OWNER）检查环节；“非允许主体访问位”分支未单独拆解；单用户机未做第二主体实际读取 / 修改实测，越权证据来自 DACL 枚举。
- 未实现 UV-10 生产可信链，未接入真实授权后端；未做程序打包 / 安装 / 回滚；未启动 F-4c，未进入 G。
- 不重开已关闭批次；D-WIN 1C 是否关闭以 ChatGPT 独立复核结论为准。
