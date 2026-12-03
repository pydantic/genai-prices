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


def serve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, handler: httpx2.MockTransport) -> None:
    async def get(url: str) -> httpx2.Response:
        async with httpx2.AsyncClient(transport=handler, follow_redirects=True) as client:
            return await client.get(url)

    monkeypatch.setattr(prices_agent, '_get', get)
    monkeypatch.setattr(prices_agent, 'ROOT', tmp_path)
    monkeypatch.setattr(prices_agent, 'FETCH_DIR', tmp_path / 'scratch' / 'fetch')


def respond(body: str, content_type: str, status: int = 200) -> httpx2.MockTransport:
    return httpx2.MockTransport(
        lambda request: httpx2.Response(status, content=body.encode(), headers={'content-type': content_type})
    )


def fetch(url: str = URL, **kwargs: int) -> str:
    return asyncio.run(prices_agent.fetch(url, **kwargs))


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
    def read_outside(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        returned = [
            part for message in messages for part in message.parts if part.part_kind in ('tool-return', 'retry-prompt')
        ]
        if not returned:
            return ModelResponse(parts=[ToolCallPart('read_file', {'path': path})])
        return ModelResponse(parts=[TextPart(str(returned[-1].content))])

    result = asyncio.run(prices_agent.agent.run('Read it.', model=FunctionModel(read_outside)))
    assert 'localhost' not in result.output
    assert 'Host ' not in result.output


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


def test_fetch_reports_a_network_error_and_a_non_https_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError('no route', request=request)

    serve(monkeypatch, tmp_path, httpx2.MockTransport(fail))
    assert fetch() == f'Not fetched: {URL}: ConnectError: no route'
    assert fetch('http://prices.example/pricing').startswith('Not fetched: ')
    assert not (tmp_path / 'scratch').exists()


def test_fetch_refuses_an_oversized_response(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(prices_agent, 'MAX_BYTES', 5)
    serve(monkeypatch, tmp_path, respond('more than five bytes', 'text/plain'))
    assert 'over the 5 limit' in fetch()


def test_every_url_in_the_instructions_is_https() -> None:
    urls = re.findall(r'`(\w+://[^`]+)`', prices_agent.INSTRUCTIONS.read_text())
    assert len(urls) > 30
    assert all(url.startswith('https://') for url in urls)
