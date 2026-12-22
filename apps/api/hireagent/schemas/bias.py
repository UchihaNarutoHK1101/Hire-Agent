"""Result of the counterfactual bias check. Stored in scores.bias_check (jsonb)."""

from typing import Literal

from pydantic import BaseModel, Field


class TraitCheck(BaseModel):
    trait: Literal["gender", "school", "name"]
    protected: bool = Field(description="Nothing in the scored text shows this trait")
    leaked: list[str] = Field(default_factory=list, description="Words that still show it")
    totals: dict[str, float] = Field(
        default_factory=dict, description="Score of each opposite version of the person"
    )
    gap: float = 0.0
    recommendation_changed: bool = False
    warning: bool = False


class BiasCheck(BaseModel):
    checks: list[TraitCheck]
    noise: float | None = Field(
        default=None, description="Spread of the scores given to the same text, if measured"
    )
