# NCM2 批次 D-δ R1 · begin_batch 共享锁竞态修复 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `62233fb38653a6a2c15322ded2fc39c5ecf8cb82`（= `origin/main`，D-δ Raw 留证提交）；D-δ 功能提交 `e38edd8984b7cb06ab3b50bb53405dd888a0d3ca`
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`fe1b10afc9f88634d602e081b92979222a950480`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 7 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`fe1b10a`），无未推送差异。

## 生产源码（提交 `fe1b10a`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/entry_point.py` | 200 | 64327 | 64327 | 64327 | `a346755530a2` | OK |

## 测试文件（提交 `fe1b10a`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_delta_r1_batch_lock_race.py` | 200 | 11234 | 11234 | 11234 | `c734c6bbf526` | OK |

## 台账文档（提交 `fe1b10a`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-δ-R1_begin_batch共享锁竞态_交付说明.md` | 200 | 4196 | 4196 | 4196 | `e84e198ac597` | OK |
| `docs/stage2d-impl_NCM2-D-δ-R1_begin_batch共享锁竞态_测试记录.txt` | 200 | 6306 | 6306 | 6306 | `1084d07b460f` | OK |
| `docs/stage2d-impl_NCM2-D-δ-R1_begin_batch共享锁竞态_Linux定向_result.txt` | 200 | 99 | 99 | 99 | `828814576a5d` | OK |
| `docs/stage2d-impl_NCM2-D-δ-R1_begin_batch共享锁竞态_相关回归_result.txt` | 200 | 421 | 421 | 421 | `e8892d3e68c2` | OK |
| `docs/stage2d-impl_NCM2-D-δ-R1_begin_batch共享锁竞态_全量回归.txt` | 200 | 4387 | 4387 | 4387 | `ad8ebecc65b8` | OK |

## 改动范围留痕

- begin_batch() 资格登记临界区由入口私有 `self._lock` 改为共享定序锁 `self._mode_lock`（= `registry.lock`）；权威快照重读、代际/模式/等级复核、确认闸门、持久化授权占用整段处于同一临界区，切换不能插入资格登记中间。
- `self._lock` 职责收敛为许可单次消费与目标锁字典懒建表；锁获取顺序固定为先 mode_lock 后 _lock，禁止反向。
- 未改 D-α AST 边界扫描器、D-β ContextEventBus、D-γ 状态页、权威来源校验规则、授权签发/消费/撤销状态机、对外调用契约、PathGuard、审计前置、副作用前锁、HMAC。
- 未放宽 fail-closed；未扩展 TASK/TTL、多次/多对象授权、跨进程能力；未连 N1 正式库/正式目录/真实云端；未执行真实上传/下载/删除/覆盖/迁移/对账/清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：UV-7 跨进程/跨机器并发线性化未解决；挂账①/UV-10 外部来源端到端可信链未接通；Windows C1–C4 未在实机实测。
