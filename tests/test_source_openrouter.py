from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from cassetter.cassette import RawResponse
from inline_snapshot import snapshot

from prices import source_openrouter, source_prices, update
from prices.prices_types import (
    ClauseEquals,
    ClauseOr,
    ConditionalPrice,
    ModelInfo,
    ModelPrice,
    StartDateConstraint,
    Tier,
    TieredPrices,
)
from prices.source_openrouter import (
    OpenRouterEndpoint,
    OpenRouterModel,
    OpenRouterPricing,
    OpenRouterResponse,
    report_unknown_pricing_fields,
)

from .fixtures import ProviderSnapshot, load_entries, load_payload


def keep_endpoint_pricing(response: RawResponse) -> RawResponse:  # pragma: no cover - runs only when recording
    payload = json.loads(response.body or b'')
    if not isinstance(payload['data'], dict):
        return response
    endpoints = [
        {key: endpoint[key] for key in OpenRouterEndpoint.model_fields} for endpoint in payload['data']['endpoints']
    ]
    response.body = json.dumps({'data': {'endpoints': endpoints}}).encode()
    response.headers = {'content-type': ['application/json']}
    return response


@pytest.fixture(scope='module')
def vcr_config() -> dict[str, Any]:
    return {'before_record_response': keep_endpoint_pricing}


# The exact pricing keys OpenRouter added without notice, which `extra='forbid'` turned into 115
# `extra_forbidden` errors and a fully aborted pull (#532).
UNDECLARED_PRICING_FIELDS = {
    'overrides': None,
    'input_cache_write_1h': '0.000006',
    'input_audio_cache': '0.0000005',
    'image_output': '0.03',
    'audio_output': '0.00008',
}


def openrouter_model(
    model_id: str,
    *,
    canonical_slug: str | None = None,
    pricing: OpenRouterPricing | None = None,
) -> OpenRouterModel:
    return OpenRouterModel(
        id=model_id,
        canonical_slug=canonical_slug or model_id,
        name=f'Test: {model_id}',
        created=datetime(2026, 1, 1, tzinfo=UTC),
        description='Test description\n\nMore details',
        context_length=1_000_000,
        pricing=pricing or OpenRouterPricing(prompt=Decimal('0.000001'), completion=Decimal('0.000002')),
        supported_parameters=[],
    )


def pricing_with_extras(extras: dict[str, object]) -> OpenRouterPricing:
    return OpenRouterPricing.model_validate({'prompt': '0.000001', 'completion': '0.000002', **extras})


@pytest.mark.parametrize('model_id', ['google/gemini-3.5-flash', '~anthropic/claude-fable-latest'])
def test_openrouter_provider_model_info_preserves_api_model_id(model_id: str):
    model_info = openrouter_model(model_id).model_info(inc_description=False, strip_provider=False)

    assert model_info.id == model_id
    assert model_info.match == ClauseEquals(equals=model_id)
    assert model_info.description is None


def test_openrouter_provider_model_info_matches_canonical_slug_alias():
    model_info = openrouter_model(
        'moonshotai/kimi-k2.7-code',
        canonical_slug='moonshotai/kimi-k2.7-code-20260612',
    ).model_info(inc_description=False, strip_provider=False)

    assert model_info.id == 'moonshotai/kimi-k2.7-code'
    assert model_info.match == ClauseOr(
        or_=[  # pyright: ignore[reportCallIssue]
            ClauseEquals(equals='moonshotai/kimi-k2.7-code'),
            ClauseEquals(equals='moonshotai/kimi-k2.7-code-20260612'),
        ]
    )
    assert model_info.description is None


@pytest.mark.parametrize(
    ('model_id', 'native_model_id'),
    [
        ('google/gemini-3.5-flash', 'gemini-3.5-flash'),
        ('~anthropic/claude-fable-latest', 'claude-fable-latest'),
    ],
)
def test_native_provider_model_info_uses_native_model_id(model_id: str, native_model_id: str):
    model_info = openrouter_model(model_id).model_info()

    assert model_info.id == native_model_id
    assert model_info.match == ClauseEquals(equals=native_model_id)
    assert model_info.description == 'Test description'


def test_model_info_carries_context_window_only_when_requested():
    """OpenRouter's `context_length` describes their own offering, so it only goes on `openrouter` records."""
    model = openrouter_model('anthropic/claude-opus-5')

    openrouter_record = model.model_info(inc_description=False, strip_provider=False, include_context_window=True)
    native_record = model.model_info()

    assert openrouter_record.context_window == 1_000_000
    assert native_record.context_window is None


def test_model_info_drops_a_zero_context_length():
    """OpenRouter lists some decision models, such as `respan/span-01`, with `context_length` 0."""
    model = openrouter_model('respan/span-01').model_copy(update={'context_length': 0})

    record = model.model_info(inc_description=False, strip_provider=False, include_context_window=True)

    assert record.context_window is None


@pytest.mark.parametrize(
    ('reasoning_per_token', 'expected_reasoning_mtok'),
    [
        (Decimal('0.000003'), Decimal('3')),
        (Decimal('0.000002'), None),
        (None, None),
    ],
)
def test_openrouter_model_price_preserves_only_distinct_reasoning_rate(
    reasoning_per_token: Decimal | None,
    expected_reasoning_mtok: Decimal | None,
):
    price = OpenRouterPricing(
        prompt=Decimal('0.000001'),
        completion=Decimal('0.000002'),
        internal_reasoning=reasoning_per_token,
    ).model_price()

    expected = {'input_mtok': Decimal('1'), 'output_mtok': Decimal('2')}
    if expected_reasoning_mtok is not None:
        expected['output_reasoning_mtok'] = expected_reasoning_mtok
    assert price.model_dump(exclude_none=True) == expected


@pytest.mark.parametrize(
    ('canonical_slug', 'expected_provider_id'),
    [
        ('mistralai/mistral-large', 'mistral'),
        ('microsoft/phi-4', 'azure'),
        ('amazon/nova-pro', 'aws'),
        ('anthropic/claude-opus-5', 'anthropic'),
    ],
)
def test_openrouter_provider_id_applies_vendor_aliases(canonical_slug: str, expected_provider_id: str):
    model = openrouter_model(canonical_slug, canonical_slug=canonical_slug)

    assert model.provider_id() == expected_provider_id


def test_openrouter_provider_name_is_the_segment_before_the_colon():
    assert openrouter_model('anthropic/claude-opus-5').provider_name() == 'Test'


def test_openrouter_pricing_tolerates_unknown_fields():
    """A new OpenRouter pricing dimension must not abort the pull, and must not shift known prices (#532)."""
    baseline = OpenRouterPricing(
        prompt=Decimal('0.000001'),
        completion=Decimal('0.000002'),
        input_cache_read=Decimal('0.0000001'),
    )
    with_extras = OpenRouterPricing.model_validate(
        {
            'prompt': '0.000001',
            'completion': '0.000002',
            'input_cache_read': '0.0000001',
            **UNDECLARED_PRICING_FIELDS,
        }
    )

    assert set(with_extras.model_extra or {}) == set(UNDECLARED_PRICING_FIELDS)
    assert with_extras.model_price() == baseline.model_price()
    assert with_extras.has_negative_price() is False


def test_report_unknown_pricing_fields(capsys: pytest.CaptureFixture[str]):
    models = [
        openrouter_model('a/one', pricing=pricing_with_extras({'image_output': '0.03', 'input_audio_cache': '0.5'})),
        openrouter_model('a/two', pricing=pricing_with_extras({'input_audio_cache': '0.5'})),
        openrouter_model('a/three', pricing=pricing_with_extras({})),
    ]

    assert report_unknown_pricing_fields(models) == snapshot({'image_output': 1, 'input_audio_cache': 2})
    assert capsys.readouterr().out == snapshot("""\
OpenRouter sent pricing fields we ignore:
  input_audio_cache: 2 models
  image_output: 1 models

""")


def test_report_unknown_pricing_fields_silent_when_nothing_unknown(capsys: pytest.CaptureFixture[str]):
    assert report_unknown_pricing_fields([openrouter_model('a/one')]) == {}
    assert capsys.readouterr().out == ''


def test_openrouter_payload_decodes_strictly():
    """The recorded response must decode with nothing dropped — `OpenRouterResponse.data` is not lenient,
    so a shape change upstream surfaces here as a hard failure rather than as missing models."""
    raw_entries = load_entries('openrouter_models.json', 'data')
    response = OpenRouterResponse.model_validate_json(load_payload('openrouter_models.json'))

    assert len(response.data) == len(raw_entries)
    assert [model.id for model in response.data] == snapshot(
        [
            'anthropic/claude-opus-5',
            'google/gemini-3-pro-image',
            '~google/gemini-pro-latest',
            'openai/gpt-audio',
            'perplexity/sonar-deep-research',
            'openrouter/auto-beta',
        ]
    )


def test_openrouter_payload_carries_undeclared_pricing_fields(capsys: pytest.CaptureFixture[str]):
    """Guards the fixture itself: if it stopped containing real undeclared fields,
    `test_openrouter_payload_decodes_strictly` would pass for the wrong reason."""
    response = OpenRouterResponse.model_validate_json(load_payload('openrouter_models.json'))

    counts = report_unknown_pricing_fields(response.data)

    assert counts == snapshot(
        {
            'input_cache_write_1h': 1,
            'image_output': 1,
            'input_audio_cache': 2,
            'overrides': 1,
            'audio_output': 1,
        }
    )
    assert set(counts) == set(UNDECLARED_PRICING_FIELDS)
    assert 'input_audio_cache: 2 models' in capsys.readouterr().out


def test_openrouter_payload_builds_model_info_for_every_priced_model():
    response = OpenRouterResponse.model_validate_json(load_payload('openrouter_models.json'))

    negative = [model.id for model in response.data if model.pricing.has_negative_price()]
    assert negative == snapshot(['openrouter/auto-beta'])

    priced = [model.model_info() for model in response.data if not model.pricing.has_negative_price()]
    assert {info.id: info.prices.input_mtok for info in priced if isinstance(info.prices, ModelPrice)} == snapshot(
        {
            'claude-opus-5': Decimal('5'),
            'gemini-3-pro-image': Decimal('2'),
            'gemini-pro-latest': Decimal('2'),
            'gpt-audio': Decimal('2.5'),
            'sonar-deep-research': Decimal('2'),
        }
    )


class FakeResponse:
    status_code = 200

    def __init__(self, content: bytes) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        pass


class FakeProvider:
    def __init__(self, id: str, matching_models: dict[str, ModelInfo]) -> None:
        self.id = id
        self.matching_models = matching_models

    def find_model(self, model_id: str) -> ModelInfo | None:
        return self.matching_models.get(model_id)


class FakeProviderYaml:
    def __init__(self, provider: FakeProvider, *, existing_model_ids: set[str] | None = None) -> None:
        self.provider = provider
        self.existing_model_ids = existing_model_ids or set()
        self.added: list[ModelInfo] = []
        self.updated: list[tuple[str, ModelInfo]] = []
        self.saved = False

    def update_model(self, model_id: str, model: ModelInfo) -> None:
        if model_id not in self.existing_model_ids:
            raise LookupError(model_id)
        self.updated.append((model_id, model))

    def add_model(self, model: ModelInfo) -> int:
        self.added.append(model)
        return 1

    def save(self) -> None:
        self.saved = True


def orchestration_response() -> OpenRouterResponse:
    response = OpenRouterResponse.model_validate_json(load_payload('openrouter_models.json'))
    claude = next(model for model in response.data if model.id == 'anthropic/claude-opus-5')
    response.data.extend(
        [
            openrouter_model('anthropic/identical', pricing=claude.pricing),
            openrouter_model('anthropic/free', pricing=OpenRouterPricing()),
            openrouter_model(
                'anthropic/different',
                pricing=OpenRouterPricing(prompt=Decimal('0.000004'), completion=Decimal('0.000008')),
            ),
            openrouter_model('anthropic/free-source', pricing=OpenRouterPricing()),
            openrouter_model(
                'anthropic/replaces-free',
                pricing=OpenRouterPricing(prompt=Decimal('0.000004'), completion=Decimal('0.000008')),
            ),
            openrouter_model(
                'microsoft/dynamic',
                pricing=OpenRouterPricing(prompt=Decimal('-1')),
            ),
        ]
    )
    return response


def matched_model(id: str) -> ModelInfo:
    return ModelInfo(
        id=id,
        match=ClauseEquals(equals=id),
        prices=ModelPrice(input_mtok=Decimal('1')),
    )


def fake_providers() -> tuple[dict[str, FakeProviderYaml], FakeProviderYaml, FakeProviderYaml]:
    openrouter_yaml = FakeProviderYaml(
        FakeProvider('openrouter', {}),
        existing_model_ids={'anthropic/claude-opus-5'},
    )
    anthropic_yaml = FakeProviderYaml(
        FakeProvider(
            'anthropic',
            {
                'claude-opus-5': matched_model('shared'),
                'identical': matched_model('shared'),
                'free': matched_model('shared'),
                'different': matched_model('shared'),
                'free-source': matched_model('was-free'),
                'replaces-free': matched_model('was-free'),
            },
        ),
        existing_model_ids={'shared', 'was-free'},
    )
    perplexity_yaml = FakeProviderYaml(FakeProvider('perplexity', {}))
    return (
        {
            'openrouter': openrouter_yaml,
            'anthropic': anthropic_yaml,
            'perplexity': perplexity_yaml,
        },
        openrouter_yaml,
        anthropic_yaml,
    )


def test_openrouter_main_exits_nonzero_on_empty_payload(monkeypatch: pytest.MonkeyPatch):
    def fake_get(_url: str, **_: object) -> FakeResponse:
        return FakeResponse(b'{"data": []}')

    monkeypatch.setattr(httpx2, 'get', fake_get)
    monkeypatch.setattr(source_openrouter, 'get_providers_yaml', lambda: pytest.fail('nothing should be loaded'))

    with pytest.raises(SystemExit, match='OpenRouter returned no models'):
        source_openrouter.main('metadata')


def test_openrouter_main_updates_metadata_and_reports_unknown_pricing_fields(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    providers, openrouter_yaml, anthropic_yaml = fake_providers()
    response = orchestration_response()

    def fake_get(url: str, **_: object) -> FakeResponse:
        assert url == 'https://openrouter.ai/api/v1/models'
        return FakeResponse(response.model_dump_json().encode())

    monkeypatch.setattr(httpx2, 'get', fake_get)
    monkeypatch.setattr(source_openrouter, 'get_providers_yaml', lambda: providers)

    source_openrouter.main('metadata')

    output = capsys.readouterr().out
    assert 'OpenRouter sent pricing fields we ignore:' in output
    assert 'input_audio_cache: 2 models' in output
    assert 'Provider openrouter:' in output
    assert 'Provider anthropic:' in output
    assert 'Provider perplexity:' in output
    assert openrouter_yaml.saved
    assert anthropic_yaml.saved
    assert len(anthropic_yaml.updated) == 6
    assert [model.id for model in providers['perplexity'].added] == ['sonar-deep-research']

    # `context_window` flows onto `openrouter` records only, never onto native provider records
    assert all(model.context_window is not None for _, model in openrouter_yaml.updated)
    assert all(model.context_window is None for _, model in anthropic_yaml.updated)
    assert all(model.context_window is None for model in providers['perplexity'].added)


def test_openrouter_main_writes_prices(monkeypatch: pytest.MonkeyPatch):
    providers, _, _ = fake_providers()
    response = orchestration_response()
    written: dict[str, source_prices.SourcePricesType] = {}

    def fake_write(source: str, prices: source_prices.SourcePricesType) -> None:
        written[source] = prices

    def fake_get(url: str, **_: object) -> FakeResponse:
        assert url == 'https://openrouter.ai/api/v1/models'
        return FakeResponse(response.model_dump_json().encode())

    monkeypatch.setattr(
        httpx2,
        'get',
        fake_get,
    )
    monkeypatch.setattr(source_openrouter, 'get_providers_yaml', lambda: providers)
    monkeypatch.setattr(
        source_openrouter.source_prices,
        'write_source_prices',
        fake_write,
    )

    source_openrouter.main('prices')

    assert set(written) == {'openrouter'}
    prices = written['openrouter']
    assert set(prices) == {'anthropic', 'perplexity'}
    assert prices['anthropic']['shared'].input_mtok == Decimal('5')
    assert prices['anthropic']['was-free'].input_mtok == Decimal('4')
    assert prices['perplexity']['sonar-deep-research'].input_mtok == Decimal('2')


def test_openrouter_main_adds_native_models_to_provider_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    provider_path = tmp_path / 'anthropic.yml'
    provider_path.write_text(
        """\
id: anthropic
name: Anthropic
api_pattern: anthropic
models:
  - id: new-model
    match:
      or:
        - equals: new-model
    prices: {input_mtok: 1}
"""
    )
    anthropic_yaml = update.ProviderYaml(provider_path)
    openrouter_path = tmp_path / 'openrouter.yml'
    openrouter_path.write_text(
        """\
id: openrouter
name: OpenRouter
api_pattern: openrouter
models:
  - id: anthropic/new-model
    match:
      or:
        - equals: anthropic/new-model
    prices: {input_mtok: 1}
"""
    )
    openrouter_yaml = update.ProviderYaml(openrouter_path)
    response = OpenRouterResponse(
        data=[openrouter_model('anthropic/new-model', canonical_slug='anthropic/new-model-20260825')]
    )

    def fake_get(_url: str, **_: object) -> FakeResponse:
        return FakeResponse(response.model_dump_json().encode())

    monkeypatch.setattr(httpx2, 'get', fake_get)
    monkeypatch.setattr(
        source_openrouter,
        'get_providers_yaml',
        lambda: {'openrouter': openrouter_yaml, 'anthropic': anthropic_yaml},
    )

    source_openrouter.main('metadata')

    [model] = update.ProviderYaml(provider_path).provider.models
    assert model.id == 'new-model'
    assert model.description == 'Test description'
    [openrouter_model_info] = update.ProviderYaml(openrouter_path).provider.models
    assert openrouter_model_info.is_match('anthropic/new-model-20260825')


def test_openrouter_main_deduplicates_native_models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    provider_path = tmp_path / 'anthropic.yml'
    provider_path.write_text('id: anthropic\nname: Anthropic\napi_pattern: anthropic\nmodels: []\n')
    anthropic_yaml = update.ProviderYaml(provider_path)
    openrouter_yaml = FakeProviderYaml(FakeProvider('openrouter', {}))
    model = openrouter_model('anthropic/new-model')
    response = OpenRouterResponse(data=[model, model])

    def fake_get(_url: str, **_: object) -> FakeResponse:
        return FakeResponse(response.model_dump_json().encode())

    monkeypatch.setattr(httpx2, 'get', fake_get)
    monkeypatch.setattr(
        source_openrouter,
        'get_providers_yaml',
        lambda: {'openrouter': openrouter_yaml, 'anthropic': anthropic_yaml},
    )

    source_openrouter.main('metadata')

    assert [model.id for model in update.ProviderYaml(provider_path).provider.models] == ['new-model']


@pytest.mark.parametrize(
    'existing_model_ids',
    [
        {'anthropic/one'},
        set[str](),
    ],
)
def test_openrouter_main_metadata_reports_only_the_changed_kind(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], existing_model_ids: set[str]
):
    response = OpenRouterResponse(data=[openrouter_model('anthropic/one')])
    openrouter_yaml = FakeProviderYaml(FakeProvider('openrouter', {}), existing_model_ids=existing_model_ids)

    def fake_get(url: str, **_: object) -> FakeResponse:
        assert url == 'https://openrouter.ai/api/v1/models'
        return FakeResponse(response.model_dump_json().encode())

    monkeypatch.setattr(
        httpx2,
        'get',
        fake_get,
    )
    monkeypatch.setattr(source_openrouter, 'get_providers_yaml', lambda: {'openrouter': openrouter_yaml})

    source_openrouter.main('metadata')

    output = capsys.readouterr().out
    if existing_model_ids:
        assert '1 models updated' in output
        assert 'models added' not in output
    else:
        assert '1 models added' in output
        assert 'models updated' not in output


def test_openrouter_provider_models_tier_prompt_length_overrides_and_skip_unrepresentable_ones() -> None:
    long_context = pricing_with_extras(
        {
            'input_cache_read': '0.0000001',
            'overrides': [
                {'min_prompt_tokens': 400_000, 'prompt': '0.000004'},
                {'min_prompt_tokens': 200_000, 'prompt': '0.000002', 'completion': '0.000003'},
            ],
        }
    )
    time_of_day = pricing_with_extras({'overrides': [{'utc_days': ['monday'], 'prompt': '0.000002'}]})

    models = source_openrouter.parse_provider_models(
        [
            openrouter_model('google/long', pricing=long_context),
            openrouter_model('deepseek/off-peak', pricing=time_of_day),
            openrouter_model('openrouter/auto'),
            openrouter_model('~deepseek/deepseek-flash-latest'),
            openrouter_model('vendor/dynamic', pricing=OpenRouterPricing(prompt=Decimal('-1'))),
            openrouter_model('openai/gpt:batch', canonical_slug='openai/gpt-20260101'),
        ]
    )

    assert [model.id for model in models] == ['google/long', 'openai/gpt:batch']
    assert models[0].prices == ModelPrice(
        input_mtok=TieredPrices(
            base=Decimal('1'), tiers=[Tier(start=200_000, price=Decimal('2')), Tier(start=400_000, price=Decimal('4'))]
        ),
        cache_read_mtok=Decimal('0.1'),
        output_mtok=TieredPrices(base=Decimal('2'), tiers=[Tier(start=200_000, price=Decimal('3'))]),
    )
    assert models[0].context_window == 1_000_000
    assert models[1].match == ClauseEquals(equals='openai/gpt:batch')
    assert models[1].prices == ModelPrice(input_mtok=Decimal('1'), output_mtok=Decimal('2'))


def endpoint(tag: str, prompt: str, service_tier: str | None = None) -> OpenRouterEndpoint:
    # Each endpoint's output rate is a distinct multiple of its input rate, so a mixed-up rate card shows.
    completion = str(Decimal(prompt) * 3)
    pricing = pricing_with_extras({'prompt': prompt, 'completion': completion})
    return OpenRouterEndpoint(tag=tag, service_tier=service_tier, pricing=pricing)


@pytest.mark.parametrize(
    'model_id,endpoints,expected',
    [
        pytest.param(
            'mistralai/mistral-large-4',
            [
                endpoint('wafer', '0.000000006'),
                endpoint('mistral/flex', '0.0000003', 'flex'),
                endpoint('mistral/eu', '0.00000077'),
                endpoint('mistral', '0.0000007'),
            ],
            '0.0000007',
            id='author-cheapest-standard',
        ),
        pytest.param(
            'mistralai/mistral-5-flash',
            [endpoint('mistral/contributor', '0.000000084'), endpoint('mistral/zdr', '0.000000105')],
            '0.000000105',
            id='author-without-contributor',
        ),
        pytest.param(
            'google/gemini-3.1-flash-lite',
            [
                endpoint('deepinfra', '0.0000001'),
                endpoint('google-vertex/eu', '0.000000275'),
                endpoint('google-ai-studio', '0.00000025'),
            ],
            '0.00000025',
            id='author-under-another-tag',
        ),
        pytest.param(
            'z-ai/glm-5.2',
            [
                endpoint('wafer', '0.000000006'),
                endpoint('together', '0.0000014'),
                endpoint('novita', '0.0000006'),
                endpoint('fireworks', '0.0000015'),
            ],
            '0.0000006',
            id='lower-median-without-author',
        ),
        pytest.param(
            'z-ai/glm-5.2',
            [
                endpoint('mistral/contributor', '0.0000005'),
                endpoint('novita', '0.0000006'),
                endpoint('together', '0.0000014'),
                endpoint('fireworks', '0.0000015'),
            ],
            '0.0000014',
            id='lower-median-without-contributor',
        ),
        pytest.param(
            'mistralai/mistral-large-4', [endpoint('mistral', '0.0000007', 'priority')], '0.000001', id='no-standard'
        ),
    ],
)
def test_openrouter_prices_from_a_representative_endpoint(
    model_id: str, endpoints: list[OpenRouterEndpoint], expected: str
) -> None:
    pricing = source_openrouter.representative_pricing(openrouter_model(model_id), endpoints)
    fallback = OpenRouterPricing(prompt=Decimal('0.000001'), completion=Decimal('0.000002'))
    chosen = next((e.pricing for e in endpoints if e.pricing.prompt == Decimal(expected)), fallback)
    assert pricing == chosen


def test_openrouter_batch_routes_take_cache_writes_at_their_input_discount() -> None:
    base = pricing_with_extras(
        {
            'prompt': '0.000002',
            'input_cache_write': '0.0000025',
            'overrides': [{'min_prompt_tokens': 272_000, 'prompt': '0.000004', 'input_cache_write': '0.000005'}],
        }
    )
    batch = pricing_with_extras({'overrides': [{'min_prompt_tokens': 272_000, 'prompt': '0.000002'}]})
    unaligned = pricing_with_extras({'overrides': [{'min_prompt_tokens': 128_000, 'prompt': '0.000002'}]})

    models = source_openrouter.parse_provider_models(
        [
            openrouter_model('openai/terra', pricing=base),
            openrouter_model('openai/terra:batch', pricing=batch),
            openrouter_model('openai/luna', pricing=base),
            openrouter_model('openai/luna:batch', pricing=unaligned),
            openrouter_model('openai/sol', pricing=OpenRouterPricing(input_cache_write=Decimal('0.000001'))),
            openrouter_model('openai/sol:batch'),
        ]
    )
    prices = {model.id: model.prices for model in models}

    assert isinstance(terra := prices['openai/terra:batch'], ModelPrice)
    assert terra.cache_write_mtok == TieredPrices(
        base=Decimal('1.25'), tiers=[Tier(start=272_000, price=Decimal('2.5'))]
    )
    assert isinstance(luna := prices['openai/luna:batch'], ModelPrice)
    assert luna.cache_write_mtok is None
    assert isinstance(sol := prices['openai/sol:batch'], ModelPrice)
    assert sol.cache_write_mtok is None


@pytest.mark.parametrize(
    ('overrides', 'error'),
    [
        ([{'min_prompt_tokens': 1, 'internal_reasoning': '0.1'}], 'Unexpected OpenRouter price override'),
        ([{'region': 'eu', 'prompt': '0.1'}], 'Unexpected OpenRouter price override'),
        (
            [{'min_prompt_tokens': 1, 'input_cache_write': '0.1'}],
            'OpenRouter overrides input_cache_write for vendor/m without a base rate',
        ),
    ],
)
def test_openrouter_provider_models_report_overrides_they_cannot_tier_and_read_the_others(
    overrides: object, error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    model = openrouter_model('vendor/m', pricing=pricing_with_extras({'overrides': overrides}))

    models = source_openrouter.parse_provider_models([model, openrouter_model('vendor/n')])

    assert [model.id for model in models] == ['vendor/n']
    assert capsys.readouterr().out.startswith(f'OpenRouter: skipped a row it cannot read; update it by hand. {error}')


def test_upsert_keeps_a_curated_tier_when_the_source_reports_only_its_base(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = tmp_path / 'openrouter.yml'
    provider_path.write_text(
        """\
id: openrouter
name: OpenRouter
api_pattern: openrouter
models:
  - id: vendor/new-base
    match: {equals: vendor/new-base}
    prices: {input_mtok: {base: 1, tiers: [{start: 200000, price: 2}]}, output_mtok: 2}
  - id: vendor/same-base
    match: {equals: vendor/same-base}
    prices: {input_mtok: {base: 1, tiers: [{start: 200000, price: 2}]}, output_mtok: 2}
"""
    )
    models = source_openrouter.parse_provider_models(
        [
            openrouter_model('vendor/same-base', pricing=OpenRouterPricing(prompt=Decimal('0.000001'))),
            openrouter_model('vendor/new-base', pricing=OpenRouterPricing(prompt=Decimal('0.0000015'))),
        ]
    )

    assert update.ProviderYaml(provider_path).upsert_models(models, source='OpenRouter', min_count=1) == (0, 1)

    provider = update.ProviderYaml(provider_path).provider
    tiered = ModelPrice(
        input_mtok=TieredPrices(base=Decimal('1'), tiers=[Tier(start=200_000, price=Decimal('2'))]),
        output_mtok=Decimal('2'),
    )
    assert [model.prices for model in provider.models] == [tiered, tiered]
    assert capsys.readouterr().out == (
        'OpenRouter: kept vendor/new-base unchanged, vendor/new-base reports a flat rate where it is tiered\n'
    )


def test_openrouter_keeps_rates_that_only_drifted_within_tolerance(tmp_path: Path) -> None:
    provider_path = tmp_path / 'openrouter.yml'
    provider_path.write_text(
        """\
id: openrouter
name: OpenRouter
api_pattern: openrouter
models:
  - id: vendor/drift
    match: {equals: vendor/drift}
    context_window: 1000
    prices: {input_mtok: 0.446, output_mtok: 0.892}
  - id: vendor/jump
    match: {equals: vendor/jump}
    prices: {input_mtok: 0.0376, output_mtok: 0.08}
  - id: vendor/new-key
    match: {equals: vendor/new-key}
    prices: {input_mtok: 1, output_mtok: 2}
  - id: vendor/tiered
    match: {equals: vendor/tiered}
    prices: {input_mtok: {base: 1, tiers: [{start: 200000, price: 2}]}, output_mtok: 2}
"""
    )
    provider_yaml = update.ProviderYaml(provider_path)
    tiered = pricing_with_extras(
        {'prompt': '0.00000101', 'overrides': [{'min_prompt_tokens': 200_000, 'prompt': '0.00000199'}]}
    )
    models = source_openrouter.parse_provider_models(
        [
            openrouter_model(
                'vendor/drift',
                pricing=OpenRouterPricing.model_validate({'prompt': '0.000000443', 'completion': '0.000000885'}),
            ),
            openrouter_model(
                'vendor/jump',
                pricing=OpenRouterPricing.model_validate({'prompt': '0.0000000344', 'completion': '0.00000008'}),
            ),
            openrouter_model('vendor/new-key', pricing=pricing_with_extras({'input_cache_read': '0.0000001'})),
            openrouter_model('vendor/tiered', pricing=tiered),
            openrouter_model('vendor/brand-new'),
        ]
    )

    settled = [source_openrouter.settled(model, provider_yaml) for model in models]
    assert provider_yaml.upsert_models(settled, source='OpenRouter', min_count=1) == (1, 4)

    provider = update.ProviderYaml(provider_path).provider
    prices = {model.id: model.prices for model in provider.models}
    assert prices['vendor/drift'] == ModelPrice(input_mtok=Decimal('0.446'), output_mtok=Decimal('0.892'))
    assert prices['vendor/tiered'] == ModelPrice(
        input_mtok=TieredPrices(base=Decimal('1'), tiers=[Tier(start=200_000, price=Decimal('2'))]),
        output_mtok=Decimal('2'),
    )
    assert isinstance(jump := prices['vendor/jump'], list)
    assert jump[-1].prices == ModelPrice(input_mtok=Decimal('0.0344'), output_mtok=Decimal('0.08'))
    assert isinstance(new_key := prices['vendor/new-key'], list)
    assert new_key[-1].prices.cache_read_mtok == Decimal('0.1')
    drift = provider.find_model('vendor/drift')
    assert drift is not None and drift.context_window == 1000


def test_upsert_preserves_todays_price_and_drops_redundant_cache_on_new_models(tmp_path: Path) -> None:
    provider_path = tmp_path / 'openrouter.yml'
    provider_path.write_text(
        """\
id: openrouter
name: OpenRouter
api_pattern: openrouter
models:
  - id: vendor/m
    match: {equals: vendor/m}
    prices: {input_mtok: 1, cache_read_mtok: 0.5, output_mtok: 2}
"""
    )

    def report(model_id: str, input_mtok: str, cache_read_mtok: str) -> ModelInfo:
        return ModelInfo(
            id=model_id,
            match=ClauseEquals(equals=model_id),
            prices=ModelPrice(
                input_mtok=Decimal(input_mtok), cache_read_mtok=Decimal(cache_read_mtok), output_mtok=Decimal(2)
            ),
            prices_checked=date.today(),
        )

    update.ProviderYaml(provider_path).upsert_models(
        [report('vendor/m', '0.8', '0.4')], source='OpenRouter', min_count=1
    )
    update.ProviderYaml(provider_path).upsert_models(
        [report('vendor/m', '0.6', '0.6'), report('vendor/new', '0.6', '0.6')], source='OpenRouter', min_count=1
    )

    provider = update.ProviderYaml(provider_path).provider
    without_cache = ModelPrice(input_mtok=Decimal('0.6'), output_mtok=Decimal(2))
    assert [model.prices for model in provider.models] == [
        [
            ConditionalPrice(
                prices=ModelPrice(input_mtok=Decimal(1), cache_read_mtok=Decimal('0.5'), output_mtok=Decimal(2))
            ),
            ConditionalPrice(
                constraint=StartDateConstraint(start_date=date.today()),
                prices=ModelPrice(input_mtok=Decimal('0.8'), cache_read_mtok=Decimal('0.4'), output_mtok=Decimal(2)),
            ),
        ],
        without_cache,
    ]


def test_update_openrouter_provider_fails_when_an_endpoint_list_is_refused(
    monkeypatch: pytest.MonkeyPatch, provider_snapshot: ProviderSnapshot
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == '/api/v1/models':
            return httpx2.Response(200, json={'data': [openrouter_model('vendor/good').model_dump(mode='json')]})
        return httpx2.Response(403)

    client = httpx2.Client(transport=httpx2.MockTransport(handler))

    def mock_client(**_: object) -> httpx2.Client:
        return client

    monkeypatch.setattr(httpx2, 'Client', mock_client)

    with pytest.raises(httpx2.HTTPStatusError, match='403 Forbidden'):
        source_openrouter.update_openrouter_provider(provider_snapshot('openrouter.yml'))


@pytest.mark.vcr()
def test_update_openrouter_provider_fetches_recorded_models(
    provider_snapshot: ProviderSnapshot, capsys: pytest.CaptureFixture[str]
) -> None:
    provider_path = provider_snapshot('openrouter.yml')

    source_openrouter.update_openrouter_provider(provider_path)

    assert capsys.readouterr().out == snapshot('OpenRouter prices updated: 36 added, 404 updated\n')


def test_update_openrouter_provider_reports_an_unreadable_model_or_endpoint_list_and_reads_the_others(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    listed = [
        openrouter_model('vendor/good').model_dump(mode='json'),
        openrouter_model('vendor/unknown-context').model_dump(mode='json') | {'context_length': 'unknown'},
        openrouter_model('vendor/odd-endpoints').model_dump(mode='json'),
        openrouter_model('vendor/missing-endpoints').model_dump(mode='json'),
        openrouter_model('vendor/only-contributor').model_dump(mode='json'),
        {'name': 'A model without an id'},
        None,
        openrouter_model('vendor/listed-twice').model_dump(mode='json'),
    ]
    # The decision models list repeats a model; its unreadable copy holds the readable one.
    listed_twice = openrouter_model('vendor/listed-twice').model_dump(mode='json') | {'pricing': None}
    endpoint = {'tag': 'vendor', 'service_tier': None, 'pricing': {'prompt': '0.000001', 'completion': '0.000002'}}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == '/api/v1/models':
            return httpx2.Response(200, json={'data': [listed_twice] if request.url.params else listed})
        if 'missing-endpoints' in request.url.path:
            return httpx2.Response(404)
        if 'odd-endpoints' in request.url.path:
            endpoint_list = [endpoint | {'pricing': {'prompt': 'variable'}}]
        elif 'only-contributor' in request.url.path:
            endpoint_list = [endpoint | {'tag': 'vendor/contributor'}]
        else:
            endpoint_list = [endpoint]
        return httpx2.Response(200, json={'data': {'endpoints': endpoint_list}})

    real_client = httpx2.Client

    def mock_client(*, timeout: float, follow_redirects: bool) -> httpx2.Client:
        return real_client(transport=httpx2.MockTransport(handler), timeout=timeout, follow_redirects=follow_redirects)

    monkeypatch.setattr(httpx2, 'Client', mock_client)
    monkeypatch.setattr(source_openrouter, 'MIN_MODEL_COUNT', 1)
    provider_path = tmp_path / 'openrouter.yml'
    provider_path.write_text('id: openrouter\nname: OpenRouter\napi_pattern: openrouter\nmodels: []\n')

    source_openrouter.update_openrouter_provider(provider_path)

    (
        unknown_context,
        without_id,
        not_an_object,
        repeated,
        odd_endpoints,
        missing_endpoints,
        only_contributor,
        summary,
    ) = capsys.readouterr().out.splitlines()
    assert unknown_context.startswith(
        'OpenRouter: skipped a row it cannot read for vendor/unknown-context; update it by hand. '
    )
    assert 'context_length' in unknown_context
    assert without_id.startswith('OpenRouter: skipped a row it cannot read; update it by hand. ')
    assert not_an_object.startswith('OpenRouter: skipped a row it cannot read; update it by hand. ')
    assert repeated.startswith('OpenRouter: skipped a row it cannot read for vendor/listed-twice; update it by hand. ')
    assert odd_endpoints.startswith(
        'OpenRouter: skipped a row it cannot read for vendor/odd-endpoints; update it by hand. '
    )
    assert 'pricing.prompt' in odd_endpoints
    assert missing_endpoints.startswith(
        'OpenRouter: skipped a row it cannot read for vendor/missing-endpoints; update it by hand. '
    )
    assert '404 Not Found' in missing_endpoints
    assert only_contributor.startswith(
        'OpenRouter: skipped a row it cannot read for vendor/only-contributor; update it by hand. '
    )
    assert summary == 'OpenRouter prices updated: 1 added, 0 updated'
    assert [model.id for model in update.ProviderYaml(provider_path).provider.models] == ['vendor/good']
