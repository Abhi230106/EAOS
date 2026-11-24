"""Planner output: a ``PlanSpec`` of ``TaskSpec`` nodes.

Both the rule planner and the (Stage 7) LLM planner produce this shape. These
models check structure only (keys, references, self-dependencies). Graph-level
checks — cycles, capability availability, agent eligibility — belong to the
compiler, which runs on every plan before execution.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.contracts.agent import RetryPolicy

_KEY = re.compile(r"^[a-z][a-z0-9_]*$")
# "<task_key>.<field>" or "<task_key>.<field>.<sub>" — reference to an upstream output
_REF = re.compile(r"^([a-z][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)$")


class InputRef(BaseModel):
    """Reference to a field of an upstream task's output."""

    ref: str

    @field_validator("ref")
    @classmethod
    def _valid_ref(cls, value: str) -> str:
        if not _REF.match(value):
            raise ValueError("ref must look like '<task_key>.<field>'")
        return value

    @property
    def task_key(self) -> str:
        return self.ref.split(".", 1)[0]


class TaskSpec(BaseModel):
    key: str
    title: str = Field(min_length=1)
    description: str = ""
    required_capabilities: list[str] = Field(min_length=1)
    inputs: dict[str, InputRef | Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    timeout_s: float | None = Field(default=None, gt=0)
    retry: RetryPolicy | None = None
    optional: bool = False

    @field_validator("key")
    @classmethod
    def _valid_key(cls, value: str) -> str:
        if not _KEY.match(value):
            raise ValueError("task key must be snake_case, starting with a letter")
        return value

    @model_validator(mode="after")
    def _deps_cover_inputs(self) -> "TaskSpec":
        if self.key in self.depends_on:
            raise ValueError(f"task '{self.key}' depends on itself")
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError(f"task '{self.key}' lists a dependency twice")
        for name, value in self.inputs.items():
            if isinstance(value, InputRef) and value.task_key not in self.depends_on:
                raise ValueError(
                    f"input '{name}' of task '{self.key}' references '{value.task_key}', "
                    "which is not in depends_on"
                )
        return self


class PlanSpec(BaseModel):
    objective: str = Field(min_length=1)
    tasks: list[TaskSpec] = Field(min_length=1)
    planner: Literal["rule", "llm", "manual"]  # manual = submitted directly via the API
    model: str | None = None
    rationale: str | None = None

    @model_validator(mode="after")
    def _references_resolve(self) -> "PlanSpec":
        keys = [t.key for t in self.tasks]
        duplicates = {k for k in keys if keys.count(k) > 1}
        if duplicates:
            raise ValueError(f"duplicate task keys: {sorted(duplicates)}")
        known = set(keys)
        for task in self.tasks:
            missing = [d for d in task.depends_on if d not in known]
            if missing:
                raise ValueError(f"task '{task.key}' depends on unknown task(s) {missing}")
        if self.planner == "llm" and not self.model:
            raise ValueError("LLM plans must record the model that produced them")
        return self
