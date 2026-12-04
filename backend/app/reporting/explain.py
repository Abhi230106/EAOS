"""Plain-language explanation of a finished run, for readers who are not engineers (D-33).

The agents' computed findings stay the source of truth. This module asks the model to *explain* them in everyday
words: one headline, a short overview, next steps, and for each task what was checked, what was found and why it
matters. The model sees only the run's computed summaries and findings; it is told not to add facts. Its text is
then checked: every number in it must appear in those facts, and the ones that do not are listed as unverified.
The result is labelled ``model_generated`` and stored as a versioned run context entry (``_explanation``), next to
the computed outputs it explains, never in place of them.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from app.agents.incident import unverified_numbers
from app.core.errors import EAOSError, ErrorCode
from app.db.repositories import RunRepository
from app.llm.gateway import LLMGateway

CONTEXT_KEY = "_explanation"
MAX_FINDINGS_CHARS = 1800  # per task, so the prompt stays small for a local model
DISCLAIMER = ("Written by an AI model from the computed results above it. The computed results are authoritative; "
              "numbers in this text that are not found in them are listed as unverified.")


class TaskExplanation(BaseModel):
    task_key: str
    what_was_checked: str = Field(description="one plain sentence: what this step looked at")
    what_was_found: str = Field(description="one or two plain sentences: the result, using the facts given")
    why_it_matters: str = Field(description="one plain sentence: the consequence for the business or users")


class RunExplanation(BaseModel):
    headline: str = Field(description="one sentence with the bottom line for a non-technical reader")
    overview: str = Field(description="three or four plain sentences: what was asked, what was found, what it means")
    next_steps: list[str] = Field(min_length=1, max_length=5,
                                  description="one to five concrete actions, most important first")
    tasks: list[TaskExplanation]


def _facts(run: Any) -> dict[str, Any]:
    tasks = []
    for t in run.tasks:
        out = t.output or {}
        findings = json.dumps(out.get("findings", {}), default=str)
        if len(findings) > MAX_FINDINGS_CHARS:
            findings = findings[:MAX_FINDINGS_CHARS] + " …(truncated)"
        tasks.append({"task_key": t.task_key, "title": t.title, "state": t.state.value,
                      "summary": out.get("summary"), "findings": findings,
                      "error": (t.error or {}).get("message")})
    return {"objective": run.objective, "run_state": run.state.value, "tasks": tasks}


def build_messages(facts: dict[str, Any]) -> list[dict[str, str]]:
    system = (
        "You explain the results of automated software-engineering checks to a reader who is NOT an engineer "
        "(a manager, a student, a customer). Rules:\n"
        "1. Use ONLY the facts given. Do not invent numbers, names, causes or fixes that the facts do not support.\n"
        "2. Plain everyday words and short sentences. When a technical term is unavoidable, explain it in a few "
        "words, e.g. 'a vulnerability (a known security weakness)'.\n"
        "3. Keep numbers exactly as given (you may say '2 of 10'). Do not compute new percentages.\n"
        "4. Write one entry in 'tasks' for every task listed, using its exact task_key. If a task's state is not "
        "SUCCEEDED, say that this check could not be completed.\n"
        "5. Be direct about the outcome: if something is blocked or broken, say so first.\n"
        "6. Never call something more or less serious than the facts say; use the severity words in the facts "
        "(e.g. '1 critical and 1 high'). Do not name a version number, file or person the facts do not name as "
        "the answer; say 'a new major version' rather than guessing one.\n"
        "7. Text like \"Requirements not met: 'no failing tests'\" means the rule 'no failing tests' FAILED, i.e. "
        "there ARE failing tests. Explain it that way.\n"
        "8. next_steps: at least one concrete action that follows from the facts (e.g. 'Fix the 2 failing tests')."
    )
    user = "Facts (computed by the system):\n" + json.dumps(facts, indent=1, default=str)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


async def explain_run(session: Any, run_id: uuid.UUID, gateway: LLMGateway) -> dict[str, Any]:
    repo = RunRepository(session)
    run = await repo.require_run(run_id)
    if run.state.value in ("PENDING", "RUNNING"):
        raise EAOSError(ErrorCode.CONFLICT, "the run is still in progress; explain it when it has finished")
    facts = _facts(run)
    result = await gateway.generate(build_messages(facts), schema=RunExplanation, purpose="run_explanation",
                                    temperature=0.1, run_id=run_id)
    exp: RunExplanation = result.parsed
    known = {t["task_key"] for t in facts["tasks"]}
    exp.tasks = [t for t in exp.tasks if t.task_key in known]  # drop anything the model invented
    missing = sorted(known - {t.task_key for t in exp.tasks})
    text = " ".join([exp.headline, exp.overview, *exp.next_steps,
                     *[f"{t.what_was_checked} {t.what_was_found} {t.why_it_matters}" for t in exp.tasks]])
    value = {
        "findings_kind": "model_generated",
        "explanation": exp.model_dump(),
        "tasks_not_explained": missing,
        "unverified_numbers": unverified_numbers(text, facts),
        "model": result.model, "provider": result.provider, "latency_ms": result.latency_ms,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "disclaimer": DISCLAIMER,
    }
    await repo.put_context(run_id, CONTEXT_KEY, value)
    await session.commit()
    return value


async def stored_explanation(session: Any, run_id: uuid.UUID) -> dict[str, Any] | None:
    repo = RunRepository(session)
    await repo.require_run(run_id)
    row = await repo.get_context(run_id, CONTEXT_KEY)
    return row.value if row is not None else None


# ------------------------------------------------------------------ any dashboard page (D-35)
PAGE_TOPICS: dict[str, str] = {
    "overview": "the system's overall health and activity figures",
    "plan": "a workflow plan that has been prepared but not run yet",
    "routing": "why each task was given to a particular agent instance",
    "agent": "one agent: what it does, its rules (contract) and its track record",
    "observability": "the system's activity, task outcomes and AI model usage",
    "context": "the results of a finished run and the data stored for it",
    "agents": "the list of agents and their track records",
}
MAX_PAGE_FACTS_CHARS = 12_000


class Term(BaseModel):
    term: str = Field(description="a technical word or label shown on the page")
    meaning: str = Field(description="what it means, in a few plain words")


class PageExplanation(BaseModel):
    headline: str = Field(description="one sentence: the main thing this page shows right now")
    points: list[str] = Field(min_length=2, max_length=6,
                              description="two to six short plain sentences explaining what the figures mean")
    terms: list[Term] = Field(default_factory=list, max_length=6,
                              description="up to six technical words on the page, each explained simply")


def _with_key_numbers(facts: Any) -> str:
    """Facts as text for the number check, with numbers in figure names readable too ('last_24_hours' -> 24)."""
    return json.dumps(facts, default=str).replace("_", " ")


def page_messages(topic: str, facts: Any) -> list[dict[str, str]]:
    system = (
        "You explain a page of a software dashboard to a reader who is NOT an engineer (a manager, a student, a "
        f"customer). The page shows {PAGE_TOPICS[topic]}. Rules:\n"
        "1. Use ONLY the facts given. Do not invent numbers, names or reasons the facts do not support.\n"
        "2. Plain everyday words, short sentences. Explain what the figures mean, not how the software is built.\n"
        "3. Keep numbers exactly as given; do not compute new ones.\n"
        "4. Never call something more or less serious than the facts say.\n"
        "5. Each fact's name says what the number counts and its unit. Keep both exactly: a count of runs is runs, "
        "not tasks; '0.958 ms' is less than one millisecond. Do not turn a share like 0.96 into another number.\n"
        "6. In 'terms', explain technical labels that appear in the facts (e.g. p50, reliability, capability)."
    )
    facts_json = json.dumps(facts, default=str)
    if len(facts_json) > MAX_PAGE_FACTS_CHARS:
        facts_json = facts_json[:MAX_PAGE_FACTS_CHARS] + " …(truncated)"
    return [{"role": "system", "content": system}, {"role": "user", "content": "Facts shown on the page:\n" + facts_json}]


async def explain_page(topic: str, facts: Any, gateway: LLMGateway) -> dict[str, Any]:
    """Explain what a dashboard page shows. Not stored: the page's figures change, so it is regenerated on request."""
    if topic not in PAGE_TOPICS:
        raise EAOSError(ErrorCode.INVALID_INPUT, f"unknown topic '{topic}'; one of {sorted(PAGE_TOPICS)}")
    result = await gateway.generate(page_messages(topic, facts), schema=PageExplanation,
                                    purpose=f"page_explanation:{topic}", temperature=0.1)
    exp: PageExplanation = result.parsed
    text = " ".join([exp.headline, *exp.points, *[t.meaning for t in exp.terms]])
    return {"findings_kind": "model_generated", "topic": topic, "explanation": exp.model_dump(),
            "unverified_numbers": unverified_numbers(text, _with_key_numbers(facts)), "model": result.model,
            "latency_ms": result.latency_ms, "generated_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": ("Written by an AI model from the figures on this page. The figures are authoritative; "
                           "numbers in this text that are not among them are listed as unverified.")}
