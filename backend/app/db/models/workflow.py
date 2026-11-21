"""Saved workflow definitions and uploaded datasets."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk


class WorkflowRow(Base):
    """A reusable plan (template). Runs may reference one, or carry an ad-hoc plan."""

    __tablename__ = "workflows"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    planner: Mapped[str] = mapped_column(String(16), nullable=False, comment="rule | llm | manual")
    model: Mapped[str | None] = mapped_column(String(128))
    rationale: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    tasks: Mapped[list["WorkflowTaskRow"]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan", lazy="selectin",
        order_by="WorkflowTaskRow.position",
    )


class WorkflowTaskRow(Base):
    __tablename__ = "workflow_tasks"

    id: Mapped[uuid.UUID] = uuid_pk()
    workflow_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    task_key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    required_capabilities: Mapped[list[Any]] = mapped_column(nullable=False)
    depends_on: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    inputs: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    timeout_s: Mapped[float | None] = mapped_column(Float)
    retry_policy: Mapped[dict[str, Any] | None] = mapped_column()
    optional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    workflow: Mapped[WorkflowRow] = relationship(back_populates="tasks")

    __table_args__ = (UniqueConstraint("workflow_id", "task_key"),)


class DatasetRow(Base):
    """Uploaded input file. Stored in Postgres for Part I (size-capped by the API)."""

    __tablename__ = "datasets"

    id: Mapped[uuid.UUID] = uuid_pk()
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    row_count: Mapped[int | None] = mapped_column(Integer)
    columns: Mapped[list[Any] | None] = mapped_column()
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
