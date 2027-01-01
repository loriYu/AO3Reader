# NCM2.0 D-WIN 批次1C-R1 · Windows 定向补证2 · Raw 指纹核验记录

- 开工基线：HEAD = origin/main = `53a408ab400a7b2231dae869fcaacc53596b5721`；开工时本轮三份交付文档尚未提交。
- 本批功能提交：`7c1f93c36512aaac4e44ae3beb25f98a04f1612e`（main，已 push）；push 后 `origin/main` = `7c1f93c…`，本地 HEAD 与远端平齐。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地 git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 前 12 位 / blob SHA / 字节一致）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 被验基线代码提交：`66d4b39245d3e555da91ff700dbd05dc2a6f518e`（本轮未改源码 / 测试 / 配置，仅核验本轮新增交付文档）。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，blob SHA 一致；`BAD 0`。

## 纳入核验文件（功能提交 `7c1f93c`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | 行数 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|---|
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows定向补证2_默认路径与ACL访问位分支_报告.md` | 200 | 9508 | 9508 | 136 | `723346ebae6c` | `e6121cd4f79b315d416529f605a0a198df081004` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows定向补证2_默认路径与ACL访问位分支_输出日志.txt` | 200 | 4647 | 4647 | 61 | `80acc2a90eed` | `d8ffbad8d05a6e4ab30c59ab741d380eeabd5f02` | OK |
| `docs/stage2d-impl_D-WIN批次1C-R1_Windows定向补证2_临时脚本_probe2.py` | 200 | 13295 | 13295 | 309 | `001821bd5a6e` | `b9d953e0a1b415dfa1c0d6c6b2038dac17f682bb` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。完整 SHA256 见下节与功能提交 `7c1f93c` 对应 blob；行数为 LF 口径 `wc -l`。

## 完整 SHA256

| 文件 | 字节 | 行数 | SHA256 |
|---|---|---|---|
| 报告.md | 9508 | 136 | `723346ebae6cbb3782fae6a038d0470a49564bf15222a9e2f02518a09f2152db` |
| 输出日志.txt | 4647 | 61 | `80acc2a90eedad0ddddd3f74ec5222772b33bdc8dfcf6b78abdcae4718e47c92` |
| probe2.py | 13295 | 309 | `001821bd5a6e1b77ef3119892c67425913039908a1c4d9df07128c4581ae3431` |

## Raw URL（按功能提交 `7c1f93c` 固定，中文已编码）

- 报告：`https://raw.githubusercontent.com/loriYu/AO3Reader/7c1f93c36512aaac4e44ae3beb25f98a04f1612e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E5%AE%9A%E5%90%91%E8%A1%A5%E8%AF%812_%E9%BB%98%E8%AE%A4%E8%B7%AF%E5%BE%84%E4%B8%8EACL%E8%AE%BF%E9%97%AE%E4%BD%8D%E5%88%86%E6%94%AF_%E6%8A%A5%E5%91%8A.md`
- 日志：`https://raw.githubusercontent.com/loriYu/AO3Reader/7c1f93c36512aaac4e44ae3beb25f98a04f1612e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E5%AE%9A%E5%90%91%E8%A1%A5%E8%AF%812_%E9%BB%98%E8%AE%A4%E8%B7%AF%E5%BE%84%E4%B8%8EACL%E8%AE%BF%E9%97%AE%E4%BD%8D%E5%88%86%E6%94%AF_%E8%BE%93%E5%87%BA%E6%97%A5%E5%BF%97.txt`
- probe2.py：`https://raw.githubusercontent.com/loriYu/AO3Reader/7c1f93c36512aaac4e44ae3beb25f98a04f1612e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A11C-R1_Windows%E5%AE%9A%E5%90%91%E8%A1%A5%E8%AF%812_%E4%B8%B4%E6%97%B6%E8%84%9A%E6%9C%AC_probe2.py`

## 改动范围

- 仅新增 1 份补证报告 + 1 份输出日志 + 1 份临时取证脚本副本（供复核复现追溯，不构成产品代码）；`src/ncm2/`、`tests/`、配置零改动。
- 未触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库与真实云端；未运行真实数据操作或正式发布操作；本轮未跑 pytest（直调被测后端 / ACL API 的临时脚本取证）。

## 本轮取证结果（隔离自测，非独立验证）

- 环境：Windows 11 专业版 10.0.22000，用户 `kefira\lori`（非管理员）；Python 3.13.16；桌面重定向至 `D:\Desktop`。
- 段一（默认路径分支）：进程内重定向 `LOCALAPPDATA` 到隔离目录、不传 `fallback_dir`；`_state_dir()` = 隔离目录/NCM2，≠ 生产目录；真实 DPAPI 往返一致；篡改后 `read_existing()`/`load()` 均 `SigningStoreUnavailableError` fail-closed；无兜底材料、未退化 FileFallback；生产密封块前后一致；环境变量已恢复、隔离目录已清理。
- 段二（BRANCH-2 访问位分支）：Everyone 只读（`S-1-1-0`，mask `0x0001`）、Users 只写（`S-1-5-32-545`，mask `0x0002`）；owner/admins 受控 mask `0x0012019F` 未命中高危位；两条非允许主体 ACE 均命中 BRANCH-2（554-556）"非允许主体持有访问权限"分支，非 BRANCH-1 高危位（549-552）。

## 隔离红线与未处理项

- 仅使用 TEMP 隔离目录、真实桌面专用随机目录与测试生成秘密材料；生产 signing.bin（603B / 2026-12-30 11:09:34）本轮前后未变，`F:\NCM` 四个真实数据目录今日零改动。
- 适配器状态仍 `LIVE_UNVERIFIED`；未在生产路径落地，未测跨机器、第二普通账户、企业级 / 多用户场景。
- 段二证据来自 DACL 枚举 + 复刻判定；单用户机未做第二主体实测；未单独构造 owner/admins 高危位反例正向验证 BRANCH-1。
- 未实现 UV-10 生产可信链，未接入真实授权后端；未做程序打包 / 安装 / 回滚；未启动 F-4c，未进入 G。
- 不重开已关闭批次；D-WIN 1C 是否关闭以 ChatGPT 独立复核结论为准。
