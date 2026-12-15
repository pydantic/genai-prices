<div align="center">
  <h1>GenAI Prices</h1>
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
  Calculate prices for calling LLM inference APIs.
</div>
<br/>

## Features

- Advanced logic for matching on model and provider IDs to maximise the chance of using the correct model
- Support for historic prices and prices changes, e.g. we have the prices for o3 before and after its price changed
- Support for variable daily prices, e.g. we support calculating deepseek prices even with off-peak pricing
- tiered pricing support for Gemini models where you pay a separate price for very large contexts
- support for [identifying price discrepancies](prices/README.md) from other sources
- Python package, CLI
- JavaScript/TypeScript package, CLI
- Go package
- Rust crate
- TODO: API and web UI

### Providers

The following providers are currently supported:

[comment]: <> (providers-start)

- [Anthropic](prices/providers/anthropic.yml) - 29 models
- [Arcee](prices/providers/arcee.yml) - 12 models
- [Avian](prices/providers/avian.yml) - 24 models
- [AWS Bedrock](prices/providers/aws.yml) - 130 models
- [Microsoft Azure](prices/providers/azure.yml) - 25 models
- [Baseten](prices/providers/baseten.yml) - 24 models
- [Cerebras](prices/providers/cerebras.yml) - 8 models
- [Cloudflare Workers AI](prices/providers/cloudflare.yml) - 59 models
- [Cohere](prices/providers/cohere.yml) - 15 models
- [Cursor](prices/providers/cursor.yml) - 8 models
- [Databricks](prices/providers/databricks.yml) - 21 models
- [Deepseek](prices/providers/deepseek.yml) - 8 models
- [Doubleword](prices/providers/doubleword.yml) - 31 models
- [ElevenLabs](prices/providers/elevenlabs.yml) - 2 models
- [Fireworks](prices/providers/fireworks.yml) - 54 models
- [GitHub Copilot](prices/providers/github_copilot.yml) - 51 models
- [Google](prices/providers/google.yml) - 99 models
- [Groq](prices/providers/groq.yml) - 38 models
- [HuggingFace (cerebras)](prices/providers/huggingface_cerebras.yml) - 3 models
- [HuggingFace (fireworks-ai)](prices/providers/huggingface_fireworks-ai.yml) - 6 models
- [HuggingFace (groq)](prices/providers/huggingface_groq.yml) - 5 models
- [HuggingFace (hyperbolic)](prices/providers/huggingface_hyperbolic.yml) - 12 models
- [HuggingFace (nebius)](prices/providers/huggingface_nebius.yml) - 26 models
- [HuggingFace (novita)](prices/providers/huggingface_novita.yml) - 85 models
- [HuggingFace (nscale)](prices/providers/huggingface_nscale.yml) - 24 models
- [HuggingFace (ovhcloud)](prices/providers/huggingface_ovhcloud.yml) - 11 models
- [HuggingFace (publicai)](prices/providers/huggingface_publicai.yml) - 13 models
- [HuggingFace (sambanova)](prices/providers/huggingface_sambanova.yml) - 8 models
- [HuggingFace (together)](prices/providers/huggingface_together.yml) - 36 models
- [Meta](prices/providers/meta.yml) - 8 models
- [MiniMax](prices/providers/minimax.yml) - 11 models
- [Mistral](prices/providers/mistral.yml) - 53 models
- [Modal](prices/providers/modal.yml) - 12 models
- [MoonshotAi](prices/providers/moonshotai.yml) - 16 models
- [Novita](prices/providers/novita.yml) - 117 models
- [OpenAI](prices/providers/openai.yml) - 123 models
- [OpenAI Decisions](prices/providers/openai_decisions.yml) - 1 models
- [OpenRouter](prices/providers/openrouter.yml) - 978 models
- [OVHcloud AI Endpoints](prices/providers/ovhcloud.yml) - 28 models
- [Perplexity](prices/providers/perplexity.yml) - 27 models
- [QuickSilver Pro](prices/providers/quicksilverpro.yml) - 86 models
- [Together AI](prices/providers/together.yml) - 101 models
- [TypeSafe](prices/providers/typesafe.yml) - 2 models
- [Voyage AI](prices/providers/voyageai.yml) - 24 models
- [X AI](prices/providers/x_ai.yml) - 22 models
- [Z.AI](prices/providers/zai.yml) - 19 models
- [Zhipu AI](prices/providers/zhipuai.yml) - 16 models

[comment]: <> (providers-end)

## Usage

### Python Package & CLI

See the [Python README](packages/python/README.md) for instructions on how to install and use the Python package and CLI.

### JavaScript/TypeScript Package

See the [JS/TS README](packages/js/README.md) for instructions on how to install and use the JavaScript/TypeScript package and CLI.

### Go Package

See the [Go README](packages/go/README.md) for instructions on how to install and use the Go package.

### Rust Crate

See the [Rust README](packages/rust/README.md) for instructions on how to install and use the Rust crate.

### Download data

Every build publishes v2 and v3 together. **Use v2 for clients that expect an array.** The current
packages still read v2. Consumers that support v3 can get prices and their unit definitions in one download.

- [`prices/new_data/v3/data.json`](prices/new_data/v3/data.json) - an object with `units` and `providers`. The `providers` array is identical to full v2.
- [`prices/new_data/v3/data.schema.json`](prices/new_data/v3/data.schema.json) - JSON Schema for the full v3 data
- [`prices/new_data/v3/data_slim.json`](prices/new_data/v3/data_slim.json) - the complete `units` registry with the slim v2 `providers` array
- [`prices/new_data/v3/data_slim.schema.json`](prices/new_data/v3/data_slim.schema.json) - JSON Schema for the slim v3 data
- [`prices/new_data/v2/data.json`](prices/new_data/v2/data.json) - current generated pricing data for packages that bundle the static unit registry
- [`prices/new_data/v2/data.schema.json`](prices/new_data/v2/data.schema.json) - JSON Schema for the full v2 data
- [`prices/new_data/v2/data_slim.json`](prices/new_data/v2/data_slim.json) - compact v2 pricing data with free models and long metadata removed
- [`prices/new_data/v2/data_slim.schema.json`](prices/new_data/v2/data_slim.schema.json) - JSON Schema for the slim v2 data

Each entry in `units` is keyed by the usage name. Its `price_key` defaults to that name. The `per` field
gives the number of usage units covered by one price, and `dimensions` describes how units overlap.
The published schemas allow new unit names. The build checks price keys and extractor destinations
against [the registry](prices/units.yml).

**Unknown units can affect estimates.** Both feeds include new rates and extractor mappings. Clients
using bundled definitions can skip unfamiliar keys. A missed charge can make the total too low, while
a missed discount can make it too high. An unknown rate can warn when its price table is selected,
even with zero usage for that unit. Python and JavaScript can warn about an unfamiliar extractor
destination on each refresh, even for providers you never use. Go and Rust report it when the
affected extractor runs. Check custom keys for typos. For a newly published unit, upgrade to a
package that includes it or, once your client supports v3, refresh from v3.

The v1 files below are **frozen**. They remain available so released clients keep working, but they no
longer receive provider, model or price updates.

- [`prices/data.json`](prices/data.json) - frozen v1-compatible provider and model pricing data
- [`prices/data.schema.json`](prices/data.schema.json) - JSON Schema published alongside frozen v1 `data.json`
- [`prices/data_slim.json`](prices/data_slim.json) - frozen slim v1-compatible data with long fields and free models removed
- [`prices/data_slim.schema.json`](prices/data_slim.schema.json) - JSON Schema published alongside frozen v1 `data_slim.json`

Feel free to download these files and use them as you wish. We would be grateful if you would reference this
project wherever you use it and [contribute](#contributing) back to the project if you find any errors.

### API

Coming soon...

<h2 id="warning">⚠️ Warning: these prices will not be 100% accurate</h2>

This project is a best effort from Pydantic and the community to provide an indicative
estimate of the price you might pay for calling an LLM.

The price data cannot be exactly correct because model providers do not provide exact price information for their APIs
in a format which can be reliably processed.

If you get a bill you weren't expecting, don't blame us!

If you're a lawyer, please read the [LICENSE](https://github.com/pydantic/genai-prices/blob/main/LICENSE) under which this project is developed, hosted and distributed.

If you're a developer, please [contribute](#contributing) to fix any missing or incorrect prices you find.

## Contributing

We welcome contributions from the community and especially model/inference providers!

**If you're a model provider:** it would be amazing if you would serve a JSON file or API endpoint with
pricing information which we could pull from. You would be the first AFAIK, and I think it would
dramatically improve the experience for developers using your API!

Otherwise, to contribute:

- See [`prices/README.md`](prices) for instructions on how to contribute to the price data.
- See [`benchmarks/README.md`](benchmarks) for the pricing performance benchmark workflow.
- Feel free to submit pull requests or issues about the Python and JS packages.
- If you need a library for another language, please create an issue, we'd be happy to discuss building it, hosting it here,
  or helping you maintain it elsewhere.

## Part of the Pydantic Stack

The Pydantic Stack is everything you need to ship production-grade AI agents:

- [Pydantic AI](https://pydantic.dev/pydantic-ai?utm_source=github&utm_medium=readme&utm_campaign=genai-prices) - Type-safe agent framework
- [Pydantic Logfire](https://pydantic.dev/logfire?utm_source=github&utm_medium=readme&utm_campaign=genai-prices) - AI-first, full-stack observability
- [Logfire AI Gateway](https://pydantic.dev/ai-gateway?utm_source=github&utm_medium=readme&utm_campaign=genai-prices) - Unified LLM proxy

## Thanks

This project would not be possible without the following existing data sources:

- [Helicone](https://github.com/Helicone/helicone/tree/main/packages/cost)
- [Open Router](https://openrouter.ai/docs/api/api-reference/models/get-models)
- [LiteLLM](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json)
- Simon Willison's [llm-prices](https://github.com/simonw/llm-prices/pull/7)

While none of these sources had exactly what we needed (hence creating this project), they (especially helicone) were used to populate some of the initial price database, and we continue to pull price updates from them.

Thanks to all those projects!
