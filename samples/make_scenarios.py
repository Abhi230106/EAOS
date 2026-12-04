"""Write samples/scenarios.json: 50 ready-made requests on the synthetic sample data (D-36).

Each scenario is a real objective over existing sample data: a bundle (all of its files or a subset) or a
dataset CSV. Nothing here is new data; scenarios differ in what they ask and which files they supply.
Every scenario is executed by tests/test_scenarios.py (catalogue checks) and scripts/check_scenarios.py (live).

Run:  python samples/make_scenarios.py
"""
import json
from pathlib import Path

INC, REL, DEL, COST, ACC, DOC = ("production_incident", "release_readiness", "delivery_performance",
                                 "cloud_cost_capacity", "access_review", "design_doc_summary")

S = []


def add(category, title, objective, *, bundle=None, files=None, dataset=None, planner="rule"):
    S.append({"id": f"s{len(S) + 1:02d}", "category": category, "title": title, "objective": objective,
              "bundle": bundle, "files": files, "dataset": dataset, "planner": planner})


# A. Production incidents (SRE)
c = "Production incidents"
add(c, "Payments outage: full investigation and postmortem",
    "Investigate the payments outage: analyse the logs and SLOs, find which change caused it and draft a postmortem", bundle=INC)
add(c, "Which deploy caused the outage?", "Root cause: which change or deploy caused the payments outage on Nov 20?", bundle=INC)
add(c, "Find error bursts in application logs", "Analyse the application logs for error bursts and the most common errors",
    bundle=INC, files=["app.log"])
add(c, "SLO compliance and error budget", "Check our SLO compliance and error budget for every service",
    bundle=INC, files=["requests.csv"])
add(c, "Root cause from logs and metrics only", "Root cause analysis from the logs and request metrics",
    bundle=INC, files=["app.log", "requests.csv"])
add(c, "Draft a blameless postmortem", "Draft a blameless postmortem for the payments outage", bundle=INC)
add(c, "Error budget burn and suspect changes", "How much error budget did payments-api burn, and which change is to blame?",
    bundle=INC, files=["requests.csv", "deploys.csv"])
add(c, "AI-planned: figure out why payments went down", "Payments went down on Nov 20. Figure out why and write it up.",
    bundle=INC, planner="auto")

# B. Release engineering
c = "Release engineering"
add(c, "Release 1.5.0: full go / no-go",
    "Check if the payments release is ready to ship: tests, dependencies, secrets, code quality, API changes and change risk, then decide go or no-go",
    bundle=REL)
add(c, "Run the quality gate for 1.5.0", "Run the quality gate for payments release 1.5.0 and decide go or no-go", bundle=REL)
add(c, "Release check: test results and flaky tests", "Is the release ready to ship? Check the test results and flaky tests",
    bundle=REL, files=["junit.xml", "test_history.csv"])
add(c, "Release check: dependency vulnerabilities", "Release check: audit the dependencies for known vulnerabilities",
    bundle=REL, files=["requirements.txt", "package.json", "advisories.json"])
add(c, "Before we ship: scan for leaked secrets", "Before we ship the release, scan the code and config for leaked secrets",
    bundle=REL, files=["config.py", "charge.py"])
add(c, "Release review: code quality of the payment code", "Release review: check the code quality and complexity of the payment code",
    bundle=REL, files=["charge.py"])
add(c, "Ready to ship the API? Breaking changes", "Ready to ship the new API? Check for breaking changes and correct versioning",
    bundle=REL, files=["openapi_base.json", "openapi_head.json"])
add(c, "Release risk from git history", "Release risk: which files and commits in this release are the riskiest?",
    bundle=REL, files=["git_log.txt"])
add(c, "Is the release secure enough to ship?", "Is the release secure enough to ship? Check vulnerabilities and secrets",
    bundle=REL, files=["config.py", "charge.py", "requirements.txt", "package.json", "advisories.json"])
add(c, "Go / no-go on tests and API compatibility", "Go/no-go decision based on the tests and API compatibility",
    bundle=REL, files=["junit.xml", "test_history.csv", "openapi_base.json", "openapi_head.json"])
add(c, "Hotfix release: quick go / no-go", "Quick go/no-go for a hotfix release: tests, secrets and code quality",
    bundle=REL, files=["junit.xml", "config.py", "charge.py"])
add(c, "AI-planned: can we ship payments 1.5.0?",
    "Can we ship payments 1.5.0? Check everything that matters and tell me yes or no.", bundle=REL, planner="auto")

# C. Delivery performance
c = "Delivery performance"
add(c, "DORA metrics for the last two months", "Report our DORA metrics for the last two months", bundle=DEL)
add(c, "Deployment frequency and lead time", "What is our deployment frequency and lead time?", bundle=DEL, files=["deployments.csv"])
add(c, "Worst change failure rate by service", "DORA metrics: which service has the worst change failure rate?", bundle=DEL)
add(c, "How fast do we restore service?", "DORA: how quickly do we restore service after incidents?", bundle=DEL)
add(c, "Delivery performance summary for leadership", "Prepare a delivery performance summary of our DORA metrics", bundle=DEL)

# D. Cost and capacity
c = "Cost and capacity"
add(c, "Cloud cost and capacity review",
    "Review our cloud costs and forecast capacity: what is driving spend and what will run out first", bundle=COST)
add(c, "What is driving cloud spend?", "What is driving our cloud spend?", bundle=COST, files=["billing.csv"])
add(c, "FinOps: idle and unallocated cost", "FinOps review: find idle and unallocated cloud costs", bundle=COST, files=["billing.csv"])
add(c, "Unusual daily cost spikes", "Detect unusual daily spikes in our cloud costs", bundle=COST, files=["billing.csv"])
add(c, "Which resource runs out of capacity first?", "Which resources will run out of capacity first?",
    bundle=COST, files=["utilization.csv"])
add(c, "Budget review: cost trends and capacity risk", "Budget review: cost trends and capacity risk for next quarter", bundle=COST)

# E. Access and compliance
c = "Access and compliance"
add(c, "Quarterly access review", "Run our quarterly access review on the IAM export", bundle=ACC)
add(c, "SOC 2 access review evidence", "Prepare SOC 2 access review evidence from the IAM export", bundle=ACC)
add(c, "Privileged accounts without MFA", "Find privileged accounts without MFA in the IAM export", bundle=ACC)
add(c, "Separation-of-duties conflicts", "Check IAM permissions for separation-of-duties conflicts", bundle=ACC)
add(c, "Leavers who still have access", "Access review: find terminated employees who still have active accounts", bundle=ACC)
add(c, "Dormant and never-used accounts", "IAM review: find dormant and never-used accounts", bundle=ACC)

# F. Documents
c = "Documents"
add(c, "Summarize the design document", "Summarize the design document", bundle=DOC)
add(c, "TL;DR of the design doc for management", "Give a tl;dr of the design document for management", bundle=DOC)
add(c, "Key decisions and rollout plan", "Summarize the key decisions and the rollout plan in the design document", bundle=DOC)
add(c, "Design doc: summary and open questions", "Summarize the design document and its open questions", bundle=DOC)

# G. Data and incident analysis (dataset CSVs)
c = "Data analysis"
add(c, "Incident telemetry: anomalies, risk and report",
    "Analyze the incident: detect anomalies, research likely causes, assess risk and write a report",
    dataset="incident_telemetry.csv")
add(c, "Server metrics: outliers", "Detect anomalies and outliers in the server metrics", dataset="server_metrics.csv")
add(c, "Payments data: data quality check", "Assess the data quality of the payments transactions: missing values and duplicates",
    dataset="payments_transactions.csv")
add(c, "Server metrics: statistics and correlations", "Profile the server metrics and find statistical correlations",
    dataset="server_metrics.csv")
add(c, "Telemetry: verified outliers and risk", "Detect anomalies in the incident telemetry, verify them independently and assess risk",
    dataset="incident_telemetry.csv")
add(c, "Payments data: risk assessment", "Detect anomalies in the payments transactions and assess which components are at risk",
    dataset="payments_transactions.csv")

# H. Cross-domain (AI planner composes several workflows)
c = "Cross-domain (AI-planned)"
add(c, "Engineering health: delivery and cloud cost",
    "Give me an engineering health check: our DORA delivery metrics and what is driving cloud cost.",
    bundle=[DEL, COST], files=["deployments.csv", "incidents.csv", "billing.csv"], planner="auto")
add(c, "Security review: secrets, vulnerabilities and access",
    "Security review: leaked secrets, vulnerable dependencies and risky user access.",
    bundle=[REL, ACC], files=["config.py", "requirements.txt", "package.json", "advisories.json", "iam_users.csv"], planner="auto")
add(c, "Weekly ops review: SLOs, cost and capacity",
    "Weekly operations review: are we meeting our SLOs, what is driving cost, and what will run out of capacity?",
    bundle=[INC, COST], files=["requests.csv", "billing.csv", "utilization.csv"], planner="auto")

assert len(S) == 50, len(S)
out = Path(__file__).resolve().parent / "scenarios.json"
out.write_text(json.dumps(S, indent=1) + "\n", encoding="utf-8", newline="\n")
print(f"wrote {len(S)} scenarios to {out}")
