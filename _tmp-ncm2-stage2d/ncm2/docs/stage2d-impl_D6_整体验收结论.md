# NCM 2.0 · D6 整体验收结论（stage2d）

> 验收性质：D6 整体验收材料核对。本轮**不修改生产代码、不新增测试轮次、不进入 D7 编码**；
> 仅汇总四子阶段已批准的固定提交、父子提交关系与验收结论，对照 D6 原定四项范围核对闭环，
> 如实保留 D5 挂账，并厘清测试归档与环境边界口径。
>
> 设计基线：R4 修订稿 `84d51d328b655102a385a333aeec6e4b7fa9a451`（方案文档轮次，非编码提交）。
> 当前冻结基线：main `62180c7a6557fdc0813c906871e8e2babf387dc1`（D6-D 末轮台账 / 日志笔）。
> 本地 HEAD 与 `git ls-remote origin main` 一致；工作区除 `__pycache__/`、`dev/` 未跟踪目录外干净。

## 一、验收结论

**D6 原定四项范围（审计落库与脱敏、模式切换任务分类与留痕、高风险二次确认、UI 三态与隐私显示）
材料核对闭环；四子阶段均已经独立复核批准。D6-D 源码冻结，不再追加整改轮次。**

- 各子阶段独立复核批准结论以复核对话记录为准；仓库内归档的是编码台账、分组复测日志与固定 commit，
  复核报告本身不入库。
- 本轮未连接真实云盘、未写正式数据库、未触碰缤纷云；未执行正式资料迁移 / 上传 / 删除 / 覆盖。
- D5 十项挂账全部保留，不因 D6-D 通过自动销账（见第四节）。
- D6 整体验收通过后，按原定计划进入 D7；本轮不提前实施 D7 编码。

## 二、四子阶段提交链、父子关系与验收结论

> 提交惯例：源码 / 测试一笔、台账 / 日志一笔，父子链首尾相接。下表 SHA 均由 `git rev-parse`
> 与 `git log --format='%H|%P|%s'` 取回，未凭记忆重建。raw 基址：
> `https://raw.githubusercontent.com/loriYu/AO3Reader/<SHA>/_tmp-ncm2-stage2d/ncm2/`。

### 2.1 D6-A 审计事件落库与脱敏

| 轮次 | 类型 | 完整 SHA | 父提交完整 SHA |
| --- | --- | --- | --- |
| 初始源码 / 测试（audit service / intent 生命周期 / mode version 基线） | feat | `388583fa841ee3486645c2a3e243c1dbe48b7459` | `84d51d328b655102a385a333aeec6e4b7fa9a451` |
| R3 定向整改台账（A-1~A-5） | docs | `80247ef04b038c8c7b5d4fad47234f76a25c4348` | `388583fa841ee3486645c2a3e243c1dbe48b7459` |
| R4 定向补充台账（journal 目录 fsync / A-4 五拒绝路径落库 / A-3 口径） | docs | `eaed442cb7e9a9f50ea984c80fc1e1225f58b62a` | `80247ef04b038c8c7b5d4fad47234f76a25c4348` |
| R4 补号台账 | docs | `254243f7c4b104149dd7145a805a9eed1a23614d` | `eaed442cb7e9a9f50ea984c80fc1e1225f58b62a` |
| A-1 收尾台账（目录 fsync 失败上抛 / 逐级父目录同步）· **A 批准基线** | docs | `694392ebec5000d054cd7dc1e1d1eaef35087d2d` | `254243f7c4b104149dd7145a805a9eed1a23614d` |

归档复测（隔离临时库 / 隔离 journal，Linux 隔离环境）：D6-A 定向 **26 passed**；
链路 / 线程批次 **151 passed**；基础非 UI 批次 **332 passed**；Qt 三路径独立进程 **19 passed**。
日志：`docs/stage2d-impl_D6-A_A1收尾_{directed,thread,base,qt3paths}_result.txt`。
验收结论：**独立复核批准**（审计落库、两维分离、补写幂等、脱敏与生产缺审计 fail-closed 闭环）。

### 2.2 D6-B 模式切换活动任务分类、版本栅栏与留痕

| 轮次 | 类型 | 完整 SHA | 父提交完整 SHA |
| --- | --- | --- | --- |
| 首轮 feat（版本栅栏 / 并发竞争 / 恢复三档 / 任务分类 / 切换恢复事件落库） | feat | `14ca2f463162625e49a8a13ae722d3e8ae7ad3b3` | `694392ebec5000d054cd7dc1e1d1eaef35087d2d` |
| 首轮台账 / 日志 | docs | `425f646400dd27adc9dc62270699484206cbee07` | `14ca2f463162625e49a8a13ae722d3e8ae7ad3b3` |
| 定向整改（版本核对 + STARTED 资格登记纳入同一模式锁临界区） | fix | `9e1fd614442748e141a48b8dc6c87c40b5e19ce3` | `425f646400dd27adc9dc62270699484206cbee07` |
| 整改台账 / 日志 | docs | `7a36c3dffd80f9b16930631b2a9b051deb535d8a` | `9e1fd614442748e141a48b8dc6c87c40b5e19ce3` |
| 并发测试补强（场景 A 强握手 + 批次真并发） | test | `bef21a4df806aa4d075338d0a05fa7880a0f4662` | `7a36c3dffd80f9b16930631b2a9b051deb535d8a` |
| 补强台账 / 日志 | docs | `f28b42ac9a0b4747e08c4bbbd906a25bf914c4b1` | `bef21a4df806aa4d075338d0a05fa7880a0f4662` |
| 最终并发证据（锁代理观测真正进入底层 acquire） | test | `b715e6ba6724d2686fd83f3034acd55555cb8d41` | `f28b42ac9a0b4747e08c4bbbd906a25bf914c4b1` |
| 证据台账 / 日志 | docs | `32d78b9edfcbaa5378524a4a3c93f3216b45a0c4` | `b715e6ba6724d2686fd83f3034acd55555cb8d41` |
| 锁竞争信号修正（取锁观测前 clear 历史 Event） | test | `5631705c2e1980c5d11363979ba029b4946d088b` | `32d78b9edfcbaa5378524a4a3c93f3216b45a0c4` |
| 信号修正台账 / 日志 · **B 批准基线** | docs | `6e95d91818ace4aaf08c455e8ec0117c8989030f` | `5631705c2e1980c5d11363979ba029b4946d088b` |

归档复测（最终 signal 轮，隔离环境）：D6-B 定向 **21 passed**；D4/D5/D6 相关 **121 passed**；
全量非 UI **504 passed**；Qt 三路径 **19 passed**；UI 三文件独立进程 **25 passed**（8+5+12 口径）。
日志：`docs/stage2d-impl_D6-B_signal_{directed,thread,base,qt3paths,ui}_result.txt`。
验收结论：**独立复核批准**（版本栅栏、进程内唯一定序线性化、五类桶双向分类、崩溃恢复三档、
MODE_SWITCH / RECHECK_ON_RECOVERY 落库闭环；后三轮生产源码零改动，仅改测试文件）。

### 2.3 D6-C 高风险二次确认与一次性凭证防重放

| 轮次 | 类型 | 完整 SHA | 父提交完整 SHA |
| --- | --- | --- | --- |
| 首轮 feat（二次确认 + 一次性凭证防重放） | feat | `0f9857279d28d2502d810686fb085afb22d1bf34` | `6e95d91818ace4aaf08c455e8ec0117c8989030f` |
| 首轮台账 / 日志 | docs | `184f99ba222565f449f3d57891f12ce03d0027e2` | `0f9857279d28d2502d810686fb085afb22d1bf34` |
| 定向收口（确认闸门按 HOME 模式收窄） | feat | `d82a81ee29eb105eac9af092d2172d40c2bd1f19` | `184f99ba222565f449f3d57891f12ce03d0027e2` |
| 收窄台账 / 日志 | docs | `9518fe65448527a66fd55b91a93a66d652b9545f` | `d82a81ee29eb105eac9af092d2172d40c2bd1f19` |
| 最终安全收口（执行层模式适用性双向重验） | feat | `db05134c5302827239bc525807c0dd3e41e4b430` | `9518fe65448527a66fd55b91a93a66d652b9545f` |
| 重验台账 / 日志 | docs | `3ada50242cece9673583af053f3495e0decdb76b` | `db05134c5302827239bc525807c0dd3e41e4b430` |
| 模式安全边界收口（未知模式 fail-closed + 代际绑定防往返复活） | feat | `d8e4bb8a5315e32102bb09c3aaeda799dc420a70` | `3ada50242cece9673583af053f3495e0decdb76b` |
| 边界台账 / 日志 | docs | `05510ed75fc76840fdbe7c03145a462529263863` | `d8e4bb8a5315e32102bb09c3aaeda799dc420a70` |
| 生产代际接线（编排层接可信 registry 代际，缺来源 fail-closed 拒签） | feat | `dbb82660603143bb86e7a4ff91df369cf4c5a0f3` | `05510ed75fc76840fdbe7c03145a462529263863` |
| 接线核验台账 / 日志 · **C 批准基线** | docs | `7a6210817355ff2595db0b67f784662f9c973970` | `dbb82660603143bb86e7a4ff91df369cf4c5a0f3` |

归档复测（最终生产代际接线核验轮，隔离环境）：D6-C 定向 **48 passed**（confirm 专项 + 工作流代际接线）；
D4/D5/D6 相关 **176 passed**；全量非 UI **552 passed**；Qt 三路径 **19 passed**；
UI 三文件 **8 + 5 + 12 = 25 passed**。
日志：`docs/stage2d-impl_D6-C_生产代际接线核验_{directed,thread,base,qt3paths,ui_app,ui_b5,ui_preview_consistency}_result.txt`。
验收结论：**独立复核批准**（一次性凭证签发 / 身份 / 完整性 / 绑定 / 条件更新原子占用 / 防重放、
HOME+高风险双条件闸门、跨模式 fail-closed、未知模式拒绝、代际防往返复活、生产缺可信来源拒签闭环）。

### 2.4 D6-D UI 三态与隐私显示

| 轮次 | 类型 | 完整 SHA | 父提交完整 SHA |
| --- | --- | --- | --- |
| 首轮 feat（三态 visibility 最小接线 + 隐私显示脱敏） | feat | `992c169cb1d4bd299147643928631d3404899243` | `7a6210817355ff2595db0b67f784662f9c973970` |
| 首轮台账 / 日志 | docs | `7fe4ba582d3c32c4734d9ff69f5c084ba391cd50` | `992c169cb1d4bd299147643928631d3404899243` |
| 第二轮 feat（异常 / 原因旁路收口 + 隐私开关入口） | feat | `65231a56dad7383603e4dc13cfe3f29e9237d51f` | `7fe4ba582d3c32c4734d9ff69f5c084ba391cd50` |
| 旁路台账 / 日志 | docs | `35ac1428c6358105d1cf658392293fd743b3986d` | `65231a56dad7383603e4dc13cfe3f29e9237d51f` |
| 末轮 feat（平台下拉 itemData 保留真实值 + 搜索框密码回显） | feat | `6ccd3ca0ceb0066562b616283580f7545b7a94b5` | `35ac1428c6358105d1cf658392293fd743b3986d` |
| 末轮台账 / 日志 · **D 批准基线 / 当前 HEAD** | docs | `62180c7a6557fdc0813c906871e8e2babf387dc1` | `6ccd3ca0ceb0066562b616283580f7545b7a94b5` |

归档复测（末轮平台搜索脱敏，隔离环境）：D6-D 定向 **35 passed**（首轮 13 + 旁路 15 + 平台 / 搜索 7）；
D4/D5/D6 相关 **176 passed**；全量非 UI **552 passed**；Qt 三路径 **19 passed**；
UI 三文件 **8 + 5 + 12 = 25 passed**；编译 / 导入检查 **IMPORT_OK**。
日志：`docs/stage2d-impl_D6-D_平台搜索脱敏_{directed,thread,base,qt3paths,ui_app,ui_b5,ui_preview_consistency,compile_import}_result.txt`。
验收结论：**独立复核批准（ChatGPT 最终独立复核明确批准）**。

### 2.5 方案文档轮次（非编码，设计基线）

`6159d96583d6c684914fcff256d4ce8e4a46ae31`（D5-R3 归档）→ `c8c6a40c81e1416f20f550408c7c1d7951adc31e`（现状核查）→
`5d56595609f0cc4aef5305922f3d08da1be5c9c7`（R1）→ `c424127430778f8fa7dc7af1c7750e660e530516`（R2）→
`7e967fa8619e6d67de6510eeb4cc508181783508`（R3）→ `84d51d328b655102a385a333aeec6e4b7fa9a451`（R4 定稿）。

## 三、D6 原定四项范围闭环对照

| R4 范围 | 设计依据 | 落地要点（源码事实） | 闭环状态 |
| --- | --- | --- | --- |
| A. 审计事件落库与脱敏 | R4 §9 / §9.1 / §9.3 / T23 | 11 种事件类型；执行前审计三档可靠来源（库可用落库 / 库不可用 journal-outbox 落盘 fsync / 均不可用 `persisted=False` 不伪造）；意图生命周期 begin / started / record / complete / replay 幂等补写；凭据 / 邮箱 / 站点脱敏；业务结果与审计状态两维分别记账；生产缺审计服务 fail-closed 阻断，隔离形态豁免；`audit_intents` 表，SCHEMA_VERSION 6→7 | 闭环 |
| B. 模式切换活动任务分类 | R4 §8.1–8.5 / T17 / T18 / T35 | `ModeRegistry` 进程内模式状态源 + RLock 唯一定序锁 + 版本栅栏；五类桶（RUNNING_CLOUD / QUEUED_CLOUD / ISSUED_EXCEPTION / LOCAL / TERMINAL）双向分类；崩溃恢复三档（未产生 / 已确认成功 / 无法确认）；`MODE_SWITCH` / `RECHECK_ON_RECOVERY` 落库；并发线性化以 Event / Barrier / 锁代理确定性握手证据固定；跨进程 / 跨机器分布式不在本轮 | 闭环 |
| C. 高风险二次确认 | R4 §4 / T22 | `ConfirmService` 一次性凭证：签发身份 / HMAC 完整性 / 状态过期 / 逐项绑定比对 / 数据库条件更新原子占用 / 并发重放至多一次成功；闸门为 HOME + 高风险动作双条件；执行层授权签发模式快照与当前可信上下文双向重验；未知 / 空 / 非法模式 fail-closed；可信代际绑定防 HOME→OFFICE→HOME 往返复活；生产签发链接可信 registry 代际，缺来源 fail-closed 拒签 | 闭环 |
| D. UI 三态 / 脱敏接线 | R4 §2.4 / §8.4 | `PolicyGate` 决策映射入口呈现态（enabled / disabled / hidden / unavailable），上下文缺失 fail-closed；隐私脱敏覆盖标题 / 作者 / 系列 / 标签 / 简介 / 平台 / 任务名 / 变更摘要 / 计数；异常与校验原因旁路经 `error_text` 统一脱敏，关闭态保留诊断；隐私开关刷新已接线页面；平台下拉 `itemData` 保留真实值、文本占位；搜索框密码回显不清空文本；脱敏不改底层数据、查询条件与筛选结果 | 闭环 |

未改动的既有边界（核对确认）：D5 授权模型与 ONCE / max_uses=1 及整批一次性消费；D6-A 审计门禁；
D6-B 版本栅栏；D6-C 确认凭证 / 防重放 / 代际绑定；PolicyGate 策略矩阵；授权 / 凭证表结构与状态机白名单。

## 四、D5 十项挂账保留清单（不销账）

> 以下挂账在 D6 全程保留，**不因 D6-D 通过或 D6 整体验收通过而自动销账**。挂账①为生产统一上下文提供者，
> 仍须如实保留；D6-D 三态 / 脱敏在测试装配中注入闸门验证，生产链路接入待挂账①开放后进行。

1. **生产统一上下文提供者未开放（挂账①）**：`ui/context.py` 固定 `SecurityContext(mode="local", ...)`，
   未创建 / 注入 `ModeRegistry`；`ui/app.py` 构造 `GrantedTaskService` 未传 `mode_registry`，
   未向 `MainWindow` 注入 `PolicyGate` / `PresentationController`。生产真实 HOME/OFFICE 模式来源待开放后接入。
2. **归档取源字节只读凭证业务层直签**（`archive_service.py` L286）；待确认只读性质及无隐藏副作用。
3. **多对象批量授权受 `max_uses=1` 限制**；后续专题处理，不得扩大授权次数绕过一次性授权语义。
4. **跨进程 / 跨机器分布式调度并发**；本轮进程内定序不覆盖跨进程 / 跨机器线性化。
5. **悬挂 `issued` 授权（及凭证）主动回收**；跨进程 / 重启后的失效回收未实现。
6. **`preview_digest` 未按本次重建对象重新计算**。
7. **Qt/PySide6 与非 UI 同进程混跑 abort（EXIT=3）根因未查明**；现有口径为分进程执行，独立技术债务保留。
8. **缺 D4→D5 逐行 diff**；待基线补齐。
9. **writer 空变更早退（B1）**；空变更授权语义边界待专题收口。
10. **其他 batch-metadata 创建路径绕过入口待确认**。

另：远端适配器未开放——`CLOUD_UPLOAD` / `CLOUD_SYNC` / `CLOUD_MOVE` / `CLOUD_DELETE` 在
`ACTION_TO_KIND` 映射 `None`，云端真实远端副作用端到端用例待适配器开放后补。

## 五、测试归档与环境边界口径

### 5.1 执行环境与隔离边界

- 归档复测均在**隔离临时库 / 隔离 journal** 下执行；环境为 vm Linux，Python 3.12.11 / pytest 9.2.0 /
  PySide6 6.12.1 / SQLAlchemy 2.1.9；`QT_QPA_PLATFORM=offscreen`。
- 全程未连接真实云盘、未写正式数据库、未触碰缤纷云；未执行正式资料迁移 / 上传 / 删除 / 覆盖。
- Qt 三路径链（`test_d5_three_paths_chain.py`）与 UI 三文件（`test_ui_app.py` / `test_ui_b5.py` /
  `test_ui_preview_consistency.py`）均**独立进程**执行，未与非 UI 用例混跑。

### 5.2 归档报告口径（重要，避免误读）

- 上表各组 passed 读数来自仓库归档日志，即**本工程在隔离 Linux 环境执行的本地复测记录**；
  独立复核（ChatGPT）核对的是源码、测试与归档证据，**归档测试报告不等于复核方在其本地重跑**。
- Windows 本地全量非 UI 曾出现 7 failed，全部位于 journal 落盘路径：Windows 目录 fd 打开即 EPERM
  （`os.open(dir, O_RDONLY)` 抛 PermissionError），属目录 fsync 平台不支持的已知基线现象；
  归档 Linux 环境目录 fsync 可用，全量全绿。**该 7 项不计为代码缺陷**，也不据此销账挂账项 7。
- 各子阶段既有测试用例全部保留，未通过删减 / 放宽断言让新测试通过；D6-D 首轮 13 项、旁路 15 项、
  末轮 7 项均在归档 `test_d6_d_ui_presentation.py` / `test_d6_d_privacy_leak_closure.py` /
  `test_d6_d_privacy_platform_search.py` 中可溯。

### 5.3 固定 commit 一致性核验

- 本地 HEAD = 远端 main = `62180c7a6557fdc0813c906871e8e2babf387dc1`。
- 抽查固定 commit raw 链接（200）：`6ccd3ca` 的 `src/ncm2/ui/pages/library_page.py`；
  `62180c7` 的 D 阶段台账与末轮定向日志；`694392e` 的 A-1 收尾记录；`7a62108` 的 C 阶段台账，均 HTTP 200。
- 工作区未跟踪项仅 `__pycache__/` 与 `dev/`，未纳入版本跟踪。

## 六、冻结与后续

- D6-D 源码冻结：不再追加修改、不再新增整改轮次；本轮验收不改动生产代码与测试。
- 硬约束保持：不改 D5 授权模型及 ONCE / max_uses=1；不改 D6-A 审计门禁、D6-B 版本栅栏、
  D6-C 凭证 / 防重放 / 代际绑定；不改 PolicyGate 策略；不销账 D5 挂账；不接真实云盘 / 正式库 / 缤纷云；
  不执行正式迁移 / 上传 / 删除 / 覆盖；不扩大为 UI 重构或新增设计阶段。
- 本结论归档后，按原定计划进入 D7；D7 范围以独立任务书为准。
