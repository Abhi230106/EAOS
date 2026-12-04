# Screen guide: what every number means and how to explain it

Companion to [demo-guide.md](demo-guide.md). The numbers in the examples were on screen on 2026-12-04; yours will
differ a little after every run, because every figure is recomputed from the database.

**The one sentence that answers most questions:** *"Nothing on these screens is typed in: every number is counted or
measured from the database, which records every run, task attempt, routing decision and model call."*

## 1. Overview page

| Tile | Example | What it means | How it is calculated |
|---|---|---|---|
| **Runs** | 424, "5 in the last 24 h" | how many workflows have ever been run | count of rows in the `runs` table; the hint counts those created in the last 24 hours |
| **Attempt success rate** | 96.4% | how often an agent's attempt at a task succeeded | SUCCEEDED ÷ (SUCCEEDED + FAILED + TIMED_OUT) over all task attempts; cancelled attempts are not counted. Green at 90% or more |
| **Attempt latency p50 / p95** | 2.3 ms / 6.1 s | how long a successful attempt takes | median (p50) and 95th percentile (p95) of the durations of successful attempts |
| **Run time p50 / p95** | 0.16 s / 8.9 s | how long a whole workflow takes | median and 95th percentile of (finished − started) over finished runs |
| **Agents online** | 48/48, "48 runnable now" | agent instances that passed their health check | count with status ONLINE / all registered; "runnable" = enabled, not offline, and its code is loaded |
| **Task attempts** | 1254 | every try of every task | count of rows in `task_attempts`; a retry is a second attempt, so this is more than the number of tasks |
| **Model calls** | 724, "1 failed" | how many times the AI model was called | count of rows in `llm_usage` (every call is logged, failed or not) |
| **Model tokens in / out** | 2,103,042 / 225,672 | how much text went to and came back from the model | sums of the token counts the model reported for each call |

Terms to know:
* **p50 (median)**: half of the attempts were faster than this. **p95**: 95% were faster; it shows the slow tail.
* **Why are p50 and p95 so different?** Most agents compute their results in milliseconds; the few that call the AI
  model take seconds. The median shows the typical computed task, p95 shows the model-backed ones.
* **Why is the success rate not 100%?** On purpose. The evaluation feeds deliberately broken files and simulated
  agent faults, and those failures are recorded honestly instead of hidden.

Below the tiles:
* **Recent runs**: the last 8 runs: id (click it to open the run), objective, final state, start time, duration.
* **Model providers**: `ollama` (the local model `qwen2.5:7b`, default) is ONLINE; `cloud` is DISABLED because no cloud
  key is set: the system runs fully offline on the laptop.
* **Live events (all runs)**: a live feed over a WebSocket; "stream: live" means connected. Start a run in another tab
  and its events appear here immediately.

**How to say it tomorrow (20 seconds):** "This is the system's health at a glance. Everything is computed from the
database: 424 runs so far, 96% of agent attempts succeed (the failures are deliberate tests we inject), a typical task
takes a few milliseconds, the ones that use the AI model take a few seconds, and all 48 agent instances are online. The
AI model runs locally; no cloud service is needed."

## 2. Agents page (the list)

| Column | What it shows |
|---|---|
| **Agent** | the instance key (`agent-access-reviewer`, `agent-access-reviewer-2`), its name and version |
| **Status** | ONLINE / DEGRADED / OFFLINE from the last health check, or DISABLED if switched off |
| **Runtime** | `python` (runs inside EAOS); `http`/`mcp` agents are future work |
| **Capabilities** | the jobs it declares it can do; routing matches tasks to agents by these |
| **Reliability** | how trustworthy it has been (formula below) |
| **Latency p50** | its typical (median) time for a successful attempt |
| **Samples** | how many of its recent attempts the two numbers above are based on (at most 50) |
| **Enabled** | *Disable* / *Enable*: a disabled instance is never chosen; the other instance takes its work |

**Reliability** = (successes + 2) ÷ (attempts + 4), over the agent's last 50 attempts.
* The "+2 / +4" is a neutral starting assumption (a Beta(2, 2) prior): an agent with no history scores 2 ÷ 4 = **50%**,
  so a new agent is neither trusted nor distrusted. One success moves it to 3 ÷ 5 = 60%.
* Example: `agent-access-reviewer` shows **81%**: 42 successes and 8 failures in its last 50 attempts:
  (42 + 2) ÷ (50 + 4) = 44 ÷ 54 = 0.815. The 8 failures are *simulated* ones from the routing test (its attempts page
  labels them).
* Only failures that are the agent's fault count. A failure caused by a bad input file, a cancellation or a platform
  error does not lower the agent's reliability.

**Register contract** (button, top right): declares a *new* agent from a JSON contract. With no code behind it, it is
stored as **not executable / OFFLINE**, and routing lists it as rejected ("offline") instead of sending it work. It can
be deleted again. Remote agents that really run elsewhere (HTTP/MCP) are future work.

## 3. Agent page (click an agent, e.g. `agent-access-reviewer`)

**Header:** the key, "Access Reviewer · v1.0.0 · python", the status badge, and **Run health check**: it checks that
every tool the agent is allowed to use exists (for AI-backed agents, that the model is reachable), sets the status and
adds a row to *Health checks*.

**The four tiles:**
| Tile | Meaning |
|---|---|
| **Reliability** | as above; the hint shows the exact formula used |
| **Samples** | attempts counted, split into ok / failed / timed out |
| **Latency p50** | median duration of its successful attempts (about 1 ms for this agent: it is pure computation) |
| **In flight** | attempts it is running right now; the hint "max concurrency 4" is the most it may run at once (more tasks wait for a free slot) |

**Contract card**: the agent's declared contract, which EAOS checks before and after every task:
| Field | Meaning (access reviewer) |
|---|---|
| **Capabilities** | `access_review`, `iam_audit`, `compliance_check`: the jobs routing can give it |
| **Permitted tools** | `security_tool`: the only tool it may call; any other call is refused |
| **Timeout** | 60 s: an attempt running longer is stopped and recorded as TIMED_OUT |
| **Cost hint** | 0: used only to break ties between equally good agents |
| **Last heartbeat** | when its last health check ran |
| **Input schema** | what it accepts: `source` (the name of the uploaded file, e.g. `iam_users.csv`), `as_of`, `dormant_days`, `privileged_roles`, `sod_conflicts`. Inputs are validated against this before it runs |
| **Output schema** | what it must return: `summary`, `findings`, `details`. Its output is validated against this; a wrong shape fails the task instead of passing bad data on |

Also part of the contract (not shown as a field): **retry policy**: up to 3 attempts, waiting 0.5 s then longer
(up to 10 s) between them; with two instances, a retry moves to the other instance immediately (failover).

**Fault injection (simulated) card**: a testing tool, like chaos engineering. *Failure rate %* makes this instance fail
that share of its attempts on purpose; *Added latency ms* makes it slower. *Apply* turns it on, *Clear* turns it off;
the header shows "active: 70% failures …" or "off". Every injected failure is labelled **simulated** in *Recent
attempts* and in the run's events, so it can never be mistaken for a real failure. It is kept in memory only: restarting
the API clears it.

**Health checks card**: the history of health checks: when, status, how long the check took, detail.

**Recent attempts card**: its last 20 attempts: which run (click to open), task, attempt number (2 or 3 = a retry),
result, error code, a **simulated** badge for injected failures, and duration.

## 4. "What happens if I change…?"

| Change | What happens | Why it is designed that way |
|---|---|---|
| **Apply a fault** (e.g. 70% failures) to one instance | its attempts start failing → its reliability drops → routing (Thompson sampling) chooses the other instance more and more; a failed attempt is retried on the other instance at once, so runs still succeed | to show and test that routing learns and that failover works |
| **Add latency** (e.g. 500 ms) | it still succeeds but its latency p50 rises; the *performance* part of its routing score drops, so the faster instance is preferred once both have history | latency is one of the four routing factors |
| **Clear the fault** | it behaves normally again; its reliability recovers gradually as new successes replace old failures in the last-50 window | performance is always computed from recent history, never set by hand |
| **Disable** an instance (Agents page) | routing skips it ("disabled") and the other instance takes all its tasks; if *both* are disabled, a task needing that capability fails with NO_ELIGIBLE_AGENT, it is never given to an unrelated agent | safe maintenance; no silent wrong routing |
| **Change a built-in agent's contract** | refused: built-in contracts are defined in code, and the API answers "defined in code; change its class, not the registry". On restart the contract is re-synced from the code | the registry can never disagree with what the code actually does |
| **Register a new contract** | stored but OFFLINE / not executable (no code); routing rejects it with the reason | declarations are allowed; only agents that can really run get work |

**How to say it tomorrow:** "Each agent has a contract: what it can do, what it accepts and returns, which tools it
may use, its time limit. EAOS enforces it on every task. Its reliability and speed are learned from its real history.
If I break one instance on purpose, the system notices, shifts work to the healthy instance, and every run still
succeeds; I'll show that live."

## 5. Release readiness run (demo Part 3)

**Workflow Builder** has two cards: *1 · Objective and data* (scenario, objective, files, planner) and *2 · Validated
plan* (the plan EAOS will run; planning never executes anything).

*Scenario* lists **50 ready-made requests** in 8 groups (production incidents, release engineering, delivery, cost and
capacity, access and compliance, documents, data analysis, cross-domain). Each one is an objective plus the sample
files it needs (a whole bundle, a subset of its files, or a dataset CSV), so different scenarios start different
agents. Most use the rule planner; the ones marked *AI-planned* set the planner to *auto*.

*…or describe what you need* takes a request in your own words. **Understand with AI** sends it to the local model,
which may only pick one of the 50 scenarios (an invented id is discarded) and restates the request as a clear
objective. The matched files are loaded, the planner is set to *auto*, and the model's reason is shown in a purple
*AI-written* box. If nothing fits, it says so and you upload your own files. Either way the plan is validated
before it can run.

The seven tasks and what they find in the sample (one-line summaries as the agents write them):

| Task | Agent | What it checks | What it finds |
|---|---|---|---|
| `change_risk` | Change Risk Analyst | `git_log.txt`: which files change most, risky commits | 36 commits, 5 high-risk; hotspot `payments/charge.py` |
| `tests` | Test Reliability Analyst | `junit.xml` + test history | 10 tests, 2 failed (77.8% pass), 1 flaky |
| `dependencies` | Dependency Auditor | `requirements.txt`, `package.json` vs `advisories.json` | 2 known vulnerabilities (1 HIGH, 1 CRITICAL), 2 unpinned |
| `secrets` | Secret Scanner | every file | 3 secrets in `config.py` (password in a URL, AWS key, high-entropy secret), shown masked |
| `code_quality` | Code Quality Analyst | Python files | complexity 15 (limit 10) in `charge()`, `eval`, bare `except`, mutable defaults |
| `api_contract` | API Contract Guardian | `openapi_base.json` vs `openapi_head.json` | 3 breaking changes; needs a major version, only a minor one was declared |
| `release_gate` | Release Gatekeeper | the six results above | **NO-GO** |

The first six run **in parallel** (none needs another's result); the gate waits for all six. The analysis tasks are
*optional* (dashed in the graph): if one fails, the gate still decides and lists what it could not evaluate.

**Reading the gate's result.** The gate has named rules, e.g. "no failing tests". *Requirements not met: 'no failing
tests', 'no critical/high vulnerabilities', 'no secrets in code', 'API changes versioned correctly'* means those four
rules **failed**. *Warnings (do not block on their own)* are rules that failed but are not serious enough to block.
*Not checked, no evidence* lists rules with no evidence (never counted as passed).

**In plain language (new card at the top of the run page).** *Explain this run in plain language* asks the local AI
model to explain the result for a non-technical reader: a headline, a short overview, what to do next, and for each
step what was checked, what was found and why it matters. It takes about 5-30 s. It is marked **AI-written**, it only
rephrases the computed results, and every number it writes is checked against them (any it cannot back up are listed
in orange). The state shown next to each step (SUCCEEDED, FAILED…) is computed, not the AI's opinion.

**Task panel, now readable.** Under the one-line summary: the AI explanation for that step (if generated), then **Key
findings** as labelled rows ("Failing tests: …", "Pass rate: 77.8%") instead of JSON. The raw JSON is still there,
collapsed, under *Raw output* (for engineers and other tools).

**Download report** (top right): a Markdown report of the whole run: result, the AI summary (marked), then every
step's computed summary and findings. Opens in any text editor, or paste into Word/Google Docs.

**If someone spots an AI mistake** (e.g. "2 critical vulnerabilities" when the computed line says 1 critical and 1
high): "That's exactly why the AI text is labelled and sits next to the computed result: the computed line is the
source of truth, the AI only explains it. We check every number it writes; this one exists in the facts, so it
passes the check, which is why we never let the AI replace the computed result."

**Why JSON at all?** "The same result serves two audiences: people read the summary, findings and report; machines
read the JSON, e.g. a deploy pipeline can automatically stop a release when the decision is NO-GO."

**Task panel** (click a task): its key and title, state and the provenance badge (**computed** or model-generated),
*optional* tag, which agent instance ran it, what capabilities it needed and what it waited for, the one-line
summary, any error, the declared inputs, every attempt (instance, state, duration, error), and the full output.

**How to say it:** "Six independent checks run in parallel on the release's real artefacts, then the gatekeeper applies
explicit rules. It found every problem we planted: failing tests, two vulnerable packages, three leaked secrets, an
over-complex function and three breaking API changes, so the decision is NO-GO, with the reasons. Everything here is
computed; no AI wrote any of it."

## 6. "Explain … in plain language" on every page

Every page that shows results has a button at the top: Overview, Agents, an agent's page, Workflow Builder (after
*Preview plan*), Routing (a run's decisions, and the preview), Context & report, Observability, and the run page.
It sends the figures already on that page to the local AI model, which explains them for someone who is not an
engineer: a headline, a few short points, and a small glossary ("Words on this page"). It takes about 5-30 s, is marked
**AI-written**, and any number it writes that is not on the page is listed in orange. It is not saved: click again to
re-explain after the page changes.

**How to say it:** "Anyone can use this, not only engineers: every page can explain itself in plain language. The AI
only explains the figures on the page, every number it writes is checked, and it is clearly labelled."
