"""Retry delay shared by the runtime and the model gateway."""
from __future__ import annotations

import random

from app.contracts.agent import RetryPolicy


def backoff_delay(policy: RetryPolicy, failed_attempts: int, rng: random.Random) -> float:
    """Exponential backoff capped at ``max_delay_s``; with jitter, uniform in [d/2, d] ("equal jitter")."""
    delay = min(policy.max_delay_s, policy.base_delay_s * (2 ** (failed_attempts - 1)))
    return delay / 2 + rng.uniform(0, delay / 2) if policy.jitter else delay
