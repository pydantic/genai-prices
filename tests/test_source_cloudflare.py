from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import time_machine

from prices import source_cloudflare
from prices.prices_types import ModelPrice, StartDateConstraint
from prices.update import ProviderYaml

from .fixtures import ProviderSnapshot

PRICING_MARKDOWN = """\
## LLM model pricing

| Model | Price in Tokens | Price in Neurons |
| --- | --- | --- |
| @cf/example/first | $0.100 per M input tokens  $0.020 per M cached input tokens  $0.300 per M output tokens | 1 |

## Embeddings model pricing

| Model | Price in Tokens | Price in Neurons |
| --- | --- | --- |
| @cf/example/embedding | $0.010 per M input tokens | 1 |

## Image model pricing

| @cf/example/image | $0.001 per 512x512 tile | 1 |

## Other model pricing

| Model | Price in Tokens | Price in Neurons |
| --- | --- | --- |
| @cf/example/classifier | $0.020 per M input tokens | 1 |
| @cf/example/images | $2.51 per M images | 1 |
"""


def test_parse_pricing_markdown_extracts_supported_token_prices() -> None:
    models = source_cloudflare.parse_pricing_markdown(PRICING_MARKDOWN)

    assert [model.id for model in models] == [
        '@cf/example/first',
        '@cf/example/embedding',
        '@cf/example/classifier',
    ]
    first_prices = models[0].prices
    assert isinstance(first_prices, ModelPrice)
    assert first_prices.input_mtok == Decimal('0.100')
    assert first_prices.cache_read_mtok == Decimal('0.020')
    assert first_prices.output_mtok == Decimal('0.300')
    assert models[0].prices_checked == date.today()


def test_parse_pricing_markdown_reports_a_duplicate_model_and_reads_the_others(
    capsys: pytest.CaptureFixture[str],
) -> None:
    duplicate = PRICING_MARKDOWN.replace('@cf/example/embedding', '@cf/example/first')

    models = source_cloudflare.parse_pricing_markdown(duplicate)

    assert [model.id for model in models] == ['@cf/example/classifier']
    assert capsys.readouterr().out == (
        'Cloudflare: kept @cf/example/first unchanged, the pricing page lists it more than once; update it by hand\n'
    )


def test_parse_pricing_markdown_reads_rates_separated_by_br() -> None:
    [model] = source_cloudflare.parse_pricing_markdown(
        '## LLM model pricing\n'
        '| @cf/example/first | $0.100 per M input tokens <br> $0.020 per M cached input tokens <br> '
        '$0.300 per M output tokens <br> | 1 |'
    )

    assert model.prices == ModelPrice(
        input_mtok=Decimal('0.100'), cache_read_mtok=Decimal('0.020'), output_mtok=Decimal('0.300')
    )


PROMO_MARKDOWN = """\
## Other model pricing

| Model | Price in Tokens | Price in Neurons |
| --- | --- | --- |
| @cf/cloudflare/clairic | $0.100 per M input tokens (promo until Dec 1, 2026; then $0.240) | 9091 neurons per M input tokens (then 21818) |
"""


@pytest.mark.parametrize(
    ('today', 'promo_end', 'input_mtok'),
    [
        ('2026-11-30', 'Dec 1, 2026', '0.100'),
        ('2026-12-01', 'Dec 1, 2026', '0.240'),
        ('2026-12-07', 'Dec 1, 2026', '0.240'),
        ('2026-11-30', 'December 1, 2026', '0.100'),
        ('2026-12-01', 'December 1, 2026', '0.240'),
    ],
)
def test_parse_pricing_markdown_reads_the_promotional_rate_until_it_ends(
    today: str, promo_end: str, input_mtok: str
) -> None:
    with time_machine.travel(datetime.fromisoformat(f'{today}T12:00+00:00'), tick=False):
        [model] = source_cloudflare.parse_pricing_markdown(PROMO_MARKDOWN.replace('Dec 1, 2026', promo_end))

    assert model.prices == ModelPrice(input_mtok=Decimal(input_mtok))
    assert model.prices_checked == date.fromisoformat(today)


@pytest.mark.parametrize(
    ('cell', 'error'),
    [
        (
            '$0.100 per M input tokens (promo until Dec 1, 2026)',
            "Unreadable Cloudflare rate: '$0.100 per M input tokens (promo until Dec 1, 2026)'",
        ),
        (
            '$0.100 per M input tokens, then $0.240',
            "Unreadable Cloudflare rate: '$0.100 per M input tokens, then $0.240'",
        ),
        (
            '$0.100 per M input tokens  $0.002 per image',
            "Unreadable Cloudflare rate: '$0.002 per image'",
        ),
        (
            '$0.100 per M input tokens  $0.200 per M input tokens',
            "Cloudflare lists input tokens more than once: '$0.100 per M input tokens  $0.200 per M input tokens'",
        ),
        (
            '$0.100 per M input tokens (promo until Smarch 1, 2026; then $0.240)',
            "Unreadable Cloudflare promotion end date: 'Smarch 1, 2026'",
        ),
        (
            '$0.100 per M input tokens (promo until Dec 41, 2026; then $0.240)',
            "Unreadable Cloudflare promotion end date: 'Dec 41, 2026'",
        ),
    ],
)
def test_parse_pricing_markdown_reports_an_unreadable_token_row_and_reads_the_others(
    cell: str, error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_cloudflare.parse_pricing_markdown(PRICING_MARKDOWN.replace('$0.010 per M input tokens', cell))

    assert [model.id for model in models] == ['@cf/example/first', '@cf/example/classifier']
    assert capsys.readouterr().out == (
        f'Cloudflare: skipped a row it cannot read for @cf/example/embedding; update it by hand. {error}\n'
    )


def test_parse_pricing_markdown_keeps_a_model_with_an_unreadable_row_unchanged(
    capsys: pytest.CaptureFixture[str],
) -> None:
    markdown = PRICING_MARKDOWN.replace(
        '| @cf/example/classifier | $0.020 per M input tokens |', '| @cf/example/embedding | $0.020 per M tokens |'
    )

    models = source_cloudflare.parse_pricing_markdown(markdown)

    assert [model.id for model in models] == ['@cf/example/first']
    assert capsys.readouterr().out == (
        'Cloudflare: skipped a row it cannot read for @cf/example/embedding; update it by hand. '
        "Unreadable Cloudflare rate: '$0.020 per M tokens'\n"
    )


CLAIRIC_YAML = """\
id: cloudflare
name: Cloudflare Workers AI
api_pattern: cloudflare
models:
  - id: "@cf/cloudflare/clairic"
    name: clairic
    match:
      or:
        - equals: "@cf/cloudflare/clairic"
        - equals: clairic
    prices:
      - prices:
          input_mtok: 0.1
      - constraint:
          start_date: 2026-12-01
        prices:
          input_mtok: 0.24
    prices_checked: 2026-11-24
"""


@pytest.mark.parametrize('today', ['2026-11-30', '2026-12-07'])
def test_cloudflare_updater_keeps_a_promotion_that_is_already_scheduled(
    today: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = tmp_path / 'cloudflare.yml'
    provider_path.write_text(CLAIRIC_YAML)
    monkeypatch.setattr(source_cloudflare, 'MIN_MODEL_COUNT', 1)

    with time_machine.travel(datetime.fromisoformat(f'{today}T12:00+00:00'), tick=False):
        models = source_cloudflare.parse_pricing_markdown(PROMO_MARKDOWN)
        source_cloudflare.update_cloudflare_provider(ProviderYaml(provider_path), models)

    clairic = ProviderYaml(provider_path).provider.find_model('clairic')
    assert clairic is not None
    assert isinstance(clairic.prices, list)
    assert [price.prices.input_mtok for price in clairic.prices] == [Decimal('0.1'), Decimal('0.24')]
    assert capsys.readouterr().out == ''


def test_cloudflare_updater_preserves_existing_metadata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    provider_path = tmp_path / 'cloudflare.yml'
    provider_path.write_text(
        """\
id: cloudflare
name: Cloudflare Workers AI
api_pattern: cloudflare
models:
  - id: '@cf/example/embedding'
    name: Existing embedding
    match: {equals: '@cf/example/embedding'}
    prices: {input_mtok: 9}

  - id: '@cf/example/first'
    name: Curated name
    match: {equals: '@cf/example/first'}
    deprecated: true
    price_discrepancies: {source: old}
    prices:
      - prices: {input_mtok: 8}
      - constraint: {start_date: 2025-01-01}
        prices: {input_mtok: 9}
"""
    )
    monkeypatch.setattr(source_cloudflare, 'MIN_MODEL_COUNT', 3)

    assert source_cloudflare.update_cloudflare_provider(
        ProviderYaml(provider_path), source_cloudflare.parse_pricing_markdown(PRICING_MARKDOWN)
    ) == (1, 2)

    assert '- id: "@cf/example/classifier"' in provider_path.read_text()
    assert "'" not in provider_path.read_text()
    provider = ProviderYaml(provider_path).provider
    assert [model.id for model in provider.models] == [
        '@cf/example/classifier',
        '@cf/example/embedding',
        '@cf/example/first',
    ]
    first = provider.find_model('@cf/example/first')
    assert first is not None
    assert first.name == 'Curated name'
    assert first.deprecated is True
    assert first.price_discrepancies is None
    assert first.prices_checked == date.today()
    assert isinstance(first.prices, list)
    assert first.prices[0].constraint is None
    assert first.prices[0].prices.input_mtok == Decimal('8')
    assert first.prices[1].prices.input_mtok == Decimal('9')
    constraint = first.prices[2].constraint
    assert isinstance(constraint, StartDateConstraint)
    assert constraint.start_date == date.today()
    assert first.prices[2].prices.input_mtok == Decimal('0.100')
    classifier = provider.find_model('@cf/example/classifier')
    assert classifier is not None
    assert classifier.prices_checked == date.today()

    source_cloudflare.update_cloudflare_provider(
        ProviderYaml(provider_path), source_cloudflare.parse_pricing_markdown(PRICING_MARKDOWN)
    )
    first = ProviderYaml(provider_path).provider.find_model('@cf/example/first')
    assert first is not None
    assert isinstance(first.prices, list)
    assert len(first.prices) == 3


@pytest.mark.vcr()
def test_cloudflare_main_fetches_recorded_pricing_page(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('cloudflare.yml')

    source_cloudflare.main(provider_path)

    assert capsys.readouterr().out == 'Cloudflare prices updated: 0 added, 47 updated\n'


def test_cloudflare_updater_rejects_suspiciously_small_results(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    provider_path = tmp_path / 'cloudflare.yml'
    provider_path.write_text('id: cloudflare\nname: Cloudflare\napi_pattern: cloudflare\nmodels: []\n')
    monkeypatch.setattr(source_cloudflare, 'MIN_MODEL_COUNT', 1)

    with pytest.raises(RuntimeError, match='Cloudflare pricing returned only 0 priced models; expected at least 1'):
        source_cloudflare.update_cloudflare_provider(ProviderYaml(provider_path), [])


@pytest.mark.parametrize('selector', ['clairic', 'clef-omni', 'future-decisions'])
def test_cloudflare_native_selectors_are_imported_as_aliases(selector: str) -> None:
    [model] = source_cloudflare.parse_pricing_markdown(
        f'## Other model pricing\n| @cf/cloudflare/{selector} | $0.100 per M input tokens | 1 |'
    )
    assert model.is_match(selector)
    assert model.is_match(f'@cf/cloudflare/{selector}')
    assert not model.is_match(f'@cf/other/{selector}')
