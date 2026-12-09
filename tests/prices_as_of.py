from datetime import UTC, datetime

# The request timestamp at which tests price the bundled data. A rate change dated after it leaves their expected
# prices unchanged, so `Update prices` can add one without breaking the tests (see `test_pinned_price_tests.py`).
PRICES_AS_OF = datetime(2026, 12, 9, tzinfo=UTC)
