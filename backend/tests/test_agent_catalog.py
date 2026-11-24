"""Agent contracts and health checks (no database needed)."""
import pytest

from app.agents.base import BaseAgent
from app.agents.builtin import builtin_agents
from app.contracts.agent import AgentResult
from app.contracts.enums import AgentStatus
from app.core.errors import EAOSError, ErrorCode
from app.registry.catalog import AgentCatalog
from app.tools.fabric import ToolFabric


class _Agent(BaseAgent):
    async def run(self, ctx):
        return AgentResult.ok({})


def test_every_builtin_declares_a_valid_contract():
    agents = builtin_agents()
    keys = [a.contract.agent_id for a in agents]
    assert len(keys) == len(set(keys)) == len(agents)
    for agent in agents:
        c = agent.contract
        assert c.capabilities and c.version == "1.0.0"


def test_builtin_permitted_tools_exist_in_tool_fabric():
    available = set(ToolFabric().available_tools())
    for agent in builtin_agents():
        assert set(agent.contract.permitted_tools) <= available, agent.id


async def test_health_check_passes_when_tools_available():
    agent = _Agent("needs-calc", "N", "d", ["statistics"], permitted_tools=("python_calc",))
    report = await agent.health_check(["python_calc", "file_tool"])
    assert report.status == AgentStatus.ONLINE


async def test_health_check_offline_when_tool_missing():
    agent = _Agent("needs-web", "N", "d", ["research"], permitted_tools=("web_search",))
    report = await agent.health_check(["python_calc"])
    assert report.status == AgentStatus.OFFLINE
    assert report.detail == {"missing_tools": ["web_search"]}


def test_invalid_declaration_is_rejected_when_added_to_catalog():
    bad = _Agent("Bad Key!", "N", "d", ["x"])
    with pytest.raises(Exception):
        AgentCatalog().add(bad)


def test_catalog_rejects_duplicate_implementation():
    catalog = AgentCatalog()
    catalog.add(_Agent("dup", "N", "d", ["x"]))
    with pytest.raises(EAOSError) as exc:
        catalog.add(_Agent("dup", "N", "d", ["x"]))
    assert exc.value.code == ErrorCode.CONFLICT
