"""Stage 8: analytics tool, incident agents, and end-to-end runs on three datasets with known injected problems."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from app.agents.builtin import builtin_agents
from app.agents.incident import (
    AnomalyDetectionAgent, DataQualityAgent, ReportAgent, ResearchNotes, ResearchAgent, RiskAnalysisAgent, StatisticalAnalysisAgent,
    VerificationAgent, unverified_numbers,
)
from app.contracts.enums import FindingsKind, RunState, TaskState
from app.core.errors import EAOSError, ErrorCode
from app.db.repositories import RunRepository
from app.llm.gateway import LLMResult
from app.planning.rule_planner import rule_planner
from app.registry.catalog import AgentCatalog
from app.runtime.context import ScopedTools, TaskContext
from app.runtime.run_manager import RunManager
from app.tools.fabric import tool_fabric
from app.tools.stats_tool import StatsTool

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
SMALL = "comp,lat,err\na,10,1\na,11,1\nb,12,1\nb,10,1\na,11,1\nb,500,40\n"
OBJECTIVE = "Analyze the incident: detect anomalies, research likely causes, assess risk and write a report"


class StubLLM:
    def __init__(self, *, fail: bool = False, narrative: str = "Overall risk is critical."):
        self.fail, self.narrative, self.calls = fail, narrative, []

    async def generate(self, messages, *, schema=None, purpose="", **kw):
        self.calls.append({"purpose": purpose, "run_id": kw.get("run_id"), "run_task_id": kw.get("run_task_id")})
        if self.fail:
            raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, "ollama: ConnectError: refused", retryable=False)
        if schema is not None:
            parsed = schema(context="Latency and error spikes together suggest a dependency failure.",
                            possible_causes=["downstream outage"], checks=["check gateway logs"])
            return LLMResult(parsed.model_dump_json(), parsed, "stub", "stub-7b", 1, 30, 40, 0.0, 5.0)
        return LLMResult(self.narrative, None, "stub", "stub-7b", 1, 50, 30, 0.0, 5.0)


def ctx_for(agent, csv=SMALL, llm=None, **inputs):
    return TaskContext(run_id=uuid.uuid4(), task_key="t", title="t", description="", attempt_no=1, inputs=inputs,
                       tools=ScopedTools(tool_fabric, agent.contract.permitted_tools), dataset_csv=csv,
                       objective="find the incident", llm=llm)


# ------------------------------------------------------------------ stats tool
def test_outliers_report_method_and_small_sample_limit():
    out = StatsTool.outliers(SMALL)
    flagged = {(a["row"], a["column"]) for a in out["anomalies"]}
    assert flagged == {(5, "lat")}
    assert out["anomalies"][0]["flagged_by"] == ["iqr"]  # 6 rows: |z| <= 2.04, so z cannot fire
    assert out["columns"]["lat"]["max_possible_abs_z"] == round(5 / 6 ** 0.5, 3)
    assert out["columns"]["lat"]["z_rule"].startswith("cannot fire")
    # err = 1,1,1,1,1,40: IQR is 0, so Tukey's rule is off and the spike is NOT flagged -- and the output says why
    assert out["columns"]["err"]["flagged"] == 0 and out["columns"]["err"]["iqr_rule"].startswith("disabled")
    assert out["anomalies"][0]["record"] == {"comp": "b", "lat": 500, "err": 40}


def test_robust_check_confirms_rejects_and_says_when_it_cannot_tell():
    csv = "x,flat\n10,5\n11,5\n9,5\n10,5\n10,5\n12,5\n100,5\n"
    res = StatsTool.robust_check(csv, [{"row": 6, "column": "x"}, {"row": 5, "column": "x"},
                                       {"row": 0, "column": "flat"}, {"row": 99, "column": "x"}])
    status = [r["status"] for r in res["results"]]
    assert status == ["confirmed", "not_confirmed", "undetermined", "invalid_reference"]
    assert res["checked"] == 2 and res["agreement_rate"] == 0.5


def test_risk_bands_and_component_ranking():
    confirmed = [{"row": 1, "column": "a", "modified_z": 12, "record": {"c": "x"}},
                 {"row": 2, "column": "a", "modified_z": -7, "record": {"c": "y"}},
                 {"row": 2, "column": "b", "modified_z": 4, "record": {"c": "y"}}]
    r = StatsTool.risk_matrix(confirmed, rows=10, group_by="c")
    assert r["overall"] == "critical" and r["counts"] == {"critical": 1, "high": 1, "medium": 1, "low": 0}
    assert [(c["component"], c["anomalies"]) for c in r["components"]] == [("x", 1), ("y", 2)]
    assert r["rows_affected"] == 2 and r["share_of_rows"] == 0.2
    assert StatsTool.risk_matrix([], rows=10, group_by=None)["overall"] == "none"


def test_quality_and_group_column_choice():
    q = StatsTool.quality("a,b,c\n1,x,7\n1,x,7\n2,,7\n")
    assert q["missing_cells"] == 1 and q["duplicate_rows"] == 1
    assert q["constant_columns"] == ["b", "c"]  # b is constant apart from its missing value
    assert StatsTool.choose_group_column((SAMPLES / "incident_telemetry.csv").read_text()) == "system_component"


@pytest.mark.parametrize("bad", ["", "   ", "only_header\n"])
def test_bad_csv_raises(bad):
    with pytest.raises(ValueError):
        StatsTool.outliers(bad)


def test_narrative_number_check():
    facts = {"risk": {"confirmed": 11, "share_of_rows": 0.05}, "latency": 3512.4}
    assert unverified_numbers("11 anomalies, 5% of rows, peak 3512.4 ms", facts) == []
    assert unverified_numbers("11 anomalies cost $40000 over 3 hours", facts) == ["40000", "3"]
    # list numbering is ignored, numbers inside list items are still checked
    assert unverified_numbers("Actions:" + chr(10) + "1. Review 11 anomalies" + chr(10) + "2) Fix 7 hosts", facts) == ["7"]


# ------------------------------------------------------------------ agents (no DB)
async def test_computed_agents_chain_on_one_dataset():
    anomalies = (await AnomalyDetectionAgent().run(ctx_for(AnomalyDetectionAgent()))).output
    assert anomalies["count"] == 1 and anomalies["findings"]["by_column"] == {"lat": 1}

    verified = (await VerificationAgent().run(ctx_for(VerificationAgent(), anomalies=anomalies["anomalies"]))).output
    assert verified["findings"]["confirmed"] == 1 and len(verified["confirmed"]) == 1

    risk = await RiskAnalysisAgent().run(ctx_for(RiskAnalysisAgent(), confirmed=verified["confirmed"]))
    assert risk.findings_kind == FindingsKind.COMPUTED
    assert risk.output["group_by"] == "comp" and risk.output["components"][0]["component"] == "b"
    assert risk.output["actions"][0].startswith("Investigate b:")

    stats = (await StatisticalAnalysisAgent().run(ctx_for(StatisticalAnalysisAgent()))).output
    assert stats["group_by"] == "comp" and set(stats["groups"]) == {"a", "b"}
    quality = (await DataQualityAgent().run(ctx_for(DataQualityAgent()))).output
    assert quality["findings"]["completeness"] == 1.0


async def test_agents_refuse_missing_dataset_without_substituting_sample_data():
    with pytest.raises(EAOSError) as exc:
        await AnomalyDetectionAgent().run(ctx_for(AnomalyDetectionAgent(), csv=None))
    assert exc.value.code == ErrorCode.INVALID_INPUT and exc.value.retryable is False


async def test_verification_cannot_use_tools_outside_its_contract():
    agent = VerificationAgent()
    ctx = ctx_for(agent, anomalies=[])
    with pytest.raises(EAOSError) as exc:
        ctx.tools.call("file_tool", "load_csv_data", csv_content=SMALL)
    assert exc.value.code == ErrorCode.TOOL_NOT_PERMITTED


async def test_research_is_labelled_model_generated():
    llm = StubLLM()
    res = await ResearchAgent().run(ctx_for(ResearchAgent(), llm=llm, profile_summary="6 rows", anomaly_summary="2 outliers"))
    assert res.findings_kind == FindingsKind.MODEL_GENERATED
    assert res.output["findings"]["model"] == "stub-7b" and "not verified" in res.output["disclaimer"]
    assert llm.calls[0]["purpose"] == "research" and llm.calls[0]["run_id"] is not None
    assert (await ResearchAgent().run(ctx_for(ResearchAgent(), llm=llm))).succeeded is False


async def test_report_separates_facts_from_narrative_and_flags_untraceable_numbers():
    llm = StubLLM(narrative="Risk is critical with 2 confirmed anomalies; estimated loss 50000 USD.")
    facts = {"risk": {"overall": "critical", "counts": {"critical": 2}}, "verification": {"confirmed": 2}}
    res = await ReportAgent().run(ctx_for(ReportAgent(), llm=llm, **facts))
    out = res.output
    assert res.findings_kind == FindingsKind.MIXED and out["narrative_status"] == "generated"
    assert out["unverified_numbers"] == ["50000"]
    assert "## Computed findings" in out["markdown"]
    assert "## Model-generated interpretation (not verified against the data)" in out["markdown"]
    assert out["missing_sections"]["anomalies"] == "not part of this plan"

    down = await ReportAgent().run(ctx_for(ReportAgent(), llm=StubLLM(fail=True), **facts))
    assert down.succeeded and down.findings_kind == FindingsKind.COMPUTED
    assert down.output["narrative"] is None and down.output["narrative_status"].startswith("unavailable")


# ------------------------------------------------------------------ end to end (DB)
async def _run(sessionmaker, csv_name: str, llm: StubLLM):
    catalog = AgentCatalog(tool_fabric.available_tools())
    for agent in builtin_agents():
        catalog.add(agent)
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker, llm=lambda: llm)
    csv = (SAMPLES / csv_name).read_text(encoding="utf-8")
    run = await mgr.submit(rule_planner.plan_spec(OBJECTIVE, csv), dataset_csv=csv)
    await mgr.wait(run.id, 60)
    async with sessionmaker() as s:
        row = await RunRepository(s).require_run(run.id)
        return row, {t.task_key: t for t in row.tasks}


EXPECTED = [  # file, top component, worst severity, quality facts
    ("incident_telemetry.csv", "PaymentGateway", "critical", {"missing_cells": 0}),
    ("payments_transactions.csv", "electronics", "critical", {"missing_cells": 1}),
    ("server_metrics.csv", "web-3", "critical", {"missing_cells": 0}),
]


@pytest.mark.db
@pytest.mark.parametrize("csv_name,component,severity,profile", EXPECTED)
async def test_incident_pipeline_finds_the_injected_problem(sessionmaker, csv_name, component, severity, profile):
    run, tasks = await _run(sessionmaker, csv_name, StubLLM())
    assert run.state == RunState.SUCCEEDED, {k: (t.state, t.error) for k, t in tasks.items()}
    risk = tasks["risk"].output
    assert risk["components"][0]["component"] == component and risk["overall"] == severity
    assert tasks["verification"].output["findings"]["confirmed"] > 0
    assert tasks["ingest_profile"].output["findings"]["missing_cells"] == profile["missing_cells"]
    report = tasks["report"]
    assert report.findings_kind == FindingsKind.MIXED
    assert report.output["facts"]["risk"]["top_components"][0]["component"] == component
    assert tasks["research"].findings_kind == FindingsKind.MODEL_GENERATED
    # anomaly detection and statistics did not wait for each other: both READY before either finished.
    # (Wall-clock overlap is not asserted: on these small files each takes ~tens of ms. Measured overlap
    # of concurrent tasks is covered by test_runtime's probe tests.)
    async with sessionmaker() as s:
        events = await RunRepository(s).events_after(run.id)
    seq = {(e.event_type, e.run_task_id): e.seq for e in events}
    a_id, st_id = tasks["anomaly_detection"].id, tasks["statistics"].id
    first_done = min(seq[("TASK_SUCCEEDED", a_id)], seq[("TASK_SUCCEEDED", st_id)])
    assert seq[("TASK_READY", a_id)] < first_done and seq[("TASK_READY", st_id)] < first_done


@pytest.mark.db
async def test_model_outage_degrades_to_computed_report(sessionmaker):
    run, tasks = await _run(sessionmaker, "incident_telemetry.csv", StubLLM(fail=True))
    assert tasks["research"].state == TaskState.FAILED  # optional
    report = tasks["report"]
    assert report.state == TaskState.SUCCEEDED and report.findings_kind == FindingsKind.COMPUTED
    assert report.output["missing_sections"]["research"] == "upstream 'research' ended FAILED"
    assert report.output["narrative_status"].startswith("unavailable")
    assert run.state == RunState.PARTIALLY_SUCCEEDED
