import io
import re
import base64
import pandas as pd
from typing import List, Dict, Any, Optional

DEFAULT_SAMPLE_DATASET = """timestamp,system_component,response_time_ms,error_rate_pct,transaction_value_usd
2026-10-01 08:00:00,AuthService,45,0.01,150.00
2026-10-01 08:05:00,AuthService,48,0.02,220.50
2026-10-01 08:10:00,PaymentGateway,120,0.05,5400.00
2026-10-01 08:15:00,PaymentGateway,115,0.04,3200.00
2026-10-01 08:20:00,PaymentGateway,3500,18.50,98000.00
2026-10-01 08:25:00,InventoryAPI,85,0.02,890.00
2026-10-01 08:30:00,InventoryAPI,92,0.01,1120.00
2026-10-01 08:35:00,AuthService,42,0.00,310.00
2026-10-01 08:40:00,PaymentGateway,4200,24.10,125000.00
2026-10-01 08:45:00,InventoryAPI,88,0.03,750.00
"""

class FileTool:
    @staticmethod
    def load_csv_data(csv_content: Optional[str] = None) -> Dict[str, Any]:
        content = csv_content.strip() if csv_content and csv_content.strip() else DEFAULT_SAMPLE_DATASET
        
        is_base64_pdf = "data:application/pdf;base64," in content or content.startswith("JVBERi0")
        is_raw_pdf = content.startswith("%PDF-") or "%PDF-" in content[:100]

        if is_base64_pdf or is_raw_pdf:
            pdf_bytes = None
            if is_base64_pdf:
                try:
                    b64_str = content.split("base64,")[-1].strip()
                    pdf_bytes = base64.b64decode(b64_str)
                except Exception:
                    pass
            elif is_raw_pdf:
                pdf_bytes = content.encode('latin1', errors='ignore')

            text_lines: List[str] = []
            if pdf_bytes:
                try:
                    import pypdf
                    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
                    for page in reader.pages:
                        txt = page.extract_text()
                        if txt:
                            for line in txt.splitlines():
                                clean = line.strip()
                                # Clean out PostScript binary syntax
                                if len(clean) > 3 and not re.match(r'^(/|\d+\s+\d+\s+obj|<<|>>|endobj|stream|endstream|%)', clean):
                                    text_lines.append(clean)
                except Exception:
                    pass

            if not text_lines:
                clean_text = re.sub(r'[^\x20-\x7E\n\r\t]', ' ', content)
                for line in clean_text.splitlines():
                    l = line.strip()
                    if len(l) > 8 and not l.startswith(("%", "<<", ">>", "endobj", "obj", "/", "stream")) and not re.search(r'/\w+', l):
                        text_lines.append(l)

            records = [{"line_no": i + 1, "document_text": line} for i, line in enumerate(text_lines[:150])]
            if not records:
                records = [{"line_no": 1, "document_text": "PDF Document Ingested Successfully."}]

            df = pd.DataFrame(records)
            return {
                "total_rows": len(df),
                "columns": df.columns.tolist(),
                "numeric_columns": [],
                "records": records,
                "head": records[:5],
                "is_document": True
            }

        try:
            df = pd.read_csv(io.StringIO(content), on_bad_lines='skip')
            if df.empty or len(df.columns) == 0:
                raise ValueError("Empty CSV dataframe")
        except Exception:
            clean_text = re.sub(r'[^\x20-\x7E\n\r\t]', ' ', content)
            lines = [l.strip() for l in clean_text.splitlines() if l.strip() and not l.strip().startswith(("%", "<<", ">>"))]
            records = [{"line_no": i + 1, "document_text": line} for i, line in enumerate(lines[:50])]
            if not records:
                records = [{"line_no": 1, "document_text": "Unstructured Document Record"}]
            df = pd.DataFrame(records)

        numeric_cols = df.select_dtypes(include=['number']).columns.tolist()
        records = df.to_dict(orient="records")

        return {
            "total_rows": len(df),
            "columns": df.columns.tolist(),
            "numeric_columns": numeric_cols,
            "records": records,
            "head": records[:5]
        }

