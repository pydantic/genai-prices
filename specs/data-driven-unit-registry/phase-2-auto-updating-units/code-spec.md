# Phase 2: Auto-Updating Units — Code Spec

**Use the [revised Phase 2 spec](spec.md) for new work.**
The [previous architecture](https://github.com/pydantic/genai-prices/blob/8f39cc22dc8d56555a66c8f18c073cfea8b526a8/specs/data-driven-unit-registry/phase-2-auto-updating-units/code-spec.md) assumed a v2 freeze, cross-version comparisons and a new provider compatibility layer. Those assumptions no longer apply. Choose implementation details within each publication or client PR.

**Extend the existing data paths.** _(implements "Generate both feeds from the same provider array", "Use the providers and registry", "Preserve existing validation")_
The following are starting points for the changes described in the prose spec.

- [Publication](../../../prices/src/prices/build.py) builds the authoring schema and writes full and slim v2. Separate the dynamic wire schemas from the authoring vocabulary here. The [v2 schema check](../../../prices/src/prices/schema_compatibility.py) guards unrelated contract changes.
- [Python fetch](../../../packages/python/genai_prices/update_prices.py) decodes the response into a snapshot. [Snapshot installation](../../../packages/python/genai_prices/data_snapshot.py) is where fetched data becomes active.
- [JavaScript updates](../../../packages/js/src/api.ts) route the storage factory's data through `setProviderData` and `activateProviderData`.
- [Go](../../../packages/go/calculator.go) and [Rust](../../../packages/rust/src/calculator.rs) construct calculators from caller-supplied JSON. Each calculator owns the registry it uses.
