# NCM2 批次 A 归档材料 · 审查索引（_tmp-ncm2-stage2a）

## 1. 批次性质

- 阶段：第二阶段批次 A —— 本地只读浏览与新版 UI 基础框架。
- 本地提交：`f34dd42`（分支 `feat/ncm2-base`，父提交 `dbcba68` M6 收尾）。
- 基线：M0–M6 基础层 155 passed / 1 skipped；本批结果 **172 passed / 1 skipped**（新增 17 用例；1 skipped 为符号链接权限自动跳过，与本批无关）。
- 本批为只读浏览：不接云端写入、不上传、不删除/回收站、不归档替换、不迁移正式数据。

## 2. 文件清单与用途

| 路径 | 用途 |
|---|---|
| `main.py` | 桌面入口：`create_application`（离线装配，不进事件循环）与 `main`（exec）分离；`--seed` 仅向隔离库播种样例，默认不播种 |
| `requirements.txt` | 运行依赖清单（SQLAlchemy、PySide6）；云端/凭据/拼音/繁简依赖注释占位，未启用 |
| `stage2a_批次A交付说明.md` | 环境核对、文件清单、核心接口、测试验收对照、真实 GUI 验证、隔离核对、未完成项 |
| `stage2a_pytest_result.txt` | 全量 pytest verbose 原始日志（172 passed / 1 skipped） |
| `src/ncm2/library/` | 只读数据层：models（传输对象/枚举）、orm（books 只读映射）、reader（查询/筛选/排序/统计）、tasks_reader（M6 只读适配）、seed（隔离样例播种） |
| `src/ncm2/ui/` | 界面层：theme（主题/预留暗色与隐私钩子）、app（应用装配）、main_window（导航+堆栈切换）、pages（列表/详情/任务中心） |
| `tests/test_library_reader.py` | 数据层 9 用例：统计/搜索/筛选/排序/详情/空库/只读性/任务往返 |
| `tests/test_ui_app.py` | UI 8 用例：启动/导航/列表搜索/详情返回/任务只读/空库/异常兜底/不改库 |
| `tests/test_context.py` | M0 冒烟用例更新：离线装配应用（不进事件循环） |
| `shots/` | 真实 windows 平台启动截图 4 张：列表全部、搜索命中、详情、任务中心空态 |

## 3. 环境核对结论

- Python 3.13.18（隔离 venv `F:\NCM\rt\venv`）；PySide6 / Qt 6.12.0；SQLAlchemy 2.1.9；pytest 9.2.0。
- 旧版 v0.4.207 同为 PySide6 栈，绑定一致，无 Qt 迁移；未升级全局 Python、未改旧版依赖。
- 最小窗口在 offscreen 与真实 windows 平台均可构造、可见、关闭。

## 4. 隔离与安全口径

- 正式库 `F:\NCM\data\Database\library.db` 本轮前后一致（919183360 字节 / 2026-12-18 15:54:33），未写入。
- 开发隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` 未被播种，仍仅 `schema_meta`；测试与截图均用 `tmp_path` / 临时目录。
- 数据层无 requests/上传/删除/清理/文件副作用调用；UI 唯一按钮为“返回列表”；任务表禁编辑；未绕过 M5b 入口；未重写 M6 调度器。

## 5. 待优化（归后续批次，非本批缺陷）

- 标签 JSON 可读化美化；真实拼音排序键（后续索引专题）；章节/文件/字数/位置关联统计（02 专题）；暗色主题打磨；隐私脱敏完整体系；分页与 FTS（百万级专题）。
