"""批次 D-α：模块依赖边界静态检查测试。

覆盖：
1. 业务层直接 import 受保护适配器 → 检查失败；
2. 业务层 from 受保护适配器 import → 检查失败；
3. 别名导入仍能识别违规；
4. 相对导入形式仍能识别违规；
5. 经 ProtectedEntry 的合法依赖通过；
6. 安全装配内部合法依赖不误报；
7. 测试目录与明确允许的实现内部不被错误扫描；
8. 违规报告包含文件路径、行号、导入目标；
9. 真实生产源码全量扫描通过。

扫描方式为 AST 静态分析，不执行被扫描模块；合成片段仅用于证明检测能力，
真实生产源码扫描单独由 ``test_real_production_tree_scan_passes`` 覆盖。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.security.dependency_boundary import (
    BoundaryViolation,
    PROTECTED_ADAPTER_CLASSES,
    scan_file,
    scan_tree,
)

HERE = Path(__file__).resolve().parent
PRODUCTION_ROOT = HERE.parent / "src" / "ncm2"


def _write(root: Path, rel: str, code: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code, encoding="utf-8")
    return p


def _consumer(root: Path, rel: str, code: str) -> Path:
    return _write(root, rel, code)


# 1. 业务层直接 import 受保护适配器模块 → 违规
def test_direct_import_adapter_module_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(root, "library/service.py", "import ncm2.core.archive_storage\n")

    violations = scan_file(f, root=root)
    assert len(violations) == 1
    v = violations[0]
    assert v.kind == "import"
    assert v.module == "ncm2.core.archive_storage"
    assert v.name == "archive_storage"
    assert v.alias is None


# 2. 业务层 from 受保护适配器 import → 违规
def test_from_import_adapter_class_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "library/service.py",
        "from ncm2.core.local_gateway import LocalFileGateway\n",
    )

    violations = scan_file(f, root=root)
    assert len(violations) == 1
    v = violations[0]
    assert v.kind == "from"
    assert v.module == "ncm2.core.local_gateway"
    assert v.name == "LocalFileGateway"
    assert v.alias is None


# 2b. 业务层直接依赖适配器契约 Protocol ProtectedAdapter → 违规
def test_protected_adapter_protocol_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "library/service.py",
        "from ncm2.security.entry import ProtectedAdapter\n",
    )

    violations = scan_file(f, root=root)
    assert len(violations) == 1
    assert violations[0].name == "ProtectedAdapter"


# 3. 别名导入仍能识别违规，并记录别名
def test_aliased_import_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "cloud/upload.py",
        "from ncm2.core.metadata_gateway import MetadataGateway as MetadataGw\n",
    )

    violations = scan_file(f, root=root)
    assert len(violations) == 1
    v = violations[0]
    assert v.name == "MetadataGateway"
    assert v.alias == "MetadataGw"
    assert "MetadataGw" in v.report()


# 4. 相对导入形式仍能识别违规并正确解析 FQN
def test_relative_import_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "tasks/handler.py",
        "from ..core.local_gateway import LocalFileGateway\n",
    )

    violations = scan_file(f, root=root, source_package="ncm2.tasks")
    assert len(violations) == 1
    v = violations[0]
    assert v.module == "ncm2.core.local_gateway"
    assert v.name == "LocalFileGateway"


# 5. 经执行入口接口（ProtectedEntry）的合法依赖通过
def test_entry_interface_dependency_allowed(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "library/service.py",
        "from ncm2.security.entry import ProtectedEntry\n",
    )

    assert scan_file(f, root=root) == []


# 5b. 安全侧许可 / 授权 / 结果等非适配器依赖不误报
def test_security_support_dependencies_allowed(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "rules/service.py",
        "from ncm2.security import Permit, GrantService, OperationKind\n",
    )

    assert scan_file(f, root=root) == []


# 6. 安全装配内部（security 层）合法依赖适配器不误报
def test_assembly_internal_dependency_not_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _write(
        root, "security/entry_point.py",
        "from ..core.archive_storage import ArchiveStorage\n"
        "from ..core.local_gateway import LocalFileGateway\n",
    )

    assert scan_file(f, root=root) == []


# 7. 测试目录在生产源码根之外不被扫描；实现层（core）内部依赖不误报
def test_tests_dir_and_exempt_impl_not_scanned(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    # 生产根内：实现层相互引用，豁免
    _write(
        root, "core/archive_storage.py",
        "from .local_gateway import LocalFileGateway\n",
    )
    # 生产根内：消费层合法
    _write(root, "library/service.py", "from ncm2.security.entry import ProtectedEntry\n")

    # 生产根之外：测试目录即便出现违规导入，扫描器也不会下降到该目录
    sibling_tests = tmp_path / "tests"
    _write(
        sibling_tests, "test_leak.py",
        "from ncm2.core.local_gateway import LocalFileGateway\n",
    )

    violations = scan_tree(root)
    assert violations == []


# 8. 违规报告包含文件路径、行号、导入目标
def test_report_contains_file_line_target(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "library/service.py",
        "from ncm2.core.archive_storage import ArchiveStorage  # 触发点\n",
    )

    violations = scan_file(f, root=root)
    assert len(violations) == 1
    v = violations[0]
    report = v.report()
    assert "library/service.py" in report
    assert str(v.line) in report
    assert "ncm2.core.archive_storage.ArchiveStorage" in report
    assert isinstance(v, BoundaryViolation)


# 9. 真实生产源码全量扫描通过（扫描真实文件，非人工构造字符串）
def test_real_production_tree_scan_passes() -> None:
    assert PRODUCTION_ROOT.exists(), f"生产源码根不存在: {PRODUCTION_ROOT}"
    violations = scan_tree(PRODUCTION_ROOT)
    assert violations == [], "\n".join(v.report() for v in violations)


# 契约常量与扫描器禁止集保持一致：禁止类名均登记在受保护适配器清单
def test_protected_classes_registered() -> None:
    assert {"LocalFileGateway", "ArchiveStorage", "MetadataGateway",
            "ProtectedAdapter"} == set(PROTECTED_ADAPTER_CLASSES)
