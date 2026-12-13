from datetime import UTC, datetime
from decimal import Decimal

from inline_snapshot import snapshot

from genai_prices import extract_usage
from genai_prices.types import Usage

from .prices_as_of import PRICES_AS_OF


def test_anthropic_without_caching():
    response = dict(
        model='claude-3-7-sonnet-20250219',
        usage=dict(
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
            input_tokens=144222,
            output_tokens=197,
            server_tool_use=None,
            service_tier='standard',
        ),
    )

    extracted_usage = extract_usage(response, provider_id='anthropic')
    assert extracted_usage.usage == snapshot(
        Usage(input_tokens=144222, cache_write_tokens=0, cache_read_tokens=0, output_tokens=197)
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.432666'))
    assert price.output_price == snapshot(Decimal('0.002955'))
    assert price.total_price == snapshot(Decimal('0.435621'))


def test_anthropic_caching_write():
    response = dict(
        model='claude-3-7-sonnet-20250219',
        usage=dict(
            cache_creation_input_tokens=144211,
            cache_read_input_tokens=0,
            input_tokens=11,
            output_tokens=197,
            server_tool_use=None,
            service_tier='standard',
        ),
    )

    extracted_usage = extract_usage(response, provider_id='anthropic')
    assert extracted_usage.usage == snapshot(
        Usage(input_tokens=11 + 144211, cache_write_tokens=144211, cache_read_tokens=0, output_tokens=197)
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.54082425'))
    assert price.output_price == snapshot(Decimal('0.002955'))
    assert price.total_price == snapshot(Decimal('0.54377925'))


def test_anthropic_caching_write_ttl_breakdown():
    response = dict(
        model='claude-sonnet-4-20250514',
        usage=dict(
            cache_creation_input_tokens=300,
            cache_creation=dict(
                ephemeral_5m_input_tokens=200,
                ephemeral_1h_input_tokens=100,
            ),
            cache_read_input_tokens=0,
            input_tokens=100,
            output_tokens=50,
            server_tool_use=None,
            service_tier='standard',
        ),
    )

    extracted_usage = extract_usage(response, provider_id='anthropic')
    assert extracted_usage.usage == snapshot(
        Usage(
            input_tokens=400,
            cache_write_tokens=300,
            cache_write_5m_tokens=200,
            cache_write_1h_tokens=100,
            cache_read_tokens=0,
            output_tokens=50,
        )
    )
    price = extracted_usage.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC))
    assert price.input_price == snapshot(Decimal('0.00165'))
    assert price.output_price == snapshot(Decimal('0.00075'))
    assert price.total_price == snapshot(Decimal('0.00240'))


def test_anthropic_caching_read():
    response = dict(
        model='claude-3-7-sonnet-20250219',
        usage=dict(
            cache_creation_input_tokens=0,
            cache_read_input_tokens=144211,
            input_tokens=11,
            output_tokens=197,
            server_tool_use=None,
            service_tier='standard',
        ),
    )

    extracted_usage = extract_usage(response, provider_id='anthropic')
    assert extracted_usage.usage == snapshot(
        Usage(input_tokens=11 + 144211, cache_write_tokens=0, cache_read_tokens=144211, output_tokens=197)
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.0432963'))
    assert price.output_price == snapshot(Decimal('0.002955'))
    assert price.total_price == snapshot(Decimal('0.0462513'))


def test_anthropic_web_searches():
    response = dict(
        model='claude-3-7-sonnet-20250219',
        usage=dict(
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
            input_tokens=100,
            output_tokens=50,
            server_tool_use={'web_search_requests': 2},
            service_tier='standard',
        ),
    )

    extracted_usage = extract_usage(response, provider_id='anthropic')
    assert extracted_usage.usage == snapshot(
        Usage(
            input_tokens=100,
            cache_write_tokens=0,
            cache_read_tokens=0,
            output_tokens=50,
            web_searches=2,
        )
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.0003'))
    assert price.output_price == snapshot(Decimal('0.00075'))
    assert price.total_price == snapshot(Decimal('0.02105'))


def test_openai_without_caching():
    response = dict(
        model='gpt-4.1-2025-04-14',
        usage=dict(
            completion_tokens=610,
            prompt_tokens=131609,
            total_tokens=132219,
            completion_tokens_details=dict(
                accepted_prediction_tokens=0,
                audio_tokens=0,
                reasoning_tokens=0,
                rejected_prediction_tokens=0,
            ),
            prompt_tokens_details=dict(audio_tokens=0, cached_tokens=0),
        ),
    )

    extracted_usage = extract_usage(response, provider_id='openai', api_flavor='chat')
    assert extracted_usage.usage == snapshot(
        Usage(
            input_tokens=131609,
            cache_read_tokens=0,
            output_tokens=610,
            input_audio_tokens=0,
            output_audio_tokens=0,
            output_reasoning_tokens=0,
        )
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.263218'))
    assert price.output_price == snapshot(Decimal('0.00488'))
    assert price.total_price == snapshot(Decimal('0.268098'))


def test_openai_caching():
    response = dict(
        model='gpt-4.1-2025-04-14',
        usage=dict(
            completion_tokens=610,
            prompt_tokens=131609,
            total_tokens=132219,
            completion_tokens_details=dict(
                accepted_prediction_tokens=0,
                audio_tokens=0,
                reasoning_tokens=0,
                rejected_prediction_tokens=0,
            ),
            prompt_tokens_details=dict(audio_tokens=0, cached_tokens=131584),
        ),
    )

    extracted_usage = extract_usage(response, provider_id='openai', api_flavor='chat')
    assert extracted_usage.usage == snapshot(
        Usage(
            input_tokens=131609,
            cache_read_tokens=131584,
            output_tokens=610,
            input_audio_tokens=0,
            output_audio_tokens=0,
            output_reasoning_tokens=0,
        )
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.065842'))
    assert price.output_price == snapshot(Decimal('0.00488'))
    assert price.total_price == snapshot(Decimal('0.070722'))
