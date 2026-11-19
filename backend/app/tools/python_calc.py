import numpy as np
from typing import List, Dict, Any

class PythonCalculationTool:
    @staticmethod
    def calculate_stats(numbers: List[float]) -> Dict[str, float]:
        if not numbers:
            return {"count": 0, "mean": 0.0, "std": 0.0, "min": 0.0, "max": 0.0}
        
        arr = np.array(numbers, dtype=float)
        return {
            "count": int(len(arr)),
            "mean": round(float(np.mean(arr)), 4),
            "std": round(float(np.std(arr, ddof=0)), 4),
            "min": round(float(np.min(arr)), 4),
            "max": round(float(np.max(arr)), 4)
        }

    @staticmethod
    def detect_anomalies(records: List[Dict[str, Any]], numeric_col: str, z_threshold: float = 1.5) -> List[Dict[str, Any]]:
        values = []
        for r in records:
            val = r.get(numeric_col)
            if val is not None:
                try:
                    values.append(float(val))
                except (ValueError, TypeError):
                    pass
        
        if not values or len(values) < 2:
            return []

        arr = np.array(values, dtype=float)
        mean = float(np.mean(arr))
        std = float(np.std(arr))
        
        q25, q75 = np.percentile(arr, 25), np.percentile(arr, 75)
        iqr = q75 - q25
        lower_bound = q25 - 1.5 * iqr
        upper_bound = q75 + 1.5 * iqr

        anomalies = []
        for idx, r in enumerate(records):
            val = r.get(numeric_col)
            if val is not None:
                try:
                    f_val = float(val)
                    z_score = (f_val - mean) / std if std > 0 else 0.0
                    is_z_outlier = abs(z_score) >= z_threshold
                    is_iqr_outlier = (f_val < lower_bound or f_val > upper_bound) if iqr > 0 else False

                    if is_z_outlier or is_iqr_outlier:
                        anomalies.append({
                            "row_index": idx,
                            "record": r,
                            "target_column": numeric_col,
                            "value": f_val,
                            "mean": round(mean, 2),
                            "std_dev": round(std, 2),
                            "z_score": round(float(z_score), 3),
                            "severity": "CRITICAL" if (abs(z_score) >= 2.5 or (iqr > 0 and (f_val > q75 + 3*iqr))) else "WARNING"
                        })
                except (ValueError, TypeError):
                    pass
        return anomalies
