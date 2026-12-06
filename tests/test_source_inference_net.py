from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest

from prices import source_inference_net
from prices.prices_types import ModelPrice, StartDateConstraint
from prices.update import ProviderYaml

from .fixtures import ProviderSnapshot

DEEPSEEK_FLASH = {
    'id': 'deepseek-v4.1-flash',
    'context_length': 1040000,
    'pricing': {
        'prompt': '0.000000103000',
        'completion': '0.000000600000',
        'input_cache_read': '0.000000007000',
    },
}


def test_inference_net_parses_per_token_prices_and_skips_unpriced_or_bad_rows(
    capsys: pytest.CaptureFixture[str],
) -> None:
    duplicate_model = {
        'id': 'duplicate-model',
        'context_length': 32000,
        'pricing': {'prompt': '0.0000001', 'completion': '0.0000002'},
    }
    models = source_inference_net.parse_models(
        [
            DEEPSEEK_FLASH,
            duplicate_model,
            duplicate_model,
            {'id': '', 'pricing': {'prompt': '0.000001', 'completion': '0.000002'}},
            {'id': 'unpriced', 'pricing': {}},
            {'id': 'no-pricing-dict', 'pricing': None},
            {'id': 'zero-priced', 'pricing': {'prompt': '0', 'completion': '0'}},
            {'id': 'bad-decimal', 'pricing': {'prompt': 'not-a-number', 'completion': '0.000001'}},
            {'id': 'bad-type', 'pricing': {'prompt': True, 'completion': '0.000001'}},
            {'id': 'negative-price', 'pricing': {'prompt': '-0.000001', 'completion': '0.000001'}},
            {
                'id': 'inference-net/schematron-v2-small',
                'context_length': 0,
                'pricing': {'prompt': '0.000000050000', 'completion': '0.000000230000', 'input_cache_read': ''},
            },
        ]
    )

    assert [(model.id, model.context_window) for model in models] == [
        ('deepseek-v4.1-flash', 1040000),
        ('inference-net/schematron-v2-small', None),
    ]
    assert models[0].prices == ModelPrice(
        input_mtok=Decimal('0.103'),
        cache_read_mtok=Decimal('0.007'),
        output_mtok=Decimal('0.6'),
    )
    assert models[1].prices == ModelPrice(
        input_mtok=Decimal('0.05'),
        output_mtok=Decimal('0.23'),
    )
    stdout = capsys.readouterr().out
    assert 'duplicate model id' in stdout
    assert 'missing model id' in stdout
    assert 'invalid decimal price' in stdout
    assert 'unsupported price value' in stdout
    assert 'negative price' in stdout


def test_inference_net_adds_models_and_appends_dated_price_preserving_unreported_keys(tmp_path: Path) -> None:
    provider_path = tmp_path / 'inference_net.yml'
    provider_path.write_text(
        """\
id: inference-net
name: Inference.net
api_pattern: '^https://(?:us\\.)?api\\.inference\\.net(?:/|$)'
models:
  - id: deepseek-v4.1-flash
    match: {equals: deepseek-v4.1-flash}
    prices: {input_mtok: 0.2, cache_read_mtok: 0.02, output_mtok: 0.8, web_searches_kcount: 5}
"""
    )

    new_model = {
        'id': 'inference-net/schematron-v2-small',
        'context_length': 128000,
        'pricing': {'prompt': '0.000000050000', 'completion': '0.000000230000'},
    }
    assert ProviderYaml(provider_path).upsert_models(
        source_inference_net.parse_models([DEEPSEEK_FLASH, new_model]),
        source='Inference.net',
        min_count=1,
    ) == (1, 1)

    model = ProviderYaml(provider_path).provider.find_model('deepseek-v4.1-flash')
    assert model is not None
    assert isinstance(model.prices, list)
    assert model.prices[0].constraint is None
    assert model.prices[0].prices == ModelPrice.model_validate(
        {'input_mtok': '0.2', 'cache_read_mtok': '0.02', 'output_mtok': '0.8', 'web_searches_kcount': '5'}
    )
    assert model.prices[1].constraint == StartDateConstraint(start_date=date.today())
    assert model.prices[1].prices == ModelPrice.model_validate(
        {'input_mtok': '0.103', 'cache_read_mtok': '0.007', 'output_mtok': '0.6', 'web_searches_kcount': '5'}
    )
    new = ProviderYaml(provider_path).provider.find_model('inference-net/schematron-v2-small')
    assert new is not None
    assert new.prices == ModelPrice(input_mtok=Decimal('0.05'), output_mtok=Decimal('0.23'))


def test_inference_net_refuses_a_suspiciously_small_catalog(provider_snapshot: ProviderSnapshot) -> None:
    provider_path = provider_snapshot('inference_net.yml')

    with pytest.raises(RuntimeError, match='Inference.net returned only 0 priced models; expected at least 30'):
        ProviderYaml(provider_path).upsert_models(
            [], source='Inference.net', min_count=source_inference_net.MIN_MODEL_COUNT
        )


@pytest.mark.parametrize(
    ('payload', 'expected_error'),
    [
        ({'error': 'unexpected'}, 'missing a data list'),
        (['unexpected'], 'missing a data list'),
        ({'data': ['bad-entry']}, 'non-object catalog entry'),
    ],
)
def test_inference_net_rejects_unexpected_payload_shape(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, payload: object, expected_error: str
) -> None:
    class BadResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return payload

    def fake_get(*_args: object, **_kwargs: object) -> BadResponse:
        return BadResponse()

    monkeypatch.setattr(httpx2, 'get', fake_get)
    with pytest.raises(RuntimeError, match=expected_error):
        source_inference_net.main(tmp_path / 'inference_net.yml')


@pytest.mark.vcr()
def test_inference_net_main_fetches_recorded_models(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('inference_net.yml')

    source_inference_net.main(provider_path)

    assert capsys.readouterr().out == 'Inference.net prices updated: 0 added, 72 updated\n'
    provider = ProviderYaml(provider_path).provider
    deepseek = provider.find_model('deepseek-v4.1-flash')
    assert deepseek is not None
    assert deepseek.context_window == 1040000
    assert deepseek.prices == ModelPrice(
        input_mtok=Decimal('0.103'),
        cache_read_mtok=Decimal('0.007'),
        output_mtok=Decimal('0.6'),
    )
    schematron = provider.find_model('inference-net/schematron-v2-turbo')
    assert schematron is not None
    assert schematron.context_window == 128000
    assert schematron.prices == ModelPrice(
        input_mtok=Decimal('0.03'),
        output_mtok=Decimal('0.15'),
    )
