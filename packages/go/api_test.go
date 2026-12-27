package genai_prices_test

import (
	"cmp"
	"errors"
	"maps"
	"math"
	"testing"
	"time"

	"github.com/pydantic/genai-prices/packages/go"
)

// pricesAsOf is the request timestamp at which tests price the bundled data. A rate change dated after it leaves their
// expected prices unchanged, so `Update prices` can add one without breaking the tests (see
// tests/test_pinned_price_tests.py).
var pricesAsOf = time.Date(2026, 12, 9, 0, 0, 0, 0, time.UTC)

func TestCalculate(t *testing.T) {
	calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{
			genai_prices.UsageInputTokens:  1_000,
			genai_prices.UsageOutputTokens: 100,
		},
		Model:      "gpt-5",
		ProviderID: "openai",
		Timestamp:  time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC),
	})
	if err != nil {
		t.Fatal(err)
	}
	if calculation.ProviderID != "openai" || calculation.ModelID != "gpt-5" {
		t.Fatalf("unexpected match: %#v", calculation)
	}
	if calculation.TotalPrice <= 0 {
		t.Fatalf("expected a positive price, got %g", calculation.TotalPrice)
	}
}

func TestQuickSilverLongContextCatalogTiers(t *testing.T) {
	for _, test := range []struct {
		model                                                   string
		input, output, cache, inputMultiplier, outputMultiplier float64
	}{
		{"claude-haiku-5-5", .025, .125, .0025, 5, 5},
		{"gpt-6-astra", 10, 50, 1, 2, 1.5}, {"gpt-6-luna", .1, .5, .01, 2, 1.5},
		{"gpt-6.1-sol", 2, 10, .1, 2, 1.5}, {"gpt-6-sol", 2, 10, .2, 2, 1.5},
		{"grok-4.6", 2, 6, .5, 2, 2}, {"grok-4.7", 2, 6, .5, 2, 2},
	} {
		for _, tokens := range []float64{200_000, 200_001} {
			price, err := genai_prices.Calculate(genai_prices.PriceRequest{Model: test.model, ProviderID: "quicksilverpro",
				Usage: genai_prices.Usage{genai_prices.UsageInputTokens: tokens, genai_prices.UsageCacheReadTokens: 50_000, genai_prices.UsageOutputTokens: 1_000_000}, Timestamp: pricesAsOf})
			if err != nil {
				t.Fatal(err)
			}
			inputWant := ((tokens-50_000)*test.input + 50_000*test.cache) / 1_000_000
			outputWant := test.output
			if tokens > 200_000 {
				inputWant *= test.inputMultiplier
				outputWant *= test.outputMultiplier
			}
			if math.Abs(price.InputPrice-inputWant) > 1e-12 || math.Abs(price.OutputPrice-outputWant) > 1e-12 {
				t.Fatalf("%s at %g: got %#v, want input %g output %g", test.model, tokens, price, inputWant, outputWant)
			}
		}
	}
}

func TestCloudflareClairicNativeDecisionResponse(t *testing.T) {
	extracted, err := genai_prices.ExtractUsage(genai_prices.ExtractRequest{ProviderID: "cloudflare", APIFlavor: "decisions", ResponseJSON: []byte(`{"result":{"model":"clairic","usage":{"state_tokens":61,"image_tokens":0,"schema_tokens":472,"input_tokens":655,"output_tokens":0,"passes":3}},"success":true,"errors":[],"messages":[]}`)})
	if err != nil {
		t.Fatal(err)
	}
	if extracted.Model != "clairic" || !maps.Equal(extracted.Usage, genai_prices.Usage{genai_prices.UsageInputTokens: 655, genai_prices.UsageOutputTokens: 0}) {
		t.Fatalf("unexpected extracted usage: %#v", extracted)
	}
	price, err := genai_prices.Calculate(genai_prices.PriceRequest{ProviderID: extracted.ProviderID, Model: extracted.Model, Usage: extracted.Usage, Timestamp: pricesAsOf})
	if err != nil {
		t.Fatal(err)
	}
	if price.ModelID != "@cf/cloudflare/clairic" || math.Abs(price.TotalPrice-.0001572) > 1e-12 {
		t.Fatalf("unexpected price: %#v", price)
	}
}

func TestCursorGrok47LongContextPrices(t *testing.T) {
	for _, test := range []struct {
		model       string
		inputTokens float64
		want        float64
	}{
		{"grok-4.7", 256_000, 6.362},
		{"grok-4.7", 256_001, 12.724004},
		{"grok-4.7-fast", 256_000, 12.724},
		{"grok-4.7-fast", 256_001, 19.086006},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     test.inputTokens,
				genai_prices.UsageCacheReadTokens: 100_000,
				genai_prices.UsageOutputTokens:    1_000_000,
			},
			Model:      test.model,
			ProviderID: "cursor",
			Timestamp:  pricesAsOf,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.want) > 1e-9 {
			t.Fatalf("%s with %g input tokens got %g, want %g", test.model, test.inputTokens, calculation.TotalPrice, test.want)
		}
	}
}

func TestOpenAIDecisionsPricingAndExtraction(t *testing.T) {
	pinned := time.Date(2026, 10, 18, 0, 0, 0, 0, time.UTC)
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:      1_000,
		genai_prices.UsageCacheReadTokens:  200,
		genai_prices.UsageCacheWriteTokens: 50,
		genai_prices.UsageOutputTokens:     100,
	}
	decisions, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: usage, Model: "gpt-6-luna", ProviderID: " OPENAI-DECISIONS ", Timestamp: pinned,
	})
	if err != nil {
		t.Fatal(err)
	}
	if decisions.ProviderID != "openai-decisions" || math.Abs(decisions.TotalPrice-0.0001) > 1e-12 {
		t.Fatalf("unexpected Decisions price: %#v", decisions)
	}
	ordinary, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{
			genai_prices.UsageInputTokens:     1_000,
			genai_prices.UsageCacheReadTokens: 200,
			genai_prices.UsageOutputTokens:    100,
		},
		Model: "gpt-6-luna", ProviderID: "openai", Timestamp: pinned,
	})
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs(ordinary.TotalPrice-0.000132) > 1e-12 {
		t.Fatalf("ordinary OpenAI total = %g, want 0.000132", ordinary.TotalPrice)
	}

	for _, test := range []struct {
		inputTokens float64
		want        float64
	}{
		{inputTokens: 272_000, want: 0.0272},
		{inputTokens: 272_001, want: 0.0544002},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:      test.inputTokens,
				genai_prices.UsageCacheReadTokens:  100_000,
				genai_prices.UsageCacheWriteTokens: 50_000,
			},
			Model: "gpt-6-luna", ProviderID: "openai-decisions", Timestamp: pinned,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.want) > 1e-12 {
			t.Fatalf("%g input tokens: got %g, want %g", test.inputTokens, calculation.TotalPrice, test.want)
		}
	}

	for _, apiFlavor := range []string{"default", "responses"} {
		extracted, err := genai_prices.ExtractUsage(genai_prices.ExtractRequest{
			ResponseJSON: []byte(`{"model":"gpt-6-luna","usage":{"input_tokens":1000,` +
				`"input_tokens_details":{"cached_tokens":200,"cache_write_tokens":50},"output_tokens":100,` +
				`"output_tokens_details":{"reasoning_tokens":25}}}`),
			ProviderID: "openai-decisions", APIFlavor: apiFlavor,
		})
		if err != nil {
			t.Fatal(err)
		}
		wantUsage := genai_prices.Usage{
			genai_prices.UsageInputTokens:           1_000,
			genai_prices.UsageCacheReadTokens:       200,
			genai_prices.UsageCacheWriteTokens:      50,
			genai_prices.UsageOutputTokens:          100,
			genai_prices.UsageOutputReasoningTokens: 25,
		}
		if extracted.ProviderID != "openai-decisions" || extracted.Model != "gpt-6-luna" || !maps.Equal(extracted.Usage, wantUsage) {
			t.Fatalf("%s extraction = %#v", apiFlavor, extracted)
		}
	}

	sharedURL, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1}, Model: "gpt-6-luna",
		ProviderAPIURL: "https://api.openai.com/v1/decisions",
		Timestamp:      pricesAsOf,
	})
	if err != nil {
		t.Fatal(err)
	}
	if sharedURL.ProviderID != "openai" {
		t.Fatalf("shared OpenAI URL selected %q, want openai", sharedURL.ProviderID)
	}

	_, err = genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1}, Model: "gpt-6-sol", ProviderID: "openai-decisions",
		Timestamp: pricesAsOf,
	})
	if !errors.Is(err, genai_prices.ErrModelNotFound) {
		t.Fatalf("unsupported sibling model error = %v, want ErrModelNotFound", err)
	}
}

func TestOpenAILongContextBoundary(t *testing.T) {
	tests := []struct {
		provider string
		model    string
		baseRate float64
		longRate float64
	}{
		{model: "gpt-5.4", baseRate: 2.5, longRate: 5},
		{model: "gpt-5.4-pro", baseRate: 30, longRate: 60},
		{model: "gpt-5.5", baseRate: 5, longRate: 10},
		{model: "gpt-5.5-pro", baseRate: 30, longRate: 60},
		{model: "gpt-5.6-luna", baseRate: 0.2, longRate: 0.4},
		{model: "gpt-5.6-sol", baseRate: 5, longRate: 10},
		{model: "gpt-5.6-terra", baseRate: 2, longRate: 4},
		{model: "gpt-6.1-sol", baseRate: 2, longRate: 4},
		{model: "gpt-6.1-terra", baseRate: 1, longRate: 2},
		{model: "gpt-6.2-astra", baseRate: 8, longRate: 16},
		{model: "gpt-6.2-sol", baseRate: 2, longRate: 4},
		{provider: "aws", model: "global.openai.gpt-6.3-astra", baseRate: 8, longRate: 16},
		{provider: "aws", model: "us.openai.gpt-6.3-astra", baseRate: 8.8, longRate: 17.6},
		{provider: "aws", model: "openai.gpt-6.3-astra", baseRate: 8.8, longRate: 17.6},
		{provider: "aws", model: "gpt-6.3-astra", baseRate: 8.8, longRate: 17.6},
	}
	for _, test := range tests {
		t.Run(test.model, func(t *testing.T) {
			for _, boundary := range []struct {
				tokens float64
				rate   float64
			}{
				{tokens: 272_000, rate: test.baseRate},
				{tokens: 272_001, rate: test.longRate},
			} {
				calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
					Usage:      genai_prices.Usage{genai_prices.UsageInputTokens: boundary.tokens},
					Model:      test.model,
					ProviderID: cmp.Or(test.provider, "openai"),
					Timestamp:  pricesAsOf,
				})
				if err != nil {
					t.Fatal(err)
				}
				want := boundary.tokens * boundary.rate / 1_000_000
				if math.Abs(calculation.InputPrice-want) > 1e-12 {
					t.Fatalf("%g tokens: got %g, want %g", boundary.tokens, calculation.InputPrice, want)
				}
			}
		})
	}
}

func TestCalculateTreatsWhitespaceProviderIDAsAbsent(t *testing.T) {
	calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage:          genai_prices.Usage{genai_prices.UsageInputTokens: 1_000},
		Model:          "gpt-5",
		ProviderID:     "  ",
		ProviderAPIURL: "https://api.openai.com",
		Timestamp:      pricesAsOf,
	})
	if err != nil {
		t.Fatal(err)
	}
	if calculation.ProviderID != "openai" {
		t.Fatalf("got provider %q", calculation.ProviderID)
	}
}

func TestCalculateReportsUnsupportedUsage(t *testing.T) {
	calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{
			genai_prices.UsageInputTokens: 1,
			"unknown_tokens":              2,
		},
		Model:      "gpt-5",
		ProviderID: "openai",
		Timestamp:  pricesAsOf,
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(calculation.Warnings) != 1 {
		t.Fatalf("unexpected warnings: %v", calculation.Warnings)
	}
}

func TestCalculateErrors(t *testing.T) {
	tests := []struct {
		name    string
		request genai_prices.PriceRequest
		target  error
	}{
		{name: "missing model", request: genai_prices.PriceRequest{}, target: genai_prices.ErrModelNotFound},
		{
			name: "conflicting provider selectors",
			request: genai_prices.PriceRequest{
				Model:          "gpt-5",
				ProviderID:     "openai",
				ProviderAPIURL: "https://api.openai.com",
			},
			target: genai_prices.ErrInvalidUsage,
		},
		{
			name:    "unknown provider",
			request: genai_prices.PriceRequest{Model: "gpt-5", ProviderID: "missing"},
			target:  genai_prices.ErrProviderNotFound,
		},
		{
			name:    "unknown model",
			request: genai_prices.PriceRequest{Model: "missing", ProviderID: "openai"},
			target:  genai_prices.ErrModelNotFound,
		},
		{
			name: "negative usage",
			request: genai_prices.PriceRequest{
				Usage:      genai_prices.Usage{genai_prices.UsageInputTokens: -1},
				Model:      "gpt-5",
				ProviderID: "openai",
			},
			target: genai_prices.ErrInvalidUsage,
		},
		{
			name: "non-finite usage",
			request: genai_prices.PriceRequest{
				Usage:      genai_prices.Usage{genai_prices.UsageInputTokens: math.Inf(1)},
				Model:      "gpt-5",
				ProviderID: "openai",
			},
			target: genai_prices.ErrInvalidUsage,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			request := test.request
			request.Timestamp = pricesAsOf
			_, err := genai_prices.Calculate(request)
			if !errors.Is(err, test.target) {
				t.Fatalf("got %v, want %v", err, test.target)
			}
		})
	}
}

func TestCalculateRejectsPriceOverflow(t *testing.T) {
	calculator, err := genai_prices.NewCalculatorFromJSON([]byte(`[
		{
			"id":"testing","name":"Testing","api_pattern":"testing",
			"models":[{"id":"model","match":{"equals":"model"},"prices":{"output_mtok":2}}]
		}
	]`))
	if err != nil {
		t.Fatal(err)
	}
	_, err = calculator.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{genai_prices.UsageOutputTokens: math.MaxFloat64}, Model: "model", ProviderID: "testing",
	})
	if !errors.Is(err, genai_prices.ErrInvalidUsage) {
		t.Fatalf("got %v", err)
	}
}

func TestDuplicatePricesUsesLastValue(t *testing.T) {
	calculator, err := genai_prices.NewCalculatorFromJSON([]byte(`[
		{
			"id":"testing","name":"Testing","api_pattern":"testing",
			"models":[{
				"id":"model","match":{"equals":"model"},
				"prices":[{"prices":{"input_mtok":2}}],
				"prices":{"input_mtok":1}
			}]
		}
	]`))
	if err != nil {
		t.Fatal(err)
	}
	calculation, err := calculator.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000}, Model: "model", ProviderID: "testing",
	})
	if err != nil {
		t.Fatal(err)
	}
	if calculation.TotalPrice != 1 {
		t.Fatalf("got %g", calculation.TotalPrice)
	}
}

func TestNewCalculatorFromJSON(t *testing.T) {
	calculator, err := genai_prices.NewCalculatorFromJSON([]byte(`[
		{
			"id": "testing",
			"name": "Testing",
			"api_pattern": "https://testing\\.example",
			"model_match": {"starts_with": "test-"},
			"models": [{
				"id": "test-model",
				"match": {"equals": "test-model"},
				"prices": {"input_mtok": 2, "output_mtok": 4}
			}]
		}
	]`))
	if err != nil {
		t.Fatal(err)
	}
	calculation, err := calculator.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{
			genai_prices.UsageInputTokens:  1_000_000,
			genai_prices.UsageOutputTokens: 500_000,
		},
		Model: "test-model",
	})
	if err != nil {
		t.Fatal(err)
	}
	if calculation.InputPrice != 2 || calculation.OutputPrice != 2 || calculation.TotalPrice != 4 {
		t.Fatalf("unexpected calculation: %#v", calculation)
	}
}

func TestNewCalculatorFromJSONRejectsInvalidData(t *testing.T) {
	for _, data := range [][]byte{[]byte(`{}`), []byte(`null`), []byte(`not JSON`)} {
		_, err := genai_prices.NewCalculatorFromJSON(data)
		if !errors.Is(err, genai_prices.ErrInvalidData) {
			t.Fatalf("got %v", err)
		}
	}
}

// Fable 5.1 caches reads at 0.025x base input; Fable 5 at the usual 0.1x. The Fable 5
// records match by prefix, so a loose clause silently prices Fable 5.1 cache reads 4x
// too high instead of failing.
func TestClaudeFable51DoesNotUseFable5Prices(t *testing.T) {
	tests := []struct {
		providerID    string
		fable5        string
		fable51       string
		wantCacheRead float64
	}{
		{"anthropic", "claude-fable-5", "claude-fable-5-1", 0.25},
		{"anthropic", "claude-fable-5-20260901", "claude-fable-5-1-20260901", 0.25},
		{"google", "claude-fable-5", "claude-fable-5-1", 0.25},
		{"google", "claude-fable-5@20260901", "claude-fable-5-1@20260901", 0.25},
		{"aws", "global.anthropic.claude-fable-5-v1:0", "global.anthropic.claude-fable-5-1-v1:0", 0.25},
		{"aws", "us.anthropic.claude-fable-5-v1:0", "us.anthropic.claude-fable-5-1-v1:0", 0.275},
		{"openrouter", "anthropic/claude-fable-5", "anthropic/claude-fable-5.1", 0.25},
	}
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:     1_000_000,
		genai_prices.UsageCacheReadTokens: 1_000_000,
	}
	for _, test := range tests {
		t.Run(test.providerID+"/"+test.fable51, func(t *testing.T) {
			fable5, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
				Usage:     usage, Model: test.fable5, ProviderID: test.providerID,
			})
			if err != nil {
				t.Fatal(err)
			}
			fable51, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
				Usage:     usage, Model: test.fable51, ProviderID: test.providerID,
			})
			if err != nil {
				t.Fatal(err)
			}
			if fable5.ModelID == fable51.ModelID {
				t.Fatalf("Fable 5.1 resolved to the Fable 5 record %q", fable51.ModelID)
			}
			if math.Abs(fable51.TotalPrice-test.wantCacheRead) > 1e-9 {
				t.Fatalf("got cache-read price %g, want %g", fable51.TotalPrice, test.wantCacheRead)
			}
			if math.Abs(fable51.TotalPrice*4-fable5.TotalPrice) > 1e-9 {
				t.Fatalf("got %g for Fable 5.1 and %g for Fable 5, want a 4x split", fable51.TotalPrice, fable5.TotalPrice)
			}
		})
	}
}

// 5.2: $8 input, $0.20 cache read (0.025x) and $40 output per MTok; Bedrock regional endpoints add 10%.
func TestClaude52Prices(t *testing.T) {
	tests := []struct {
		providerID string
		model      string
		wantModel  string
		want       float64
	}{
		{"anthropic", "claude-fable-5-2", "claude-fable-5-2", 48.2},
		{"anthropic", "claude-fable-5-2-20261109", "claude-fable-5-2", 48.2},
		{"anthropic", "claude-mythos-5-2", "claude-mythos-5-2", 48.2},
		{"anthropic", "claude-mythos-5-2-20261109", "claude-mythos-5-2", 48.2},
		{"google", "claude-fable-5-2", "claude-fable-5-2", 48.2},
		{"google", "claude-fable-5-2@20261109", "claude-fable-5-2", 48.2},
		// No Vertex AI entry: google falls back to the anthropic record.
		{"google", "claude-mythos-5-2", "claude-mythos-5-2", 48.2},
		{"aws", "global.anthropic.claude-fable-5-2", "global.anthropic.claude-fable-5-2", 48.2},
		{"aws", "global.anthropic.claude-mythos-5-2", "global.anthropic.claude-mythos-5-2", 48.2},
		{"aws", "us.anthropic.claude-fable-5-2", "regional.anthropic.claude-fable-5-2", 53.02},
		{"aws", "eu.anthropic.claude-mythos-5-2", "regional.anthropic.claude-mythos-5-2", 53.02},
	}
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:     2_000_000,
		genai_prices.UsageCacheReadTokens: 1_000_000,
		genai_prices.UsageOutputTokens:    1_000_000,
	}
	for _, test := range tests {
		t.Run(test.providerID+"/"+test.model, func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: time.Date(2026, 11, 9, 0, 0, 0, 0, time.UTC),
				Usage:     usage, Model: test.model, ProviderID: test.providerID,
			})
			if err != nil {
				t.Fatal(err)
			}
			if result.ModelID != test.wantModel {
				t.Fatalf("got model %q, want %q", result.ModelID, test.wantModel)
			}
			if math.Abs(result.TotalPrice-test.want) > 1e-9 {
				t.Fatalf("got %g, want %g", result.TotalPrice, test.want)
			}
		})
	}
}

// From 2026-12-01 the Gemini API bills gemini-2.5-pro and gemini-2.5-flash batch at Gemini 3.8 Flash and
// Gemini 3.5 Flash-Lite batch rates.
func TestGemini25ReroutedBatch(t *testing.T) {
	pro := genai_prices.Usage{
		genai_prices.UsageInputTokens:     2_000_000,
		genai_prices.UsageCacheReadTokens: 1_000_000,
		genai_prices.UsageOutputTokens:    1_000_000,
	}
	flash := genai_prices.Usage{
		genai_prices.UsageInputTokens:          3_000_000,
		genai_prices.UsageInputAudioTokens:     1_000_000,
		genai_prices.UsageCacheReadTokens:      1_000_000,
		genai_prices.UsageCacheAudioReadTokens: 0,
		genai_prices.UsageOutputTokens:         1_000_000,
	}
	tests := []struct {
		model string
		usage genai_prices.Usage
		day   time.Time
		want  float64
	}{
		{"gemini-2.5-pro", pro, time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC), 9},
		{"gemini-2.5-pro", pro, time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 2.2875},
		{"gemini-2.5-pro", pro, time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC), 4.575},
		{"gemini-2.5-flash", flash, time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC), 1.93},
		{"gemini-2.5-flash", flash, time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), 1.57},
	}
	for _, test := range tests {
		t.Run(test.model+"/"+test.day.Format(time.DateOnly), func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: test.day, Usage: test.usage, Model: test.model, ProviderID: "google",
				PriceContext: map[string]string{"processing": "batch"},
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.want) > 1e-9 {
				t.Fatalf("got %g, want %g", result.TotalPrice, test.want)
			}
		})
	}
}

// 5.2 batch is 50% of standard, cache rates included; web search stays at $10 per 1,000 searches.
func TestClaude52BatchAndWebSearch(t *testing.T) {
	tests := []struct {
		providerID   string
		model        string
		priceContext map[string]string
		want         float64
	}{
		{"anthropic", "claude-fable-5-2", nil, 48.22},
		{"anthropic", "claude-fable-5-2", map[string]string{"processing": "batch"}, 24.12},
		{"anthropic", "claude-mythos-5-2", nil, 48.22},
		{"anthropic", "claude-mythos-5-2", map[string]string{"processing": "batch"}, 24.12},
		{"google", "claude-fable-5-2", nil, 48.22},
		{"google", "claude-fable-5-2", map[string]string{"processing": "batch"}, 24.12},
	}
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:     2_000_000,
		genai_prices.UsageCacheReadTokens: 1_000_000,
		genai_prices.UsageOutputTokens:    1_000_000,
		genai_prices.UsageWebSearches:     2,
	}
	for _, test := range tests {
		t.Run(test.providerID+"/"+test.model+"/"+test.priceContext["processing"], func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: time.Date(2026, 11, 9, 0, 0, 0, 0, time.UTC),
				Usage:     usage, Model: test.model, ProviderID: test.providerID, PriceContext: test.priceContext,
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(result.TotalPrice-test.want) > 1e-9 {
				t.Fatalf("got %g, want %g", result.TotalPrice, test.want)
			}
		})
	}
}

// Fast mode doubles input and output, and the cache multipliers apply to the fast rates. Web search stays at
// $10 per 1,000 searches, and `speed: standard` selects the standard rates.
func TestClaudeFastMode(t *testing.T) {
	tests := []struct {
		providerID   string
		model        string
		day          time.Time
		wantStandard float64
		wantFast     float64
	}{
		// Each fast rate applies from the model's launch day.
		{"anthropic", "claude-fable-5-2", time.Date(2026, 11, 9, 0, 0, 0, 0, time.UTC), 114.22, 228.42},
		{"anthropic", "claude-mythos-5-2", time.Date(2026, 11, 9, 0, 0, 0, 0, time.UTC), 114.22, 228.42},
		{"anthropic", "claude-opus-5-6", time.Date(2026, 12, 21, 0, 0, 0, 0, time.UTC), 57.22, 114.42},
		{"google", "claude-opus-5-6", time.Date(2026, 12, 21, 0, 0, 0, 0, time.UTC), 57.22, 114.42},
		{"anthropic", "claude-opus-5-5", time.Date(2026, 9, 22, 0, 0, 0, 0, time.UTC), 57.22, 114.42},
		{"anthropic", "claude-opus-5", time.Date(2026, 7, 24, 0, 0, 0, 0, time.UTC), 71.77, 143.52},
		{"anthropic", "claude-opus-4-8", time.Date(2026, 5, 28, 0, 0, 0, 0, time.UTC), 71.77, 143.52},
		// The Vertex AI Fable 5.2 entry has no fast mode rate.
		{"google", "claude-fable-5-2", time.Date(2026, 11, 9, 0, 0, 0, 0, time.UTC), 114.22, 114.22},
	}
	// 4M uncached input, 3M 5m writes, 2M 1h writes, 1M reads: a distinct count per rate, so swapped rates fail.
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:        10_000_000,
		genai_prices.UsageCacheReadTokens:    1_000_000,
		genai_prices.UsageCacheWriteTokens:   5_000_000,
		genai_prices.UsageCacheWrite1HTokens: 2_000_000,
		genai_prices.UsageOutputTokens:       500_000,
		genai_prices.UsageWebSearches:        2,
	}
	for _, test := range tests {
		t.Run(test.providerID+"/"+test.model+"/"+test.day.Format(time.DateOnly), func(t *testing.T) {
			for _, check := range []struct {
				priceContext map[string]string
				want         float64
			}{
				{nil, test.wantStandard},
				{map[string]string{"speed": "standard"}, test.wantStandard},
				{map[string]string{"speed": "fast"}, test.wantFast},
			} {
				result, err := genai_prices.Calculate(genai_prices.PriceRequest{
					Timestamp: test.day, Usage: usage, Model: test.model, ProviderID: test.providerID,
					PriceContext: check.priceContext,
				})
				if err != nil {
					t.Fatal(err)
				}
				if math.Abs(result.TotalPrice-check.want) > 1e-9 {
					t.Fatalf("context %v: got %g, want %g", check.priceContext, result.TotalPrice, check.want)
				}
			}
		})
	}
}

// Bedrock's Fable inference profile ids carry no `-v1:0` suffix; geographic ones take the regional rate.
func TestAWSClaudeFableInferenceProfileIDs(t *testing.T) {
	tests := []struct {
		model     string
		modelID   string
		wantTotal float64
	}{
		{"us.anthropic.claude-fable-5", "regional.anthropic.claude-fable-5-v1:0", 80.85},
		{"eu.anthropic.claude-fable-5", "regional.anthropic.claude-fable-5-v1:0", 80.85},
		{"au.anthropic.claude-fable-5", "regional.anthropic.claude-fable-5-v1:0", 80.85},
		{"us.anthropic.claude-fable-5-v1:0", "regional.anthropic.claude-fable-5-v1:0", 80.85},
		{"anthropic.claude-fable-5", "regional.anthropic.claude-fable-5-v1:0", 80.85},
		{"global.anthropic.claude-fable-5", "global.anthropic.claude-fable-5-v1:0", 73.5},
		{"global.anthropic.claude-fable-5-v1:0", "global.anthropic.claude-fable-5-v1:0", 73.5},
		{"us.anthropic.claude-fable-5-1", "regional.anthropic.claude-fable-5-1-v1:0", 80.025},
		{"us.anthropic.claude-fable-5-1-v1:0", "regional.anthropic.claude-fable-5-1-v1:0", 80.025},
		{"anthropic.claude-fable-5-1", "regional.anthropic.claude-fable-5-1-v1:0", 80.025},
		{"global.anthropic.claude-fable-5-1", "global.anthropic.claude-fable-5-1-v1:0", 72.75},
		{"global.anthropic.claude-fable-5-1-v1:0", "global.anthropic.claude-fable-5-1-v1:0", 72.75},
	}
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:      3_000_000,
		genai_prices.UsageCacheReadTokens:  1_000_000,
		genai_prices.UsageCacheWriteTokens: 1_000_000,
		genai_prices.UsageOutputTokens:     1_000_000,
	}
	for _, test := range tests {
		t.Run(test.model, func(t *testing.T) {
			calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: usage, Model: test.model, ProviderID: "aws", Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
			})
			if err != nil {
				t.Fatal(err)
			}
			if calculation.ModelID != test.modelID {
				t.Fatalf("got model %q, want %q", calculation.ModelID, test.modelID)
			}
			if math.Abs(calculation.TotalPrice-test.wantTotal) > 1e-9 {
				t.Fatalf("got total %g, want %g", calculation.TotalPrice, test.wantTotal)
			}
		})
	}
}

// OpenRouter's family-level alias had not moved to 5.1 when 5.1 was added.
func TestOpenRouterClaudeFableLatestStillPointsAtFable5(t *testing.T) {
	calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
		Usage: genai_prices.Usage{
			genai_prices.UsageInputTokens:     1_000_000,
			genai_prices.UsageCacheReadTokens: 1_000_000,
		},
		Model:      "~anthropic/claude-fable-latest",
		ProviderID: "openrouter",
	})
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs(calculation.TotalPrice-1) > 1e-9 {
		t.Fatalf("got %g, want 1", calculation.TotalPrice)
	}
}

// Opus 5.5 caches reads at 0.05x of a $4 base input; Opus 5 at 0.1x of $5. The Opus 5 records
// matched by prefix, so `claude-opus-5-5` silently resolved to Opus 5 and was priced 2.5x too
// high on cache reads instead of failing.
func TestClaudeOpus55DoesNotUseOpus5Prices(t *testing.T) {
	tests := []struct {
		providerID string
		opus5      string
		opus55     string
		wantPrice  float64
	}{
		{"anthropic", "claude-opus-5", "claude-opus-5-5", 0.2},
		{"anthropic", "claude-opus-5-20260901", "claude-opus-5-5-20260922", 0.2},
		{"google", "claude-opus-5", "claude-opus-5-5", 0.2},
		{"google", "claude-opus-5@20260901", "claude-opus-5-5@20260922", 0.2},
		{"google", "publishers/anthropic/models/claude-opus-5", "publishers/anthropic/models/claude-opus-5-5", 0.2},
		{"aws", "global.anthropic.claude-opus-5", "global.anthropic.claude-opus-5-5", 0.2},
		{"aws", "global.anthropic.claude-opus-5-v1:0", "global.anthropic.claude-opus-5-5-v1:0", 0.2},
		{"aws", "us.anthropic.claude-opus-5", "us.anthropic.claude-opus-5-5", 0.22},
		{"aws", "us.anthropic.claude-opus-5-v1:0", "us.anthropic.claude-opus-5-5-v1:0", 0.22},
		{"aws", "eu.anthropic.claude-opus-5", "eu.anthropic.claude-opus-5-5", 0.22},
		{"aws", "au.anthropic.claude-opus-5", "au.anthropic.claude-opus-5-5", 0.22},
		{"aws", "jp.anthropic.claude-opus-5", "jp.anthropic.claude-opus-5-5", 0.22},
		{"aws", "anthropic.claude-opus-5", "anthropic.claude-opus-5-5", 0.22},
		{"openrouter", "anthropic/claude-opus-5", "anthropic/claude-opus-5.5", 0.2},
	}
	usage := genai_prices.Usage{
		genai_prices.UsageInputTokens:     1_000_000,
		genai_prices.UsageCacheReadTokens: 1_000_000,
	}
	for _, test := range tests {
		t.Run(test.providerID+"/"+test.opus55, func(t *testing.T) {
			opus5, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
				Usage:     usage, Model: test.opus5, ProviderID: test.providerID,
			})
			if err != nil {
				t.Fatal(err)
			}
			opus55, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
				Usage:     usage, Model: test.opus55, ProviderID: test.providerID,
			})
			if err != nil {
				t.Fatal(err)
			}
			if opus5.ModelID == opus55.ModelID {
				t.Fatalf("Opus 5.5 resolved to the Opus 5 record %q", opus55.ModelID)
			}
			if math.Abs(opus55.TotalPrice-test.wantPrice) > 1e-9 {
				t.Fatalf("got cache-read price %g, want %g", opus55.TotalPrice, test.wantPrice)
			}
			if math.Abs(opus55.TotalPrice*2.5-opus5.TotalPrice) > 1e-9 {
				t.Fatalf("got %g for Opus 5.5 and %g for Opus 5, want a 2.5x split", opus55.TotalPrice, opus5.TotalPrice)
			}
		})
	}
}

// The Opus 5 clauses were tightened to stop at Opus 5; its dated and `-v1:0` forms must still resolve.
func TestTightenedClaudeOpus5MatchersKeepExistingForms(t *testing.T) {
	for _, test := range []struct{ providerID, model, wantModelID string }{
		{"anthropic", "claude-opus-5-20260901", "claude-opus-5"},
		{"google", "claude-opus-5@20260901", "claude-opus-5"},
		{"aws", "global.anthropic.claude-opus-5-v1:0", "global.anthropic.claude-opus-5"},
		{"aws", "us.anthropic.claude-opus-5-v1:0", "regional.anthropic.claude-opus-5"},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000}, Model: test.model, ProviderID: test.providerID,
			Timestamp: pricesAsOf,
		})
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ModelID != test.wantModelID {
			t.Fatalf("%s/%s resolved to %q, want %q", test.providerID, test.model, calculation.ModelID, test.wantModelID)
		}
	}
}

// OpenRouter's family-level alias moved to Opus 5.5 on release; earlier requests keep the Opus 5 rate.
func TestOpenRouterClaudeOpusLatestMovesToOpus55(t *testing.T) {
	tests := []struct {
		timestamp time.Time
		want      float64
	}{
		{time.Date(2026, 9, 21, 23, 59, 0, 0, time.UTC), 25.5},
		{time.Date(2026, 9, 22, 0, 0, 0, 0, time.UTC), 20.2},
	}
	for _, test := range tests {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     1_000_000,
				genai_prices.UsageCacheReadTokens: 1_000_000,
				genai_prices.UsageOutputTokens:    1_000_000,
			},
			Model:      "~anthropic/claude-opus-latest",
			ProviderID: "openrouter",
			Timestamp:  test.timestamp,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.want) > 1e-9 {
			t.Fatalf("at %s got %g, want %g", test.timestamp, calculation.TotalPrice, test.want)
		}
	}
}

// Sonnet 5.5 resolves to its own model, and bills cache reads at half Sonnet 5's rate (0.05x input).
func TestClaudeSonnet55ResolvesToItsOwnModel(t *testing.T) {
	for _, test := range []struct {
		providerID, model, wantModelID string
		wantPrice                      float64
	}{
		{"anthropic", "claude-sonnet-5-5", "claude-sonnet-5-5", 12.1},
		{"anthropic", "claude-sonnet-5-5-20260928", "claude-sonnet-5-5", 12.1},
		{"google", "claude-sonnet-5-5", "claude-sonnet-5-5", 12.1},
		{"google", "claude-sonnet-5-5@20260928", "claude-sonnet-5-5", 12.1},
		{"google", "publishers/anthropic/models/claude-sonnet-5-5", "claude-sonnet-5-5", 12.1},
		{"aws", "global.anthropic.claude-sonnet-5-5", "global.anthropic.claude-sonnet-5-5", 12.1},
		{"aws", "global.anthropic.claude-sonnet-5-5-v1:0", "global.anthropic.claude-sonnet-5-5", 12.1},
		{"aws", "us.anthropic.claude-sonnet-5-5", "regional.anthropic.claude-sonnet-5-5", 13.31},
		{"aws", "us.anthropic.claude-sonnet-5-5-v1:0", "regional.anthropic.claude-sonnet-5-5", 13.31},
		{"aws", "ca.anthropic.claude-sonnet-5-5", "regional.anthropic.claude-sonnet-5-5", 13.31},
		{"aws", "ca.anthropic.claude-sonnet-5-5-v1:0", "regional.anthropic.claude-sonnet-5-5", 13.31},
		{"aws", "anthropic.claude-sonnet-5-5", "regional.anthropic.claude-sonnet-5-5", 13.31},
		{"openrouter", "anthropic/claude-sonnet-5.5", "anthropic/claude-sonnet-5.5", 12.1},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     2_000_000,
				genai_prices.UsageCacheReadTokens: 1_000_000,
				genai_prices.UsageOutputTokens:    1_000_000,
			},
			Model:      test.model,
			ProviderID: test.providerID,
		})
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ModelID != test.wantModelID {
			t.Fatalf("%s/%s resolved to %q, want %q", test.providerID, test.model, calculation.ModelID, test.wantModelID)
		}
		if math.Abs(calculation.TotalPrice-test.wantPrice) > 1e-9 {
			t.Fatalf("%s/%s got %g, want %g", test.providerID, test.model, calculation.TotalPrice, test.wantPrice)
		}
	}
}

// The Sonnet 5 clauses were tightened to stop at Sonnet 5; its dated and `-v1:0` forms must still resolve.
func TestTightenedClaudeSonnet5MatchersKeepExistingForms(t *testing.T) {
	for _, test := range []struct{ providerID, model, wantModelID string }{
		{"anthropic", "claude-sonnet-5", "claude-sonnet-5"},
		{"anthropic", "claude-sonnet-5-20260630", "claude-sonnet-5"},
		{"google", "claude-sonnet-5@20260630", "claude-sonnet-5"},
		{"aws", "global.anthropic.claude-sonnet-5", "global.anthropic.claude-sonnet-5-v1:0"},
		{"aws", "global.anthropic.claude-sonnet-5-v1:0", "global.anthropic.claude-sonnet-5-v1:0"},
		{"aws", "us.anthropic.claude-sonnet-5-v1:0", "regional.anthropic.claude-sonnet-5-v1:0"},
		{"aws", "anthropic.claude-sonnet-5", "regional.anthropic.claude-sonnet-5-v1:0"},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000}, Model: test.model, ProviderID: test.providerID,
			Timestamp: pricesAsOf,
		})
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ModelID != test.wantModelID {
			t.Fatalf("%s/%s resolved to %q, want %q", test.providerID, test.model, calculation.ModelID, test.wantModelID)
		}
	}
}

// OpenRouter's family-level Sonnet alias resolves to $2/$10 Sonnet 5.5 from the date that was verified.
func TestOpenRouterClaudeSonnetLatestMovesToSonnet55(t *testing.T) {
	tests := []struct {
		timestamp time.Time
		want      float64
	}{
		{time.Date(2026, 9, 27, 23, 59, 0, 0, time.UTC), 18},
		{time.Date(2026, 9, 28, 0, 0, 0, 0, time.UTC), 12},
	}
	for _, test := range tests {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:  1_000_000,
				genai_prices.UsageOutputTokens: 1_000_000,
			},
			Model:      "~anthropic/claude-sonnet-latest",
			ProviderID: "openrouter",
			Timestamp:  test.timestamp,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.want) > 1e-9 {
			t.Fatalf("at %s got %g, want %g", test.timestamp, calculation.TotalPrice, test.want)
		}
	}
}

// Opus 5.6 is $4 / $20 and Sonnet 5.6 $2 / $10 per MTok. Bedrock regional endpoints add 10%, batch is 50% of
// standard, cache rates included, and web search stays at $10 per 1,000 searches.
func TestClaude56Prices(t *testing.T) {
	batch := map[string]string{"processing": "batch"}
	tests := []struct {
		providerID   string
		model        string
		wantModel    string
		webSearches  float64
		priceContext map[string]string
		want         float64
	}{
		{"anthropic", "claude-opus-5-6-20261221", "claude-opus-5-6", 2, nil, 57.22},
		{"anthropic", "claude-opus-5-6", "claude-opus-5-6", 2, batch, 28.62},
		{"anthropic", "claude-sonnet-5-6-20261221", "claude-sonnet-5-6", 2, nil, 28.62},
		{"anthropic", "claude-sonnet-5-6", "claude-sonnet-5-6", 2, batch, 14.32},
		{"google", "publishers/anthropic/models/claude-opus-5-6", "claude-opus-5-6", 2, nil, 57.22},
		{"google", "claude-opus-5-6", "claude-opus-5-6", 2, batch, 28.62},
		{"google", "publishers/anthropic/models/claude-sonnet-5-6", "claude-sonnet-5-6", 2, nil, 28.62},
		{"google", "claude-sonnet-5-6", "claude-sonnet-5-6", 2, batch, 14.32},
		{"openrouter", "anthropic/claude-opus-5.6", "anthropic/claude-opus-5.6", 2, nil, 57.22},
		{"openrouter", "anthropic/claude-sonnet-5.6", "anthropic/claude-sonnet-5.6", 2, nil, 28.62},
		{"aws", "global.anthropic.claude-opus-5-6", "global.anthropic.claude-opus-5-6", 0, nil, 57.2},
		{"aws", "us.anthropic.claude-opus-5-6", "regional.anthropic.claude-opus-5-6", 0, nil, 62.92},
		{"aws", "global.anthropic.claude-sonnet-5-6", "global.anthropic.claude-sonnet-5-6", 0, nil, 28.6},
		{"aws", "in.anthropic.claude-sonnet-5-6", "regional.anthropic.claude-sonnet-5-6", 0, nil, 31.46},
	}
	for _, test := range tests {
		t.Run(test.providerID+"/"+test.model+"/"+test.priceContext["processing"], func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp: pricesAsOf,
				// 4M uncached input, 3M 5m writes, 2M 1h writes, 1M reads: a distinct count per rate, so swapped rates fail.
				Usage: genai_prices.Usage{
					genai_prices.UsageInputTokens:        10_000_000,
					genai_prices.UsageCacheReadTokens:    1_000_000,
					genai_prices.UsageCacheWriteTokens:   5_000_000,
					genai_prices.UsageCacheWrite1HTokens: 2_000_000,
					genai_prices.UsageOutputTokens:       500_000,
					genai_prices.UsageWebSearches:        test.webSearches,
				},
				Model: test.model, ProviderID: test.providerID, PriceContext: test.priceContext,
			})
			if err != nil {
				t.Fatal(err)
			}
			if result.ModelID != test.wantModel {
				t.Fatalf("got model %q, want %q", result.ModelID, test.wantModel)
			}
			if math.Abs(result.TotalPrice-test.want) > 1e-9 {
				t.Fatalf("got %g, want %g", result.TotalPrice, test.want)
			}
		})
	}
}

func TestAWSTitanEmbedTextV2DoesNotUseV1Prices(t *testing.T) {
	tests := []struct {
		model     string
		wantModel string
		wantPrice float64
	}{
		{"amazon.titan-embed-text-v1", "amazon.titan-embed-text-v1", 0.1},
		{"us.amazon.titan-embed-text-v1", "amazon.titan-embed-text-v1", 0.1},
		{"amazon.titan-embed-text", "amazon.titan-embed-text-v1", 0.1},
		{"us.amazon.titan-embed-text", "amazon.titan-embed-text-v1", 0.1},
		{"amazon.titan-embed-text-v2:0", "amazon.titan-embed-text-v2:0", 0.02},
		{"us.amazon.titan-embed-text-v2:0", "amazon.titan-embed-text-v2:0", 0.02},
	}
	for _, test := range tests {
		t.Run(test.model, func(t *testing.T) {
			result, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage:      genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000},
				Model:      test.model,
				ProviderID: "aws",
				Timestamp:  time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
			})
			if err != nil {
				t.Fatal(err)
			}
			if result.ModelID != test.wantModel {
				t.Fatalf("got model %q, want %q", result.ModelID, test.wantModel)
			}
			if math.Abs(result.TotalPrice-test.wantPrice) > 1e-9 {
				t.Fatalf("got price %g, want %g", result.TotalPrice, test.wantPrice)
			}
		})
	}
}

func TestDatabricksPrices(t *testing.T) {
	for _, test := range []struct {
		model, wantModelID string
		wantPrice          float64
	}{
		{"databricks-kimi-k3", "databricks-kimi-k3", 18.3},
		{"databricks-deepseek-v4-flash-0731", "databricks-deepseek-v4-flash-0731", 0.448},
		{"databricks-deepseek-v4-pro-0813", "databricks-deepseek-v4-pro-0813", 5.412},
		{"system.ai.glm-5-3", "databricks-glm-5-3", 6.06},
		{"databricks-qwen35-122b-a10b", "databricks-qwen35-122b-a10b", 2.64},
		{"databricks-gpt-oss-120b", "databricks-gpt-oss-120b", 0.9},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     2_000_000,
				genai_prices.UsageCacheReadTokens: 1_000_000,
				genai_prices.UsageOutputTokens:    1_000_000,
			},
			Model:      test.model,
			ProviderID: "databricks",
			Timestamp:  time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
		})
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ModelID != test.wantModelID || math.Abs(calculation.TotalPrice-test.wantPrice) > 1e-9 {
			t.Fatalf("%s resolved to %q at %g, want %q at %g", test.model, calculation.ModelID, calculation.TotalPrice, test.wantModelID, test.wantPrice)
		}
	}
}

func TestDatabricksProviderSelection(t *testing.T) {
	for _, request := range []genai_prices.PriceRequest{
		{Model: "databricks-gpt-oss-120b", ProviderAPIURL: "https://my-workspace.cloud.databricks.com/serving-endpoints/chat/completions"},
		{Model: "databricks-gpt-oss-120b", ProviderAPIURL: "https://adb-1234567890123456.7.azuredatabricks.net/serving-endpoints/databricks-gpt-oss-120b/invocations"},
		{Model: "databricks-gpt-oss-120b", ProviderAPIURL: "https://1234567890123456.7.gcp.databricks.com/ai-gateway/mlflow/v1/chat/completions"},
		{Model: "databricks-gpt-oss-120b"},
		{Model: "system.ai.gpt-oss-120b"},
		{Model: "databricks/databricks-gpt-oss-120b", ProviderID: "litellm"},
	} {
		request.Usage = genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000}
		request.Timestamp = time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC)
		calculation, err := genai_prices.Calculate(request)
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ProviderID != "databricks" || calculation.ModelID != "databricks-gpt-oss-120b" || math.Abs(calculation.TotalPrice-0.15) > 1e-9 {
			t.Fatalf("%#v resolved to %#v", request, calculation)
		}
	}

	upstream, err := genai_prices.Calculate(genai_prices.PriceRequest{
		Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1}, Model: "kimi-k3",
		Timestamp: pricesAsOf,
	})
	if err != nil {
		t.Fatal(err)
	}
	if upstream.ProviderID != "moonshotai" {
		t.Fatalf("kimi-k3 resolved to provider %q, want moonshotai", upstream.ProviderID)
	}

	for _, providerAPIURL := range []string{
		"https://my-workspace.cloud.databricks.com.evil.test/serving-endpoints/chat/completions",
		"https://adb-1234567890123456.7.azuredatabricks.net.evil.test/serving-endpoints/databricks-gpt-oss-120b/invocations",
		"https://1234567890123456.7.gcp.databricks.com.evil.test/ai-gateway/mlflow/v1/chat/completions",
		"https://my-workspace.cloud.databricks.com/api/2.0/clusters/list",
	} {
		_, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1}, Model: "databricks-gpt-oss-120b", ProviderAPIURL: providerAPIURL,
			Timestamp: pricesAsOf,
		})
		if !errors.Is(err, genai_prices.ErrProviderNotFound) {
			t.Fatalf("%s: got %v, want ErrProviderNotFound", providerAPIURL, err)
		}
	}
}

// The Databricks bodies follow the documented usage fields; no recorded response is public.
// https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/api-reference#usage
func TestDatabricksExtractUsage(t *testing.T) {
	chatBody := `{"object":"chat.completion","model":"databricks-glm-5-3","usage":{"prompt_tokens":12011,"completion_tokens":80,` +
		`"total_tokens":12091,"reasoning_tokens":30,"cache_read_input_tokens":12002}}`
	chatUsage := genai_prices.Usage{
		genai_prices.UsageInputTokens:           12_011,
		genai_prices.UsageCacheReadTokens:       12_002,
		genai_prices.UsageOutputTokens:          80,
		genai_prices.UsageOutputReasoningTokens: 30,
	}
	for _, test := range []struct {
		request   genai_prices.ExtractRequest
		wantModel string
		wantUsage genai_prices.Usage
		wantPrice float64
	}{
		{
			request:   genai_prices.ExtractRequest{ResponseJSON: []byte(chatBody), ProviderID: "databricks"},
			wantModel: "databricks-glm-5-3", wantUsage: chatUsage, wantPrice: 0.00348512,
		},
		{
			request:   genai_prices.ExtractRequest{ResponseJSON: []byte(chatBody), ProviderID: "databricks", APIFlavor: "chat"},
			wantModel: "databricks-glm-5-3", wantUsage: chatUsage, wantPrice: 0.00348512,
		},
		{
			request: genai_prices.ExtractRequest{
				ResponseJSON: []byte(`{"object":"chat.completion","model":"databricks-gpt-oss-120b",` +
					`"usage":{"prompt_tokens":7,"completion_tokens":74,"total_tokens":81}}`),
				ProviderID: "databricks",
				APIFlavor:  "chat",
			},
			wantModel: "databricks-gpt-oss-120b",
			wantUsage: genai_prices.Usage{genai_prices.UsageInputTokens: 7, genai_prices.UsageOutputTokens: 74},
			wantPrice: 0.00004545,
		},
		{
			request: genai_prices.ExtractRequest{
				ResponseJSON: []byte(`{"object":"response","model":"databricks-kimi-k3","usage":{"input_tokens":100,` +
					`"input_tokens_details":{"cached_tokens":40},"output_tokens":50,"output_tokens_details":{"reasoning_tokens":20},"total_tokens":150}}`),
				ProviderAPIURL: "https://adb-1234567890123456.7.azuredatabricks.net/serving-endpoints/open-responses",
				APIFlavor:      "responses",
			},
			wantModel: "databricks-kimi-k3",
			wantUsage: genai_prices.Usage{
				genai_prices.UsageInputTokens:           100,
				genai_prices.UsageCacheReadTokens:       40,
				genai_prices.UsageOutputTokens:          50,
				genai_prices.UsageOutputReasoningTokens: 20,
			},
			wantPrice: 0.000942,
		},
		{
			request: genai_prices.ExtractRequest{
				ResponseJSON: []byte(`{"object":"list","model":"databricks-gte-large-en","data":[{"object":"embedding","index":0,` +
					`"embedding":[0.1,0.2]}],"usage":{"prompt_tokens":1000000,"total_tokens":1000000}}`),
				ProviderID: "databricks",
				APIFlavor:  "embeddings",
			},
			wantModel: "databricks-gte-large-en",
			wantUsage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000},
			wantPrice: 0.13,
		},
	} {
		extracted, err := genai_prices.ExtractUsage(test.request)
		if err != nil {
			t.Fatal(err)
		}
		if extracted.ProviderID != "databricks" || extracted.Model != test.wantModel || !maps.Equal(extracted.Usage, test.wantUsage) {
			t.Fatalf("%s: got %#v", test.request.APIFlavor, extracted)
		}
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: extracted.Usage, Model: extracted.Model, ProviderID: extracted.ProviderID,
			Timestamp: pricesAsOf,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.wantPrice) > 1e-12 {
			t.Fatalf("%s: got %g, want %g", test.request.APIFlavor, calculation.TotalPrice, test.wantPrice)
		}
	}
}

// 0.75M five-minute and 0.25M one-hour cache writes. The regional endpoint carries a 10% premium.
func TestAWSConverseCacheWriteTTL(t *testing.T) {
	wantUsage := genai_prices.Usage{
		genai_prices.UsageInputTokens:        1_000_000,
		genai_prices.UsageCacheReadTokens:    0,
		genai_prices.UsageCacheWriteTokens:   1_000_000,
		genai_prices.UsageCacheWrite5MTokens: 750_000,
		genai_prices.UsageCacheWrite1HTokens: 250_000,
		genai_prices.UsageOutputTokens:       0,
	}
	for _, test := range []struct {
		model     string
		wantPrice float64
	}{
		{"global.anthropic.claude-sonnet-4-6", 4.3125},
		{"us.anthropic.claude-sonnet-4-6", 4.74375},
	} {
		body := `{"model":"` + test.model + `","usage":{"inputTokens":0,"cacheReadInputTokens":0,"cacheWriteInputTokens":1000000,` +
			`"cacheDetails":[{"ttl":"1h","inputTokens":250000},{"ttl":"5m","inputTokens":750000}],"outputTokens":0,"totalTokens":1000000}}`
		extracted, err := genai_prices.ExtractUsage(genai_prices.ExtractRequest{ResponseJSON: []byte(body), ProviderID: "aws"})
		if err != nil {
			t.Fatal(err)
		}
		if extracted.ProviderID != "aws" || extracted.Model != test.model || !maps.Equal(extracted.Usage, wantUsage) {
			t.Fatalf("%s: got %#v", test.model, extracted)
		}
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: extracted.Usage, Model: extracted.Model, ProviderID: extracted.ProviderID,
			Timestamp: time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.wantPrice) > 1e-12 {
			t.Fatalf("%s: got %g, want %g", test.model, calculation.TotalPrice, test.wantPrice)
		}
	}
}

// Haiku 5.5 bills every token at 5x once the prompt exceeds 100,000 tokens; exactly 100,000 stays on the base rate
// and 100,001 does not.
func TestClaudeHaiku55PricesByPromptLength(t *testing.T) {
	for _, test := range []struct {
		providerID, model, wantModelID string
		wantBase, wantLongContext      float64
	}{
		{"anthropic", "claude-haiku-5-5", "claude-haiku-5-5", 0.06, 0.3000005},
		{"anthropic", "claude-haiku-5-5-20261007", "claude-haiku-5-5", 0.06, 0.3000005},
		{"google", "claude-haiku-5-5", "claude-haiku-5-5", 0.06, 0.3000005},
		{"google", "claude-haiku-5-5@20261007", "claude-haiku-5-5", 0.06, 0.3000005},
		{"google", "publishers/anthropic/models/claude-haiku-5-5", "claude-haiku-5-5", 0.06, 0.3000005},
		{"aws", "global.anthropic.claude-haiku-5-5", "global.anthropic.claude-haiku-5-5", 0.06, 0.3000005},
		{"aws", "global.anthropic.claude-haiku-5-5-v1:0", "global.anthropic.claude-haiku-5-5", 0.06, 0.3000005},
		{"aws", "us.anthropic.claude-haiku-5-5", "regional.anthropic.claude-haiku-5-5", 0.066, 0.33000055},
		{"aws", "eu.anthropic.claude-haiku-5-5-v1:0", "regional.anthropic.claude-haiku-5-5", 0.066, 0.33000055},
		{"aws", "ca.anthropic.claude-haiku-5-5", "regional.anthropic.claude-haiku-5-5", 0.066, 0.33000055},
		{"aws", "ca.anthropic.claude-haiku-5-5-v1:0", "regional.anthropic.claude-haiku-5-5", 0.066, 0.33000055},
		{"aws", "anthropic.claude-haiku-5-5", "regional.anthropic.claude-haiku-5-5", 0.066, 0.33000055},
		{"openrouter", "anthropic/claude-haiku-5.5", "anthropic/claude-haiku-5.5", 0.06, 0.3000005},
		{"openrouter", "anthropic/claude-haiku-5.5-20261007", "anthropic/claude-haiku-5.5", 0.06, 0.3000005},
		{"openrouter", "anthropic/claude-haiku-5.5:batch", "anthropic/claude-haiku-5.5:batch", 0.03, 0.15000025},
	} {
		for _, tokens := range []struct {
			usage genai_prices.Usage
			want  float64
		}{
			{genai_prices.Usage{genai_prices.UsageInputTokens: 100_000, genai_prices.UsageOutputTokens: 100_000}, test.wantBase},
			{genai_prices.Usage{genai_prices.UsageInputTokens: 100_001, genai_prices.UsageOutputTokens: 100_000}, test.wantLongContext},
		} {
			calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Timestamp:  time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
				Usage:      tokens.usage,
				Model:      test.model,
				ProviderID: test.providerID,
			})
			if err != nil {
				t.Fatal(err)
			}
			if calculation.ModelID != test.wantModelID {
				t.Fatalf("%s/%s resolved to %q, want %q", test.providerID, test.model, calculation.ModelID, test.wantModelID)
			}
			if math.Abs(calculation.TotalPrice-tokens.want) > 1e-9 {
				t.Fatalf("%s/%s with %v got %g, want %g", test.providerID, test.model, tokens.usage, calculation.TotalPrice, tokens.want)
			}
		}
	}
}

func TestOpenRouterClaudeHaiku55OneHourCacheWrites(t *testing.T) {
	for _, test := range []struct {
		model                     string
		wantBase, wantLongContext float64
	}{
		{"anthropic/claude-haiku-5.5", 0.02, 0.100001},
		{"anthropic/claude-haiku-5.5-20261007", 0.02, 0.100001},
		{"anthropic/claude-haiku-5.5:batch", 0.01, 0.0500005},
		{"~anthropic/claude-haiku-latest", 0.02, 0.100001},
	} {
		for _, sample := range []struct {
			tokens float64
			want   float64
		}{{100_000, test.wantBase}, {100_001, test.wantLongContext}} {
			calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
				Usage: genai_prices.Usage{
					genai_prices.UsageInputTokens:        sample.tokens,
					genai_prices.UsageCacheWriteTokens:   sample.tokens,
					genai_prices.UsageCacheWrite1HTokens: sample.tokens,
				},
				Model:      test.model,
				ProviderID: "openrouter",
				Timestamp:  time.Date(2026, 10, 7, 0, 0, 0, 0, time.UTC),
			})
			if err != nil {
				t.Fatal(err)
			}
			if math.Abs(calculation.TotalPrice-sample.want) > 1e-12 {
				t.Fatalf("%s with %g tokens got %g, want %g", test.model, sample.tokens, calculation.TotalPrice, sample.want)
			}
		}
	}
}

// OpenRouter's family-level Haiku alias moved from $1/$5 Haiku 4.5 to tiered Haiku 5.5 on its release.
func TestOpenRouterClaudeHaikuLatestMovesToHaiku55(t *testing.T) {
	for _, test := range []struct {
		timestamp time.Time
		want      float64
	}{
		{time.Date(2026, 10, 6, 23, 59, 0, 0, time.UTC), 6},
		{time.Date(2026, 10, 7, 0, 0, 0, 0, time.UTC), 3},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:  1_000_000,
				genai_prices.UsageOutputTokens: 1_000_000,
			},
			Model:      "~anthropic/claude-haiku-latest",
			ProviderID: "openrouter",
			Timestamp:  test.timestamp,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.want) > 1e-9 {
			t.Fatalf("at %s got %g, want %g", test.timestamp, calculation.TotalPrice, test.want)
		}
	}
}

func TestOctoberModelPricingAndMetaExtraction(t *testing.T) {
	for _, test := range []struct {
		providerID, model, wantModelID string
		priceContext                   map[string]string
		wantTotal                      float64
	}{
		{"meta", "muse-wonder-1.0", "muse-wonder-1.0", nil, 23.6225},
		{"openrouter", "meta/muse-wonder", "meta/muse-wonder", nil, 23.6225},
		{"openrouter", "meta/muse-wonder-20261012", "meta/muse-wonder", nil, 23.6225},
		{"meta", "muse-spark-1.1", "muse-spark-1.1", nil, 5.3925},
		{"meta", "muse-spark-1.2", "muse-spark-1.2", nil, 5.3925},
		{"meta", "muse-spark-1.3", "muse-spark-1.3", nil, 5.3925},
		{"meta", "muse-spark-1.2-contributor", "muse-spark-1.2-contributor", nil, 0.2927},
		{"meta", "muse-spark-1.3-contributor", "muse-spark-1.3-contributor", nil, 0.2927},
		{"openrouter", "meta/muse-spark-1.3-20260902", "meta/muse-spark-1.3", nil, 5.3925},
		{"openrouter", "meta/muse-spark-1.3-contributor-20260902", "meta/muse-spark-1.3-contributor", nil, 0.2927},
		{"mistral", "mistral-large-4", "mistral-large-4", nil, 2.709},
		{"mistral", "mistral-large-4-0", "mistral-large-4", nil, 2.709},
		{"openrouter", "mistralai/mistral-large-4-0-20261006", "mistralai/mistral-large-4-0", nil, 2.709},
		{"openrouter", "mistralai/mistral-large-4-0", "mistralai/mistral-large-4-0", map[string]string{"route": "mistral/eu"}, 2.9799},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     1_000_000,
				genai_prices.UsageCacheReadTokens: 100_000,
				genai_prices.UsageOutputTokens:    1_000_000,
				genai_prices.UsageWebSearches:     1,
			},
			Model:        test.model,
			ProviderID:   test.providerID,
			PriceContext: test.priceContext,
			Timestamp:    time.Date(2026, 10, 17, 0, 0, 0, 0, time.UTC),
		})
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ModelID != test.wantModelID {
			t.Errorf("%s/%s resolved to %q, want %q", test.providerID, test.model, calculation.ModelID, test.wantModelID)
		}
		if math.Abs(calculation.TotalPrice-test.wantTotal) > 1e-9 {
			t.Errorf("%s/%s got %g, want %g", test.providerID, test.model, calculation.TotalPrice, test.wantTotal)
		}
	}

	for _, test := range []struct {
		priceContext map[string]string
		wantTotal    float64
	}{{nil, 2.737}, {map[string]string{"route": "mistral/eu"}, 3.0107}} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     1_000_000,
				genai_prices.UsageCacheReadTokens: 100_000,
				genai_prices.UsageOutputTokens:    1_000_000,
			},
			Model:        "mistralai/mistral-large-4-0",
			ProviderID:   "openrouter",
			PriceContext: test.priceContext,
			Timestamp:    time.Date(2026, 11, 3, 0, 0, 0, 0, time.UTC),
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.wantTotal) > 1e-9 {
			t.Errorf("openrouter Mistral Large 4 %v got %g, want %g", test.priceContext, calculation.TotalPrice, test.wantTotal)
		}
	}

	for _, fixture := range []struct {
		apiFlavor string
		body      string
	}{
		{"chat", `{"model":"muse-wonder-1.0","usage":{"prompt_tokens":100,"prompt_tokens_details":{"cached_tokens":20},"completion_tokens":40,"completion_tokens_details":{"reasoning_tokens":10}}}`},
		{"responses", `{"model":"muse-wonder-1.0","usage":{"input_tokens":100,"input_tokens_details":{"cached_tokens":20},"output_tokens":40,"output_tokens_details":{"reasoning_tokens":10}}}`},
	} {
		extracted, err := genai_prices.ExtractUsage(genai_prices.ExtractRequest{
			ResponseJSON: []byte(fixture.body),
			ProviderID:   "meta",
			APIFlavor:    fixture.apiFlavor,
		})
		if err != nil {
			t.Fatal(err)
		}
		if extracted.Model != "muse-wonder-1.0" || extracted.Usage[genai_prices.UsageCacheReadTokens] != 20 ||
			extracted.Usage[genai_prices.UsageInputTokens] != 100 || extracted.Usage[genai_prices.UsageOutputTokens] != 40 ||
			extracted.Usage[genai_prices.UsageOutputReasoningTokens] != 10 {
			t.Errorf("%s extracted %#v", fixture.apiFlavor, extracted)
		}
	}
}

func TestElevenLabsRealtimeProviderSelectionAndPricing(t *testing.T) {
	timestamp := time.Date(2026, 10, 22, 0, 0, 0, 0, time.UTC)
	usage := genai_prices.Usage{
		genai_prices.UsageAudioSeconds:    60,
		genai_prices.UsageInputTokens:     1_000_000,
		genai_prices.UsageCacheReadTokens: 500_000,
		genai_prices.UsageOutputTokens:    1_000_000,
	}
	for _, test := range []struct {
		model string
		want  float64
	}{
		{"eleven_realtime_v1_max", 10.07},
		{"eleven_realtime_v1_mini", 6.28},
		{"ELEVEN_REALTIME_V1_MAX", 10.07},
	} {
		for _, selection := range []genai_prices.PriceRequest{
			{ProviderID: "elevenlabs"},
			{ProviderAPIURL: "https://api.elevenlabs.io"},
			{ProviderAPIURL: "https://api.us.elevenlabs.io/v1/convai"},
			{ProviderAPIURL: "https://api.eu.residency.elevenlabs.io/v1/convai"},
			{ProviderAPIURL: "https://api.in.residency.elevenlabs.io/v1/convai"},
			{ProviderAPIURL: "https://api.sg.residency.elevenlabs.io/v1/convai"},
			{},
		} {
			selection.Model = test.model
			selection.Usage = usage
			selection.Timestamp = timestamp
			calculation, err := genai_prices.Calculate(selection)
			if err != nil {
				t.Fatal(err)
			}
			if calculation.ProviderID != "elevenlabs" || math.Abs(calculation.TotalPrice-test.want) > 1e-9 {
				t.Fatalf("%#v resolved to %q at %g, want elevenlabs at %g", selection, calculation.ProviderID, calculation.TotalPrice, test.want)
			}
		}
	}

	for _, request := range []genai_prices.PriceRequest{
		{Model: "eleven_realtime_v1_max", ProviderAPIURL: "https://api.elevenlabs.io.evil.example/v1"},
		{Model: "eleven_realtime_v1_max", ProviderAPIURL: "https://api.elevenlabs.ioevil.example/v1"},
		{Model: "eleven_multilingual_v2", ProviderID: "elevenlabs"},
	} {
		request.Usage = genai_prices.Usage{genai_prices.UsageInputTokens: 1}
		request.Timestamp = timestamp
		if calculation, err := genai_prices.Calculate(request); err == nil {
			t.Fatalf("%#v unexpectedly priced as %#v", request, calculation)
		}
	}
}

func TestTrustedRouterProviderSelectionPricingAndExtraction(t *testing.T) {
	timestamp := time.Date(2026, 11, 26, 0, 0, 0, 0, time.UTC)
	presetUsage := genai_prices.Usage{
		genai_prices.UsageInputTokens:  1_000_000,
		genai_prices.UsageOutputTokens: 1_000_000,
	}
	for _, selection := range []genai_prices.PriceRequest{
		{ProviderID: "trustedrouter"},
		{ProviderID: "trusted-router"},
		{ProviderAPIURL: "https://api.trustedrouter.com"},
		{ProviderAPIURL: "https://api.trustedrouter.com/v1/chat/completions"},
		{ProviderAPIURL: "https://api-europe-west4.quillrouter.com/v1/chat/completions"},
		{},
	} {
		selection.Model = "trustedrouter/fast"
		selection.Usage = presetUsage
		selection.Timestamp = timestamp
		calculation, err := genai_prices.Calculate(selection)
		if err != nil {
			t.Fatal(err)
		}
		if calculation.ProviderID != "trustedrouter" || math.Abs(calculation.TotalPrice-1.1605) > 1e-9 {
			t.Fatalf("%#v resolved to %q at %g, want trustedrouter at 1.1605", selection, calculation.ProviderID, calculation.TotalPrice)
		}
	}

	for _, test := range []struct {
		inputTokens float64
		want        float64
	}{
		{inputTokens: 100_000, want: 0.013926},
		{inputTokens: 100_001, want: 0.0696305275},
	} {
		calculation, err := genai_prices.Calculate(genai_prices.PriceRequest{
			Usage: genai_prices.Usage{
				genai_prices.UsageInputTokens:     test.inputTokens,
				genai_prices.UsageCacheReadTokens: 20_000,
				genai_prices.UsageOutputTokens:    10_000,
			},
			Model:      "anthropic/claude-haiku-5.5",
			ProviderID: "trustedrouter",
			Timestamp:  timestamp,
		})
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(calculation.TotalPrice-test.want) > 1e-12 {
			t.Fatalf("%g input tokens: got %g, want %g", test.inputTokens, calculation.TotalPrice, test.want)
		}
	}

	for _, request := range []genai_prices.PriceRequest{
		{Model: "trustedrouter/fast", ProviderAPIURL: "https://api.trustedrouter.com.evil.example/v1"},
		{Model: "trustedrouter/fast", ProviderAPIURL: "https://api-europe-west4.quillrouter.com.evil.example/v1"},
		{Model: "trustedrouter/unknown", ProviderID: "trustedrouter"},
	} {
		request.Usage = genai_prices.Usage{genai_prices.UsageInputTokens: 1}
		request.Timestamp = timestamp
		if calculation, err := genai_prices.Calculate(request); err == nil {
			t.Fatalf("%#v unexpectedly priced as %#v", request, calculation)
		}
	}

	for _, fixture := range []struct {
		apiFlavor string
		body      string
		want      genai_prices.Usage
	}{
		{
			"chat",
			`{"model":"anthropic/claude-haiku-5.5","usage":{"prompt_tokens":1000,"prompt_tokens_details":{"cached_tokens":200,"cache_write_tokens":50,"audio_tokens":30},"completion_tokens":100,"completion_tokens_details":{"reasoning_tokens":25,"audio_tokens":15}}}`,
			genai_prices.Usage{
				genai_prices.UsageInputTokens:           1_000,
				genai_prices.UsageCacheReadTokens:       200,
				genai_prices.UsageCacheWriteTokens:      50,
				genai_prices.UsageInputAudioTokens:      30,
				genai_prices.UsageOutputTokens:          100,
				genai_prices.UsageOutputAudioTokens:     15,
				genai_prices.UsageOutputReasoningTokens: 25,
			},
		},
		{
			"responses",
			`{"model":"anthropic/claude-haiku-5.5","usage":{"input_tokens":1000,"input_tokens_details":{"cached_tokens":200,"cache_write_tokens":50},"output_tokens":100,"output_tokens_details":{"reasoning_tokens":25}}}`,
			genai_prices.Usage{
				genai_prices.UsageInputTokens:           1_000,
				genai_prices.UsageCacheReadTokens:       200,
				genai_prices.UsageCacheWriteTokens:      50,
				genai_prices.UsageOutputTokens:          100,
				genai_prices.UsageOutputReasoningTokens: 25,
			},
		},
		{
			"embeddings",
			`{"model":"anthropic/claude-haiku-5.5","usage":{"prompt_tokens":1000,"total_tokens":1000}}`,
			genai_prices.Usage{genai_prices.UsageInputTokens: 1_000},
		},
	} {
		extracted, err := genai_prices.ExtractUsage(genai_prices.ExtractRequest{
			ResponseJSON: []byte(fixture.body),
			ProviderID:   "trustedrouter",
			APIFlavor:    fixture.apiFlavor,
		})
		if err != nil {
			t.Fatal(err)
		}
		if extracted.Model != "anthropic/claude-haiku-5.5" || !maps.Equal(extracted.Usage, fixture.want) {
			t.Errorf("%s extracted %#v, want %#v", fixture.apiFlavor, extracted, fixture.want)
		}
	}
}
