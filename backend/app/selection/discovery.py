from typing import List
from app.contracts.workflow import CandidateAgent
from app.registry.registry import agent_registry, AgentRegistry
from app.core.config import settings

class CapabilityDiscovery:
    def __init__(
        self,
        registry: AgentRegistry = agent_registry,
        weight_cap: float = settings.WEIGHT_CAPABILITY,
        weight_rel: float = settings.WEIGHT_RELIABILITY,
        weight_avail: float = settings.WEIGHT_AVAILABILITY,
        weight_perf: float = settings.WEIGHT_PERFORMANCE
    ):
        self.registry = registry
        self.weight_cap = weight_cap
        self.weight_rel = weight_rel
        self.weight_avail = weight_avail
        self.weight_perf = weight_perf

    def discover_candidates(self, required_capabilities: List[str], task_name: str = "") -> List[CandidateAgent]:
        agents = self.registry.list_agents()
        candidates: List[CandidateAgent] = []

        req_set = set(required_capabilities)
        total_req = len(req_set)

        for agent in agents:
            # 1. Inspect Agent Card Capability Overlap
            agent_caps_set = set(agent.capabilities)
            matched = list(req_set.intersection(agent_caps_set))
            missing = list(req_set - agent_caps_set)

            if total_req > 0:
                list_match_score = len(matched) / total_req
            else:
                list_match_score = 1.0

            # 2. Inspect Agent Card Natural Language Description Match
            card_text = (agent.name + " " + agent.description + " " + " ".join(agent.capabilities)).lower()
            semantic_hits = sum(1 for req in required_capabilities if any(token in card_text for token in req.lower().split('_')))
            semantic_score = (semantic_hits / total_req) if total_req > 0 else 1.0

            # Combined Agent Card Capability Score
            cap_match_score = (0.80 * list_match_score) + (0.20 * semantic_score)

            # Deterministic Multi-Criteria Policy Formula:
            # Final Score = 0.40 * AgentCardCapMatch + 0.25 * Reliability + 0.15 * Availability + 0.20 * Performance
            final_score = (
                (self.weight_cap * cap_match_score) +
                (self.weight_rel * agent.reliability) +
                (self.weight_avail * agent.availability) +
                (self.weight_perf * agent.performance)
            )

            reason = f"Evaluated Agent Card '{agent.name}': {int(cap_match_score*100)}% Card Capability & Description Match, {int(agent.reliability*100)}% Reliability, {int(agent.availability*100)}% Availability, {int(agent.performance*100)}% Performance."

            candidates.append(
                CandidateAgent(
                    agent_id=agent.id,
                    agent_name=agent.name,
                    matched_capabilities=matched,
                    missing_capabilities=missing,
                    capability_match_score=round(cap_match_score, 3),
                    reliability=round(agent.reliability, 3),
                    availability=round(agent.availability, 3),
                    performance=round(agent.performance, 3),
                    final_score=round(final_score, 4),
                    selection_reason=reason
                )
            )

        # Sort candidates descending by final_score
        candidates.sort(key=lambda c: c.final_score, reverse=True)
        return candidates

# Global instance
capability_discovery = CapabilityDiscovery()
