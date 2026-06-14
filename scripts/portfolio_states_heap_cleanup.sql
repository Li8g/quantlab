-- portfolio_states_heap_cleanup.sql
--
-- Transactional migration of portfolio_states hypertable root-heap residue
-- into chunks. Same root cause as scripts/klines_heap_cleanup.sql: a database
-- with `timescaledb.restoring = on` routes ALL hypertable inserts to the parent
-- heap. FIX ROUTING FIRST (once, by DB owner), then run this:
--     SELECT timescaledb_post_restore();
--
-- Unlike klines, portfolio_states had no duplicate keys (instance_id, now_ms),
-- so this is a plain migrate-and-drop. Re-run is a no-op (heap already empty).
--
-- DRY RUN: change the final `COMMIT;` to `ROLLBACK;`.
-- Usage:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f scripts/portfolio_states_heap_cleanup.sql

\set ON_ERROR_STOP on
BEGIN;

-- Route inserts to chunks for THIS transaction regardless of the DB-level GUC.
SET LOCAL timescaledb.restoring = off;

CREATE TEMP TABLE _ps_pre ON COMMIT DROP AS
SELECT (SELECT count(*) FROM portfolio_states)      AS full0,  -- chunks only (restoring=off)
       (SELECT count(*) FROM ONLY portfolio_states) AS heap0;

DO $$
DECLARE p _ps_pre%ROWTYPE;
BEGIN
    SELECT * INTO p FROM _ps_pre;
    IF p.heap0 = 0 THEN
        RAISE NOTICE 'portfolio_states parent heap already empty — nothing to do';
    END IF;
    RAISE NOTICE 'pre: chunks=% heap=%', p.full0, p.heap0;
END $$;

-- DELETE ... RETURNING feeds INSERT: rows must leave the parent heap before the
-- re-INSERT, else the parent's own pkey self-conflicts.
WITH moved AS (
    DELETE FROM ONLY portfolio_states
    RETURNING instance_id, now_ms, created_at, dead_btc, float_btc,
              cold_sealed_btc, usdt, last_processed_bar_time, last_applied_exec_id
)
INSERT INTO portfolio_states
    (instance_id, now_ms, created_at, dead_btc, float_btc,
     cold_sealed_btc, usdt, last_processed_bar_time, last_applied_exec_id)
SELECT instance_id, now_ms, created_at, dead_btc, float_btc,
       cold_sealed_btc, usdt, last_processed_bar_time, last_applied_exec_id
FROM moved;

DO $$
DECLARE
    p          _ps_pre%ROWTYPE;
    heap_after bigint;
    full_after bigint;
BEGIN
    SELECT * INTO p FROM _ps_pre;
    SELECT count(*) INTO heap_after FROM ONLY portfolio_states;
    SELECT count(*) INTO full_after FROM portfolio_states;

    IF heap_after <> 0 THEN
        RAISE EXCEPTION 'post: parent heap not empty (% rows) — routing inactive?', heap_after;
    END IF;
    IF full_after <> p.full0 + p.heap0 THEN
        RAISE EXCEPTION 'post: chunk count % != expected % (chunk0 % + heap %)',
            full_after, p.full0 + p.heap0, p.full0, p.heap0;
    END IF;

    RAISE NOTICE 'cleanup OK: chunks % -> % (+% migrated), heap -> 0',
        p.full0, full_after, p.heap0;
END $$;

COMMIT;
