package genai_prices_test

import (
	"encoding/json"
	"errors"
	"maps"
	"os"
	"strings"
	"testing"

	"github.com/pydantic/genai-prices/packages/go"
)

func TestRemoteDataURL(t *testing.T) {
	if genai_prices.RemoteDataURL != "https://genai-prices.pydantic.dev/v2/prices" {
		t.Fatalf("unexpected v3 feed URL: %s", genai_prices.RemoteDataURL)
	}
}

func readFeed(t *testing.T, path string) []byte {
	t.Helper()
	data, err := os.ReadFile("../../prices/new_data/" + path)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func TestDownloadedUnitsAreLocalToCalculator(t *testing.T) {
	var feed struct {
		Units     map[string]json.RawMessage `json:"units"`
		Providers json.RawMessage            `json:"providers"`
	}
	if err := json.Unmarshal(readFeed(t, "v3/data.json"), &feed); err != nil {
		t.Fatal(err)
	}
	feed.Units["remote_events"] = json.RawMessage(`{"per":1000,"dimensions":{"family":"remote_events"},"price_key":"remote_events_kcount"}`)
	feed.Providers = json.RawMessage(`[{
  "id":"test","name":"Test","api_pattern":"test",
  "extractors":[{"root":"usage","mappings":[{"path":"count","dest":"remote_events","required":true}]}],
  "models":[{
   "id":"m","match":{"equals":"m"},"prices":{"remote_events_kcount":2},
   "price_variants":[{"when":{"tier":"fast"},"prices":{"remote_events_kcount":3}}]
  }]
 }]`)
	data, err := json.Marshal(feed)
	if err != nil {
		t.Fatal(err)
	}
	calculator, err := genai_prices.NewCalculatorFromJSON(data)
	if err != nil {
		t.Fatal(err)
	}
	request := genai_prices.ExtractRequest{ProviderID: "test", ResponseJSON: []byte(`{"model":"m","usage":{"count":500}}`)}
	usage := genai_prices.Usage{"remote_events": 500}
	extracted, err := calculator.ExtractUsage(request)
	if err != nil || !maps.Equal(extracted.Usage, usage) || len(extracted.Warnings) != 0 {
		t.Fatalf("extraction = %+v, err = %v", extracted, err)
	}
	checkPrice := func() {
		t.Helper()
		price, err := calculator.Calculate(genai_prices.PriceRequest{
			Model: extracted.Model, ProviderID: extracted.ProviderID, Usage: extracted.Usage, Timestamp: pricesAsOf,
		})
		if err != nil || price.TotalPrice != 1 || len(price.Warnings) != 0 {
			t.Fatalf("price = %+v, err = %v", price, err)
		}
	}
	checkPrice()
	fast := genai_prices.PriceRequest{ProviderID: "test", Model: "m", Usage: usage, Timestamp: pricesAsOf, PriceContext: map[string]string{"tier": "fast"}}
	variant, err := calculator.Calculate(fast)
	if err != nil || variant.TotalPrice != 1.5 || len(variant.Warnings) != 0 {
		t.Fatalf("variant = %+v, err = %v", variant, err)
	}

	legacy, err := genai_prices.NewCalculatorFromJSON(feed.Providers)
	if err != nil {
		t.Fatal(err)
	}
	skipped, err := legacy.ExtractUsage(request)
	if err != nil || len(skipped.Usage) != 0 || len(skipped.Warnings) != 1 {
		t.Fatalf("v2 extraction = %+v, err = %v", skipped, err)
	}
	price, err := legacy.Calculate(fast)
	if err != nil || price.TotalPrice != 0 || len(price.Warnings) != 2 {
		t.Fatalf("v2 price = %+v, err = %v", price, err)
	}
	checkWarning := func(warning, key string) {
		t.Helper()
		for _, term := range []string{key, "v3", "upgrade", "inaccurate"} {
			if !strings.Contains(warning, term) {
				t.Errorf("warning %q missing %q", warning, term)
			}
		}
	}
	checkWarning(skipped.Warnings[0], "remote_events")
	checkWarning(price.Warnings[0], "remote_events")
	checkWarning(price.Warnings[1], "remote_events_kcount")
	checkPrice()
	invalid, err := genai_prices.NewCalculatorFromJSON([]byte(`{"providers":[],"units":{"broken":{"per":0,"dimensions":{"family":"broken"}}}}`))
	if invalid != nil || !errors.Is(err, genai_prices.ErrInvalidData) {
		t.Fatalf("invalid load = %v, err = %v", invalid, err)
	}
	checkPrice()
}

func TestDownloadedPriceCoverage(t *testing.T) {
	const prefix = `{
  "units":{
   "events":{"per":1,"dimensions":{"family":"events"}},
   "fast_events":{"per":1,"dimensions":{"family":"events","speed":"fast"}}
  },
  "providers":[{"id":"test","name":"Test","api_pattern":"test","models":[
   {"id":"m","match":{"equals":"m"},"prices":`
	const suffix = `}]}]}`
	for _, prices := range []string{`{"fast_events":2}`, `[{"prices":{"fast_events":2}}]`} {
		_, err := genai_prices.NewCalculatorFromJSON([]byte(prefix + prices + suffix))
		if !errors.Is(err, genai_prices.ErrInvalidData) || !strings.Contains(err.Error(), "missing ancestor price key events") {
			t.Fatalf("prices %s: %v", prices, err)
		}
	}
	calculator, err := genai_prices.NewCalculatorFromJSON([]byte(prefix + `{},"price_variants":[{"when":{"tier":"fast"},"prices":{"fast_events":2}}]` + suffix))
	if err != nil {
		t.Fatal(err)
	}
	_, err = calculator.Calculate(genai_prices.PriceRequest{Model: "m", ProviderID: "test", PriceContext: map[string]string{"tier": "fast"}, Timestamp: pricesAsOf})
	if !errors.Is(err, genai_prices.ErrInvalidData) || !strings.Contains(err.Error(), "missing ancestor price key events") {
		t.Fatalf("variant: %v", err)
	}
}

func TestInvalidV3Data(t *testing.T) {
	for _, data := range []string{
		`{"units":{}}`, `{"providers":[]}`, `{"units":null,"providers":[]}`, `{"units":{},"providers":null}`,
		`{"units":{"events":{"per":1}},"providers":[]}`,
		`{"units":{"events":{"per":-1,"dimensions":{}}},"providers":[]}`,
	} {
		calculator, err := genai_prices.NewCalculatorFromJSON([]byte(data))
		if calculator != nil || !errors.Is(err, genai_prices.ErrInvalidData) {
			t.Fatalf("%s: got %v, %v", data, calculator, err)
		}
	}
}

func TestPublishedV3Feeds(t *testing.T) {
	request := genai_prices.PriceRequest{
		ProviderID: "openai", Model: "gpt-5", Timestamp: pricesAsOf,
		Usage: genai_prices.Usage{genai_prices.UsageInputTokens: 1_000_000, genai_prices.UsageCacheReadTokens: 200_000},
	}
	bundled, err := genai_prices.Calculate(request)
	if err != nil || bundled.TotalPrice <= 0 {
		t.Fatalf("bundled price = %+v, err = %v", bundled, err)
	}
	for _, path := range []string{"v2/data.json", "v2/data_slim.json", "v3/data.json", "v3/data_slim.json"} {
		calculator, err := genai_prices.NewCalculatorFromJSON(readFeed(t, path))
		if err != nil {
			t.Fatalf("%s: %v", path, err)
		}
		price, err := calculator.Calculate(request)
		if err != nil || price.TotalPrice != bundled.TotalPrice || len(price.Warnings) != 0 {
			t.Fatalf("%s: price = %+v, want %+v, err = %v", path, price, bundled, err)
		}
	}
}

func TestEmptyDimensionValueIsDistinctFromMissingDimension(t *testing.T) {
	// Only the child has a speed dimension, so the parent can be priced on its own.
	calculator, err := genai_prices.NewCalculatorFromJSON([]byte(`{
		"units": {
			"events": {"per":1000,"dimensions":{"family":"events"}},
			"unlabelled_events": {"per":1000,"dimensions":{"family":"events","speed":""}}
		},
		"providers": [{
			"id":"test","name":"Test","api_pattern":"test",
			"models":[{"id":"m","match":{"equals":"m"},"prices":{"events":2}}]
		}]
	}`))
	if err != nil {
		t.Fatal(err)
	}
	price, err := calculator.Calculate(genai_prices.PriceRequest{
		ProviderID: "test", Model: "m", Timestamp: pricesAsOf,
		Usage: genai_prices.Usage{"events": 500},
	})
	if err != nil || price.TotalPrice != 1 || len(price.Warnings) != 0 {
		t.Fatalf("price = %+v, err = %v", price, err)
	}
}
