// cmd/returns-export is a read-only research tool for the W3c multi-resolution
// probe (research/w3c_resolution). It re-runs a champion gene ONCE on a
// CaptureReturns copy of its in-sample plan to recover the longest non-Fatal
// window's per-bar log-return series — the same series verification.RunStress
// feeds into the SBB stress test — and dumps it to CSV with each return's bar
// open_time, so an offline driver can resample to a common frequency and
// correlate two resolutions.
//
// It introduces NO engine semantics: it reuses data.LoadKLines +
// data.BuildEvaluablePlan + epoch.DefaultRegistry / epoch.DefaultDefaults (the
// exact wiring cmd/saas uses at main.go:229/245) and the strategy's own
// Adapter.Evaluate path. Read path only — it never writes the DB, never moves a
// hash, never bumps fitness_version (CaptureReturns is json:"-"). Point it at
// the meta instance's config (research/optuna_ga_meta/config.metaopt.yaml); the
// friction / fatal_mdd flags MUST match the values the champion was evolved
// under, or the recovered equity path (and thus the returns) will not match.
//
// Usage:
//
//	go build -o /tmp/returns-export ./cmd/returns-export
//	/tmp/returns-export --config research/optuna_ga_meta/config.metaopt.yaml \
//	    --interval 1h --gene-file champion_gene.json > returns_1h.csv
//
// The gene file (or stdin) is the package's core.champion_gene object verbatim:
// {"encoding":"json","payload":[...]}. Output CSV (stdout): open_time_ms,log_return.
// Window name, bar count, and span are printed to stderr.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"math"
	"os"

	"quantlab/internal/data"
	"quantlab/internal/domain"
	"quantlab/internal/resultpkg"
	"quantlab/internal/saas/config"
	"quantlab/internal/saas/epoch"
	"quantlab/internal/saas/store"

	"gorm.io/gorm/logger"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "returns-export: %v\n", err)
		os.Exit(1)
	}
}

func run() error {
	configPath := flag.String("config", "", "path to config.yaml (DB credentials; use the meta instance config)")
	strategyID := flag.String("strategy", "sigmoid_v1", "strategy_id")
	pair := flag.String("pair", "BTCUSDT", "trading pair")
	interval := flag.String("interval", "", "bar interval, e.g. 1d / 1h (required)")
	geneFile := flag.String("gene-file", "", "path to champion_gene JSON object; '' reads stdin")
	takerFeeBps := flag.Float64("taker-fee-bps", 10.0, "taker fee bps (must match evolution)")
	slippageBps := flag.Float64("slippage-bps", 5.0, "slippage bps (must match evolution)")
	fatalMDD := flag.Float64("fatal-mdd", 0.70, "fatal MDD threshold (must match evolution)")
	testMode := flag.Bool("test-mode", false, "test_mode: zeroes friction (must match evolution)")
	outPath := flag.String("out", "", "output CSV path; '' writes stdout")
	flag.Parse()

	if *interval == "" {
		return fmt.Errorf("--interval is required")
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
	// Silence GORM's logger: it writes to stdout, which would contaminate the
	// CSV when a driver pipes our stdout (the probe does exactly that).
	db.Logger = logger.Default.LogMode(logger.Silent)

	intervalMs, err := data.IntervalToMs(*interval)
	if err != nil {
		return err
	}
	strat, err := epoch.DefaultRegistry().Build(*strategyID, intervalMs)
	if err != nil {
		return err
	}

	gene, err := decodeGene(strat, *geneFile)
	if err != nil {
		return err
	}

	bars, err := data.LoadKLines(ctx, db, *pair, *interval, 0, math.MaxInt64)
	if err != nil {
		return fmt.Errorf("load klines: %w", err)
	}
	if len(bars) == 0 {
		return fmt.Errorf("no klines for %s @ %s", *pair, *interval)
	}

	// EFFECTIVE friction mirrors epoch.executeEpoch: test_mode zeroes both.
	friction := domain.FrictionParams{TakerFeeBPS: *takerFeeBps, SlippageBPS: *slippageBps}
	if *testMode {
		friction = domain.FrictionParams{}
	}

	// DefaultDefaults() is exactly what cmd/saas hands epoch.New (main.go:245);
	// the meta harnesses send no override fields, so this reproduces their plan.
	defs := epoch.DefaultDefaults()
	planOpts := data.PlanOptions{
		Pair:        *pair,
		Spawn:       resultpkg.SpawnPointPayload{SpawnMode: resultpkg.SpawnModeRandomOnce},
		WarmupDays:  defs.WarmupDays,
		OosDays:     nil, // harnesses send no oos_days; IS windows are unaffected anyway
		Friction:    friction,
		LotStep:     defs.LotStep,
		LotMin:      defs.LotMin,
		FatalMDD:    *fatalMDD,
		InitialUSDT: defs.InitialUSDT,
		DCA:         defs.DCA,
		MinEvalBars: strat.MinEvalBars(),
	}
	plan, _, _, err := data.BuildEvaluablePlan(bars, planOpts)
	if err != nil {
		return fmt.Errorf("build plan: %w", err)
	}
	plan.CaptureReturns = true // json:"-": does not move plan_hash; recovers the series

	// Same re-run path as verification.RunStress: NewAdapter → Reset → Evaluate.
	adapter, err := strat.NewAdapter(plan)
	if err != nil {
		return fmt.Errorf("new adapter: %w", err)
	}
	defer adapter.Close()
	if err := adapter.Reset(plan); err != nil {
		return fmt.Errorf("reset: %w", err)
	}
	raw, err := adapter.Evaluate(gene)
	if err != nil {
		return fmt.Errorf("evaluate: %w", err)
	}
	if raw == nil || len(raw.LongestWindowReturns) == 0 {
		return fmt.Errorf("no captured returns (all windows Fatal, or strategy emits none)")
	}

	win, err := longestNonFatalWindow(raw.Windows, plan.Windows)
	if err != nil {
		return err
	}
	times, err := alignTimes(raw.LongestWindowReturns, win)
	if err != nil {
		return err
	}

	fmt.Fprintf(os.Stderr,
		"returns-export: window=%s interval=%s n=%d span=[%d..%d] warmup_len=%d\n",
		win.Name, *interval, len(raw.LongestWindowReturns), times[0], times[len(times)-1], win.WarmupLen)

	return writeCSV(*outPath, times, raw.LongestWindowReturns)
}

func decodeGene(strat interface {
	DecodeElite(resultpkg.ChampionGenePayload) (domain.Gene, error)
}, path string) (domain.Gene, error) {
	var blob []byte
	var err error
	if path == "" {
		blob, err = io.ReadAll(os.Stdin)
	} else {
		blob, err = os.ReadFile(path)
	}
	if err != nil {
		return nil, fmt.Errorf("read gene: %w", err)
	}
	var payload resultpkg.ChampionGenePayload
	if err := json.Unmarshal(blob, &payload); err != nil {
		return nil, fmt.Errorf("unmarshal champion_gene: %w", err)
	}
	gene, err := strat.DecodeElite(payload)
	if err != nil {
		return nil, fmt.Errorf("decode elite: %w", err)
	}
	return gene, nil
}

// longestNonFatalWindow returns the plan window matching the last non-Fatal,
// non-skipped window in eval order — the same window whose series the strategy
// attaches to LongestWindowReturns (sigmoid.go:454).
func longestNonFatalWindow(results []resultpkg.CrucibleResult, planWindows []domain.CrucibleWindow) (domain.CrucibleWindow, error) {
	var name resultpkg.WindowName
	found := false
	for _, r := range results { // results are already in eval order 6m→2y→5y→10y
		if !r.Score.Fatal && r.SkippedBy == nil && r.BarsEvaluated > 0 {
			name = r.Window
			found = true
		}
	}
	if !found {
		return domain.CrucibleWindow{}, fmt.Errorf("no non-Fatal scored window in results")
	}
	for _, w := range planWindows {
		if w.Name == name {
			return w, nil
		}
	}
	return domain.CrucibleWindow{}, fmt.Errorf("window %q not found in plan", name)
}

// alignTimes maps each captured return to the open_time of the bar it was
// recorded at. evaluate_window.go appends one return per scored bar: the in-loop
// entries (k < n-1) are recorded at bar WarmupLen+1+k, and the final entry is
// the end-of-window settlement against the last bar's close. Hence
// len(returns) == len(Bars)-WarmupLen, and return k maps to Bars[WarmupLen+1+k]
// capped at the last bar (the settlement entry shares the last bar's day).
func alignTimes(returns []float64, w domain.CrucibleWindow) ([]int64, error) {
	n := len(w.Bars)
	if want := n - w.WarmupLen; want != len(returns) {
		return nil, fmt.Errorf("returns/bars mismatch: window %s has %d scored bars but %d returns",
			w.Name, want, len(returns))
	}
	times := make([]int64, len(returns))
	for k := range returns {
		idx := min(w.WarmupLen+1+k, n-1)
		times[k] = w.Bars[idx].OpenTime
	}
	return times, nil
}

func writeCSV(path string, times []int64, returns []float64) error {
	out := os.Stdout
	if path != "" {
		f, err := os.Create(path)
		if err != nil {
			return fmt.Errorf("create out: %w", err)
		}
		defer f.Close()
		out = f
	}
	if _, err := fmt.Fprintln(out, "open_time_ms,log_return"); err != nil {
		return err
	}
	for k := range returns {
		if _, err := fmt.Fprintf(out, "%d,%.10g\n", times[k], returns[k]); err != nil {
			return err
		}
	}
	return nil
}
