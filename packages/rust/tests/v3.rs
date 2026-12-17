//! Public pricing and extraction with caller-supplied registries, including without embedded providers.
#![allow(clippy::float_cmp)]

mod common;

use common::prices_as_of;
use genai_prices::{Calculator, ErrorKind, ExtractRequest, PriceRequest, Usage};
use serde_json::{Value, json};

const FULL: &[u8] = include_bytes!("../../../prices/new_data/v3/data.json");

#[test]
fn remote_data_url_points_to_the_hosted_v3_feed() {
    assert_eq!(genai_prices::REMOTE_DATA_URL, "https://genai-prices.pydantic.dev/v2/prices");
}

fn load(value: &Value) -> genai_prices::Result<Calculator> {
    Calculator::from_json(serde_json::to_vec(value).unwrap())
}

#[test]
fn downloaded_units_are_local_to_the_calculator() {
    let mut feed: Value = serde_json::from_slice(FULL).unwrap();
    feed["units"]["remote_events"] = json!({
        "dimensions":{"family":"remote_events"}, "price_key":"remote_events_kcount", "per":1000
    });
    feed["providers"] = json!([{
        "id":"test", "name":"Test", "api_pattern":"test",
        "extractors":[{"root":"usage","mappings":[{"path":"count","dest":"remote_events","required":true}]}],
        "models":[{
            "id":"m","match":{"equals":"m"},"prices":{"remote_events_kcount":2},
            "price_variants":[{"when":{"tier":"fast"},"prices":{"remote_events_kcount":3}}]
        }]
    }]);
    let calculator = load(&feed).unwrap();
    let request = ExtractRequest::new(r#"{"model":"m","usage":{"count":500}}"#).with_provider_id("test");
    let mut usage = Usage::new();
    usage.insert("remote_events", 500.0);
    let raw = calculator.extract_provider_usage(&request).unwrap();
    assert_eq!(raw.usage, usage);
    assert!(raw.warnings.is_empty());
    let extracted = calculator.extract_usage(&request).unwrap();
    assert_eq!(extracted.usage, usage);
    assert!(extracted.warnings.is_empty());
    let price = || calculator.calculate(&extracted.price_request().unwrap().with_timestamp(prices_as_of())).unwrap();
    assert_eq!(price().total_price, 1.0);
    assert!(price().warnings.is_empty());
    let fast = PriceRequest::new("m", &usage)
        .with_provider_id("test")
        .with_price_context("tier", "fast")
        .with_timestamp(prices_as_of());
    let variant = calculator.calculate(&fast).unwrap();
    assert_eq!(variant.total_price, 1.5);
    assert!(variant.warnings.is_empty());

    let legacy = load(&feed["providers"]).unwrap();
    let skipped = legacy.extract_usage(&request).unwrap();
    assert!(skipped.usage.is_empty());
    assert!(skipped.warnings[0].contains("remote_events"));
    let skipped_price = legacy.calculate(&fast).unwrap();
    assert_eq!(skipped_price.total_price, 0.0);
    assert!(skipped_price.warnings.iter().any(|w| w.contains("remote_events_kcount")));
    assert_eq!(price().total_price, 1.0);

    feed["units"]["remote_events"]["per"] = json!(0);
    assert_eq!(load(&feed).unwrap_err().kind(), ErrorKind::InvalidData);
    assert_eq!(price().total_price, 1.0);
}

#[test]
fn published_feeds_price_the_same_usage() {
    let usage = Usage::from([("input_tokens", 1_000_000.0), ("cache_read_tokens", 200_000.0)]);
    let request = PriceRequest::new("gpt-5", &usage).with_provider_id("openai").with_timestamp(prices_as_of());
    for (v2, v3) in [
        (include_bytes!("../../../prices/new_data/v2/data.json").as_slice(), FULL),
        (
            include_bytes!("../../../prices/new_data/v2/data_slim.json").as_slice(),
            include_bytes!("../../../prices/new_data/v3/data_slim.json").as_slice(),
        ),
    ] {
        let expected = Calculator::from_json(v2).unwrap().calculate(&request).unwrap();
        let actual = Calculator::from_json(v3).unwrap().calculate(&request).unwrap();
        assert!(actual.total_price > 0.0);
        assert!(actual.warnings.is_empty());
        assert_eq!(actual.total_price, expected.total_price);
        #[cfg(feature = "bundled")]
        assert_eq!(actual.total_price, genai_prices::calculate(&request).unwrap().total_price);
    }
}

#[test]
fn rejects_malformed_feeds() {
    for feed in [
        json!({"providers":[]}),
        json!({"units":{}}),
        json!({"units":{},"providers":null}),
        json!({"units":{"events":{"per":1, "dimensions":{"family":42}}},"providers":[]}),
        json!({"units":{"events":{"per":1}},"providers":[]}),
    ] {
        assert_eq!(load(&feed).unwrap_err().kind(), ErrorKind::InvalidData);
    }
}

#[test]
fn downloaded_ancestors_are_checked_when_loading_and_applying_variants() {
    let mut feed = json!({
        "units":{
            "events":{"per":1,"dimensions":{"family":"events"}},
            "fast_events":{"per":1,"dimensions":{"family":"events","speed":"fast"}}
        },
        "providers":[{
            "id":"test", "name":"Test", "api_pattern":"test",
            "models":[{"id":"m","match":{"equals":"m"},"prices":{"fast_events":2}}]
        }]
    });
    let error = load(&feed).unwrap_err();
    assert_eq!(error.kind(), ErrorKind::InvalidData);
    assert!(error.to_string().contains("missing ancestor price key events"));
    let model = &mut feed["providers"][0]["models"][0];
    model["prices"] = json!({});
    model["price_variants"] = json!([{"when":{"tier":"fast"},"prices":{"fast_events":2}}]);
    let calculator = load(&feed).unwrap();
    let usage = Usage::new();
    let request = PriceRequest::new("m", &usage)
        .with_provider_id("test")
        .with_price_context("tier", "fast")
        .with_timestamp(prices_as_of());
    assert_eq!(calculator.calculate(&request).unwrap_err().kind(), ErrorKind::InvalidData);
}
