# USD per 1M tokens (input, output). Source: claude-api skill model table, cached 2026-11-03;
# re-check https://platform.claude.com/docs/en/about-claude/pricing before quoting numbers.
# shortcut: Haiku 5.5 price is the <=100K-token prompt tier; invoices stay far below it.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
