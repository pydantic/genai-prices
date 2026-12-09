from decimal import Decimal

import pytest

from genai_prices import Usage, calc_price, extract_usage


@pytest.mark.parametrize(
    ('model_ref', 'input_mtok', 'output_mtok'),
    [
        ('GLM-5.3', '2.8', '8.8'),
        ('MiniMax-M3.1-Flash', '0.3', '1.2'),
        ('gemma-4-31B-it', '0.38', '1.15'),
        ('gpt-oss-120b', '0.22', '0.59'),
    ],
)
def test_sambanova_price(model_ref: str, input_mtok: str, output_mtok: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref,
        provider_id='sambanova',
    )

    assert price.provider.id == 'sambanova'
    assert price.model.id == model_ref
    assert price.input_price == Decimal(input_mtok)
    assert price.output_price == Decimal(output_mtok)
    assert price.total_price == Decimal(input_mtok) + Decimal(output_mtok)


def test_sambanova_cache_read_price() -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000),
        'GLM-5.3',
        provider_id='sambanova',
    )

    assert price.input_price == Decimal('0.14')
    assert price.total_price == Decimal('0.14')


def test_sambanova_extract_usage() -> None:
    response_data = {
        'model': 'gpt-oss-120b',
        'usage': {
            'prompt_tokens': 1000,
            'prompt_tokens_details': {'cached_tokens': 200},
            'completion_tokens': 100,
            'completion_tokens_details': {'reasoning_tokens': 40},
        },
    }

    extracted = extract_usage(
        response_data,
        provider_api_url='https://api.sambanova.ai/v1/chat/completions',
        api_flavor='chat',
    )

    assert extracted.provider.id == 'sambanova'
    assert extracted.model is not None
    assert extracted.model.id == 'gpt-oss-120b'
    assert extracted.usage == Usage(
        input_tokens=1000,
        cache_read_tokens=200,
        output_tokens=100,
        output_reasoning_tokens=40,
    )
