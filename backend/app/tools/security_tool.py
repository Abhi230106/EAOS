"""Security and code analytics: dependency audit, secret scanning, access review, Python code
quality (AST), OpenAPI contract diff. Deterministic; no network access."""
from __future__ import annotations

import ast
import io
import json
import math
import re
import tokenize
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from packaging.version import InvalidVersion, Version

from app.tools.sre_tool import parse_ts, read_csv

# ============================================================================ dependencies
_REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*((?:===|==|~=|!=|>=|<=|>|<)\s*[^;#\s,]+"
                  r"(?:\s*,\s*(?:===|==|~=|!=|>=|<=|>|<)\s*[^;#\s,]+)*)?")
_SEMVER_EXACT = re.compile(r"^\d+\.\d+\.\d+(?:[-+][\w.]+)?$")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _parse_requirements(name: str, text: str) -> tuple[list[dict[str, Any]], list[str]]:
    deps, notes = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(("-r", "-c", "--", "-e", "git+", "http")):
            notes.append(f"{name}:{n}: '{line[:60]}' not analysed (include, option or URL requirement)")
            continue
        m = _REQ.match(line)
        if not m:
            notes.append(f"{name}:{n}: could not parse '{line[:60]}'")
            continue
        spec = (m[3] or "").replace(" ", "")
        pinned = spec.startswith("==") and "," not in spec and "*" not in spec
        deps.append({"package": _norm(m[1]), "ecosystem": "PyPI", "spec": spec or "(any)", "pinned": pinned,
                     "version": spec[2:] if pinned else None, "manifest": name, "line": n})
    return deps, notes


def _parse_package_json(name: str, text: str) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{name}: invalid JSON: {exc}") from exc
    deps = []
    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        for pkg, spec in (doc.get(section) or {}).items():
            spec = str(spec).strip()
            pinned = bool(_SEMVER_EXACT.match(spec))
            deps.append({"package": pkg.lower(), "ecosystem": "npm", "spec": spec, "pinned": pinned,
                         "version": spec if pinned else None, "manifest": name, "section": section})
    return deps, []


def _in_range(version: str, introduced: str | None, fixed: str | None) -> bool | None:
    try:
        v = Version(version)
        if introduced and v < Version(introduced):
            return False
        if fixed and v >= Version(fixed):
            return False
        return True
    except InvalidVersion:
        return None


# ============================================================================ secrets
_SECRET_RULES = [
    ("aws_access_key_id", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"), "critical"),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"), "critical"),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), "critical"),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"), "high"),
    ("stripe_live_key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{20,}\b"), "critical"),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "high"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "medium"),
    ("password_in_url", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:([^\s:/@]{4,})@[^\s/]+", re.I), "high"),
]
_ASSIGN = re.compile(r"(?i)\b([A-Za-z0-9_.-]*(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|auth|credential)"
                     r"[A-Za-z0-9_.-]*)\s*[:=]\s*['\"]?([^\s'\",;]{8,})")
_PLACEHOLDER = re.compile(r"(?i)^(\$\{|<|%\(|\{\{)|changeme|example|placeholder|dummy|your[_-]|xxx|\*\*\*|redacted|"
                          r"os\.environ|getenv|settings\.|config\.|none$|null$|true$|false$")


def _entropy(s: str) -> float:
    counts = Counter(s)
    return -sum(c / len(s) * math.log2(c / len(s)) for c in counts.values())


def _mask(s: str) -> str:
    return s[:4] + "…" + s[-2:] if len(s) > 8 else "…"


# ============================================================================ code quality
_DECISIONS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert, ast.comprehension,
              ast.match_case)
_BLOCKS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.Match)


def _complexity(fn: ast.AST) -> int:
    c = 1
    for node in ast.walk(fn):
        if node is not fn and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, _DECISIONS):
            c += 1 + (len(node.ifs) if isinstance(node, ast.comprehension) else 0)
        elif isinstance(node, ast.BoolOp):
            c += len(node.values) - 1
    return c


def _depth(node: ast.AST, level: int = 0) -> int:
    best = level
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        best = max(best, _depth(child, level + 1 if isinstance(child, _BLOCKS) else level))
    return best


# ============================================================================ OpenAPI
_METHODS = ("get", "put", "post", "delete", "patch", "head", "options")


def _resolve(spec: dict, node: Any, depth: int = 0) -> Any:
    if isinstance(node, dict) and "$ref" in node and depth < 12:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            return {}
        target: Any = spec
        for part in ref[2:].split("/"):
            target = target.get(part, {}) if isinstance(target, dict) else {}
        return _resolve(spec, target, depth + 1)
    return node


def _props(spec: dict, schema: Any, depth: int = 0) -> tuple[dict[str, Any], set[str]]:
    s = _resolve(spec, schema or {})
    if not isinstance(s, dict) or depth > 8:
        return {}, set()
    props, required = dict(s.get("properties") or {}), set(s.get("required") or [])
    for sub in s.get("allOf") or []:
        p2, r2 = _props(spec, sub, depth + 1)
        props.update(p2)
        required |= r2
    return {k: _resolve(spec, v) for k, v in props.items()}, required


def _type(schema: Any) -> str | None:
    if not isinstance(schema, dict):
        return None
    t = schema.get("type")
    if t == "array":
        return f"array<{_type(schema.get('items') or {})}>"
    return t


class SecurityTool:
    # ------------------------------------------------------------------ dependencies
    @staticmethod
    def dependency_audit(manifests: dict[str, str], advisories_text: str | None = None) -> dict[str, Any]:
        if not manifests:
            raise ValueError("no dependency manifest provided (requirements*.txt or package.json)")
        deps: list[dict[str, Any]] = []
        notes: list[str] = []
        for name, text in manifests.items():
            if name.endswith(".json"):
                d, n = _parse_package_json(name, text)
            else:
                d, n = _parse_requirements(name, text)
            deps += d
            notes += n
        if not deps:
            raise ValueError("no dependencies found in the manifests")
        by_pkg: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for d in deps:
            by_pkg[(d["ecosystem"], d["package"])].append(d)
        conflicts = [{"package": p, "ecosystem": e, "specs": sorted({x["spec"] for x in ds}),
                      "manifests": sorted({x["manifest"] for x in ds})}
                     for (e, p), ds in by_pkg.items() if len({x["spec"] for x in ds}) > 1]
        unpinned = [{"package": d["package"], "spec": d["spec"], "manifest": d["manifest"]} for d in deps if not d["pinned"]]

        vulns: list[dict[str, Any]] = []
        unverifiable: list[dict[str, Any]] = []
        checked = advisories_text is not None
        if checked:
            try:
                adv = json.loads(advisories_text)
            except ValueError as exc:
                raise ValueError(f"advisories: invalid JSON: {exc}") from exc
            advisories = adv.get("advisories", adv) if isinstance(adv, dict) else adv
            for a in advisories:
                pkg = _norm(a["package"]) if a.get("ecosystem", "PyPI") == "PyPI" else a["package"].lower()
                for d in by_pkg.get((a.get("ecosystem", "PyPI"), pkg), []):
                    if not d["pinned"]:
                        unverifiable.append({"package": d["package"], "spec": d["spec"], "advisory": a["id"]})
                        continue
                    for rng in a.get("affected", []):
                        hit = _in_range(d["version"], rng.get("introduced"), rng.get("fixed"))
                        if hit:
                            vulns.append({"package": d["package"], "version": d["version"], "manifest": d["manifest"],
                                          "advisory": a["id"], "severity": str(a.get("severity", "UNKNOWN")).upper(),
                                          "summary": a.get("summary"), "fixed_in": rng.get("fixed")})
                            break
        sev = Counter(v["severity"] for v in vulns)
        return {
            "dependencies": len(deps), "ecosystems": dict(Counter(d["ecosystem"] for d in deps)),
            "unpinned": len(unpinned), "unpinned_list": unpinned[:50], "conflicts": conflicts,
            "advisories_checked": checked, "vulnerabilities": vulns, "by_severity": dict(sev),
            "unverifiable": unverifiable, "notes": notes,
            "method": {"pinned": "PyPI '==' exact or npm exact x.y.z; anything else (ranges, ^, ~, *) is unpinned",
                       "matching": "pinned version within an advisory's [introduced, fixed) range"
                                   if checked else "not performed: no advisory file supplied (no network lookups)"},
        }

    # ---------------------------------------------------------------------- secrets
    @staticmethod
    def scan_secrets(files: dict[str, str], entropy_threshold: float = 3.5) -> dict[str, Any]:
        findings = []
        for name, text in files.items():
            for n, line in enumerate(text.splitlines(), 1):
                hit_spans: list[tuple[int, int]] = []
                for rule, rx, severity in _SECRET_RULES:
                    for m in rx.finditer(line):
                        value = m.group(1) if rule == "password_in_url" else m.group(0)
                        hit_spans.append(m.span())
                        findings.append({"file": name, "line": n, "rule": rule, "severity": severity,
                                         "match": _mask(value), "context": "test/example file" if
                                         re.search(r"(?i)test|example|fixture", name) else None})
                for m in _ASSIGN.finditer(line):
                    key, value = m.group(1), m.group(2)
                    if any(a <= m.start(2) < b for a, b in hit_spans) or _PLACEHOLDER.search(value):
                        continue
                    ent = _entropy(value)
                    if ent >= entropy_threshold:
                        findings.append({"file": name, "line": n, "rule": "high_entropy_assignment",
                                         "severity": "high", "match": f"{key}={_mask(value)}",
                                         "entropy": round(ent, 2), "context": None})
        sev = Counter(f["severity"] for f in findings)
        return {"files_scanned": len(files), "lines_scanned": sum(len(t.splitlines()) for t in files.values()),
                "findings": len(findings), "by_severity": dict(sev), "by_rule": dict(Counter(f["rule"] for f in findings)),
                "results": findings,
                "method": {"rules": [r for r, _, _ in _SECRET_RULES] + ["high_entropy_assignment"],
                           "entropy": f"credential-like assignment whose value has Shannon entropy >= {entropy_threshold} "
                                      "bits/char and is not a placeholder or environment lookup",
                           "masking": "only the first 4 and last 2 characters of a match are shown"}}

    # ----------------------------------------------------------------- access review
    @staticmethod
    def access_review(text: str, as_of: str | None = None, dormant_days: int = 90,
                      privileged_roles: list[str] | None = None,
                      sod_conflicts: list[list[str]] | None = None) -> dict[str, Any]:
        rows = read_csv(text, ["user", "roles", "account_status", "last_login", "mfa_enabled"])
        priv = {r.lower() for r in (privileged_roles or ["admin", "owner", "root", "prod-deployer", "security-admin",
                                                         "billing-admin", "db-admin"])}
        sod = [tuple(sorted(p.lower() for p in pair)) for pair in (sod_conflicts or
               [["prod-deployer", "change-approver"], ["payments-admin", "payments-auditor"],
                ["security-admin", "security-auditor"]])]
        ref = parse_ts(as_of) if as_of else datetime.now(timezone.utc)
        cutoff = ref - timedelta(days=dormant_days)
        dormant, priv_no_mfa, sod_viol, term_active, never, svc_priv = [], [], [], [], [], []
        active = 0
        for r in rows:
            roles = {x.strip().lower() for x in re.split(r"[;|]", r["roles"]) if x.strip()}
            status = r["account_status"].lower()
            mfa = r["mfa_enabled"].lower() in ("true", "yes", "1", "y")
            kind = (r.get("type") or "human").lower()
            if status != "active":
                continue
            active += 1
            if (r.get("employment_status") or "").lower() in ("terminated", "left", "inactive"):
                term_active.append({"user": r["user"], "roles": sorted(roles)})
            if not r["last_login"]:
                never.append(r["user"])
            elif parse_ts(r["last_login"]) < cutoff:
                dormant.append({"user": r["user"], "last_login": r["last_login"],
                                "days_inactive": (ref - parse_ts(r["last_login"])).days, "privileged": bool(roles & priv)})
            if roles & priv and not mfa and kind == "human":
                priv_no_mfa.append({"user": r["user"], "privileged_roles": sorted(roles & priv)})
            for pair in sod:
                if set(pair) <= roles:
                    sod_viol.append({"user": r["user"], "conflict": list(pair)})
            if kind == "service" and roles & priv:
                svc_priv.append({"user": r["user"], "privileged_roles": sorted(roles & priv)})
        dormant.sort(key=lambda d: -d["days_inactive"])
        return {
            "accounts": len(rows), "active_accounts": active, "as_of": ref.date().isoformat(),
            "dormant": dormant, "never_logged_in": never, "privileged_without_mfa": priv_no_mfa,
            "sod_violations": sod_viol, "terminated_but_active": term_active, "privileged_service_accounts": svc_priv,
            "counts": {"dormant": len(dormant), "never_logged_in": len(never), "privileged_without_mfa": len(priv_no_mfa),
                       "sod_violations": len(sod_viol), "terminated_but_active": len(term_active)},
            "policy": {"dormant_days": dormant_days, "privileged_roles": sorted(priv),
                       "sod_conflicts": [list(p) for p in sod]},
            "method": "active accounts only; dormant = last login older than dormant_days before as_of; SoD = holds "
                      "both roles of a conflicting pair; MFA rule applies to human accounts",
        }

    # ------------------------------------------------------------------ code quality
    @staticmethod
    def code_quality(files: dict[str, str], max_complexity: int = 10, max_function_lines: int = 60,
                     max_params: int = 6) -> dict[str, Any]:
        functions, issues, unparsable = [], [], []
        todo = 0
        lines_total = 0
        for name, src in files.items():
            lines_total += len(src.splitlines())
            try:
                tree = ast.parse(src, filename=name)
            except SyntaxError as exc:
                unparsable.append({"file": name, "line": exc.lineno, "error": exc.msg})
                continue
            try:
                for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                    if tok.type == tokenize.COMMENT and re.search(r"\b(TODO|FIXME|XXX|HACK)\b", tok.string):
                        todo += 1
            except (tokenize.TokenError, IndentationError):
                pass
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    a = node.args
                    params = len(a.posonlyargs) + len(a.args) + len(a.kwonlyargs) - (1 if a.args and a.args[0].arg in ("self", "cls") else 0)
                    f = {"file": name, "function": node.name, "line": node.lineno,
                         "complexity": _complexity(node), "lines": (node.end_lineno or node.lineno) - node.lineno + 1,
                         "params": params, "nesting": _depth(node)}
                    functions.append(f)
                    if f["complexity"] > max_complexity:
                        issues.append({**_loc(f), "rule": "high_complexity", "value": f["complexity"]})
                    if f["lines"] > max_function_lines:
                        issues.append({**_loc(f), "rule": "long_function", "value": f["lines"]})
                    if params > max_params:
                        issues.append({**_loc(f), "rule": "too_many_parameters", "value": params})
                    for d in a.defaults + a.kw_defaults:
                        if isinstance(d, (ast.List, ast.Dict, ast.Set)) or (
                                isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id in ("list", "dict", "set")):
                            issues.append({**_loc(f), "rule": "mutable_default_argument", "value": None})
                    if not node.name.startswith("_") and ast.get_docstring(node) is None:
                        issues.append({**_loc(f), "rule": "missing_docstring", "value": None})
                elif isinstance(node, ast.ExceptHandler) and node.type is None:
                    issues.append({"file": name, "function": None, "line": node.lineno, "rule": "bare_except", "value": None})
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                    issues.append({"file": name, "function": None, "line": node.lineno,
                                   "rule": f"use_of_{node.func.id}", "value": None})
        if not functions and not unparsable:
            raise ValueError("no Python functions found in the supplied files")
        cx = [f["complexity"] for f in functions]
        rules = Counter(i["rule"] for i in issues)
        return {
            "files": len(files), "lines": lines_total, "functions": len(functions),
            "complexity": {"mean": round(sum(cx) / len(cx), 2) if cx else None, "max": max(cx) if cx else None},
            "complex_functions": rules["high_complexity"], "issues_by_rule": dict(rules),
            "most_complex": sorted(functions, key=lambda f: -f["complexity"])[:10],
            "issues": issues[:200], "todo_comments": todo, "unparsable_files": unparsable,
            "thresholds": {"max_complexity": max_complexity, "max_function_lines": max_function_lines,
                           "max_params": max_params},
            "method": "Python AST; cyclomatic complexity = 1 + decision points (if/elif, loops, except, ternary, "
                      "assert, comprehension for/if, match case) + extra boolean operands",
        }

    # ------------------------------------------------------------------- API contract
    @staticmethod
    def api_diff(base_text: str, head_text: str) -> dict[str, Any]:
        try:
            base, head = json.loads(base_text), json.loads(head_text)
        except ValueError as exc:
            raise ValueError(f"OpenAPI documents must be JSON: {exc}") from exc
        if "paths" not in base or "paths" not in head:
            raise ValueError("both documents need a 'paths' object (OpenAPI 3)")
        breaking: list[dict[str, Any]] = []
        additive: list[dict[str, Any]] = []

        def ops(spec: dict) -> dict[tuple[str, str], dict]:
            return {(p, m): op for p, item in spec["paths"].items() for m, op in (item or {}).items() if m in _METHODS}

        bo, ho = ops(base), ops(head)
        for key in sorted(bo.keys() - ho.keys()):
            breaking.append({"change": "operation_removed", "where": f"{key[1].upper()} {key[0]}"})
        for key in sorted(ho.keys() - bo.keys()):
            additive.append({"change": "operation_added", "where": f"{key[1].upper()} {key[0]}"})
        for key in sorted(bo.keys() & ho.keys()):
            where = f"{key[1].upper()} {key[0]}"
            b, h = bo[key], ho[key]
            bp = {(x.get("in"), x.get("name")): x for x in (_resolve(base, p) for p in b.get("parameters", []))}
            hp = {(x.get("in"), x.get("name")): x for x in (_resolve(head, p) for p in h.get("parameters", []))}
            for k in sorted(hp.keys() - bp.keys(), key=str):
                (breaking if hp[k].get("required") else additive).append(
                    {"change": "required_parameter_added" if hp[k].get("required") else "optional_parameter_added",
                     "where": f"{where} {k[0]}:{k[1]}"})
            for k in sorted(bp.keys() - hp.keys(), key=str):
                breaking.append({"change": "parameter_removed", "where": f"{where} {k[0]}:{k[1]}"})
            for k in sorted(bp.keys() & hp.keys(), key=str):
                if hp[k].get("required") and not bp[k].get("required"):
                    breaking.append({"change": "parameter_became_required", "where": f"{where} {k[0]}:{k[1]}"})
                bt, ht = _type(_resolve(base, bp[k].get("schema"))), _type(_resolve(head, hp[k].get("schema")))
                if bt and ht and bt != ht:
                    breaking.append({"change": "parameter_type_changed", "where": f"{where} {k[0]}:{k[1]}",
                                     "from": bt, "to": ht})
            # request body
            bb = ((b.get("requestBody") or {}).get("content") or {}).get("application/json", {}).get("schema")
            hb = ((h.get("requestBody") or {}).get("content") or {}).get("application/json", {}).get("schema")
            bprops, breq = _props(base, bb)
            hprops, hreq = _props(head, hb)
            for f in sorted(hreq - breq):
                breaking.append({"change": "request_field_became_required" if f in bprops else "required_request_field_added",
                                 "where": f"{where} body.{f}"})
            for f in sorted(bprops.keys() & hprops.keys()):
                if _type(bprops[f]) and _type(hprops[f]) and _type(bprops[f]) != _type(hprops[f]):
                    breaking.append({"change": "request_field_type_changed", "where": f"{where} body.{f}",
                                     "from": _type(bprops[f]), "to": _type(hprops[f])})
                be, he = set(bprops[f].get("enum") or []), set(hprops[f].get("enum") or [])
                if be and he and be - he:
                    breaking.append({"change": "request_enum_value_removed", "where": f"{where} body.{f}",
                                     "removed": sorted(map(str, be - he))})
            # responses
            br, hr = b.get("responses") or {}, h.get("responses") or {}
            for code in sorted(br.keys() - hr.keys()):
                if str(code).startswith("2"):
                    breaking.append({"change": "success_response_removed", "where": f"{where} {code}"})
            for code in sorted(br.keys() & hr.keys()):
                bs = (((_resolve(base, br[code]).get("content") or {}).get("application/json") or {}).get("schema"))
                hs = (((_resolve(head, hr[code]).get("content") or {}).get("application/json") or {}).get("schema"))
                rb, _ = _props(base, bs)
                rh, _ = _props(head, hs)
                for f in sorted(rb.keys() - rh.keys()):
                    breaking.append({"change": "response_field_removed", "where": f"{where} {code} {f}"})
                for f in sorted(rh.keys() - rb.keys()):
                    additive.append({"change": "response_field_added", "where": f"{where} {code} {f}"})
                for f in sorted(rb.keys() & rh.keys()):
                    if _type(rb[f]) and _type(rh[f]) and _type(rb[f]) != _type(rh[f]):
                        breaking.append({"change": "response_field_type_changed", "where": f"{where} {code} {f}",
                                         "from": _type(rb[f]), "to": _type(rh[f])})
        bump = "major" if breaking else "minor" if additive else "none"
        bv, hv = str((base.get("info") or {}).get("version", "")), str((head.get("info") or {}).get("version", ""))
        declared = None
        try:
            vb, vh = Version(bv), Version(hv)
            declared = ("major" if vh.major > vb.major else "minor" if vh.minor > vb.minor and vh.major == vb.major
                        else "patch" if vh > vb else "none")
        except InvalidVersion:
            pass
        return {
            "base_version": bv or None, "head_version": hv or None, "operations": {"base": len(bo), "head": len(ho)},
            "breaking": len(breaking), "additive": len(additive), "breaking_changes": breaking,
            "additive_changes": additive, "required_bump": bump, "version_bump_declared": declared,
            "version_ok": None if declared is None else (bump != "major" or declared == "major"),
            "method": "operations, parameters, JSON request bodies and JSON responses compared after $ref resolution; "
                      "removals, new requirements and type changes are breaking; additions are additive",
        }


def _loc(f: dict[str, Any]) -> dict[str, Any]:
    return {"file": f["file"], "function": f["function"], "line": f["line"]}
