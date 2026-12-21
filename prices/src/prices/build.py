from __future__ import annotations

import copy
import difflib
import gzip
import io
from collections.abc import Mapping
from decimal import Decimal
from operator import attrgetter
from pathlib import Path
from typing import Annotated, Any, NotRequired, TypeVar, cast

import pydantic_core
import ruamel.yaml
from pydantic import ConfigDict, Field, PositiveInt, TypeAdapter, ValidationError, with_config
from pydantic.main import IncEx
from typing_extensions import TypedDict

from genai_prices.units import UnitDef
from prices.export_validation import validate_export_payload, validate_units
from prices.prices_types import Provider, providers_schema
from prices.utils import package_dir, pretty_size, root_dir, simplify_json_schema


def decimal_constructor(loader: ruamel.yaml.SafeLoader, node: ruamel.yaml.ScalarNode) -> Decimal:
    s = cast(str, loader.construct_scalar(node))  # pyright: ignore[reportUnknownMemberType]
    return Decimal(s)


yaml = ruamel.yaml.YAML(typ='safe')
yaml.constructor.add_constructor('tag:yaml.org,2002:float', decimal_constructor)  # pyright: ignore[reportUnknownMemberType]


def load_units() -> dict[str, Any]:
    with (package_dir / 'units.yml').open() as f:
        units = cast(dict[str, Any], yaml.load(f))  # pyright: ignore[reportUnknownMemberType]

    return units


@with_config(ConfigDict(extra='forbid'))
class RuntimeUnit(TypedDict):
    per: PositiveInt
    price_key: NotRequired[str]
    dimensions: Annotated[dict[str, str], Field(json_schema_extra={'required': ['family']})]


@with_config(ConfigDict(extra='forbid'))
class V3Data(TypedDict):
    units: dict[str, RuntimeUnit]
    providers: list[Provider]


def runtime_unit_data(units: Mapping[str, Mapping[str, Any]]) -> dict[str, RuntimeUnit]:
    runtime_units: dict[str, RuntimeUnit] = {}
    for usage_key, unit in units.items():
        runtime_unit = RuntimeUnit(
            per=unit['per'],
            price_key=unit.get('price_key', usage_key),
            dimensions=dict(cast(Mapping[str, str], unit['dimensions'])),
        )
        if runtime_unit.get('price_key') == usage_key:
            del runtime_unit['price_key']
        runtime_units[usage_key] = runtime_unit

    return runtime_units


def build():
    """Validate the publication inputs and build the authoring schema and both live feeds."""
    units = load_units()
    providers: list[Provider] = []

    providers_dir = package_dir / 'providers'
    for file in providers_dir.iterdir():
        if file.suffix not in ('.yml', '.yaml'):
            continue

        with file.open('rb') as f:
            data = cast(Any, yaml.load(f))  # pyright: ignore[reportUnknownMemberType]

        try:
            provider = Provider.model_validate_json(pydantic_core.to_json(data), strict=True)
        except ValidationError as e:
            raise ValueError(f'Error validating provider {file.name}:\n{e}') from e
        else:
            providers.append(provider)

    providers.sort(key=attrgetter('id'))
    prepare_providers_for_export(providers)
    validate_export_payload(providers, units)

    schema_json_path = package_dir / 'providers' / '.schema.json'
    schema_json_path.write_bytes(pydantic_core.to_json(_provider_yaml_schema(units), indent=2) + b'\n')
    print('Providers JSON schema written to', schema_json_path.relative_to(root_dir))
    data = V3Data(units=runtime_unit_data(units), providers=providers)
    write_prices(data)
    for provider in providers:
        provider.exclude_free()
    write_prices(data, slim=True)


def prepare_providers_for_export(providers: list[Provider]) -> None:
    """Resolve canonical links before dropping removed models, so a removed record can still pass on its metadata."""
    inherit_context_windows(providers)
    for provider in providers:
        provider.exclude_removed()


def inherit_context_windows(providers: list[Provider]) -> None:
    """Fill each model's missing context window from its canonical record."""
    models = {f'{provider.id}/{model.id}': model for provider in providers for model in provider.models}

    for provider in providers:
        for model in provider.models:
            if canonical_ref := model.canonical_model:
                canonical = models.get(canonical_ref)
                if canonical is None:
                    raise ValueError(
                        f'Model `{provider.id}/{model.id}` references unknown canonical model `{canonical_ref}`'
                    )
                if canonical.canonical_model is not None:
                    raise ValueError(f'Canonical model `{canonical_ref}` must not reference another canonical model')
                if model.context_window is None and canonical.context_window is not None:
                    model.context_window = canonical.context_window


def _provider_yaml_schema(raw_units: dict[str, Any]) -> dict[str, Any]:
    """Build the provider YAML authoring schema from validated unit registry data."""
    json_schema = simplify_json_schema(Provider.model_json_schema())
    return _add_unit_vocabulary_to_schema(json_schema, raw_units)


def _add_unit_vocabulary_to_schema(json_schema: dict[str, Any], raw_units: dict[str, Any]) -> dict[str, Any]:
    registry = validate_units(raw_units)

    model_price_schema = cast(dict[str, Any], json_schema['$defs']['ModelPrice'])
    model_price_properties = cast(dict[str, Any], model_price_schema['properties'])
    additional_price_schema = cast(dict[str, Any], model_price_schema['additionalProperties'])
    for unit in registry.units.values():
        model_price_properties.setdefault(unit.price_key, _unit_price_schema(unit, additional_price_schema))

    extractor_mapping_schema = cast(dict[str, Any], json_schema['$defs']['UsageExtractorMapping'])
    extractor_mapping_properties = cast(dict[str, Any], extractor_mapping_schema['properties'])
    dest_schema = cast(dict[str, Any], extractor_mapping_properties['dest'])
    dest_schema['enum'] = sorted(registry._reported_usage_keys)  # pyright: ignore[reportPrivateUsage]

    return json_schema


def _unit_price_schema(unit: UnitDef, additional_price_schema: dict[str, Any]) -> dict[str, Any]:
    schema = copy.deepcopy(additional_price_schema)
    schema['title'] = unit.price_key.replace('_', ' ').title()
    normalization = {1_000: 'thousand', 1_000_000: 'million'}.get(unit.per, f'{unit.per:,}')
    cache_ttl = unit.dimensions.get('cache_ttl')
    duration_price_unit = {60: ('minutes', 'minute'), 3_600: ('hours', 'hour')}.get(unit.per)
    if (
        duration_price_unit is not None
        and unit.usage_key.endswith('_seconds')
        and unit.price_key.endswith(f'_{duration_price_unit[0]}')
    ):
        normalization = ''
        usage_name = f'{unit.usage_key.removesuffix("_seconds").replace("_", " ")} {duration_price_unit[1]}'
    elif (
        unit.dimensions.get('token_type') == 'cache_write'
        and unit.dimensions.get('modality') is None
        and cache_ttl is not None
    ):
        ttl_description = {'5m': '5-minute', '1h': '1-hour'}.get(cache_ttl, cache_ttl)
        usage_name = f'tokens written to the cache with a {ttl_description} TTL'
    else:
        usage_name = unit.usage_key.replace('_', ' ')
    schema['description'] = f'price in USD per {" ".join(filter(None, (normalization, usage_name)))}'
    return schema


_Payload = TypeVar('_Payload')


def write_prices(data: V3Data, *, slim: bool = False) -> None:
    filename = 'data_slim.json' if slim else 'data.json'
    directory = package_dir / 'new_data'
    exclude: IncEx | None = None
    if slim:
        exclude = {
            '__all__': {
                'pricing_urls': True,
                'description': True,
                'price_comments': True,
                'models': {'__all__': {'name', 'description', 'price_comments'}},
            }
        }

    _write_feed(directory / 'v2' / filename, providers_schema, data['providers'], exclude)
    _write_feed(directory / 'v3' / filename, TypeAdapter(V3Data), data, {'providers': exclude} if exclude else None)


def _write_feed(path: Path, adapter: TypeAdapter[_Payload], data: _Payload, exclude: IncEx | None) -> None:
    print('')
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = simplify_json_schema(adapter.json_schema(mode='serialization'))
    if exclude:
        provider_properties = cast(dict[str, Any], schema['$defs']['Provider']['properties'])
        provider_properties.pop('pricing_urls')
        provider_properties.pop('description')
        provider_properties.pop('price_comments')
        model_properties = cast(dict[str, Any], schema['$defs']['ModelInfo']['properties'])
        model_properties.pop('name')
        model_properties.pop('description')
        model_properties.pop('price_comments')

    schema_path = path.with_suffix('.schema.json')
    schema_path.write_bytes(pydantic_core.to_json(schema, indent=2) + b'\n')
    print(f'Prices data JSON schema written to {schema_path.relative_to(root_dir)}')

    json_data = adapter.dump_json(data, by_alias=True, exclude_none=True, exclude=exclude) + b'\n'
    current_data = path.read_bytes() if path.exists() else None
    if json_data != current_data:
        if current_data is not None:
            diff = difflib.unified_diff(
                pretty_prices_json(current_data),
                pretty_prices_json(json_data),
                fromfile='current_prices',
                tofile='new_prices',
            )
            diff_str = ''.join(diff)
            if diff_str:
                print('Prices have the following changes:')
                print('=' * 80)
                print(diff_str)
                print('=' * 80)
            else:
                print('Prices have whitespace/dict ordering changes')

        path.write_bytes(json_data)
        action = 'updated'
    else:
        action = 'unchanged'

    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode='wb') as f:
        f.write(json_data)
    gz_len = len(buffer.getvalue())
    print(
        f'Prices data file {path.relative_to(root_dir)} {action} '
        f'({pretty_size(len(json_data))}, {pretty_size(gz_len)} gzipped)'
    )


def pretty_prices_json(compact_json: bytes) -> list[str]:
    return pydantic_core.to_json(pydantic_core.from_json(compact_json), indent=2).decode().splitlines(keepends=True)


if __name__ == '__main__':
    build()
