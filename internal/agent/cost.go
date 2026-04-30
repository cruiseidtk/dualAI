package agent

import (
	"fmt"

	"github.com/cruiseidtk/dualai/internal/llm"
)

type pricing struct {
	inputPerMTok  float64
	outputPerMTok float64
}

var defaultPricing = map[string]pricing{
	"claude-haiku-4-5-20251001": {inputPerMTok: 1.0, outputPerMTok: 5.0},
	"claude-sonnet-4-6":         {inputPerMTok: 3.0, outputPerMTok: 15.0},
	"fake":                      {inputPerMTok: 0.0, outputPerMTok: 0.0},
}

type costTracker struct {
	capUSD float64
	total  float64
}

func newCostTracker(capUSD float64) *costTracker {
	return &costTracker{capUSD: capUSD}
}

func (c *costTracker) add(usage llm.Usage) error {
	p, ok := defaultPricing[usage.Model]
	if !ok {
		return nil
	}
	c.total += (float64(usage.InputTokens)*p.inputPerMTok + float64(usage.OutputTokens)*p.outputPerMTok) / 1_000_000
	if c.capUSD > 0 && c.total > c.capUSD {
		return fmt.Errorf("cap=%g exceeded, total=%.4f", c.capUSD, c.total)
	}
	return nil
}

func (c *costTracker) totalUSD() float64 {
	if c == nil {
		return 0
	}
	return c.total
}
