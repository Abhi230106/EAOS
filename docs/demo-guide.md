# Demo guide: run EAOS and present it

Everything runs on this laptop. Commands are for **PowerShell**, run from the project folder:

```powershell
cd "D:\ABHIRAM\SEM-7\FINAL PROJECT\EAOS"
```

## Part 1: start it (about 3 minutes)

| # | Do this | You should see |
|---|---|---|
| 1 | Start **Docker Desktop** (Start menu → Docker Desktop). Wait until the whale icon in the taskbar tray stops animating / the app says **Engine running**. | Docker Desktop window: "Engine running" |
| 2 | Check **Ollama** is running (llama icon in the tray). If not, start "Ollama" from the Start menu. | tray icon present |
| 3 | `docker compose up -d` | three containers *Started* / *Healthy*: postgres, api, web |
| 4 | `python scripts/smoke_test.py` | `13/13 checks passed` |
| 5 | `python scripts/demo.py check` | every line `[ OK ]`, ends with **Ready for the demo.** (also warms up the model, ~30-70 s the first time) |
| 6 | Open **http://localhost:8080** in Chrome or Edge | the EAOS sign-in screen |
| 7 | Sign in with the API key: open the file `.env` (in the project folder) in Notepad and copy the text **after** `EAOS_API_KEYS=admin=`. Paste it into *API key* → *Sign in*. | the Overview page, "Signed in as admin" bottom left |

Only use `docker compose up -d --build` if code changed (it rebuilds the images, which takes a few minutes).

## Part 2: the demo (about 10 minutes)

Keep this order: it goes from "what is it" to "does it work" to "how do we know".

### 1. What EAOS is (1 min): *Overview* page
Say: "EAOS is a control plane and runtime for multi-agent workflows. You give it an objective and your files; it **plans** a task graph, **routes** every task to the best agent, **executes** in parallel with retries and failover, and **streams** everything live. Every number on screen is computed from real data; anything a language model wrote is labelled."

### 2. The agents (1 min): *Agents* page
Show the list: 24 agents in four areas (production reliability, release engineering, delivery/cost/capacity, access compliance), each running as **two instances** (48 rows). Click one (e.g. `agent-release-gatekeeper`) to show its contract: capabilities, input/output schema, permitted tools, reliability computed from its history.

### 3. Release readiness, the main demo (3 min): *Workflow Builder*
1. *Scenario* → under *Release engineering*, **Release 1.5.0: full go / no-go**. Point at the planted problems listed below the objective ("these are hidden in the files; let's see if the agents find them").
2. *Planner* → **rule (deterministic)** → *Preview plan*. Show the graph: six checks in parallel, then the release gate.
3. *Run this plan*. The **Execution Monitor** opens: tasks turn green live, the event log streams.
4. Click the **release_gate** task: "Release decision: NO-GO. Requirements not met: 'no failing tests', …" (those rules failed). Point at the **computed** badge and the readable **Key findings**.
5. Click **Explain this run in plain language** (card at the top; 5-30 s; talk meanwhile: "the local AI rephrases the computed results for a non-engineer; it can't add facts, and every number it writes is checked"). Read the headline and the next steps out loud.
6. Click **Download report** and open the file: the same run as a readable report for a manager.

Say: "It found every planted problem. The decision is computed from explicit rules; the plain-language card is the AI explaining those computed results, clearly labelled."

### 4. Incident investigation with the LLM (2 min): *Workflow Builder*
1. *Scenario* → under *Production incidents*, **Payments outage: full investigation and postmortem**, *Planner* → **auto (LLM → validate → fallback)** → *Preview plan* (takes ~5-30 s; talk meanwhile: "the local model writes the plan; EAOS validates it, corrects it, repairs it once, and falls back to rules if it is still wrong").
2. Show "planner used: llm", the **model-generated rationale** label, and any recorded corrections.
3. *Run this plan*. Open the **postmortem** task: computed timeline and the top cause **D-1043**, plus the labelled model-written summary, and the check for numbers the model could not back up.

If the LLM preview is slow or fails: say "auto mode falls back to the rule planner, and records why", switch *Planner* to **rule (deterministic)** and continue.

### 5. Routing that learns (2 min)
1. Open the release run from step 3 (*Execution Monitor* → the run) and click **Routing**: every task's decision, with both instances ranked, the four features (capability, reliability, availability, performance) and "reliability sampled" (Thompson sampling). The *Routing Inspector* page in the left menu can also *Preview* how a capability (e.g. `access_review`) would be routed right now.
2. In PowerShell: `python scripts/demo.py routing`. It makes instance A fail 70% of the time (labelled **simulated**), runs 15 access reviews and prints, run by run, which instance was chosen. Typical output: the first runs still choose A (it has a good history) and **fail over** to B, so no run fails; within about 10 runs routing moves to B. It ends by clearing the fault.
3. Back in the dashboard, *Agents*: both access-reviewer instances' reliability has changed; on A's page, *Recent attempts* shows the failures marked **simulated**.

Say: "With greedy selection it would never try the other instance; Thompson sampling explores, learns, and failover keeps every run succeeding."

### 6. How we know it works (1 min): `docs/evaluation.md`
Open the results table (seven measured runs). Key numbers from the final run: 167 of 170 planted-fact checks pass across five data seeds (the 3 misses are sampling noise in one bundle, confirmed by an independent recomputation), the rule planner gets 24/24 plans right, the LLM planner 62% exact, and all 5 fault-injection cases fail visibly instead of inventing results. The evaluation found real bugs that were then fixed (decisions D-30, D-31).

### 7. Close (30 s)
Limits and future work: single process (no distributed workers yet), API keys without roles/SSO, synthetic data. Part II roadmap: distributed workers, approval gates, MCP tools, remote agents.

### Optional: typed request (the AI reads plain English)

In *Workflow Builder*, type into **…or describe what you need**: `who still has admin rights but no two-factor login?` →
**Understand with AI** (~5-20 s). Point at the purple *AI-written* box: the model matched it to a ready-made scenario,
loaded its files, rewrote the objective and set the planner to *auto*. Say: "the AI only chooses from the 50 scenarios
and rewrites the objective; the plan is still validated before anything runs. If nothing fits, it says so." Then
*Preview plan* → *Run this plan* as before.

## Part 3: backup plans

| Problem | What to do |
|---|---|
| Docker Desktop will not start | restart the laptop; start Docker Desktop first, wait for *Engine running* |
| `docker compose up -d` errors about the key | `.env` must contain `EAOS_API_KEYS=admin=<key>`; `docker compose logs api` shows the reason |
| Dashboard says the API did not answer | wait 30 s (the API runs migrations on start), refresh; `docker compose ps` should show api *healthy* |
| Sign-in says the key was not accepted | copy only the text after `admin=`, no spaces; ten wrong tries lock you out for a minute |
| LLM plan slow or failing | use *Planner: rule (deterministic)*; check Ollama is running; `python scripts/demo.py check` |
| A fault is still active after an interrupted routing demo | `python scripts/demo.py clear` |
| Nothing works on the day | play the backup screen recording (record one the evening before: Win + Alt + R starts/stops recording a window with Xbox Game Bar; or Snipping Tool → Record) and show the committed reports in `evaluation/results/` |

## Part 4: after the demo

```powershell
docker compose stop
```

This stops the containers and keeps the data. (`docker compose down -v` would delete the database too: not needed.)

## Likely questions

* **Where is the AI?** The planner (local LLM, validated), document summaries and postmortem narratives. Analysis agents are deterministic on purpose: their findings must be checkable. The evaluation shows why model output must be validated.
* **Why is the LLM planner worse than the rule planner, and why keep it?** Measured: 65% vs 100% exact plans (run 8, final code). Rules only cover known workflows; the LLM handles new wording, and it is always validated with a rule fallback.
* **Is the data real?** Synthetic, with problems planted on purpose, so accuracy can be measured; fresh random noise per seed. Real-world data is future work.
* **Are the two agent instances really different?** Same code, separate history and slots, like two replicas of a service. Differences come from what happens at run time; in the demo we create one with labelled fault injection.
* **What if the server restarts mid-run?** The run is marked FAILED (interrupted), not resumed; distributed workers are Part II.
* **Security?** API keys stored only as hashes, never in URLs, throttled guessing, production refuses to start without a key; no roles/SSO/TLS yet.
