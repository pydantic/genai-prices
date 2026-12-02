//! Maritaca's documented BRL rates converted to a fixed USD reference, and API response matching.
#![cfg(feature = "bundled")]

mod common;

use common::{assert_close, usage};
use genai_prices::{ErrorKind, ExtractRequest, PriceRequest, UsageKey};

#[test]
fn converted_prices_and_aliases() {
    let usage = usage([
        (UsageKey::INPUT_TOKENS, 2_000_000.0),
        (UsageKey::CACHE_READ_TOKENS, 1_000_000.0),
        (UsageKey::OUTPUT_TOKENS, 1_000_000.0),
    ]);
    for (model, canonical, input, cache, output) in [
        ("S5", "s5", 0.5, 0.05, 2.5),
        ("S5-nano", "s5-nano", 0.1, 0.01, 0.6),
        ("S5-br-sp", "s5-br-sp", 0.65, 0.065, 3.25),
        ("sabia-4-thinking", "sabia-4-thinking", 5.0, 1.25, 40.0),
        ("sabia-4-thinking-br-sp", "sabia-4-thinking-br-sp", 6.5, 1.63, 52.0),
        ("sabia-4-2026-01-06", "sabia-4", 5.0, 1.25, 20.0),
        ("sabia-4-br-sp", "sabia-4-br-sp", 6.5, 1.63, 26.0),
        ("sabia-4-small", "sabiazinho-4", 1.0, 0.25, 4.0),
        ("sabiazinho-4-br-sp", "sabiazinho-4-br-sp", 1.3, 0.33, 5.2),
    ] {
        let request = PriceRequest::new(model, &usage).with_provider_api_url("https://chat.maritaca.ai/api");
        let price = genai_prices::calculate(&request).unwrap();
        let usd = |brl: f64| (brl / 5.5501 * 1e8).round() / 1e8;
        assert_eq!(price.provider_id, "maritaca");
        assert_eq!(price.model_id, canonical);
        assert_close(price.input_price, usd(input) + usd(cache), 1e-12);
        assert_close(price.output_price, usd(output), 1e-12);
    }
}

#[test]
fn chat_cache_and_reasoning() {
    let body = r#"{"model":"S5","usage":{"prompt_tokens":1000,"prompt_tokens_details":{"cached_tokens":400},"completion_tokens":100,"completion_tokens_details":{"reasoning_tokens":60}}}"#;
    for flavor in ["default", "chat"] {
        let request = ExtractRequest::new(body)
            .with_provider_api_url("https://chat.maritaca.ai/api/chat/completions")
            .with_api_flavor(flavor);
        let extracted = genai_prices::extract_usage(&request).unwrap();
        assert_close(extracted.usage.get(UsageKey::CACHE_READ_TOKENS).unwrap(), 400.0, 0.0);
        assert_close(extracted.usage.get(UsageKey::OUTPUT_REASONING_TOKENS).unwrap(), 60.0, 0.0);
        let price = genai_prices::calculate(&extracted.price_request().unwrap()).unwrap();
        assert_close(price.input_price, 0.000_057_656_622, 1e-15);
        assert_close(price.output_price, 0.000_045_044_233, 1e-15);
    }
}

#[test]
fn rejects_unrelated_urls_and_unsupported_models() {
    let usage = usage([(UsageKey::INPUT_TOKENS, 1.0)]);
    for url in [
        "https://chat.maritaca.ai.evil.test/api",
        "https://evil.test/https://chat.maritaca.ai/api",
        "https://chat.maritaca.ai/apix",
    ] {
        let error = genai_prices::calculate(&PriceRequest::new("S5", &usage).with_provider_api_url(url)).unwrap_err();
        assert_eq!(error.kind(), ErrorKind::ProviderNotFound);
    }
    for model in ["S5-free", "s5-nano-br-sp", "sabia-4-unknown", "sabia-3"] {
        let error =
            genai_prices::calculate(&PriceRequest::new(model, &usage).with_provider_id("maritaca")).unwrap_err();
        assert_eq!(error.kind(), ErrorKind::ModelNotFound);
    }
}
