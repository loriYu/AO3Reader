# NCM2 批次 UV-7A R1 · 同机跨进程授权线性化 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `00267852aa54e0157e7ab64c5dd5803b7859e3ba`（= `origin/main`，D-δ R1 Raw 留证提交）；D-δ R1 功能提交 `fe1b10afc9f88634d602e081b92979222a950480`
- UV-7A 功能提交（主体）：`d55976e3ef55678865a3854179b0675d448699d5`；Raw 留证 `ee481e8d93f2bbc588a918e5a01307dcda1f3181`
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- R1 功能提交：`307cd9863d7414bd87e8b47941b66c6c9e1f1316`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 9 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`307cd98`），无未推送差异。
- R1 改动范围：仅测试文件 `tests/test_uv7a_cross_process.py` 与台账文档更新；生产源码 3 个文件沿用 `d55976e` 未改，其 blob 与主体提交一致。

## 生产源码（沿用 `d55976e`，R1 未改动）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/errors.py` | 200 | 5662 | 5662 | 5662 | `8a7aff2efe29` | OK |
| `src/ncm2/security/grant_service.py` | 200 | 45878 | 45878 | 45878 | `164fdbfb01ae` | OK |
| `src/ncm2/security/__init__.py` | 200 | 4551 | 4551 | 4551 | `665f39aeedc1` | OK |

## 测试文件（提交 `307cd98`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_uv7a_cross_process.py` | 200 | 25754 | 25754 | 25754 | `30cdf390be81` | OK |

## 台账文档（提交 `307cd98`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_交付说明.md` | 200 | 5166 | 5166 | 5166 | `3c65e4abfb02` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_测试记录.txt` | 200 | 10142 | 10142 | 10142 | `12adefe41e5b` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_Linux定向_result.txt` | 200 | 99 | 99 | 99 | `6e1e92465218` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_相关回归_result.txt` | 200 | 341 | 341 | 341 | `9af8d207dd23` | OK |
| `docs/stage2d-impl_NCM2-UV-7A_同机跨进程授权线性化_全量回归.txt` | 200 | 4387 | 4387 | 4387 | `963917c857bd` | OK |

## R1 改动范围留痕

- D 用例重写：holder 持真实未提交写事务 / 写锁；competitor 经 `before_cursor_execute` 在 CAS UPDATE 下发 DBAPI 前信号，短 busy_timeout（200ms）确定性观测 `database is locked` → `GrantPersistenceUnavailableError`，授权仍 ISSUED/1；释放后独立子进程正常消费证明库恢复。
- E-A 用例重写：独立子进程走真实 `consume()`（HMAC / 绑定 / CAS 主路径不绕过），`before_commit` 钩子在 CAS 更新后、提交前信号并 `os._exit`，回滚 ISSUED/1。
- E-B 用例重写：首个独立子进程 `consume()` 提交后、回传成功前 `os._exit`；第二个独立子进程同秘密重试须 `GrantConsumedError`，终态 CONSUMED/0。
- 未改授权签发 / 撤销 / 消费状态机、HMAC 校验规则、绑定核验、模式代际、审计前置、副作用前锁、PathGuard；未削弱 D-α~D-δ 已通过机制；未放宽 fail-closed。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：跨机器分布式线性化、多端同步、网络分区一致性、悬挂 issued 回收未解决；生产跨进程秘密可信链未接通；Windows C1–C4 未在实机实测。D 用例的写锁等待 / busy_timeout 超时拒绝已在本 Linux offscreen 确定性复现，Windows 实机锁竞争 / 超时拒绝行为仍待 D-WIN C1–C4 实测。
