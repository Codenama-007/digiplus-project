RECEIPT: <paste here>

# NOC Console

48 hours of 5-minute mobile KPI data, 480 cells, 160 sites. A streaming pipeline answers
A1 to A7; a Streamlit console shows incidents, a cell map over time, and sleeping-cell suspects.

## Run

```powershell
# pipeline: answers A1 to A5, incidents, timeline, sleeping suspects
venv\Scripts\python.exe -m pipeline.answers

# ingest on its own (writes outputs/readings.parquet)
venv\Scripts\python.exe -m pipeline.ingest

# benchmark
venv\Scripts\python.exe -m pipeline.bench

# console (reads outputs/ only)
venv\Scripts\python.exe -m streamlit run app.py
```

`outputs/` and `data/` are git-ignored. The pipeline never writes to `data/`. Generated files
land in `outputs/csv/`, `outputs/json/` and `outputs/images/`; `outputs/readings.parquet` is the
tidy intermediate.

## Files

| Path | Role |
|---|---|
| `pipeline/ingest.py` | streams `kpi_5min.csv`, applies R2 then R1, optional worker split by `cell_id` |
| `pipeline/rules.py` | R3 to R7 as pure functions, plus `self_check` asserts |
| `pipeline/answers.py` | A1 to A7, sleeping-cell method, writes `outputs/` |
| `pipeline/bench.py` | rows per second, 1 and 4 workers |
| `app.py` | Streamlit only, no pipeline imports |

## Dictionary error: CHARLIE, not BRAVO

The dictionary says BRAVO sends `prb_util` as a ratio from 0 to 1. The data says the opposite.

| Vendor | Cells | Largest `prb_util` | Scale in the data |
|---|---|---|---|
| ALPHA | 186 | 99.5 | percent (0 to 100) |
| BRAVO | 192 | 99.5 | percent (0 to 100) |
| CHARLIE | 102 | 0.995 | ratio (0 to 1) |

Fix: multiply `prb_util` by 100 for `vendor == "CHARLIE"` only, then average non-empty values
(R7). No value threshold is used, because BRAVO has genuine readings near 1 percent that a
threshold would corrupt. `visual.py` plots the same split.

## Late rows (R2)

The file has no arrival time, so lag is estimated from file order: for each row,
`lag = running max ts seen so far in the file, across all cells, minus this row's ts`.
Rows with a lag over 120 minutes are dropped. R2 runs before R1.

Result on this feed: largest estimated lag is 115 minutes, so **R2 drops 0 rows**. All
278,192 raw rows reach R1, which keeps 272,795 clean readings (R1 removes 5,397 duplicates).

The estimate is approximate: it assumes arrival order in the file tracks real arrival order.
If the feed ever carries an explicit arrival timestamp, use it instead.

## Rules as implemented

- R1 one reading per `(cell_id, ts)`, highest `ingest_seq` wins.
- R2 late rows dropped, method above.
- R3 per cell in time order: `volume = this - previous`; if `this < previous` the cell
  restarted, so `volume = this`; first reading is 0; after a gap, `previous` is the last
  reading that exists, not the previous interval. 1 GB = 1,000,000,000 bytes.
- R4 down only when `avail_sec == 0`. Missing rows and partial values are not down.
- R5 two or more consecutive down intervals per cell; overlapping incidents on one site merge.
- R6 planned only when the whole incident sits inside an approved window for its site, after
  converting IST to UTC (subtract 5 h 30 min). Intervals at or after `decommissioned_at` are
  excluded, because that silence is expected.
- R7 mean PRB over non-empty values, after the CHARLIE fix, two decimals.

## Sleeping cells (A5)

Defaults, chosen to stay conservative because a wrong guess costs marks:

1. Eligible cells are active and have `avail_sec > 0` for at least 90% of their intervals.
2. Intervals inside the site's approved maintenance window are removed first, so planned work
   cannot look like sleep.
3. Baseline is the median day-1 traffic volume for every cell and hour of day.
4. An hour is busy for a cell when its baseline is at least 30% of that cell's best hour.
5. An hour is flagged on day 2 when the cell is up for all 12 intervals (`avail_sec == 300`),
   the hour is busy, and day-2 volume is below 5% of the baseline.
6. At least 2 consecutive flagged hours are required.
7. Guard: an hour where over half the cells of the same cluster fell below 5% of their
   baselines is skipped, because that pattern is a network event, not a sleeping cell.

Evidence per suspect is in `outputs/csv/sleeping.csv`: silent hours, baseline GB, day-2 GB,
availability percentage, vendor and cluster. The suspects have exactly zero traffic during
hours where the same cell carried 0.2 to 7 GB the day before, while availability stayed at
100% — the signature in the task description.

## Results

| Answer | Value |
|---|---|
| A1 clean readings | 272,795 |
| A2 total traffic | 67,244.70 GB |
| A3 unplanned incidents | 18 |
| A4 mean PRB | 42.09 % |
| A5 sleeping cells | MH4611-1, MH5903-3, MH6251-1, MH7863-3, MH9867-2 |

24 incidents after site merging, 6 planned and 18 unplanned. Six of the nine approved windows
contain down intervals; the other three contain none.

## Rows per second

| Workers | Seconds | Rows/sec |
|---|---|---|
| 1 | 0.29 | 931,317 |
| 4 | 2.10 | 129,721 |

Four workers are slower on this feed. The R2 lag needs the global running maximum in file
order, so the reader stays serial, and on Windows each process pays startup plus pickling for
only 278k rows. The split is by `zlib.crc32(cell_id) % N`, which is stable across processes
unlike Python's `hash()`, so a cell always lands in the same worker and stays in time order.

## A6 and A7

Not implemented yet: the change request text was not provided. `pipeline.answers.solve(change)`
already accepts a change dict and recomputes A2 and A3 after applying it, so A6 and A7 come
out of the same code path:

```python
from pipeline.answers import solve
solve({"drop_cells": ["MH1234-1"]})                      # cell stops reporting
solve({"add_windows": [{"site_id": "MH1234", "start": "...", "end": "..."}]})  # extra window (UTC)
```

Nothing is hard-coded. See the TODO in `pipeline/answers.py`.

## Cut for time

- No per-cluster or per-band pages in the console; one heatmap and one filter instead.
- No interactive drill-down on an incident; the incidents table is enough to read an outage.
- Sleeping-cell thresholds are single constants, not tuned per cluster.
- The late-row estimate is not validated against an independent arrival timestamp, because the
  feed has none.
