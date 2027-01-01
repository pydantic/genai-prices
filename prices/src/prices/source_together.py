from __future__ import annotations

import re
from datetime import UTC, date, datetime, time
from decimal import Decimal
from itertools import takewhile
from pathlib import Path

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice, Provider, StartDateConstraint, TimeOfDateConstraint
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, package_dir

MODELS_URL = 'https://docs.together.ai/docs/serverless/models.md'
MIN_MODEL_COUNT = 10
TABLE_HEADER = (
    '| Organization | Model name | API model string | Context length | Input pricing (per 1M tokens) '
    '| Cached input pricing (per 1M tokens) | Output pricing (per 1M tokens) | Quantization | Function calling '
    '| Structured outputs |'
)


def parse_models_markdown(markdown: str, *, provider: Provider | None = None) -> list[ModelInfo]:
    section = re.search(r'^## Chat models$(.*?)(?=^## |\Z)', markdown, flags=re.MULTILINE | re.DOTALL)
    lines = section[1].strip().splitlines() if section else []
    if not lines or lines[0] != TABLE_HEADER:
        raise RuntimeError('Together models page has no chat models table in the expected shape')

    models: list[ModelInfo] = []
    now = datetime.now(UTC)
    today = date.today()
    for line in takewhile(lambda line: line.startswith('|'), lines[2:]):
        with skipping_unreadable_row('Together'):
            cells = [cell.strip() for cell in line.strip('|').split('|')]
            if len(cells) != 10:
                raise UnreadableRowError(f'Unexpected Together chat model row: {line}')
            _, name, model_id, context, input_price, cache_read_price, output_price = cells[:7]
            prices = ModelPrice(
                input_mtok=_price(input_price, line),
                cache_read_mtok=_price(cache_read_price, line),
                output_mtok=_price(output_price, line),
            )
            if provider is not None and 'Free' in (input_price, cache_read_price, output_price):
                _report_free_rates(provider, model_id, (input_price, cache_read_price, output_price), now)
            if prices.is_free():
                continue
            if not context.isdigit() and context != '-':
                raise UnreadableRowError(f'Unexpected Together context length {context!r} in row: {line}')
            models.append(
                ModelInfo(
                    id=model_id,
                    name=name,
                    match=ClauseEquals(equals=model_id),
                    context_window=int(context) if context.isdigit() else None,
                    prices=prices,
                    prices_checked=today,
                )
            )
    return models


def _is_current_rate(constraint: StartDateConstraint | TimeOfDateConstraint | None, now: datetime) -> bool:
    if constraint is None:
        return True
    if isinstance(constraint, StartDateConstraint):
        return constraint.start_date <= now.date()

    def utc_time(value: time) -> time:
        return datetime.combine(now.date(), value).astimezone(UTC).timetz()

    start = utc_time(constraint.start_time)
    end = utc_time(constraint.end_time)
    current = now.timetz()
    # A daily window can cross UTC midnight after applying its offset.
    if end < start:
        return current >= start or current < end
    return start <= current < end


def _report_free_rates(provider: Provider, model_id: str, cells: tuple[str, str, str], now: datetime) -> None:
    if (model := provider.find_model(model_id)) is None:
        return
    current = model.prices
    if isinstance(current, list):
        active = [entry.prices for entry in current if _is_current_rate(entry.constraint, now)]
        current = active[-1]
    fields = [
        label
        for label, cell, rate in zip(
            ('input', 'cached input', 'output'),
            cells,
            (current.input_mtok, current.cache_read_mtok, current.output_mtok),
        )
        if cell == 'Free' and rate is not None
    ]
    if fields:
        report_manual_update(f'Together lists {", ".join(fields)} as Free for {model_id}; record the free rate by hand')


def main(provider_path: Path | None = None) -> None:
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/together.yml')
    models = parse_models_markdown(get_markdown(MODELS_URL), provider=provider_yaml.provider)
    added, updated = provider_yaml.upsert_models(models, source='Together', min_count=MIN_MODEL_COUNT)
    print(f'Together prices updated: {added} added, {updated} updated')


def get_together_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Together AI prices."""
    main()


def _price(cell: str, line: str) -> Decimal | None:
    if cell in ('-', 'Free'):
        return None
    if not (match := re.fullmatch(r'\\?\$(\d+(?:\.\d+)?)', cell)):
        raise UnreadableRowError(f'Unexpected Together price {cell!r} in row: {line}')
    return Decimal(match[1])
