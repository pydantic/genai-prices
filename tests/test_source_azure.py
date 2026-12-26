from __future__ import annotations

import time
from contextlib import nullcontext
from datetime import date, timedelta
from decimal import Decimal
from email.utils import format_datetime
from typing import Any

import httpx2
import pytest

from prices import source_azure
from prices.prices_types import ModelPrice

from .fixtures import IMPORT_TIME, ProviderSnapshot


def _items() -> list[dict[str, Any]]:
    return [
        {'meterName': meter, 'unitOfMeasure': '1K', 'retailPrice': 0.0011}
        for meters in source_azure.METERS.values()
        for meter in meters.values()
    ]


def test_azure_parses_mapped_meters_into_per_million_rates() -> None:
    models = source_azure.parse_retail_prices(
        [
            *_items()[:-1],
            {'meterName': 'text-embedding-3-small-glbl Tokens', 'unitOfMeasure': '1M', 'retailPrice': 60.0},
        ]
    )

    assert [model.id for model in models] == list(source_azure.METERS)
    assert models[1].prices == ModelPrice(
        input_mtok=Decimal('1.1'), cache_read_mtok=Decimal('1.1'), output_mtok=Decimal('1.1')
    )
    assert repr(models[-1].prices) == repr(ModelPrice(input_mtok=Decimal('60')))
    assert models[0].prices_checked == date.today()


SKIPPED = 'Azure: skipped a row it cannot read; update it by hand. '
NO_ADA_METER = (
    'Azure: skipped a row it cannot read for ada; update it by hand. Azure retail prices have no meter '
    "'embedding-ada-glbl Tokens' for ada\n"
)
ADA_UNIT = f"{SKIPPED}Unexpected Azure unit '1/Hour' for meter 'embedding-ada-glbl Tokens'\n"
ADA_METER_TWICE = (
    "Azure: kept ada unchanged, the retail prices list meter 'embedding-ada-glbl Tokens' more than once; "
    'update it by hand\n'
)
UNREADABLE_ADA = {**_items()[0], 'unitOfMeasure': '1/Hour'}
UNPRICED_ADA = {key: value for key, value in _items()[0].items() if key != 'retailPrice'}


@pytest.mark.parametrize(
    ('items', 'notes'),
    [
        (_items()[1:], NO_ADA_METER),
        ([*_items(), _items()[0]], ADA_METER_TWICE),
        ([UNREADABLE_ADA, *_items()[1:]], f'{ADA_UNIT}{NO_ADA_METER}'),
        ([UNREADABLE_ADA, *_items()], f'{ADA_UNIT}{ADA_METER_TWICE}'),
        ([*_items(), UNREADABLE_ADA], ADA_METER_TWICE),
        ([UNPRICED_ADA, *_items()[1:]], f"{SKIPPED}KeyError: 'retailPrice'\n{NO_ADA_METER}"),
    ],
)
def test_azure_reports_an_unreadable_meter_and_reads_the_other_models(
    items: list[dict[str, Any]], notes: str, capsys: pytest.CaptureFixture[str]
) -> None:
    models = source_azure.parse_retail_prices(items)

    assert [model.id for model in models] == list(source_azure.METERS)[1:]
    assert capsys.readouterr().out == notes


@pytest.mark.vcr()
def test_azure_main_fetches_recorded_retail_prices(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('azure.yml')

    source_azure.main(provider_path)

    assert capsys.readouterr().out == 'Azure prices updated: 0 added, 15 updated\n'


def _failure(status: int, **headers: str) -> httpx2.Response:
    return httpx2.Response(
        status,
        headers={name.replace('_', '-'): value for name, value in headers.items()},
        request=httpx2.Request('GET', source_azure.PRICES_URL),
    )


@pytest.mark.parametrize(
    ('failures', 'sleeps', 'error'),
    [
        pytest.param([_failure(429, Retry_After='30')] * 2, [30, 30], None, id='retry-after-seconds'),
        pytest.param(
            [_failure(503, Retry_After=format_datetime(IMPORT_TIME + timedelta(seconds=45), usegmt=True))],
            [45],
            None,
            id='retry-after-date',
        ),
        pytest.param(
            [_failure(503, Retry_After=format_datetime((IMPORT_TIME + timedelta(seconds=45)).replace(tzinfo=None)))],
            [45],
            None,
            id='retry-after-date-without-timezone',
        ),
        pytest.param([_failure(500), _failure(502)], [10, 60], None, id='server-error-without-retry-after'),
        pytest.param([httpx2.ReadTimeout('timed out')], [10], None, id='timeout'),
        pytest.param([_failure(500)] * 3, [10, 60], '500 Internal Server Error', id='persistent-server-error'),
        pytest.param([httpx2.ReadTimeout('timed out')] * 3, [10, 60], 'timed out', id='persistent-timeout'),
        pytest.param([_failure(503, Retry_After='3600')], [], '503 Service Unavailable', id='retry-after-too-long'),
        pytest.param([_failure(404)], [], '404 Not Found', id='permanent-error'),
    ],
)
def test_azure_main_retries_transient_failures(
    monkeypatch: pytest.MonkeyPatch,
    provider_snapshot: ProviderSnapshot,
    failures: list[httpx2.Response | httpx2.ReadTimeout],
    sleeps: list[float],
    error: str | None,
) -> None:
    provider_path = provider_snapshot('azure.yml')
    remaining = failures.copy()
    slept: list[float] = []

    def get(url: str, params: dict[str, str], **_: object) -> httpx2.Response:
        if remaining:
            failure = remaining.pop(0)
            if isinstance(failure, httpx2.ReadTimeout):
                raise failure
            return failure
        items = [item for item in _items() if f"meterName eq '{item['meterName']}'" in params['$filter']]
        return httpx2.Response(200, json={'Items': items}, request=httpx2.Request('GET', url))

    monkeypatch.setattr(httpx2, 'get', get)
    monkeypatch.setattr(time, 'sleep', slept.append)

    with pytest.raises(httpx2.HTTPError, match=error) if error else nullcontext():
        source_azure.main(provider_path)
    assert slept == sleeps
