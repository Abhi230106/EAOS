import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.planner.cognitive_planner import CognitivePlanner

planner = CognitivePlanner()

# Test Case 1: Simple Quality & Visualization Prompt + CSV with nulls
csv1 = """timestamp, service_name, latency, error_rate
2026-10-02 10:00:00, UserAuth, 20, 0.01
2026-10-02 10:05:00, UserAuth, , 0.01
2026-10-02 10:10:00, SearchService, 15, 0.00
"""
prompt1 = "Validate data quality, check missing values, and generate interactive chart specs."
tasks1 = planner.plan(prompt1, csv1)

print("--- TEST CASE 1 ---")
print(f"Prompt: {prompt1}")
print(f"Node count: {len(tasks1)}")
for t in tasks1:
    print(f"  {t.id}: {t.name} (Cap: {t.required_capabilities}, Deps: {t.dependencies})")

# Test Case 2: Security Incident Audit
csv2 = """timestamp, endpoint_name, access_count, threat_score
2026-10-02 10:00:00, /api/login, 45, 0.2
2026-10-02 10:05:00, /api/login, 950, 9.8
"""
prompt2 = "Perform security log incident audit, detect endpoint outliers, check system variance, research SLA benchmarks, cross-verify evidence, and assess risk matrix."
tasks2 = planner.plan(prompt2, csv2)

print("\n--- TEST CASE 2 ---")
print(f"Prompt: {prompt2}")
print(f"Node count: {len(tasks2)}")
for t in tasks2:
    print(f"  {t.id}: {t.name} (Cap: {t.required_capabilities}, Deps: {t.dependencies})")

# Test Case 3: Minimal Financial Summary
csv3 = """transaction_id, amount
101, 50.0
102, 10000.0
"""
prompt3 = "Analyze financial transaction amounts, run anomaly spike detection, and produce summary."
tasks3 = planner.plan(prompt3, csv3)

print("\n--- TEST CASE 3 ---")
print(f"Prompt: {prompt3}")
print(f"Node count: {len(tasks3)}")
for t in tasks3:
    print(f"  {t.id}: {t.name} (Cap: {t.required_capabilities}, Deps: {t.dependencies})")
