from __future__ import annotations

from dataclasses import dataclass


class CostCapExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelPricing:
    input_per_mtok: float
    output_per_mtok: float


class CostTracker:
    def __init__(self, *, cap_usd: float, pricing: dict[str, ModelPricing]) -> None:
        self._cap = cap_usd
        self._pricing = pricing
        self._total = 0.0

    @property
    def total_usd(self) -> float:
        return self._total

    def add(self, *, model: str, input_tokens: int, output_tokens: int) -> None:
        p = self._pricing.get(model)
        if p is None:
            return
        cost = (
            input_tokens * p.input_per_mtok + output_tokens * p.output_per_mtok
        ) / 1_000_000
        self._total += cost
        if self._total > self._cap:
            raise CostCapExceeded(
                f"cap={self._cap} exceeded, total={self._total:.4f}"
            )
