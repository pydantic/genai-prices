from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from prices import source_databricks
from prices.prices_types import ModelPrice

from .fixtures import ProviderSnapshot

TABLE = (
    '<h2>Foundation Model Serving DBU rates</h2><h3>Pay Per Token</h3><table><thead><tr><th>Model</th>'
    '<th>Pay Per Token (DBU Per 1M Tokens)</th></tr></thead><tbody>'
    '<tr><td>Kimi K3 ⌖</td><td style="text-align:right;">42.857</td><td>214.286</td><td>4.286</td></tr>'
    '<tr><td>GLM-5.2, 5.3</td><td>20.000</td><td>62.857</td><td>3.714</td></tr>'
    '<tr><td>BGE Large</td><td>1.429</td><td>-</td><td>-</td></tr>'
    '<tr><td>Brand New Model</td><td>1.000</td><td>2.000</td><td>-</td></tr>'
    '</tbody></table><h3>Priority Pay Per Token</h3><table><tbody>'
    '<tr><td>Kimi K3 ⌖</td><td>75.000</td><td>375.000</td><td>7.500</td></tr></tbody></table>'
)


def page_data(table: str = TABLE, clouds: list[str] | None = None) -> dict[str, Any]:
    def block(table: str, clouds: list[str]) -> dict[str, Any]:
        return {
            'fieldItem': {'entity': {'fieldPricingClouds': clouds}},
            'fieldDescription': {'processed': table},
        }

    return {
        'result': {
            'data': {
                'fieldItems': [
                    {'fieldDescription': None, 'fieldItem': None},
                    block(table.replace('62.857', '99.000'), ['azure']),
                    block(table, clouds or ['aws', 'google']),
                ]
            }
        }
    }


def test_databricks_converts_dbu_rates_to_usd(capsys: pytest.CaptureFixture[str]) -> None:
    models = source_databricks.parse_page_data(page_data())

    assert {model.id: model.prices for model in models} == {
        'databricks-kimi-k3': ModelPrice(
            input_mtok=Decimal('3.000'), output_mtok=Decimal('15.000'), cache_read_mtok=Decimal('0.300')
        ),
        'databricks-glm-5-2': ModelPrice(
            input_mtok=Decimal('1.400'), output_mtok=Decimal('4.400'), cache_read_mtok=Decimal('0.260')
        ),
        'databricks-glm-5-3': ModelPrice(
            input_mtok=Decimal('1.400'), output_mtok=Decimal('4.400'), cache_read_mtok=Decimal('0.260')
        ),
        'databricks-bge-large-en': ModelPrice(input_mtok=Decimal('0.100')),
    }
    assert [model.id for model in models if model.match.is_match('system.ai.glm-5-3')] == ['databricks-glm-5-3']
    assert capsys.readouterr().out == (
        "Databricks: skipped 'Brand New Model', it has no known serving endpoint; add it to MODEL_IDS by hand\n"
    )


def test_databricks_maps_deepseek_v4_1_flash_1017_rows_to_their_endpoints() -> None:
    table = (
        '<h3>Pay Per Token</h3><table><thead><tr><th>Pay Per Token (DBU Per 1M Tokens)</th></tr></thead><tbody>'
        '<tr><td>DeepSeek V4.1 Flash (1017)</td><td>4.286</td><td>17.143</td><td>0.100</td></tr>'
        '<tr><td>DeepSeek V4.1 Flash (1017) Fast</td><td>8.571</td><td>34.286</td><td>0.200</td></tr>'
        '</tbody></table>'
    )

    models = source_databricks.parse_page_data(page_data(table))

    assert {model.id: model.prices for model in models} == {
        'databricks-deepseek-v4-1-flash-1017': ModelPrice(
            input_mtok=Decimal('0.300'), output_mtok=Decimal('1.200'), cache_read_mtok=Decimal('0.007')
        ),
        'databricks-deepseek-v4-1-flash-1017-fast': ModelPrice(
            input_mtok=Decimal('0.600'), output_mtok=Decimal('2.400'), cache_read_mtok=Decimal('0.014')
        ),
    }


@pytest.mark.parametrize(
    ('data', 'error'),
    [
        (page_data(clouds=['azure']), 'Expected one Databricks AWS pay-per-token table, found 0'),
        (page_data(TABLE.replace('<tbody>', '<tbody >')), 'Databricks pay-per-token table has no body'),
    ],
)
def test_databricks_rejects_an_unexpected_pricing_table(data: dict[str, Any], error: str) -> None:
    with pytest.raises(RuntimeError, match=error):
        source_databricks.parse_page_data(data)


@pytest.mark.parametrize(
    ('data', 'error', 'model_ids'),
    [
        (
            page_data(TABLE.replace('<td>-</td><td>-</td>', '<td>-</td>')),
            'Unexpected Databricks pricing row',
            ['databricks-kimi-k3', 'databricks-glm-5-2', 'databricks-glm-5-3'],
        ),
        (
            page_data(TABLE.replace('20.000', '20 DBU')),
            "Unexpected Databricks DBU rate '20 DBU'",
            ['databricks-kimi-k3', 'databricks-bge-large-en'],
        ),
    ],
)
def test_databricks_reports_an_unreadable_row_and_reads_the_others(
    data: dict[str, Any], error: str, model_ids: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_databricks.parse_page_data(data)

    assert [model.id for model in models] == model_ids
    assert capsys.readouterr().out.startswith(f'Databricks: skipped a row it cannot read; update it by hand. {error}')


@pytest.mark.vcr()
def test_databricks_main_fetches_recorded_page_data(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('databricks.yml')

    source_databricks.main(provider_path)

    assert capsys.readouterr().out == 'Databricks prices updated: 0 added, 20 updated\n'
