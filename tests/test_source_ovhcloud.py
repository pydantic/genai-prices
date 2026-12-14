"""Tests for `prices.source_ovhcloud` against a recorded API response."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from inline_snapshot import snapshot

from prices import source_ovhcloud
from prices.prices_types import ClauseEquals, ClauseOr, ModelPrice
from prices.source_ovhcloud import get_model_infos

from .fixtures import load_entries


def ovhcloud_models() -> list[dict[str, object]]:
    return load_entries('ovhcloud_models.json', 'data')


def test_ovhcloud_payload_converts_per_token_prices_to_mtok():
    infos = list(get_model_infos(ovhcloud_models()))

    assert {
        info.id: (info.prices.input_mtok, info.prices.output_mtok, info.context_window)
        for info in infos
        if isinstance(info.prices, ModelPrice)
    } == snapshot(
        {
            'bge-m3': (Decimal('0.01'), None, 8192),
            'gpt-oss-120b': (Decimal('0.09'), Decimal('0.47'), 131072),
            'Qwen3-32B': (Decimal('0.09'), Decimal('0.25'), 32768),
        }
    )


def test_ovhcloud_skips_models_priced_at_zero():
    """OVHcloud reports `0` for models it does not bill per token; those carry no price to record."""
    ids = [info.id for info in get_model_infos(ovhcloud_models())]

    assert 'whisper-large-v3-turbo' not in ids
    assert 'Qwen3Guard-Gen-8B' not in ids


def test_ovhcloud_mixed_case_id_also_matches_lowercase():
    infos = {info.id: info.match for info in get_model_infos(ovhcloud_models())}

    assert infos['Qwen3-32B'] == ClauseOr(
        or_=[  # pyright: ignore[reportCallIssue]
            ClauseEquals(equals='Qwen3-32B'),
            ClauseEquals(equals='qwen3-32b'),
        ]
    )
    assert infos['gpt-oss-120b'] == ClauseEquals(equals='gpt-oss-120b')


@pytest.mark.vcr()
def test_ovhcloud_main_fetches_recorded_catalog(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    provider_path = tmp_path / 'ovhcloud.yml'
    provider_path.write_text('id: ovhcloud\nname: OVHcloud\napi_pattern: ovh\nmodels: []\n')

    source_ovhcloud.main(provider_path)

    assert capsys.readouterr().out == snapshot('OVHcloud prices updated: 13 added, 0 updated\n')


def test_ovhcloud_reports_an_unreadable_model_and_reads_the_others(capsys: pytest.CaptureFixture[str]):
    infos = get_model_infos(
        [
            {'id': 'priced-in-words', 'pricing': {'prompt': 'free tier', 'completion': '0.0000005'}},
            {'id': 'gpt-oss-120b', 'pricing': {'prompt': '0.00000009', 'completion': '0.00000047'}},
            {'id': 7, 'pricing': {'prompt': '0.00000009', 'completion': '0.00000047'}},
        ]
    )

    assert [info.id for info in infos] == ['gpt-oss-120b']
    priced_in_words, numeric_id = capsys.readouterr().out.splitlines()
    assert priced_in_words == (
        'OVHcloud: skipped a row it cannot read for priced-in-words; update it by hand. '
        "could not convert string to float: 'free tier'"
    )
    assert numeric_id.startswith('OVHcloud: skipped a row it cannot read for 7; update it by hand. ')


def test_ovhcloud_skips_models_without_pricing():
    assert list(get_model_infos([{'id': 'without-pricing'}])) == []
