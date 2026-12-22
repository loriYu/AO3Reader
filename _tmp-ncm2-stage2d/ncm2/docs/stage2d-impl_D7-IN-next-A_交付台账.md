# NCM 2.0 · D7 IN-next-A 交付台账（候选 / 免查重对建模 · 章节扫描只读线索 · 平台别名与元数据归一）

> 状态：**待 ChatGPT 独立复核，未自行宣布验收通过**。本批属 D7 阶段本地入库后续开发，不是新阶段；未进入版本留痕 / 异常核查 / 云端任务。
> 性质声明：本批代号 **IN-next-A** 为内部开发代号；仓库内不存在原始计划规定的「IN-3」编号，不得宣称为原计划既定 IN-3。原始出处为实施顺序**批次 B（本地整理与元数据写回，02/09）**专题 G2 / G3 / G4，见核定稿 `stage2d-impl_D7-IN-next_原计划核定与候选任务书.md` 第 25、73–74、84、103–105 行。

## 一、提交链

### 源码 / 测试提交（一笔）
- 完整 SHA：`0216cb1038b96175e6c6c3359c6f3f30a63f2153`
- 父 SHA：`ea4684055fb0e6b9d3804832ead6ea5beeadae79`
- 标题：`feat(ncm2-stage2d-d7): IN-next-A 候选/免查重对建模、章节扫描只读线索、平台别名与元数据归一（隔离库·待独立复核，未验收）`
- 文件数：**10 文件**（8 改 + 2 新增）；diff **+1029 / −21**（numstat 口径）
- 远端：`origin/main` 已对齐该 SHA（`git ls-remote origin main` = `0216cb1…`）

| 源码 / 测试文件 | 增 | 删 |
|---|---:|---:|
| `src/ncm2/db/database.py`（SCHEMA_VERSION 8→9） | 1 | 1 |
| `src/ncm2/library/orm.py`（candidates / book_distinct_pairs 两表 + 状态常量） | 85 | 1 |
| `src/ncm2/library/ingest/dedupe.py`（免查重对排除 + basis + 自身跳过） | 62 | 8 |
| `src/ncm2/library/ingest/completion.py`（analyze_chapters 章节结构识别 + 五档信号） | 202 | 6 |
| `src/ncm2/library/ingest/normalize.py`（**新增**：平台别名 + 标题 / 作者归一） | 84 | 0 |
| `src/ncm2/library/ingest/metadata.py`（接入归一，原始值保留） | 8 | 0 |
| `src/ncm2/library/ingest/models.py`（ExtractedMeta / IngestItemResult 追加线索字段） | 12 | 0 |
| `src/ncm2/library/ingest/service.py`（候选落库 + 候选 / 免查重对服务接口 + A2 线索接入） | 187 | 2 |
| `tests/test_ingest_innext_a.py`（**新增**：18 例） | 356 | 0 |
| `tests/test_schema_migration.py`（新表唯一约束 / 外键断言纳入迁移范式） | 32 | 3 |

### Raw 链接（固定 SHA，已核验 HTTP 200 + 字节一致）
源码笔 `0216cb1038b96175e6c6c3359c6f3f30a63f2153` 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/0216cb1038b96175e6c6c3359c6f3f30a63f2153/_tmp-ncm2-stage2d/ncm2/`
- `src/ncm2/library/ingest/normalize.py` → 200，3920 字节一致
- `src/ncm2/library/orm.py` → 200，20576 字节一致
测试补充笔 `28bd94f61b4f0c0055ae82cc3fc85290bde33419` 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/28bd94f61b4f0c0055ae82cc3fc85290bde33419/_tmp-ncm2-stage2d/ncm2/`
- `tests/test_ingest_innext_a.py` → 200，15515 字节一致（18 例）

> 台账 / 日志为本笔之后的独立提交，SHA 见本台账末尾「交付提交」。

## 二、本批纳入范围（A1 / A2 / A3）

### A1 查重候选与免查重对建模
- 新增隔离库 `candidates`（候选记录：既有 book_id / 新主体 book_id / 归一题名作者 / 判定依据 basis / 状态 / 原因 / 指纹 / 任务号 / 时间）与 `book_distinct_pairs`（无序免查重对：双方 book_id / 状态 / 原因 / 时间 / 撤销留痕）。
- Schema 版本 8→9；迁移正向创建、唯一约束、外键约束、幂等、新旧库表集合一致均有测试。
- 现有哈希查重 / 题名作者候选逻辑接入候选记录；候选幂等不重复插入。
- 服务接口（供后续 UI 调用，本批不新增 UI）：`list_candidates(status)`、`register_distinct(a,b,reason,task_id)`、`resolve_candidate(candidate_id,decision,resolved_by,note)`、`revoke_distinct(pair_id)`。
- 裁定 `different` 建生效排除对；`same` 置确认同书；撤销置 revoked 留痕不物理删；缺书登记拒绝返回空串，不抛异常中断。
- **不自动合并书籍、不自动删除重复文件、不因候选命中覆盖既有资料。**

### A2 完结章节扫描（只产生只读判定线索）
- 在 `detect_completion` 既有签名 / 行为不变前提下，新增 `analyze_chapters(body)`：章节标题 / 目录 / 小节 / 编号识别（中文章节、卷回篇、番外、Chapter N、阿拉伯数字小节），编号重复 / 跳号检测。
- 五档信号：`finished / unfinished / partial / truncated / unknown`；保留无法判断的情况，不强归类；输出可解释原因与证据位置（行号 / 种类 / 原文）。
- 线索进入条目结果（`completion_signal / completion_reason / chapter_count / evidence`），**不回写 `books.completion`**；正式完结状态仍走既有人工确认与写回链路。

### A3 平台别名与元数据归一
- 平台标准名 ↔ 别名反向索引；未命中保留原值并标 `known=False / source=unknown`，**不据题材、作者名、正文风格推断平台**。
- 标题去装饰括号 / 压空白 / 截长；作者复用既有 `clean_author`；原始 `title / author / source_platform` 保留，归一值另存为候选线索。
- 归一结果先作候选线索，**不自动覆盖原始元数据**。

## 三、明确不在本批范围（仍属 D7 后续，未删除 / 未宣称不再需要）

- 版本最小留痕、同版跳过、版本比较定版线索（原始批次 C，G5）。
- 异常数据只读核查清单（G9）。
- 广告 / 引流 / 水印 / 联系方式 / 软广清洗闭环（E4，高风险未准入）。
- 完整五级身份与并发版本锁定（E4）。
- RAR / 7z / tar / gz 外部解压后端（G6，后端未审计，不接入）。
- 云端上传 / 核验 / 补缺 / 删除 / 凭据 Vault（E2 / E3 / E4）。
- 生产可信链接线与真实业务模式权限接入（批次 D）。
- 旧版 UI 页面与导入对话框继承；真实历史库迁移、备份恢复、发布回滚。

## 四、测试结果（实际运行，分组记录通过 / 失败 / 跳过）

### Linux（vm）Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1
| 分组 | 命令范围 | 结果 |
|---|---|---|
| ingest 定向 | pipeline + archive + innext_a + schema_migration + database | **101 passed**, 0 failed, 0 skipped, 1 warning |
| base（排除 Qt / UI / D6-D 七文件独立进程组） | `tests/` 七文件 ignore | **640 passed**, 0 failed, 0 skipped, 1 warning |
| Qt 三路径链 | `test_d5_three_paths_chain.py` | **19 passed** |
| UI | `test_ui_app.py` + `test_ui_b5.py` + `test_ui_preview_consistency.py` | **25 passed** |
| D6-D | 三份 `test_d6_d_*` | **35 passed** |
| 编译 / 导入 | ncm2 全包子模块 importlib 枚举 | **IMPORT_OK 76 modules**，0 失败 |

日志：`stage2d-impl_D7-IN-next-A_{ingest,base,qt,ui,d6d,compile_import}_result.txt`。

### Windows（隔离副本，固定 commit 28bd94f）
- 系统 Windows 11 10.0.22000 SP0 AMD64；Python 3.13.16 MSC v.1944 64bit；pytest 9.2.0；SQLAlchemy 2.1.10；PySide6 未安装。
- `test_ingest_innext_a.py`：**18 passed**
- `test_schema_migration.py` + `test_database.py`：**14 passed**
- `test_ingest_pipeline.py` + `test_ingest_archive.py`：**67 passed, 2 failed**（失败为两个软链夹具用例，WinError 1314 无创建符号链接特权，环境权限限制，非代码回归；逻辑在 Linux 验证），1 warning
- R6 归档定向 10 例（反斜杠 / 穿越 / 绝对路径拒绝、单文件超限、整包累计超限、清理成功 / 失败留痕、临时目录无残留、已解压合规条目不入库、损坏 ZIP + 异常 + 清理失败）：**10 passed**
- 详见 `stage2d-impl_D7-IN-next-A_windows_实测_result.txt`。

### Windows 未覆盖（不得视为 Windows 已验证通过）
- Qt / UI / D6-D 独立进程组、base 全量非 UI 分组：副本未装 PySide6，本轮未在 Windows 运行。
- 软链两类用例受 SeCreateSymbolicLinkPrivilege 限制，需管理员 / 开发者模式环境复跑补记。

## 五、新增 / 修改测试清单

**新增** `tests/test_ingest_innext_a.py`（18 例）：
1. 候选记录落库（既有 / 新主体 book_id、basis、reason、sha、状态、时间）
2. 候选记录幂等不重复
3. 免查重对登记后后续查重排除（含自身跳过）
4. 裁定 different 建排除对 / same 置确认
5. 缺作者题名相同候选（title_only）
6. 同名异书（作者不同）不候选
7. 缺书登记排除对返回空串、不建对
8. 无序对重复登记复用同一 pair_id
9. 撤销排除对留痕不物理删
10. 章节识别计数与证据（行号 / 种类 / 原文）
11. 章节五档信号矩阵（finished / unfinished / partial / truncated / unknown）
12. 扫描线索不回写正式完结字段
13. 短正文 unknown
14. 平台别名矩阵（canonical / alias / unknown / 空）
15. 原始值保留 + 归一值另存
16. 标题 / 作者归一
17. 未知平台不猜
18. 登记途中抛异常：会话回滚，排除对表不留半成品记录

**修改** `tests/test_schema_migration.py`：新两表纳入伪旧库升级 DROP / 重建集合；断言唯一约束（candidates 新主体+既有主体、pairs 双方）与外键到 books；幂等覆盖新表存在。

## 六、安全边界与未触碰项

- 全程隔离库 + 隔离资料目录；未写正式数据库、未操作正式书库；未连小蓝云盘、未恢复 S4、未接触缤纷云；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 新增数据库写入均走隔离库会话既有网关；未新增绕过 `GrantedTaskService` 的生产写入路径；生产可信上下文缺失继续 fail-closed。
- 候选 / 排除对 / 归一结果可撤销；迁移可正向重建与幂等；未自动合并、删除或覆盖原始资料。
- 未修改 D5 / D6 已验收机制；未解除生产可信链 fail-closed；D5 十项挂账、D3 未验证项、D7 UV-1～10 **继续保留，未销账**。

## 七、风险台账与证据边界

| 编号 | 风险 / 边界 | 现状与处置 |
|---|---|---|
| R-A3-1 | 旧版完整标题 / 作者 / 平台词库未对齐：仓库内无旧版规则词库源码 | 本批仅落地最小别名映射与基础归一；完整旧版词库对齐待后续专题，未臆造规则 |
| R-MIG-1 | 无真实降级（回滚）脚本；伪旧库由现行 ORM 建表后 DROP 新表 + 版本改旧值构造 | 正向升级 / 唯一约束 / 外键 / 幂等 / 新旧表集合一致已验证；真实历史 Schema 逐列一致与降级回滚属**未验证 / 设计边界**，沿用既有迁移测试证据边界 |
| R-WIN-1 | Windows 覆盖不全：Qt / UI / D6-D / base 全量未跑；软链夹具受特权限制 | 已在 Windows 日志明确标注，不冒充跨平台通过 |
| R-G2-1 | 题名 FTS / 百万级索引未做；候选对照 UI 未做 | 属 G2 深化与后续 UI 专题；本批仅提供服务接口 |
| R-A3-2 | 别名冲突（一个别名命中多标准名）裁决规则未实现 | 当前标准名优先反向映射；冲突裁决待后续专题 |

## 八、本地与远端状态
- 全部提交已推送；核验时点 `origin/main` = `80f9c1c8e7274d3c7713052b4e3da0c7058fb23d`，本地 HEAD 与远端一致（`git ls-remote origin main` 核验通过）。完整链：`ea46840` → `0216cb1` → `9a012b3` → `b619d6d` → `28bd94f` → `d8484ab` → `4cfb671` → `80f9c1c`。本台账所在最后一笔为纯文档落账笔，其自身 SHA 以远端 `git ls-remote origin main` / `git log origin/main` 为准。
- 工作区已跟踪改动清空；未跟踪项仅 `__pycache__/`、`dev/logs/`（本地调试 / 缓存，不入库）。
- 本台账与日志为独立提交，提交 SHA / 父 SHA / diff 见下方交付提交记录。

## 九、交付提交记录

### 日志笔（7 份 result txt）
- 完整 SHA：`9a012b3200a4102c9665ea1505bd4cacd6fabfbb`
- 父 SHA：`0216cb1038b96175e6c6c3359c6f3f30a63f2153`
- 文件数：**7 文件**；diff **+108 / −0**
- 含：ingest / base / qt / ui / d6d / compile_import / windows 实测 result txt
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/9a012b3200a4102c9665ea1505bd4cacd6fabfbb/_tmp-ncm2-stage2d/ncm2/docs/`

### 测试补充笔
- 完整 SHA：`28bd94f61b4f0c0055ae82cc3fc85290bde33419`
- 父 SHA：`b619d6d9f8fab960f172389df07c273917682e50`
- 文件数：**3 文件**；diff **+24 / −5**（测试文件 +19/0，ingest / base 日志更新）
- 内容：补「登记途中抛异常会话回滚不留半成品」用例，innext_a 增至 18 例；同步刷新 ingest / base 回归日志。

### 台账 / Windows 日志刷新笔
- 完整 SHA：`d8484ab2decbf97c074938187d3fec4f82938fb7`
- 父 SHA：`28bd94f61b4f0c0055ae82cc3fc85290bde33419`
- 文件数：**2 文件**；diff **+26 / −17**（台账 +19/−10，Windows 日志 +7/−7）
- 内容：刷新台账分组计数 / Windows 18 例与固定 SHA、raw 核验口径；同步 Windows 实测日志计数与时长。

### 回填笔（提交链落账）
- 完整 SHA：`4cfb671764c99d97b88c00dcfd3bba0f4be40b6c`
- 父 SHA：`d8484ab2decbf97c074938187d3fec4f82938fb7`
- 文件数：**1 文件**；diff **+6 / −0**（仅台账，落账刷新笔 SHA 与完整链）

### 落账笔（最终链 / 远端 SHA）
- 完整 SHA：`80f9c1c8e7274d3c7713052b4e3da0c7058fb23d`
- 父 SHA：`4cfb671764c99d97b88c00dcfd3bba0f4be40b6c`
- 文件数：**1 文件**；diff **+6 / −2**（仅台账，落账完整链与远端核验时点 SHA）

### 台账笔（本说明）
- 父 SHA：`9a012b3200a4102c9665ea1505bd4cacd6fabfbb`
- 台账笔 SHA：`b619d6d9f8fab960f172389df07c273917682e50`；文件：本交付台账 1 份；diff **+150 / −0**。
- 源码笔见第一节：`0216cb1038b96175e6c6c3359c6f3f30a63f2153`（父 `ea468405…`）。
