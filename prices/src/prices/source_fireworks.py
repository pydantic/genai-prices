from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from itertools import takewhile
from pathlib import Path

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, package_dir

PRICING_URL = 'https://docs.fireworks.ai/serverless/pricing.md'
MIN_MODEL_COUNT = 8
TABLE_HEADER = '| Model | Standard | Priority | Spot |'
# Spot rates are a column of the model's row. A Spot row would parse as its base model, so it is left unread.
MODEL_CELL = re.compile(
    r'\[(?![^]]*\bSpot\b)(?P<name>[^]]+?)(?P<mode> Fast| Ultra-fast(?: \(Preview\))?| Flex)?(?P<us> \(US\))?]'
    r'\(https://app\.fireworks\.ai/models/fireworks/(?P<slug>[\w.-]+)\)'
)
MODE_SUFFIXES = {
    None: '',
    ' Fast': '-fast',
    ' Ultra-fast': '-ultrafast',
    ' Ultra-fast (Preview)': '-ultrafast',
    ' Flex': '-flex',
}
STANDARD_CELL = re.compile(r'\\\$(\d+(?:\.\d+)?) / \\\$(\d+(?:\.\d+)?) / \\\$(\d+(?:\.\d+)?)')


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    """Parse the Standard serverless rates; Fast, Ultra-fast, Flex and US-only rows are separate models.

    Priority and Spot are service tiers of the same model, so their columns are not read.
    """
    lines = markdown.splitlines()
    if TABLE_HEADER not in lines:
        raise RuntimeError('Fireworks pricing page has no text and vision models table')

    models: list[ModelInfo] = []
    duplicates: set[str] = set()
    unreadable: set[str] = set()
    for line in takewhile(lambda line: line.startswith('|'), lines[lines.index(TABLE_HEADER) + 2 :]):
        with skipping_unreadable_row('Fireworks', unreadable) as row:
            cells = [cell.strip() for cell in line.strip('|').split('|')]
            model = MODEL_CELL.fullmatch(cells[0])
            if model is None:
                raise UnreadableRowError(f'Unexpected Fireworks pricing row: {line}')
            suffix = MODE_SUFFIXES[model['mode']] + ('-us' if model['us'] else '')
            # https://docs.fireworks.ai/serverless/serverless-modes and /serverless/us-only-serverless
            # name these routers.
            slug = model['slug'].removesuffix('-us') if model['us'] else model['slug']
            namespace = 'routers' if suffix else 'models'
            api_id = f'accounts/fireworks/{namespace}/{slug}{suffix}'
            row.model_ids.add(api_id)
            rates = STANDARD_CELL.fullmatch(cells[1]) if len(cells) == 4 else None
            if rates is None:
                raise UnreadableRowError(f'Unexpected Fireworks pricing row: {line}')
            if any(existing.id == api_id for existing in models):
                duplicates.add(api_id)
                continue
            input_mtok, cache_read_mtok, output_mtok = (Decimal(rate) for rate in rates.groups())
            models.append(
                ModelInfo(
                    id=api_id,
                    name=f'{model["name"]}{model["mode"] or ""}{" US" if model["us"] else ""}',
                    match=ClauseEquals(equals=api_id),
                    prices=ModelPrice(input_mtok=input_mtok, cache_read_mtok=cache_read_mtok, output_mtok=output_mtok),
                    prices_checked=date.today(),
                )
            )
    for api_id in sorted(duplicates):
        report_manual_update(
            f'Fireworks: kept {api_id} unchanged, the pricing page lists it more than once; update it by hand'
        )
    return [model for model in models if model.id not in duplicates and model.id not in unreadable]


def main(provider_path: Path | None = None) -> None:
    models = parse_pricing_markdown(get_markdown(PRICING_URL))
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/fireworks.yml')
    # Tracked models are found by API id; a new one takes the short id the YAML uses, e.g. `kimi-k3-fast`.
    models = [
        model
        if provider_yaml.provider.find_model(model.id)
        else model.model_copy(update={'id': model.id.rsplit('/', 1)[1]})
        for model in models
    ]
    added, updated = provider_yaml.upsert_models(models, source='Fireworks', min_count=MIN_MODEL_COUNT)
    print(f'Fireworks prices updated: {added} added, {updated} updated')


def get_fireworks_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Fireworks serverless prices."""
    main()
