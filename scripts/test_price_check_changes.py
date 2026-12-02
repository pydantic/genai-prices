import asyncio
import json
from datetime import date
from pathlib import Path

import httpx2
import pytest

from scripts import price_check_changes
from scripts.price_check_changes import (
    ManifestProvider,
    Plan,
    SourceState,
    Store,
    UnreadReport,
    UnreadSource,
    load_manifest,
    load_store,
    make_plan,
    page_text,
    record,
    report,
)

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 2)
PRICES = 'https://prices.example/pricing'
MODELS = 'https://prices.example/models'


@pytest.fixture(autouse=True)
def no_refetch_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(price_check_changes, 'REFETCH_DELAY', 0)


def provider(**changes: object) -> ManifestProvider:
    fields: dict[str, object] = {'name': 'Sample', 'file': 'prices/providers/sample.yml', 'sources': [PRICES, MODELS]}
    return ManifestProvider.model_validate(fields | changes)


class Pages:
    """A fake origin: maps each URL to its body, and counts the requests that were sent a body back."""

    def __init__(self, **bodies: str) -> None:
        self.bodies = {PRICES: bodies.get('prices', '<p>$1 per token</p>'), MODELS: bodies.get('models', '{"b":1}')}
        self.statuses: dict[str, int] = {}
        self.full_responses = 0

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if status := self.statuses.get(url):
            return httpx2.Response(status)
        body = self.bodies[url]
        etag = f'"{len(body)}-{body[:8]}"'
        if request.headers.get('if-none-match') == etag:
            return httpx2.Response(304)
        self.full_responses += 1
        content_type = 'application/json' if url == MODELS else 'text/html; charset=utf-8'
        return httpx2.Response(200, text=body, headers={'content-type': content_type, 'etag': etag})

    def plan(
        self, store: Store, day: date = DAY, *, sample: ManifestProvider | None = None, chrome: str | None = None
    ) -> tuple[Plan, Store]:
        async def run() -> tuple[Plan, Store]:
            async with httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler)) as client:
                return await make_plan([sample or provider()], store, day, chrome=chrome, client=client)

        return asyncio.run(run())


def checked(pages: Pages, **kwargs: object) -> Store:
    """The store after a first plan and a successful agent run."""
    plan, candidate = pages.plan(Store(), **kwargs)  # pyright: ignore[reportArgumentType]
    return record(plan, candidate, 'success', UnreadReport())


def reasons(plan: Plan) -> list[str]:
    return [reason for due in plan.due for reason in due.reasons]


def test_page_text_ignores_markup_scripts_and_whitespace() -> None:
    first = '<html><head><title>t</title></head><body><script nonce="a1">x()</script><p class="a">Input  $1</p></body>'
    second = '<html><body><script nonce="b2">y()</script>\n<p\n class="b">Input $1</p><style>p{}</style></body></html>'
    assert (
        page_text(first.encode(), 'text/html') == page_text(second.encode(), 'text/html; charset=utf-8') == 'Input $1'
    )
    assert page_text(b'<p>Input $2</p>', 'text/html') != page_text(b'<p>Input $1</p>', 'text/html')


def test_page_text_sorts_json_and_keeps_markdown() -> None:
    assert page_text(b'{"b": 1, "a": [2]}', 'application/json') == page_text(b'{"a":[2],"b":1}', 'application/json')
    assert page_text(b'not json', 'application/json') == 'not json'
    assert page_text(b'| gpt | $1 |\n\n| o3 | $2 |', 'text/markdown') == '| gpt | $1 | | o3 | $2 |'
    assert page_text(b'  <div>bare</div>', '') == 'bare'


def test_first_run_checks_every_provider() -> None:
    plan, candidate = Pages().plan(Store())
    assert reasons(plan) == ['not checked before']
    assert plan.unchanged == [] and plan.fetch_errors == []
    assert set(candidate.providers['Sample'].sources) == {PRICES, MODELS}


def test_unchanged_sources_are_skipped_without_downloading_them_again() -> None:
    pages = Pages()
    store = checked(pages)
    assert pages.full_responses == 2
    plan, candidate = pages.plan(store, date(2026, 12, 3))
    assert plan.due == [] and plan.unchanged == ['Sample']
    assert pages.full_responses == 2
    assert candidate.providers['Sample'].checked == DAY


def test_changed_source_makes_its_provider_due() -> None:
    pages = Pages()
    store = checked(pages)
    pages.bodies[PRICES] = '<p>$2 per token</p>'
    plan, candidate = pages.plan(store, date(2026, 12, 3))
    assert reasons(plan) == [f'{PRICES} changed']
    assert candidate.providers['Sample'].checked == date(2026, 12, 3)


def test_page_served_in_two_variants_is_not_a_change() -> None:
    pages = Pages()
    store = checked(pages)
    variants = iter(['<p>$1 per token. Try our new model!</p>', '<p>$1 per token. Talk to sales.</p>'])
    real_handler = pages.handler

    def handler(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == PRICES:
            pages.bodies[PRICES] = next(variants, '<p>$1 per token</p>')
        return real_handler(request)

    pages.handler = handler  # type: ignore[method-assign]
    plan, candidate = pages.plan(store, date(2026, 12, 3))
    assert plan.due == []
    assert candidate.providers['Sample'].sources[PRICES].hash == store.providers['Sample'].sources[PRICES].hash


def test_markup_only_change_is_not_a_change() -> None:
    pages = Pages()
    store = checked(pages)
    pages.bodies[PRICES] = '<div id="x9"><p>$1 per\ntoken</p></div><script>build("9f3")</script>'
    pages.bodies[MODELS] = '{ "b" : 1 }'
    assert pages.plan(store)[0].due == []


def test_changed_manifest_entry_and_new_source_make_the_provider_due() -> None:
    pages = Pages()
    store = checked(pages, sample=provider(sources=[PRICES]))
    plan, _ = pages.plan(store, sample=provider(notes='Read the second table.'))
    assert reasons(plan) == ['its manifest entry changed', f'new source {MODELS}']


def test_old_check_is_repeated() -> None:
    pages = Pages()
    store = checked(pages)
    assert pages.plan(store, date(2026, 12, 31))[0].due == []
    assert reasons(pages.plan(store, date(2027, 1, 1))[0]) == ['last checked 30 days ago']


def test_fetch_error_is_due_once_then_weekly() -> None:
    pages = Pages()
    store = checked(pages)
    pages.statuses[PRICES] = 403
    plan, candidate = pages.plan(store, date(2026, 12, 3))
    assert plan.fetch_errors == [f'Sample: {PRICES}: HTTP 403']
    assert reasons(plan) == [f'{PRICES} could not be fetched (HTTP 403)']
    store = record(plan, candidate, 'success', UnreadReport())
    plan, _ = pages.plan(store, date(2026, 12, 4))
    assert plan.due == [] and plan.fetch_errors == [f'Sample: {PRICES}: HTTP 403']
    assert reasons(pages.plan(store, date(2026, 12, 10))[0]) == [f'{PRICES} could not be fetched (HTTP 403)']
    del pages.statuses[PRICES]
    assert reasons(pages.plan(store, date(2026, 12, 4))[0]) == [f'{PRICES} changed']


def test_connection_error_is_recorded() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError('no route', request=request)

    pages = Pages()
    pages.handler = handler  # type: ignore[method-assign]
    assert pages.plan(Store())[0].fetch_errors == [
        f'Sample: {PRICES}: ConnectError',
        f'Sample: {MODELS}: ConnectError',
    ]


def test_oversized_response_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(price_check_changes, 'MAX_BYTES', 5)
    assert Pages().plan(Store())[0].fetch_errors == [
        f'Sample: {PRICES}: the response is too large to hash',
        f'Sample: {MODELS}: the response is too large to hash',
    ]


def test_failed_agent_run_is_retried_next_run_then_weekly() -> None:
    pages = Pages()
    plan, candidate = pages.plan(Store())
    store = record(plan, candidate, 'failure', UnreadReport())
    assert store.providers['Sample'].unread_runs == 1
    plan, candidate = pages.plan(store, date(2026, 12, 3))
    assert reasons(plan) == ['the last check left a source unread or did not finish']
    store = record(plan, candidate, 'cancelled', UnreadReport())
    assert store.providers['Sample'].unread_runs == 2
    assert pages.plan(store, date(2026, 12, 4))[0].due == []
    plan, candidate = pages.plan(store, date(2026, 12, 10))
    assert reasons(plan) == ['the last check left a source unread or did not finish']
    assert record(plan, candidate, 'success', UnreadReport()).providers['Sample'].unread_runs == 0


def test_source_the_agent_could_not_read_is_retried() -> None:
    pages = Pages()
    plan, candidate = pages.plan(Store())
    unread = UnreadReport(unread=[UnreadSource(provider='Sample', url=PRICES, reason='truncated table')])
    store = record(plan, candidate, 'success', unread)
    assert store.providers['Sample'].unread_runs == 1
    assert reasons(pages.plan(store, date(2026, 12, 3))[0]) == ['the last check left a source unread or did not finish']


def test_browser_source_is_rendered_with_chrome(tmp_path: Path) -> None:
    chrome = tmp_path / 'chrome'
    chrome.write_text(
        '#!/bin/sh\nfor last; do :; done\nprintf "<html><body><script>x</script><p>rendered %s</p></body></html>" "$last"\n'
    )
    chrome.chmod(0o755)
    sample = provider(sources=[PRICES], browser_sources=[PRICES])
    pages = Pages()
    plan, candidate = pages.plan(Store(), sample=sample, chrome=str(chrome))
    assert plan.fetch_errors == [] and pages.full_responses == 0
    expected = price_check_changes._sha256(f'rendered {PRICES}'.encode())  # pyright: ignore[reportPrivateUsage]
    assert candidate.providers['Sample'].sources[PRICES] == SourceState(hash=expected)


@pytest.mark.parametrize(
    ('script', 'chrome_installed', 'error'),
    [
        ('exit 3', True, 'RuntimeError'),
        ('printf "<html><body></body></html>"', True, 'the page has no text'),
        ('sleep 5', True, 'TimeoutError'),
        ('', False, 'Chrome is not installed'),
    ],
)
def test_browser_source_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, chrome_installed: bool, error: str
) -> None:
    monkeypatch.setattr(price_check_changes, 'RENDER_TIMEOUT', 0.5)
    chrome = tmp_path / 'chrome'
    chrome.write_text(f'#!/bin/sh\n{script}\n')
    chrome.chmod(0o755)
    sample = provider(sources=[PRICES], browser_sources=[PRICES])
    plan, _ = Pages().plan(Store(), sample=sample, chrome=str(chrome) if chrome_installed else None)
    assert plan.fetch_errors == [f'Sample: {PRICES}: {error}']


def test_find_chrome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('CHROME_PATH', '/opt/chrome')
    assert price_check_changes.find_chrome() == '/opt/chrome'
    monkeypatch.delenv('CHROME_PATH')
    monkeypatch.setattr(price_check_changes, 'MAC_CHROME', str(tmp_path / 'missing'))
    monkeypatch.setenv('PATH', str(tmp_path))
    assert price_check_changes.find_chrome() is None
    binary = tmp_path / 'chromium'
    binary.write_text('#!/bin/sh\n')
    binary.chmod(0o755)
    assert price_check_changes.find_chrome() == str(binary)
    binary.unlink()
    monkeypatch.setattr(price_check_changes, 'MAC_CHROME', str(tmp_path))
    assert price_check_changes.find_chrome() is None
    mac = tmp_path / 'Google Chrome'
    mac.write_text('')
    monkeypatch.setattr(price_check_changes, 'MAC_CHROME', str(mac))
    assert price_check_changes.find_chrome() == str(mac)


def test_report_lists_what_was_not_read_and_quotes_model_text() -> None:
    plan = Plan.model_validate(
        {
            'due': [
                {'name': 'Sample', 'file': 'f.yml', 'reasons': ['x']},
                {'name': 'Other', 'file': 'g.yml', 'reasons': ['x']},
            ],
            'fetch_errors': [f'Sample: {PRICES}: HTTP 403'],
        }
    )
    unread = UnreadReport(unread=[UnreadSource(provider='Sample', url=MODELS, reason='ping @someone `now`\n# heading')])
    body = report(plan, 'failure', unread, 'https://github.example/run/1')
    assert body.startswith('The [price check](https://github.example/run/1) could not read')
    assert body.splitlines()[-3:] == [
        '- The agent run ended as `failure`, so these providers were not checked: Sample, Other.',
        f'- Not fetched when hashing: `Sample: {PRICES}: HTTP 403`',
        f"- Not read by the agent: `Sample` `{MODELS}`: `ping @someone 'now' # heading`",
    ]
    assert report(Plan(), 'skipped', None, '') == ''
    assert report(Plan(due=plan.due), 'success', UnreadReport(), '') == ''


def test_skipped_agent_with_due_providers_is_reported_and_retried() -> None:
    pages = Pages()
    plan, candidate = pages.plan(Store())
    assert report(plan, 'skipped', None, '').splitlines()[-1] == (
        '- The agent run ended as `skipped`, so these providers were not checked: Sample.'
    )
    assert record(plan, candidate, 'skipped', None).providers['Sample'].unread_runs == 1


def test_missing_unread_report_counts_as_nothing_read() -> None:
    pages = Pages()
    plan, candidate = pages.plan(Store())
    assert report(plan, 'success', None, '').splitlines()[-1] == (
        '- The agent left no valid `unread-sources.json`, so nothing shows which sources it read. '
        'These providers are checked again: Sample.'
    )
    store = record(plan, candidate, 'success', None)
    assert store.providers['Sample'].unread_runs == 1
    assert reasons(pages.plan(store, date(2026, 12, 3))[0]) == ['the last check left a source unread or did not finish']


def test_blank_page_is_an_error_not_a_hash() -> None:
    pages = Pages()
    store = checked(pages)
    pages.bodies[PRICES] = '<html><body><script>render()</script></body></html>'
    plan, candidate = pages.plan(store, date(2026, 12, 3))
    assert plan.fetch_errors == [f'Sample: {PRICES}: the page has no text']
    assert candidate.providers['Sample'].sources[PRICES].hash is None


def test_rendered_page_larger_than_one_pipe_read_is_read_to_the_end(tmp_path: Path) -> None:
    chrome = tmp_path / 'chrome'
    chrome.write_text(
        '#!/bin/sh\nprintf "<p>"\ni=0\nwhile [ $i -lt 3000 ]; do printf "%0100d " $i; i=$((i+1)); done\n'
        'sleep 0.2\nprintf "the end</p>"\n'
    )
    chrome.chmod(0o755)
    html = asyncio.run(price_check_changes.render(PRICES, str(chrome)))
    assert len(html) > 300_000 and html.endswith(b'the end</p>')


def test_oversized_rendered_page_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(price_check_changes, 'MAX_BYTES', 5)
    chrome = tmp_path / 'chrome'
    chrome.write_text('#!/bin/sh\nprintf "<p>more than five bytes</p>"\n')
    chrome.chmod(0o755)
    sample = provider(sources=[PRICES], browser_sources=[PRICES])
    plan, _ = Pages().plan(Store(), sample=sample, chrome=str(chrome))
    assert plan.fetch_errors == [f'Sample: {PRICES}: the response is too large to hash']


def test_stores_and_reports_that_cannot_be_read_are_empty(tmp_path: Path) -> None:
    assert load_store(tmp_path / 'missing.json') == Store()
    bad = tmp_path / 'bad.json'
    bad.write_text('{"version": 2}')
    assert load_store(bad) == Store()
    assert price_check_changes._load_unread(bad.with_name('none.json')) is None  # pyright: ignore[reportPrivateUsage]
    bad.write_text(json.dumps({'unread': [{'provider': 'p', 'url': 'u', 'reason': 'r' * 501}]}))
    assert price_check_changes._load_unread(bad) is None  # pyright: ignore[reportPrivateUsage]
    assert price_check_changes._load_unread(None) is None  # pyright: ignore[reportPrivateUsage]
    bad.write_text('{"unread": []}')
    assert price_check_changes._load_unread(bad) == UnreadReport()  # pyright: ignore[reportPrivateUsage]


def manifest_root(tmp_path: Path, entry: str) -> Path:
    (tmp_path / '.github').mkdir()
    (tmp_path / '.github/agentic-price-check-providers.yml').write_text(f'providers:\n{entry}')
    return tmp_path


def test_manifest_rejects_duplicate_names_and_unknown_browser_sources(tmp_path: Path) -> None:
    entry = f'  - name: Sample\n    file: f.yml\n    sources: [{PRICES}]\n'
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    with pytest.raises(ValueError, match='provider names must be unique'):
        load_manifest(manifest_root(tmp_path / 'a', entry * 2))
    with pytest.raises(ValueError, match='browser_sources not in sources'):
        load_manifest(manifest_root(tmp_path / 'b', entry + f'    browser_sources: [{MODELS}]\n'))


def test_manifest_rejects_a_source_that_is_not_plain_https(tmp_path: Path) -> None:
    entry = '  - name: Sample\n    file: f.yml\n    sources: [http://prices.example/pricing]\n'
    with pytest.raises(ValueError, match='must use HTTPS without credentials'):
        load_manifest(manifest_root(tmp_path, entry))


def test_repository_manifest_loads() -> None:
    providers = load_manifest(ROOT)
    assert len(providers) > 20
    assert all(provider.sources and (ROOT / provider.file).is_file() for provider in providers)


def test_command_line_plans_then_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = manifest_root(tmp_path, f'  - name: Sample\n    file: f.yml\n    sources: [{PRICES}, {MODELS}]\n')
    pages = Pages()
    real_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2, 'AsyncClient', lambda **kwargs: real_client(transport=httpx2.MockTransport(pages.handler), **kwargs)
    )
    output = tmp_path / 'github-output'
    monkeypatch.setenv('GITHUB_OUTPUT', str(output))
    paths = {name: tmp_path / f'{name}.json' for name in ('store', 'plan', 'candidate')}
    plan_args = ['plan', '--root', str(root), *(f for name, path in paths.items() for f in (f'--{name}', str(path)))]
    price_check_changes.main(plan_args)
    assert output.read_text() == 'due=1\n'

    report_path = tmp_path / 'report.md'
    record_args = ['record', '--plan', str(paths['plan']), '--candidate', str(paths['candidate'])]
    record_args += ['--store', str(paths['store']), '--report', str(report_path), '--run-url', 'https://run']
    price_check_changes.main([*record_args, '--agent-result', 'failure'])
    assert 'ended as `failure`' in report_path.read_text()
    price_check_changes.main([*record_args, '--agent-result', 'success'])
    assert 'left no valid `unread-sources.json`' in report_path.read_text()
    unread_path = tmp_path / 'unread-sources.json'
    unread_path.write_text('{"unread": []}')
    price_check_changes.main([*record_args, '--agent-result', 'success', '--unread', str(unread_path)])
    assert report_path.read_text() == ''

    monkeypatch.delenv('GITHUB_OUTPUT')
    price_check_changes.main(plan_args)
    assert Plan.model_validate_json(paths['plan'].read_bytes()).unchanged == ['Sample']
