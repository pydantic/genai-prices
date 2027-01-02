from copy import copy
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from genai_prices import Usage, calc_price
from genai_prices.types import (
    ClauseEquals,
    ConditionalPrice,
    ModelInfo,
    ModelPrice,
    StartDateConstraint,
    Tier,
    TieredPrices,
)

from .prices_as_of import PRICES_AS_OF

MILLION = Decimal(1_000_000)
THOUSAND = Decimal(1_000)


def mtok(rate: str, tokens: int) -> Decimal:
    return Decimal(rate) * tokens / MILLION


@pytest.mark.parametrize(
    ('model_ref', 'expected_usd'),
    [
        ('amazon.nova-micro-v1:0', '0.0001225'),
        ('amazon.nova-lite-v1:0', '0.00021'),
        ('us.amazon.nova-pro-v1:0', '0.0028'),
        ('us.amazon.nova-2-lite-v1:0', '0.00187'),
        ('global.amazon.nova-2-lite-v1:0', '0.0017'),
    ],
)
def test_aws_nova_cache_writes_are_free(model_ref: str, expected_usd: str) -> None:
    # Only the 1,000 uncached inputs, cache reads and output are billed.
    price = calc_price(
        Usage(input_tokens=6_000, cache_read_tokens=2_000, cache_write_tokens=3_000, output_tokens=500),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.total_price == Decimal(expected_usd)


@pytest.mark.parametrize('model_ref', ['command-a', 'command-a-03-2025'])
def test_cohere_command_a_known_ids(model_ref: str) -> None:
    price = calc_price(
        Usage(input_tokens=1), model_ref=model_ref, provider_id='cohere', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.model.id == 'command-a'


def test_cohere_command_a_variants_do_not_use_command_a_prices() -> None:
    with pytest.raises(LookupError, match="Unable to find model with model_ref='command-a-plus-05-2026' in cohere"):
        calc_price(
            Usage(input_tokens=1),
            model_ref='command-a-plus-05-2026',
            provider_id='cohere',
            genai_request_timestamp=PRICES_AS_OF,
        )


def test_gemini_25_flash_context_window() -> None:
    price = calc_price(
        Usage(), model_ref='gemini-2.5-flash', provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.model.context_window == 1_048_576


def test_google_claude_opus_45_global_prices() -> None:
    price = calc_price(
        Usage(
            input_tokens=100_000,
            cache_read_tokens=20_000,
            cache_write_tokens=20_000,
            cache_write_1h_tokens=10_000,
            output_tokens=10_000,
        ),
        model_ref='claude-opus-4-5@20251101',
        provider_id='google',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'claude-opus-4-5'
    assert price.model.context_window == 200_000
    assert price.input_price == mtok('5', 60_000) + mtok('0.5', 20_000) + mtok('6.25', 10_000) + mtok('10', 10_000)
    assert price.output_price == mtok('25', 10_000)


@pytest.mark.parametrize(
    ('input_tokens', 'rate'),
    [(200_000, '3'), (200_001, '6')],
)
def test_google_claude_sonnet_45_long_context_price_boundary(input_tokens: int, rate: str) -> None:
    price = calc_price(
        Usage(input_tokens=input_tokens),
        model_ref='claude-sonnet-4-5@20250929',
        provider_id='google',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'claude-sonnet-4-5'
    assert price.input_price == mtok(rate, input_tokens)


def test_google_claude_sonnet_45_long_context_cache_prices() -> None:
    usage = Usage(input_tokens=300_001, cache_read_tokens=100_000, cache_write_tokens=50_000)

    price = calc_price(
        usage, model_ref='claude-sonnet-4-5@20250929', provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )

    expected_input = mtok('6', 150_001) + mtok('0.6', 100_000) + mtok('7.5', 50_000)
    assert price.input_price == expected_input


@pytest.mark.parametrize(
    'model_ref',
    ['claude-sonnet-4', 'claude-sonnet-4-0', 'claude-sonnet-4-20250514', 'anthropic/claude-sonnet-4'],
)
def test_google_claude_sonnet_4_aliases_do_not_fall_back_to_anthropic(model_ref: str) -> None:
    price = calc_price(
        Usage(web_searches=1), model_ref=model_ref, provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.model.id == 'claude-4-sonnet'
    assert price.total_price == 0


@pytest.mark.parametrize(
    ('model_ref', 'rate'),
    [
        # Gemini 3.x bills per search query, Gemini 2.5 per grounded prompt; callers report the billed count.
        ('gemini-3-flash-preview', '14'),
        ('gemini-3.8-flash', '14'),
        ('gemini-nano-banana-2.1', '14'),
        ('gemini-4-argon', '14'),
        ('gemini-4-carbon', '14'),
        ('gemini-4-hydrogen', '14'),
        ('gemini-4-neon', '14'),
        ('gemini-helium', '14'),
        ('gemini-2.5-flash', '35'),
        ('gemini-2.5-pro', '35'),
        ('gemini-2.0-flash', '35'),
        # Grounding is unavailable on Gemini 2.5 Flash Image, so a reported search stays free.
        ('gemini-2.5-flash-image', '0'),
    ],
)
def test_google_gemini_grounding_web_search_price(model_ref: str, rate: str) -> None:
    price = calc_price(
        Usage(web_searches=2), model_ref=model_ref, provider_id='google', genai_request_timestamp=PRICES_AS_OF
    )

    assert price.total_price == Decimal(rate) * 2 / THOUSAND


@pytest.mark.parametrize('model_ref', ['gemini-3-pro-preview', 'gemini-3-flash-preview', 'gemini-3-pro-image-preview'])
@pytest.mark.parametrize(
    ('timestamp', 'rate'),
    [(datetime(2026, 1, 4, 23, 59), '0'), (datetime(2026, 1, 5), '14')],
)
def test_google_gemini_3_grounding_billed_from_2026_01_05(model_ref: str, timestamp: datetime, rate: str) -> None:
    """Gemini 3 grounding billing started 2026-01-05; earlier searches on the first previews stay free."""
    price = calc_price(
        Usage(web_searches=2), model_ref=model_ref, provider_id='google', genai_request_timestamp=timestamp
    )

    assert price.total_price == Decimal(rate) * 2 / THOUSAND


@pytest.mark.parametrize(
    ('model_ref', 'hourly_rate', 'usage', 'billed_seconds'),
    [
        ('whisper-large-v3', Decimal('0.111'), Usage(), Decimal(0)),
        ('whisper-large-v3', Decimal('0.111'), Usage(audio_seconds=Decimal(1)), Decimal(10)),
        (
            'whisper-large-v3',
            Decimal('0.111'),
            Usage(audio_seconds=Decimal(0), input_audio_seconds=Decimal(5)),
            Decimal(10),
        ),
        ('whisper-large-v3-turbo', Decimal('0.04'), Usage(input_audio_seconds=Decimal(1)), Decimal(10)),
        (
            'whisper-large-v3',
            Decimal('0.111'),
            Usage(audio_seconds=Decimal(10), input_audio_seconds=Decimal(10)),
            Decimal(10),
        ),
        (
            'whisper-large-v3-turbo',
            Decimal('0.04'),
            Usage(audio_seconds=Decimal(11), input_audio_seconds=Decimal(11)),
            Decimal(11),
        ),
    ],
)
def test_groq_transcription_duration_prices(
    model_ref: str,
    hourly_rate: Decimal,
    usage: Usage,
    billed_seconds: Decimal,
) -> None:
    original_usage = copy(usage)
    price = calc_price(usage, model_ref=model_ref, provider_id='groq', genai_request_timestamp=datetime(2026, 10, 17))
    expected_price = hourly_rate * billed_seconds / Decimal(3_600)

    assert price.input_price == expected_price
    assert price.output_price == 0
    assert price.total_price == expected_price
    assert usage == original_usage


@pytest.mark.parametrize(
    ('model_ref', 'expected_price'),
    [('openai/gpt-oss-safeguard-20b', '0.375'), ('openai/gpt-oss-120b', '0.75')],
)
def test_groq_gpt_oss_safeguard_20b_has_its_own_price(model_ref: str, expected_price: str) -> None:
    """Safeguard 20B was matched by the 120B record and billed at double its price."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref,
        provider_id='groq',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == model_ref
    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'seconds', 'expected_price'),
    [
        ('openai', 'gpt-transcribe', Decimal('0.5'), Decimal('0.0000375')),
        ('openai', 'whisper-1', Decimal(30), Decimal('0.003')),
        ('mistral', 'voxtral-mini-2602', Decimal(60), Decimal('0.003')),
    ],
)
def test_transcription_duration_prices(
    provider_id: str,
    model_ref: str,
    seconds: Decimal,
    expected_price: Decimal,
) -> None:
    price = calc_price(
        Usage(audio_seconds=seconds, input_audio_seconds=seconds),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.input_price == expected_price
    assert price.output_price == 0
    assert price.total_price == expected_price


def test_openai_transcription_model_ids_fail_closed() -> None:
    price = calc_price(
        Usage(input_tokens=1, input_audio_tokens=1),
        model_ref='gpt-4o-transcribe-diarize',
        provider_id='openai',
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == 'gpt-4o-transcribe'
    with pytest.raises(LookupError, match="model_ref='gpt-transcribe-diarize'"):
        calc_price(
            Usage(), model_ref='gpt-transcribe-diarize', provider_id='openai', genai_request_timestamp=PRICES_AS_OF
        )


@pytest.mark.parametrize(
    ('model_ref', 'text_rate', 'image_rate'),
    [
        ('gemini-2.5-flash-image', '2.5', '30'),
        ('gemini-3-pro-image', '12', '120'),
        ('gemini-3-pro-image-preview', '12', '120'),
        ('gemini-3.1-flash-image', '3', '60'),
        ('gemini-3.1-flash-image-preview', '3', '60'),
    ],
)
def test_google_image_models_price_unclassified_output_as_text(
    model_ref: str,
    text_rate: str,
    image_rate: str,
) -> None:
    usage = Usage(
        output_tokens=2_309,
        output_image_tokens=1_120,
        output_reasoning_tokens=529,
    )

    price = calc_price(usage, model_ref=model_ref, provider_id='google', genai_request_timestamp=PRICES_AS_OF)

    expected_output = mtok(text_rate, 1_189) + mtok(image_rate, 1_120)
    assert price.output_price == expected_output
    assert price.total_price == expected_output


def test_openai_image_model_prices_overlapping_input_modalities_and_cache() -> None:
    usage = Usage(
        input_tokens=1_000,
        output_tokens=600,
        cache_read_tokens=200,
        input_image_tokens=300,
        output_image_tokens=500,
        cache_image_read_tokens=50,
    )

    price = calc_price(usage, model_ref='gpt-image-1.5', provider_id='openai', genai_request_timestamp=PRICES_AS_OF)

    expected_input = mtok('5', 550) + mtok('8', 250) + mtok('1.25', 150) + mtok('2', 50)
    expected_output = mtok('10', 100) + mtok('32', 500)
    assert price.input_price == expected_input
    assert price.output_price == expected_output
    assert price.total_price == expected_input + expected_output


def test_openai_realtime_prices_image_and_cached_image_input() -> None:
    usage = Usage(
        input_tokens=1_000,
        output_tokens=500,
        cache_read_tokens=400,
        input_audio_tokens=250,
        output_audio_tokens=300,
        input_image_tokens=150,
        cache_audio_read_tokens=100,
        cache_image_read_tokens=50,
    )

    price = calc_price(usage, model_ref='gpt-realtime-2.1', provider_id='openai', genai_request_timestamp=PRICES_AS_OF)

    expected_input = (
        mtok('4', 350) + mtok('32', 150) + mtok('5', 100) + mtok('0.4', 250) + mtok('0.4', 100) + mtok('0.5', 50)
    )
    expected_output = mtok('24', 200) + mtok('64', 300)
    assert price.input_price == expected_input
    assert price.output_price == expected_output
    assert price.total_price == expected_input + expected_output


@pytest.mark.parametrize(
    ('model_ref', 'usage', 'expected_input', 'expected_output'),
    [
        (
            'gemini-3.1-flash-lite-image',
            Usage(input_tokens=1_000, output_tokens=2_000, output_image_tokens=1_000),
            mtok('0.25', 1_000),
            mtok('1.5', 1_000) + mtok('30', 1_000),
        ),
        (
            'gemini-3.1-flash-live-preview',
            Usage(
                input_tokens=1_000,
                output_tokens=500,
                input_audio_tokens=200,
                output_audio_tokens=300,
                input_image_tokens=100,
                input_video_tokens=100,
            ),
            mtok('0.75', 600) + mtok('3', 200) + mtok('1', 100) + mtok('1', 100),
            mtok('4.5', 200) + mtok('12', 300),
        ),
        (
            'gemini-3.8-live',
            Usage(
                input_tokens=1_000,
                output_tokens=500,
                input_audio_tokens=200,
                output_audio_tokens=300,
                input_image_tokens=100,
                input_video_tokens=100,
            ),
            mtok('0.75', 600) + mtok('3', 200) + mtok('1', 100) + mtok('1', 100),
            mtok('4.5', 200) + mtok('12', 300),
        ),
        (
            'gemini-4-live',
            Usage(
                input_tokens=1_000,
                output_tokens=500,
                input_audio_tokens=200,
                output_audio_tokens=300,
                input_image_tokens=100,
                input_video_tokens=100,
            ),
            mtok('0.75', 600) + mtok('3', 200) + mtok('1', 100) + mtok('1', 100),
            mtok('4.5', 200) + mtok('12', 300),
        ),
        (
            'gemini-3.8-live-extended-thinking',
            Usage(
                input_tokens=1_000,
                output_tokens=500,
                input_audio_tokens=200,
                output_audio_tokens=300,
                input_image_tokens=100,
                input_video_tokens=100,
            ),
            mtok('0.75', 600) + mtok('3', 200) + mtok('1', 100) + mtok('1', 100),
            mtok('4.5', 200) + mtok('12', 300),
        ),
        (
            'gemini-embedding-2',
            Usage(
                input_tokens=1_000,
                input_audio_tokens=200,
                input_image_tokens=100,
                input_video_tokens=100,
            ),
            mtok('0.2', 600) + mtok('6.5', 200) + mtok('0.45', 100) + mtok('12', 100),
            Decimal('0'),
        ),
        (
            'gemini-omni-flash-preview',
            Usage(input_tokens=1_000, output_tokens=500, output_video_tokens=300),
            mtok('1.5', 1_000),
            mtok('9', 200) + mtok('17.5', 300),
        ),
    ],
)
def test_new_google_multimodal_model_prices(
    model_ref: str,
    usage: Usage,
    expected_input: Decimal,
    expected_output: Decimal,
) -> None:
    price = calc_price(usage, model_ref=model_ref, provider_id='google', genai_request_timestamp=PRICES_AS_OF)

    assert price.input_price == expected_input
    assert price.output_price == expected_output
    assert price.total_price == expected_input + expected_output


def test_model_price_decomposition_matches_current_text_cache_pricing() -> None:
    price = ModelPrice(
        input_mtok=Decimal('2'),
        cache_write_mtok=Decimal('0.5'),
        cache_read_mtok=Decimal('0.25'),
        output_mtok=Decimal('10'),
    ).calc_price(Usage(input_tokens=1_000, cache_write_tokens=20, cache_read_tokens=30, output_tokens=100))

    expected_input = mtok('2', 950) + mtok('0.5', 20) + mtok('0.25', 30)
    expected_output = mtok('10', 100)
    assert price == {
        'input_price': expected_input,
        'output_price': expected_output,
        'total_price': expected_input + expected_output,
    }


def test_anthropic_prices_one_hour_cache_writes_at_the_ttl_rate() -> None:
    price = calc_price(
        Usage(
            input_tokens=300_000,
            cache_write_tokens=200_000,
            cache_write_5m_tokens=100_000,
            cache_write_1h_tokens=100_000,
        ),
        model_ref='claude-sonnet-4-5',
        provider_id='anthropic',
        genai_request_timestamp=PRICES_AS_OF,
    )

    expected_input = mtok('6', 100_000) + mtok('7.5', 100_000) + mtok('12', 100_000)
    assert price.input_price == expected_input
    assert price.output_price == Decimal(0)
    assert price.total_price == expected_input


def test_model_info_uses_first_conditional_price_when_none_are_active() -> None:
    model = ModelInfo(
        id='future-model',
        match=ClauseEquals('future-model'),
        prices=[
            ConditionalPrice(
                constraint=StartDateConstraint(start_date=date(2030, 1, 1)),
                prices=ModelPrice(input_mtok=Decimal('1')),
            ),
            ConditionalPrice(
                constraint=StartDateConstraint(start_date=date(2031, 1, 1)),
                prices=ModelPrice(input_mtok=Decimal('2')),
            ),
        ],
    )

    assert model.get_prices(datetime(2029, 1, 1)).input_mtok == Decimal('1')


@pytest.mark.parametrize(
    'model_price,usage,message',
    [
        # Impossible usage is rejected by the registry's leaf decomposition (a descendant usage key
        # exceeding its ancestor yields a negative leaf value). Prices carry full ancestor coverage so
        # validation reaches the usage check rather than failing earlier on missing ancestor prices.
        (
            ModelPrice(
                input_mtok=Decimal('1'),
                cache_read_mtok=Decimal('2'),
                input_audio_mtok=Decimal('3'),
                cache_audio_read_mtok=Decimal('4'),
            ),
            Usage(input_tokens=10, cache_read_tokens=5, input_audio_tokens=1, cache_audio_read_tokens=2),
            r'cache_audio_read_tokens \(2\) cannot exceed input_audio_tokens \(1\)',
        ),
        (
            ModelPrice(
                input_mtok=Decimal('1'),
                cache_read_mtok=Decimal('2'),
                input_audio_mtok=Decimal('3'),
                cache_audio_read_mtok=Decimal('4'),
            ),
            Usage(input_tokens=10, cache_read_tokens=1, input_audio_tokens=5, cache_audio_read_tokens=2),
            r'cache_audio_read_tokens \(2\) cannot exceed cache_read_tokens \(1\)',
        ),
        (
            ModelPrice(input_mtok=Decimal('1'), cache_write_mtok=Decimal('1')),
            Usage(input_tokens=1, cache_write_tokens=2),
            r'cache_write_tokens \(2\) cannot exceed input_tokens \(1\)',
        ),
        (
            ModelPrice(output_mtok=Decimal('1'), output_audio_mtok=Decimal('1')),
            Usage(output_tokens=1, output_audio_tokens=2),
            r'output_audio_tokens \(2\) cannot exceed output_tokens \(1\)',
        ),
    ],
)
def test_model_price_rejects_impossible_overlapping_usage(model_price: ModelPrice, usage: Usage, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        model_price.calc_price(usage)


def test_standard_price_parity_handles_simple_input_output_tokens() -> None:
    price = ModelPrice(input_mtok=Decimal('1.25'), output_mtok=Decimal('3')).calc_price(
        Usage(input_tokens=2_000, output_tokens=500)
    )

    expected_input = mtok('1.25', 2_000)
    expected_output = mtok('3', 500)
    assert price == {
        'input_price': expected_input,
        'output_price': expected_output,
        'total_price': expected_input + expected_output,
    }


def test_standard_price_parity_handles_cache_read_write_tokens() -> None:
    price = ModelPrice(
        input_mtok=Decimal('2'),
        cache_write_mtok=Decimal('0.5'),
        cache_read_mtok=Decimal('0.25'),
    ).calc_price(Usage(input_tokens=1_000, cache_write_tokens=200, cache_read_tokens=300))

    expected_input = mtok('2', 500) + mtok('0.5', 200) + mtok('0.25', 300)
    assert price == {
        'input_price': expected_input,
        'output_price': Decimal('0'),
        'total_price': expected_input,
    }


def test_model_price_decomposition_handles_audio_cache_overlap() -> None:
    price = ModelPrice(
        input_mtok=Decimal('1'),
        cache_read_mtok=Decimal('2'),
        input_audio_mtok=Decimal('3'),
        cache_audio_read_mtok=Decimal('4'),
    ).calc_price(
        Usage(
            input_tokens=1_000,
            cache_read_tokens=400,
            input_audio_tokens=300,
            cache_audio_read_tokens=100,
        )
    )

    expected_input = mtok('1', 400) + mtok('2', 300) + mtok('3', 200) + mtok('4', 100)
    assert price == {
        'input_price': expected_input,
        'output_price': Decimal('0'),
        'total_price': expected_input,
    }


def test_model_price_decomposition_handles_fractional_usage() -> None:
    price = ModelPrice(input_mtok=Decimal('1'), cache_read_mtok=Decimal('2')).calc_price(
        Usage(input_tokens=0.3, cache_read_tokens=0.1)
    )

    assert price == {
        'input_price': Decimal('0.0000004'),
        'output_price': Decimal('0'),
        'total_price': Decimal('0.0000004'),
    }


def test_overlap_price_parity_handles_cached_audio_overlap() -> None:
    price = ModelPrice(
        input_mtok=Decimal('1'),
        cache_read_mtok=Decimal('0.25'),
        input_audio_mtok=Decimal('2'),
        cache_audio_read_mtok=Decimal('0.5'),
    ).calc_price(
        Usage(
            input_tokens=1_000,
            cache_read_tokens=400,
            input_audio_tokens=300,
            cache_audio_read_tokens=100,
        )
    )

    expected_input = mtok('1', 400) + mtok('0.25', 300) + mtok('2', 200) + mtok('0.5', 100)
    assert price == {
        'input_price': expected_input,
        'output_price': Decimal('0'),
        'total_price': expected_input,
    }


def test_model_price_decomposition_handles_output_audio() -> None:
    price = ModelPrice(output_mtok=Decimal('5'), output_audio_mtok=Decimal('10')).calc_price(
        Usage(output_tokens=700, output_audio_tokens=200)
    )

    expected_output = mtok('5', 500) + mtok('10', 200)
    assert price == {
        'input_price': Decimal('0'),
        'output_price': expected_output,
        'total_price': expected_output,
    }


def test_overlap_price_parity_handles_output_audio() -> None:
    price = ModelPrice(output_mtok=Decimal('5'), output_audio_mtok=Decimal('9')).calc_price(
        Usage(output_tokens=800, output_audio_tokens=300)
    )

    expected_output = mtok('5', 500) + mtok('9', 300)
    assert price == {
        'input_price': Decimal('0'),
        'output_price': expected_output,
        'total_price': expected_output,
    }


def test_model_price_prices_requests_only_in_total() -> None:
    price = ModelPrice(requests_kcount=Decimal('12')).calc_price(Usage(input_tokens=1_000))

    expected_total = Decimal('12') / THOUSAND
    assert price == {
        'input_price': Decimal('0'),
        'output_price': Decimal('0'),
        'total_price': expected_total,
    }


def test_model_price_prices_reported_web_searches_only_in_total() -> None:
    price = ModelPrice(web_searches_kcount=Decimal('10')).calc_price(Usage(web_searches=2))

    assert price == {
        'input_price': Decimal('0'),
        'output_price': Decimal('0'),
        'total_price': Decimal('0.02'),
    }


def test_request_price_regression_counts_one_request_per_price_calculation() -> None:
    price = ModelPrice(requests_kcount=Decimal('12')).calc_price(Usage(input_tokens=1_000, output_tokens=500))

    expected_total = Decimal('12') / THOUSAND
    assert price == {
        'input_price': Decimal('0'),
        'output_price': Decimal('0'),
        'total_price': expected_total,
    }


def test_request_price_regression_contributes_only_to_total_price() -> None:
    price = ModelPrice(input_mtok=Decimal('1'), requests_kcount=Decimal('12')).calc_price(Usage(input_tokens=1_000))

    expected_input = mtok('1', 1_000)
    expected_request = Decimal('12') / THOUSAND
    assert price == {
        'input_price': expected_input,
        'output_price': Decimal('0'),
        'total_price': expected_input + expected_request,
    }


def test_model_price_charges_unpriced_descendants_through_parent() -> None:
    price = ModelPrice(input_mtok=Decimal('5'), output_mtok=Decimal('10')).calc_price(
        Usage(input_tokens=700, input_audio_tokens=200, output_tokens=70, output_audio_tokens=20)
    )

    expected_input = mtok('5', 700)
    expected_output = mtok('10', 70)
    assert price == {
        'input_price': expected_input,
        'output_price': expected_output,
        'total_price': expected_input + expected_output,
    }


def test_cache_audio_read_without_specific_price_requires_join_price() -> None:
    with pytest.raises(
        ValueError,
        match='Missing join price for cache_read_tokens and input_audio_tokens: cache_audio_read_tokens',
    ):
        ModelPrice(
            input_mtok=Decimal('1'),
            cache_read_mtok=Decimal('2'),
            input_audio_mtok=Decimal('3'),
        ).calc_price(
            Usage(
                input_tokens=1_000,
                cache_read_tokens=400,
                input_audio_tokens=300,
                cache_audio_read_tokens=100,
            )
        )


def test_pricing_rejects_missing_join_usage_when_join_is_priced() -> None:
    price = ModelPrice(
        input_mtok=Decimal('1'),
        cache_read_mtok=Decimal('2'),
        input_audio_mtok=Decimal('3'),
        cache_audio_read_mtok=Decimal('4'),
    )

    with pytest.raises(ValueError, match='Missing usage for cache_audio_read_tokens'):
        price.calc_price(Usage(input_tokens=1_000, cache_read_tokens=400, input_audio_tokens=300))


def test_tiered_price_regression_uses_provided_input_token_threshold() -> None:
    price = ModelPrice(
        output_mtok=TieredPrices(base=Decimal('1'), tiers=[Tier(start=100_000, price=Decimal('2'))])
    ).calc_price(Usage(input_tokens=100_000, input_audio_tokens=200_000, output_tokens=10_000))

    expected_output = mtok('1', 10_000)
    assert price == {
        'input_price': Decimal('0'),
        'output_price': expected_output,
        'total_price': expected_output,
    }


@pytest.mark.parametrize(
    ('provider_id', 'fable_5_ref', 'fable_5_1_ref'),
    [
        ('anthropic', 'claude-fable-5', 'claude-fable-5-1'),
        ('anthropic', 'claude-fable-5-20260901', 'claude-fable-5-1-20260901'),
        ('google', 'claude-fable-5', 'claude-fable-5-1'),
        ('google', 'claude-fable-5@20260901', 'claude-fable-5-1@20260901'),
        ('aws', 'global.anthropic.claude-fable-5-v1:0', 'global.anthropic.claude-fable-5-1-v1:0'),
        ('aws', 'us.anthropic.claude-fable-5-v1:0', 'us.anthropic.claude-fable-5-1-v1:0'),
        ('openrouter', 'anthropic/claude-fable-5', 'anthropic/claude-fable-5.1'),
    ],
)
def test_claude_fable_5_1_does_not_use_fable_5_prices(provider_id: str, fable_5_ref: str, fable_5_1_ref: str) -> None:
    """Fable 5.1 caches reads at 0.025x base input; Fable 5 at the usual 0.1x.

    The Fable 5 records match by prefix, so a loose clause silently prices Fable 5.1 cache
    reads 4x too high instead of failing.
    """
    usage = Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000)

    fable_5 = calc_price(
        usage, model_ref=fable_5_ref, provider_id=provider_id, genai_request_timestamp=datetime(2026, 10, 17)
    )
    fable_5_1 = calc_price(
        usage, model_ref=fable_5_1_ref, provider_id=provider_id, genai_request_timestamp=datetime(2026, 10, 17)
    )

    assert fable_5.model.id != fable_5_1.model.id
    assert fable_5_1.total_price == fable_5.total_price / 4


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'cache_read_mtok'),
    [
        ('anthropic', 'claude-fable-5-1', '0.25'),
        ('anthropic', 'claude-fable-5-1-20260901', '0.25'),
        ('google', 'claude-fable-5-1', '0.25'),
        ('google', 'claude-fable-5-1@20260901', '0.25'),
        ('aws', 'global.anthropic.claude-fable-5-1-v1:0', '0.25'),
        ('aws', 'us.anthropic.claude-fable-5-1-v1:0', '0.275'),
        ('openrouter', 'anthropic/claude-fable-5.1', '0.25'),
    ],
)
def test_claude_fable_5_1_cache_read_rate(provider_id: str, model_ref: str, cache_read_mtok: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.total_price == Decimal(cache_read_mtok)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'expected'),
    [
        ('anthropic', 'claude-fable-5-2', 'claude-fable-5-2', '48.2'),
        ('anthropic', 'claude-fable-5-2-20261109', 'claude-fable-5-2', '48.2'),
        ('anthropic', 'claude-mythos-5-2', 'claude-mythos-5-2', '48.2'),
        ('anthropic', 'claude-mythos-5-2-20261109', 'claude-mythos-5-2', '48.2'),
        ('google', 'claude-fable-5-2', 'claude-fable-5-2', '48.2'),
        ('google', 'claude-fable-5-2@20261109', 'claude-fable-5-2', '48.2'),
        ('google', 'publishers/anthropic/models/claude-fable-5-2', 'claude-fable-5-2', '48.2'),
        # No Vertex AI entry: google falls back to the anthropic record.
        ('google', 'claude-mythos-5-2', 'claude-mythos-5-2', '48.2'),
        ('aws', 'global.anthropic.claude-fable-5-2', 'global.anthropic.claude-fable-5-2', '48.2'),
        ('aws', 'global.anthropic.claude-mythos-5-2', 'global.anthropic.claude-mythos-5-2', '48.2'),
        ('aws', 'anthropic.claude-fable-5-2', 'regional.anthropic.claude-fable-5-2', '53.02'),
        ('aws', 'us.anthropic.claude-fable-5-2', 'regional.anthropic.claude-fable-5-2', '53.02'),
        ('aws', 'eu.anthropic.claude-fable-5-2', 'regional.anthropic.claude-fable-5-2', '53.02'),
        ('aws', 'anthropic.claude-mythos-5-2', 'regional.anthropic.claude-mythos-5-2', '53.02'),
        ('aws', 'us.anthropic.claude-mythos-5-2', 'regional.anthropic.claude-mythos-5-2', '53.02'),
        ('aws', 'eu.anthropic.claude-mythos-5-2', 'regional.anthropic.claude-mythos-5-2', '53.02'),
    ],
)
def test_claude_5_2_prices(provider_id: str, model_ref: str, model_id: str, expected: str) -> None:
    """$8 input, $0.20 cache read (0.025x) and $40 output per MTok; Bedrock regional endpoints add 10%.

    The 5.2 records must not fall back to Fable 5.1's $10 / $0.25 / $50 rates.
    """
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 11, 9),
    )

    assert price.model.id == model_id
    assert price.total_price == Decimal(expected)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref'),
    [('anthropic', 'claude-fable-5-2'), ('anthropic', 'claude-mythos-5-2'), ('google', 'claude-fable-5-2')],
)
@pytest.mark.parametrize(('processing', 'expected'), [(None, '48.22'), ('batch', '24.12')])
def test_claude_5_2_batch_and_web_search(
    provider_id: str, model_ref: str, processing: str | None, expected: str
) -> None:
    """Batch is 50% of standard, cache rates included; web search stays at $10 per 1,000 searches."""
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000, web_searches=2),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 11, 9),
        price_context={'processing': processing} if processing else None,
    )

    assert price.total_price == Decimal(expected)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'day', 'expected_standard', 'expected_fast'),
    [
        # Each fast rate applies from the model's launch day.
        ('anthropic', 'claude-fable-5-2', date(2026, 11, 9), '114.22', '228.42'),
        ('anthropic', 'claude-mythos-5-2', date(2026, 11, 9), '114.22', '228.42'),
        ('anthropic', 'claude-opus-5-6', date(2026, 12, 21), '57.22', '114.42'),
        ('google', 'claude-opus-5-6', date(2026, 12, 21), '57.22', '114.42'),
        ('anthropic', 'claude-opus-5-5', date(2026, 9, 22), '57.22', '114.42'),
        ('anthropic', 'claude-opus-5', date(2026, 7, 24), '71.77', '143.52'),
        ('anthropic', 'claude-opus-4-8', date(2026, 5, 28), '71.77', '143.52'),
        # The Vertex AI Fable 5.2 entry has no fast mode rate.
        ('google', 'claude-fable-5-2', date(2026, 11, 9), '114.22', '114.22'),
    ],
)
def test_claude_fast_mode(
    provider_id: str, model_ref: str, day: date, expected_standard: str, expected_fast: str
) -> None:
    """Fast mode doubles input and output, and the cache multipliers apply to the fast rates.

    Web search stays at $10 per 1,000 searches. `speed: standard` selects the standard rates.
    """
    # 4M uncached input, 3M 5m writes, 2M 1h writes, 1M reads: a distinct count per rate, so swapped rates fail.
    usage = Usage(
        input_tokens=10_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=5_000_000,
        cache_write_1h_tokens=2_000_000,
        output_tokens=500_000,
        web_searches=2,
    )

    def total(speed: str | None) -> Decimal:
        return calc_price(
            usage,
            model_ref=model_ref,
            provider_id=provider_id,
            genai_request_timestamp=datetime(day.year, day.month, day.day, tzinfo=UTC),
            price_context={'speed': speed} if speed else None,
        ).total_price

    assert total(None) == total('standard') == Decimal(expected_standard)
    assert total('fast') == Decimal(expected_fast)


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'expected'),
    [
        ('us.anthropic.claude-fable-5', 'regional.anthropic.claude-fable-5-v1:0', '80.85'),
        ('eu.anthropic.claude-fable-5', 'regional.anthropic.claude-fable-5-v1:0', '80.85'),
        ('au.anthropic.claude-fable-5', 'regional.anthropic.claude-fable-5-v1:0', '80.85'),
        ('us.anthropic.claude-fable-5-v1:0', 'regional.anthropic.claude-fable-5-v1:0', '80.85'),
        ('anthropic.claude-fable-5', 'regional.anthropic.claude-fable-5-v1:0', '80.85'),
        ('global.anthropic.claude-fable-5', 'global.anthropic.claude-fable-5-v1:0', '73.5'),
        ('global.anthropic.claude-fable-5-v1:0', 'global.anthropic.claude-fable-5-v1:0', '73.5'),
        ('us.anthropic.claude-fable-5-1', 'regional.anthropic.claude-fable-5-1-v1:0', '80.025'),
        ('us.anthropic.claude-fable-5-1-v1:0', 'regional.anthropic.claude-fable-5-1-v1:0', '80.025'),
        ('anthropic.claude-fable-5-1', 'regional.anthropic.claude-fable-5-1-v1:0', '80.025'),
        ('global.anthropic.claude-fable-5-1', 'global.anthropic.claude-fable-5-1-v1:0', '72.75'),
        ('global.anthropic.claude-fable-5-1-v1:0', 'global.anthropic.claude-fable-5-1-v1:0', '72.75'),
    ],
)
def test_aws_claude_fable_inference_profile_ids(model_ref: str, model_id: str, expected: str) -> None:
    """Bedrock's Fable inference profile ids carry no `-v1:0` suffix; geographic ones take the regional rate."""
    price = calc_price(
        Usage(
            input_tokens=3_000_000, cache_read_tokens=1_000_000, cache_write_tokens=1_000_000, output_tokens=1_000_000
        ),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == model_id
    assert price.total_price == Decimal(expected)


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'expected'),
    [
        ('in.anthropic.claude-haiku-4-5-20251001-v1:0', 'regional.anthropic.claude-haiku-4-5-20251001-v1:0', '6.6'),
        ('in.anthropic.claude-opus-5', 'regional.anthropic.claude-opus-5', '33'),
        ('in.anthropic.claude-opus-5-v1:0', 'regional.anthropic.claude-opus-5', '33'),
        ('in.anthropic.claude-sonnet-5', 'regional.anthropic.claude-sonnet-5-v1:0', '13.2'),
        ('in.anthropic.claude-sonnet-5-v1:0', 'regional.anthropic.claude-sonnet-5-v1:0', '13.2'),
    ],
)
def test_aws_claude_india_inference_profile_ids(model_ref: str, model_id: str, expected: str) -> None:
    """Bedrock's India (`in.`) inference profiles in ap-south-1 take the regional rate, like the other geographies."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == model_id
    assert price.total_price == Decimal(expected)


def test_openrouter_claude_fable_latest_still_points_at_fable_5() -> None:
    """OpenRouter's family-level alias had not moved to 5.1 when 5.1 was added."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000),
        model_ref='~anthropic/claude-fable-latest',
        provider_id='openrouter',
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.total_price == Decimal('1')


_OPUS_5_5_REFS = [
    ('anthropic', 'claude-opus-5', 'claude-opus-5-5'),
    ('anthropic', 'claude-opus-5-20260901', 'claude-opus-5-5-20260922'),
    ('google', 'claude-opus-5', 'claude-opus-5-5'),
    ('google', 'claude-opus-5@20260901', 'claude-opus-5-5@20260922'),
    ('google', 'publishers/anthropic/models/claude-opus-5', 'publishers/anthropic/models/claude-opus-5-5'),
    ('aws', 'global.anthropic.claude-opus-5', 'global.anthropic.claude-opus-5-5'),
    ('aws', 'global.anthropic.claude-opus-5-v1:0', 'global.anthropic.claude-opus-5-5-v1:0'),
    ('aws', 'us.anthropic.claude-opus-5', 'us.anthropic.claude-opus-5-5'),
    ('aws', 'us.anthropic.claude-opus-5-v1:0', 'us.anthropic.claude-opus-5-5-v1:0'),
    ('aws', 'anthropic.claude-opus-5', 'anthropic.claude-opus-5-5'),
    ('openrouter', 'anthropic/claude-opus-5', 'anthropic/claude-opus-5.5'),
]


@pytest.mark.parametrize(('provider_id', 'opus_5_ref', 'opus_5_5_ref'), _OPUS_5_5_REFS)
def test_claude_opus_5_5_does_not_use_opus_5_prices(provider_id: str, opus_5_ref: str, opus_5_5_ref: str) -> None:
    """Opus 5.5 caches reads at 0.05x of a $4 base input; Opus 5 at 0.1x of $5.

    The Opus 5 records matched by prefix, so `claude-opus-5-5` silently resolved to Opus 5 and
    was priced 2.5x too high on cache reads (and 1.25x on everything else) instead of failing.
    """
    usage = Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000)

    opus_5 = calc_price(usage, model_ref=opus_5_ref, provider_id=provider_id, genai_request_timestamp=PRICES_AS_OF)
    opus_5_5 = calc_price(usage, model_ref=opus_5_5_ref, provider_id=provider_id, genai_request_timestamp=PRICES_AS_OF)

    assert opus_5.model.id != opus_5_5.model.id
    assert opus_5_5.total_price * Decimal('2.5') == opus_5.total_price


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'expected_price'),
    [
        ('anthropic', 'claude-opus-5-5', '24.2'),
        ('google', 'claude-opus-5-5', '24.2'),
        ('aws', 'global.anthropic.claude-opus-5-5', '24.2'),
        ('aws', 'us.anthropic.claude-opus-5-5', '26.62'),
        ('aws', 'eu.anthropic.claude-opus-5-5', '26.62'),
        ('aws', 'au.anthropic.claude-opus-5-5', '26.62'),
        ('aws', 'jp.anthropic.claude-opus-5-5', '26.62'),
        ('aws', 'anthropic.claude-opus-5-5', '26.62'),
        ('openrouter', 'anthropic/claude-opus-5.5', '24.2'),
    ],
)
def test_claude_opus_5_5_prices(provider_id: str, model_ref: str, expected_price: str) -> None:
    """$4 input, $0.20 cache read and $20 output per MTok globally; Bedrock regional adds 10%."""
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'expected_price'),
    [
        ('anthropic', 'claude-opus-5-6', 'claude-opus-5-6', '24.2'),
        ('anthropic', 'claude-opus-5-6-20261221', 'claude-opus-5-6', '24.2'),
        ('google', 'claude-opus-5-6', 'claude-opus-5-6', '24.2'),
        ('google', 'publishers/anthropic/models/claude-opus-5-6', 'claude-opus-5-6', '24.2'),
        ('aws', 'global.anthropic.claude-opus-5-6', 'global.anthropic.claude-opus-5-6', '24.2'),
        ('aws', 'us.anthropic.claude-opus-5-6', 'regional.anthropic.claude-opus-5-6', '26.62'),
        ('aws', 'anthropic.claude-opus-5-6', 'regional.anthropic.claude-opus-5-6', '26.62'),
        ('openrouter', 'anthropic/claude-opus-5.6', 'anthropic/claude-opus-5.6', '24.2'),
        ('openrouter', 'anthropic/claude-opus-5.6-20261221', 'anthropic/claude-opus-5.6', '24.2'),
        ('anthropic', 'claude-sonnet-5-6', 'claude-sonnet-5-6', '12.1'),
        ('google', 'claude-sonnet-5-6', 'claude-sonnet-5-6', '12.1'),
        ('aws', 'global.anthropic.claude-sonnet-5-6', 'global.anthropic.claude-sonnet-5-6', '12.1'),
        ('aws', 'eu.anthropic.claude-sonnet-5-6-v1:0', 'regional.anthropic.claude-sonnet-5-6', '13.31'),
        ('aws', 'apac.anthropic.claude-sonnet-5-6', 'regional.anthropic.claude-sonnet-5-6', '13.31'),
        ('aws', 'in.anthropic.claude-sonnet-5-6', 'regional.anthropic.claude-sonnet-5-6', '13.31'),
        ('aws', 'in.anthropic.claude-sonnet-5-6-v1:0', 'regional.anthropic.claude-sonnet-5-6', '13.31'),
        ('openrouter', 'anthropic/claude-sonnet-5.6', 'anthropic/claude-sonnet-5.6', '12.1'),
    ],
)
def test_claude_5_6_prices(provider_id: str, model_ref: str, model_id: str, expected_price: str) -> None:
    """Opus 5.6 and Sonnet 5.6 keep their 5.5 rates under their own ids; Bedrock regional adds 10%."""
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == model_id
    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('model_ref', 'expected_price'),
    [('claude-opus-5-6', '12.1'), ('claude-sonnet-5-6', '6.05')],
)
def test_claude_5_6_batch_prices(model_ref: str, expected_price: str) -> None:
    """The Batch API halves every Opus 5.6 and Sonnet 5.6 rate."""
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='anthropic',
        genai_request_timestamp=PRICES_AS_OF,
        price_context={'processing': 'batch'},
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'processing', 'expected_price'),
    [
        ('google', 'claude-opus-5-6', None, '57.22'),
        ('google', 'claude-opus-5-6', 'batch', '28.62'),
        ('google', 'claude-sonnet-5-6', None, '28.62'),
        ('google', 'claude-sonnet-5-6', 'batch', '14.32'),
        ('openrouter', 'anthropic/claude-opus-5.6', None, '57.22'),
        ('openrouter', 'anthropic/claude-sonnet-5.6', None, '28.62'),
    ],
)
def test_claude_5_6_cache_writes_batch_and_web_search(
    provider_id: str, model_ref: str, processing: str | None, expected_price: str
) -> None:
    """Batch is 50% of standard, cache rates included; web search stays at $10 per 1,000 searches."""
    # 4M uncached input, 3M 5m writes, 2M 1h writes, 1M reads: a distinct count per rate, so swapped rates fail.
    price = calc_price(
        Usage(
            input_tokens=10_000_000,
            cache_read_tokens=1_000_000,
            cache_write_tokens=5_000_000,
            cache_write_1h_tokens=2_000_000,
            output_tokens=500_000,
            web_searches=2,
        ),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=PRICES_AS_OF,
        price_context={'processing': processing} if processing else None,
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id'),
    [
        ('anthropic', 'claude-opus-5-20260901', 'claude-opus-5'),
        ('anthropic', 'claude-opus-5@20260901', 'claude-opus-5'),
        ('anthropic', 'claude-opus-5-2026-09-01', 'claude-opus-5'),
        ('anthropic', 'claude-opus-5-latest', 'claude-opus-5'),
        ('google', 'claude-opus-5@20260901', 'claude-opus-5'),
        ('aws', 'global.anthropic.claude-opus-5-v1:0', 'global.anthropic.claude-opus-5'),
        ('aws', 'us.anthropic.claude-opus-5-v1:0', 'regional.anthropic.claude-opus-5'),
    ],
)
def test_tightened_claude_opus_5_matchers_keep_existing_forms(provider_id: str, model_ref: str, model_id: str) -> None:
    """The Opus 5 clauses were tightened to stop at Opus 5; its dated and `-v1:0` forms must still resolve."""
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == model_id


@pytest.mark.parametrize(
    ('timestamp', 'expected_price'),
    [(datetime(2026, 9, 21, 23, 59), '25.5'), (datetime(2026, 9, 22), '20.2')],
)
def test_openrouter_claude_opus_latest_moves_to_opus_5_5(timestamp: datetime, expected_price: str) -> None:
    """OpenRouter's family-level alias moved to Opus 5.5 on release; earlier requests keep the Opus 5 rate."""
    price = calc_price(
        Usage(input_tokens=1_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='~anthropic/claude-opus-latest',
        provider_id='openrouter',
        genai_request_timestamp=timestamp,
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('timestamp', 'expected_price'),
    [(datetime(2026, 3, 12, 23, 59), '47.5'), (datetime(2026, 3, 13), '30')],
)
def test_vertex_claude_opus_4_6_drops_long_context_premium(timestamp: datetime, expected_price: str) -> None:
    """Vertex AI dropped the >200K premium for Opus 4.6 on 2026-03-13, as Anthropic did."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='claude-opus-4-6',
        provider_id='google',
        genai_request_timestamp=timestamp,
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'expected_price'),
    [
        ('anthropic', 'claude-sonnet-5-5', 'claude-sonnet-5-5', '12.1'),
        ('anthropic', 'claude-sonnet-5-5-20260928', 'claude-sonnet-5-5', '12.1'),
        ('google', 'claude-sonnet-5-5', 'claude-sonnet-5-5', '12.1'),
        ('google', 'claude-sonnet-5-5@20260928', 'claude-sonnet-5-5', '12.1'),
        ('google', 'publishers/anthropic/models/claude-sonnet-5-5', 'claude-sonnet-5-5', '12.1'),
        ('aws', 'global.anthropic.claude-sonnet-5-5', 'global.anthropic.claude-sonnet-5-5', '12.1'),
        ('aws', 'global.anthropic.claude-sonnet-5-5-v1:0', 'global.anthropic.claude-sonnet-5-5', '12.1'),
        ('aws', 'us.anthropic.claude-sonnet-5-5', 'regional.anthropic.claude-sonnet-5-5', '13.31'),
        ('aws', 'us.anthropic.claude-sonnet-5-5-v1:0', 'regional.anthropic.claude-sonnet-5-5', '13.31'),
        ('aws', 'ca.anthropic.claude-sonnet-5-5', 'regional.anthropic.claude-sonnet-5-5', '13.31'),
        ('aws', 'ca.anthropic.claude-sonnet-5-5-v1:0', 'regional.anthropic.claude-sonnet-5-5', '13.31'),
        ('aws', 'anthropic.claude-sonnet-5-5', 'regional.anthropic.claude-sonnet-5-5', '13.31'),
        ('openrouter', 'anthropic/claude-sonnet-5.5', 'anthropic/claude-sonnet-5.5', '12.1'),
    ],
)
def test_claude_sonnet_5_5_resolves_to_its_own_model(
    provider_id: str, model_ref: str, model_id: str, expected_price: str
) -> None:
    """Sonnet 5.5 resolves to its own model, and bills cache reads at half Sonnet 5's rate (0.05x input)."""
    price = calc_price(
        Usage(input_tokens=2_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert price.model.id == model_id
    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id'),
    [
        ('anthropic', 'claude-sonnet-5', 'claude-sonnet-5'),
        ('anthropic', 'claude-sonnet-5-20260630', 'claude-sonnet-5'),
        ('google', 'claude-sonnet-5@20260630', 'claude-sonnet-5'),
        ('aws', 'global.anthropic.claude-sonnet-5', 'global.anthropic.claude-sonnet-5-v1:0'),
        ('aws', 'global.anthropic.claude-sonnet-5-v1:0', 'global.anthropic.claude-sonnet-5-v1:0'),
        ('aws', 'us.anthropic.claude-sonnet-5-v1:0', 'regional.anthropic.claude-sonnet-5-v1:0'),
        ('aws', 'anthropic.claude-sonnet-5', 'regional.anthropic.claude-sonnet-5-v1:0'),
    ],
)
def test_tightened_claude_sonnet_5_matchers_keep_existing_forms(
    provider_id: str, model_ref: str, model_id: str
) -> None:
    """The Sonnet 5 clauses were tightened to stop at Sonnet 5; its dated and `-v1:0` forms must still resolve."""
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=PRICES_AS_OF,
    )

    assert price.model.id == model_id


@pytest.mark.parametrize(
    ('timestamp', 'expected_price'),
    [(datetime(2026, 9, 27, 23, 59), '18'), (datetime(2026, 9, 28), '12')],
)
def test_openrouter_claude_sonnet_latest_moves_to_sonnet_5_5(timestamp: datetime, expected_price: str) -> None:
    """OpenRouter's family-level alias resolves to $2/$10 Sonnet 5.5 from the date that was verified."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='~anthropic/claude-sonnet-latest',
        provider_id='openrouter',
        genai_request_timestamp=timestamp,
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('model_ref', 'model_id', 'expected_price'),
    [
        ('amazon.titan-embed-text-v1', 'amazon.titan-embed-text-v1', '0.1'),
        ('amazon.titan-embed-text', 'amazon.titan-embed-text-v1', '0.1'),
        ('us.amazon.titan-embed-text-v1', 'amazon.titan-embed-text-v1', '0.1'),
        ('amazon.titan-embed-text-v2:0', 'amazon.titan-embed-text-v2:0', '0.02'),
        ('amazon.titan-embed-text-v2', 'amazon.titan-embed-text-v2:0', '0.02'),
        ('us.amazon.titan-embed-text-v2:0', 'amazon.titan-embed-text-v2:0', '0.02'),
    ],
)
def test_aws_titan_embed_text_v2_does_not_use_v1_prices(model_ref: str, model_id: str, expected_price: str) -> None:
    price = calc_price(
        Usage(input_tokens=1_000_000),
        model_ref=model_ref,
        provider_id='aws',
        genai_request_timestamp=datetime(2026, 10, 17, tzinfo=UTC),
    )

    assert price.model.id == model_id
    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'model_id', 'base_price', 'long_context_price'),
    [
        ('anthropic', 'claude-haiku-5-5', 'claude-haiku-5-5', '0.06', '0.3000005'),
        ('anthropic', 'claude-haiku-5-5-20261007', 'claude-haiku-5-5', '0.06', '0.3000005'),
        ('google', 'claude-haiku-5-5', 'claude-haiku-5-5', '0.06', '0.3000005'),
        ('google', 'claude-haiku-5-5@20261007', 'claude-haiku-5-5', '0.06', '0.3000005'),
        ('google', 'publishers/anthropic/models/claude-haiku-5-5', 'claude-haiku-5-5', '0.06', '0.3000005'),
        ('aws', 'global.anthropic.claude-haiku-5-5', 'global.anthropic.claude-haiku-5-5', '0.06', '0.3000005'),
        ('aws', 'global.anthropic.claude-haiku-5-5-v1:0', 'global.anthropic.claude-haiku-5-5', '0.06', '0.3000005'),
        ('aws', 'us.anthropic.claude-haiku-5-5', 'regional.anthropic.claude-haiku-5-5', '0.066', '0.33000055'),
        ('aws', 'eu.anthropic.claude-haiku-5-5-v1:0', 'regional.anthropic.claude-haiku-5-5', '0.066', '0.33000055'),
        ('aws', 'ca.anthropic.claude-haiku-5-5', 'regional.anthropic.claude-haiku-5-5', '0.066', '0.33000055'),
        ('aws', 'ca.anthropic.claude-haiku-5-5-v1:0', 'regional.anthropic.claude-haiku-5-5', '0.066', '0.33000055'),
        ('aws', 'anthropic.claude-haiku-5-5', 'regional.anthropic.claude-haiku-5-5', '0.066', '0.33000055'),
        ('openrouter', 'anthropic/claude-haiku-5.5', 'anthropic/claude-haiku-5.5', '0.06', '0.3000005'),
        ('openrouter', 'anthropic/claude-haiku-5.5-20261007', 'anthropic/claude-haiku-5.5', '0.06', '0.3000005'),
        ('openrouter', 'anthropic/claude-haiku-5.5:batch', 'anthropic/claude-haiku-5.5:batch', '0.03', '0.15000025'),
    ],
)
def test_claude_haiku_5_5_prices_by_prompt_length(
    provider_id: str, model_ref: str, model_id: str, base_price: str, long_context_price: str
) -> None:
    """Haiku 5.5 bills every token at 5x once the prompt exceeds 100,000 tokens; exactly 100,000 stays on the base rate and 100,001 does not."""
    base = calc_price(
        Usage(input_tokens=100_000, output_tokens=100_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 10, 17),
    )
    long_context = calc_price(
        Usage(input_tokens=100_001, output_tokens=100_000),
        model_ref=model_ref,
        provider_id=provider_id,
        genai_request_timestamp=datetime(2026, 10, 17),
    )

    assert base.model.id == model_id
    assert base.total_price == Decimal(base_price)
    assert long_context.total_price == Decimal(long_context_price)


@pytest.mark.parametrize(
    ('model_ref', 'base_price', 'long_context_price'),
    [
        ('anthropic/claude-haiku-5.5', '0.02', '0.100001'),
        ('anthropic/claude-haiku-5.5-20261007', '0.02', '0.100001'),
        ('anthropic/claude-haiku-5.5:batch', '0.01', '0.0500005'),
        ('~anthropic/claude-haiku-latest', '0.02', '0.100001'),
    ],
)
def test_openrouter_claude_haiku_5_5_one_hour_cache_writes(
    model_ref: str, base_price: str, long_context_price: str
) -> None:
    for tokens, expected_price in ((100_000, base_price), (100_001, long_context_price)):
        price = calc_price(
            Usage(input_tokens=tokens, cache_write_tokens=tokens, cache_write_1h_tokens=tokens),
            model_ref=model_ref,
            provider_id='openrouter',
            genai_request_timestamp=datetime(2026, 10, 7),
        )

        assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('timestamp', 'expected_price'),
    [(datetime(2026, 10, 6, 23, 59), '6'), (datetime(2026, 10, 7), '3')],
)
def test_openrouter_claude_haiku_latest_moves_to_haiku_5_5(timestamp: datetime, expected_price: str) -> None:
    """OpenRouter's family-level Haiku alias moved from $1/$5 Haiku 4.5 to tiered Haiku 5.5 on its release."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='~anthropic/claude-haiku-latest',
        provider_id='openrouter',
        genai_request_timestamp=timestamp,
    )

    assert price.total_price == Decimal(expected_price)


@pytest.mark.parametrize(
    ('model_ref', 'processing', 'expected_price'),
    [
        ('kimi-k3', None, '40.8'),
        ('kimi-k3', 'batch', '24.48'),
        ('kimi-k3.1-pro', None, '27.2'),
        ('kimi-k3.1-pro', 'batch', '16.32'),
    ],
)
def test_kimi_k3_batch_prices(model_ref: str, processing: str | None, expected_price: str) -> None:
    """Moonshot's Batch API bills 60% of standard, cache writes and hits included."""
    # 4M uncached input, 3M 5m writes, 2M 1h writes, 1M reads: a distinct count per rate, so swapped rates fail.
    price = calc_price(
        Usage(
            input_tokens=10_000_000,
            cache_read_tokens=1_000_000,
            cache_write_tokens=5_000_000,
            cache_write_1h_tokens=2_000_000,
            output_tokens=500_000,
        ),
        model_ref=model_ref,
        provider_id='moonshotai',
        genai_request_timestamp=PRICES_AS_OF,
        price_context={'processing': processing} if processing else None,
    )

    assert price.total_price == Decimal(expected_price)


def test_kimi_k3_batch_before_variant_start() -> None:
    """Batch requests before the batch page's 2026-11-12 update are priced at standard rates."""
    price = calc_price(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000),
        model_ref='kimi-k3',
        provider_id='moonshotai',
        genai_request_timestamp=datetime(2026, 11, 11, tzinfo=UTC),
        price_context={'processing': 'batch'},
    )

    assert price.total_price == Decimal('18')


@pytest.mark.parametrize(
    ('model', 'input_rate', 'output_rate', 'cache_rate'),
    [
        ('claude-haiku-5-5', '0.025', '0.125', '0.0025'),
        ('gpt-6-astra', '10', '50', '1'),
        ('gpt-6-luna', '0.1', '0.5', '0.01'),
        ('gpt-6.1-sol', '2', '10', '0.1'),
        ('gpt-6-sol', '2', '10', '0.2'),
        ('grok-4.6', '2', '6', '0.5'),
        ('grok-4.7', '2', '6', '0.5'),
    ],
)
@pytest.mark.parametrize('input_tokens', [200_000, 200_001])
def test_quicksilver_long_context_prices(
    model: str, input_rate: str, output_rate: str, cache_rate: str, input_tokens: int
) -> None:
    long = input_tokens > 200_000
    input_multiplier = 5 if model == 'claude-haiku-5-5' else 2
    output_multiplier = 5 if model == 'claude-haiku-5-5' else 2 if model.startswith('grok') else Decimal('1.5')
    price = calc_price(
        Usage(input_tokens=input_tokens, cache_read_tokens=50_000, output_tokens=1_000_000),
        model_ref=model,
        provider_id='quicksilverpro',
        genai_request_timestamp=PRICES_AS_OF,
    )
    assert price.input_price == (mtok(input_rate, input_tokens - 50_000) + mtok(cache_rate, 50_000)) * (
        input_multiplier if long else 1
    )
    assert price.output_price == Decimal(output_rate) * (output_multiplier if long else 1)
