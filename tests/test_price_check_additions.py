from datetime import UTC, datetime
from decimal import Decimal

import pytest

from genai_prices import Usage, calc_price
from genai_prices.types import PriceContext

from .prices_as_of import PRICES_AS_OF


@pytest.mark.parametrize(
    ('model', 'context', 'totals'),
    [
        ('gemini-3.8-flash-tts', {}, ('9.5', '19')),
        ('gemini-3.8-flash-tts', {'processing': 'batch'}, ('4.75', '9.5')),
        ('gemini-3.8-flash-tts', {'service_tier': 'flex'}, ('4.75', '9.5')),
        ('gemini-3.8-flash-tts', {'service_tier': 'priority'}, ('17.1', '34.2')),
        ('gemini-3.8-flash-lite-tts', {}, ('6.5', '13')),
        ('gemini-3.8-flash-lite-tts', {'processing': 'batch'}, ('3.25', '6.5')),
        ('gemini-3.8-flash-lite-tts', {'service_tier': 'flex'}, ('3.25', '6.5')),
        ('gemini-3.8-flash-lite-tts', {'service_tier': 'priority'}, ('11.7', '23.4')),
    ],
)
@pytest.mark.parametrize(('timestamp', 'period'), [(datetime(2026, 12, 31, 23, 59), 0), (datetime(2027, 1, 1), 1)])
def test_gemini_38_tts_rates(
    model: str, context: PriceContext, totals: tuple[str, str], timestamp: datetime, period: int
) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000, output_audio_tokens=1_000_000),
        model,
        provider_id='google',
        price_context=context,
        genai_request_timestamp=timestamp,
    )
    assert price.model.id == model
    assert price.total_price == Decimal(totals[period])


@pytest.mark.parametrize(
    ('context', 'text_total', 'audio_total'),
    [
        ({}, '0.41', '0.03'),
        ({'processing': 'batch'}, '0.21', '0.03'),
        ({'service_tier': 'flex'}, '0.21', '0.03'),
        ({'service_tier': 'priority'}, '0.738', '0.054'),
    ],
)
def test_gemini_25_flash_lite_service_tiers(context: PriceContext, text_total: str, audio_total: str) -> None:
    """Gemini 2.5 Flash-Lite prices text and audio input separately, and every tier scales both.

    Standard $0.10 input / $0.01 cache read / $0.40 output with audio input $0.30 and audio cache reads $0.03.
    Batch and Flex halve text and audio input and output, Priority is 1.8x on input, audio input, cache reads and
    output. The Flex/Batch options publish no cache-read rate, so those variants bill caching at the standard rates.
    """
    text_usage = Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000)
    audio_usage = Usage(
        input_tokens=1_000_000,
        input_audio_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_audio_read_tokens=1_000_000,
    )
    for usage, total in ((text_usage, text_total), (audio_usage, audio_total)):
        price = calc_price(
            usage,
            'gemini-2.5-flash-lite',
            provider_id='google',
            price_context=context,
            genai_request_timestamp=PRICES_AS_OF,
        )
        assert price.model.id == 'gemini-2.5-flash-lite'
        assert price.total_price == Decimal(total)


@pytest.mark.parametrize(
    ('model', 'total'), [('kimi-k2.6', '4.7525'), ('kimi-k2.7-code', '4.76'), ('kimi-k2.7-code-highspeed', '9.52')]
)
def test_moonshot_verified_rates(model: str, total: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=250_000, output_tokens=1_000_000),
        model,
        provider_id='moonshotai',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )
    assert price.total_price == Decimal(total)


@pytest.mark.parametrize(
    ('model', 'expected_model', 'expected_total'),
    [('jev-1.14.0', 'jev-1.14.0', '0.042'), ('jev-preview', 'jev-1.16.0', '0.021')],
)
def test_typesafe_aliases_use_default_context(model: str, expected_model: str, expected_total: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model,
        provider_id='typesafe',
        genai_request_timestamp=datetime(2026, 12, 17, tzinfo=UTC),
    )
    assert price.model.id == expected_model
    assert price.model.context_window == 32_000
    assert price.total_price == Decimal(expected_total)


def test_grok_multi_agent_dated_id_takes_its_published_long_context_rate() -> None:
    dated = calc_price(
        Usage(input_tokens=200_000, output_tokens=1_000_000),
        'grok-4.20-multi-agent-0309',
        provider_id='x-ai',
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    assert dated.model.id == 'grok-4.20-multi-agent-0309'
    assert dated.total_price == Decimal('5.5')
    for alias in ('grok-4.20-multi-agent-beta-0309', 'grok-4.20-multi-agent-latest'):
        assert (
            calc_price(Usage(input_tokens=1), alias, provider_id='x-ai', genai_request_timestamp=PRICES_AS_OF).model.id
            == 'grok-4.20-multi-agent-0309'
        )
    batch = calc_price(
        Usage(input_tokens=200_000, output_tokens=1_000_000),
        'grok-4.20-multi-agent-0309',
        provider_id='x-ai',
        genai_request_timestamp=datetime(2026, 10, 17),
        price_context={'processing': 'batch'},
    )
    assert batch.total_price == Decimal('4.4')
    price = calc_price(
        Usage(input_tokens=200_000, output_tokens=1_000_000),
        'grok-4.20-multi-agent',
        provider_id='x-ai',
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    assert price.model.id == 'grok-4.20-multi-agent-0309'
    assert price.total_price == Decimal('5.5')


@pytest.mark.parametrize('model', ['grok-4.20', 'grok-4.20-multi-agent'])
@pytest.mark.parametrize(('day', 'total'), [(29, Decimal('12.8')), (30, Decimal('5.5'))])
def test_grok_4_20_price_cut(model: str, day: int, total: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=200_000, output_tokens=1_000_000),
        model,
        provider_id='x-ai',
        genai_request_timestamp=datetime(2026, 4, day, tzinfo=UTC),
    )
    assert price.total_price == total
