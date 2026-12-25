"""入库侧本地最小版本留痕与同版识别（C-1，隔离库）。

口径边界：
- 只在隔离库 / 隔离资料目录内记录版本身份与关系；不自动合并、不删除、不覆盖既有资料；
- 同版判定只认 SHA256 原始字节 + 文件大小，不凭文件名、标题、扩展名或 mtime；
- 旧版本只置 ``historical``，不物理删除；同一本书至多一条 ``current``；
- 身份无法确认时记 ``uncertain``，交人工判断，不武断切换当前版本；
- 完整五级身份、并发分布式版本锁定、清洗闭环归后续专题，本批不纳入。

本模块函数都在调用方提供的会话内操作，事务提交 / 回滚由入库服务会话统一控制；
不在此处另开连接或自行 commit。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select

from ..orm import (
    REL_CHANGED,
    REL_INITIAL,
    REL_OTHER_PATH,
    REL_UNCERTAIN,
    VERSION_STATUS_CURRENT,
    VERSION_STATUS_HISTORICAL,
    BookVersionRow,
)


def is_same_content(sha_a: str, size_a: int, sha_b: str, size_b: str | int) -> bool:
    """同内容判定：SHA256 非空且相等、大小一致。

    大小作为辅助校验；不满足任一条件即视为不同内容。不凭文件名 / 标题认定同版。
    """
    if not sha_a or not sha_b:
        return False
    return sha_a == sha_b and int(size_a) == int(size_b)


def _find_content(session: Any, book_id: str, sha: str, size: int) -> BookVersionRow | None:
    return session.scalars(
        select(BookVersionRow).where(
            BookVersionRow.book_id == book_id,
            BookVersionRow.sha256 == sha,
            BookVersionRow.size == size,
        )
    ).first()


def _current(session: Any, book_id: str) -> BookVersionRow | None:
    return session.scalars(
        select(BookVersionRow).where(
            BookVersionRow.book_id == book_id,
            BookVersionRow.status == VERSION_STATUS_CURRENT,
        )
    ).first()


def _make_row(
    *,
    book_id: str,
    source_path: str,
    sha: str,
    size: int,
    status: str,
    relation: str,
    basis: str,
    parent_version_id: str,
    original_name: str,
    task_id: str | None,
    chars: int = 0,
    chapter_count: int = 0,
    last_chapter: str = "",
) -> BookVersionRow:
    return BookVersionRow(
        version_id=uuid.uuid4().hex,
        book_id=book_id,
        source_path=source_path,
        sha256=sha,
        size=size,
        status=status,
        relation=relation,
        basis=basis,
        parent_version_id=parent_version_id,
        original_name=original_name,
        task_id=task_id,
        chars=chars,
        chapter_count=chapter_count,
        last_chapter=last_chapter,
        created_at=datetime.now(),
    )


def record_initial(
    session: Any,
    *,
    book_id: str,
    source_path: str,
    sha: str,
    size: int,
    original_name: str = "",
    task_id: str | None = None,
    chars: int = 0,
    chapter_count: int = 0,
    last_chapter: str = "",
) -> BookVersionRow:
    """首次入库版本：置 current，关系 initial。"""
    existing = _find_content(session, book_id, sha, size)
    if existing is not None:
        return existing
    row = _make_row(
        book_id=book_id, source_path=source_path, sha=sha, size=size,
        status=VERSION_STATUS_CURRENT, relation=REL_INITIAL,
        basis="首次入库；内容指纹为当前版本基准",
        parent_version_id="", original_name=original_name, task_id=task_id,
        chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
    )
    session.add(row)
    return row


def record_other_path(
    session: Any,
    *,
    book_id: str,
    source_path: str,
    sha: str,
    size: int,
    original_name: str = "",
    task_id: str | None = None,
    chars: int = 0,
    chapter_count: int = 0,
    last_chapter: str = "",
) -> BookVersionRow | None:
    """不同路径、内容相同：保留来源路径关系，不重复制造内容实体。

    该书已有相同内容版本时复用既有版本行（同版跳过），不新增版本；否则补一条
    ``same_content_other_path`` 观测记录，沿用既有 current，不切换当前版本。
    """
    existing = _find_content(session, book_id, sha, size)
    if existing is not None:
        return existing
    current = _current(session, book_id)
    row = _make_row(
        book_id=book_id, source_path=source_path, sha=sha, size=size,
        status=VERSION_STATUS_CURRENT if current is None else VERSION_STATUS_HISTORICAL,
        relation=REL_OTHER_PATH,
        basis="SHA256 + 大小一致：不同路径同内容，关联既有版本，未新建内容实体",
        parent_version_id=current.version_id if current is not None else "",
        original_name=original_name, task_id=task_id,
        chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
    )
    session.add(row)
    return row


def record_change(
    session: Any,
    *,
    book_id: str,
    source_path: str,
    sha: str,
    size: int,
    original_name: str = "",
    task_id: str | None = None,
    chars: int = 0,
    chapter_count: int = 0,
    last_chapter: str = "",
) -> BookVersionRow:
    """同一路径内容变化：旧 current 转历史，新内容置 current，父子链追溯。

    事务内先把既有 current 置 historical（不删除、不改其指纹），再插入新 current；
    父子版本经 ``parent_version_id`` 指向旧 current。同内容不重复建行。

    历史指纹回归：若新指纹命中该书既有历史版本（历史内容再次出现），复用既有
    历史行并将其恢复为 current，旧 current 转历史；不新增行、不删除任何历史记录，
    既有行的父子链与指纹保持不变。
    """
    existing = _find_content(session, book_id, sha, size)
    if existing is not None:
        current = _current(session, book_id)
        if existing.status != VERSION_STATUS_CURRENT:
            if current is not None and current.version_id != existing.version_id:
                current.status = VERSION_STATUS_HISTORICAL
            existing.status = VERSION_STATUS_CURRENT
        return existing

    previous = _current(session, book_id)
    if previous is not None:
        previous.status = VERSION_STATUS_HISTORICAL
        previous_parent = previous.version_id
    else:
        previous_parent = ""

    row = _make_row(
        book_id=book_id, source_path=source_path, sha=sha, size=size,
        status=VERSION_STATUS_CURRENT, relation=REL_CHANGED,
        basis="同一路径 SHA256 变化：内容新版本；旧版本转历史并保留指纹 / 路径 / 时间",
        parent_version_id=previous_parent,
        original_name=original_name, task_id=task_id,
        chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
    )
    session.add(row)
    return row


def record_uncertain(
    session: Any,
    *,
    book_id: str,
    source_path: str,
    sha: str,
    size: int,
    original_name: str = "",
    task_id: str | None = None,
    note: str = "",
    chars: int = 0,
    chapter_count: int = 0,
    last_chapter: str = "",
) -> BookVersionRow:
    """身份待确认：登记 uncertain 版本线索，不切换当前版本，交人工判断。"""
    existing = _find_content(session, book_id, sha, size)
    if existing is not None:
        return existing
    current = _current(session, book_id)
    row = _make_row(
        book_id=book_id, source_path=source_path, sha=sha, size=size,
        status=VERSION_STATUS_HISTORICAL, relation=REL_UNCERTAIN,
        basis="身份尚未确认；" + (note or "不据此切换当前版本，待人工对照"),
        parent_version_id=current.version_id if current is not None else "",
        original_name=original_name, task_id=task_id,
        chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
    )
    session.add(row)
    return row


def get_current(session: Any, book_id: str) -> BookVersionRow | None:
    """取当前有效版本；无 current 返回 None。"""
    return _current(session, book_id)


def list_versions(session: Any, book_id: str) -> list[BookVersionRow]:
    """按观测时间、版本 id 升序列出该书全部版本（含历史）。"""
    rows = session.scalars(
        select(BookVersionRow)
        .where(BookVersionRow.book_id == book_id)
        .order_by(BookVersionRow.created_at, BookVersionRow.version_id)
    ).all()
    return list(rows)
