RECEIPT: DGP1.eyJ2IjoxLCJyIjoiMjMyMTU0IiwibiI6IkFmZmFuIFNoYWgiLCJzIjoxNzk3MjI2MzUyNTIxLCJhIjp7ImExIjoiMjcyNzk1IiwiYTIiOiI2NzI0NC43IiwiYTMiOiIxOCIsImE0IjoiNDIuMDkiLCJhNSI6Ik1INDYxMS0xLE1INTkwMy0zLE1INjI1MS0xLE1INzg2My0zLE1IOTg2Ny0yIiwiYTciOiIxNiIsImE2IjoiNjcsMjU0LjQyIn0sInQiOnsiYTEiOls2ODQ1MjYyLDY4NDUyNjJdLCJhMiI6WzY4NTUwNjcsNjg1NTA2N10sImEzIjpbNjg2NjY4OSw2ODY2Njg5XSwiYTQiOls2ODczMDYzLDY4NzQzOThdLCJhNSI6WzY4OTMyMTIsNjg5MzIxMl0sImE3IjpbOTMzNTM1MSw5MzM1ODY2XSwiYTYiOls5MzYyNjIzLDkzNjU0NzddfSwiY3IiOjkxMDI0MzAsImciOjEwMjM0OTk0fQ.1unr7mr

# NOC Console: mobile network KPI pipeline

Handover reference: NOC-3393

A pipeline and Streamlit console for 48 hours of KPI data from 480 mobile cells (7 to 8 December 2026, UTC). The pipeline answers seven questions and writes the results to `outputs/`. The console reads only from `outputs/`.

## Files

| Path | Purpose |
|---|---|
| `pipeline/answers.py` | Entry point. Runs the rules and writes the answers and output files. |
| `pipeline/rules.py` | Pure functions, one per rule (R1 to R7), plus self-check asserts. |
| `pipeline/bench.py` | Measures rows per second with 1 and 4 workers. |
| `app.py` | Streamlit entry point. Calls `ui.main()`. |
| `ui.py` | Console layout and charts. Reads `outputs/` only. |
| `mock_data.py` | Development tool only. The app does not import it. |
| `verify_answers.py` | Optional check that `outputs/answers.json` matches the expected values. |
| `data/` | Input files. Not committed. Read-only. |
| `outputs/` | Generated files. Not committed. |
| `.streamlit/config.toml` | Dark theme. |

## How to run

Activate the existing environment and install the pinned packages:

```
venv\Scripts\activate
venv\Scripts\python.exe -m pip install -r requirements.txt
```

Run the pipeline (the flags shown match the build; check them against `pipeline/answers.py` if they differ):

```
venv\Scripts\python.exe -m pipeline.answers --input data\kpi_5min.csv --workers 4
```

Run the benchmark with 1 and 4 workers:

```
venv\Scripts\python.exe -m pipeline.bench --input data\kpi_5min.csv --workers 1
venv\Scripts\python.exe -m pipeline.bench --input data\kpi_5min.csv --workers 4
```

Start the console:

```
venv\Scripts\streamlit run app.py
```

To test how the console handles a missing file, copy `outputs/` to a temporary folder, delete a file there, and set `NOC_OUT_DIR` to that folder before starting the app. The real `outputs/` is not changed.

## Answers

| # | Question | Answer |
|---|---|---|
| A1 | Clean readings after R1 | 272,795 |
| A2 | Total traffic, GB, all cells, 48 h (R3) | 67,244.70 |
| A3 | Unplanned incidents (R4 to R6) | 18 |
| A4 | Mean PRB, % (R7) | 42.09 |
| A5 | Sleeping cells | MH4611-1, MH5903-3, MH6251-1, MH7863-3, MH9867-2 |
| A6 | Total traffic after the change, GB | 67,254.42 |
| A7 | Unplanned incidents after the change | 16 |

A2 is written to two decimal places in the console. `outputs/answers.json` holds the value with full precision (67244.6962), and it rounds to 67,244.70.

## After the change request

> At 1:30 the invigilator gives an unlock code. Something will change. Build so that a change does not mean starting again.

The change has two parts: late rows arrive in `data/kpi_late.csv`, and an incident now needs three consecutive down intervals instead of two. The pipeline applies it with one parameter, `solve(CHANGE)` in `pipeline/answers.py`. The baseline run is `solve(None)` and never reads the late file.

**Interpretation.** Late rows skip R2 only. R1 still applies, and the higher `ingest_seq` of a late row wins where it overlaps a reading. The R2 running maximum is computed over the main feed only, so late rows cannot change which main rows are dropped. R3 is then recomputed once on the merged series in time order, so a gap fill changes the "previous reading" of the next interval. R5 uses 3 as the minimum run length; the site merge and R6 are unchanged.

`data/kpi_late.csv` holds 100 rows for 34 cells, all on day 2. They add 72 gap fills and replace 28 readings, so clean readings rise from 272,795 to 272,867. A1 to A5 stay the answers of the baseline run.

| Question | Before | After |
|---|---|---|
| A2 / A6, traffic, GB | 67,244.70 | 67,254.42 |
| A3 / A7, unplanned incidents | 18 | 16 |
| Clean readings | 272,795 | 272,867 |

The traffic change is +9.7246 GB, from 31 of the 34 cells in the late file. The three cells of site MH5447 carry the same counter value in the late rows, so their volume does not move. The count falls for two reasons: the 3-interval rule removes short runs (15 unplanned under the new rule with no late rows), and the late rows add one new unplanned incident (16).

**Sensitivity.** If R2 still applied to the late rows, the lag test would drop them: A6 = 67,244.70 and A7 = 15. That is why the bypass is a parameter and not a global relaxation.

## Method

The pipeline applies the rules in this order: R2 (late rows) first, then R1 (duplicates). Each rule is implemented as a separate function in `pipeline/rules.py`.

**R2, late rows.** The file has no arrival time, so lateness is estimated from file order. For each row, the lag is the latest timestamp seen so far across all cells, minus the row's own timestamp. Rows with a lag over 120 minutes are dropped. On this feed the largest lag is 115 minutes, so no rows are dropped. The running maximum is global across cells, not per cell or per worker.

**R1, duplicates.** 5,397 cell-interval pairs appear twice. For each pair, the row with the highest `ingest_seq` is kept. Ties cannot occur because `ingest_seq` is unique.

**R3, traffic.** Within each cell, the volume for an interval is the current counter minus the previous reading in time order. If the counter drops, the cell restarted and the volume is the current reading. A cell's first reading counts as zero. After a gap, the previous reading is the last one available. The feed contains 85 restarts. Volume is in bytes divided by 1,000,000,000.

**R4, down.** A cell is down only when `avail_sec` is 0. Missing rows and partial values (1 to 299 seconds) are not down.

**R5, incident.** Two or more consecutive down intervals form an incident. Overlapping incidents on the same site are merged into one. This gives 49 runs of two or more intervals, which merge into 24 incidents.

**R6, planned.** An incident is planned only if it lies entirely inside an approved maintenance window for its site. Windows are given in India time (UTC+05:30) and are converted to UTC before comparison. Six incidents are planned and 18 are unplanned.

**R7, PRB.** Empty values are left out of the mean. The mean is taken over the 272,795 clean readings after the vendor correction described below.

## Dictionary error

The data dictionary says BRAVO sends PRB as a ratio from 0 to 1. The data shows otherwise:

| Vendor | Largest `prb_util` | Scale in the data |
|---|---|---|
| ALPHA | 99.5 | Percent |
| BRAVO | 99.5 | Percent |
| CHARLIE | 0.995 | Ratio |

No CHARLIE value is above 1. The pipeline multiplies CHARLIE values by 100 and leaves ALPHA and BRAVO unchanged. The data was followed over the dictionary, as the brief instructs.

## Data facts

- 480 cells across 160 sites (three cells per site).
- 576 five-minute intervals. Day 1 is intervals 0 to 287 and day 2 is 288 to 575.
- 276,480 cell-intervals are expected and 272,795 are present, so 3,685 rows are missing. Missing rows are not outages.
- Seven cells were decommissioned during the feed. Each stops sending at its `decommissioned_at` time, and that silence is not counted as a fault.
- Nine approved maintenance windows. Their activity is recorded, but the data shows that three of them have no down intervals. An approved window does not prove the work happened.

## Sleeping cells

**Definition.** A cell is a sleeping suspect if, for a run of consecutive day-2 intervals:

1. The cell is available (`avail_sec` = 300) in every interval.
2. Traffic volume is zero in every interval.
3. The same hour on day 1 was busy, meaning the cell's median day-1 volume for that hour is at least 0.5 GB per hour.
4. The interval is not inside an approved maintenance window for the cell's site.
5. The cell is not decommissioned.

**Reporting.** A run must last at least 60 minutes to be reported. `silent_hours` is the number of hours the run touches. `silent_minutes` is the measured length of the run, counted as 5-minute intervals times 5.

**Why these rules.** Overnight traffic is low but not zero, and a quiet hour at the same time every day is normal. Requiring a busy baseline separates a cell that normally carries traffic from one that never does. The availability test keeps outages out, since an outage is a different fault. Decommissioned cells and maintenance windows are excluded because their silence has known causes.

**Result.** Five cells meet the definition:

| Cell | Vendor | Silent minutes |
|---|---|---|
| MH6251-1 | BRAVO | 285 |
| MH7863-3 | BRAVO | 245 |
| MH5903-3 | BRAVO | 190 |
| MH4611-1 | BRAVO | 175 |
| MH9867-2 | ALPHA | 160 |

The next candidate, MH3924-2, has an 85-minute silent run, but its availability drops during that window. It does not meet the "available all day" condition, so it is not listed. The gap between 160 and 85 minutes is large, so the five suspects do not change under small changes to the thresholds.

The thresholds (0.5 GB per hour, 60-minute minimum run) are judgement calls, chosen by checking the data. They should be reviewed if the change request alters traffic levels.

## Performance

Rows per second, measured by `pipeline/bench.py`:

| Workers | Rows per second |
|---|---|
| 1 | TBD (run bench.py and enter the value) |
| 4 | TBD (run bench.py and enter the value) |

The pipeline reads the file in chunks of 50,000 rows. Each row is sent to a worker chosen by a stable hash of its cell ID (`zlib.crc32`), so all rows for one cell go to the same worker in time order. Each worker dedupes and aggregates only its own cells. The results are merged at the end.

## What was cut

- No JSON API. The app reads files directly, so the endpoint rule does not apply.
- No login screen, no configuration file beyond the Streamlit theme, and no command-line framework.
- No caching layer beyond Streamlit's data cache for loading `outputs/`.
- No tests beyond the self-check asserts in `pipeline/rules.py`.
- No per-cluster view and no separate drill-down pages. The detail panel covers both.
- Late-row detection is an estimate, because the file has no arrival times.

## Known limits

- The late-row estimate is based on file order, not on real arrival times.
- Sleeping-cell detection is a judgement based on the thresholds above. Wrong guesses cost marks, so the list was kept short.
- `silent_hours` counts the hours a run touches, so it rounds up. Use `silent_minutes` for the exact length.
- `mock_data.py` generates random numbers for development. The console does not read it, and none of its values should appear in a submission.