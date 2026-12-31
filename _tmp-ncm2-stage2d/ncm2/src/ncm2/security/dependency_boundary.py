"""模块依赖边界静态检查（批次 D-α / R1）。

蓝图批次 D 要求：业务服务 / 任务处理器只依赖统一执行入口接口（``ProtectedEntry``），
不得直接 import / 实例化受保护适配器（``ProtectedAdapter`` 及其 concrete 实现）。
本模块用 AST 静态扫描生产源码的 import 关系，不执行被扫描模块；发现违规依赖或
扫描不完整（读取 / 解码 / 解析失败）即在自动化测试中失败，并给出具体文件、
行号与导入目标。

边界口径（与 ``security/entry.py`` 契约常量一致，不另造平行规则）：

- 允许：业务消费层 ──► 执行入口接口 / 许可 / 授权 / 闸门 / 审计 / 结果 / 脱敏等
  安全侧服务与契约。
- 禁止：业务消费层 ──► 直接导入受保护副作用适配器（类或其子模块）。
- 允许：装配层（``security``）──► 适配器（执行入口内部装配持有）。
- 允许：适配器 / 支撑实现层（``core``）、数据访问层（``db``）内部相互依赖。

受保护适配器清单（concrete 类 + 契约 Protocol）：

| 类名 | 模块 FQN | 角色 |
| --- | --- | --- |
| ``LocalFileGateway`` | ``ncm2.core.local_gateway`` | 本地文件读写 / 删除 / 替换适配器 |
| ``ArchiveStorage`` | ``ncm2.core.archive_storage`` | 归档暂存 / 回读 / 校验 / 安全替换适配器 |
| ``MetadataGateway`` | ``ncm2.core.metadata_gateway`` | 隔离库元数据写适配器 |
| ``ProtectedAdapter`` | ``ncm2.security.entry`` | 适配器契约 Protocol |

``HashService`` / ``PathGuard`` / ``BackupStorage`` 等为只读计算或支撑组件，不是
写 / 删 / 替换副作用适配器，不在本禁止清单内；规则边界以 ``entry.py`` 契约为准。

R1 口径：
- 受保护类名必须与登记的所属模块 FQN **同时匹配**才判违规；其他无关模块恰好导出
  同名符号不误报。
- 除类导入外，父包子模块导入（``from ncm2.core import archive_storage``）一并拦截。
- 文件读取 / 解码 / AST 解析失败属于扫描错误，**不得**视为零违规通过。
"""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

PACKAGE_ROOT = "ncm2"

#: 受保护适配器类名 → 所属模块 FQN（唯一事实来源，与 entry.py 契约对照登记）。
PROTECTED_ADAPTER_CLASSES: dict[str, str] = {
    "LocalFileGateway": f"{PACKAGE_ROOT}.core.local_gateway",
    "ArchiveStorage": f"{PACKAGE_ROOT}.core.archive_storage",
    "MetadataGateway": f"{PACKAGE_ROOT}.core.metadata_gateway",
    "ProtectedAdapter": f"{PACKAGE_ROOT}.security.entry",
}

#: 受保护适配器模块 FQN 集合（裸 ``import 模块`` 整模块绑定即违规）。
PROTECTED_ADAPTER_MODULES: frozenset[str] = frozenset(
    PROTECTED_ADAPTER_CLASSES.values()
)

#: 受保护模块叶子名 → 模块 FQN（父包子模块导入 ``from <pkg> import <leaf>`` 拦截）。
PROTECTED_MODULE_LEAVES: dict[str, str] = {
    fqn.rsplit(".", 1)[-1]: fqn for fqn in PROTECTED_ADAPTER_MODULES
}

#: 豁免层包（相对 ``ncm2`` 顶层）：装配层、实现层、数据访问层不按业务消费层约束。
EXEMPT_PACKAGES: frozenset[str] = frozenset({"security", "core", "db"})


@dataclass(frozen=True)
class BoundaryViolation:
    """一条违规依赖记录。

    Attributes
    ----------
    file:
        被扫描文件相对包根的路径（POSIX 写法）。
    line:
        import 语句行号（AST 节点 lineno）。
    module:
        解析后的导入模块 FQN。
    name:
        导入的受保护类名 / 子模块名；``"*"`` 表示星号导入。
    alias:
        ``as`` 别名；无别名为 ``None``。
    kind:
        ``"import"``（``import a.b``）或 ``"from"``（``from a import b``）。
    reason:
        违规说明。
    """

    file: str
    line: int
    module: str
    name: str
    alias: Optional[str]
    kind: str
    reason: str

    def report(self) -> str:
        """人类可读违规报告行（含文件 / 行号 / 导入目标）。"""
        target = f"{self.module}.{self.name}"
        if self.alias:
            target += f" as {self.alias}"
        return f"{self.file}:{self.line}: {self.reason} -> {target}"


@dataclass(frozen=True)
class ScanError:
    """单文件扫描失败记录（读取 / 解码 / 解析）。

    Attributes
    ----------
    file:
        被扫描文件相对包根的路径（POSIX 写法）。
    error_type:
        ``read_error`` / ``decode_error`` / ``parse_error`` / ``scan_error``。
    message:
        错误类型与原因摘要。
    """

    file: str
    error_type: str
    message: str

    def report(self) -> str:
        return f"{self.file}: [{self.error_type}] {self.message}"


@dataclass(frozen=True)
class ScanResult:
    """一次扫描的汇总结果：违规清单 + 扫描错误清单。

    只要 ``errors`` 非空，即视为扫描不完整，强制检查入口必须失败，不得按零违规通过。
    """

    violations: tuple[BoundaryViolation, ...] = field(default_factory=tuple)
    errors: tuple[ScanError, ...] = field(default_factory=tuple)

    def ok(self) -> bool:
        return not self.violations and not self.errors

    def report_lines(self) -> list[str]:
        lines: list[str] = []
        if self.violations:
            lines.append("业务消费层存在受保护适配器直依赖违规：")
            lines.extend(f"- {v.report()}" for v in self.violations)
        if self.errors:
            lines.append("以下文件扫描失败（扫描不完整，不得视为通过）：")
            lines.extend(f"- {e.report()}" for e in self.errors)
        return lines


def _package_of_file(rel_parts: Sequence[str]) -> str:
    """由相对包根的路径段推导所属包 FQN（补 ``ncm2`` 根前缀）。"""
    if not rel_parts:
        return PACKAGE_ROOT
    return ".".join((PACKAGE_ROOT, *rel_parts))


def _is_consumer_layer(package: str) -> bool:
    """判断该包是否属于受边界约束的业务消费层。

    豁免层（security / core / db）返回 False；其余（library / tasks / cloud /
    rules / ui / 顶层 context/config 等）返回 True。
    """
    parts = package.split(".")
    if len(parts) <= 1:
        return True  # 包根下的顶层模块（如 ncm2.context）属消费层
    top = parts[1]
    return top not in EXEMPT_PACKAGES


def _resolve_module(source_package: str, level: int, module: str) -> str:
    """解析 from-import 的模块 FQN（绝对 / 相对 / 别名均可处理）。"""
    if level <= 0:
        return module if module else source_package
    parts = source_package.split(".")
    # level=1 表示当前包；回退 parts[:-1] 后再接 module。
    base = parts[: max(0, len(parts) - (level - 1))]
    joined = base + ([module] if module else [])
    return ".".join(p for p in joined if p)


def _relative_path(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _class_match(alias_name: str, module: str) -> bool:
    """类名与登记所属模块 FQN 同时匹配才判违规。"""
    registered = PROTECTED_ADAPTER_CLASSES.get(alias_name)
    return registered is not None and registered == module


def _submodule_match(alias_name: str, module: str) -> bool:
    """父包子模块导入匹配：``from <pkg> import <protected_leaf>``。"""
    fqn = PROTECTED_MODULE_LEAVES.get(alias_name)
    if fqn is None:
        return False
    parent = fqn.rsplit(".", 1)[0]
    return module == parent


def _classify_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, UnicodeDecodeError):
        return "decode_error", f"文件编码非 UTF-8 / 解码失败：{exc}"
    if isinstance(exc, SyntaxError):
        return "parse_error", f"AST 解析失败：{exc.msg}（line {exc.lineno}）"
    if isinstance(exc, OSError):
        return "read_error", f"文件读取失败：{exc.__class__.__name__}: {exc}"
    return "scan_error", f"未预期扫描异常：{exc.__class__.__name__}: {exc}"


def scan_file(
    path: Path,
    *,
    root: Optional[Path] = None,
    source_package: Optional[str] = None,
) -> ScanResult:
    """扫描单个 Python 文件（AST，不执行模块）。

    读取 / 解码 / 解析失败时返回带 ``ScanError`` 的结果，不抛出、不静默放行。

    Parameters
    ----------
    path:
        文件路径。
    root:
        包根目录；用于相对路径展示。缺省取文件父目录推导。
    source_package:
        显式指定所属包 FQN（单元测试用）；缺省由文件相对 ``root`` 的路径推导。
    """
    root = root if root is not None else path.parent
    rel = Path(_relative_path(path, root))
    rel_path = rel.as_posix()
    dir_parts = [p for p in rel.parent.parts if p not in (".", "")]
    package = source_package or _package_of_file(dir_parts)
    is_consumer = _is_consumer_layer(package)

    try:
        source_text = path.read_text(encoding="utf-8")
        tree = ast.parse(source_text, filename=str(path))
    except Exception as exc:  # noqa: BLE001 - 任何读取 / 解码 / 解析失败都须 fail-closed
        error_type, message = _classify_error(exc)
        return ScanResult(errors=(ScanError(file=rel_path, error_type=error_type, message=message),))

    if not is_consumer:
        # 豁免层不产出违规，但仍须读取 / 解析成功，错误同样计入扫描失败。
        return ScanResult()

    violations: list[BoundaryViolation] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                fqn = alias.name
                if fqn in PROTECTED_ADAPTER_MODULES:
                    violations.append(BoundaryViolation(
                        file=rel_path, line=node.lineno, module=fqn,
                        name=fqn.rsplit(".", 1)[-1], alias=alias.asname, kind="import",
                        reason="业务消费层禁止直接导入受保护适配器模块",
                    ))
        elif isinstance(node, ast.ImportFrom):
            module = _resolve_module(package, node.level, node.module or "")
            for alias in node.names:
                if alias.name == "*":
                    if module in PROTECTED_ADAPTER_MODULES:
                        violations.append(BoundaryViolation(
                            file=rel_path, line=node.lineno, module=module,
                            name="*", alias=None, kind="from",
                            reason="业务消费层禁止星号导入受保护适配器模块",
                        ))
                    continue
                if _class_match(alias.name, module):
                    violations.append(BoundaryViolation(
                        file=rel_path, line=node.lineno, module=module,
                        name=alias.name, alias=alias.asname, kind="from",
                        reason="业务消费层禁止直接依赖受保护适配器类",
                    ))
                elif _submodule_match(alias.name, module):
                    violations.append(BoundaryViolation(
                        file=rel_path, line=node.lineno, module=module,
                        name=alias.name, alias=alias.asname, kind="from",
                        reason="业务消费层禁止父包导入受保护适配器子模块",
                    ))
    return ScanResult(violations=tuple(violations))


def _check_scan_root(root: Path) -> Optional[ScanError]:
    """校验扫描根存在、是目录且可枚举；正常返回 None，否则返回首个扫描错误。

    根目录缺失 / 非目录 / 不可访问都属于扫描不完整，必须 fail-closed，
    不得把空遍历当作零违规通过。
    """
    if not root.exists():
        return ScanError(
            file=root.as_posix(),
            error_type="read_error",
            message=f"扫描根目录不存在：{root}",
        )
    if not root.is_dir():
        return ScanError(
            file=root.as_posix(),
            error_type="read_error",
            message=f"扫描根路径不是目录：{root}",
        )
    try:
        entries = root.iterdir()
        for _ in entries:
            break
    except PermissionError as exc:
        return ScanError(
            file=root.as_posix(),
            error_type="read_error",
            message=f"扫描根目录不可访问：{exc.__class__.__name__}: {exc}",
        )
    except OSError as exc:
        error_type, message = _classify_error(exc)
        return ScanError(
            file=root.as_posix(),
            error_type=error_type,
            message=f"扫描根目录枚举失败：{message}",
        )
    return None


def _iter_py_files(root: Path) -> tuple[list[Path], list[ScanError]]:
    """递归收集生产 ``.py`` 文件，逐目录捕获 OSError。

    不使用 ``Path.rglob``：其递归过程会静默吞掉子目录 PermissionError 等 OSError。
    这里用 ``os.scandir`` 逐目录枚举，任意子目录枚举失败都计入错误并继续扫描其余可读目录。
    不跟随目录符号链接（``follow_symlinks=False``），与既有 symlink 逃逸口径一致。
    """
    paths: list[Path] = []
    errors: list[ScanError] = []
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            error_type, message = _classify_error(exc)
            errors.append(ScanError(
                file=_relative_path(current, root), error_type=error_type,
                message=f"子目录枚举失败：{message}",
            ))
            continue
        for entry in entries:
            try:
                entry_path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry_path)
                elif entry.is_file(follow_symlinks=False) and entry.name.endswith(".py"):
                    if "__pycache__" not in entry_path.parts:
                        paths.append(entry_path)
            except OSError as exc:
                error_type, message = _classify_error(exc)
                errors.append(ScanError(
                    file=_relative_path(entry_path, root), error_type=error_type,
                    message=f"条目枚举失败：{message}",
                ))
    return sorted(paths), errors


def scan_tree(root: Path) -> ScanResult:
    """递归扫描包根下全部生产 ``.py`` 文件（不含 ``__pycache__``）。

    汇总所有文件的违规与扫描错误；仅扫描传入的生产源码根，测试目录不在该根内。
    根目录缺失 / 非目录 / 不可访问，或任一子目录枚举、单文件扫描过程抛错时，计入
    扫描错误，``ok()`` 必须为 False，不得按零违规通过。
    """
    root = Path(root)
    violations: list[BoundaryViolation] = []
    errors: list[ScanError] = []

    root_problem = _check_scan_root(root)
    if root_problem is not None:
        return ScanResult(errors=(root_problem,))

    paths, enum_errors = _iter_py_files(root)
    errors.extend(enum_errors)

    for path in paths:
        try:
            result = scan_file(path, root=root)
        except Exception as exc:  # noqa: BLE001 - 单文件未预期异常不得吞成通过
            error_type, message = _classify_error(exc)
            errors.append(ScanError(
                file=_relative_path(path, root), error_type=error_type,
                message=f"扫描未预期异常：{message}",
            ))
            continue
        violations.extend(result.violations)
        errors.extend(result.errors)
    return ScanResult(violations=tuple(violations), errors=tuple(errors))


def assert_no_violations(result: ScanResult) -> None:
    """强制检查入口：存在违规或扫描错误即抛 AssertionError，逐条报告。"""
    if result.ok():
        return
    raise AssertionError("\n".join(result.report_lines()))
