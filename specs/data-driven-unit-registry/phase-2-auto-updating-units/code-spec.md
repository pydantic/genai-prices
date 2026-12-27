# Phase 2: Auto-Updating Units — Code Spec

**This implements the [Phase 2 prose spec](spec.md), the primary source of truth.**
The [previous architecture](https://github.com/pydantic/genai-prices/blob/8f39cc22dc8d56555a66c8f18c073cfea8b526a8/specs/data-driven-unit-registry/phase-2-auto-updating-units/code-spec.md) assumed a v2 freeze, cross-version comparisons and a new provider compatibility layer. Those assumptions no longer apply. Choose implementation details within each publication or client PR.

**Extend the existing data paths.** _(implements "Generate both feeds from the same provider array", "Use the providers and registry", "Preserve existing validation")_
The following are starting points for the changes described in the prose spec.

- [Publication](../../../prices/src/prices/build.py) builds the authoring schema and writes full and slim v2 and v3 using a shared provider projection for each size. The [v2 schema check](../../../prices/src/prices/schema_compatibility.py) guards unrelated contract changes.
- [Python fetch](../../../packages/python/genai_prices/update_prices.py) decodes the response into a snapshot. [Snapshot installation](../../../packages/python/genai_prices/data_snapshot.py) is where fetched data becomes active.
- [JavaScript updates](../../../packages/js/src/api.ts) route the storage factory's data through `setProviderData` and `activateProviderData`.
- [Go](../../../packages/go/calculator.go) and [Rust](../../../packages/rust/src/calculator.rs) construct calculators from caller-supplied JSON. Each calculator owns the registry it uses.

**Prepare Rust's registry for runtime-sized data.** _(implements "Each Go or Rust calculator", "Rust must handle more units", "Preserve the Rust API")_
Start in [units.rs](../../../packages/rust/src/units.rs) while the bundled definitions are still the only input. The generated `UnitDef` borrows static strings. Build the same immutable runtime indexes from generated or owned definitions, with unit IDs local to the registry. Sort dimensions by name before indexing joins. [UsageKey](../../../packages/rust/src/usage.rs) can already own an unfamiliar string. Its lookup of bundled strings saves allocations and says nothing about which keys a calculator recognizes.

Use the registry length for ancestor and join tables, iteration orders and validation loops. Audit the temporary buffers too. These include `PriceSet`, positive usage IDs, leaf values and the variant override flags in [Calculator::resolve_prices](../../../packages/rust/src/calculator.rs). One option is to keep inline storage up to the generated `UNIT_COUNT` and use heap storage above it. Only per-request buffers need this optimization.

**Select the Rust registry before decoding providers.** _(implements "Each Go or Rust calculator", "Rust must handle more units", "Clients may trust published unit definitions")_
In [decode.rs](../../../packages/rust/src/decode.rs), parse the JSON once. For an array, reuse the bundled registry. For an object, require the unit map and provider array and construct the registry from the map. Pass the selected registry to `decode_provider_array` in both cases. It already checks direct and conditional prices during loading. Store that same registry on the calculator so variant checks, extraction and pricing agree. Keep the current `InvalidData` path for decoding failures.

**Exercise the Rust reader through the public API.** _(implements "Test Go and Rust with a registry larger", "Make existing unknown-unit warnings", "Unchanged behavior: the same units", "Ship Go and Rust decoding")_
Use an integration test that runs with default features and with `--no-default-features`. Compare full and slim v3 files with their respective v2 arrays on a shared paid model at a fixed timestamp. Use the larger synthetic registry to distinguish downloaded units from bundled ones. Check the [extraction](../../../packages/rust/src/extract.rs) and pricing warning lists on the v2 calculator and the absence of those warnings on the v3 calculator. Update the [README](../../../packages/rust/README.md) and API docs with the opt-in path before switching the [URL constant](../../../packages/rust/src/lib.rs) separately.

**Decode both Go payloads into the existing calculator.** _(implements "Go and Rust bind the pair", "Each Go or Rust calculator", "Use the runtime projection", "Clients may trust published unit definitions", "Preserve the Go API")_
In [calculator.go](../../../packages/go/calculator.go), let `NewCalculatorFromJSON(data []byte) (*Calculator, error)` select the shape from the first non-whitespace byte. Decode an array directly into `[]provider` and pair it with `bundledUnits`. For an object, decode both members together with `encoding/json` using private types.

```go
type pricingData struct {
    Providers []provider                  `json:"providers"`
    Units     map[UsageKey]downloadedUnit `json:"units"`
}

type downloadedUnit struct {
    Per        uint64            `json:"per"`
    Dimensions map[string]string `json:"dimensions"`
    PriceKey   string            `json:"price_key"`
}
```

Use the same conversion from a non-nil `[]provider` to `Calculator.providers` for the array and `pricingData.Providers`. Require a non-nil unit map on the object. Convert `pricingData.Units` to a fresh `map[UsageKey]unitDef` for [newUnitRegistry](../../../packages/go/units.go). It takes each usage name from the map key. Default `PriceKey` to that name. Reject nil `Dimensions` and zero `Per` before copying the dimensions and converting the divisor to `float64`. Route decoding and validation failures through `ErrInvalidData`. Leave checks across definitions to the publisher.

**Use the selected Go registry for every operation on the calculator.** _(implements "Go must recognize downloaded units", "Preserve existing validation", "Make existing unknown-unit warnings")_
Pass the selected definitions to `newUnitRegistry` and set `Calculator.registry` before calling `Calculator.validate`. The existing maps already accommodate new keys. [Extraction](../../../packages/go/extract.go), [pricing](../../../packages/go/price.go) and validation of standard and resolved prices already consult that registry. Update the unsupported destination message in `Calculator.ExtractUsage` and the usage and price messages in [calculationWarnings](../../../packages/go/types.go).

**Verify and document opting into v3 in Go.** _(implements "Test Go and Rust with a registry larger", "Unchanged behavior: the same units", "Ship Go and Rust decoding", "Verify Go checks price coverage")_
Exercise the public API alongside [api_test.go](../../../packages/go/api_test.go). Compare full and slim v3 with their v2 counterparts and bundled pricing on a shared paid model at `pricesAsOf`. Use `errors.Is` to check missing ancestor errors at load time and after variant selection.

Run the shared larger-registry example with extracted and manual `Usage`, including a matching `PriceContext` variant. Check the keys and advice in v2 warnings and the absence of those warnings on v3. Recheck the v3 price after loading the array and after a failed v3 construction.

Update the [Go README](../../../packages/go/README.md) and constructor docs to show how to load a trusted v3 download with `NewCalculatorFromJSON`, use the calculator for extraction and pricing and inspect both warning lists. When appending custom providers, retain `units` and serialize the whole object. Keep [RemoteDataURL](../../../packages/go/types.go) on v2 for this change.
