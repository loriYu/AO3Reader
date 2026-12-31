"""批次 D-α / R1：模块依赖边界静态检查测试。

覆盖（保留 D-α 原场景 + R1 复核补强项）：
1. 业务层直接 import 受保护适配器模块 → 检查失败；
2. 业务层 from 受保护适配器 import 受保护类 → 检查失败；
3. 别名导入仍能识别违规；
4. 相对导入形式仍能识别违规；
5. 经 ProtectedEntry 的合法依赖通过；
6. 安全装配内部合法依赖不误报；
7. 测试目录与明确允许的实现内部不被错误扫描；
8. 违规报告包含文件路径、行号、导入目标；
9. 真实生产源码全量扫描通过；
10. R1：模块与类名严格绑定，无关模块同名类不误报；
11. R1：父包导入受保护子模块被拦截（三种核心模块 + 别名 + 相对父包）；
12. R1：文件读取失败 / 非法编码 / 语法错误均判扫描失败，不视为通过。

扫描方式为 AST 静态分析，不执行被扫描模块；合成片段仅用于证明检测能力，
真实生产源码扫描单独由 ``test_real_production_tree_scan_passes`` 覆盖。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.security.dependency_boundary import (
    BoundaryViolation,
    ScanError,
    PROTECTED_ADAPTER_CLASSES,
    assert_no_violations,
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


def _write_bytes(root: Path, rel: str, data: bytes) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _consumer(root: Path, rel: str, code: str) -> Path:
    return _write(root, rel, code)


# 1. 业务层直接 import 受保护适配器模块 → 违规
def test_direct_import_adapter_module_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(root, "library/service.py", "import ncm2.core.archive_storage\n")

    result = scan_file(f, root=root)
    violations = list(result.violations)
    assert result.errors == ()
    assert len(violations) == 1
    v = violations[0]
    assert v.kind == "import"
    assert v.module == "ncm2.core.archive_storage"
    assert v.name == "archive_storage"
    assert v.alias is None


# 2. 业务层 from 受保护适配器 import 受保护类 → 违规（模块 + 类名同时匹配）
def test_from_import_adapter_class_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "library/service.py",
        "from ncm2.core.local_gateway import LocalFileGateway\n",
    )

    result = scan_file(f, root=root)
    violations = list(result.violations)
    assert result.errors == ()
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

    result = scan_file(f, root=root)
    assert [v.name for v in result.violations] == ["ProtectedAdapter"]
    assert result.errors == ()


# 3. 别名导入仍能识别违规，并记录别名
def test_aliased_import_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "cloud/upload.py",
        "from ncm2.core.metadata_gateway import MetadataGateway as MetadataGw\n",
    )

    result = scan_file(f, root=root)
    violations = list(result.violations)
    assert result.errors == ()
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

    result = scan_file(f, root=root, source_package="ncm2.tasks")
    violations = list(result.violations)
    assert result.errors == ()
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

    result = scan_file(f, root=root)
    assert result.ok()


# 5b. 安全侧许可 / 授权 / 结果等非适配器依赖不误报
def test_security_support_dependencies_allowed(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "rules/service.py",
        "from ncm2.security import Permit, GrantService, OperationKind\n",
    )

    result = scan_file(f, root=root)
    assert result.ok()


# 6. 安全装配内部（security 层）合法依赖适配器不误报
def test_assembly_internal_dependency_not_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _write(
        root, "security/entry_point.py",
        "from ..core.archive_storage import ArchiveStorage\n"
        "from ..core.local_gateway import LocalFileGateway\n",
    )

    result = scan_file(f, root=root)
    assert result.ok()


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

    result = scan_tree(root)
    assert result.ok()


# 8. 违规报告包含文件路径、行号、导入目标
def test_report_contains_file_line_target(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "library/service.py",
        "from ncm2.core.archive_storage import ArchiveStorage  # 触发点\n",
    )

    result = scan_file(f, root=root)
    violations = list(result.violations)
    assert result.errors == ()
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
    result = scan_tree(PRODUCTION_ROOT)
    assert result.ok(), "\n".join(result.report_lines())


# 契约常量与扫描器禁止集保持一致：禁止类名均登记在受保护适配器清单
def test_protected_classes_registered() -> None:
    assert {"LocalFileGateway", "ArchiveStorage", "MetadataGateway",
            "ProtectedAdapter"} == set(PROTECTED_ADAPTER_CLASSES)


# R1-10. 模块 + 类名严格绑定：无关模块导出同名类不误报
def test_same_name_class_in_unrelated_module_not_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    # 一个无关业务模块里定义了同名的 ArchiveStorage（仅合成夹具）
    _write(root, "library/other.py", "class ArchiveStorage:\n    pass\n")
    f = _consumer(
        root, "library/service.py",
        "from ncm2.library.other import ArchiveStorage\n",
    )

    result = scan_file(f, root=root)
    assert result.ok()
    assert not any(v.name == "ArchiveStorage" for v in result.violations)


# R1-11. 父包导入受保护子模块被拦截（三种核心模块）
@pytest.mark.parametrize("leaf,fqn", [
    ("archive_storage", "ncm2.core.archive_storage"),
    ("local_gateway", "ncm2.core.local_gateway"),
    ("metadata_gateway", "ncm2.core.metadata_gateway"),
])
def test_parent_package_submodule_flagged(
    tmp_path: Path, leaf: str, fqn: str,
) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(root, "library/service.py", f"from ncm2.core import {leaf}\n")

    result = scan_file(f, root=root)
    violations = list(result.violations)
    assert result.errors == ()
    assert len(violations) == 1
    v = violations[0]
    assert v.kind == "from"
    assert v.module == "ncm2.core"
    assert v.name == leaf
    assert v.alias is None
    assert fqn.rsplit(".", 1)[-1]  # 引用登记 FQN 供对照


# R1-11b. 父包导入别名仍被拦截，并记录别名
def test_parent_package_submodule_alias_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "cloud/upload.py",
        "from ncm2.core import archive_storage as archive_mod\n",
    )

    result = scan_file(f, root=root)
    violations = list(result.violations)
    assert result.errors == ()
    assert len(violations) == 1
    v = violations[0]
    assert v.module == "ncm2.core"
    assert v.name == "archive_storage"
    assert v.alias == "archive_mod"


# R1-11c. 相对父包导入正确识别
def test_relative_parent_package_submodule_flagged(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(
        root, "tasks/handler.py",
        "from ..core import archive_storage\n",
    )

    result = scan_file(f, root=root, source_package="ncm2.tasks")
    violations = list(result.violations)
    assert result.errors == ()
    assert len(violations) == 1
    v = violations[0]
    assert v.module == "ncm2.core"
    assert v.name == "archive_storage"


# R1-12a. 文件读取失败 → 扫描错误，不视为通过
def test_read_failure_is_scan_error(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    missing = root / "library" / "missing.py"

    result = scan_file(missing, root=root)
    assert result.violations == ()
    assert len(result.errors) == 1
    err = result.errors[0]
    assert err.error_type == "read_error"
    assert "missing.py" in err.file
    assert err.message
    with pytest.raises(AssertionError):
        assert_no_violations(result)


# R1-12b. 非法编码 → 解码错误，不视为通过
def test_decode_failure_is_scan_error(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _write_bytes(root, "library/service.py", b"\xff\xfe\x80 not utf-8 \x00")

    result = scan_file(f, root=root)
    assert result.violations == ()
    assert len(result.errors) == 1
    err = result.errors[0]
    assert err.error_type == "decode_error"
    assert "service.py" in err.file
    with pytest.raises(AssertionError):
        assert_no_violations(result)


# R1-12c. 语法错误 → 解析错误，不视为通过
def test_syntax_failure_is_scan_error(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    f = _consumer(root, "library/service.py", "def (:\n")

    result = scan_file(f, root=root)
    assert result.violations == ()
    assert len(result.errors) == 1
    err = result.errors[0]
    assert err.error_type == "parse_error"
    assert "service.py" in err.file
    assert err.message
    with pytest.raises(AssertionError):
        assert_no_violations(result)


# R1-12d. ScanError 报告含文件 / 错误类型 / 原因
def test_scan_error_report_fields(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    missing = root / "library" / "missing.py"
    result = scan_file(missing, root=root)
    err: ScanError = result.errors[0]
    report = err.report()
    assert "missing.py" in report
    assert "read_error" in report
    assert err.message in report


# R1-tree-1. 扫描根目录不存在 → 扫描错误，不得按零违规通过
def test_missing_root_is_scan_error(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    result = scan_tree(missing)
    assert result.violations == ()
    assert len(result.errors) == 1
    assert result.errors[0].error_type == "read_error"
    assert "不存在" in result.errors[0].message
    assert not result.ok()
    with pytest.raises(AssertionError):
        assert_no_violations(result)


# R1-tree-2. 扫描根是普通文件（非目录）→ 扫描错误，不得按零违规通过
def test_file_root_is_scan_error(tmp_path: Path) -> None:
    f = tmp_path / "not_a_dir.py"
    f.write_text("x = 1\n", encoding="utf-8")
    result = scan_tree(f)
    assert result.violations == ()
    assert len(result.errors) == 1
    assert result.errors[0].error_type == "read_error"
    assert "不是目录" in result.errors[0].message
    assert not result.ok()
    with pytest.raises(AssertionError):
        assert_no_violations(result)


# R1-tree-3. 递归枚举阶段 scandir 抛错 → 记录扫描错误，部分扫描不得当作完整通过
def test_enumeration_error_is_scan_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    def _boom(path: object) -> object:
        raise PermissionError("enumeration denied")

    monkeypatch.setattr(os, "scandir", _boom)
    result = scan_tree(tmp_path)
    assert result.violations == ()
    assert len(result.errors) == 1
    err = result.errors[0]
    assert err.error_type == "read_error"
    assert "枚举" in err.message
    assert not result.ok()
    with pytest.raises(AssertionError):
        assert_no_violations(result)


# R1-tree-4. 根目录不可访问（权限位）→ 扫描错误；root 身份绕过 DAC 时跳过
def test_unreadable_root_is_scan_error(tmp_path: Path) -> None:
    import os
    if not hasattr(os, "geteuid"):
        pytest.skip("当前平台无 os.geteuid（非 POSIX），权限位测试不适用")
    if os.geteuid() == 0:
        pytest.skip("root 身份绕过 DAC 权限位，不可访问根不可在本机模拟")

    secret = tmp_path / "secret"
    secret.mkdir()
    secret.chmod(0o000)
    try:
        result = scan_tree(secret)
        assert result.violations == ()
        assert len(result.errors) == 1
        assert result.errors[0].error_type == "read_error"
        assert not result.ok()
        with pytest.raises(AssertionError):
            assert_no_violations(result)
    finally:
        secret.chmod(0o755)


# R1-tree-5. 合法完整树扫描仍然通过（对照，不被根校验收紧误伤）
def test_valid_tree_scan_passes(tmp_path: Path) -> None:
    root = tmp_path / "ncm2"
    _write(
        root, "library/service.py",
        "from ncm2.security.entry import ProtectedEntry\n",
    )
    result = scan_tree(root)
    assert result.ok()
    assert_no_violations(result)


# R1-tree-6. 真实目录树：正常子目录 + 一个不可访问子目录 → 记录 ScanError，ok() False
def test_unreadable_subdir_is_scan_error(tmp_path: Path) -> None:
    import os

    if not hasattr(os, "geteuid"):
        pytest.skip("当前平台无 os.geteuid（非 POSIX），权限位测试不适用")
    if os.geteuid() == 0:
        pytest.skip("root 身份绕过 DAC 权限位，不可访问子目录不可在本机模拟")

    root = tmp_path / "ncm2"
    # 正常子目录及 Python 文件
    _write(
        root, "library/service.py",
        "from ncm2.security.entry import ProtectedEntry\n",
    )
    secret = root / "secret"
    secret.mkdir()
    secret.chmod(0o000)
    try:
        result = scan_tree(root)
        assert not result.ok()
        assert len(result.errors) >= 1
        assert any("子目录枚举失败" in e.message for e in result.errors)
        assert any(e.error_type == "read_error" for e in result.errors)
        with pytest.raises(AssertionError):
            assert_no_violations(result)
    finally:
        secret.chmod(0o755)
