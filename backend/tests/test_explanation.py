"""Plain-language run explanation (D-33): model-written, labelled, number-checked, stored beside the facts."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.llm.gateway import LLMResult, get_llm_gateway
from app.main import app
from app.reporting.explain import RunExplanation, build_messages

CSV = "ts,svc,latency,err\n1,auth,45,0\n2,pay,3500,18\n3,pay,,1\n"


class StubGateway:
    def __init__(self, reply: dict):
        self.reply, self.calls = reply, []

    async def generate(self, messages, *, schema=None, **kw):
        self.calls.append((messages, kw))
        return LLMResult(text=json.dumps(self.reply), parsed=schema.model_validate(self.reply), provider="stub",
                         model="stub-model", attempts=1, tokens_in=10, tokens_out=20, cost_usd=0.0, latency_ms=1.0)


@pytest.fixture
def client(db_engine):
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.pop(get_llm_gateway, None)


def _finished_run(c) -> str:
    plan = {"objective": "profile the data", "planner": "manual",
            "tasks": [{"key": "profile", "title": "Profile", "required_capabilities": ["dataset_analysis"]}]}
    run_id = c.post("/api/v1/runs", json={"plan": plan, "dataset_csv": CSV}).json()["id"]
    for _ in range(600):
        if not c.get(f"/api/v1/runs/{run_id}").json()["active"]:
            return run_id
        time.sleep(0.05)
    raise AssertionError("run did not finish")


@pytest.mark.db
def test_explanation_is_generated_checked_labelled_and_stored(client):
    run_id = _finished_run(client)
    assert client.get(f"/api/v1/runs/{run_id}/explanation").status_code == 404
    reply = {"headline": "The data has 4 rows and one service is slow.",
             "overview": "We profiled the file. 99 problems were found.",  # 99 is not in the facts
             "next_steps": ["Look at the slow service."],
             "tasks": [{"task_key": "profile", "what_was_checked": "The data file.",
                        "what_was_found": "4 rows, one missing value.", "why_it_matters": "Gaps hide problems."},
                       {"task_key": "invented", "what_was_checked": "x", "what_was_found": "x",
                        "why_it_matters": "x"}]}
    gw = StubGateway(reply)
    app.dependency_overrides[get_llm_gateway] = lambda: gw
    res = client.post(f"/api/v1/runs/{run_id}/explanation")
    assert res.status_code == 200
    body = res.json()
    assert body["findings_kind"] == "model_generated" and "AI model" in body["disclaimer"]
    assert [t["task_key"] for t in body["explanation"]["tasks"]] == ["profile"]  # invented task dropped
    assert "99" in body["unverified_numbers"] and "4" not in body["unverified_numbers"]
    assert body["tasks_not_explained"] == [] and body["model"] == "stub-model"
    assert gw.calls[0][1]["run_id"] is not None and gw.calls[0][1]["purpose"] == "run_explanation"
    assert client.get(f"/api/v1/runs/{run_id}/explanation").json() == body  # stored
    ctx = client.get(f"/api/v1/runs/{run_id}/context").json()
    assert "profile" in ctx and ctx["_explanation"]["findings_kind"] == "model_generated"  # beside, not instead


def test_prompt_contains_only_computed_facts_and_the_rules():
    facts = {"objective": "o", "run_state": "SUCCEEDED",
             "tasks": [{"task_key": "t", "title": "T", "state": "SUCCEEDED", "summary": "3 failed", "findings": "{}",
                        "error": None}]}
    system, user = build_messages(facts)
    assert "NOT an engineer" in system["content"] and "ONLY the facts" in system["content"]
    assert '"summary": "3 failed"' in user["content"]
    assert set(RunExplanation.model_json_schema()["properties"]) == {"headline", "overview", "next_steps", "tasks"}


@pytest.mark.db
def test_any_page_can_be_explained_with_numbers_checked(client):
    reply = {"headline": "48 agents are online.", "points": ["96% of attempts succeed.", "There were 7 outages.",
                                                            "3 runs started in the last 24 hours."],
             "terms": [{"term": "p50", "meaning": "the typical (median) time"}]}
    gw = StubGateway(reply)
    app.dependency_overrides[get_llm_gateway] = lambda: gw
    facts = {"agents": {"online": 48}, "attempts": {"success_rate": 0.96}, "runs_in_last_24_hours": 3}
    res = client.post("/api/v1/explain", json={"topic": "overview", "facts": facts})
    assert res.status_code == 200
    body = res.json()
    assert body["findings_kind"] == "model_generated" and body["topic"] == "overview"
    assert body["unverified_numbers"] == ["7"]  # 48 and 96% are in the facts (0.96 as a percent); 7 is not
    assert gw.calls[0][1]["purpose"] == "page_explanation:overview"
    assert "Facts shown on the page" in gw.calls[0][0][1]["content"]
    bad = client.post("/api/v1/explain", json={"topic": "weather", "facts": {}})
    assert bad.status_code == 422 and "unknown topic" in bad.json()["error"]["message"]


@pytest.mark.db
def test_page_explanation_needs_the_api_key(client, monkeypatch):
    from pydantic import SecretStr
    from app.core.auth import key_store
    from app.core.config import settings
    monkeypatch.setattr(settings, "API_KEYS", SecretStr("ci=" + "k" * 30))
    key_store.reset()
    assert client.post("/api/v1/explain", json={"topic": "overview", "facts": {}}).status_code == 401
    key_store.reset()
