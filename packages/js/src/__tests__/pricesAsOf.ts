// The request timestamp at which tests price the bundled data. A rate change dated after it leaves their expected
// prices unchanged, so `Update prices` can add one without breaking the tests (see tests/test_pinned_price_tests.py).
export const PRICES_AS_OF = new Date('2026-12-09T00:00:00Z')
