from typing import Dict, List, Optional
from app.agents.base import BaseAgent

class AgentRegistry:
    def __init__(self):
        self._agents: Dict[str, BaseAgent] = {}

    def register_agent(self, agent: BaseAgent) -> None:
        self._agents[agent.id] = agent

    def get_agent(self, agent_id: str) -> Optional[BaseAgent]:
        return self._agents.get(agent_id)

    def list_agents(self) -> List[BaseAgent]:
        return list(self._agents.values())

    def remove_agent(self, agent_id: str) -> bool:
        if agent_id in self._agents:
            del self._agents[agent_id]
            return True
        return False

    def update_agent_status(self, agent_id: str, status: str) -> bool:
        agent = self.get_agent(agent_id)
        if agent:
            agent.status = status
            return True
        return False

# Global agent registry instance
agent_registry = AgentRegistry()
