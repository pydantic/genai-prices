from datetime import date
from pathlib import Path
from typing import Any

import httpx2

from prices.prices_types import ClauseEquals, ClauseOr, ModelInfo, ModelPrice
from prices.update import ProviderYaml, UnreadableRowError, skipping_unreadable_row
from prices.utils import package_dir

MODELS_URL = 'https://router.huggingface.co/v1/models'
MIN_MODEL_COUNT = 50


def get_model_infos(models: list[dict[str, Any]]) -> dict[str, list[ModelInfo]]:
    """Each router provider's priced models. A model the router lists in a shape it cannot read is skipped for all."""
    model_infos: dict[str, list[ModelInfo]] = {}
    for model in models:
        with skipping_unreadable_row('HuggingFace') as row:
            model_id = model['id']
            row.model_ids.add(str(model_id))
            model_id_prefix = model['owned_by'] + '/'
            if not model_id.startswith(model_id_prefix):
                raise UnreadableRowError(f'HuggingFace model {model_id} is not named after its owner {model_id_prefix}')
            model_name = model_id.removeprefix(model_id_prefix)
            infos: dict[str, ModelInfo] = {}
            providers: set[str] = set()
            for provider_info in model['providers']:
                provider = provider_info['provider']
                if not isinstance(provider, str):
                    raise UnreadableRowError(f'HuggingFace lists provider {provider!r} for {model_id}')
                if provider in providers:
                    raise UnreadableRowError(f'HuggingFace lists {provider} twice for {model_id}')
                providers.add(provider)
                pricing = provider_info.get('pricing')
                if not pricing:
                    continue
                infos[provider] = ModelInfo(
                    id=model_id,
                    name=model_name,
                    prices=ModelPrice(
                        input_mtok=pricing['input'] or None,
                        output_mtok=pricing['output'] or None,
                    ),
                    match=ClauseOr(
                        or_=[  # pyright: ignore[reportCallIssue]
                            ClauseEquals(equals=model_id.lower()),
                            ClauseEquals(equals=model_id.lower() + '-fast'),
                        ]
                    ),
                    context_window=provider_info.get('context_length'),
                    prices_checked=date.today(),
                )
            for provider, info in infos.items():
                model_infos.setdefault(provider, []).append(info)
    return dict(sorted(model_infos.items()))


def main(providers_dir: Path | None = None) -> None:
    providers_dir = providers_dir or package_dir / 'providers'
    response = httpx2.get(MODELS_URL, timeout=30.0, follow_redirects=True)
    response.raise_for_status()
    model_infos = get_model_infos(response.json()['data'])
    # Each sub-provider can legitimately list very few models, so only the router as a whole is checked.
    if (total := sum(map(len, model_infos.values()))) < MIN_MODEL_COUNT:
        raise RuntimeError(
            f'HuggingFace router returned only {total} priced models; expected at least {MIN_MODEL_COUNT}'
        )

    for provider, infos in model_infos.items():
        path = providers_dir / f'huggingface_{provider}.yml'
        if not path.exists():
            # A new provider file also needs the price-check allowlists, which an unattended run can't update.
            print(f'HuggingFace ({provider}) skipped: {path.name} does not exist, add it with the add-provider skill')
            continue
        added, updated = ProviderYaml(path).upsert_models(infos, source=f'HuggingFace ({provider})', min_count=1)
        print(f'HuggingFace ({provider}) prices updated: {added} added, {updated} updated')


def get_huggingface_prices():  # pragma: no cover - thin CLI alias for main
    """Download and update HuggingFace provider prices."""
    main()


if __name__ == '__main__':
    main()
