# NCM2.0 F-4a F5 隔离快照备份/回滚/发布登记 · 独立复核材料 Raw 指纹核验记录

- 开工基线：NCM2 HEAD `6001f710a51914638d7f220ef421f233916beb5d`（四态只读盘点 Raw 留证提交；E1–E4、F-1、F-2、审计 8.2 收口、四态盘点已关闭）。
- 本批功能提交：`f870cd59151384684330e70fe6412212809d4b5b`（短 SHA `f870cd5`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：只读核对 4a（F5 隔离快照备份/校验/受控切换/软件+完整单元回滚/发布单元登记/失败留痕/回滚）的固定 SHA 源码与测试，整理独立复核材料；`src/ncm2` 与 `tests/` 零改动，未新增用例，未重开 E1–E4 / F-1 / F-2 与已通过收口。
- 核验口径：按 HEAD `f870cd5` 下载 Raw，与 `git show`/blob 导出的 Git 对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：1 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 台账文件（提交 `f870cd5`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-F-4a_F5隔离快照备份回滚与发布登记_独立复核材料.md` | 200 | 25859 | `9ddad20d24dabce9198190a0d0c503521b4431983c1e2672a471805f333d6c79` | `b8bb597214eff5d6a60b81b60a9f451b6fb6b3e2` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕（Linux 隔离，本轮实际复跑）

- 4a 定向：`tests/test_d7_f5_backup_restore_rollback.py` **57 passed**（16.30s）。
- 相关回归（F 段 f1/f2/f2 权限/f3/f4/f_batch/f_trial + D6 审计链/服务/入口门禁，10 文件）：**68 passed, 2 skipped**（12.58s）。
- 全量：**2442 passed, 17 skipped, 0 failed**（411.41s）；17 skipped 均为平台分支 Windows-only / Linux-only 用例。
- 源码取证对象（只读，未改动）：`src/ncm2/core/snapshot_backup.py`；测试取证对象：`tests/test_d7_f5_backup_restore_rollback.py`（57 例）。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机测试：本轮未运行（Linux VM，无 Windows 环境）；junction/重解析点、D-WIN 1C-R1 装配门禁时序与 Linux SS 兜底一致性继续独立挂账。
- 真实后端验收：未执行；未连真实 Cloudreve / WebDAV / S3，未用真实凭据，未做真实上传/下载/删除/覆盖/迁移/对账修复/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 4a 现有结果均为隔离 Mock / tmp_path，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 继续挂账：UV-1/2/3/4/5/7/8/10、OI-4/OI-5/OI-6b、旧版 crypto 密文兼容、RAR/7z/EPUB/MOBI/PDF/AZW unsupported。
- 4b F 收尾发布验收报告为后置汇总产物，本轮不提前生成；4c 程序版本标记/程序文件回滚被挂账①/UV-10 与部署专题阻断，不虚构能力。

## 待复核声明

- 本材料为只读核对证据索引，不替代 ChatGPT 独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
- 后续按矩阵顺序处理 5a（依赖边界静态检查）、5b（写入绕过路径四查）；不进入 G 类最终销账，不新增 D8/G 类工作。
