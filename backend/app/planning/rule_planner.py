import io
import csv
from typing import List, Optional, Dict, Any
from app.contracts.plan import PlanSpec, TaskSpec
from app.contracts.workflow import Task

_KEY_BY_CAPABILITY = {
    "dataset_analysis": "ingest_profile", "data_validation": "data_quality", "anomaly_detection": "anomaly_detection",
    "statistical_analysis": "statistics", "research": "research", "summarization": "summarization",
    "visualization": "visualization", "verification": "verification", "risk_analysis": "risk",
    "report_generation": "report",
}
_OPTIONAL_CAPABILITIES = {"research", "visualization", "summarization"}
_REPORT_ROLE = {
    "dataset_analysis": "profile", "data_validation": "quality", "anomaly_detection": "anomalies",
    "statistical_analysis": "statistics", "verification": "verification", "risk_analysis": "risk",
    "research": "research",
}

class RulePlanner:
    """Deterministic, keyword-based planner (formerly ``CognitivePlanner``).

    Builds a task DAG from keyword matches in the objective plus a sniff of the
    CSV header (numeric vs. categorical columns). No LLM is involved. It is kept
    as the offline / fallback planner per decision D-07 (see ``llm_planner.py``).
    """

    def plan(self, user_task: str, dataset_csv: Optional[str] = None) -> List[Task]:
        """Legacy output (``Task`` with T1..Tn ids) used by ``/orchestrate``."""
        task_nodes = self._build_nodes(user_task, dataset_csv)
        tasks: List[Task] = []
        id_map: Dict[int, str] = {idx: f"T{idx + 1}" for idx in range(len(task_nodes))}
        for idx, node in enumerate(task_nodes):
            deps = [id_map[p_idx] for p_idx in node["parent_ids"] if p_idx in id_map]
            tasks.append(Task(id=id_map[idx], name=node["name"], description=node["description"],
                              required_capabilities=node["capabilities"], dependencies=deps))
        return tasks

    def plan_spec(self, objective: str, dataset_csv: Optional[str] = None) -> PlanSpec:
        """v1 output: a ``PlanSpec`` with the incident data flow wired through declared inputs.

        Same nodes as ``plan`` (readable keys), plus three deliberate differences:
        * the report depends directly on every other task and receives each one's
          ``findings`` (the legacy plan left parallel branches dangling);
        * risk is only assessed on *verified* anomalies, so a verification task is
          inserted when the rules asked for risk without one;
        * research, visualization and summarization are optional: if they fail
          (e.g. no model available), the report still runs and says what is missing.
        """
        nodes = self._build_nodes(objective, dataset_csv)
        caps = [n["capabilities"][0] for n in nodes]
        if "risk_analysis" in caps and "verification" not in caps and "anomaly_detection" in caps:
            risk_i = caps.index("risk_analysis")
            nodes.insert(risk_i, {"name": "Independent Anomaly Verification",
                                  "description": "Re-check flagged outliers with a robust method before risk scoring.",
                                  "capabilities": ["verification"], "parent_ids": []})
            caps.insert(risk_i, "verification")
        keys: List[str] = []
        for cap in caps:
            base = _KEY_BY_CAPABILITY.get(cap, cap)
            key, n = base, 2
            while key in keys:
                key, n = f"{base}_{n}", n + 1
            keys.append(key)
        k = {cap: keys[i] for i, cap in reversed(list(enumerate(caps)))}  # first task per capability

        specs: List[Dict[str, Any]] = []
        for i, node in enumerate(nodes):
            cap = caps[i]
            spec: Dict[str, Any] = {"key": keys[i], "title": node["name"], "description": node["description"],
                                    "required_capabilities": list(node["capabilities"]), "depends_on": [],
                                    "inputs": {}, "optional": cap in _OPTIONAL_CAPABILITIES}
            first = k.get("dataset_analysis")
            if cap == "dataset_analysis":
                pass
            elif cap == "verification" and "anomaly_detection" in k:
                spec["depends_on"] = [k["anomaly_detection"]]
                spec["inputs"] = {"anomalies": {"ref": f"{k['anomaly_detection']}.anomalies"}}
            elif cap == "risk_analysis" and "verification" in k:
                spec["depends_on"] = [k["verification"]]
                spec["inputs"] = {"confirmed": {"ref": f"{k['verification']}.confirmed"}}
                if "statistical_analysis" in k:
                    spec["depends_on"].append(k["statistical_analysis"])
                    spec["inputs"]["group_by"] = {"ref": f"{k['statistical_analysis']}.group_by"}
            elif cap == "research":
                spec["depends_on"] = [first] if first else []
                spec["inputs"] = {"profile_summary": {"ref": f"{first}.summary"}} if first else {}
                if "anomaly_detection" in k:
                    spec["depends_on"].append(k["anomaly_detection"])
                    spec["inputs"]["anomaly_summary"] = {"ref": f"{k['anomaly_detection']}.summary"}
            elif cap == "report_generation":
                others = [x for x in specs]
                spec["depends_on"] = [x["key"] for x in others]
                for x in others:
                    role = _REPORT_ROLE.get(x["required_capabilities"][0])
                    if role and role not in spec["inputs"]:
                        spec["inputs"][role] = {"ref": f"{x['key']}.findings"}
            else:
                spec["depends_on"] = [keys[p] for p in node["parent_ids"]] or ([first] if first else [])
            if not spec["depends_on"] and cap not in ("dataset_analysis",) and first and first != keys[i]:
                spec["depends_on"] = [first]
            specs.append(spec)
        return PlanSpec(objective=objective, tasks=[TaskSpec(**x) for x in specs], planner="rule",
                        rationale="keyword rules over the objective and the dataset header (deterministic)")

    def _build_nodes(self, user_task: str, dataset_csv: Optional[str] = None) -> List[Dict[str, Any]]:
        task_lower = user_task.lower()
        
        # ------------------------------------------------------------------
        # Step 1: Inspect Dataset CSV Schema & Data Profile
        # ------------------------------------------------------------------
        columns: List[str] = []
        numeric_cols: List[str] = []
        categorical_cols: List[str] = []
        row_count = 0
        has_missing_values = False

        if dataset_csv and dataset_csv.strip():
            try:
                reader = csv.reader(io.StringIO(dataset_csv.strip()))
                rows = list(reader)
                if rows:
                    columns = [c.strip() for c in rows[0] if c.strip()]
                    records = rows[1:]
                    row_count = len(records)
                    
                    # Inspect column data types and nulls
                    for i, col in enumerate(columns):
                        col_lower = col.lower()
                        sample_vals = [r[i].strip() for r in records if i < len(r) and r[i].strip()]
                        
                        # Check nulls
                        if len(sample_vals) < row_count:
                            has_missing_values = True
                            
                        # Infer numeric vs categorical
                        num_count = 0
                        for val in sample_vals:
                            try:
                                float(val)
                                num_count += 1
                            except ValueError:
                                pass
                        
                        if sample_vals and (num_count / len(sample_vals)) > 0.6:
                            numeric_cols.append(col)
                        else:
                            categorical_cols.append(col)
            except Exception:
                pass

        # Domain theme detection from prompt
        is_security = any(k in task_lower for k in ["security", "access", "endpoint", "incident", "threat", "audit"])
        is_financial = any(k in task_lower for k in ["financial", "transaction", "monetary", "payment", "bank", "ledger", "exposure"])
        is_performance = any(k in task_lower for k in ["performance", "latency", "throughput", "infrastructure", "sla", "system", "downtime"])

        # Check if dataset is a PDF or document text summary request
        is_pdf_or_doc = (dataset_csv and ("%PDF-" in dataset_csv or "document_text" in dataset_csv)) or any(k in task_lower for k in ["summarize", "summary of pdf", "pdf summary", "summarise"])

        # Intent detection
        wants_quality = any(k in task_lower for k in ["quality", "validate", "validation", "missing", "clean", "schema", "conformance"]) or has_missing_values
        wants_anomaly = (any(k in task_lower for k in ["anomaly", "outlier", "spike", "z-score", "iqr", "detect", "anomalous"]) or len(numeric_cols) > 0) and not (is_pdf_or_doc and not any(k in task_lower for k in ["anomaly", "outlier", "z-score"]))
        wants_statistics = (any(k in task_lower for k in ["statistic", "variance", "distribution", "correlation", "component", "breakdown"]) or len(categorical_cols) > 0) and not is_pdf_or_doc
        wants_research = any(k in task_lower for k in ["research", "benchmark", "historical", "sla", "evidence", "lookup", "knowledge"])
        wants_visualization = any(k in task_lower for k in ["chart", "visualize", "visualization", "plot", "histogram", "graphic"])
        wants_verification = (any(k in task_lower for k in ["verify", "verification", "confirm", "cross-validate", "validate evidence"]) or (wants_anomaly and wants_statistics)) and not is_pdf_or_doc
        wants_risk = (any(k in task_lower for k in ["risk", "severity", "matrix", "impact", "exposure", "threat"]) or (wants_anomaly and wants_verification)) and not is_pdf_or_doc
        wants_summarization = is_pdf_or_doc or any(k in task_lower for k in ["summarize", "summary"])
        wants_reporting = any(k in task_lower for k in ["report", "summary", "synthesis", "executive", "compiled"]) or True

        # ------------------------------------------------------------------
        # Step 2: Dynamically Construct Task Graph Nodes
        # ------------------------------------------------------------------
        task_nodes: List[Dict[str, Any]] = []

        # Stage 1: Data Ingestion & Profiling (Always present)
        t1_title = "Dataset & Schema Ingestion"
        t1_desc = f"Load dataset ({row_count or 'N/A'} rows, {len(columns) or 'N/A'} columns), inspect column schemas, and profile numeric attributes."
        if is_security:
            t1_title = "Security Log & Endpoint Ingestion"
            t1_desc = "Ingest security operational logs, validate endpoint metrics, and profile numeric security telemetry."
        elif is_financial:
            t1_title = "Financial Transaction Data Profiling"
            t1_desc = "Load financial transaction records, audit numeric amounts, and compute baseline ledger statistics."
        elif is_performance:
            t1_title = "Performance Telemetry Data Profiling"
            t1_desc = "Ingest system performance telemetry logs, audit response times, and inspect metric schema."

        task_nodes.append({
            "name": t1_title,
            "description": t1_desc,
            "capabilities": ["dataset_analysis"],
            "parent_ids": []
        })
        stage1_parent_idx = 0

        # Stage 1.5: Data Quality (Optional)
        if wants_quality:
            task_nodes.append({
                "name": "Data Quality & Conformance Audit",
                "description": f"Audit missing values, validate schema conformance, and compute quality score for {columns[:3] if columns else 'attributes'}.",
                "capabilities": ["data_validation"],
                "parent_ids": [0]
            })
            stage1_parent_idx = len(task_nodes) - 1

        # Stage 2: Analytical Engine (Parallel Branches)
        stage2_indices: List[int] = []

        if wants_anomaly:
            anom_title = "Numerical Outlier & Anomaly Detection"
            if is_security:
                anom_title = "Endpoint Metric Outlier Detection"
            elif is_financial:
                anom_title = "Monetary Spike & Value Outlier Detection"
            elif is_performance:
                anom_title = "Latency & Error Rate Outlier Detection"

            task_nodes.append({
                "name": anom_title,
                "description": f"Detect statistical anomalies using Z-Score & IQR across numeric attributes ({', '.join(numeric_cols[:3]) if numeric_cols else 'metrics'}).",
                "capabilities": ["anomaly_detection"],
                "parent_ids": [stage1_parent_idx]
            })
            stage2_indices.append(len(task_nodes) - 1)

        if wants_statistics:
            stat_title = "Statistical Distribution & Variance Analysis"
            if is_security:
                stat_title = "System Endpoint Access Variance"
            elif is_financial:
                stat_title = "Financial Channel & Payment Variance"
            elif is_performance:
                stat_title = "Infrastructure Microservice Profiling"

            task_nodes.append({
                "name": stat_title,
                "description": f"Analyze variance distribution and correlation across component entity groups ({', '.join(categorical_cols[:2]) if categorical_cols else 'features'}).",
                "capabilities": ["statistical_analysis"],
                "parent_ids": [stage1_parent_idx]
            })
            stage2_indices.append(len(task_nodes) - 1)

        if wants_research:
            task_nodes.append({
                "name": "Domain Benchmark & Historical SLA Research",
                "description": "Cross-reference domain research baselines, historical operational SLAs, and standard industry thresholds.",
                "capabilities": ["research"],
                "parent_ids": [stage1_parent_idx]
            })
            stage2_indices.append(len(task_nodes) - 1)

        if wants_summarization:
            task_nodes.append({
                "name": "Text Summarization & Key Concept Extraction",
                "description": "Synthesize document text contents, extract primary topics, procedures, and core technical takeaways.",
                "capabilities": ["summarization"],
                "parent_ids": [stage1_parent_idx]
            })
            stage2_indices.append(len(task_nodes) - 1)

        if wants_visualization:
            task_nodes.append({
                "name": "Interactive Chart Spec & Metric Plotting",
                "description": f"Generate interactive chart specifications and distribution histograms for target features ({', '.join(columns[:3]) if columns else 'data'}).",
                "capabilities": ["visualization"],
                "parent_ids": [stage1_parent_idx]
            })
            stage2_indices.append(len(task_nodes) - 1)

        # Ensure at least one analytical stage exists
        if not stage2_indices:
            task_nodes.append({
                "name": "Numerical Anomaly & Outlier Profiling",
                "description": "Detect statistical anomalies across numerical features using Z-score outlier detection.",
                "capabilities": ["anomaly_detection"],
                "parent_ids": [stage1_parent_idx]
            })
            stage2_indices.append(len(task_nodes) - 1)

        # Stage 3: Cross-Verification (Optional)
        stage3_idx: Optional[int] = None
        if wants_verification:
            ver_title = "Cross-Verification & Consistency Audit"
            if is_security:
                ver_title = "Incident Evidence Verification"
            elif is_financial:
                ver_title = "Ledger Cross-Verification"
            elif is_performance:
                ver_title = "SLA Benchmark Verification"

            task_nodes.append({
                "name": ver_title,
                "description": "Cross-validate detected anomalies against independent statistical baselines and domain research findings.",
                "capabilities": ["verification"],
                "parent_ids": list(stage2_indices)
            })
            stage3_idx = len(task_nodes) - 1

        # Stage 4: Risk Matrix Assessment (Optional)
        stage4_idx: Optional[int] = None
        if wants_risk:
            risk_title = "Severity & Risk Matrix Assessment"
            if is_security:
                risk_title = "Threat Matrix & Risk Scoring"
            elif is_financial:
                risk_title = "Financial Exposure Risk Analysis"
            elif is_performance:
                risk_title = "System Reliability Risk Assessment"

            parent_ids_for_risk = [stage3_idx] if stage3_idx is not None else list(stage2_indices)
            task_nodes.append({
                "name": risk_title,
                "description": "Classify issue severity, calculate risk matrix impact scores, and formulate prioritized remediation actions.",
                "capabilities": ["risk_analysis"],
                "parent_ids": parent_ids_for_risk
            })
            stage4_idx = len(task_nodes) - 1

        # Stage 5: Executive Synthesis & Reporting (Always present)
        report_title = "Executive Synthesis Report"
        if is_security:
            report_title = "Security Audit Executive Report"
        elif is_financial:
            report_title = "Financial Risk Executive Summary"
        elif is_performance:
            report_title = "Infrastructure SLA Executive Report"

        last_parent_idx = stage4_idx if stage4_idx is not None else (stage3_idx if stage3_idx is not None else stage2_indices[0])
        task_nodes.append({
            "name": report_title,
            "description": "Synthesize accumulated Shared Context findings, key metrics, and strategic recommendations into a comprehensive executive report.",
            "capabilities": ["report_generation"],
            "parent_ids": [last_parent_idx]
        })

        return task_nodes


# Global cognitive planner instance
rule_planner = RulePlanner()

