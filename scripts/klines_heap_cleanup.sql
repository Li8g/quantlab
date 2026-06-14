-- klines_heap_cleanup.sql
--
-- Transactional cleanup of the klines hypertable root-heap residue.
-- Run scripts/klines_heap_cleanup_preflight.sql FIRST and read its output.
--
-- ROOT CAUSE (found 2026-06-14): the database has `timescaledb.restoring = on`
-- set at the DATABASE level (a restore left it on; timescaledb_post_restore()
-- was never run). That disables insert-routing, so ALL hypertable inserts go to
-- the parent root heap instead of chunks. THIS SCRIPT ONLY CLEANS UP THE
-- STRANDED ROWS. You MUST ALSO fix the routing permanently, or new rows keep
-- landing in the heap (and portfolio_states is affected too):
--     SELECT timescaledb_post_restore();   -- run once, by DB owner; reconnect after
-- This script sets `restoring = off` for its own transaction (SET LOCAL) so the
-- migration routes correctly even if you run it before the permanent fix.
--
-- What it does, in one transaction (asserts roll the whole thing back on any
-- anomaly):
--   A. dup keys with IDENTICAL values (heap == chunk): drop the heap copy,
--      keep the chunk copy. No data change.
--   B. dup keys with DIFFERING values: the parent-heap copy (source
--      binance.api) is the COMPLETE bar; the chunk copy (binance.vision) is a
--      partial/boundary bar. >>> DECISION: keep the heap (api) copy, delete the
--      chunk (vision) copy. <<< If you'd rather keep the chunk copy, delete
--      Step 2 and let Step 1 also remove the differing heap rows instead.
--   C. heap-only rows (no chunk twin): re-insert through the hypertable so they
--      route into chunks, then drop the heap copies.
--
-- Safety:
--   * Requires timescaledb loaded (Step 3 routing) — verified by preflight [0].
--   * Final DO block asserts: parent heap == 0, NO duplicate keys anywhere,
--     full count dropped by exactly the dup-row count. Any failure aborts.
--   * Caps the dup-row delete at 1000 as runaway protection.
--
-- DRY RUN:  change the final `COMMIT;` to `ROLLBACK;` and run — you'll see the
--           NOTICE with before/after counts without persisting anything.
-- APPLY:    keep `COMMIT;`.
--
-- Usage:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f scripts/klines_heap_cleanup.sql

\set ON_ERROR_STOP on
BEGIN;

-- Re-enable insert-routing for THIS transaction so Step 3 lands rows in chunks
-- (the DB-level restoring=on otherwise routes them right back to the heap).
SET LOCAL timescaledb.restoring = off;

-- snapshot pre-counts (dropped at COMMIT/ROLLBACK)
CREATE TEMP TABLE _pre ON COMMIT DROP AS
SELECT
    (SELECT count(*) FROM klines)      AS full0,
    (SELECT count(*) FROM ONLY klines) AS heap0,
    (SELECT count(*) FROM ONLY klines o
        WHERE EXISTS (SELECT 1 FROM klines k
                      WHERE k.symbol = o.symbol AND k.interval = o.interval
                        AND k.open_time = o.open_time
                        AND k.tableoid <> 'klines'::regclass)) AS dup0;

DO $$
DECLARE p _pre%ROWTYPE;
BEGIN
    SELECT * INTO p FROM _pre;
    IF p.heap0 = 0 THEN
        RAISE EXCEPTION 'klines parent heap already empty — nothing to clean';
    END IF;
    IF p.dup0 > 1000 THEN
        RAISE EXCEPTION 'dup heap rows = % (>1000) — aborting, inspect manually', p.dup0;
    END IF;
    RAISE NOTICE 'pre: full=% heap=% dup_rows=%', p.full0, p.heap0, p.dup0;
END $$;

-- Step 1 (case A): drop heap copies byte-identical to their chunk twin.
DELETE FROM ONLY klines o
USING klines k
WHERE k.symbol = o.symbol AND k.interval = o.interval
  AND k.open_time = o.open_time
  AND k.tableoid <> 'klines'::regclass
  AND k.open = o.open AND k.high = o.high AND k.low = o.low
  AND k.close = o.close AND k.volume = o.volume
  AND k.quote_volume = o.quote_volume AND k.num_trades = o.num_trades;

-- Step 2 (case B): for the remaining dup keys (values differ), delete the
-- CHUNK copy — the heap (binance.api) copy is the complete bar and is migrated
-- by Step 3. After Step 1, the only heap rows still having a chunk twin are the
-- differing ones, so this join targets exactly those chunk copies.
DELETE FROM klines k
USING ONLY klines o
WHERE k.symbol = o.symbol AND k.interval = o.interval
  AND k.open_time = o.open_time
  AND k.tableoid <> 'klines'::regclass;

-- Step 3 (case C + case B survivors): migrate remaining heap rows into chunks.
-- DELETE ... RETURNING feeds INSERT in one statement: the rows must leave the
-- parent heap FIRST, else the re-INSERT collides with the parent's own pkey
-- (the parent heap row that's still there) and TimescaleDB self-conflicts.
WITH moved AS (
    DELETE FROM ONLY klines
    RETURNING symbol, interval, open_time, open, high, low, close,
              volume, quote_volume, num_trades, source
)
INSERT INTO klines
    (symbol, interval, open_time, open, high, low, close,
     volume, quote_volume, num_trades, source)
SELECT symbol, interval, open_time, open, high, low, close,
       volume, quote_volume, num_trades, source
FROM moved;

-- Step 5: invariant asserts (abort -> rollback on any breach).
DO $$
DECLARE
    p           _pre%ROWTYPE;
    heap_after  bigint;
    full_after  bigint;
    dups_after  bigint;
BEGIN
    SELECT * INTO p FROM _pre;
    SELECT count(*) INTO heap_after FROM ONLY klines;
    SELECT count(*) INTO full_after FROM klines;
    SELECT count(*) INTO dups_after FROM (
        SELECT 1 FROM klines GROUP BY symbol, interval, open_time HAVING count(*) > 1
    ) d;

    IF heap_after <> 0 THEN
        RAISE EXCEPTION 'post: parent heap not empty (% rows) — routing inactive?', heap_after;
    END IF;
    IF dups_after <> 0 THEN
        RAISE EXCEPTION 'post: % duplicate keys still remain', dups_after;
    END IF;
    -- Conservation: with restoring=off (SET LOCAL above), count(*) FROM klines
    -- scans CHUNKS ONLY (the parent heap is excluded by chunk-exclusion). So
    -- full0 is the starting chunk count; the cleanup must add exactly the
    -- heap-UNIQUE rows (heap0 - dup0) and drop nothing else.
    IF full_after <> p.full0 + (p.heap0 - p.dup0) THEN
        RAISE EXCEPTION 'post: chunk count % != expected % (chunk0 % + heap_uniq %)',
            full_after, p.full0 + (p.heap0 - p.dup0), p.full0, p.heap0 - p.dup0;
    END IF;

    RAISE NOTICE 'cleanup OK: chunks % -> % (+% migrated, % dup heap rows dropped), heap -> 0',
        p.full0, full_after, p.heap0 - p.dup0, p.dup0;
END $$;

COMMIT;
