from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest
from inline_snapshot import snapshot

from genai_prices import Usage
from genai_prices.data import providers
from genai_prices.data_snapshot import DataSnapshot, find_provider_by_id

from .prices_as_of import PRICES_AS_OF

mark_xfail_todo = pytest.mark.xfail(reason='todo')

# Cases with xfail I think we can/should probably support eventually
test_cases: list[tuple[str, str, str]] = [
    ('meta', 'muse-wonder-1.0', snapshot(('meta', 'muse-wonder-1.0'))),
    ('meta', 'muse-spark-1.1', snapshot(('meta', 'muse-spark-1.1'))),
    ('meta', 'muse-spark-1.3', snapshot(('meta', 'muse-spark-1.3'))),
    ('meta', 'muse-spark-1.3-contributor', snapshot(('meta', 'muse-spark-1.3-contributor'))),
    ('mistral', 'mistral-large-4', snapshot(('mistral', 'mistral-large-4'))),
    ('mistral', 'mistral-large-4-0', snapshot(('mistral', 'mistral-large-4'))),
    ('openrouter', 'meta/muse-wonder', snapshot(('openrouter', 'meta/muse-wonder'))),
    ('openrouter', 'meta/muse-wonder-20261012', snapshot(('openrouter', 'meta/muse-wonder'))),
    ('openrouter', 'meta/muse-spark-1.3-20260902', snapshot(('openrouter', 'meta/muse-spark-1.3'))),
    (
        'openrouter',
        'meta/muse-spark-1.2-contributor-20260805',
        snapshot(('openrouter', 'meta/muse-spark-1.2-contributor')),
    ),
    ('openrouter', 'mistralai/mistral-large-4-0', snapshot(('openrouter', 'mistralai/mistral-large-4-0'))),
    (
        'openrouter',
        'mistralai/mistral-large-4-0-20261006',
        snapshot(('openrouter', 'mistralai/mistral-large-4-0')),
    ),
    ('openai', 'gpt-4o-mini', snapshot(('openai', 'gpt-4o-mini'))),
    ('openai', 'gpt-4.1', snapshot(('openai', 'gpt-4.1'))),
    ('google', 'gemini-3.1-flash-lite', snapshot(('google', 'gemini-3.1-flash-lite'))),
    ('google', 'gemini-3.1-flash-lite-preview', snapshot(('google', 'gemini-3.1-flash-lite'))),
    ('google', 'gemini-3.1-flash-lite-image', snapshot(('google', 'gemini-3.1-flash-lite-image'))),
    # Extended thinking is priced identically, so the one `gemini-3.8-live` entry covers it.
    ('google', 'gemini-3.8-live', snapshot(('google', 'gemini-3.8-live'))),
    ('google', 'gemini-3.8-live-extended-thinking', snapshot(('google', 'gemini-3.8-live'))),
    ('google-vertex', 'gemini-3.8-live', snapshot(('google', 'gemini-3.8-live'))),
    ('google', 'gemini-4-live', snapshot(('google', 'gemini-4-live'))),
    ('google-vertex', 'gemini-4-live', snapshot(('google', 'gemini-4-live'))),
    ('google', 'gemini-4-argon', snapshot(('google', 'gemini-4-argon'))),
    ('google', 'gemini-4-argon-preview', snapshot(('google', 'gemini-4-argon'))),
    ('google', 'gemini-4-argon-preview-10-2026', snapshot(('google', 'gemini-4-argon'))),
    ('google', 'gemini-4-argon-001', snapshot(('google', 'gemini-4-argon'))),
    ('google', 'gemini-4-carbon', snapshot(('google', 'gemini-4-carbon'))),
    ('google', 'gemini-4-carbon-preview', snapshot(('google', 'gemini-4-carbon'))),
    ('google', 'gemini-4-carbon-preview-11-2026', snapshot(('google', 'gemini-4-carbon'))),
    ('google', 'gemini-4-carbon-20261110', snapshot(('google', 'gemini-4-carbon'))),
    ('google-vertex', 'gemini-4-carbon', snapshot(('google', 'gemini-4-carbon'))),
    ('google', 'gemini-4-hydrogen', snapshot(('google', 'gemini-4-hydrogen'))),
    ('google', 'gemini-4-hydrogen-preview', snapshot(('google', 'gemini-4-hydrogen'))),
    ('google', 'gemini-4-hydrogen-preview-11-2026', snapshot(('google', 'gemini-4-hydrogen'))),
    ('google', 'gemini-4-hydrogen-001', snapshot(('google', 'gemini-4-hydrogen'))),
    ('google-vertex', 'gemini-4-hydrogen', snapshot(('google', 'gemini-4-hydrogen'))),
    ('google', 'gemini-4-neon', snapshot(('google', 'gemini-4-neon'))),
    ('google', 'gemini-4-neon-preview', snapshot(('google', 'gemini-4-neon'))),
    ('google', 'gemini-4-neon-preview-11-2026', snapshot(('google', 'gemini-4-neon'))),
    ('google', 'gemini-4-neon-001', snapshot(('google', 'gemini-4-neon'))),
    ('google-vertex', 'gemini-4-neon', snapshot(('google', 'gemini-4-neon'))),
    ('openrouter', 'google/gemini-4-neon-20261118', snapshot(('openrouter', 'google/gemini-4-neon'))),
    ('openrouter', 'google/gemini-4-neon:batch', snapshot(('openrouter', 'google/gemini-4-neon:batch'))),
    ('google', 'gemini-helium', snapshot(('google', 'gemini-helium'))),
    ('google', 'gemini-helium-preview', snapshot(('google', 'gemini-helium'))),
    ('google', 'gemini-helium-001', snapshot(('google', 'gemini-helium'))),
    ('google-vertex', 'gemini-helium', snapshot(('google', 'gemini-helium'))),
    ('openrouter', 'google/gemini-helium', snapshot(('openrouter', 'google/gemini-helium'))),
    ('openrouter', 'google/gemini-helium-20261218', snapshot(('openrouter', 'google/gemini-helium'))),
    ('openrouter', 'google/gemini-helium:batch', snapshot(('openrouter', 'google/gemini-helium:batch'))),
    ('openrouter', '~google/gemini-helium-latest', snapshot(('openrouter', '~google/gemini-helium-latest'))),
    # Family aliases follow the model the Gemini API's `modelVersion` reports for them.
    ('google', 'gemini-flash-latest', snapshot(('google', 'gemini-3.8-flash'))),
    ('google', 'gemini-flash-lite-latest', snapshot(('google', 'gemini-3.5-flash-lite'))),
    ('google', 'gemini-pro-latest', snapshot(('google', 'gemini-3.1-pro-preview'))),
    ('openai', 'gpt-4o-mini-2024-07-18', snapshot(('openai', 'gpt-4o-mini'))),
    ('openai', 'gpt-4.1-mini', snapshot(('openai', 'gpt-4.1-mini'))),
    ('openai', 'gpt-4.1-mini-2025-04-14', snapshot(('openai', 'gpt-4.1-mini'))),
    ('openai', 'gpt-4o', snapshot(('openai', 'gpt-4o'))),
    ('openai', 'gpt-4o-2024-08-06', snapshot(('openai', 'gpt-4o'))),
    ('openai', 'gpt-4o-2024-11-20', snapshot(('openai', 'gpt-4o'))),
    ('openai', 'gpt-4.1-nano-2025-04-14', snapshot(('openai', 'gpt-4.1-nano'))),
    ('openai', 'gpt-4.1-nano', snapshot(('openai', 'gpt-4.1-nano'))),
    ('openai', 'gpt-image-2.6-flare', snapshot(('openai', 'gpt-image-2.6-flare'))),
    ('openai', 'gpt-image-2.6-sunburst', snapshot(('openai', 'gpt-image-2.6-sunburst'))),
    ('openai', 'gpt-image-2.5-flare', snapshot(('openai', 'gpt-image-2.5-flare'))),
    ('openai', 'gpt-image-2.5-sunburst', snapshot(('openai', 'gpt-image-2.5-sunburst'))),
    ('openai', 'gpt-3.5-turbo-0125', snapshot(('openai', 'gpt-3.5-turbo'))),
    ('google-vertex', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('openai', 'text-embedding-ada-002', snapshot(('openai', 'text-embedding-ada-002'))),
    ('openai', 'text-embedding-ada-002-v2', snapshot(('openai', 'text-embedding-ada-002'))),
    ('openai', 'gpt-4.1-2025-04-14', snapshot(('openai', 'gpt-4.1'))),
    ('google-gla', 'gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('anthropic', 'claude-3-7-sonnet-20250219', snapshot(('anthropic', 'claude-3-7-sonnet-latest'))),
    ('google-gla', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('openai', 'o3', snapshot(('openai', 'o3'))),
    ('google-gla', 'gemini-2.0-flash-lite', snapshot(('google', 'gemini-2.0-flash-lite'))),
    ('openai', 'text-embedding-3-small', snapshot(('openai', 'text-embedding-3-small'))),
    ('openai', 'o3-2025-04-16', snapshot(('openai', 'o3'))),
    ('anthropic', 'claude-sonnet-4-20250514', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('vertex_ai', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('google-vertex', 'gemini-2.5-pro', snapshot(('google', 'gemini-2.5-pro'))),
    ('openai', 'o4-mini-2025-04-16', snapshot(('openai', 'o4-mini'))),
    ('google-vertex', 'gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('openai', 'o4-mini', snapshot(('openai', 'o4-mini'))),
    ('openai', 'text-embedding-3-large', snapshot(('openai', 'text-embedding-3-large'))),
    pytest.param(
        'google-vertex',
        'publishers/google/models/gemini-2.5-flash-lite',
        None,
        marks=mark_xfail_todo,
    ),
    ('vertex_ai', 'gemini-2.5-pro', snapshot(('google', 'gemini-2.5-pro'))),
    ('google-vertex', 'gemini-2.0-flash-lite', snapshot(('google', 'gemini-2.0-flash-lite'))),
    ('google-vertex', 'gemini-2.5-flash-lite', snapshot(('google', 'gemini-2.5-flash-lite'))),
    pytest.param(
        'bedrock',
        'us.meta.llama4-maverick-17b-instruct-v1:0',
        snapshot(('aws', 'meta.llama4-maverick-17b-instruct-v1:0')),
    ),
    ('openai', 'o3-mini-2025-01-31', snapshot(('openai', 'o3-mini'))),
    ('google', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('openai', 'o3-mini', snapshot(('openai', 'o3-mini'))),
    pytest.param('google-vertex', 'publishers/google/models/gemini-2.5-flash', None, marks=mark_xfail_todo),
    ('google-gla', 'gemini-2.5-pro', snapshot(('google', 'gemini-2.5-pro'))),
    ('google-gla', 'gemini-2.5-flash-preview-05-20', snapshot(('google', 'gemini-2.5-flash-preview'))),
    ('anthropic', 'claude-3-5-sonnet-latest', snapshot(('anthropic', 'claude-3-5-sonnet'))),
    pytest.param(
        'bedrock',
        'us.anthropic.claude-sonnet-4-20250514-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-sonnet-4-20250514-v1:0')),
    ),
    ('anthropic', 'claude-3-5-sonnet-20241022', snapshot(('anthropic', 'claude-3-5-sonnet'))),
    ('anthropic', 'claude-sonnet-4-0', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('gcp.vertex.agent', 'gemini-2.5-pro', snapshot(('google', 'gemini-2.5-pro'))),
    ('google-gla', 'models/gemini-2.5-flash-preview-05-20', snapshot(('google', 'gemini-2.5-flash-preview'))),
    pytest.param(
        'bedrock',
        'us.anthropic.claude-3-7-sonnet-20250219-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-7-sonnet-20250219-v1:0')),
    ),
    ('anthropic', 'claude-opus-4-1-20250805', snapshot(('anthropic', 'claude-opus-4-1'))),
    ('google', 'gemini-2.5-flash-lite', snapshot(('google', 'gemini-2.5-flash-lite'))),
    ('anthropic', 'claude-3-5-haiku-latest', snapshot(('anthropic', 'claude-3-5-haiku-latest'))),
    ('anthropic', 'claude-4-sonnet-20250514', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    (
        'google-vertex',
        'publishers/google/models/gemini-2.0-flash-lite-001',
        snapshot(('google', 'gemini-2.0-flash-lite')),
    ),
    ('anthropic.messages', 'claude-sonnet-4-20250514', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('google-vertex', 'publishers/google/models/gemini-2.0-flash-lite', snapshot(('google', 'gemini-2.0-flash-lite'))),
    ('vertex_ai', 'gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('groq', 'llama-3.3-70b-versatile', snapshot(('groq', 'llama-3.3-70b-versatile'))),
    pytest.param('bedrock', 'us.meta.llama3-3-70b-instruct-v1:0', snapshot(('aws', 'meta.llama3-3-70b-instruct-v1:0'))),
    ('anthropic', 'claude-3-7-sonnet-latest', snapshot(('anthropic', 'claude-3-7-sonnet-latest'))),
    ('vertex_ai', 'gemini-2.0-flash-001', snapshot(('google', 'gemini-2.0-flash'))),
    ('google-gla', 'gemini-2.5-flash-lite', snapshot(('google', 'gemini-2.5-flash-lite'))),
    ('Google', 'gemini-2.5-pro', snapshot(('google', 'gemini-2.5-pro'))),
    ('openai', 'gpt-4o-mini-search-preview', snapshot(('openai', 'gpt-4o-mini'))),
    pytest.param(
        'bedrock',
        'anthropic.claude-3-5-haiku-20241022-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-haiku-20241022-v1:0')),
    ),
    ('openai', 'gpt-3.5-turbo', snapshot(('openai', 'gpt-3.5-turbo'))),
    ('openai', 'o4-mini-deep-research-2025-06-26', snapshot(('openai', 'o4-mini-deep-research'))),
    ('Google', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('google-vertex', 'gemini-2.0-flash-lite-001', snapshot(('google', 'gemini-2.0-flash-lite'))),
    pytest.param(
        'bedrock',
        'arn:aws:bedrock:us-east-1:203095961504:inference-profile/us.anthropic.claude-3-7-sonnet-20250219-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-7-sonnet-20250219-v1:0')),
    ),
    ('google-gla', 'gemini-2.0-flash-001', snapshot(('google', 'gemini-2.0-flash'))),
    ('anthropic', 'claude-3-5-haiku-20241022', snapshot(('anthropic', 'claude-3-5-haiku-latest'))),
    ('google-gla', 'gemini-2.5-flash-lite-preview-06-17', snapshot(('google', 'gemini-2.5-flash-lite'))),
    ('google-gla', 'gemini-2.5-flash-lite-preview', snapshot(('google', 'gemini-2.5-flash-lite'))),
    pytest.param(
        'bedrock',
        'us.anthropic.claude-3-5-haiku-20241022-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-haiku-20241022-v1:0')),
    ),
    ('openai', 'gpt-4-turbo-preview', snapshot(('openai', 'gpt-4-turbo'))),
    ('google-vertex', 'publishers/google/models/gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('anthropic', 'claude-opus-4-20250514', snapshot(('anthropic', 'claude-opus-4-0'))),
    pytest.param(
        'bedrock',
        'eu.anthropic.claude-sonnet-4-20250514-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-sonnet-4-20250514-v1:0')),
    ),
    pytest.param('bedrock', 'us.meta.llama3-2-90b-instruct-v1:0', snapshot(('aws', 'meta.llama3-2-90b-instruct-v1:0'))),
    ('openai', 'gpt-4o-2024-05-13', snapshot(('openai', 'gpt-4o-2024-05-13'))),
    ('openai', 'gpt-4o-2024-08-06', snapshot(('openai', 'gpt-4o'))),
    ('google-gla', 'gemini-1.5-flash', snapshot(('google', 'gemini-1.5-flash'))),
    (
        'groq',
        'moonshotai/kimi-k2-instruct',
        snapshot(('groq', 'moonshotai/kimi-k2-instruct')),
    ),
    ('anthropic', 'claude-opus-4-0', snapshot(('anthropic', 'claude-opus-4-0'))),
    ('anthropic', 'claude-sonnet-4@20250514', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    pytest.param('bedrock', 'amazon.nova-pro-v1:0', snapshot(('aws', 'amazon.nova-pro-v1:0'))),
    ('google-vertex', 'gemini-2.0-flash-001', snapshot(('google', 'gemini-2.0-flash'))),
    pytest.param('google-vertex', 'publishers/google/models/gemini-2.5-pro', None, marks=mark_xfail_todo),
    ('openai', 'gpt-4', snapshot(('openai', 'gpt-4'))),
    ('gemini', 'gemini-2.5-flash-lite', snapshot(('google', 'gemini-2.5-flash-lite'))),
    pytest.param('bedrock', 'amazon.nova-micro-v1:0', snapshot(('aws', 'amazon.nova-micro-v1:0'))),
    pytest.param(
        'bedrock',
        'anthropic.claude-3-5-sonnet-20241022-v2:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-sonnet-20241022-v2:0')),
    ),
    pytest.param(
        'bedrock',
        'arn:aws:bedrock:us-west-2::foundation-model/anthropic.claude-3-5-haiku-20241022-v1:0',
        None,
        marks=mark_xfail_todo,
    ),
    ('groq', 'qwen/qwen3-32b', snapshot(('groq', 'qwen/qwen3-32b'))),
    ('gcp.vertex.agent', 'gemini-2.5-flash-preview-05-20', snapshot(('google', 'gemini-2.5-flash-preview'))),
    ('groq', 'llama-3.1-8b-instant', snapshot(('groq', 'llama-3.1-8b-instant'))),
    (
        'groq',
        'meta-llama/llama-4-scout-17b-16e-instruct',
        snapshot(('groq', 'meta-llama/llama-4-scout-17b-16e-instruct')),
    ),
    ('gemini', 'gemini-2.5-pro', snapshot(('google', 'gemini-2.5-pro'))),
    ('anthropic', 'claude-4-opus-20250514', snapshot(('anthropic', 'claude-opus-4-0'))),
    ('gcp.vertex.agent', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('gemini', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    ('openai', 'gpt-4-0613', snapshot(('openai', 'gpt-4'))),
    ('perplexity', 'sonar', snapshot(('perplexity', 'sonar'))),
    ('groq', 'deepseek-r1-distill-llama-70b', snapshot(('groq', 'deepseek-r1-distill-llama-70b'))),
    ('azure', 'gpt-4.1', snapshot(('azure', 'gpt-4.1'))),
    ('azure', 'gpt-4.1-2025-04-14', snapshot(('azure', 'gpt-4.1'))),
    ('openai', 'gpt-4-turbo', snapshot(('openai', 'gpt-4-turbo'))),
    pytest.param('cartesia', 'sonic-2', None, marks=mark_xfail_todo),
    pytest.param(
        'bedrock',
        'anthropic.claude-3-5-sonnet-20240620-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-sonnet-20240620-v1:0')),
    ),
    ('google-gla', 'gemini-2.0-flash-latest', snapshot(('google', 'gemini-2.0-flash'))),
    ('openai', 'o1', snapshot(('openai', 'o1'))),
    (
        'groq',
        'meta-llama/llama-4-maverick-17b-128e-instruct',
        snapshot(('groq', 'meta-llama/llama-4-maverick-17b-128e-instruct')),
    ),
    ('openai', 'gpt-4-turbo-2024-04-09', snapshot(('openai', 'gpt-4-turbo'))),
    ('gemini', 'gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('deepseek', 'deepseek-reasoner', snapshot(('deepseek', 'deepseek-reasoner'))),
    ('anthropic', 'claude-3-5-sonnet-20240620', snapshot(('anthropic', 'claude-3-5-sonnet'))),
    pytest.param(
        'bedrock',
        'arn:aws:bedrock:us-west-2:726623243771:inference-profile/us.anthropic.claude-sonnet-4-20250514-v1:0',
        None,
        marks=mark_xfail_todo,
    ),
    ('google-gla', 'gemini-2.5-pro-preview-03-25', snapshot(('google', 'gemini-2.5-pro'))),
    pytest.param(
        'bedrock',
        'us.anthropic.claude-3-5-sonnet-20240620-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-sonnet-20240620-v1:0')),
    ),
    pytest.param('bedrock', 'meta.llama3-1-70b-instruct-v1:0', snapshot(('aws', 'meta.llama3-1-70b-instruct-v1:0'))),
    ('google-vertex-search', 'gemini-2.5-flash', snapshot(('google', 'gemini-2.5-flash'))),
    pytest.param('deepgram', 'nova-3-general', None, marks=mark_xfail_todo),
    ('gemini', 'gemini-1.5-flash-latest', snapshot(('google', 'gemini-1.5-flash'))),
    ('groq', 'openai/gpt-oss-20b', snapshot(('groq', 'openai/gpt-oss-20b'))),
    ('openai', 'o1-2024-12-17', snapshot(('openai', 'o1'))),
    ('xai', 'grok-3-mini', snapshot(('x-ai', 'grok-3-mini'))),
    ('anthropic', 'claude-sonnet-4', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('openai', 'gpt-4-0125-preview', snapshot(('openai', 'gpt-4-turbo'))),
    pytest.param(
        'bedrock',
        'apac.anthropic.claude-3-5-sonnet-20241022-v2:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-sonnet-20241022-v2:0')),
    ),
    ('mistral_ai', 'mistral-large-2411', snapshot(('mistral', 'mistral-large'))),
    pytest.param('bedrock', 'us.amazon.nova-pro-v1:0', snapshot(('aws', 'amazon.nova-pro-v1:0'))),
    ('anthropic', 'claude-3-opus', snapshot(('anthropic', 'claude-3-opus-latest'))),
    pytest.param(
        'bedrock',
        'eu.anthropic.claude-3-7-sonnet-20250219-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-7-sonnet-20250219-v1:0')),
    ),
    ('mistral_ai', 'pixtral-large-2411', snapshot(('mistral', 'pixtral-large'))),
    ('mistral_ai', 'mistral-medium', snapshot(('mistral', 'mistral-medium-3-1'))),
    ('mistral_ai', 'devstral-small-2507', snapshot(('mistral', 'devstral-small'))),
    ('mistral_ai', 'labs-devstral-small-2512', snapshot(('mistral', 'devstral-small'))),
    pytest.param('perplexity', 'perplexity/sonar', None, marks=mark_xfail_todo),
    ('openrouter', 'google/gemini-2.0-flash-001', snapshot(('openrouter', 'google/gemini-2.0-flash-001'))),
    pytest.param('openrouter', 'openrouter/google/gemini-2.0-flash-001', None, marks=mark_xfail_todo),
    ('openai', 'ft:gpt-4o-2024-08-06:org-id::A112', snapshot(('openai', 'ft:gpt-4o'))),
    ('anthropic.messages', 'claude-opus-4-20250514', snapshot(('anthropic', 'claude-opus-4-0'))),
    ('mistral_ai', 'open-mistral-nemo', snapshot(('mistral', 'mistral-nemo'))),
    ('anthropic', 'claude-3-haiku-20240307', snapshot(('anthropic', 'claude-3-haiku'))),
    ('google-gla', 'gemini-2.5-pro-preview-06-05', snapshot(('google', 'gemini-2.5-pro'))),
    ('groq', 'gemma2-9b-it', snapshot(('groq', 'gemma2-9b-it'))),
    ('groq', 'openai/gpt-oss-120b', snapshot(('groq', 'openai/gpt-oss-120b'))),
    ('google-gla', 'gemini-2.0-flash-lite-preview-02-05', snapshot(('google', 'gemini-2.0-flash-lite'))),
    ('google-gla', 'gemini-2.5-pro-preview-05-06', snapshot(('google', 'gemini-2.5-pro'))),
    ('gcp.vertex.agent', 'gemini-2.5-flash-lite', snapshot(('google', 'gemini-2.5-flash-lite'))),
    ('google-gla', 'gemini-2.0-flash-lite-001', snapshot(('google', 'gemini-2.0-flash-lite'))),
    ('gemini', 'gemini-2.5-flash-lite-preview-06-17', snapshot(('google', 'gemini-2.5-flash-lite'))),
    ('openai', 'gpt-4-1106-preview', snapshot(('openai', 'gpt-4-turbo'))),
    ('azure', 'gpt-4.1-mini', snapshot(('azure', 'gpt-4.1-mini'))),
    ('azure', 'gpt-4.1-mini-2025-04-14', snapshot(('azure', 'gpt-4.1-mini'))),
    ('gemini', 'gemini-2.5-pro-preview-06-05', snapshot(('google', 'gemini-2.5-pro'))),
    (
        'openrouter',
        'mistralai/mistral-7b-instruct:free',
        snapshot(('openrouter', 'mistralai/mistral-7b-instruct:free')),
    ),
    ('mistral_ai', 'ministral-8b-2410', snapshot(('mistral', 'ministral-8b'))),
    ('openai', 'chatgpt-4o-latest', snapshot(('openai', 'chatgpt-4o-latest'))),
    ('gemini', 'gemini-2.5-flash-preview-05-20', snapshot(('google', 'gemini-2.5-flash-preview'))),
    (
        'openai',
        'ft:gpt-4o-2024-08-06:ting-ai:noob:B85223',
        snapshot(('openai', 'ft:gpt-4o')),
    ),
    pytest.param('aws.bedrock', 'us.amazon.nova-micro-v1:0', snapshot(('aws', 'amazon.nova-micro-v1:0'))),
    ('openai', 'gpt-4o-audio-preview', snapshot(('openai', 'gpt-4o-audio-preview'))),
    pytest.param('nebius', 'meta-llama/Llama-3.3-70B-Instruct', None, marks=mark_xfail_todo),
    ('google-gla', 'gemini-1.5-pro', snapshot(('google', 'gemini-1.5-pro'))),
    pytest.param('nebius', 'meta-llama/Meta-Llama-3.1-8B-Instruct', None, marks=mark_xfail_todo),
    ('openai', 'o4-mini-deep-research', snapshot(('openai', 'o4-mini-deep-research'))),
    pytest.param('nebius', 'deepseek-ai/DeepSeek-R1-0528', None, marks=mark_xfail_todo),
    ('openai.chat', 'o3-mini-2025-01-31', snapshot(('openai', 'o3-mini'))),
    ('openai.chat', 'o3-mini', snapshot(('openai', 'o3-mini'))),
    ('openrouter', 'deepseek/deepseek-chat-v3-0324', snapshot(('openrouter', 'deepseek/deepseek-chat-v3-0324'))),
    ('openrouter', 'deepseek/deepseek-v3.2', snapshot(('openrouter', 'deepseek/deepseek-v3.2'))),
    pytest.param('nebius', 'nebius/deepseek-ai/DeepSeek-R1-0528', None, marks=mark_xfail_todo),
    pytest.param('nebius', 'llama-3.1-8b-instant', None, marks=mark_xfail_todo),
    pytest.param('litellm', 'gpt-4o-mini-2024-07-18', None, marks=mark_xfail_todo),
    pytest.param('litellm', 'gpt-4o-mini', None, marks=mark_xfail_todo),
    ('mistral_ai', 'mistral-embed', snapshot(('mistral', 'mistral-embed'))),
    pytest.param('openrouter', 'anthropic/claude-sonnet-4', None, marks=mark_xfail_todo),
    pytest.param('openrouter', 'google/gemini-2.5-flash', None, marks=mark_xfail_todo),
    ('perplexity', 'sonar-pro', snapshot(('perplexity', 'sonar-pro'))),
    pytest.param('nebius', 'nebius/meta-llama/Llama-3.3-70B-Instruct', None, marks=mark_xfail_todo),
    pytest.param('perplexity', 'perplexity/sonar-pro', None, marks=mark_xfail_todo),
    ('mistral_ai', 'mistral-medium-2505', snapshot(('mistral', 'mistral-medium-3-1'))),
    ('google-gla', 'gemini-2.5-flash-preview-04-17', snapshot(('google', 'gemini-2.5-flash-preview'))),
    ('groq', 'meta-llama/llama-guard-4-12b', snapshot(('groq', 'meta-llama/llama-guard-4-12b'))),
    ('azure', 'o3-mini', snapshot(('azure', 'o3-mini'))),
    pytest.param(
        'bedrock',
        'us.anthropic.claude-3-5-sonnet-20241022-v2:0',
        snapshot(('aws', 'regional.anthropic.claude-3-5-sonnet-20241022-v2:0')),
    ),
    ('google-gla', 'gemini-1.5-pro-002', snapshot(('google', 'gemini-1.5-pro'))),
    ('groq', 'llama3-70b-8192', snapshot(('groq', 'llama3-70b-8192'))),
    ('azure', 'o4-mini', snapshot(('azure', 'o4-mini'))),
    pytest.param('nebius', 'llama-3.3-70b-versatile', None, marks=mark_xfail_todo),
    pytest.param('openrouter', 'openai/gpt-oss-120b', None, marks=mark_xfail_todo),
    ('google-gla', 'gemini-2.0-flash-exp', snapshot(('google', 'gemini-2.0-flash'))),
    ('deepseek', 'deepseek-chat', snapshot(('deepseek', 'deepseek-chat'))),
    ('azure', 'DeepSeek-R1-0528', snapshot(('azure', 'deepseek-reasoner'))),
    # Azure AI Foundry marketplace models priced through the origin provider (#455)
    ('azure', 'Kimi-K2.6-1', snapshot(('azure', 'kimi-k2.6'))),
    ('azure', 'grok-4.3', snapshot(('azure', 'grok-4.3'))),
    ('azure', 'DeepSeek-V4-Pro', snapshot(('azure', 'deepseek-v4-pro'))),
    pytest.param('bedrock', 'us.amazon.nova-lite-v1:0', snapshot(('aws', 'amazon.nova-lite-v1:0'))),
    ('mistral_ai', 'magistral-small-2507', snapshot(('mistral', 'magistral-small'))),
    pytest.param(
        'bedrock',
        'arn:aws:bedrock:us-west-2:726623243771:inference-profile/us.anthropic.claude-3-7-sonnet-20250219-v1:0',
        None,
        marks=mark_xfail_todo,
    ),
    pytest.param('nebius', 'Qwen/Qwen3-32B', None, marks=mark_xfail_todo),
    ('gemini', 'models/gemini-2.5-flash-preview-05-20', snapshot(('google', 'gemini-2.5-flash-preview'))),
    pytest.param(
        'bedrock',
        'anthropic.claude-sonnet-4-20250514-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-sonnet-4-20250514-v1:0')),
    ),
    ('groq', 'llama3-8b-8192', snapshot(('groq', 'llama3-8b-8192'))),
    ('anthropic', "claude-sonnet-4-0'", snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('openai', 'gpt-3.5-turbo-instruct', snapshot(('openai', 'gpt-3.5-turbo-instruct'))),
    ('google', 'gemini/gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('google', 'gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('anthropic', 'claude-4-sonnet-latest', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('vertex_ai', 'gemini-2.5-flash-lite', snapshot(('google', 'gemini-2.5-flash-lite'))),
    ('openai', 'gpt-4o-realtime', snapshot(('openai', 'gpt-4o-realtime-preview'))),
    ('azure', 'DeepSeek-r1-0528', snapshot(('azure', 'deepseek-reasoner'))),
    ('google-vertex', 'gemini-1.5-pro-002', snapshot(('google', 'gemini-1.5-pro'))),
    ('gemini', 'gemini-2.0-flash-001', snapshot(('google', 'gemini-2.0-flash'))),
    ('mistral_ai', 'mistral-7b', snapshot(('mistral', 'mistral-7b'))),
    ('mistral_ai', 'mistral-large', snapshot(('mistral', 'mistral-large'))),
    ('azure', 'deepseek-r1', snapshot(('azure', 'deepseek-reasoner'))),
    pytest.param('deepinfra', 'deepseek-ai/DeepSeek-R1-0528', None, marks=mark_xfail_todo),
    pytest.param('deepinfra', 'deepinfra/deepseek-ai/DeepSeek-R1-0528', None, marks=mark_xfail_todo),
    pytest.param('perplexity', 'perplexity/sonar-deep-research', None, marks=mark_xfail_todo),
    pytest.param('huggingface', 'moonshotai/Kimi-K2-Instruct', None, marks=mark_xfail_todo),
    ('perplexity', 'sonar-deep-research', snapshot(('perplexity', 'sonar-deep-research'))),
    ('anthropic', 'claude-4-sonnet', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    pytest.param('bedrock', 'meta.llama3-70b-instruct-v1:0', snapshot(('aws', 'meta.llama3-70b-instruct-v1:0'))),
    pytest.param('bedrock', 'meta.llama3-2-90b-instruct-v1:0', snapshot(('aws', 'meta.llama3-2-90b-instruct-v1:0'))),
    ('mistral_ai', 'magistral-medium', snapshot(('mistral', 'magistral-medium'))),
    ('gcp.vertex.agent', 'gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('google-gla', 'gemma-3n-e4b-it', snapshot(('google', 'gemma-3n'))),
    ('google-gla', 'gemma-4-31b-it', snapshot(('google', 'gemma-4-31b-it'))),
    ('google-vertex', 'gemma-4-26b-a4b-it', snapshot(('google', 'gemma-4-26b-a4b-it'))),
    ('google-vertex', 'gemma-4-26b-a4b-it-maas', snapshot(('google', 'gemma-4-26b-a4b-it-maas'))),
    ('openrouter', 'google/gemma-4-31b-it', snapshot(('openrouter', 'google/gemma-4-31b-it'))),
    ('google-gla', 'gemini-2.5-flash-latest', snapshot(('google', 'gemini-2.5-flash'))),
    pytest.param(
        'bedrock',
        'anthropic.claude-3-sonnet-20240229-v1:0',
        snapshot(('aws', 'regional.anthropic.claude-3-sonnet-20240229-v1:0')),
    ),
    ('anthropic', 'Claude-Sonnet-4', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('anthropic', 'claude-sonnet-4', snapshot(('anthropic', 'claude-sonnet-4-0'))),
    ('xai', 'grok-4-0709', snapshot(('x-ai', 'grok-4-0709'))),
    ('google-gla', 'gemini-2.0-flash-exp:free', snapshot(('google', 'gemini-2.0-flash'))),
    ('google-gla', 'google-gla:gemini-2.0-flash', snapshot(('google', 'gemini-2.0-flash'))),
    ('mistral_ai', 'Mixtral-8x7B-v0.1', snapshot(('mistral', 'mixtral-8x7b'))),
    ('anthropic', 'claude-3-7-sonnet', snapshot(('anthropic', 'claude-3-7-sonnet-latest'))),
    pytest.param('openrouter', 'qwen/qwen3-coder', None, marks=mark_xfail_todo),
    pytest.param(
        'bedrock',
        'us.meta.llama4-maverick-17b-instruct-v1',
        snapshot(('aws', 'meta.llama4-maverick-17b-instruct-v1:0')),
    ),
    pytest.param('deepinfra', 'Qwen/Qwen3-32B', None, marks=mark_xfail_todo),
    ('openai', 'o3-pro', snapshot(('openai', 'o3-pro'))),
    ('anthropic', 'claude-3-haiku', snapshot(('anthropic', 'claude-3-haiku'))),
    ('anthropic', 'claude-3.7-sonnet', snapshot(('anthropic', 'claude-3-7-sonnet-latest'))),
    ('cohere_chat', 'command-a-03-2025', snapshot(('cohere', 'command-a'))),
    ('google-vertex', 'gemini-1.5-flash', snapshot(('google', 'gemini-1.5-flash'))),
    pytest.param(
        'bedrock',
        'bedrock:us.meta.llama4-maverick-17b-instruct-v1:0',
        None,
        marks=mark_xfail_todo,
    ),
    ('gemini', 'gemini-1.5-pro', snapshot(('google', 'gemini-1.5-pro'))),
    (
        'google-gla',
        'gemini-2.5-progoogle-gla:gemini-2.5-flashgoogle-gla:gemini-2.5-flash-litegoogle-gla:gemini-2.0-flashgoogle-gla:gemini-2.0-flash-litegithub:gpt-4.1github:gpt-4.1-minigithub:gpt-4ogithub:gpt-4o-minigithub:gpt-3.5-turbogithub:gpt-3.5-turbo-instruct',
        snapshot(('google', 'gemini-2.0-flash-lite')),
    ),
    ('google-vertex', 'claude-sonnet-4@20250514', snapshot(('google', 'claude-4-sonnet'))),
    pytest.param('google-gla', 'gemini-2.5-flash-nano', None, marks=pytest.mark.xfail(reason='prices not found')),
    pytest.param(
        'together_ai',
        'meta-llama/Llama-3.3-70B-Instruct-Turbo',
        snapshot(('together', 'meta-llama/Llama-3.3-70B-Instruct-Turbo')),
    ),
    ('openai', 'gpt-4o-mini-realtime-preview', snapshot(('openai', 'gpt-4o-mini-realtime-preview'))),
    ('google-vertex', 'gemini-1.5-flash-002', snapshot(('google', 'gemini-1.5-flash'))),
    ('gemini', 'gemini-1.5-pro-002', snapshot(('google', 'gemini-1.5-pro'))),
    pytest.param('deepinfra', 'zai-org/GLM-4.5', None, marks=mark_xfail_todo),
    pytest.param('deepinfra', 'Qwen/Qwen3-235B-A22B', None, marks=mark_xfail_todo),
    pytest.param('openrouter', 'deepseek/deepseek-r1-0528', None, marks=mark_xfail_todo),
    pytest.param('huggingface', 'moonshotai/kimi-k2-instruct', None, marks=mark_xfail_todo),
    ('google-vertex', 'gemini-2.5-pro-preview-03-25', snapshot(('google', 'gemini-2.5-pro'))),
    pytest.param('deepinfra', 'qwen/qwen3-32b', None, marks=mark_xfail_todo),
    ('anthropic', 'claude-sonnet-3.7', snapshot(('anthropic', 'claude-3-7-sonnet-latest'))),
    ('openai', 'o4-mini-high', snapshot(('openai', 'o4-mini'))),
    ('openai', 'gpt-5-nano-2025-08-07', snapshot(('openai', 'gpt-5-nano'))),
    ('openai', 'gpt-5.4', snapshot(('openai', 'gpt-5.4'))),
    ('openai', 'gpt-5.4-2026-03-05', snapshot(('openai', 'gpt-5.4'))),
    ('openai', 'gpt-5-4', snapshot(('openai', 'gpt-5.4'))),
    ('openai', 'gpt-5-4-2026-03-05', snapshot(('openai', 'gpt-5.4'))),
    ('bedrock', 'openai.gpt-5.4', snapshot(('aws', 'openai.gpt-5.4'))),
    ('bedrock', 'openai.gpt-5.5', snapshot(('aws', 'openai.gpt-5.5'))),
    ('openai', 'gpt-5.4-pro', snapshot(('openai', 'gpt-5.4-pro'))),
    ('openai', 'gpt-5.4-pro-2026-03-05', snapshot(('openai', 'gpt-5.4-pro'))),
    ('openai', 'gpt-5-4-pro', snapshot(('openai', 'gpt-5.4-pro'))),
    ('openai', 'gpt-5-4-pro-2026-03-05', snapshot(('openai', 'gpt-5.4-pro'))),
    ('openai', 'gpt-5.4-mini', snapshot(('openai', 'gpt-5.4-mini'))),
    ('openai', 'gpt-5.4-mini-2026-03-17', snapshot(('openai', 'gpt-5.4-mini'))),
    ('openai', 'gpt-5-4-mini', snapshot(('openai', 'gpt-5.4-mini'))),
    ('openai', 'gpt-5-4-mini-2026-03-17', snapshot(('openai', 'gpt-5.4-mini'))),
    ('openai', 'gpt-5.4-nano', snapshot(('openai', 'gpt-5.4-nano'))),
    ('openai', 'gpt-5.4-nano-2026-03-17', snapshot(('openai', 'gpt-5.4-nano'))),
    ('openai', 'gpt-5-4-nano', snapshot(('openai', 'gpt-5.4-nano'))),
    ('openai', 'gpt-5-4-nano-2026-03-17', snapshot(('openai', 'gpt-5.4-nano'))),
    ('openai', 'gpt-5.6', snapshot(('openai', 'gpt-5.6-sol'))),
    ('openai', 'gpt-5-6', snapshot(('openai', 'gpt-5.6-sol'))),
    ('openai', 'gpt-5.6-sol', snapshot(('openai', 'gpt-5.6-sol'))),
    ('openai', 'gpt-5-6-sol', snapshot(('openai', 'gpt-5.6-sol'))),
    ('openai', 'gpt-5.6-terra', snapshot(('openai', 'gpt-5.6-terra'))),
    ('openai', 'gpt-5-6-terra', snapshot(('openai', 'gpt-5.6-terra'))),
    ('openai', 'gpt-5.6-luna', snapshot(('openai', 'gpt-5.6-luna'))),
    ('openai', 'gpt-5-6-luna', snapshot(('openai', 'gpt-5.6-luna'))),
    ('openrouter', 'x-ai/grok-4.3-20260430', snapshot(('openrouter', 'x-ai/grok-4.3'))),
    ('xai', 'x-ai/grok-4.3-20260430', snapshot(('x-ai', 'grok-4.3'))),
    ('openrouter', 'google/gemini-3.5-flash-20260519', snapshot(('openrouter', 'google/gemini-3.5-flash'))),
    ('openai', 'gpt-5.2-20251211', snapshot(('openai', 'gpt-5.2'))),
    ('openai', 'gpt-5-2-20251211', snapshot(('openai', 'gpt-5.2'))),
    ('azure', 'gpt-4.1-20250414', snapshot(('azure', 'gpt-4.1'))),
    pytest.param('openrouter', 'moonshotai/kimi-k2', None, marks=mark_xfail_todo),
    pytest.param('bedrock', 'writer.palmyra-x4-v1:0', snapshot(('aws', 'writer.palmyra-x4-v1:0'))),
    pytest.param('bedrock', 'us.writer.palmyra-x4-v1:0', snapshot(('aws', 'writer.palmyra-x4-v1:0'))),
    pytest.param('bedrock', 'writer.palmyra-x5-v1:0', snapshot(('aws', 'writer.palmyra-x5-v1:0'))),
    pytest.param('bedrock', 'us.writer.palmyra-x5-v1:0', snapshot(('aws', 'writer.palmyra-x5-v1:0'))),
]


@pytest.mark.parametrize('provider_ref,model_ref,expected', test_cases)
def test_model_matching(provider_ref: str, model_ref: str, expected: str):
    provider = find_provider_by_id(providers, provider_ref)
    assert provider is not None
    model = provider.find_model(model_ref, all_providers=providers)
    assert model is not None, (provider.id, model_ref, expected)

    assert (provider.id, model.id) == expected


def test_fallback_tries_all_providers():
    """Test that fallback iterates through all providers until finding a match.

    This tests the case where the first fallback provider doesn't have the model,
    but a subsequent fallback provider does. Azure's fallback_model_providers starts with ['openai', 'anthropic'],
    so for a Claude model, it should skip openai and find it via anthropic.
    """
    azure = find_provider_by_id(providers, 'azure')
    assert azure is not None
    assert azure.fallback_model_providers == ['openai', 'anthropic', 'deepseek', 'x-ai', 'moonshotai']

    # Azure doesn't have claude-sonnet-4 directly, openai doesn't have it either,
    # but anthropic does - so fallback should find it
    model = azure.find_model('claude-sonnet-4-20250514', all_providers=providers)
    assert model is not None, 'Fallback should have found claude-sonnet via anthropic'
    assert model.id == 'claude-sonnet-4-0'


def test_exact_fallback_match_precedes_normalized_fallback_match():
    """An exact compact ID is safer than a normalized alias in an earlier fallback provider."""
    from genai_prices.types import ClauseEquals, ModelInfo, Provider

    normalized_provider = Provider(
        id='normalized-provider',
        name='Normalized Provider',
        api_pattern='normalized.example.com',
        models=[ModelInfo(id='normalized-model', match=ClauseEquals(equals='model-2025-02-28'))],
    )
    exact_provider = Provider(
        id='exact-provider',
        name='Exact Provider',
        api_pattern='exact.example.com',
        models=[ModelInfo(id='exact-model', match=ClauseEquals(equals='model-20250228'))],
    )
    main_provider = Provider(
        id='main-provider',
        name='Main Provider',
        api_pattern='main.example.com',
        fallback_model_providers=['normalized-provider', 'exact-provider'],
        models=[],
    )

    model = main_provider.find_model(
        'model-20250228', all_providers=[main_provider, normalized_provider, exact_provider]
    )

    assert model is not None
    assert model.id == 'exact-model'


def test_find_model_directly_in_provider():
    """Test that models can be found directly in a provider that has fallback configured."""
    azure = find_provider_by_id(providers, 'azure')
    assert azure is not None

    # Azure has its own gpt-4.1 model directly available
    model = azure.find_model('gpt-4.1', all_providers=providers)
    assert model is not None
    assert model.id == 'gpt-4.1'


def test_fallback_when_model_not_found_directly():
    """Test that fallback works when model is not found in the main provider."""
    from genai_prices.types import ClauseEquals, ModelInfo, ModelPrice, Provider

    # Create mock providers to test fallback
    fallback_provider = Provider(
        id='fallback-provider',
        name='Fallback Provider',
        api_pattern='fallback.example.com',
        models=[
            ModelInfo(
                id='fallback-model',
                match=ClauseEquals(equals='fallback-model'),
                prices=ModelPrice(input_mtok=Decimal('1'), output_mtok=Decimal('2')),
            ),
        ],
    )

    main_provider = Provider(
        id='main-provider',
        name='Main Provider',
        api_pattern='main.example.com',
        fallback_model_providers=['fallback-provider'],
        models=[
            ModelInfo(
                id='main-model',
                match=ClauseEquals(equals='main-model'),
                prices=ModelPrice(input_mtok=Decimal('1'), output_mtok=Decimal('2')),
            ),
        ],
    )

    all_providers = [main_provider, fallback_provider]

    # Should find model in main provider directly
    main_model = main_provider.find_model('main-model', all_providers=all_providers)
    assert main_model is not None
    assert main_model.id == 'main-model'

    # Should fallback to find model in fallback provider
    fallback_model = main_provider.find_model('fallback-model', all_providers=all_providers)
    assert fallback_model is not None
    assert fallback_model.id == 'fallback-model'

    # Should return None for non-existent model
    non_existent = main_provider.find_model('non-existent', all_providers=all_providers)
    assert non_existent is None


def test_missing_fallback_provider_returns_none():
    """Test that a missing fallback provider is ignored."""
    from genai_prices.types import Provider

    main_provider = Provider(
        id='main-provider',
        name='Main Provider',
        api_pattern='main.example.com',
        fallback_model_providers=['missing-provider'],
        models=[],
    )

    assert main_provider.find_model('missing-model', all_providers=[main_provider]) is None


def test_prioritize_direct_match_over_fallback():
    """Test that direct matches are prioritized over fallback matches."""
    from genai_prices.types import ClauseEquals, ModelInfo, ModelPrice, Provider

    # Both providers have a model with the same match pattern
    fallback_provider = Provider(
        id='fallback-provider',
        name='Fallback Provider',
        api_pattern='fallback.example.com',
        models=[
            ModelInfo(
                id='shared-model-fallback',
                match=ClauseEquals(equals='shared-model'),
                prices=ModelPrice(input_mtok=Decimal('10'), output_mtok=Decimal('20')),
            ),
        ],
    )

    main_provider = Provider(
        id='main-provider',
        name='Main Provider',
        api_pattern='main.example.com',
        fallback_model_providers=['fallback-provider'],
        models=[
            ModelInfo(
                id='shared-model-main',
                match=ClauseEquals(equals='shared-model'),
                prices=ModelPrice(input_mtok=Decimal('1'), output_mtok=Decimal('2')),
            ),
        ],
    )

    all_providers = [main_provider, fallback_provider]

    # Should find the main provider's version, not the fallback
    model = main_provider.find_model('shared-model', all_providers=all_providers)
    assert model is not None
    assert model.id == 'shared-model-main'


def test_chained_fallbacks_one_step():
    """Test that chained fallbacks work (one step only)."""
    from genai_prices.types import ClauseEquals, ModelInfo, ModelPrice, Provider

    second_provider = Provider(
        id='second-provider',
        name='Second Provider',
        api_pattern='second.example.com',
        models=[
            ModelInfo(
                id='third-model',
                match=ClauseEquals(equals='third-model'),
                prices=ModelPrice(input_mtok=Decimal('1'), output_mtok=Decimal('2')),
            ),
        ],
    )

    first_provider = Provider(
        id='first-provider',
        name='First Provider',
        api_pattern='first.example.com',
        fallback_model_providers=['second-provider'],
        models=[],
    )

    all_providers = [first_provider, second_provider]

    # Should chain through second provider to find model
    model = first_provider.find_model('third-model', all_providers=all_providers)
    assert model is not None
    assert model.id == 'third-model'


def test_azure_fallback_to_openai_real_data():
    """Test real world scenario: Azure falls back to OpenAI.

    This test verifies that Azure can find OpenAI models through fallback.
    We use gpt-4o-mini as the test model since it exists in OpenAI but not in Azure's
    direct model list. If this test fails because Azure added gpt-4o-mini directly,
    update the test to use a different OpenAI-exclusive model.
    """
    azure = find_provider_by_id(providers, 'azure')
    openai = find_provider_by_id(providers, 'openai')
    assert azure is not None
    assert openai is not None
    assert azure.fallback_model_providers is not None and 'openai' in azure.fallback_model_providers

    # Find a model that exists in OpenAI
    openai_model = openai.find_model('gpt-4o-mini', all_providers=providers)
    assert openai_model is not None

    # Azure should NOT have it directly (without fallback)
    # Pass all_providers=None to disable fallback and check only Azure's direct models
    direct_match = azure.find_model('gpt-4o-mini', all_providers=None)
    assert direct_match is None, (
        'gpt-4o-mini was found directly in Azure. Please update this test to use a different OpenAI-exclusive model.'
    )

    # But Azure should find it via fallback to OpenAI
    fallback_match = azure.find_model('gpt-4o-mini', all_providers=providers)
    assert fallback_match is not None
    assert fallback_match.id == openai_model.id


def test_litellm_provider_id():
    """Test that litellm provider_id works by extracting actual provider from model name prefix."""
    snapshot = DataSnapshot(providers=providers, from_auto_update=False)

    # Test with prefixed model names - should extract provider from prefix
    provider, model = snapshot.find_provider_model('openai/gpt-4.1', None, 'litellm', None)
    assert provider.id == 'openai'
    assert model.id == 'gpt-4.1'

    provider, model = snapshot.find_provider_model('anthropic/claude-3-5-sonnet-20241022', None, 'litellm', None)
    assert provider.id == 'anthropic'
    assert model.id == 'claude-3-5-sonnet'

    # Test with non-prefixed model names - should fall back to model matching
    provider, model = snapshot.find_provider_model('gpt-4o-mini', None, 'litellm', None)
    assert provider.id == 'openai'
    assert model.id == 'gpt-4o-mini'

    provider, model = snapshot.find_provider_model('gpt-4o-mini-2024-07-18', None, 'litellm', None)
    assert provider.id == 'openai'
    assert model.id == 'gpt-4o-mini'


@pytest.mark.parametrize(
    ('provider_id', 'model_ref', 'expected_provider', 'provider_model', 'context_window'),
    [
        (
            'bedrock',
            'global.anthropic.claude-sonnet-5-v1:0',
            'aws',
            'global.anthropic.claude-sonnet-5-v1:0',
            1_000_000,
        ),
        ('azure', 'o1', 'azure', 'o1', 200_000),
        ('azure', 'o1-preview', 'azure', 'o1-preview', 128_000),
        ('openai', 'o1-preview', 'openai', 'o1-preview', 128_000),
        ('openai', 'o1-preview-2024-09-12', 'openai', 'o1-preview', 128_000),
        ('google-vertex', 'claude-sonnet-4-6', 'google', 'claude-sonnet-4-6', 1_000_000),
        ('fireworks', 'accounts/fireworks/models/deepseek-v4-pro', 'fireworks', 'deepseek-v4-pro', 1_048_576),
        # deliberately windowless: OpenRouter serves this model from endpoints with differing context
        # lengths, so no single value is true — see the record's comment in openrouter.yml
        ('openrouter', 'deepseek/deepseek-v4-pro', 'openrouter', 'deepseek/deepseek-v4-pro', None),
        # direct value from OpenRouter's /models API (`context_length`), endpoint-unanimous
        ('openrouter', 'deepseek/deepseek-v3.2-exp', 'openrouter', 'deepseek/deepseek-v3.2-exp', 163_840),
        # the o1 record also matches the retired o1-preview aliases (128K vs o1's 200K), so it must
        # not claim either window — a 200,000 here would mis-size o1-preview requests
        ('openrouter', 'o1-preview', 'openrouter', 'openai/o1', None),
        # Novita's own catalog (`context_size`), corroborated by OpenRouter's Novita endpoint —
        # Novita serves this model at 12,288, far below other hosts' 131,072
        ('novita', 'meta-llama/llama-3.3-70b-instruct', 'novita', 'meta-llama/llama-3.3-70b-instruct', 12_288),
        ('novita', 'deepseek/deepseek-r1', 'novita', 'deepseek/deepseek-r1', 64_000),
        # no longer in Novita's live catalog, so there is no source for a window
        ('novita', 'meta-llama/llama-3.1-70b-instruct', 'novita', 'meta-llama/llama-3.1-70b-instruct', None),
        # Mistral's own catalog (`max_context_length`), corroborated by OpenRouter's Mistral endpoints
        ('mistral', 'mistral-small-2603', 'mistral', 'mistral-small-2603', 262_144),
        # rolling -latest aliases have pointed to models with different windows (128k then 262,144
        # per Mistral's model docs), so their records must not claim either value
        ('mistral', 'mistral-small-latest', 'mistral', 'mistral-small-latest', None),
        ('mistral', 'ministral-8b-latest', 'mistral', 'ministral-8b-latest', None),
        # the codestral record also matches the retired codestral-2501 alias, whose window was the
        # same 256k (per Mistral's Codestral 25.01 announcement), so the shared value is true for both
        ('mistral', 'codestral-2501', 'mistral', 'codestral', 256_000),
        # the mistral-large record also matches the retired 131,072 mistral-large-2407/2411 aliases
        # vs mistral-large-latest's 262,144, so it must not claim either window
        ('mistral', 'mistral-large-2407', 'mistral', 'mistral-large', None),
        # starts_with match catches the retired 40k magistral releases vs latest's 262,144
        ('mistral', 'magistral-medium-2506', 'mistral', 'magistral-medium', None),
        # Groq's own catalog (`context_window`)
        ('groq', 'qwen/qwen3-32b', 'groq', 'qwen/qwen3-32b', 131_072),
        # no longer in Groq's live catalog, so there is no source for a window
        ('groq', 'llama-3.3-70b-versatile', 'groq', 'llama-3.3-70b-versatile', None),
        # OpenAI's model docs pages state each context window; corroborated by OpenRouter's
        # OpenAI-served endpoints for o1-pro/o3-pro/gpt-audio
        ('openai', 'o3-pro', 'openai', 'o3-pro', 200_000),
        ('openai', 'chatgpt-4o-latest', 'openai', 'chatgpt-4o-latest', 128_000),
        # the record also matches gpt-realtime-2.1-mini (128,000) vs gpt-realtime-mini's 32,000,
        # so it must not claim either window
        ('openai', 'gpt-realtime-2.1-mini', 'openai', 'gpt-realtime-mini', None),
        # AWS Bedrock model cards state each context window ("Context window: 300K tokens" etc.)
        ('bedrock', 'amazon.nova-pro-v1:0', 'aws', 'amazon.nova-pro-v1:0', 300_000),
        ('bedrock', 'us.amazon.nova-2-lite-v1:0', 'aws', 'regional.amazon.nova-2-lite-v1:0', 1_000_000),
        # AWS serves this below the model's native 256K — the card states 128K
        ('bedrock', 'qwen.qwen3-coder-480b-a35b-v1:0', 'aws', 'qwen.qwen3-coder-480b-a35b-v1:0', 128_000),
        # AWS's card states 272K with max output N/A — the GPT-5 family's input-only cap, so the
        # total-window framing is unclear and the record stays windowless
        ('bedrock', 'openai.gpt-5.4', 'aws', 'openai.gpt-5.4', None),
        # Microsoft's own model cards and the Azure model catalog state each context window;
        # "128K" resolves to 131,072 per Microsoft's own config.json (max_position_embeddings)
        ('azure', 'phi-4', 'azure', 'phi-4', 16_384),
        ('azure', 'phi-4-mini-instruct', 'azure', 'phi-4-mini-instruct', 131_072),
        ('azure', 'mai-ds-r1:free', 'azure', 'mai-ds-r1:free', 163_840),
        # withdrawn by Microsoft in April 2024; no Microsoft statement of its window survives
        ('azure', 'wizardlm-2-8x22b', 'azure', 'wizardlm-2-8x22b', None),
        # MiniMax's platform doc states 1,000,192 as the total input+output cap per request
        ('minimax', 'minimax-01', 'minimax', 'minimax-01', 1_000_192),
        # MiniMax states only separate input/output caps for M1, never a total window
        ('minimax', 'minimax-m1', 'minimax', 'minimax-m1', None),
        # the kimi-k2 family spans 128k (0711) and 256k (0905) windows, so the bare name gets none
        ('moonshotai', 'kimi-k2', 'moonshotai', 'kimi-k2', None),
        # Perplexity's model cards state each context length ("128K context length" etc.)
        ('perplexity', 'sonar-pro', 'perplexity', 'sonar-pro', 200_000),
        ('perplexity', 'sonar', 'perplexity', 'sonar', 128_000),
        # removed from the Perplexity API 2025-12-15; no live statement of its window survives
        ('perplexity', 'sonar-reasoning', 'perplexity', 'sonar-reasoning', None),
        # docs.x.ai model pages state each context window ("Context window: N tokens")
        ('x-ai', 'grok-4.20', 'x-ai', 'grok-4.20', 1_000_000),
        ('x-ai', 'grok-build-0.1', 'x-ai', 'grok-build-0.1', 256_000),
        # xAI states no context window for its voice models, and grok-voice-latest is a rolling
        # alias that repointed to a different model on 2026-08-05
        ('x-ai', 'grok-voice-latest', 'x-ai', 'grok-voice-latest', None),
        # DeepSeek's API pricing pages state "128K" context length for the V3.x era; read decimal
        # for consistency with the file's existing 64K/1M records (the HF configs' 163,840 is
        # checkpoint capacity, not what DeepSeek's API serves)
        ('deepseek', 'deepseek-v3.2', 'deepseek', 'deepseek-v3.2', 128_000),
        ('deepseek', 'deepseek-v3.2-exp', 'deepseek', 'deepseek-v3.2-exp', 128_000),
        ('deepseek', 'deepseek-v3.1-terminus', 'deepseek', 'deepseek-v3.1-terminus', 128_000),
    ],
)
def test_model_has_effective_context_window(
    provider_id: str, model_ref: str, expected_provider: str, provider_model: str, context_window: int | None
):
    snapshot = DataSnapshot(providers=providers, from_auto_update=False)

    provider, model = snapshot.find_provider_model(model_ref, None, provider_id, None)

    assert provider.id == expected_provider
    assert model.id == provider_model
    assert model.context_window == context_window


def test_compact_dated_model_ref_normalized():
    """Compact dated refs from LiteLLM/OpenRouter (e.g. `gpt-5.2-20251211`) fall back to the dashed alias."""
    from genai_prices.types import _normalize_compact_dated_ref

    snapshot = DataSnapshot(providers=providers, from_auto_update=False)
    provider, model = snapshot.find_provider_model('openai/gpt-5.2-20251211', None, 'litellm', None)
    assert (provider.id, model.id) == ('openai', 'gpt-5.2')

    # a ref that already matches is unaffected by the normalization fallback
    openai = find_provider_by_id(providers, 'openai')
    assert openai is not None
    assert openai.find_model('gpt-5.2-2025-12-11', all_providers=providers) is not None

    # a model that matches on the compact date form (Bedrock `contains`) is returned as-is, not normalized away
    aws = find_provider_by_id(providers, 'aws')
    assert aws is not None
    haiku = aws.find_model('claude-3-5-haiku-20241022', all_providers=providers)
    assert haiku is not None and haiku.id == 'regional.anthropic.claude-3-5-haiku-20241022-v1:0'

    assert _normalize_compact_dated_ref('gpt-5.2-20251211') == 'gpt-5.2-2025-12-11'
    assert _normalize_compact_dated_ref('claude-3-5-haiku-20241022') == 'claude-3-5-haiku-2024-10-22'
    assert _normalize_compact_dated_ref('model-20240229') == 'model-2024-02-29'
    # suffixes that aren't valid calendar dates are left untouched
    assert _normalize_compact_dated_ref('gpt-4o-12345678') == 'gpt-4o-12345678'
    assert _normalize_compact_dated_ref('gpt-4o-20251301') == 'gpt-4o-20251301'
    assert _normalize_compact_dated_ref('gpt-4o-20250230') == 'gpt-4o-20250230'


def test_litellm_unknown_prefix_falls_back_to_model_matching_error():
    snapshot = DataSnapshot(providers=providers, from_auto_update=False)

    with pytest.raises(LookupError, match="Unable to find provider with model matching 'missing/gpt-4o'"):
        snapshot.find_provider_model('missing/gpt-4o', None, 'litellm', None)


SHARED_MODEL_REF = 'claude-opus-4-6'


def test_provider_specific_extraction_does_not_affect_unqualified_lookup():
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    baseline_snapshot = DataSnapshot(providers=providers, from_auto_update=False)
    baseline = baseline_snapshot.calc(usage, SHARED_MODEL_REF, None, None, PRICES_AS_OF)

    snapshot_after_google_lookup = DataSnapshot(providers=providers, from_auto_update=False)
    extracted = snapshot_after_google_lookup.extract_usage(
        {
            'modelVersion': SHARED_MODEL_REF,
            'usageMetadata': {'promptTokenCount': 1, 'candidatesTokenCount': 1},
        },
        provider_id='google',
    )
    assert extracted.provider.id != baseline.provider.id

    after = snapshot_after_google_lookup.calc(usage, SHARED_MODEL_REF, None, None, PRICES_AS_OF)

    assert after.provider.id == baseline.provider.id
    assert after.total_price == baseline.total_price


def test_lookup_with_resolved_provider_is_cached(monkeypatch: pytest.MonkeyPatch):
    stored_google_provider = find_provider_by_id(providers, 'google')
    assert stored_google_provider is not None
    google_provider = replace(stored_google_provider)
    find_model = Mock(wraps=google_provider.find_model)
    monkeypatch.setattr(google_provider, 'find_model', find_model)
    snapshot = DataSnapshot(providers=providers, from_auto_update=False)

    snapshot.find_provider_model(SHARED_MODEL_REF, google_provider, None, None)
    snapshot.find_provider_model(SHARED_MODEL_REF, google_provider, None, None)

    find_model.assert_called_once_with(SHARED_MODEL_REF, all_providers=providers)


def test_find_provider_caches_successful_resolution():
    model_match = Mock()
    model_match.is_match.return_value = True
    provider = replace(providers[0], model_match=model_match)
    snapshot = DataSnapshot(providers=[provider], from_auto_update=False)

    assert snapshot.find_provider('cached-model', None, None) is provider
    assert snapshot.find_provider('cached-model', None, None) is provider

    model_match.is_match.assert_called_once_with('cached-model')


def test_find_provider_caches_failed_resolution():
    model_match = Mock()
    model_match.is_match.return_value = False
    provider = replace(providers[0], model_match=model_match)
    snapshot = DataSnapshot(providers=[provider], from_auto_update=False)

    for _ in range(2):
        with pytest.raises(LookupError, match="Unable to find provider with model matching 'missing-model'"):
            snapshot.find_provider('missing-model', None, None)

    model_match.is_match.assert_called_once_with('missing-model')


def test_find_provider_cache_is_isolated_by_snapshot():
    missing_match = Mock()
    missing_match.is_match.return_value = False
    missing_provider = replace(providers[0], model_match=missing_match)
    missing_snapshot = DataSnapshot(providers=[missing_provider], from_auto_update=False)

    matching_match = Mock()
    matching_match.is_match.return_value = True
    matching_provider = replace(providers[0], model_match=matching_match)
    matching_snapshot = DataSnapshot(providers=[matching_provider], from_auto_update=False)

    with pytest.raises(LookupError, match="Unable to find provider with model matching 'snapshot-model'"):
        missing_snapshot.find_provider('snapshot-model', None, None)

    assert matching_snapshot.find_provider('snapshot-model', None, None) is matching_provider
    missing_match.is_match.assert_called_once_with('snapshot-model')
    matching_match.is_match.assert_called_once_with('snapshot-model')


def test_snapshot_active_uses_ttl():
    snapshot = DataSnapshot(
        providers=providers, from_auto_update=False, timestamp=datetime.now() - timedelta(seconds=5)
    )

    assert snapshot.active(timedelta(seconds=10)) is True
    assert snapshot.active(timedelta(seconds=1)) is False


def test_find_provider_requires_some_lookup_input():
    snapshot = DataSnapshot(providers=providers, from_auto_update=False)

    with pytest.raises(LookupError, match='Unable to find provider with model matching None'):
        snapshot.find_provider(None, None, None)
