from __future__ import annotations

import argparse
import json
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any


def is_v2_schema_compatible(baseline: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """Allow optional price variants and the transition to dynamic unit names."""
    normalized = deepcopy(candidate)
    baseline_properties = baseline['$defs']['ModelInfo']['properties']
    model = normalized['$defs']['ModelInfo']
    if 'price_variants' not in baseline_properties and 'price_variants' in model['properties']:
        if 'price_variants' in model.get('required', []):
            return False
        del model['properties']['price_variants']
        normalized['$defs'].pop('PriceVariant', None)

    # Restore the old vocabulary for comparison only when the destination enum is removed.
    # A price can lose its explicit entry only if the catch-all schema validates it identically.
    old_dest = baseline['$defs'].get('UsageExtractorMapping', {}).get('properties', {}).get('dest', {})
    dest = normalized['$defs'].get('UsageExtractorMapping', {}).get('properties', {}).get('dest', {})
    if 'enum' in old_dest and 'enum' not in dest:
        dest['enum'] = old_dest['enum']
        prices = normalized['$defs']['ModelPrice']
        for key, entry in baseline['$defs']['ModelPrice']['properties'].items():
            constraints = {k: v for k, v in entry.items() if k not in ('title', 'description')}
            if constraints == prices.get('additionalProperties'):
                prices['properties'].setdefault(key, entry)
    return normalized == baseline


def main() -> None:
    parser = argparse.ArgumentParser(description='Check the published v2 schema against its legacy contract')
    parser.add_argument('--base', required=True)
    parser.add_argument('schemas', nargs='+')
    args = parser.parse_args()
    for schema in args.schemas:
        baseline = json.loads(subprocess.check_output(['git', 'show', f'{args.base}:{schema}']))
        candidate = json.loads(Path(schema).read_text())
        if not is_v2_schema_compatible(baseline, candidate):
            parser.error(f'{schema}: the existing v2 schema changed outside the allowed extensions')


if __name__ == '__main__':
    main()
