package genai_prices

import (
	"os"
	"testing"
	"time"
)

// TestMain runs the tests as of midnight UTC on GENAI_PRICES_TEST_DATE when it is set.
// scripts/run_at_future_start_dates.sh sets it to each future price start_date.
func TestMain(m *testing.M) {
	if date := os.Getenv("GENAI_PRICES_TEST_DATE"); date != "" {
		testTime, err := time.Parse(time.DateOnly, date)
		if err != nil {
			panic(err)
		}
		now = func() time.Time { return testTime }
	}
	os.Exit(m.Run())
}
