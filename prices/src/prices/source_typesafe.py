from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from prices.prices_types import ClauseEquals, ClauseOr, MatchLogic, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, package_dir

MODELS_URL = 'https://docs.typesafe.ai/models.md'
MIN_MODEL_COUNT = 1
PRICE_ROWS = ('Standard price (per Btok / per Mtok)', 'Price (per Btok / per Mtok)')
PROMOTION = re.compile(r'introductory|promotion|discount|% off', flags=re.IGNORECASE)
INTRODUCTORY_RATE = re.compile(
    r'The introductory rate for `([^`]+)` is \\?\$([0-9]+(?:\.[0-9]+)?) per million input tokens\. The standard rate of '
    r'\\?\$[0-9]+(?:\.[0-9]+)? per million input tokens applies automatically starting (\w+ \d+, \d{4}) '
    r'at 00:00 UTC\.'
)


def parse_models_markdown(markdown: str) -> list[ModelInfo]:
    current = {row[0]: row[1:] for row in _table(markdown, 'Current models')}
    aliases = _aliases(markdown)
    price_row = next((row for row in PRICE_ROWS if row in current), None)
    if 'Model ID' not in current or price_row is None:
        raise RuntimeError('TypeSafe current models table is missing the Model ID or Price row')
    model_ids = [cell.strip('`') for cell in current['Model ID']]
    duplicates = sorted({model_id for model_id in model_ids if model_ids.count(model_id) > 1})
    for model_id in duplicates:
        report_manual_update(
            f'TypeSafe: kept {model_id} unchanged, the models page lists it more than once; update it by hand'
        )
    unknown = set(aliases.values()) - set(model_ids)
    with skipping_unreadable_row('TypeSafe'):
        if unknown:
            raise UnreadableRowError(
                f'TypeSafe aliases point at models missing from the current models table: {unknown}'
            )
    # A note above the table names a model billed below its standard rate until a date.
    introductory: dict[str, Decimal] = {}
    unreadable: set[str] = set()
    for note in re.findall(r'(?:^>.*\n?)+|^[^|\n].*', _section(markdown, 'Current models'), flags=re.MULTILINE):
        if PROMOTION.search(note) is None:
            continue
        with skipping_unreadable_row('TypeSafe', unreadable) as note_row:
            named = {model_id for model_id in model_ids if f'`{model_id}`' in note}
            # A promotion that names no listed model could be for any of them.
            note_row.model_ids.update(named or model_ids)
            rates = {rate[1]: rate for rate in INTRODUCTORY_RATE.finditer(note)}
            if not rates or rates.keys() != named:
                raise UnreadableRowError(f'Unexpected TypeSafe promotion: {" ".join(note.split())}')
            for model_id, rate in rates.items():
                if datetime.now(UTC) < datetime.strptime(rate[3], '%B %d, %Y').replace(tzinfo=UTC):
                    introductory[model_id] = Decimal(rate[2])
    contexts = current.get('Context length', [''] * len(model_ids))
    models: list[ModelInfo] = []
    for model_id, price, context in zip(model_ids, current[price_row], contexts, strict=True):
        if model_id in duplicates or model_id in unreadable:
            continue
        with skipping_unreadable_row('TypeSafe'):
            rate = re.fullmatch(r'\\?\$[0-9]+(?:\.[0-9]+)? / \\?\$([0-9]+(?:\.[0-9]+)?)', price)
            if not model_id.startswith('jev-') or rate is None:
                raise UnreadableRowError(f'Unexpected TypeSafe model column: {model_id} {price}')
            clauses: list[MatchLogic] = [ClauseEquals(equals=model_id)]
            clauses += [ClauseEquals(equals=alias) for alias, target in aliases.items() if target == model_id]
            per_question = re.search(r'(\d+)k per-question', context)
            models.append(
                ModelInfo(
                    id=model_id,
                    name=model_id.replace('jev-', 'Jev '),
                    match=ClauseOr.model_validate({'or': clauses}) if len(clauses) > 1 else clauses[0],
                    context_window=int(per_question.group(1)) * 1000 if per_question else None,
                    prices=ModelPrice(input_mtok=introductory.get(model_id, Decimal(rate.group(1)))),
                    prices_checked=date.today(),
                )
            )
    return models


def main(provider_path: Path | None = None) -> None:
    markdown = get_markdown(MODELS_URL)
    models = parse_models_markdown(markdown)
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/typesafe.yml')
    targets = _aliases(markdown)
    # An alias of a model the importer skipped stays where it is until that model is updated by hand.
    unread = set(targets.values()) - {model.id for model in models}
    for yaml_model in provider_yaml.data['models']:
        model_id = cast(str, yaml_model['id'])
        clauses = cast(list[dict[str, Any]], cast(dict[str, Any], yaml_model['match']).get('or', []))
        if clauses:
            # Only `equals` clauses are aliases from the models page; others, such as the regex for the dated
            # `typesafe/jev-*` ids OpenRouter serves, are curated and stay.
            kept = [
                c
                for c in clauses
                if 'equals' not in c or c['equals'] == model_id or targets.get(c['equals']) in {model_id, *unread}
            ]
            yaml_model['match'] = kept[0] if len(kept) == 1 else {'or': kept}
    added, updated = provider_yaml.upsert_models(models, source='TypeSafe', min_count=MIN_MODEL_COUNT)
    print(f'TypeSafe prices updated: {added} added, {updated} updated')


def get_typesafe_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update TypeSafe prices."""
    main()


def _aliases(markdown: str) -> dict[str, str]:
    return {row[0].strip('`'): row[1].strip('`') for row in _table(markdown, 'Aliases')}


def _section(markdown: str, title: str) -> str:
    section = re.search(rf'^## {title}\s*$\n(.*?)(?=^## |\Z)', markdown, flags=re.MULTILINE | re.DOTALL)
    return section.group(1) if section else ''


def _table(markdown: str, title: str) -> list[list[str]]:
    lines = [line for line in _section(markdown, title).splitlines() if line.startswith('|')]
    if len(lines) < 3:
        raise RuntimeError(f'TypeSafe models page has no "{title}" table')
    return [[cell.strip() for cell in line.strip().strip('|').split('|')] for line in lines[2:]]
