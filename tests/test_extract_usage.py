import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from inline_snapshot import snapshot

from genai_prices import Usage, calc_price, extract_usage
from genai_prices.data import providers
from genai_prices.types import (
    ArrayMatch,
    ClauseEquals,
    ExtractedUsage,
    ModelPrice,
    Provider,
    UsageExtractor,
    UsageExtractorMapping,
)
from genai_prices.units import UnitRegistry

from .prices_as_of import PRICES_AS_OF


class MyMapping(dict[str, Any]):
    pass


def test_cursor_usage_event():
    response_data = {
        'model': 'grok-4.6-fast',
        'tokenUsage': {
            'inputTokens': 100,
            'cacheWriteTokens': 20,
            'cacheReadTokens': 30,
            'outputTokens': 40,
            'totalCents': 0.099,
        },
    }

    extracted = extract_usage(response_data, provider_id='cursor', api_flavor='usage-event')

    assert extracted.model is not None
    assert extracted.model.id == 'grok-4.6-fast'
    assert extracted.usage == Usage(
        input_tokens=150,
        cache_write_tokens=20,
        cache_read_tokens=30,
        output_tokens=40,
    )
    assert extracted.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.00099')


def test_github_copilot_chat_usage() -> None:
    # Recorded from POST https://api.githubcopilot.com/chat/completions on 2026-09-03.
    response_data = {
        'model': 'claude-haiku-4.5',
        'usage': {
            'completion_tokens': 8,
            'prompt_tokens': 15,
            'prompt_tokens_details': {'cached_tokens': 4},
            'total_tokens': 23,
        },
    }

    extracted = extract_usage(response_data, provider_id='github-copilot', api_flavor='chat')

    assert extracted.model is not None
    assert extracted.model.id == 'claude-haiku-4.5'
    assert extracted.usage == Usage(input_tokens=15, cache_read_tokens=4, output_tokens=8)
    assert extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == Decimal(
        '0.0000514'
    )


def test_github_copilot_responses_usage() -> None:
    # Recorded from POST https://api.githubcopilot.com/responses on 2026-09-03, which answers a
    # `gpt-5.4` request with the dated snapshot ID.
    response_data = {
        'model': 'gpt-5.4-2026-03-05',
        'object': 'response',
        'usage': {
            'input_tokens': 7,
            'input_tokens_details': {'cache_write_tokens': 2, 'cached_tokens': 3},
            'output_tokens': 11,
            'output_tokens_details': {'reasoning_tokens': 4},
            'total_tokens': 18,
        },
    }

    extracted = extract_usage(response_data, provider_id='github-copilot', api_flavor='responses')

    assert extracted.model is not None
    assert extracted.model.id == 'gpt-5.4'
    assert extracted.usage == Usage(
        input_tokens=7,
        cache_read_tokens=3,
        cache_write_tokens=2,
        output_tokens=11,
        output_reasoning_tokens=4,
    )
    assert extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == Decimal(
        '0.00017575'
    )


@pytest.mark.parametrize('api_flavor', ['default', 'chat'])
def test_arcee_chat_usage(api_flavor: str) -> None:
    response_data = {
        'model': 'deepseek/deepseek-v4-flash-latest',
        'usage': {
            'prompt_tokens': 100,
            'prompt_tokens_details': {'cached_tokens': 30},
            'completion_tokens': 40,
            'completion_tokens_details': {'reasoning_tokens': 10},
        },
    }

    extracted = extract_usage(response_data, provider_id='arcee', api_flavor=api_flavor)

    assert extracted.model is not None
    assert extracted.model.id == 'deepseek/deepseek-v4-flash-latest'
    assert extracted.usage == Usage(
        input_tokens=100, cache_read_tokens=30, output_tokens=40, output_reasoning_tokens=10
    )


def test_baseten_chat_usage() -> None:
    response_data = {
        'model': 'zai-org/GLM-5.3-Flash',
        'usage': {
            'prompt_tokens': 100,
            'prompt_tokens_details': {'cached_tokens': 30, 'audio_tokens': 5},
            'completion_tokens': 40,
            'completion_tokens_details': {'reasoning_tokens': 10, 'audio_tokens': 3},
        },
    }

    extracted = extract_usage(response_data, provider_id='baseten', api_flavor='chat')

    assert extracted.model is not None
    assert extracted.model.id == 'zai-org/GLM-5.3-Flash'
    assert extracted.usage == Usage(
        input_tokens=100,
        cache_read_tokens=30,
        input_audio_tokens=5,
        output_tokens=40,
        output_audio_tokens=3,
        output_reasoning_tokens=10,
    )


def test_baseten_messages_usage() -> None:
    response_data = {
        'model': 'zai-org/GLM-5.3-Flash',
        'usage': {'input_tokens': 70, 'cache_read_input_tokens': 30, 'output_tokens': 40},
    }

    extracted = extract_usage(response_data, provider_id='baseten', api_flavor='anthropic')

    assert extracted.usage == Usage(input_tokens=100, cache_read_tokens=30, output_tokens=40)
    assert extracted.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.0000314')


# The Databricks bodies follow the documented usage fields; no recorded response is public.
# https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/api-reference#usage
@pytest.mark.parametrize('api_flavor', ['default', 'chat'])
def test_databricks_chat_usage(api_flavor: str) -> None:
    response_data = {
        'object': 'chat.completion',
        'model': 'databricks-glm-5-3',
        'usage': {
            'prompt_tokens': 12_011,
            'completion_tokens': 80,
            'total_tokens': 12_091,
            'reasoning_tokens': 30,
            'cache_read_input_tokens': 12_002,
        },
    }

    extracted = extract_usage(response_data, provider_id='databricks', api_flavor=api_flavor)

    assert extracted.model is not None
    assert extracted.model.id == 'databricks-glm-5-3'
    assert extracted.usage == Usage(
        input_tokens=12_011, cache_read_tokens=12_002, output_tokens=80, output_reasoning_tokens=30
    )
    assert extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == Decimal(
        '0.00348512'
    )


def test_databricks_chat_usage_without_cache_or_reasoning() -> None:
    response_data = {
        'object': 'chat.completion',
        'model': 'databricks-gpt-oss-120b',
        'usage': {'prompt_tokens': 7, 'completion_tokens': 74, 'total_tokens': 81},
    }

    extracted = extract_usage(response_data, provider_id='databricks', api_flavor='chat')

    assert extracted.usage == Usage(input_tokens=7, output_tokens=74)
    assert extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == Decimal(
        '0.00004545'
    )


def test_databricks_open_responses_usage() -> None:
    response_data = {
        'object': 'response',
        'model': 'databricks-kimi-k3',
        'usage': {
            'input_tokens': 100,
            'input_tokens_details': {'cached_tokens': 40},
            'output_tokens': 50,
            'output_tokens_details': {'reasoning_tokens': 20},
            'total_tokens': 150,
        },
    }

    extracted = extract_usage(
        response_data,
        provider_api_url='https://adb-1234567890123456.7.azuredatabricks.net/serving-endpoints/open-responses',
        api_flavor='responses',
    )

    assert extracted.provider.id == 'databricks'
    assert extracted.usage == Usage(
        input_tokens=100, cache_read_tokens=40, output_tokens=50, output_reasoning_tokens=20
    )
    assert extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == Decimal(
        '0.000942'
    )


def test_databricks_embeddings_usage() -> None:
    response_data = {
        'object': 'list',
        'model': 'databricks-gte-large-en',
        'data': [{'object': 'embedding', 'index': 0, 'embedding': [0.1, 0.2]}],
        'usage': {'prompt_tokens': 1_000_000, 'total_tokens': 1_000_000},
    }

    extracted = extract_usage(response_data, provider_id='databricks', api_flavor='embeddings')

    assert extracted.usage == Usage(input_tokens=1_000_000)
    assert extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == Decimal(
        '0.13'
    )


@pytest.mark.parametrize(
    'model,expected_price',
    [
        # 0.75M five-minute writes at $3.75/MTok plus 0.25M one-hour writes at $6/MTok.
        pytest.param('global.anthropic.claude-sonnet-4-6', Decimal('4.3125'), id='global'),
        # The regional endpoint carries a 10% premium: $4.125 and $6.60/MTok.
        pytest.param('us.anthropic.claude-sonnet-4-6', Decimal('4.74375'), id='regional'),
    ],
)
def test_bedrock_converse_cache_write_ttl(model: str, expected_price: Decimal) -> None:
    """Bedrock Converse reports the cache write TTL split in `usage.cacheDetails`."""
    response_data = {
        'model': model,
        'usage': {
            'inputTokens': 0,
            'cacheReadInputTokens': 0,
            'cacheWriteInputTokens': 1_000_000,
            'cacheDetails': [{'ttl': '1h', 'inputTokens': 250_000}, {'ttl': '5m', 'inputTokens': 750_000}],
            'outputTokens': 0,
            'totalTokens': 1_000_000,
        },
    }

    extracted = extract_usage(response_data, provider_id='aws')

    assert extracted.usage == Usage(
        input_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        cache_write_5m_tokens=750_000,
        cache_write_1h_tokens=250_000,
        cache_read_tokens=0,
        output_tokens=0,
    )
    assert (
        extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == expected_price
    )


@pytest.mark.parametrize(
    'provider_id,model,expected_price',
    [
        # 0.5M five-minute writes at $3.75/MTok plus 0.5M one-hour writes at $6/MTok.
        pytest.param('aws', 'global.anthropic.claude-sonnet-4-6', Decimal('4.875'), id='aws-global'),
        # The regional endpoint carries a 10% premium: $4.125 and $6.60/MTok.
        pytest.param('aws', 'us.anthropic.claude-sonnet-4-6', Decimal('5.3625'), id='aws-regional'),
        pytest.param('google', 'claude-sonnet-4-6', Decimal('4.875'), id='google'),
        pytest.param('azure', 'claude-sonnet-4-6', Decimal('4.875'), id='azure'),
    ],
)
def test_anthropic_platform_cache_write_ttl(provider_id: str, model: str, expected_price: Decimal) -> None:
    """Claude on Bedrock, Vertex AI and Azure AI Foundry reports the cache write TTL split like Anthropic's API."""
    response_data = {
        'model': model,
        'usage': {
            'input_tokens': 0,
            'cache_creation': {'ephemeral_5m_input_tokens': 500_000, 'ephemeral_1h_input_tokens': 500_000},
            'cache_creation_input_tokens': 1_000_000,
            'cache_read_input_tokens': 0,
            'output_tokens': 0,
        },
    }

    extracted = extract_usage(response_data, provider_id=provider_id, api_flavor='anthropic')

    assert extracted.usage == Usage(
        input_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        cache_write_5m_tokens=500_000,
        cache_write_1h_tokens=500_000,
        cache_read_tokens=0,
        output_tokens=0,
    )
    assert (
        extracted.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price == expected_price
    )


@pytest.mark.parametrize(
    'response_data,expected_model,expected_usage,expected_price',
    [
        (
            {
                'id': 'msg_0152tnC3YpjyASTB9qxqDJXu',
                'type': 'message',
                'role': 'assistant',
                'model': 'claude-sonnet-4-20250514',
                'stop_reason': 'tool_use',
                'stop_sequence': None,
                'usage': {
                    'input_tokens': 504,
                    'cache_creation': {
                        'ephemeral_5m_input_tokens': 100,
                        'ephemeral_1h_input_tokens': 23,
                    },
                    'cache_creation_input_tokens': 123,
                    'cache_read_input_tokens': 0,
                    'output_tokens': 97,
                    'service_tier': 'standard',
                },
            },
            snapshot('claude-sonnet-4-20250514'),
            snapshot(
                Usage(
                    input_tokens=627,
                    cache_write_tokens=123,
                    cache_write_5m_tokens=100,
                    cache_write_1h_tokens=23,
                    cache_read_tokens=0,
                    output_tokens=97,
                )
            ),
            snapshot(Decimal('0.00348')),
        ),
        (
            {
                'model': 'claude-3-5-haiku',
                'usage': {'input_tokens': 504, 'output_tokens': 97, 'service_tier': 'standard'},
            },
            snapshot('claude-3-5-haiku'),
            snapshot(Usage(input_tokens=504, output_tokens=97)),
            snapshot(Decimal('0.0007912')),
        ),
        (
            MyMapping(
                model='claude-3.5-haiku', usage=MyMapping(input_tokens=504, output_tokens=97, service_tier='standard')
            ),
            snapshot('claude-3.5-haiku'),
            snapshot(Usage(input_tokens=504, output_tokens=97)),
            snapshot(Decimal('0.0007912')),
        ),
    ],
)
def test_extract_usage_ok(response_data: Any, expected_model: str, expected_usage: Usage, expected_price: Decimal):
    provider = next(provider for provider in providers if provider.id == 'anthropic')
    assert provider.name == 'Anthropic'
    assert provider.extractors is not None
    model, usage = provider.extract_usage(response_data)
    assert model == expected_model
    assert usage == expected_usage

    # also test the public simple API
    extracted_usage = extract_usage(response_data, provider_id='anthropic')
    assert extracted_usage.usage == expected_usage
    assert extracted_usage.provider.name == 'Anthropic'

    assert (
        extracted_usage.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price
        == expected_price
    )


def test_anthropic_native_thinking_tokens():
    provider = next(provider for provider in providers if provider.id == 'anthropic')
    response_data = {
        'model': 'claude-sonnet-4-20250514',
        'usage': {
            'input_tokens': 10,
            'output_tokens': 8,
            'output_tokens_details': {'thinking_tokens': 6},
        },
    }

    assert provider.extract_usage(response_data) == (
        'claude-sonnet-4-20250514',
        Usage(input_tokens=10, output_tokens=8, output_reasoning_tokens=6),
    )


def test_openai():
    provider = next(provider for provider in providers if provider.id == 'openai')
    assert provider.name == 'OpenAI'
    assert provider.extractors is not None
    response_data = {
        'model': 'gpt-4.1',
        'usage': {
            'prompt_tokens': 100,
            'completion_tokens': 200,
            'prompt_tokens_details': {'cached_tokens': None},
            'completion_tokens_details': {'reasoning_tokens': 120},
        },
    }
    usage = provider.extract_usage(response_data, api_flavor='chat')
    assert usage == snapshot(('gpt-4.1', Usage(input_tokens=100, output_tokens=200, output_reasoning_tokens=120)))

    extracted_usage = extract_usage(response_data, provider_id='openai', api_flavor='chat')
    assert extracted_usage.usage == snapshot(Usage(input_tokens=100, output_tokens=200, output_reasoning_tokens=120))
    assert extracted_usage.provider.name == snapshot('OpenAI')
    assert extracted_usage.model is not None
    assert extracted_usage.model.name == snapshot('gpt 4.1')

    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == snapshot(Decimal('0.0018'))

    response_data = {
        'model': 'gpt-5',
        'usage': {'input_tokens': 100, 'output_tokens': 200, 'output_tokens_details': {'reasoning_tokens': 120}},
    }
    usage = provider.extract_usage(response_data, api_flavor='responses')
    assert usage == snapshot(('gpt-5', Usage(input_tokens=100, output_tokens=200, output_reasoning_tokens=120)))

    extracted_usage = extract_usage(response_data, provider_id='openai', api_flavor='responses')
    assert extracted_usage.usage == snapshot(Usage(input_tokens=100, output_tokens=200, output_reasoning_tokens=120))
    assert extracted_usage.provider.name == snapshot('OpenAI')
    assert extracted_usage.model is not None
    assert extracted_usage.model.name == snapshot('GPT-5')

    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == snapshot(Decimal('0.002125'))

    with pytest.raises(ValueError, match=re.escape("Unknown api_flavor 'default', allowed values: chat, responses")):
        provider.extract_usage(response_data)


@pytest.mark.parametrize(
    ('model_id', 'expected_price'),
    [
        ('moonshotai/Kimi-K3', Decimal('21.3')),
        ('thinkingmachines/Inkling-NVFP4', Decimal('7.67')),
    ],
)
def test_modal_chat_usage(model_id: str, expected_price: Decimal) -> None:
    response_data = {
        'model': model_id,
        'usage': {
            'prompt_tokens': 3_000_000,
            'prompt_tokens_details': {'cached_tokens': 1_000_000, 'cache_write_tokens': 1_000_000},
            'completion_tokens': 1_000_000,
            'reasoning_tokens': 500_000,
        },
    }

    extracted_usage = extract_usage(
        response_data,
        provider_api_url='https://example--kimi-k3.modal.run/v1',
        api_flavor='chat',
    )

    assert extracted_usage.provider.id == 'modal'
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == model_id
    assert extracted_usage.usage == Usage(
        input_tokens=3_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        output_tokens=1_000_000,
        output_reasoning_tokens=500_000,
    )
    assert (
        extracted_usage.calc_price(genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)).total_price
        == expected_price
    )


def test_cloudflare_chat_usage() -> None:
    response_data = {
        'model': '@cf/deepseek-ai/deepseek-v4-flash-0731',
        'usage': {
            'prompt_tokens': 2_000_000,
            'prompt_tokens_details': {'cached_tokens': 1_000_000},
            'completion_tokens': 1_000_000,
            'completion_tokens_details': {'reasoning_tokens': 500_000},
        },
    }

    extracted_usage = extract_usage(response_data, provider_id='cloudflare-workers-ai', api_flavor='chat')

    assert extracted_usage.provider.id == 'cloudflare'
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == '@cf/deepseek-ai/deepseek-v4-flash-0731'
    assert extracted_usage.usage == Usage(
        input_tokens=2_000_000,
        cache_read_tokens=1_000_000,
        output_tokens=1_000_000,
        output_reasoning_tokens=500_000,
    )
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('1.774')


def test_cloudflare_native_rest_usage() -> None:
    response_data: dict[str, object] = {
        'result': {
            'response': 'Hello',
            'usage': {'prompt_tokens': 2_000_000, 'completion_tokens': 1_000_000, 'total_tokens': 3_000_000},
        },
        'success': True,
        'errors': [],
        'messages': [],
    }

    extracted_usage = extract_usage(
        response_data,
        provider_api_url='https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/meta/llama-3.2-1b-instruct',
    )

    assert extracted_usage.provider.id == 'cloudflare'
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == '@cf/meta/llama-3.2-1b-instruct'
    assert extracted_usage.usage == Usage(input_tokens=2_000_000, output_tokens=1_000_000)
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.255')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/example/unknown-model',
        'https://api.cloudflare.com/client/v4/accounts/test-account/ai/v1',
    ],
)
def test_cloudflare_native_rest_usage_without_known_url_model(provider_api_url: str) -> None:
    response_data = {'result': {'usage': {'prompt_tokens': 2, 'completion_tokens': 1}}}

    extracted_usage = extract_usage(response_data, provider_api_url=provider_api_url)

    assert extracted_usage.model is None
    assert extracted_usage.usage == Usage(input_tokens=2, output_tokens=1)


def test_cloudflare_embeddings_usage() -> None:
    response_data = {
        'model': '@cf/baai/bge-m3',
        'usage': {'prompt_tokens': 1_000_000, 'total_tokens': 1_000_000},
    }

    extracted_usage = extract_usage(response_data, provider_id='cloudflare', api_flavor='embeddings')

    assert extracted_usage.usage == Usage(input_tokens=1_000_000)
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.012')


def test_cloudflare_decisions_usage() -> None:
    response_data = {
        'result': {
            'model': 'clef',
            'answers': {'urgent': {'type': 'noul', 'noul': 0.9}},
            'usage': {'input_tokens': 1_000_000, 'output_tokens': 12},
        },
        'success': True,
    }

    extracted_usage = extract_usage(response_data, provider_id='cloudflare', api_flavor='decisions')

    assert extracted_usage.provider.id == 'cloudflare'
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == '@cf/cloudflare/clef'
    assert extracted_usage.usage == Usage(input_tokens=1_000_000, output_tokens=12)
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).output_price == 0
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.24')


@pytest.mark.parametrize('with_details', [True, False])
def test_perplexity_responses_usage_and_price(with_details: bool) -> None:
    # Constructed from the Agent model/schema and Perplexity's own synthetic usage test, not a recording:
    # https://docs.perplexity.ai/docs/agent-api/models
    # https://github.com/perplexityai/wandr/blob/9ea23c7f24d0aaabc2c87b26815a513001b2e7ce/agents/relay/tests/test_perplexity_usage.py
    # Web search uses tool_calls_details.search_web.invocation, not Sonar's num_search_queries:
    # https://docs.perplexity.ai/docs/agent-api/tools/web-search
    response_data: dict[str, Any] = {
        'object': 'response',
        'model': 'perplexity/sonar',
        'usage': {
            'input_tokens': 1_000,
            'input_tokens_details': {'cache_read_input_tokens': 800, 'cached_tokens': 300},
            'output_tokens': 100,
            'output_tokens_details': {'reasoning_tokens': 50},
            'tool_calls_details': {'search_web': {'invocation': 2}},
            'total_tokens': 1_100,
        },
    }
    if not with_details:
        del response_data['usage']['input_tokens_details']
        del response_data['usage']['output_tokens_details']
        del response_data['usage']['tool_calls_details']

    extracted = extract_usage(response_data, provider_id='perplexity', api_flavor='responses')

    assert extracted.model is not None
    assert extracted.model.id == 'perplexity/sonar'
    if with_details:
        assert extracted.usage == Usage(
            input_tokens=1_000, cache_read_tokens=800, output_tokens=100, output_reasoning_tokens=50, web_searches=2
        )
    else:
        assert extracted.usage == Usage(input_tokens=1_000, output_tokens=100)
    for month, day, context, expected_total in [
        (10, 15, None, '0.00535'),
        (10, 15, {'search_type': 'web'}, '0.00535'),
        (9, 23, {'search_type': 'fast'}, '0.00235'),
        (9, 24, {'search_type': 'fast'}, '0.00235'),
        (10, 14, {'search_type': 'fast'}, '0.00235'),
        (10, 15, {'search_type': 'fast'}, '0.00235'),
    ]:
        price = extracted.calc_price(
            genai_request_timestamp=datetime(2026, month, day, tzinfo=UTC), price_context=context
        )
        assert price.input_price == (Decimal('0.0001') if with_details else Decimal('0.00025'))
        assert price.output_price == Decimal('0.00025')
        assert price.total_price == (Decimal(expected_total) if with_details else Decimal('0.0005'))


def test_perplexity_decisions_usage() -> None:
    response_data = {
        'model': 'pplx-decider-v1.1-27b',
        'answers': {'defect': {'type': 'noul', 'noul': 0.94}},
        'usage': {'input_tokens': 367, 'output_tokens': 3},
    }

    extracted_usage = extract_usage(response_data, provider_id='perplexity', api_flavor='decisions')

    assert extracted_usage.model is not None
    assert extracted_usage.model.id == 'pplx-decider-v1.1-27b'
    assert extracted_usage.usage == Usage(input_tokens=367, output_tokens=3)
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.00000734')


def test_google_decisions_usage() -> None:
    # https://aistudio.google.com/docs/decisions-api
    response_data = {
        'answers': {'is_damaged': {'type': 'noul', 'noul': 0.99, 'confidence': 0.99}},
        'usage': {
            'total_input_tokens': 324,
            'input_tokens_by_modality': [{'modality': 'text', 'tokens': 324}],
            'total_output_tokens': 0,
            'total_tokens': 324,
        },
    }

    extracted_usage = extract_usage(response_data, provider_id='google', api_flavor='decisions')

    assert extracted_usage.model is None
    assert extracted_usage.usage == Usage(input_tokens=324, output_tokens=0)
    price = calc_price(
        extracted_usage.usage, model_ref='gemini-decision-1', provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )
    assert price.total_price == Decimal('0.0000324')


def test_perplexity_agent_api_usage() -> None:
    response_data = {
        'model': 'perplexity/sonar',
        'object': 'response',
        'usage': {
            'input_tokens': 1_000_000,
            'input_tokens_details': {'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 200_000},
            'output_tokens': 100_000,
            'total_tokens': 1_100_000,
        },
    }

    extracted_usage = extract_usage(response_data, provider_id='perplexity', api_flavor='responses')

    assert extracted_usage.model is not None
    assert extracted_usage.model.id == 'perplexity/sonar'
    assert extracted_usage.usage == Usage(input_tokens=1_000_000, cache_read_tokens=200_000, output_tokens=100_000)
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.4625')


def test_openrouter_decisions_usage() -> None:
    response_data = {
        'model': 'typesafe/jev-1.13-20260917',
        'provider': 'TypeSafe',
        'answers': {'is_bug': {'type': 'noul', 'noul': 0.96}},
        'usage': {'cost': 0.000019992, 'input_tokens': 476, 'output_tokens': 70},
    }

    extracted_usage = extract_usage(
        response_data,
        provider_api_url='https://openrouter.ai/api/alpha/decisions',
        api_flavor='decisions',
    )

    assert extracted_usage.provider.id == 'openrouter'
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == 'typesafe/jev-1.13'
    assert extracted_usage.usage == Usage(input_tokens=476, output_tokens=70)
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.000019992')


def test_openrouter_systemone_usage() -> None:
    response_data = {
        'model': 'typesafe/jev-1.14-20261014',
        'answers': {'is_bug': {'type': 'noul', 'noul': 0.96}},
        'usage': {'cost': 0.5, 'input_tokens': 285, 'output_tokens': 23},
    }

    for extracted_usage in (
        extract_usage(response_data, provider_id='openrouter'),
        extract_usage(response_data, provider_api_url='https://openrouter.ai/api/v1/systemone'),
        extract_usage(response_data, provider_id='openrouter', api_flavor='systemone'),
        extract_usage(response_data, provider_api_url='https://openrouter.ai/api/v1/systemone', api_flavor='systemone'),
    ):
        assert extracted_usage.provider.id == 'openrouter'
        assert extracted_usage.model is not None
        assert extracted_usage.model.id == 'typesafe/jev-1.14'
        assert extracted_usage.usage == Usage(input_tokens=285, output_tokens=23)
        assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.00001197')


def test_openrouter_default_flavor_keeps_responses_details() -> None:
    response_data = {
        'model': 'openai/gpt-4o',
        'usage': {
            'input_tokens': 1_000,
            'input_tokens_details': {'cached_tokens': 200},
            'output_tokens': 100,
            'output_tokens_details': {'reasoning_tokens': 25},
        },
    }

    extracted_usage = extract_usage(response_data, provider_id='openrouter')

    assert extracted_usage.usage == Usage(
        input_tokens=1_000, cache_read_tokens=200, output_tokens=100, output_reasoning_tokens=25
    )


def test_openrouter_default_flavor_keeps_anthropic_details() -> None:
    response_data = {
        'model': 'anthropic/claude-sonnet-5.6',
        'usage': {
            'input_tokens': 10,
            'cache_read_input_tokens': 1_000,
            'cache_creation_input_tokens': 200,
            'cache_creation': {'ephemeral_5m_input_tokens': 150, 'ephemeral_1h_input_tokens': 50},
            'server_tool_use': {'web_search_requests': 2},
            'output_tokens': 50,
            'output_tokens_details': {'thinking_tokens': 20},
        },
    }

    extracted_usage = extract_usage(response_data, provider_api_url='https://openrouter.ai/api/v1')

    assert extracted_usage.provider.id == 'openrouter'
    assert extracted_usage.usage == Usage(
        input_tokens=1_210,
        cache_read_tokens=1_000,
        cache_write_tokens=200,
        cache_write_5m_tokens=150,
        cache_write_1h_tokens=50,
        web_searches=2,
        output_tokens=50,
        output_reasoning_tokens=20,
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    # Input is 10 tokens at $2, 1,000 at $0.10, 150 at $2.50 and 50 at $4 per million.
    assert price.input_price == Decimal('0.000695')
    assert price.output_price == Decimal('0.0005')
    assert price.total_price == Decimal('0.021195')


def test_moonshot_chat_usage_bills_cache_writes() -> None:
    response_data = {
        'model': 'kimi-k3',
        'usage': {
            'prompt_tokens': 373,
            'completion_tokens': 112,
            'total_tokens': 485,
            'completion_tokens_details': {'reasoning_tokens': 71},
            'prompt_tokens_details': {'cache_write_tokens': 256},
        },
    }

    extracted_usage = extract_usage(response_data, provider_id='moonshotai', api_flavor='chat')

    assert extracted_usage.usage == Usage(
        input_tokens=373,
        cache_write_tokens=256,
        output_tokens=112,
        output_reasoning_tokens=71,
    )
    price = extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.model_price.cache_write_mtok == Decimal('3')
    assert price.input_price == Decimal('0.001119')
    assert price.output_price == Decimal('0.00168')


def test_modal_responses_usage() -> None:
    response_data = {
        'model': 'moonshotai/Kimi-K3',
        'usage': {
            'input_tokens': 90,
            'input_tokens_details': {'cached_tokens': 64, 'cache_write_tokens': 0},
            'output_tokens': 188,
            'output_tokens_details': {'reasoning_tokens': 169},
            'total_tokens': 278,
        },
    }

    extracted_usage = extract_usage(
        response_data,
        provider_api_url='https://example--kimi-k3.modal.run/v1',
        api_flavor='responses',
    )

    assert extracted_usage.provider.id == 'modal'
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == 'moonshotai/Kimi-K3'
    assert extracted_usage.usage == Usage(
        input_tokens=90,
        cache_read_tokens=64,
        cache_write_tokens=0,
        output_tokens=188,
        output_reasoning_tokens=169,
    )
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).input_price == Decimal('0.0000972')
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).output_price == Decimal('0.00282')
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.0029172')


@pytest.mark.parametrize(
    ('api_flavor', 'usage_data'),
    [
        (
            'chat',
            {
                'prompt_tokens': 2_006,
                'prompt_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 1_920},
                'completion_tokens': 300,
            },
        ),
        (
            'responses',
            {
                'input_tokens': 2_006,
                'input_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 1_920},
                'output_tokens': 300,
            },
        ),
    ],
)
def test_openai_cache_write_tokens(api_flavor: str, usage_data: dict[str, Any]):
    response_data = {'model': 'gpt-5.6-sol', 'usage': usage_data}
    extracted_usage = extract_usage(response_data, provider_id='openai', api_flavor=api_flavor)

    assert extracted_usage.usage == Usage(
        input_tokens=2_006,
        cache_write_tokens=1_920,
        cache_read_tokens=0,
        output_tokens=300,
    )
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.02143')


@pytest.mark.parametrize(
    ('api_flavor', 'usage_data'),
    [
        (
            'chat',
            {
                'prompt_tokens': 2_006,
                'prompt_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 1_920},
                'completion_tokens': 300,
            },
        ),
        (
            'responses',
            {
                'input_tokens': 2_006,
                'input_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 1_920},
                'output_tokens': 300,
            },
        ),
    ],
)
def test_azure_cache_write_tokens(api_flavor: str, usage_data: dict[str, Any]):
    """Azure's OpenAI-compatible v1 API returns the same usage shape as direct OpenAI
    (see test_openai_cache_write_tokens); this mirrors it for the `azure` provider,
    whose extractors were missing the `cache_write_tokens` mapping.

    `gpt-5.6-sol` resolves through Azure's `fallback_model_providers: [openai]`, so the price
    asserts the cache-write premium is actually applied, not just that the tokens were extracted.
    """
    response_data = {'model': 'gpt-5.6-sol', 'usage': usage_data}
    extracted_usage = extract_usage(response_data, provider_id='azure', api_flavor=api_flavor)

    assert extracted_usage.usage == Usage(
        input_tokens=2_006,
        cache_write_tokens=1_920,
        cache_read_tokens=0,
        output_tokens=300,
    )
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.02143')


@pytest.mark.parametrize('provider_id', ['openai', 'azure'])
def test_openai_realtime_usage_modalities(provider_id: str):
    response_data = {
        'type': 'response.done',
        'response': {
            'usage': {
                'input_tokens': 1_000,
                'input_token_details': {
                    'text_tokens': 600,
                    'audio_tokens': 250,
                    'image_tokens': 150,
                    'cached_tokens': 400,
                    'cached_tokens_details': {
                        'text_tokens': 250,
                        'audio_tokens': 100,
                        'image_tokens': 50,
                    },
                },
                'output_tokens': 500,
                'output_token_details': {'text_tokens': 200, 'audio_tokens': 300},
            }
        },
    }

    extracted_usage = extract_usage(response_data, provider_id=provider_id, api_flavor='realtime')

    assert extracted_usage.provider.id == provider_id
    assert extracted_usage.usage == Usage(
        input_tokens=1_000,
        output_tokens=500,
        cache_read_tokens=400,
        input_text_tokens=600,
        output_text_tokens=200,
        input_audio_tokens=250,
        output_audio_tokens=300,
        input_image_tokens=150,
        cache_text_read_tokens=250,
        cache_audio_read_tokens=100,
        cache_image_read_tokens=50,
    )


def test_openai_image_usage_modalities():
    provider = next(provider for provider in providers if provider.id == 'openai')
    usage_data = {
        'input_tokens': 100,
        'input_tokens_details': {'text_tokens': 70, 'image_tokens': 30},
        'output_tokens': 600,
        'output_tokens_details': {'text_tokens': 100, 'image_tokens': 500},
    }
    expected_usage = Usage(
        input_tokens=100,
        output_tokens=600,
        input_text_tokens=70,
        output_text_tokens=100,
        input_image_tokens=30,
        output_image_tokens=500,
    )

    assert provider.extract_usage({'usage': usage_data}, api_flavor='images') == (None, expected_usage)

    with pytest.raises(ValueError, match='input_tokens_details'):
        provider.extract_usage(
            {'usage': {'input_tokens': 100, 'output_tokens': 600}},
            api_flavor='images',
        )


def test_mistral():
    provider = next(provider for provider in providers if provider.id == 'mistral')
    assert provider.name == 'Mistral'
    assert provider.extractors is not None
    # Mistral nests prompt-cache hits under `prompt_tokens_details.cached_tokens`.
    # https://docs.mistral.ai/studio-api/conversations/advanced/prompt-caching
    response_data = {
        'model': 'mistral-large-2512',
        'usage': {
            'prompt_tokens': 1013,
            'completion_tokens': 30,
            'total_tokens': 1043,
            'prompt_tokens_details': {'cached_tokens': 1008},
        },
    }
    usage = provider.extract_usage(response_data)
    assert usage == snapshot(('mistral-large-2512', Usage(input_tokens=1013, cache_read_tokens=1008, output_tokens=30)))

    extracted_usage = extract_usage(response_data, provider_id='mistral')
    assert extracted_usage.usage == snapshot(Usage(input_tokens=1013, cache_read_tokens=1008, output_tokens=30))
    assert extracted_usage.provider.name == snapshot('Mistral')
    # The 1008 cached tokens are billed at `cache_read_mtok` (10% of the input rate), not the full
    # input rate: (1013 - 1008) * 0.5 + 1008 * 0.05 + 30 * 1.5, all per Mtok.
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == snapshot(
        Decimal('0.0000979')
    )

    # The nested mapping is optional: responses without prompt caching still extract cleanly.
    response_data_no_cache = {
        'model': 'mistral-large-2512',
        'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15},
    }
    assert provider.extract_usage(response_data_no_cache) == snapshot(
        ('mistral-large-2512', Usage(input_tokens=10, output_tokens=5))
    )


def test_meta_muse_wonder_chat_and_responses_usage():
    provider = next(provider for provider in providers if provider.id == 'meta')
    chat = {
        'model': 'muse-wonder-1.0',
        'usage': {
            'prompt_tokens': 100,
            'prompt_tokens_details': {'cached_tokens': 20},
            'completion_tokens': 40,
            'completion_tokens_details': {'reasoning_tokens': 10},
        },
    }
    response = {
        'model': 'muse-wonder-1.0',
        'usage': {
            'input_tokens': 100,
            'input_tokens_details': {'cached_tokens': 20},
            'output_tokens': 40,
            'output_tokens_details': {'reasoning_tokens': 10},
        },
    }
    expected = Usage(input_tokens=100, cache_read_tokens=20, output_tokens=40, output_reasoning_tokens=10)
    assert provider.extract_usage(chat, api_flavor='chat') == ('muse-wonder-1.0', expected)
    assert provider.extract_usage(response, api_flavor='responses') == ('muse-wonder-1.0', expected)
    assert extract_usage(chat, provider_id='meta', api_flavor='chat').usage == expected
    assert extract_usage(response, provider_id='meta', api_flavor='responses').usage == expected


def test_mistral_ocr():
    response_data = {
        'model': 'mistral-ocr-4-1-completion',
        'usage_info': {'pages_processed': 29, 'doc_size_bytes': 108_451_500},
    }

    extracted_usage = extract_usage(response_data, provider_id='mistral', api_flavor='ocr')
    assert extracted_usage.usage == Usage(input_document_pages=29)
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == 'mistral-ocr-4-1'
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.116')

    annotated_usage = extract_usage(response_data, provider_id='mistral', api_flavor='ocr_annotated')
    assert annotated_usage.usage == Usage(input_document_pages=29, input_annotated_document_pages=29)
    assert annotated_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.145')


def test_groq_cached_tokens():
    provider = next(provider for provider in providers if provider.id == 'groq')
    response_data = {
        'model': 'llama-3.3-70b-versatile',
        'usage': {
            'prompt_tokens': 19038,
            'completion_tokens': 135,
            'prompt_tokens_details': {'cached_tokens': 18944},
            'completion_tokens_details': {'reasoning_tokens': 94},
        },
    }
    model, usage = provider.extract_usage(response_data)
    assert model == 'llama-3.3-70b-versatile'
    assert usage == Usage(
        input_tokens=19038,
        output_tokens=135,
        cache_read_tokens=18944,
        output_reasoning_tokens=94,
    )

    extracted_usage = extract_usage(response_data, provider_id='groq')
    assert extracted_usage.usage == usage


def test_openrouter_chat_cache_write_tokens():
    provider = next(provider for provider in providers if provider.id == 'openrouter')
    assert provider.name == 'OpenRouter'
    assert provider.extractors is not None
    response_data = {
        'model': 'anthropic/claude-4.6-sonnet-20260217',
        'usage': {
            'prompt_tokens': 4819,
            'completion_tokens': 1906,
            'total_tokens': 6725,
            'prompt_tokens_details': {
                'cached_tokens': 0,
                'cache_write_tokens': 4800,
                'audio_tokens': 17,
            },
            'completion_tokens_details': {
                'audio_tokens': 23,
                'reasoning_tokens': 1200,
            },
        },
    }
    usage = provider.extract_usage(response_data, api_flavor='chat')
    assert usage == snapshot(
        (
            'anthropic/claude-4.6-sonnet-20260217',
            Usage(
                input_tokens=4819,
                cache_write_tokens=4800,
                cache_read_tokens=0,
                output_tokens=1906,
                input_audio_tokens=17,
                output_audio_tokens=23,
                output_reasoning_tokens=1200,
            ),
        )
    )

    extracted_usage = extract_usage(response_data, provider_id='openrouter', api_flavor='chat')
    assert extracted_usage.usage == snapshot(
        Usage(
            input_tokens=4819,
            cache_write_tokens=4800,
            cache_read_tokens=0,
            output_tokens=1906,
            input_audio_tokens=17,
            output_audio_tokens=23,
            output_reasoning_tokens=1200,
        )
    )
    assert extracted_usage.provider.name == snapshot('OpenRouter')
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == snapshot('anthropic/claude-sonnet-4.6')

    extracted_usage_by_url = extract_usage(
        response_data, provider_api_url='https://openrouter.ai/api/v1', api_flavor='chat'
    )
    assert extracted_usage_by_url.usage == extracted_usage.usage


cohere_chat_response_data = {
    'id': 'chatcmpl-00000000-0000-0000-0000-000000000000',
    'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'Done.'}]},
    'usage': {
        'billed_units': {'input_tokens': 13, 'output_tokens': 8},
        'tokens': {'input_tokens': 542, 'output_tokens': 8},
        'cached_tokens': 0,
    },
    'model': 'command-r-plus',
}


def test_cohere_default_flavor_uses_billed_units_and_prices():
    provider = next(provider for provider in providers if provider.id == 'cohere')
    assert provider.name == 'Cohere'
    assert provider.extractors is not None

    usage = provider.extract_usage(cohere_chat_response_data)
    assert usage == snapshot(('command-r-plus', Usage(input_tokens=13, output_tokens=8)))

    extracted_usage = extract_usage(cohere_chat_response_data, provider_id='cohere')
    assert extracted_usage.usage == snapshot(Usage(input_tokens=13, output_tokens=8))
    assert extracted_usage.provider.name == snapshot('Cohere')
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == snapshot('command-r-plus')
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == snapshot(Decimal('0.000159'))


def test_cohere_tokens_flavor_extracts_raw_tokens_and_cache():
    provider = next(provider for provider in providers if provider.id == 'cohere')
    assert provider.name == 'Cohere'
    assert provider.extractors is not None

    # Recorded Cohere JSON fixtures in tests/dataset/usages.json serialize these token fields as integers.
    usage = provider.extract_usage(cohere_chat_response_data, api_flavor='tokens')
    assert usage == snapshot(('command-r-plus', Usage(input_tokens=542, cache_read_tokens=0, output_tokens=8)))

    extracted_usage = extract_usage(cohere_chat_response_data, provider_id='cohere', api_flavor='tokens')
    assert extracted_usage.usage == snapshot(Usage(input_tokens=542, cache_read_tokens=0, output_tokens=8))
    assert extracted_usage.provider.name == snapshot('Cohere')
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == snapshot('command-r-plus')

    # the v2 SDK talks to api.cohere.com, the old pattern only matched api.cohere.ai
    extracted_usage_by_url = extract_usage(
        cohere_chat_response_data, provider_api_url='https://api.cohere.com', api_flavor='tokens'
    )
    assert extracted_usage_by_url.provider.name == snapshot('Cohere')
    assert extracted_usage_by_url.usage == snapshot(Usage(input_tokens=542, cache_read_tokens=0, output_tokens=8))


def test_cohere_tokens_flavor_extracts_cached_tokens_without_tokens_object():
    provider = next(provider for provider in providers if provider.id == 'cohere')
    assert provider.name == 'Cohere'
    assert provider.extractors is not None

    response_data = {
        'model': 'command-r-plus',
        'usage': {
            'billed_units': {'input_tokens': 13, 'output_tokens': 8},
            'cached_tokens': 37,
        },
    }

    usage = provider.extract_usage(response_data, api_flavor='tokens')
    assert usage == snapshot(('command-r-plus', Usage(cache_read_tokens=37)))


def test_cohere_tokens_flavor_errors_without_tokens_or_cached_tokens():
    provider = next(provider for provider in providers if provider.id == 'cohere')
    assert provider.name == 'Cohere'
    assert provider.extractors is not None

    response_data = {
        'model': 'command-r-plus',
        'usage': {
            'billed_units': {'input_tokens': 13, 'output_tokens': 8},
        },
    }

    with pytest.raises(ValueError, match='No usage information found at usage'):
        provider.extract_usage(response_data, api_flavor='tokens')


def test_extracted_usage_calc_price_requires_model():
    extracted_usage = ExtractedUsage(
        usage=Usage(input_tokens=1),
        model=None,
        provider=Provider(id='test', name='Test', api_pattern='test'),
        auto_update_timestamp=None,
    )

    with pytest.raises(ValueError, match='No model reference found in response data and model not provided'):
        extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF)


@pytest.mark.parametrize(
    'response_data,error',
    [
        ({}, snapshot('Missing value at `usage`')),
        ({'model': None}, snapshot('Missing value at `usage`')),
        ({'model': 'x'}, snapshot('Missing value at `usage`')),
        ({'model': 'x', 'usage': {}}, snapshot('Missing value at `usage.input_tokens`')),
        ({'model': 'x', 'usage': 123}, snapshot('Expected `usage` value to be a Mapping, got int')),
        (
            {'model': 'x', 'usage': {'input_tokens': []}},
            snapshot('Expected `usage.input_tokens` value to be a int or float or Decimal, got list'),
        ),
    ],
)
def test_extract_usage_error(response_data: Any, error: str):
    provider = next(provider for provider in providers if provider.id == 'anthropic')
    assert provider.name == 'Anthropic'
    assert provider.extractors is not None

    with pytest.raises(ValueError) as exc_info:
        provider.extract_usage(response_data)

    assert str(exc_info.value) == error


def test_usage_extractor_errors_when_optional_mappings_find_no_usage_values():
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(
                path=[ArrayMatch(type='array-match', field='modality', match=ClauseEquals('AUDIO')), 'tokenCount'],
                dest='input_audio_tokens',
                required=False,
            )
        ],
    )

    with pytest.raises(ValueError, match='No usage information found at usage'):
        extractor.extract({'model': 'test-model', 'usage': {}})


def test_usage_extractor_errors_when_required_nested_path_has_wrong_type():
    extractor = UsageExtractor(
        root='usage',
        mappings=[UsageExtractorMapping(path=['totals', 'input_tokens'], dest='input_tokens')],
    )

    with pytest.raises(ValueError, match='Expected `usage.totals` value to be a dict, got int'):
        extractor.extract({'model': 'test-model', 'usage': {'totals': 1}})


def test_usage_extractor_errors_when_required_array_match_path_has_wrong_type():
    extractor = UsageExtractor(
        root=['usage', ArrayMatch(type='array-match', field='modality', match=ClauseEquals('AUDIO')), 'data'],
        mappings=[UsageExtractorMapping(path='tokenCount', dest='input_audio_tokens')],
    )

    with pytest.raises(ValueError, match='Expected .* value to be a sequence, got dict'):
        extractor.extract({'model': 'test-model', 'usage': {'modality': 'AUDIO', 'tokenCount': 1}})


def test_usage_extractor_errors_when_required_array_match_finds_no_item():
    extractor = UsageExtractor(
        root=['usage', ArrayMatch(type='array-match', field='modality', match=ClauseEquals('AUDIO')), 'data'],
        mappings=[UsageExtractorMapping(path='tokenCount', dest='input_audio_tokens')],
    )

    with pytest.raises(ValueError, match='Unable to find item at .*'):
        extractor.extract({'model': 'test-model', 'usage': [{'modality': 'TEXT', 'data': {'tokenCount': 1}}]})


def test_usage_extractor_errors_when_required_nested_key_is_missing():
    extractor = UsageExtractor(
        root='usage',
        mappings=[UsageExtractorMapping(path=['totals', 'input_tokens'], dest='input_tokens')],
    )

    with pytest.raises(ValueError, match='Missing value at `usage.totals`'):
        extractor.extract({'model': 'test-model', 'usage': {}})


def test_usage_extractor_skips_optional_nested_path_with_wrong_type():
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path=['totals', 'input_tokens'], dest='input_tokens', required=False),
            UsageExtractorMapping(path='output_tokens', dest='output_tokens'),
        ],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'totals': 1, 'output_tokens': 2}}) == (
        'test-model',
        Usage(output_tokens=2),
    )


def test_usage_extractor_skips_optional_nested_path_with_missing_parent():
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path=['totals', 'input_tokens'], dest='input_tokens', required=False),
            UsageExtractorMapping(path='output_tokens', dest='output_tokens'),
        ],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'output_tokens': 2}}) == (
        'test-model',
        Usage(output_tokens=2),
    )


def test_usage_extractor_skips_optional_nested_path_with_null_parent():
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path=['details', 'reasoning_tokens'], dest='output_reasoning_tokens', required=False),
            UsageExtractorMapping(path='output_tokens', dest='output_tokens'),
        ],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'details': None, 'output_tokens': 2}}) == (
        'test-model',
        Usage(output_tokens=2),
    )


def test_usage_extractor_accepts_optional_integral_float_value():
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='prompt_tokens', dest='input_tokens', required=False),
            UsageExtractorMapping(path='output_tokens', dest='output_tokens'),
        ],
    )

    model, usage = extractor.extract({'model': 'test-model', 'usage': {'prompt_tokens': 3.0, 'output_tokens': 2}})

    assert (model, usage) == (
        'test-model',
        Usage(input_tokens=3.0, output_tokens=2),
    )
    assert type(usage.input_tokens) is float


def test_usage_extractor_preserves_decimal_value() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[UsageExtractorMapping(path='duration', dest='audio_seconds')],
    )
    value = Decimal('3.00')

    model, usage = extractor.extract({'model': 'test-model', 'usage': {'duration': value}})

    assert model == 'test-model'
    assert usage.audio_seconds is value


def test_usage_extractor_accumulates_fractional_values_by_destination() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='first_seconds', dest='audio_seconds'),
            UsageExtractorMapping(path='second_seconds', dest='audio_seconds'),
        ],
    )

    model, usage = extractor.extract({'model': 'test-model', 'usage': {'first_seconds': 0.1, 'second_seconds': 0.2}})

    assert model == 'test-model'
    assert usage.audio_seconds == 0.3
    assert type(usage.audio_seconds) is float


def test_usage_extractor_accumulates_mixed_values_as_decimal() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='first_seconds', dest='audio_seconds'),
            UsageExtractorMapping(path='second_seconds', dest='audio_seconds'),
            UsageExtractorMapping(path='whole_seconds', dest='audio_seconds'),
        ],
    )

    model, usage = extractor.extract(
        {
            'model': 'test-model',
            'usage': {
                'first_seconds': Decimal('0.1'),
                'second_seconds': 0.2,
                'whole_seconds': 1,
            },
        }
    )

    assert model == 'test-model'
    assert usage.audio_seconds == Decimal('1.3')
    assert isinstance(usage.audio_seconds, Decimal)


@pytest.mark.parametrize(
    'invalid_value',
    [
        -1,
        -0.1,
        float('nan'),
        float('inf'),
        Decimal('-0.1'),
        Decimal('NaN'),
        Decimal('Infinity'),
        True,
    ],
)
def test_usage_extractor_rejects_invalid_component_before_accumulation(invalid_value: Any) -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='invalid', dest='audio_seconds', required=False),
            UsageExtractorMapping(path='offset', dest='audio_seconds'),
        ],
    )

    with pytest.raises(
        ValueError, match='Invalid usage value for audio_seconds: expected a finite non-negative int, float, or Decimal'
    ):
        extractor.extract({'model': 'test-model', 'usage': {'invalid': invalid_value, 'offset': 2}})


def test_public_extract_usage_preserves_fractional_values() -> None:
    response_data = {
        'model': 'gpt-4.1',
        'usage': {
            'prompt_tokens': 13.0,
            'completion_tokens': 0.25,
            'prompt_tokens_details': {'cached_tokens': None},
            'completion_tokens_details': {'reasoning_tokens': None},
        },
    }

    extracted = extract_usage(response_data, provider_id='openai', api_flavor='chat')

    assert extracted.usage == Usage(input_tokens=13.0, output_tokens=0.25)
    assert type(extracted.usage.input_tokens) is float
    assert type(extracted.usage.output_tokens) is float


def test_usage_extractor_skips_optional_nested_path_after_wrong_type_parent():
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path=['totals', 'nested', 'input_tokens'], dest='input_tokens', required=False),
            UsageExtractorMapping(path='output_tokens', dest='output_tokens'),
        ],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'totals': 1, 'output_tokens': 2}}) == (
        'test-model',
        Usage(output_tokens=2),
    )


def test_usage_extractor_accepts_sequence_root_path():
    extractor = UsageExtractor(
        root=['outer', 'usage'],
        mappings=[UsageExtractorMapping(path='input_tokens', dest='input_tokens')],
    )

    assert extractor.extract({'model': 'test-model', 'outer': {'usage': {'input_tokens': 3}}}) == (
        'test-model',
        Usage(input_tokens=3),
    )


def test_no_flavors():
    provider = Provider(id='test', name='Test', api_pattern='x')

    with pytest.raises(ValueError, match='No extraction logic defined for this provider'):
        provider.extract_usage({})


gemini_response_data = {
    'usageMetadata': {
        'promptTokenCount': 75,
        'candidatesTokenCount': 18,
        'totalTokenCount': 262,
        'trafficType': 'ON_DEMAND',
        'promptTokensDetails': [{'modality': 'TEXT', 'tokenCount': 75}],
        'candidatesTokensDetails': [{'modality': 'TEXT', 'tokenCount': 18}],
        'toolUsePromptTokenCount': 25,
        'thoughtsTokenCount': 144,
    },
    'modelVersion': 'gemini-2.5-flash',
    'createTime': '2025-08-25T14:26:17.534704Z',
    'responseId': 'iXKsaLDRIPqsgLUPotqEyA0',
}
google_provider = next(provider for provider in providers if provider.id == 'google')
assert google_provider.name == 'Google'
assert google_provider.extractors is not None


def test_google():
    usage = google_provider.extract_usage(gemini_response_data)
    assert usage == snapshot(
        (
            'gemini-2.5-flash',
            Usage(
                input_tokens=100,
                output_tokens=162,
                input_text_tokens=75,
                output_text_tokens=18,
                input_tool_tokens=25,
                output_reasoning_tokens=144,
            ),
        )
    )


gemini_response_data_caching = {
    'usageMetadata': {
        'promptTokenCount': 14152,
        'candidatesTokenCount': 60,
        'totalTokenCount': 14271,
        'cachedContentTokenCount': 12239,
        'trafficType': 'ON_DEMAND',
        'promptTokensDetails': [{'modality': 'TEXT', 'tokenCount': 14002}, {'modality': 'AUDIO', 'tokenCount': 150}],
        'cacheTokensDetails': [{'modality': 'AUDIO', 'tokenCount': 129}, {'modality': 'TEXT', 'tokenCount': 12110}],
        'candidatesTokensDetails': [{'modality': 'TEXT', 'tokenCount': 50}, {'modality': 'AUDIO', 'tokenCount': 10}],
        'thoughtsTokenCount': 69,
    },
    'modelVersion': 'gemini-2.5-flash',
}


def test_google_caching():
    model, usage = google_provider.extract_usage(gemini_response_data_caching)
    assert model == snapshot('gemini-2.5-flash')
    assert usage == snapshot(
        Usage(
            input_tokens=14152,
            output_tokens=129,
            cache_read_tokens=12239,
            input_text_tokens=14002,
            output_text_tokens=50,
            cache_text_read_tokens=12110,
            input_audio_tokens=150,
            output_audio_tokens=10,
            cache_audio_read_tokens=129,
            output_reasoning_tokens=69,
        ),
    )
    assert model is not None
    assert calc_price(usage, model, genai_request_timestamp=datetime(2026, 11, 30, tzinfo=UTC)).total_price == snapshot(
        Decimal('0.0012873')
    )


def test_google_caching_public_extraction_parity():
    extracted_usage = extract_usage(gemini_response_data_caching, provider_id='google')

    assert extracted_usage.usage == snapshot(
        Usage(
            input_tokens=14152,
            output_tokens=129,
            cache_read_tokens=12239,
            input_text_tokens=14002,
            output_text_tokens=50,
            cache_text_read_tokens=12110,
            input_audio_tokens=150,
            output_audio_tokens=10,
            cache_audio_read_tokens=129,
            output_reasoning_tokens=69,
        )
    )
    assert extracted_usage.model is not None
    assert (
        extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price
        == calc_price(
            extracted_usage.usage,
            extracted_usage.model.id,
            provider_id='google',
            genai_request_timestamp=PRICES_AS_OF,
        ).total_price
    )


def test_google_extracts_text_image_and_video_token_details():
    response_data = {
        'usageMetadata': {
            'promptTokenCount': 1_000,
            'candidatesTokenCount': 500,
            'cachedContentTokenCount': 300,
            'promptTokensDetails': [
                {'modality': 'TEXT', 'tokenCount': 600},
                {'modality': 'IMAGE', 'tokenCount': 250},
                {'modality': 'DOCUMENT', 'tokenCount': 50},
                {'modality': 'VIDEO', 'tokenCount': 150},
            ],
            'cacheTokensDetails': [
                {'modality': 'TEXT', 'tokenCount': 100},
                {'modality': 'IMAGE', 'tokenCount': 125},
                {'modality': 'DOCUMENT', 'tokenCount': 25},
                {'modality': 'VIDEO', 'tokenCount': 75},
            ],
            'candidatesTokensDetails': [
                {'modality': 'TEXT', 'tokenCount': 300},
                {'modality': 'IMAGE', 'tokenCount': 125},
                {'modality': 'DOCUMENT', 'tokenCount': 25},
                {'modality': 'VIDEO', 'tokenCount': 75},
            ],
        },
        'modelVersion': 'gemini-2.5-flash',
    }

    assert google_provider.extract_usage(response_data) == (
        'gemini-2.5-flash',
        Usage(
            input_tokens=1_000,
            cache_read_tokens=300,
            output_tokens=500,
            input_text_tokens=600,
            cache_text_read_tokens=100,
            output_text_tokens=300,
            input_image_tokens=300,
            input_video_tokens=150,
            cache_image_read_tokens=150,
            cache_video_read_tokens=75,
            output_image_tokens=150,
            output_video_tokens=75,
        ),
    )


def test_google_extracts_tool_use_modalities_from_details():
    response_data = {
        'usageMetadata': {
            'promptTokenCount': 10,
            'candidatesTokenCount': 3,
            'thoughtsTokenCount': 4,
            'toolUsePromptTokenCount': 25,
            'promptTokensDetails': [{'modality': 'TEXT', 'tokenCount': 10}],
            'candidatesTokensDetails': [{'modality': 'TEXT', 'tokenCount': 3}],
            'toolUsePromptTokensDetails': [
                {'modality': 'TEXT', 'tokenCount': 10},
                {'modality': 'AUDIO', 'tokenCount': 5},
                {'modality': 'IMAGE', 'tokenCount': 5},
                {'modality': 'DOCUMENT', 'tokenCount': 2},
                {'modality': 'VIDEO', 'tokenCount': 3},
            ],
        },
        'modelVersion': 'gemini-2.5-flash',
    }

    assert google_provider.extract_usage(response_data) == (
        'gemini-2.5-flash',
        Usage(
            input_tokens=35,
            output_tokens=7,
            input_text_tokens=20,
            output_text_tokens=3,
            input_audio_tokens=5,
            input_audio_tool_tokens=5,
            input_image_tokens=7,
            input_image_tool_tokens=7,
            input_video_tokens=3,
            input_video_tool_tokens=3,
            input_tool_tokens=25,
            input_text_tool_tokens=10,
            output_reasoning_tokens=4,
        ),
    )


gemini_response_data_thoughtless = {
    'usageMetadata': {
        'promptTokenCount': 75,
        'candidatesTokenCount': 18,
        'totalTokenCount': 237,
        'trafficType': 'ON_DEMAND',
        'promptTokensDetails': [{'modality': 'TEXT', 'tokenCount': 75}],
        'candidatesTokensDetails': [{'modality': 'TEXT', 'tokenCount': 18}],
    },
    'modelVersion': 'gemini-2.5-flash',
    'createTime': '2025-08-25T14:26:17.534704Z',
    'responseId': 'iXKsaLDRIPqsgLUPotqEyA0',
}


def test_gemini_response_thoughtless():
    usage = google_provider.extract_usage(gemini_response_data_thoughtless)
    assert usage == snapshot(
        ('gemini-2.5-flash', Usage(input_tokens=75, output_tokens=18, input_text_tokens=75, output_text_tokens=18))
    )


def test_bedrock():
    provider = next(provider for provider in providers if provider.id == 'aws')
    assert provider.name == 'AWS Bedrock'
    assert provider.extractors is not None

    response_data_cache_write = {
        'usage': {'cacheReadInputTokens': 0, 'cacheWriteInputTokens': 11207, 'inputTokens': 9, 'outputTokens': 5}
    }
    usage = provider.extract_usage(response_data_cache_write)
    assert usage == snapshot(
        (None, Usage(input_tokens=11216, cache_write_tokens=11207, cache_read_tokens=0, output_tokens=5))
    )

    extracted_usage = extract_usage(response_data_cache_write, provider_id='aws')
    assert extracted_usage.usage == snapshot(
        Usage(input_tokens=11216, cache_write_tokens=11207, cache_read_tokens=0, output_tokens=5)
    )
    assert extracted_usage.provider.name == snapshot('AWS Bedrock')
    assert extracted_usage.model == snapshot(None)

    response_data_cache_read = {
        'usage': {'cacheReadInputTokens': 11207, 'cacheWriteInputTokens': 0, 'inputTokens': 9, 'outputTokens': 5}
    }
    usage = provider.extract_usage(response_data_cache_read)
    assert usage == snapshot(
        (None, Usage(input_tokens=11216, cache_write_tokens=0, cache_read_tokens=11207, output_tokens=5))
    )

    extracted_usage = extract_usage(response_data_cache_read, provider_id='aws')
    assert extracted_usage.usage == snapshot(
        Usage(input_tokens=11216, cache_write_tokens=0, cache_read_tokens=11207, output_tokens=5)
    )
    assert extracted_usage.provider.name == snapshot('AWS Bedrock')
    assert extracted_usage.model == snapshot(None)

    response_data_no_cache = {'usage': {'inputTokens': 406, 'outputTokens': 53}}
    usage = provider.extract_usage(response_data_no_cache)
    assert usage == snapshot((None, Usage(input_tokens=406, output_tokens=53)))

    extracted_usage = extract_usage(response_data_no_cache, provider_id='aws')
    assert extracted_usage.usage == snapshot(Usage(input_tokens=406, output_tokens=53))
    assert extracted_usage.provider.name == snapshot('AWS Bedrock')
    assert extracted_usage.model == snapshot(None)

    # boto3 endpoint URLs have no trailing slash
    extracted_usage_by_url = extract_usage(
        response_data_no_cache, provider_api_url='https://bedrock-runtime.us-east-1.amazonaws.com'
    )
    assert extracted_usage_by_url.provider.name == snapshot('AWS Bedrock')
    assert extracted_usage_by_url.usage == snapshot(Usage(input_tokens=406, output_tokens=53))

    response_data_pricing = {
        'model': 'amazon.nova-lite-v1:0',
        'usage': {'cacheReadInputTokens': 1504, 'cacheWriteInputTokens': 0, 'inputTokens': 13, 'outputTokens': 5},
    }
    extracted_usage = extract_usage(response_data_pricing, provider_id='aws')
    assert extracted_usage.usage == snapshot(
        Usage(input_tokens=1517, cache_write_tokens=0, cache_read_tokens=1504, output_tokens=5)
    )
    assert extracted_usage.provider.name == snapshot('AWS Bedrock')
    assert extracted_usage.model is not None
    assert extracted_usage.model.id == snapshot('amazon.nova-lite-v1:0')
    assert extracted_usage.calc_price(
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)
    ).total_price == snapshot(Decimal('0.00002454'))


anthropic_response_data = {
    'model': 'claude-sonnet-4-20250514',
    'usage': {
        'input_tokens': 483,
        'cache_creation_input_tokens': 0,
        'cache_read_input_tokens': 0,
        'output_tokens': 78,
    },
}


def test_google_anthropic():
    usage = google_provider.extract_usage(anthropic_response_data, api_flavor='anthropic')
    assert usage == snapshot(
        (
            'claude-sonnet-4-20250514',
            Usage(input_tokens=483, cache_write_tokens=0, cache_read_tokens=0, output_tokens=78),
        )
    )


@pytest.mark.parametrize('dest', ['imaginary_tokens', 'input_mtok', 'requests'])
def test_extractor_warns_and_skips_invalid_destination_string(dest: str) -> None:
    with pytest.warns(
        UserWarning,
        match=(
            f'Unsupported extractor destination for standard extraction: {dest}.*'
            'skips these mappings.*Only estimates that rely on them may be inaccurate.*'
            'Check the spelling of custom keys or refresh from a v3 pricing feed.*upgrade genai-prices'
        ),
    ):
        extractor = UsageExtractor(
            root='usage',
            mappings=[UsageExtractorMapping(path='missing_tokens', dest=dest)],
        )

    assert extractor.extract({'model': 'test-model', 'usage': {}}) == ('test-model', Usage())


def test_extractor_accumulates_by_destination_string() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='prompt_tokens', dest='input_tokens'),
            UsageExtractorMapping(path='cached_tokens', dest='input_tokens', required=False),
            UsageExtractorMapping(path='missing_tokens', dest='output_tokens', required=False),
        ],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'prompt_tokens': 100, 'cached_tokens': 25}}) == (
        'test-model',
        Usage(input_tokens=125),
    )


def test_runtime_extractor_uses_active_global_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = UnitRegistry(
        {
            'input_tokens': {
                'per': 1_000_000,
                'price_key': 'input_mtok',
                'dimensions': {'family': 'tokens', 'direction': 'input'},
            },
            'sausage_tokens': {
                'per': 1_000_000,
                'dimensions': {'family': 'tokens', 'direction': 'input', 'ingredient': 'sausage'},
            },
        }
    )
    monkeypatch.setattr('genai_prices.units._get_registry', lambda: registry)

    extractor = UsageExtractor(
        root='usage',
        mappings=[UsageExtractorMapping(path='sausage_tokens', dest='sausage_tokens')],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'sausage_tokens': 7}}) == (
        'test-model',
        Usage(sausage_tokens=7),
    )


def test_extractor_accumulates_repeated_destination_string_with_zero_values() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='prompt_tokens', dest='input_tokens'),
            UsageExtractorMapping(path='cached_tokens', dest='input_tokens'),
        ],
    )

    assert extractor.extract({'model': 'test-model', 'usage': {'prompt_tokens': 0, 'cached_tokens': 25}}) == (
        'test-model',
        Usage(input_tokens=25),
    )


def test_array_match_skips_non_mapping_items_before_match() -> None:
    extractor = UsageExtractor(
        root=['usage', ArrayMatch(type='array-match', field='modality', match=ClauseEquals('AUDIO')), 'data'],
        mappings=[UsageExtractorMapping(path='tokenCount', dest='input_audio_tokens')],
    )

    assert extractor.extract(
        {
            'model': 'test-model',
            'usage': [None, {'modality': None}, {'modality': 'AUDIO', 'data': {'tokenCount': 9}}],
        }
    ) == (
        'test-model',
        Usage(input_audio_tokens=9),
    )


def test_extractor_ignores_unknown_response_extras() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[UsageExtractorMapping(path='prompt_tokens', dest='input_tokens')],
    )

    assert extractor.extract(
        {'model': 'test-model', 'usage': {'prompt_tokens': 100, 'provider_specific_tokens': 999}}
    ) == (
        'test-model',
        Usage(input_tokens=100),
    )


def test_pricing_rejects_registered_contradictions_with_registry_message() -> None:
    extractor = UsageExtractor(
        root='usage',
        mappings=[
            UsageExtractorMapping(path='prompt_tokens', dest='input_tokens'),
            UsageExtractorMapping(path='audio_tokens', dest='input_audio_tokens'),
        ],
    )

    _, usage = extractor.extract({'model': 'test-model', 'usage': {'prompt_tokens': 50, 'audio_tokens': 100}})

    assert usage == Usage(input_tokens=50, input_audio_tokens=100)
    assert usage.input_tokens == 50
    with pytest.raises(ValueError, match='input_audio_tokens .* cannot exceed input_tokens'):
        ModelPrice(input_mtok=Decimal('1'), input_audio_mtok=Decimal('2')).calc_price(usage)


def test_accumulate_extracted_usage():
    extracted = extract_usage(gemini_response_data, provider_id='google')
    assert extracted.usage == Usage(
        input_tokens=100,
        output_tokens=162,
        input_text_tokens=75,
        output_text_tokens=18,
        input_tool_tokens=25,
        output_reasoning_tokens=144,
    )
    with pytest.raises(TypeError):
        _ = extracted + 1
    with pytest.raises(TypeError):
        _ = None + extracted
    with pytest.raises(TypeError):
        _ = extracted + None
    with pytest.raises(ValueError):
        _ = extracted + extract_usage(anthropic_response_data, provider_id='anthropic')
    with pytest.raises(ValueError, match='providers do not match'):
        _ = extracted + ExtractedUsage(
            usage=Usage(input_tokens=1),
            model=extracted.model,
            provider=Provider(id='other', name='Other', api_pattern='https://other.example'),
            auto_update_timestamp=None,
        )
    double_extracted = extracted + extracted
    assert double_extracted.usage == Usage(
        input_tokens=100 * 2,
        output_tokens=162 * 2,
        input_text_tokens=75 * 2,
        output_text_tokens=18 * 2,
        input_tool_tokens=25 * 2,
        output_reasoning_tokens=144 * 2,
    )
    assert repr(double_extracted) == snapshot(
        "ExtractedUsage(usage=Usage(input_tokens=200, output_tokens=324, input_text_tokens=150, output_text_tokens=36, input_tool_tokens=50, output_reasoning_tokens=288), model=Model(id='gemini-2.5-flash', name='Gemini 2.5 Flash', ...), provider=Provider(id='google', name='Google', ...), auto_update_timestamp=None)"
    )
    assert repr(double_extracted.calc_price(genai_request_timestamp=datetime(2026, 11, 30, tzinfo=UTC))) == snapshot(
        "PriceCalculation(input_price=Decimal('0.00006'), output_price=Decimal('0.00081'), total_price=Decimal('0.00087'), model=Model(id='gemini-2.5-flash', name='Gemini 2.5 Flash', ...), provider=Provider(id='google', name='Google', ...), model_price=ModelPrice($0.3/input MTok, $2.5/output MTok, $0.03/input cache read MTok, $1/input audio MTok, $0.1/input audio cache read MTok, $35/web searches K), auto_update_timestamp=None)"
    )
    assert Usage(input_tokens=10, output_tokens=10) + Usage(output_tokens=10) == Usage(
        input_tokens=10, output_tokens=20
    )
    assert Usage(input_audio_tokens=10) + Usage(input_tokens=10) == Usage(input_audio_tokens=10, input_tokens=10)
    assert Usage(input_tokens=1).__radd__(Usage(output_tokens=2)) == Usage(input_tokens=1, output_tokens=2)
    with pytest.raises(TypeError):
        _ = Usage() + 1

    model_less = ExtractedUsage(
        usage=Usage(input_tokens=5, output_tokens=42),
        model=None,
        provider=extracted.provider,
        auto_update_timestamp=None,
    )
    assert (model_less + model_less).usage == Usage(input_tokens=10, output_tokens=84)
    with pytest.raises(ValueError, match='models do not match'):
        _ = model_less + extracted
    total = sum([extracted, extracted])
    assert isinstance(total, ExtractedUsage)
    assert total.usage == double_extracted.usage
    total_model_less = sum([model_less, model_less])
    assert isinstance(total_model_less, ExtractedUsage)
    assert total_model_less.usage == Usage(input_tokens=10, output_tokens=84)


@pytest.mark.parametrize('with_details', [True, False])
def test_xai_responses_usage_and_price(with_details: bool) -> None:
    # Model and usage excerpt from the public POST /v1/responses example:
    # https://docs.x.ai/developers/rest-api-reference/inference/responses
    # output_tokens includes reasoning, unlike xAI's native and chat completion counts:
    # https://docs.x.ai/cookbook/examples/prompt-caching
    response_data: dict[str, Any] = {
        'model': 'grok-4.20-0309-reasoning',
        'usage': {
            'input_tokens': 131,
            'input_tokens_details': {'cached_tokens': 128},
            'output_tokens': 624,
            'output_tokens_details': {'reasoning_tokens': 246},
            'total_tokens': 755,
        },
    }
    if not with_details:
        del response_data['usage']['input_tokens_details']
        del response_data['usage']['output_tokens_details']

    extracted = extract_usage(response_data, provider_id='x-ai', api_flavor='responses')

    assert extracted.provider.extract_usage(response_data, api_flavor='responses')[0] == 'grok-4.20-0309-reasoning'
    assert extracted.model is not None
    assert extracted.model.id == 'grok-4.20'
    if with_details:
        assert extracted.usage == Usage(
            input_tokens=131, cache_read_tokens=128, output_tokens=624, output_reasoning_tokens=246
        )
    else:
        assert extracted.usage == Usage(input_tokens=131, output_tokens=624)
    price = extracted.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == (Decimal('0.00002935') if with_details else Decimal('0.00016375'))
    assert price.output_price == Decimal('0.00156')
    assert price.total_price == (Decimal('0.00158935') if with_details else Decimal('0.00172375'))


def test_xai_native():
    provider = next(provider for provider in providers if provider.id == 'x-ai')
    response_data = {
        'model': 'grok-4-fast-reasoning',
        'usage': {
            'prompt_tokens': 181,
            'cached_prompt_text_tokens': 162,
            'completion_tokens': 27,
            'reasoning_tokens': 19,
            'prompt_text_tokens': 181,
            'total_tokens': 227,
        },
    }
    model, usage = provider.extract_usage(response_data)
    assert model == 'grok-4-fast-reasoning'
    assert usage == Usage(input_tokens=181, cache_read_tokens=162, output_tokens=46, output_reasoning_tokens=19)

    extracted_usage = extract_usage(response_data, provider_id='x-ai')
    assert extracted_usage.usage == usage
    assert extracted_usage.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.0000349')


def test_xai_realtime_duration_and_message_usage_and_price() -> None:
    provider = next(provider for provider in providers if provider.id == 'x-ai')
    response_data: dict[str, Any] = {
        'type': 'response.done',
        'response': {'usage': {}},
        'usage': {
            'input_tokens': 5,
            'input_token_details': {'text_tokens': 5, 'audio_tokens': 0},
            'output_tokens': 42,
            'output_token_details': {'text_tokens': 3, 'audio_tokens': 39},
            'billable_audio_seconds': 60,
            'input_text_messages': 2,
        },
    }

    model, usage = provider.extract_usage(response_data, api_flavor='realtime')
    assert model is None
    assert usage == Usage(
        input_tokens=5,
        output_tokens=42,
        input_text_tokens=5,
        output_text_tokens=3,
        input_audio_tokens=0,
        output_audio_tokens=39,
        input_text_messages=2,
        audio_seconds=60,
    )
    for model_ref, timestamp, expected_total in [
        ('grok-voice-think-fast-1.0', PRICES_AS_OF, Decimal('0.058')),
        ('grok-voice-think-fast-2.0', PRICES_AS_OF, Decimal('0.088')),
        ('grok-voice-latest', datetime(2026, 8, 4, tzinfo=UTC), Decimal('0.058')),
        ('grok-voice-latest', datetime(2026, 8, 5, tzinfo=UTC), Decimal('0.088')),
    ]:
        price = calc_price(
            usage,
            model_ref=model_ref,
            provider_id='x-ai',
            genai_request_timestamp=timestamp,
        )
        assert price.input_price == Decimal('0.008')
        assert price.output_price == 0
        assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('provider_id', 'expected_output_tokens'),
    [('azure', 8), ('google', 8), ('x-ai', 14)],
)
def test_openai_compatible_reasoning_tokens(provider_id: str, expected_output_tokens: int):
    provider = next(provider for provider in providers if provider.id == provider_id)
    response_data = {
        'model': 'reasoning-model',
        'usage': {
            'prompt_tokens': 10,
            'completion_tokens': 8,
            'completion_tokens_details': {'reasoning_tokens': 6},
        },
    }

    assert provider.extract_usage(response_data, api_flavor='chat') == (
        'reasoning-model',
        Usage(input_tokens=10, output_tokens=expected_output_tokens, output_reasoning_tokens=6),
    )


def test_perplexity_deep_research_additive_output_categories():
    response_data = {
        'model': 'sonar-deep-research',
        'usage': {
            'prompt_tokens': 33,
            'completion_tokens': 11_395,
            'total_tokens': 11_428,
            'citation_tokens': 19_028,
            'num_search_queries': 21,
            'reasoning_tokens': 193_947,
        },
    }

    extracted = extract_usage(response_data, provider_id='perplexity')

    assert extracted.usage == Usage(
        input_tokens=33,
        output_tokens=224_370,
        output_reasoning_tokens=193_947,
        output_citation_tokens=19_028,
        web_searches=21,
    )
    price = extracted.calc_price(genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == Decimal('0.000066')
    assert price.output_price == Decimal('0.711057')
    assert price.total_price == Decimal('0.816123')


def test_perplexity_reasoning_pro_reports_reasoning_in_completion_tokens():
    response_data = {
        'model': 'sonar-reasoning-pro',
        'usage': {
            'prompt_tokens': 17,
            'completion_tokens': 1_152,
            'total_tokens': 1_169,
        },
    }

    extracted = extract_usage(response_data, provider_id='perplexity')

    assert extracted.usage == Usage(input_tokens=17, output_tokens=1_152)


def test_cloudflare_clairic_native_decision_response() -> None:
    # https://developers.cloudflare.com/workers-ai/models/clairic/
    response: dict[str, object] = {
        'result': {
            'model': 'clairic',
            'usage': {
                'state_tokens': 61,
                'image_tokens': 0,
                'schema_tokens': 472,
                'input_tokens': 655,
                'output_tokens': 0,
                'passes': 3,
            },
        },
        'success': True,
        'errors': [],
        'messages': [],
    }
    result = extract_usage(response, provider_id='cloudflare', api_flavor='decisions')
    assert result.model is not None and result.model.id == '@cf/cloudflare/clairic'
    assert result.usage == Usage(input_tokens=655, output_tokens=0)
    assert result.calc_price(genai_request_timestamp=PRICES_AS_OF).total_price == Decimal('0.0001572')


@pytest.mark.parametrize(
    'model,when,price',
    [
        # Clairic's $0.10 was a launch promotion that ended on 1 December 2026
        ('clairic', datetime(2026, 11, 30, 23, 59, tzinfo=UTC), Decimal('0.1')),
        ('clairic', datetime(2026, 12, 1, tzinfo=UTC), Decimal('0.24')),
        # Clairic Flash has its own entry, and its price did not change
        ('clairic-flash', datetime(2026, 11, 30, tzinfo=UTC), Decimal('0.1')),
        ('clairic-flash', datetime(2026, 12, 1, tzinfo=UTC), Decimal('0.1')),
    ],
)
def test_cloudflare_clairic_prices_by_date(model: str, when: datetime, price: Decimal) -> None:
    result = calc_price(
        Usage(input_tokens=1_000_000), model_ref=model, provider_id='cloudflare', genai_request_timestamp=when
    )
    assert result.model.id == f'@cf/cloudflare/{model}'
    assert result.total_price == price


@pytest.mark.parametrize(
    ('api_flavor', 'usage_payload', 'expected_usage'),
    [
        (
            'chat',
            {
                'prompt_tokens': 1_000,
                'prompt_tokens_details': {'cached_tokens': 200, 'cache_write_tokens': 50, 'audio_tokens': 30},
                'completion_tokens': 100,
                'completion_tokens_details': {'reasoning_tokens': 25, 'audio_tokens': 15},
            },
            Usage(
                input_tokens=1_000,
                cache_read_tokens=200,
                cache_write_tokens=50,
                input_audio_tokens=30,
                output_tokens=100,
                output_audio_tokens=15,
                output_reasoning_tokens=25,
            ),
        ),
        (
            'responses',
            {
                'input_tokens': 1_000,
                'input_tokens_details': {'cached_tokens': 200, 'cache_write_tokens': 50},
                'output_tokens': 100,
                'output_tokens_details': {'reasoning_tokens': 25},
            },
            Usage(
                input_tokens=1_000,
                cache_read_tokens=200,
                cache_write_tokens=50,
                output_tokens=100,
                output_reasoning_tokens=25,
            ),
        ),
        (
            'embeddings',
            {'prompt_tokens': 1_000, 'total_tokens': 1_000},
            Usage(input_tokens=1_000),
        ),
    ],
)
def test_trustedrouter_usage_extractors(
    api_flavor: str, usage_payload: dict[str, object], expected_usage: Usage
) -> None:
    response: dict[str, object] = {'model': 'anthropic/claude-haiku-5.5', 'usage': usage_payload}

    extracted = extract_usage(response, provider_id='trustedrouter', api_flavor=api_flavor)

    assert extracted.model is not None
    assert extracted.model.id == 'anthropic/claude-haiku-5.5'
    assert extracted.usage == expected_usage
