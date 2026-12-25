# D7 批次 F · F5 四轮复核整改 —— `register_release` 失败闭环异常不掩盖原始业务异常（待独立复核）

> 基线 HEAD：`13d6d539d921b9aeca6ab56ad5ddc6e5d1173e9f`（推送前本地与 origin/main 一致）。
> 性质：第三轮三项审计整改已通过源码核对，本轮仅剩一处异常处理缺口。本轮**只修复复核指出的这一处**，不进入其他批次，不改 F1–F4、D4–D7 已有安全机制，不处理 UI，不解除生产门禁。既有 56 例 F5 测试与全部断言保留，不删减、不放宽。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布 D7-F / F5 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

## 一、复核指出的缺口与本轮整改

### 缺口：`register_release()` 失败闭环自身异常覆盖原始业务异常（已整改）

**复核问题**：`register_release()` 的 except 分支在清理半成品目录后，直接调用 `_complete_audit(success=False)`，未捕获闭环自身异常。若 `complete_intent()` 抛异常，闭环异常会替换原始复制 / 登记异常抛出，与"失败闭环不掩盖原始失败原因"的设计承诺不一致。

**本轮整改**（仅 `src/ncm2/core/snapshot_backup.py` 的 `register_release()` except 分支）：

- 半成品发布目录清理逻辑保留不变：失败时仍 `rmtree(dst_dir, ignore_errors=True)`，不留被误认为有效的发布单元。
- 失败审计闭环单独包一层 `try/except Exception`：闭环写入抛异常时，异常被收口吞掉，不再向上传播。
- 原始业务异常（`exc`）原样 `raise` 抛出，不被闭环异常覆盖；调用方看到的失败原因仍是复制 / 登记本身的原因。
- 未伪造审计成功：闭环未完成时，意图保留在持久层，留待 D6 受控核对与幂等补写；不自动重复执行副作用，不重放文件复制。

## 二、测试与结果

### 2.1 测试文件

- `tests/test_d7_f5_backup_restore_rollback.py`：既有 56 例全部保留、未删、未降低断言；本轮新增 1 例。
- 新增用例 `test_register_release_failure_audit_loop_error_keeps_original`：模拟登记原始异常（copytree 抛 OSError）叠加失败闭环异常（`complete_intent` 抛 OSError），断言：
  1. 最终抛出的仍是原始复制中断异常（`OSError: 模拟发布单元复制中断`），不是闭环写入异常；
  2. 半成品发布目录已清理（`Releases` 无 `v1`）；
  3. 审计未被标记成功：无 `register_release` 的 `EXEC_SUCCESS` 事件，意图未闭环为 `success`。

### 2.2 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 定向命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/test_d7_f5_backup_restore_rollback.py -v`。

### 2.3 F5 定向组结果

- **57 passed / 0 failed**（11.76s）。逐用例结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_四轮复核整改_Linux_result.txt`。

### 2.4 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1193 passed / 2 skipped / 0 failed**（123.26s）。全量结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_四轮复核整改_full_regression.txt`。
- 2 个 skipped 为既有 Windows 专用路径用例（`test_d6_audit_service.py:391/396`），Linux 下按设计跳过，非本轮引入。
- 本轮全量留证跑为 0 failed，未出现既有时序 flaky 复现。

## 三、边界与未决项（如实记录，不伪成功）

- 仅隔离 SQLite、隔离临时目录、虚构资料、模拟发布环境；不连小蓝云盘 / 缤纷云，不使用真实凭据；不碰正式数据库、正式资料目录，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。
- 未改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed 规则；未动 UI、导航布局、主题方案；未解除生产门禁。
- 未改动已通过的软件回滚资料表合并逻辑、正文配对核对逻辑、恢复链路意图关联；`core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动。
- Windows 未运行：本轮全部证据来自 Linux offscreen；Windows 结果不以 Linux 结果替代，既有 Windows 未运行记录继续保留。
- 观察项（非本轮引入，不销账）：SQLAlchemy 2.1 `_ConnectionFairy.connection` SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-7 跨进程 / 跨机器线性化仍未验证。
- 挂账① / UV-10、UV-5、UV-7、C1–C4、D5 历史挂账继续保留；F5 是否销账由 ChatGPT 独立复核决定，本轮不自行销账。
