from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from prices import source_anthropic
from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice, PriceVariant, Tier, TieredPrices
from prices.update import ProviderYaml

from .fixtures import ProviderSnapshot

FAST_MODE_MODELS = ('claude-fable-5-2', 'claude-mythos-5-2', 'claude-opus-5-5', 'claude-opus-5', 'claude-opus-4-8')

PRICING_MARKDOWN = """\
## Model pricing

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---------------- | :-------------- | :-------------- | :----------------------- | :------------ |
| Claude Fable 5.1 | $10 / MTok | $12.50 / MTok | $20 / MTok | $0.25 / MTok<sup>1</sup> | $50 / MTok |
| Claude Mythos 5.1 ([limited availability](https://support.claude.com/en/articles/14604842)) | $10 / MTok | $12.50 / MTok | $20 / MTok | $0.25 / MTok | $50 / MTok |
| Claude Opus 4 ([retired, except on Google Cloud](https://platform.claude.com/docs/en/about-claude/model-deprecations)) | $15 / MTok | $18.75 / MTok | $30 / MTok | $1.50 / MTok | $75 / MTok |
| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |
| Claude Haiku 5.5 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |
| Claude Haiku 3.5 | $0.80 / MTok | $1 / MTok | $1.60 / MTok | $0.08 / MTok | $4 / MTok |

## Cloud platform pricing
"""


def test_anthropic_parses_model_ids_cache_writes_and_long_prompt_tiers() -> None:
    fable, opus, haiku, haiku_3_5 = source_anthropic.parse_pricing_markdown(PRICING_MARKDOWN)

    assert (fable.id, fable.prices_checked) == ('claude-fable-5-1', date.today())
    assert fable.prices == ModelPrice.model_validate(
        {
            'input_mtok': Decimal('10'),
            'cache_write_mtok': Decimal('12.50'),
            'cache_write_1h_mtok': Decimal('20'),
            'cache_read_mtok': Decimal('0.25'),
            'output_mtok': Decimal('50'),
        }
    )
    assert (opus.id, haiku_3_5.id) == ('claude-opus-4-0', 'claude-3-5-haiku-latest')

    def tiered(base: str, price: str) -> TieredPrices:
        return TieredPrices(base=Decimal(base), tiers=[Tier(start=100_000, price=Decimal(price))])

    assert haiku.id == 'claude-haiku-5-5'
    assert haiku.prices == ModelPrice.model_validate(
        {
            'input_mtok': tiered('0.10', '0.50'),
            'cache_write_mtok': tiered('0.125', '0.625'),
            'cache_write_1h_mtok': tiered('0.20', '1'),
            'cache_read_mtok': tiered('0.01', '0.05'),
            'output_mtok': tiered('0.50', '2.50'),
        }
    )


HAIKU_UP_TO = '| Claude Haiku 5.5 (for prompts up to 100,000 tokens) |'
HAIKU_OVER = '| Claude Haiku 5.5 (for prompts over 100,000 tokens) |'


def test_anthropic_rejects_a_page_without_a_pricing_table() -> None:
    with pytest.raises(RuntimeError, match='Anthropic pricing page has no model pricing table'):
        source_anthropic.parse_pricing_markdown('# Pricing\n')


SKIPPED = 'Anthropic: skipped a row it cannot read; update it by hand. '
HAIKU_3_5_RATES = '$0.80 / MTok | $1 / MTok | $1.60 / MTok | $0.08 / MTok | $4 / MTok |'


def skipped_for(model_id: str) -> str:
    return f'Anthropic: skipped a row it cannot read for {model_id}; update it by hand. '


@pytest.mark.parametrize(
    ('markdown', 'notes', 'model_ids'),
    [
        (
            PRICING_MARKDOWN.replace('| Claude Haiku 3.5 |', '| Haiku 3.5 |'),
            [f'{SKIPPED}Unexpected Anthropic pricing row: | Haiku 3.5 | {HAIKU_3_5_RATES}'],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            # A row with an unknown qualifier, such as introductory pricing, is not the model's standard price.
            PRICING_MARKDOWN.replace('| Claude Haiku 3.5 |', '| Claude Haiku 3.5 (introductory pricing) |'),
            [
                f'{skipped_for("claude-3-5-haiku-latest")}Unexpected Anthropic pricing row: '
                f'| Claude Haiku 3.5 (introductory pricing) | {HAIKU_3_5_RATES}'
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            # The standard row does not price the model alone when a qualified row of it is unreadable.
            PRICING_MARKDOWN.replace(
                '\n\n## Cloud', f'\n| Claude Haiku 3.5 (introductory pricing) | {HAIKU_3_5_RATES}\n\n## Cloud'
            ),
            [
                f'{skipped_for("claude-3-5-haiku-latest")}Unexpected Anthropic pricing row: '
                f'| Claude Haiku 3.5 (introductory pricing) | {HAIKU_3_5_RATES}'
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            PRICING_MARKDOWN.replace('| $1.60 / MTok |', '|'),
            [
                f'{skipped_for("claude-3-5-haiku-latest")}Unexpected Anthropic pricing row: '
                '| Claude Haiku 3.5 | $0.80 / MTok | $1 / MTok | $0.08 / MTok | $4 / MTok |'
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            PRICING_MARKDOWN.replace('$0.80 / MTok', 'N/A'),
            [
                f"{skipped_for('claude-3-5-haiku-latest')}Unexpected Anthropic price 'N/A' in row: "
                '| Claude Haiku 3.5 | N/A | $1 / MTok | $1.60 / MTok | $0.08 / MTok | $4 / MTok |'
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            # A readable copy of a model's row does not price the model when another copy is unreadable.
            PRICING_MARKDOWN.replace('| Claude Haiku 3.5 | $0.80 / MTok', '| Claude Fable 5.1 | N/A'),
            [
                f"{skipped_for('claude-fable-5-1')}Unexpected Anthropic price 'N/A' in row: "
                '| Claude Fable 5.1 | N/A | $1 / MTok | $1.60 / MTok | $0.08 / MTok | $4 / MTok |'
            ],
            ['claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            # An unreadable long-context row leaves its model unchanged rather than priced without the tier.
            PRICING_MARKDOWN.replace(HAIKU_UP_TO, '| Claude Haiku 5.5 |').replace(
                '| $0.50 / MTok | $0.625', '| N/A | $0.625'
            ),
            [
                f"{skipped_for('claude-haiku-5-5')}Unexpected Anthropic price 'N/A' in row: "
                f'{HAIKU_OVER} N/A | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |'
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-3-5-haiku-latest'],
        ),
        (
            PRICING_MARKDOWN.replace('over 100,000', 'over ,'),
            [f"{skipped_for('claude-haiku-5-5')}invalid literal for int() with base 10: ''"],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-3-5-haiku-latest'],
        ),
        (
            PRICING_MARKDOWN.replace('Claude Haiku 3.5', 'Claude Fable 5.1'),
            ['Anthropic: kept claude-fable-5-1 unchanged, the pricing page lists it more than once; update it by hand'],
            ['claude-opus-4-0', 'claude-haiku-5-5'],
        ),
        (
            PRICING_MARKDOWN.replace(HAIKU_OVER, HAIKU_UP_TO),
            ['Anthropic: kept claude-haiku-5-5 unchanged, the pricing page lists it more than once; update it by hand'],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-3-5-haiku-latest'],
        ),
        (
            PRICING_MARKDOWN.replace('over 100,000', 'over 200,000'),
            [
                f'{skipped_for("claude-haiku-5-5")}'
                'Anthropic pricing rows for claude-haiku-5-5 do not pair a base and a long-context rate'
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-3-5-haiku-latest'],
        ),
        (
            PRICING_MARKDOWN.replace(HAIKU_UP_TO, '| Claude Haiku 5 (for prompts up to 100,000 tokens) |'),
            [
                f'{skipped_for("claude-haiku-5")}'
                'Anthropic pricing rows for claude-haiku-5 do not pair a base and a long-context rate',
                f'{SKIPPED}Anthropic long-context rows without a base row: claude-haiku-5-5',
            ],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-3-5-haiku-latest'],
        ),
        (
            PRICING_MARKDOWN.replace(HAIKU_UP_TO, '| Claude Haiku 5 |'),
            [f'{SKIPPED}Anthropic long-context rows without a base row: claude-haiku-5-5'],
            ['claude-fable-5-1', 'claude-opus-4-0', 'claude-haiku-5', 'claude-3-5-haiku-latest'],
        ),
    ],
)
def test_anthropic_reports_an_unreadable_row_and_reads_the_others(
    markdown: str, notes: list[str], model_ids: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_anthropic.parse_pricing_markdown(markdown)

    assert [model.id for model in models] == model_ids
    assert capsys.readouterr().out == ''.join(f'{note}\n' for note in notes)


def test_anthropic_skips_a_limited_availability_model_whatever_its_note_adds(
    capsys: pytest.CaptureFixture[str],
) -> None:
    markdown = PRICING_MARKDOWN.replace('[limited availability]', '[limited availability in the US]')

    assert source_anthropic.parse_pricing_markdown(markdown) == source_anthropic.parse_pricing_markdown(
        PRICING_MARKDOWN
    )
    assert capsys.readouterr().out == ''


@pytest.mark.vcr()
def test_anthropic_main_fetches_recorded_pricing_page(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('anthropic.yml')

    fast_variants_before = _fast_variants(provider_path)

    source_anthropic.main(provider_path)

    assert capsys.readouterr().out == 'Anthropic prices updated: 0 added, 18 updated\n'
    assert set(fast_variants_before) == set(FAST_MODE_MODELS)
    assert _fast_variants(provider_path) == fast_variants_before


def test_anthropic_standard_rate_change_dates_a_matching_fast_mode_rate(provider_snapshot: ProviderSnapshot) -> None:
    provider_path = provider_snapshot('anthropic.yml')
    [current_fast] = _fast_variants(provider_path)['claude-fable-5-2']
    rates = {'input_mtok': 6, 'cache_write_mtok': 7.5, 'cache_write_1h_mtok': 12, 'cache_read_mtok': 0.15}
    model = ModelInfo(
        id='claude-fable-5-2',
        match=ClauseEquals(equals='claude-fable-5-2'),
        prices=ModelPrice.model_validate(rates | {'output_mtok': 30}),
        prices_checked=date(2026, 12, 1),
    )

    ProviderYaml(provider_path).upsert_models([model], source='Anthropic', min_count=1)

    dated_fast, kept_fast = _fast_variants(provider_path)['claude-fable-5-2']
    assert kept_fast == current_fast
    assert dated_fast.constraint is not None and dated_fast.constraint.model_dump() == {'start_date': date(2026, 12, 1)}
    assert dated_fast.prices == ModelPrice.model_validate(
        {'input_mtok': 12, 'cache_write_mtok': 15, 'cache_write_1h_mtok': 24, 'cache_read_mtok': 0.3, 'output_mtok': 60}
    )


def _fast_variants(provider_path: Path) -> dict[str, list[PriceVariant]]:
    return {
        model.id: fast
        for model in ProviderYaml(provider_path).provider.models
        if (fast := [variant for variant in model.price_variants or () if variant.when == {'speed': 'fast'}])
    }
