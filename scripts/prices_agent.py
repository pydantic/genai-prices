"""A Pax agent that checks and updates the provider price data from a prompt.

Run it from the repository root, with a model's API key in the environment:

    make prices-agent PROMPT="check all the google prices"
    make prices-agent PROMPT="check openrouter for recent models and add them"
    make prices-agent        # interactive

or directly:

    PYTHONPATH=. uv run --with pydantic-ai-pax pax -a scripts.prices_agent:agent -m anthropic:claude-opus-5-5

`PRICES_AGENT_MODEL` sets the model when `-m` is not given.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import socket
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
from pydantic_ai import Agent
from pydantic_ai.capabilities import LocalWorkspace
from pydantic_ai_harness import FileSystem

ROOT = Path(__file__).resolve().parent.parent
INSTRUCTIONS = Path(__file__).with_suffix('.md')
# `/scratch/` is in `.gitignore`, so fetched pages never show up in `git status`.
FETCH_DIR = ROOT / 'scratch' / 'fetch'
USER_AGENT = 'Mozilla/5.0 (compatible; genai-prices-agent/1.0)'
TIMEOUT = 60.0
TOTAL_TIMEOUT = 180.0
MAX_REDIRECTS = 5
MAX_BYTES = 50_000_000
DEFAULT_MAX_CHARS = 20_000
READ_TOOLS = ('read_file', 'list_directory', 'search_files', 'find_files', 'file_info')
WRITE_TOOLS = ('write_file', 'edit_file')

_SKIPPED_TAGS = frozenset({'script', 'style', 'noscript', 'svg', 'template', 'head'})
_CELL_TAGS = frozenset({'td', 'th'})
_BLOCK_TAGS = frozenset({'p', 'div', 'tr', 'li', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'section', 'pre'})


class _TextExtractor(HTMLParser):
    """Collects the text a reader sees, one line per block and ` | ` between table cells."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skipped = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == 'body':
            # A page may leave `<head>` unclosed, and the parser does not close it.
            self._skipped = 0
        elif tag in _SKIPPED_TAGS:
            self._skipped += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append('\n')

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS:
            self._skipped = max(0, self._skipped - 1)
        elif tag in _CELL_TAGS:
            self.parts.append(' | ')
        elif tag in _BLOCK_TAGS:
            self.parts.append('\n')

    def handle_data(self, data: str) -> None:
        if not self._skipped:
            self.parts.append(data)


def html_text(html: str) -> str:
    """The visible text of an HTML page."""
    parser = _TextExtractor()
    parser.feed(html)
    lines = (re.sub(r'[ \t\r\f\v]+', ' ', line).strip() for line in ''.join(parser.parts).split('\n'))
    return '\n'.join(line for line in lines if line.strip(' |'))


def readable(body: bytes, content_type: str) -> tuple[str, str]:
    """The response as text the model can read, and the file extension that suits it."""
    text = body.decode('utf-8', errors='replace')
    kind = content_type.split(';')[0].strip().lower()
    if kind.endswith('json'):
        try:
            return json.dumps(json.loads(text), indent=1, ensure_ascii=False), 'json'
        except ValueError:
            return text, 'txt'
    if kind in ('text/html', 'application/xhtml+xml') or (not kind and '<html' in text[:2000].lower()):
        return html_text(text), 'txt'
    return text, 'xml' if kind.endswith('xml') else 'txt'


class FetchRefusedError(Exception):
    """The URL, a redirect target or the response is one `fetch` does not accept."""


async def _addresses(host: str) -> list[str]:
    """The IP addresses `host` resolves to."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


async def check_url(url: str) -> None:
    """Refuse anything but a plain HTTPS URL on port 443 whose host resolves only to public addresses.

    The connection resolves the name again, so `_get` also checks the address it connected to.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise FetchRefusedError(f'it is not a valid URL ({exc})') from exc
    if parts.scheme != 'https' or not parts.hostname:
        raise FetchRefusedError('it is not an https:// URL')
    if parts.username is not None or parts.password is not None:
        raise FetchRefusedError('it contains credentials')
    if port not in (None, 443):
        raise FetchRefusedError('it names a port other than 443')
    for address in await _addresses(parts.hostname):
        if not ipaddress.ip_address(address.split('%')[0]).is_global:
            raise FetchRefusedError(f'{parts.hostname} resolves to {address}, which is not a public address')


def _peer_address(response: httpx2.Response) -> str | None:
    """The IP address the response came from, or None when the transport does not report one."""
    stream = response.extensions.get('network_stream')
    address = stream.get_extra_info('server_addr') if stream is not None else None
    return str(address[0]) if address else None


@dataclass
class Fetched:
    url: str
    status: int
    content_type: str
    body: bytes


# Tests replace this with a mock transport.
_transport: httpx2.AsyncBaseTransport | None = None


async def _get(url: str) -> Fetched:
    """GET `url`, checking it and every redirect target, and stopping once the body passes `MAX_BYTES`."""
    async with httpx2.AsyncClient(
        transport=_transport,
        follow_redirects=False,
        # Through a proxy from the environment, the peer checked below would be the proxy, not the host.
        trust_env=False,
        timeout=TIMEOUT,
        headers={'User-Agent': USER_AGENT, 'Accept': '*/*'},
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await check_url(url)
            async with client.stream('GET', url) as response:
                if response.is_redirect and 'location' in response.headers:
                    url = str(response.url.join(response.headers['location']))
                    continue
                # The name was resolved again to connect, and may have answered differently.
                peer = _peer_address(response)
                if peer is not None and not ipaddress.ip_address(peer.split('%')[0]).is_global:
                    raise FetchRefusedError(f'it connected to {peer}, which is not a public address')
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FetchRefusedError(f'the response is over the {MAX_BYTES} byte limit')
                return Fetched(
                    str(response.url), response.status_code, response.headers.get('content-type', ''), bytes(body)
                )
        raise FetchRefusedError(f'it redirects more than {MAX_REDIRECTS} times')


async def fetch(url: str, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Fetch a public URL and return its content as text.

    HTML is reduced to its visible text, with ` | ` between table cells. JSON is indented. The whole
    converted response is also saved to a file under `scratch/fetch/`, and the result names that file.
    When the result says it was truncated, read or search the saved file with the file tools instead of
    fetching again. This does not run JavaScript: a page whose prices are filled in by a
    script comes back without them.

    Args:
        url: An `https://` URL on a public host, with no credentials and no port.
        max_chars: The most characters of content to return. The saved file is never truncated.
    """
    max_chars = max(0, max_chars)
    try:
        response = await asyncio.wait_for(_get(url), TOTAL_TIMEOUT)
    except FetchRefusedError as exc:
        return f'Not fetched: {url!r}: {exc}.'
    except TimeoutError:
        return f'Not fetched: {url}: no complete response within {TOTAL_TIMEOUT:g} seconds.'
    except (httpx2.HTTPError, OSError) as exc:
        return f'Not fetched: {url}: {type(exc).__name__}: {exc}'

    content_type = response.content_type
    text, extension = readable(response.body, content_type)
    FETCH_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[^a-z0-9]+', '-', url.removeprefix('https://').lower()).strip('-')[:80]
    path = FETCH_DIR / f'{name}-{hashlib.sha256(url.encode()).hexdigest()[:8]}.{extension}'
    path.write_text(text)

    lines = [
        f'URL: {response.url}',
        f'Status: {response.status}',
        f'Content-Type: {content_type or "unknown"}',
        f'Saved to: {path.relative_to(ROOT)} ({len(text)} characters)',
    ]
    if response.status >= 400:
        lines.append(
            'The server refused or failed the request. Report this source as unread; do not guess its content.'
        )
    if len(text) > max_chars:
        lines.append(f'Truncated: the first {max_chars} of {len(text)} characters follow. The saved file has the rest.')
    return '\n'.join(lines) + '\n\n' + text[:max_chars]


def today() -> str:
    return f"Today's date is {date.today().isoformat()}."


agent = Agent(
    os.environ.get('PRICES_AGENT_MODEL') or None,
    name='prices',
    instructions=[INSTRUCTIONS.read_text(), today],
    tools=[fetch],
    # File tools only: `LocalWorkspace` does not confine a shell's commands, so there is none.
    # The agent reads anywhere in the checkout and writes only provider YAML.
    capabilities=[
        LocalWorkspace(ROOT),
        FileSystem(root_dir=ROOT, tools=READ_TOOLS, id='checkout'),
        FileSystem(
            root_dir=ROOT,
            tools=WRITE_TOOLS,
            allowed_patterns=['prices/providers/*.yml'],
            id='provider_files',
        ),
    ],
)
