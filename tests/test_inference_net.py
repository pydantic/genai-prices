from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from genai_prices import Usage, calc_price, extract_usage

PINNED_TIMESTAMP = datetime(2026, 12, 5, tzinfo=UTC)


@pytest.mark.parametrize('provider_id', ['inference-net', 'inference_net', 'inference.net', 'inference'])
def test_inference_net_provider_id_matching_and_pricing(provider_id: str) -> None:
    result = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=250_000, output_tokens=500_000),
        model_ref='deepseek-v4.1-flash',
        provider_id=provider_id,
        genai_request_timestamp=PINNED_TIMESTAMP,
    )
    assert result.provider.id == 'inference-net'
    assert result.model.id == 'deepseek-v4.1-flash'
    assert result.input_price == Decimal('0.079')
    assert result.output_price == Decimal('0.3')
    assert result.total_price == Decimal('0.379')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.inference.net/v1/chat/completions',
        'https://us.api.inference.net/v1/responses',
        'https://api.inference.net/v1/messages',
    ],
)
def test_inference_net_api_url_matching(provider_api_url: str) -> None:
    result = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=250_000, output_tokens=500_000),
        model_ref='deepseek-v4.1-flash',
        provider_api_url=provider_api_url,
        genai_request_timestamp=PINNED_TIMESTAMP,
    )
    assert result.provider.id == 'inference-net'
    assert result.total_price == Decimal('0.379')


def test_inference_net_api_url_rejects_spoofed_hosts() -> None:
    with pytest.raises(LookupError):
        calc_price(
            Usage(input_tokens=100, output_tokens=100),
            model_ref='deepseek-v4.1-flash',
            provider_api_url='https://api.inference.net.evil.example/v1/chat/completions',
            genai_request_timestamp=PINNED_TIMESTAMP,
        )


def test_inference_net_namespace_matching_and_non_collision() -> None:
    own_model = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='inference-net/schematron-v2-small',
        genai_request_timestamp=PINNED_TIMESTAMP,
    )
    assert own_model.provider.id == 'inference-net'
    assert own_model.total_price == Decimal('0.28')

    shared_model = calc_price(
        Usage(input_tokens=1_000, output_tokens=1_000),
        model_ref='gpt-4o',
        genai_request_timestamp=PINNED_TIMESTAMP,
    )
    assert shared_model.provider.id != 'inference-net'


def test_inference_net_extract_usage_chat() -> None:
    extracted = extract_usage(
        {
            'model': 'deepseek-v4.1-flash',
            'usage': {
                'prompt_tokens': 100,
                'prompt_tokens_details': {'cached_tokens': 30, 'audio_tokens': 5},
                'completion_tokens': 40,
                'completion_tokens_details': {'reasoning_tokens': 10, 'audio_tokens': 3},
            },
        },
        provider_id='inference-net',
        api_flavor='chat',
    )
    assert extracted.model is not None
    assert extracted.model.id == 'deepseek-v4.1-flash'
    assert extracted.usage == Usage(
        input_tokens=100,
        cache_read_tokens=30,
        input_audio_tokens=5,
        output_tokens=40,
        output_reasoning_tokens=10,
        output_audio_tokens=3,
    )


def test_inference_net_extract_usage_responses() -> None:
    extracted = extract_usage(
        {
            'model': 'moonshotai/kimi-k3',
            'usage': {
                'input_tokens': 120,
                'input_tokens_details': {'cached_tokens': 40},
                'output_tokens': 60,
                'output_tokens_details': {'reasoning_tokens': 15},
            },
        },
        provider_id='inference-net',
        api_flavor='responses',
    )
    assert extracted.model is not None
    assert extracted.model.id == 'moonshotai/kimi-k3'
    assert extracted.usage == Usage(
        input_tokens=120,
        cache_read_tokens=40,
        output_tokens=60,
        output_reasoning_tokens=15,
    )


def test_inference_net_extract_usage_anthropic() -> None:
    extracted = extract_usage(
        {
            'model': 'glm-5.3',
            'usage': {
                'input_tokens': 70,
                'cache_read_input_tokens': 30,
                'output_tokens': 40,
            },
        },
        provider_id='inference-net',
        api_flavor='anthropic',
    )
    assert extracted.model is not None
    assert extracted.model.id == 'glm-5.3'
    assert extracted.usage == Usage(
        input_tokens=100,
        cache_read_tokens=30,
        output_tokens=40,
    )
