"""USD price per million tokens. Source: Anthropic pricing, checked 2026-12-20.

Update this table when prices change; unknown models cost 0 and are flagged `priced=False`.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float
    # Haiku 5.5 charges more once the prompt passes 100K tokens.
    long_prompt_threshold: int | None = None
    long_input: float | None = None
    long_output: float | None = None
    long_cache_read: float | None = None


# Cache writes (5 min TTL) cost 1.25x the input price.
CACHE_WRITE_MULTIPLIER = 1.25

PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(
        input=0.10,
        output=0.50,
        cache_read=0.01,
        long_prompt_threshold=100_000,
        long_input=0.50,
        long_output=2.50,
        long_cache_read=0.05,
    ),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10),
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20),
}


def cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> tuple[float, bool]:
    """Return (cost, priced). `input_tokens` is the total prompt size, cache tokens included."""
    price = PRICES.get(model)
    if price is None:
        return 0.0, False
    in_rate, out_rate, cr_rate = price.input, price.output, price.cache_read
    if (
        price.long_prompt_threshold is not None
        and input_tokens > price.long_prompt_threshold
        and price.long_input is not None
        and price.long_output is not None
    ):
        in_rate, out_rate = price.long_input, price.long_output
        cr_rate = price.long_cache_read or cr_rate
    uncached = max(input_tokens - cache_read_tokens - cache_write_tokens, 0)
    total = (
        uncached * in_rate
        + cache_write_tokens * in_rate * CACHE_WRITE_MULTIPLIER
        + cache_read_tokens * cr_rate
        + output_tokens * out_rate
    ) / 1_000_000
    return round(total, 8), True
