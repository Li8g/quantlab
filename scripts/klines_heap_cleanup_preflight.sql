-- klines_heap_cleanup_preflight.sql
--
-- READ-ONLY. Diagnoses the klines root-heap residue before running the
-- transactional cleanup (scripts/klines_heap_cleanup.sql). Makes NO changes.
--
-- Background: ~9.8k BTCUSDT 1m bars (open_time 2026-06-04..06-10) are stranded
-- in the hypertable's parent heap (`ONLY klines`) instead of chunks — written
-- during a window where chunk-routing was inactive. PG table inheritance does
-- NOT enforce the pkey across parent+chunks, so some keys exist in BOTH the
-- heap and a chunk (ON CONFLICT DO NOTHING in the orchestrator only consults
-- the insert target's own index). See bug analysis 2026-06-14.
--
-- Usage:
--   psql "$DATABASE_URL" -f scripts/klines_heap_cleanup_preflight.sql
--
-- Read each section before deciding to run the cleanup. The dup section split
-- (identical vs differing) decides which copy is authoritative.

\echo '=== [0] routing sanity: timescaledb must be loaded for cleanup to re-route ==='
SELECT extname, extversion FROM pg_extension WHERE extname = 'timescaledb';
SELECT count(*) AS klines_chunks
FROM _timescaledb_catalog.chunk
WHERE hypertable_id IN (
    SELECT id FROM _timescaledb_catalog.hypertable WHERE table_name = 'klines'
);

\echo ''
\echo '=== [1] root-heap residue by (symbol,interval) — rows physically in ONLY klines ==='
SELECT symbol, interval,
       count(*)                              AS heap_rows,
       to_timestamp(min(open_time) / 1000)   AS min_ts,
       to_timestamp(max(open_time) / 1000)   AS max_ts
FROM ONLY klines
GROUP BY symbol, interval
ORDER BY symbol, interval;

\echo ''
\echo '=== [2] cleanup partition: how the heap rows split into the 3 cases ==='
WITH heap AS (
    SELECT symbol, interval, open_time,
           open, high, low, close, volume, quote_volume, num_trades
    FROM ONLY klines
),
twinned AS (
    -- heap rows whose key ALSO exists in a chunk (cross-table dup)
    SELECT h.*,
           (k.open = h.open AND k.high = h.high AND k.low = h.low
            AND k.close = h.close AND k.volume = h.volume
            AND k.quote_volume = h.quote_volume
            AND k.num_trades = h.num_trades) AS values_identical
    FROM heap h
    JOIN klines k
      ON k.symbol = h.symbol AND k.interval = h.interval
     AND k.open_time = h.open_time
     AND k.tableoid <> 'klines'::regclass
)
SELECT 'A. dup, values identical  -> drop heap copy (keep chunk)' AS case_, count(*) AS rows
FROM twinned WHERE values_identical
UNION ALL
SELECT 'B. dup, values DIFFER     -> manual: which source wins?', count(*)
FROM twinned WHERE NOT values_identical
UNION ALL
SELECT 'C. heap-only (no chunk twin) -> migrate into chunk', count(*)
FROM heap h
WHERE NOT EXISTS (
    SELECT 1 FROM klines k
    WHERE k.symbol = h.symbol AND k.interval = h.interval
      AND k.open_time = h.open_time
      AND k.tableoid <> 'klines'::regclass
)
ORDER BY case_;

\echo ''
\echo '=== [3] case B detail: the differing dup keys, heap vs chunk side by side ==='
\echo '    in_heap=t is the parent-heap copy; f is the chunk copy.'
WITH heap AS (
    SELECT symbol, interval, open_time,
           open, high, low, close, volume, num_trades, source
    FROM ONLY klines
),
diffkeys AS (
    SELECT h.symbol, h.interval, h.open_time
    FROM heap h
    JOIN klines k
      ON k.symbol = h.symbol AND k.interval = h.interval
     AND k.open_time = h.open_time AND k.tableoid <> 'klines'::regclass
    WHERE NOT (k.open = h.open AND k.high = h.high AND k.low = h.low
               AND k.close = h.close AND k.volume = h.volume
               AND k.num_trades = h.num_trades)
)
SELECT (k.tableoid = 'klines'::regclass)       AS in_heap,
       to_timestamp(k.open_time / 1000)        AS ts,
       k.open, k.high, k.low, k.close,
       k.volume, k.num_trades, k.source
FROM klines k
JOIN diffkeys d USING (symbol, interval, open_time)
ORDER BY k.open_time, in_heap;

\echo ''
\echo '=== [4] expected post-cleanup invariants (the cleanup script asserts these) ==='
\echo '    after cleanup: ONLY klines = 0 rows; full count drops by (A + B) dup rows; no dup keys remain.'
SELECT
    (SELECT count(*) FROM ONLY klines)                       AS heap_now,
    (SELECT count(*) FROM klines)                            AS full_now,
    (SELECT count(*) FROM ONLY klines o
        WHERE EXISTS (SELECT 1 FROM klines k
                      WHERE k.symbol = o.symbol AND k.interval = o.interval
                        AND k.open_time = o.open_time
                        AND k.tableoid <> 'klines'::regclass)) AS dup_rows_to_remove;
