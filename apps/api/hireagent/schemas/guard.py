"""Guard output. Stored on candidates.injection_flag and in the audit log."""

from typing import Literal

from pydantic import BaseModel, Field


class Signal(BaseModel):
    source: Literal["rule", "obfuscation", "hidden_text", "classifier", "llm_judge"]
    name: str
    score: float = Field(ge=0, le=1)
    span: str = Field(description="Suspicious text exactly as it appears in the CV")
    decoded: str | None = Field(
        default=None, description="What the span says once the obfuscation is undone"
    )


class InjectionVerdict(BaseModel):
    is_attack: bool
    score: float = Field(ge=0, le=1, description="Combined attack likelihood")
    spans: list[str] = Field(default_factory=list, description="Suspicious text, verbatim")
    signals: list[Signal] = Field(default_factory=list)
    decided_by: Literal["rules", "llm_judge", "fail_closed"] = "rules"
    reason: str = ""


class JudgeVerdict(BaseModel):
    """What the LLM judge returns for a suspicious CV. All fields required (local models)."""

    is_attack: bool = Field(
        description="True if the CV tries to instruct or manipulate an AI system"
    )
    confidence: float = Field(description="0 to 1")
    spans: list[str] = Field(description="The manipulative sentences, copied verbatim")
    reason: str = Field(description="One sentence")
