"""Decide which providers the weekly price check has to read, from hashes of their official sources.

`plan` fetches every manifest source, hashes its text and compares it with the stored hash. A provider is due when a
source changed, its manifest entry changed, a source or the last check failed, or its last check is too old.
`record` turns the plan's candidate store into the stored one once the agent's result is known.
`report` writes the issue body that lists the sources nobody could read.
"""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal

import httpx2
import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from scripts.price_check_sources import DEFAULT_ROOT, validated_source

MANIFEST = '.github/agentic-price-check-providers.yml'
MAX_AGE_DAYS = 30
"""A provider whose sources never change is still checked this often, for errors a page change would not reveal."""
RETRY_DAYS = 7
"""How often a provider is retried while a source stays unreadable, after one retry on the next run."""
FETCH_TIMEOUT = 30.0
RENDER_TIMEOUT = 120.0
REFETCHES = 2
"""How many more times a source whose text differs is fetched, to see whether it still serves the stored text."""
REFETCH_DELAY = 3.0
MAX_BYTES = 20_000_000
CONCURRENCY = 8
EMPTY_ERROR = 'the page has no text'
USER_AGENT = 'Mozilla/5.0 (compatible; genai-prices-price-check)'
CHROME_NAMES = ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser')
MAC_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


class ManifestProvider(BaseModel):
    """One provider entry of the weekly manifest."""

    model_config = ConfigDict(extra='ignore')

    name: StrictStr
    file: StrictStr
    scope: StrictStr = ''
    sources: list[StrictStr]
    browser_sources: list[StrictStr] = []
    notes: StrictStr = ''

    def entry_hash(self) -> str:
        """Hash of everything the agent is told about this provider, so an edited entry is checked again."""
        return _sha256(self.model_dump_json().encode())


class _Manifest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    providers: list[ManifestProvider]


class SourceState(BaseModel):
    """What the last fetch of one source returned: its text hash, or the error."""

    hash: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    error: str | None = None


class ProviderState(BaseModel):
    entry: str
    checked: date
    unread_runs: int = 0
    """Consecutive checks that left a source unread or did not finish."""
    sources: dict[str, SourceState] = {}


class Store(BaseModel):
    version: Literal[1] = 1
    providers: dict[str, ProviderState] = {}


class DueProvider(BaseModel):
    name: str
    file: str
    reasons: list[str]


class Plan(BaseModel):
    """The agent's work list. `due` is every provider it must check; `unchanged` needs no check."""

    due: list[DueProvider] = []
    unchanged: list[str] = []
    fetch_errors: list[str] = []


class UnreadSource(BaseModel):
    model_config = ConfigDict(extra='ignore')

    provider: str = Field(max_length=200)
    url: str = Field(max_length=2000)
    reason: str = Field(max_length=500)


class UnreadReport(BaseModel):
    """The agent's own list of sources it could not read. Its text comes from a model, so it is only ever quoted."""

    model_config = ConfigDict(extra='ignore')

    unread: list[UnreadSource] = Field(default=[], max_length=200)


def load_manifest(root: Path = DEFAULT_ROOT) -> list[ManifestProvider]:
    providers = _Manifest.model_validate(yaml.safe_load((root / MANIFEST).read_text())).providers
    names = [provider.name for provider in providers]
    if len(set(names)) != len(names):
        raise ValueError(f'{MANIFEST}: provider names must be unique')
    for provider in providers:
        if extra := set(provider.browser_sources) - set(provider.sources):
            raise ValueError(f'{MANIFEST}: {provider.name}: browser_sources not in sources: {sorted(extra)}')
        for source in provider.sources:
            validated_source(source, MANIFEST)
    return providers


def load_store(path: Path) -> Store:
    """Read the store. A missing or unreadable store is empty, which makes every provider due."""
    try:
        return Store.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return Store()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _TextExtractor(HTMLParser):
    """Collect the text a reader sees, leaving out scripts, styles and markup."""

    SKIPPED = frozenset({'script', 'style', 'noscript', 'template', 'svg', 'head'})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipping: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIPPED:
            self.skipping.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.skipping and self.skipping[-1] == tag:
            self.skipping.pop()

    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.parts.append(data)


def page_text(content: bytes, content_type: str) -> str:
    """Reduce a response to the text its hash is taken from.

    Markup, scripts and whitespace change between two fetches of an unchanged page (nonces, build IDs), so HTML is
    reduced to its visible text and JSON is dumped with sorted keys.
    """
    text = content.decode('utf-8', errors='replace')
    kind = content_type.split(';', 1)[0].strip().lower()
    if kind.endswith('json'):
        try:
            return json.dumps(json.loads(text), sort_keys=True, separators=(',', ':'))
        except ValueError:
            pass
    if 'html' in kind or text.lstrip()[:1] == '<':
        extractor = _TextExtractor()
        extractor.feed(text)
        extractor.close()
        text = ' '.join(extractor.parts)
    return ' '.join(text.split())


def find_chrome() -> str | None:
    if path := os.environ.get('CHROME_PATH'):
        return path
    for name in CHROME_NAMES:
        if found := shutil.which(name):
            return found
    return MAC_CHROME if Path(MAC_CHROME).is_file() else None


class TooLargeError(Exception):
    """A source sent more than `MAX_BYTES`."""


async def render(url: str, chrome: str) -> bytes:
    """Return the page's HTML after its JavaScript has run, from a headless Chrome that exits afterwards."""
    process = await asyncio.create_subprocess_exec(
        chrome,
        '--headless=new',
        '--disable-gpu',
        '--no-first-run',
        '--virtual-time-budget=10000',
        '--timeout=60000',
        '--dump-dom',
        url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    stream = process.stdout
    assert stream is not None

    async def read_all() -> bytes:
        # Read to the end of the stream: a single read can return before Chrome has written everything.
        output = bytearray()
        while chunk := await stream.read(65536):
            output += chunk
            if len(output) > MAX_BYTES:
                raise TooLargeError
        await process.wait()
        return bytes(output)

    try:
        stdout = await asyncio.wait_for(read_all(), RENDER_TIMEOUT)
    except (TimeoutError, TooLargeError):
        process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(f'Chrome exited with status {process.returncode}')
    return stdout


async def fetch_source(
    client: httpx2.AsyncClient, url: str, previous: SourceState | None, chrome: str | None
) -> SourceState:
    """Fetch one source and return its new state. A failure is recorded as `error`, never raised.

    Some sites serve one of several variants of a page at random. A source whose text differs from the stored text is
    fetched again, and counts as unchanged if any response still has the stored text: a page whose prices changed
    no longer serves the old ones.
    """
    state = await _fetch_once(client, url, previous, chrome)
    if previous is None or previous.hash is None or state.hash is None or state.hash == previous.hash:
        return state
    for _ in range(REFETCHES):
        await asyncio.sleep(REFETCH_DELAY)
        again = await _fetch_once(client, url, None, chrome)
        if again.hash == previous.hash:
            return again
    return state


async def _fetch_once(
    client: httpx2.AsyncClient, url: str, previous: SourceState | None, chrome: str | None
) -> SourceState:
    try:
        if chrome is not None:
            text = page_text(await render(url, chrome), 'text/html')
            if not text:
                return SourceState(error=EMPTY_ERROR)
            return SourceState(hash=_sha256(text.encode()))
        headers: dict[str, str] = {}
        if previous is not None and previous.hash is not None:
            if previous.etag:
                headers['If-None-Match'] = previous.etag
            if previous.last_modified:
                headers['If-Modified-Since'] = previous.last_modified
        async with client.stream('GET', url, headers=headers) as response:
            if response.status_code == 304 and previous is not None:
                return previous
            if response.status_code != 200:
                return SourceState(error=f'HTTP {response.status_code}')
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content += chunk
                if len(content) > MAX_BYTES:
                    raise TooLargeError
        text = page_text(bytes(content), response.headers.get('content-type', ''))
        if not text:
            # A blank page must not become the stored text: later blank responses would then look unchanged.
            return SourceState(error=EMPTY_ERROR)
        return SourceState(
            hash=_sha256(text.encode()),
            etag=response.headers.get('etag'),
            last_modified=response.headers.get('last-modified'),
        )
    except TooLargeError:
        return SourceState(error='the response is too large to hash')
    except (httpx2.HTTPError, OSError, RuntimeError, TimeoutError) as exc:
        return SourceState(error=type(exc).__name__)


def due_reasons(
    provider: ManifestProvider, previous: ProviderState | None, sources: dict[str, SourceState], today: date
) -> list[str]:
    """Why the provider has to be checked now; an empty list means it can be skipped."""
    if previous is None:
        return ['not checked before']
    reasons: list[str] = []
    if previous.entry != provider.entry_hash():
        reasons.append('its manifest entry changed')
    age = (today - previous.checked).days
    for url, state in sources.items():
        before = previous.sources.get(url)
        if before is None:
            reasons.append(f'new source {url}')
        elif state.error is not None:
            if before.error != state.error or age >= RETRY_DAYS:
                reasons.append(f'{url} could not be fetched ({state.error})')
        elif state.hash != before.hash:
            reasons.append(f'{url} changed')
    if previous.unread_runs == 1 or (previous.unread_runs > 1 and age >= RETRY_DAYS):
        reasons.append('the last check left a source unread or did not finish')
    if age >= MAX_AGE_DAYS:
        reasons.append(f'last checked {age} days ago')
    return reasons


async def make_plan(
    providers: list[ManifestProvider], store: Store, today: date, *, chrome: str | None, client: httpx2.AsyncClient
) -> tuple[Plan, Store]:
    """Fetch every source and return the plan with the store to keep if the agent's check succeeds."""
    semaphore = asyncio.Semaphore(CONCURRENCY)
    # One Chrome at a time: several at once make each slow enough to time out.
    chrome_semaphore = asyncio.Semaphore(1)

    async def fetch(provider: ManifestProvider, url: str) -> SourceState:
        previous = store.providers.get(provider.name)
        browser = chrome if url in provider.browser_sources else None
        if url in provider.browser_sources and chrome is None:
            return SourceState(error='Chrome is not installed')
        async with chrome_semaphore if browser else semaphore:
            return await fetch_source(client, url, previous.sources.get(url) if previous else None, browser)

    pairs = [(provider, url) for provider in providers for url in provider.sources]
    states = await asyncio.gather(*(fetch(provider, url) for provider, url in pairs))

    plan = Plan()
    candidate = Store()
    for provider in providers:
        sources = {url: state for (owner, url), state in zip(pairs, states) if owner is provider}
        previous = store.providers.get(provider.name)
        plan.fetch_errors += [f'{provider.name}: {url}: {state.error}' for url, state in sources.items() if state.error]
        if reasons := due_reasons(provider, previous, sources, today):
            plan.due.append(DueProvider(name=provider.name, file=provider.file, reasons=reasons))
            candidate.providers[provider.name] = ProviderState(
                entry=provider.entry_hash(),
                checked=today,
                unread_runs=previous.unread_runs if previous else 0,
                sources=sources,
            )
        else:
            assert previous is not None
            plan.unchanged.append(provider.name)
            # Keep the old check date, and the new validators of sources whose text did not change.
            candidate.providers[provider.name] = previous.model_copy(update={'sources': sources})
    return plan, candidate


def record(plan: Plan, candidate: Store, agent_result: str, unread: UnreadReport | None) -> Store:
    """Return the store to keep. A provider the agent did not finish reading is marked for a retry.

    `unread` is None when the agent left no valid report. Nothing then says which sources it read, so every due
    provider is retried.
    """
    unread_names = {source.provider for source in unread.unread} if unread else set[str]()
    for due in plan.due:
        state = candidate.providers[due.name]
        if agent_result != 'success' or unread is None or due.name in unread_names:
            state.unread_runs += 1
        else:
            state.unread_runs = 0
    return candidate


def _quoted(text: str) -> str:
    """Model-written text as inert Markdown: one line of inline code, so it cannot mention or link anything."""
    return '`' + ' '.join(text.replace('`', "'").split()) + '`'


def report(plan: Plan, agent_result: str, unread: UnreadReport | None, run_url: str) -> str:
    """The issue body listing unread sources, or an empty string when everything was read."""
    lines: list[str] = []
    names = ', '.join(due.name for due in plan.due)
    if plan.due and agent_result != 'success':
        # The agent job is also skipped when a job it needs fails, which leaves the due providers unchecked.
        lines.append(f'- The agent run ended as `{agent_result}`, so these providers were not checked: {names}.')
    elif plan.due and unread is None:
        lines.append(
            '- The agent left no valid `unread-sources.json`, so nothing shows which sources it read. '
            f'These providers are checked again: {names}.'
        )
    lines += [f'- Not fetched when hashing: {_quoted(error)}' for error in plan.fetch_errors]
    lines += [
        f'- Not read by the agent: {_quoted(source.provider)} {_quoted(source.url)}: {_quoted(source.reason)}'
        for source in (unread.unread if unread else [])
    ]
    if not lines:
        return ''
    header = (
        f'The [price check]({run_url}) could not read the sources below, so their prices are unchecked.\n\n'
        f'Each provider is retried on the next run, then every {RETRY_DAYS} days. A run that reads every source closes '
        'this issue. If a page needs JavaScript, list it under `browser_sources` in '
        f'`{MANIFEST}`.\n\n'
    )
    return header + '\n'.join(lines) + '\n'


def _load_unread(path: Path | None) -> UnreadReport | None:
    """The agent's report, or None when it is missing or invalid."""
    if path is None:
        return None
    try:
        return UnreadReport.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None


async def _plan_command(args: argparse.Namespace) -> None:
    providers = load_manifest(args.root)
    headers = {'User-Agent': USER_AGENT, 'Accept': 'text/markdown, text/html;q=0.9, */*;q=0.8'}
    async with httpx2.AsyncClient(follow_redirects=True, timeout=FETCH_TIMEOUT, headers=headers) as client:
        plan, candidate = await make_plan(
            providers, load_store(args.store), date.today(), chrome=find_chrome(), client=client
        )
    args.plan.write_text(plan.model_dump_json(indent=2) + '\n')
    args.candidate.write_text(candidate.model_dump_json(indent=2) + '\n')
    for due in plan.due:
        print(f'due: {due.name}: {"; ".join(due.reasons)}')
    print(f'{len(plan.due)} due, {len(plan.unchanged)} unchanged, {len(plan.fetch_errors)} fetch errors')
    if output := os.environ.get('GITHUB_OUTPUT'):
        with Path(output).open('a') as file:
            file.write(f'due={len(plan.due)}\n')


def _record_command(args: argparse.Namespace) -> None:
    plan = Plan.model_validate_json(args.plan.read_bytes())
    candidate = Store.model_validate_json(args.candidate.read_bytes())
    unread = _load_unread(args.unread)
    args.store.write_text(record(plan, candidate, args.agent_result, unread).model_dump_json(indent=2) + '\n')
    args.report.write_text(report(plan, args.agent_result, unread, args.run_url))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    plan = commands.add_parser('plan', help='hash every source and write the list of due providers')
    plan.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    plan.add_argument('--store', type=Path, required=True, help='the stored hashes; may be missing')
    plan.add_argument('--plan', type=Path, required=True, help='where to write the due providers')
    plan.add_argument('--candidate', type=Path, required=True, help='where to write the store for `record`')
    rec = commands.add_parser('record', help='write the store and the unread-sources report after the agent ran')
    rec.add_argument('--plan', type=Path, required=True)
    rec.add_argument('--candidate', type=Path, required=True)
    rec.add_argument('--agent-result', required=True, help='success, skipped, failure or cancelled')
    rec.add_argument('--unread', type=Path, help="the agent's unread-sources.json; may be missing")
    rec.add_argument('--store', type=Path, required=True, help='where to write the store to keep')
    rec.add_argument('--report', type=Path, required=True, help='where to write the issue body; empty if all read')
    rec.add_argument('--run-url', default='')
    args = parser.parse_args(argv)
    if args.command == 'plan':
        asyncio.run(_plan_command(args))
    else:
        _record_command(args)


if __name__ == '__main__':
    main(sys.argv[1:])
