"""Standard Wilder RSI for labeled paper observations."""
from collections.abc import Sequence
from math import isfinite

LABEL = "Paper observation | Standard 14-day RSI (Wilder)"


def wilder_rsi14(closes: Sequence[float]) -> float | None:
    """Use consecutive completed, split-consistent daily closes, oldest first.

    Return None if history is too short or the smoothed series is fully flat.
    Callers control the as-of cutoff, trading-session continuity and price basis.
    """
    if any(isinstance(v, bool) or not isfinite(v) or v <= 0 for v in closes):
        raise ValueError("Daily closing prices must be finite and positive.")
    periods = 14
    if len(closes) <= periods:
        return None
    changes = [current - previous for previous, current in zip(closes, closes[1:])]
    gain = sum(max(change, 0) for change in changes[:periods]) / periods
    loss = sum(max(-change, 0) for change in changes[:periods]) / periods
    for change in changes[periods:]:
        gain = (gain * (periods - 1) + max(change, 0)) / periods
        loss = (loss * (periods - 1) + max(-change, 0)) / periods
    return 100 * (gain / (gain + loss)) if gain + loss > 0 else None
