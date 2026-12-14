"""Step 1: stream the feed, apply R2 then R1, emit one tidy frame (single source of truth)."""

import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

DATA, OUT = Path("data"), Path("outputs")
CHUNK = 50_000
T0 = pd.Timestamp("2026-12-07T00:00:00")  # UTC, naive on purpose
LAG_LIMIT_MIN = 120
COLS = ["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "avail_sec"]
TIDY = OUT / "readings.parquet"


def _finish(frame: pd.DataFrame) -> pd.DataFrame:
    """R1 on one worker's share: one reading per (cell_id, ts), highest ingest_seq wins."""
    return (frame.sort_values(["cell_id", "ts", "ingest_seq"])
                 .drop_duplicates(["cell_id", "ts"], keep="last"))


def _late(path: str) -> pd.DataFrame:
    """Late rows skip R2 only: R1 still applies and their higher ingest_seq wins."""
    frames = []
    for chunk in pd.read_csv(path, chunksize=CHUNK, usecols=COLS):
        frames.append(chunk.assign(ts=pd.to_datetime(chunk["ts"], format="%Y-%m-%dT%H:%M:%SZ"),
                                   lag_min=np.nan))
    return pd.concat(frames, ignore_index=True)


def load(workers: int = 1, late_path: str | None = None) -> pd.DataFrame:
    """Stream kpi_5min.csv, drop late rows (R2), dedupe (R1), return one tidy frame."""
    # shortcut: the reader holds all clean rows in memory (~272k x 9 short columns, tens of MB).
    # R2 needs the global running max in file order, so the reader stays serial. Upgrade to
    # per-cell partitions on disk if the feed grows past a few million rows.
    parts: list[list[pd.DataFrame]] = [[] for _ in range(workers)]
    prev_max = 0

    for chunk in pd.read_csv(DATA / "kpi_5min.csv", chunksize=CHUNK, usecols=COLS):
        ts = pd.to_datetime(chunk["ts"], format="%Y-%m-%dT%H:%M:%SZ")  # naive UTC
        # pandas 3 keeps microsecond resolution, so force ns before doing arithmetic.
        ns = ts.to_numpy().astype("datetime64[ns]").astype("int64")
        # R2: lag = global running max ts in FILE ORDER minus this row's ts.
        runmax = np.maximum.accumulate(np.maximum(ns, prev_max))
        prev_max = int(runmax[-1])
        chunk = chunk.assign(ts=ts, lag_min=(runmax - ns) / 6e10)  # 1 min = 6e10 ns
        chunk = chunk[chunk["lag_min"] <= LAG_LIMIT_MIN]
        if chunk.empty:
            continue
        if workers == 1:
            parts[0].append(chunk)
            continue
        # Stable bucket per cell. Python's hash() is salted per process, zlib.crc32 is not.
        bucket = np.fromiter((zlib.crc32(c.encode()) % workers for c in chunk["cell_id"]),
                             dtype=int, count=len(chunk))
        for i in range(workers):
            share = chunk[bucket == i]
            if not share.empty:
                parts[i].append(share)

    frames = [pd.concat(p, ignore_index=True) for p in parts]
    if workers == 1:
        df = _finish(frames[0])
    else:
        with ProcessPoolExecutor(workers) as pool:
            df = pd.concat(pool.map(_finish, frames), ignore_index=True)

    # A late file skips the R2 test only. The running max above never saw these rows, so R2 for
    # the main feed is unchanged. R1 re-runs on the merge and the higher ingest_seq wins.
    if late_path:
        df = _finish(pd.concat([df, _late(late_path)], ignore_index=True))

    meta = pd.read_csv(DATA / "cells.csv").set_index("cell_id")[["site_id", "vendor"]]
    df = df.join(meta, on="cell_id")
    df["interval"] = ((df["ts"] - T0).dt.total_seconds() // 300).astype(int)
    return (df[["interval", "ts", "cell_id", "site_id", "vendor",
                "dl_bytes_total", "prb_util", "avail_sec", "lag_min"]]
            .sort_values(["interval", "cell_id"]).reset_index(drop=True))


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    df = load()
    df.to_parquet(TIDY, index=False)
    print(f"clean readings (R2 then R1): {len(df)}")
    print(f"max lag {df.lag_min.max():.0f} min, dropped by R2: {(df.lag_min > LAG_LIMIT_MIN).sum()}")
    assert len(df) == 272_795, f"expected 272,795 clean readings, got {len(df)}"
    print(f"wrote {TIDY}")
