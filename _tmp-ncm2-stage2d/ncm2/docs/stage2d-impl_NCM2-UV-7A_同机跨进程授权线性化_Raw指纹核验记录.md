# NCM2 批次 UV-7A · 同机跨进程授权线性化 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `00267852aa54e0157e7ab64c5dd5803b7859e3ba`（= `origin/main`，D-δ R1 Raw 留证提交）；D-δ R1 功能提交 `fe1b10afc9f88634d602e081b92979222a950480`
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`d55976e3ef55678865a3854179b0675d448699d5`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 9 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`d55976e`），无未推送差异。

## 生产源码（提交 `d55976e`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/errors.py` | 200 | 5662 | 5662 | 5662 | `8a7aff2efe29` | OK |
| `src/ncm2/security/grant_service.py` | 200 | 45878 | 45878 | 45878 | `164fdbfb01ae` | OK |
| `src/ncm2/security/__init__.py` | 200 | 4551 | 4551 | 4551 | `665f39aeedc1` | OK |

## 测试文件（提交 `d55976e`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_uv7a_cross_process.py` | 200 | 19521 | 19521 | 19521 | `5e90a10dcc79` | OK |

## 台账文档（提交 `d55976e`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_交付说明.md` | 200 | 4922 | 4922 | 4922 | `892d6d94e060` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_测试记录.txt` | 200 | 8247 | 8247 | 8247 | `27909285176f` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_Linux定向_result.txt` | 200 | 98 | 98 | 98 | `a24f65203d6c` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_相关回归_result.txt` | 200 | 341 | 341 | 341 | `dd1f297a6150` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_全量回归.txt` | 200 | 4387 | 4387 | 4387 | `5e928a950806` | OK |

## 改动范围留痕

- 新增 `GrantPersistenceUnavailableError`：持久化层不可用 / 事务失败 fail-closed 归类；`verify()` / `consume()` 将 `SQLAlchemyError` 映射为该错误，业务 `GrantError` 透传。
- 新增多进程定向测试套件：双进程 / 三进程竞争至多一成功、持久层异常无半态、持事务并发终态自洽、提交前崩溃回滚、提交后重试拒绝、HMAC 不符不进 CAS。
- 未改授权签发 / 撤销 / 消费状态机、HMAC 校验规则、绑定核验、模式代际、审计前置、副作用前锁、PathGuard；未削弱 D-α~D-δ 已通过机制；未放宽 fail-closed。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：跨机器分布式线性化、多端同步、网络分区一致性、悬挂 issued 回收未解决；生产跨进程秘密可信链未接通；Windows C1–C4 未在实机实测；D 用例的锁等待 / busy_timeout 超时拒绝行为未在 Linux offscreen 确定性复现，列入 D-WIN C2 观察项。
