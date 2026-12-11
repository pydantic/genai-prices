from __future__ import annotations

import re
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import httpx2

from prices.prices_types import ClauseEquals, ClauseOr, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import package_dir

PRICING_URL = 'https://developers.cloudflare.com/workers-ai/platform/pricing/index.md'
MIN_MODEL_COUNT = 40
# One rate of a token-priced row, such as `$0.100 per M input tokens (promo until Dec 1, 2026; then $0.240)`.
RATE_CLAUSE = re.compile(
    r'\$(?P<price>[0-9]+(?:\.[0-9]+)?) per M (?P<unit>cached input|input|output) tokens'
    r'(?: \(promo until (?P<promo_end>[A-Za-z]+ [0-9]{1,2}, [0-9]{4}); then \$(?P<after>[0-9]+(?:\.[0-9]+)?)\))?'
)
# The page separates a row's rates with `<br>`; a padded table separates them with two or more spaces.
RATE_SEPARATOR = re.compile(r'\s*<br\s*/?>\s*|\s{2,}')
# Cloudflare's native decision APIs return the short selector in `result.model`.
# https://developers.cloudflare.com/workers-ai/models/clairic/


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    sections = re.findall(
        r'^## (?:LLM|Embeddings|Other) model pricing\s*$\n(.*?)(?=^## |\Z)', markdown, flags=re.MULTILINE | re.DOTALL
    )
    today = date.today()
    models: list[ModelInfo] = []
    model_ids: set[str] = set()
    duplicates: set[str] = set()
    unreadable: set[str] = set()
    for section in sections:
        for line in section.splitlines():
            if not line.startswith('| @cf/'):
                continue
            with skipping_unreadable_row('Cloudflare', unreadable) as source_row:
                cells = line.split('|')
                model_id = cells[1].strip()
                source_row.model_ids.add(model_id)
                # Rows priced per image, audio minute or character are not priced in tokens.
                if 'token' not in cells[2]:
                    continue
                rates = _parse_token_rates(cells[2], today)
                if model_id in model_ids:
                    duplicates.add(model_id)
                    continue
                model_ids.add(model_id)
                models.append(
                    ModelInfo(
                        id=model_id,
                        name=model_id.rsplit('/', 1)[-1],
                        match=ClauseOr.model_validate(
                            {'or': [{'equals': model_id}, {'equals': model_id.rsplit('/', 1)[-1]}]}
                        )
                        if model_id.startswith('@cf/cloudflare/')
                        else ClauseEquals(equals=model_id),
                        prices=ModelPrice(
                            input_mtok=rates.get('input'),
                            cache_read_mtok=rates.get('cached input'),
                            output_mtok=rates.get('output'),
                        ),
                        prices_checked=today,
                    )
                )
    for model_id in sorted(duplicates):
        report_manual_update(
            f'Cloudflare: kept {model_id} unchanged, the pricing page lists it more than once; update it by hand'
        )
    # A model with an unreadable row keeps its prices, rather than taking them from its other row.
    return [model for model in models if model.id not in duplicates | unreadable]


def _parse_token_rates(cell: str, today: date) -> dict[str, Decimal]:
    """Read every rate of a token-priced cell; any text that is not a rate makes the row unreadable."""
    rates: dict[str, Decimal] = {}
    for clause in filter(None, RATE_SEPARATOR.split(cell.strip())):
        rate = RATE_CLAUSE.fullmatch(clause)
        if rate is None:
            raise UnreadableRowError(f'Unreadable Cloudflare rate: {clause!r}')
        if rate['unit'] in rates:
            raise UnreadableRowError(f'Cloudflare lists {rate["unit"]} tokens more than once: {cell.strip()!r}')
        promo_ended = rate['promo_end'] is not None and today >= _parse_promo_end(rate['promo_end'])
        rates[rate['unit']] = Decimal(rate['after'] if promo_ended else rate['price'])
    return rates


def _parse_promo_end(value: str) -> date:
    for date_format in ('%b %d, %Y', '%B %d, %Y'):
        with suppress(ValueError):
            return datetime.strptime(value, date_format).date()
    raise UnreadableRowError(f'Unreadable Cloudflare promotion end date: {value!r}')


def update_cloudflare_provider(provider_yaml: ProviderYaml, models: list[ModelInfo]) -> tuple[int, int]:
    return provider_yaml.upsert_models(models, source='Cloudflare pricing', min_count=MIN_MODEL_COUNT)


def main(provider_path: Path | None = None) -> None:
    response = httpx2.get(PRICING_URL, timeout=30.0, follow_redirects=True)
    response.raise_for_status()
    models = parse_pricing_markdown(response.text)
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/cloudflare.yml')
    models_added, models_updated = update_cloudflare_provider(provider_yaml, models)
    print(f'Cloudflare prices updated: {models_added} added, {models_updated} updated')


def get_cloudflare_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Cloudflare Workers AI prices."""
    main()


if __name__ == '__main__':
    main()
