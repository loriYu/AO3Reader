# NCM 2.0 · D7-2 本地入库闭环复核记录（stage2d）

> 子阶段：D7-2（本地入库完整闭环）。前置：D7-1 矩阵 `stage2d-impl_D7-1_现状盘点与验收矩阵.md` 第三节断点清单。
> 口径：仅以当前源码与隔离测试为证据；隔离临时库 / 隔离目录；未连真实云盘、未写正式库。
> 本轮性质：已落地局部闭环复核 + 一致性 / 安全性核查；不实现未落地的导入 / 识别 / 查重 / 清洗 / 完结扫描流水线。

## 一、闭环现状判定

本地入库完整闭环**未贯通**。当前已落地的是两段局部闭环：

1. **本地元数据写回闭环**（隔离库内人工编辑 / 批量 / 预览 / 撤销）；
2. **本地归档留痕闭环**（隔离归档目录内条目留痕 / 校验 / 替换 / 对账）。

从原始文件到台账的导入、解压、格式 / 编码识别、元数据抽取、查重、清洗、完结状态扫描、版本归并业务规则整体缺失，归批次 E4 / 后续专题设计评审，不在 D7-2 隔离复核范围内虚构补齐。

## 二、局部闭环一：元数据写回（源码事实 + 测试复核）

### 2.1 链路与一致性核查

| 环节 | 源码位置 | 核查结论 |
| --- | --- | --- |
| 预览只读 | `library/writer.py::preview_edit` L99–127；`preview_batch` L129–136 | 会话内只读取行 → `_normalize_draft` 白名单过滤 + 校验 + 差异构造；不落库。【源码确认】 |
| 字段白名单 | `library/validation.py::EDITABLE_FIELDS = {title, author, completion, tags, summary, rating}`；`filter_editable` / `validate_field` | 6 个可写字段；`series`/`source_platform` 不可写。适配器侧二次兜底白名单（`core/metadata_gateway.py` L86）。【源码确认】 |
| 编排层乐观锁 | `writer.apply_edit` L172–179：`expected_updated_at` 与当前快照不符即拒绝 | 防预览后被后续修改覆盖。【源码确认】 |
| 适配器事务内二次核验 | `core/metadata_gateway.py::update_book` L94–103：事务内取行再比 `updated_at` 快照 | 编排层到适配器之间的 TOCTOU 在事务内二次兜底。【源码确认】 |
| 快照与记录同事务 | `update_book` L105 before 快照 → 写回 → L124 after 快照 → L125–138 `MetadataOpRecord` 同事务落库 | 记录与真实结果一致；before/after 可回溯撤销。【源码确认】 |
| 空变更早退 | L113–115 无字段变化返回 `changed=False`，不落记录；writer L184–203 生产形态空变更仍须持绑定做只读核验 | 与挂账 9 语义一致；生产缺绑定 fail-closed 拒绝。【源码确认】 |
| 撤销 after 比对 | `metadata_gateway.apply_undo` L157–179：记录存在 / 状态 ok / 未撤销 → 当前行必须仍等于记录 after，否则阻止覆盖 | 撤销不覆盖后续新改动；before 恢复 + 撤销记录同事务落库（L181–208）。【源码确认】 |
| 批量范围闸门 | `writer.apply_batch` L280–374：强制 `scope` 已确认预览白名单；缺失 / 空整体拒绝；不在白名单拒绝；快照过期单独标记失败；生产缺绑定整批拒绝 | 不退回"无快照即按当前快照"旧路径；逐条经入口，单条失败不阻断其余。【源码确认】 |
| 授权链接线 | `writer` 经 `entry` 持久化核验 / 分发；`binding` 由任务提交入口可信重建；`_compatible_permit` 生产形态不进旧直签分支 | 同 D5 持久化链口径。【源码确认】 |

### 2.2 定向测试复核（隔离 Linux，本轮实测）

`test_writer_metadata.py`、`test_writer_batch_scope.py`、`test_writer_batch_task.py`、`test_writer_preview_consistency.py`、`test_d5_r2_empty_change.py`、`test_d5_r3_empty_change_production.py` 纳入全量基线；本轮 writer 定向批次：

- 4 个 writer 专项 + 3 个 archive 专项合并 **74 passed**（8.10s），0 failed。

## 三、局部闭环二：本地归档留痕（源码事实 + 测试复核）

### 3.1 链路与一致性核查

| 环节 | 源码位置 | 核查结论 |
| --- | --- | --- |
| 前置核验 | `archive_service._inspect` L119–152：台账存在 → PathGuard 解析 → 必须在隔离 Library 根内 → 存在 / 非目录 → SHA256 + 大小 | 身份与路径边界先于任何写入。【源码确认】 |
| 版本判定 | L179–191 / L213–222：按 `source_sha256` 与最近 verified 条目分 INITIAL / CHANGED / DUPLICATE | 内容未变化复用既有副本；变化递增版本号并挂 `parent_entry_id`。【源码确认】 |
| 复用副本核验 | L232–267 / `_probe_copy` L444–477：共享副本先核验存在性 + 记录哈希合法 + 实际哈希一致；缺失 / 损坏不记 verified、不静默覆盖 | duplicate 同样核验实际引用副本，不无条件跳过。【源码确认】 |
| 创建式写入 | L304–311：`create_only=True` 经入口下发本地网关；目标已存在即拒绝，不修改原文件 | 服务层不做 exists 预检，存在性检查在受控适配器内同一目标锁范围完成。【源码确认】 |
| 回读校验 | L316–343：副本重算哈希与源哈希比对；不一致 / 回读失败记 `mismatch`，不记成功 | 大小一并落库。【源码确认】 |
| 分阶段留痕 | L347–358 `_stage_pending`：`book_files` 指纹 + pending 条目同事务；L361–367 `_mark_verified` 独立短事务转 verified | 副本已落盘但留痕失败返回 uncertain，不谎报成功；中断停留 pending 交补偿。【源码确认】 |
| verified 状态栅栏 | `_mark_verified` L525–541：仅 pending → verified；非 pending 拒绝改写；条目不存在抛异常 | 终态不被静默改写。【源码确认】 |
| 补偿对账 | `verify_book` L390–410、`reconcile_pending` L412–431：重算哈希，缺失 / 不一致 / 健康如实落库；不删除任何副本 | 身份不可确认的副本保留待人工处置。【源码确认】 |
| 批量 handler | `build_archive_handler` L584–630：ids/source_paths 持久化 params；取消检查；进度更新；单条失败不阻断；注入 `grant_tasks` 后 `resolve_binding` 重建绑定 | 恢复时读原始 params，不重新生成预览 / 快照。【源码确认】 |

### 3.2 定向测试复核

`test_archive.py`、`test_archive_service.py`、`test_archive_task.py` 纳入上节 74 passed 批次，0 failed。

## 四、发现的问题与处置

### 4.1 阻断级缺陷（数据安全 / 授权绕过 / 数据丢失）

**未发现**。两段局部闭环在隔离环境下：乐观锁事务内二次兜底、撤销 after 比对、归档回读校验、pending→verified 状态栅栏、补偿对账、复用副本核验均成立；未定位到不经入口触达适配器写 / 替换的路径。

### 4.2 轻微整洁项（非安全缺陷，不阻断）

- **C-1**：`archive_service._compatible_permit` L110 访问入口私有属性 `self._entry._isolated_test`；`writer` 对应处走公开属性 `legacy_chain_allowed`（`entry_point.py` L133–139 `return self._isolated_test`）。两者当前等价、行为一致；仅口径不统一。
  - 处置：记入 D7-4 代码整洁候选项，生产形态 `isolated_test=False` 下两分支均不放行旧链，不构成绕过。是否收口为公开属性，随门禁评审决定，本轮不改生产代码。

### 4.3 未落地断点（不在本轮补齐，移交后续专题）

导入入口 / 解压 / 编码识别 / 元数据抽取 / 查重 / 清洗 / 完结扫描 / 版本归并规则 / 异常数据分类核查；正文表 `book_contents`、副本台账 `file_locations`、候选 / 免查重对等模型（详见 D7-1 矩阵第三节、第一节）。

## 五、回归与边界

- 本轮 writer / archive 定向 **74 passed**；起点全量基线见 D7-1 矩阵 §1.2（非 UI 587 / Qt 19 / UI 25 / IMPORT_OK）。
- 未连真实云盘、未写正式库、未碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。
- 不删测试、不降断言、不排除测试文件；mock 与隔离用例未写成真实云端验收。

## 六、D7-2 结论

- 已落地两段局部闭环（元数据写回、归档留痕）在隔离环境**一致性与安全性成立**，定向回归全绿；无阻断级缺陷。
- "本地入库完整闭环"作为硬性验收项**尚未达到贯通标准**：主体导入 / 识别 / 查重 / 清洗 / 完结扫描链路缺失，属后续专题；本轮如实披露，不判为通过。
