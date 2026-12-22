from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TypeAlias

from prices.prices_types import ClauseEquals, ModelInfo, ModelPrice, Provider, StartDateConstraint, Tier, TieredPrices
from prices.update import ProviderYaml, UnreadableRowError, report_manual_update, skipping_unreadable_row
from prices.utils import get_markdown, package_dir

PRICING_URL = 'https://aistudio.google.com/docs/pricing.md'
MIN_MODEL_COUNT = 15
MODEL_IDS = re.compile(r'\[`([\w.-]+)`\]')
# The italic list of model IDs under each heading, which may wrap across lines.
MODEL_ID_LIST = re.compile(r'^ *\*(\[`.*?)\*$', re.MULTILINE | re.DOTALL)
MARKDOC_TABLE = re.compile(r'{% table %}(.*?){% /table %}', re.DOTALL)
RATE = re.compile(
    r'\$(?P<price>\d+(?:\.\d+)?)'
    r'(?:,? prompts (?P<op><=|>) (?P<threshold>\d+)k(?: tokens)?)?'
    r'(?: or \$[\d.]+/min)?'
    r'(?: \((?P<modalities>[a-z /,]+)\))?'
    r'(?: (?P<when>through|starting) (?P<date>\w+ \d+, \d{4})\.)?'
)
# A free quota, then one rate per 1,000 searches; any other text in the cell makes the model unreadable.
SEARCH_RATE = re.compile(
    r'(?:[\d,]+ (?:RPD|(?:free search )?requests per month)(?: \((?:free|shared)[^()]*\))?, )?then \$(\d+(?:\.\d+)?) (?:per|/) 1,000 (?:requests|grounded prompts)'
    r'(?: for text and image-based grounding)?'
    r'(?: \(subject to a \[daily cap\]\([^)]*\) of [\d,]+ requests per day\))?\.?'
)
MODALITIES = {'text', 'image', 'reference image', 'audio', 'video'}
NOISE = [
    re.compile(r'{% sup %}[^{]*{% /sup %}'),
    # The equivalence can be followed by prose, then another actual rate.  Only strip it through the next complete
    # rate: an equivalence such as "$0.039 per image" is not itself a per-token rate.
    re.compile(
        r',? equivalent to .*?(?=\s+\$\d+(?:\.\d+)?'
        r'(?:,? prompts (?:<=|>) \d+k(?: tokens)?)?'
        r'(?: or \$[\d.]+/min)?'
        r'(?: \([a-z /,]+\))?'
        r'(?: (?:through|starting) \w+ \d+, \d{4}\.)?'
        r'(?=\s*(?:\$|$))|$)',
        re.IGNORECASE,
    ),
    re.compile(r' ?\(\$[\d.]+ per \w+\)'),
    re.compile(r' ?\$[\d.]+ / 1,000,000 tokens per hour \(storage price\)(?: (?:through|starting) \w+ \d+, \d{4}\.)?'),
    re.compile(r' ?Implicit caching only \(explicit caching is not supported\)\.'),
    # Genie 4 bills its audio inside the video rate: "$17.50 (video, audio included)".
    re.compile(r', audio included(?=\))'),
]
ROWS = {
    'Input price': 'input',
    'Text input price': 'input',
    'Image input price': 'input_image',
    'Audio input price': 'input_audio',
    'Video input price': 'input_video',
    'Output price': 'output',
    'Context caching price': 'cache_read',
}
MODALITY_KEYS = {
    'input': {'audio': 'input_audio_mtok', 'image': 'input_image_mtok', 'video': 'input_video_mtok'},
    'output': {'audio': 'output_audio_mtok', 'image': 'output_image_mtok', 'video': 'output_video_mtok'},
    'cache_read': {'audio': 'cache_audio_read_mtok'},
}

Rate: TypeAlias = 'Decimal | TieredPrices'


class ScheduledRateError(UnreadableRowError):
    """A rate that starts after the day the page is read, so only a dated entry can record it."""

    def __init__(self, start: date) -> None:
        super().__init__(f'a rate starts on {start}, which a dated entry must record')
        self.start = start


def parse_pricing_markdown(
    markdown: str, today: date | None = None, provider: Provider | None = None
) -> list[ModelInfo]:
    today = today or date.today()
    models: list[ModelInfo] = []
    unreadable: set[str] = set()
    for section in re.split(r'^## ', markdown, flags=re.MULTILINE)[1:]:
        heading, _, body = section.partition('\n')
        heading = re.sub(r'\s*{%.*?%}', '', heading)
        model_ids = MODEL_IDS.findall(id_list[1]) if (id_list := MODEL_ID_LIST.search(body)) else []
        table = MARKDOC_TABLE.search(body.split('{% tab title="Standard" %}', 1)[-1])
        if table is None:
            continue
        if not model_ids:
            # These are catalog-wide tool tables, not a model section with an unreadable ID list.
            if heading not in {'Pricing for tools', 'Pricing for agents'}:
                report_manual_update(f'Google: skipped {heading}, its model ids cannot be read; update it by hand')
            continue
        with skipping_unreadable_row('Google', unreadable) as row:
            row.model_ids.update(model_ids)
            header, *rows = _markdoc_rows(table[1])
            if len(header) != 3 or 'per 1M tokens' not in header[2]:
                report_manual_update(f'Google: skipped {heading}, its prices are not per 1M tokens; update it by hand')
                continue
            cells = {label: paid for label, _, paid in rows}
            try:
                prices = _prices(cells, today)
            except ScheduledRateError as e:
                if provider is None or not all(_records(provider.find_model(i), e.start, cells) for i in model_ids):
                    report_manual_update(f'Google: skipped {heading}, {e}; update it by hand')
                continue
            if prices.input_mtok is None:
                report_manual_update(f'Google: skipped {heading}, it has no paid input price; update it by hand')
                continue
            models.extend(
                ModelInfo(id=model_id, match=ClauseEquals(equals=model_id), prices=prices, prices_checked=today)
                for model_id in model_ids
            )
    # A model with an unreadable section keeps its prices, rather than taking them from another section.
    return [model for model in models if model.id not in unreadable]


def main(provider_path: Path | None = None) -> None:
    provider_yaml = ProviderYaml(provider_path or package_dir / 'providers/google.yml')
    models: list[ModelInfo] = []
    for model in parse_pricing_markdown(get_markdown(PRICING_URL), provider=provider_yaml.provider):
        if provider_yaml.provider.find_model(model.id) is None:
            report_manual_update(f'Google: skipped {model.id}, it is not in google.yml yet; add it by hand')
        else:
            models.append(model)
    added, updated = provider_yaml.upsert_models(models, source='Google', min_count=MIN_MODEL_COUNT)
    print(f'Google prices updated: {added} added, {updated} updated')


def get_google_prices() -> None:  # pragma: no cover - thin CLI alias for main
    """Download and update Gemini API prices."""
    main()


def _records(model: ModelInfo | None, start: date, cells: dict[str, str]) -> bool:
    try:
        scheduled = {key: rate for key, rate in _prices(cells, start) if rate is not None}
    except UnreadableRowError:
        return False
    entries = model.prices if model is not None and isinstance(model.prices, list) else []
    return any(
        isinstance(entry.constraint, StartDateConstraint)
        and entry.constraint.start_date == start
        and all(dict(entry.prices).get(key) == rate for key, rate in scheduled.items())
        for entry in entries
    )


def _markdoc_rows(table: str) -> list[list[str]]:
    """Return a Markdoc table's rows, header first; a `* ` item starts a cell, and indented lines continue it."""
    rows: list[list[str]] = []
    for block in re.split(r'^ *--- *$', table, flags=re.MULTILINE):
        cells: list[str] = []
        for line in block.splitlines():
            line = line.strip().removesuffix('\\\\').strip()
            if line == '*' or line.startswith('* '):
                cells.append(line[2:])
            elif line:
                cells[-1] += f' {line}'
        if rows and len(cells) != len(rows[0]):
            raise UnreadableRowError(f'Table row has {len(cells)} cells, header has {len(rows[0])}: {cells}')
        rows.append(cells)
    return rows


def _prices(cells: dict[str, str], today: date) -> ModelPrice:
    keys: dict[str, Rate] = {}
    for label, cell in cells.items():
        if label.startswith('Grounding with Google') and 'Search' in label:
            if cell.strip() in ('Not available', ''):
                continue
            if (search := SEARCH_RATE.fullmatch(cell.strip())) is None:
                raise UnreadableRowError(f'unreadable search price {cell!r}')
            if 'web_searches_kcount' in keys:
                raise UnreadableRowError('web_searches_kcount is priced twice')
            keys['web_searches_kcount'] = Decimal(search[1])
            continue
        row = next((row for prefix, row in ROWS.items() if label.startswith(prefix)), None)
        # Gemini Decision 1 lists its output price as "Not applicable (0 output tokens)".
        if row is None:
            # Tables also include non-price metadata (for example, whether Google uses a request to improve its
            # products). A newly named price row must stop this model's update rather than retain a curated rate.
            if 'price' in label.lower():
                raise UnreadableRowError(f'unknown Google pricing row {label!r}')
            continue
        if cell.strip() in ('Not available', '') or cell.startswith('Not applicable'):
            continue
        for key, rate in _cell_rates(row, cell, today).items():
            if key in keys:
                raise UnreadableRowError(f'{key} is priced twice')
            keys[key] = rate
    return ModelPrice.model_validate(keys)


def _cell_rates(row: str, cell: str, today: date) -> dict[str, Rate]:
    text = cell
    for noise in NOISE:
        text = noise.sub('', text)
    text = ' '.join(text.split())
    matches = list(RATE.finditer(text))
    if not matches or ' '.join(m[0] for m in matches) != text:
        raise UnreadableRowError(f'unreadable price {cell!r}')

    # A "through <date>." or "starting <date>." clause dates every rate since the previous clause. A future
    # "through" rate remains in effect; the rates after it are not active until that date has passed.
    current: list[re.Match[str]] = []
    pending: list[re.Match[str]] = []
    future_through = False
    for match in matches:
        pending.append(match)
        if match['when'] is None:
            continue
        boundary = datetime.strptime(match['date'], '%B %d, %Y').date()
        if match['when'] == 'through':
            if today <= boundary:
                current = pending
                future_through = True
        else:
            if boundary > today:
                raise ScheduledRateError(boundary)
            current = pending
            future_through = False
        pending = []
    if pending and not future_through:
        current = pending

    rates: dict[str, Rate] = {}
    tiers = [m for m in current if m['op']]
    if tiers:
        if [m['op'] for m in current] != ['<=', '>'] or tiers[0]['threshold'] != tiers[1]['threshold']:
            raise UnreadableRowError(f'unpaired prompt-size tiers in {cell!r}')
        tier = Tier(start=int(tiers[0]['threshold']) * 1000, price=Decimal(tiers[1]['price']))
        return {f'{row}_mtok': TieredPrices(base=Decimal(tiers[0]['price']), tiers=[tier])}

    for match in current:
        modalities = set(re.split(r'\s*(?:/|,|\band\b)\s*', match['modalities'] or 'text'))
        modalities = {modality.removesuffix('s') for modality in modalities if modality} - {'thinking'}
        # A qualifier that names no modality, such as `(promotional)`, must not read as the text rate.
        if not modalities <= MODALITIES:
            raise UnreadableRowError(f'unexpected modalities in {cell!r}')
        if 'text' in modalities or row not in MODALITY_KEYS or len(current) == 1:
            keys = {f'{row}_mtok'}
        else:
            keys = {MODALITY_KEYS[row].get(modality, '') for modality in modalities}
        if '' in keys or keys & rates.keys():
            raise UnreadableRowError(f'unexpected modalities in {cell!r}')
        rates |= dict.fromkeys(keys, Decimal(match['price']))
    return rates
