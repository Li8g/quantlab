// Epoch service: the SaaS-side orchestrator that turns a
// CreateEvolutionTaskRequest into a persisted ChallengerResultPackage.
// Source-of-truth: docs/Coding-plan-dev-phases-prompts_v3_2_2.md
// Phase 5D step 1-4.
//
// Lifecycle, end-to-end:
//
//	HTTP   POST /api/v1/evolution/tasks
//	  → Service.CreateAndRunTask
//	    → TryLock (strategy, pair) — reject with ErrTaskInProgress if busy
//	    → taskRepo.Create (Queued)
//	    → goroutine:
//	        MarkStarted
//	        LoadKLines           (data layer)
//	        BuildEvaluablePlan   (data layer)
//	        RunEpoch             (engine layer)
//	        SharpeBank.Add       (when LongestWindowStats != nil)
//	        ComputeDSR           (when SharpeBank N ≥ MinTrialsForDSR)
//	        BuildChallengerPackage  (engine layer)
//	        ChallengerRepo.Save
//	        MarkSucceeded
//	        — or any error path → MarkFailed
//
// One-at-a-time per (strategy, pair) is enforced by an in-process map
// of sync.Mutex. Multi-instance scaling needs an external lock
// (Redis SETNX / Postgres advisory lock); CLAUDE.md leaves the
// mechanism TBD, so the prototype uses the simplest thing that works.
package epoch

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"log"
	"math"
	"runtime"
	"sync"
	"time"

	"gorm.io/gorm"

	"quantlab/internal/api"
	"quantlab/internal/data"
	"quantlab/internal/domain"
	"quantlab/internal/engine"
	"quantlab/internal/fitness"
	"quantlab/internal/repository"
	"quantlab/internal/resultpkg"
	"quantlab/internal/verification"
)

// ErrTaskInProgress mirrors api.ErrTaskInProgress for callers that
// import only this package. The sentinel itself is defined in api so
// the HTTP handler can perform errors.Is without re-importing epoch
// (which would form a cycle).
var ErrTaskInProgress = api.ErrTaskInProgress

// BuildMeta is the cmd-startup constants stamped onto
// ReproducibilityMetadata. cmd/saas fills it from build flags +
// runtime.Version + the GOOS/GOARCH/CPU triplet.
type BuildMeta struct {
	DataVersion       string
	EngineVersion     string
	StrategyVersion   string
	HardwareSignature string
	GoVersion         string
	BuildID           string
}

// Defaults bundles the per-task knobs that the request can optionally
// override. Each field has a server-side baseline; if the request leaves
// the matching pointer nil, the Defaults value is used as-is.
type Defaults struct {
	WarmupDays  int                    // §4.3 caps at 1200; 365 covers all v1 indicators
	LotStep     float64                // Binance spot BTCUSDT default
	LotMin      float64                // Binance spot BTCUSDT default
	InitialUSDT float64                // Per-CrucibleWindow cold-start cash for strategy simulator
	DCA         fitness.GhostDCAConfig // GhostDCA baseline parameters
}

// DefaultDefaults returns the prototype-phase Defaults baseline.
func DefaultDefaults() Defaults {
	return Defaults{
		WarmupDays:  365,
		LotStep:     0.00001,
		LotMin:      0.00001,
		InitialUSDT: 10_000,
		DCA: fitness.GhostDCAConfig{
			InitialCapital: 10_000,
			MonthlyInject:  0,
		},
	}
}

// resolveDefaults merges the request's optional override fields with
// the server-side Defaults. Non-nil request pointers win; nil falls
// back to the Defaults value.
func resolveDefaults(base Defaults, req api.CreateEvolutionTaskRequest) Defaults {
	eff := base
	if req.WarmupDays != nil {
		eff.WarmupDays = *req.WarmupDays
	}
	if req.LotStep != nil {
		eff.LotStep = *req.LotStep
	}
	if req.LotMin != nil {
		eff.LotMin = *req.LotMin
	}
	if req.InitialUSDT != nil {
		eff.InitialUSDT = *req.InitialUSDT
	}
	if req.DCA != nil {
		eff.DCA = fitness.GhostDCAConfig{
			InitialCapital: req.DCA.InitialCapital,
			MonthlyInject:  req.DCA.MonthlyInject,
		}
	}
	return eff
}

// Service is the per-process Epoch orchestrator. One instance per SaaS
// process; HTTP handlers share it.
type Service struct {
	db             *gorm.DB
	taskRepo       *repository.EvolutionTaskRepo
	challengerRepo *repository.ChallengerRepo
	sharpeRepo     *repository.SharpeBankRepo
	traceRepo      *repository.EvaluationTraceRepo
	registry       *Registry
	buildMeta      BuildMeta
	defaults       Defaults

	// baseCtx is the lifecycle context for detached epoch goroutines. It
	// is NOT a request context — an epoch outlives the HTTP request that
	// spawned it — so run() derives from baseCtx, never from the request.
	// Shutdown cancels it (via stop) to abort in-flight epochs; wg tracks
	// live run() goroutines so Shutdown can wait for them to stamp a
	// terminal status before the process exits.
	baseCtx context.Context
	stop    context.CancelFunc
	wg      sync.WaitGroup

	locksMu sync.Mutex
	locks   map[string]*sync.Mutex
}

// New wires a Service. taskRepo / challengerRepo / sharpeRepo must be
// non-nil; traceRepo may be nil (callers that don't want per-individual
// EvaluationTrace persistence — e.g. unit tests — pass nil). New does
// not provision repos (cmd/saas does that against a single *gorm.DB).
func New(
	db *gorm.DB,
	taskRepo *repository.EvolutionTaskRepo,
	challengerRepo *repository.ChallengerRepo,
	sharpeRepo *repository.SharpeBankRepo,
	traceRepo *repository.EvaluationTraceRepo,
	registry *Registry,
	buildMeta BuildMeta,
	defaults Defaults,
) *Service {
	baseCtx, stop := context.WithCancel(context.Background())
	return &Service{
		db:             db,
		taskRepo:       taskRepo,
		challengerRepo: challengerRepo,
		sharpeRepo:     sharpeRepo,
		traceRepo:      traceRepo,
		registry:       registry,
		buildMeta:      buildMeta,
		defaults:       defaults,
		baseCtx:        baseCtx,
		stop:           stop,
		locks:          map[string]*sync.Mutex{},
	}
}

// Shutdown signals in-flight epochs to abort (by cancelling baseCtx) and
// waits for their goroutines to stamp a terminal status, bounded by ctx's
// deadline. Epochs that don't drain in time are abandoned; the startup
// SweepOrphans on the next boot resets any task row left running. Call
// once, after the HTTP server has stopped accepting requests (so no new
// run() goroutine races wg.Add against wg.Wait).
func (s *Service) Shutdown(ctx context.Context) {
	s.stop()
	done := make(chan struct{})
	go func() {
		s.wg.Wait()
		close(done)
	}()
	select {
	case <-done:
	case <-ctx.Done():
	}
}

// CreateAndRunTask is the HTTP-facing entry point. The request is
// assumed validated (api.CreateEvolutionTaskRequest.Validate); this
// method only enforces the engine-level invariants (strategy known,
// interval known, no in-progress task for this tuple).
//
// On success the new taskID is returned synchronously and the Epoch
// runs in a detached goroutine. Callers poll GET /tasks/:id for
// status; the HTTP body is just {task_id: "..."}.
func (s *Service) CreateAndRunTask(
	ctx context.Context,
	req api.CreateEvolutionTaskRequest,
) (string, error) {
	if _, ok := s.registry.Get(req.StrategyID); !ok {
		return "", fmt.Errorf("epoch: unknown strategy_id %q: %w", req.StrategyID, api.ErrUnknownStrategy)
	}
	if _, err := data.IntervalToMs(req.Interval); err != nil {
		return "", fmt.Errorf("epoch: %w: %v", api.ErrUnsupportedInterval, err)
	}

	mu := s.lockFor(req.StrategyID, req.Pair)
	if !mu.TryLock() {
		return "", ErrTaskInProgress
	}

	taskID, err := newTaskID()
	if err != nil {
		mu.Unlock()
		return "", fmt.Errorf("epoch: gen taskID: %w", err)
	}
	epochSeed := time.Now().UnixNano()

	if err := s.taskRepo.Create(ctx, taskID, epochSeed, req); err != nil {
		mu.Unlock()
		return "", fmt.Errorf("epoch: create task row: %w", err)
	}

	s.wg.Add(1)
	go s.run(taskID, epochSeed, req, mu)
	return taskID, nil
}

// run executes the Epoch on a detached goroutine. The pipeline runs on
// s.baseCtx so Shutdown can abort it; the per-tuple lock is held for the
// full duration and released by defer, and wg.Done lets Shutdown wait.
//
// All errors funnel into MarkFailed with a human-readable reason. The
// HTTP status endpoint surfaces FailureReason verbatim, so callers can
// debug without log access.
func (s *Service) run(
	taskID string,
	epochSeed int64,
	req api.CreateEvolutionTaskRequest,
	mu *sync.Mutex,
) {
	defer s.wg.Done()
	defer mu.Unlock()

	// Terminal status writes must survive a shutdown-cancelled baseCtx:
	// when the epoch aborts *because* baseCtx was cancelled, baseCtx is
	// no longer usable to stamp the failure. Use a fresh detached context
	// with a short deadline for every Mark* on the failure/panic paths.
	markFailed := func(reason string) {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = s.taskRepo.MarkFailed(ctx, taskID, reason)
	}

	defer func() {
		if rec := recover(); rec != nil {
			markFailed(fmt.Sprintf("panic: %v", rec))
		}
	}()

	if err := s.taskRepo.MarkStarted(s.baseCtx, taskID); err != nil {
		markFailed(fmt.Sprintf("mark started: %v", err))
		return
	}

	if err := s.executeEpoch(s.baseCtx, taskID, epochSeed, req); err != nil {
		markFailed(err.Error())
		return
	}
}

// executeEpoch is the sequential pipeline. Split out so panic recovery
// in run() doesn't entangle with the success path.
func (s *Service) executeEpoch(
	ctx context.Context,
	taskID string,
	epochSeed int64,
	req api.CreateEvolutionTaskRequest,
) error {
	barIntervalMs, err := data.IntervalToMs(req.Interval)
	if err != nil {
		return err
	}
	strat, err := s.registry.Build(req.StrategyID, barIntervalMs)
	if err != nil {
		return err
	}

	bars, err := data.LoadKLines(ctx, s.db, req.Pair, req.Interval, 0, math.MaxInt64)
	if err != nil {
		return fmt.Errorf("load klines: %w", err)
	}
	if len(bars) == 0 {
		return fmt.Errorf("no klines for %s @ %s", req.Pair, req.Interval)
	}

	// EFFECTIVE friction: TestMode=true zeroes both (M16 P03). The
	// user's original values stay on EvolutionTask.RequestedTaker/Slippage.
	effective := domain.FrictionParams{
		TakerFeeBPS: req.TakerFeeBPS,
		SlippageBPS: req.SlippageBPS,
	}
	if req.TestMode {
		effective.TakerFeeBPS = 0
		effective.SlippageBPS = 0
	}

	spawn := resultpkg.SpawnPointPayload{SpawnMode: req.SpawnMode}
	if req.SpawnPoint != nil {
		spawn.Meta = *req.SpawnPoint
	}

	fitnessObjective := domain.FitnessObjectiveRaw
	if req.FitnessObjective != nil {
		fitnessObjective = *req.FitnessObjective
	}
	switch fitnessObjective {
	case domain.FitnessObjectiveRaw, domain.FitnessObjectiveAlpha:
	default:
		return fmt.Errorf("invalid fitness_objective %q (want %q or %q)",
			fitnessObjective, domain.FitnessObjectiveRaw, domain.FitnessObjectiveAlpha)
	}

	effDefaults := resolveDefaults(s.defaults, req)
	planOpts := data.PlanOptions{
		Pair:             req.Pair,
		Spawn:            spawn,
		WarmupDays:       effDefaults.WarmupDays,
		OosDays:          req.OosDays,
		Friction:         effective,
		LotStep:          effDefaults.LotStep,
		LotMin:           effDefaults.LotMin,
		FatalMDD:         req.FatalMDD,
		InitialUSDT:      effDefaults.InitialUSDT,
		DCA:              effDefaults.DCA,
		MinEvalBars:      strat.MinEvalBars(),
		FitnessObjective: fitnessObjective,
	}
	plan, planHash, barsHash, err := data.BuildEvaluablePlan(bars, planOpts)
	if err != nil {
		return fmt.Errorf("build plan: %w", err)
	}

	cfg := s.engineConfigFromRequest(req, epochSeed)
	if s.traceRepo != nil {
		cfg.OnGenerationEvaluated = func(
			gen int,
			pop []domain.Gene,
			scores []resultpkg.ScoreTotal,
			raws []*resultpkg.RawEvaluateResult,
			fingerprints []string,
		) {
			rows, err := repository.BuildRows(taskID, gen, pop, scores, raws, fingerprints)
			if err != nil {
				log.Printf("epoch: trace build rows (task=%s gen=%d): %v", taskID, gen, err)
				return
			}
			if err := s.traceRepo.BulkInsert(ctx, rows); err != nil {
				log.Printf("epoch: trace bulk insert (task=%s gen=%d n=%d): %v", taskID, gen, len(rows), err)
			}
		}
	}
	eng := engine.New(strat, cfg)
	result, err := eng.RunEpoch(ctx, plan)
	if err != nil {
		return fmt.Errorf("run epoch: %w", err)
	}

	// SharpeBank + DSR. Skip the bank when the cascade produced no
	// stats (best individual was Fatal or no non-Fatal window
	// completed); the DSR pipeline can't ingest those.
	challengerID, err := newChallengerID()
	if err != nil {
		return fmt.Errorf("gen challengerID: %w", err)
	}

	var dsrBlob json.RawMessage
	if stats := result.BestRawEvaluate.LongestWindowStats; stats != nil {
		if err := s.sharpeRepo.Add(ctx, req.StrategyID, req.Pair, repository.SharpeBankEntry{
			ChallengerID: challengerID,
			SpawnMode:    req.SpawnMode,
			Stats:        *stats,
		}); err != nil {
			return fmt.Errorf("sharpe bank add: %w", err)
		}
		bankStats, err := s.sharpeRepo.Stats(ctx, req.StrategyID, req.Pair)
		if err != nil {
			return fmt.Errorf("sharpe bank stats: %w", err)
		}
		if bankStats.N >= verification.MinTrialsForDSR {
			dsr := verification.ComputeDSR(
				stats.ObservedSharpe, bankStats.SharpeVariance,
				bankStats.N, stats.HorizonT, stats.Skew, stats.ExcessKurt,
			)
			// DSR=NaN encodes "computed but unreliable" (variance≤0 or
			// skew/kurt degeneracy). Map to *float64 nil so json.Marshal
			// stays valid; the diagnostic fields below survive so the
			// front-end can explain why.
			var dsrPtr *float64
			if !math.IsNaN(dsr) {
				dsrPtr = &dsr
			}
			summary := verification.DSRSummary{
				DSR:            dsrPtr,
				ObservedSharpe: stats.ObservedSharpe,
				SharpeVariance: bankStats.SharpeVariance,
				NTrials:        bankStats.N,
				HorizonT:       stats.HorizonT,
				Skew:           stats.Skew,
				ExcessKurt:     stats.ExcessKurt,
			}
			b, err := json.Marshal(summary)
			if err != nil {
				return fmt.Errorf("marshal DSR summary: %w", err)
			}
			dsrBlob = b
		}
	}

	// Phase 5D OOS Anchored Holdout. RunOOS handles the
	// no-OosWindow / span<90d / Fatal cases internally and never
	// fails the task — it returns a populated *OOSResult that we
	// marshal verbatim. A non-nil Go error here means an Adapter or
	// strategy implementation bug (NewAdapter/Reset/Evaluate failed
	// in a way the contract doesn't permit) and DOES fail the task.
	oosResult, err := verification.RunOOS(ctx, strat, plan, result.BestGene, effDefaults.DCA)
	if err != nil {
		return fmt.Errorf("oos verification: %w", err)
	}
	oosPayload, err := verification.MarshalOOSPayload(oosResult)
	if err != nil {
		return fmt.Errorf("marshal oos payload: %w", err)
	}

	// Reproducibility replay (backlog A1). Independently rebuild the plan
	// from a FRESH kline load + BuildEvaluablePlan so the hash gate has
	// teeth: it catches data drift or plan-build non-determinism between
	// epoch and review, not merely replay determinism. RunReview is
	// out-of-band and never touches the IS ScoreTotal already written; a
	// non-nil Go error means an Adapter/strategy contract violation and
	// fails the task (same convention as RunOOS). The reproducibility
	// VERDICT (ok/mismatch) rides in the *ReviewSummary, not the error.
	reviewBars, err := data.LoadKLines(ctx, s.db, req.Pair, req.Interval, 0, math.MaxInt64)
	if err != nil {
		return fmt.Errorf("review: load klines: %w", err)
	}
	rebuiltPlan, rebuiltPlanHash, rebuiltBarsHash, err := data.BuildEvaluablePlan(reviewBars, planOpts)
	if err != nil {
		return fmt.Errorf("review: build plan: %w", err)
	}
	reviewSummary, err := verification.RunReview(
		strat, rebuiltPlan, result.BestGene,
		verification.ReviewExpectation{
			Score:       result.BestScore,
			Fingerprint: result.BestFingerprint,
			PlanHash:    planHash,
			BarsHash:    barsHash,
		},
		rebuiltPlanHash, rebuiltBarsHash,
		engine.WindowWeights(), cfg.LambdaCons,
	)
	if err != nil {
		return fmt.Errorf("review verification: %w", err)
	}
	reviewPayload, err := verification.MarshalReviewPayload(reviewSummary)
	if err != nil {
		return fmt.Errorf("marshal review payload: %w", err)
	}

	// In-sample alpha breakdown (backlog A3, diagnostic only). Computed
	// post-epoch from the BestGene's per-window returns + the in-memory
	// plan (no extra kline load), re-simulating only the DCA baseline.
	// A marshal failure here NEVER fails the epoch (alpha is diagnostic);
	// the RunISAlphaBreakdown finite-guard keeps the payload JSON-safe, so
	// this is belt-and-suspenders — on error we simply leave it unset.
	alphaBreakdown := verification.RunISAlphaBreakdown(result.BestRawEvaluate.Windows, plan, effDefaults.DCA)
	alphaPayload, err := json.Marshal(alphaBreakdown)
	if err != nil {
		log.Printf("epoch %s: alpha breakdown marshal failed (non-fatal): %v", taskID, err)
		alphaPayload = nil
	}

	// SBB Monte Carlo stress test (backlog A5, diagnostic only). Re-runs
	// the best gene once with CaptureReturns to recover the longest
	// window's return series (discarded during the GA loop), then
	// bootstraps tail risk. Non-fatal end to end: a re-run/adapter error
	// or marshal failure NEVER fails the epoch (OOS + Review already
	// exercised the Adapter on this gene); we just leave stress_summary
	// unset. Seeded by the epoch seed so the report is reproducible.
	var stressPayload json.RawMessage
	if mc, err := verification.RunStress(ctx, strat, plan, result.BestGene, uint64(epochSeed)); err != nil {
		log.Printf("epoch %s: stress test failed (non-fatal): %v", taskID, err)
	} else if mc != nil {
		if b, err := json.Marshal(mc); err != nil {
			log.Printf("epoch %s: stress marshal failed (non-fatal): %v", taskID, err)
		} else {
			stressPayload = b
		}
	}

	bc := engine.BuildContext{
		ChallengerID:          challengerID,
		Pair:                  req.Pair,
		TestMode:              req.TestMode,
		OosDays:               req.OosDays,
		FatalAuditSampleRate:  req.FatalAuditSampleRate,
		DataVersion:           s.buildMeta.DataVersion,
		EngineVersion:         s.buildMeta.EngineVersion,
		StrategyVersion:       s.buildMeta.StrategyVersion,
		HardwareSignature:     s.buildMeta.HardwareSignature,
		GoVersion:             s.buildMeta.GoVersion,
		BuildID:               s.buildMeta.BuildID,
		PlanHash:              planHash,
		BarsHash:              barsHash,
		DSRSummary:            dsrBlob,
		OOSPayload:            oosPayload,
		ReviewPayload:         reviewPayload,
		FatalAuditSamples:     result.FatalAuditSamples,
		SearchStats:           &result.SearchStats,
		AlphaBreakdownPayload: alphaPayload,
		StressPayload:         stressPayload,
	}
	pkg, err := engine.BuildChallengerPackage(
		strat, plan, result.BestGene, result.BestRawEvaluate, result.BestScore, cfg, bc,
	)
	if err != nil {
		return fmt.Errorf("build package: %w", err)
	}

	if err := s.challengerRepo.Save(ctx, challengerID, pkg); err != nil {
		return fmt.Errorf("save challenger: %w", err)
	}

	if err := s.taskRepo.MarkSucceeded(ctx, taskID, challengerID, result.Generations, result.BestScore.Value); err != nil {
		return fmt.Errorf("mark succeeded: %w", err)
	}
	return nil
}

// engineConfigFromRequest maps the HTTP request to EngineConfig, honoring
// the request's per-task tuning knobs (PopSize, MaxGen, EliteRatio, and the
// optional fatal-audit / early-stop overrides) and falling back to
// DefaultConfig for everything else (mutation ramp, defaults). Early-stop
// overrides gate only when the loop stops, not any gene's score — no
// fitness_version event.
func (s *Service) engineConfigFromRequest(req api.CreateEvolutionTaskRequest, epochSeed int64) engine.EngineConfig {
	cfg := engine.DefaultConfig()
	cfg.PopSize = req.PopSize
	cfg.MaxGenerations = req.MaxGenerations
	cfg.EliteRatio = req.EliteRatio
	cfg.EpochSeed = epochSeed
	if req.FatalAuditSampleRate != nil {
		cfg.FatalAuditSampleRate = *req.FatalAuditSampleRate
	}
	if req.EarlyStopPatience != nil {
		cfg.EarlyStopPatience = *req.EarlyStopPatience
	}
	if req.EarlyStopMinDelta != nil {
		cfg.EarlyStopMinDelta = *req.EarlyStopMinDelta
	}
	// Research alpha objective stamps a distinct fitness lineage so its
	// scores are never compared against v1-raw-std. Value already validated
	// in the run path before the engine starts.
	if req.FitnessObjective != nil && *req.FitnessObjective == domain.FitnessObjectiveAlpha {
		cfg.FitnessVersion = resultpkg.FitnessVersionResearchAlpha
	}
	return cfg
}

// lockFor returns the *sync.Mutex for (strategyID, pair), creating it
// on first access. Same-tuple callers serialize; different tuples run
// in parallel.
func (s *Service) lockFor(strategyID, pair string) *sync.Mutex {
	key := strategyID + ":" + pair
	s.locksMu.Lock()
	defer s.locksMu.Unlock()
	m, ok := s.locks[key]
	if !ok {
		m = &sync.Mutex{}
		s.locks[key] = m
	}
	return m
}

// HardwareSignature builds the "{GOOS}/{GOARCH}/cpu-default" string for
// BuildMeta. CPU model lookup is intentionally crude (runtime.NumCPU
// proxies) — the v3 P05 contract pins this as a soft cross-machine
// boundary, not a hash input.
func HardwareSignature() string {
	return fmt.Sprintf("%s/%s/cpu%d", runtime.GOOS, runtime.GOARCH, runtime.NumCPU())
}

// newTaskID + newChallengerID are 128-bit random hex strings. Their
// uniqueness is enforced by the DB unique indexes; collisions are
// astronomically improbable (~2^-64 birthday at billions of rows).
func newTaskID() (string, error)       { return randHex16() }
func newChallengerID() (string, error) { return randHex16() }

func randHex16() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(b[:]), nil
}
