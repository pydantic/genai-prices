from __future__ import annotations

import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import partial

import httpx2

RETRY_DELAYS = (10, 60)
# The importer jobs time out after 10 minutes, so a source asking for a longer wait is left to the next hourly run.
MAX_RETRY_DELAY = 120


def fetch(url: str, *, params: dict[str, str] | None = None, client: httpx2.Client | None = None) -> httpx2.Response:
    """GET `url`, retrying timeouts, connection failures, 429s and 5xxs, and raise for any other error status.

    A retry waits as long as the `Retry-After` header asks, or `RETRY_DELAYS` without one.
    """
    get = client.get if client else partial(httpx2.get, timeout=30.0, follow_redirects=True)
    for default_delay in RETRY_DELAYS:
        try:
            response = get(url, params=params)
        except httpx2.TransportError as exc:
            reason, delay = repr(exc), default_delay
        else:
            if response.status_code != 429 and response.status_code < 500:
                break
            reason, delay = str(response.status_code), _retry_after(response, default_delay)
            if delay > MAX_RETRY_DELAY:
                break
        print(f'{url} failed with {reason}; retrying in {delay:.0f}s')
        time.sleep(delay)
    else:
        response = get(url, params=params)
    response.raise_for_status()
    return response


def _retry_after(response: httpx2.Response, default: float) -> float:
    """Read `Retry-After`, which is either a number of seconds or an HTTP date."""
    value = response.headers.get('Retry-After', '')
    if value.isdecimal():
        return int(value)
    try:
        retry_at = parsedate_to_datetime(value)
    except ValueError:
        return default
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=UTC)
    return max(0, (retry_at - datetime.now(UTC)).total_seconds())
