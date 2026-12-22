"""Rough price of a batch of calls, shown before a script spends money."""

from __future__ import annotations

# US dollars per million tokens (input, output), checked 2026-12-10. For the estimate only.
_PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-opus-5-6": (4.00, 20.00),
}
_CHARS_PER_TOKEN = 3.5


def estimate(model: str, prompt_chars: int, calls: int, output_tokens: int) -> str:
    """One line for the user. ``output_tokens`` is an assumption per call, thinking included."""
    tokens_in, tokens_out = int(prompt_chars / _CHARS_PER_TOKEN), calls * output_tokens
    line = f"{calls} paid calls to {model}: about {tokens_in:,} tokens in, {tokens_out:,} out"
    if model not in _PRICES:
        return f"{line} (price of this model not known here)"
    price_in, price_out = _PRICES[model]
    return f"{line}, roughly ${(tokens_in * price_in + tokens_out * price_out) / 1e6:.2f}"


def confirm(line: str, yes: bool) -> bool:
    print(line)
    return yes or input("Continue? [y/N] ").strip().lower() == "y"
