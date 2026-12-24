from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import time_machine

from prices import source_together
from prices.prices_types import ModelPrice, Provider

from .fixtures import ProviderSnapshot

MODELS_MARKDOWN = f"""\
## Chat models

{source_together.TABLE_HEADER}
| :- | :- | :- | :- | :- | :- | :- | :- | :- | :- |
| DeepSeek | DeepSeek V4.1 Flash | deepseek-ai/DeepSeek-V4.1-Flash | 1000000 | \\$0.30 | \\$0.006 | \\$1.20 | FP8 | Yes | Yes |
| Qwen | Qwen3.7 Max | Qwen/Qwen3.7-Max | - | \\$2.50 | - | \\$7.50 | - | Yes | Yes |
| Together AI | Tev1 4B | together/Tev1-4B | 32768 | \\$0.042 | - | Free | - | - | - |
| Prism ML | Bonsai 27B | Prism-ML/Bonsai-27B | 262144 | Free | - | Free | - | Yes | Yes |

**Chat model examples**

## Image models

| Organization | Model name | Model string for API | Unit | Price | Output per \\$1 |
| :- | :- | :- | :- | :- | :- |
| Black Forest Labs | Flux | black-forest-labs/FLUX | `megapixel` | \\$0.08 | 12 megapixels |
"""


def test_together_parses_chat_models_and_skips_free_ones() -> None:
    models = source_together.parse_models_markdown(MODELS_MARKDOWN)

    assert [(model.id, model.name, model.context_window) for model in models] == [
        ('deepseek-ai/DeepSeek-V4.1-Flash', 'DeepSeek V4.1 Flash', 1_000_000),
        ('Qwen/Qwen3.7-Max', 'Qwen3.7 Max', None),
        ('together/Tev1-4B', 'Tev1 4B', 32_768),
    ]
    assert [model.prices for model in models] == [
        ModelPrice(input_mtok=Decimal('0.30'), cache_read_mtok=Decimal('0.006'), output_mtok=Decimal('1.20')),
        ModelPrice(input_mtok=Decimal('2.50'), output_mtok=Decimal('7.50')),
        ModelPrice(input_mtok=Decimal('0.042')),
    ]
    assert models[0].prices_checked == date.today()


@pytest.mark.skipif(not hasattr(time, 'tzset'), reason='changing the local timezone requires tzset')
def test_together_prices_checked_uses_local_date() -> None:
    local_midnight = datetime(2026, 12, 14, 0, 30, tzinfo=ZoneInfo('Asia/Kolkata'))
    with time_machine.travel(local_midnight, tick=False):
        models = source_together.parse_models_markdown(MODELS_MARKDOWN)

    assert {model.prices_checked for model in models} == {local_midnight.date()}


@pytest.mark.parametrize('input_cell', [r'\$0.042', 'Free'])
def test_together_reports_free_cells_that_would_leave_a_paid_rate(
    input_cell: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider_path = tmp_path / 'together.yml'
    provider_path.write_text(
        """\
id: together
name: Together AI
api_pattern: 'https://api.together.xyz'
models:
  - id: together/Tev1-4B
    match:
      equals: together/Tev1-4B
    prices:
      input_mtok: 0.042
      cache_read_mtok: 0.01
      output_mtok: 0.10
"""
    )
    notes = tmp_path / 'notes.txt'
    monkeypatch.setenv('PRICE_UPDATE_NOTES', str(notes))
    markdown = MODELS_MARKDOWN.replace(r'\$0.042', input_cell)

    def get_markdown(_url: str) -> str:
        return markdown

    monkeypatch.setattr(source_together, 'get_markdown', get_markdown)
    monkeypatch.setattr(source_together, 'MIN_MODEL_COUNT', 1)
    source_together.main(provider_path)

    fields = 'input, output' if input_cell == 'Free' else 'output'
    assert notes.read_text() == (
        f'Together lists {fields} as Free for together/Tev1-4B; record the free rate by hand\n'
    )


def test_together_does_not_report_a_future_paid_rate_as_active(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    notes = tmp_path / 'notes.txt'
    monkeypatch.setenv('PRICE_UPDATE_NOTES', str(notes))
    provider = Provider.model_validate(
        {
            'id': 'together',
            'name': 'Together AI',
            'api_pattern': 'https://api.together.xyz',
            'models': [
                {
                    'id': 'together/Tev1-4B',
                    'match': {'equals': 'together/Tev1-4B'},
                    'prices': [
                        {'prices': {'input_mtok': Decimal('0.042')}},
                        {
                            'constraint': {'start_date': date.today() + timedelta(days=1)},
                            'prices': {'output_mtok': Decimal('0.10')},
                        },
                    ],
                }
            ],
        }
    )
    models = source_together.parse_models_markdown(MODELS_MARKDOWN, provider=provider)
    assert any(model.id == 'together/Tev1-4B' for model in models)
    assert not notes.exists()


@pytest.mark.parametrize(
    ('start', 'end', 'when', 'expect_note'),
    [
        ('01:00:00+02:00', '03:00:00+02:00', '2026-12-13T22:59:59Z', False),
        ('01:00:00+02:00', '03:00:00+02:00', '2026-12-13T23:00:00Z', True),
        ('01:00:00+02:00', '03:00:00+02:00', '2026-12-14T00:59:59Z', True),
        ('01:00:00+02:00', '03:00:00+02:00', '2026-12-14T01:00:00Z', False),
        ('10:00:00Z', '12:00:00Z', '2026-12-13T11:00:00Z', True),
        ('10:00:00Z', '12:00:00Z', '2026-12-13T12:00:00Z', False),
    ],
)
def test_together_respects_the_current_daily_rate(
    start: str, end: str, when: str, expect_note: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notes = tmp_path / 'notes.txt'
    monkeypatch.setenv('PRICE_UPDATE_NOTES', str(notes))
    provider = Provider.model_validate(
        {
            'id': 'together',
            'name': 'Together AI',
            'api_pattern': 'https://api.together.xyz',
            'models': [
                {
                    'id': 'together/Tev1-4B',
                    'match': {'equals': 'together/Tev1-4B'},
                    'prices': [
                        {'prices': {'input_mtok': Decimal('0.042')}},
                        {
                            'constraint': {'start_time': start, 'end_time': end},
                            'prices': {'output_mtok': Decimal('0.10')},
                        },
                    ],
                }
            ],
        }
    )
    with time_machine.travel(when, tick=False):
        source_together.parse_models_markdown(MODELS_MARKDOWN, provider=provider)
    assert notes.exists() == expect_note


@pytest.mark.parametrize(
    ('markdown', 'error'),
    [
        ('## Image models\n', 'no chat models table in the expected shape'),
        (MODELS_MARKDOWN.replace('| Structured outputs |', '|'), 'no chat models table in the expected shape'),
    ],
)
def test_together_rejects_an_unexpected_models_page(markdown: str, error: str) -> None:
    with pytest.raises(RuntimeError, match=error):
        source_together.parse_models_markdown(markdown)


@pytest.mark.parametrize(
    ('markdown', 'error'),
    [
        (MODELS_MARKDOWN.replace('| FP8 | Yes | Yes |', '| FP8 |'), 'Unexpected Together chat model row'),
        (MODELS_MARKDOWN.replace('\\$1.20', '\\$1.20 per M'), "Unexpected Together price '\\\\$1.20 per M'"),
        (MODELS_MARKDOWN.replace('| 1000000 |', '| 1M |'), "Unexpected Together context length '1M'"),
    ],
)
def test_together_reports_an_unreadable_row_and_reads_the_others(
    markdown: str, error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_together.parse_models_markdown(markdown)

    assert [model.id for model in models] == ['Qwen/Qwen3.7-Max', 'together/Tev1-4B']
    assert capsys.readouterr().out.startswith(f'Together: skipped a row it cannot read; update it by hand. {error}')


@pytest.mark.vcr()
def test_together_main_fetches_recorded_models_page(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('together.yml')

    source_together.main(provider_path)

    assert capsys.readouterr().out == 'Together prices updated: 0 added, 20 updated\n'
