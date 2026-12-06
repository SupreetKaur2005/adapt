"""Tracks running counts: PASS/BLOCK/PIVOT rate and real model API usage
(prompt/completion tokens and call counts reported by Ollama). Feeds
`eval.cost_analysis` and the UI's "time + API usage" panel.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


@dataclass
class Metrics:
    verdict_counts: Counter = field(default_factory=Counter)
    cumulative_cost: float = 0.0
    prompt_tokens: int = 0
    eval_tokens: int = 0
    model_calls: int = 0

    def record_verdict(self, verdict: str) -> None:
        self.verdict_counts[verdict] += 1

    def record_cost(self, cost: float) -> None:
        self.cumulative_cost += cost

    def record_tokens(self, prompt: int, completion: int) -> None:
        """Accumulate real token counts returned by the model backend."""
        self.prompt_tokens += int(prompt or 0)
        self.eval_tokens += int(completion or 0)
        self.model_calls += 1

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.eval_tokens
