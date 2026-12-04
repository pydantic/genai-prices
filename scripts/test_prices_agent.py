"""Run with the Pydantic AI harness installed; see the `price-check-agent` job in `.github/workflows/ci.yml`."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import httpx2
import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from scripts import prices_agent

URL = 'https://prices.example/pricing'


PUBLIC = '93.184.216.34'


def serve(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    handler: httpx2.MockTransport,
    addresses: dict[str, str] | None = None,
) -> None:
    async def resolve(host: str) -> list[str]:
        return [(addresses or {}).get(host, PUBLIC)]

    monkeypatch.setattr(prices_agent, '_transport', handler)
    monkeypatch.setattr(prices_agent, '_addresses', resolve)
    monkeypatch.setattr(prices_agent, 'ROOT', tmp_path)
    monkeypatch.setattr(prices_agent, 'FETCH_DIR', tmp_path / 'scratch' / 'fetch')


def respond(body: str, content_type: str, status: int = 200) -> httpx2.MockTransport:
    return httpx2.MockTransport(
        lambda request: httpx2.Response(status, content=body.encode(), headers={'content-type': content_type})
    )


def fetch(url: str = URL, **kwargs: int) -> str:
    return asyncio.run(prices_agent.fetch(url, **kwargs))


def call_tool(name: str, args: dict[str, str]) -> str:
    """Have the agent call one tool and return what the tool answered."""

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        returned = [
            part for message in messages for part in message.parts if part.part_kind in ('tool-return', 'retry-prompt')
        ]
        if not returned:
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(parts=[TextPart(str(returned[-1].content))])

    return asyncio.run(prices_agent.agent.run('Call the tool.', model=FunctionModel(model))).output


def saved_file(result: str, root: Path) -> Path:
    match = re.search(r'^Saved to: (\S+)', result, re.MULTILINE)
    assert match is not None
    return root / match.group(1)


def test_agent_tools_and_instructions() -> None:
    def inspect(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        names = {tool.name for tool in info.function_tools}
        assert {'read_file', 'write_file', 'edit_file', 'fetch'} <= names
        # A shell would let the model read anything this process can.
        assert not names & {'shell', 'bash', 'run_command', 'delegate_task'}
        instructions = info.instructions or ''
        assert 'https://openrouter.ai/api/v1/models?sort=most-popular' in instructions
        assert 'prices/providers/<provider>.yml' in instructions
        assert re.search(r"Today's date is \d{4}-\d{2}-\d{2}\.", instructions)
        return ModelResponse(parts=[TextPart('checked')])

    result = asyncio.run(prices_agent.agent.run('Check tools.', model=FunctionModel(inspect)))
    assert result.output == 'checked'


@pytest.mark.parametrize('path', ['/etc/hosts', '../../../../../../etc/hosts', '~/.ssh/config'])
def test_file_tools_refuse_a_path_outside_the_checkout(path: str) -> None:
    output = call_tool('read_file', {'path': path})
    assert 'localhost' not in output
    assert 'Host ' not in output


REFUSED = r'outside root_dir|not allowed|not permitted|read-only|denied|does not match'


@pytest.mark.parametrize(
    'path',
    [
        'zz_write_probe.md',
        'scripts/zz_write_probe.py',
        'tests/zz_write_probe.py',
        'prices/zz_write_probe.yml',
        'prices/new_data/v2/zz_write_probe.json',
        'prices/providers/zz_write_probe.txt',
        'prices/providers/.zz_write_probe.json',
        '.github/workflows/zz_write_probe.yml',
    ],
)
def test_write_file_refuses_everything_but_provider_yaml(path: str) -> None:
    target = prices_agent.ROOT / path
    assert not target.exists()
    try:
        output = call_tool('write_file', {'path': path, 'content': 'probe'})
        assert not target.exists(), output
        assert re.search(REFUSED, output), output
    finally:
        target.unlink(missing_ok=True)


@pytest.mark.parametrize('path', ['AGENTS.md', 'prices/units.yml', 'prices/providers/.schema.json', 'Makefile'])
def test_edit_file_refuses_everything_but_provider_yaml(path: str) -> None:
    """The text to replace is absent, so the file is unchanged even if the path were accepted."""
    output = call_tool('edit_file', {'path': path, 'old_text': 'no such text 7f3a', 'new_text': 'x'})
    assert re.search(REFUSED, output), output


def test_write_tools_reach_provider_yaml() -> None:
    """An edit whose text is absent changes nothing, and fails for that reason, not for the path."""
    output = call_tool(
        'edit_file', {'path': 'prices/providers/deepseek.yml', 'old_text': 'no such text 7f3a', 'new_text': 'x'}
    )
    assert not re.search(REFUSED, output), output


def test_workspace_is_the_repository_root() -> None:
    assert (prices_agent.ROOT / 'prices' / 'providers').is_dir()
    assert prices_agent.INSTRUCTIONS.is_file()


def test_fetch_reduces_html_to_text_with_table_cells(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    html = (
        '<html><head><title>t</title><style>p{color:red}</style></head><body><script>render()</script>'
        '<h1>Pricing</h1><table><tr><th>Model</th><th>Input</th></tr>'
        '<tr><td>sample-1</td><td>$0.10</td></tr></table></body></html>'
    )
    serve(monkeypatch, tmp_path, respond(html, 'text/html; charset=utf-8'))
    result = fetch()
    assert 'Status: 200' in result
    header, text = result.split('\n\n', 1)
    assert text == 'Pricing\nModel | Input |\nsample-1 | $0.10 |'
    assert 'Truncated' not in header
    assert saved_file(result, tmp_path).read_text() == text


def test_fetch_reads_the_body_of_a_page_with_an_unclosed_head(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, respond('<html><head><title>t</title><body><p>sample-1 $0.10</p>', 'text/html'))
    assert fetch().endswith('\n\nsample-1 $0.10')


@pytest.mark.parametrize(
    ('url', 'reason'),
    [
        ('http://prices.example/pricing', 'it is not an https:// URL'),
        ('https://user:secret@prices.example/pricing', 'it contains credentials'),
        ('https://prices.example:8443/pricing', 'it names a port other than 443'),
        (
            'https://prices.example:abc/pricing',
            "it is not a valid URL (Port could not be cast to integer value as 'abc')",
        ),
        ('https://[prices.example/pricing', 'it is not a valid URL (Invalid IPv6 URL)'),
        ('https://internal.example/admin', 'internal.example resolves to 10.0.0.5, which is not a public address'),
        ('https://loopback.example/', 'loopback.example resolves to 127.0.0.1, which is not a public address'),
        ('https://metadata.example/', 'metadata.example resolves to 169.254.169.254, which is not a public address'),
    ],
)
def test_fetch_refuses_a_url_that_is_not_plain_public_https(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, url: str, reason: str
) -> None:
    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f'requested {request.url}')

    addresses = {'internal.example': '10.0.0.5', 'loopback.example': '127.0.0.1', 'metadata.example': '169.254.169.254'}
    serve(monkeypatch, tmp_path, httpx2.MockTransport(unreachable), addresses)
    assert fetch(url) == f'Not fetched: {url!r}: {reason}.'
    assert not (tmp_path / 'scratch').exists()


def test_fetch_checks_every_redirect_target(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    requested: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requested.append(str(request.url))
        if request.url.path == '/pricing':
            return httpx2.Response(302, headers={'location': '/docs/pricing'})
        if request.url.path == '/docs/pricing':
            return httpx2.Response(200, content=b'sample-1 $0.10', headers={'content-type': 'text/plain'})
        return httpx2.Response(302, headers={'location': 'https://internal.example/admin'})

    serve(monkeypatch, tmp_path, httpx2.MockTransport(handler), {'internal.example': '10.0.0.5'})
    result = fetch()
    assert 'URL: https://prices.example/docs/pricing' in result
    assert result.endswith('\n\nsample-1 $0.10')

    requested.clear()
    assert 'internal.example resolves to 10.0.0.5' in fetch('https://prices.example/moved')
    assert requested == ['https://prices.example/moved']


def test_fetch_refuses_a_response_from_a_private_address(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The name passed the check, then resolved to a private address when the connection was made."""
    serve(monkeypatch, tmp_path, respond('internal admin page', 'text/plain'))
    monkeypatch.setattr(prices_agent, '_peer_address', lambda response: '10.0.0.5')
    assert fetch() == f'Not fetched: {URL!r}: it connected to 10.0.0.5, which is not a public address.'
    assert not (tmp_path / 'scratch').exists()
    monkeypatch.setattr(prices_agent, '_peer_address', lambda response: PUBLIC)
    assert fetch().endswith('internal admin page')


def test_fetch_treats_a_negative_limit_as_zero(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, respond('sample-1 $0.10', 'text/plain'))
    result = fetch(max_chars=-5)
    assert 'Truncated: the first 0 of 14 characters follow.' in result
    assert result.endswith('\n\n')


def test_fetch_stops_after_too_many_redirects(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    loop = httpx2.MockTransport(lambda request: httpx2.Response(302, headers={'location': '/pricing'}))
    serve(monkeypatch, tmp_path, loop)
    assert 'it redirects more than 5 times' in fetch()


def test_fetch_indents_json_and_saves_all_of_a_truncated_response(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    serve(monkeypatch, tmp_path, respond('{"data":[{"id":"sample-1","created":1}]}', 'application/json'))
    result = fetch(max_chars=12)
    assert 'Truncated: the first 12 of' in result
    assert result.split('\n\n', 1)[1] == '{\n "data": ['
    path = saved_file(result, tmp_path)
    assert path.suffix == '.json'
    assert '"id": "sample-1"' in path.read_text()


def test_fetch_keeps_markdown_and_invalid_json_as_they_are(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, respond('| Model | Input |\n|---|---|\n| sample-1 | $0.10 |', 'text/markdown'))
    assert fetch().endswith('| sample-1 | $0.10 |')
    serve(monkeypatch, tmp_path, respond('not json', 'application/json'))
    assert fetch().endswith('\n\nnot json')
    serve(monkeypatch, tmp_path, respond('<feed><entry/></feed>', 'application/atom+xml'))
    assert saved_file(fetch(), tmp_path).suffix == '.xml'


def test_fetch_reports_a_refused_request(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, respond('<html><body>Just a moment...</body></html>', 'text/html', status=403))
    result = fetch()
    assert 'Status: 403' in result
    assert 'Report this source as unread' in result


def test_fetch_reports_a_network_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError('no route', request=request)

    serve(monkeypatch, tmp_path, httpx2.MockTransport(fail))
    assert fetch() == f'Not fetched: {URL}: ConnectError: no route'
    assert not (tmp_path / 'scratch').exists()


def test_fetch_refuses_an_oversized_response(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(prices_agent, 'MAX_BYTES', 5)
    serve(monkeypatch, tmp_path, respond('more than five bytes', 'text/plain'))
    assert 'the response is over the 5 byte limit' in fetch()
    assert not (tmp_path / 'scratch').exists()


def test_every_url_in_the_instructions_is_https() -> None:
    urls = re.findall(r'`(\w+://[^`]+)`', prices_agent.INSTRUCTIONS.read_text())
    assert len(urls) > 30
    assert all(url.startswith('https://') for url in urls)
