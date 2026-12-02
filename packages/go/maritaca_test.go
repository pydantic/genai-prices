package genai_prices_test

import (
	"math"
	"testing"

	"github.com/pydantic/genai-prices/packages/go"
)

func TestMaritacaConvertedPrices(t *testing.T) {
	for _, test := range []struct {
		model, canonical     string
		input, cache, output float64
	}{
		{"S5", "s5", .5, .05, 2.5},
		{"S5-nano", "s5-nano", .1, .01, .6},
		{"S5-br-sp", "s5-br-sp", .65, .065, 3.25},
		{"sabia-4-thinking", "sabia-4-thinking", 5, 1.25, 40},
		{"sabia-4-thinking-br-sp", "sabia-4-thinking-br-sp", 6.5, 1.63, 52},
		{"sabia-4-2026-01-06", "sabia-4", 5, 1.25, 20},
		{"sabia-4-br-sp", "sabia-4-br-sp", 6.5, 1.63, 26},
		{"sabia-4-small", "sabiazinho-4", 1, .25, 4},
		{"sabiazinho-4-br-sp", "sabiazinho-4-br-sp", 1.3, .33, 5.2},
	} {
		price, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Model: test.model, ProviderAPIURL: "https://chat.maritaca.ai/api",
			Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 2_000_000,
				genai_prices.UsageCacheReadTokens: 1_000_000, genai_prices.UsageOutputTokens: 1_000_000},
		})
		if err != nil {
			t.Fatal(err)
		}
		usd := func(brl float64) float64 { return math.Round(brl/5.5501*1e8) / 1e8 }
		if price.ProviderID != "maritaca" || price.ModelID != test.canonical ||
			math.Abs(price.InputPrice-usd(test.input)-usd(test.cache)) > 1e-12 ||
			math.Abs(price.OutputPrice-usd(test.output)) > 1e-12 {
			t.Fatalf("%s: unexpected converted prices: %#v", test.model, price)
		}
	}
}

func TestMaritacaChatUsage(t *testing.T) {
	for _, flavor := range []string{"default", "chat"} {
		extracted, err := genai_prices.ExtractUsage(genai_prices.ExtractRequest{
			ProviderAPIURL: "https://chat.maritaca.ai/api/chat/completions", APIFlavor: flavor,
			ResponseJSON: []byte(`{"model":"S5","usage":{"prompt_tokens":1000,"prompt_tokens_details":{"cached_tokens":400},"completion_tokens":100,"completion_tokens_details":{"reasoning_tokens":60}}}`),
		})
		if err != nil {
			t.Fatal(err)
		}
		if extracted.Usage[genai_prices.UsageCacheReadTokens] != 400 || extracted.Usage[genai_prices.UsageOutputReasoningTokens] != 60 {
			t.Fatalf("lost usage breakdown: %#v", extracted)
		}
		price, err := genai_prices.Calculate(genai_prices.PriceRequest{Model: extracted.Model, ProviderID: extracted.ProviderID, Usage: extracted.Usage})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(price.InputPrice-.000057656622) > 1e-15 || math.Abs(price.OutputPrice-.000045044233) > 1e-15 {
			t.Fatalf("unexpected cache/reasoning price: %#v", price)
		}
	}
}

func TestMaritacaRejectsUnrelatedURLsAndModels(t *testing.T) {
	for _, url := range []string{"https://chat.maritaca.ai.evil.test/api", "https://evil.test/https://chat.maritaca.ai/api", "https://chat.maritaca.ai/apix"} {
		if _, err := genai_prices.Calculate(genai_prices.PriceRequest{Model: "S5", ProviderAPIURL: url}); err == nil {
			t.Fatalf("unexpected provider match for %s", url)
		}
	}
	for _, model := range []string{"S5-free", "s5-nano-br-sp", "sabia-4-unknown", "sabia-3"} {
		if _, err := genai_prices.Calculate(genai_prices.PriceRequest{Model: model, ProviderID: "maritaca"}); err == nil {
			t.Fatalf("unexpected model match for %s", model)
		}
	}
}
