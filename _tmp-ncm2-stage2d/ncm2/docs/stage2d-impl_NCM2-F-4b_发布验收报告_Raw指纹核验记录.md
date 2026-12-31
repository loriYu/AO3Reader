# NCM2.0 F-4b 发布验收报告 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `b295ad92e53766e22499fd3703aabb0dbf36b72e`（= `origin/main`，F-5c R1 Raw 留证提交；开工前平齐）。
- 本批功能提交：`a114e689c418c77e65cd49b21b57ff939ccaff4f`（main，已 push；`git push origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 / Git blob SHA / 行数）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 改动范围：仅 `docs/`；`src/ncm2/`、`tests/` 零改动（`git diff --stat HEAD src/ tests/` 为空）；未连接真实云端，未操作正式数据库或正式资料。

## 一、交付报告文件指纹（提交 `a114e68`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4b_发布验收报告_隔离开发阶段汇总.md` | 200 | 17347 | 17347 | 117 | `647840cc8f6fd3fca6896ac81ae3b517bcaa4299f7a65f1f4662f1156fd24c1e` | `cddb7fb6fb1b4caf019478f0197d2c9c9e74ce68` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `a114e68`）：
`https://raw.githubusercontent.com/loriYu/AO3Reader/a114e689c418c77e65cd49b21b57ff939ccaff4f/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4b_%E5%8F%91%E5%B8%83%E9%AA%8C%E6%94%B6%E6%8A%A5%E5%91%8A_%E9%9A%94%E7%A6%BB%E5%BC%80%E5%8F%91%E9%98%B6%E6%AE%B5%E6%B1%87%E6%80%BB.md`

## 二、隔离测试基线读数（功能提交前基线 `b295ad9`，隔离环境）

| 项 | 读数 |
| --- | --- |
| 全量 | **2540 passed / 17 skipped / 0 failed**（653.04s，退出码 0） |
| skipped 性质 | 既有 Windows-only / Linux-only 平台分支，非失败 |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen；非 root；无 Windows 实机；未连真实后端 |
| 读数口径 | 隔离 SQLite + tmp_path 虚构资料 + Mock/内存替身传输层；不代表真实后端 / 真实介质 / 生产验收 |

## 三、报告结论与证据可追溯关系

- 报告 §3 索引：基线 SHA → 功能 / 留证提交 SHA → 测试文件（用例数）→ `docs/` 对应验收台账。
- 报告 §4：矩阵 10 逐项三档裁定（已通过 / 隔离完成·真实环境待验证 / 尚未完成或阻断）。
- 报告 §5：环境挂账项逐项保留（UV-1/2/3/4/5/6/7/8/10、OI-4/5/6b、D-WIN 1C-R1、格式安全），不销账。
- 报告 §6：F-4c 尚未完成；`SCHEMA_VERSION="18"` 为数据库结构版本，不是程序发布版本体系。

## 四、本轮边界

- 未启动 F-4c；未进入 G 类最终销账；未重开 F-4a / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2。
- 缤纷云 S3 继续暂停；Cloudreve / WebDAV 继续冻结；UV-10 生产可信链未解除前生产写继续 fail-closed。
- 待 ChatGPT 独立复核；复核通过前不宣布 F 阶段或 NCM2.0 验收通过。
