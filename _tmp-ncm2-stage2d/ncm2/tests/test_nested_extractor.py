"""S3-R1 B-3：嵌套 ZIP 递归解压与密码继承隔离测试。

口径：
- 一层解压回调全部注入假对象，不依赖本机真实 7-Zip，也不生成真实加密 ZIP；
- 覆盖递归分流、继承口令优先、每层可不同密码、深度上限、失败分类聚合、
  不遍历全库、候选保序去重与空格原样、不支持格式留痕、忽略项跳过、原包不删、repr 脱敏；
- 不连数据库、不连云端、不删除输入归档；真实加密 / 嵌套解压留 Windows 实机阶段验证。
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Optional

from ncm2.library.ingest.archive.limits import DEFAULT_LIMITS
from ncm2.library.ingest.archive.nested import (
    LayerAttempt,
    NESTED_DEPTH_EXCEEDED,
    NESTED_OK,
    NESTED_WRONG_PASSWORD,
    NestedExtractor,
)


class _FakeLayer:
    """按调用次序返回预定一层结果，并在暂存目录落预定产物文件。"""

    def __init__(self, plan: list[dict]):
        self.plan = plan
        self.calls: list[tuple[str, list[str]]] = []
        self._idx = 0

    def __call__(
        self, archive: Path, dest: Path, level: int, inherited: Optional[str],
        candidates: list[str],
    ) -> LayerAttempt:
        entry = self.plan[min(self._idx, len(self.plan) - 1)]
        self.calls.append((archive.name, level, inherited, list(candidates)))
        self._idx += 1
        for rel, _kind in entry["files"]:
            p = dest / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        return LayerAttempt(
            ok=entry["ok"],
            status=entry["status"],
            reason=entry.get("reason", ""),
            truncated=entry.get("truncated", False),
            used_password=entry.get("used_password"),
        )


def _make_extractor(plan: list[dict], limits=None) -> tuple[NestedExtractor, _FakeLayer]:
    fake = _FakeLayer(plan)
    limits = limits or dataclasses.replace(DEFAULT_LIMITS, max_nesting_depth=5)
    extractor = NestedExtractor(limits=limits, layer_extractor=fake)
    return extractor, fake


# ---------- 单层分流 ----------

def test_single_layer_splits_novel_and_other(tmp_path: Path):
    plan = [{"ok": True, "status": NESTED_OK, "files": [
        ("novel.txt", "novel"), ("note.md", "other"),
    ]}]
    extractor, fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out", chosen_passwords=[])

    assert result.status == NESTED_OK
    assert [p.name for p in result.novels] == ["novel.txt"]
    assert [p.name for p in result.others] == ["note.md"]
    assert result.max_level == 0
    assert len(result.levels) == 1
    assert fake.calls[0][3] == []  # 无继承、无选定候选时不臆造口令


# ---------- 两层递归 + 继承 ----------

def test_two_level_nested_and_inherited_password(tmp_path: Path):
    plan = [
        {"ok": True, "status": NESTED_OK, "used_password": "pw-top", "files": [
            ("inner.zip", "archive"), ("novel-top.txt", "novel"),
        ]},
        {"ok": True, "status": NESTED_OK, "used_password": "pw-inner", "files": [
            ("inner.txt", "novel"),
        ]},
    ]
    extractor, fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(
        top, tmp_path / "out", chosen_passwords=["chosen-1"],
    )

    assert result.status == NESTED_OK
    names = {p.name for p in result.novels}
    assert names == {"novel-top.txt", "inner.txt"}
    assert result.max_level == 1
    # 第一层：选定候选；第二层：继承口令排首位，其后才是用户选定候选。
    assert fake.calls[0][3] == ["chosen-1"]
    assert fake.calls[1][3] == ["pw-top", "chosen-1"]
    # 最后一层成功口令回传。
    assert result.used_password == "pw-inner"


def test_each_layer_may_use_different_password(tmp_path: Path):
    plan = [
        {"ok": True, "status": NESTED_OK, "used_password": "pw-a", "files": [
            ("inner.zip", "archive"),
        ]},
        {"ok": True, "status": NESTED_OK, "used_password": "pw-b", "files": [
            ("x.txt", "novel"),
        ]},
    ]
    extractor, fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out")

    assert result.used_password == "pw-b"
    # 第二层拿到的继承口令仍是上一层的 pw-a，但本层成功口令为 pw-b。
    assert fake.calls[1][3] == ["pw-a"]


# ---------- 深度上限 ----------

def test_depth_exceeded_fails_closed_and_skips_deeper(tmp_path: Path):
    limits = dataclasses.replace(DEFAULT_LIMITS, max_nesting_depth=1)
    plan = [
        {"ok": True, "status": NESTED_OK, "files": [("inner.zip", "archive")]},
        {"ok": True, "status": NESTED_OK, "files": [("inner2.zip", "archive")]},
        {"ok": True, "status": NESTED_OK, "files": [("x.txt", "novel")]},
    ]
    extractor, fake = _make_extractor(plan, limits=limits)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out")

    assert result.status == NESTED_DEPTH_EXCEEDED
    assert len(fake.calls) == 2  # 超限层不再向下解压
    assert any("inner2.zip" in rel for rel, _reason in result.skipped)


# ---------- 失败分类聚合 ----------

def test_child_wrong_password_propagates(tmp_path: Path):
    plan = [
        {"ok": True, "status": NESTED_OK, "files": [("inner.zip", "archive")]},
        {"ok": False, "status": NESTED_WRONG_PASSWORD, "reason": "口令不正确", "files": []},
    ]
    extractor, fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out")

    assert result.status == NESTED_WRONG_PASSWORD
    assert result.reason == "口令不正确"
    assert len(result.levels) == 2
    assert result.novels == ()


# ---------- 原包不删 ----------

def test_input_archive_is_never_deleted(tmp_path: Path):
    plan = [{"ok": True, "status": NESTED_OK, "files": [("inner.zip", "archive")]}]
    extractor, _fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    extractor.extract(top, tmp_path / "out")

    assert top.exists()


# ---------- 候选保序去重、空格原样、不遍历全库 ----------

def test_candidates_preserve_order_spaces_and_do_not_enumerate_vault(tmp_path: Path):
    plan = [{"ok": True, "status": NESTED_OK, "files": [("a.txt", "novel")]}]
    extractor, fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    extractor.extract(
        top, tmp_path / "out",
        chosen_passwords=["  pw ", "pw", "  pw "], inherited=" inh ",
    )

    # 继承口令首位；chosen 保序去重；首尾空格原样保留，不 strip。
    assert fake.calls[0][3] == [" inh ", "  pw ", "pw"]


# ---------- 不支持格式留痕 ----------

def test_unsupported_archive_suffixes_are_skipped_not_expanded(tmp_path: Path):
    plan = [{"ok": True, "status": NESTED_OK, "files": [
        ("movie.rar", "archive"), ("data.7z", "archive"), ("a.txt", "novel"),
    ]}]
    extractor, _fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out")

    assert result.status == NESTED_OK
    assert [p.name for p in result.novels] == ["a.txt"]
    skipped = {Path(rel).name for rel, _reason in result.skipped}
    assert "movie.rar" in skipped
    assert "data.7z" in skipped
    assert result.max_level == 0


# ---------- 忽略项跳过 ----------

def test_ignored_file_names_are_skipped(tmp_path: Path):
    plan = [{"ok": True, "status": NESTED_OK, "files": [
        ("Thumbs.db", "other"), ("novel.txt", "novel"),
    ]}]
    extractor, _fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out")

    assert [p.name for p in result.novels] == ["novel.txt"]
    assert all(p.name != "Thumbs.db" for p in result.others)


# ---------- repr 脱敏 ----------

def test_repr_excludes_password_but_keeps_in_memory_value(tmp_path: Path):
    plan = [{"ok": True, "status": NESTED_OK, "used_password": "secret-token", "files": [
        ("a.txt", "novel"),
    ]}]
    extractor, _fake = _make_extractor(plan)
    top = tmp_path / "top.zip"
    top.write_bytes(b"zip")

    result = extractor.extract(top, tmp_path / "out")

    assert "secret-token" not in repr(result)
    assert result.used_password == "secret-token"
