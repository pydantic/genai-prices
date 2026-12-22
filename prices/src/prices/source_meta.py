from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice, Tier, TieredPrices
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, markdown_tables, package_dir

PRICING_URL = 'https://dev.meta.ai/docs/pricing-rate-limits.md'
MIN_MODEL_COUNT = 4
STANDARD_HEADER = ['Usage', 'Standard mode (per 1M tokens)']
# Meta bills a request over 200K input tokens, cached included, at the long-context rates in full.
LONG_CONTEXT_HEADER = ['Usage', 'Up to 200K input tokens (per 1M tokens)', 'Over 200K input tokens (per 1M tokens)']
LONG_CONTEXT_START = 200_000
ROWS = {'Cached input': 'cache_read_mtok', 'Input': 'input_mtok', 'Output': 'output_mtok'}
MEDIA_PRICE = re.compile(r'\$[0-9]+(?:\.[0-9]+)? per (?:1,000 )?(?:image|frame|second|minute|hour)s?')
# A table and the paragraph above it.
TABLE = re.compile(r'(?:^((?:[^|\n].*\n)+)\n*)?((?:^\|.*\n?)+)', re.MULTILINE)


def parse_pricing_markdown(markdown: str) -> list[ModelInfo]:
    web_search = re.search(r'\*\*\$([0-9]+(?:\.[0-9]+)?) per 1,000 search queries\*\*', markdown)
    section = re.search(r'^## Model pricing$(.*?)^## ', markdown, flags=re.MULTILINE | re.DOTALL)
    if web_search is None or section is None:
        raise RuntimeError('Meta pricing page no longer has a model pricing section with a web search rate')

    models: list[ModelInfo] = []
    duplicates: set[str] = set()
    unreadable: set[str] = set()
    for family in re.split(r'^### ', section.group(1), flags=re.MULTILINE)[1:]:
        with skipping_unreadable_row('Meta', unreadable) as family_row:
            model_line = re.search(r'^Models?: (.+)$', family, flags=re.MULTILINE)
            tables = [
                (paragraph, header, rows)
                for paragraph, table in TABLE.findall(family)
                for header, rows in markdown_tables(table)
            ]
            # Images, video and audio have a `Price` column instead, per image, frame, second, minute or hour.
            if (tables or model_line is None) and all(
                header[-1] == 'Price' and all(MEDIA_PRICE.fullmatch(row[-1]) for row in rows)
                for _, header, rows in tables
            ):
                continue
            family_name = family.split('\n', 1)[0]
            model_ids: list[str] = re.findall(r'`([^`]+)`', model_line.group(1)) if model_line else []
            family_row.model_ids.update(model_ids)
            if model_line is None or not tables:
                raise UnreadableRowError(f'Unexpected Meta pricing layout for {family_name}')
            if not model_ids:
                raise UnreadableRowError(f'No Meta model ids listed for {family_name}')
            priced: list[tuple[str, list[str], list[list[str]]]] = []
            for paragraph, header, rows in tables:
                # The paragraph above a table names the models it prices. Only a family's sole table can go without.
                named = [model_id for model_id in model_ids if f'`{model_id}`' in paragraph]
                if len(tables) == 1:
                    named = named or model_ids
                if (
                    not named
                    or header not in (STANDARD_HEADER, LONG_CONTEXT_HEADER)
                    or sorted(row[0] for row in rows) != sorted(ROWS)
                ):
                    raise UnreadableRowError(f'Unexpected Meta pricing layout for {family_name}')
                priced += [(model_id, header, rows) for model_id in named]
            if unpriced := set(model_ids) - {model_id for model_id, _, _ in priced}:
                raise UnreadableRowError(f'No Meta price table names {sorted(unpriced)}')
            for model_id, header, rows in priced:
                if any(model.id == model_id for model in models):
                    duplicates.add(model_id)
                    continue
                with skipping_unreadable_row('Meta', unreadable) as model_row:
                    model_row.model_ids.add(model_id)
                    if header == LONG_CONTEXT_HEADER:
                        rates: dict[str, Decimal | TieredPrices] = {
                            ROWS[row[0]]: TieredPrices(
                                base=_price(row[1], model_id),
                                tiers=[Tier(start=LONG_CONTEXT_START, price=_price(row[2], model_id))],
                            )
                            for row in rows
                        }
                    else:
                        rates = {ROWS[row[0]]: _price(row[1], model_id) for row in rows}
                    rates['web_searches_kcount'] = Decimal(web_search.group(1))
                    models.append(
                        ModelInfo(
                            id=model_id,
                            match=ClauseEquals(equals=model_id),
                            prices=ModelPrice.model_validate(rates),
                            prices_checked=date.today(),
                        )
                    )
    for model_id in sorted(duplicates):
        report_manual_update(
            f'Meta: kept {model_id} unchanged, the pricing page lists it more than once; update it by hand'
        )
    # A model with an unreadable occurrence keeps its prices, rather than taking them from another occurrence.
    return [model for model in models if model.id not in duplicates | unreadable]


def main(provider_path: Path | None = None) -> None:
    models = parse_pricing_markdown(get_markdown(PRICING_URL))
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/meta.yml')
    added, updated = provider_yaml.upsert_models(models, source='Meta', min_count=MIN_MODEL_COUNT)
    print(f'Meta prices updated: {added} added, {updated} updated')


def get_meta_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Meta Model API prices."""
    main()


def _price(cell: str, model_id: str) -> Decimal:
    if not re.fullmatch(r'\$[0-9]+(?:\.[0-9]+)?', cell):
        raise UnreadableRowError(f'Unexpected Meta price for {model_id}: {cell}')
    return Decimal(cell[1:])
