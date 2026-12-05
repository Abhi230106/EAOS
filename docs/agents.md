# EAOS agent catalog

Agents are planned as **workflows that a software company actually runs**, not as a flat list. Each agent has one clear job, declares exactly what it reads and produces, and computes its results deterministically. Where a language model is used (narrative writing only), the output is labelled `model_generated` and kept apart from computed facts.

**Instances (D-32).** Every agent below runs as `AGENT_INSTANCES` (default 2) instances: `agent-x` and `agent-x-2`. They share the code but have separate registry entries, concurrency slots, health and attempt history, so routing can choose between them, learn from what happens to each, and fail over.

Design rules for every agent:

* **Real inputs.** Agents read the artifacts engineering teams already have: application logs, `git log --numstat`, JUnit XML, `requirements.txt` / `package.json`, OpenAPI specs, Python source, deployment and incident exports, cloud billing CSVs, utilisation metrics, and IAM exports. Each artifact is passed to a run by name (D-24).
* **Methods are stated.** Every result carries the method and thresholds that produced it, so a reviewer can re-derive it.
* **Missing evidence is not success.** If an input is absent, the result says "not evaluated". It never reports a pass.
* **Composable.** Every agent returns `summary` (one line) and `findings` (a compact computed object), so a downstream agent (gatekeeper, postmortem, report) can consume any of them by reference.

## Existing agents (Stages 3–8)

| Agent | Capabilities | Role |
|---|---|---|
| Data Analyst | `dataset_analysis`, `data_profiling`, `statistics` | Profile a CSV: schema, per-column stats, missing values |
| Data Quality | `data_validation`, `quality_assessment`, `missing_value_detection` | Completeness, duplicates, constant / mixed-type columns |
| Anomaly Detection | `anomaly_detection`, `outlier_detection` | z-score + IQR outliers, with rule applicability |
| Statistical Analysis | `statistical_analysis`, `correlation_analysis`, `descriptive_statistics` | Per-component stats, Pearson correlations |
| Verification | `verification`, `consistency_checking`, `validation` | Independent MAD re-check of outliers |
| Risk Analysis | `risk_analysis`, `severity_assessment` | Severity bands, component ranking, actions from facts |
| Research *(LLM)* | `research`, `evidence_analysis`, `information_synthesis` | Possible causes and checks (labelled) |
| Report | `report_generation`, `executive_reporting` | Computed facts + labelled narrative with number check |
| Text Summarizer *(LLM, rebuilt)* | `document_summarization`, `text_summarization`, `key_point_extraction` | Summary and key points of a document (text or PDF) with source quotes checked against the document |

## New agents (15)

### A. Production reliability (SRE)

| # | Agent | Capabilities | Reads | Produces |
|---|---|---|---|---|
| 1 | **Log Intelligence** | `log_parsing`, `log_pattern_mining`, `error_analysis` | application logs (plain or JSON lines) | parsed record counts by level/service; message **templates** mined by masking variable tokens (ids, numbers, IPs, UUIDs, hex, quoted values); top error templates with first/last seen and an example; per-minute error series and **error bursts** (minutes above mean + 3σ) |
| 2 | **SLO & Error-Budget Analyst** | `slo_compliance`, `error_budget_analysis`, `burn_rate_alerting` | request metrics CSV (time, service, requests, errors, latency); SLO targets as input | per-service availability and latency compliance, **error budget consumed**, burn rates over 1 h and 6 h windows, and alert status using the multi-window thresholds from the Google SRE Workbook (14.4× fast, 6× slow) |
| 3 | **Change Correlation (Root-Cause Candidates)** | `root_cause_analysis`, `change_correlation` | deploys/changes CSV + incident onset (from log bursts or SLO breach) | changes ranked as candidate causes by **same service** (or a declared dependency) and **time before onset** (strong / moderate / weak), each with its evidence and an explicit "correlation, not proof" note |
| 4 | **Postmortem Writer** *(LLM narrative)* | `postmortem_drafting`, `incident_documentation` | findings of agents 1–3 | blameless postmortem: computed **timeline**, impact and candidate causes (facts), plus a labelled model-written summary and suggested action items; narrative numbers checked against the facts |

### B. Release engineering

| # | Agent | Capabilities | Reads | Produces |
|---|---|---|---|---|
| 5 | **Change Risk Analyst** | `change_risk_analysis`, `code_churn_analysis`, `hotspot_detection` | `git log --numstat` output | churn per file, **hotspots** (change frequency × churn), knowledge concentration (authors per file), risky commits (size, file spread, hotspot contact, no test changes), each with the rule that flagged it |
| 6 | **Test Reliability Analyst** | `test_analysis`, `flaky_test_detection` | JUnit XML report(s) and/or a test-history CSV | pass/fail/skip/error totals, failing tests with messages, slowest tests; from history, failure rate per test and **flaky tests** (both passed and failed on the same commit) |
| 7 | **Dependency & Vulnerability Auditor** | `dependency_audit`, `vulnerability_matching`, `supply_chain_security` | `requirements.txt`, `package.json`, optional advisory list (OSV-style JSON) | dependency inventory, **unpinned / wildcard ranges**, duplicate or conflicting declarations; matches against the supplied advisories by affected version range, with severity and fixed version. Without an advisory file it says vulnerability matching was **not performed** (no network lookups) |
| 8 | **Secret Scanner** | `secret_detection`, `credential_leak_scanning` | any text artifacts (code, config, logs) | findings by file and line for known credential formats (AWS keys, GitHub/Slack tokens, private keys, JWTs, connection strings with passwords) and high-entropy assignments; secrets are always **masked** in output |
| 9 | **Code Quality Analyst** | `static_analysis`, `code_complexity_analysis`, `code_review_assist` | Python source files | per-function **cyclomatic complexity**, length, parameters and nesting depth via the AST; flags for complexity > 10, functions > 60 lines, bare `except`, mutable default arguments, `eval`/`exec`, missing docstrings on public functions, TODO/FIXME counts |
| 10 | **API Contract Guardian** | `api_contract_diff`, `breaking_change_detection` | two OpenAPI 3 specs (base, head) | **breaking changes** (removed operations, removed response fields, changed types, new required parameters or body fields, removed enum values or responses) and additive changes, each with its JSON location; the resulting **semver bump** (major / minor / patch) |
| 11 | **Release Gatekeeper** | `release_readiness`, `quality_gate_evaluation` | findings of agents 5–10 (any subset) + gate policy | **GO / NO-GO / GO-WITH-RISKS** from explicit gates (no failing tests, no critical/high vulnerabilities, no secrets, no breaking API change without a major bump, complexity and risk thresholds); each gate reports value, threshold and result, and a gate without evidence is "not evaluated", never passed |

### C. Engineering effectiveness, cost and capacity

| # | Agent | Capabilities | Reads | Produces |
|---|---|---|---|---|
| 12 | **DORA Metrics Analyst** | `dora_metrics`, `delivery_performance` | deployments CSV (+ optional incidents CSV) | the four DORA metrics: deployment frequency, lead time for changes (p50/p90), change failure rate and time to restore, each classified into the **DORA performance band** (thresholds stated) |
| 13 | **Cloud Cost (FinOps) Analyst** | `cloud_cost_analysis`, `cost_anomaly_detection`, `finops` | cloud billing export CSV | cost by service and team, period-over-period change, **daily spend anomalies** (robust z), untagged / unallocated share, top cost drivers, resources with cost but zero usage |
| 14 | **Capacity Planner** | `capacity_forecasting`, `trend_analysis` | utilisation time series CSV | per-resource linear trend (least squares, R²), **days until threshold** (default 85 %) with a 95 % band from the residuals; trends that don't fit are reported as such and not forecast |

### D. Security and compliance

| # | Agent | Capabilities | Reads | Produces |
|---|---|---|---|---|
| 15 | **Access Reviewer** | `access_review`, `iam_audit`, `compliance_check` | IAM / identity provider export CSV + policy | **dormant accounts** (no login for N days), privileged accounts without MFA, **separation-of-duties conflicts** (configurable role pairs), terminated-but-active accounts, shared or service accounts with interactive login; the kind of evidence SOC 2 / ISO 27001 access reviews ask for |

## Workflows the planner composes

| Workflow | Triggered by (rule planner) | Agents |
|---|---|---|
| **Incident analysis** (dataset) | anomaly / incident / risk + a metrics CSV | Data Analyst → Anomaly ‖ Statistics → Verification ‖ Research → Risk → Report |
| **Production incident investigation** | outage, logs, SLO, postmortem | Log Intelligence ‖ SLO Analyst → Change Correlation → Postmortem Writer |
| **Release readiness** | release, ship, go/no-go, quality gate | Change Risk ‖ Test Reliability ‖ Dependency Auditor ‖ Secret Scanner ‖ Code Quality ‖ API Guardian → Release Gatekeeper |
| **Engineering performance** | DORA, delivery, deployment frequency | DORA Analyst |
| **Cost and capacity review** | cloud cost, FinOps, budget, capacity | FinOps Analyst ‖ Capacity Planner |
| **Access review** | access review, IAM, SOC 2, permissions | Access Reviewer (+ Secret Scanner on configs) |
| **Document summary** | summarise / summarize a document | Text Summarizer |

The rule planner picks a workflow template from the objective and the artifacts supplied (for example, a `junit.xml` adds the Test Reliability Analyst to a release check). The LLM planner can compose any of these agents freely: it sees every runnable agent's inputs and outputs, and every plan is validated before it runs (D-07, D-19).

Synthetic demo bundles for each workflow, each with deliberately injected problems as ground truth, are in `samples/` (see `samples/README.md`).
