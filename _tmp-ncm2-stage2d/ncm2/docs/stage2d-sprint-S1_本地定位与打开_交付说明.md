# S-1 · 本地资料定位与打开 · 交付说明

> 冲刺盘点基线：`1eea6a2da7f00e8673ced221d67e20536ad3146f`（开工前本地 = `origin/main`，工作区无跟踪改动）。
> 对照基线：NCM1 v0.4.207 固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> 前置盘点：`stage2d-sprint-可试用版本阻塞清单.md`（六目标分类、阻塞项分级、验收标准与批次估算）。
> 状态：本批为冲刺第一个授权范围内可施工批次，停在待 ChatGPT 独立复核。

## 一、本批新增 / 修复的用户可使用功能

详情页新增两个本地只读定位入口：

- **打开原文档**：在系统默认程序中打开当前版本登记的本地文件。
- **打开所在目录**：在系统文件管理器中打开该本地文件所在目录。

路径一律经既有 `PreviewService.local_path` → `PathGuard` 复核，限定在 library / archive / temp 根内；本地缺失、越界、是目录时给明确失败提示，不调用外部程序；**隐私模式下禁用外部打开**，避免绕过界面脱敏暴露本地文件。

## 二、对应替代的 NCM1 真实功能

- NCM1 `pages.py:220 / 2655 / 4994`、`library_widgets.py:1150` 的「打开目录 / 打开原文档」本地分支（`QDesktopServices.openUrl`）。
- 本批只迁移其**本地当前版本文件 / 所在目录**分支；NCM1 的归档条目临时解包打开、云端副本下载打开两个分支不在本批范围（依赖 07 归档解包与 E1 云端链路，后置）。

## 三、源码与测试改动

| 文件 | 改动 |
|---|---|
| `src/ncm2/library/preview_service.py` | 新增只读 `local_path(book_id)`：守卫复核 + 存在性 + 文件类型校验，不可用返回 `None`；抽出内部 `_guarded_file` 复用；不读取正文、不写库、不动文件。 |
| `src/ncm2/ui/pages/detail_page.py` | 顶部栏新增「打开原文档 / 打开所在目录」按钮；按预览服务可用性与隐私模式启用 / 禁用；`_source_path` 统一取路径与失败提示；`_open_source_file` / `_open_source_dir` 经 `QDesktopServices` 打开；缺失 / 越界弹窗提示。 |
| `tests/test_detail_preview_ui.py` | 新增 4 例：服务层守卫现有 / 缺失 / 越界路径；UI 打开文件与所在目录；缺失文件不触发打开；隐私模式禁用外部打开、退出隐私后恢复。 |

## 四、是否形成完整业务闭环

- 闭环性质：**本地只读定位动作闭环**（详情选中 → 守卫复核 → 打开 / 失败兜底），不涉及元数据写回、归档、清洗、云端。
- 不替代：入库生产提交、待整理回写、广告清洗实写、删除工作流、云端副本等闭环（见阻塞清单阻塞 A–F，均未授权启动）。

## 五、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

环境：Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9；`PYTHONPATH=src`，工作目录 `_tmp-ncm2-stage2d/ncm2`。

- **定向**：62 passed（`test_detail_preview_ui` / `test_preview_service` / `test_ui_pending` / `test_library_reader` / `test_ui_library_d82`），见 `…Linux定向_result.txt`。
- **全量**：1723 passed, 2 skipped, 107 warnings, **0 failed**（300.68s），见 `…full_regression.txt`。基线 1719 + 本批新增 4 例；2 skipped 为既有 Windows 专用用例。

### 未验证环境

- Windows / NTFS **未运行**：`QDesktopServices` 在 Windows 上的默认程序关联、路径分隔符、文件锁定未实测；详见 `…windows_未运行记录.txt`。Linux offscreen 结果不替代 Windows 验证。

## 六、安全 / 隐私 / 数据完整性风险

- 不新增写库、删文件、覆盖、归档、清洗或云端动作；路径越界由既有 `PathGuard` fail-closed 拒绝。
- 隐私模式禁用外部打开；预览样例 / 路径仍沿用既有脱敏口径。
- 残余风险：外部默认程序由操作系统决定，本应用不控制其后续行为；归档条目与云端副本打开未接入，对应资料在详情页无法直接打开（给缺失 / 不可用提示）。

## 七、明确边界（本批不做）

- 不解除任何既有 fail-closed 闸门；不接正式库、正式资料目录、真实云端；缤纷 S3 继续暂停。
- 不改 Writer、ORM、Schema、Gateway、Cloud、调度器；不启动 B1 档 2、广告 C2–C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务。
- 归档 ZIP 条目解包打开、EPUB/MOBI/PDF/AZW、云端副本下载打开继续后置。

## 八、当前 HEAD 与推送状态

- 提交父子链、固定 SHA、Raw 逐字节核验见 `stage2d-sprint-S1_本地定位与打开_Raw指纹核验记录.md`；HEAD 与 `origin/main` 一致性在收口笔回填。

## 九、下一批与距离可试用版本

- **最近授权范围内**：可继续补齐低风险只读 / 本地体验（统计卡片穿透、只读导出等），但需对照阻塞清单判断是否缩短试用距离。
- **关键阻塞（需授权后才能开工）**：阻塞 A——生产形态本地入库（新书能进书库），依赖新入库对象授权快照模型 + 挂账①上下文装配；这是试用版真实导入资料的前置。阻塞 B——待整理原因细分 / 完结回写 / 识别归组（B1 档 2）。阻塞 C/D/E——清洗闭环、删除工作流、云端副本与凭据迁移。
- 在阻塞 A 解除前，试用版只能以样例数据演示本地浏览 / 编辑 / 待整理 / 归档 / 诊断 / 本地定位闭环，不能真实导入用户资料。
