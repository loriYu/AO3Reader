# NCM 2.0 · D5-R3 源码改动清单与 diff 说明（待独立复核）

> **口径声明**：本机源码根不是 Git 仓库、没有 D4 基线，本清单只提供文件 / 函数 /
> 行号 / 改动说明，**不是逐行前后对照 diff**。逐行差异待取得 D4 基线与 D5 实际源码后
> 补齐（挂账项 8）。下表行号基于本轮整改后源码现状，供独立复核定位。
> 证据分层：标注「源码证据」的条目已在本轮读取实际源码核对；标注「测试证据」的条目
> 由隔离库真实链路测试断言支撑；未在表内出现的模块本轮未改动。

## 一、生产源码改动

### 1. `src/ncm2/security/entry_point.py`（源码证据）

| 位置 | 符号 | 本轮改动 | 说明 |
| --- | --- | --- | --- |
| L110-117 | `legacy_chain_allowed`（property） | 新增 | 入口明确暴露“是否允许旧当场凭证链兼容”的只读能力，返回 `self._isolated_test`。生产形态 `False`：写 / 副作用必须持持久化绑定并经核验；业务编排层不得仅凭 `binding is None` 推断当前处于隔离测试形态。属性为只读标志，不返回适配器 / 凭证 / 句柄 / 装配实例 |

### 2. `src/ncm2/library/writer.py`（源码证据）

| 位置 | 符号 | 本轮改动 | 说明 |
| --- | --- | --- | --- |
| L184-203 | `apply_edit` 空变更分支 | 重构 | 生产形态（`not _legacy_allowed()`）：`binding is None` 直接拒绝；`binding` 非空先 `verify_grant_only` 只读核验（不占用 ONCE 授权），通过才返回 `changed=False`；伪造 / 撤销 / 过期 / 漂移拒绝零副作用。隔离测试形态保留旧无绑定兼容 |
| L230-237 | `_legacy_allowed()` | 新增 | 统一从入口 `legacy_chain_allowed` 能力读取隔离兼容标志；writer 不凭 `binding is None` 推断形态 |
| `_compatible_permit` | 旧直签分支判断 | 改用 `_legacy_allowed()` | 原 `getattr(self._entry, "_isolated_test", False)` 改为统一能力读取；生产形态无绑定不留当场凭证，由入口 fail-closed |
| L290-295 | `apply_batch` 绑定缺失判定 | 新增 `binding_missing` | `binding is None and not self._legacy_allowed()`；生产形态缺绑定整批拒绝 |
| L321-332 | `apply_batch` 缺绑定闸门 | 新增 | 范围白名单闸门之后、整批占用闸门之前判定；逐条记 `denied` 条目（“生产形态缺少持久化授权绑定：批量写回须经持久化授权核验”），不逐本尝试、不产生写入副作用；空变更 / 写回均不放行 |

## 二、未改动的关键边界（源码证据）

- ONCE 生命周期与 `SUPPORTED_MAX_USES=1` 未改；有效空变更不消费授权，授权保持
  `ISSUED`、`uses_remaining=1`。
- P0 批量授权模型（`_BatchContext` / `begin_batch` / `execute_in_batch` /
  `apply_batch` 整批占用）本轮未重做、未弱化。
- 单条编辑 / 撤销非空变更分发路径（`execute` / `execute_in_batch`）未改。
- 第一轮收口的 UI 编排与 handler 层本轮未改动；批量闸门位于 writer 本身生产执行边界，
  不只依赖 handler 拦截。

## 三、测试改动（测试证据）

| 文件 | 改动 | 用例 |
| --- | --- | --- |
| `tests/test_d5_r3_empty_change_production.py` | 新增 | R3-1 缺绑定拒绝；R3-2 有效绑定空变更不消费；R3-3 伪造拒绝；R3-4 撤销拒绝；R3-5 参数漂移拒绝；R3-6 过期拒绝；R3-7 隔离兼容回归；R3-8 批量缺绑定整批拒绝 |
| `tests/test_entry_point.py` L399-407 | 公开 API 白名单更新 | 纳入只读能力属性 `legacy_chain_allowed`；该属性不暴露适配器 / 凭证 / 句柄 / 装配签票 |

## 四、尚不能独立验证的内容

- 本轮未取得 D4 基线，无法提供本轮改动的逐行前后对照（挂账项 8）。
- 跨进程 / 跨机器分布式调度并发未在本批验证（挂账项 4）。
- 生产形态 UI 异步落定后的界面刷新时序未做长时间交互观察；断言以隔离库真实副作用为准。
- Qt/PySide6 与非 UI 同进程混跑根因未查明（挂账项 7）；三路径链第五份 `EXIT=3`
  原始记录保留，未归类为环境偶发。
