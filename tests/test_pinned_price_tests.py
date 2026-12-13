"""Every test that prices the bundled data pins the request timestamp.

A price calculation without a request timestamp prices at the current time. When `Update prices` adds a dated rate
change to a model, every such test of that model starts asserting the new rate and fails, and the failure blocks the
whole price update from publishing. These checks scan the Python, JavaScript, Go and Rust tests for calculations on
the bundled data that leave the timestamp unset.

Calculations on synthetic data are exempt where the call shows the data is synthetic: Go and Rust calculators built
from JSON, and the JS engine's `calcPrice(usage, modelPrice)`. A call that must price at the current time, such as a
test of that default, carries the comment `unpinned-request-timestamp: <reason>` on its lines or the line above.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
MARKER = re.compile(r'unpinned-request-timestamp: \S')
HEADER = (
    'These tests price the bundled data at the current time, so a dated rate change breaks them. '
    'Pin the request timestamp in each (AGENTS.md, "Testing"):\n'
)


@dataclass(frozen=True, order=True)
class Violation:
    path: str
    line: int
    test: str
    fix: str

    def __str__(self) -> str:
        return f'{self.path}:{self.line}: {self.test}: {self.fix}'


def _marked(lines: list[str], first: int, last: int) -> bool:
    return any(MARKER.search(line) for line in lines[max(first - 2, 0) : last])


def _cli_prices(arguments: list[str]) -> bool:
    """The CLI prices when it runs `calc`, or a bare model with token flags."""
    return any(a == 'calc' or (a.startswith('--') and '-tokens' in a) for a in arguments) and not any(
        a.startswith('--timestamp') for a in arguments
    )


# Python


PYTHON_FIX = 'pass genai_request_timestamp=PRICES_AS_OF (tests/prices_as_of.py)'
CLI_FIX = "pass the CLI '--timestamp' set to PRICES_AS_OF"


def python_violations(path: str, source: str) -> list[Violation]:
    lines = source.splitlines()
    violations: list[Violation] = []

    def visit(node: ast.AST, test: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                visit(child, child.name)
                continue
            fix = _python_fix(child)
            if fix and isinstance(child, ast.expr) and not _marked(lines, child.lineno, child.end_lineno or 0):
                violations.append(Violation(path, child.lineno, test, fix))
            visit(child, test)

    visit(ast.parse(source), '<module>')
    return violations


def _python_fix(node: ast.AST) -> str | None:
    if isinstance(node, ast.List):
        arguments = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        return CLI_FIX if _cli_prices(arguments) else None
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
    timestamp = next((k.value for k in node.keywords if k.arg == 'genai_request_timestamp'), None)
    if name == 'calc':
        # `DataSnapshot.calc` takes the timestamp as its required fifth argument, by position or by keyword.
        if len(node.args) > 4:
            timestamp = node.args[4]
        elif timestamp is None:
            return None
    elif name != 'calc_price' or (len(node.args) == 1 and not node.keywords):
        # `ModelPrice.calc_price(usage)` prices rates that are already resolved, so it takes no timestamp.
        return None
    return None if _python_pinned(timestamp) else PYTHON_FIX


def _python_pinned(timestamp: ast.expr | None) -> bool:
    if timestamp is None or (isinstance(timestamp, ast.Constant) and timestamp.value is None):
        return False
    return not any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in {'now', 'utcnow', 'today'}
        for n in ast.walk(timestamp)
    )


# JavaScript, Go and Rust: scanned as text with comments and string contents blanked out.

_COMMENT = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/')
_STRINGS = {
    'js': re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\''),
    'go': re.compile(r'"(?:\\.|[^"\\\n])*"|`[^`]*`|\'(?:\\.|[^\'\\\n])+\''),
    'rust': re.compile(r'(?<!\w)b?r(#*)"[\s\S]*?"\1|"(?:\\.|[^"\\])*"|\'(?:\\.[^\']*|[^\\\'])\''),
}
# A template literal chunk runs from its opening backtick, or the `}` that closes a `${`, to the next `${` or backtick.
_JS_TEMPLATE = re.compile(r'[`}](?:\\.|\$(?!\{)|[^`\\$])*(?:`|\$\{|$)')
_JS_REGEX = re.compile(r'/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/')
_BRACKETS = {'(': 1, '[': 1, '{': 1, ')': -1, ']': -1, '}': -1}


@dataclass
class _Source:
    path: str
    raw: str
    masked: str
    strings: list[tuple[int, int]]

    def line(self, offset: int) -> int:
        return self.raw.count('\n', 0, offset) + 1

    def marked(self, start: int, end: int) -> bool:
        return _marked(self.raw.splitlines(), self.line(start), self.line(end))

    def text(self, span: tuple[int, int]) -> str:
        """A string literal's contents."""
        return self.raw[span[0] + 1 : span[1] - 1]


def _scan(path: str, raw: str, language: str) -> _Source:
    """Blank out comments and string contents, so brackets and names inside them don't count."""
    masked = list(raw)
    strings: list[tuple[int, int]] = []
    templates: list[int] = []  # brace depth of each open `${` in a JS template literal
    depth = 0
    last = ''  # the last character of code, to tell a JS regex literal from a division
    i = 0
    while i < len(raw):
        char = raw[i]
        if comment := _COMMENT.match(raw, i):
            end = comment.end()
        elif language == 'js' and (char == '`' or (char == '}' and templates and templates[-1] == depth)):
            if char == '}':
                templates.pop()
                depth -= 1
            template = _JS_TEMPLATE.match(raw, i)
            assert template, f'{path}: unterminated template literal'
            end = template.end()
            if raw.startswith('${', end - 2):
                depth += 1
                templates.append(depth)
            strings.append((i, end))
            last = '`'
        elif language == 'js' and char == '/' and last in '(,=:[!&|?{};' and (regex := _JS_REGEX.match(raw, i)):
            end = regex.end()
            last = '/'
        elif string := _STRINGS[language].match(raw, i):
            end = string.end()
            strings.append((i, end))
            last = '"'
        else:
            depth += _BRACKETS[char] if char in '{}' else 0
            last = last if char.isspace() else char
            i += 1
            continue
        masked[i:end] = [c if c == '\n' else ' ' for c in raw[i:end]]
        i = end
    return _Source(path, raw, ''.join(masked), strings)


def _close(masked: str, start: int) -> int:
    """The offset just past the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(masked)):
        depth += _BRACKETS.get(masked[i], 0)
        if depth == 0:
            return i + 1
    return len(masked)


def _enclosing(spans: list[tuple[int, int, str]], offset: int, default: str) -> tuple[int, int, str]:
    """The innermost span that contains `offset`."""
    return max((s for s in spans if s[0] <= offset < s[1]), default=(0, 0, default))


# JavaScript

JS_FIX = "pass timestamp: PRICES_AS_OF (from './pricesAsOf') in the calcPrice options"
_JS_ENGINE_IMPORT = re.compile(r"import\s*\{[^}]*\bcalcPrice\b[^}]*\}\s*from\s*'[^']*/engine'")
_JS_CALC_PRICE = re.compile(r'(?<![\w.])calcPrice\(')
_JS_TEST = re.compile(r'(?<![\w.])(?:it|test)(?:\.\w+)?\(')
_JS_CLOCK = re.compile(r'new Date\(\s*\)|Date\.now\(\)')


def js_violations(path: str, raw: str) -> list[Violation]:
    source = _scan(path, raw, 'js')
    masked = source.masked
    tests: list[tuple[int, int, str]] = []
    for match in _JS_TEST.finditer(masked):
        arguments = match.end()
        end = _close(masked, arguments - 1)
        if masked.startswith('(', end):  # it.each(table)(title, fn)
            arguments = end + 1
            end = _close(masked, end)
        title = next((s for s in source.strings if s[0] >= arguments), (0, 2))
        tests.append((match.start(), end, source.text(title)))

    def violation(start: int, end: int, fix: str) -> list[Violation]:
        test = _enclosing(tests, start, '<module>')[2]
        return [] if source.marked(start, end) else [Violation(path, source.line(start), test, fix)]

    violations: list[Violation] = []
    if not _JS_ENGINE_IMPORT.search(raw):
        for match in _JS_CALC_PRICE.finditer(masked):
            end = _close(masked, match.end() - 1)
            options = _split_arguments(masked, match.end(), end - 1)[2:]
            if not (options and _js_pinned(source, *options[0])):
                violations += violation(match.start(), end, JS_FIX)
    groups = {_innermost_group(masked, s[0]) for s in source.strings if _cli_prices([source.text(s)])}
    for start, end in sorted(groups):
        if _cli_prices([source.text(s) for s in source.strings if start < s[0] < end]):
            violations += violation(start, end, CLI_FIX)
    return violations


def _split_arguments(masked: str, start: int, end: int) -> list[tuple[int, int]]:
    arguments: list[tuple[int, int]] = []
    depth = 0
    for i in range(start, end):
        depth += _BRACKETS.get(masked[i], 0)
        if masked[i] == ',' and depth == 0:
            arguments.append((start, i))
            start = i + 1
    return [*arguments, (start, end)]


def _js_pinned(source: _Source, start: int, end: int) -> bool:
    """Whether calcPrice options, an object literal or a variable holding one, set a fixed timestamp."""
    options = source.masked[start:end].strip()
    if re.fullmatch(r'\w+', options):
        declarations = list(re.finditer(rf'\b(?:const|let|var)\s+{options}\s*(?::[^=]+)?=\s*(?=\{{)', source.masked))
        if not declarations:
            return False
        value = declarations[-1].end()
        return _js_pinned(source, value, _close(source.masked, value))
    if re.search(r'\btimestamp\b', options) and options.startswith('{'):
        return not _JS_CLOCK.search(source.raw[start:end])
    spreads = re.finditer(r'\.\.\.\s*(\w+)', options) if options.startswith('{') else ()
    return any(_js_pinned(source, *_word_span(source.masked, start, spread.group(1))) for spread in spreads)


def _word_span(masked: str, start: int, word: str) -> tuple[int, int]:
    offset = masked.index(word, start)
    return offset, offset + len(word)


def _innermost_group(masked: str, offset: int) -> tuple[int, int]:
    depth = 0
    for i in range(offset, -1, -1):
        depth += _BRACKETS.get(masked[i], 0)
        if depth > 0:
            return i, _close(masked, i)
    return 0, len(masked)


# Go and Rust: a function that prices the bundled data pins every request it builds.


@dataclass(frozen=True)
class _Language:
    language: str
    functions: re.Pattern[str]
    bundled: re.Pattern[str]
    requests: re.Pattern[str]
    pinned: re.Pattern[str]
    clock: re.Pattern[str]
    assignment: str  # a statement that sets the timestamp of the request variable named by `{}`
    fix: str
    request_end: Callable[[str, int], int]


def _go_request_end(masked: str, start: int) -> int:
    return _close(masked, masked.index('{', start))


_RUST_CHAIN_LINK = re.compile(r'\s*(?:\?|\.\w+)')


def _rust_request_end(masked: str, start: int) -> int:
    end = _close(masked, masked.index('(', start))
    while link := _RUST_CHAIN_LINK.match(masked, end):
        end = link.end()
        if masked.startswith('(', end):
            end = _close(masked, end)
    return end


GO = _Language(
    'go',
    functions=re.compile(r'^func\s+(?:\([^)]*\)\s*)?(\w+)', re.MULTILINE),
    bundled=re.compile(r'\bgenai_prices\.Calculate\(|(?<![\w.])Calculate\(|\bNewCalculator\(\)'),
    requests=re.compile(r'\bPriceRequest\{'),
    pinned=re.compile(r'\bTimestamp:'),
    clock=re.compile(r'\btime\.Now\(\)'),
    assignment=r'\b{}\.Timestamp\s*=[^\n]*',
    fix='set Timestamp: pricesAsOf in its PriceRequest',
    request_end=_go_request_end,
)
RUST = _Language(
    'rust',
    functions=re.compile(r'\bfn\s+(\w+)'),
    bundled=re.compile(r'\bgenai_prices::calculate\(|(?<![\w.:])(?<!fn )calculate\(|\bCalculator::bundled\(\)'),
    requests=re.compile(r'\bPriceRequest::new\(|\.price_request\('),
    pinned=re.compile(r'\.with_timestamp\('),
    clock=re.compile(r'\bSystemTime::now\(\)'),
    assignment=r'\b{}\.timestamp\s*=[^;]*',
    fix='chain .with_timestamp(prices_as_of()) onto its PriceRequest',
    request_end=_rust_request_end,
)


def go_violations(path: str, raw: str) -> list[Violation]:
    return _function_violations(path, raw, GO)


def rust_violations(path: str, raw: str) -> list[Violation]:
    return _function_violations(path, raw, RUST)


def _function_violations(path: str, raw: str, language: _Language) -> list[Violation]:
    source = _scan(path, raw, language.language)
    masked = source.masked
    starts = [(m.start(), m.group(1)) for m in language.functions.finditer(masked)]
    if language is GO:
        functions = [(s, e, n) for (s, n), (e, _) in zip(starts, [*starts[1:], (len(masked), '')])]
    else:
        functions = [(s, _close(masked, masked.index('{', s)), n) for s, n in starts]

    def pinned(text: str) -> bool:
        return bool(language.pinned.search(text)) and not language.clock.search(text)

    violations: set[Violation] = set()
    for call in language.bundled.finditer(masked):
        start, end, test = _enclosing(functions, call.start(), '<module>')
        body = masked[start:end]
        if call.group().endswith('()'):
            if '.calculate(' not in body and language is RUST:
                continue
            argument = ''
        else:
            argument = masked[call.end() : _close(masked, call.end() - 1) - 1]
        variable = argument.strip().lstrip('&')
        assigned = re.fullmatch(r'\w+', variable) and re.search(language.assignment.format(variable), body)
        if pinned(argument) or (assigned and not language.clock.search(assigned.group())):
            continue
        if source.marked(call.start(), call.end()):
            continue
        # A request built in the call is the one to pin; otherwise it is built somewhere in the function.
        offset, region = (call.end(), argument) if language.requests.search(argument) else (start, body)
        requests = [
            (offset + r.start(), language.request_end(masked, offset + r.start()))
            for r in language.requests.finditer(region)
        ]
        if not requests:
            violations.add(
                Violation(path, source.line(call.start()), test, f'build its request in {test} and {language.fix}')
            )
        for request_start, request_end in requests:
            if not pinned(masked[request_start:request_end]) and not source.marked(request_start, request_end):
                violations.add(Violation(path, source.line(request_start), test, language.fix))
    return sorted(violations)


@pytest.mark.parametrize(
    ('directory', 'pattern', 'violations'),
    [
        ('tests', '*.py', python_violations),
        ('packages/js/src/__tests__', '*.ts', js_violations),
        ('packages/go', '*_test.go', go_violations),
        ('packages/rust/tests', '*.rs', rust_violations),
    ],
    ids=['python', 'javascript', 'go', 'rust'],
)
def test_bundled_price_tests_pin_the_request_timestamp(
    directory: str, pattern: str, violations: Callable[[str, str], list[Violation]]
):
    found = [
        str(v)
        for path in sorted((ROOT / directory).rglob(pattern))
        for v in violations(str(path.relative_to(ROOT)), path.read_text())
    ]
    assert not found, HEADER + '\n'.join(found)


def _found(violations: list[Violation]) -> list[str]:
    return [str(v) for v in violations]


def test_python_check():
    source = """\
from genai_prices import Usage, calc_price

async def test_unpinned():
    calc_price(Usage(input_tokens=1), 'gpt-4o', provider_id='openai')
    calc_price(Usage(input_tokens=1), 'gpt-4o', genai_request_timestamp=None)
    calc_price(Usage(input_tokens=1), 'gpt-4o', genai_request_timestamp=datetime.now(tz=UTC))
    extract_usage(body).calc_price()
    snapshot.calc(usage, 'gpt-4o', None, None, None)
    snapshot.calc(usage, 'gpt-4o', None, None, genai_request_timestamp=None)
    cli_logic(['calc', '--input-tokens', '1000', 'gpt-4o'])

def test_pinned():
    calc_price(Usage(input_tokens=1), 'gpt-4o', genai_request_timestamp=PRICES_AS_OF)
    extract_usage(body).calc_price(genai_request_timestamp=datetime(2026, 12, 9, tzinfo=UTC))
    snapshot.calc(usage, 'gpt-4o', None, None, PRICES_AS_OF)
    snapshot.calc(usage=usage, model_ref='gpt-4o', provider_id=None, provider_api_url=None, genai_request_timestamp=PRICES_AS_OF)
    calculator.calc(1, 2)
    model_price.calc_price(usage)
    handlers[0](usage)
    cli_logic(['calc', '--timestamp', '2026-12-09', 'gpt-4o'])
    # unpinned-request-timestamp: checks that the timestamp defaults to now
    calc_price(Usage(input_tokens=1), 'gpt-4o')

calc_price(usage, 'gpt-4o')
"""
    assert _found(python_violations('tests/test_x.py', source)) == [
        f'tests/test_x.py:4: test_unpinned: {PYTHON_FIX}',
        f'tests/test_x.py:5: test_unpinned: {PYTHON_FIX}',
        f'tests/test_x.py:6: test_unpinned: {PYTHON_FIX}',
        f'tests/test_x.py:7: test_unpinned: {PYTHON_FIX}',
        f'tests/test_x.py:8: test_unpinned: {PYTHON_FIX}',
        f'tests/test_x.py:9: test_unpinned: {PYTHON_FIX}',
        f'tests/test_x.py:10: test_unpinned: {CLI_FIX}',
        f'tests/test_x.py:24: <module>: {PYTHON_FIX}',
    ]


def test_javascript_check():
    source = """\
import { calcPrice } from '../api'

describe('prices', () => {
  it('unpinned', () => {
    calcPrice(usage, 'gpt-4o')
    calcPrice(usage, 'gpt-4o', { providerId: 'openai' })
    calcPrice(usage, 'gpt-4o', { providerId: 'openai', timestamp: new Date() })
    calcPrice(usage, 'gpt-4o', undeclared)
    calcPrice(usage, 'gpt-4o', makeOptions())
    calcPrice(usage, 'gpt-4o', { ...undeclared })
    runCli('calc', 'gpt-4o', '--input-tokens=1000')
  })

  it.each([1, 2])('pinned %s', () => {
    const options: PriceOptions = { providerId: 'openai', timestamp: PRICES_AS_OF }
    calcPrice(usage, 'gpt-4o', options)
    calcPrice(usage, 'gpt-4o', { ...options, priceContext: { service_tier: 'flex' } })
    calcPrice(usage, `${'gpt'}-${`4${'o'}`}`, { timestamp: new Date('2026-12-09T00:00:00Z') })
    expect(`${calcPrice(usage, 'gpt-4o', options)?.total_price}`).toMatch(/calcPrice\\(usage, ['"]x/)
    expect(total / 2).toBe(1)
    // calcPrice(usage, 'gpt-4o')
    /* calcPrice(usage, 'gpt-4o') */
    runCli('calc', 'gpt-4o', `--timestamp=${date}`)
    // unpinned-request-timestamp: checks that the timestamp defaults to now
    calcPrice(usage, 'gpt-4o')
  })
})
"""
    assert _found(js_violations('src/__tests__/x.test.ts', source)) == [
        f'src/__tests__/x.test.ts:5: unpinned: {JS_FIX}',
        f'src/__tests__/x.test.ts:6: unpinned: {JS_FIX}',
        f'src/__tests__/x.test.ts:7: unpinned: {JS_FIX}',
        f'src/__tests__/x.test.ts:8: unpinned: {JS_FIX}',
        f'src/__tests__/x.test.ts:9: unpinned: {JS_FIX}',
        f'src/__tests__/x.test.ts:10: unpinned: {JS_FIX}',
        f'src/__tests__/x.test.ts:11: unpinned: {CLI_FIX}',
    ]
    assert _found(js_violations('src/__tests__/cli.test.ts', "const flag = '--input-tokens=1000'\n")) == [
        f'src/__tests__/cli.test.ts:1: <module>: {CLI_FIX}'
    ]
    engine = "import { calcPrice } from '../engine'\ncalcPrice(usage, { input_mtok: 1 })\n"
    assert js_violations('src/__tests__/engine.test.ts', engine) == []


def test_go_check():
    source = """\
package genai_prices_test

func TestUnpinned(t *testing.T) {
	genai_prices.Calculate(genai_prices.PriceRequest{Model: "gpt-5"})
	genai_prices.Calculate(genai_prices.PriceRequest{Model: "gpt-5", Timestamp: time.Now()})
	request := genai_prices.PriceRequest{Model: "gpt-5"}
	request.Timestamp = time.Now()
	genai_prices.Calculate(request)
}

func TestTable(t *testing.T) {
	for _, test := range []struct{ request genai_prices.PriceRequest }{
		{request: genai_prices.PriceRequest{Model: "gpt-5", Timestamp: pricesAsOf}},
		{request: genai_prices.PriceRequest{Model: "o3"}},
	} {
		genai_prices.Calculate(test.request)
	}
}

func price(request genai_prices.PriceRequest) { genai_prices.Calculate(request) }

func TestNewCalculator(t *testing.T) {
	calculator, _ := genai_prices.NewCalculator()
	calculator.Calculate(genai_prices.PriceRequest{Model: "gpt-5"})
}

func TestPinned(t *testing.T) {
	genai_prices.Calculate(genai_prices.PriceRequest{Model: "gpt-5", Timestamp: pricesAsOf})
	request := genai_prices.PriceRequest{Model: "gpt-5"}
	request.Timestamp = pricesAsOf
	genai_prices.Calculate(request)
	synthetic.Calculate(genai_prices.PriceRequest{Model: "m", Usage: genai_prices.Usage{"a": 1}})
	// unpinned-request-timestamp: checks that the timestamp defaults to now
	genai_prices.Calculate(genai_prices.PriceRequest{Model: "gpt-5"})
	_ = `PriceRequest{Model: "raw"}` + "Calculate(" + 'x'
}
"""
    fix = GO.fix
    assert _found(go_violations('x_test.go', source)) == [
        f'x_test.go:4: TestUnpinned: {fix}',
        f'x_test.go:5: TestUnpinned: {fix}',
        f'x_test.go:6: TestUnpinned: {fix}',
        f'x_test.go:14: TestTable: {fix}',
        f'x_test.go:20: price: build its request in price and {fix}',
        f'x_test.go:24: TestNewCalculator: {fix}',
    ]


def test_rust_check():
    source = """\
#[test]
fn unpinned() {
    genai_prices::calculate(&PriceRequest::new("gpt-5", &usage)).unwrap();
    let request = extracted.price_request()?;
    genai_prices::calculate(&request);
    genai_prices::calculate(&PriceRequest::new("gpt-5", &usage).with_timestamp(SystemTime::now()));
}

#[test]
fn bundled_calculator() {
    let calculator = Calculator::bundled();
    calculator.calculate(&PriceRequest::new("gpt-5", &usage).with_provider_id("openai")).unwrap();
}

fn helper(request: &PriceRequest<'_>) -> f64 {
    genai_prices::calculate(request).unwrap().total_price
}

#[test]
fn identity() {
    assert!(std::ptr::eq(Calculator::bundled(), Calculator::bundled()));
}

#[test]
fn pinned() {
    let price = |request: PriceRequest<'_>| genai_prices::calculate(&request.with_timestamp(prices_as_of()));
    let mut request = PriceRequest::new("gpt-5", &usage);
    request.timestamp = Some(prices_as_of());
    genai_prices::calculate(&request);
    calculator(r#"[{"id": "calculate("}]"#).calculate(&PriceRequest::new("m", &usage));
    let quote = '"';
    let escaped = '\\\\'';
    // unpinned-request-timestamp: checks that the timestamp defaults to now
    genai_prices::calculate(&PriceRequest::new("gpt-5", &usage));
}
"""
    fix = RUST.fix
    assert _found(rust_violations('tests/x.rs', source)) == [
        f'tests/x.rs:3: unpinned: {fix}',
        f'tests/x.rs:4: unpinned: {fix}',
        f'tests/x.rs:6: unpinned: {fix}',
        f'tests/x.rs:12: bundled_calculator: {fix}',
        f'tests/x.rs:16: helper: build its request in helper and {fix}',
    ]


def test_unbalanced_brackets_close_at_the_end():
    assert _close('((', 0) == 2
