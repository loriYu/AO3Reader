# NCM2 批次 D-α-R1 · 依赖边界扫描器漏检与失败开放修复 · 交付说明

> 开工基线：NCM2 HEAD `15d5dc485139826863837ba9a4be045080a4da4d`（= `origin/main`，D-α Raw 留证提交；其上功能提交 `ec7e884707c41bec1bf8e54a5b4eeafd1f20c5a9`，`git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 批次归属：D-α 独立复核后的定点修复；只修扫描器漏检与失败开放，不启动 D-β/γ/δ，不顺手扩展 TASK/TTL、多次授权或跨进程能力。

## 一、复核发现的问题（ChatGPT 独立复核）

1. **模块与类名未绑定**：`ImportFrom` 只按 `alias.name` 查 `PROTECTED_ADAPTER_CLASSES`，未同时验证实际导入模块；其他无关模块恰好导出同名符号时存在误报风险。
2. **解析失败失败开放**：`scan_file` 遇 `OSError` / `UnicodeDecodeError` / `SyntaxError` 直接返回空列表，扫描不完整被当成零违规通过。
3. **父包子模块导入漏检**：只识别 `from ncm2.core.archive_storage import ArchiveStorage`，未覆盖 `from ncm2.core import archive_storage` 这类先绑父包子模块、再经模块别名访问受保护模块的形式（含相对导入对应形式）。

## 二、本批修复（最小改动，仅扫描器与测试）

### 1. 模块 + 类名严格绑定

- 新增 `_class_match(alias_name, module)`：类名命中登记清单 **且** 解析后模块 FQN 等于登记所属模块，才判违规；无关模块导出同名符号不误报。
- 登记清单不变：`LocalFileGateway` / `ncm2.core.local_gateway`、`ArchiveStorage` / `ncm2.core.archive_storage`、`MetadataGateway` / `ncm2.core.metadata_gateway`、`ProtectedAdapter` / `ncm2.security.entry`。

### 2. 解析失败 fail-closed

- 新增结构化 `ScanError`（文件 / `error_type` / 原因）与 `ScanResult`（`violations` + `errors`）。
- 文件读取失败（`OSError`）、非法编码（`UnicodeDecodeError`）、语法错误（`SyntaxError`）及未预期异常，全部计入 `errors`，不再返回空违规静默放行；豁免层文件同样读取 / 解析，错误一并计入。
- `scan_tree` 汇总全部文件的违规与扫描错误；`assert_no_violations` 在存在违规 **或** 扫描错误时抛 `AssertionError`，逐条报告文件 / 类型 / 原因。
- `error_type` 分类：`read_error` / `decode_error` / `parse_error` / `scan_error`。

### 3. 父包子模块导入检测

- 新增 `PROTECTED_MODULE_LEAVES`（受保护模块叶子名 → FQN）与 `_submodule_match(alias_name, module)`：识别
  - `from ncm2.core import archive_storage`
  - `from ncm2.core import local_gateway`
  - `from ncm2.core import metadata_gateway`
  - 及别名形式 `from ncm2.core import archive_storage as <别名>`
  - 相对父包形式 `from ..core import archive_storage`（按源包层级 + level 解析到 `ncm2.core`）。
- 星号导入、裸 `import 模块`、类导入、别名、相对导入识别保持不变。

## 三、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/dependency_boundary.py` | 新增 `ScanError` / `ScanResult`；类名-模块严格绑定；父包子模块匹配；读取 / 解码 / 解析失败结构化计入错误并 fail-closed；`scan_tree` 汇总错误；`assert_no_violations` 同时拦违规与错误 |
| `tests/test_d_alpha_dependency_boundary.py` | 原 12 场景保留并适配 `ScanResult`；新增 10 例：无关模块同名类不误报、父包三种子模块（参数化）、父包子模块别名、相对父包子模块、读取失败 / 非法编码 / 语法错误判扫描失败、错误报告字段 |

> 本批未改业务服务、任务处理器、授权模型、许可、执行入口、适配器实现、UI、Schema 与配置；未进入 C 阶段，未动回刷预览与暂存清单定位。

## 四、既有安全机制全部保留

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed。
- 扫描器仅在测试 / CI 期做静态结构核验，不进入运行时执行路径；未新增第三方库，无网络 / 子进程 / 写文件调用。

## 五、测试覆盖（隔离夹具）

**保留的原场景**：直 import 模块、from 导入受保护类、Protocol 直依赖、类别名、相对类导入、入口接口合法、安全侧支撑依赖合法、装配内部合法、实现层互引合法、测试目录外不扫描、报告文件 / 行号 / 目标、真实生产树零违规、禁止类名登记一致。

**R1 新增**：
- 模块 + 类名严格绑定：无关业务模块定义同名 `ArchiveStorage` 并被导入，不误报；
- 父包导入 `archive_storage` / `local_gateway` / `metadata_gateway` 均被拦截（参数化 3 例）；
- 父包子模块别名仍被拦截并记录别名；
- 相对父包导入 `..core import archive_storage` 正确识别为 `ncm2.core`；
- 读取不存在文件 → `read_error`，不视为通过；
- 非法 UTF-8 字节 → `decode_error`，不视为通过；
- 语法错误 → `parse_error`，不视为通过；
- `ScanError.report()` 含文件 / 错误类型 / 原因；
- `assert_no_violations` 在有错误时抛 `AssertionError`。

## 六、安全边界（沿用既有，不可削弱）

- 不连 N1 正式库、正式资料目录或真实云端；不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复 / 清理；缤纷 S3 继续暂停，既有对象不动。
- 不解除挂账①（UV-10）、UV-7 与 Windows 环境门禁；不为批次 D 开工授予 E1–E4 开发或执行许可；不解除生产授权、审计、PathGuard 既有门禁。
- RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported；未改 TASK/TTL、多次 / 多对象授权、跨进程线性化；D-β 撤销 / 变更事件订阅、D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验均未启动。

## 七、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。扫描器为纯 AST 文本解析，无平台相关 API；读取 / 解码 / 解析错误分类为 Python 标准异常语义，Windows 行为差异留待后续实机回归覆盖，Linux offscreen 结果不冒充 Windows 验收。
