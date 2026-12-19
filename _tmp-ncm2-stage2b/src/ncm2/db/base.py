"""SQLAlchemy 声明式基类与元数据表。

业务表结构（books / file_locations 等）归 02 专题库结构与迁移；本批只提供
基类与 schema 版本元数据表，供隔离数据层基础连接与建表使用。
"""

from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """全部 ORM 模型的声明式基类。"""


class SchemaMeta(Base):
    """库级元数据：schema 版本号与一次性标记键值对。"""

    __tablename__ = "schema_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
