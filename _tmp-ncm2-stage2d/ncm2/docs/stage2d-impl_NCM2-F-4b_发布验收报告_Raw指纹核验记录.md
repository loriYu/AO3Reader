# NCM2.0 F-4b 发布验收报告 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `667f1476f0aa9176d655ae1e6701db7798e1ccba`（= `origin/main`，平齐；F-5c R2 留证提交，本轮未合并 main）。
- 分支：`feature/f-4b-report`；R1 功能提交 `4262ac667f09f841f68a16d24c60385ceea34b33`（已 push）；功能提交与留证提交分开。
- 沿革：首版功能 `e38c184837a69142483479a8c26069a8196ac925`、首版留证 `fde9a4e550dd6bde683ece74bf7a3daf45107117`；R1 为挂账清单定点修订，未重做首版内容。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 / Git blob SHA / 行数）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 改动范围：仅 `docs/`；`src/ncm2/`、`tests/` 零改动（`git diff --stat main -- <src>/<tests>` 为空）；未连接真实云端，未操作正式数据库或正式资料，未使用真实凭据。

## 一、R1 修订内容（定点，不扩范围）

1. **§5 挂账表补 UV-9（含 D5-10 关键旁路拆分）**：
   - ① 关键旁路（D5-10）：F-5a 依赖边界 AST 扫描、F-5b 绕过路径四查、F-5c 适配器拒绝已隔离闭环并经 ChatGPT 独立复核通过，**仅关闭这一部分**；
   - ② 非阻断静态巡检：独立 import 扫描、绕过路径 CI 自动巡检尚未实现，C 类后续迭代，仍未完成；
   - 注明口径差异：原始台账（05 §3 / D7-5）整体登记为未验证，后续 G0 核定按拆分口径更新；不得将 UV-9 整体标记关闭，不得把关键旁路闭环描述为 UV-9 全部完成。
2. **§5 挂账表补 D5-2（归档取源只读凭证直签）**：生产形态阻断、尚未解除；归档取源字节只读凭证仍由业务层 `issue_permit(READ_ONLY_QUERY)` 直签，尚未纳入统一入口；不得标记为已解决 / 已收口。保留依赖顺序：UV-10 权威来源就位 → 入口内部只读凭证签发路径 → 生产形态负向测试 → 归档取源纳入统一入口。登记缺口：生产形态（`isolated_test=False` + grant_service/audit）归档取源/写入 fail-closed 负向用例；"未授权取源零读取 + `PERMISSION_DENIED` 落库"断言。
3. **§3.2 / §4 同步边界**：F-5a/F-5b/F-5c 已通过的是关键旁路隔离闭环，不代表 UV-9 全部关闭；D5-2 归档取源仍未收口，继续受 UV-10 权威来源依赖约束；§3.2、§4、§5 三档裁定与挂账汇总口径一致。

## 二、交付报告文件指纹（R1 功能提交 `4262ac6`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4b_发布验收报告_隔离开发阶段汇总.md` | 200 | 21907 | 21907 | 135 | `43c4d37112ab4a0a703b922980c844796dfd1afb838ef6f1e563ebae4305381e` | `78cd088c86da436771c505b8a804e73e7eb3fc8c` | OK（逐字节一致，`identical=True`） |

Raw 地址（R1 功能提交 `4262ac6`）：
`https://raw.githubusercontent.com/loriYu/AO3Reader/4262ac667f09f841f68a16d24c60385ceea34b33/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4b_%E5%8F%91%E5%B8%83%E9%AA%8C%E6%94%B6%E6%8A%A5%E5%91%8A_%E9%9A%94%E7%A6%BB%E5%BC%80%E5%8F%91%E9%98%B6%E6%AE%B5%E6%B1%87%E6%80%BB.md`

## 三、隔离测试读数（基线 `667f147`，隔离环境）

- R1 为文档定点修订，**未重跑无关测试**；沿用本轮基线复测读数：三批合计 **659 passed / 0 failed**（第一批 308 / 66.60s，第二批 310 / 57.70s，第三批 41 / 11.06s），明细见报告 §1.1。
- 全量本轮未重跑；历史全量读数 **2540 passed / 17 skipped / 0 failed** 记于旧基线 `b295ad9`，仅作对照，不申报为当前基线全量通过。
- 环境：Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端。
- 读数口径：隔离 SQLite + `tmp_path` 虚构资料 + Mock/内存替身传输层；不代表真实后端 / 真实介质 / 生产 / Windows 实机验收。

## 四、报告结论与证据可追溯关系

- 报告 §3 索引：基线 SHA → 功能 / 留证提交 SHA → 测试文件（用例数）→ `docs/` 对应验收台账。
- 报告 §4：矩阵 10 逐项三档裁定（已通过 / 隔离完成·真实环境待验证 / 尚未完成或阻断）。
- 报告 §5：环境挂账逐项保留（UV-1/2/3/4/5/6/7/8/9/10、D5-2、OI-4/5/6b、D-WIN 1C-R1、格式安全），不销账。
- 报告 §6：F-4c 尚未完成；`SCHEMA_VERSION="19"` 为数据库结构版本（含 B-2 密码库表建表标识），不是程序发布版本体系。

## 五、本轮边界

- 未启动 F-4c；未进入 G 类最终销账；未重开 F-4a / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2。
- 缤纷云 S3 继续暂停；Cloudreve / WebDAV 继续冻结；UV-10 生产可信链未解除前生产写继续 fail-closed。
- 保留 main 基线 `667f147`，未合并 main；待 ChatGPT 独立复核，复核通过前不宣布 F 阶段或 NCM2.0 验收通过。
