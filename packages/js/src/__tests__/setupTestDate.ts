import { vi } from 'vitest'

// Run as of midnight UTC on GENAI_PRICES_TEST_DATE when it is set.
// scripts/run_at_future_start_dates.sh sets it to each future price start_date.
const testDate = process.env.GENAI_PRICES_TEST_DATE
if (testDate) vi.setSystemTime(testDate)
