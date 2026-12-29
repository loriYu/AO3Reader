"""模块依赖边界静态检查（批次 D-α）。

蓝图批次 D 要求：业务服务 / 任务处理器只依赖统一执行入口接口（``ProtectedEntry``），
不得直接 import / 实例化受保护适配器（``ProtectedAdapter`` 及其 concrete 实现）。
本模块用 AST 静态扫描生产源码的 import 关系，不执行被扫描模块，发现违规依赖即在
自动化测试中失败，并给出具体文件、行号与导入目标。

边界口径（与 ``security/entry.py`` 契约常量一致，不另造平行规则）：

- 允许：业务消费层 ──► 执行入口接口 / 许可 / 授权 / 闸门 / 审计 / 结果 / 脱敏等
  安全侧服务与契约。
- 禁止：业务消费层 ──► 直接导入受保护副作用适配器。
- 允许：装配层（``security``）──► 适配器（执行入口内部装配持有）。
- 允许：适配器 / 支撑实现层（``core``）、数据访问层（``db``）内部相互依赖。

受保护适配器清单（concrete 类 + 契约 Protocol）：

| 类名 | 模块 | 角色 |
| --- | --- | --- |
| ``LocalFileGateway`` | ``ncm2.core.local_gateway`` | 本地文件读写 / 删除 / 替换适配器 |
| ``ArchiveStorage`` | ``ncm2.core.archive_storage`` | 归档暂存 / 回读 / 校验 / 安全替换适配器 |
| ``MetadataGateway`` | ``ncm2.core.metadata_gateway`` | 隔离库元数据写适配器 |
| ``ProtectedAdapter`` | ``ncm2.security.entry`` | 适配器契约 Protocol |

``HashService`` / ``PathGuard`` / ``BackupStorage`` 等为只读计算或支撑组件，不是
写 / 删 / 替换副作用适配器，不在本禁止清单内；规则边界以 ``entry.py`` 契约为准。
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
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
        导入的受保护类名；``"*"`` 表示星号导入。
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


def scan_file(
    path: Path,
    *,
    root: Optional[Path] = None,
    source_package: Optional[str] = None,
) -> list[BoundaryViolation]:
    """扫描单个 Python 文件的 import 违规（AST，不执行模块）。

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
    dir_parts = [p for p in rel.parent.parts if p not in (".", "")]
    package = source_package or _package_of_file(dir_parts)
    if not _is_consumer_layer(package):
        return []

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        # 解析失败不属于边界检查职责；交由既有导入 / 编译测试覆盖。
        return []

    violations: list[BoundaryViolation] = []
    rel_path = rel.as_posix()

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
                protected_module = PROTECTED_ADAPTER_CLASSES.get(alias.name)
                if protected_module is not None:
                    violations.append(BoundaryViolation(
                        file=rel_path, line=node.lineno, module=module,
                        name=alias.name, alias=alias.asname, kind="from",
                        reason="业务消费层禁止直接依赖受保护适配器类",
                    ))
    return violations


def scan_tree(root: Path) -> list[BoundaryViolation]:
    """递归扫描包根下全部生产 ``.py`` 文件（不含 ``__pycache__``）。

    仅扫描传入的生产源码根；测试目录不在该根内，天然排除。
    """
    root = Path(root)
    violations: list[BoundaryViolation] = []
    for path in sorted(root.rglob("*.py")):
        if any(part == "__pycache__" for part in path.parts):
            continue
        violations.extend(scan_file(path, root=root))
    return violations


def assert_no_violations(violations: Sequence[BoundaryViolation]) -> None:
    """测试辅助：存在违规即抛 AssertionError，报告逐条文件 / 行号 / 目标。"""
    if not violations:
        return
    lines = ["业务消费层存在受保护适配器直依赖违规："]
    lines.extend(f"- {v.report()}" for v in violations)
    raise AssertionError("\n".join(lines))
