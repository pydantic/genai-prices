from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from cassetter.cassette import RawResponse

from prices import source_aws
from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice

from .fixtures import ProviderSnapshot


def keep_priced_models(response: RawResponse) -> RawResponse:  # pragma: no cover - runs only when recording
    offer = json.loads(response.body or b'')
    model_ids = source_aws.MODEL_IDS[offer['offerCode']]
    terms = offer['terms']['OnDemand']
    offer['products'] = {
        sku: product
        for sku, product in offer['products'].items()
        if (product['attributes'].get('model') or product['attributes'].get('titanModel')) in model_ids
        and not source_aws.SKIPPED_USAGE.search(product['attributes']['usagetype'].lower().replace('_', ''))
        and any(
            dimension['unit'] in ('1K tokens', '1k tokens', '1M tokens')
            for term in terms.get(sku, {}).values()
            for dimension in term['priceDimensions'].values()
        )
    }
    offer['terms'] = {'OnDemand': {sku: terms[sku] for sku in offer['products']}}
    response.body = json.dumps(offer).encode()
    response.headers.pop('content-length', None)
    response.headers.pop('Content-Length', None)
    return response


@pytest.fixture(scope='module')
def vcr_config() -> dict[str, Any]:
    return {'before_record_response': keep_priced_models}


def offer(code: str, *rows: tuple[str, str, str, str]) -> dict[str, Any]:
    products: dict[str, Any] = {}
    terms: dict[str, Any] = {}
    for index, (model, usage_type, unit, usd) in enumerate(rows):
        sku = f'SKU{index}'
        products[sku] = {'sku': sku, 'attributes': {'model': model, 'usagetype': usage_type}}
        dimension = {'unit': unit, 'pricePerUnit': {'USD': usd}}
        terms[sku] = {f'{sku}.TERM': {'priceDimensions': {f'{sku}.TERM.RATE': dimension}}}
    return {'offerCode': code, 'products': products, 'terms': {'OnDemand': terms}}


def offers(
    bedrock: list[tuple[str, str, str, str]], foundation_models: list[tuple[str, str, str, str]]
) -> dict[str, dict[str, Any]]:
    return {
        'AmazonBedrock': offer('AmazonBedrock', *bedrock),
        'AmazonBedrockFoundationModels': offer('AmazonBedrockFoundationModels', *foundation_models),
    }


def model(model_id: str, **prices: str) -> ModelInfo:
    return ModelInfo(
        id=model_id,
        match=ClauseEquals(equals=model_id),
        prices=ModelPrice(**{key: Decimal(value) for key, value in prices.items()}),
        prices_checked=date.today(),
    )


def test_aws_splits_in_region_and_global_rates_per_model() -> None:
    models = source_aws.parse_price_lists(
        offers(
            [
                ('Nova 2.0 Lite', 'USE1-Nova2.0Lite-input-tokens', '1K tokens', '0.00033'),
                ('Nova 2.0 Lite', 'USE1-Nova2.0Lite-input-tokens-cross-region-global', '1K tokens', '0.0003'),
                ('Nova 2.0 Lite', 'USE1-Nova2.0Lite-input-tokens-custom-model', '1K tokens', '0.0003'),
                ('Nova 2.0 Lite', 'USE1-Nova2.0Lite-cache-write-input-token-count', '1K tokens', '0'),
                (
                    'Nova 2.0 Lite',
                    'USE1-Nova2.0Lite-cache-write-input-token-count-cross-region-global',
                    '1K tokens',
                    '0',
                ),
                ('Nova 2.0 Lite', 'USE1-Nova2.0Lite-output-tokens', '1K tokens', '0'),
                ('Nova 2.0 Lite', 'USE1-Nova2.0Lite-ProvisionedThroughput-NoCommit-ModelUnits', 'hour', '60.5'),
                ('Nova Sonic', 'USE1-NovaSonic-speech-input-tokens', '1K tokens', '0.0034'),
                ('Nova Sonic', 'USE1-NovaSonic-speech-output-tokens', '1k tokens', '0.0136'),
                ('Nova Sonic', 'USE1-NovaSonic-text-output-tokens', '1K tokens', '0.00024'),
                ('Gemma 3 4B', 'USE1-Gemma-3-4B-IT-output-tokens', '1K tokens', '0.00008'),
                ('Gemma 3 4B', 'USE1-google.gemma-3-4b-it-mantle-output-tokens-standard', '1K tokens', '0.00008'),
                ('Gemma 3 4B', 'USE1-Gemma-3-4B-IT-output-tokens-batch', '1K tokens', '0.00004'),
                ('Kimi K3', 'USE1-moonshotai.kimi-k3-mantle-input-tokens-standard', '1K tokens', '0.0033'),
                ('Kimi K3', 'USE1-moonshotai.kimi-k3-mantle-input-tokens-global-standard', '1K tokens', '0.003'),
                ('Kimi K3', 'USE1-moonshotai.kimi-k3-mantle-input-tokens-global-flex', '1K tokens', '0.0015'),
                ('Minimax M2.1', 'USE1-minimax.minimax-m2.1-mantle-input-tokens-standard', '1K tokens', '0.0003'),
                ('MiniMax M2.5', 'USE1-minimax.minimax-m2.5-output-tokens', '1K tokens', '0.0012'),
                (
                    'Qwen3 235B A22B 2507',
                    'USE1-qwen.qwen3-235b-a22b-2507-mantle-input-tokens-standard',
                    '1K tokens',
                    '0.00022',
                ),
                (
                    'Qwen3 Next 80B A3B',
                    'USE1-qwen.qwen3-next-80b-a3b-instruct-mantle-output-tokens-standard',
                    '1K tokens',
                    '0.0012',
                ),
                ('GLM 4.7 Flash', 'USE1-zai.glm-4.7-flash-input-tokens', '1K tokens', '0.00007'),
                ('DeepSeek V3.1', 'USE1-deepseek.v3.1-mantle-output-tokens-standard', '1K tokens', '0.00168'),
                ('DeepSeek v3.2', 'USE1-deepseek.v3.2-output-tokens', '1K tokens', '0.00185'),
                ('google.gemma-4-e2b', 'USE1-google.gemma-4-e2b-mantle-output-tokens-standard', '1K tokens', '0.00008'),
                (
                    'google.gemma-4-26b-a4b',
                    'USE1-google.gemma-4-26b-a4b-mantle-output-tokens-standard',
                    '1K tokens',
                    '0.0004',
                ),
                ('google.gemma-4-31b', 'USE1-google.gemma-4-31b-mantle-output-tokens-standard', '1K tokens', '0.0004'),
                ('Minimax M2', 'USE1-Minimax-M2-output-tokens', '1K tokens', '0.0012'),
                ('Kimi K2 Thinking', 'USE1-Kimi-K2-Thinking-output-tokens', '1K tokens', '0.0025'),
                ('Kimi K2.5', 'USE1-moonshotai.kimi-k2.5-output-tokens', '1K tokens', '0.003'),
                ('NVIDIA Nemotron Nano 2 VL', 'USE1-Nemotron-Nano-12B-V2-VL-BF16-output-tokens', '1K tokens', '0.0006'),
                ('GPT OSS Safeguard 20B', 'USE1-GPT-OSS-Safeguard-20B-output-tokens', '1K tokens', '0.0002'),
                ('GPT OSS Safeguard 120B', 'USE1-GPT-OSS-Safeguard-120B-output-tokens', '1K tokens', '0.0006'),
                ('Qwen3 Coder Next', 'USE1-qwen.qwen3-coder-next-output-tokens', '1K tokens', '0.0012'),
                ('Writer Palmyra Vision 7B', 'USE1-writer.palmyra-vision-7b-output-tokens', '1K tokens', '0.0006'),
                ('GLM 4.7', 'USE1-zai.glm-4.7-output-tokens', '1K tokens', '0.0022'),
                ('GLM 5', 'USE1-zai.glm5-output-tokens', '1K tokens', '0.0032'),
                ('Nova 2.0 Pro', 'USE1-Nova2.0Pro-text-input-tokens', '1K tokens', '0.001375'),
            ],
            [
                ('Claude Opus 4.1', 'USE1-MP:USE1_InputTokenCount_Global-Units', '1M tokens', '15'),
                ('Claude Haiku 4.5', 'USE1-MP:USE1_CacheWrite1hInputTokenCount_Global-Units', '1M tokens', '2'),
                ('Claude Haiku 4.5', 'USE1-MP:USE1_CacheWriteInputTokenCount-Units', '1M tokens', '1.375'),
                ('Claude Haiku 4.5', 'USE1-MP:USE1_CacheReadInputTokenCount-Units', '1M tokens', '0.11'),
                ('Claude Haiku 5.5', 'USE1-MP:USE1_input_tokens_standard-Units', '1M tokens', '0.11'),
                ('Claude Haiku 5.5', 'USE1-MP:USE1_input_tokens_long_ctx_standard-Units', '1M tokens', '0.55'),
                ('Claude Haiku 5.5', 'USE1-MP:USE1_output_tokens_global_flex-Units', '1M tokens', '0.25'),
                ('Claude Haiku 5.5', 'USE1-MP:USE1_input_tokens_ultrafast-Units', '1M tokens', '0.66'),
                ('Claude Haiku 5.5', 'USE1-MP:USE1_cache_write_tokens_1h_global_standard-Units', '1M tokens', '0.2'),
                ('OpenAI GPT-6.2 Astra', 'USE1-MP:USE1_output_tokens_global_standard-Units', '1M tokens', '40'),
                ('OpenAI GPT-6.2 Sol', 'USE1-MP:USE1_input_tokens_standard-Units', '1M tokens', '2.2'),
                ('OpenAI GPT-6.3 Astra', 'USE1-MP:USE1_cache_read_tokens_global_standard-Units', '1M tokens', '0.4'),
            ],
        )
    )

    assert models == [
        model('us.amazon.nova-2-lite-v1:0', input_mtok='0.33', cache_write_mtok='0'),
        model('global.amazon.nova-2-lite-v1:0', input_mtok='0.3', cache_write_mtok='0'),
        model('amazon.nova-sonic-v1:0', input_audio_mtok='3.4', output_audio_mtok='13.6', output_mtok='0.24'),
        model('google.gemma-3-4b-it', output_mtok='0.08'),
        model('moonshotai.kimi-k3', input_mtok='3.3'),
        model('global.moonshotai.kimi-k3', input_mtok='3'),
        model('minimax.minimax-m2.1', input_mtok='0.3'),
        model('minimax.minimax-m2.5', output_mtok='1.2'),
        model('qwen.qwen3-235b-a22b-2507-v1:0', input_mtok='0.22'),
        model('qwen.qwen3-next-80b-a3b', output_mtok='1.2'),
        model('zai.glm-4.7-flash', input_mtok='0.07'),
        model('deepseek.v3-v1:0', output_mtok='1.68'),
        model('deepseek.v3.2', output_mtok='1.85'),
        model('google.gemma-4-e2b', output_mtok='0.08'),
        model('google.gemma-4-26b-a4b', output_mtok='0.4'),
        model('google.gemma-4-31b', output_mtok='0.4'),
        model('minimax.minimax-m2', output_mtok='1.2'),
        model('moonshot.kimi-k2-thinking', output_mtok='2.5'),
        model('moonshotai.kimi-k2.5', output_mtok='3'),
        model('nvidia.nemotron-nano-12b-v2', output_mtok='0.6'),
        model('openai.gpt-oss-safeguard-20b', output_mtok='0.2'),
        model('openai.gpt-oss-safeguard-120b', output_mtok='0.6'),
        model('qwen.qwen3-coder-next', output_mtok='1.2'),
        model('writer.palmyra-vision-7b', output_mtok='0.6'),
        model('zai.glm-4.7', output_mtok='2.2'),
        model('zai.glm-5', output_mtok='3.2'),
        model('global.anthropic.claude-haiku-4-5-20251001-v1:0', cache_write_1h_mtok='2'),
        model('anthropic.claude-haiku-4-5-20251001-v1:0', cache_write_mtok='1.375', cache_read_mtok='0.11'),
        model('anthropic.claude-haiku-5-5', input_mtok='0.11'),
        model('global.anthropic.claude-haiku-5-5', cache_write_1h_mtok='0.2'),
        model('global.openai.gpt-6.2-astra', output_mtok='40'),
        model('openai.gpt-6.2-sol', input_mtok='2.2'),
        model('global.openai.gpt-6.3-astra', cache_read_mtok='0.4'),
    ]


def test_aws_keeps_models_it_cannot_price_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    rows = [
        ('Llama 3 8B', 'USE1-Llama3-8B-input-tokens', '1K tokens', '0.0003'),
        ('Llama 3 8B', 'USE1-meta.llama3-8b-instruct-mantle-input-tokens-standard', '1K tokens', '0.0004'),
        ('Llama 3 70B', 'USE1-Llama3-70B-thinking-tokens', '1K tokens', '0.0003'),
        ('Llama 3.1 8B', 'USE1-Llama3-1-8B-input-tokens', '1K tokens', '0.00022'),
    ]

    models = source_aws.parse_price_lists(offers(rows, []))

    assert models == [model('meta.llama3-1-8b-instruct-v1:0', input_mtok='0.22')]
    assert capsys.readouterr().out == (
        'AWS: skipped a row it cannot read for meta.llama3-8b-instruct-v1:0; update it by hand. '
        'conflicting input_mtok rates\n'
        'AWS: skipped a row it cannot read for meta.llama3-70b-instruct-v1:0; update it by hand. '
        "unrecognised token usage type 'llama370bthinkingtokens'\n"
    )


def test_aws_keeps_a_model_with_an_unreadable_sku_unchanged_and_reads_the_others(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rows = [
        ('Llama 3 8B', 'USE1-Llama3-8B-input-tokens', '1K tokens', '0.0003'),
        ('Llama 3 8B', 'USE1-Llama3-8B-output-tokens', '1K tokens', 'TBD'),
        ('Llama 3.1 8B', 'USE1-Llama3-1-8B-input-tokens', '1K tokens', '0.00022'),
        # A price the importer skips anyway never makes its model unreadable.
        ('Llama 3.1 8B', 'USE1-Llama3-1-8B-input-tokens-batch', '1K tokens', 'TBD'),
        ('Kimi K3', 'USE1-moonshotai.kimi-k3-mantle-input-tokens-standard', '1K tokens', '0.0006'),
        ('Kimi K3', 'USE1-moonshotai.kimi-k3-mantle-output-tokens-standard', '1K tokens', '0.0025'),
    ]
    price_lists = offers(rows, [])
    del price_lists['AmazonBedrock']['products']['SKU5']['attributes']['usagetype']

    models = source_aws.parse_price_lists(price_lists)

    assert models == [model('meta.llama3-1-8b-instruct-v1:0', input_mtok='0.22')]
    invalid_price, missing_usage = capsys.readouterr().out.splitlines()
    assert invalid_price.startswith(
        'AWS: skipped a row it cannot read for meta.llama3-8b-instruct-v1:0; update it by hand. InvalidOperation: '
    )
    assert missing_usage == (
        'AWS: skipped a row it cannot read for global.moonshotai.kimi-k3, moonshotai.kimi-k3; update it by hand. '
        "KeyError: 'usagetype'"
    )


@pytest.mark.vcr()
def test_aws_main_fetches_recorded_price_lists(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('aws.yml')

    source_aws.main(provider_path)

    assert capsys.readouterr().out == 'AWS prices updated: 0 added, 92 updated\n'
