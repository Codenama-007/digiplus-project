# AGENTS.md

Instructions for AI coding agents working in this repository.

## 1. Project purpose

A Streamlit console and Python pipeline that analyses 48 hours of mobile network KPI data for a Network Operations Centre (NOC). The pipeline answers seven questions (A1 to A7) and the console shows incidents, a cell map over time, and sleeping-cell suspects with evidence.

Stack: Python, pandas (streaming with `chunksize`), Streamlit (frontend), plotly (charts), multiprocessing for workers.

## 2. Environment

- The virtual environment is already created by the user at `.venv/`. Do not create a new one. Use it or ask the user to activate it.
- Dependencies are listed in `requirements.txt`. Do not add packages without updating that file and telling the user.
- Do not install global packages.

## 3. Git: strict rule

- **The user runs all git commands.** Do not run `git init`, `git add`, `git commit`, `git push`, `git status`, `git checkout`, or any other git command.
- You may suggest a commit message in your reply, but do not execute it.
- Do not create, edit, or remove `.gitignore` unless the user asks. It already excludes `data/`, `*.csv`, `outputs/`, and `.venv/`.

## 4. Data rules

- Input files live in `data/`: `kpi_5min.csv`, `cells.csv`, `maintenance.csv`.
- **Never modify, move, or delete files in `data/`.** Treat them as read-only.
- **Never commit or print the full dataset** to logs, README, or the console.
- Never load the full `kpi_5min.csv` into memory. Always stream it:

  ```python
  for chunk in pd.read_csv("data/kpi_5min.csv", chunksize=50_000):
      ...
  ```

- Read `cells.csv` and `maintenance.csv` fully. They are small.
- Write generated results to `outputs/`, which is git-ignored.

## 5. Dataset facts

- Feed window: `2026-12-07T00:00:00Z` to `2026-12-09T00:00:00Z`.
- 48 hours = 576 intervals of 5 minutes. Day 1 is intervals 0 to 287. Day 2 starts at interval 288.
- About 278,000 rows. Columns: `ingest_seq, ts, cell_id, dl_bytes_total, prb_util, rrc_conn, drop_calls, call_attempts, avail_sec`.
- `cell_id` format: `SITE-SECTOR`, for example `MH4471-2`. Site is `MH4471`, sector is `2`.
- 480 cells, 3 per site.
- `ts` is UTC. Maintenance windows (`start_ist`, `end_ist`) are IST (UTC+05:30). Convert to UTC before comparing.

## 6. Business rules

Implement these exactly. Do not change them without the user's approval.

| Rule | Implementation |
|---|---|
| R1 Duplicates | One reading per `(cell_id, ts)`. If several exist, keep the row with the highest `ingest_seq`. |
| R2 Late rows | Drop rows that arrive more than 2 hours after their interval. The file has no arrival time, so estimate arrival from `ingest_seq` order. Document the method in the README. |
| R3 Traffic | Sort each cell by `ts`. `volume = dl_bytes_total - previous`. If `dl_bytes_total < previous`, the cell restarted, so `volume = dl_bytes_total`. A cell's first reading has volume 0. 1 GB = 1,000,000,000 bytes. |
| R4 Down | A cell is down only when `avail_sec == 0`. A missing interval is not down. |
| R5 Incident | 2 or more consecutive down intervals for one cell. Overlapping incidents on the same site merge into one. |
| R6 Planned | An incident is planned only if it lies fully inside an approved maintenance window for its site (after UTC conversion). Otherwise it is unplanned. |
| R7 PRB | Average non-empty values only. |

### Visual meanings (from the task screenshot)

- **Traffic:** a running odometer. Each 5-minute traffic value is the difference between two consecutive readings. After a restart, the reading itself is the traffic.
- **Incidents:** each square is one 5-minute interval. Red means `avail_sec == 0`. A single red square is not an incident. Grey means a missing row, which is not an outage.
- **Planned window:** a shaded block across cells of the same site.
- **Sleeping cell:** `avail_sec` stays up all day, but traffic is near zero at a time when the cell normally carries traffic. A cell that is quiet at the same time every day is normal, not asleep.

## 7. Known traps

- **Dictionary error:** BRAVO sends `prb_util` as a ratio from 0 to 1. ALPHA and CHARLIE send percentages from 0 to 100. Multiply BRAVO values by 100 before averaging (vendor comes from `cells.csv`).
- **Decommissioned cells:** `cells.csv` has `decommissioned_at` in UTC. Silence after that time is expected. Exclude these intervals from incidents and sleeping-cell detection.
- **Missing rows:** do not fill gaps with zeros for availability. Missing rows are not down.
- **Restarts:** a lower counter value is a restart, not negative traffic.
- **Workers:** split work by `cell_id` so each cell's rows stay in one worker in time order.

## 8. Sleeping-cell method (starting point)

Be conservative. Wrong guesses cost marks.

1. Use only cells that are not decommissioned during the window.
2. Require `avail_sec > 0` for most intervals in the cell's active period (for example, at least 90% of intervals in each day).
3. Build a day-1 baseline of traffic for each cell and hour of day.
4. Flag a cell on day 2 when its traffic in hours with a strong day-1 baseline is near zero, while `avail_sec` stays up.
5. Store the evidence for each suspect: baseline hours, day-2 traffic, availability percentage, and vendor.

Adjust thresholds only after checking results against the data, and record the choice in the README.

## 9. API rule

Every JSON document returned by any endpoint must include the top-level field:

```json
"handover_ref": "NOC-3393"
```

If the app is Streamlit only, there are no JSON endpoints. If any JSON output is added, include this field.

## 10. Output and answers

- Final answers A1 to A5 come from the pipeline. Print them and save them to `outputs/answers.json`, which includes `handover_ref`.
- A6 and A7 come from the change request. Implement the change as a parameter or small code change, then rerun the pipeline. Do not hard-code results.
- Keep numbers exact. A2 and A4 are shown to two decimals.

## 11. README

`README.md` must contain:

1. The receipt on line 1. Do not generate or invent a receipt. The user generates it from the task page.
2. How to run the pipeline and the console.
3. Any dictionary errors found. The BRAVO PRB ratio is one.
4. The late-row estimation method.
5. What was cut because of time.
6. Rows per second with 1 worker and with 4 workers.

## 12. Code standards

- Keep code simple and explainable. Shortlisted candidates explain their code to an engineer for 10 minutes.
- Add short comments for each rule (R1 to R7).
- Put pipeline logic in `pipeline/`, and keep `app.py` for Streamlit only.
- No login screen.
- Do not add features outside the task scope.

## 13. Working style for agents

- Before editing, read the relevant files.
- Make small, focused changes. Explain each change in one or two sentences.
- Do not run git commands (see section 3).
- If a rule is unclear or the data contradicts the dictionary, follow the data and note the conflict for the README.
- Ask the user before deleting files or changing business rules.