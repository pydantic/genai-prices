from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from prices.fetch import fetch
from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice, Tier, TieredPrices
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import package_dir

PRICING_URL = 'https://docs.grok.com/build/agents-window/models-and-pricing.md'
MIN_MODEL_COUNT = 6
LONG_CONTEXT_START = 256_000
PRICE_KEYS = ('input_mtok', 'cache_write_mtok', 'cache_read_mtok', 'output_mtok')
PRICE_CELL = re.compile(r'\$?\d+(?:\.\d+)?(?:/M)?')
NAMED_ROW = re.compile(r'[*+-] (?P<name>.+?) \([^()]+\): ')
# A note names every model it covers.
NOTE_NAMES = re.compile(r'[*+-] (?P<names>[^:()]+): ')
# Bullets that describe rates the model rows already carry. Any other text in one makes it unreadable.
NOTE_ROW = re.compile(
    r'[*+-] [^:]+: (?:Promotional pricing: rates include a \d+% discount during the beta period'
    r'|Long context \(>256k input tokens\) is billed at 2x standard rates, up to \d+k)'
)
# "<model> 500k" rows are the rates for requests over 256k input tokens, not a separate model.
LONG_CONTEXT_ID = re.compile(r'(?P<base>.+)-\d+k(?P<fast>-fast)?')
ROW = re.compile(
    NAMED_ROW.pattern + r'input (?P<input>[^,]+), cache write (?P<cache_write>[^,]+), '
    r'cache read (?P<cache_read>[^,]+), output (?P<output>.+)'
)


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    section_match = re.search(r'^#+ Included models\s*$\n(.*?)(?=^#|\Z)', markdown, flags=re.M | re.S | re.I)
    if section_match is None:
        return []

    rows: dict[str, tuple[str, list[Decimal | None]]] = {}
    duplicates: set[str] = set()
    unreadable: set[str] = set()
    for line in section_match.group(1).splitlines():
        # Every bullet in the section is a model's rates or a known note on them; prose around the list is not.
        if not re.match(r'\s*[*+-] ', line) or NOTE_ROW.fullmatch(line.strip()):
            continue
        with skipping_unreadable_row('Cursor', unreadable) as row:
            # Named before the row is read, so an unreadable row of a model still holds the model.
            if named := NAMED_ROW.match(line.strip()):
                row.model_ids.add(_model_id(named['name']))
            elif note := NOTE_NAMES.match(line.strip()):
                row.model_ids.update(_model_id(name) for name in note['names'].split(', '))
            if (match := ROW.fullmatch(line.strip())) is None:
                raise UnreadableRowError(f'Unexpected Cursor pricing row: {line}')
            name = _display_name(match['name'])
            model_id = _model_id(match['name'])
            if model_id in rows:
                duplicates.add(model_id)
                continue
            values = [match[key].strip() for key in ('input', 'cache_write', 'cache_read', 'output')]
            if unexpected := [value for value in values if value != '-' and not PRICE_CELL.fullmatch(value)]:
                raise UnreadableRowError(f'Unexpected Cursor price {unexpected[0]!r} in row: {line}')
            rows[model_id] = (
                name,
                [None if value == '-' else Decimal(value.removeprefix('$').removesuffix('/M')) for value in values],
            )

    long_context_ids: dict[str, set[str]] = {}
    for model_id in rows.keys() | unreadable:
        if match := LONG_CONTEXT_ID.fullmatch(model_id):
            long_context_ids.setdefault(f'{match["base"]}{match["fast"] or ""}', set()).add(model_id)
    models: list[ModelInfo] = []
    for model_id, (name, prices) in rows.items():
        if LONG_CONTEXT_ID.fullmatch(model_id):
            continue
        long_ids = long_context_ids.get(model_id, set())
        if len(long_ids) > 1:
            report_manual_update(
                f'Cursor: kept {model_id} unchanged, the pricing page lists {" and ".join(sorted(long_ids))} for its '
                'long context; update it by hand'
            )
            continue
        if repeated := sorted(({model_id} | long_ids) & duplicates):
            report_manual_update(
                f'Cursor: kept {model_id} unchanged, the pricing page lists {" and ".join(repeated)} more than once; '
                'update it by hand'
            )
            continue
        # A model with an unreadable row keeps its current prices, long-context tier included.
        if ({model_id} | long_ids) & unreadable:
            continue
        tiered: list[Decimal | TieredPrices | None] = list(prices)
        for long_context_id in long_ids:
            tiered = [
                TieredPrices(base=base, tiers=[Tier(start=LONG_CONTEXT_START, price=tier)])
                if base is not None and tier is not None
                else base
                for base, tier in zip(prices, rows[long_context_id][1])
            ]
        models.append(
            ModelInfo(
                id=model_id,
                name=name,
                match=ClauseEquals(equals=model_id),
                prices=ModelPrice(**dict(zip(PRICE_KEYS, tiered))),
                prices_checked=date.today(),
            )
        )
    return models


def main(provider_path: Path | None = None) -> None:
    response = fetch(PRICING_URL)
    models = parse_pricing_markdown(response.text)
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/cursor.yml')
    models_added, models_updated = provider_yaml.upsert_models(
        models, source='Cursor pricing', min_count=MIN_MODEL_COUNT
    )
    print(f'Cursor prices updated: {models_added} added, {models_updated} updated')


def get_cursor_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Cursor model prices."""
    main()


def _display_name(cell: str) -> str:
    return re.sub(r'\[([^]]+)]\([^)]*\)', r'\1', cell).replace(' (Fast)', ' Fast')


def _model_id(cell: str) -> str:
    return _display_name(cell).lower().replace(' ', '-')


if __name__ == '__main__':
    main()
