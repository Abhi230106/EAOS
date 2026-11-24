"""Data Analyst: loads a CSV dataset and profiles it. Every number is computed from the data."""
from __future__ import annotations

import asyncio

from app.agents.base import BaseAgent
from app.agents.common import ARTIFACT
from app.contracts.agent import AgentResult
from app.core.errors import EAOSError, ErrorCode

DATA_PROFILE_SCHEMA = {
    "type": "object",
    "required": ["rows", "columns", "column_names", "numeric_columns", "missing_values", "statistics", "summary"],
    "properties": {
        "rows": {"type": "integer", "minimum": 0},
        "columns": {"type": "integer", "minimum": 0},
        "column_names": {"type": "array", "items": {"type": "string"}},
        "numeric_columns": {"type": "array", "items": {"type": "string"}},
        "missing_values": {"type": "object", "additionalProperties": {"type": "integer"}},
        "statistics": {"type": "object"},
        "head": {"type": "array"},
        "findings": {"type": "object"},
        "summary": {"type": "string"},
    },
}


class DataAnalystAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-data-analyst", "Data Analyst Agent",
            "Loads a CSV dataset, inspects its schema and computes per-column statistics and missing-value counts.",
            ["dataset_analysis", "data_profiling", "statistics"],
            permitted_tools=("file_tool", "python_calc"),
            input_schema={"type": "object", "properties": {"csv": {"type": "string"}, "source": ARTIFACT}},
            output_schema=DATA_PROFILE_SCHEMA,
        )

    async def run(self, ctx) -> AgentResult:
        if ctx.inputs.get("csv"):
            csv_text = ctx.inputs["csv"]
        else:
            _, csv_text = ctx.source("dataset.csv")
        try:
            dataset = await asyncio.to_thread(ctx.tools.call, "file_tool", "load_csv_data", csv_content=csv_text)
        except ValueError as exc:
            raise EAOSError(ErrorCode.INVALID_INPUT, str(exc), retryable=False) from exc
        records = dataset["records"]
        missing = {col: sum(1 for r in records if r.get(col) is None) for col in dataset["columns"]}
        stats = {}
        for col in dataset["numeric_columns"]:
            values = [float(r[col]) for r in records if r.get(col) is not None]
            stats[col] = ctx.tools.call("python_calc", "calculate_stats", numbers=values)
        ctx.emit("profiled dataset", rows=dataset["total_rows"], numeric_columns=len(stats))
        total_missing = sum(missing.values())
        return AgentResult.ok({
            "rows": dataset["total_rows"], "columns": len(dataset["columns"]), "column_names": dataset["columns"],
            "numeric_columns": dataset["numeric_columns"], "missing_values": missing, "statistics": stats,
            "head": records[:5],
            "findings": {"rows": dataset["total_rows"], "columns": len(dataset["columns"]),
                         "numeric_columns": dataset["numeric_columns"], "missing_cells": total_missing,
                         "missing_by_column": {k: v for k, v in missing.items() if v}},
            "summary": f"Profiled {dataset['total_rows']} rows x {len(dataset['columns'])} columns; "
                       f"{total_missing} missing value(s).",
        })
