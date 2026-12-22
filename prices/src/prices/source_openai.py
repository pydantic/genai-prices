from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice, Tier, TieredPrices
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, markdown_tables, package_dir

PRICING_URL = 'https://developers.openai.com/api/docs/pricing.md'
MIN_MODEL_COUNT = 30
# Price columns by name, without their `Short context`/`Long context` prefix.
COLUMN_KEYS: dict[str, str | None] = {
    'input': 'input_mtok',
    'cached input': 'cache_read_mtok',
    '30m write': 'cache_write_mtok',
    # The 12-hour cache retention rate isn't modeled; cache writes use the 30-minute rate.
    '12h write': None,
    'output': 'output_mtok',
}
NON_STANDARD_TABS = {'Batch', 'Flex', 'Fast', 'Ultrafast', 'Priority'}
# These tables may contain token-looking columns, but price a different product or unit and are intentionally not read
# by this standard inference-token importer.
NON_TOKEN_COLUMNS = {'Modality', 'Price per minute', 'Training', 'Use case'}
# Long context starts above 272K input tokens; the engines select a tier when the count is greater than `start`.
LONG_CONTEXT_START = 272_000
# The specialized-models table lists a model's short and long context rates on separate rows.
MODEL_CELL = re.compile(r'(?P<id>[\w.-]+)(?: \(<272K context length\)| \((?P<context>short|long) context\))?')


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    """Parse the standard-tier text token rates; batch, flex and fast tabs and non-text units stay curated."""
    rates: dict[str, ModelPrice] = {}
    long_context_rows: dict[str, tuple[dict[str, Decimal | TieredPrices], list[str]]] = {}
    conflicting: set[str] = set()
    # A model's rates can span a short and a long context row, so one unreadable row keeps the whole model unchanged.
    unreadable: set[str] = set()
    for model_column, columns, rows in _standard_tables(markdown):
        for row in rows:
            with skipping_unreadable_row('OpenAI'):
                model_cell, cells = row[model_column], row[model_column + 1 :]
                if cells[0] == 'Free':
                    continue
                if not (match := MODEL_CELL.fullmatch(model_cell)):
                    raise UnreadableRowError(f'Unexpected OpenAI pricing row: {row}')
                try:
                    row_prices = _prices(columns, cells, row)
                except UnreadableRowError:
                    unreadable.add(match['id'])
                    raise
                if match['context'] == 'long':
                    if long_context_rows.setdefault(match['id'], (row_prices, row))[0] != row_prices:
                        conflicting.add(match['id'])
                    continue
                prices = ModelPrice.model_validate(row_prices)
                if rates.setdefault(match['id'], prices) != prices:
                    conflicting.add(match['id'])
    for model_id, (long, row) in long_context_rows.items():
        if long and model_id not in conflicting | unreadable:
            with skipping_unreadable_row('OpenAI'):
                try:
                    rates[model_id] = _with_long_context(rates.get(model_id), long, row)
                except UnreadableRowError:
                    unreadable.add(model_id)
                    raise
    if not rates:
        raise RuntimeError('OpenAI pricing page has no standard text pricing table')
    for model_id in sorted(conflicting):
        report_manual_update(
            f'OpenAI: kept {model_id} unchanged, the pricing page lists it at conflicting rates; update it by hand'
        )
    return [
        ModelInfo(
            id=model_id,
            match=ClauseEquals(equals=model_id),
            prices=prices,
            prices_checked=date.today(),
        )
        for model_id, prices in rates.items()
        if model_id not in conflicting | unreadable
    ]


def main(provider_path: Path | None = None) -> None:
    models = parse_pricing_markdown(get_markdown(PRICING_URL))
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/openai.yml')
    added, updated = provider_yaml.upsert_models(models, source='OpenAI', min_count=MIN_MODEL_COUNT)
    print(f'OpenAI prices updated: {added} added, {updated} updated')


def get_openai_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update OpenAI prices."""
    main()


def _standard_tables(markdown: str) -> list[tuple[int, list[tuple[bool, str | None]], list[list[str]]]]:
    """Yield the text tables outside a Batch, Flex or Fast tab, named by the line before a heading or the heading."""
    sections = re.split(r'^### (.*)$', markdown, flags=re.MULTILINE)
    tables: list[tuple[int, list[tuple[bool, str | None]], list[list[str]]]] = []
    for before, heading, section in zip(sections[::2], sections[1::2], sections[2::2]):
        tab = next((line.strip() for line in reversed(before.splitlines()) if line.strip()), '')
        if tab in NON_STANDARD_TABS or heading.partition(' ')[0] in NON_STANDARD_TABS:
            continue
        for header, rows in markdown_tables(section):
            if 'Model' not in header[:2]:
                continue
            model_column = header.index('Model')
            names = header[model_column + 1 :]
            # These tables use a different product or unit. A new column on an otherwise standard text table is
            # different: report it so it cannot silently leave tracked rates stale.
            if set(names) & NON_TOKEN_COLUMNS:
                continue
            if (columns := _columns(names)) is None:
                report_manual_update(
                    f'OpenAI: skipped a pricing table with unexpected columns {header}; update it by hand'
                )
                continue
            tables.append((model_column, columns, rows))
    return tables


def _columns(names: list[str]) -> list[tuple[bool, str | None]] | None:
    """Map each column to whether it is a long context rate and its price key; `None` if any column is unknown."""
    columns: list[tuple[bool, str | None]] = []
    for name in names:
        key = name.removeprefix('Short context ').removeprefix('Long context ').lower()
        if key not in COLUMN_KEYS:
            return None
        columns.append((name.startswith('Long context '), COLUMN_KEYS[key]))
    return columns


def _prices(
    columns: list[tuple[bool, str | None]], cells: list[str], row: list[str]
) -> dict[str, Decimal | TieredPrices]:
    short: dict[str, Decimal] = {}
    long: dict[str, Decimal] = {}
    for (is_long, key), cell in zip(columns, cells):
        if key and (price := _dollars(cell, row)) is not None:
            (long if is_long else short)[key] = price
    if long and short.keys() != long.keys():
        raise UnreadableRowError(f'OpenAI pricing row has a short or long context rate without its pair: {row}')
    return {
        key: TieredPrices(base=base, tiers=[Tier(start=LONG_CONTEXT_START, price=long[key])]) if long else base
        for key, base in short.items()
    }


def _with_long_context(short: ModelPrice | None, long: dict[str, Decimal | TieredPrices], row: list[str]) -> ModelPrice:
    """Tier a model's short context rates with the rates from its separate long context row.

    A rate the long context row leaves blank, such as a cache write the page doesn't publish, keeps its base rate.
    """
    base = short.model_dump(exclude_none=True) if short else {}
    if missing := long.keys() - base.keys():
        raise UnreadableRowError(
            f'OpenAI long context row has rates without a short context rate ({sorted(missing)}): {row}'
        )
    for key, price in long.items():
        if not isinstance(base[key], Decimal) or not isinstance(price, Decimal):
            raise UnreadableRowError(f'OpenAI long context row repeats a tiered rate for {key}: {row}')
        base[key] = TieredPrices(base=base[key], tiers=[Tier(start=LONG_CONTEXT_START, price=price)])
    return ModelPrice.model_validate(base)


def _dollars(cell: str, row: list[str]) -> Decimal | None:
    if cell == '-':
        return None
    if not (match := re.fullmatch(r'\$(\d+(?:\.\d+)?)', cell)):
        raise UnreadableRowError(f'Unexpected OpenAI price {cell!r} in row: {row}')
    return Decimal(match[1])
