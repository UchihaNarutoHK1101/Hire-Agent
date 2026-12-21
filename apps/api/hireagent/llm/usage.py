"""Token and cost accounting per LLM call, summed per node or per run."""

from dataclasses import dataclass, field
from typing import Any

from hireagent.llm.pricing import cost_usd


@dataclass(frozen=True)
class LLMUsage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    priced: bool = True
    latency_ms: float = 0.0

    @classmethod
    def from_message(
        cls, model: str, message: Any, latency_ms: float = 0.0, *, local: bool = False
    ) -> "LLMUsage":
        """Build from a LangChain AIMessage (`usage_metadata`); missing usage counts as 0.

        `local=True` (Ollama) costs 0 USD but still counts tokens and latency.
        """
        meta: dict[str, Any] = dict(getattr(message, "usage_metadata", None) or {})
        details: dict[str, Any] = dict(meta.get("input_token_details") or {})
        input_tokens = int(meta.get("input_tokens") or 0)
        output_tokens = int(meta.get("output_tokens") or 0)
        cache_read = int(details.get("cache_read") or 0)
        cache_write = int(details.get("cache_creation") or 0)
        if local:
            cost, priced = 0.0, True
        else:
            cost, priced = cost_usd(
                model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
            )
        return cls(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            cost_usd=cost,
            priced=priced,
            latency_ms=latency_ms,
        )


@dataclass
class UsageTracker:
    """Collects LLMUsage records, e.g. one tracker per graph run."""

    calls: list[LLMUsage] = field(default_factory=list)

    def add(self, usage: LLMUsage) -> None:
        self.calls.append(usage)

    @property
    def input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.calls)

    @property
    def output_tokens(self) -> int:
        return sum(c.output_tokens for c in self.calls)

    @property
    def cost_usd(self) -> float:
        return round(sum(c.cost_usd for c in self.calls), 8)

    @property
    def latency_ms(self) -> float:
        return sum(c.latency_ms for c in self.calls)

    def summary(self) -> dict[str, Any]:
        return {
            "calls": len(self.calls),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": self.cost_usd,
            "latency_ms": round(self.latency_ms, 1),
            "all_priced": all(c.priced for c in self.calls),
        }
