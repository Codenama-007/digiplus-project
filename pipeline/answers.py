"""Step 3: answers A1 to A7. Calls ingest (R2, R1) and rules (R3 to R7), writes outputs/."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import ingest, rules

DATA, OUT = Path("data"), Path("outputs")
T0 = ingest.T0
HANDOVER_REF = "NOC-3393"
DAY, HOUR = 288, 12  # intervals per day, per hour
SLEEP_FRACTION = 0.05  # a day-2 hour below 5% of baseline is "near zero"
BUSY_FRACTION = 0.30  # an hour is busy when its baseline is >= 30% of the cell's best hour
CLUSTER_GUARD = 0.50  # skip an hour when over half the cluster went quiet at the same time
CHANGE = {"late_file": "data/kpi_late.csv", "late_bypass_r2": True, "min_down_intervals": 3}


def sleeping_suspects(df: pd.DataFrame, cells: pd.DataFrame, win: pd.DataFrame):
    """A5. Flag a cell only when it is up but near-silent at a time it is normally busy."""
    d = df.copy()
    d["day"] = d["interval"] // DAY
    d["hour"] = d["interval"] % DAY // HOUR

    # An interval inside an approved window for the cell's site is not evidence of anything.
    d["in_window"] = False
    for w in win.itertuples():
        lo = int((w.start - T0).total_seconds() // 300)
        hi = int((w.end - T0).total_seconds() // 300)
        d.loc[d["site_id"].eq(w.site_id) & d["interval"].between(lo, hi), "in_window"] = True
    d = d[~d["in_window"]]

    # Eligible: active cells with avail_sec > 0 for at least 90% of their intervals.
    avail_pct = d.groupby("cell_id")["avail_sec"].apply(lambda s: (s > 0).mean())
    eligible = avail_pct[avail_pct >= 0.90].index.intersection(
        cells.loc[cells["status"].eq("active"), "cell_id"])
    d = d[d["cell_id"].isin(eligible)]

    base = (d[d["day"] == 0].groupby(["cell_id", "hour"])["gb"].median()
            .rename("baseline").reset_index())
    base["busy_floor"] = base.groupby("cell_id")["baseline"].transform("max") * BUSY_FRACTION
    day2 = (d[d["day"] == 1].groupby(["cell_id", "hour"])
            .agg(gb=("gb", "median"), avail=("avail_sec", "min"), n=("avail_sec", "size"))
            .reset_index())

    m = day2.merge(base, on=["cell_id", "hour"]).join(
        cells.set_index("cell_id")[["site_id", "cluster", "vendor"]], on="cell_id")
    m = m[(m["n"] == HOUR) & (m["avail"] == 300)]  # up for the whole hour
    m["silent"] = (m["baseline"] >= m["busy_floor"]) & (m["gb"] < SLEEP_FRACTION * m["baseline"])
    # Guard: a quiet hour shared by most of the cluster is a network event, not a sleeping cell.
    m = m[m["silent"] & (m.groupby(["cluster", "hour"])["silent"].transform("mean") <= CLUSTER_GUARD)]

    rows = []
    for cell, g in m.groupby("cell_id"):
        hours = sorted(g["hour"])
        runs, streak = [], [hours[0]]
        for h in hours[1:]:
            if h == streak[-1] + 1:
                streak.append(h)
            else:
                runs.append(streak)
                streak = [h]
        runs.append(streak)
        runs = [r for r in runs if len(r) >= 2]  # at least 2 consecutive silent hours
        if not runs:
            continue
        kept = g[g["hour"].isin({h for r in runs for h in r})]
        hours = sorted(kept["hour"])
        # Measure the same silent run at interval granularity: day 2, zero volume (R3), avail_sec 300,
        # outside maintenance windows. Take the longest contiguous stretch, in intervals x 5 minutes.
        cand = d[d["cell_id"].eq(cell) & d["day"].eq(1) & d["gb"].eq(0)
                 & d["avail_sec"].eq(300)]["interval"].to_numpy()
        breaks = np.flatnonzero(np.diff(cand) != 1) + 1
        longest = max((len(x) for x in np.split(cand, breaks)), default=0)
        rows.append({
            "cell_id": cell,
            "site_id": kept["site_id"].iloc[0],
            "vendor": kept["vendor"].iloc[0],
            "cluster": kept["cluster"].iloc[0],
            "silent_hours": int(len(hours)),
            "silent_minutes": int(longest * 5),
            "silent_from_utc": f"{hours[0]:02d}:00",
            "baseline_gb": round(float(kept["baseline"].median()), 3),
            "day2_gb": round(float(kept["gb"].median()), 3),
            "avail_pct": round(float(avail_pct[cell]) * 100, 2),
        })
    return pd.DataFrame(rows, columns=["cell_id", "site_id", "vendor", "cluster", "silent_hours",
                                       "silent_minutes", "silent_from_utc", "baseline_gb",
                                       "day2_gb", "avail_pct"])


def solve(change: dict | None = None) -> dict:
    """A1 to A7. The baseline run always writes; a change run only supplies A6 and A7.

    Change keys, applied before traffic and incidents are recomputed:
      {"late_file": path, "late_bypass_r2": True}   late rows skip R2, R1 still applies
      {"min_down_intervals": 3}                     R5 length, default 2
      {"drop_cells": ["MH1234-1", ...]}             cell stops reporting
      {"add_windows": [{"ticket", "site_id", "start", "end"}]}   extra approved window (UTC)
    A6 and A7 are recomputed, never typed in, and never overwrite A1 to A5.
    """
    answers = _run(None)
    if change:
        alt = _run(change)
        answers = {**answers, "A6": alt["A2"], "A7": alt["A3"]}
        _write_answers(answers)
    return answers


def _write_answers(answers: dict) -> None:
    with open(OUT / "answers.json", "w") as f:
        json.dump({**answers, "handover_ref": HANDOVER_REF}, f, indent=2)


def _run(change: dict | None) -> dict:
    """One full pass of the rules. A change run returns answers only and writes no files."""
    OUT.mkdir(exist_ok=True)
    change = change or {}
    late = change.get("late_file") if change.get("late_bypass_r2") else None
    df = ingest.load(late_path=late)
    cells = pd.read_csv(DATA / "cells.csv")
    win = rules.windows_utc(pd.read_csv(DATA / "maintenance.csv"))
    if not change:  # the self-check pins the baseline; the change run moves it on purpose
        rules.self_check(df, cells, win)

    # R6: rows at or after decommissioned_at are expected silence, so they never form an incident.
    dead = cells.loc[cells["decommissioned_at"].notna(), ["cell_id", "decommissioned_at"]].copy()
    dead["dead_interval"] = ((pd.to_datetime(dead["decommissioned_at"], utc=True)
                              .dt.tz_localize(None) - T0)
                             .dt.total_seconds() // 300).astype(int)
    dead_at = dict(zip(dead["cell_id"], dead["dead_interval"]))
    df = df.merge(dead[["cell_id", "dead_interval"]], on="cell_id", how="left")
    df = df[df["dead_interval"].isna() | (df["interval"] < df["dead_interval"])].drop(columns="dead_interval")

    change = change or {}
    df = df[~df["cell_id"].isin(change.get("drop_cells", []))]

    # R3 per cell, in time order. After a late merge this is the merged series, so a gap fill
    # changes the "previous reading" of the next interval exactly as it should.
    df = df.sort_values(["cell_id", "interval"]).reset_index(drop=True)
    df["gb"] = rules.traffic_volume(df)

    # R4 + R5 + R6.
    inc = rules.merge_site_incidents(
        rules.incident_runs(df, min_len=change.get("min_down_intervals", 2)))
    win_all = pd.concat([win, pd.DataFrame(change.get("add_windows", []))], ignore_index=True)
    inc["planned"] = rules.is_planned(inc, win_all, T0)
    inc["start_utc"] = T0 + pd.to_timedelta(inc["start"] * 5, unit="m")
    inc["end_utc"] = T0 + pd.to_timedelta((inc["end"] + 1) * 5, unit="m")
    inc = inc.sort_values(["site_id", "start_utc"]).reset_index(drop=True)
    inc["incident_id"] = [f"INC-{i:03d}" for i in range(1, len(inc) + 1)]
    inc["cells"] = inc["cell_id"].str.replace("|", ";", regex=False)
    inc["status"] = np.where(inc["planned"], "Planned", "Unplanned")

    sleepy = sleeping_suspects(df, cells, win)
    answers = {
        "A1": int(len(df)),
        "A2": round(float(df["gb"].sum()), 2),
        "A3": int((~inc["planned"]).sum()),
        "A4": rules.prb_mean(df),
        "A5": ",".join(sorted(sleepy["cell_id"])),
    }
    if change:  # A6 and A7 are the same questions asked again after the change
        answers["A6"] = answers["A2"]
        answers["A7"] = answers["A3"]
        return answers  # the change run writes nothing; solve() keeps A1 to A5 from the baseline

    # Files the console reads, all directly in outputs/.
    inc[["incident_id", "site_id", "cells", "start_utc", "end_utc",
         "intervals", "planned", "status"]].to_csv(OUT / "incidents.csv", index=False)
    (win_all.rename(columns={"start": "start_utc", "end": "end_utc"})
            .reindex(columns=["ticket", "site_id", "activity", "start_utc", "end_utc"])
            .to_csv(OUT / "windows.csv", index=False))
    cells.reindex(columns=["cell_id", "site_id", "cluster", "vendor", "status",
                           "decommissioned_at"]).to_csv(OUT / "cell_meta.csv", index=False)
    sleepy.to_csv(OUT / "sleeping_suspects.csv", index=False)
    write_timeline(df, cells, dead_at)
    _write_answers(answers)
    return answers


def write_timeline(df: pd.DataFrame, cells: pd.DataFrame, dead_at: dict) -> None:
    """Cell x interval state, text values: up, down, missing, decommissioned."""
    tl = df.pivot(index="cell_id", columns="interval", values="avail_sec").reindex(cells["cell_id"])
    tl.columns = tl.columns.astype(int)
    values = tl.to_numpy()
    out = pd.DataFrame(np.select([values > 0, values == 0], ["up", "down"], default="missing"),
                       index=tl.index, columns=tl.columns)
    for cell, dead_interval in dead_at.items():  # silence after decommissioned_at is expected
        out.loc[cell, [i for i in out.columns if i >= dead_interval]] = "decommissioned"
    out.columns = [f"{(T0 + pd.Timedelta(minutes=5 * i)):%Y-%m-%dT%H:%M:%SZ}" for i in out.columns]
    out.reset_index().to_csv(OUT / "cells_timeline.csv", index=False)


if __name__ == "__main__":
    for k, v in solve(CHANGE).items():
        print(f"{k}: {v}")
    print(f"wrote {OUT}/answers.json, incidents.csv, windows.csv, cell_meta.csv, "
          f"cells_timeline.csv, sleeping_suspects.csv")
