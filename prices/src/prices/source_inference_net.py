from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, cast

import httpx2

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, skipping_unreadable_row
from prices.utils import mtok, package_dir

MODELS_URL = 'https://api.inference.net/v1/models'
MIN_MODEL_COUNT = 30


def parse_models(models: list[dict[str, Any]]) -> list[ModelInfo]:
    model_infos: list[ModelInfo] = []
    seen_ids: set[str] = set()
    unreadable: set[str] = set()
    for model in models:
        model_id = str(model.get('id') or '').strip()
        with skipping_unreadable_row('Inference.net', unreadable) as row:
            if not model_id:
                raise UnreadableRowError('missing model id')
            row.model_ids.add(model_id)
            if model_id in seen_ids:
                raise UnreadableRowError(f'duplicate model id {model_id!r}')
            seen_ids.add(model_id)
            pricing = model.get('pricing')
            if not isinstance(pricing, dict):
                continue
            pricing_map = cast(dict[str, Any], pricing)
            prices = ModelPrice(
                input_mtok=_per_token_to_mtok(pricing_map.get('prompt'), model_id),
                cache_read_mtok=_per_token_to_mtok(pricing_map.get('input_cache_read'), model_id),
                output_mtok=_per_token_to_mtok(pricing_map.get('completion'), model_id),
            )
            if prices.input_mtok is None and prices.output_mtok is None:
                continue
            context_window = model.get('context_length')
            if not isinstance(context_window, int) or context_window <= 0:
                context_window = None
            model_infos.append(
                ModelInfo(
                    id=model_id,
                    match=ClauseEquals(equals=model_id),
                    context_window=context_window,
                    prices=prices,
                    prices_checked=date.today(),
                )
            )
    return [model for model in model_infos if model.id not in unreadable]


def main(provider_path: Path | None = None) -> None:
    response = httpx2.get(MODELS_URL, timeout=30.0, follow_redirects=True)
    response.raise_for_status()
    payload: object = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError('Inference.net /v1/models response is missing a data list')
    raw_data = cast(dict[str, Any], payload).get('data')
    if not isinstance(raw_data, list):
        raise RuntimeError('Inference.net /v1/models response is missing a data list')
    raw_items = cast(list[object], raw_data)
    if not all(isinstance(item, dict) for item in raw_items):
        raise RuntimeError('Inference.net /v1/models response contains a non-object catalog entry')
    models = parse_models([cast(dict[str, Any], item) for item in raw_items])
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/inference_net.yml')
    added, updated = provider_yaml.upsert_models(models, source='Inference.net', min_count=MIN_MODEL_COUNT)
    print(f'Inference.net prices updated: {added} added, {updated} updated')


def get_inference_net_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Inference.net prices."""
    main()


def _per_token_to_mtok(value: object, model_id: str) -> Decimal | None:
    if value is None or value == '':
        return None
    if not isinstance(value, int | float | str | Decimal) or isinstance(value, bool):
        raise UnreadableRowError(f'unsupported price value {value!r} for {model_id}')
    try:
        token_price = Decimal(str(value))
    except InvalidOperation as exc:
        raise UnreadableRowError(f'invalid decimal price {value!r} for {model_id}') from exc
    if token_price < 0:
        raise UnreadableRowError(f'negative price {value!r} for {model_id}')
    per_million = mtok(token_price)
    if per_million is None:
        return None
    normalized = per_million.normalize()
    if normalized == normalized.to_integral():
        return normalized.quantize(Decimal('1'))
    return normalized
