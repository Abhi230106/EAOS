"""Deterministic analytics for the incident pipeline (Stage 8).

Every function takes CSV text, parses it strictly (no sample-data substitution,
no "document text" fallback) and returns JSON-safe values. Methods and
thresholds are part of each result so a report can state exactly how a number
was produced.

Methods
* Outliers: z-score (sample std, ddof=1) with |z| >= ``z_threshold`` and
  Tukey's fences (Q1 - k*IQR, Q3 + k*IQR). A value is an outlier if either
  method flags it; ``flagged_by`` says which. Note: with n rows |z| can never
  exceed (n-1)/sqrt(n), so in small samples only the IQR rule can fire.
* Robust check (verification): modified z-score 0.6745*(x - median)/MAD
  (Iglewicz & Hoaglin, threshold 3.5). It shares no statistic with the
  detector (median/MAD vs mean/std, quartiles), so agreement is evidence.
  If MAD is 0, the mean absolute deviation (x 1.253314) is used; if that is
  also 0 the value is reported as ``undetermined``.
* Severity (risk): from |modified z| of confirmed anomalies —
  >= 10 critical, >= 6 high, >= 3.5 medium. These bands are a declared policy,
  returned with every result.
"""
from __future__ import annotations

import io
import math
from typing import Any

import numpy as np
import pandas as pd

SEVERITY_BANDS = [("critical", 10.0), ("high", 6.0), ("medium", 3.5)]
SEVERITY_ORDER = {"critical": 3, "high": 2, "medium": 1, "low": 0}


def _frame(csv_text: str) -> pd.DataFrame:
    if not csv_text or not csv_text.strip():
        raise ValueError("dataset is empty")
    try:
        df = pd.read_csv(io.StringIO(csv_text.strip()))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"dataset is not a parseable CSV table: {exc}") from exc
    if df.empty or len(df.columns) < 1:
        raise ValueError("dataset has no rows")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _clean(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, np.bool_):
        return bool(v)
    return v


def _record(df: pd.DataFrame, idx: int) -> dict[str, Any]:
    return {k: _clean(v) for k, v in df.iloc[idx].to_dict().items()}


def _numeric_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]


def _r(x: float, nd: int = 4) -> float | None:
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(float(x), nd)


class StatsTool:
    # ------------------------------------------------------------ quality
    @staticmethod
    def quality(csv_text: str) -> dict[str, Any]:
        df = _frame(csv_text)
        cells = int(df.shape[0] * df.shape[1])
        missing = {c: int(df[c].isna().sum()) for c in df.columns}
        numeric = set(_numeric_columns(df))
        mixed = []
        for c in df.columns:
            if c in numeric:
                continue
            parsed = pd.to_numeric(df[c], errors="coerce")
            share = parsed.notna().sum() / max(df[c].notna().sum(), 1)
            if 0.6 <= share < 1.0:  # mostly numbers with some non-numeric entries
                mixed.append({"column": c, "non_numeric_values": int(df[c].notna().sum() - parsed.notna().sum())})
        return {
            "rows": int(df.shape[0]), "columns": int(df.shape[1]),
            "missing_values": missing, "missing_cells": int(sum(missing.values())),
            "completeness": _r(1 - sum(missing.values()) / cells, 6) if cells else None,
            "duplicate_rows": int(df.duplicated().sum()),
            "constant_columns": [c for c in df.columns if df[c].nunique(dropna=True) <= 1],
            "mixed_type_columns": mixed,
            "method": "completeness = non-missing cells / all cells; duplicates = exact duplicate rows",
        }

    # ------------------------------------------------------------ grouping
    @staticmethod
    def choose_group_column(csv_text: str) -> str | None:
        """The component/category column: a non-numeric, non-date column with 2..min(20, n/2)
        distinct values; if several qualify, the one with the fewest categories (leftmost on ties)."""
        df = _frame(csv_text)
        n = len(df)
        numeric = set(_numeric_columns(df))
        best: tuple[int, int, str] | None = None
        for pos, c in enumerate(df.columns):
            if c in numeric:
                continue
            k = df[c].nunique(dropna=True)
            if not 2 <= k <= min(20, max(2, n // 2)):
                continue
            values = df[c].dropna().astype(str)
            parsed = pd.to_datetime(values, errors="coerce", format="mixed")
            if parsed.notna().mean() >= 0.9:  # timestamps are not components
                continue
            if best is None or (k, pos) < best[:2]:
                best = (k, pos, c)
        return best[2] if best else None

    @staticmethod
    def group_stats(csv_text: str, group_by: str | None = None, strong_r: float = 0.5) -> dict[str, Any]:
        df = _frame(csv_text)
        numeric = _numeric_columns(df)
        group_by = group_by or StatsTool.choose_group_column(csv_text)
        groups: dict[str, Any] = {}
        if group_by is not None:
            if group_by not in df.columns:
                raise ValueError(f"group_by column '{group_by}' not in dataset")
            for key, part in df.groupby(group_by, dropna=True):
                groups[str(key)] = {"rows": int(len(part)), **{
                    col: {"mean": _r(part[col].mean()), "median": _r(part[col].median()),
                          "max": _r(part[col].max()), "count": int(part[col].notna().sum())}
                    for col in numeric}}
        correlations = []
        for i, a in enumerate(numeric):
            for b in numeric[i + 1:]:
                pair = df[[a, b]].dropna()
                if len(pair) < 3 or pair[a].nunique() < 2 or pair[b].nunique() < 2:
                    continue
                r = float(pair[a].corr(pair[b]))
                correlations.append({"a": a, "b": b, "pearson_r": _r(r), "n": int(len(pair))})
        correlations.sort(key=lambda x: -abs(x["pearson_r"] or 0))
        return {
            "group_by": group_by, "groups": groups, "numeric_columns": numeric,
            "correlations": correlations,
            "strong_correlations": [c for c in correlations if abs(c["pearson_r"] or 0) >= strong_r],
            "method": f"per-group mean/median/max; Pearson r over complete pairs (n >= 3), strong if |r| >= {strong_r}",
        }

    # ------------------------------------------------------------ outliers
    @staticmethod
    def outliers(csv_text: str, columns: list[str] | None = None, z_threshold: float = 3.0,
                 iqr_k: float = 1.5) -> dict[str, Any]:
        df = _frame(csv_text)
        numeric = _numeric_columns(df)
        columns = [c for c in (columns or numeric) if c in numeric]
        anomalies: list[dict[str, Any]] = []
        per_column: dict[str, Any] = {}
        for col in columns:
            s = df[col].dropna()
            if len(s) < 4:
                per_column[col] = {"n": int(len(s)), "skipped": "fewer than 4 values"}
                continue
            mean, std = float(s.mean()), float(s.std(ddof=1))
            q1, q3 = float(s.quantile(0.25)), float(s.quantile(0.75))
            iqr = q3 - q1
            lo, hi = q1 - iqr_k * iqr, q3 + iqr_k * iqr
            flagged = 0
            for idx, value in s.items():
                v = float(value)
                z = (v - mean) / std if std > 0 else 0.0
                by = []
                if std > 0 and abs(z) >= z_threshold:
                    by.append("z_score")
                if iqr > 0 and (v < lo or v > hi):
                    by.append("iqr")
                if by:
                    flagged += 1
                    pos = int(df.index.get_loc(idx))
                    anomalies.append({"row": pos, "column": col, "value": _r(v), "z_score": _r(z, 3),
                                      "direction": "high" if v > mean else "low", "flagged_by": by,
                                      "record": _record(df, pos)})
            per_column[col] = {"n": int(len(s)), "mean": _r(mean), "std": _r(std), "q1": _r(q1), "q3": _r(q3),
                               "iqr_lower": _r(lo), "iqr_upper": _r(hi), "flagged": flagged,
                               "max_possible_abs_z": _r((len(s) - 1) / math.sqrt(len(s)), 3),
                               "iqr_rule": "active" if iqr > 0 else "disabled (IQR = 0: most values are identical)",
                               "z_rule": ("active" if (len(s) - 1) / math.sqrt(len(s)) >= z_threshold
                                          else f"cannot fire (n = {len(s)} is too small for |z| >= {z_threshold})")}
        return {"anomalies": anomalies, "count": len(anomalies), "columns": per_column,
                "rows_affected": len({a["row"] for a in anomalies}),
                "method": {"z_score": f"|x - mean| / sample std >= {z_threshold}",
                           "iqr": f"outside [Q1 - {iqr_k}*IQR, Q3 + {iqr_k}*IQR]", "rule": "flagged by either"}}

    # ------------------------------------------------------------ verification
    @staticmethod
    def robust_check(csv_text: str, candidates: list[dict[str, Any]], threshold: float = 3.5) -> dict[str, Any]:
        df = _frame(csv_text)
        numeric = set(_numeric_columns(df))
        scale_cache: dict[str, tuple[float, float, str] | None] = {}

        def scale(col: str):
            if col not in scale_cache:
                s = df[col].dropna().astype(float)
                med = float(s.median())
                mad = float((s - med).abs().median())
                if mad > 0:
                    scale_cache[col] = (med, mad / 0.6745, "MAD")
                else:
                    mean_ad = float((s - med).abs().mean())
                    scale_cache[col] = (med, mean_ad * 1.253314, "meanAD") if mean_ad > 0 else None
            return scale_cache[col]

        results = []
        for cand in candidates:
            col, row = cand.get("column"), cand.get("row")
            if col not in numeric or not isinstance(row, int) or not 0 <= row < len(df):
                results.append({**_ref(cand), "status": "invalid_reference"})
                continue
            value = df[col].iloc[row]
            sc = scale(col)
            if pd.isna(value) or sc is None:
                results.append({**_ref(cand), "status": "undetermined", "reason": "no spread in column"})
                continue
            med, s, how = sc
            mz = (float(value) - med) / s
            results.append({**_ref(cand), "value": _r(float(value)), "modified_z": _r(mz, 3), "median": _r(med),
                            "scale": how, "status": "confirmed" if abs(mz) >= threshold else "not_confirmed"})
        checked = [r for r in results if r["status"] in ("confirmed", "not_confirmed")]
        confirmed = [r for r in results if r["status"] == "confirmed"]
        return {"results": results, "checked": len(checked), "confirmed": len(confirmed),
                "agreement_rate": _r(len(confirmed) / len(checked), 4) if checked else None,
                "method": f"modified z = 0.6745*(x - median)/MAD; confirmed if |modified z| >= {threshold}"}

    # ------------------------------------------------------------ risk
    @staticmethod
    def risk_matrix(confirmed: list[dict[str, Any]], rows: int, group_by: str | None) -> dict[str, Any]:
        def severity(mz: float | None) -> str:
            a = abs(mz or 0.0)
            for name, cut in SEVERITY_BANDS:
                if a >= cut:
                    return name
            return "low"

        items = []
        for c in confirmed:
            comp = (c.get("record") or {}).get(group_by) if group_by else None
            items.append({"row": c.get("row"), "column": c.get("column"), "value": c.get("value"),
                          "modified_z": c.get("modified_z"), "severity": severity(c.get("modified_z")),
                          "component": comp})
        items.sort(key=lambda i: (-SEVERITY_ORDER[i["severity"]], -abs(i["modified_z"] or 0)))
        counts = {k: sum(1 for i in items if i["severity"] == k) for k in ("critical", "high", "medium", "low")}
        components: dict[str, dict[str, Any]] = {}
        for i in items:
            key = str(i["component"]) if i["component"] is not None else "(unattributed)"
            c = components.setdefault(key, {"anomalies": 0, "worst": "low", "columns": set()})
            c["anomalies"] += 1
            c["columns"].add(i["column"])
            if SEVERITY_ORDER[i["severity"]] > SEVERITY_ORDER[c["worst"]]:
                c["worst"] = i["severity"]
        ranked = sorted(({"component": k, "anomalies": v["anomalies"], "worst_severity": v["worst"],
                          "columns": sorted(v["columns"])} for k, v in components.items()),
                        key=lambda x: (-SEVERITY_ORDER[x["worst_severity"]], -x["anomalies"], x["component"]))
        affected = len({i["row"] for i in items})
        overall = items[0]["severity"] if items else "none"
        return {"overall": overall, "counts": counts, "items": items, "components": ranked,
                "rows_affected": affected, "share_of_rows": _r(affected / rows, 4) if rows else None,
                "group_by": group_by,
                "policy": {"bands": {name: f"|modified z| >= {cut}" for name, cut in SEVERITY_BANDS},
                           "overall": "worst severity among confirmed anomalies; 'none' if no confirmed anomaly"}}


def _ref(c: dict[str, Any]) -> dict[str, Any]:
    return {"row": c.get("row"), "column": c.get("column"), "record": c.get("record")}
