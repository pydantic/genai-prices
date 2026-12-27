"""Every importer the scheduled price update runs must survive one unreadable source row and a truncated source.

An importer that fails on one malformed row blocks every other model of its provider, and one that skips rows without
a floor can empty its provider's update without failing. These checks read each scheduled importer's module, so a new
or rewritten importer meets them before it reaches the schedule.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from .test_price_update_workflows import read_workflow

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / 'prices/src/prices'


def scheduled_importers() -> list[str]:
    """The importers in the hourly and weekly matrices of the `Update prices` workflow."""
    matrix = read_workflow('update-prices.yml')['jobs']['import']['strategy']['matrix']['importer']
    weekly, hourly = re.findall(r"'(\[[^']*\])'", matrix)
    return [*json.loads(weekly), *json.loads(hourly)]


def importer_module(importer: str) -> str:
    """The `prices/src/prices/source_*.py` module that `make <importer>-get` runs."""
    recipe = re.search(rf'^{re.escape(importer)}-get:.*\n\t+uv run -m prices (\w+)$', MAKEFILE, flags=re.MULTILINE)
    assert recipe is not None, f'Makefile has no `{importer}-get` target running `uv run -m prices <command>`'
    module = CLI_MODULES.get(recipe[1])
    assert module is not None, f'prices/__main__.py does not import `{recipe[1]}` from a source module'
    return module


MAKEFILE = (ROOT / 'Makefile').read_text()
CLI_MODULES = {
    alias.name: node.module
    for node in ast.parse((SOURCES / '__main__.py').read_text()).body
    if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith('source_')
    for alias in node.names
}
SCHEDULED = scheduled_importers()


def module_tree(importer: str) -> ast.Module:
    return ast.parse((SOURCES / f'{importer_module(importer)}.py').read_text())


def method_calls(tree: ast.Module, name: str) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == name
    ]


def test_the_schedule_lists_importers() -> None:
    assert len(SCHEDULED) > 2
    assert len(set(SCHEDULED)) == len(SCHEDULED)


@pytest.mark.parametrize('importer', SCHEDULED)
def test_scheduled_importer_writes_prices_through_upsert_models(importer: str) -> None:
    tree = module_tree(importer)

    # `upsert_models` adds a dated entry for each rate change; `update_model(..., set_prices=True)` skips its checks.
    assert method_calls(tree, 'upsert_models'), f'{importer_module(importer)} never calls `upsert_models`'
    assert not [
        call
        for call in method_calls(tree, 'update_model')
        for keyword in call.keywords
        if keyword.arg == 'set_prices'
        and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is False)
    ], f'{importer_module(importer)} sets prices with `update_model` instead of `upsert_models`'


@pytest.mark.parametrize('importer', SCHEDULED)
def test_scheduled_importer_skips_unreadable_rows(importer: str) -> None:
    rows = [
        item
        for node in ast.walk(module_tree(importer))
        if isinstance(node, ast.With)
        for item in node.items
        if isinstance(call := item.context_expr, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == 'skipping_unreadable_row'
    ]

    assert rows, (
        f'{importer_module(importer)} reads no row inside `skipping_unreadable_row(...)`, so one malformed row fails '
        'the whole importer. Read each row inside it and raise `UnreadableRowError` for a row in an unexpected shape.'
    )


@pytest.mark.parametrize('importer', SCHEDULED)
def test_scheduled_importer_refuses_a_truncated_source(importer: str) -> None:
    tree = module_tree(importer)
    floors = [
        node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and [target.id for target in node.targets if isinstance(target, ast.Name)] == ['MIN_MODEL_COUNT']
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, int)
    ]
    reads = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id == 'MIN_MODEL_COUNT' and isinstance(node.ctx, ast.Load)
    ]

    # Skipped rows must not let a source that lost most of its models pass as a small update.
    assert len(floors) == 1 and floors[0] >= 1, f'{importer_module(importer)} defines no positive `MIN_MODEL_COUNT`'
    assert reads, f'{importer_module(importer)} defines `MIN_MODEL_COUNT` but never checks it'
    floors_passed = [
        [keyword.value for keyword in call.keywords if keyword.arg == 'min_count']
        for call in method_calls(tree, 'upsert_models')
    ]
    assert all(
        len(values) == 1
        and (
            (isinstance(value := values[0], ast.Name) and value.id == 'MIN_MODEL_COUNT')
            or (isinstance(value, ast.Constant) and isinstance(value.value, int) and value.value >= 1)
        )
        for values in floors_passed
    ), f'{importer_module(importer)} calls `upsert_models` without a positive `min_count`'


@pytest.mark.parametrize('importer', SCHEDULED)
def test_scheduled_importer_has_its_own_tests(importer: str) -> None:
    module = importer_module(importer)

    assert (ROOT / f'tests/test_{module}.py').is_file(), f'{module} has no tests/test_{module}.py'


@pytest.mark.parametrize('importer', SCHEDULED)
def test_scheduled_importer_retries_transient_failures(importer: str) -> None:
    tree = module_tree(importer)

    # An importer may open a client to pass to `fetch`, but not send a request with it.
    direct = [
        f'{node.value.id}.{node.attr}'
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in ('httpx2', 'client')
    ]
    assert set(direct) <= {'httpx2.Client'} and not method_calls(tree, 'raise_for_status'), (
        f'{importer_module(importer)} sends its own requests. Use `prices.fetch.fetch`, which retries timeouts and 5xxs.'
    )
