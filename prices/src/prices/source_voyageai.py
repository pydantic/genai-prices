from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, package_dir

PRICING_URL = 'https://docs.voyageai.com/docs/pricing.md'
MIN_MODEL_COUNT = 10
SECTIONS = ('Text Embeddings', 'Older models')
MODEL_IDS = re.compile(r'`([^`]+)`|(?<![\w.-])([\w.]+-[\w.-]+)(?![\w.-])')


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    models: list[ModelInfo] = []
    duplicates: set[str] = set()
    unreadable: set[str] = set()
    for title in SECTIONS:
        section = re.search(rf'^#+ {title}\s*$\n(.*?)(?=^#|\Z)', markdown, flags=re.MULTILINE | re.DOTALL)
        rows = [_cells(line) for line in section.group(1).splitlines() if line.startswith('|')] if section else []
        if len(rows) < 3:
            raise RuntimeError(f'Voyage pricing page has no "{title}" table')
        price_column = rows[0].index('Price per million tokens')
        for cells in rows[2:]:
            with skipping_unreadable_row('Voyage AI', unreadable) as row:
                model_ids = [match[1] or match[2] for match in MODEL_IDS.finditer(cells[0])]
                row.model_ids.update(model_ids)
                price_cell = cells[price_column] if len(cells) > price_column else ''
                price = re.fullmatch(r'\$([0-9]+(?:\.[0-9]+)?)', price_cell)
                if not model_ids or price is None:
                    raise UnreadableRowError(f'Unexpected Voyage pricing row: {cells}')
                for model_id in model_ids:
                    if not model_id.startswith('voyage-') or 'multimodal' in model_id:
                        continue
                    if any(model.id == model_id for model in models):
                        duplicates.add(model_id)
                        continue
                    models.append(
                        ModelInfo(
                            id=model_id,
                            name=model_id.replace('-', ' ').title(),
                            match=ClauseEquals(equals=model_id),
                            prices=ModelPrice(input_mtok=Decimal(price.group(1))),
                            prices_checked=date.today(),
                        )
                    )
    for model_id in sorted(duplicates):
        report_manual_update(
            f'Voyage AI: kept {model_id} unchanged, the pricing page lists it more than once; update it by hand'
        )
    return [model for model in models if model.id not in duplicates and model.id not in unreadable]


def main(provider_path: Path | None = None) -> None:
    models = parse_pricing_markdown(get_markdown(PRICING_URL))
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/voyageai.yml')
    added, updated = provider_yaml.upsert_models(models, source='Voyage AI', min_count=MIN_MODEL_COUNT)
    print(f'Voyage AI prices updated: {added} added, {updated} updated')


def get_voyageai_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Voyage AI prices."""
    main()


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip('|').split('|')]
