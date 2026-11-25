"""Generate the report diagrams as SVG (standard library only):  python docs/diagrams/make_diagrams.py

Each diagram has its own light background so it reads the same in Word, PDF, slides and dark-mode viewers.
Content follows docs/architecture.md; update both together.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
BG, INK, MUTED, LINE = "#FBF8F2", "#2B2620", "#6E665B", "#8A7F70"
BOX, ACCENT, ACCENT_BG, MODEL, MODEL_BG = "#FFFFFF", "#2F6F62", "#E3F0EC", "#6B4FA0", "#EEE8F7"
WARN, WARN_BG, ERR, ERR_BG, GROUP = "#9A4A12", "#FBEBDD", "#A12F2F", "#F8E1E1", "#F2ECE2"
FONT = "Segoe UI, Helvetica, Arial, sans-serif"
STYLES = {"plain": (BOX, LINE, INK), "accent": (ACCENT_BG, ACCENT, INK), "model": (MODEL_BG, MODEL, INK),
          "warn": (WARN_BG, WARN, INK), "err": (ERR_BG, ERR, INK), "ok": (ACCENT_BG, ACCENT, INK)}


class SVG:
    def __init__(self, w: int, h: int, title: str):
        self.w, self.h, self.items, self.boxes = w, h, [], {}
        self.items.append(f'<rect width="{w}" height="{h}" fill="{BG}"/>')
        self.text(24, 34, title, size=18, weight="600")

    def text(self, x, y, s, *, size=13, weight="400", color=INK, anchor="start", italic=False):
        style = ' font-style="italic"' if italic else ""
        self.items.append(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
                          f'fill="{color}" text-anchor="{anchor}"{style}>{escape(s)}</text>')

    def group(self, x, y, w, h, label):
        self.items.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{GROUP}" stroke="{LINE}" '
                          f'stroke-dasharray="5 4"/>')
        self.text(x + 12, y + 20, label, size=12, weight="600", color=MUTED)

    def box(self, key, x, y, w, h, lines, style="plain", size=13):
        fill, stroke, ink = STYLES[style]
        self.items.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" '
                          f'stroke-width="1.5"/>')
        lines = [lines] if isinstance(lines, str) else lines
        total = len(lines) * (size + 4)
        ty = y + h / 2 - total / 2 + size
        for i, line in enumerate(lines):
            bold = i == 0
            self.text(x + w / 2, ty + i * (size + 4), line, size=size if bold else size - 1,
                      weight="600" if bold else "400", color=ink if bold else MUTED, anchor="middle")
        self.boxes[key] = (x, y, w, h)

    def _edge(self, key, side):
        x, y, w, h = self.boxes[key]
        return {"r": (x + w, y + h / 2), "l": (x, y + h / 2), "t": (x + w / 2, y), "b": (x + w / 2, y + h)}[side]

    def arrow(self, a, b, sa="r", sb="l", label=None, color=LINE, dashed=False, via=None, lx=0, ly=-6,
              start=None, end=None):
        (x1, y1), (x2, y2) = start or self._edge(a, sa), end or self._edge(b, sb)
        pts = [(x1, y1)] + (via or []) + [(x2, y2)]
        d = "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        dash = ' stroke-dasharray="6 4"' if dashed else ""
        mid = color.lstrip("#")
        self.items.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash} '
                          f'marker-end="url(#arrow{mid})"/>')
        self._markers.add(color)
        if label:
            (px, py), (qx, qy) = pts[len(pts) // 2 - 1], pts[len(pts) // 2]
            self.text((px + qx) / 2 + lx, (py + qy) / 2 + ly, label, size=11, color=MUTED, anchor="middle")

    _markers: set = set()

    def save(self, name):
        defs = "".join(f'<marker id="arrow{c.lstrip("#")}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                       f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
                       for c in sorted(self._markers))
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
               f'viewBox="0 0 {self.w} {self.h}"><defs>{defs}</defs>' + "".join(self.items) + "</svg>\n")
        (HERE / name).write_text(svg, encoding="utf-8")
        SVG._markers = set()
        print("wrote", name)


def system():
    d = SVG(1000, 640, "EAOS system architecture (as built)")
    d.box("user", 30, 80, 150, 60, ["Browser", "dashboard user"])
    d.box("cli", 30, 170, 150, 60, ["API client", "Bearer / X-API-Key"])
    d.box("web", 230, 110, 170, 80, ["web (nginx)", ":8080 dashboard +", "same-origin /api proxy"], "accent")
    d.arrow("user", "web", label="HTTP", ly=-12)
    d.arrow("cli", "web", sb="b", via=[(315, 200)])
    d.group(450, 60, 520, 470, "api container: FastAPI, one process (:8001)")
    rows = [("apiv1", ["/api/v1 REST + WebSocket streams", "API-key auth · error mapping"], "accent"),
            ("plan", ["Planning: LLM planner + rule planner", "corrections · repair · fallback"], "plain"),
            ("comp", ["Plan compiler", "graph, routing, input and type checks"], "plain"),
            ("sel", ["Selection", "eligibility → ranking (greedy | Thompson)"], "plain"),
            ("rt", ["Runtime (run manager)", "DAG · retries · failover · timeouts · cancel"], "plain"),
            ("agents", ["Agents: 24 × 2 instances", "Tool Fabric (permitted tools only)"], "plain")]
    for i, (k, lines, st) in enumerate(rows):
        d.box(k, 470, 90 + i * 70, 300, 56, lines, st, size=12)
    d.box("tel", 800, 90, 150, 70, ["Telemetry", "events · OTel · logs"], size=12)
    d.box("faults", 800, 300, 150, 70, ["Fault injection", "labelled 'simulated'"], "warn", size=12)
    d.box("llm", 800, 440, 150, 70, ["Model gateway", "LLM planner + LLM agents"], "model", size=12)
    for a, b in [("apiv1", "plan"), ("plan", "comp"), ("comp", "sel"), ("sel", "rt"), ("rt", "agents")]:
        d.arrow(a, b, "b", "t")
    d.arrow("web", "apiv1", label="/api, WS", ly=-10, lx=-8)
    d.arrow("agents", "llm", "r", "l", via=[(785, 468), (785, 475)])
    d.arrow("faults", "rt", "l", "r", via=[(785, 335), (785, 398)], dashed=True)
    d.box("pg", 470, 560, 300, 60, ["PostgreSQL 17", "registry · runs · attempts · decisions · events"], "accent", size=12)
    d.box("ollama", 800, 560, 150, 60, ["Ollama (host)", "qwen2.5:7b"], "model", size=12)
    d.arrow("llm", "ollama", "b", "t")
    d.arrow("rt", "pg", "l", "l", via=[(455, 398), (455, 590)], label="persist", lx=-28)
    d.text(30, 290, "Provenance everywhere:", size=12, weight="600", color=MUTED)
    d.text(30, 310, "computed  vs  model-generated", size=12, color=MUTED)
    d.save("system.svg")


def lifecycle():
    d = SVG(980, 470, "Task lifecycle (states and transitions enforced by the repository)")
    W, H = 140, 48
    pos = {"PENDING": (40, 190), "READY": (240, 190), "RUNNING": (440, 190), "SUCCEEDED": (800, 80),
           "FAILED": (800, 190), "TIMED_OUT": (800, 300), "RETRYING": (440, 330), "BLOCKED": (40, 330),
           "CANCELLED": (240, 372)}
    style = {"SUCCEEDED": "ok", "FAILED": "err", "TIMED_OUT": "err", "BLOCKED": "warn", "CANCELLED": "warn",
             "RETRYING": "warn"}
    for k, (x, y) in pos.items():
        d.box(k, x, y, W, H, [k], style.get(k, "plain"))
    d.arrow("PENDING", "READY")
    d.text(210, 206, "deps done", size=11, color=MUTED, anchor="middle")
    d.arrow("READY", "RUNNING")
    d.text(410, 206, "selected", size=11, color=MUTED, anchor="middle")
    d.arrow("RUNNING", "SUCCEEDED", via=[(720, 214), (720, 104)])
    d.text(760, 98, "output valid", size=11, color=MUTED, anchor="middle")
    d.arrow("RUNNING", "FAILED")
    d.text(760, 208, "error", size=11, color=MUTED, anchor="middle")
    d.arrow("RUNNING", "TIMED_OUT", via=[(720, 214), (720, 324)])
    d.text(760, 318, "timeout", size=11, color=MUTED, anchor="middle")
    d.arrow("RUNNING", "RETRYING", start=(490, 238), end=(490, 330))
    d.text(484, 290, "retryable failure", size=11, color=MUTED, anchor="end")
    d.arrow("RETRYING", "RUNNING", start=(540, 330), end=(540, 238))
    d.text(548, 284, "same or another", size=11, color=MUTED)
    d.text(548, 298, "instance (failover)", size=11, color=MUTED)
    d.arrow("PENDING", "BLOCKED", "b", "t")
    d.text(118, 290, "a required upstream", size=11, color=MUTED)
    d.text(118, 304, "task did not succeed", size=11, color=MUTED)
    d.text(392, 400, "← on cancel, from PENDING, READY, RUNNING or RETRYING", size=11, color=MUTED)
    d.text(40, 455, "Run outcome: SUCCEEDED · PARTIALLY_SUCCEEDED (only optional tasks failed) · FAILED · CANCELLED. "
                    "Every transition is recorded as an event.", size=12, color=MUTED)
    d.save("task-lifecycle.svg")


def planning():
    d = SVG(1000, 470, "Planning pipeline (D-07, D-19, D-30, D-31)")
    d.box("in", 30, 90, 150, 70, ["Objective", "+ artifact names"])
    d.box("rule", 260, 330, 190, 70, ["Rule planner", "workflow template"], "accent")
    d.box("draft", 260, 90, 190, 70, ["LLM draft", "JSON, schema-checked"], "model")
    d.box("fix", 500, 90, 200, 70, ["Corrections (recorded)", "deps · refs · invented values · types"])
    d.box("check", 750, 90, 200, 70, ["Compiler checks", "graph · routing · inputs · types"])
    d.box("ok", 750, 330, 200, 70, ["Run created", "plan + planning record"], "ok")
    d.box("repair", 500, 220, 200, 60, ["One repair round", "issues fed back"], "warn")
    d.arrow("in", "draft", label="llm / auto")
    d.arrow("in", "rule", "b", "l", via=[(105, 365)], label="rule", lx=-30)
    d.arrow("draft", "fix")
    d.arrow("fix", "check")
    d.arrow("check", "ok", "r", "r", via=[(975, 125), (975, 365)])
    d.text(968, 250, "no issues", size=11, color=MUTED, anchor="end")
    d.arrow("check", "repair", "b", "r", via=[(850, 250)])
    d.text(858, 200, "issues", size=11, color=MUTED)
    d.arrow("repair", "draft", "l", "b", via=[(355, 250)])
    d.arrow("repair", "rule", "b", "t", via=[(600, 305), (355, 305)], dashed=True)
    d.text(478, 298, "still invalid (auto mode)", size=11, color=MUTED, anchor="middle")
    d.arrow("rule", "ok")
    d.text(600, 357, "warnings shown", size=11, color=MUTED, anchor="middle")
    d.text(30, 440, "Strict 'llm' mode fails with INVALID_PLAN instead of falling back. Every correction and every "
                    "round is stored with the run.", size=12, color=MUTED)
    d.save("planning.svg")


def routing():
    d = SVG(1000, 520, "Routing a task to an agent instance (D-13, D-17, D-32)")
    d.box("task", 30, 90, 150, 70, ["Ready task", "required capabilities"])
    d.box("elig", 230, 90, 200, 70, ["1. Eligibility", "all caps · enabled · online"], "accent")
    d.box("rank", 480, 90, 230, 70, ["2. Ranking  Σ wᵢ·fᵢ", "capability · reliability · load · latency"], "accent")
    d.box("choose", 760, 90, 200, 70, ["Chosen instance", "decision persisted"], "ok")
    d.box("rej", 275, 230, 180, 60, ["Rejected + reason", "none left → NO_ELIGIBLE_AGENT"], "err", size=11)
    d.box("rel", 480, 230, 230, 80, ["Reliability from history", "greedy: posterior mean", "thompson: posterior sample"],
          "model", size=12)
    d.box("hist", 480, 370, 230, 60, ["task_attempts", "last 50, Beta(2,2) prior"], size=12)
    d.box("attempt", 760, 230, 200, 60, ["Attempt", "timeout · output check"])
    d.box("fail", 760, 370, 200, 60, ["Retryable failure", "→ failover"], "warn")
    d.arrow("task", "elig")
    d.arrow("elig", "rank")
    d.arrow("rank", "choose")
    d.arrow("elig", "rej", start=(365, 160), end=(365, 230))
    d.arrow("rel", "rank", "t", "b")
    d.arrow("hist", "rel", "t", "b")
    d.arrow("choose", "attempt", "b", "t")
    d.arrow("attempt", "fail", "b", "t")
    d.arrow("attempt", "hist", "l", "r", via=[(735, 260), (735, 400)], dashed=True, label="recorded", lx=-30)
    d.arrow("fail", "elig", start=(860, 430), end=(250, 160), via=[(860, 455), (250, 455)])
    d.text(555, 474, "failover: exclude the failed instance and select again", size=11, color=MUTED, anchor="middle")
    d.text(30, 505, "Fault injection can degrade one instance on purpose (failure rate, added latency); injected failures "
                    "are labelled simulated.", size=12, color=MUTED)
    d.save("routing.svg")


def evaluation():
    d = SVG(1000, 470, "Evaluation method (D-29, D-32)")
    d.group(20, 60, 615, 380, "Black-box harness: python -m evaluation.run (over HTTP, like the dashboard)")
    d.box("gen", 40, 100, 170, 70, ["Sample bundles", "planted problems; seeds 0-4"])
    d.box("words", 40, 210, 170, 70, ["Planner cases", "24 objectives × 2 planners"])
    d.box("faultc", 40, 320, 170, 70, ["Fault cases", "5 corrupted / missing inputs"], "warn")
    d.box("stack", 260, 100, 160, 70, ["Live stack", "plan → route → run"], "accent")
    d.box("truth", 455, 100, 160, 70, ["truth.py", "34 computed checks"], "ok")
    d.box("model", 455, 210, 160, 70, ["Model text", "measured, not pass/fail"], "model")
    d.box("rep", 260, 320, 160, 70, ["results.json", "+ generated report.md"])
    d.arrow("gen", "stack")
    d.arrow("words", "stack", end=(260, 135), via=[(235, 245), (235, 135)])
    d.arrow("faultc", "stack", end=(260, 135), via=[(235, 355), (235, 135)])
    d.arrow("stack", "truth")
    d.arrow("stack", "model", start=(340, 170), via=[(340, 245)])
    d.arrow("truth", "rep", start=(615, 135), end=(420, 355), via=[(627, 135), (627, 355)])
    d.arrow("model", "rep", start=(535, 280), end=(420, 340), via=[(535, 340)])
    d.group(655, 60, 325, 380, "Routing study: python -m evaluation.routing_study")
    d.box("rs1", 672, 100, 290, 70, ["Two real instances, empty DB per rep", "one degraded by fault injection"], size=12)
    d.box("rs2", 672, 210, 290, 70, ["3 conditions × greedy / Thompson", "10 seeded repetitions each"], size=12)
    d.box("rs3", 672, 320, 290, 70, ["Share of choices on the healthy", "instance; failover; latency"], "ok", size=12)
    d.arrow("rs1", "rs2", "b", "t")
    d.arrow("rs2", "rs3", "b", "t")
    d.save("evaluation.svg")


if __name__ == "__main__":
    for f in (system, lifecycle, planning, routing, evaluation):
        f()
