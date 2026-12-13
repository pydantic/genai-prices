#!/usr/bin/env bash
# Runs a test command once for each future price `start_date`, with GENAI_PRICES_TEST_DATE set to that date.
# Each package's test setup reads it and runs the suite as of midnight UTC on that date, so a test that prices a
# model without pinning the request timestamp fails now instead of on the day a scheduled price takes effect.
#
#   scripts/run_at_future_start_dates.sh uv run pytest
set -euo pipefail

data="$(dirname "$0")/../prices/new_data/v2/data.json"
dates="$(jq -r --arg today "$(date -u +%F)" '[.. | .start_date? | strings | select(. > $today)] | unique[]' "$data")"
if [ -z "$dates" ]; then
  echo 'No future price start dates.'
fi
for date in $dates; do
  echo "Running as of ${date}: $*"
  if ! GENAI_PRICES_TEST_DATE="$date" "$@"; then
    echo "Tests fail as of ${date}, when a scheduled price takes effect. In each failing test, pin the request" \
      'timestamp: genai_request_timestamp (Python), timestamp (JS), Timestamp (Go), with_timestamp (Rust).' >&2
    exit 1
  fi
done
