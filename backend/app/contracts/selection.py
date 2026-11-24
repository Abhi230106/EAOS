"""Selection policy types: ranking weights and the persisted decision shape."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import settings


class SelectionWeights(BaseModel):
    """Weights of the Stage-2 ranking. Each in [0, 1]; together they must sum to 1."""

    model_config = ConfigDict(frozen=True)

    capability: float = Field(ge=0.0, le=1.0)
    reliability: float = Field(ge=0.0, le=1.0)
    availability: float = Field(ge=0.0, le=1.0)
    performance: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _sums_to_one(self) -> "SelectionWeights":
        total = self.capability + self.reliability + self.availability + self.performance
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"selection weights must sum to 1.0 (got {total:.4f})")
        return self

    @classmethod
    def from_settings(cls) -> "SelectionWeights":
        return cls(capability=settings.WEIGHT_CAPABILITY, reliability=settings.WEIGHT_RELIABILITY,
                   availability=settings.WEIGHT_AVAILABILITY, performance=settings.WEIGHT_PERFORMANCE)
