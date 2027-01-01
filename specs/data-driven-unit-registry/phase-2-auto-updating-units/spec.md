# Phase 2: Auto-Updating Units

**Code-level architecture is in [code-spec](code-spec.md).**

**Changes: an installed client can learn a new billable unit from a data update.**
A provider can start reporting a quantity that the package did not ship with. After a refresh, the client can extract that quantity and calculate its cost without a package upgrade. The unit must be expressible with the [existing registry and pricing rules](../spec.md).

**Keep model and price updates flowing to clients that read v2.**
This supersedes the earlier plan to freeze v2 when v3 launches. Freezing it would cut off even ordinary price corrections. The [Phase 1](../phase-1-static-unit-registry-release/spec.md) restriction on adding new unit names to v2 ends when we publish the definitions in v3.

**Publish full and slim v3 files containing both unit definitions and providers.** _(from "Changes: an installed client can learn a new billable unit")_
Write `data.json` and `data_slim.json` under `prices/new_data/v3/`. Each object has required `units` and `providers` members. Both files carry the complete runtime registry. One download gives the client everything it needs to interpret the prices and extractor destinations in that revision.

**Use the runtime projection of `prices/units.yml` for `units`.** _(from "Publish full and slim v3 files")_
Key the object by usage name. Each value gives the positive integer divisor `per`, a string-to-string `dimensions` map including `family`, and an optional `price_key` that defaults to the usage name. Omit authoring metadata such as `dimension_requirements`. For example, a unit priced per thousand events could appear as follows.

```json
{
  "remote_events": {
    "per": 1000,
    "dimensions": { "family": "remote_events" },
    "price_key": "remote_events_kcount"
  }
}
```

**Maintainers check that new units preserve the meaning of existing units.** _(from "Changes: an installed client can learn a new billable unit", "Use the runtime projection")_
Add units without removing or repurposing published names. Preserve existing usage keys, price keys, divisors and dimensions. Check whether a new unit would change how existing prices work. For example, adding an ancestor can invalidate a custom price table that now lacks a required rate. This is a review convention. It requires no automated comparison with past revisions.

**Generate both feeds from the same provider array in the same build.** _(from "Keep model and price updates flowing", "Publish full and slim v3 files")_
For each of `data.json` and `data_slim.json`, the v2 array equals the corresponding v3 `providers` array. Apply the Phase 1 slim projection to providers in both versions. Include new price keys and extractor destinations wherever they occur, even when older clients lack the corresponding definitions. Filtering them would require a second representation and could hide missing charges by suppressing warnings. Only v3 carries the definitions.

**Document when older clients may warn and misestimate cost.** _(from "Generate both feeds from the same provider array")_
Explain that a definition alone is invisible to v2 readers. An unrecognized rate can trigger a warning when its price table is selected, even if the request reports zero usage for that unit. An unrecognized extractor destination can warn on every refresh in Python and JavaScript, even for an unrelated provider. Go and Rust report it when the affected extractor runs. Skipping a charge can make the estimate too low. Missing a discounted breakdown can leave usage at the higher aggregate rate. Already installed clients may only name the unsupported key, so document how to upgrade and load v3.

**Make existing unknown-unit warnings actionable in each package as it adopts v3.** _(from "Generate both feeds from the same provider array")_
For unknown usage keys, price keys and extractor destinations, name the keys, say what the client skips and explain that affected cost estimates may be incomplete or inaccurate. Suggest checking the spelling for custom data, refreshing from a v3 feed for newer units and upgrading the package if needed. An extractor warning during refresh should make clear that only calculations relying on that mapping are at risk.

For example, "Ignoring unknown price key `remote_events_kcount`. The estimated cost may be incomplete. Check the key or refresh the v3 pricing data. If the unit is still unsupported, try upgrading the package."

**Describe unit names as strings in the published JSON schemas.** _(from "Generate both feeds from the same provider array", "Use the runtime projection")_
Generate `v3/data.schema.json` and `v3/data_slim.schema.json` alongside both v2 schemas. Describe the v3 unit map and its value shape. In all four schemas, allow dynamic price keys with the supported rate shapes and string extractor destinations. A new usage name should require no schema edit. Adapt the v2 schema compatibility check narrowly for this change. Verify the generated full and slim payloads against their respective schemas.

**Read the payload shape independently of its URL.** _(from "Publish full and slim v3 files", "Keep model and price updates flowing")_
Accept a provider array directly or take the providers from a v3 object. Arrays from legacy URLs and saved files contain no unit definitions. A client that reads only arrays uses its bundled units.

**Use the providers and registry from a successful v3 update together.** _(from "Publish full and slim v3 files", "Read the payload shape independently")_
Prepare both before replacing working data. Recognize the downloaded names in usage, extraction and pricing, including when checking extractor destinations. If decoding or registry construction fails, leave the last usable data in place.

**Clients may trust published unit definitions.** _(from "Use the runtime projection", "Use the providers and registry")_
Use the existing failure path for errors that surface while decoding the payload or building the registry. Clients need no additional runtime checks or assertions to repeat the publisher's validation.

**Python and JavaScript activate the pair through their existing update paths.** _(from "Use the providers and registry")_
In Python, `UpdatePrices.fetch()` carries the registry with the snapshot. The downloaded units become active when the updater or caller installs it with `set_custom_snapshot(snapshot)`. Clearing the custom snapshot restores bundled providers and units. In JavaScript, the storage factory's `setProviderData` accepts either shape directly or through a promise. Existing update ordering applies to the whole pair. A superseded download cannot replace either part. `waitForUpdate()` continues to return the active providers on success.

**Preserve the whole download when caching or customizing JavaScript prices.** _(from "Python and JavaScript activate the pair")_
Show how to modify the provider list inside a v3 object while keeping its units. The Node and browser examples cache the original download. The CLI accepts both shapes for `list` and `calc` with `--auto-update`. Ship this support with the existing `/v1/prices` URL (v2 array format) before changing the factory's default. Document the shape change for callers that inspect the response themselves.

**Go and Rust bind the pair to the calculator constructed from the supplied JSON.** _(from "Use the providers and registry")_
Callers pass either shape to `NewCalculatorFromJSON` or `Calculator::from_json` and choose when to replace their calculator.

**Each Go or Rust calculator interprets its input independently.** _(from "Go and Rust bind the pair", "Read the payload shape independently")_
An array always uses the package's bundled units. A v3 object supplies the entire registry for that calculator. Constructing or dropping a calculator must leave every other calculator usable with its own definitions. The caller can discard the JSON bytes after construction. In Rust, dropping the last owner frees the downloaded registry.

**Rust must handle more units than the crate shipped.** _(from "Changes: an installed client can learn", "Each Go or Rust calculator")_
Use the calculator's registry for price validation, including standard prices at load time and effective prices after applying variants. Both `extract_usage` and `extract_provider_usage` recognize downloaded destinations. The same names work through `Usage::insert` with string keys. Document how to use the same calculator for extraction and pricing, including `ExtractedUsage::price_request()`.

**Go must recognize downloaded units throughout extraction and pricing.** _(from "Each Go or Rust calculator", "Use the runtime projection")_
Use the calculator's registry to validate direct and conditional prices at load time and effective prices after applying variants. A downloaded reportable unit works both as an extractor destination and as a `UsageKey` supplied directly in `Usage`. Pricing supplies `requests` itself. Show how to pass the usage, model and provider from `calculator.ExtractUsage` to `calculator.Calculate` on the same calculator.

**Prove each package can extract and price a unit absent from its bundle.** _(from "Use the providers and registry", "Use the runtime projection")_
Use a synthetic v3 fixture with the unit above, a mapping to `remote_events` and a rate of $2 per thousand. Through the package's normal loading and calculation APIs, 500 events must cost $1 without an unknown-unit warning. After a failed replacement, the same calculation must still work. This needs no new production unit.

**Test Go and Rust with a registry larger than the bundle.** _(from "Go must recognize downloaded units", "Rust must handle more units", "Prove each package")_
Extend the published unit map with `remote_events` for the $1 example. Also check a matching variant at $3 per thousand ($1.50 for 500) and a manually supplied count. Load the same providers as a v2 array alongside it. That calculator must still warn and skip the unknown mapping and rate. Recheck the v3 price after loading the array and after a malformed v3 load fails with `ErrInvalidData` in Go or `ErrorKind::InvalidData` in Rust.

**Verify Go checks price coverage against downloaded units.** _(from "Go must recognize downloaded units", "Use the runtime projection")_
Use a downloaded parent and child with omitted `price_key` fields so their usage names serve as price keys. A rate for the child alone must fail with `ErrInvalidData` at construction for both direct and conditional price tables. If a variant introduces that child rate into an otherwise valid table without the parent, loading succeeds and selecting the variant fails with `ErrInvalidData`.

**Ship publication and client support in independently reviewable PRs.**
Publish the feeds, schemas and user guidance first, so the data can be checked before any package depends on it. Start client support with Python, then bring JavaScript, Rust and Go to parity one package at a time.

**Temporarily let Python opt into reading just the providers from v3.** _(from "Ship publication and client support", "Use the providers and registry")_
This exception to paired activation isolates the small format change for review. In the first Python PR, accept an array directly or unwrap `providers` and ignore `units` when given an explicit v3 URL. The next Python PR ends the exception by activating downloaded definitions.

**Ship Go and Rust decoding before changing their URL constants.** _(from "Ship publication and client support", "Read the payload shape independently")_
Callers download the bytes. Keep Go's `RemoteDataURL` and Rust's `REMOTE_DATA_URL` pointing to `/v1/prices` (v2 array) while adding v3 support. Document opting into a trusted full or slim v3 file, including how to append providers while retaining `units`. Switch both constants with the Python and JavaScript defaults once the hosted v3 route is live. Call out the shape change for callers that inspect the JSON.

**Switch each automatic updater to v3 only once it can activate units and a v3 URL is available.** _(from "Ship publication and client support", "Use the providers and registry", "Keep model and price updates flowing")_
Give the wrapper its own URL so installed clients that expect an array keep receiving one.

All four packages shipped support for both formats in [0.4.0](https://github.com/pydantic/genai-prices/releases/tag/v0.4.0). Point their download URLs at `https://genai-prices.pydantic.dev/v2/prices` for the full v3 object. Keep `https://genai-prices.pydantic.dev/v1/prices` serving v2 arrays for installed clients and callers that need the original shape. Downloads remain opt-in.

Before switching, check both hosted responses and confirm the new feed includes providers and unit definitions. Pin the expected URL in each package's tests without requiring network access in CI.

---

**Scope exclusions: limit the change to distributing and using unit definitions.**
Defer new provider syntax, general handling of unknown fields, extra provider validation and new warning triggers. Building a usable registry needs no comparison with previous downloads or historical Git revisions. This work adds no updater lifecycle, locking, persistent customization or caching features.

**Python extractors check the active registry each time they extract usage.** _(from "Use the providers and registry")_
Keep construction-time warnings based on the supplied registry or, if absent, the active one. An extractor customized before installation can use a newly recognized destination once the snapshot is installed. Skip destinations the active registry does not support before reading their paths, even for required mappings.

**Leave calculations on uninstalled Python snapshots unspecified.** _(from "Scope exclusions: limit the change")_
This includes whether a custom price created before installation can later use a unit known only to that snapshot.

**Leave registry selection unspecified for an array update after v3 in Python and JavaScript.** _(from "Scope exclusions: limit the change", "Read the payload shape independently", "Use the providers and registry")_
The array must load, but the client may use bundled or previously downloaded units, whichever is simpler. This discretion applies only to arrays. Every successful v3 activation installs its own pair.

---

**Unchanged behavior: the same units, providers and usage produce the same prices.**
Check the bundled data against equivalent v2 and v3 inputs. Bundled calculation remains available offline.

**Keep existing publisher checks and YAML authoring assistance.** _(from "Describe unit names as strings")_
The authoring schema still lists the actual choices from the registry. The build still rejects unknown price keys and extractor destinations even though the wire schemas accept strings.

**Preserve existing validation, warning and update behavior outside the unit change.**
Keep existing runtime checks intact, including those in the registry and pricing code. Reuse each package's provider decoder, error handling and update lifecycle.

**Keep existing Python snapshot customization working.**
Callers can still modify a fetched snapshot using bundled units before installing it. Fetching alone leaves the active data untouched.
A manually constructed Python snapshot captures the units active when it is created. Installing it later restores those units even if another update has run in the meantime.

**Preserve the Go API and immutable calculators.**
`NewCalculator` and the package functions `ExtractUsage` and `Calculate` continue to use bundled data. Keep the generated usage constants and string-based `UsageKey` type. A failed `NewCalculatorFromJSON` returns a nil calculator and an error matching `errors.Is(err, ErrInvalidData)`.

**Preserve the Rust API and the allocation budget for bundled pricing.**
Keep calculators immutable and `Send + Sync`. Both payload shapes must work with and without the `bundled` feature, which controls embedded providers and convenience functions. The free functions continue to use bundled data. Keep the generated `UsageKey` constants, string serialization and existing allocation counts in [the bundled pricing tests](../../../packages/rust/tests/allocations.rs). Larger registries may require additional storage.

**Keep v1 frozen at its existing URLs.**
