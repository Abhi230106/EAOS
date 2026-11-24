"""Generate the synthetic workflow bundles (deterministic). Each bundle is a folder of artifacts with
deliberately planted problems, described in its bundle.json ("ground_truth"). SYNTHETIC DATA, not real
systems; advisory ids use a DEMO- prefix and credentials are fake.

Run:  python samples/generate_bundles.py
"""
from __future__ import annotations

import csv
import io
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent / "bundles"


def write(bundle: str, name: str, content: str) -> None:
    d = HERE / bundle
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(content, encoding="utf-8", newline="\n")


def csv_text(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def meta(bundle: str, title: str, objective: str, ground_truth: list[str]) -> None:
    write(bundle, "bundle.json", json.dumps({"title": title, "objective": objective, "ground_truth": ground_truth,
                                             "synthetic": True}, indent=2) + "\n")


# ------------------------------------------------------------------ production incident
def sre_incident(rng: random.Random) -> None:
    b = "production_incident"
    start = datetime(2026, 11, 20, 9, 0)
    services = ["payments-api", "search-api", "checkout-web"]
    lines = []
    for minute in range(0, 150):
        t = start + timedelta(minutes=minute)
        for svc in services:
            for _ in range(rng.randint(2, 4)):
                ts = (t + timedelta(seconds=rng.randint(0, 59))).strftime("%Y-%m-%dT%H:%M:%SZ")
                lines.append((ts, f"{ts} INFO [{svc}] handled request id={rng.randint(10000, 99999)} "
                                  f"in {rng.randint(20, 180)}ms"))
            if rng.random() < 0.05:
                ts = (t + timedelta(seconds=rng.randint(0, 59))).strftime("%Y-%m-%dT%H:%M:%SZ")
                lines.append((ts, f"{ts} WARN [{svc}] slow query took {rng.randint(800, 1500)}ms"))
            if rng.random() < 0.03:
                ts = (t + timedelta(seconds=rng.randint(0, 59))).strftime("%Y-%m-%dT%H:%M:%SZ")
                lines.append((ts, f"{ts} ERROR [{svc}] cache miss storm on key user:{rng.randint(1, 999)}"))
        if 102 <= minute <= 109:  # planted: 10:42-10:49 payments-api upstream timeouts after deploy D-1043
            for _ in range(rng.randint(14, 22)):
                ts = (t + timedelta(seconds=rng.randint(0, 59))).strftime("%Y-%m-%dT%H:%M:%SZ")
                lines.append((ts, f"{ts} ERROR [payments-api] upstream timeout after 3000ms calling "
                                  f"10.0.4.{rng.randint(2, 40)}:8443 order={rng.randint(100000, 999999)}"))
            ts = (t + timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
            lines.append((ts, f"{ts} ERROR [payments-api] connection pool exhausted (max=10)"))
    lines.sort()
    write(b, "app.log", "\n".join(line for _, line in lines) + "\n")

    rows = []
    for minute in range(0, 150, 5):
        t = (start + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for svc, base in (("payments-api", 4000), ("search-api", 9000), ("checkout-web", 2500)):
            req = base + rng.randint(-300, 300)
            err = rng.randint(0, 3)
            lat = rng.randint(120, 220)
            if svc == "payments-api" and 100 <= minute <= 110:
                err, lat = rng.randint(380, 520), rng.randint(2600, 3100)
            rows.append([t, svc, req, err, lat])
    write(b, "requests.csv", csv_text(["timestamp", "service", "requests", "errors", "latency_p95_ms"], rows))
    write(b, "deploys.csv", csv_text(
        ["timestamp", "service", "change_id", "type", "author", "description"],
        [["2026-11-20T09:10:00Z", "search-api", "D-1039", "deploy", "mira", "ranking model v14"],
         ["2026-11-20T10:05:00Z", "checkout-web", "D-1041", "deploy", "omar", "new address form"],
         ["2026-11-20T10:30:00Z", "payments-api", "CFG-221", "config", "lee", "raise log level to INFO"],
         ["2026-11-20T10:38:00Z", "payments-api", "D-1043", "deploy", "lee", "lower connection pool to 10; new retry policy"],
         ["2026-11-20T11:15:00Z", "search-api", "D-1044", "deploy", "mira", "synonym list update"]]))
    meta(b, "Payments outage on 2026-11-20",
         "Investigate the payments outage: analyse the logs and SLOs, find which change caused it and draft a postmortem",
         ["payments-api error burst ~10:42-10:50 (upstream timeouts, pool exhausted)",
          "payments-api breaches the 99.9% SLO (errors spike 10:40-10:50); search-api within budget",
          "top candidate cause: deploy D-1043 (4 min before onset, same service)"])


# ------------------------------------------------------------------ release readiness
GIT_FILES = ["payments/charge.py", "payments/refund.py", "payments/models.py", "api/routes.py", "api/schemas.py",
             "core/config.py", "README.md", "tests/test_charge.py", "tests/test_refund.py"]


def release(rng: random.Random) -> None:
    b = "release_readiness"
    authors = ["Lee Park <lee@example.com>", "Mira Shah <mira@example.com>", "Omar Ali <omar@example.com>"]
    t = datetime(2026, 10, 1, 9, 0)
    out = []
    for i in range(36):
        t += timedelta(hours=rng.randint(6, 30))
        sha = f"{rng.getrandbits(160):040x}"
        author = authors[i % 3] if i % 5 else authors[0]
        files = ["payments/charge.py"] if i % 2 == 0 else [rng.choice(GIT_FILES[:7])]  # planted hotspot: charge.py
        if i % 4 == 0:
            files.append("tests/test_charge.py")
        if i == 30:  # planted: big, wide change with no tests
            files = GIT_FILES[:7] + ["payments/ledger.py", "payments/fx.py", "payments/limits.py", "api/admin.py",
                                     "core/flags.py"]
        out += [f"commit {sha}", f"Author: {author}", t.strftime("Date:   %a %b %d %H:%M:%S %Y +0000"), "",
                f"    {'Refactor payment pipeline' if i == 30 else 'Change ' + str(i)}", ""]
        for f in files:
            big = i == 30
            out.append(f"{rng.randint(60, 140) if big else rng.randint(2, 60)}\t{rng.randint(20, 90) if big else rng.randint(0, 25)}\t{f}")
        out.append("")
    write(b, "git_log.txt", "\n".join(out))

    cases = [("payments.ChargeTest", "test_charge_success", 0.12, None),
             ("payments.ChargeTest", "test_charge_declined", 0.09, None),
             ("payments.ChargeTest", "test_currency_rounding", 0.05, "AssertionError: expected 10.01 got 10.0"),
             ("payments.RefundTest", "test_partial_refund", 0.31, None),
             ("payments.RefundTest", "test_refund_idempotency", 1.84, "AssertionError: duplicate refund created"),
             ("api.RoutesTest", "test_get_order", 0.21, None), ("api.RoutesTest", "test_retry_backoff", 4.2, None),
             ("api.RoutesTest", "test_pagination", 0.07, None), ("core.ConfigTest", "test_defaults", 0.01, None)]
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<testsuites>', '  <testsuite name="unit" tests="9">']
    for cls, name, secs, fail in cases:
        if fail:
            xml += [f'    <testcase classname="{cls}" name="{name}" time="{secs}">',
                    f'      <failure message="{fail}">{fail}</failure>', '    </testcase>']
        else:
            xml.append(f'    <testcase classname="{cls}" name="{name}" time="{secs}"/>')
    xml += ['    <testcase classname="api.RoutesTest" name="test_legacy_export" time="0"><skipped/></testcase>',
            '  </testsuite>', '</testsuites>']
    write(b, "junit.xml", "\n".join(xml) + "\n")

    hist = []
    for build in range(1, 21):
        commit = f"c{(build + 1) // 2:03d}"  # two builds per commit (re-runs)
        for _, name, _, _ in cases:
            status = "passed"
            if name == "test_retry_backoff" and build in (4, 9, 13, 18):  # planted flaky test
                status = "failed"
            if name in ("test_currency_rounding", "test_refund_idempotency") and build >= 19:  # broken by last commit
                status = "failed"
            hist.append([f"b{build:03d}", commit, name, status, rng.randint(10, 4000)])
    write(b, "test_history.csv", csv_text(["build_id", "commit", "test", "status", "duration_ms"], hist))

    write(b, "requirements.txt", "# service dependencies\nflask>=2.0\nrequests==2.25.0\npyyaml==5.3.1\n"
                                 "sqlalchemy==2.0.48\ngunicorn==23.0.0\npydantic==2.11.10\n")
    write(b, "package.json", json.dumps({"name": "payments-console", "version": "1.4.0",
                                          "dependencies": {"react": "18.3.1", "lodash": "^4.17.15", "axios": "1.7.9"},
                                          "devDependencies": {"vite": "6.4.6"}}, indent=2) + "\n")
    write(b, "advisories.json", json.dumps({"advisories": [
        {"id": "DEMO-2026-0101", "package": "requests", "ecosystem": "PyPI", "severity": "HIGH",
         "summary": "Proxy credentials leaked on redirect (demo advisory)", "affected": [{"introduced": "2.3.0", "fixed": "2.31.0"}]},
        {"id": "DEMO-2026-0102", "package": "pyyaml", "ecosystem": "PyPI", "severity": "CRITICAL",
         "summary": "Arbitrary code execution in full_load (demo advisory)", "affected": [{"introduced": "0", "fixed": "5.4"}]},
        {"id": "DEMO-2026-0103", "package": "lodash", "ecosystem": "npm", "severity": "HIGH",
         "summary": "Prototype pollution (demo advisory)", "affected": [{"introduced": "0", "fixed": "4.17.21"}]},
        {"id": "DEMO-2026-0104", "package": "axios", "ecosystem": "npm", "severity": "MEDIUM",
         "summary": "SSRF via absolute URL (demo advisory)", "affected": [{"introduced": "1.0.0", "fixed": "1.7.4"}]}]},
        indent=2) + "\n")

    order = {"type": "object", "required": ["id", "amount"], "properties": {
        "id": {"type": "string"}, "amount": {"type": "number"}, "currency": {"type": "string"},
        "customer_email": {"type": "string"}, "status": {"type": "string", "enum": ["open", "paid", "refunded"]}}}
    base = {"openapi": "3.0.3", "info": {"title": "Payments API", "version": "1.4.0"},
            "paths": {"/orders/{id}": {"get": {"parameters": [{"name": "id", "in": "path", "required": True,
                                                              "schema": {"type": "string"}}],
                                               "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Order"}}}}}}},
                      "/orders": {"post": {"requestBody": {"content": {"application/json": {"schema": {
                          "type": "object", "required": ["amount"], "properties": {"amount": {"type": "number"},
                                                                                     "currency": {"type": "string"}}}}}},
                                           "responses": {"201": {"description": "created"}}}},
                      "/refunds": {"post": {"responses": {"201": {"description": "created"}}}}},
            "components": {"schemas": {"Order": order}}}
    head = json.loads(json.dumps(base))
    head["info"]["version"] = "1.5.0"  # planted: breaking changes but only a minor bump
    del head["components"]["schemas"]["Order"]["properties"]["customer_email"]
    head["paths"]["/orders"]["post"]["requestBody"]["content"]["application/json"]["schema"]["required"].append("currency")
    del head["paths"]["/refunds"]
    head["paths"]["/orders/{id}/receipt"] = {"get": {"responses": {"200": {"description": "pdf"}}}}
    write(b, "openapi_base.json", json.dumps(base, indent=2) + "\n")
    write(b, "openapi_head.json", json.dumps(head, indent=2) + "\n")

    write(b, "charge.py", '''"""Payment charging."""
import json


def charge(order, card, retries=[], options={}):
    try:
        if order["amount"] <= 0:
            return None
        if card.get("expired"):
            if options.get("allow_expired") and order["currency"] in ("USD", "EUR"):
                return {"status": "review"}
            elif order.get("vip"):
                return {"status": "review"}
            else:
                return {"status": "declined"}
        for attempt in range(3):
            if attempt > 0 and retries:
                if retries[-1] == "timeout" or retries[-1] == "reset":
                    continue
            result = eval(card.get("processor_rule", "True"))  # TODO remove eval
            if result and order.get("amount") < 10000:
                return {"status": "paid"}
            elif result:
                return {"status": "review"}
        return {"status": "failed"}
    except:
        return {"status": "error"}


def refund_total(refunds):
    return sum(r["amount"] for r in refunds if r.get("status") == "done")
''')
    write(b, "config.py", '''"""Service configuration (demo: contains planted FAKE secrets)."""
import os

DATABASE_URL = "postgresql://payments:Sup3rS3cretPwd@db.internal:5432/payments"
AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLQ"
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY")
webhook_signing_secret = "whsec_9fK2LmQ8vRt4XyZ7pN3aB6cD1eF0gH5j"
FEATURE_FLAGS = {"new_checkout": True}
''')
    meta(b, "Payments release 1.5.0 readiness",
         "Check if the payments release is ready to ship: tests, dependencies, secrets, code quality, API changes and change risk, then decide go or no-go",
         ["2 failing tests (test_currency_rounding, test_refund_idempotency); flaky: test_retry_backoff",
          "vulnerable: requests==2.25.0 (HIGH), pyyaml==5.3.1 (CRITICAL); lodash unpinned so unverifiable",
          "secrets in config.py: password in DB URL, AWS key, high-entropy webhook secret",
          "charge() complexity > 10, uses eval, bare except, mutable defaults",
          "API: removed response field, new required request field, removed /refunds; only a minor bump 1.4.0 -> 1.5.0",
          "hotspot payments/charge.py; one wide, untested refactor commit",
          "expected decision: NO-GO"])


# ------------------------------------------------------------------ delivery performance
def delivery(rng: random.Random) -> None:
    b = "delivery_performance"
    start = datetime(2026, 10, 1, 9, 0)
    rows, inc = [], []
    n = 0
    for day in range(56):
        for svc, per_day in (("payments-api", 0.7), ("search-api", 1.4), ("checkout-web", 0.35)):
            for _ in range(int(per_day) + (rng.random() < per_day % 1)):
                n += 1
                at = start + timedelta(days=day, hours=rng.randint(0, 9), minutes=rng.randint(0, 59))
                lead = timedelta(hours=rng.choice([3, 6, 12, 20, 30, 48, 72]))
                status = "success"
                if svc == "checkout-web" and rng.random() < 0.35:  # planted: checkout fails often
                    status = rng.choice(["failed", "rolled_back"])
                elif rng.random() < 0.06:
                    status = "failed"
                caused = status == "success" and rng.random() < 0.03
                rows.append([f"DEP-{n:04d}", svc, at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             (at - lead).strftime("%Y-%m-%dT%H:%M:%SZ"), status, "true" if caused else "false"])
                if status != "success" or caused:
                    opened = at + timedelta(minutes=rng.randint(2, 20))
                    inc.append([f"INC-{len(inc) + 1:03d}", svc, opened.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                (opened + timedelta(minutes=rng.randint(25, 240))).strftime("%Y-%m-%dT%H:%M:%SZ")])
    write(b, "deployments.csv", csv_text(["deploy_id", "service", "deployed_at", "first_commit_at", "status",
                                          "caused_incident"], rows))
    write(b, "incidents.csv", csv_text(["incident_id", "service", "opened_at", "resolved_at"], inc))
    meta(b, "Delivery performance, Oct-Nov 2026", "Report our DORA metrics for the last two months",
         ["about 2.4 deploys/day across three services", "checkout-web: about 35% of its deploys fail or roll back "
          "(other services about 6%)", "incidents resolved in 25-240 minutes"])


# ------------------------------------------------------------------ cost and capacity
def finops(rng: random.Random) -> None:
    b = "cloud_cost_capacity"
    start = datetime(2026, 9, 1)
    rows = []
    for day in range(60):
        d = (start + timedelta(days=day)).strftime("%Y-%m-%d")
        growth = 1 + (0.45 if day >= 30 else 0)  # planted: compute +45% in the second half
        rows.append([d, "compute", "platform", "i-web-fleet", round(820 * growth + rng.uniform(-40, 40), 2), 24])
        rows.append([d, "database", "payments", "db-primary", round(410 + rng.uniform(-15, 15), 2), 24])
        rows.append([d, "storage", "data", "s3-lake", round(150 + day * 0.8 + rng.uniform(-5, 5), 2), 1])
        wh = 300 + rng.uniform(-20, 20)
        if day == 41:
            wh = 2900  # planted: runaway warehouse query
        rows.append([d, "data-warehouse", "data", "wh-analytics", round(wh, 2), 1])
        rows.append([d, "compute", "", "i-orphan-gpu", 96.0, 0])  # planted: untagged, idle GPU box
    write(b, "billing.csv", csv_text(["date", "service", "team", "resource_id", "cost_usd", "usage_quantity"], rows))
    util = []
    t0 = datetime(2026, 10, 1)
    for day in range(0, 50):
        ts = (t0 + timedelta(days=day)).strftime("%Y-%m-%dT00:00:00Z")
        util.append([ts, "db-primary-disk", round(52 + 0.55 * day + rng.uniform(-1.2, 1.2), 2)])  # planted: rising
        util.append([ts, "web-cpu", round(41 + rng.uniform(-6, 6), 2)])
        util.append([ts, "cache-memory", round(60 + 0.08 * day + rng.uniform(-9, 9), 2)])
    write(b, "utilization.csv", csv_text(["timestamp", "resource", "utilization_pct"], util))
    meta(b, "Cloud cost and capacity review", "Review our cloud costs and forecast capacity: what is driving spend and what will run out first",
         ["data-warehouse spike on 2026-10-12", "compute up ~45% in the second half", "untagged idle GPU "
          "i-orphan-gpu costing $96/day", "db-primary-disk reaches 85% in roughly 10 days; others flat/noisy"])


# ------------------------------------------------------------------ access review
def access(rng: random.Random) -> None:
    b = "access_review"
    users = [
        ["alice", "admin;security-admin", "active", "2026-11-20", "true", "human", "employed"],
        ["bob", "prod-deployer;change-approver", "active", "2026-11-18", "true", "human", "employed"],
        ["carol", "admin", "active", "2026-11-21", "false", "human", "employed"],
        ["dave", "developer", "active", "2026-03-02", "true", "human", "employed"],
        ["erin", "developer;db-admin", "active", "2026-11-10", "true", "human", "terminated"],
        ["frank", "viewer", "active", "", "false", "human", "employed"],
        ["svc-ci", "prod-deployer", "active", "2026-11-24", "false", "service", ""],
        ["grace", "payments-admin;payments-auditor", "active", "2026-11-19", "true", "human", "employed"],
        ["heidi", "admin", "disabled", "2025-01-10", "false", "human", "terminated"],
    ]
    for i in range(30):
        users.append([f"user{i:02d}", rng.choice(["developer", "viewer", "analyst"]), "active",
                      f"2026-11-{rng.randint(1, 24):02d}", "true", "human", "employed"])
    write(b, "iam_users.csv", csv_text(["user", "roles", "account_status", "last_login", "mfa_enabled", "type",
                                        "employment_status"], users))
    meta(b, "Quarterly access review (as of 2026-11-25)", "Run our quarterly access review on the IAM export",
         ["dormant: dave (since 2026-03-02); never logged in: frank", "admin without MFA: carol",
          "SoD conflicts: bob (prod-deployer + change-approver), grace (payments-admin + payments-auditor)",
          "terminated but active: erin", "privileged service account: svc-ci"])


# ------------------------------------------------------------------ document summary
def document() -> None:
    b = "design_doc_summary"
    write(b, "document.md", """# Payments platform: retry and idempotency design (v2)

## Context
Card networks time out roughly once in every few thousand authorisations. The current payments service retries a
failed authorisation immediately, up to three times, without an idempotency key. During the 2026-11-20 incident this
created duplicate charges for 41 customers when the upstream processor slowed down.

## Decision
Every charge request carries an idempotency key generated by the client and stored for 24 hours. Retries use
exponential backoff with jitter, starting at 200 ms and capped at 5 seconds, for at most four attempts. A request
that arrives with a known key returns the stored result instead of charging again.

## Consequences
Duplicate charges become impossible for retried requests. The service needs a new table for idempotency keys,
estimated at 2 GB per month at current volume. Clients must be updated to send the key; requests without a key are
rejected after a 30-day grace period.

## Rollout
Phase 1 ships the table and server-side checks behind a flag. Phase 2 updates the web and mobile clients. Phase 3
turns on rejection of key-less requests. Each phase needs sign-off from the payments on-call lead.

## Open questions
Whether refunds should share the same key space as charges, and how long to keep keys for disputed payments.
""")
    meta(b, "Design doc: retry and idempotency", "Summarize the design document",
         ["model-generated summary; key facts: idempotency keys kept 24 h, backoff 200 ms -> 5 s, max 4 attempts, "
          "41 duplicate charges in the incident, 30-day grace period, 3 rollout phases"])


def generate(out: Path = HERE, seed: int = 0) -> list[str]:
    """Write every bundle into ``out``. ``seed`` 0 reproduces the committed bundles; other seeds keep the
    planted problems but draw different background noise (used by eval/ to test detection on unseen data)."""
    global HERE
    previous, HERE = HERE, Path(out)
    try:
        sre_incident(random.Random(11 + seed))
        release(random.Random(22 + seed))
        delivery(random.Random(33 + seed))
        finops(random.Random(44 + seed))
        access(random.Random(55 + seed))
        document()
        return sorted(p.name for p in HERE.iterdir() if p.is_dir())
    finally:
        HERE = previous


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=0, help="noise seed offset (0 = the committed bundles)")
    ap.add_argument("--out", type=Path, default=HERE, help="output folder (default: samples/bundles)")
    a = ap.parse_args()
    print("bundles:", generate(a.out, a.seed))
