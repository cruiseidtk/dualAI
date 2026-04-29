import pytest

from dualai.observability.cost import CostCapExceeded, CostTracker, ModelPricing


def test_adds_and_totals():
    t = CostTracker(
        cap_usd=2.0,
        pricing={"haiku": ModelPricing(input_per_mtok=0.25, output_per_mtok=1.25)},
    )
    t.add(model="haiku", input_tokens=1_000_000, output_tokens=1_000_000)
    assert round(t.total_usd, 4) == round(0.25 + 1.25, 4)


def test_raises_when_cap_exceeded():
    t = CostTracker(
        cap_usd=0.10,
        pricing={"haiku": ModelPricing(input_per_mtok=1.0, output_per_mtok=1.0)},
    )
    with pytest.raises(CostCapExceeded) as exc:
        t.add(model="haiku", input_tokens=1_000_000, output_tokens=0)
    assert "cap" in str(exc.value).lower()


def test_unknown_model_counts_zero_but_does_not_crash():
    t = CostTracker(cap_usd=1.0, pricing={})
    t.add(model="??", input_tokens=1000, output_tokens=1000)
    assert t.total_usd == 0.0
