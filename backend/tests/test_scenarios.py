"""Ready-made scenarios and the AI request reader (D-36)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.llm.gateway import LLMResult, get_llm_gateway
from app.main import app
from app.planning.scenarios import catalogue, interpret_messages


class StubGateway:
    def __init__(self, reply: dict):
        self.reply, self.calls = reply, []

    async def generate(self, messages, *, schema=None, **kw):
        self.calls.append((messages, kw))
        return LLMResult(text=json.dumps(self.reply), parsed=schema.model_validate(self.reply), provider="stub",
                         model="stub-model", attempts=1, tokens_in=10, tokens_out=20, cost_usd=0.0, latency_ms=1.0)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.pop(get_llm_gateway, None)


def test_catalogue_has_50_unique_scenarios_on_existing_files():
    entries = catalogue()
    assert len(entries) == 50 and len({e["id"] for e in entries}) == 50
    samples = Path(settings.SAMPLES_DIR)
    for e in entries:
        assert e["objective"].strip() and e["planner"] in ("rule", "auto")
        bundles = [] if e["bundle"] is None else [e["bundle"]] if isinstance(e["bundle"], str) else e["bundle"]
        assert bundles or e["dataset"], e["id"]
        present = {p.name for b in bundles for p in (samples / "bundles" / b).iterdir()}
        for f in e["files"] or []:
            assert f in present, (e["id"], f)
        if e["dataset"]:
            assert (samples / e["dataset"]).is_file(), e["id"]


def test_list_and_load(client):
    listed = client.get("/api/v1/scenarios").json()
    assert len(listed) == 50 and {"id", "category", "title", "objective", "planner"} <= set(listed[0])
    sub = client.get("/api/v1/scenarios/s03").json()  # app.log only
    assert list(sub["artifacts"]) == ["app.log"] and sub["ground_truth"] and sub["dataset_csv"] is None
    multi = client.get("/api/v1/scenarios/s48").json()  # two bundles, a subset of each
    assert set(multi["artifacts"]) == {"deployments.csv", "incidents.csv", "billing.csv"}
    data = client.get("/api/v1/scenarios/s45").json()
    assert data["artifacts"] == {} and data["dataset"] == "server_metrics.csv"
    assert len(data["dataset_csv"].splitlines()) > 10
    assert client.get("/api/v1/scenarios/../etc").status_code == 404
    assert client.get("/api/v1/scenarios/s99").status_code == 404


def test_interpret_matches_a_catalogue_scenario(client):
    gw = StubGateway({"scenario_id": "s33", "objective": "Find admin accounts without MFA",
                      "reason": "The request is about MFA on privileged accounts."})
    app.dependency_overrides[get_llm_gateway] = lambda: gw
    body = client.post("/api/v1/scenarios/interpret", json={"request": "who has admin but no 2fa?"}).json()
    assert body["scenario_id"] == "s33" and body["findings_kind"] == "model_generated"
    assert body["scenario_title"] and body["rejected_scenario_id"] is None and "AI model" in body["disclaimer"]
    assert gw.calls[0][1]["purpose"] == "request_interpretation"
    assert "s50:" in gw.calls[0][0][0]["content"] and gw.calls[0][0][1]["content"] == "who has admin but no 2fa?"


def test_interpret_drops_an_invented_id_and_rejects_empty_requests(client):
    app.dependency_overrides[get_llm_gateway] = lambda: StubGateway(
        {"scenario_id": "s77", "objective": "Plan a holiday", "reason": "x"})
    body = client.post("/api/v1/scenarios/interpret", json={"request": "plan my holiday"}).json()
    assert body["scenario_id"] is None and body["rejected_scenario_id"] == "s77"
    assert client.post("/api/v1/scenarios/interpret", json={"request": "  "}).status_code == 422


def test_prompt_lists_every_scenario_once():
    content = interpret_messages("x", catalogue())[0]["content"]
    assert all(content.count(f"\n{e['id']}: ") == 1 for e in catalogue())
