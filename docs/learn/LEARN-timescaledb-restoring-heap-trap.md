# LEARN — TimescaleDB `restoring` 陷阱:数据"在但查不到"的一次复盘

> 一句话:**PG 恢复后漏跑 `timescaledb_post_restore()`,数据库级
> `timescaledb.restoring=on` 会悄悄关闭 hypertable 的插入路由——此后每条
> INSERT 都落进父表根堆(root heap)而不是 chunk。它当下看似正常,等你修好路由
> 那天,这些行会因 chunk-exclusion 不扫父堆而"凭空消失"。**

这是 2026-06-14 在生产 `klines` / `portfolio_states` 上真实发生的一个 bug,从
"拷数据时偶然炸出重复键"一路挖到根因。本文按**发现 → 侦查 → 根因 → 修复**复盘,
重点不在结论,而在**侦查时怎么逐步排除假设**——这套方法比这个具体 bug 更值钱。

---

## 0. 背景:hypertable 是"一张父表 + 一堆子表"

TimescaleDB 的 hypertable(本项目的 `klines`、`portfolio_states`)在 PG 眼里
是**表继承**:一张父表 `klines` + 很多子表 chunk(`_hyper_1_558_chunk` …)。
正常工作时,你 `INSERT INTO klines`,TimescaleDB 的**插入路由钩子**拦截这条
INSERT,按时间维度把行塞进对应 chunk;父表自己**不存数据**。

两个关键事实,后面全靠它们:

1. **PG 表继承不跨父+子强制主键。** 父表有自己的 pkey 索引,每个 chunk 也有
   自己独立的 pkey 索引,但**没有**一个全局唯一约束横跨它们。父表里放一行
   `(BTCUSDT,1m,T)`、某 chunk 里也放一行同键——PG 不拦,二者并存。
2. **普通查询走 chunk-exclusion,默认不扫父表根堆。** `SELECT FROM klines`
   在正常 hypertable 模式下只扫 chunk;父表根堆里的行**对普通查询不可见**。
   要看根堆得显式 `SELECT FROM ONLY klines`。

---

## 1. 现象:拷数据时炸出 31 个重复键

最早的信号来自 `optuna_ga_meta` 实验拷生产数据到独立 PG 实例时:目标普通表建了
全局主键,`COPY` 进去**立刻报重复键**。回到生产一查:

```sql
SELECT count(*) FROM ONLY klines;   -- 9805   ← 父表根堆里居然有 9805 行!
SELECT count(*) FROM klines;        -- 正常该 = chunk 总数,却包含了这 9805 行
```

正常情况 `ONLY klines` 应该是 **0**(数据全在 chunk)。9805 行是危险信号。
进一步:这 9805 行全是 `BTCUSDT 1m`,时间窗 `2026-06-04 ~ 06-10`;其中 31 个
`(symbol,interval,open_time)` 键**同时存在于某个 chunk**(用 `tableoid` 比对证实)。
`1h` 数据干净、全在 chunk。

> **第一课:`SELECT count(*) FROM ONLY <hypertable>` 是 hypertable 健康的金标准。
> 任何非 0 都说明插入路由曾经失效。** 把它写进巡检。

---

## 2. 侦查:三个被逐一推翻/确认的假设

### 假设 A:"早期建 hypertable 前的历史残留"——推翻

最自然的猜测:这些行是建 hypertable *之前*插入的老数据,转换时没迁走。
一查时间窗就否了:根堆行是 **2026-06-04~06-10 的近期数据**,不是 2017 年的老数据。
近期写入却进了根堆 → 不是历史残留,是**近期某条写路径在绕过路由**。

### 假设 B:"代码里有一条绕过路由的写路径"——推翻

排查所有写 `klines` 的代码:只有 `orchestrator.bulkInsert`(`CreateInBatches`
→ 写父表 `klines`),datafeeder / bar_loader 只读。而 orchestrator **正常会路由进
chunk**(2025 年起的 1m 回填、全部 1h 都在 chunk 里)。同一条代码,有时进 chunk
有时进根堆 → 问题不在代码,在**数据库当时的状态**。

### 假设 C:"timescaledb 扩展当时没加载"——部分对,但要测准

"inserts 落父表"最经典的原因是 PG 启动时 `shared_preload_libraries` 没带
timescaledb。但一查:扩展**现在就加载着**(2.27.2),`shared_preload_libraries`
里有它,554 个 chunk 都在。于是做**决定性的活体测试**——插一条全新 key,看它落哪:

```sql
BEGIN;
INSERT INTO klines (...) VALUES ('ZZTEST','1m', 1900000000000, ...);
SELECT (tableoid='klines'::regclass) AS in_parent_heap, tableoid::regclass
FROM klines WHERE symbol='ZZTEST';
ROLLBACK;
-- 结果:in_parent_heap = t   ← 全新插入此刻也落根堆!
```

**这一步把问题从"历史 bug"升级成"进行时故障"**:不是 06-04~10 那个窗口的事,
是**现在每条新写都在漏**。元数据完好、扩展加载、却不路由——这个组合只指向一个东西。

### 命中根因

```sql
SHOW timescaledb.restoring;   -- on
SELECT datname, setconfig FROM pg_db_role_setting s
  JOIN pg_database d ON d.oid=s.setdatabase
  WHERE datname=current_database();
-- quantlab | {timescaledb.restoring=on}   ← 数据库级设了 restoring=on
```

`timescaledb.restoring=on` 被**持久化在数据库级**(`ALTER DATABASE`)。这是
TimescaleDB 恢复流程的开关:`timescaledb_pre_restore()` 会把它打开,目的是让
`pg_restore` 灌进来的行**直接进父表**(恢复时绕过路由能大幅加速);恢复完必须
`timescaledb_post_restore()` 把它关掉、重启后台 worker。**`post_restore` 从没跑过**,
开关一直开着——于是从那以后所有 INSERT 都进根堆。时间线与记忆中 2026-06-13 迁移
PG data 目录的运维吻合(恢复/迁移后漏了收尾步骤)。

最后验证修法:`SET LOCAL timescaledb.restoring=off` 后,同样的 `ZZTEST` 插入
落到了真 chunk(`_hyper_1_558_chunk`)——路由恢复。根因与修法同时坐实。

> **第二课:当"同一段代码有时对有时错"时,变量不在代码里,在环境/状态里。
> 用最小活体测试(插一条、看落点、回滚)直接观测当前行为,别靠读代码推断。**

---

## 3. 两个反直觉的坑(都是 dry-run 逼出来的)

写清理脚本时,有两个想当然会错的地方,靠**事务内 dry-run(末尾 `ROLLBACK`)+
不变量断言**才暴露:

### 坑 1:`INSERT INTO klines SELECT ... FROM ONLY klines` 会自冲突插 0 行

直觉是"把根堆行重新 INSERT 一遍,就会被路由进 chunk"。实测插 **0 行**——因为
被选出的行**还在父表根堆里**,而父表 `klines_pkey` 覆盖根堆行,re-INSERT 撞上
它自己 → `ON CONFLICT DO NOTHING` 把每行当冲突全跳过。

**正解:删-RETURNING-插单语句**,让行先离开根堆再插:

```sql
WITH moved AS (
  DELETE FROM ONLY klines RETURNING <所有列>
)
INSERT INTO klines (<所有列>) SELECT <所有列> FROM moved;
```

### 坑 2:修好路由后,`SELECT FROM klines` 的计数会"变小"

dry-run 里加了 `SET LOCAL restoring=off`(让迁移能路由),结果脚本读到的
`count(*) FROM klines` 从预检时的 98961 掉到 89156,差值正好 9805(根堆行数)。
不是数据没了——是 **restoring=off 后查询走 chunk-exclusion 不再扫父表根堆**,
那 9805 行从"可见"变"不可见"。

这恰恰反向印证了开头那句话:**这些行现在能被查到,纯粹是因为 restoring=on 把
父表当普通继承父表扫了;一旦修好路由,它们就变成孤儿。** 所以正确顺序是
**先迁移、再依赖路由**,否则等于静默丢数据。也因此清理脚本的计数不变量必须写成
`chunk_after == chunk0 + (heap0 - dup0)`,而不是天真的 `full0 - dup0`。

> **第三课:dry-run 不是走过场。这次三轮 dry-run 抓了一个会丢 9776 行的 bug、
> 一个会留残缺 bar 的 bug、一个算错的不变量——全在 ROLLBACK 里,生产零伤。
> 任何生产数据迁移都必须:事务包裹 + 末尾可切 ROLLBACK + 收尾断言。**

---

## 4. 一个附带的数据质量裁决:31 个重复键不是同质的

31 个重复键里:**29 个**堆/chunk 值完全一致(留谁都行,删堆留 chunk);**2 个**
(`01:09`、`01:30`)值不一样:

| 来源 | volume | num_trades | 含义 |
|---|---|---|---|
| chunk = `binance.vision`(批量归档) | 0.028 / 70.45 | 114 / 6410 | **残缺 bar** |
| heap = `binance.api`(REST 回退) | 16.36 / 215.31 | 4579 / 20191 | **完整 bar** |

`binance.vision` 的**当日归档**是滚动写入的,导入时拿到的尾部分钟还没收完 →
半成品(连 high/low/close 都偏)。所以这 2 个要**反过来**:删 chunk 的残缺版、
保留堆的完整版。

> **第四课:去重要"值感知",不能"位置感知"。"重复就删后来的/删堆里的"是机械规则,
> 真相是"保留更完整/更权威的那份"——这是一次人工判断,不能写死成无脑规则。**

---

## 5. 最终修复(两步)与验证

```sql
-- 步骤 1:永久修路由(一次,DB owner)。漏这步,新写继续进根堆。
SELECT timescaledb_post_restore();   -- reset GUC + 重启 bg worker,之后重连

-- 步骤 2:迁移已搁浅的根堆行(路由修好后才有意义)
\i scripts/klines_heap_cleanup_preflight.sql        -- 只读预检
\i scripts/klines_heap_cleanup.sql                  -- 事务化 + 断言
\i scripts/portfolio_states_heap_cleanup.sql        -- 同模式,无 dup
```

验证(任何时候都应为 0 / 守恒):

```
klines:           ONLY=0,  full 98930,  dup 0   (1m 22796→22765 去掉 31 dup)
portfolio_states: ONLY=0,  full 119,    无损
SHOW timescaledb.restoring;  →  off
```

---

## 6. 防复发

1. **runbook 硬步骤**:任何 PG 恢复 / `pg_upgrade` / 迁移 data 目录 / 从 dump 重建
   之后,**必须**跑 `timescaledb_post_restore()` 并验证 `restoring=off`。已写入
   `docs/mainnet-runbook.md`「PostgreSQL 数据目录迁移 / 备份恢复后」一节。
2. **巡检/启动断言**:`SELECT count(*) FROM ONLY klines`(及每个 hypertable)
   应恒为 0;非 0 即路由曾失效。可做成启动期断言早暴露。
3. **迁移脚本兜底**:`portfolio_states_heap_cleanup.sql` / `klines_heap_cleanup.sql`
   常驻 `scripts/`,复发时即可复用(dry-run 优先)。

---

## 七课速记

1. `SELECT count(*) FROM ONLY <hypertable>` 是金标准巡检,恒应为 0。
2. "同代码有时对有时错" → 变量在环境/状态,用最小活体测试直接观测,别读代码猜。
3. 生产迁移必须:事务包裹 + 可切 ROLLBACK 的 dry-run + 收尾不变量断言。
4. `INSERT...SELECT FROM ONLY <hypertable>` 会撞父表 pkey 自冲突 → 用
   `DELETE...RETURNING...INSERT`。
5. restoring=off 后查询不扫根堆 → 根堆行先迁移再修路由,否则静默丢数。
6. 去重要值感知:保留更完整/权威的那份,不是机械删后来的。
7. TimescaleDB 任何 restore 流程,`post_restore` 是不可省的收尾,不是可选项。

> 相关:`LEARN-db-concurrency-invariants.md`(继承不跨表 pkey 的同源直觉:
> 跨行/跨表不变式必须靠数据库约束,应用层兜不住)。
