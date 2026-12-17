# GenAI Prices for Rust

Calculate the price of generative AI API calls, using the
[genai-prices](https://github.com/pydantic/genai-prices) database.

## Installation

```bash
cargo add genai-prices
```

## Calculate a price

```rust
use genai_prices::{PriceRequest, Usage, UsageKey};

let usage = Usage::from([(UsageKey::INPUT_TOKENS, 1_000.0), (UsageKey::OUTPUT_TOKENS, 100.0)]);
let price = genai_prices::calculate(&PriceRequest::new("gpt-5", &usage).with_provider_id("openai"))?;

println!("${:.6}", price.total_price);
# Ok::<(), genai_prices::Error>(())
```

`calculate` uses pricing data embedded at release time; it is decoded on first use, which takes tens of
milliseconds, so call `Calculator::bundled()` at startup if that matters. Pass a provider ID when you know the
provider. This avoids an ambiguous model name selecting the wrong provider.

Prices are `f64` US dollars, as in the Go and JavaScript packages. Errors carry an `ErrorKind` to match on:

```rust
use genai_prices::{ErrorKind, PriceRequest, Usage};

let usage = Usage::new();
let error = genai_prices::calculate(&PriceRequest::new("no-such-model", &usage).with_provider_id("openai"))
    .unwrap_err();
assert_eq!(error.kind(), ErrorKind::ModelNotFound);
```

Requests are priced at the rates in effect when they were made. `timestamp` defaults to now; set it with
`with_timestamp`, which takes anything convertible to `std::time::SystemTime`, including `chrono`, `jiff` and
`time` date-times.

## Request pricing context

```rust
use std::time::{Duration, UNIX_EPOCH};

use genai_prices::{PriceRequest, Usage, UsageKey};

let usage = Usage::from([(UsageKey::INPUT_TOKENS, 1_000_000.0), (UsageKey::OUTPUT_TOKENS, 1_000_000.0)]);
let request = PriceRequest::new("o3", &usage)
    .with_provider_id("openai")
    .with_timestamp(UNIX_EPOCH + Duration::from_secs(1_791_763_200)) // 2026-10-12
    .with_price_context("service_tier", "flex");

let price = genai_prices::calculate(&request)?;
assert!((price.total_price - 5.0).abs() < 1e-9);
# Ok::<(), genai_prices::Error>(())
```

You pass the price context explicitly to select request-specific prices.
Use the `service_tier` reported in OpenAI's response. A priority request can be downgraded and report `default`.
`auto` is a request setting and does not identify the rate you were charged. Extraction does not infer a context.
Tier variants are specific to their provider. If model lookup falls back to another provider, you receive the
standard-price estimate; the fallback provider's tier rates are not applied.

OpenAI variants cover `flex`, `priority`, and `fast` where the published rate table supports them.
`default` selects standard prices on these models. Omit the context for ordinary standard pricing.

If a context matches no variant, you receive the standard-price estimate.
This includes unsupported models, unknown tiers, misspelled keys, and dates without verified tier rates.
The bundled tier rates are verified from October 12, 2026; earlier tier history is not modeled.

## Batch API

```rust
use std::time::{Duration, UNIX_EPOCH};

use genai_prices::{PriceRequest, Usage, UsageKey};

let usage = Usage::from([(UsageKey::INPUT_TOKENS, 1_000_000.0), (UsageKey::OUTPUT_TOKENS, 1_000_000.0)]);
let request = PriceRequest::new("o3", &usage)
    .with_provider_id("openai")
    .with_timestamp(UNIX_EPOCH + Duration::from_secs(1_791_936_000)) // 2026-10-14
    .with_price_context("processing", "batch");

let price = genai_prices::calculate(&request)?;
assert!((price.total_price - 5.0).abs() < 1e-9);
# Ok::<(), genai_prices::Error>(())
```

You pass `("processing", "batch")` for usage from a provider's batch API. Most providers do not mark batch results in
the response, so you set it yourself. Batch is a separate key from `service_tier` because it is a way of submitting
requests, not a tier: OpenAI batch results report `service_tier: "default"`.

Batch rates are bundled for Anthropic, OpenAI, Google, Mistral, Groq and xAI, verified from October 14, 2026.
A model the provider does not serve in batch returns the standard-price estimate.

## Anthropic fast mode

```rust
use std::time::{Duration, UNIX_EPOCH};

use genai_prices::{PriceRequest, Usage, UsageKey};

let usage = Usage::from([(UsageKey::INPUT_TOKENS, 1_000_000.0), (UsageKey::OUTPUT_TOKENS, 1_000_000.0)]);
let request = PriceRequest::new("claude-fable-5-2", &usage)
    .with_provider_id("anthropic")
    .with_timestamp(UNIX_EPOCH + Duration::from_secs(1_794_268_800)) // 2026-11-10
    .with_price_context("speed", "fast");

let price = genai_prices::calculate(&request)?;
assert!((price.total_price - 96.0).abs() < 1e-9);
# Ok::<(), genai_prices::Error>(())
```

You pass the `speed` that Anthropic reports in the response's `usage.speed`: `("speed", "fast")` selects the fast mode
rates, and `("speed", "standard")` the standard ones. Extraction does not read it, so you pass it yourself.

Fast mode rates are bundled for Claude Fable 5.2, Mythos 5.2, Opus 5.5, Opus 5 and Opus 4.8 on the `anthropic`
provider, and the prompt caching multipliers apply on top of them. Each rate applies from the model's launch. Google
publishes no fast mode rate for Claude on Vertex AI, so the `google` provider returns the standard-price estimate.

## Perplexity web search

For `perplexity/sonar`, pass the search type used in the Perplexity request:

```rust
use genai_prices::{PriceRequest, Usage, UsageKey};

let usage = Usage::from([(UsageKey::WEB_SEARCHES, 2.0)]);
let request = PriceRequest::new("perplexity/sonar", &usage)
    .with_provider_id("perplexity")
    .with_price_context("search_type", "fast");

let price = genai_prices::calculate(&request)?;
assert!((price.total_price - 0.002).abs() < 1e-9);
# Ok::<(), genai_prices::Error>(())
```

The response reports the search count but not the search type, so extraction cannot select the rate automatically.
Pass `search_type: fast` even when a Perplexity preset selects Fast Search. Omitting the context or passing
`search_type: web` uses the standard estimate of $2.50 per thousand searches. The fast rate is $1 per thousand.
The search type selects the rate independently of the request date. Token charges are calculated separately.
See [Perplexity's web-search documentation](https://docs.perplexity.ai/docs/agent-api/tools/web-search).

## Extract usage from a response

```rust
use genai_prices::ExtractRequest;

let body = r#"{"model": "gpt-5", "usage": {"input_tokens": 1000, "output_tokens": 100}}"#;
let extracted = genai_prices::extract_usage(
    &ExtractRequest::new(body).with_provider_id("openai").with_api_flavor("responses"),
)?;

if let Some(request) = extracted.price_request() {
    println!("${:.6}", genai_prices::calculate(&request)?.total_price);
}
# Ok::<(), genai_prices::Error>(())
```

The API flavor selects the response shape used by a provider. For example, OpenAI exposes `chat` and `responses`
shapes. If you have already parsed the body, pass it with `ExtractRequest::from_value` instead of parsing it twice.

As in the Python package, `extract_usage` matches the model the response reports: `model_id` is the matched
model's ID, and `price_request` prices that model directly. A response from a model the data does not price is an
`ErrorKind::ModelNotFound` error. To read the usage regardless, use `extract_provider_usage`, which returns the raw
`model_ref` from the response without matching it:

```rust
use genai_prices::{ErrorKind, ExtractRequest};

let body = r#"{"model": "brand-new-model", "usage": {"input_tokens": 1000, "output_tokens": 100}}"#;
let request = ExtractRequest::new(body).with_provider_id("openai").with_api_flavor("responses");
assert_eq!(genai_prices::extract_usage(&request).unwrap_err().kind(), ErrorKind::ModelNotFound);

let raw = genai_prices::extract_provider_usage(&request)?;
assert_eq!(raw.model_ref.as_deref(), Some("brand-new-model"));
assert_eq!(raw.usage.get("input_tokens"), Some(1000.0));
# Ok::<(), genai_prices::Error>(())
```

`PriceCalculation`, `ExtractedUsage` and `ProviderUsage` implement `serde::Serialize` for logging or forwarding.

## List providers and models

```rust
use genai_prices::Calculator;

let calculator = Calculator::bundled();
let provider = calculator.find_provider(Some("openai"), None)?.expect("openai is in the bundled data");

assert_eq!(provider.name(), "OpenAI");
assert!(provider.api_flavors().any(|flavor| flavor == "responses"));
for model in provider.models() {
    println!("{} {:?} {:?}", model.id(), model.name(), model.context_window());
}
# Ok::<(), genai_prices::Error>(())
```

`find_provider` selects a provider as a `PriceRequest` does: by ID or alias, then by API URL.

## Load current pricing data

The crate does not make network requests. Download [`REMOTE_DATA_URL`] with the HTTP client you already use, sending
[`USER_AGENT`] as the `User-Agent` header, and build a `Calculator` from the body:

```rust,ignore
use genai_prices::{Calculator, PriceRequest, REMOTE_DATA_URL, USER_AGENT, Usage, UsageKey};

let client = reqwest::blocking::Client::builder().user_agent(USER_AGENT).build()?;
let body = client.get(REMOTE_DATA_URL).send()?.error_for_status()?.bytes()?;
let calculator = Calculator::from_json(&body)?;

let usage = Usage::from([(UsageKey::INPUT_TOKENS, 1_000.0)]);
let price = calculator.calculate(&PriceRequest::new("gpt-5", &usage).with_provider_id("openai"))?;
println!("${:.6}", price.total_price);
```

`Calculator::from_json` creates an immutable snapshot. A failed download or invalid payload cannot replace a
calculator that your application is already using; share it across threads with an `Arc` and swap it (e.g. with
`arc-swap`) once a new snapshot loads.

[`REMOTE_DATA_URL`] now points to `https://genai-prices.pydantic.dev/v2/prices`. The full v3 response
is an object with `providers` and `units`. Pass the entire response to `Calculator::from_json` to
pick up new units. For a smaller download, use the [slim v3 feed](https://raw.githubusercontent.com/pydantic/genai-prices/refs/heads/main/prices/new_data/v3/data_slim.json).

If your downloader expects a provider array, read the object's `providers` field or pin
`https://genai-prices.pydantic.dev/v1/prices` for the v2 array. Arrays use the units shipped with the crate.

Use a trusted source because the publisher checks
the relationships between units. If you add custom providers, append them to the object's `providers` array
and serialize the whole object so the calculator also receives `units`.

Use the same calculator for extraction and pricing. The free functions always use bundled data.

```rust
# fn price(body: &[u8], response: &[u8]) -> genai_prices::Result<()> {
use genai_prices::{Calculator, ExtractRequest};

let calculator = Calculator::from_json(body)?;
let extracted = calculator.extract_usage(
    &ExtractRequest::new(response).with_provider_id("openai").with_api_flavor("responses"),
)?;
if let Some(request) = extracted.price_request() {
    println!("${:.6}", calculator.calculate(&request)?.total_price);
}
# Ok(())
# }
```

For manually supplied usage, pass a new unit's name as a string, e.g. `usage.insert("remote_events", 500.0)`
for a feed that defines `remote_events`. Check the `warnings` on extraction and calculation results.
Skipping an unfamiliar charge or discount can make estimates too low or too high.

If you only ever load data this way, disable the default `bundled` feature to leave the embedded data out of your
binary:

```toml
genai-prices = { version = "...", default-features = false }
```
