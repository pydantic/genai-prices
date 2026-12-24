package genai_prices_test

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/pydantic/genai-prices/packages/go"
)

func TestPriceContextContract(t *testing.T) {
	data, err := os.ReadFile("../../tests/fixtures/price_context.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Providers json.RawMessage    `json:"providers"`
		Usage     genai_prices.Usage `json:"usage"`
		Cases     []struct {
			Name      string            `json:"name"`
			Timestamp string            `json:"timestamp"`
			Context   map[string]string `json:"context"`
			Input     float64           `json:"input"`
			Output    float64           `json:"output"`
			Total     float64           `json:"total"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	calculator, err := genai_prices.NewCalculatorFromJSON(fixture.Providers)
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range fixture.Cases {
		t.Run(test.Name, func(t *testing.T) {
			timestamp, err := time.Parse(time.RFC3339, test.Timestamp)
			if err != nil {
				t.Fatal(err)
			}
			result, err := calculator.Calculate(genai_prices.PriceRequest{
				Usage: fixture.Usage, Model: "context-model", ProviderID: "testing",
				Timestamp: timestamp, PriceContext: test.Context,
			})
			if err != nil {
				t.Fatal(err)
			}
			if result.InputPrice != test.Input || result.OutputPrice != test.Output || result.TotalPrice != test.Total {
				t.Fatalf("got %+v, want %v/%v/%v", result, test.Input, test.Output, test.Total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestOpenAIServiceTiers(t *testing.T) {
	for _, test := range []struct {
		model, tier string
		total       float64
	}{
		{"o3", "flex", 4.8125}, {"o3", "priority", 16.84375},
		{"o4-mini", "flex", 2.647}, {"o4-mini", "priority", 9.625},
		{"gpt-5-mini", "flex", 1.096875}, {"gpt-6.1-sol", "fast", 36.1},
		{"gpt-6.1-sol", "priority", 36.1}, {"gpt-6.1-terra", "flex", 4.5125},
		{"gpt-6.1-terra", "fast", 18.05}, {"gpt-6.1-terra", "priority", 18.05},
	} {
		t.Run(test.model+"/"+test.tier, func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000, genai_prices.UsageCacheReadTokens: 250_000, genai_prices.UsageOutputTokens: 1_000_000},
				Model: test.model, ProviderID: "openai", Timestamp: time.Date(2026, 10, 26, 0, 0, 0, 0, time.UTC),
				PriceContext: map[string]string{"service_tier": test.tier},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.total) > 1e-12 {
				t.Fatalf("got %v, want %v", result.TotalPrice, test.total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestBatchProcessing(t *testing.T) {
	for _, test := range []struct {
		provider, model string
		timestamp       time.Time
		total           float64
	}{
		{"openai", "o3", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 4.875},
		{"anthropic", "claude-sonnet-5", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 5.775},
		{"google", "gemini-3.5-flash", time.Date(2026, 5, 19, 0, 0, 0, 0, time.UTC), 5.08125},
		{"google", "gemini-3.5-flash-lite", time.Date(2026, 11, 2, 0, 0, 0, 0, time.UTC), 1.3675},
		{"google", "gemini-3.5-flash-lite", time.Date(2026, 11, 3, 0, 0, 0, 0, time.UTC), 1.36625},
		{"google", "gemini-3.7-flash", time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC), 2.165625},
		{"google", "gemini-3.7-flash", time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC), 4.33125},
		{"google", "gemini-4-argon", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 5.7625},
		{"google", "gemini-4-argon", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 11.525},
		{"google", "gemini-4-carbon", time.Date(2026, 11, 16, 0, 0, 0, 0, time.UTC), 5.7625},
		{"google", "gemini-4-carbon", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 11.525},
		{"google", "gemini-4-hydrogen", time.Date(2026, 11, 15, 0, 0, 0, 0, time.UTC), 8.64375},
		{"google", "gemini-4-hydrogen", time.Date(2026, 11, 16, 0, 0, 0, 0, time.UTC), 4.321875},
		{"google", "gemini-4-neon", time.Date(2026, 11, 18, 0, 0, 0, 0, time.UTC), 17.2875},
		{"google", "gemini-4-neon", time.Date(2026, 11, 19, 0, 0, 0, 0, time.UTC), 8.64375},
		{"google", "gemini-helium", time.Date(2026, 12, 18, 0, 0, 0, 0, time.UTC), 4.321875},
		{"groq", "openai/gpt-oss-120b", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 0.375},
		{"mistral", "mistral-small-2603", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 0.358125},
		{"x-ai", "grok-4.3", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 5.58},
	} {
		t.Run(test.provider+"/"+test.model+"/"+test.timestamp.Format(time.DateOnly), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000, genai_prices.UsageCacheReadTokens: 250_000, genai_prices.UsageOutputTokens: 1_000_000},
				Model: test.model, ProviderID: test.provider, Timestamp: test.timestamp,
				PriceContext: map[string]string{"processing": "batch"},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.total) > 1e-12 {
				t.Fatalf("got %v, want %v", result.TotalPrice, test.total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestOpenAIGPT62PriceVariants(t *testing.T) {
	for _, test := range []struct {
		model, key, value  string
		inputTokens, total float64
	}{
		{"gpt-6.2-astra", "service_tier", "default", 200_000, 5.24}, {"gpt-6.2-astra", "service_tier", "default", 1_000_000, 21.28},
		{"gpt-6.2-astra", "service_tier", "fast", 200_000, 10.48}, {"gpt-6.2-astra", "service_tier", "fast", 1_000_000, 42.56},
		{"gpt-6.2-astra", "service_tier", "priority", 200_000, 10.48}, {"gpt-6.2-astra", "service_tier", "priority", 1_000_000, 42.56},
		{"gpt-6.2-astra", "processing", "batch", 200_000, 2.62}, {"gpt-6.2-astra", "processing", "batch", 1_000_000, 10.64},
		{"gpt-6.2-sol", "service_tier", "default", 200_000, 1.31}, {"gpt-6.2-sol", "service_tier", "default", 1_000_000, 5.32},
		{"gpt-6.2-sol", "service_tier", "fast", 200_000, 2.62}, {"gpt-6.2-sol", "service_tier", "fast", 1_000_000, 10.64},
		{"gpt-6.2-sol", "service_tier", "priority", 200_000, 2.62}, {"gpt-6.2-sol", "service_tier", "priority", 1_000_000, 10.64},
		{"gpt-6.2-sol", "processing", "batch", 200_000, 0.655}, {"gpt-6.2-sol", "processing", "batch", 1_000_000, 2.66},
	} {
		t.Run(fmt.Sprintf("%s/%s/%g", test.model, test.value, test.inputTokens), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{genai_prices.UsageInputTokens: test.inputTokens, genai_prices.UsageCacheReadTokens: 50_000, genai_prices.UsageCacheWriteTokens: 10_000, genai_prices.UsageOutputTokens: 100_000},
				Model: test.model, ProviderID: "openai", Timestamp: time.Date(2026, 11, 17, 0, 0, 0, 0, time.UTC),
				PriceContext: map[string]string{test.key: test.value},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.total) > 1e-12 {
				t.Fatalf("got %v, want %v", result.TotalPrice, test.total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestOpenAIGPT56SolPostPromoPriceVariants(t *testing.T) {
	before := time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC)
	after := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	for _, test := range []struct {
		key, value         string
		timestamp          time.Time
		inputTokens, total float64
	}{
		{"service_tier", "default", before, 200_000, 2.63}, {"service_tier", "default", after, 200_000, 3.7875},
		{"service_tier", "default", before, 1_000_000, 10.66}, {"service_tier", "default", after, 1_000_000, 14.075},
		{"service_tier", "flex", before, 200_000, 1.315}, {"service_tier", "flex", after, 200_000, 1.89375},
		{"service_tier", "flex", before, 1_000_000, 5.33}, {"service_tier", "flex", after, 1_000_000, 7.0375},
		{"service_tier", "priority", before, 200_000, 5.26}, {"service_tier", "priority", after, 200_000, 7.575},
		{"service_tier", "priority", before, 1_000_000, 21.32}, {"service_tier", "priority", after, 1_000_000, 28.15},
		{"service_tier", "fast", before, 200_000, 5.26}, {"service_tier", "fast", after, 200_000, 7.575},
		{"service_tier", "fast", before, 1_000_000, 21.32}, {"service_tier", "fast", after, 1_000_000, 28.15},
		{"processing", "batch", before, 200_000, 1.315}, {"processing", "batch", after, 200_000, 1.89375},
		{"processing", "batch", before, 1_000_000, 5.33}, {"processing", "batch", after, 1_000_000, 7.0375},
	} {
		t.Run(fmt.Sprintf("%s/%s/%g", test.value, test.timestamp.Format(time.DateOnly), test.inputTokens), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage:        genai_prices.Usage{genai_prices.UsageInputTokens: test.inputTokens, genai_prices.UsageCacheReadTokens: 50_000, genai_prices.UsageCacheWriteTokens: 10_000, genai_prices.UsageOutputTokens: 100_000},
				Model:        "gpt-5.6-sol",
				ProviderID:   "openai",
				Timestamp:    test.timestamp,
				PriceContext: map[string]string{test.key: test.value},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.total) > 1e-12 {
				t.Fatalf("got %v, want %v", result.TotalPrice, test.total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestOpenAIGPT62Ultrafast(t *testing.T) {
	for _, test := range []struct {
		model              string
		timestamp          time.Time
		inputTokens, total float64
	}{
		{"gpt-6.2-astra", time.Date(2026, 11, 17, 0, 0, 0, 0, time.UTC), 200_000, 15.72},
		{"gpt-6.2-astra", time.Date(2026, 11, 17, 0, 0, 0, 0, time.UTC), 1_000_000, 63.84},
		{"gpt-6.2-astra", time.Date(2027, 2, 28, 0, 0, 0, 0, time.UTC), 200_000, 15.72},
		{"gpt-6.2-astra", time.Date(2027, 3, 1, 0, 0, 0, 0, time.UTC), 200_000, 31.44},
		{"gpt-6.2-astra", time.Date(2027, 3, 1, 0, 0, 0, 0, time.UTC), 1_000_000, 127.68},
		{"gpt-6.2-sol", time.Date(2026, 11, 17, 0, 0, 0, 0, time.UTC), 200_000, 3.93},
		{"gpt-6.2-sol", time.Date(2026, 11, 17, 0, 0, 0, 0, time.UTC), 1_000_000, 15.96},
		{"gpt-6.2-sol", time.Date(2027, 2, 28, 0, 0, 0, 0, time.UTC), 200_000, 3.93},
		{"gpt-6.2-sol", time.Date(2027, 3, 1, 0, 0, 0, 0, time.UTC), 200_000, 7.86},
		{"gpt-6.2-sol", time.Date(2027, 3, 1, 0, 0, 0, 0, time.UTC), 1_000_000, 31.92},
	} {
		t.Run(fmt.Sprintf("%s/%s/%g", test.model, test.timestamp.Format(time.DateOnly), test.inputTokens), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{genai_prices.UsageInputTokens: test.inputTokens, genai_prices.UsageCacheReadTokens: 50_000, genai_prices.UsageCacheWriteTokens: 10_000, genai_prices.UsageOutputTokens: 100_000},
				Model: test.model, ProviderID: "openai", Timestamp: test.timestamp,
				PriceContext: map[string]string{"service_tier": "ultrafast"},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.total) > 1e-12 {
				t.Fatalf("got %v, want %v", result.TotalPrice, test.total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestGoogleGemini4ServiceTiers(t *testing.T) {
	for _, test := range []struct {
		model, tier string
		timestamp   time.Time
		total       float64
	}{
		{"gemini-4-hydrogen", "flex", time.Date(2026, 11, 15, 0, 0, 0, 0, time.UTC), 8.64375},
		{"gemini-4-hydrogen", "flex", time.Date(2026, 11, 16, 0, 0, 0, 0, time.UTC), 4.321875},
		{"gemini-4-hydrogen", "priority", time.Date(2026, 11, 15, 0, 0, 0, 0, time.UTC), 8.64375},
		{"gemini-4-hydrogen", "priority", time.Date(2026, 11, 16, 0, 0, 0, 0, time.UTC), 15.55875},
		{"gemini-4-neon", "flex", time.Date(2026, 11, 18, 0, 0, 0, 0, time.UTC), 17.2875},
		{"gemini-4-neon", "flex", time.Date(2026, 11, 19, 0, 0, 0, 0, time.UTC), 8.64375},
		{"gemini-4-neon", "priority", time.Date(2026, 11, 18, 0, 0, 0, 0, time.UTC), 17.2875},
		{"gemini-4-neon", "priority", time.Date(2026, 11, 19, 0, 0, 0, 0, time.UTC), 31.1175},
		{"gemini-helium", "flex", time.Date(2026, 12, 18, 0, 0, 0, 0, time.UTC), 4.321875},
		{"gemini-helium", "priority", time.Date(2026, 12, 18, 0, 0, 0, 0, time.UTC), 15.55875},
		{"gemini-4-carbon", "flex", time.Date(2026, 11, 16, 0, 0, 0, 0, time.UTC), 5.7625},
		{"gemini-4-carbon", "flex", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 11.525},
		{"gemini-4-carbon", "priority", time.Date(2026, 11, 16, 0, 0, 0, 0, time.UTC), 20.745},
		{"gemini-4-carbon", "priority", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 41.49},
		{"gemini-4-argon", "flex", time.Date(2026, 10, 13, 0, 0, 0, 0, time.UTC), 11.525},
		{"gemini-4-argon", "flex", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 5.7625},
		{"gemini-4-argon", "flex", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 11.525},
		{"gemini-4-argon", "priority", time.Date(2026, 10, 13, 0, 0, 0, 0, time.UTC), 11.525},
		{"gemini-4-argon", "priority", time.Date(2026, 10, 14, 0, 0, 0, 0, time.UTC), 20.745},
		{"gemini-4-argon", "priority", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 41.49},
	} {
		t.Run(test.model+"/"+test.tier+"/"+test.timestamp.Format(time.DateOnly), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000, genai_prices.UsageCacheReadTokens: 250_000, genai_prices.UsageOutputTokens: 1_000_000},
				Model: test.model, ProviderID: "google", Timestamp: test.timestamp,
				PriceContext: map[string]string{"service_tier": test.tier},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.total) > 1e-12 {
				t.Fatalf("got %v, want %v", result.TotalPrice, test.total)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestGoogleGemini25And3ServiceTiers(t *testing.T) {
	for _, test := range []struct {
		model          string
		timestamp      time.Time
		flex, priority float64
	}{
		{"gemini-2.5-flash", time.Date(2026, 3, 31, 0, 0, 0, 0, time.UTC), 2.9495, 2.9495},
		{"gemini-2.5-flash", time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC), 1.482, 5.3091},
		{"gemini-2.5-flash", time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC), 1.482, 5.3091},
		{"gemini-2.5-flash", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 1.3675, 4.9175},
		{"gemini-2.5-flash-lite", time.Date(2026, 3, 31, 0, 0, 0, 0, time.UTC), 0.5395, 0.5395},
		{"gemini-2.5-flash-lite", time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC), 0.272, 0.9711},
		{"gemini-2.5-pro", time.Date(2026, 3, 31, 0, 0, 0, 0, time.UTC), 16.9375, 16.9375},
		{"gemini-2.5-pro", time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC), 8.5, 30.4875},
		{"gemini-2.5-pro", time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC), 8.5, 30.4875},
		{"gemini-2.5-pro", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 2.165625, 7.79625},
		{"gemini-2.5-pro", time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC), 2.165625, 7.79625},
		{"gemini-2.5-pro", time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC), 4.33125, 15.5925},
		{"gemini-3-flash-preview", time.Date(2026, 3, 31, 0, 0, 0, 0, time.UTC), 3.5425, 3.5425},
		{"gemini-3-flash-preview", time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC), 1.78, 6.3765},
		{"gemini-3.1-flash-lite", time.Date(2026, 3, 31, 0, 0, 0, 0, time.UTC), 1.77125, 1.77125},
		{"gemini-3.1-flash-lite", time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC), 0.885625, 3.18825},
		{"gemini-3.1-pro-preview", time.Date(2026, 3, 31, 0, 0, 0, 0, time.UTC), 21.1, 21.1},
		{"gemini-3.1-pro-preview", time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC), 10.6, 37.98},
		{"gemini-3.5-flash", time.Date(2026, 5, 19, 0, 0, 0, 0, time.UTC), 5.0825, 18.2925},
		{"gemini-3.5-flash-lite", time.Date(2026, 7, 21, 0, 0, 0, 0, time.UTC), 1.3675, 4.9175},
		{"gemini-3.6-flash", time.Date(2026, 8, 12, 0, 0, 0, 0, time.UTC), 4.33125, 15.5925},
		{"gemini-3.6-flash", time.Date(2026, 8, 13, 0, 0, 0, 0, time.UTC), 2.165625, 7.79625},
		{"gemini-3.6-flash", time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC), 2.165625, 7.79625},
		{"gemini-3.6-flash", time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC), 4.33125, 15.5925},
		{"gemini-3.7-flash", time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC), 2.165625, 7.79625},
		{"gemini-3.7-flash", time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC), 4.33125, 15.5925},
		{"gemini-3.8-flash", time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC), 2.165625, 7.79625},
		{"gemini-3.8-flash", time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC), 4.33125, 15.5925},
	} {
		for tier, total := range map[string]float64{"flex": test.flex, "priority": test.priority} {
			t.Run(test.model+"/"+tier+"/"+test.timestamp.Format(time.DateOnly), func(t *testing.T) {
				result, err := genai_prices.Calculate(genai_prices.PriceRequest{
					Usage: genai_prices.Usage{
						genai_prices.UsageInputTokens: 1_000_000, genai_prices.UsageInputAudioTokens: 400_000,
						genai_prices.UsageCacheReadTokens: 250_000, genai_prices.UsageCacheAudioReadTokens: 100_000,
						genai_prices.UsageOutputTokens: 1_000_000,
					},
					Model: test.model, ProviderID: "google", Timestamp: test.timestamp,
					PriceContext: map[string]string{"service_tier": tier},
				})
				if err != nil {
					t.Fatal(err)
				}
				if math.Abs(result.TotalPrice-total) > 1e-12 {
					t.Fatalf("got %v, want %v", result.TotalPrice, total)
				}
				if len(result.Warnings) != 0 {
					t.Fatalf("got warnings %v", result.Warnings)
				}
			})
		}
	}
}

func TestGoogleGeminiProServiceTiersUpTo200K(t *testing.T) {
	for _, test := range []struct {
		model          string
		flex, priority float64
	}{
		{"gemini-2.5-pro", 0.6, 2.14875},
		{"gemini-3.1-pro-preview", 0.76, 2.718},
	} {
		for tier, total := range map[string]float64{"flex": test.flex, "priority": test.priority} {
			t.Run(test.model+"/"+tier, func(t *testing.T) {
				result, err := genai_prices.Calculate(genai_prices.PriceRequest{
					Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 200_000, genai_prices.UsageCacheReadTokens: 50_000, genai_prices.UsageOutputTokens: 100_000},
					Model: test.model, ProviderID: "google", Timestamp: time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC),
					PriceContext: map[string]string{"service_tier": tier},
				})
				if err != nil {
					t.Fatal(err)
				}
				if math.Abs(result.TotalPrice-total) > 1e-12 {
					t.Fatalf("got %v, want %v", result.TotalPrice, total)
				}
				if len(result.Warnings) != 0 {
					t.Fatalf("got warnings %v", result.Warnings)
				}
			})
		}
	}
}

func TestOpenAIPublishedFlexRates(t *testing.T) {
	for _, test := range []struct {
		model                        string
		inputTokens, cacheReadTokens float64
		inputPrice, outputPrice      float64
	}{
		{"o4-mini", 100_000, 100_000, 0.0138, 2.2},
		{"gpt-5.4", 272_000, 272_000, 0.03536, 7.5},
		{"gpt-5.4", 272_001, 272_001, 0.06800025, 11.25},
		{"gpt-5.5-pro", 272_000, 0, 4.08, 90},
		{"gpt-5.5-pro", 272_001, 0, 4.080015, 90},
	} {
		t.Run(test.model+"/"+fmt.Sprint(test.inputTokens), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{
					genai_prices.UsageInputTokens:     test.inputTokens,
					genai_prices.UsageCacheReadTokens: test.cacheReadTokens,
					genai_prices.UsageOutputTokens:    1_000_000,
				},
				Model: test.model, ProviderID: "openai", Timestamp: time.Date(2026, 10, 12, 0, 0, 0, 0, time.UTC),
				PriceContext: map[string]string{"service_tier": "flex"},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.InputPrice-test.inputPrice) > 1e-12 || math.Abs(result.OutputPrice-test.outputPrice) > 1e-12 {
				t.Fatalf("got %v/%v, want %v/%v", result.InputPrice, result.OutputPrice, test.inputPrice, test.outputPrice)
			}
			if len(result.Warnings) != 0 {
				t.Fatalf("got warnings %v", result.Warnings)
			}
		})
	}
}

func TestInvalidPriceVariants(t *testing.T) {
	for _, variant := range []string{
		`{"when":{},"prices":{}}`, `{"when":{"service_tier":null},"prices":{}}`,
		`{"when":{"service_tier":true},"prices":{}}`, `{"when":{"service_tier":"flex"}}`,
		`{"when":{"service_tier":"flex"},"prices":{"input_mtok":-1}}`,
		`{"when":{"service_tier":"flex"},"prices":{},"constraint":{"start_date":"bad"}}`,
	} {
		t.Run(variant, func(t *testing.T) {
			_, err := genai_prices.NewCalculatorFromJSON([]byte(`[{"id":"testing","name":"Testing","api_pattern":"testing","models":[{"id":"m","match":{"equals":"m"},"prices":{"input_mtok":1},"price_variants":[` + variant + `]}]}]`))
			if err == nil {
				t.Fatal("accepted invalid variant")
			}
		})
	}
	calculator := newTestCalculator(t, `[{"id":"testing","name":"Testing","api_pattern":"testing","models":[{"id":"m","match":{"equals":"m"},"prices":{"input_mtok":1},"price_variants":[{"when":{"service_tier":"flex"},"prices":{"cache_image_read_mtok":1}}]}]}]`)
	_, err := calculator.Calculate(genai_prices.PriceRequest{Model: "m", ProviderID: "testing", PriceContext: map[string]string{"service_tier": "flex"}})
	if err == nil || !strings.Contains(err.Error(), "missing ancestor") {
		t.Fatalf("got %v", err)
	}
}

func TestFallbackProviderDoesNotInheritTierRates(t *testing.T) {
	for _, context := range []map[string]string{nil, {}, {"service_tier": "priority"}} {
		result, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000, genai_prices.UsageOutputTokens: 1_000_000},
			Model: "gpt-5", ProviderID: "azure", Timestamp: time.Date(2026, 10, 12, 0, 0, 0, 0, time.UTC),
			PriceContext: context,
		})
		if err != nil {
			t.Fatal(err)
		}
		if result.ProviderID != "azure" || result.TotalPrice != 11.25 {
			t.Fatalf("got %+v", result)
		}
		if len(result.Warnings) != 0 {
			t.Fatalf("got warnings %v", result.Warnings)
		}
	}
}
