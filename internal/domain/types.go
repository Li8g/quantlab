// Package domain defines the core runtime types shared between the engine
// layer and the strategy layer. These types are not part of the external
// JSON boundary (see internal/resultpkg for that); they live in-process.
package domain

import "quantlab/internal/resultpkg"

// Gene is an abstract fixed-length parameter vector. The engine layer must
// not inspect individual elements — all field semantics live in the strategy.
type Gene []float64

// FitnessObjective selects which per-window scoring objective the GA
// optimizes. It is a RESEARCH switch (meta PG only) for A/B-ing the search
// objective; production always runs the raw default.
//
// Why it exists: design doc §6.4 specifies the per-window score as alpha
// over DCA (ROI_s − ROI_dca), but the shipped code optimizes raw log-return
// (see evaluate_window.go). This switch let us test whether that divergence
// suppresses alpha. Finding (research/alpha_objective/RESULTS.md, BTC 1h):
// it does NOT — optimizing alpha directly lands on the same ~+1.8%/yr IS
// alpha plateau as raw (p≈0.34), so raw is a faithful alpha proxy here and
// production fitness stays raw (no fitness_version bump for zero gain). Kept
// as a reusable probe: a different asset/regime where beta and alpha diverge
// may flip the result.
const (
	// FitnessObjectiveRaw (default; "" is treated as this) scores each
	// window by raw strategy log-return — the shipped v1-raw-std behavior.
	FitnessObjectiveRaw = "raw"
	// FitnessObjectiveAlpha makes the GA select on per-window LOG EXCESS over
	// the monthly DCA baseline (log(strat) − log(1+DCA_ROI)), subtracted in
	// fitness.AggregateScoreTotal — the §6.4 alpha intent, MDD/turnover
	// penalties dropped, applied at the aggregation layer so per-window
	// Score.Value stays a pure log-return. Carries fitness_version
	// research-alpha-logexcess-v1; never compared to raw scores.
	FitnessObjectiveAlpha = "alpha"
)

// SegmentInfo describes one semantically coupled gene block. The strategy
// returns the complete set via Segments(); the engine uses it for block-wise
// crossover, Fingerprint quantization, and per-dimension mutation step sizes.
//
// Invariants:
//   - len(Dimensions) == len(QuantizationStep) == len(GeneStep)
//   - Each gene dimension appears in exactly one Segment.
//   - Segments() must return the same slice in the same order throughout the
//     strategy instance's lifetime.
type SegmentInfo struct {
	Name             string
	Dimensions       []int     // gene indices in this segment
	QuantizationStep []float64 // per-dimension Fingerprint quantization precision
	GeneStep         []float64 // per-dimension Mutate step size
	IsCritical       bool      // participates in OAT neighbourhood-stability tests
	Description      string
}

// Bar is a single OHLCV candlestick with optional gap metadata.
//
// ⚠️  IsGap and GapType are metadata fields that DO NOT enter bars_hash.
// Changing the gap-detection algorithm must not invalidate bars_hash.
// The exact bars_hash serialization contract is frozen in
// internal/quant/canonical_json.go (package-level comment).
type Bar struct {
	OpenTime int64   `json:"open_time"`
	Open     float64 `json:"open"`
	High     float64 `json:"high"`
	Low      float64 `json:"low"`
	Close    float64 `json:"close"`
	Volume   float64 `json:"volume"`

	// Gap metadata — excluded from bars_hash; see canonical_json.go.
	IsGap   bool   `json:"is_gap,omitempty"`
	GapType string `json:"gap_type,omitempty"`
}

// CrucibleWindow is a single evaluation window handed to Adapter.Evaluate.
// Bars includes the warmup prefix; WarmupLen marks where evaluation begins.
type CrucibleWindow struct {
	Name      resultpkg.WindowName `json:"name"`
	StartTS   int64                `json:"start_ts"`   // UTC ms, inclusive
	EndTS     int64                `json:"end_ts"`     // UTC ms, inclusive
	WarmupLen int                  `json:"warmup_len"` // bars before evaluation start
	Bars      []Bar                `json:"bars"`

	// DCAMonthlyROI is the monthly Ghost-DCA Modified-Dietz ROI over this
	// window's SCORED bars (Bars[WarmupLen:]). Populated engine-side
	// (data.BuildEvaluablePlan) only when EvaluablePlan.FitnessObjective ==
	// FitnessObjectiveAlpha; fitness.AggregateScoreTotal then subtracts
	// log(1+DCAMonthlyROI) from this window's log-return. json:"-" keeps it
	// out of plan_hash (like CaptureReturns) — the alpha lineage is tracked
	// by fitness_version, not plan_hash. Zero/unused under the raw objective.
	DCAMonthlyROI float64 `json:"-"`
}

// DCABaseline is the reference return for one DCA strategy variant.
type DCABaseline struct {
	FinalEquity   float64 `json:"final_equity"`
	TotalInjected float64 `json:"total_injected"`
	MaxDrawdown   float64 `json:"max_drawdown"`
}

// DCABaselines groups the two DCA reference baselines used per window.
type DCABaselines struct {
	Monthly DCABaseline `json:"monthly"`
	Weekly  DCABaseline `json:"weekly"`
}

// FrictionParams are the effective trading frictions in use during evaluation.
// Sourced from EvaluablePlan; strategy must never hardcode these values.
type FrictionParams struct {
	TakerFeeBPS float64 `json:"taker_fee_bps"`
	SlippageBPS float64 `json:"slippage_bps"`
}

// AggregateCache is a pure-memory in-process performance cache.
// It is excluded from plan_hash via json:"-" (regression-pinned by
// TestPlanHashExcludesAggregateCache in internal/quant).
// Workers may retain it across Adapter.Reset; strategy must not persist it
// beyond Adapter.Close.
//
// Intentionally empty: the fitness package landed without needing any
// memoization. Add fields here when a real reuse opportunity appears.
type AggregateCache struct{}

// EvaluablePlan is the per-Epoch read-only evaluation context. It is
// constructed before workers start; all workers share one plan instance.
// Adapter.Reset(plan) is called before every Evaluate call.
//
// plan_hash is SHA256(canonical_json(EvaluablePlan)), computed by
// internal/quant.PlanHash. AggregateCache is excluded via json:"-".
//
// InitialUSDT is the per-CrucibleWindow cold-start cash position used
// by strategy simulators (sigmoid_v1, etc.). Strategies that don't
// model a USDT-quoted portfolio may ignore it. Wired through the
// request → Defaults → PlanOptions chain.
type EvaluablePlan struct {
	Pair           string                      `json:"pair"`
	Spawn          resultpkg.SpawnPointPayload `json:"spawn"`
	LotStep        float64                     `json:"lot_step"`
	LotMin         float64                     `json:"lot_min"`
	FatalMDD       float64                     `json:"fatal_mdd"`
	InitialUSDT    float64                     `json:"initial_usdt"`
	Windows        []CrucibleWindow            `json:"windows"`
	DCABaselines   DCABaselines                `json:"dca_baselines"`
	OosWindow      *CrucibleWindow             `json:"oos_window,omitempty"`
	Friction       FrictionParams              `json:"friction"`
	AggregateCache AggregateCache              `json:"-"`
	// FitnessObjective selects the per-window scoring objective
	// (FitnessObjectiveRaw default / FitnessObjectiveAlpha). RESEARCH-only
	// switch threaded from CreateEvolutionTaskRequest.FitnessObjective.
	// json:"-": the objective is a scoring-function choice tracked by
	// fitness_version, not a plan input — keeping it out of plan_hash means
	// the raw production path's hash is byte-identical regardless. Empty ⇒
	// raw.
	FitnessObjective string `json:"-"`
	// CaptureReturns asks the strategy to attach the longest non-Fatal
	// window's per-bar log-return series to
	// RawEvaluateResult.LongestWindowReturns. json:"-" excludes it from
	// plan_hash (like AggregateCache) — flipping it must never move a
	// persisted hash. Default false: the GA hot loop never carries the
	// series; only the post-epoch stress re-run (verification/SBB) sets it.
	CaptureReturns bool `json:"-"`
}
