# NCM2.0 F-5c R2 · apply_undo 适配器直调拒绝补测 · 独立审核留证

> 开工基线：main `bdbb4123cba0b65979ca8857530bab289c76e08c`（B-4b 合并后）；功能分支 `feature/5c-undo-deny-test`，基于基线新建。
> 功能提交：`adcfd741d9077a61f9bcb78eae24ad91a8075cbd`（仅测试文件；生产源码 `src/` 零改动）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；无 Windows 实机；未连接正式数据库、真实资料或生产云端。
> 批次归属：蓝图《NCM2.0_第二阶段业务实施顺序.md》批次 F，覆盖矩阵 10 待开发 5「安全三类测试补齐」之 **5c 适配器拒绝**。本轮只补 `MetadataGateway.apply_undo()` 的已装配适配器直调拒绝用例，不重开 F-5a、F-5b、F-4a，不进入 F-4b（F 收尾验收报告）。

## 一、复核缺口（ChatGPT 独立复核指出）

F-5c R1 已为 `MetadataGateway.update_book` 补齐"已装配适配器 None 凭证 / 伪造票据直调拒绝"用例，但同一适配器的撤销方法 `apply_undo()` 尚未有对应的直调拒绝覆盖：此前撤销路径的拒绝证据来自入口层 `writer.undo` 编排，缺少在适配器实例上直接调用 `apply_undo`、传入非法凭证时必须 fail-closed 的负向用例。

本轮仅补齐这一处，不扩到其他适配器、其他方法或其他场景。

## 二、本轮改动（源码零改动，仅测试）

| 文件 | 改动 |
| --- | --- |
| `tests/test_writer_metadata.py` | 新增 2 例 `apply_undo` 直调拒绝；新增 `_undo_record_count` 辅助；其余用例不变 |

- 生产源码 `src/ncm2/` 相对基线 `git diff --stat src/` 为空：未改 `MetadataGateway`（含 `update_book`/`apply_undo`）、`LocalFileGateway`、`ArchiveStorage`、`ProtectedOperationEntry`、许可、票据或其他模块。
- 沿用既有 `env` 夹具（隔离 SQLite + `seed_sample` + 入口装配）与 R1 直调拒绝口径：伪造票据要素（操作 `METADATA_WRITE`、目标 `book_id`）与本次调用一致，仅入口身份 / 签名无效，不依赖操作或目标不符提前拒绝。

## 三、新增用例与断言

前置（两例共用）：经入口 `writer.apply_edit(BID1, {"title": "撤销前名"})` 成功写回，得到一条 `status=ok`、`undone_at` 为空、尚未撤销的有效元数据记录，取其 `op_id`。

| 用例 | 调用 | 期望异常 | 副作用未发生断言 |
| --- | --- | --- | --- |
| `test_assembled_metadata_undo_none_ticket_rejected`（L245） | `entry._metadata.apply_undo(None, payload)` | `NoPermitError` | 标题仍为"撤销前名"（未撤销）；原记录 `undone_at is None`；总记录数不变；`op_type=="undo"` 记录数为 0 |
| `test_assembled_metadata_undo_forged_ticket_rejected`（L268） | `entry._metadata.apply_undo(forged_ticket, payload)`，伪造票据 `entry_id="forged-entry"`、`entry_tag="0"*64` | `TicketInvalidError` | 同上：字段不变、原记录未撤销、无新增 undo 记录 |

`payload`：`{"action": "undo", "book_id": BID1, "op_id": <原记录>, "undo_op_id": ...}`。

闸门位置（既有源码，未改）：`apply_undo` L151 `_require_assembled()` → L152 `_require_ticket(...)` 在开启数据库会话、回写记录之前；任一凭证非法即在副作用前抛出，不触碰行数据、不写 `MetadataOpRecord`。

## 四、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 元数据全文件 | `tests/test_writer_metadata.py` | **21 passed**, 0 failed（4.64s；原 19 + 新增 2） |
| 5c 相邻回归 | `test_entry_point.py` + `test_gateway.py` + `test_permit.py` + `test_writer_metadata.py` + `test_d4_grant_entry.py` | **120 passed**, 0 failed（8.16s） |
| 5c 全相关回归 | 再加绕过四查、上传/删除旁路、身份复核、拒绝审计、任务链路、批量授权、授权服务、契约、任务集成、审计闸门（16 文件） | **326 passed**, 0 failed（45.95s） |

- 新增 2 例单独 `-k undo` 命中 5 例（含既有撤销 3 例）全部通过。
- 无 skipped 变化；既有 Windows-only / Linux-only 平台分支沿用既有 skip，不计失败。

## 五、指纹证据（功能提交 `adcfd74`）

| 文件（完整相对路径） | 字节 | 行数 | SHA256 | Git blob SHA |
| --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/tests/test_writer_metadata.py` | 13161 | 366 | `c004e6d3e74be05cf288ccb0ce59de4bd1c8b433be0ea48852e78ed2d7fa0187` | `e2f01d0c56e2779d86b5b421c361a71e0358019f` |

- 父提交：`bdbb4123cba0b65979ca8857530bab289c76e08c`。
- 源码相对基线 diff 为空：无任何 `src/ncm2/` 改动。

## 六、边界与安全约束（沿用既有，不放宽）

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；保留 ONCE / max_uses=1、执行前复核与锁定语义。
- 未改授权、许可、执行入口、适配器实现与既有攻击链 / 绕过 / 适配器拒绝用例；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 不连正式库、不做正式数据写删迁移；隔离 SQLite + tmp_path + 内存 Mock；云端旁路为 Mock 传输，无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理。
- 单人本地使用定位，未为假想多人企业场景增加角色 / 权限层级 / 跨租户隔离。

## 七、挂账（不混报为本批通过）

- **UV-9 待独立复核**：本批补测以 ChatGPT 独立源码复核结论为准；复核通过前不宣布 5c 销账、不合并 main。
- Windows 实机（junction / reparse point）继续挂账，Linux offscreen 结果不替代实机回归。
- UV-10 生产可信链端到端未解除；路径 2b 归档副本取源归 D5-2；其余挂账沿用 F-4a R7 矩阵，不在本轮解除或扩大。

## 八、证据索引

- 新增用例：`tests/test_writer_metadata.py` L245（None 凭证）、L268（伪造票据）；辅助 `_undo_record_count`（L204）。
- 适配器撤销闸门：`src/ncm2/core/metadata_gateway.py` `apply_undo` L143，闸门 L151–152。
- 上游台账：`stage2d-impl_NCM2-F-5c_适配器拒绝测试_验收对照.md`（R1 三适配器直调兜底对齐）；`stage2d-impl_NCM2-F-5b_绕过路径测试_验收对照.md`；`stage2d-impl_NCM2-F-5a_依赖边界静态检查_验收对照.md`。
