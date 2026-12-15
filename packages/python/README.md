<div align="center">
  <h1>genai-prices</h1>
</div>
<div align="center">
  <a href="https://github.com/pydantic/genai-prices/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://github.com/pydantic/genai-prices/actions/workflows/ci.yml/badge.svg?event=push" alt="CI"></a>
  <a href="https://coverage-badge.samuelcolvin.workers.dev/redirect/pydantic/genai-prices"><img src="https://coverage-badge.samuelcolvin.workers.dev/pydantic/genai-prices.svg" alt="Coverage"></a>
  <a href="https://pypi.python.org/pypi/genai-prices"><img src="https://img.shields.io/pypi/v/genai-prices.svg" alt="PyPI"></a>
  <a href="https://github.com/pydantic/genai-prices"><img src="https://img.shields.io/pypi/pyversions/genai-prices.svg" alt="versions"></a>
  <a href="https://github.com/pydantic/genai-prices/blob/main/LICENSE"><img src="https://img.shields.io/github/license/pydantic/genai-prices.svg" alt="license"></a>
  <a href="https://logfire.pydantic.dev/docs/join-slack/"><img src="https://img.shields.io/badge/Slack-Join%20Slack-4A154B?logo=slack" alt="Join Slack" /></a>
</div>

<br/>
<div align="center">
  Python package for <a href="https://github.com/pydantic/genai-prices">github.com/pydantic/genai-prices</a>.
</div>
<br/>

## Installation

```bash
uv add genai-prices
```

(or `pip install genai-prices` if you're old school)

To use the CLI with Rich output/help, install the optional CLI dependencies:

```bash
uv add "genai-prices[cli]"
```

(or `pip install "genai-prices[cli]"`)

## Warning: these prices will not be 100% accurate

See [the project README](https://github.com/pydantic/genai-prices?tab=readme-ov-file#warning) for more information.

## Usage

### `calc_price`

```python
from genai_prices import Usage, calc_price

price_data = calc_price(
    Usage(input_tokens=1000, output_tokens=100),
    model_ref='gpt-4o',
    provider_id='openai',
)
print(f"Total Price: ${price_data.total_price} (input: ${price_data.input_price}, output: ${price_data.output_price})")
```

### Request pricing context

```python
from datetime import datetime, timezone

from genai_prices import Usage, calc_price

price = calc_price(
    Usage(input_tokens=1_000_000, output_tokens=1_000_000),
    model_ref='o3',
    provider_id='openai',
    genai_request_timestamp=datetime(2026, 10, 12, tzinfo=timezone.utc),
    price_context={'service_tier': 'flex'},
)
assert price.total_price == 5
```

You pass `price_context` explicitly to select request-specific prices. Its keys and values are strings.
Use the `service_tier` reported in OpenAI's response. The response can report `default` after a priority request
is downgraded. `auto` is a request setting and does not identify the rate you were charged.

OpenAI variants cover `flex`, `priority`, and `fast` where the published rate table supports them.
`default` selects standard prices on these models. Omit the context for ordinary standard pricing.
You can also pass it to `ExtractedUsage.calc_price()`, `ModelInfo.calc_price()`, and `DataSnapshot.calc()`.
Extraction does not infer a pricing context.
Tier variants are specific to their provider. If model lookup falls back to another provider, you receive the
standard-price estimate; the fallback provider's tier rates are not applied.

If a context matches no variant, you receive the standard-price estimate.
This includes unsupported models, unknown tiers, misspelled keys, and dates without verified tier rates.
The bundled tier rates are verified from October 12, 2026; earlier tier history is not modeled.

### Batch API

```python
from datetime import datetime, timezone

from genai_prices import Usage, calc_price

price = calc_price(
    Usage(input_tokens=1_000_000, output_tokens=1_000_000),
    model_ref='o3',
    provider_id='openai',
    genai_request_timestamp=datetime(2026, 10, 14, tzinfo=timezone.utc),
    price_context={'processing': 'batch'},
)
assert price.total_price == 5
```

You pass `{'processing': 'batch'}` for usage from a provider's batch API. Most providers do not mark batch results in
the response, so you set it yourself. Batch is a separate key from `service_tier` because it is a way of submitting
requests, not a tier: OpenAI batch results report `service_tier: "default"`.

Batch rates are bundled for Anthropic, OpenAI, Google, Mistral, Groq and xAI, verified from October 14, 2026.
A model the provider does not serve in batch returns the standard-price estimate.

### Anthropic fast mode

```python
from datetime import datetime, timezone

from genai_prices import Usage, calc_price

price = calc_price(
    Usage(input_tokens=1_000_000, output_tokens=1_000_000),
    model_ref='claude-fable-5-2',
    provider_id='anthropic',
    genai_request_timestamp=datetime(2026, 11, 10, tzinfo=timezone.utc),
    price_context={'speed': 'fast'},
)
assert price.total_price == 96
```

You pass the `speed` that Anthropic reports in the response's `usage.speed`: `{'speed': 'fast'}` selects the fast mode
rates, and `{'speed': 'standard'}` the standard ones. Extraction does not read it, so you pass it yourself.

Fast mode rates are bundled for Claude Fable 5.2, Mythos 5.2, Opus 5.5, Opus 5 and Opus 4.8 on the `anthropic`
provider, and the prompt caching multipliers apply on top of them. Each rate applies from the model's launch. Google
publishes no fast mode rate for Claude on Vertex AI, so the `google` provider returns the standard-price estimate.

### Perplexity web search

For `perplexity/sonar`, pass the search type used in the Perplexity request:

```python
from genai_prices import Usage, calc_price

price = calc_price(
    Usage(web_searches=2),
    model_ref='perplexity/sonar',
    provider_id='perplexity',
    price_context={'search_type': 'fast'},
)
print(price.total_price)  # 0.0020
```

The response reports the search count but not the search type, so extraction cannot select the rate automatically.
Pass `search_type: fast` even when a Perplexity preset selects Fast Search. Omitting the context or passing
`search_type: web` uses the standard estimate of $2.50 per thousand searches. The fast rate is $1 per thousand.
The search type selects the rate independently of the request date. Token charges are calculated separately.
See [Perplexity's web-search documentation](https://docs.perplexity.ai/docs/agent-api/tools/web-search).

### Cached input tokens

```python
from genai_prices import Usage, calc_price

price_data = calc_price(
    Usage(
        input_tokens=4740,
        cache_read_tokens=0,
        cache_write_tokens=4735,
        output_tokens=255,
    ),
    model_ref='claude-sonnet-4-20250514',
    provider_id='anthropic',
)
print(price_data.total_price)
```

`input_tokens` is the total number of input tokens. It includes uncached tokens, cache-read tokens, and cache-write
tokens. You also report `cache_read_tokens` and `cache_write_tokens` so that `calc_price` can apply their separate rates.

Do not pass only the uncached count as `input_tokens`. Cache tokens are partitions of the total, so their combined count
cannot exceed `input_tokens`.

### `extract_usage`

`extract_usage` can be used to extract usage data and the `model_ref` from response data,
which in turn can be used to calculate prices:

```py
from genai_prices import extract_usage

response_data = {
    'model': 'claude-sonnet-4-20250514',
    'usage': {
        'input_tokens': 504,
        'cache_creation_input_tokens': 123,
        'cache_read_input_tokens': 0,
        'output_tokens': 97,
    },
}
extracted_usage = extract_usage(response_data, provider_id='anthropic')
price = extracted_usage.calc_price()
print(price.total_price)
```

or with OpenAI where there are two API flavors:

```py
from genai_prices import extract_usage

response_data = {
    'model': 'gpt-5',
    'usage': {'prompt_tokens': 100, 'completion_tokens': 200},
}
extracted_usage = extract_usage(response_data, provider_id='openai', api_flavor='chat')
price = extracted_usage.calc_price()
print(price.total_price)
```

### `UpdatePrices`

`UpdatePrices` can be used to periodically update the price data by downloading it from
`https://genai-prices.pydantic.dev/v1/prices`.

Please note:

- this functionality is explicitly opt-in
- the URL serves the live v2 `prices/new_data/v2/data.json` published in this repository, through a service run by
  Pydantic
- each request sends `User-Agent: genai-prices-python/<version>`, and we log that client name and version to count
  downloads per client
- to download straight from GitHub instead, pass
  `url='https://raw.githubusercontent.com/pydantic/genai-prices/refs/heads/main/prices/new_data/v2/data.json'`
- to update unit definitions along with prices, pass
  `url='https://raw.githubusercontent.com/pydantic/genai-prices/refs/heads/main/prices/new_data/v3/data.json'`.
  A v3 feed lets Python recognize new usage keys, extractor destinations and rates without a package upgrade.
  A v2 provider array contains no unit definitions. Use a trusted source for v3 because Python relies on the
  publisher to validate unit definitions.
- after the first download, `UpdatePrices` sends the last `ETag` in `If-None-Match`, so unchanged data costs a
  `304 Not Modified` and the prices already in use stay in place
- a failed download keeps the prices already in use; there is no fallback URL

At the time of writing, the v2 `data.json` file downloaded by `UpdatePrices` is around 51KB when compressed, so is
generally very quick to download.

By default `UpdatePrices` downloads price data immediately after it's started in the background, then every hour after that.

Usage with `UpdatePrices` as a context manager:

```py
from genai_prices import UpdatePrices, Usage, calc_price

with UpdatePrices() as update_prices:
    update_prices.wait()  # optionally wait for prices to have updated
    p = calc_price(Usage(input_tokens=123, output_tokens=456), 'gpt-5')
    print(p)
```

Usage with `UpdatePrices` as a simple class:

```py
from genai_prices import UpdatePrices, Usage, calc_price

update_prices = UpdatePrices()
update_prices.start(wait=True)  # start updating prices, optionally wait for prices to have updated
p = calc_price(Usage(input_tokens=123, output_tokens=456), 'gpt-5')
print(p)
update_prices.stop()  # stop updating prices
```

All `UpdatePrices` instances use one background task. Each instance keeps the task running from `start()` until
`stop()`. When an instance starts, it supplies the settings and `fetch()` method for future fetches. Calling `start()`
again while that instance remains started has no effect unless `wait` is set. This lets libraries such as Logfire and
Pydantic AI update prices without creating duplicate tasks. If you customize `fetch()`, start your instance after
other libraries start theirs.

Fetch failures are logged. If the latest fetch failed, `wait()` raises its error while its instance is started. The
global wait functions raise it while any instance is started.
`stop()` does not wait for the task or raise fetch failures. The task exits when no instances are started and any
current fetch is finished. Stopping leaves the active snapshot in place. If a custom `fetch()` returns `None`,
the background task restores bundled prices and units.

The background task installs v3 providers and unit definitions together. If you call `fetch()` yourself, it returns
a snapshot without changing active prices or units. Use `set_custom_snapshot(snapshot)` from
`genai_prices.data_snapshot` to install it before calculating with downloaded units.

To restore bundled prices and units, call `set_custom_snapshot(None)`. A later background update can replace
them again, so stop all updater instances and let any in-flight fetch finish before resetting.

If you'd like to wait for prices to be updated without access to the `UpdatePrices` instance, you can use the `wait_prices_updated_sync` function:

```py
from genai_prices import wait_prices_updated_sync

wait_prices_updated_sync()
...
```

Or its async variant, `wait_prices_updated_async`.

### CLI Usage

Run the CLI with:

```bash
uvx genai-prices --help
```

Or, if installed locally, make sure CLI extras are present:

```bash
pip install "genai-prices[cli]"
genai-prices --help
```

If local CLI extras are not installed, the command will print an install hint for `genai-prices[cli]`.

To list providers and models, run:

```bash
uvx genai-prices list
```

To calculate the price of models, run for example:

```bash
uvx genai-prices calc --input-tokens 100000 --output-tokens 3000 o1 o3 claude-opus-4
```

CLI output notes:

- Rich output is the default.
- Use `--plain` (`-p`) for legacy/plain output.
- Use `--no-color` to keep rich formatting without colors.
- Use `-T` / `--table` for wide table output.

## Further Documentation

We do not yet build API documentation for this package, but the source code is relatively simple and well documented.

If you need further information on the API, we encourage you to read the source code.

## Fractional usage values

Every reportable usage unit accepts finite non-negative integers or fractional values. For example, duration usage can
include fractions of a second:

```python
from decimal import Decimal

from genai_prices import Usage

duration = Usage(audio_seconds=0.1) + Usage(audio_seconds=0.2)
exact_duration = Usage(audio_seconds=Decimal('0.1')) + Usage(audio_seconds=0.2)

assert duration.audio_seconds == 0.3
assert type(duration.audio_seconds) is float
assert exact_duration.audio_seconds == Decimal('0.3')
assert type(Usage(audio_seconds=3.0).audio_seconds) is float
```

Python preserves supplied `int`, `float`, and `Decimal` values, including `3.0` as a float. Other accepted non-boolean
integer implementations normalize to built-in `int`. Arithmetic interprets floats through their shortest round-trippable
decimal spellings: a result is Decimal if any operand was Decimal, otherwise float if any operand was float, otherwise
int. This cannot recover decimal precision that was already lost before a float reached `Usage`.

Standard JSON decoding normally supplies `int` and `float`, while callers may request Decimal parsing before extraction.
Decimal-bearing usage is not serializable by Python's standard JSON encoder without a custom conversion.

For Groq's Whisper models, report the transcription duration as `audio_seconds` or `input_audio_seconds`. These models
apply Groq's documented 10-second minimum. A missing or zero duration costs zero.
