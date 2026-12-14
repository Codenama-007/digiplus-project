"""Basic overview of the KPI data. Writes PNGs to outputs/. Streams the CSV, never loads it whole."""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

OUT = Path("outputs")
IMG = OUT / "images"
IMG.mkdir(parents=True, exist_ok=True)
CELL = "MH7812-3"  # site MH7812 has a maintenance window, so this cell is interesting

vendor_of = pd.read_csv("data/cells.csv").set_index("cell_id")["vendor"].to_dict()

prb = {"ALPHA": [], "BRAVO": [], "CHARLIE": []}
present, down, cellrows = [], [], []

for chunk in pd.read_csv("data/kpi_5min.csv", chunksize=50_000):
    chunk["vendor"] = chunk["cell_id"].map(vendor_of)
    for v, g in chunk.groupby("vendor"):
        prb[v].append(g["prb_util"].dropna().to_numpy())
    present.append(chunk[["cell_id", "ts"]])
    down.append(chunk.loc[chunk["avail_sec"] == 0].groupby("ts").size())
    cellrows.append(chunk.loc[chunk["cell_id"] == CELL,
                            ["cell_id", "ts", "ingest_seq", "dl_bytes_total"]])

# 1. PRB scale per vendor: CHARLIE lands in 0..1, ALPHA and BRAVO in 0..100.
#    Right panel zooms 0..2 because CHARLIE is invisible at the full scale.
fig, (ax, axz) = plt.subplots(1, 2, figsize=(11, 4))
for v, parts in prb.items():
    full = np.concatenate(parts)
    ax.hist(full, bins=60, alpha=0.5, label=v)
    axz.hist(full[full <= 2], bins=60, alpha=0.5)  # clip, else the 0..100 tail piles up at the edge
ax.set(xlabel="prb_util (raw)", ylabel="rows", title="Raw PRB by vendor")
axz.set(xlabel="prb_util (raw), values <= 2 only", title="Zoom 0..2")
ax.legend()
fig.tight_layout()
fig.savefig(IMG / "prb_by_vendor.png")
plt.close(fig)

# 2. Row presence: dark gaps are missing rows; cells that stop are decommissioned.
grid = pd.concat(present).drop_duplicates().assign(v=1).pivot_table(
    index="cell_id", columns="ts", values="v", fill_value=0)
arr = grid.to_numpy()
fig, ax = plt.subplots(figsize=(12, 6))
ax.imshow(arr, aspect="auto", interpolation="nearest", cmap="Greys")
ax.set(xlabel=f"interval (0..{arr.shape[1] - 1})", ylabel="cell index",
       title=f"Row presence: {int(arr.size - arr.sum())} missing cell-intervals")
fig.tight_layout()
fig.savefig(IMG / "presence_grid.png")
plt.close(fig)

# 3. Down over time: only avail_sec == 0 counts (R4). Missing rows never count.
down = pd.concat(down).groupby(level=0).sum().sort_index()
x = ((pd.to_datetime(down.index) - pd.Timestamp("2026-12-07T00:00:00Z"))
     / pd.Timedelta(minutes=5)).astype(int)  # interval number, so gaps keep their true position
fig, ax = plt.subplots(figsize=(12, 3))
ax.plot(x, down.to_numpy(), marker=".", lw=0.8)
ax.set(xlim=(0, 576), xlabel="interval (0..575)", ylabel="cells down",
       title=f"Down cells per interval (total {int(down.sum())})")
fig.tight_layout()
fig.savefig(IMG / "down_per_interval.png")
plt.close(fig)

# 4. R3 traffic for one cell: this - previous; a fall in the counter is a restart, so volume = this.
one = (pd.concat(cellrows)
         .sort_values("ingest_seq").drop_duplicates(["cell_id", "ts"], keep="last")  # R1
         .sort_values("ts"))
prev = one["dl_bytes_total"].shift(1)
gb = np.where(one["dl_bytes_total"] >= prev,
              one["dl_bytes_total"] - prev,
              one["dl_bytes_total"]) / 1e9
gb[0] = 0.0
fig, ax = plt.subplots(figsize=(12, 3))
ax.plot(range(len(gb)), gb)
ax.set(xlabel="interval", ylabel="GB per 5 min", title=f"Traffic: {CELL} (R3 applied)")
fig.tight_layout()
fig.savefig(IMG / "traffic_sample.png")
plt.close(fig)

print("restarts:", int((one["dl_bytes_total"] < prev).sum()))
print("wrote", *(p.name for p in sorted(IMG.glob("*.png"))))
