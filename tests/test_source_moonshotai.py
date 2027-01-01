from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from prices import source_moonshotai
from prices.prices_types import ClauseStartsWith, ModelPrice
from prices.update import ProviderYaml

from .fixtures import ProviderSnapshot


def tooltip(label: str) -> str:
    return f'_jsx(Tooltip,{{tip:`About {label}.`,children:`{label}`}})'


def link(model_id: str) -> str:
    return f'_jsx(_components.a,{{href:`/guide/{model_id}-quickstart`,children:`{model_id}`}})'


K3_COLUMNS = (
    '{title:`Model`,width:`25%`},{title:`Input`,width:`15%`},{title:`Output`,width:`15%`},'
    f'{{title:{tooltip("Cached Input")},width:`15%`}},{{title:{tooltip("5m writes")},width:`15%`}},'
    f'{{title:{tooltip("1h writes")},width:`15%`}}'
)
K3_ROW = f'[{link("kimi-k3")},`$3.00 / MTok`,`$15.00 / MTok`,`$0.30 / MTok`,`$3.00 / MTok`,`$6.00 / MTok`]'
K2_COLUMNS = (
    '{title:`Model`,width:`34%`},{title:`Input`,width:`22%`},{title:`Output`,width:`22%`},'
    f'{{title:{tooltip("Cached Input")},width:`22%`}}'
)
K2_ROW = f'[{link("kimi-k2.6")},`$0.95 / MTok`,`$4.00 / MTok`,`$0.16 / MTok`]'
K2_REORDERED_COLUMNS = (
    f'{{title:`Model`,width:`34%`}},{{title:{tooltip("Cached Input")},width:`22%`}},'
    '{title:`Output`,width:`22%`},{title:`Input`,width:`22%`}'
)
K2_REORDERED_ROW = f'[{link("kimi-k2.6")},`$0.16 / MTok`,`$4.00 / MTok`,`$0.95 / MTok`]'


def section(context: str, columns: str, *rows: str) -> str:
    return (
        f'_jsx(_components.p,{{children:`All models support a {context}-token context window.`}}),`\\n`,'
        f'_jsx(DocTable,{{className:`doc-table-bordered`,columns:[{columns}],rows:[{",".join(rows)}]}})}}),`\\n`,'
    )


def test_moonshot_maps_columns_by_title_and_reads_each_sections_context_window() -> None:
    models = source_moonshotai.parse_pricing_page(
        section('1,048,576', K3_COLUMNS, K3_ROW) + section('262,144', K2_REORDERED_COLUMNS, K2_REORDERED_ROW)
    )

    assert [(model.id, model.context_window) for model in models] == [('kimi-k3', 1048576), ('kimi-k2.6', 262144)]
    assert models[0].prices == ModelPrice.model_validate(
        {
            'input_mtok': '3',
            'cache_read_mtok': '0.3',
            'cache_write_mtok': '3',
            'cache_write_1h_mtok': '6',
            'output_mtok': '15',
        }
    )
    assert models[1].prices == ModelPrice(
        input_mtok=Decimal('0.95'), cache_read_mtok=Decimal('0.16'), output_mtok=Decimal('4')
    )
    assert models[1].prices_checked == date.today()


def test_moonshot_reads_rows_before_another_table_property() -> None:
    first = section('1,048,576', K3_COLUMNS, K3_ROW).replace(']]}', ']],striped:true}')
    second = section('262,144', K2_REORDERED_COLUMNS, K2_REORDERED_ROW)
    models = source_moonshotai.parse_pricing_page(first + second)

    assert [(model.id, model.context_window) for model in models] == [('kimi-k3', 1048576), ('kimi-k2.6', 262144)]


@pytest.mark.parametrize(
    ('page', 'error'),
    [
        ('<table><tbody /></table>', 'has no DocTable price tables'),
        (
            section('262,144', K2_COLUMNS.replace('`Output`', '`Batch`'), K2_ROW),
            'Unexpected Moonshot AI pricing columns',
        ),
        (
            section('262,144', K2_COLUMNS.replace('{title:`Output`,width:`22%`},', ''), K2_ROW),
            'Unexpected Moonshot AI pricing columns',
        ),
        (
            section('262,144', K2_COLUMNS.replace('`Output`', '`Input`'), K2_ROW),
            'Unexpected Moonshot AI pricing columns',
        ),
        (section('262,144', K2_COLUMNS, K2_ROW).replace('All models support', 'All models have'), 'no context window'),
    ],
)
def test_moonshot_rejects_unexpected_tables(page: str, error: str) -> None:
    with pytest.raises(RuntimeError, match=error):
        source_moonshotai.parse_pricing_page(page)


@pytest.mark.parametrize(
    ('row', 'error'),
    [
        (K2_ROW.replace(',`$0.16 / MTok`', ''), 'Unexpected Moonshot AI pricing row: '),
        (K2_ROW.replace('`kimi-k2.6`', '`Kimi K2.6`'), 'Unexpected Moonshot AI pricing row: '),
        (K2_ROW.replace('`$4.00 / MTok`', '`-`'), 'Unexpected Moonshot AI Output for kimi-k2.6: -'),
    ],
)
def test_moonshot_reports_an_unreadable_row_and_reads_the_others(
    row: str, error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_moonshotai.parse_pricing_page(
        section('262,144', K2_COLUMNS, row, K2_ROW.replace('kimi-k2.6', 'kimi-k2.5'))
    )

    assert [model.id for model in models] == ['kimi-k2.5']
    assert capsys.readouterr().out.startswith(f'Moonshot AI: skipped a row it cannot read; update it by hand. {error}')


@pytest.mark.vcr()
def test_moonshot_main_fetches_recorded_pricing_page(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('moonshotai.yml')

    source_moonshotai.main(provider_path)

    assert capsys.readouterr().out == 'Moonshot AI prices updated: 0 added, 6 updated\n'
    provider = ProviderYaml(provider_path).provider
    pro = provider.find_model('kimi-k3.1-pro')
    assert pro is not None
    assert pro.context_window == 1048576
    assert pro.prices == ModelPrice.model_validate(
        {
            'input_mtok': '2',
            'cache_read_mtok': '0.2',
            'cache_write_mtok': '2',
            'cache_write_1h_mtok': '4',
            'output_mtok': '10',
        }
    )
    highspeed = provider.find_model('kimi-k3.1-pro-highspeed')
    assert highspeed is not None
    assert highspeed.prices == ModelPrice.model_validate(
        {
            'input_mtok': '4',
            'cache_read_mtok': '0.2',
            'cache_write_mtok': '4',
            'cache_write_1h_mtok': '8',
            'output_mtok': '20',
        }
    )
    kimi_k26 = provider.find_model('kimi-k2.6')
    assert kimi_k26 is not None
    assert kimi_k26.match == ClauseStartsWith(starts_with='kimi-k2.6')
