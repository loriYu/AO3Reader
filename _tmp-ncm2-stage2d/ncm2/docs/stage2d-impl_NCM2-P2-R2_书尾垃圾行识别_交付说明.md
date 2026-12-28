# NCM2-P2 第二批 · 书尾垃圾行识别纯函数迁入 · 交付说明（R2）

> 开工基线：代码 `9d415e0d0815947904a2ab6e3d6c92abe8ad3517`（P2-R1 最终提交）；R1 台账 `366e78708428e435f20b45e69f400d4cbdd89679`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 状态：本批为 **只读识别纯函数迁入**。只把 NCM1 `completion_scan.is_junk_line` 及其直接依赖迁入 NCM2 既有 `completion_signals` 模块；不删行、不落库、不写文件、不触发清洗落盘。
> 安全边界不变：不接触 NCM1 正式库 / 正式资料目录 / 真实云端；缤纷 S3 继续暂停；不解除授权、审计、PolicyGate、PathGuard、fail-closed；不改变已通过的 B2-a、B2-b/1、B2-b/2 服务层安全行为。

## 一、本批目标与缺口

NCM2 既有 `library/ingest/completion_signals.py` 中已存在一版**保守裁剪**的 `is_junk_line`：只保留本模块 `JUNK_STRONG` / `JUNK_WEAK` / `DECOR` 正则，缺 NCM1 依赖的三条广告判定分支，且 `JUNK_STRONG` 砍掉了 NCM1 大量候选词。本批按 NCM1 固定快照逐项补齐，不删减规则、不改写匹配语义、不用近似规则替代。

### 1.1 迁入的直接依赖（对齐 NCM1 `completion_scan.py`）

| NCM1 来源 | NCM2 落点 | 说明 |
|---|---|---|
| `JUNK_STRONG`（L51–63，`re.I`） | `completion_signals.JUNK_STRONG` | 完整正则逐字迁入，未删减候选词 |
| `JUNK_WEAK`（L65） | `completion_signals.JUNK_WEAK` | 既有，已核对与 N1 一致 |
| `DECOR`（L66） | `completion_signals.DECOR` | 既有，已核对与 N1 一致 |
| `adlexicon.hit_extra_ad(value)` | `rules/adlexicon.hit_extra_ad` | 额外广告词；隔离默认无额外词 / 正则，返回 False |
| `adclean.CODE_SPAN` / `HOMOPHONE_AD` / `INLINE_AD` / `normalize_digits` | `rules/ad_diagnosis` 同名常量 / 函数 | 既有复用件，已与 N1 adclean 快照逐项比对 `pattern` / `flags` 一致 |

### 1.2 判定顺序（与 NCM1 `is_junk_line` L126–141 一致）

1. 空串 / 纯装饰 → 判垃圾行；
2. `JUNK_STRONG.search` 命中 → 判垃圾行；
3. `adlexicon.hit_extra_ad(value)` 命中 → 判垃圾行；
4. `HOMOPHONE_AD.search(normalize_digits(value))` 命中 → 判垃圾行；
5. `CODE_SPAN.search(value)` 或 `INLINE_AD.search(value)` 命中 → 判垃圾行；
6. 行内不超过 40 字且 `JUNK_WEAK.search` 命中 → 判垃圾行。

### 1.3 实现要点

- 顶层引入 `...rules`：已核对 N2 `ad_diagnosis` / `adlexicon` 不反向依赖 `completion_signals`，不存在 N1 那样的循环导入，故无需 N1 函数内延迟导入；N1 延迟导入是为规避其 `adclean` 反向依赖 `completion_scan`，N2 复用件无此成环。
- 纯函数性质：`completion_signals.py` 不含数据库、文件句柄、网络或 Qt 写引用；识别结果只用于既有 `strip_tail_junk` / `classify` 编排，不执行任何删除、写回或归档动作。
- `strip_tail_junk` / `classify` 的编排行为本批未改；恢复后的分支只改变垃圾行识别覆盖面，尾部剥除与档位判定的既有流程保持不变。

## 二、规则覆盖要点（JUNK_STRONG 补回的候选族）

- 站点 / 网址：小说网、笔趣阁、顶点小说、69书吧、www.、`https?://`、`.com/.net/.cn/.org/.cc/.info/.xyz/.top/.me`；
- 引流 / 联系方式：QQ群、qq群、qq_群、公众号、加 v 信、微信、进群、加群、群号、资源群、书友群、交流群；
- 电商 / 营销：优惠券、淘宝、天猫、京东、拼多多、小伙伴、进来一看、欢迎各位、小二等着；
- 版权免责：本作品来自互联网、不做任何负责、不负任何责任、内容版权归作者、免责声明；
- 作者话 / 预告：作者有话说、作者的话、有话说、作者留言、作者闲话、作者碎碎念、明天写番外、番外预告、下章预告、后续预告、番外见、每天更新、去看看；
- 其余站点尾巴：仅供试读、请于24小时、阅读网、首发、最新章节、手机版、整理【、来自本站整理、本站、下载后请、扣扣、加入群、同步追更、☆·、★· 等。

## 三、明确暂缓（沿用任务书边界，本批未做）

- 正文 / 书尾实际删除、清洗落盘；
- 人工裁决 UI、规则词库持久化或编辑 UI；
- 简介回填、标签抽取；
- 命名规范、byline / titleclean 接线；
- L2 本地写回与 L3 云端闭环；
- 高级版本管理、回收站等其他后续批次。

## 四、测试与证据

- 定向 / 全量结果、对照口径、覆盖矩阵见 `_测试记录.txt`；Raw 指纹核验见 `_Raw指纹核验记录.md`。
- 覆盖：N1 快照逐项 `.pattern` / `.flags` / 输出对照；垃圾行正例；章节标题 / 正常正文 / 作者作话反向保护；长句内嵌弱词不误判；空值 / 空白 / 装饰串 / 非 str 异常；连续垃圾行、文件末尾与中间位置；只读不改入参、不碰库 / 文件 / 网络。

## 五、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；本批规则为纯函数，Linux offscreen / 定向与全量结果不冒充 Windows 端到端结论，Windows 待实机环境验收。
