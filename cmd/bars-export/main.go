// cmd/bars-export is a read-only research tool (Phase 0 of the W3 factor
// pipeline, docs/research-w3-factor-pipeline-coding-plan.md). It dumps the raw
// OHLCV K-line series for one (pair, interval) range to CSV so the offline
// factor lab (research/factor_lab) can compute price factors (pos_t, d_ma, ER,
// VWAP distance, ...) on the exact bars the engine reads.
//
// It introduces NO engine semantics and shares no evaluation code path: it
// reuses data.LoadKLines only. Read path only — never writes the DB, never
// builds a plan, never touches a gene, hash, or fitness_version.
//
// Gap metadata is intentionally NOT emitted: data.LoadKLines returns
// IsGap=false uniformly (gap markup is deferred at the loader layer), so the
// factor lab detects gaps offline from open_time deltas instead
// (research/factor_lab/data.py:detect_gaps).
//
// Floats are written with strconv 'g'/-1 (shortest exact round-trip) so the
// CSV is lossless and byte-stable across runs — two exports of the same range
// hash identically.
//
// Usage:
//
//	go build -o /tmp/bars-export ./cmd/bars-export
//	/tmp/bars-export --config research/optuna_ga_meta/config.metaopt.yaml \
//	    --pair BTCUSDT --interval 1d > bars_1d.csv
//
// Output CSV (stdout): open_time_ms,open,high,low,close,volume — ascending by
// open_time. Row count and span are printed to stderr.
package main

import (
	"context"
	"flag"
	"fmt"
	"math"
	"os"
	"strconv"

	"quantlab/internal/data"
	"quantlab/internal/domain"
	"quantlab/internal/saas/config"
	"quantlab/internal/saas/store"

	"gorm.io/gorm/logger"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "bars-export: %v\n", err)
		os.Exit(1)
	}
}

func run() error {
	configPath := flag.String("config", "", "path to config.yaml (DB credentials)")
	pair := flag.String("pair", "BTCUSDT", "trading pair")
	interval := flag.String("interval", "", "bar interval, e.g. 1d / 1h (required)")
	startMs := flag.Int64("start-ms", 0, "inclusive lower bound on open_time (ms)")
	endMs := flag.Int64("end-ms", math.MaxInt64, "inclusive upper bound on open_time (ms)")
	outPath := flag.String("out", "", "output CSV path; '' writes stdout")
	flag.Parse()

	if *interval == "" {
		return fmt.Errorf("--interval is required")
	}
	// Validate the interval against the canonical whitelist (fail loudly on a
	// typo before issuing the query).
	if _, err := data.IntervalToMs(*interval); err != nil {
		return err
	}

	ctx := context.Background()
	cfg, err := config.Load(*configPath)
	if err != nil {
		return fmt.Errorf("load config: %w", err)
	}
	db, err := store.NewDB(ctx, cfg)
	if err != nil {
		return fmt.Errorf("open db: %w", err)
	}
	// GORM's logger writes to stdout, which would contaminate the CSV when a
	// driver pipes our stdout.
	db.Logger = logger.Default.LogMode(logger.Silent)

	bars, err := data.LoadKLines(ctx, db, *pair, *interval, *startMs, *endMs)
	if err != nil {
		return fmt.Errorf("load klines: %w", err)
	}
	if len(bars) == 0 {
		return fmt.Errorf("no klines for %s @ %s in [%d..%d]", *pair, *interval, *startMs, *endMs)
	}

	fmt.Fprintf(os.Stderr, "bars-export: pair=%s interval=%s n=%d span=[%d..%d]\n",
		*pair, *interval, len(bars), bars[0].OpenTime, bars[len(bars)-1].OpenTime)

	return writeCSV(*outPath, bars)
}

func writeCSV(path string, bars []domain.Bar) error {
	out := os.Stdout
	if path != "" {
		f, err := os.Create(path)
		if err != nil {
			return fmt.Errorf("create out: %w", err)
		}
		defer f.Close()
		out = f
	}
	if _, err := fmt.Fprintln(out, "open_time_ms,open,high,low,close,volume"); err != nil {
		return err
	}
	for _, b := range bars {
		if _, err := fmt.Fprintf(out, "%d,%s,%s,%s,%s,%s\n",
			b.OpenTime, f(b.Open), f(b.High), f(b.Low), f(b.Close), f(b.Volume)); err != nil {
			return err
		}
	}
	return nil
}

// f formats a float as its shortest exact round-trip decimal, so the CSV is
// lossless and byte-identical across runs.
func f(v float64) string {
	return strconv.FormatFloat(v, 'g', -1, 64)
}
