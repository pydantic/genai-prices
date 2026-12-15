from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from prices.prices_types import ClauseEquals, ClauseOr, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, markdown_tables, package_dir

PRICING_URL = 'https://docs.z.ai/guides/overview/pricing.md'
MIN_MODEL_COUNT = 10
TOKEN_TABLE_HEADER = ['Model', 'Input', 'Cached Input', 'Cached Input Storage', 'Output']
UNPRICED_CELLS = {'Free', '-', '\\\\'}


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    models: list[ModelInfo] = []
    seen: set[str] = set()
    duplicates: set[str] = set()
    for header, rows in markdown_tables(markdown):
        if header[:2] != ['Model', 'Input']:
            continue
        if header != TOKEN_TABLE_HEADER:
            raise RuntimeError(f'Unexpected Z.ai token pricing columns: {header}')
        for name, input_cell, cache_read_cell, _storage, output_cell in rows:
            if name in seen:
                duplicates.add(name)
                continue
            seen.add(name)
            with skipping_unreadable_row('Z.ai'):
                prices = ModelPrice(
                    input_mtok=_price(input_cell, name),
                    cache_read_mtok=_price(cache_read_cell, name),
                    output_mtok=_price(output_cell, name),
                )
                # An explicitly Free model must be emitted with an empty price set so upsert_models clears an older
                # curated rate. Rows that are merely unpriced (all '-' or '\\') remain out of scope.
                if prices.is_free() and 'Free' not in (input_cell, cache_read_cell, output_cell):
                    continue
                models.append(
                    ModelInfo(
                        id=name,
                        name=name,
                        match=ClauseOr.model_validate(
                            {'or': [ClauseEquals(equals=name), ClauseEquals(equals=name.lower())]}
                        ),
                        prices=prices,
                        prices_checked=date.today(),
                    )
                )
    for name in sorted(duplicates):
        report_manual_update(
            f'Z.ai: kept {name} unchanged, the pricing page lists it more than once; update it by hand'
        )
    return [model for model in models if model.id not in duplicates]


def main(provider_path: Path | None = None) -> None:
    models = parse_pricing_markdown(get_markdown(PRICING_URL))
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/zai.yml')
    added, updated = provider_yaml.upsert_models(models, source='Z.ai', min_count=MIN_MODEL_COUNT)
    print(f'Z.ai prices updated: {added} added, {updated} updated')


def get_zai_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Z.ai prices."""
    main()


def _price(cell: str, name: str) -> Decimal | None:
    if cell in UNPRICED_CELLS:
        return None
    if not re.fullmatch(r'\\\$[0-9]+(?:\.[0-9]+)?', cell):
        raise UnreadableRowError(f'Unexpected Z.ai price cell for {name}: {cell}')
    return Decimal(cell[2:])
