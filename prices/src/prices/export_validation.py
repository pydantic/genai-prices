from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from itertools import combinations
from typing import Any, cast

from genai_prices.units import UnitDef, UnitRegistry

from .prices_types import Provider

_PUBLIC_KEY_PATTERN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
# Usage, price, and dimension keys cross all three runtimes, so keep one shared blacklist.
_RESERVED_PUBLIC_KEYS = frozenset(
    {
        *keyword.kwlist,
        '__proto__',
        'arguments',
        'await',
        'break',
        'case',
        'catch',
        'chan',
        'class',
        'const',
        'constructor',
        'continue',
        'debugger',
        'default',
        'defer',
        'delete',
        'do',
        'else',
        'enum',
        'eval',
        'export',
        'extends',
        'false',
        'fallthrough',
        'finally',
        'for',
        'function',
        'func',
        'go',
        'goto',
        'if',
        'implements',
        'import',
        'in',
        'instanceof',
        'interface',
        'key',  # The Go generator would emit UsageKey, which is the public key type.
        'let',
        'map',
        'new',
        'null',
        'package',
        'private',
        'prototype',
        'protected',
        'public',
        'range',
        'return',
        'select',
        'static',
        'struct',
        'super',
        'switch',
        'this',
        'throw',
        'true',
        'try',
        'type',
        'typeof',
        'var',
        'void',
        'while',
        'with',
        'yield',
    }
)


def validate_units(raw_units: Mapping[str, Mapping[str, Any]]) -> UnitRegistry:
    """Validate publishable flat unit data and return the indexed registry."""
    # This validates the current registry only. Cross-release compatibility of
    # source unit data is a maintainer responsibility, not a build-time diff check.
    price_keys: set[str] = set()
    per_by_family: dict[str, int] = {}
    dimension_sets: dict[frozenset[tuple[str, str]], str] = {}
    dimension_requirements_by_usage_key: dict[str, dict[str, dict[str, str]]] = {}

    for usage_key, raw_unit in raw_units.items():
        _validate_public_key('usage', usage_key)

        price_key = cast(str, raw_unit.get('price_key', usage_key))
        _validate_public_key('price', price_key)
        if price_key in price_keys:
            raise ValueError(f'Duplicate unit price key: {price_key}')
        price_keys.add(price_key)

        if 'per' not in raw_unit:
            raise ValueError(f'Missing per for unit {usage_key}')
        per = raw_unit['per']
        if isinstance(per, bool) or not isinstance(per, int) or per <= 0:
            raise ValueError(f'Invalid per for unit {usage_key}: expected a positive integer, got {per!r}')

        dimensions: dict[str, str] = {}
        for dimension_key, dimension_value in cast(Mapping[object, object], raw_unit.get('dimensions', {})).items():
            if not isinstance(dimension_key, str):
                raise ValueError(f'Invalid unit dimension key: {dimension_key!r} is not a public identifier')
            _validate_public_key('dimension', dimension_key)
            if not isinstance(dimension_value, str):
                raise ValueError(
                    f'Invalid dimension {dimension_key} for unit {usage_key}: expected a string, got {dimension_value!r}'
                )
            dimensions[dimension_key] = dimension_value
        family_value = dimensions.get('family')
        if family_value is None:
            raise ValueError(f'Missing required family dimension for unit {usage_key}')

        dimension_requirements = _parse_dimension_requirements(usage_key, raw_unit.get('dimension_requirements', {}))
        _validate_dimension_requirements(usage_key, dimensions, dimension_requirements)
        dimension_requirements_by_usage_key[usage_key] = dimension_requirements

        existing_per = per_by_family.setdefault(family_value, per)
        if existing_per != per:
            raise ValueError(
                f'Inconsistent per for family dimension {family_value}: expected {existing_per}, got {per} on {usage_key}'
            )

        dimension_set = frozenset(dimensions.items())
        if existing_usage_key := dimension_sets.get(dimension_set):
            raise ValueError(f'Duplicate unit dimensions: {existing_usage_key} and {usage_key}')
        dimension_sets[dimension_set] = usage_key

    registry = UnitRegistry(raw_units)
    _validate_interval_closure(registry, dimension_requirements_by_usage_key)
    _validate_join_closedness(registry)
    return registry


def validate_export_payload(providers: list[Provider], units: Mapping[str, Mapping[str, Any]]) -> UnitRegistry:
    """Validate registry structure, provider model prices, and provider extractors before export."""
    from prices.package_data import (
        validate_provider_extractor_destinations,
        validate_provider_extractor_reasoning_coverage,
        validate_provider_model_prices,
    )

    registry = validate_units(units)
    validate_provider_model_prices(providers, registry)
    validate_provider_extractor_destinations(providers, registry)
    validate_provider_extractor_reasoning_coverage(providers)
    return registry


def _validate_public_key(kind: str, key: str) -> None:
    if not _PUBLIC_KEY_PATTERN.fullmatch(key):
        raise ValueError(f'Invalid unit {kind} key: {key!r} is not a public identifier')
    if key.startswith('_'):
        raise ValueError(f'Invalid unit {kind} key: {key!r} must not start with "_"')
    if key in _RESERVED_PUBLIC_KEYS:
        raise ValueError(f'Invalid unit {kind} key: {key!r} is reserved')


def _parse_dimension_requirements(usage_key: str, raw_requirements: Any) -> dict[str, dict[str, str]]:
    if not isinstance(raw_requirements, Mapping):
        raise ValueError(f'Invalid dimension_requirements for unit {usage_key}: expected a mapping')

    dimension_requirements: dict[str, dict[str, str]] = {}
    for conditional_key, raw_required_dimensions in cast(Mapping[object, object], raw_requirements).items():
        if not isinstance(conditional_key, str):
            raise ValueError(f'Invalid dimension_requirements for unit {usage_key}: trigger keys must be strings')
        if not isinstance(raw_required_dimensions, Mapping):
            raise ValueError(
                f'Invalid dimension_requirements for unit {usage_key}: '
                f'requirement for {conditional_key!r} must be a mapping'
            )

        required_dimensions: dict[str, str] = {}
        for dimension_key, dimension_value in cast(Mapping[object, object], raw_required_dimensions).items():
            if not isinstance(dimension_key, str) or not isinstance(dimension_value, str):
                raise ValueError(
                    f'Invalid dimension_requirements for unit {usage_key}: '
                    f'requirement for {conditional_key!r} must map string dimension keys to string values'
                )
            required_dimensions[dimension_key] = dimension_value
        dimension_requirements[conditional_key] = required_dimensions

    return dimension_requirements


def _validate_dimension_requirements(
    usage_key: str,
    dimensions: Mapping[str, str],
    dimension_requirements: Mapping[str, Mapping[str, str]],
) -> None:
    for conditional_key, required_dimensions in dimension_requirements.items():
        if conditional_key not in dimensions:
            raise ValueError(f'Dimension requirement trigger {conditional_key} is not a dimension of unit {usage_key}')
        if not required_dimensions.items() <= dimensions.items():
            missing = ', '.join(
                f'{key}={value}' for key, value in sorted(required_dimensions.items() - dimensions.items())
            )
            raise ValueError(f'Unsatisfied dimension requirement for unit {usage_key}: {missing}')


def _validate_interval_closure(
    registry: UnitRegistry,
    dimension_requirements_by_usage_key: Mapping[str, Mapping[str, Mapping[str, str]]],
) -> None:
    units_by_dimension = registry._units_by_dimension  # pyright: ignore[reportPrivateUsage]
    for ancestor in registry.units.values():
        for descendant in registry.units.values():
            if ancestor is descendant or not _is_dimension_subset(ancestor, descendant):
                continue

            added_dimensions = descendant.dimensions.items() - ancestor.dimensions.items()
            for size in range(1, len(added_dimensions)):
                for added_subset in combinations(added_dimensions, size):
                    required_dimensions = frozenset(ancestor.dimensions.items() | set(added_subset))
                    if not _requirements_are_satisfied_by(
                        dimension_requirements_by_usage_key[descendant.usage_key], dict(required_dimensions)
                    ):
                        continue
                    if required_dimensions in units_by_dimension:
                        continue

                    missing_dimensions = ', '.join(f'{key}={value}' for key, value in sorted(required_dimensions))
                    raise ValueError(
                        f'Missing intermediate unit dimensions between {ancestor.usage_key} and '
                        f'{descendant.usage_key}: {missing_dimensions}'
                    )


def _requirements_are_satisfied_by(
    dimension_requirements: Mapping[str, Mapping[str, str]], dimensions: Mapping[str, str]
) -> bool:
    return all(
        conditional_key not in dimensions or required_dimensions.items() <= dimensions.items()
        for conditional_key, required_dimensions in dimension_requirements.items()
    )


def _validate_join_closedness(registry: UnitRegistry) -> None:
    units_by_dimension = registry._units_by_dimension  # pyright: ignore[reportPrivateUsage]
    for a, b in combinations(registry.units.values(), 2):
        if not a.is_compatible_with(b):
            continue

        required_dimensions = frozenset(a.dimensions.items() | b.dimensions.items())
        if required_dimensions in units_by_dimension:
            continue

        missing_dimensions = ', '.join(f'{key}={value}' for key, value in sorted(required_dimensions))
        raise ValueError(f'Missing join unit dimensions between {a.usage_key} and {b.usage_key}: {missing_dimensions}')


def _is_dimension_subset(maybe_ancestor: UnitDef, unit: UnitDef) -> bool:
    return maybe_ancestor.dimensions.items() <= unit.dimensions.items()
