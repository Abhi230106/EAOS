"""Release-engineering agents: change risk, tests, dependencies, secrets, code quality, API contract, gatekeeper."""
from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.common import (
    ARTIFACT, ARTIFACT_LIST, NUM, findings_from, OBJ, STANDARD_OUTPUT, STR, call_tool, done, pick_source, schema, select_artifacts,
)
from app.core.errors import EAOSError, ErrorCode


class ChangeRiskAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-change-risk", "Change Risk Analyst",
            "Analyses `git log --numstat` history: churn per file, hotspots (change frequency x churn), single-owner "
            "files, and risky commits (large, wide, touching hotspots, or changing source without tests).",
            ["change_risk_analysis", "code_churn_analysis", "hotspot_detection"],
            permitted_tools=("delivery_tool",),
            input_schema=schema(source=ARTIFACT, large_change_lines=NUM, wide_change_files=NUM),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "git_log.txt", ["git_log*", "*numstat*"])
        r = await call_tool(ctx, "delivery_tool", "change_risk", numstat_text=text,
                            large_change_lines=int(ctx.inputs.get("large_change_lines", 400)),
                            wide_change_files=int(ctx.inputs.get("wide_change_files", 10)))
        findings = {"artifact": name, "commits": r["commits"], "authors": r["authors"],
                    "high_risk_commits": r["high_risk_commits"], "risky_commits": len(r["risky_commits"]),
                    "top_hotspots": [h["path"] for h in r["hotspots"][:5]],
                    "single_owner_files": r["single_owner_files"][:5]}
        summary = (f"{r['commits']} commits by {r['authors']} author(s); {r['high_risk_commits']} high-risk and "
                   f"{len(r['risky_commits']) - r['high_risk_commits']} medium-risk commit(s); top hotspot: "
                   f"{r['hotspots'][0]['path'] if r['hotspots'] else 'none'}.")
        return done(findings, summary, r)


class TestReliabilityAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-test-reliability", "Test Reliability Analyst",
            "Reads JUnit XML (failures, errors, skips, slowest tests) or a test-history CSV (failure rates and flaky "
            "tests that both passed and failed on the same commit).",
            ["test_analysis", "flaky_test_detection"],
            permitted_tools=("delivery_tool",), input_schema=schema(source=ARTIFACT, history_source=ARTIFACT),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        reports = {}
        for default, key in (("junit.xml", "source"), ("test_history.csv", "history_source")):
            name = ctx.inputs.get(key) or default
            if name in ctx.artifacts:
                reports[name] = await call_tool(ctx, "delivery_tool", "test_report", text=ctx.artifacts[name])
        if not reports:
            name, text = pick_source(ctx, "junit.xml", ["*.xml", "*test*.csv"])
            reports[name] = await call_tool(ctx, "delivery_tool", "test_report", text=text)
        junit = next((r for r in reports.values() if r["format"] == "junit"), None)
        hist = next((r for r in reports.values() if r["format"] == "history"), None)
        latest = junit or hist
        findings = {"artifacts": sorted(reports), "tests": latest["tests"], "failed": latest["failed"],
                    "errors": latest.get("errors", 0), "pass_rate": latest["pass_rate"],
                    "failing_tests": [t["test"] for t in latest["failing_tests"]][:20],
                    "flaky_tests": None if hist is None else [f["test"] for f in hist["flaky_tests"]]}
        flaky = "unknown (no history)" if hist is None else str(len(hist["flaky_tests"]))
        summary = (f"{latest['tests']} tests: {latest['failed']} failed, {latest.get('errors', 0)} errors "
                   f"(pass rate {latest['pass_rate']:.1%}); flaky: {flaky}.")
        return done(findings, summary, reports)


class DependencyAuditorAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-dependency-auditor", "Dependency & Vulnerability Auditor",
            "Inventories requirements*.txt / package.json dependencies, flags unpinned ranges and conflicting "
            "declarations, and matches pinned versions against a supplied advisory file (no network lookups).",
            ["dependency_audit", "vulnerability_matching", "supply_chain_security"],
            permitted_tools=("security_tool",), input_schema=schema(sources=ARTIFACT_LIST, advisories=ARTIFACT),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        manifests = select_artifacts(ctx, ["requirements*.txt", "package.json", "*requirements*.txt"])
        if not manifests:
            raise EAOSError(ErrorCode.INVALID_INPUT, "no requirements*.txt or package.json artifact in this run",
                            retryable=False)
        adv_name = ctx.inputs.get("advisories") or next((n for n in ctx.artifacts if "advisor" in n.lower()), None)
        adv = ctx.artifact(adv_name) if adv_name else None
        r = await call_tool(ctx, "security_tool", "dependency_audit", manifests=manifests, advisories_text=adv)
        findings = {"manifests": sorted(manifests), "dependencies": r["dependencies"], "unpinned": r["unpinned"],
                    "conflicts": len(r["conflicts"]), "advisories_checked": r["advisories_checked"],
                    "by_severity": r["by_severity"],
                    "vulnerable_packages": sorted({f"{v['package']}=={v['version']}" for v in r["vulnerabilities"]})}
        vul = (f"{len(r['vulnerabilities'])} known vulnerabilit(ies) {r['by_severity']}" if r["advisories_checked"]
               else "vulnerability matching not performed (no advisory file)")
        summary = f"{r['dependencies']} dependencies, {r['unpinned']} unpinned, {len(r['conflicts'])} conflict(s); {vul}."
        return done(findings, summary, r)


class SecretScannerAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-secret-scanner", "Secret Scanner",
            "Scans code, config and logs for leaked credentials (cloud keys, tokens, private keys, JWTs, passwords "
            "in URLs) and high-entropy secret assignments; matches are always masked.",
            ["secret_detection", "credential_leak_scanning"],
            permitted_tools=("security_tool",), input_schema=schema(sources=ARTIFACT_LIST),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        files = select_artifacts(ctx, ["*"])
        if not files and ctx.dataset_csv:
            files = {"dataset": ctx.dataset_csv}
        if not files:
            raise EAOSError(ErrorCode.INVALID_INPUT, "no artifacts to scan", retryable=False)
        r = await call_tool(ctx, "security_tool", "scan_secrets", files=files)
        findings = {"files_scanned": r["files_scanned"], "findings": r["findings"], "by_severity": r["by_severity"],
                    "locations": [f"{x['file']}:{x['line']} {x['rule']}" for x in r["results"]][:30]}
        summary = (f"{r['findings']} potential secret(s) in {r['files_scanned']} file(s) {r['by_severity']}."
                   if r["findings"] else f"No secrets found in {r['files_scanned']} file(s).")
        return done(findings, summary, r)


class CodeQualityAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-code-quality", "Code Quality Analyst",
            "Static analysis of Python source via the AST: cyclomatic complexity, function length, parameters and "
            "nesting per function; flags bare except, mutable defaults, eval/exec and missing docstrings.",
            ["static_analysis", "code_complexity_analysis", "code_review_assist"],
            permitted_tools=("security_tool",), input_schema=schema(sources=ARTIFACT_LIST, max_complexity=NUM),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        files = select_artifacts(ctx, ["*.py"])
        if not files:
            raise EAOSError(ErrorCode.INVALID_INPUT, "no Python (*.py) artifacts in this run", retryable=False)
        r = await call_tool(ctx, "security_tool", "code_quality", files=files,
                            max_complexity=int(ctx.inputs.get("max_complexity", 10)))
        findings = {"files": r["files"], "functions": r["functions"], "complexity": r["complexity"],
                    "complex_functions": r["complex_functions"], "issues_by_rule": r["issues_by_rule"],
                    "most_complex": [f"{f['file']}:{f['function']} ({f['complexity']})" for f in r["most_complex"][:5]]}
        summary = (f"{r['functions']} functions in {r['files']} file(s); mean complexity {r['complexity']['mean']}, "
                   f"max {r['complexity']['max']}; {r['complex_functions']} above the limit; "
                   f"{sum(r['issues_by_rule'].values())} issue(s).")
        return done(findings, summary, r)


class APIContractGuardianAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-api-guardian", "API Contract Guardian",
            "Diffs two OpenAPI 3 documents (base vs head) and classifies breaking and additive changes; derives the "
            "required semantic-version bump and checks it against the declared version.",
            ["api_contract_diff", "breaking_change_detection"],
            permitted_tools=("security_tool",), input_schema=schema(base=ARTIFACT, head=ARTIFACT),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        base = ctx.artifact(ctx.inputs.get("base") or "openapi_base.json")
        head = ctx.artifact(ctx.inputs.get("head") or "openapi_head.json")
        r = await call_tool(ctx, "security_tool", "api_diff", base_text=base, head_text=head)
        findings = {"breaking": r["breaking"], "additive": r["additive"], "required_bump": r["required_bump"],
                    "version_bump_declared": r["version_bump_declared"], "version_ok": r["version_ok"],
                    "breaking_changes": [f"{c['change']}: {c['where']}" for c in r["breaking_changes"]][:20]}
        change = f"{r['base_version']} -> {r['head_version']}"
        if r["version_ok"] is None:
            verdict = f"These need a {r['required_bump']} version bump (the declared versions could not be compared)."
        elif r["version_ok"]:
            verdict = (f"These need a {r['required_bump']} version bump, and {change} "
                       f"({r['version_bump_declared']}) is enough.")
        else:
            verdict = (f"These need a {r['required_bump']} version bump, but {change} is only a "
                       f"{r['version_bump_declared']} bump, so existing API users could break without warning.")
        summary = (f"{r['breaking']} breaking change(s) (existing API users must change their code) and "
                   f"{r['additive']} additive change(s). {verdict}")
        return done(findings, summary, r)


class ReleaseGatekeeperAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-release-gatekeeper", "Release Gatekeeper",
            "Turns release evidence (tests, dependencies, secrets, API contract, code quality, change risk) into a "
            "GO / NO-GO / GO-WITH-RISKS decision with explicit gates; missing evidence is never counted as a pass.",
            ["release_readiness", "quality_gate_evaluation"],
            permitted_tools=("delivery_tool",),
            input_schema=schema(tests=findings_from("test_analysis"), dependencies=findings_from("dependency_audit"),
                                secrets=findings_from("secret_detection"), api=findings_from("api_contract_diff"),
                                code_quality=findings_from("static_analysis"),
                                change_risk=findings_from("change_risk_analysis"), policy=OBJ),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        evidence = {k: ctx.inputs.get(k) for k in ("tests", "dependencies", "secrets", "api", "code_quality",
                                                    "change_risk") if ctx.inputs.get(k) is not None}
        r = await call_tool(ctx, "delivery_tool", "release_gate", evidence=evidence, policy=ctx.inputs.get("policy"))
        findings = {"decision": r["decision"], "blocking_failures": r["blocking_failures"],
                    "warnings": r["warnings"], "not_evaluated": r["not_evaluated"],
                    "unavailable_evidence": ctx.unavailable_inputs}
        quote = lambda names: ", ".join(f"'{n}'" for n in names)  # noqa: E731
        parts = [f"Release decision: {r['decision']}."]
        if r["blocking_failures"]:
            parts.append(f"Requirements not met: {quote(r['blocking_failures'])}.")
        if r["warnings"]:
            parts.append(f"Warnings (do not block on their own): {quote(r['warnings'])}.")
        if r["not_evaluated"]:
            parts.append(f"Not checked, no evidence: {quote(r['not_evaluated'])}.")
        return done(findings, " ".join(parts), r)
