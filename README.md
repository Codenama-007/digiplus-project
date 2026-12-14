# NOC Console

Streaming KPI pipeline and Streamlit console for 48 hours of 5-minute mobile network telemetry (480 cells, 160 sites).

## Quickstart

```powershell
# Run full pipeline (A1–A5, incidents, timeline, sleeping suspects)
venv\Scripts\python.exe -m pipeline.answers

# Run ingestion only (writes outputs/readings.parquet)
venv\Scripts\python.exe -m pipeline.ingest

# Run throughput benchmark
venv\Scripts\python.exe -m pipeline.bench

# Launch console (reads from outputs/ only; zero pipeline imports)
venv\Scripts\python.exe -m streamlit run app.py
```

`data/` is read-only. All generated artifacts write to `outputs/` (`csv/`, `json/`, `images/`, and `readings.parquet`).

---

## Summary Results

| Metric | Description | Value |
| :--- | :--- | :--- |
| **A1** | Clean readings (post-R1/R2) | `272,795` |
| **A2** | Total traffic volume | `67,244.70 GB` |
| **A3** | Unplanned incidents (24 total, 6 planned) | `18` |
| **A4** | Mean PRB utilization | `42.09%` |
| **A5** | Sleeping-cell suspects | `MH4611-1`, `MH5903-3`, `MH6251-1`, `MH7863-3`, `MH9867-2` |

*Note: 6 of 9 approved maintenance windows contain down intervals; 3 contain none.*

---

## Repository Layout

| Path | Responsibility |
| :--- | :--- |
| `pipeline/ingest.py` | Streams `kpi_5min.csv`, enforces R2 then R1, supports `cell_id` worker sharding |
| `pipeline/rules.py` | Pure functions for R3–R7 and `self_check` assertions |
| `pipeline/answers.py` | Computes A1–A7, runs sleeping-cell detection, writes `outputs/` |
| `pipeline/bench.py` | Benchmarks ingestion throughput (1 vs. 4 workers) |
| `app.py` | Standalone Streamlit UI reading precomputed `outputs/` |

---

## Pipeline Logic & Data Notes

### Vendor Scaling Fix (`CHARLIE` vs `BRAVO`)
The data dictionary states `BRAVO` reports `prb_util` as a `0–1` ratio, but raw telemetry shows `CHARLIE` uses `0–1` while `ALPHA` and `BRAVO` use `0–100`:

| Vendor | Cells | Max `prb_util` | Raw Scale | Normalization |
| :--- | :---: | :---: | :--- | :--- |
| `ALPHA` | 186 | `99.5` | `0–100` (%) | None |
| `BRAVO` | 192 | `99.5` | `0–100` (%) | None |
| `CHARLIE` | 102 | `0.995` | `0–1` (ratio) | Multiply by `100` |

Normalization filters strictly on `vendor == "CHARLIE"` rather than a value threshold so legitimate `~1%` `BRAVO` readings remain untouched.

### Deduplication & Late Arrivals (`R1`, `R2`)
* **R2 (Late Rows):** Because the feed lacks an ingestion timestamp, lag is tracked via `running_max_ts - row_ts` in stream order. Rows exceeding `120 min` lag are dropped before deduplication. Max observed lag is `115 min` (**0 rows dropped**).
* **R1 (Deduplication):** Keyed on `(cell_id, ts)`, keeping the highest `ingest_seq`. Reduces `278,192` raw rows to `272,795` clean readings (`5,397` duplicates removed).

### KPI & Incident Rules (`R3`–`R7`)
* **R3 (Traffic Volume):** Computed per cell in chronological order as `current - previous` (`1 GB = 10^9 bytes`). First reading is `0`. Counter resets (`current < previous`) set `volume = current`. Gaps reference the last valid reading.
* **R4 (Outage Definition):** A cell is down strictly when `avail_sec == 0`. Missing intervals and partial availability are excluded.
* **R5 (Incident Grouping):** `>= 2` consecutive down intervals per cell; overlapping intervals on the same `site_id` merge into one site incident.
* **R6 (Maintenance Windows):** Incidents falling completely inside an approved site window (converted from IST to UTC via `-05:30`) are marked `planned`. Intervals at or after `decommissioned_at` are ignored.
* **R7 (PRB Mean):** Arithmetic mean across non-null `prb_util` values post-CHARLIE scaling, rounded to 2 decimals.

### Sleeping-Cell Detection (`A5`)
Output written to `outputs/csv/sleeping.csv`. A cell is flagged when all conditions hold:
1. **Eligibility:** Cell is active with `avail_sec > 0` across `>= 90%` of intervals (approved maintenance windows excluded).
2. **Baseline:** Median Day-1 hourly volume per `(cell_id, hour)`. Hours at `>= 30%` of the cell's peak hour qualify as busy.
3. **Anomaly:** On Day 2, the cell reports `100%` availability (`avail_sec == 300` for all 12 intervals) during a busy hour, yet traffic drops `< 5%` of baseline for `>= 2` consecutive hours.
4. **Cluster Guard:** Hours where `> 50%` of cells in the same cluster drop `< 5%` baseline simultaneously are discarded as macro network events.

---

## Benchmarks & Extensibility

### Ingestion Throughput (`pipeline/bench.py`)

| Workers | Wall Time | Throughput |
| :---: | :---: | :---: |
| `1` | `0.29 s` | `931,317 rows/s` |
| `4` | `2.10 s` | `129,721 rows/s` |

Single-process execution is faster on 278k rows: `R2` requires serial global timestamp tracking, and Windows process-spawning/pickling overhead outweighs parallel gains at this batch size. Multi-worker sharding uses `zlib.crc32(cell_id) % N` for deterministic cross-process cell ordering.

### Change Requests (`A6` / `A7`)
`pipeline.answers.solve(change)` supports dynamic scenario recomputation for `A2` and `A3` once change payloads are supplied (see `TODO` in `pipeline/answers.py`):

```python
from pipeline.answers import solve

solve({"drop_cells": ["MH1234-1"]})
solve({"add_windows": [{"site_id": "MH1234", "start": "...", "end": "..."}]})
```

### Known Scope Boundaries
* Console renders a single global heatmap and site filter rather than per-cluster/per-band subpages.
* Sleeping-cell thresholds use global constants rather than per-cluster tuning.
* Late-row lag relies on file arrival order due to the absence of an explicit broker timestamp.

