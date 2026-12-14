"""Rules R3 to R7 as pure functions. No file I/O, no Streamlit."""

import numpy as np
import pandas as pd

GB = 1_000_000_000
IST_OFFSET = pd.Timedelta(hours=5, minutes=30)  # IST = UTC+05:30
INTERVAL = pd.Timedelta(minutes=5)


def traffic_volume(df: pd.DataFrame) -> pd.Series:
    """R3: volume = this - previous. A fall means a restart, so volume = this. First reading = 0.

    `df` must be sorted by cell_id then interval. A gap is fine: "previous" is the last
    reading that exists for that cell, not the previous interval.
    """
    prev = df.groupby("cell_id")["dl_bytes_total"].shift(1)
    vol = np.where(df["dl_bytes_total"] < prev, df["dl_bytes_total"], df["dl_bytes_total"] - prev)
    return pd.Series(vol / GB, index=df.index).fillna(0.0)


def down_flag(df: pd.DataFrame) -> pd.Series:
    """R4: down only when avail_sec == 0. Missing rows and partial values are not down."""
    return df["avail_sec"].eq(0)


def incident_runs(df: pd.DataFrame, min_len: int = 2) -> pd.DataFrame:
    """R5: 2 or more consecutive down intervals for one cell. Returns one row per run.

    `df` must be sorted by cell_id then interval.
    """
    down = df.loc[down_flag(df)]
    # A new run starts when the interval is not the previous one + 1 (or the cell changed).
    run = down.groupby("cell_id")["interval"].diff().ne(1).cumsum()
    inc = down.groupby(run).agg(
        site_id=("site_id", "first"),
        cell_id=("cell_id", "first"),
        start=("interval", "min"),
        end=("interval", "max"),
        intervals=("interval", "size"),
    )
    return inc[inc["intervals"] >= min_len].reset_index(drop=True)


def merge_site_incidents(inc: pd.DataFrame) -> pd.DataFrame:
    """R5: incidents on the same site that overlap in time become one incident."""
    out = []
    for site, g in inc.sort_values(["site_id", "start", "end"]).groupby("site_id", sort=True):
        cur = None
        for r in g.itertuples():
            if cur is not None and r.start <= cur["end"]:
                cur["end"] = max(cur["end"], r.end)
                cur["intervals"] += r.intervals
                cur["cells"].append(r.cell_id)
            else:
                cur = {"site_id": site, "start": r.start, "end": r.end,
                       "intervals": r.intervals, "cells": [r.cell_id]}
                out.append(cur)
    merged = pd.DataFrame(out)
    merged["cell_id"] = merged["cells"].str.join("|")
    return merged[["site_id", "cell_id", "start", "end", "intervals"]]


def windows_utc(maint: pd.DataFrame) -> pd.DataFrame:
    """Maintenance windows are IST in the file, UTC everywhere else. Subtract 5h30m."""
    return pd.DataFrame({
        "site_id": maint["site_id"],
        "activity": maint["activity"],
        "start": pd.to_datetime(maint["start_ist"]) - IST_OFFSET,
        "end": pd.to_datetime(maint["end_ist"]) - IST_OFFSET,
        "ticket": maint["ticket"],
    })


def is_planned(inc: pd.DataFrame, windows: pd.DataFrame, t0: pd.Timestamp) -> pd.Series:
    """R6: planned only if the whole incident sits inside an approved window for its site."""
    starts = t0 + pd.to_timedelta(inc["start"], unit="m") * 5
    ends = t0 + pd.to_timedelta(inc["end"] + 1, unit="m") * 5  # last interval covers 5 minutes
    planned = pd.Series(False, index=inc.index)
    for w in windows.itertuples():
        same_site = inc["site_id"].eq(w.site_id)
        planned |= same_site & (starts >= w.start) & (ends <= w.end)
    return planned


def prb_scaled(df: pd.DataFrame) -> pd.Series:
    """R7 prep: ALPHA and BRAVO already send percent. CHARLIE sends a ratio, so multiply by 100."""
    prb = df["prb_util"].astype("float64")
    prb[df["vendor"].eq("CHARLIE")] *= 100
    return prb


def prb_mean(df: pd.DataFrame) -> float:
    """R7: average non-empty values only, after the CHARLIE fix. Two decimals."""
    return round(float(prb_scaled(df).mean(skipna=True)), 2)


def self_check(df: pd.DataFrame, cells: pd.DataFrame, windows: pd.DataFrame) -> None:
    """Facts from the profiling run. If one of these fails, a rule changed behaviour."""
    assert len(df) == 272_795, f"clean readings: {len(df)} != 272,795"
    assert 480 * 576 - len(df) == 3_685, "missing cell-intervals must be 3,685"
    assert int(down_flag(df).sum()) == 382, f"down rows: {int(down_flag(df).sum())} != 382"
    assert len(windows) == 9, f"maintenance windows: {len(windows)} != 9"
    assert int(cells["status"].ne("active").sum()) == 7, "decommissioned cells must be 7"
    print("self-check ok: 272,795 readings, 3,685 missing, 382 down, 9 windows, 7 decommissioned")
