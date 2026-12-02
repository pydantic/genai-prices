from decimal import Decimal
from typing import Any

import pytest

from genai_prices import Usage, calc_price, extract_usage


@pytest.mark.parametrize(
    ('model', 'input_brl', 'cache_brl', 'output_brl'),
    [
        ('s5', '0.50', '0.05', '2.50'),
        ('s5-nano', '0.10', '0.01', '0.60'),
        ('s5-br-sp', '0.65', '0.065', '3.25'),
        ('sabia-4-thinking', '5.00', '1.25', '40.00'),
        ('sabia-4-thinking-br-sp', '6.50', '1.63', '52.00'),
        ('sabia-4', '5.00', '1.25', '20.00'),
        ('sabia-4-br-sp', '6.50', '1.63', '26.00'),
        ('sabiazinho-4', '1.00', '0.25', '4.00'),
        ('sabiazinho-4-br-sp', '1.30', '0.33', '5.20'),
    ],
)
def test_maritaca_brl_prices_converted_to_usd(model: str, input_brl: str, cache_brl: str, output_brl: str) -> None:
    # Independent published BRL rates and the 2026-11-30 closing PTAX sell rate.
    input_usd, cache_usd, output_usd = (
        (Decimal(rate) / Decimal('5.5501')).quantize(Decimal('0.00000001'))
        for rate in (input_brl, cache_brl, output_brl)
    )
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model,
        provider_api_url='https://chat.maritaca.ai/api',
    )
    assert price.provider.id == 'maritaca'
    assert price.model.id == model
    assert price.input_price == input_usd + cache_usd
    assert price.output_price == output_usd
    assert price.total_price == input_usd + cache_usd + output_usd


@pytest.mark.parametrize(
    ('alias', 'model'),
    [
        ('S5', 's5'),
        ('S5-nano', 's5-nano'),
        ('S5-br-sp', 's5-br-sp'),
        ('sabia-4-2026-01-06', 'sabia-4'),
        ('sabiazinho-4-2026-01-06', 'sabiazinho-4'),
        ('sabia-4-small', 'sabiazinho-4'),
        ('sabiazim-4', 'sabiazinho-4'),
    ],
)
def test_maritaca_documented_aliases(alias: str, model: str) -> None:
    assert calc_price(Usage(input_tokens=1), alias, provider_id='maritaca').model.id == model


@pytest.mark.parametrize('api_flavor', ['default', 'chat'])
@pytest.mark.parametrize('with_details', [False, True])
def test_maritaca_chat_usage(api_flavor: str, with_details: bool) -> None:
    response: dict[str, Any] = {'model': 'S5', 'usage': {'prompt_tokens': 1_000, 'completion_tokens': 100}}
    if with_details:
        response['usage'].update(
            prompt_tokens_details={'cached_tokens': 400}, completion_tokens_details={'reasoning_tokens': 60}
        )
    extracted = extract_usage(
        response, provider_api_url='https://chat.maritaca.ai/api/chat/completions', api_flavor=api_flavor
    )
    assert extracted.usage == Usage(
        input_tokens=1_000,
        cache_read_tokens=400 if with_details else None,
        output_tokens=100,
        output_reasoning_tokens=60 if with_details else None,
    )
    price = extracted.calc_price()
    assert price.input_price == Decimal('0.000057656622' if with_details else '0.00009008847')
    # Reasoning tokens are part of completion_tokens, not an additional output charge.
    assert price.output_price == Decimal('0.000045044233')


@pytest.mark.parametrize(
    'url',
    [
        'https://chat.maritaca.ai/api',
        'https://chat.maritaca.ai/api/',
        'https://chat.maritaca.ai/api/chat/completions',
    ],
)
def test_maritaca_api_url(url: str) -> None:
    assert calc_price(Usage(input_tokens=1), 'S5', provider_api_url=url).provider.id == 'maritaca'


@pytest.mark.parametrize(
    'url',
    [
        'https://chat.maritaca.ai.evil.test/api',
        'https://evil.test/https://chat.maritaca.ai/api',
        'https://chat.maritaca.ai/apix',
    ],
)
def test_maritaca_api_url_rejects_unrelated_urls(url: str) -> None:
    with pytest.raises(LookupError, match='Unable to find provider'):
        calc_price(Usage(input_tokens=1), 'S5', provider_api_url=url)


@pytest.mark.parametrize('model', ['S5-free', 's5-nano-br-sp', 'sabia-4-unknown', 'sabia-3'])
def test_maritaca_does_not_assign_prices_to_unsupported_models(model: str) -> None:
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(Usage(input_tokens=1), model, provider_id='maritaca')
