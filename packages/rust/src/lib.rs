#![cfg_attr(feature = "bundled", doc = include_str!("../README.md"))]
#![cfg_attr(
    not(feature = "bundled"),
    doc = "Calculate the price of generative AI API calls. Enable the default `bundled` feature for the \
           embedded price data and the README examples; without it, load data with `Calculator::from_json`."
)]
#![cfg_attr(docsrs, feature(doc_cfg))]
#![forbid(unsafe_code)]

mod calculator;
mod catalog;
#[rustfmt::skip]
mod data_units;
mod decode;
mod error;
mod extract;
mod matching;
mod model;
mod request;
mod time;
mod units;
mod usage;

pub use calculator::Calculator;
#[cfg(feature = "bundled")]
pub use calculator::calculate;
pub use catalog::{ModelInfo, ProviderInfo};
pub use error::{Error, ErrorKind, Result};
#[cfg(feature = "bundled")]
pub use extract::{extract_provider_usage, extract_usage};
pub use request::{ExtractRequest, ExtractedUsage, PriceCalculation, PriceRequest, ProviderUsage};
pub use usage::{IntoIter, Iter, Usage, UsageKey};

/// The full v3 feed of providers and unit definitions for [`Calculator::from_json`].
pub const REMOTE_DATA_URL: &str = "https://genai-prices.pydantic.dev/v2/prices";

/// The `User-Agent` to send when downloading [`REMOTE_DATA_URL`], so downloads are counted per client version.
pub const USER_AGENT: &str = concat!("genai-prices-rust/", env!("CARGO_PKG_VERSION"));
