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

import hashlib
import json
import os
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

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
MAX_BYTES = 50_000_000
DEFAULT_MAX_CHARS = 20_000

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
        if tag in _SKIPPED_TAGS:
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


async def _get(url: str) -> httpx2.Response:
    async with httpx2.AsyncClient(
        follow_redirects=True, timeout=TIMEOUT, headers={'User-Agent': USER_AGENT, 'Accept': '*/*'}
    ) as client:
        return await client.get(url)


async def fetch(url: str, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Fetch a public URL and return its content as text.

    HTML is reduced to its visible text, with ` | ` between table cells. JSON is indented. The whole
    converted response is also saved to a file under `scratch/fetch/`, and the result names that file.
    When the result says it was truncated, read or search the saved file with the file tools instead of
    fetching again. This does not run JavaScript: a page whose prices are filled in by a
    script comes back without them.

    Args:
        url: An `https://` URL.
        max_chars: The most characters of content to return. The saved file is never truncated.
    """
    if not url.startswith('https://'):
        return f'Not fetched: {url!r} is not an https:// URL.'
    try:
        response = await _get(url)
    except httpx2.HTTPError as exc:
        return f'Not fetched: {url}: {type(exc).__name__}: {exc}'
    if len(response.content) > MAX_BYTES:
        return f'Not fetched: {url}: the response is {len(response.content)} bytes, over the {MAX_BYTES} limit.'

    content_type = response.headers.get('content-type', '')
    text, extension = readable(response.content, content_type)
    FETCH_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[^a-z0-9]+', '-', url.removeprefix('https://').lower()).strip('-')[:80]
    path = FETCH_DIR / f'{name}-{hashlib.sha256(url.encode()).hexdigest()[:8]}.{extension}'
    path.write_text(text)

    lines = [
        f'URL: {response.url}',
        f'Status: {response.status_code}',
        f'Content-Type: {content_type or "unknown"}',
        f'Saved to: {path.relative_to(ROOT)} ({len(text)} characters)',
    ]
    if response.status_code >= 400:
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
    # File tools only, bounded to the checkout. There is no shell: `LocalWorkspace` does not confine commands.
    capabilities=[LocalWorkspace(ROOT), FileSystem(root_dir=ROOT)],
)
