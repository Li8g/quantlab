"""
w3c_setup.py — W3c 多分辨率探针的数据准备:从 1h 重采样出 1d bar 灌进 meta klines
(docs/experiment-plan-convergence-diversity-capacity.md §W3c).

Why
---
探针要对比 sigmoid_v1 演化在 1d vs 1h 两个分辨率上的日频收益相关性 ρ。1h 数据
已由 setup_meta_lab 拷进 meta DB,但**没有 1d bar**(meta klines 只有 1h+1m)。
本脚本把 1h 按 UTC 日聚合成 1d,写回同一 meta klines 表,这样 meta saas 收到
`interval=1d` 的演化任务就能读到 K 线。

Scope / 隔离
-----------
**只动 meta DB(:5433),生产零接触**:读 meta 的 1h、写 meta 的 1d,同库。
重采样行打 source='w3c-resample-1d' 标签 → 可幂等重跑(先 DELETE 同标签再
INSERT),且与真实 binance 数据可区分。拒绝覆盖任何**非本标签**的 1d 行。

聚合规则(UTC 日桶 = open_time // 86400000 * 86400000):
  open  = 当日最早 1h 的 open
  close = 当日最晚 1h 的 close
  high/low = max/min;volume/quote_volume/num_trades = sum

Caveat(写进 README):重采样 1d 行**不带 gap 元数据**(IsGap/kline_gaps 是 import
期产物);BTC 24/7、日级缺口罕见,对相关性探针可接受。诊断会打印 <24 根/日的天数。

Usage
-----
  ../optuna_toy/.venv/bin/python w3c_setup.py            # 重采样 + 验证
  python w3c_setup.py --pair BTCUSDT --src-interval 1h --dst-interval 1d
"""
import argparse
from pathlib import Path

import psycopg
import yaml

DAY_MS = 86_400_000
DEFAULT_TAG = "w3c-resample-1d"


def meta_dsn(config_path: Path) -> str:
    db = yaml.safe_load(config_path.open())["database"]
    return (f"host={db['host']} port={db['port']} user={db['user']} "
            f"password={db['password']} dbname={db['database']} "
            f"sslmode={db.get('ssl_mode', 'disable')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path,
                    default=Path(__file__).resolve().parent.parent
                    / "optuna_ga_meta" / "config.metaopt.yaml",
                    help="meta 实例 config(只取 DB 凭据,默认 :5433/quantlab_meta)")
    ap.add_argument("--pair", default="BTCUSDT")
    ap.add_argument("--src-interval", default="1h")
    ap.add_argument("--dst-interval", default="1d")
    ap.add_argument("--source-tag", default=DEFAULT_TAG,
                    help="重采样行的 source 标签(幂等键的一部分)")
    args = ap.parse_args()

    dsn = meta_dsn(args.config)
    # 防呆:这是 meta 实例(:5433),不是生产(:5432)。
    if ":5432" in dsn or "port=5432" in dsn:
        raise SystemExit("拒绝指向生产 PG(:5432)— W3c setup 只动 meta DB,见模块头")

    with psycopg.connect(dsn, autocommit=True) as conn:
        src_n = conn.execute(
            "SELECT count(*) FROM klines WHERE symbol=%s AND interval=%s",
            (args.pair, args.src_interval)).fetchone()[0]
        if src_n == 0:
            raise SystemExit(f"meta DB 无 {args.pair}@{args.src_interval} 数据,"
                             "先跑 setup_meta_lab.py")

        # 守门:dst-interval 若已有**非本标签**的行,说明是真实数据,拒绝覆盖。
        foreign = conn.execute(
            "SELECT count(*) FROM klines WHERE symbol=%s AND interval=%s "
            "AND source IS DISTINCT FROM %s",
            (args.pair, args.dst_interval, args.source_tag)).fetchone()[0]
        if foreign:
            raise SystemExit(
                f"{args.pair}@{args.dst_interval} 已有 {foreign} 行非 "
                f"'{args.source_tag}' 来源(疑真实数据)— 拒绝覆盖,人工核查")

        # 幂等:先删本标签旧行。
        deleted = conn.execute(
            "DELETE FROM klines WHERE symbol=%s AND interval=%s AND source=%s",
            (args.pair, args.dst_interval, args.source_tag)).rowcount
        if deleted:
            print(f"deleted {deleted} stale '{args.source_tag}' rows")

        # 重采样 1h → 1d。整数除法做 UTC 日桶(open_time 为正,截断安全)。
        # DAY_MS 内联为字面量(固定常量、非用户输入),使 SELECT 的 day_open
        # 与 GROUP BY 是同一表达式(否则参数占位符位置不同 → GroupingError)。
        bucket = f"(open_time / {DAY_MS}) * {DAY_MS}"
        inserted = conn.execute(
            "INSERT INTO klines "
            "(symbol, interval, open_time, open, high, low, close, "
            " volume, quote_volume, num_trades, source) "
            f"SELECT symbol, %s, {bucket} AS day_open, "
            "  (array_agg(open  ORDER BY open_time ASC ))[1], "
            "  max(high), min(low), "
            "  (array_agg(close ORDER BY open_time DESC))[1], "
            "  sum(volume), sum(quote_volume), sum(num_trades)::int, %s "
            "FROM klines WHERE symbol=%s AND interval=%s "
            f"GROUP BY symbol, {bucket}",
            (args.dst_interval, args.source_tag,
             args.pair, args.src_interval)).rowcount
        print(f"inserted {inserted} '{args.dst_interval}' bars "
              f"(from {src_n} {args.src_interval} bars)")

        # 验证:跨度 + 缺口日诊断。
        row = conn.execute(
            "SELECT count(*), min(open_time), max(open_time) FROM klines "
            "WHERE symbol=%s AND interval=%s AND source=%s",
            (args.pair, args.dst_interval, args.source_tag)).fetchone()
        n, lo, hi = row
        years = (hi - lo) / (365.25 * DAY_MS)
        short_days = conn.execute(
            "SELECT count(*) FROM ("
            f"  SELECT (open_time / {DAY_MS}) AS d, count(*) c FROM klines "
            "  WHERE symbol=%s AND interval=%s "
            f"  GROUP BY (open_time / {DAY_MS}) HAVING count(*) < 24) q",
            (args.pair, args.src_interval)).fetchone()[0]
        print(f"\nverify: {n} 1d bars, span "
              f"[{lo}..{hi}] ≈ {years:.2f}y "
              f"({n / 365.25:.1f}y of daily coverage)")
        print(f"        {short_days} UTC days have <24 1h bars "
              "(gap days; resampled bars carry no IsGap metadata — see caveat)")
        if years < 2.0:
            print("WARN: <2y span — crucible 长窗会很短,ρ 样本可能不足")
        print("\nnext: 起 meta saas(含 returns-export 同二进制无关,任意当前 saas 即可):\n"
              "  go build -o /tmp/quantlab-saas ./cmd/saas\n"
              "  /tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml\n"
              "  然后跑 w3c_probe.py")


if __name__ == "__main__":
    main()
