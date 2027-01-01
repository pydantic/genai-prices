from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from prices import source_fireworks
from prices.prices_types import ConditionalPrice, ModelPrice
from prices.update import ProviderYaml

from .fixtures import ProviderSnapshot

PRICING_MARKDOWN = f"""\
## Text and vision models

{source_fireworks.TABLE_HEADER}
| - | - | - | - |
| [Kimi K3](https://app.fireworks.ai/models/fireworks/kimi-k3) | \\$3.00 / \\$0.30 / \\$15.00 | \\$3.75 / \\$0.375 / \\$18.75 | \\$1.50 / \\$0.15 / \\$7.50 |
| [Kimi K3 Fast](https://app.fireworks.ai/models/fireworks/kimi-k3) | \\$4.50 / \\$0.45 / \\$22.50 | — | — |
| [GLM 5.3 Flash (US)](https://app.fireworks.ai/models/fireworks/glm-5p3-flash) | \\$0.225 / \\$0.045 / \\$0.75 | — | — |

**—** in the Priority column means Priority is not available for that model.
"""


def test_fireworks_fast_and_us_rows_are_router_models() -> None:
    models = source_fireworks.parse_pricing_markdown(PRICING_MARKDOWN)

    assert [(model.id, model.name) for model in models] == [
        ('accounts/fireworks/models/kimi-k3', 'Kimi K3'),
        ('accounts/fireworks/routers/kimi-k3-fast', 'Kimi K3 Fast'),
        ('accounts/fireworks/routers/glm-5p3-flash-us', 'GLM 5.3 Flash US'),
    ]
    assert models[0].prices == ModelPrice(
        input_mtok=Decimal('3.00'), cache_read_mtok=Decimal('0.30'), output_mtok=Decimal('15.00')
    )
    assert models[2].prices == ModelPrice(
        input_mtok=Decimal('0.225'), cache_read_mtok=Decimal('0.045'), output_mtok=Decimal('0.75')
    )


def test_fireworks_reads_a_free_cached_input_rate(capsys: pytest.CaptureFixture[str]) -> None:
    row = (
        '| [Kimi K3.2 Flash Flex](https://app.fireworks.ai/models/fireworks/kimi-k3p2-flash)'
        ' | \\$0.15 / \\$0.00 / \\$0.60 | — | — |'
    )

    [model] = source_fireworks.parse_pricing_markdown(f'{source_fireworks.TABLE_HEADER}\n| - | - | - | - |\n{row}\n')

    assert model.prices == ModelPrice(
        input_mtok=Decimal('0.15'), cache_read_mtok=Decimal('0'), output_mtok=Decimal('0.60')
    )
    assert capsys.readouterr().out == ''


def test_fireworks_us_slug_does_not_double_the_router_suffix() -> None:
    row = (
        '| [Ultramarine 1 Flash (US)](https://app.fireworks.ai/models/fireworks/ultramarine-1-flash-us)'
        ' | \\$0.225 / \\$0.045 / \\$0.75 | — | — |'
    )

    models = source_fireworks.parse_pricing_markdown(f'{source_fireworks.TABLE_HEADER}\n| - | - | - | - |\n{row}\n')

    assert [model.id for model in models] == ['accounts/fireworks/routers/ultramarine-1-flash-us']


@pytest.mark.parametrize('mode', ['Ultra-fast (Preview)', 'Ultra-fast'])
def test_fireworks_ultra_fast_row_is_a_router_model(mode: str) -> None:
    url = 'https://app.fireworks.ai/models/fireworks/deepseek-v4p1-flash-1017'
    rows = (
        f'| [DeepSeek V4.1 Flash 1017]({url}) | \\$0.30 / \\$0.006 / \\$1.20 | — | — |\n'
        f'| [DeepSeek V4.1 Flash 1017 {mode}]({url}) | \\$2.40 / \\$0.048 / \\$9.60 | — | — |\n'
    )

    models = source_fireworks.parse_pricing_markdown(f'{source_fireworks.TABLE_HEADER}\n| - | - | - | - |\n{rows}')

    assert [(model.id, model.name) for model in models] == [
        ('accounts/fireworks/models/deepseek-v4p1-flash-1017', 'DeepSeek V4.1 Flash 1017'),
        ('accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast', f'DeepSeek V4.1 Flash 1017 {mode}'),
    ]


@pytest.mark.parametrize('label', ['GLM 5.3 Spot', 'GLM 5.3 Spot (US)'])
def test_fireworks_reports_a_spot_row_and_reads_the_base_model(label: str, capsys: pytest.CaptureFixture[str]) -> None:
    url = 'https://app.fireworks.ai/models/fireworks/glm-5p3'
    rows = (
        f'| [GLM 5.3]({url}) | \\$1.40 / \\$0.26 / \\$4.40 | — | \\$0.70 / \\$0.13 / \\$2.20 |\n'
        f'| [{label}]({url}) | \\$0.70 / \\$0.13 / \\$2.20 | — | — |\n'
    )

    models = source_fireworks.parse_pricing_markdown(f'{source_fireworks.TABLE_HEADER}\n| - | - | - | - |\n{rows}')

    assert [model.id for model in models] == ['accounts/fireworks/models/glm-5p3']
    assert models[0].prices == ModelPrice(
        input_mtok=Decimal('1.40'), cache_read_mtok=Decimal('0.26'), output_mtok=Decimal('4.40')
    )
    assert capsys.readouterr().out.startswith(
        'Fireworks: skipped a row it cannot read; update it by hand. Unexpected Fireworks pricing row'
    )


@pytest.mark.parametrize(
    ('markdown', 'error'),
    [
        ('# Pricing\n', 'Fireworks pricing page has no text and vision models table'),
        (
            '| Model | Standard | Priority |\n| - | - | - |\n'
            '| [Kimi K3](https://app.fireworks.ai/models/fireworks/kimi-k3) | \\$3.00 / \\$0.30 / \\$15.00 | — |\n',
            'Fireworks pricing page has no text and vision models table',
        ),
    ],
)
def test_fireworks_rejects_an_unexpected_pricing_table(markdown: str, error: str) -> None:
    with pytest.raises(RuntimeError, match=error):
        source_fireworks.parse_pricing_markdown(markdown)


SKIPPED_KIMI_K3_FAST = 'Fireworks: skipped a row it cannot read for accounts/fireworks/routers/kimi-k3-fast; '


@pytest.mark.parametrize(
    ('markdown', 'model_ids', 'note'),
    [
        (
            PRICING_MARKDOWN.replace('https://app.fireworks.ai/models/fireworks/kimi-k3)', 'https://example.com)', 1),
            ['accounts/fireworks/routers/kimi-k3-fast', 'accounts/fireworks/routers/glm-5p3-flash-us'],
            'Fireworks: skipped a row it cannot read; ',
        ),
        (
            PRICING_MARKDOWN.replace('\\$4.50 / ', ''),
            ['accounts/fireworks/models/kimi-k3', 'accounts/fireworks/routers/glm-5p3-flash-us'],
            SKIPPED_KIMI_K3_FAST,
        ),
        (
            PRICING_MARKDOWN.replace(' | — |\n| [GLM', ' |\n| [GLM'),
            ['accounts/fireworks/models/kimi-k3', 'accounts/fireworks/routers/glm-5p3-flash-us'],
            SKIPPED_KIMI_K3_FAST,
        ),
    ],
)
def test_fireworks_reports_an_unreadable_row_and_reads_the_others(
    markdown: str, model_ids: list[str], note: str, capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_fireworks.parse_pricing_markdown(markdown)

    assert [model.id for model in models] == model_ids
    assert capsys.readouterr().out.startswith(f'{note}update it by hand. Unexpected Fireworks pricing row')


@pytest.mark.parametrize('unreadable_rates', ['\\$3.00 / ', '\\$4.50 / '], ids=['unreadable first', 'readable first'])
def test_fireworks_keeps_a_model_unchanged_when_one_of_its_rows_is_unreadable(
    unreadable_rates: str, capsys: pytest.CaptureFixture[str]
) -> None:
    markdown = PRICING_MARKDOWN.replace('Kimi K3 Fast', 'Kimi K3').replace(unreadable_rates, '')

    models = source_fireworks.parse_pricing_markdown(markdown)

    assert [model.id for model in models] == ['accounts/fireworks/routers/glm-5p3-flash-us']
    assert capsys.readouterr().out.startswith(
        'Fireworks: skipped a row it cannot read for accounts/fireworks/models/kimi-k3; update it by hand. '
    )


def test_fireworks_flex_row_is_a_router_model() -> None:
    url = 'https://app.fireworks.ai/models/fireworks/deepseek-v4p1-flash-1017'
    row = f'| [DeepSeek V4.1 Flash 1017 Flex]({url}) | \\$0.15 / \\$0.003 / \\$0.60 | — | — |\n'

    models = source_fireworks.parse_pricing_markdown(f'{source_fireworks.TABLE_HEADER}\n| - | - | - | - |\n{row}')

    assert [(model.id, model.name) for model in models] == [
        ('accounts/fireworks/routers/deepseek-v4p1-flash-1017-flex', 'DeepSeek V4.1 Flash 1017 Flex')
    ]


def test_fireworks_keeps_a_model_listed_twice_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    models = source_fireworks.parse_pricing_markdown(PRICING_MARKDOWN.replace('Kimi K3 Fast', 'Kimi K3'))

    assert [model.id for model in models] == ['accounts/fireworks/routers/glm-5p3-flash-us']
    assert capsys.readouterr().out == (
        'Fireworks: kept accounts/fireworks/models/kimi-k3 unchanged, the pricing page lists it more than once; '
        'update it by hand\n'
    )


@pytest.mark.vcr()
def test_fireworks_main_fetches_recorded_pricing_page(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    provider_path = tmp_path / 'fireworks.yml'
    provider_path.write_text(
        """\
id: fireworks
name: Fireworks
api_pattern: 'https://api\\.fireworks\\.ai'
models:
  - id: kimi-k3-fast
    match:
      equals: accounts/fireworks/routers/kimi-k3-fast
    prices: {input_mtok: 4, cache_read_mtok: 0.4, output_mtok: 20}
"""
    )

    source_fireworks.main(provider_path)

    assert capsys.readouterr().out == 'Fireworks prices updated: 29 added, 1 updated\n'
    provider = ProviderYaml(provider_path).provider
    fast = provider.find_model('accounts/fireworks/routers/kimi-k3-fast')
    assert fast is not None and isinstance(fast.prices, list)
    assert fast.prices[-1] == ConditionalPrice.model_validate(
        {
            'constraint': {'start_date': fast.prices_checked},
            'prices': {'input_mtok': '4.5', 'cache_read_mtok': '0.45', 'output_mtok': '22.5'},
        }
    )
    added = provider.find_model('accounts/fireworks/models/kimi-k3')
    assert added is not None and added.id == 'kimi-k3'


@pytest.mark.vcr()
def test_fireworks_main_keeps_the_tracked_models_in_sync(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('fireworks.yml')

    source_fireworks.main(provider_path)

    assert capsys.readouterr().out == 'Fireworks prices updated: 9 added, 21 updated\n'
