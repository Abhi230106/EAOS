"""Generate the synthetic demo datasets in this folder (deterministic: fixed seed).

These are SYNTHETIC data for demos and end-to-end tests, not real incidents.
Each file has a known, deliberately injected problem so the pipeline's output
can be checked against ground truth (see README.md):

* incident_telemetry.csv  - PaymentGateway latency + error spike at 3 consecutive intervals
* payments_transactions.csv - 3 very large electronics transactions, 1 missing amount
* server_metrics.csv      - web-3 memory climbing to saturation, 1 exact duplicate row

Run:  python samples/generate.py
"""
from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent


def write(name: str, header: list[str], rows: list[list]) -> None:
    with open(HERE / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def incident_telemetry(rng: random.Random) -> None:
    start = datetime(2026, 10, 1, 8, 0)
    base = {"AuthService": (45, 0.02, 35), "PaymentGateway": (120, 0.05, 50), "InventoryAPI": (85, 0.03, 40)}
    rows = []
    for i in range(20):
        ts = start + timedelta(minutes=5 * i)
        for comp, (lat, err, cpu) in base.items():
            latency = rng.gauss(lat, lat * 0.08)
            error = max(0.0, rng.gauss(err, err * 0.3))
            cpu_pct = rng.gauss(cpu, 4)
            if comp == "PaymentGateway" and i in (11, 12, 13):  # injected incident
                latency, error, cpu_pct = rng.uniform(3200, 4200), rng.uniform(15, 25), rng.uniform(92, 98)
            rows.append([ts.strftime("%Y-%m-%d %H:%M"), comp, round(latency, 1), round(error, 3), round(cpu_pct, 1)])
    write("incident_telemetry.csv", ["timestamp", "system_component", "response_time_ms", "error_rate_pct", "cpu_pct"], rows)


def payments(rng: random.Random) -> None:
    cats = {"groceries": 45, "travel": 420, "electronics": 260, "utilities": 90}
    rows = []
    for i in range(80):
        cat = list(cats)[i % 4]
        amount = round(rng.lognormvariate(0, 0.35) * cats[cat], 2)
        processing = round(rng.gauss(180, 25), 1)
        retries = rng.choice([0, 0, 0, 0, 1])
        if cat == "electronics" and i in (22, 46, 70):  # injected: very large purchases, slow processing
            amount, processing, retries = round(rng.uniform(18000, 26000), 2), round(rng.uniform(900, 1300), 1), 3
        rows.append([f"T{i + 1:04d}", cat, amount, processing, retries])
    rows[9][2] = ""  # injected: one missing amount
    write("payments_transactions.csv", ["txn_id", "merchant_category", "amount_usd", "processing_ms", "retries"], rows)


def server_metrics(rng: random.Random) -> None:
    rows = []
    for i in range(12):
        for host in ("web-1", "web-2", "web-3", "web-4"):
            cpu = rng.gauss(40, 6)
            mem = rng.gauss(55, 4)
            rps = rng.gauss(300, 30)
            if host == "web-3" and i >= 8:  # injected: memory leak saturating at the end
                mem = 80 + (i - 8) * 6 + rng.uniform(0, 1.5)
            rows.append([i, host, round(cpu, 1), round(mem, 1), round(rps, 1)])
    rows.append(list(rows[5]))  # injected: one exact duplicate row
    write("server_metrics.csv", ["interval", "host", "cpu_pct", "mem_pct", "requests_per_s"], rows)


if __name__ == "__main__":
    incident_telemetry(random.Random(20261124))
    payments(random.Random(7))
    server_metrics(random.Random(42))
    print("wrote", sorted(p.name for p in HERE.glob("*.csv")))
