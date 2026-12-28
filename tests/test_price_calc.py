import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import ROUND_DOWN, Decimal, localcontext

import pytest
from inline_snapshot import snapshot

from genai_prices import Usage, calc_price, extract_usage
from genai_prices.data import providers
from genai_prices.data_snapshot import DataSnapshot, get_snapshot, set_custom_snapshot
from genai_prices.types import (
    ClauseAnd,
    ClauseContains,
    ClauseEndsWith,
    ClauseEquals,
    ClauseOr,
    ClauseRegex,
    ClauseStartsWith,
    ConditionalPrice,
    MatchLogic,
    ModelInfo,
    ModelPrice,
    PriceCalculation,
    Provider,
    StartDateConstraint,
    Tier,
    TieredPrices,
    TimeOfDateConstraint,
    calc_unit_price,
)
from genai_prices.units import UnitDef, UnitRegistry, _get_registry

from .prices_as_of import PRICES_AS_OF

pytestmark = pytest.mark.anyio


def test_sync_success_with_provider():
    price = calc_price(
        Usage(input_tokens=1000, output_tokens=100),
        model_ref='gpt-4o',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == snapshot(Decimal('0.0025'))
    assert price.output_price == snapshot(Decimal('0.001'))
    assert price.total_price == snapshot(Decimal('0.0035'))
    assert price.model.name == snapshot('gpt 4o')
    assert price.provider.id == snapshot('openai')
    assert price.auto_update_timestamp is None


def test_october_model_prices_and_context_metadata():
    usage = Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000, web_searches=1)
    meta_price = calc_price(
        usage,
        'muse-wonder-1.0',
        provider_api_url='https://api.meta.ai/v1',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )
    assert meta_price.provider.id == 'meta'
    assert meta_price.model.context_window == 1_048_576
    assert meta_price.total_price == Decimal('23.6225')

    mistral_price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        'mistral-large-4-0',
        provider_id='mistral',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )
    assert mistral_price.model.id == 'mistral-large-4'
    assert mistral_price.model.context_window == 1_048_576
    assert mistral_price.total_price == Decimal('2.709')

    openrouter_mistral = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        'mistralai/mistral-large-4-0-20261006',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    assert openrouter_mistral.model.context_window is None
    assert openrouter_mistral.total_price == Decimal('2.709')
    eu_price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        'mistralai/mistral-large-4-0',
        provider_id='openrouter',
        price_context={'route': 'mistral/eu'},
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    assert eu_price.total_price == Decimal('2.9799')
    for price_context, total in ((None, '2.737'), ({'route': 'mistral/eu'}, '3.0107')):
        cut_price = calc_price(
            Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
            'mistralai/mistral-large-4-0',
            provider_id='openrouter',
            price_context=price_context,
            genai_request_timestamp=datetime(2026, 11, 3),
        )
        assert cut_price.total_price == Decimal(total)

    openrouter_meta = calc_price(
        usage, 'meta/muse-wonder-20261012', provider_id='openrouter', genai_request_timestamp=datetime(2026, 10, 17)
    )
    assert openrouter_meta.model.context_window == 1_048_576
    assert openrouter_meta.total_price == Decimal('23.6225')


@pytest.mark.parametrize(
    ('model_ref', 'provider_id', 'expected_model_id', 'expected_total'),
    [
        # Standard mode: 0.9M uncached x $1.25 + 0.1M cached x $0.15 + 1M out x $4.25 + 1 search x $0.0025
        ('muse-spark-1.1', 'meta', 'muse-spark-1.1', Decimal('5.3925')),
        ('muse-spark-1.2', 'meta', 'muse-spark-1.2', Decimal('5.3925')),
        ('muse-spark-1.3', 'meta', 'muse-spark-1.3', Decimal('5.3925')),
        # Contributor mode: 0.9M x $0.10 + 0.1M x $0.002 + 1M x $0.20 + 1 search x $0.0025
        ('muse-spark-1.2-contributor', 'meta', 'muse-spark-1.2-contributor', Decimal('0.2927')),
        ('muse-spark-1.3-contributor', 'meta', 'muse-spark-1.3-contributor', Decimal('0.2927')),
        # Provider inferred from the model ID alone.
        ('muse-spark-1.3', None, 'muse-spark-1.3', Decimal('5.3925')),
        ('meta/muse-spark-1.3-20260902', 'openrouter', 'meta/muse-spark-1.3', Decimal('5.3925')),
        (
            'meta/muse-spark-1.3-contributor-20260902',
            'openrouter',
            'meta/muse-spark-1.3-contributor',
            Decimal('0.2927'),
        ),
    ],
)
def test_muse_spark_standard_and_contributor_prices(
    model_ref: str, provider_id: str | None, expected_model_id: str, expected_total: Decimal
):
    usage = Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000, web_searches=1)
    price = calc_price(
        usage, model_ref, provider_id=provider_id, genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC)
    )
    assert price.model.id == expected_model_id
    assert price.model.context_window == 1_048_576
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('model_ref', 'expected_model_id', 'expected_prices'),
    [
        *(
            (
                f'nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B{suffix}',
                'nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B',
                ModelPrice(input_mtok=Decimal('0.2'), cache_read_mtok=Decimal('0.04'), output_mtok=Decimal('0.5')),
            )
            for suffix in ('', '-NVFP4', '-BF16', '-FP8')
        ),
        *(
            (
                f'nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B{suffix}',
                'nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B',
                ModelPrice(input_mtok=Decimal('0.6'), cache_read_mtok=Decimal('0.12'), output_mtok=Decimal('2.4')),
            )
            for suffix in ('', '-NVFP4', '-BF16', '-FP8')
        ),
    ],
)
def test_baseten_nemotron_matches_the_served_build_name(
    model_ref: str, expected_model_id: str, expected_prices: ModelPrice
):
    """Baseten's Super VL responses name the build `-NVFP4`. The other precision suffixes are assumed, not observed."""
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref,
        provider_id='baseten',
        genai_request_timestamp=datetime(2026, 12, 2, tzinfo=UTC),
    )
    assert price.model.id == expected_model_id
    assert price.model_price == expected_prices


@pytest.mark.parametrize('suffix', ['-Base-BF16', '-NVFP4-Fast', '-GenRM'])
def test_baseten_nemotron_does_not_match_other_suffixes(suffix: str):
    """These name different models or a separately priced build, so they must not get the base model's price."""
    for model_id in ('nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B', 'nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B'):
        with pytest.raises(LookupError):
            calc_price(
                Usage(input_tokens=1), model_id + suffix, provider_id='baseten', genai_request_timestamp=PRICES_AS_OF
            )


@pytest.mark.parametrize(
    ('model_ref', 'expected_provider_id', 'expected_model_id'),
    [
        ('muse-ember-1.0', 'meta', 'muse-ember-1.0'),
        ('pplx-decider-v1.3', 'perplexity', 'pplx-decider-v1.3'),
        ('pplx-decider-flash-v1.2', 'perplexity', 'pplx-decider-flash-v1.2'),
        ('pplx-embed-v1-4b', 'perplexity', 'pplx-embed-v1-4b'),
        ('pplx-embed-v2-context-9b', 'perplexity', 'pplx-embed-v2-context-9b'),
        ('jev-1.14', 'typesafe', 'jev-1.14.0'),
    ],
)
def test_provider_is_found_from_the_model_name_alone(model_ref: str, expected_provider_id: str, expected_model_id: str):
    price = calc_price(Usage(input_tokens=1_000_000), model_ref, genai_request_timestamp=PRICES_AS_OF)
    assert price.provider.id == expected_provider_id
    assert price.model.id == expected_model_id


@pytest.mark.parametrize(
    ('model_ref', 'input_image_tokens', 'expected_total_price'),
    [
        # 1M text tokens x $0.02
        ('pplx-embed-v2-context-0.6b', 0, Decimal('0.02')),
        # 1M image tokens x $0.40
        ('pplx-embed-v2-context-0.6b', 1_000_000, Decimal('0.4')),
        # 1M text tokens x $0.12
        ('pplx-embed-v2-context-9b', 0, Decimal('0.12')),
        # 1M image tokens x $0.42
        ('pplx-embed-v2-context-9b', 1_000_000, Decimal('0.42')),
    ],
)
def test_perplexity_embed_v2_prices(model_ref: str, input_image_tokens: int, expected_total_price: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, input_image_tokens=input_image_tokens),
        model_ref,
        provider_id='perplexity',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.model.id == model_ref
    assert price.total_price == expected_total_price


VERTEX_MUSE_URL = 'https://aiplatform.googleapis.com/v1/projects/p/locations/global/publishers/meta/v1/responses'


@pytest.mark.parametrize(
    ('model_ref', 'input_tokens', 'expected_model_id', 'expected_total'),
    [
        # 0.9M uncached x $4 + 0.1M cached x $0.20 + 1M out x $20
        ('muse-wonder-1.0', 1_000_000, 'muse-wonder-1.0', Decimal('23.62')),
        ('meta/muse-wonder-1.0', 1_000_000, 'muse-wonder-1.0', Decimal('23.62')),
        # 0.9M uncached x $1.25 + 0.1M cached x $0.15 + 1M out x $4.25
        ('muse-spark-1.3', 1_000_000, 'muse-spark-1.3', Decimal('5.39')),
        ('publishers/meta/models/muse-spark-1.3', 1_000_000, 'muse-spark-1.3', Decimal('5.39')),
        # At 200K input tokens: 0.1M uncached x $0.10 + 0.1M cached x $0.004 + 1M out x $0.50
        ('muse-ember-1.0', 200_000, 'muse-ember-1.0', Decimal('0.5104')),
        # Above 200K input tokens: 0.9M uncached x $0.30 + 0.1M cached x $0.012 + 1M out x $1.50
        ('muse-ember-1.0', 1_000_000, 'muse-ember-1.0', Decimal('1.7712')),
        ('meta/muse-ember-1.0', 1_000_000, 'muse-ember-1.0', Decimal('1.7712')),
    ],
)
@pytest.mark.parametrize('by_url', [False, True])
def test_muse_on_vertex_ai(
    model_ref: str, input_tokens: int, expected_model_id: str, expected_total: Decimal, by_url: bool
):
    """Google serves three Muse models at Meta's rates, without Meta's web search charge."""
    usage = Usage(input_tokens=input_tokens, cache_read_tokens=100_000, output_tokens=1_000_000, web_searches=1)
    timestamp = datetime(2026, 12, 2, tzinfo=UTC)
    if by_url:
        price = calc_price(usage, model_ref, provider_api_url=VERTEX_MUSE_URL, genai_request_timestamp=timestamp)
    else:
        price = calc_price(usage, model_ref, provider_id='google', genai_request_timestamp=timestamp)
    assert price.provider.id == 'google'
    assert price.model.id == expected_model_id
    assert price.model.context_window == 1_048_576
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('model_ref', 'input_tokens', 'expected_model_id', 'expected_total'),
    [
        # At 200K input tokens: 0.1M uncached x $2 + 0.1M cached x $0.50 + 1M out x $6
        ('grok-4.7', 200_000, 'grok-4.7', Decimal('6.25')),
        # Above 200K input tokens: 0.9M uncached x $4 + 0.1M cached x $1 + 1M out x $12
        ('xai/grok-4.7', 1_000_000, 'grok-4.7', Decimal('15.7')),
        ('grok-4.6', 1_000_000, 'grok-4.6', Decimal('15.7')),
        # 0.9M uncached x $2.50 + 0.1M cached x $0.40 + 1M out x $5
        ('grok-4.3', 1_000_000, 'grok-4.3', Decimal('7.29')),
        ('grok-4.20-reasoning', 1_000_000, 'xai/grok-4.20-reasoning', Decimal('7.29')),
        # 0.1M uncached x $1.25 + 0.1M cached x $0.20 + 1M out x $2.50
        ('grok-4.20-non-reasoning', 200_000, 'grok-4.20-non-reasoning', Decimal('2.645')),
        # 0.9M uncached x $0.30 + 0.1M cached x $0.03 + 1M out x $1.20
        ('deepseek-ai/deepseek-v4.1-flash-maas', 1_000_000, 'deepseek-ai/deepseek-v4.1-flash-maas', Decimal('1.473')),
        # 0.9M uncached x $0.30 + 0.1M cached x $0.006 + 1M out x $1.20
        ('deepseek-v4.1-flash-1017-maas', 1_000_000, 'deepseek-ai/deepseek-v4.1-flash-1017-maas', Decimal('1.4706')),
        # 0.9M uncached x $1.40 + 0.1M cached x $0.14 + 1M out x $4.40
        ('zai-org/glm-5.2-maas', 1_000_000, 'zai-org/glm-5.2-maas', Decimal('5.674')),
        # No cache hit rate, so cached tokens bill as input: 1M x $0.09 + 1M out x $0.36
        ('openai/gpt-oss-120b-maas', 1_000_000, 'openai/gpt-oss-120b-maas', Decimal('0.45')),
        (
            'meta/llama-4-maverick-17b-128e-instruct-maas',
            1_000_000,
            'llama-4-maverick-17b-128e-instruct-maas',
            Decimal('1.5'),
        ),
        ('llama-4-scout-17b-16e-instruct-maas', 1_000_000, 'llama-4-scout-17b-16e-instruct-maas', Decimal('0.95')),
        ('mistral-medium-3', 1_000_000, 'mistral-medium-3', Decimal('2.4')),
        ('mistral-small-2503', 1_000_000, 'mistral-small-2503', Decimal('0.4')),
        ('publishers/mistralai/models/codestral-2', 1_000_000, 'codestral-2', Decimal('1.2')),
    ],
)
def test_partner_models_on_vertex_ai(
    model_ref: str, input_tokens: int, expected_model_id: str, expected_total: Decimal
):
    """Rates from https://cloud.google.com/model-garden/partner-models/pricing on 2026-12-03."""
    price = calc_price(
        Usage(input_tokens=input_tokens, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref,
        provider_id='google',
        genai_request_timestamp=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert price.model.id == expected_model_id
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('model_ref', 'expected_total'),
    [
        # 1M x $0.045 + 1M out x $0.18
        ('gpt-oss-120b-maas', Decimal('0.225')),
        # 1M x $0.175 + 1M out x $0.575
        ('llama-4-maverick-17b-128e-instruct-maas', Decimal('0.75')),
        # 1M x $0.125 + 1M out x $0.35
        ('llama-4-scout-17b-16e-instruct-maas', Decimal('0.475')),
    ],
)
def test_partner_model_batch_rates_on_vertex_ai(model_ref: str, expected_total: Decimal):
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref,
        provider_id='google',
        genai_request_timestamp=datetime(2026, 12, 3, tzinfo=UTC),
        price_context={'processing': 'batch'},
    )
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('request_date', 'expected_total'),
    [
        # Realtime estimate before the batch rates were verified: 1M x $1 + 1M out x $3
        (datetime(2026, 12, 5, tzinfo=UTC), Decimal('4')),
        # Batch (24h) from the verification date: 1M x $0.5 + 1M out x $1.5
        (datetime(2026, 12, 6, tzinfo=UTC), Decimal('2')),
    ],
)
def test_doubleword_ergo_batch_rates_start_on_their_verification_date(request_date: datetime, expected_total: Decimal):
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        'Amazon-FMR/Ergo',
        provider_id='doubleword',
        genai_request_timestamp=request_date,
        price_context={'processing': 'batch'},
    )
    assert price.total_price == expected_total


def test_mistral_ocr_on_vertex_ai_bills_per_page():
    """Google lists $0.0005 per page."""
    price = calc_price(
        Usage(input_document_pages=1_000),
        'mistral-ocr-2505',
        provider_id='google',
        genai_request_timestamp=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert price.total_price == Decimal('0.5')


@pytest.mark.parametrize('model_ref', ['grok-4.7', 'mistral-medium-3', 'llama-4-scout-17b-16e-instruct-maas'])
def test_partner_model_names_do_not_select_google_without_a_provider(model_ref: str):
    """Google's `model_match` does not claim partner model names, so a bare name still finds its vendor or nothing."""
    try:
        price = calc_price(Usage(input_tokens=1), model_ref, genai_request_timestamp=PRICES_AS_OF)
    except LookupError:
        return
    assert price.provider.id != 'google'


def test_a_bare_muse_id_still_finds_meta():
    price = calc_price(Usage(input_tokens=1_000_000), 'muse-wonder-1.0', genai_request_timestamp=PRICES_AS_OF)
    assert price.provider.id == 'meta'


def test_openai_decisions_price_and_usage_extraction():
    pinned = datetime(2026, 10, 18, tzinfo=UTC)
    decisions_usage = Usage(input_tokens=1_000, cache_read_tokens=200, output_tokens=100)
    decisions_price = calc_price(
        decisions_usage, model_ref='gpt-6-luna', provider_id=' OPENAI-DECISIONS ', genai_request_timestamp=pinned
    )
    openai_price = calc_price(
        decisions_usage, model_ref='gpt-6-luna', provider_id='openai', genai_request_timestamp=pinned
    )

    assert decisions_price.provider.id == 'openai-decisions'
    assert decisions_price.total_price == Decimal('0.000100')
    assert openai_price.total_price == Decimal('0.000132')
    shared_url_price = calc_price(
        Usage(input_tokens=1),
        model_ref='gpt-6-luna',
        provider_api_url='https://api.openai.com/v1/decisions',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert shared_url_price.provider.id == 'openai'

    for api_flavor in ('default', 'responses'):
        extracted = extract_usage(
            {
                'model': 'gpt-6-luna',
                'usage': {
                    'input_tokens': 1_000,
                    'input_tokens_details': {'cached_tokens': 200, 'cache_write_tokens': 50},
                    'output_tokens': 100,
                    'output_tokens_details': {'reasoning_tokens': 25},
                },
            },
            provider_id='openai-decisions',
            api_flavor=api_flavor,
        )
        assert extracted.model is not None
        assert extracted.model.id == 'gpt-6-luna'
        assert extracted.usage == Usage(
            input_tokens=1_000,
            cache_read_tokens=200,
            cache_write_tokens=50,
            output_tokens=100,
            output_reasoning_tokens=25,
        )
        assert calc_price(
            extracted.usage,
            model_ref=extracted.model.id,
            provider_id='openai-decisions',
            genai_request_timestamp=pinned,
        ).total_price == Decimal('0.000100')

    for input_tokens, expected in ((272_000, Decimal('0.0272')), (272_001, Decimal('0.0544002'))):
        tier_price = calc_price(
            Usage(input_tokens=input_tokens, cache_read_tokens=100_000, cache_write_tokens=50_000),
            model_ref='gpt-6-luna',
            provider_id='openai-decisions',
            genai_request_timestamp=pinned,
        )
        assert tier_price.total_price == expected

    with pytest.raises(LookupError, match="Unable to find model with model_ref='gpt-6-sol'"):
        calc_price(
            Usage(input_tokens=1),
            model_ref='gpt-6-sol',
            provider_id='openai-decisions',
            genai_request_timestamp=PRICES_AS_OF,
        )


@pytest.mark.parametrize(
    ('model_ref', 'expected_total_price'),
    [
        ('composer-2.5', Decimal('3.2')),
        ('composer-2.5-fast', Decimal('18.5')),
        ('grok-4.5', Decimal('8.5')),
        ('grok-4.5-fast', Decimal('23')),
        ('grok-4.6', Decimal('8.5')),
        ('grok-4.6-fast', Decimal('17')),
    ],
)
def test_cursor_model_prices(model_ref: str, expected_total_price: Decimal):
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='cursor',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.total_price == expected_total_price


@pytest.mark.parametrize(
    ('model_ref', 'input_tokens', 'expected_total_price'),
    [
        ('grok-4.7', 256_000, Decimal('6.362')),
        ('grok-4.7', 256_001, Decimal('12.724004')),
        ('grok-4.7-fast', 256_000, Decimal('12.724')),
        ('grok-4.7-fast', 256_001, Decimal('19.086006')),
    ],
)
def test_cursor_grok_4_7_long_context_prices(model_ref: str, input_tokens: int, expected_total_price: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=input_tokens, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='cursor',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.total_price == expected_total_price
    assert price.model.context_window == 500_000


def test_cursor_provider_inference():
    composer_price = calc_price(
        Usage(input_tokens=1), model_ref='composer-2.5[fast=true]', genai_request_timestamp=PRICES_AS_OF
    )
    grok_price = calc_price(
        Usage(input_tokens=1),
        model_ref='grok-4.6[fast=false]',
        provider_api_url='https://api.cursor.com/v1/agents',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert composer_price.provider.id == 'cursor'
    assert composer_price.model.id == 'composer-2.5-fast'
    assert grok_price.provider.id == 'cursor'
    assert grok_price.model.id == 'grok-4.6'


ELEVENLABS_USAGE = Usage(audio_seconds=60, input_tokens=1_000_000, cache_read_tokens=500_000, output_tokens=1_000_000)
ELEVENLABS_TIMESTAMP = datetime(2026, 10, 22, tzinfo=UTC)


@pytest.mark.parametrize(
    ('model_ref', 'expected_total_price'),
    [
        ('eleven_realtime_v1_max', Decimal('10.07')),
        ('eleven_realtime_v1_mini', Decimal('6.28')),
        ('ELEVEN_REALTIME_V1_MAX', Decimal('10.07')),
    ],
)
def test_elevenlabs_realtime_prices(model_ref: str, expected_total_price: Decimal):
    by_provider_id = calc_price(
        ELEVENLABS_USAGE, model_ref, provider_id='elevenlabs', genai_request_timestamp=ELEVENLABS_TIMESTAMP
    )
    by_model_namespace = calc_price(ELEVENLABS_USAGE, model_ref, genai_request_timestamp=ELEVENLABS_TIMESTAMP)

    for price in (by_provider_id, by_model_namespace):
        assert price.provider.id == 'elevenlabs'
        assert price.total_price == expected_total_price


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.elevenlabs.io',
        'https://api.us.elevenlabs.io/v1/convai',
        'https://api.eu.residency.elevenlabs.io/v1/convai',
        'https://api.in.residency.elevenlabs.io/v1/convai',
        'https://api.sg.residency.elevenlabs.io/v1/convai',
    ],
)
def test_elevenlabs_realtime_selected_by_api_url(provider_api_url: str):
    price = calc_price(
        ELEVENLABS_USAGE,
        'eleven_realtime_v1_max',
        provider_api_url=provider_api_url,
        genai_request_timestamp=ELEVENLABS_TIMESTAMP,
    )

    assert price.provider.id == 'elevenlabs'
    assert price.total_price == Decimal('10.07')


@pytest.mark.parametrize(
    'provider_api_url',
    ['https://api.elevenlabs.io.evil.example/v1', 'https://api.elevenlabs.ioevil.example/v1'],
)
def test_elevenlabs_api_url_requires_the_real_host(provider_api_url: str):
    with pytest.raises(LookupError, match='Unable to find provider'):
        calc_price(
            Usage(input_tokens=1),
            'eleven_realtime_v1_max',
            provider_api_url=provider_api_url,
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_elevenlabs_does_not_price_other_models_in_its_namespace():
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(
            Usage(input_tokens=1),
            'eleven_multilingual_v2',
            provider_id='elevenlabs',
            genai_request_timestamp=PRICES_AS_OF,
        )


@pytest.mark.parametrize(
    ('model_ref', 'expected_total_price'),
    [
        ('claude-fable-5', Decimal('61')),
        ('claude-fable-5.1', Decimal('60.25')),
        ('claude-haiku-4.5', Decimal('6.10')),
        ('claude-opus-4.8-fast', Decimal('61')),
        ('claude-opus-5.5', Decimal('24.2')),
        ('claude-sonnet-4.6', Decimal('18.3')),
        ('claude-sonnet-5', Decimal('12.2')),
        ('claude-sonnet-5.5', Decimal('12.1')),
        ('gemini-3.6-flash', Decimal('4.575')),
        ('gemini-4-hydrogen', Decimal('9.075')),
        ('gemini-4-neon', Decimal('18.15')),
        ('gpt-5-mini', Decimal('2.275')),
        ('gpt-5.4-nano', Decimal('1.47')),
        ('gpt-6-astra', Decimal('97')),
        ('gpt-6.1-sol', Decimal('19.2')),
        ('grok-4.7', Decimal('17')),
        ('kimi-k3', Decimal('18.3')),
        ('mai-code-1.1-flash', Decimal('1.42')),
    ],
)
def test_github_copilot_model_prices(model_ref: str, expected_total_price: Decimal):
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='github-copilot',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == model_ref
    assert price.total_price == expected_total_price


@pytest.mark.parametrize(
    ('input_tokens', 'expected_total_price'),
    [
        (200_000, Decimal('0.04125')),
        (200_001, Decimal('0.0819004')),
    ],
)
def test_github_copilot_long_context_tier(input_tokens: int, expected_total_price: Decimal):
    """Copilot's long-context rates reprice the whole request once the prompt crosses the threshold."""
    price = calc_price(
        Usage(input_tokens=input_tokens, cache_write_tokens=1_000, output_tokens=1_000),
        model_ref='gpt-5.6-luna',
        provider_id='github-copilot',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.total_price == expected_total_price


def test_github_copilot_included_model_is_free():
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='gpt-4.1-2025-04-14',
        provider_id='github-copilot',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'gpt-4.1'
    assert price.model.context_window == 128000
    assert price.total_price == Decimal(0)


def test_github_copilot_provider_inference():
    by_alias = calc_price(
        Usage(input_tokens=1), model_ref='claude-haiku-4.5', provider_id='copilot', genai_request_timestamp=PRICES_AS_OF
    )
    by_api_url = calc_price(
        Usage(input_tokens=1),
        model_ref='gpt-5.4-2026-03-05',
        provider_api_url='https://api.githubcopilot.com/responses',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert by_alias.provider.id == 'github-copilot'
    assert by_alias.model.id == 'claude-haiku-4.5'
    assert by_api_url.provider.id == 'github-copilot'
    assert by_api_url.model.id == 'gpt-5.4'


def test_github_copilot_does_not_claim_vendor_namespaces():
    """Copilot resells IDs that other providers own, so it must never win a bare model lookup."""
    snapshot_data = get_snapshot()

    assert snapshot_data.find_provider('claude-haiku-4.5', None, None).id == 'anthropic'
    assert snapshot_data.find_provider('gemini-3.6-flash', None, None).id == 'google'


@pytest.mark.parametrize(
    ('model_ref', 'expected_total_price'),
    [
        ('deepseek/deepseek-v4-flash-latest', Decimal('0.448')),
        ('deepseek/deepseek-v4-pro', Decimal('5.42')),
        ('moonshotai/kimi-k3', Decimal('18.3')),
        ('thinkingmachines/inkling-small', Decimal('1.8')),
        ('trinity-large-thinking', Decimal('1.11')),
        ('zai-org/glm-5.2', Decimal('6.06')),
    ],
)
def test_arcee_model_prices(model_ref: str, expected_total_price: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='arcee',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.total_price == expected_total_price


def test_arcee_provider_inference() -> None:
    explicit_price = calc_price(
        Usage(input_tokens=1),
        model_ref='trinity-large-thinking',
        provider_id='arcee',
        genai_request_timestamp=PRICES_AS_OF,
    )
    url_price = calc_price(
        Usage(input_tokens=1),
        model_ref='deepseek/deepseek-v4-pro',
        provider_api_url='https://api.arcee.ai/api/v1/chat/completions',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert explicit_price.provider.id == 'arcee'
    assert url_price.provider.id == 'arcee'

    with pytest.raises(LookupError, match='in deepseek'):
        calc_price(Usage(input_tokens=1), model_ref='deepseek/deepseek-v4-pro', genai_request_timestamp=PRICES_AS_OF)


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://claude.googleapis.com/v1/projects/p/locations/global/messages',
        'https://claude.googleapis.com/v1/projects/p/locations/global/workspaces/w/invoke',
    ],
)
def test_anthropic_managed_claude_on_google_cloud(provider_api_url: str) -> None:
    """claude.googleapis.com is Anthropic-managed, so Anthropic's rates apply there, not Vertex's."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='claude-opus-5-5',
        provider_api_url=provider_api_url,
        price_context={'speed': 'fast'},
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.provider.id == 'anthropic'
    assert price.total_price == Decimal('48')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://claude.googleapis.com.example.net/v1/messages',
        'https://claude.googleapis.comx/v1/messages',
        'https://api.anthropic.com.example.net/v1/messages',
        'https://googleapis.com.example.net/v1/messages',
    ],
)
def test_provider_api_url_requires_the_real_host(provider_api_url: str) -> None:
    """The patterns are prefix matches (re.match), so a look-alike host must not select a provider."""
    with pytest.raises(LookupError):
        calc_price(
            Usage(input_tokens=1),
            'claude-opus-5-5',
            provider_api_url=provider_api_url,
            genai_request_timestamp=PRICES_AS_OF,
        )


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://claude.googleapis.com',
        'https://claude.googleapis.com:443/v1/messages',
        'https://api.anthropic.com/v1/messages',
        'https://api.anthropic.com:443/v1/messages',
    ],
)
def test_provider_api_url_accepts_the_real_host(provider_api_url: str) -> None:
    """The host boundary must still accept the bare host and the port form."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='claude-opus-5-5',
        provider_api_url=provider_api_url,
        price_context={'speed': 'fast'},
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.provider.id == 'anthropic'
    assert price.total_price == Decimal('48')


def test_vertex_ai_claude_still_uses_google_provider() -> None:
    """Excluding claude.googleapis.com must not move Vertex AI's Claude entries off the google provider."""
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref='claude-3-5-sonnet',
        provider_api_url='https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/us-central1/publishers/anthropic/models/claude-3-5-sonnet:rawPredict',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.provider.id == 'google'


@pytest.mark.parametrize(
    ('model_ref', 'expected_total_price'),
    [
        ('databricks-kimi-k3', Decimal('18.3')),
        ('databricks-kimi-k3-1-pro', Decimal('12.2')),
        ('system.ai.kimi-k3-1-pro', Decimal('12.2')),
        ('databricks-deepseek-v4-flash-0731', Decimal('0.448')),
        ('databricks-deepseek-v4-pro-0813', Decimal('5.412')),
        ('system.ai.glm-5-3', Decimal('6.06')),
        ('databricks-qwen35-122b-a10b', Decimal('2.64')),
        ('databricks-gpt-oss-120b', Decimal('0.9')),
    ],
)
def test_databricks_model_prices(model_ref: str, expected_total_price: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='databricks',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.total_price == expected_total_price


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://my-workspace.cloud.databricks.com/serving-endpoints/chat/completions',
        'https://adb-1234567890123456.7.azuredatabricks.net/serving-endpoints/databricks-gpt-oss-120b/invocations',
        'https://1234567890123456.7.gcp.databricks.com/ai-gateway/mlflow/v1/chat/completions',
    ],
)
def test_databricks_api_url(provider_api_url: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref='databricks-gpt-oss-120b',
        provider_api_url=provider_api_url,
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.provider.id == 'databricks'
    assert price.total_price == Decimal('0.15')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://my-workspace.cloud.databricks.com.evil.test/serving-endpoints/chat/completions',
        'https://adb-1234567890123456.7.azuredatabricks.net.evil.test/serving-endpoints/databricks-gpt-oss-120b/invocations',
        'https://1234567890123456.7.gcp.databricks.com.evil.test/ai-gateway/mlflow/v1/chat/completions',
        'https://my-workspace.cloud.databricks.com/api/2.0/clusters/list',
    ],
)
def test_databricks_api_url_rejects_other_hosts_and_paths(provider_api_url: str) -> None:
    with pytest.raises(LookupError, match='Unable to find provider provider_api_url='):
        calc_price(
            Usage(input_tokens=1),
            model_ref='databricks-gpt-oss-120b',
            provider_api_url=provider_api_url,
            genai_request_timestamp=PRICES_AS_OF,
        )


@pytest.mark.parametrize(
    ('speed', 'expected_total_price'),
    [
        (None, Decimal('0.48')),
        ('fast', Decimal('0.96')),
    ],
)
def test_anthropic_managed_fast_mode_on_google_cloud(speed: str | None, expected_total_price: Decimal) -> None:
    """The Anthropic-managed endpoint applies fast mode and stays on the anthropic provider (#935)."""
    price_context = {} if speed is None else {'speed': speed}
    price = calc_price(
        Usage(input_tokens=10_000, output_tokens=10_000),
        model_ref='claude-fable-5-2',
        provider_api_url='https://claude.googleapis.com/v1/projects/p/locations/global/messages',
        price_context=price_context,
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.provider.id == 'anthropic'
    assert price.total_price == expected_total_price


def test_databricks_provider_inference() -> None:
    snapshot_data = get_snapshot()

    assert snapshot_data.find_provider('databricks-gpt-oss-120b', None, None).id == 'databricks'
    assert snapshot_data.find_provider('system.ai.kimi-k3', None, None).id == 'databricks'
    assert snapshot_data.find_provider('kimi-k3', None, None).id == 'moonshotai'

    litellm_price = calc_price(
        Usage(input_tokens=1),
        model_ref='databricks/databricks-gpt-oss-120b',
        provider_id='litellm',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert litellm_price.provider.id == 'databricks'
    assert litellm_price.model.id == 'databricks-gpt-oss-120b'


@pytest.mark.parametrize(
    ('model_ref', 'expected_input_price'),
    [
        ('gpt-5.6-sol', Decimal('0.00625')),
        ('gpt-5.6-terra', Decimal('0.0025')),
        ('gpt-5.6-luna', Decimal('0.00025')),
    ],
)
def test_gpt_5_6_cache_write_price(model_ref: str, expected_input_price: Decimal):
    price = calc_price(
        Usage(input_tokens=1_000, cache_write_tokens=1_000),
        model_ref=model_ref,
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == expected_input_price
    assert price.output_price == Decimal(0)
    assert price.total_price == expected_input_price


@pytest.mark.parametrize(
    ('model_ref', 'short_write_rate', 'long_write_rate'),
    [
        ('gpt-5.6-sol', Decimal('6.25'), Decimal('12.5')),
        ('gpt-5.6-terra', Decimal('2.5'), Decimal('5')),
        ('gpt-5.6-luna', Decimal('0.25'), Decimal('0.5')),
    ],
)
def test_gpt_5_6_cache_write_price_context_boundary(
    model_ref: str,
    short_write_rate: Decimal,
    long_write_rate: Decimal,
):
    for tokens, rate in ((272_000, short_write_rate), (272_001, long_write_rate)):
        price = calc_price(
            Usage(input_tokens=tokens, cache_write_tokens=tokens),
            model_ref=model_ref,
            provider_id='openai',
            genai_request_timestamp=PRICES_AS_OF,
        )

        expected_input_price = rate * tokens / 1_000_000
        assert price.input_price == expected_input_price
        assert price.output_price == Decimal(0)
        assert price.total_price == expected_input_price


@pytest.mark.parametrize('model_ref', ['gpt-live-1', 'gpt-live-1.1'])
@pytest.mark.parametrize(
    ('audio_seconds', 'total'),
    [(60, Decimal('0.05')), (3_600, Decimal('3')), (90, Decimal('0.075'))],
)
def test_gpt_live_prices_session_duration(model_ref: str, audio_seconds: int, total: Decimal):
    """GPT-Live bills the voice session by the second, one rate for input and output audio."""
    price = calc_price(
        Usage(audio_seconds=audio_seconds),
        model_ref=model_ref,
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'gpt-live-1'
    assert price.total_price == total


def test_gpt_live_1_duration_is_extracted_from_live_usage():
    """Live's `session.usage.updated` and `session.closed` report `usage.seconds`, a running total."""
    extracted = extract_usage({'usage': {'seconds': 60.0}}, provider_id='openai', api_flavor='live')

    assert extracted.usage == Usage(audio_seconds=60.0)
    price = calc_price(
        extracted.usage, model_ref='gpt-live-1', provider_id='openai', genai_request_timestamp=PRICES_AS_OF
    )
    assert price.total_price == Decimal('0.05')


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'short_total', 'long_total'),
    [
        ('gpt-6-sol', 'gpt-6-sol', Decimal('0.4087'), Decimal('1.2124')),
        ('gpt-6-sol-2026-09-22', 'gpt-6-sol', Decimal('0.4087'), Decimal('1.2124')),
        ('gpt-6-luna', 'gpt-6-luna', Decimal('0.020435'), Decimal('0.06062')),
        ('gpt-6-luna-2026-09-22', 'gpt-6-luna', Decimal('0.020435'), Decimal('0.06062')),
    ],
)
def test_gpt_6_sol_luna_prices(model_ref: str, model_id: str, short_total: Decimal, long_total: Decimal):
    for input_tokens, expected_total in ((200_000, short_total), (300_000, long_total)):
        price = calc_price(
            Usage(input_tokens=input_tokens, cache_read_tokens=1_000, cache_write_tokens=1_000, output_tokens=1_000),
            model_ref=model_ref,
            provider_id='openai',
            genai_request_timestamp=PRICES_AS_OF,
        )

        assert price.model.id == model_id
        assert price.model.context_window == 1_050_000
        assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('model_ref', 'standard_total', 'long_total'),
    [
        ('gpt-6-sol', Decimal('0.5527'), Decimal('1.100404')),
        ('gpt-6.1-sol', Decimal('0.5526'), Decimal('1.100204')),
        ('gpt-6.1-terra', Decimal('0.2763'), Decimal('0.550102')),
        ('gpt-6-luna', Decimal('0.027635'), Decimal('0.0550202')),
    ],
)
def test_gpt_6_sol_luna_long_context_boundary(model_ref: str, standard_total: Decimal, long_total: Decimal):
    for tokens, expected_total in ((272_000, standard_total), (272_001, long_total)):
        price = calc_price(
            Usage(input_tokens=tokens, cache_read_tokens=1_000, cache_write_tokens=1_000, output_tokens=1_000),
            model_ref=model_ref,
            provider_id='openai',
            genai_request_timestamp=PRICES_AS_OF,
        )
        assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('model_ref', 'input_rate', 'cache_write_rate', 'cache_read_rate', 'output_rate'),
    [
        ('gpt-5.6-sol', Decimal('10'), Decimal('12.5'), Decimal('1'), Decimal('45')),
        ('gpt-5.6-terra', Decimal('4'), Decimal('5'), Decimal('0.4'), Decimal('18')),
        ('gpt-5.6-luna', Decimal('0.4'), Decimal('0.5'), Decimal('0.04'), Decimal('1.8')),
    ],
)
def test_gpt_5_6_long_context_mixed_price(
    model_ref: str,
    input_rate: Decimal,
    cache_write_rate: Decimal,
    cache_read_rate: Decimal,
    output_rate: Decimal,
):
    price = calc_price(
        Usage(
            input_tokens=300_000,
            cache_write_tokens=100_000,
            cache_read_tokens=50_000,
            output_tokens=10_000,
        ),
        model_ref=model_ref,
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    expected_input_price = (input_rate * 150_000 + cache_write_rate * 100_000 + cache_read_rate * 50_000) / 1_000_000
    expected_output_price = output_rate * 10_000 / 1_000_000
    assert price.input_price == expected_input_price
    assert price.output_price == expected_output_price
    assert price.total_price == expected_input_price + expected_output_price


@pytest.mark.parametrize(
    ('model_ref', 'usage', 'expected_input_price', 'expected_output_price'),
    [
        (
            'gpt-5.5',
            Usage(input_tokens=272_001, cache_read_tokens=100_000, output_tokens=1_000),
            Decimal('1.82001'),
            Decimal('0.045'),
        ),
        (
            'gpt-5.5-pro',
            Usage(input_tokens=272_001, output_tokens=1_000),
            Decimal('16.32006'),
            Decimal('0.27'),
        ),
    ],
)
def test_gpt_5_5_long_context_price(
    model_ref: str,
    usage: Usage,
    expected_input_price: Decimal,
    expected_output_price: Decimal,
) -> None:
    price = calc_price(usage, model_ref=model_ref, provider_id='openai', genai_request_timestamp=PRICES_AS_OF)

    assert price.input_price == expected_input_price
    assert price.output_price == expected_output_price
    assert price.total_price == expected_input_price + expected_output_price


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'expected_prices'),
    [
        (
            'gpt-5.6-sol',
            datetime(2026, 8, 20, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('5'), tiers=[Tier(start=272_000, price=Decimal('10'))]),
                cache_write_mtok=TieredPrices(base=Decimal('6.25'), tiers=[Tier(start=272_000, price=Decimal('12.5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.5'), tiers=[Tier(start=272_000, price=Decimal('1'))]),
                output_mtok=TieredPrices(base=Decimal('30'), tiers=[Tier(start=272_000, price=Decimal('45'))]),
            ),
        ),
        (
            'gpt-5.6-sol',
            datetime(2026, 8, 21, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('4'), tiers=[Tier(start=272_000, price=Decimal('8'))]),
                cache_write_mtok=TieredPrices(base=Decimal('5'), tiers=[Tier(start=272_000, price=Decimal('10'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.4'), tiers=[Tier(start=272_000, price=Decimal('0.8'))]),
                output_mtok=TieredPrices(base=Decimal('20'), tiers=[Tier(start=272_000, price=Decimal('30'))]),
            ),
        ),
        (
            'gpt-5.6-sol',
            datetime(2026, 11, 30, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('4'), tiers=[Tier(start=272_000, price=Decimal('8'))]),
                cache_write_mtok=TieredPrices(base=Decimal('5'), tiers=[Tier(start=272_000, price=Decimal('10'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.4'), tiers=[Tier(start=272_000, price=Decimal('0.8'))]),
                output_mtok=TieredPrices(base=Decimal('20'), tiers=[Tier(start=272_000, price=Decimal('30'))]),
            ),
        ),
        (
            'gpt-5.6-sol',
            datetime(2026, 12, 1, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('5'), tiers=[Tier(start=272_000, price=Decimal('10'))]),
                cache_write_mtok=TieredPrices(base=Decimal('6.25'), tiers=[Tier(start=272_000, price=Decimal('12.5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.5'), tiers=[Tier(start=272_000, price=Decimal('1'))]),
                output_mtok=TieredPrices(base=Decimal('30'), tiers=[Tier(start=272_000, price=Decimal('45'))]),
            ),
        ),
        (
            'gpt-5.6-luna',
            datetime(2026, 7, 29, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('1'), tiers=[Tier(start=272_000, price=Decimal('2'))]),
                cache_write_mtok=TieredPrices(base=Decimal('1.25'), tiers=[Tier(start=272_000, price=Decimal('2.5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.1'), tiers=[Tier(start=272_000, price=Decimal('0.2'))]),
                output_mtok=TieredPrices(base=Decimal('6'), tiers=[Tier(start=272_000, price=Decimal('9'))]),
            ),
        ),
        (
            'gpt-5.6-luna',
            datetime(2026, 7, 30, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('0.2'), tiers=[Tier(start=272_000, price=Decimal('0.4'))]),
                cache_write_mtok=TieredPrices(base=Decimal('0.25'), tiers=[Tier(start=272_000, price=Decimal('0.5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.02'), tiers=[Tier(start=272_000, price=Decimal('0.04'))]),
                output_mtok=TieredPrices(base=Decimal('1.2'), tiers=[Tier(start=272_000, price=Decimal('1.8'))]),
            ),
        ),
        (
            'gpt-5.6-terra',
            datetime(2026, 7, 29, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('2.5'), tiers=[Tier(start=272_000, price=Decimal('5'))]),
                cache_write_mtok=TieredPrices(
                    base=Decimal('3.125'), tiers=[Tier(start=272_000, price=Decimal('6.25'))]
                ),
                cache_read_mtok=TieredPrices(base=Decimal('0.25'), tiers=[Tier(start=272_000, price=Decimal('0.5'))]),
                output_mtok=TieredPrices(base=Decimal('15'), tiers=[Tier(start=272_000, price=Decimal('22.5'))]),
            ),
        ),
        (
            'gpt-5.6-terra',
            datetime(2026, 7, 30, tzinfo=UTC),
            ModelPrice(
                web_searches_kcount=Decimal('10'),
                storage_searches_kcount=Decimal('2.5'),
                input_mtok=TieredPrices(base=Decimal('2'), tiers=[Tier(start=272_000, price=Decimal('4'))]),
                cache_write_mtok=TieredPrices(base=Decimal('2.5'), tiers=[Tier(start=272_000, price=Decimal('5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.2'), tiers=[Tier(start=272_000, price=Decimal('0.4'))]),
                output_mtok=TieredPrices(base=Decimal('12'), tiers=[Tier(start=272_000, price=Decimal('18'))]),
            ),
        ),
    ],
)
def test_gpt_5_6_price_change(model_ref: str, request_timestamp: datetime, expected_prices: ModelPrice) -> None:
    price = calc_price(
        Usage(input_tokens=0),
        model_ref=model_ref,
        provider_id='openai',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices


def test_gpt_6_astra_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=100, output_tokens=100),
        model_ref='gpt-6-astra-2026-09-04',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'gpt-6-astra'
    assert price.input_price == Decimal('0.0091')
    assert price.output_price == Decimal('0.005')
    assert price.total_price == Decimal('0.0141')


def test_gpt_6_astra_long_context_boundary():
    standard = calc_price(
        Usage(input_tokens=272_000, output_tokens=1_000),
        model_ref='gpt-6-astra',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert standard.input_price == Decimal('2.72')
    assert standard.output_price == Decimal('0.05')
    assert standard.total_price == Decimal('2.77')

    long_context = calc_price(
        Usage(input_tokens=272_001, output_tokens=1_000),
        model_ref='gpt-6-astra',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert long_context.input_price == Decimal('5.44002')
    assert long_context.output_price == Decimal('0.075')
    assert long_context.total_price == Decimal('5.51502')


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'standard_total', 'long_total'),
    [
        ('gpt-6.2-astra', 'gpt-6.2-astra', Decimal('2.2104'), Decimal('4.400816')),
        ('gpt-6.2-astra-2026-11-17', 'gpt-6.2-astra', Decimal('2.2104'), Decimal('4.400816')),
        ('gpt-6.2-sol', 'gpt-6.2-sol', Decimal('0.5526'), Decimal('1.100204')),
        ('gpt-6.2-sol-2026-11-17', 'gpt-6.2-sol', Decimal('0.5526'), Decimal('1.100204')),
    ],
)
def test_gpt_6_2_prices(model_ref: str, model_id: str, standard_total: Decimal, long_total: Decimal):
    for tokens, expected_total in ((272_000, standard_total), (272_001, long_total)):
        price = calc_price(
            Usage(input_tokens=tokens, cache_read_tokens=1_000, cache_write_tokens=1_000, output_tokens=1_000),
            model_ref=model_ref,
            provider_id='openai',
            genai_request_timestamp=PRICES_AS_OF,
        )

        assert price.model.id == model_id
        assert price.model.context_window == 1_050_000
        assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('model_ref', 'input_rate', 'cache_read_rate', 'output_rate'),
    [
        ('gpt-6.2-astra', Decimal('8'), Decimal('0.4'), Decimal('40')),
        ('gpt-6.2-sol', Decimal('2'), Decimal('0.1'), Decimal('10')),
    ],
)
def test_gpt_6_2_standard_rates(model_ref: str, input_rate: Decimal, cache_read_rate: Decimal, output_rate: Decimal):
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=1_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == cache_read_rate / 1_000
    assert price.output_price == output_rate
    assert price.model_price.cache_write_mtok is not None
    assert price.model_price.input_mtok == TieredPrices(
        base=input_rate, tiers=[Tier(start=272_000, price=input_rate * 2)]
    )


@pytest.mark.parametrize(
    'model_ref', ['gpt-6.2-astra-2026-11', 'gpt-6.2-astra-pro', 'gpt-6-2-astra', 'gpt-6.2-sol-pro']
)
def test_gpt_6_2_matchers_reject_other_ids(model_ref: str):
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(
            Usage(input_tokens=1), model_ref=model_ref, provider_id='openai', genai_request_timestamp=PRICES_AS_OF
        )


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'expected_prices'),
    [
        (
            'openai.gpt-5.6-sol',
            datetime(2026, 7, 29, tzinfo=UTC),
            ModelPrice(
                input_mtok=TieredPrices(base=Decimal('5.5'), tiers=[Tier(start=272_000, price=Decimal('11'))]),
                cache_write_mtok=TieredPrices(
                    base=Decimal('6.875'), tiers=[Tier(start=272_000, price=Decimal('13.75'))]
                ),
                cache_read_mtok=TieredPrices(base=Decimal('0.55'), tiers=[Tier(start=272_000, price=Decimal('1.1'))]),
                output_mtok=TieredPrices(base=Decimal('33'), tiers=[Tier(start=272_000, price=Decimal('49.5'))]),
            ),
        ),
        (
            'openai.gpt-5.6-terra',
            datetime(2026, 7, 29, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('2.75'),
                cache_write_mtok=Decimal('3.4375'),
                cache_read_mtok=Decimal('0.275'),
                output_mtok=Decimal('16.5'),
            ),
        ),
        (
            'openai.gpt-5.6-terra',
            datetime(2026, 7, 30, tzinfo=UTC),
            ModelPrice(
                input_mtok=TieredPrices(base=Decimal('2.2'), tiers=[Tier(start=272_000, price=Decimal('4.4'))]),
                cache_write_mtok=TieredPrices(base=Decimal('2.75'), tiers=[Tier(start=272_000, price=Decimal('5.5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.22'), tiers=[Tier(start=272_000, price=Decimal('0.44'))]),
                output_mtok=TieredPrices(base=Decimal('13.2'), tiers=[Tier(start=272_000, price=Decimal('19.8'))]),
            ),
        ),
        (
            'openai.gpt-5.6-luna',
            datetime(2026, 7, 29, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('1.1'),
                cache_write_mtok=Decimal('1.375'),
                cache_read_mtok=Decimal('0.11'),
                output_mtok=Decimal('6.6'),
            ),
        ),
        (
            'openai.gpt-5.6-luna',
            datetime(2026, 7, 30, tzinfo=UTC),
            ModelPrice(
                input_mtok=TieredPrices(base=Decimal('0.22'), tiers=[Tier(start=272_000, price=Decimal('0.44'))]),
                cache_write_mtok=TieredPrices(
                    base=Decimal('0.275'), tiers=[Tier(start=272_000, price=Decimal('0.55'))]
                ),
                cache_read_mtok=TieredPrices(
                    base=Decimal('0.022'), tiers=[Tier(start=272_000, price=Decimal('0.044'))]
                ),
                output_mtok=TieredPrices(base=Decimal('1.32'), tiers=[Tier(start=272_000, price=Decimal('1.98'))]),
            ),
        ),
    ],
)
def test_aws_gpt_5_6_price_change(model_ref: str, request_timestamp: datetime, expected_prices: ModelPrice) -> None:
    price = calc_price(
        Usage(input_tokens=0),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'input_rate', 'output_rate'),
    [
        ('openai.gpt-5.6-sol', datetime(2026, 8, 20, tzinfo=UTC), Decimal('5.5'), Decimal('33')),
        ('openai.gpt-5.6-sol', datetime(2026, 8, 21, tzinfo=UTC), Decimal('4.4'), Decimal('22')),
        ('openai.gpt-5.6-sol', datetime(2026, 11, 30, tzinfo=UTC), Decimal('4.4'), Decimal('22')),
        ('openai.gpt-5.6-sol', datetime(2026, 12, 1, tzinfo=UTC), Decimal('5.5'), Decimal('33')),
        ('global.openai.gpt-5.6-sol', datetime(2026, 8, 20, tzinfo=UTC), Decimal('5'), Decimal('30')),
        ('global.openai.gpt-5.6-sol', datetime(2026, 8, 21, tzinfo=UTC), Decimal('4'), Decimal('20')),
        ('global.openai.gpt-5.6-sol', datetime(2026, 11, 30, tzinfo=UTC), Decimal('4'), Decimal('20')),
        ('global.openai.gpt-5.6-sol', datetime(2026, 12, 1, tzinfo=UTC), Decimal('5'), Decimal('30')),
    ],
)
def test_aws_gpt_5_6_sol_price_cut(
    model_ref: str, request_timestamp: datetime, input_rate: Decimal, output_rate: Decimal
) -> None:
    """AWS cut Sol prices on 2026-08-21 and restored the baseline on 2026-12-01."""
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=1_000),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=request_timestamp,
    )

    assert price.input_price == input_rate / 1_000
    assert price.output_price == output_rate / 1_000


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'input_rate', 'cache_write_rate', 'cache_read_rate', 'output_rate'),
    [
        (
            'openai/gpt-5.6-sol',
            datetime(2026, 11, 30, tzinfo=UTC),
            Decimal('4'),
            Decimal('5'),
            Decimal('0.4'),
            Decimal('20'),
        ),
        (
            'openai/gpt-5.6-sol',
            datetime(2026, 12, 1, tzinfo=UTC),
            Decimal('5'),
            Decimal('6.25'),
            Decimal('0.5'),
            Decimal('30'),
        ),
        (
            'openai/gpt-5.6-sol-pro',
            datetime(2026, 11, 30, tzinfo=UTC),
            Decimal('4'),
            Decimal('5'),
            Decimal('0.4'),
            Decimal('20'),
        ),
        (
            'openai/gpt-5.6-sol-pro',
            datetime(2026, 12, 1, tzinfo=UTC),
            Decimal('5'),
            Decimal('6.25'),
            Decimal('0.5'),
            Decimal('30'),
        ),
        (
            'openai/gpt-5.6-sol:batch',
            datetime(2026, 11, 30, tzinfo=UTC),
            Decimal('2'),
            Decimal('2.5'),
            Decimal('0.2'),
            Decimal('10'),
        ),
        (
            'openai/gpt-5.6-sol:batch',
            datetime(2026, 12, 1, tzinfo=UTC),
            Decimal('2.5'),
            Decimal('3.125'),
            Decimal('0.25'),
            Decimal('15'),
        ),
        (
            'openai/gpt-5.6-sol-pro:batch',
            datetime(2026, 11, 30, tzinfo=UTC),
            Decimal('2'),
            Decimal('2.5'),
            Decimal('0.2'),
            Decimal('10'),
        ),
        (
            'openai/gpt-5.6-sol-pro:batch',
            datetime(2026, 12, 1, tzinfo=UTC),
            Decimal('2.5'),
            Decimal('3.125'),
            Decimal('0.25'),
            Decimal('15'),
        ),
    ],
)
def test_openrouter_gpt_5_6_sol_post_promo_pricing(
    model_ref: str,
    request_timestamp: datetime,
    input_rate: Decimal,
    cache_write_rate: Decimal,
    cache_read_rate: Decimal,
    output_rate: Decimal,
) -> None:
    """OpenRouter restored GPT-5.6 Sol and its batch/pro entries on 2026-12-01."""
    for input_tokens, input_mult, output_mult in (
        (272_000, Decimal('1'), Decimal('1')),
        (272_001, Decimal('2'), Decimal('1.5')),
    ):
        cache_write_tokens = 10_000
        cache_read_tokens = 50_000
        output_tokens = 1_000
        uncached_tokens = input_tokens - cache_write_tokens - cache_read_tokens
        price = calc_price(
            Usage(
                input_tokens=input_tokens,
                cache_write_tokens=cache_write_tokens,
                cache_read_tokens=cache_read_tokens,
                output_tokens=output_tokens,
            ),
            model_ref=model_ref,
            provider_id='openrouter',
            genai_request_timestamp=request_timestamp,
        )

        expected_input = (
            uncached_tokens * input_rate * input_mult
            + cache_write_tokens * cache_write_rate * input_mult
            + cache_read_tokens * cache_read_rate * input_mult
        ) / 1_000_000
        expected_output = output_tokens * output_rate * output_mult / 1_000_000
        assert price.input_price == expected_input
        assert price.output_price == expected_output


@pytest.mark.parametrize(
    ('model_ref', 'short_input_rate', 'long_input_rate'),
    [
        ('openai.gpt-5.6-sol', Decimal('5.5'), Decimal('11')),
        ('openai.gpt-5.6-terra', Decimal('2.2'), Decimal('4.4')),
        ('openai.gpt-5.6-luna', Decimal('0.22'), Decimal('0.44')),
        ('global.openai.gpt-5.6-sol', Decimal('5'), Decimal('10')),
        ('global.openai.gpt-5.6-terra', Decimal('2'), Decimal('4')),
        ('global.openai.gpt-5.6-luna', Decimal('0.2'), Decimal('0.4')),
        ('us.openai.gpt-5.6-sol', Decimal('5.5'), Decimal('11')),
        ('us.openai.gpt-5.6-terra', Decimal('2.2'), Decimal('4.4')),
        ('in.openai.gpt-5.6-luna', Decimal('0.22'), Decimal('0.44')),
        ('gpt-5.6-sol', Decimal('5.5'), Decimal('11')),
        ('gpt-5.6-terra', Decimal('2.2'), Decimal('4.4')),
        ('gpt-5.6-luna', Decimal('0.22'), Decimal('0.44')),
    ],
)
def test_aws_gpt_5_6_context_boundary(model_ref: str, short_input_rate: Decimal, long_input_rate: Decimal) -> None:
    """AWS bills 272K input tokens or fewer at the short-context rate."""
    for tokens, rate in ((272_000, short_input_rate), (272_001, long_input_rate)):
        price = calc_price(
            Usage(input_tokens=tokens),
            model_ref=model_ref,
            provider_id='aws',
            genai_request_timestamp=PRICES_AS_OF,
        )

        expected_input_price = rate * tokens / 1_000_000
        assert price.input_price == expected_input_price
        assert price.output_price == Decimal(0)
        assert price.total_price == expected_input_price


@pytest.mark.parametrize(
    'model_ref',
    [
        'us.openai.gpt-5.6-cyber',
        'openai.gpt-5.6-cyber',
        'arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.openai.gpt-5.6-cyber',
    ],
)
def test_aws_gpt_5_6_cyber_regional(model_ref: str) -> None:
    """The Bedrock model card lists In-Region rates only, with no long-context tier."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_write_tokens=200_000, cache_read_tokens=300_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'regional.openai.gpt-5.6-cyber'
    # 0.5M uncached input at $13.75, 0.2M cache writes at $17.1875, 0.3M cache reads at $1.375, 1M output at $82.50
    assert price.input_price == Decimal('6.875') + Decimal('3.4375') + Decimal('0.4125')
    assert price.output_price == Decimal('82.5')


def test_aws_gpt_5_6_cyber_global_is_not_priced() -> None:
    """AWS publishes no Global cross-Region rate for GPT-5.6 Cyber."""
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(
            Usage(input_tokens=1),
            model_ref='global.openai.gpt-5.6-cyber',
            provider_id='aws',
            genai_request_timestamp=PRICES_AS_OF,
        )


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'short_input_rate', 'long_input_rate'),
    [
        ('global.openai.gpt-6-astra', 'global.openai.gpt-6-astra', Decimal('10'), Decimal('20')),
        ('global.openai.gpt-6-sol', 'global.openai.gpt-6-sol', Decimal('2'), Decimal('4')),
        ('global.openai.gpt-6-luna', 'global.openai.gpt-6-luna', Decimal('0.1'), Decimal('0.2')),
        ('us.openai.gpt-6-astra', 'regional.openai.gpt-6-astra', Decimal('11'), Decimal('22')),
        ('us.openai.gpt-6-sol', 'regional.openai.gpt-6-sol', Decimal('2.2'), Decimal('4.4')),
        ('us.openai.gpt-6-luna', 'regional.openai.gpt-6-luna', Decimal('0.11'), Decimal('0.22')),
        ('in.openai.gpt-6-sol', 'regional.openai.gpt-6-sol', Decimal('2.2'), Decimal('4.4')),
        ('in.openai.gpt-6-luna', 'regional.openai.gpt-6-luna', Decimal('0.11'), Decimal('0.22')),
        ('openai.gpt-6-sol', 'regional.openai.gpt-6-sol', Decimal('2.2'), Decimal('4.4')),
        ('gpt-6-luna', 'regional.openai.gpt-6-luna', Decimal('0.11'), Decimal('0.22')),
        ('global.openai.gpt-6.1-sol', 'global.openai.gpt-6.1-sol', Decimal('2'), Decimal('4')),
        ('us.openai.gpt-6.1-sol', 'regional.openai.gpt-6.1-sol', Decimal('2.2'), Decimal('4.4')),
        ('openai.gpt-6.1-sol', 'regional.openai.gpt-6.1-sol', Decimal('2.2'), Decimal('4.4')),
        ('gpt-6.1-sol', 'regional.openai.gpt-6.1-sol', Decimal('2.2'), Decimal('4.4')),
        ('global.openai.gpt-6.1-terra', 'global.openai.gpt-6.1-terra', Decimal('1'), Decimal('2')),
        ('us.openai.gpt-6.1-terra', 'regional.openai.gpt-6.1-terra', Decimal('1.1'), Decimal('2.2')),
        ('openai.gpt-6.1-terra', 'regional.openai.gpt-6.1-terra', Decimal('1.1'), Decimal('2.2')),
        ('gpt-6.1-terra', 'regional.openai.gpt-6.1-terra', Decimal('1.1'), Decimal('2.2')),
        ('global.openai.gpt-6.2-astra', 'global.openai.gpt-6.2-astra', Decimal('8'), Decimal('16')),
        ('us.openai.gpt-6.2-astra', 'regional.openai.gpt-6.2-astra', Decimal('8.8'), Decimal('17.6')),
        ('openai.gpt-6.2-astra', 'regional.openai.gpt-6.2-astra', Decimal('8.8'), Decimal('17.6')),
        ('gpt-6.2-astra', 'regional.openai.gpt-6.2-astra', Decimal('8.8'), Decimal('17.6')),
        ('global.openai.gpt-6.2-sol', 'global.openai.gpt-6.2-sol', Decimal('2'), Decimal('4')),
        ('us.openai.gpt-6.2-sol', 'regional.openai.gpt-6.2-sol', Decimal('2.2'), Decimal('4.4')),
        ('openai.gpt-6.2-sol', 'regional.openai.gpt-6.2-sol', Decimal('2.2'), Decimal('4.4')),
        ('gpt-6.2-sol', 'regional.openai.gpt-6.2-sol', Decimal('2.2'), Decimal('4.4')),
        ('global.openai.gpt-6.3-astra', 'global.openai.gpt-6.3-astra', Decimal('8'), Decimal('16')),
        ('us.openai.gpt-6.3-astra', 'regional.openai.gpt-6.3-astra', Decimal('8.8'), Decimal('17.6')),
        ('openai.gpt-6.3-astra', 'regional.openai.gpt-6.3-astra', Decimal('8.8'), Decimal('17.6')),
        ('gpt-6.3-astra', 'regional.openai.gpt-6.3-astra', Decimal('8.8'), Decimal('17.6')),
        (
            'arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.openai.gpt-6.2-astra',
            'global.openai.gpt-6.2-astra',
            Decimal('8'),
            Decimal('16'),
        ),
        (
            'arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.openai.gpt-6.2-sol',
            'regional.openai.gpt-6.2-sol',
            Decimal('2.2'),
            Decimal('4.4'),
        ),
    ],
)
def test_aws_gpt_6_context_boundary(
    model_ref: str, model_id: str, short_input_rate: Decimal, long_input_rate: Decimal
) -> None:
    """AWS bills 272K input tokens or fewer at the short-context rate."""
    for tokens, rate in ((272_000, short_input_rate), (272_001, long_input_rate)):
        price = calc_price(
            Usage(input_tokens=tokens),
            model_ref=model_ref,
            provider_id='aws',
            genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
        )

        assert price.model.id == model_id
        assert price.input_price == rate * tokens / 1_000_000


@pytest.mark.parametrize(
    'model_ref',
    [
        f'{prefix}gpt-6.2-{model}-healthcare'
        for model in ('astra', 'sol')
        for prefix in ('', 'openai.', 'us.openai.', 'global.openai.')
    ],
)
def test_aws_gpt_6_2_matchers_reject_other_ids(model_ref: str) -> None:
    """OpenAI's `-healthcare` configurations are separate models and must not get the Bedrock GPT-6.2 rates."""
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(Usage(input_tokens=1), model_ref=model_ref, provider_id='aws', genai_request_timestamp=PRICES_AS_OF)


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'expected_prices'),
    [
        *(
            (
                model_ref,
                'global.moonshotai.kimi-k3',
                ModelPrice(
                    input_mtok=Decimal('3'),
                    cache_write_mtok=Decimal('3.75'),
                    cache_read_mtok=Decimal('0.3'),
                    output_mtok=Decimal('15'),
                ),
            )
            for model_ref in (
                'global.moonshotai.kimi-k3',
                'arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.moonshotai.kimi-k3',
            )
        ),
        *(
            (
                model_ref,
                'regional.moonshotai.kimi-k3',
                ModelPrice(
                    input_mtok=Decimal('3.3'),
                    cache_write_mtok=Decimal('4.125'),
                    cache_read_mtok=Decimal('0.33'),
                    output_mtok=Decimal('16.5'),
                ),
            )
            for model_ref in (
                'us.moonshotai.kimi-k3',
                'in.moonshotai.kimi-k3',
                'moonshotai.kimi-k3',
                'arn:aws:bedrock:ap-south-1:123456789012:inference-profile/in.moonshotai.kimi-k3',
            )
        ),
        *(
            (
                model_ref,
                'global.moonshotai.kimi-k3.1',
                ModelPrice(
                    input_mtok=Decimal('4'),
                    cache_write_mtok=Decimal('5'),
                    cache_read_mtok=Decimal('0.2'),
                    output_mtok=Decimal('20'),
                ),
            )
            for model_ref in (
                'global.moonshotai.kimi-k3.1',
                'arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.moonshotai.kimi-k3.1',
            )
        ),
        *(
            (
                model_ref,
                'regional.moonshotai.kimi-k3.1',
                ModelPrice(
                    input_mtok=Decimal('4.4'),
                    cache_write_mtok=Decimal('5.5'),
                    cache_read_mtok=Decimal('0.22'),
                    output_mtok=Decimal('22'),
                ),
            )
            for model_ref in ('us.moonshotai.kimi-k3.1', 'in.moonshotai.kimi-k3.1')
        ),
        *(
            (
                model_ref,
                'global.zai.glm-5.3',
                ModelPrice(
                    input_mtok=Decimal('1.68'),
                    cache_write_mtok=Decimal('2.1'),
                    cache_read_mtok=Decimal('0.312'),
                    output_mtok=Decimal('5.28'),
                ),
            )
            for model_ref in (
                'global.zai.glm-5.3',
                'arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.zai.glm-5.3',
            )
        ),
        *(
            (
                model_ref,
                'regional.zai.glm-5.3',
                ModelPrice(
                    input_mtok=Decimal('1.848'),
                    cache_write_mtok=Decimal('2.31'),
                    cache_read_mtok=Decimal('0.3432'),
                    output_mtok=Decimal('5.808'),
                ),
            )
            for model_ref in (
                'us.zai.glm-5.3',
                'arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.zai.glm-5.3',
            )
        ),
    ],
)
def test_aws_cross_region_only_models(model_ref: str, model_id: str, expected_prices: ModelPrice) -> None:
    """Kimi K3, K3.1 and GLM 5.3 are cross-Region only, with `global.` and `us.` profiles; only Kimi also has `in.`."""
    price = calc_price(
        Usage(input_tokens=1_000_000), model_ref=model_ref, provider_id='aws', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.model.id == model_id
    assert price.model.context_window == 1_000_000
    assert price.model_price == expected_prices


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'context_window', 'expected_prices'),
    [
        *(
            (
                f'{prefix}global.xai.grok-{version}',
                f'global.xai.grok-{version}',
                context_window,
                ModelPrice(input_mtok=Decimal('2'), cache_read_mtok=Decimal('0.5'), output_mtok=Decimal('6')),
            )
            for version, context_window in (('4.6', 500_000), ('4.7', 524_288))
            for prefix in ('', 'arn:aws:bedrock:us-east-1:123456789012:inference-profile/')
        ),
        *(
            (
                model_ref,
                f'regional.xai.grok-{version}',
                context_window,
                ModelPrice(input_mtok=Decimal('2.2'), cache_read_mtok=Decimal('0.55'), output_mtok=Decimal('6.6')),
            )
            for version, context_window in (('4.6', 500_000), ('4.7', 524_288))
            for model_ref in (
                f'us.xai.grok-{version}',
                f'arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.xai.grok-{version}',
                f'xai.grok-{version}',
            )
        ),
        (
            'xai.grok-4.3',
            'xai.grok-4.3',
            1_000_000,
            ModelPrice(input_mtok=Decimal('1.25'), cache_read_mtok=Decimal('0.2'), output_mtok=Decimal('2.5')),
        ),
    ],
)
def test_aws_xai_grok_models(model_ref: str, model_id: str, context_window: int, expected_prices: ModelPrice) -> None:
    """Bedrock bills Grok at a flat rate, with no long-context tier and no cache-write charge."""
    price = calc_price(
        Usage(input_tokens=300_000), model_ref=model_ref, provider_id='aws', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.model.id == model_id
    assert price.model.context_window == context_window
    assert price.model_price == expected_prices


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'context_window', 'expected_prices'),
    [
        *(
            (
                'aws',
                f'{prefix}global.amazon.ergo-1.0',
                'global.amazon.ergo-1.0',
                1_048_568,
                ModelPrice(
                    input_mtok=Decimal('1'),
                    cache_write_mtok=Decimal('1.25'),
                    cache_read_mtok=Decimal('0.03'),
                    output_mtok=Decimal('3'),
                ),
            )
            for prefix in ('', 'arn:aws:bedrock:us-east-1:123456789012:inference-profile/')
        ),
        *(
            (
                'aws',
                model_ref,
                'regional.amazon.ergo-1.0',
                1_048_568,
                ModelPrice(
                    input_mtok=Decimal('1.1'),
                    cache_write_mtok=Decimal('1.375'),
                    cache_read_mtok=Decimal('0.033'),
                    output_mtok=Decimal('3.3'),
                ),
            )
            for model_ref in (
                'us.amazon.ergo-1.0',
                'arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.amazon.ergo-1.0',
                'amazon.ergo-1.0',
            )
        ),
        (
            'openrouter',
            'amazon/ergo-1.0',
            'amazon/ergo-1.0',
            1_048_568,
            ModelPrice(
                input_mtok=Decimal('1'),
                cache_read_mtok=Decimal('0.03'),
                output_mtok=Decimal('3'),
            ),
        ),
    ],
)
def test_amazon_ergo_models(
    provider_id: str, model_ref: str, model_id: str, context_window: int, expected_prices: ModelPrice
) -> None:
    """Ergo is cross-Region only on Bedrock, and Bedrock bills the bare ID at the US Geo rate."""
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == model_id
    assert price.model.context_window == context_window
    assert price.model_price == expected_prices


def test_aws_titan_embed_text_v2_price() -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref='amazon.titan-embed-text-v2:0',
        provider_id='aws',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == 'amazon.titan-embed-text-v2:0'
    assert price.model.context_window == 8192
    assert price.input_price == Decimal('0.02')
    assert price.total_price == Decimal('0.02')


@pytest.mark.parametrize(
    'model_ref,request_timestamp,expected_prices',
    [
        (
            'gemini-3.6-flash',
            datetime(2026, 12, 31, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('0.75'),
                cache_read_mtok=Decimal('0.075'),
                output_mtok=Decimal('3.75'),
                web_searches_kcount=Decimal('14'),
            ),
        ),
        (
            'gemini-3.6-flash',
            datetime(2027, 1, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('1.5'),
                cache_read_mtok=Decimal('0.15'),
                output_mtok=Decimal('7.5'),
                web_searches_kcount=Decimal('14'),
            ),
        ),
        (
            'gemini-3.7-flash',
            datetime(2026, 12, 31, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('0.75'),
                cache_read_mtok=Decimal('0.075'),
                output_mtok=Decimal('3.75'),
                web_searches_kcount=Decimal('14'),
            ),
        ),
        (
            'gemini-3.7-flash',
            datetime(2027, 1, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('1.5'),
                cache_read_mtok=Decimal('0.15'),
                output_mtok=Decimal('7.5'),
                web_searches_kcount=Decimal('14'),
            ),
        ),
        (
            'gemini-3.8-flash',
            datetime(2026, 12, 31, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('0.75'),
                cache_read_mtok=Decimal('0.075'),
                output_mtok=Decimal('3.75'),
                web_searches_kcount=Decimal('14'),
            ),
        ),
        (
            'gemini-3.8-flash',
            datetime(2027, 1, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('1.5'),
                cache_read_mtok=Decimal('0.15'),
                output_mtok=Decimal('7.5'),
                web_searches_kcount=Decimal('14'),
            ),
        ),
    ],
)
def test_gemini_flash_introductory_price_expiry(
    model_ref: str, request_timestamp: datetime, expected_prices: ModelPrice
) -> None:
    """Introductory rates run through 2026-12-31, standard rates take over on 2027-01-01."""
    price = calc_price(
        Usage(input_tokens=0),
        model_ref=model_ref,
        provider_id='google',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices


@pytest.mark.parametrize(
    'request_timestamp,expected_prices,expected_total',
    [
        (
            datetime(2026, 11, 30, 23, 59, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('2'),
                cache_read_mtok=Decimal('0.1'),
                output_mtok=Decimal('10'),
                web_searches_kcount=Decimal('14'),
            ),
            Decimal('11.81'),
        ),
        (
            datetime(2026, 12, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('4'),
                cache_read_mtok=Decimal('0.2'),
                output_mtok=Decimal('20'),
                web_searches_kcount=Decimal('14'),
            ),
            Decimal('23.62'),
        ),
    ],
)
def test_gemini_4_argon_introductory_price_expiry(
    request_timestamp: datetime, expected_prices: ModelPrice, expected_total: Decimal
) -> None:
    """Introductory rates run through 2026-11-30, standard rates take over on 2026-12-01."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref='gemini-4-argon',
        provider_id='google',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices
    assert price.model.context_window == 1_048_576
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    'request_timestamp,expected_prices,expected_total',
    [
        (
            datetime(2026, 11, 30, 23, 59, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('2'),
                cache_read_mtok=Decimal('0.1'),
                output_mtok=Decimal('10'),
                web_searches_kcount=Decimal('14'),
            ),
            Decimal('11.81'),
        ),
        (
            datetime(2026, 12, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('4'),
                cache_read_mtok=Decimal('0.2'),
                output_mtok=Decimal('20'),
                web_searches_kcount=Decimal('14'),
            ),
            Decimal('23.62'),
        ),
    ],
)
def test_gemini_4_carbon_introductory_price_expiry(
    request_timestamp: datetime, expected_prices: ModelPrice, expected_total: Decimal
) -> None:
    """Introductory rates run through 2026-11-30, standard rates take over on 2026-12-01."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref='gemini-4-carbon',
        provider_id='google',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices
    assert price.model.context_window == 1_048_576
    assert price.total_price == expected_total


def test_gemini_4_hydrogen_standard_price() -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref='gemini-4-hydrogen',
        provider_id='google',
        genai_request_timestamp=datetime(2026, 11, 16, tzinfo=UTC),
    )

    assert price.model_price == ModelPrice(
        input_mtok=Decimal('1.5'),
        cache_read_mtok=Decimal('0.075'),
        output_mtok=Decimal('7.5'),
        web_searches_kcount=Decimal('14'),
    )
    assert price.model.context_window == 1_048_576
    assert price.total_price == Decimal('8.8575')


def test_gemini_4_neon_standard_price() -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref='gemini-4-neon',
        provider_id='google',
        genai_request_timestamp=datetime(2026, 11, 19, tzinfo=UTC),
    )

    assert price.model_price == ModelPrice(
        input_mtok=Decimal('3'),
        cache_read_mtok=Decimal('0.15'),
        output_mtok=Decimal('15'),
        web_searches_kcount=Decimal('14'),
    )
    assert price.model.context_window == 1_048_576
    assert price.total_price == Decimal('17.715')


def test_gemini_helium_standard_price() -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref='gemini-helium',
        provider_id='google',
        genai_request_timestamp=datetime(2026, 12, 18, tzinfo=UTC),
    )

    assert price.model_price == ModelPrice(
        input_mtok=Decimal('1.5'),
        cache_read_mtok=Decimal('0.075'),
        output_mtok=Decimal('7.5'),
        web_searches_kcount=Decimal('14'),
    )
    assert price.model.context_window == 1_048_576
    assert price.total_price == Decimal('8.8575')


def test_sync_success_with_url():
    price = calc_price(
        Usage(input_tokens=1000, output_tokens=100, cache_write_tokens=20, cache_read_tokens=30),
        model_ref='claude-3.5-sonnet@abc',
        provider_api_url='https://api.anthropic.com/foo/bar',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.input_price == snapshot(Decimal('0.002934'))
    assert price.output_price == snapshot(Decimal('0.0015'))
    assert price.total_price == snapshot(Decimal('0.004434'))
    assert price.model.name == snapshot('Claude Sonnet 3.5')
    assert price.provider.name == snapshot('Anthropic')
    assert price.auto_update_timestamp is None


def test_sync_success_with_model():
    price = calc_price(
        Usage(input_tokens=1000, output_tokens=100), model_ref='gpt-4o', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.input_price == snapshot(Decimal('0.0025'))
    assert price.output_price == snapshot(Decimal('0.001'))
    assert price.total_price == snapshot(Decimal('0.0035'))
    assert price.model.name == snapshot('gpt 4o')
    assert price.provider.id == snapshot('openai')
    assert price.auto_update_timestamp is None


def test_sync_success_with_model_regex():
    price = calc_price(
        Usage(input_tokens=1000, output_tokens=100), model_ref='o3', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.input_price == snapshot(Decimal('0.002'))
    assert price.output_price == snapshot(Decimal('0.0008'))
    assert price.total_price == snapshot(Decimal('0.0028'))
    assert price.model.name == snapshot('o3')
    assert price.provider.id == snapshot('openai')


def test_cloudflare_provider_api_url() -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='@cf/openai/gpt-oss-20b',
        provider_api_url='https://api.cloudflare.com/client/v4/accounts/test-account/ai/v1',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.provider.id == 'cloudflare'
    assert price.input_price == Decimal('0.2')
    assert price.output_price == Decimal('0.3')
    assert price.total_price == Decimal('0.5')


def test_openrouter_deepseek_v32_price():
    price = calc_price(
        Usage(input_tokens=2_000_000, output_tokens=1_000_000, cache_read_tokens=1_000_000),
        model_ref='deepseek/deepseek-v3.2',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.input_price == snapshot(Decimal('0.4576'))
    assert price.output_price == snapshot(Decimal('0.3432'))
    assert price.total_price == snapshot(Decimal('0.8008'))
    assert price.model.name == snapshot('DeepSeek V3.2')
    assert price.provider.id == snapshot('openrouter')


@pytest.mark.parametrize(
    ('model_ref', 'context_window', 'input_rate', 'cache_read_rate', 'output_rate'),
    [
        ('deepseek/deepseek-v4-flash', 1_000_000, Decimal('0.14'), Decimal('0.0028'), Decimal('0.28')),
        ('deepseek/deepseek-v4-pro', 1_000_000, Decimal('1.305'), Decimal('0.10875'), Decimal('2.61')),
        ('deepseek/deepseek-v4-pro-0813', 1_000_000, Decimal('0.561'), Decimal('0.0187'), Decimal('1.683')),
        ('deepseek/deepseek-v3.2', 163_000, Decimal('0.23'), Decimal('0.012'), Decimal('0.33')),
        ('minimax/minimax-m2.5', 196_000, Decimal('0.27'), Decimal('0.15'), Decimal('1.08')),
        ('z-ai/glm-4.7', 202_000, Decimal('0.388'), Decimal('0.097'), Decimal('1.806')),
        ('z-ai/glm-5', 205_000, Decimal('0.516'), Decimal('0.129'), Decimal('2.322')),
        ('z-ai/glm-5.1', 202_000, Decimal('0.743'), Decimal('0.186'), Decimal('2.971')),
        ('z-ai/glm-5.2', 1_000_000, Decimal('0.495'), Decimal('0.124'), Decimal('1.733')),
        ('moonshotai/kimi-k2.5', 262_000, Decimal('0.45'), Decimal('0.225'), Decimal('2.2')),
        ('moonshotai/kimi-k2.6', 262_000, Decimal('0.95'), Decimal('0.16'), Decimal('4')),
        ('xiaomi/mimo-v2.5', 1_000_000, Decimal('0.2'), Decimal('0.05'), Decimal('0.4')),
        ('xiaomi/mimo-v2.5-pro', 1_000_000, Decimal('0.36975'), Decimal('0.00306'), Decimal('0.7395')),
    ],
)
def test_avian_prices(
    model_ref: str, context_window: int, input_rate: Decimal, cache_read_rate: Decimal, output_rate: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='avian',
        genai_request_timestamp=datetime(2026, 10, 18, tzinfo=UTC),
    )

    assert price.provider.id == 'avian'
    assert price.model.id == model_ref
    assert price.model.context_window == context_window
    assert price.input_price == input_rate + cache_read_rate
    assert price.output_price == output_rate
    assert price.total_price == input_rate + cache_read_rate + output_rate


@pytest.mark.parametrize(
    ('model_ref', 'input_rate', 'cache_read_rate', 'output_rate'),
    [
        ('accounts/fireworks/models/deepseek-v4-flash-0731', Decimal('0.14'), Decimal('0.028'), Decimal('0.28')),
        ('accounts/fireworks/models/inkling', Decimal('1'), Decimal('0.17'), Decimal('4.05')),
        ('accounts/fireworks/models/kimi-k3', Decimal('3'), Decimal('0.3'), Decimal('15')),
        ('accounts/fireworks/routers/glm-5p1-fast', Decimal('2.8'), Decimal('0.52'), Decimal('8.8')),
        ('accounts/fireworks/routers/glm-5p2-fast', Decimal('2.1'), Decimal('0.21'), Decimal('6.6')),
        ('accounts/fireworks/routers/glm-5p2-fast-us', Decimal('2.1'), Decimal('0.21'), Decimal('6.6')),
        ('accounts/fireworks/routers/kimi-k2p6-fast', Decimal('2'), Decimal('0.3'), Decimal('8')),
        ('accounts/fireworks/routers/kimi-k2p7-code-fast', Decimal('1.9'), Decimal('0.38'), Decimal('8')),
        ('accounts/fireworks/routers/kimi-k3-fast', Decimal('4.5'), Decimal('0.45'), Decimal('22.5')),
        ('accounts/fireworks/routers/kimi-k3-us', Decimal('4.5'), Decimal('0.45'), Decimal('22.5')),
        ('accounts/fireworks/models/gpt-oss-120b', Decimal('0.15'), Decimal('0.014'), Decimal('0.6')),
        ('accounts/fireworks/models/gpt-oss-20b', Decimal('0.07'), Decimal('0.035'), Decimal('0.3')),
    ],
)
def test_fireworks_serverless_prices(
    model_ref: str,
    input_rate: Decimal,
    cache_read_rate: Decimal,
    output_rate: Decimal,
) -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.provider.id == 'fireworks'
    assert price.input_price == input_rate + cache_read_rate
    assert price.output_price == output_rate
    assert price.total_price == input_rate + cache_read_rate + output_rate


def test_moonshotai_kimi_k27_code_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=100, output_tokens=100),
        model_ref='kimi-k2.7-code',
        provider_id='moonshotai',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == 'kimi-k2.7-code'
    assert price.input_price == Decimal('0.000874')
    assert price.output_price == Decimal('0.0004')
    assert price.total_price == Decimal('0.001274')


def test_moonshotai_kimi_k27_code_highspeed_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=100, output_tokens=100),
        model_ref='kimi-k2.7-code-highspeed',
        provider_id='moonshotai',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == 'kimi-k2.7-code-highspeed'
    assert price.input_price == Decimal('0.001748')
    assert price.output_price == Decimal('0.0008')
    assert price.total_price == Decimal('0.002548')


def test_openrouter_kimi_k27_code_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=100, output_tokens=100),
        model_ref='moonshotai/kimi-k2.7-code',
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == 'moonshotai/kimi-k2.7-code'
    assert price.input_price == Decimal('0.000691')
    assert price.output_price == Decimal('0.00035')
    assert price.total_price == Decimal('0.001041')


def test_openrouter_kimi_k27_code_dated_price():
    price = calc_price(
        Usage(input_tokens=2_038_030, output_tokens=13_034),
        model_ref='moonshotai/kimi-k2.7-code-20260612',
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == 'moonshotai/kimi-k2.7-code'
    assert price.input_price == Decimal('1.5285225')
    assert price.output_price == Decimal('0.0456190')
    assert price.total_price == Decimal('1.5741415')


def test_modal_kimi_k3_price_by_provider_id() -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='moonshotai/Kimi-K3',
        provider_id='modal',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert_modal_kimi_k3_price(price)


def test_modal_kimi_k3_price_by_api_url() -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='moonshotai/Kimi-K3',
        provider_api_url='https://example--kimi-k3.modal.run/v1',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert_modal_kimi_k3_price(price)


def test_modal_api_url_does_not_match_spoofed_hostname() -> None:
    with pytest.raises(
        LookupError,
        match="Unable to find provider provider_api_url='https://example.modal.run.evil.test/v1'",
    ):
        calc_price(
            Usage(input_tokens=1),
            model_ref='moonshotai/Kimi-K3',
            provider_api_url='https://example.modal.run.evil.test/v1',
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_modal_inkling_nvfp4_price() -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='thinkingmachines/Inkling-NVFP4',
        provider_id='modal',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.provider.id == 'modal'
    assert price.model.id == 'thinkingmachines/Inkling-NVFP4'
    assert price.input_price == Decimal('1.47')
    assert price.output_price == Decimal('5')
    assert price.total_price == Decimal('6.47')


def assert_modal_kimi_k3_price(price: PriceCalculation) -> None:
    assert price.provider.id == 'modal'
    assert price.model.id == 'moonshotai/Kimi-K3'
    assert price.input_price == Decimal('3.3')
    assert price.output_price == Decimal('15')
    assert price.total_price == Decimal('18.3')


def test_openrouter_glm_51_dated_price():
    price = calc_price(
        Usage(input_tokens=27_447, output_tokens=83),
        model_ref='z-ai/glm-5.1-20260406',
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == 'z-ai/glm-5.1'
    assert price.input_price == Decimal('0.02689806')
    assert price.output_price == Decimal('0.00025564')
    assert price.total_price == Decimal('0.02715370')


def test_openrouter_glm_52_dated_price():
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100),
        model_ref='z-ai/glm-5.2-20260616',
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == 'z-ai/glm-5.2'
    assert price.input_price == Decimal('0.0014')
    assert price.output_price == Decimal('0.00044')
    assert price.total_price == Decimal('0.00184')


def test_openrouter_glm_53_dated_price():
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100),
        model_ref='z-ai/glm-5.3-20260816',
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == 'z-ai/glm-5.3'
    assert price.input_price == Decimal('0.0014')
    assert price.output_price == Decimal('0.00044')
    assert price.total_price == Decimal('0.00184')


def test_zhipuai_glm_52_price():
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100),
        model_ref='glm-5.2',
        provider_id='zhipuai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'GLM-5.2'
    assert price.input_price == Decimal('0.001103')
    assert price.output_price == Decimal('0.0003862')
    assert price.total_price == Decimal('0.0014892')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.z.ai/api/paas/v4',
        'https://api.z.ai/api/coding/paas/v4',
    ],
)
def test_zai_glm_52_price(provider_api_url: str):
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=600, output_tokens=100),
        model_ref='glm-5.2',
        provider_api_url=provider_api_url,
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.provider.id == 'zai'
    assert price.model.id == 'GLM-5.2'
    assert price.input_price == Decimal('0.000716')
    assert price.output_price == Decimal('0.00044')
    assert price.total_price == Decimal('0.001156')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.z.ai/api/paas/v4',
        'https://api.z.ai/api/coding/paas/v4',
    ],
)
def test_zai_glm_53_price(provider_api_url: str):
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=600, output_tokens=100),
        model_ref='glm-5.3',
        provider_api_url=provider_api_url,
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.provider.id == 'zai'
    assert price.model.id == 'GLM-5.3'
    assert price.input_price == Decimal('0.000716')
    assert price.output_price == Decimal('0.00044')
    assert price.total_price == Decimal('0.001156')


@pytest.mark.parametrize(
    ('model_ref', 'model_id'),
    [('glm-4.7', 'GLM-4.7'), ('glm-5.2', 'GLM-5.2')],
)
def test_zai_does_not_shadow_zhipuai_model_matching(model_ref: str, model_id: str):
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100), model_ref=model_ref, genai_request_timestamp=PRICES_AS_OF
    )

    assert price.provider.id == 'zhipuai'
    assert price.model.id == model_id


def test_bare_glm_53_ref_prices_with_zhipuai():
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100), model_ref='glm-5.3', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.provider.id == 'zhipuai'
    assert price.model.id == 'GLM-5.3'
    assert price.input_price == Decimal('0.001103')
    assert price.output_price == Decimal('0.0003862')
    assert price.total_price == Decimal('0.0014892')


def assert_glm_53_flash_price(
    price: PriceCalculation,
    *,
    expected_provider: str,
    expected_model: str,
    input_price: Decimal,
    output_price: Decimal,
) -> None:
    assert price.provider.id == expected_provider
    assert price.model.id == expected_model
    assert price.input_price == input_price
    assert price.output_price == output_price
    assert price.total_price == input_price + output_price


def test_zhipuai_glm_53_flash_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=600, output_tokens=100),
        model_ref='GLM-5.3-Flash',
        provider_id='zhipuai',
        genai_request_timestamp=datetime(2026, 9, 9, tzinfo=UTC),
    )

    assert_glm_53_flash_price(
        price,
        expected_provider='zhipuai',
        expected_model='GLM-5.3-Flash',
        input_price=Decimal('0.0000316'),
        output_price=Decimal('0.0000193'),
    )


def test_zai_glm_53_flash_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=600, output_tokens=100),
        model_ref='glm-5.3-flash',
        provider_api_url='https://api.z.ai/api/paas/v4',
        genai_request_timestamp=datetime(2026, 9, 9, tzinfo=UTC),
    )

    assert_glm_53_flash_price(
        price,
        expected_provider='zai',
        expected_model='GLM-5.3-Flash',
        input_price=Decimal('0.000039'),
        output_price=Decimal('0.000025'),
    )


def test_openrouter_glm_53_flash_price():
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=600, output_tokens=100),
        model_ref='z-ai/glm-5.3-flash',
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 9, 9, tzinfo=UTC),
    )

    assert_glm_53_flash_price(
        price,
        expected_provider='openrouter',
        expected_model='z-ai/glm-5.3-flash',
        input_price=Decimal('0.000039'),
        output_price=Decimal('0.000025'),
    )


@pytest.mark.parametrize(
    ('model_ref', 'provider_id', 'model_id', 'input_price', 'output_price'),
    [
        ('GLM-5.3-Flash', 'zhipuai', 'GLM-5.3-Flash', Decimal('0.0000632'), Decimal('0.0000386')),
        ('glm-5.3-flash', 'zai', 'GLM-5.3-Flash', Decimal('0.000078'), Decimal('0.00005')),
        ('z-ai/glm-5.3-flash', 'openrouter', 'z-ai/glm-5.3-flash', Decimal('0.000078'), Decimal('0.00005')),
    ],
)
def test_glm_53_flash_list_price_after_promotion(
    model_ref: str, provider_id: str, model_id: str, input_price: Decimal, output_price: Decimal
):
    """The 50% launch promotion ended on 2026-09-09; list prices apply from 2026-09-10."""
    price = calc_price(
        Usage(input_tokens=1_000, cache_read_tokens=600, output_tokens=100),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 9, 10, tzinfo=UTC),
    )

    assert price.provider.id == provider_id
    assert price.model.id == model_id
    assert price.input_price == input_price
    assert price.output_price == output_price
    assert price.total_price == input_price + output_price


def test_openrouter_modern_dated_aliases_price():
    for model_ref, model_id, input_price, output_price, total_price in [
        (
            'minimax/minimax-m3-20260531',
            'minimax/minimax-m3',
            Decimal('0.0003'),
            Decimal('0.00012'),
            Decimal('0.00042'),
        ),
        (
            'qwen/qwen3.7-plus-20260602',
            'qwen/qwen3.7-plus',
            Decimal('0.0004'),
            Decimal('0.00016'),
            Decimal('0.00056'),
        ),
        (
            'openai/gpt-5.2-20251211',
            'openai/gpt-5.2',
            Decimal('0.00175'),
            Decimal('0.0014'),
            Decimal('0.00315'),
        ),
        (
            'openai/gpt-5.2-pro-20251211',
            'openai/gpt-5.2-pro',
            Decimal('0.021'),
            Decimal('0.0168'),
            Decimal('0.0378'),
        ),
    ]:
        price = calc_price(
            Usage(input_tokens=1_000, output_tokens=100),
            model_ref=model_ref,
            provider_api_url='https://openrouter.ai/api/v1',
            genai_request_timestamp=datetime(2026, 10, 17),
        )

        assert price.model.id == model_id
        assert price.input_price == input_price
        assert price.output_price == output_price
        assert price.total_price == total_price


@pytest.mark.parametrize(
    ('model_ref', 'model_id'),
    [
        ('openai/gpt-5.2-20251211', 'gpt-5.2'),
        ('openai/gpt-5-2-20251211', 'gpt-5.2'),
        ('openai/gpt-5.2-pro-20251211', 'gpt-5.2-pro'),
        ('openai/gpt-5-2-pro-20251211', 'gpt-5.2-pro'),
    ],
)
def test_litellm_compact_dated_ref_price(model_ref: str, model_id: str):
    usage = Usage(input_tokens=1_000, output_tokens=100)

    compact_price = calc_price(usage, model_ref=model_ref, provider_id='litellm', genai_request_timestamp=PRICES_AS_OF)
    canonical_price = calc_price(usage, model_ref=model_id, provider_id='openai', genai_request_timestamp=PRICES_AS_OF)

    assert compact_price == canonical_price


@pytest.mark.parametrize('model_ref', ['deepseek/deepseek-v3.2', 'google/gemini-2.5-flash-lite'])
def test_openrouter_api_model_refs_priceable_by_api_url(model_ref: str):
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100),
        model_ref=model_ref,
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == model_ref
    assert price.provider.id == 'openrouter'


def test_tiered_prices():
    price = calc_price(
        Usage(input_tokens=500_000),
        model_ref='gemini-1.5-flash',
        provider_id='google',
        genai_request_timestamp=PRICES_AS_OF,
    )
    # Google uses threshold-based pricing: if context > 128K, ALL tokens charged at tier price
    # (0.15 * 500000) / 1_000_000 = 0.075

    assert price.input_price == snapshot(Decimal('0.075'))
    assert price.output_price == snapshot(Decimal('0'))
    assert price.total_price == snapshot(Decimal('0.075'))
    assert price.model.name == snapshot('gemini 1.5 flash')
    assert price.provider.id == snapshot('google')


def test_model_price_str_tiered_prices_include_dollar_prefix():
    model_price = ModelPrice(input_mtok=TieredPrices(base=Decimal('2.5'), tiers=[]))
    assert str(model_price) == '$2.5/input MTok (+tiers)'


def test_model_price_str_requests_and_private_state() -> None:
    model_price = ModelPrice(requests_kcount=Decimal('2'))
    object.__setattr__(model_price, '_private_state', Decimal('3'))

    assert str(model_price) == '$2 / K requests'


@pytest.mark.parametrize(
    ('price', 'expected'),
    [
        (ModelPrice(web_searches_kcount=Decimal('10')), '$10/web searches K'),
        (ModelPrice(audio_hours=Decimal('1')), '$1/audio Hour'),
        (ModelPrice(input_gpixels=Decimal('2')), '$2/input pixels G'),
        (ModelPrice(input_document_kpages=Decimal('3')), '$3/input document pages K'),
        (
            ModelPrice(web_searches_kcount=TieredPrices(base=Decimal('10'), tiers=[])),
            '$10/web searches K (+tiers)',
        ),
    ],
)
def test_model_price_str_uses_registered_unit_labels(price: ModelPrice, expected: str) -> None:
    assert str(price) == expected


def test_model_price_str_preserves_tiered_unregistered_price_fallback() -> None:
    price = ModelPrice(hovercraft_mtok=TieredPrices(base=Decimal('1'), tiers=[]))

    assert str(price) == '$1/hovercraft MTok (+tiers)'


def test_calc_price_warns_and_ignores_unregistered_dynamic_extra() -> None:
    price = ModelPrice(hovercraft_mtok=Decimal('NaN'))

    with pytest.warns(
        UserWarning,
        match=(
            'Unsupported price key for standard pricing: hovercraft_mtok.*'
            'skips these rates, so the estimated cost may be inaccurate.*'
            'Check the spelling of custom keys or refresh from a v3 pricing feed.*upgrade genai-prices'
        ),
    ):
        result = price.calc_price(Usage(input_tokens=1))

    assert result == {
        'input_price': Decimal(0),
        'output_price': Decimal(0),
        'total_price': Decimal(0),
    }


@pytest.mark.parametrize('price', [Decimal('-1'), Decimal('NaN'), Decimal('Infinity')])
def test_calc_price_rejects_invalid_recognized_flat_price(price: Decimal) -> None:
    with pytest.raises(
        ValueError,
        match='Invalid price value for input_mtok: expected a finite non-negative Decimal or valid tiered prices',
    ):
        ModelPrice(input_mtok=price).calc_price(Usage(input_tokens=1))


@pytest.mark.parametrize(
    'price',
    [
        TieredPrices(base=Decimal('-1'), tiers=[]),
        TieredPrices(base=Decimal('NaN'), tiers=[]),
        TieredPrices(base=Decimal('1'), tiers=[Tier(start=-1, price=Decimal('2'))]),
        TieredPrices(base=Decimal('1'), tiers=[Tier(start=100, price=Decimal('-2'))]),
        TieredPrices(base=Decimal('1'), tiers=[Tier(start=100, price=Decimal('Infinity'))]),
    ],
)
def test_calc_price_rejects_invalid_recognized_tiered_price(price: TieredPrices) -> None:
    with pytest.raises(
        ValueError,
        match='Invalid price value for input_mtok: expected a finite non-negative Decimal or valid tiered prices',
    ):
        ModelPrice(input_mtok=price).calc_price(Usage(input_tokens=1))


def test_calc_price_rejects_dynamic_descendant_without_ancestors() -> None:
    price = ModelPrice(cache_image_read_mtok=Decimal('1'))

    with pytest.raises(ValueError, match='Missing ancestor price for cache_image_read_tokens'):
        price.calc_price(Usage(cache_image_read_tokens=1))


def test_set_custom_snapshot_does_not_validate_dynamic_model_prices() -> None:
    snapshot = DataSnapshot(
        providers=[
            Provider(
                id='testing',
                name='Testing',
                api_pattern='testing',
                models=[
                    ModelInfo(
                        id='bad-extra',
                        match=ClauseEquals('bad-extra'),
                        prices=ModelPrice(hovercraft_mtok=Decimal('1')),
                    )
                ],
            )
        ],
        from_auto_update=False,
    )

    try:
        set_custom_snapshot(snapshot)
        assert get_snapshot() is snapshot
    finally:
        set_custom_snapshot(None)


def test_requests_kcount_prices():
    # request count defaults to 1
    price = calc_price(
        Usage(), model_ref='sonar', provider_id='perplexity', genai_request_timestamp=datetime(2026, 10, 17)
    )
    assert price.input_price == snapshot(Decimal('0'))
    assert price.output_price == snapshot(Decimal('0'))
    assert price.total_price == snapshot(Decimal('0.012'))
    assert price.model.name == snapshot('Sonar')
    assert price.provider.name == snapshot('Perplexity')


def test_claude_opus_5_web_search_price():
    price = calc_price(
        Usage(web_searches=2), model_ref='claude-opus-5', provider_id='anthropic', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.input_price == Decimal('0')
    assert price.output_price == Decimal('0')
    assert price.total_price == Decimal('0.02')


def test_openai_web_search_price():
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100, web_searches=5),
        model_ref='gpt-4.1',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == Decimal('0.002')
    assert price.output_price == Decimal('0.0008')
    assert price.total_price == Decimal('0.0528')


@pytest.mark.parametrize('model_ref', ['o3-deep-research', 'o4-mini-deep-research-2025-06-26'])
def test_openai_deep_research_tool_prices(model_ref: str):
    price = calc_price(
        Usage(web_searches=2, storage_searches=3),
        model_ref=model_ref,
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == Decimal('0')
    assert price.output_price == Decimal('0')
    assert price.total_price == Decimal('0.0275')


def test_openai_gpt_56_sol_web_search_price():
    price = calc_price(
        Usage(web_searches=3),
        model_ref='gpt-5.6',
        provider_id='openai',
        genai_request_timestamp=datetime(2026, 8, 25, tzinfo=UTC),
    )

    assert price.total_price == Decimal('0.03')


def test_gpt_4o_original_snapshot_price():
    usage = Usage(input_tokens=1_000, cache_read_tokens=500, output_tokens=100)
    original = calc_price(
        usage, model_ref='gpt-4o-2024-05-13', provider_id='openai', genai_request_timestamp=PRICES_AS_OF
    )
    later = calc_price(usage, model_ref='gpt-4o-2024-08-06', provider_id='openai', genai_request_timestamp=PRICES_AS_OF)

    assert original.model.id == 'gpt-4o-2024-05-13'
    assert original.input_price == Decimal('0.005')
    assert original.output_price == Decimal('0.0015')
    assert later.model.id == 'gpt-4o'
    assert later.input_price == Decimal('0.001875')
    assert later.output_price == Decimal('0.001')


def test_devstral_small_price():
    price = calc_price(
        Usage(input_tokens=10_000, output_tokens=1_000),
        model_ref='devstral-small-2507',
        provider_id='mistral',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'devstral-small'
    assert price.input_price == Decimal('0.001')
    assert price.output_price == Decimal('0.0003')
    assert price.total_price == Decimal('0.0013')

    inferred = calc_price(
        Usage(input_tokens=10_000), model_ref='labs-devstral-small-2512', genai_request_timestamp=PRICES_AS_OF
    )

    assert inferred.provider.id == 'mistral'
    assert inferred.model.id == 'devstral-small'
    assert inferred.input_price == Decimal('0.001')


def test_openai_file_search_price():
    price = calc_price(
        Usage(input_tokens=1_000, output_tokens=100, storage_searches=4),
        model_ref='gpt-4.1',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == Decimal('0.002')
    assert price.output_price == Decimal('0.0008')
    assert price.total_price == Decimal('0.0128')


def test_openai_gpt_56_sol_file_search_price():
    price = calc_price(
        Usage(storage_searches=2),
        model_ref='gpt-5.6',
        provider_id='openai',
        genai_request_timestamp=datetime(2026, 8, 25, tzinfo=UTC),
    )

    assert price.total_price == Decimal('0.005')


def test_claude_opus_5_one_hour_cache_write_price():
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_write_tokens=1_000_000, cache_write_1h_tokens=1_000_000),
        model_ref='claude-opus-5',
        provider_id='anthropic',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.input_price == Decimal('10')


def test_claude_opus_5_five_minute_cache_write_price():
    """No shipped model prices `cache_write_5m_mtok`, so a 5m breakdown bills at the generic cache write rate."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_write_tokens=1_000_000, cache_write_5m_tokens=1_000_000),
        model_ref='claude-opus-5',
        provider_id='anthropic',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.input_price == Decimal('6.25')


def test_five_minute_cache_write_price_decomposes_alongside_one_hour():
    price = ModelPrice(
        input_mtok=Decimal('5'),
        cache_write_mtok=Decimal('6.25'),
        cache_write_5m_mtok=Decimal('6.25'),
        cache_write_1h_mtok=Decimal('10'),
    ).calc_price(
        Usage(
            input_tokens=1_000_000,
            cache_write_tokens=1_000_000,
            cache_write_5m_tokens=600_000,
            cache_write_1h_tokens=400_000,
        )
    )

    # 600k at the 5m rate + 400k at the 1h rate, leaving nothing at the generic cache write or base input rates.
    assert price['input_price'] == Decimal('7.75')
    assert price['output_price'] == Decimal('0')
    assert price['total_price'] == Decimal('7.75')


def test_distinct_output_category_prices_replace_aggregate_output_rate():
    price = calc_price(
        Usage(output_tokens=100, output_reasoning_tokens=25, output_citation_tokens=10),
        model_ref='sonar-deep-research',
        provider_id='perplexity',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    # 65 ordinary tokens at $8/MTok + 25 reasoning at $3/MTok + 10 citations at $2/MTok.
    assert price.output_price == Decimal('0.000615')
    assert price.total_price == Decimal('0.000615')


def test_custom_model_price_can_override_reasoning_rate():
    price = ModelPrice(output_mtok=Decimal('8'), output_reasoning_mtok=Decimal('3')).calc_price(
        Usage(output_tokens=100, output_reasoning_tokens=25)
    )

    assert price['output_price'] == Decimal('0.000675')
    assert price['total_price'] == Decimal('0.000675')


def test_calc_unit_price_handles_absent_price_or_count() -> None:
    assert calc_unit_price(None, 500, total_input_tokens=0, per=1_000) == Decimal(0)
    assert calc_unit_price(Decimal('2.5'), None, total_input_tokens=0, per=1_000) == Decimal(0)


def test_calc_unit_price_handles_tiered_prices() -> None:
    price = TieredPrices(base=Decimal('1'), tiers=[Tier(start=100, price=Decimal('2'))])

    assert calc_unit_price(price, 10, total_input_tokens=100, per=1_000) == Decimal('0.01')
    assert calc_unit_price(price, 10, total_input_tokens=101, per=1_000) == Decimal('0.02')


def test_calc_unit_price_uses_non_million_normalization_factor() -> None:
    assert calc_unit_price(Decimal('12'), 2, total_input_tokens=0, per=1_000) == Decimal('0.024')


def test_calc_unit_price_uses_shortest_decimal_fractional_count() -> None:
    assert calc_unit_price(Decimal('3.6'), 0.1, total_input_tokens=0, per=3_600) == Decimal('0.0001')


def test_calc_unit_price_uses_decimal_fractional_count_directly() -> None:
    assert calc_unit_price(Decimal('3.6'), Decimal('0.1'), total_input_tokens=0, per=3_600) == Decimal('0.0001')


def test_calc_price_ignores_ambient_decimal_context() -> None:
    usage = Usage(input_tokens=1_234_567, cache_read_tokens=300_000, output_tokens=123_456)
    expected = calc_price(usage, 'gpt-4o', provider_id='openai', genai_request_timestamp=PRICES_AS_OF)

    with localcontext(prec=3, rounding=ROUND_DOWN, Emax=2, Emin=-2):
        assert calc_price(usage, 'gpt-4o', provider_id='openai', genai_request_timestamp=PRICES_AS_OF) == expected


def test_model_price_handles_fractional_duration() -> None:
    price = ModelPrice(audio_hours=Decimal('3.6')).calc_price(Usage(audio_seconds=0.1))

    assert price == {
        'input_price': Decimal('0'),
        'output_price': Decimal('0'),
        'total_price': Decimal('0.0001'),
    }


def test_model_price_handles_decimal_duration() -> None:
    price = ModelPrice(audio_hours=Decimal('3.6')).calc_price(Usage(audio_seconds=Decimal('0.1')))

    assert price == {
        'input_price': Decimal('0'),
        'output_price': Decimal('0'),
        'total_price': Decimal('0.0001'),
    }


# Rate for the unit under test, and a deliberately different rate for the ancestor prices it must be
# accompanied by: the unit under test consumes the whole reported count, so ancestors must bill nothing.
UNIT_UNDER_TEST_RATE = Decimal('3')
ANCESTOR_RATE = Decimal('7')

REGISTRY_USAGE_KEYS = sorted(_get_registry().units)
NON_DIRECTIONAL_USAGE_KEYS = sorted(
    usage_key for usage_key, unit in _get_registry().units.items() if 'direction' not in unit.dimensions
)


def _minimal_priced_units(unit: UnitDef, registry: UnitRegistry) -> list[UnitDef]:
    """`unit` plus every ancestor price the validator requires alongside it.

    Every join of two of those ancestors is itself an ancestor of `unit`, so ancestors alone satisfy
    `validate_priced_units`; this test fails if a newly registered unit breaks that.
    """
    ancestor_keys = sorted(registry.ancestor_usage_keys(unit.usage_key))
    return [unit, *(registry.units[ancestor_key] for ancestor_key in ancestor_keys)]


def _minimal_model_price(unit: UnitDef, priced_units: list[UnitDef]) -> ModelPrice:
    return ModelPrice(
        **{
            priced_unit.price_key: UNIT_UNDER_TEST_RATE if priced_unit is unit else ANCESTOR_RATE
            for priced_unit in priced_units
        }
    )


def _usage_of_one_unit(unit: UnitDef, priced_units: list[UnitDef]) -> Usage:
    """Report `unit.per` for the unit under test and every ancestor, so all of it decomposes to `unit`."""
    return Usage(
        **{priced_unit.usage_key: unit.per for priced_unit in priced_units if priced_unit.usage_key != 'requests'}
    )


def _expected_price(unit: UnitDef) -> Decimal:
    # `requests` is not a reportable usage key: the engine always prices exactly one request.
    count = 1 if unit.usage_key == 'requests' else unit.per
    return UNIT_UNDER_TEST_RATE * count / unit.per


@pytest.mark.parametrize('usage_key', REGISTRY_USAGE_KEYS)
def test_every_registry_unit_prices_end_to_end(usage_key: str) -> None:
    """Every unit in the registry produces a non-zero price, whether or not any shipped model uses it."""
    registry = _get_registry()
    unit = registry.units[usage_key]
    priced_units = _minimal_priced_units(unit, registry)
    expected = _expected_price(unit)

    price = _minimal_model_price(unit, priced_units).calc_price(_usage_of_one_unit(unit, priced_units))

    assert price['total_price'] == expected > Decimal(0)
    direction = unit.dimensions.get('direction')
    assert price['input_price'] == (expected if direction == 'input' else Decimal(0))
    assert price['output_price'] == (expected if direction == 'output' else Decimal(0))


def test_non_directional_units_inventory() -> None:
    assert NON_DIRECTIONAL_USAGE_KEYS == [
        'audio_seconds',
        'code_executions',
        'requests',
        'rerank_searches',
        'social_searches',
        'storage_searches',
        'web_searches',
    ]


@pytest.mark.parametrize('usage_key', NON_DIRECTIONAL_USAGE_KEYS)
def test_non_directional_units_excluded_from_input_and_output_price(usage_key: str) -> None:
    """A unit with no `direction` dimension bills into `total_price` only, so input + output < total."""
    registry = _get_registry()
    unit = registry.units[usage_key]
    priced_units = _minimal_priced_units(unit, registry)
    expected = _expected_price(unit)

    price = _minimal_model_price(unit, priced_units).calc_price(_usage_of_one_unit(unit, priced_units))

    assert price['input_price'] == Decimal(0)
    assert price['output_price'] == Decimal(0)
    assert price['total_price'] == expected > Decimal(0)
    assert price['input_price'] + price['output_price'] != price['total_price']


def test_price_constraint_before():
    price = calc_price(Usage(input_tokens=1000), model_ref='o3', genai_request_timestamp=datetime(2025, 6, 1))
    assert price.input_price == snapshot(Decimal('0.01'))
    assert price.output_price == snapshot(Decimal('0'))
    assert price.total_price == snapshot(Decimal('0.01'))
    assert price.model.name == snapshot('o3')
    assert price.provider.name == snapshot('OpenAI')


def test_price_constraint_after():
    price = calc_price(Usage(input_tokens=1000), model_ref='o3', genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == snapshot(Decimal('0.002'))
    assert price.output_price == snapshot(Decimal('0'))
    assert price.total_price == snapshot(Decimal('0.002'))
    assert price.model.name == snapshot('o3')
    assert price.provider.name == snapshot('OpenAI')


def test_price_constraint_time_of_date():
    price = calc_price(
        Usage(input_tokens=100_000_000),
        model_ref='deepseek-chat',
        genai_request_timestamp=datetime(2025, 6, 1, 16, tzinfo=UTC),
    )
    assert price.input_price == snapshot(Decimal('27.00'))
    assert price.output_price == snapshot(Decimal('0'))
    assert price.total_price == snapshot(Decimal('27'))
    assert price.model.name == snapshot('DeepSeek Chat')
    assert price.provider.name == snapshot('Deepseek')
    price = calc_price(
        Usage(input_tokens=100_000_000),
        model_ref='deepseek-chat',
        genai_request_timestamp=datetime(2025, 6, 1, 17, tzinfo=UTC),
    )
    assert price.input_price == snapshot(Decimal('13.500'))
    assert price.output_price == snapshot(Decimal('0'))
    assert price.total_price == snapshot(Decimal('13.5'))
    assert price.model.name == snapshot('DeepSeek Chat')
    assert price.provider.name == snapshot('Deepseek')


@pytest.mark.parametrize(
    ('genai_request_timestamp', 'expected_input_mtok'),
    [
        # 02:00 on the start date at +05:00 is still 2026-08-31 in UTC, so the old price applies.
        pytest.param(
            datetime(2026, 9, 1, 2, tzinfo=timezone(timedelta(hours=5))),
            Decimal('2'),
            id='start-date-local-day-utc-day-before',
        ),
        pytest.param(
            datetime(2026, 8, 31, 21, tzinfo=UTC),
            Decimal('2'),
            id='same-instant-expressed-in-utc',
        ),
        # 20:00 the day before the start date at -05:00 is already 2026-09-01 in UTC.
        pytest.param(
            datetime(2026, 8, 31, 20, tzinfo=timezone(timedelta(hours=-5))),
            Decimal('3'),
            id='start-date-local-day-before-utc-day-of',
        ),
        pytest.param(
            datetime(2026, 9, 1, 1, tzinfo=UTC),
            Decimal('3'),
            id='same-instant-expressed-in-utc-after',
        ),
        pytest.param(datetime(2026, 8, 31, 23, 59), Decimal('2'), id='naive-before'),
        pytest.param(datetime(2026, 9, 1), Decimal('3'), id='naive-at-boundary'),
    ],
)
def test_start_date_constraint_compares_the_utc_date(
    genai_request_timestamp: datetime, expected_input_mtok: Decimal
) -> None:
    """The boundary is UTC midnight, not the caller's wall-clock midnight, matching the JS package."""
    model = ModelInfo(
        id='start-date-model',
        match=ClauseEquals('start-date-model'),
        prices=[
            ConditionalPrice(prices=ModelPrice(input_mtok=Decimal('2'))),
            ConditionalPrice(
                constraint=StartDateConstraint(start_date=date(2026, 9, 1)),
                prices=ModelPrice(input_mtok=Decimal('3')),
            ),
        ],
    )

    assert model.get_prices(genai_request_timestamp).input_mtok == expected_input_mtok


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'expected_input_mtok'),
    [
        ('anthropic', 'claude-sonnet-5', Decimal('2')),
        ('aws', 'global.anthropic.claude-sonnet-5-v1:0', Decimal('2')),
        ('aws', 'us.anthropic.claude-sonnet-5-v1:0', Decimal('2.2')),
        ('openrouter', 'anthropic/claude-sonnet-5', Decimal('2')),
    ],
)
def test_claude_sonnet_5_price_does_not_increase(
    provider_id: str,
    model_ref: str,
    expected_input_mtok: Decimal,
) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 9, 1, tzinfo=UTC),
    )

    assert price.input_price == expected_input_mtok
    assert price.total_price == expected_input_mtok


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'expected_output_price'),
    [
        ('voxtral-small-2507', datetime(2026, 8, 10, tzinfo=UTC), Decimal('0.3')),
        ('voxtral-small-latest', datetime(2026, 8, 11, tzinfo=UTC), Decimal('0.4')),
    ],
)
def test_mistral_voxtral_small_price_change(
    model_ref: str,
    request_timestamp: datetime,
    expected_output_price: Decimal,
) -> None:
    price = calc_price(
        Usage(output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='mistral',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model.id == 'voxtral-small-24b-2507'
    assert price.output_price == expected_output_price
    assert price.total_price == expected_output_price


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'expected_model_id', 'expected_input_price', 'expected_output_price'),
    [
        (
            'ministral-8b-2410',
            datetime(2026, 8, 24, tzinfo=UTC),
            'ministral-8b',
            Decimal('0.1'),
            Decimal('0.1'),
        ),
        (
            'ministral-8b-2512',
            datetime(2026, 8, 24, tzinfo=UTC),
            'ministral-8b-2512',
            Decimal('0.15'),
            Decimal('0.15'),
        ),
        (
            'ministral-8b-latest',
            datetime(2025, 12, 1, tzinfo=UTC),
            'ministral-8b-latest',
            Decimal('0.1'),
            Decimal('0.1'),
        ),
        (
            'ministral-8b-latest',
            datetime(2025, 12, 2, tzinfo=UTC),
            'ministral-8b-latest',
            Decimal('0.15'),
            Decimal('0.15'),
        ),
        (
            'mistral-medium-2312',
            datetime(2025, 6, 15, tzinfo=UTC),
            'mistral-medium-2312',
            Decimal('2.7'),
            Decimal('8.1'),
        ),
        (
            'mistral-medium-2505',
            datetime(2026, 8, 24, tzinfo=UTC),
            'mistral-medium-3-1',
            Decimal('0.4'),
            Decimal('2'),
        ),
        (
            'mistral-medium-2508',
            datetime(2026, 8, 24, tzinfo=UTC),
            'mistral-medium-3-1',
            Decimal('0.4'),
            Decimal('2'),
        ),
        (
            'mistral-medium-3.5',
            datetime(2026, 8, 24, tzinfo=UTC),
            'mistral-medium-3-5',
            Decimal('1.5'),
            Decimal('7.5'),
        ),
        (
            'mistral-medium-3-5',
            datetime(2026, 8, 24, tzinfo=UTC),
            'mistral-medium-3-5',
            Decimal('1.5'),
            Decimal('7.5'),
        ),
        (
            'mistral-medium-3',
            datetime(2026, 8, 24, tzinfo=UTC),
            'mistral-medium-3-5',
            Decimal('1.5'),
            Decimal('7.5'),
        ),
        (
            'mistral-medium-2604',
            datetime(2026, 8, 24, tzinfo=UTC),
            'mistral-medium-3-5',
            Decimal('1.5'),
            Decimal('7.5'),
        ),
        (
            'mistral-medium-latest',
            datetime(2026, 6, 15, tzinfo=UTC),
            'mistral-medium-latest',
            Decimal('0.4'),
            Decimal('2'),
        ),
        (
            'mistral-medium-latest',
            datetime(2026, 6, 16, tzinfo=UTC),
            'mistral-medium-latest',
            Decimal('1.5'),
            Decimal('7.5'),
        ),
        (
            'open-mixtral-8x22b',
            datetime(2025, 3, 1, tzinfo=UTC),
            'mixtral-8x22b-instruct',
            Decimal('2'),
            Decimal('6'),
        ),
        (
            'mixtral-8x22b-instruct',
            datetime(2026, 10, 20, tzinfo=UTC),
            'mixtral-8x22b-instruct',
            Decimal('2'),
            Decimal('6'),
        ),
        (
            'mistral-small-2506',
            datetime(2026, 7, 1, tzinfo=UTC),
            'mistral-small-3.2-24b-instruct',
            Decimal('0.1'),
            Decimal('0.3'),
        ),
        (
            'mistral-small-3.2-24b-instruct',
            datetime(2026, 10, 20, tzinfo=UTC),
            'mistral-small-3.2-24b-instruct',
            Decimal('0.1'),
            Decimal('0.3'),
        ),
        (
            'mistral-small-latest',
            datetime(2026, 3, 15, tzinfo=UTC),
            'mistral-small-latest',
            Decimal('0.1'),
            Decimal('0.3'),
        ),
        (
            'mistral-small-latest',
            datetime(2026, 3, 16, tzinfo=UTC),
            'mistral-small-latest',
            Decimal('0.15'),
            Decimal('0.6'),
        ),
    ],
)
def test_mistral_versioned_model_prices(
    model_ref: str,
    request_timestamp: datetime,
    expected_model_id: str,
    expected_input_price: Decimal,
    expected_output_price: Decimal,
) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='mistral',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model.id == expected_model_id
    assert price.input_price == expected_input_price
    assert price.output_price == expected_output_price
    assert price.total_price == expected_input_price + expected_output_price


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp'),
    [
        ('mistral-medium-2508', datetime(2026, 8, 24, tzinfo=UTC)),
        ('mistral-medium-latest', datetime(2026, 6, 15, tzinfo=UTC)),
    ],
)
def test_mistral_medium_3_cached_input_price(model_ref: str, request_timestamp: datetime) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='mistral',
        genai_request_timestamp=request_timestamp,
    )

    assert price.input_price == Decimal('0.04')
    assert price.total_price == Decimal('0.04')


@pytest.mark.parametrize(
    ('model_ref', 'request_timestamp', 'expected_model_id', 'expected_page_price', 'expected_annotated_page_price'),
    [
        (
            'mistral-ocr-2503-completion',
            datetime(2025, 3, 6, tzinfo=UTC),
            'mistral-ocr-2503',
            Decimal('1'),
            Decimal('1'),
        ),
        (
            'mistral-ocr-2505',
            datetime(2025, 5, 22, tzinfo=UTC),
            'mistral-ocr-2505',
            Decimal('1'),
            Decimal('3'),
        ),
        (
            'mistral-ocr-2512-completion',
            datetime(2025, 12, 18, tzinfo=UTC),
            'mistral-ocr-2512',
            Decimal('2'),
            Decimal('3'),
        ),
        (
            'mistral-ocr-4-0',
            datetime(2026, 6, 23, tzinfo=UTC),
            'mistral-ocr-4-0',
            Decimal('4'),
            Decimal('5'),
        ),
        (
            'mistral-ocr-4',
            datetime(2026, 7, 16, tzinfo=UTC),
            'mistral-ocr-4-1',
            Decimal('4'),
            Decimal('5'),
        ),
        (
            'mistral-ocr-latest',
            datetime(2025, 3, 6, tzinfo=UTC),
            'mistral-ocr-latest',
            Decimal('1'),
            Decimal('1'),
        ),
        (
            'mistral-ocr-latest',
            datetime(2025, 5, 22, tzinfo=UTC),
            'mistral-ocr-latest',
            Decimal('1'),
            Decimal('3'),
        ),
        (
            'mistral-ocr-latest',
            datetime(2025, 12, 17, tzinfo=UTC),
            'mistral-ocr-latest',
            Decimal('1'),
            Decimal('3'),
        ),
        (
            'mistral-ocr-latest',
            datetime(2025, 12, 18, tzinfo=UTC),
            'mistral-ocr-latest',
            Decimal('2'),
            Decimal('3'),
        ),
        (
            'mistral-ocr-latest',
            datetime(2026, 6, 23, tzinfo=UTC),
            'mistral-ocr-latest',
            Decimal('4'),
            Decimal('5'),
        ),
    ],
)
def test_mistral_ocr_prices(
    model_ref: str,
    request_timestamp: datetime,
    expected_model_id: str,
    expected_page_price: Decimal,
    expected_annotated_page_price: Decimal,
) -> None:
    page_price = calc_price(
        Usage(input_document_pages=1_000),
        model_ref=model_ref,
        provider_id='mistral',
        genai_request_timestamp=request_timestamp,
    )
    annotated_page_price = calc_price(
        Usage(input_document_pages=1_000, input_annotated_document_pages=1_000),
        model_ref=model_ref,
        provider_id='mistral',
        genai_request_timestamp=request_timestamp,
    )

    assert page_price.model.id == expected_model_id
    assert page_price.input_price == expected_page_price
    assert page_price.total_price == expected_page_price
    assert annotated_page_price.input_price == expected_annotated_page_price
    assert annotated_page_price.total_price == expected_annotated_page_price


def test_voxtral_provider_inference() -> None:
    price = calc_price(Usage(output_tokens=1), model_ref='voxtral-small-latest', genai_request_timestamp=PRICES_AS_OF)

    assert price.provider.id == 'mistral'
    assert price.model.id == 'voxtral-small-24b-2507'


def test_qualified_openrouter_voxtral_model_does_not_infer_mistral() -> None:
    model_ref = 'mistralai/voxtral-small-24b-2507'

    with pytest.raises(LookupError, match=f"Unable to find provider with model matching '{model_ref}'"):
        calc_price(Usage(output_tokens=1), model_ref=model_ref, genai_request_timestamp=PRICES_AS_OF)

    price = calc_price(
        Usage(output_tokens=1),
        model_ref=model_ref,
        provider_api_url='https://openrouter.ai/api/v1',
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    assert price.provider.id == 'openrouter'
    assert price.model.id == model_ref


@pytest.mark.parametrize(
    ('genai_request_timestamp', 'expected_input_price'),
    [
        # DeepSeek's off-peak window is 00:30:00Z-16:30:00Z; a naive timestamp is read as UTC.
        (datetime(2025, 6, 1, 16), Decimal('27.00')),
        (datetime(2025, 6, 1, 17), Decimal('13.500')),
    ],
)
def test_time_of_date_constraint_reads_naive_timestamp_as_utc(
    genai_request_timestamp: datetime, expected_input_price: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=100_000_000),
        model_ref='deepseek-chat',
        genai_request_timestamp=genai_request_timestamp,
    )

    assert price.input_price == expected_input_price


def _midnight_spanning_model() -> ModelInfo:
    """A model whose off-peak window wraps around midnight; no shipped model has one."""
    return ModelInfo(
        id='wrapping-window',
        match=ClauseEquals('wrapping-window'),
        prices=[
            ConditionalPrice(prices=ModelPrice(input_mtok=Decimal('1'))),
            ConditionalPrice(
                TimeOfDateConstraint(
                    start_time=time(22, tzinfo=UTC),
                    end_time=time(6, tzinfo=UTC),
                ),
                prices=ModelPrice(input_mtok=Decimal('0.5')),
            ),
        ],
    )


@pytest.mark.parametrize(
    ('genai_request_timestamp', 'expected_input_mtok'),
    [
        (datetime(2026, 7, 30, 23, tzinfo=UTC), Decimal('0.5')),
        (datetime(2026, 7, 30, 3, tzinfo=UTC), Decimal('0.5')),
        (datetime(2026, 7, 30, 22, tzinfo=UTC), Decimal('0.5')),
        (datetime(2026, 7, 30, 6, tzinfo=UTC), Decimal('1')),
        (datetime(2026, 7, 30, 12, tzinfo=UTC), Decimal('1')),
    ],
)
def test_time_of_date_constraint_spanning_midnight(
    genai_request_timestamp: datetime, expected_input_mtok: Decimal
) -> None:
    model = _midnight_spanning_model()

    assert model.get_prices(genai_request_timestamp) == ModelPrice(input_mtok=expected_input_mtok)


def test_time_of_date_constraint_spanning_midnight_reads_naive_timestamp_as_utc() -> None:
    model = _midnight_spanning_model()

    assert model.get_prices(datetime(2026, 7, 30, 23)) == ModelPrice(input_mtok=Decimal('0.5'))
    assert model.get_prices(datetime(2026, 7, 30, 12)) == ModelPrice(input_mtok=Decimal('1'))


def _naive_window_model() -> ModelInfo:
    return ModelInfo(
        id='naive-window',
        match=ClauseEquals('naive-window'),
        prices=[
            ConditionalPrice(prices=ModelPrice(input_mtok=Decimal('1'))),
            ConditionalPrice(
                TimeOfDateConstraint(start_time=time(0, 30), end_time=time(16, 30)),
                prices=ModelPrice(input_mtok=Decimal('0.5')),
            ),
        ],
    )


@pytest.mark.parametrize(
    'genai_request_timestamp',
    [
        datetime(2026, 7, 30, 12),
        datetime(2026, 7, 30, 12, tzinfo=UTC),
        # 18:00+02:00 is 16:00Z (inside). Local 18:00 is outside 00:30–16:30, so a wall-clock compare fails.
        datetime(2026, 7, 30, 18, tzinfo=timezone(timedelta(hours=2))),
    ],
)
def test_time_of_date_constraint_naive_window_is_utc(genai_request_timestamp: datetime) -> None:
    """A naive constraint window is UTC, same as a naive request timestamp."""
    model = _naive_window_model()

    assert model.get_prices(genai_request_timestamp) == ModelPrice(input_mtok=Decimal('0.5'))
    assert model.get_prices(datetime(2026, 7, 30, 17)) == ModelPrice(input_mtok=Decimal('1'))


@pytest.mark.parametrize('offset_hours', [-11, -5, 0, 5, 9, 14])
@pytest.mark.parametrize('hour', range(24))
def test_time_of_date_constraint_is_offset_independent(offset_hours: int, hour: int) -> None:
    """The same instant must price the same however the caller's timezone expresses it.

    Comparing an offset-aware `timetz()` directly does not survive an offset that crosses midnight,
    which silently picked the wrong side of DeepSeek's off-peak window for non-UTC callers.
    """
    tz = timezone(timedelta(hours=offset_hours))
    local = datetime(2025, 6, 15, hour, tzinfo=tz)

    usage = Usage(input_tokens=1_000)
    local_price = calc_price(usage, model_ref='deepseek-chat', provider_id='deepseek', genai_request_timestamp=local)
    utc_price = calc_price(
        usage,
        model_ref='deepseek-chat',
        provider_id='deepseek',
        genai_request_timestamp=local.astimezone(UTC),
    )

    assert local_price.total_price == utc_price.total_price


# An unanchored `api_pattern` must not match a provider host that merely appears inside the URL.
PROXIED_OPENAI_API_URL = 'http://localhost:8080/proxy?u=https://api.openai.com/v1'


def test_provider_api_url_matching_is_anchored():
    expected_error = re.escape(f"Unable to find provider provider_api_url='{PROXIED_OPENAI_API_URL}'")
    with pytest.raises(LookupError, match=expected_error):
        calc_price(
            Usage(input_tokens=1_000),
            model_ref='gpt-4o',
            provider_api_url=PROXIED_OPENAI_API_URL,
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_provider_api_url_matches_at_the_start_of_the_url():
    price = calc_price(
        Usage(input_tokens=1_000),
        model_ref='gpt-4o',
        provider_api_url='https://api.openai.com/v1/chat/completions',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.provider.id == 'openai'


@pytest.mark.parametrize(
    'model_ref,model_name,off_peak,peak',
    [
        ('deepseek-v4-flash', 'DeepSeek V4 Flash', Decimal('22.00'), Decimal('30.00')),
        ('deepseek-v4-pro', 'DeepSeek V4 Pro', Decimal('66.00'), Decimal('132.00')),
        ('deepseek-flash', 'DeepSeek V4.1 Flash', Decimal('15.00'), Decimal('30.00')),
    ],
)
@pytest.mark.parametrize(
    'hour,is_peak',
    [
        (0, False),
        (1, True),
        (4, False),
        (5, False),
        (6, True),
        (9, True),
        (10, False),
        (23, False),
    ],
)
def test_price_constraint_two_time_of_date_windows(
    model_ref: str,
    model_name: str,
    off_peak: Decimal,
    peak: Decimal,
    hour: int,
    is_peak: bool,
):
    """Deepseek V4 charges peak rates in two disjoint daily windows, so it has two constrained prices."""
    price = calc_price(
        Usage(input_tokens=100_000_000),
        model_ref=model_ref,
        genai_request_timestamp=datetime(2026, 8, 20, hour, tzinfo=UTC),
    )
    assert price.input_price == (peak if is_peak else off_peak)
    assert price.model.name == model_name
    assert price.provider.name == 'Deepseek'


@pytest.mark.parametrize(
    'model_ref,historic,peak',
    [
        ('deepseek-v4-flash', Decimal('14.00'), Decimal('30.00')),
        ('deepseek-v4-pro', Decimal('43.50'), Decimal('132.00')),
    ],
)
@pytest.mark.parametrize(
    'hour,in_peak_window',
    [
        (0, False),
        (2, True),
        (12, False),
        (23, False),
    ],
)
def test_price_deepseek_v4_before_repricing(
    model_ref: str,
    historic: Decimal,
    peak: Decimal,
    hour: int,
    in_peak_window: bool,
):
    """Before 2026-08-17 the V4 models were billed at a single flat rate.

    That rate is the unconstrained first price, so it is preserved for the 17 hours a day that fall
    outside the two peak windows. `constraint` is a union, so the peak entries cannot also be gated
    on a start date, and during those windows a pre-repricing request still resolves to the peak
    rate - see https://github.com/pydantic/genai-prices/issues/582.
    """
    price = calc_price(
        Usage(input_tokens=100_000_000),
        model_ref=model_ref,
        genai_request_timestamp=datetime(2026, 5, 1, hour, tzinfo=UTC),
    )
    assert price.input_price == (peak if in_peak_window else historic)


@pytest.mark.parametrize(
    'timestamp,off_peak',
    [
        (datetime(2026, 9, 9, 23, tzinfo=UTC), Decimal('22.00')),
        (datetime(2026, 9, 10, 0, tzinfo=UTC), Decimal('15.00')),
    ],
)
def test_price_deepseek_v4_flash_routed_to_v4_1_flash(timestamp: datetime, off_peak: Decimal):
    """From 2026-09-10 `deepseek-v4-flash` is served by V4.1 Flash and billed at its off-peak rate."""
    price = calc_price(
        Usage(input_tokens=100_000_000), model_ref='deepseek-v4-flash', genai_request_timestamp=timestamp
    )
    assert price.input_price == off_peak


@pytest.mark.parametrize(
    'model_ref,timestamp,input_mtok,cache_read_mtok,output_mtok',
    [
        ('deepseek-chat', datetime(2025, 9, 4, 12, tzinfo=UTC), '0.27', '0.07', '1.1'),
        ('deepseek-chat', datetime(2025, 9, 10, 20, tzinfo=UTC), '0.56', '0.07', '1.68'),
        ('deepseek-chat', datetime(2025, 12, 1, 12, tzinfo=UTC), '0.28', '0.028', '0.42'),
        ('deepseek-reasoner', datetime(2025, 9, 4, 12, tzinfo=UTC), '0.55', '0.14', '2.19'),
        ('deepseek-reasoner', datetime(2025, 9, 10, 20, tzinfo=UTC), '0.56', '0.07', '1.68'),
        ('deepseek-reasoner', datetime(2025, 12, 1, 12, tzinfo=UTC), '0.28', '0.028', '0.42'),
        ('deepseek-chat', datetime(2026, 4, 25, 12, tzinfo=UTC), '0.14', '0.028', '0.28'),
        ('deepseek-chat', datetime(2026, 6, 1, 12, tzinfo=UTC), '0.14', '0.0028', '0.28'),
        ('deepseek-reasoner', datetime(2026, 4, 25, 12, tzinfo=UTC), '0.14', '0.028', '0.28'),
        ('deepseek-reasoner', datetime(2026, 6, 1, 12, tzinfo=UTC), '0.14', '0.0028', '0.28'),
    ],
)
def test_price_deepseek_chat_reasoner_after_off_peak_ended(
    model_ref: str, timestamp: datetime, input_mtok: str, cache_read_mtok: str, output_mtok: str
):
    """Off-peak pricing ended on 2025-09-05, and both names were repriced on 2025-09-29 and moved to V4 Flash in 2026.

    The 2025-09-04 cases sit inside the old 00:30-16:30 UTC peak window, so they pin the old peak rates.
    """
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='deepseek',
        genai_request_timestamp=timestamp,
    )
    assert price.input_price == Decimal(input_mtok) + Decimal(cache_read_mtok)
    assert price.output_price == Decimal(output_mtok)


@pytest.mark.parametrize('provider_id', ['deepseek', 'azure'])
@pytest.mark.parametrize(
    'model_ref,model_id,input_price,output_price',
    [
        ('DeepSeek-R1-0528', 'deepseek-r1', '0.55', '2.19'),
        ('deepseek-chat-v3-0324', 'deepseek-chat-v3-0324', '0.27', '1.1'),
    ],
)
def test_deepseek_pinned_models_keep_their_own_prices(
    provider_id: str, model_ref: str, model_id: str, input_price: str, output_price: str
):
    """`deepseek-chat` and `deepseek-reasoner` moved on to newer models, so their later prices aren't R1's or V3's."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 6, 1, 12, tzinfo=UTC),
    )
    assert price.model.id == model_id
    assert (price.input_price, price.output_price) == (Decimal(input_price), Decimal(output_price))


@pytest.mark.parametrize(
    'model_ref,first_long_token,base_input,long_input',
    [
        ('grok-4.5', 200_000, Decimal('2'), Decimal('4')),
        ('grok-4.7', 200_000, Decimal('2'), Decimal('4')),
        ('grok-4.3', 200_000, Decimal('1.25'), Decimal('2.5')),
        ('grok-4.20', 200_000, Decimal('1.25'), Decimal('2.5')),
        ('grok-build-0.1', 200_000, Decimal('1'), Decimal('2')),
        ('gpt-5.4', 272_001, Decimal('2.5'), Decimal('5')),
        ('gpt-5.4-pro', 272_001, Decimal('30'), Decimal('60')),
        ('gpt-5.5', 272_001, Decimal('5'), Decimal('10')),
        ('gpt-5.5-pro', 272_001, Decimal('30'), Decimal('60')),
        ('gpt-5.6-luna', 272_001, Decimal('0.2'), Decimal('0.4')),
        ('gpt-5.6-sol', 272_001, Decimal('5'), Decimal('10')),
        ('gpt-5.6-terra', 272_001, Decimal('2'), Decimal('4')),
        ('gpt-6.1-sol', 272_001, Decimal('2'), Decimal('4')),
        ('gpt-6.1-terra', 272_001, Decimal('1'), Decimal('2')),
        ('gpt-6.2-astra', 272_001, Decimal('8'), Decimal('16')),
        ('gpt-6.2-sol', 272_001, Decimal('2'), Decimal('4')),
    ],
)
def test_price_long_context_cliff(model_ref: str, first_long_token: int, base_input: Decimal, long_input: Decimal):
    """xAI and OpenAI bill long-context requests as a cliff, not a marginal tier."""
    under = calc_price(
        Usage(input_tokens=first_long_token - 1), model_ref=model_ref, genai_request_timestamp=PRICES_AS_OF
    )
    assert under.input_price == (first_long_token - 1) * base_input / 1_000_000

    over = calc_price(Usage(input_tokens=first_long_token), model_ref=model_ref, genai_request_timestamp=PRICES_AS_OF)
    assert over.input_price == first_long_token * long_input / 1_000_000
    assert over.input_price > under.input_price * Decimal('1.99')


def test_price_long_context_cliff_is_not_marginal():
    """Pin the cliff against the marginal reading on a request well past the threshold."""
    price = calc_price(Usage(input_tokens=1_000_000), model_ref='gpt-5.5', genai_request_timestamp=PRICES_AS_OF)
    assert price.input_price == Decimal('10')
    marginal = Decimal('272000') * Decimal('5') / 1_000_000 + Decimal('728000') * Decimal('10') / 1_000_000
    assert price.input_price != marginal


def test_provider_not_found_id():
    with pytest.raises(LookupError, match="Unable to find provider provider_id='foobar'"):
        calc_price(
            Usage(input_tokens=500_000),
            model_ref='gemini-1.5-flash',
            provider_id='foobar',
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_provider_not_found_url():
    with pytest.raises(LookupError, match="Unable to find provider provider_api_url='foobar'"):
        calc_price(
            Usage(input_tokens=500_000),
            model_ref='gemini-1.5-flash',
            provider_api_url='foobar',
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_provider_not_found_model_ref():
    with pytest.raises(LookupError, match="Unable to find provider with model matching 'llama2-70b-4096'"):
        calc_price(Usage(input_tokens=500_000), model_ref='llama2-70b-4096', genai_request_timestamp=PRICES_AS_OF)


@pytest.mark.parametrize(
    ('model_ref', 'expected_model_id', 'expected_total_price'),
    [
        ('pixtral-12b-latest', 'pixtral-12b', Decimal('0.000165')),
        ('pixtral-large-2411', 'pixtral-large', Decimal('0.0026')),
        ('mixtral-8x7b-instruct-v0.1', 'mixtral-8x7b', Decimal('0.00077')),
    ],
)
def test_mistral_models_found_without_provider(
    model_ref: str, expected_model_id: str, expected_total_price: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=1000, output_tokens=100), model_ref=model_ref, genai_request_timestamp=PRICES_AS_OF
    )

    assert price.provider.id == 'mistral'
    assert price.model.id == expected_model_id
    assert price.total_price == expected_total_price


def test_model_not_found():
    with pytest.raises(LookupError, match="Unable to find model with model_ref='wrong' in google"):
        calc_price(
            Usage(input_tokens=500_000), model_ref='wrong', provider_id='google', genai_request_timestamp=PRICES_AS_OF
        )


EXAMPLES: list[tuple[str, str, Decimal]] = [
    # ('openrouter', 'amazon/us.amazon.nova-micro-v1:0'),
    # ('openrouter', 'amazon/us.amazon.nova-pro-v1:0'),
    ('anthropic', 'anthropic.claude-v2', snapshot(Decimal('0.0104'))),
    ('anthropic', 'claude-3-5-haiku-123', snapshot(Decimal('0.0012'))),
    ('anthropic', 'claude-3-5-haiku-20241022', snapshot(Decimal('0.0012'))),
    ('anthropic', 'claude-3-5-haiku-latest', snapshot(Decimal('0.0012'))),
    ('anthropic', 'claude-3-5-sonnet-20241022', snapshot(Decimal('0.0045'))),
    ('anthropic', 'claude-3-5-sonnet-latest', snapshot(Decimal('0.0045'))),
    ('anthropic', 'claude-3-7-sonnet-20250219', snapshot(Decimal('0.0045'))),
    ('anthropic', 'claude-3-7-sonnet-latest', snapshot(Decimal('0.0045'))),
    ('anthropic', 'claude-3-opus-20240229', snapshot(Decimal('0.0225'))),
    ('anthropic', 'claude-opus-4-20250514', snapshot(Decimal('0.0225'))),
    ('anthropic', 'claude-opus-4-20250514', snapshot(Decimal('0.0225'))),
    ('anthropic', 'claude-opus-4-0', snapshot(Decimal('0.0225'))),
    ('cohere', 'command-r', snapshot(Decimal('0.00065'))),
    ('cohere', 'command-r-03-2024', snapshot(Decimal('0.00065'))),
    ('cohere', 'command-r-08-2024', snapshot(Decimal('0.00021'))),
    ('cohere', 'command-r-plus', snapshot(Decimal('0.0045'))),
    ('cohere', 'command-r-plus-04-2024', snapshot(Decimal('0.0045'))),
    ('cohere', 'command-r-plus-08-2024', snapshot(Decimal('0.0035'))),
    ('cohere', 'command-r7b-12-2024', snapshot(Decimal('0.0000525'))),
    ('deepseek', 'deepseek-r1-distill-llama-70b', snapshot(Decimal('0.000769'))),
    ('google', 'gemini-1.5-flash-002', snapshot(Decimal('0.000105'))),
    ('google', 'gemini-1.5-flash-123', snapshot(Decimal('0.000105'))),
    ('google', 'gemini-1.5-flash', snapshot(Decimal('0.000105'))),
    ('google', 'gemini-1.5-pro-002', snapshot(Decimal('0.00175'))),
    ('google', 'gemini-2.0-flash-exp', snapshot(Decimal('0.00014'))),
    ('google', 'gemini-2.0-flash-thinking-exp-01-21', snapshot(Decimal('0.00014'))),
    ('google', 'gemini-2.0-flash', snapshot(Decimal('0.00014'))),
    ('google', 'gemini-2.5-pro-preview-03-25', snapshot(Decimal('0.00225'))),
    # ('openrouter', 'meta-llama/llama-3.3-70b-versatile'),
    # ('openrouter', 'meta-llama/llama-4-scout-17b-16e-instruct'),
    ('mistral', 'mistral-small-latest', snapshot(Decimal('0.00021'))),
    ('mistral', 'pixtral-12b-latest', snapshot(Decimal('0.000165'))),
    ('openai', 'gpt-3.5-turbo-0125', snapshot(Decimal('0.00065'))),
    ('openai', 'gpt-3.5-turbo-instruct:20230824-v2', snapshot(Decimal('0.0017'))),
    ('openai', 'gpt-4-0613', snapshot(Decimal('0.036'))),
    ('openai', 'gpt-4.1-2025-04-14', snapshot(Decimal('0.0028'))),
    ('openai', 'gpt-4.1-mini-2025-04-14', snapshot(Decimal('0.00056'))),
    ('openai', 'gpt-4.1-mini', snapshot(Decimal('0.00056'))),
    ('openai', 'gpt-4.1-nano-2025-04-14', snapshot(Decimal('0.00014'))),
    ('openai', 'gpt-4.5-preview-2025-02-27', snapshot(Decimal('0.090'))),
    ('openai', 'gpt-4o-2024-08-06', snapshot(Decimal('0.0035'))),
    ('openai', 'gpt-4o-2024-11-20', snapshot(Decimal('0.0035'))),
    ('openai', 'gpt-4o-audio-preview-2024-10-01', snapshot(Decimal('0.0035'))),
    ('openai', 'gpt-4o-audio-preview-2024-12-17', snapshot(Decimal('0.0035'))),
    ('openai', 'gpt-4o-mini-2024-07-18', snapshot(Decimal('0.00021'))),
    ('openai', 'gpt-4o-mini', snapshot(Decimal('0.00021'))),
    ('openai', 'gpt-4o', snapshot(Decimal('0.0035'))),
    ('openai', 'o3-mini-2025-01-31', snapshot(Decimal('0.00154'))),
    ('openai', 'gpt-5.4', snapshot(Decimal('0.0040'))),
    ('openai', 'gpt-5.4-pro', snapshot(Decimal('0.048'))),
    ('openai', 'gpt-5.6-sol', snapshot(Decimal('0.008'))),
    ('openai', 'gpt-5.6-terra', snapshot(Decimal('0.0032'))),
    ('openai', 'gpt-5.6-luna', snapshot(Decimal('0.00032'))),
    ('openai', 'text-embedding-3-small', snapshot(Decimal('0.00002'))),
]


@pytest.mark.parametrize('provider,model,expected_total_price', EXAMPLES)
def test_models_found(provider: str, model: str, expected_total_price: Decimal):
    price = calc_price(
        Usage(input_tokens=1000, output_tokens=100),
        model_ref=model,
        provider_id=provider,
        # Pinned so the snapshots stay stable: some of these models price by time of day or start date.
        genai_request_timestamp=datetime(2026, 7, 30, 12, tzinfo=UTC),
    )

    assert price.total_price == expected_total_price


def test_all_bundled_models_have_a_priceable_public_ref():
    assert not _unpriceable_model_refs(providers)


def test_unpriceable_model_refs_reports_public_ref_errors():
    test_providers = [
        Provider(
            id='test-provider',
            name='Test Provider',
            api_pattern='https://example.com',
            models=[
                ModelInfo(
                    id='test-model',
                    match=ClauseRegex('^test-model$'),
                    prices=ModelPrice(input_mtok=Decimal('1')),
                )
            ],
        )
    ]

    assert _unpriceable_model_refs(test_providers) == [
        "test-provider/test-model: test-model: LookupError: Unable to find provider provider_id='test-provider'"
    ]


def _unpriceable_model_refs(test_providers: list[Provider]) -> list[str]:
    failures: list[str] = []
    usage = Usage(input_tokens=1000, cache_read_tokens=10, cache_write_tokens=10, output_tokens=100)

    for provider in test_providers:
        for model in provider.models:
            candidate_refs = dict.fromkeys([model.id, *_example_model_refs(model.match)])
            errors: list[str] = []

            for model_ref in candidate_refs:
                try:
                    calc_price(
                        usage, model_ref=model_ref, provider_id=provider.id, genai_request_timestamp=PRICES_AS_OF
                    )
                except Exception as exc:
                    errors.append(f'{model_ref}: {type(exc).__name__}: {exc}')
                else:
                    break
            else:
                failures.append(f'{provider.id}/{model.id}: {"; ".join(errors)}')

    return failures


def _example_model_refs(match: MatchLogic) -> list[str]:
    if isinstance(match, ClauseEquals):
        return [match.equals]
    elif isinstance(match, ClauseStartsWith):
        return [match.starts_with]
    elif isinstance(match, ClauseEndsWith):
        return [match.ends_with]
    elif isinstance(match, ClauseContains):
        return [match.contains]
    elif isinstance(match, ClauseRegex):
        return []
    elif isinstance(match, ClauseOr):
        refs: list[str] = []
        for clause in match.or_:
            refs.extend(_example_model_refs(clause))
        return refs
    ref = ''
    for clause in match.and_:
        clause_refs = _example_model_refs(clause)
        if not clause_refs:
            return []
        ref += clause_refs[0]
    return [ref]


def test_example_model_refs_handles_regex_and_and_clauses():
    assert _example_model_refs(ClauseRegex('^test$')) == []
    assert _example_model_refs(ClauseAnd([ClauseStartsWith('test-'), ClauseEndsWith('model')])) == ['test-model']
    assert _example_model_refs(ClauseAnd([ClauseStartsWith('test-'), ClauseRegex('model')])) == []


def test_complex_usage():
    # Based on https://ai.google.dev/gemini-api/docs/pricing#gemini-2.5-flash
    # Input price
    #   $0.30 (text / image / video)
    #   $1.00 (audio)
    # Output price (including thinking tokens)
    #   $2.50
    # Context caching price
    #   $0.03 (text / image / video)
    #   $0.10 (audio)

    mil = 1_000_000
    before_reroute = datetime(2026, 11, 30, tzinfo=UTC)
    assert calc_price(
        Usage(input_tokens=mil),
        'gemini-2.5-flash',
        genai_request_timestamp=before_reroute,
    ).total_price == snapshot(Decimal('0.3'))

    # input_audio_tokens == input_tokens means all tokens are audio tokens
    assert calc_price(
        Usage(input_tokens=mil, input_audio_tokens=mil),
        'gemini-2.5-flash',
        genai_request_timestamp=before_reroute,
    ).total_price == snapshot(Decimal('1.0'))

    assert calc_price(
        Usage(output_tokens=mil),
        'gemini-2.5-flash',
        genai_request_timestamp=before_reroute,
    ).total_price == snapshot(Decimal('2.5'))

    # All cached text tokens
    assert calc_price(
        Usage(input_tokens=mil, cache_read_tokens=mil),
        'gemini-2.5-flash',
        genai_request_timestamp=before_reroute,
    ).total_price == snapshot(Decimal('0.03'))

    # All cached audio tokens
    assert calc_price(
        Usage(input_tokens=mil, input_audio_tokens=mil, cache_read_tokens=mil, cache_audio_read_tokens=mil),
        'gemini-2.5-flash',
        genai_request_timestamp=before_reroute,
    ).total_price == snapshot(Decimal('0.10'))

    cached_text_tokens = 1
    uncached_text_tokens = 1_000
    cached_audio_tokens = 1_000_000
    uncached_audio_tokens = 1_000_000_000
    cached_tokens = cached_text_tokens + cached_audio_tokens
    audio_tokens = uncached_audio_tokens + cached_audio_tokens
    total_input_tokens = cached_text_tokens + uncached_text_tokens + cached_audio_tokens + uncached_audio_tokens
    assert total_input_tokens == 1_001_001_001

    assert (
        calc_price(
            Usage(
                input_tokens=total_input_tokens,
                input_audio_tokens=audio_tokens,
                cache_read_tokens=cached_tokens,
                cache_audio_read_tokens=cached_audio_tokens,
            ),
            'gemini-2.5-flash',
            genai_request_timestamp=before_reroute,
        ).total_price
        == snapshot(Decimal('1000.100_300_03'))
        == Decimal('0.03') * cached_text_tokens / mil
        + Decimal('0.3') * uncached_text_tokens / mil
        + Decimal('0.1') * cached_audio_tokens / mil
        + Decimal('1.0') * uncached_audio_tokens / mil
    )


@pytest.mark.parametrize(
    ('model_ref', 'input_mtok', 'output_mtok'),
    [
        ('gemini-2.5-flash-lite-preview-tts', Decimal('0.5'), Decimal('10')),
        ('gemini-2.5-flash-tts', Decimal('0.5'), Decimal('10')),
        ('gemini-2.5-flash-preview-tts', Decimal('0.5'), Decimal('10')),
        ('gemini-2.5-pro-tts', Decimal('1'), Decimal('20')),
        ('gemini-2.5-pro-preview-tts', Decimal('1'), Decimal('20')),
    ],
)
def test_gemini_tts_prices(model_ref: str, input_mtok: Decimal, output_mtok: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000, output_audio_tokens=1_000_000),
        model_ref,
        provider_id='google',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == input_mtok
    assert price.output_price == output_mtok


@pytest.mark.parametrize(
    ('model_ref', 'expected_model_id'),
    [
        ('GEMINI-2.5-FLASH-LITE-PREVIEW-06-17', 'gemini-2.5-flash-lite'),
        ('GEMINI-2.5-PRO', 'gemini-2.5-pro'),
    ],
)
def test_gemini_tts_matching_preserves_case_insensitive_generic_models(model_ref: str, expected_model_id: str) -> None:
    price = calc_price(Usage(input_tokens=1), model_ref, provider_id='google', genai_request_timestamp=PRICES_AS_OF)

    assert price.model.id == expected_model_id


def test_output_audio_usage():
    mil = 1_000_000

    assert calc_price(
        Usage(output_tokens=mil),
        'gpt-4o-realtime-preview',
        genai_request_timestamp=PRICES_AS_OF,
    ).total_price == snapshot(Decimal('20.0'))

    # All audio tokens
    assert calc_price(
        Usage(output_tokens=mil, output_audio_tokens=mil),
        'gpt-4o-realtime-preview',
        genai_request_timestamp=PRICES_AS_OF,
    ).total_price == snapshot(Decimal('80.0'))

    output_text_tokens = mil
    output_audio_tokens = mil * 1000
    total_output_tokens = output_text_tokens + output_audio_tokens
    assert (
        calc_price(
            Usage(output_tokens=total_output_tokens, output_audio_tokens=output_audio_tokens),
            'gpt-4o-realtime-preview',
            genai_request_timestamp=PRICES_AS_OF,
        ).total_price
        == snapshot(Decimal('80020.0'))
        == Decimal('20') * output_text_tokens / mil + Decimal('80') * output_audio_tokens / mil
    )


def test_grok_4_6_long_context_cliff():
    """Grok 4.6 bills the whole request at the long-context rate, not just the tokens past 200k.

    Ref: https://docs.x.ai/docs/models/grok-4.6 - "billed at the higher rate for all tokens in
    the request". Pinning both sides of the threshold: reading it as a marginal tier would put
    a 500k-token prompt at $1.40 instead of $2.00.
    """
    # The boundary is inclusive on xAI's side (">= 200k prompt tokens") but a tier here
    # fires on `tokens > start`, so the threshold is pinned from both directions: one
    # token below stays on the base rate, exactly 200k is already on the higher one.
    under = calc_price(
        Usage(input_tokens=199_999), 'grok-4.6', provider_id='x-ai', genai_request_timestamp=datetime(2026, 10, 17)
    )
    assert under.input_price == snapshot(Decimal('0.399998'))

    at = calc_price(
        Usage(input_tokens=200_000), 'grok-4.6', provider_id='x-ai', genai_request_timestamp=datetime(2026, 10, 17)
    )
    assert at.input_price == snapshot(Decimal('0.8'))

    # One more token roughly doubles the bill; under marginal pricing it would barely move.
    assert at.input_price > under.input_price * 2 - Decimal('0.0001')

    full = calc_price(
        Usage(input_tokens=500_000), 'grok-4.6', provider_id='x-ai', genai_request_timestamp=datetime(2026, 10, 17)
    )
    assert full.input_price == snapshot(Decimal('2.0'))
    assert full.input_price != Decimal('200000') * 2 / 1_000_000 + Decimal('300000') * 4 / 1_000_000

    mixed = calc_price(
        Usage(input_tokens=300_000, cache_read_tokens=10_000, output_tokens=1_000),
        'grok-4.6',
        provider_id='x-ai',
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    assert mixed.total_price == snapshot(Decimal('1.182'))


def test_gemma_4_31b_prices():
    usage = Usage(input_tokens=1_000_000, cache_read_tokens=500_000, output_tokens=1_000_000)

    # Gemini API is free; Vertex AI has no per-token price for the self-deployed 31B.
    google = calc_price(usage, model_ref='gemma-4-31b-it', provider_id='google', genai_request_timestamp=PRICES_AS_OF)
    assert google.model.id == snapshot('gemma-4-31b-it')
    assert google.total_price == snapshot(Decimal('0'))

    # The Gemini API ID for the 26B is free too; only the Vertex MaaS ID is paid.
    gemini_26b = calc_price(
        usage, model_ref='gemma-4-26b-a4b-it', provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )
    assert gemini_26b.model.id == snapshot('gemma-4-26b-a4b-it')
    assert gemini_26b.total_price == snapshot(Decimal('0'))

    vertex_26b = calc_price(
        usage, model_ref='gemma-4-26b-a4b-it-maas', provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )
    assert vertex_26b.model.id == snapshot('gemma-4-26b-a4b-it-maas')
    assert vertex_26b.input_price == snapshot(Decimal('0.0825'))
    assert vertex_26b.output_price == snapshot(Decimal('0.6'))
    assert vertex_26b.total_price == snapshot(Decimal('0.6825'))

    # OpenRouter's cheapest endpoint moved on 2026-08-27; requests before that keep the old rate.
    before = calc_price(
        usage,
        model_ref='google/gemma-4-31b-it',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 8, 26, tzinfo=UTC),
    )
    assert before.model.id == snapshot('google/gemma-4-31b-it')
    assert before.input_price == snapshot(Decimal('0.105'))
    assert before.output_price == snapshot(Decimal('0.36'))
    assert before.total_price == snapshot(Decimal('0.465'))

    after = calc_price(
        usage,
        model_ref='google/gemma-4-31b-it',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 8, 27, tzinfo=UTC),
    )
    assert after.input_price == snapshot(Decimal('0.070'))
    assert after.output_price == snapshot(Decimal('0.34'))
    assert after.total_price == snapshot(Decimal('0.410'))


@pytest.mark.parametrize(
    ('model_ref', 'expected_model_id'),
    [
        ('openai/gpt-4.1-mini-2025-04-14', 'openai/gpt-4.1-mini'),
        ('openai/gpt-5-2025-08-07', 'openai/gpt-5'),
        ('openai/gpt-5-mini-2025-08-07', 'openai/gpt-5-mini'),
        ('openai/gpt-5.1-codex-mini-20251113', 'openai/gpt-5.1-codex-mini'),
        ('openai/gpt-5.3-codex-20260224', 'openai/gpt-5.3-codex'),
        ('openai/gpt-5.4-20260305', 'openai/gpt-5.4'),
        ('openai/gpt-5.6-sol-20260901', 'openai/gpt-5.6-sol'),
        ('openai/gpt-6-sol-20260922', 'openai/gpt-6-sol'),
        ('openai/gpt-6-luna-20260922', 'openai/gpt-6-luna'),
    ],
)
def test_openrouter_openai_dated_ids(model_ref: str, expected_model_id: str):
    """OpenRouter resolves OpenAI's date-suffixed ids (both `YYYY-MM-DD` and `YYYYMMDD` forms)."""
    price = calc_price(
        Usage(input_tokens=1),
        model_ref=model_ref,
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == expected_model_id


@pytest.mark.parametrize(
    ('model_ref', 'openai_model'),
    [
        ('openai/gpt-6-sol', 'gpt-6-sol'),
        ('openai/gpt-6-sol-pro', 'gpt-6-sol'),
        ('openai/gpt-6-sol-20260922', 'gpt-6-sol'),
        ('openai/gpt-6.1-sol', 'gpt-6.1-sol'),
        ('openai/gpt-6.1-sol-pro', 'gpt-6.1-sol'),
        ('openai/gpt-6.1-sol-pro-20260929', 'gpt-6.1-sol'),
        ('openai/gpt-6-luna', 'gpt-6-luna'),
        ('openai/gpt-6-luna-pro', 'gpt-6-luna'),
        ('openai/gpt-6-luna-20260922', 'gpt-6-luna'),
    ],
)
def test_openrouter_gpt_6_sol_luna_prices(model_ref: str, openai_model: str):
    for input_tokens in (200_000, 272_000, 272_001, 300_000):
        usage = Usage(
            input_tokens=input_tokens,
            cache_read_tokens=1_000,
            cache_write_tokens=1_000,
            output_tokens=1_000,
            web_searches=1,
        )
        price = calc_price(
            usage, model_ref=model_ref, provider_id='openrouter', genai_request_timestamp=datetime(2026, 10, 17)
        )
        direct_price = calc_price(
            usage, model_ref=openai_model, provider_id='openai', genai_request_timestamp=PRICES_AS_OF
        )

        assert price.model.id == f'openai/{openai_model}'
        assert price.model.context_window == 1_050_000
        assert price.total_price == direct_price.total_price


@pytest.mark.parametrize(
    ('model_ref', 'base_model', 'batch_model'),
    [
        ('openai/gpt-6-sol:batch', 'openai/gpt-6-sol', 'openai/gpt-6-sol:batch'),
        ('openai/gpt-6-sol-pro:batch', 'openai/gpt-6-sol', 'openai/gpt-6-sol:batch'),
        ('openai/gpt-6.1-sol:batch', 'openai/gpt-6.1-sol', 'openai/gpt-6.1-sol:batch'),
        ('openai/gpt-6.1-sol-pro:batch', 'openai/gpt-6.1-sol', 'openai/gpt-6.1-sol:batch'),
        ('openai/gpt-6-luna:batch', 'openai/gpt-6-luna', 'openai/gpt-6-luna:batch'),
        ('openai/gpt-6-luna-pro:batch', 'openai/gpt-6-luna', 'openai/gpt-6-luna:batch'),
    ],
)
def test_openrouter_gpt_6_sol_luna_batch_prices(model_ref: str, base_model: str, batch_model: str):
    for input_tokens in (200_000, 272_000, 272_001, 300_000):
        usage = Usage(
            input_tokens=input_tokens,
            cache_read_tokens=1_000,
            cache_write_tokens=1_000,
            output_tokens=1_000,
            web_searches=1,
        )
        price = calc_price(
            usage, model_ref=model_ref, provider_id='openrouter', genai_request_timestamp=datetime(2026, 10, 17)
        )
        standard = calc_price(
            usage, model_ref=base_model, provider_id='openrouter', genai_request_timestamp=datetime(2026, 10, 17)
        )

        assert price.model.id == batch_model
        assert price.model.context_window == 1_050_000
        assert price.total_price == (standard.total_price - Decimal('0.01')) / 2 + Decimal('0.01')


@pytest.mark.parametrize(
    ('input_tokens', 'expected_input_price', 'expected_output_price'),
    [
        # at the boundary the whole request is still billed at the base rate
        (272_000, Decimal('0.68'), Decimal('0.015')),
        # one token over and the whole request moves to the long-context tier (2x input, 1.5x output)
        (272_001, Decimal('1.360005'), Decimal('0.0225')),
    ],
)
def test_openrouter_gpt_54_long_context_tier(
    input_tokens: int, expected_input_price: Decimal, expected_output_price: Decimal
):
    price = calc_price(
        Usage(input_tokens=input_tokens, output_tokens=1_000),
        model_ref='openai/gpt-5.4',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.input_price == expected_input_price
    assert price.output_price == expected_output_price


def test_openrouter_gpt_56_sol_cache_write_price():
    price = calc_price(
        Usage(input_tokens=10_000, cache_write_tokens=8_000, cache_read_tokens=1_000, output_tokens=1_000),
        model_ref='openai/gpt-5.6-sol',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    # 1,000 uncached @ $2 + 8,000 cache writes @ $2.5 + 1,000 cache reads @ $0.2 (per Mtok)
    assert price.input_price == Decimal('0.0222')
    assert price.output_price == Decimal('0.01')
    assert price.total_price == Decimal('0.0322')


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'input_tokens', 'total'),
    [
        ('cloudflare', '@cf/cloudflare/clef', '@cf/cloudflare/clef', 1_000_000, Decimal('0.24')),
        ('cloudflare', 'clef', '@cf/cloudflare/clef', 1_000_000, Decimal('0.24')),
        ('cloudflare', '@cf/cloudflare/clef-flash', '@cf/cloudflare/clef-flash', 1_000_000, Decimal('0.09')),
        ('cloudflare', 'clef-flash', '@cf/cloudflare/clef-flash', 1_000_000, Decimal('0.09')),
        ('together', 'together/Tev1-4B-experimental', 'together/Tev1-4B-experimental', 1_000_000, Decimal('0.04')),
        ('perplexity', 'pplx-decider-v1-27b', 'pplx-decider-v1-27b', 600, Decimal('0.000012')),
        ('perplexity', 'pplx-decider-v1.1-27b', 'pplx-decider-v1.1-27b', 367, Decimal('0.00000734')),
        ('openrouter', 'cloudflare/clef', 'cloudflare/clef', 1_000_000, Decimal('0.24')),
        ('openrouter', 'cloudflare/clef-flash', 'cloudflare/clef-flash', 1_000_000, Decimal('0.09')),
        ('openrouter', 'perplexity/pplx-decider-v1-27b', 'perplexity/pplx-decider-v1-27b', 1_000_000, Decimal('0.04')),
        (
            'openrouter',
            'perplexity/pplx-decider-v1.1-27b',
            'perplexity/pplx-decider-v1.1-27b',
            1_000_000,
            Decimal('0.02'),
        ),
        ('openrouter', 'typesafe/jev-1.13', 'typesafe/jev-1.13', 476, Decimal('0.000019992')),
        ('openrouter', 'typesafe/jev-1.13-20260917', 'typesafe/jev-1.13', 476, Decimal('0.000019992')),
        ('openrouter', 'typesafe/jev-1.14', 'typesafe/jev-1.14', 285, Decimal('0.00001197')),
        ('openrouter', 'typesafe/jev-1.14-20261014', 'typesafe/jev-1.14', 285, Decimal('0.00001197')),
        ('openrouter', 'typesafe/jev-1.16', 'typesafe/jev-1.16', 285, Decimal('0.000005985')),
        ('openrouter', 'typesafe/jev-1.16-20261216', 'typesafe/jev-1.16', 285, Decimal('0.000005985')),
        ('openrouter', '~typesafe/jev-latest', 'typesafe/jev-1.16', 285, Decimal('0.000005985')),
        ('openrouter', 'jev-1.16', 'typesafe/jev-1.16', 283, Decimal('0.000005943')),
        ('openrouter', 'jev-1.14', 'typesafe/jev-1.14', 283, Decimal('0.000011886')),
        ('openrouter', 'jev-latest', 'typesafe/jev-1.14', 283, Decimal('0.000011886')),
        ('typesafe', 'typesafe/jev-1.13', 'jev-1.13.0', 476, Decimal('0.000019992')),
        ('typesafe', 'typesafe/jev-1.13-20260917', 'jev-1.13.0', 476, Decimal('0.000019992')),
        ('typesafe', 'typesafe/jev-1.14', 'jev-1.14.0', 285, Decimal('0.00001197')),
        ('typesafe', 'typesafe/jev-1.14-20261014', 'jev-1.14.0', 285, Decimal('0.00001197')),
        ('typesafe', 'jev-1.14', 'jev-1.14.0', 285, Decimal('0.00001197')),
        ('typesafe', 'jev-1.14-20261014', 'jev-1.14.0', 285, Decimal('0.00001197')),
        ('typesafe', 'jev-1.16', 'jev-1.16.0', 285, Decimal('0.000005985')),
        ('typesafe', 'jev-1.16-20261216', 'jev-1.16.0', 285, Decimal('0.000005985')),
        ('typesafe', 'jev-preview', 'jev-1.16.0', 285, Decimal('0.000005985')),
    ],
)
def test_decision_model_input_only_prices(
    provider_id: str, model_ref: str, model_id: str, input_tokens: int, total: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=input_tokens, output_tokens=70),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.provider.id == provider_id
    assert price.model.id == model_id
    assert price.output_price == 0
    assert price.total_price == total


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'context_window', 'total'),
    [
        ('google/gemini-decision-1', 'google/gemini-decision-1', 262_144, Decimal('0.1')),
        ('google/gemini-decision-1-20261111', 'google/gemini-decision-1', 262_144, Decimal('0.1')),
        ('google/gemini-decision-2', 'google/gemini-decision-2', 262_144, Decimal('0.1')),
        ('google/gemini-decision-2-20261215', 'google/gemini-decision-2', 262_144, Decimal('0.1')),
        ('~google/gemini-decision-latest', 'google/gemini-decision-2', 262_144, Decimal('0.1')),
        ('langchain/raven-1:free', 'langchain/raven-1:free', 5_000_000, Decimal(0)),
        ('liquid/d1.3', 'liquid/d1.3', 65_536, Decimal('0.02')),
        ('morph/prism', 'morph/prism', 16_384, Decimal('0.042')),
        ('nace-ai/drex-max-v2', 'nace-ai/drex-max-v2', 262_144, Decimal('0.06')),
        ('nvidia/nemotron-3.5-decision-8b', 'nvidia/nemotron-3.5-decision-8b', 131_072, Decimal('0.042')),
        ('nvidia/nemotron-3.5-decision-8b:free', 'nvidia/nemotron-3.5-decision-8b:free', 131_072, Decimal(0)),
        ('perplexity/guardian-1-decider', 'perplexity/guardian-1-decider', 262_144, Decimal('0.02')),
        ('~perplexity/guardian-decider-latest', 'perplexity/guardian-1-decider', 262_144, Decimal('0.02')),
        ('typesafe/jev-1.16', 'typesafe/jev-1.16', 32_000, Decimal('0.021')),
        ('microsoft/microsoft-decision-1.1', 'microsoft/microsoft-decision-1.1', 32_768, Decimal('0.042')),
        ('microsoft/microsoft-decision-1.1-20261117', 'microsoft/microsoft-decision-1.1', 32_768, Decimal('0.042')),
        ('openai/gpt-6-luna-decisions', 'openai/gpt-6-luna-decisions', 1_050_000, Decimal('0.1')),
        ('liquid/d1-ultra', 'liquid/d1-ultra', 32_768, Decimal('0.042')),
        ('liquid/d1.2', 'liquid/d1.2', 65_536, Decimal('0.02')),
        ('liquid/d1.2-ultra', 'liquid/d1.2-ultra', 65_536, Decimal('0.042')),
        ('liquid/d1.3-ultra', 'liquid/d1.3-ultra', 65_536, Decimal('0.042')),
        ('perplexity/pplx-decider-v1.2', 'perplexity/pplx-decider-v1.2', 262_144, Decimal('0.02')),
        ('perplexity/pplx-decider-flash-v1.2', 'perplexity/pplx-decider-flash-v1.2', 262_144, Decimal('0.01')),
        ('perplexity/pplx-decider-v1.3:free', 'perplexity/pplx-decider-v1.3:free', 262_144, Decimal(0)),
        ('perplexity/pplx-decider-flash-v1.3:free', 'perplexity/pplx-decider-flash-v1.3:free', 262_144, Decimal(0)),
        # OpenRouter's Cloudflare endpoint charges $0.24. Its DeepInfra endpoint is discounted to $0.192.
        ('cloudflare/clef', 'cloudflare/clef', 65_536, Decimal('0.24')),
        ('cloudflare/clef-flash', 'cloudflare/clef-flash', 24_576, Decimal('0.038')),
    ],
)
def test_openrouter_decision_models(model_ref: str, model_id: str, context_window: int, total: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=70),
        model_ref=model_ref,
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 12, 2, tzinfo=UTC),
    )

    assert price.model.id == model_id
    assert price.model.context_window == context_window
    assert price.output_price == 0
    assert price.total_price == total


def test_openrouter_levanto_sage2_bills_input_and_output() -> None:
    """Sage 2 bills output tokens too, unlike the other OpenRouter decision models."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='levanto/sage2-20261209',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 12, 17, tzinfo=UTC),
    )

    assert price.model_price == ModelPrice(input_mtok=Decimal('0.1'), output_mtok=Decimal('1'))
    assert price.total_price == Decimal('1.1')


@pytest.mark.parametrize(
    ('provider_id', 'model_ref'),
    [
        ('typesafe', 'jev-1.16.0'),
        ('typesafe', 'jev-preview'),
        ('typesafe', 'typesafe/jev-1.16'),
        ('openrouter', 'typesafe/jev-1.16'),
        ('openrouter', 'typesafe/jev-1.16-20261216'),
        ('openrouter', '~typesafe/jev-latest'),
        ('openrouter', 'jev-1.16'),
    ],
)
@pytest.mark.parametrize(
    ('request_timestamp', 'expected'),
    [
        (datetime(2026, 12, 31, 23, 59, tzinfo=UTC), Decimal('0.021')),
        (datetime(2027, 1, 1, tzinfo=UTC), Decimal('0.042')),
    ],
)
def test_jev_1_16_introductory_price_expiry(
    provider_id: str, model_ref: str, request_timestamp: datetime, expected: Decimal
) -> None:
    """TypeSafe's introductory $0.021 rate ends at the start of 2027-01-01 UTC."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=70),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=request_timestamp,
    )

    assert price.model.id in {'jev-1.16.0', 'typesafe/jev-1.16'}
    assert price.model_price == ModelPrice(input_mtok=expected)
    assert price.output_price == 0


@pytest.mark.parametrize(
    ('day', 'input_mtok'),
    [(18, Decimal('0.09')), (19, Decimal('0.038'))],
)
def test_openrouter_clef_flash_price_follows_workers_ai_from_october_19(day: int, input_mtok: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref='cloudflare/clef-flash',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, day, tzinfo=UTC),
    )

    assert price.model_price == ModelPrice(input_mtok=input_mtok)


def test_openrouter_parallel_decisions_fast_bills_per_request() -> None:
    """OpenRouter lists this model with free tokens and a `request` rate of $0.001."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=70),
        model_ref='parallel/decisions-fast',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 12, 2, tzinfo=UTC),
    )

    assert price.model_price == ModelPrice(requests_kcount=Decimal(1))
    assert price.total_price == Decimal('0.001')


@pytest.mark.parametrize('model_ref', ['minimax/minimax-m3.1-flash', 'minimax/minimax-m3.1-flash-20261019'])
def test_openrouter_minimax_m3_1_flash_paid_route(model_ref: str) -> None:
    """The paid route had no entry, only `minimax/minimax-m3.1-flash:free`."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 12, 2, tzinfo=UTC),
    )

    assert price.model.id == 'minimax/minimax-m3.1-flash'
    assert price.model_price == ModelPrice(
        input_mtok=Decimal('0.15'), cache_read_mtok=Decimal('0.015'), output_mtok=Decimal('0.6')
    )
    # 0.9M uncached x $0.15 + 0.1M cached x $0.015 + 1M out x $0.60
    assert price.total_price == Decimal('0.7365')


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'name', 'context_window', 'input_mtok'),
    [
        ('google', 'gemini-decision-1', 'gemini-decision-1', 'Gemini Decision 1', 262_144, Decimal('0.1')),
        (None, 'gemini-decision-1', 'gemini-decision-1', 'Gemini Decision 1', 262_144, Decimal('0.1')),
        ('google', 'gemini-decision-2', 'gemini-decision-2', 'Gemini Decision 2', 262_144, Decimal('0.1')),
        (None, 'gemini-decision-2', 'gemini-decision-2', 'Gemini Decision 2', 262_144, Decimal('0.1')),
        ('perplexity', 'guardian-1-decider', 'guardian-1-decider', 'Guardian 1 Decider', 262_144, Decimal('0.02')),
        (
            'perplexity',
            'perplexity/guardian-1-decider',
            'guardian-1-decider',
            'Guardian 1 Decider',
            262_144,
            Decimal('0.02'),
        ),
        (
            'perplexity',
            'guardian-decider-latest',
            'guardian-1-decider',
            'Guardian 1 Decider',
            262_144,
            Decimal('0.02'),
        ),
        (
            'perplexity',
            'perplexity/guardian-decider-latest',
            'guardian-1-decider',
            'Guardian 1 Decider',
            262_144,
            Decimal('0.02'),
        ),
        ('typesafe', 'jev-1.16.0', 'jev-1.16.0', 'Jev 1.16.0', 32_000, Decimal('0.021')),
        ('typesafe', 'jev-preview', 'jev-1.16.0', 'Jev 1.16.0', 32_000, Decimal('0.021')),
        ('azure', 'microsoft-decision-1', 'microsoft-decision-1', 'Microsoft Decision 1', 32_768, Decimal('0.042')),
        (
            'azure',
            'microsoft-decision-1.1',
            'microsoft-decision-1.1',
            'Microsoft Decision 1.1',
            32_768,
            Decimal('0.042'),
        ),
        (
            'cloudflare',
            '@cf/cloudflare/clef-flash',
            '@cf/cloudflare/clef-flash',
            'Clef Flash',
            24_576,
            Decimal('0.038'),
        ),
        ('perplexity', 'pplx-decider-v1.2', 'pplx-decider-v1.2', 'Decider V1.2', 262_144, Decimal('0.02')),
        ('perplexity', 'pplx-decider-v1.3', 'pplx-decider-v1.3', 'Decider V1.3', 262_144, Decimal('0.02')),
        ('perplexity', 'pplx-decider-latest', 'pplx-decider-v1.3', 'Decider V1.3', 262_144, Decimal('0.02')),
        ('perplexity', 'perplexity/pplx-decider-latest', 'pplx-decider-v1.3', 'Decider V1.3', 262_144, Decimal('0.02')),
        (
            'perplexity',
            'pplx-decider-flash-v1.2',
            'pplx-decider-flash-v1.2',
            'Decider Flash V1.2',
            262_144,
            Decimal('0.01'),
        ),
        (
            'perplexity',
            'pplx-decider-flash-v1.3',
            'pplx-decider-flash-v1.3',
            'Decider Flash V1.3',
            262_144,
            Decimal('0.01'),
        ),
        (
            'perplexity',
            'pplx-decider-flash-latest',
            'pplx-decider-flash-v1.3',
            'Decider Flash V1.3',
            262_144,
            Decimal('0.01'),
        ),
        (
            'perplexity',
            'perplexity/pplx-decider-flash-latest',
            'pplx-decider-flash-v1.3',
            'Decider Flash V1.3',
            262_144,
            Decimal('0.01'),
        ),
    ],
)
def test_vendor_decision_models(
    provider_id: str | None, model_ref: str, model_id: str, name: str, context_window: int, input_mtok: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=70),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 12, 2, tzinfo=UTC),
    )

    assert price.model.id == model_id
    assert price.model.name == name
    assert price.model.context_window == context_window
    assert price.model_price == ModelPrice(input_mtok=input_mtok)
    assert price.output_price == 0
    assert price.total_price == input_mtok


@pytest.mark.parametrize(
    ('day', 'input_tokens', 'expected'),
    [
        # Before general availability, cached tokens bill at the input rate: 200K x $0.10.
        (21, 200_000, Decimal('0.02')),
        # From 2026-10-22: 140K uncached x $0.10 + 40K cache reads x $0.01 + 20K cache writes x $0.125.
        (22, 200_000, Decimal('0.0169')),
        # Above 272K input tokens every rate doubles: 1M x $0.20.
        (21, 1_000_000, Decimal('0.2')),
        # 700K uncached x $0.20 + 200K cache reads x $0.02 + 100K cache writes x $0.25.
        (22, 1_000_000, Decimal('0.169')),
    ],
)
def test_openai_decisions_bills_cache_tokens_from_general_availability(
    day: int, input_tokens: int, expected: Decimal
) -> None:
    price = calc_price(
        Usage(
            input_tokens=input_tokens,
            cache_read_tokens=input_tokens // 5,
            cache_write_tokens=input_tokens // 10,
            output_tokens=100,
        ),
        model_ref='gpt-6-luna',
        provider_id='openai-decisions',
        genai_request_timestamp=datetime(2026, 10, day, tzinfo=UTC),
    )

    assert price.output_price == 0
    assert price.total_price == expected


@pytest.mark.parametrize('provider_id', ['openrouter', 'typesafe'])
@pytest.mark.parametrize(
    'model_ref',
    [
        'typesafe/jev-1.140',
        'typesafe/jev-1.14-2026101',
        'typesafe/jev-1.14-router',
        'typesafe/jev-router',
        'typesafe/jev-latest',
    ],
)
def test_typesafe_served_id_match_is_exact(provider_id: str, model_ref: str) -> None:
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(
            Usage(input_tokens=285), model_ref=model_ref, provider_id=provider_id, genai_request_timestamp=PRICES_AS_OF
        )


@pytest.mark.parametrize(
    'request_timestamp,expected_prices,expected_total',
    [
        (
            datetime(2026, 11, 30, tzinfo=UTC),
            ModelPrice(
                input_mtok=TieredPrices(base=Decimal('1.25'), tiers=[Tier(start=200_000, price=Decimal('2.5'))]),
                cache_read_mtok=TieredPrices(base=Decimal('0.125'), tiers=[Tier(start=200_000, price=Decimal('0.25'))]),
                output_mtok=TieredPrices(base=Decimal('10'), tiers=[Tier(start=200_000, price=Decimal('15'))]),
                web_searches_kcount=Decimal('35'),
            ),
            Decimal('17.50'),
        ),
        (
            datetime(2026, 12, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('0.75'),
                cache_read_mtok=Decimal('0.075'),
                output_mtok=Decimal('3.75'),
                web_searches_kcount=Decimal('35'),
            ),
            Decimal('4.50'),
        ),
        (
            datetime(2027, 1, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('1.5'),
                cache_read_mtok=Decimal('0.15'),
                output_mtok=Decimal('7.5'),
                web_searches_kcount=Decimal('35'),
            ),
            Decimal('9.00'),
        ),
    ],
)
def test_gemini_2_5_pro_rebilling_dated_entries(
    request_timestamp: datetime, expected_prices: ModelPrice, expected_total: Decimal
) -> None:
    """Gemini 2.5 Pro rebills at Gemini 3.8 Flash rates from 2026-12-01 and those rise on 2027-01-01."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='gemini-2.5-pro',
        provider_id='google',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    'request_timestamp,expected_prices,expected_total',
    [
        (
            datetime(2026, 11, 30, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('0.3'),
                input_audio_mtok=Decimal('1'),
                cache_read_mtok=Decimal('0.03'),
                cache_audio_read_mtok=Decimal('0.1'),
                output_mtok=Decimal('2.5'),
                web_searches_kcount=Decimal('35'),
            ),
            Decimal('3.80'),
        ),
        (
            datetime(2026, 12, 1, tzinfo=UTC),
            ModelPrice(
                input_mtok=Decimal('0.3'),
                input_audio_mtok=Decimal('0.3'),
                cache_read_mtok=Decimal('0.03'),
                cache_audio_read_mtok=Decimal('0.03'),
                output_mtok=Decimal('2.5'),
                web_searches_kcount=Decimal('35'),
            ),
            Decimal('3.10'),
        ),
    ],
)
def test_gemini_2_5_flash_audio_rates_drop_on_2026_12_01(
    request_timestamp: datetime, expected_prices: ModelPrice, expected_total: Decimal
) -> None:
    """Gemini 2.5 Flash rebills at Gemini 3.5 Flash-Lite rates from 2026-12-01: audio in 1->0.3, audio cache 0.1->0.03."""
    price = calc_price(
        Usage(input_tokens=2_000_000, input_audio_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='gemini-2.5-flash',
        provider_id='google',
        genai_request_timestamp=request_timestamp,
    )

    assert price.model_price == expected_prices
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    'model_ref,usage,request_timestamp,expected_total',
    [
        (
            'gemini-2.5-pro',
            Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
            datetime(2026, 11, 30, tzinfo=UTC),
            Decimal('9.00'),
        ),
        (
            'gemini-2.5-pro',
            Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
            datetime(2026, 12, 1, tzinfo=UTC),
            Decimal('2.2875'),
        ),
        (
            'gemini-2.5-pro',
            Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
            datetime(2027, 1, 1, tzinfo=UTC),
            Decimal('4.575'),
        ),
        (
            'gemini-2.5-flash',
            Usage(
                input_tokens=3_000_000,
                input_audio_tokens=1_000_000,
                cache_read_tokens=1_000_000,
                cache_audio_read_tokens=0,
                output_tokens=1_000_000,
            ),
            datetime(2026, 11, 30, tzinfo=UTC),
            Decimal('1.93'),
        ),
        (
            'gemini-2.5-flash',
            Usage(
                input_tokens=3_000_000,
                input_audio_tokens=1_000_000,
                cache_read_tokens=1_000_000,
                cache_audio_read_tokens=0,
                output_tokens=1_000_000,
            ),
            datetime(2026, 12, 1, tzinfo=UTC),
            Decimal('1.57'),
        ),
    ],
)
def test_gemini_2_5_rerouted_batch_follows_target_model(
    model_ref: str, usage: Usage, request_timestamp: datetime, expected_total: Decimal
) -> None:
    price = calc_price(
        usage,
        model_ref=model_ref,
        provider_id='google',
        genai_request_timestamp=request_timestamp,
        price_context={'processing': 'batch'},
    )

    assert price.total_price == expected_total


TRUSTEDROUTER_TIMESTAMP = datetime(2026, 11, 26, tzinfo=UTC)


@pytest.mark.parametrize(
    ('input_tokens', 'expected_total_price'),
    [
        (100_000, Decimal('0.013926')),
        (100_001, Decimal('0.0696305275')),
    ],
)
def test_trustedrouter_tiered_long_context_prices(input_tokens: int, expected_total_price: Decimal) -> None:
    price = calc_price(
        Usage(input_tokens=input_tokens, cache_read_tokens=20_000, output_tokens=10_000),
        model_ref='anthropic/claude-haiku-5.5',
        provider_id='trustedrouter',
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )

    assert price.provider.id == 'trustedrouter'
    assert price.model.id == 'anthropic/claude-haiku-5.5'
    assert price.total_price == expected_total_price


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.trustedrouter.com',
        'https://api.trustedrouter.com/v1/chat/completions',
        'https://api-europe-west4.quillrouter.com/v1/chat/completions',
    ],
)
def test_trustedrouter_selected_by_api_url(provider_api_url: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='trustedrouter/fast',
        provider_api_url=provider_api_url,
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )

    assert price.provider.id == 'trustedrouter'
    assert price.model.id == 'trustedrouter/fast'
    assert price.total_price == Decimal('1.1605')


def test_trustedrouter_namespace_aliases_and_non_token_units() -> None:
    by_namespace = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='trustedrouter/auto-routing',
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )
    assert by_namespace.provider.id == 'trustedrouter'
    assert by_namespace.model.id == 'trustedrouter/auto'
    assert by_namespace.total_price == Decimal('0.100225')

    by_alias = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='minimax/minimax-m3-1-flash',
        provider_id='trusted-router',
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )
    assert by_alias.provider.id == 'trustedrouter'
    assert by_alias.model.id == 'minimax/minimax-m3.1-flash'
    assert by_alias.total_price == Decimal('0.79125')

    tts = calc_price(
        Usage(input_characters=10_000),
        model_ref='elevenlabs/eleven-v3',
        provider_id='trustedrouter',
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )
    assert tts.total_price == Decimal('0.844')

    whisper = calc_price(
        Usage(audio_seconds=60),
        model_ref='openai/whisper-1',
        provider_id='trustedrouter',
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )
    assert whisper.total_price == Decimal('0.00633')

    fetch = calc_price(
        Usage(),
        model_ref='deepseek/fetch',
        provider_id='trustedrouter',
        genai_request_timestamp=TRUSTEDROUTER_TIMESTAMP,
    )
    assert fetch.total_price == Decimal('0.000792')


@pytest.mark.parametrize(
    'provider_api_url',
    [
        'https://api.trustedrouter.com.evil.example/v1',
        'https://api-europe-west4.quillrouter.com.evil.example/v1',
    ],
)
def test_trustedrouter_api_url_requires_real_host(provider_api_url: str) -> None:
    with pytest.raises(LookupError, match='Unable to find provider'):
        calc_price(
            Usage(input_tokens=1),
            'trustedrouter/fast',
            provider_api_url=provider_api_url,
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_trustedrouter_does_not_price_unknown_models_in_its_namespace() -> None:
    with pytest.raises(LookupError, match='Unable to find model'):
        calc_price(
            Usage(input_tokens=1),
            'trustedrouter/unknown-model',
            provider_id='trustedrouter',
            genai_request_timestamp=PRICES_AS_OF,
        )


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'context_window', 'model_price', 'total'),
    [
        (
            'groq',
            'qwen/qwen3.6-27b',
            'qwen/qwen3.6-27b',
            131_072,
            ModelPrice(input_mtok=Decimal('0.60'), output_mtok=Decimal('3.00')),
            Decimal('3.6'),
        ),
        (
            'cohere',
            'embed-v5.0-fast',
            'embed-v5.0-fast',
            128_000,
            ModelPrice(input_mtok=Decimal('0.08')),
            Decimal('0.08'),
        ),
        (
            'cohere',
            'embed-v5.0-pro',
            'embed-v5.0-pro',
            128_000,
            ModelPrice(input_mtok=Decimal('0.12')),
            Decimal('0.12'),
        ),
        (
            'cohere',
            'rerank-v5.0-fast',
            'rerank-v5.0-fast',
            32_768,
            ModelPrice(input_mtok=Decimal('0.02')),
            Decimal('0.02'),
        ),
        (
            'cohere',
            'rerank-v5.0-pro',
            'rerank-v5.0-pro',
            32_768,
            ModelPrice(input_mtok=Decimal('0.05')),
            Decimal('0.05'),
        ),
        (
            'fireworks',
            'accounts/fireworks/models/inkling-2-mini',
            'inkling-2-mini',
            1_040_000,
            ModelPrice(input_mtok=Decimal('0.15'), cache_read_mtok=Decimal('0.015'), output_mtok=Decimal('0.5')),
            Decimal('0.665'),
        ),
        (
            'fireworks',
            'accounts/fireworks/models/ultramarine-1-flash-us',
            'ultramarine-1-flash-us',
            None,
            ModelPrice(input_mtok=Decimal('0.15'), cache_read_mtok=Decimal('0.03'), output_mtok=Decimal('0.5')),
            Decimal('0.68'),
        ),
    ],
)
def test_models_added_2026_12_03(
    provider_id: str,
    model_ref: str,
    model_id: str,
    context_window: int | None,
    model_price: ModelPrice,
    total: Decimal,
) -> None:
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000)
        if model_price.cache_read_mtok
        else Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 12, 3, tzinfo=UTC),
    )

    assert price.model.id == model_id
    assert price.model.context_window == context_window
    assert price.model_price == model_price
    assert price.total_price == total


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'expected_model', 'expected_total'),
    [
        ('zai', 'glm-5.4', 'GLM-5.4', Decimal('5.686')),
        ('zhipuai', 'glm-5.4', 'GLM-5.4', Decimal('4.8823')),
        ('baseten', 'zai-org/GLM-5.4', 'zai-org/GLM-5.4', Decimal('5.674')),
        ('baseten', 'moonshotai/Kimi-K3.1-Pro', 'moonshotai/Kimi-K3.1-Pro', Decimal('11.82')),
        ('mistral', 'zai-glm-5-4', 'zai-glm-5-4', Decimal('5.674')),
        ('together', 'stepfun-ai/Step-5', 'stepfun-ai/Step-5', Decimal('3.61')),
        ('openrouter', 'z-ai/glm-5.4', 'z-ai/glm-5.4', Decimal('5.686')),
        ('openrouter', 'z-ai/glm-5.4-20261202', 'z-ai/glm-5.4', Decimal('5.686')),
        ('openrouter', 'stepfun/step-5', 'stepfun/step-5', Decimal('3.61')),
        ('openrouter', 'stepfun/step-5-20261130', 'stepfun/step-5', Decimal('3.61')),
        ('openrouter', 'stepfun/step-5-preview', 'stepfun/step-5-preview', Decimal('3.61')),
        ('openrouter', 'inclusionai/ling-3.2-air', 'inclusionai/ling-3.2-air', Decimal('1.455')),
        ('openrouter', 'inclusionai/ling-3.2-air-20261125', 'inclusionai/ling-3.2-air', Decimal('1.455')),
        ('openrouter', 'recursive/flint-v1.1:free', 'recursive/flint-v1.1:free', Decimal('0')),
        ('openrouter', 'scaledown/toolcall:free', 'scaledown/toolcall:free', Decimal('0')),
    ],
)
def test_december_2026_model_prices(
    provider_id: str, model_ref: str, expected_model: str, expected_total: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=100_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 12, 3, tzinfo=UTC),
    )

    assert price.provider.id == provider_id
    assert price.model.id == expected_model
    assert price.total_price == expected_total


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'price_context', 'expected_total'),
    [
        ('mistral', 'zai-glm-5-4', None, Decimal('5.8')),
        ('mistral', 'zai-glm-5-4', {'processing': 'batch'}, Decimal('2.9')),
        ('fireworks', 'accounts/fireworks/models/inkling-2-mini', None, Decimal('0.65')),
        ('fireworks', 'accounts/fireworks/models/inkling-2-mini', {'service_tier': 'priority'}, Decimal('0.8125')),
    ],
)
def test_december_2026_model_price_variants(
    provider_id: str, model_ref: str, price_context: dict[str, str] | None, expected_total: Decimal
) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 12, 3, tzinfo=UTC),
        price_context=price_context,
    )

    assert price.total_price == expected_total
