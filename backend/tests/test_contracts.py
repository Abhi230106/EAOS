import pytest
from pydantic import ValidationError

from app.contracts.agent import AgentContract, AgentResult, RetryPolicy
from app.contracts.enums import TaskState, can_transition
from app.contracts.plan import InputRef, PlanSpec, TaskSpec
from app.core.errors import ErrorCode


# ---------------------------------------------------------------- AgentContract

def test_agent_contract_defaults_and_immutability():
    c = AgentContract(agent_id="data_profiler", name="Profiler", capabilities=("data_profiling",))
    assert c.version == "1.0.0"
    assert c.max_concurrency == 1
    assert c.retry_policy.max_attempts == 3
    with pytest.raises(ValidationError):
        c.name = "changed"  # frozen


@pytest.mark.parametrize(
    "kwargs",
    [
        {"agent_id": "Bad ID", "capabilities": ("x",)},
        {"agent_id": "ok", "capabilities": ()},
        {"agent_id": "ok", "capabilities": ("dup", "dup")},
        {"agent_id": "ok", "capabilities": ("x",), "version": "1.0"},
        {"agent_id": "ok", "capabilities": ("x",), "timeout_s": 0},
    ],
)
def test_agent_contract_rejects_invalid(kwargs):
    with pytest.raises(ValidationError):
        AgentContract(name="n", **kwargs)


def test_retry_policy_bounds():
    with pytest.raises(ValidationError):
        RetryPolicy(base_delay_s=5, max_delay_s=1)


# ---------------------------------------------------------------- AgentResult

def test_agent_result_ok_and_fail():
    ok = AgentResult.ok({"rows": 3})
    assert ok.succeeded and ok.output == {"rows": 3} and ok.error is None

    timeout = AgentResult.fail(ErrorCode.TIMEOUT, "slow")
    assert not timeout.succeeded and timeout.error.retryable is True

    bad_input = AgentResult.fail(ErrorCode.INVALID_INPUT, "no csv")
    assert bad_input.error.retryable is False


def test_agent_result_rejects_inconsistent_states():
    with pytest.raises(ValidationError):
        AgentResult(succeeded=True)  # success without output
    with pytest.raises(ValidationError):
        AgentResult(succeeded=False, output={"x": 1})  # failure without error


# ---------------------------------------------------------------- TaskState

def test_task_state_transitions():
    assert can_transition(TaskState.PENDING, TaskState.READY)
    assert can_transition(TaskState.RUNNING, TaskState.RETRYING)
    assert can_transition(TaskState.RETRYING, TaskState.RUNNING)
    assert not can_transition(TaskState.FAILED, TaskState.SUCCEEDED)
    assert not can_transition(TaskState.PENDING, TaskState.SUCCEEDED)
    assert TaskState.BLOCKED.is_terminal and not TaskState.RETRYING.is_terminal


# ---------------------------------------------------------------- Plan specs

def _task(key, deps=(), **kw):
    return TaskSpec(key=key, title=key, required_capabilities=["cap"], depends_on=list(deps), **kw)


def test_plan_spec_valid():
    plan = PlanSpec(
        objective="analyse",
        planner="rule",
        tasks=[
            _task("ingest"),
            _task("profile", ["ingest"], inputs={"records": InputRef(ref="ingest.records")}),
        ],
    )
    assert [t.key for t in plan.tasks] == ["ingest", "profile"]


def test_task_spec_input_must_reference_dependency():
    with pytest.raises(ValidationError, match="not in depends_on"):
        _task("profile", [], inputs={"records": {"ref": "ingest.records"}})


def test_task_spec_rejects_self_dependency():
    with pytest.raises(ValidationError, match="depends on itself"):
        _task("a", ["a"])


def test_plan_spec_rejects_unknown_dependency_and_duplicates():
    with pytest.raises(ValidationError, match="unknown task"):
        PlanSpec(objective="o", planner="rule", tasks=[_task("a", ["ghost"])])
    with pytest.raises(ValidationError, match="duplicate task keys"):
        PlanSpec(objective="o", planner="rule", tasks=[_task("a"), _task("a")])


def test_llm_plan_must_name_model():
    with pytest.raises(ValidationError, match="model"):
        PlanSpec(objective="o", planner="llm", tasks=[_task("a")])
