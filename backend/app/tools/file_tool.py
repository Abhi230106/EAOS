"""Strict file loading. Bad or empty input raises ``ValueError``; nothing is ever substituted.

(The original loader silently replaced empty input with a built-in sample dataset and
unparseable CSV with "document text" lines — audit finding 9. Both behaviours are gone.)
"""
from __future__ import annotations

import base64
import io
import math
from typing import Any

import pandas as pd


def _clean(v: Any) -> Any:
    if v is None:
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


class FileTool:
    @staticmethod
    def load_csv_data(csv_content: str | None) -> dict[str, Any]:
        if not csv_content or not csv_content.strip():
            raise ValueError("dataset is empty")
        try:
            df = pd.read_csv(io.StringIO(csv_content.strip()))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"dataset is not a parseable CSV table: {exc}") from exc
        if df.empty or len(df.columns) == 0:
            raise ValueError("dataset has no rows")
        df.columns = [str(c).strip() for c in df.columns]
        numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
        records = [{k: _clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]
        return {"total_rows": len(df), "columns": list(df.columns), "numeric_columns": numeric, "records": records}

    @staticmethod
    def extract_text(content: str) -> dict[str, Any]:
        """Plain text as-is; a PDF given as base64 (optionally a data: URL) is text-extracted with pypdf."""
        if not content or not content.strip():
            raise ValueError("document is empty")
        body = content.strip()
        is_pdf = body.startswith("data:application/pdf;base64,") or body.startswith("JVBERi0")
        if not is_pdf:
            return {"format": "text", "pages": None, "text": body}
        try:
            raw = base64.b64decode(body.split("base64,")[-1], validate=False)
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(raw))
            pages = [p.extract_text() or "" for p in reader.pages]
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"could not read the PDF: {exc}") from exc
        text = "\n".join(pages).strip()
        if not text:
            raise ValueError("the PDF has no extractable text (scanned images are not OCR'd)")
        return {"format": "pdf", "pages": len(pages), "text": text}
