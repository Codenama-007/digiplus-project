"""NOC console UI. Reads outputs/ only, contains no pipeline logic."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

OUT = Path("outputs")
T0 = pd.Timestamp("2026-12-07T00:00:00")  # UTC, matches the pipeline
FILES = ["answers.json", "incidents.csv", "cells_timeline.csv", "cell_meta.csv",
         "windows.csv", "sleeping_suspects.csv", "bench.json"]
STATES = {"missing": 0, "up": 1, "down": 2, "decommissioned": 3}
STATE_NAMES = np.array(["missing", "up", "down", "decommissioned"])
STATE_COLOURS = {0: "#6e7681", 1: "#1f6feb", 2: "#f85149", 3: "#21262d"}
MAX_CELLS = 120

CSS = """
<style>
.block-container {max-width: 1480px; padding-top: 1.6rem;}
[data-testid="stMetric"] {background: #161b22; border: 1px solid #30363d;
  border-radius: 12px; padding: 12px 14px;}
[data-testid="stMetricValue"] {white-space: nowrap; overflow: visible; font-size: 1.45rem;}
[data-testid="stMetricLabel"] {color: #8b949e;}
.chip {display: inline-block; padding: 2px 10px; margin-right: 8px; border-radius: 10px;
  font-size: 0.8rem; border: 1px solid #30363d;}
</style>
"""


def read_json(name: str):
    path = OUT / name
    return json.loads(path.read_text()) if path.exists() else None


def read_csv(name: str):
    path = OUT / name
    if not path.exists():
        return None
    return pd.read_csv(path, dtype={"decommissioned_at": "string"}) if name == "cell_meta.csv" else pd.read_csv(path)


def need(obj, name: str, step: str) -> bool:
    """A missing file shows a warning naming it and its producer; the app never crashes."""
    if obj is None:
        st.warning(f"`{name}` is missing from outputs/. Create it with: `venv\\Scripts\\python.exe -m {step}`")
        return False
    return True


@st.cache_data
def load_timeline():
    """Pivot once: state codes, cell index, timestamps, and the maintenance overlay."""
    wide = pd.read_csv(OUT / "cells_timeline.csv")
    meta = pd.read_csv(OUT / "cell_meta.csv")
    stamps = pd.to_datetime(wide.columns[1:], utc=True).tz_localize(None)
    cells = wide["cell_id"].to_numpy()
    states = wide.iloc[:, 1:].apply(lambda s: s.map(STATES)).to_numpy(dtype=np.int8)
    meta = meta.set_index("cell_id").reindex(cells).reset_index()

    overlay = np.zeros(states.shape, dtype=bool)
    tickets = np.full(states.shape, "", dtype=object)
    windows = pd.read_csv(OUT / "windows.csv", parse_dates=["start_utc", "end_utc"])
    axis = stamps.to_numpy()
    for w in windows.itertuples():
        rows = meta["site_id"].eq(w.site_id).to_numpy()
        lo, hi = np.searchsorted(axis, [w.start_utc.to_datetime64(), w.end_utc.to_datetime64()])
        if rows.any() and hi > lo:
            overlay[np.ix_(rows, np.arange(lo, hi))] = True
            tickets[np.ix_(rows, np.arange(lo, hi))] = w.ticket
    return states, cells, stamps, overlay, tickets, windows, meta


def plotly_theme(fig, height=None):
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=10, r=10, t=30, b=10))
    if height:
        fig.update_layout(height=height)
    return fig


def kpi_row(answers, suspects):
    with st.container(border=True):
        cols = st.columns(5)
        cols[0].metric("Clean readings", f"{answers['A1']:,}",
                       help="Readings after de-duplication (R1). Missing rows are not outages (R4).")
        cols[1].metric("Total data volume", f"{answers['A2']:,.1f} GB",
                       help="Downlink volume from the running counters (R3). 1 GB = 1e9 bytes.")
        cols[2].metric("Unplanned incidents", f"{answers['A3']}",
                       help="2+ down intervals in a row, outside an approved window; overlapping "
                            "outages on one site count once (R4 to R6).")
        cols[3].metric("Mean PRB utilisation", f"{answers['A4']:.2f} %",
                       help="Mean over clean readings. CHARLIE is scaled from ratio to percent (R7).")
        if suspects is not None and not suspects.empty:
            top = suspects.sort_values(["silent_hours", "baseline_gb"], ascending=False).iloc[0]
            cols[4].metric("Top suspect cell", top["cell_id"],
                           help="Available all day, no traffic in a normally busy window.")
            cols[4].caption(f"{int(top['silent_hours'])} h silent")
        else:
            cols[4].metric("Top suspect cell", answers.get("A5", "none").split(",")[0],
                           help="Available all day, no traffic in a normally busy window.")
    if "A6" in answers or "A7" in answers:
        with st.container(border=True):
            c = st.columns(5)
            c[0].metric("Traffic after change (GB)", f"{answers.get('A6', 0):,.1f}",
                        help="A2 recomputed after the change request.")
            c[1].metric("Unplanned incidents after change", f"{answers.get('A7', 0)}",
                        help="A3 recomputed after the change request.")


def incidents_tab(inc, windows):
    if not need(inc, "incidents.csv", "pipeline.answers"):
        return
    inc = inc.assign(start_utc=pd.to_datetime(inc["start_utc"]), end_utc=pd.to_datetime(inc["end_utc"]))
    choice = st.radio("Show", ["All", "Unplanned only", "Planned only"], horizontal=True)
    view = {"All": inc, "Unplanned only": inc[inc["status"].eq("Unplanned")],
            "Planned only": inc[inc["status"].eq("Planned")]}[choice]

    with st.container(border=True):
        if view.empty:
            st.info("No incidents match this filter.")
        else:
            fig = px.timeline(view, x_start="start_utc", x_end="end_utc", y="site_id",
                              color="status", color_discrete_map={"Planned": "#d29922", "Unplanned": "#f85149"},
                              hover_data={"incident_id": True, "cells": True, "intervals": True,
                                          "start_utc": False, "end_utc": False})
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(plotly_theme(fig, min(800, 140 + 20 * view["site_id"].nunique())),
                            width="stretch")

    with st.container(border=True):
        table = view.sort_values("start_utc").copy()
        table["badge"] = np.where(table["status"].eq("Planned"), "🟠 Planned", "🔴 Unplanned")
        st.dataframe(
            table[["incident_id", "site_id", "cells", "start_utc", "end_utc", "intervals", "badge"]],
            width="stretch", hide_index=True,
            column_config={
                "incident_id": st.column_config.TextColumn("Incident"),
                "site_id": st.column_config.TextColumn("Site"),
                "cells": st.column_config.TextColumn("Cells"),
                "start_utc": st.column_config.DatetimeColumn("Start (UTC)", format="YYYY-MM-DD HH:mm"),
                "end_utc": st.column_config.DatetimeColumn("End (UTC)", format="YYYY-MM-DD HH:mm"),
                "intervals": st.column_config.ProgressColumn(
                    "Duration", min_value=0, max_value=int(inc["intervals"].max()), format="%d × 5 min"),
                "badge": st.column_config.TextColumn("Status"),
            })


def sleeping_tab(suspects, meta):
    if not need(suspects, "sleeping_suspects.csv", "pipeline.answers"):
        return
    if need(meta, "cell_meta.csv", "pipeline.answers"):
        dead = set(meta.loc[meta["status"].eq("decommissioned"), "cell_id"])
        suspects = suspects[~suspects["cell_id"].isin(dead)]  # never list a decommissioned cell
    if suspects.empty:
        st.info("No sleeping suspects in the file.")
        return

    form = st.radio("Chart", ["Dumbbell", "Grouped bars"], horizontal=True)
    order = suspects.sort_values("silent_hours", ascending=False)["cell_id"].tolist()
    with st.container(border=True):
        if form == "Dumbbell":
            xs, ys = [], []
            for r in suspects.itertuples():  # grey connector between the two readings
                xs += [r.baseline_gb, r.day2_gb, None]
                ys += [r.cell_id, r.cell_id, None]
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#6e7681", width=2),
                                     hoverinfo="skip", showlegend=False))
            fig.add_trace(go.Scatter(x=suspects["baseline_gb"], y=suspects["cell_id"], mode="markers",
                                     name="Day 1 baseline", marker=dict(color="#58a6ff", size=11)))
            fig.add_trace(go.Scatter(x=suspects["day2_gb"], y=suspects["cell_id"], mode="markers",
                                     name="Day 2", marker=dict(color="#f0883e", size=11)))
            fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(order)))
        else:
            long = suspects.melt(id_vars="cell_id", value_vars=["baseline_gb", "day2_gb"],
                                 var_name="series", value_name="gb")
            long["series"] = long["series"].map({"baseline_gb": "Day 1 baseline", "day2_gb": "Day 2"})
            fig = px.bar(long, x="gb", y="cell_id", color="series", barmode="group",
                         color_discrete_map={"Day 1 baseline": "#58a6ff", "Day 2": "#f0883e"})
            fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(order)))
        fig.update_layout(legend=dict(orientation="h", y=1.08, x=0))
        fig.update_xaxes(title_text="GB in the silent window (same hours)")
        fig.update_yaxes(title_text="")
        st.plotly_chart(plotly_theme(fig), width="stretch")

    with st.container(border=True):
        table = suspects.assign(
            severity=np.select([suspects["silent_hours"] >= 4, suspects["silent_hours"] == 3],
                               ["🔴 Severe", "🟠 Strong"], default="🟡 Watch"))
        st.dataframe(
            table[["cell_id", "site_id", "vendor", "cluster", "silent_from_utc", "silent_hours",
                   "baseline_gb", "day2_gb", "avail_pct", "severity"]],
            width="stretch", hide_index=True,
            column_config={
                "cell_id": st.column_config.TextColumn("Cell"),
                "site_id": st.column_config.TextColumn("Site"),
                "silent_hours": st.column_config.ProgressColumn(
                    "Consecutive silent hours", min_value=0, max_value=24, format="%d h"),
                "avail_pct": st.column_config.ProgressColumn(
                    "Availability", min_value=0, max_value=100, format="%.1f%%"),
                "baseline_gb": st.column_config.NumberColumn(format="%.2f"),
                "day2_gb": st.column_config.NumberColumn(format="%.2f"),
                "silent_from_utc": st.column_config.TextColumn("Starts (UTC)"),
                "severity": st.column_config.TextColumn("Severity"),
            })


def cell_map_tab(suspects, meta):
    loaded = load_timeline()
    states, cells, stamps, overlay, tickets, windows, meta_row = loaded
    per_cell_site = meta_row["site_id"].to_numpy()

    row1 = st.columns([2, 2, 1])
    site = row1[0].selectbox("Site", ["All sites"] + sorted(pd.unique(per_cell_site)))
    status = row1[1].selectbox("Status filter", ["Anomalies or outages", "Outages only",
                                                 "Sleeping suspects only", "All cells"])
    show_maint = row1[2].toggle("Show maintenance windows", value=True)

    suspect_ids = set(suspects["cell_id"]) if suspects is not None else set()
    has_down = (states == STATES["down"]).any(axis=1)
    keep = np.ones(len(cells), dtype=bool) if site == "All sites" else (per_cell_site == site)
    if status == "Anomalies or outages":
        keep &= has_down | np.isin(cells, list(suspect_ids))
    elif status == "Outages only":
        keep &= has_down
    elif status == "Sleeping suspects only":
        keep &= np.isin(cells, list(suspect_ids))
    rows = np.flatnonzero(keep)

    if rows.size == 0:
        st.info("No cells match these filters.")
        return
    if rows.size > MAX_CELLS:
        st.warning(f"{rows.size} cells match. Showing the first {MAX_CELLS}. Choose a site to narrow it down.")
        rows = rows[:MAX_CELLS]

    view = states[rows]
    cols = st.columns(4)
    cols[0].metric("Cells shown", f"{rows.size}")
    cols[1].metric("Cells with outages", f"{int((view == STATES['down']).any(axis=1).sum())}")
    cols[2].metric("Down intervals", f"{int((view == STATES['down']).sum())}")
    cols[3].metric("Missing rows", f"{int((view == STATES['missing']).sum())}")

    st.markdown("".join(
        f'<span class="chip" style="background:{STATE_COLOURS[k]}22;border-color:{STATE_COLOURS[k]}">'
        f'{STATE_NAMES[k]}</span>' for k in range(4)), unsafe_allow_html=True)

    y = np.arange(rows.size)
    labels = cells[rows]
    step = max(1, rows.size // 40)
    fig = go.Figure(go.Heatmap(
        z=view, x=stamps, y=y, zmin=-0.5, zmax=3.5,
        colorscale=[[0, STATE_COLOURS[0]], [0.25, STATE_COLOURS[0]],
                    [0.25, STATE_COLOURS[1]], [0.5, STATE_COLOURS[1]],
                    [0.5, STATE_COLOURS[2]], [0.75, STATE_COLOURS[2]],
                    [0.75, STATE_COLOURS[3]], [1, STATE_COLOURS[3]]],
        text=STATE_NAMES[view],
        customdata=np.where(overlay[rows], tickets[rows], ""),
        hovertemplate="%{y}<br>%{x|%d %b %H:%M} UTC<br>state: %{text}"
                      "<br>ticket: %{customdata}<extra></extra>",
        showscale=False))
    fig.update_yaxes(tickmode="array", tickvals=y[::step], ticktext=labels[::step], title="")

    if show_maint:
        x0, x1 = stamps[0], stamps[-1]
        for w in windows.itertuples():
            win_rows = np.flatnonzero(per_cell_site[rows] == w.site_id)
            if not win_rows.size:
                continue
            fig.add_shape(type="rect", layer="above", x0=max(w.start_utc, x0), x1=min(w.end_utc, x1),
                          y0=win_rows.min() - 0.5, y1=win_rows.max() + 0.5,
                          fillcolor="rgba(210,153,34,0.28)", line_width=0)
            fig.add_trace(go.Scatter(
                x=[w.start_utc], y=[win_rows.mean()], mode="markers",
                marker=dict(size=1, opacity=0), showlegend=False,
                hovertemplate=f"{w.ticket} · {w.activity}<br>{w.site_id}<br>"
                              f"{w.start_utc:%d %b %H:%M} to {w.end_utc:%d %b %H:%M} UTC<extra></extra>"))

    fig.update_xaxes(tickformat="%d %b %H:%M", title="")
    fig.update_layout(height=min(760, 120 + 14 * rows.size))
    st.plotly_chart(plotly_theme(fig), width="stretch")


def main() -> None:
    st.set_page_config(page_title="NOC Console", page_icon="📡", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)

    answers = read_json("answers.json")
    inc = read_csv("incidents.csv")
    suspects = read_csv("sleeping_suspects.csv")
    meta = read_csv("cell_meta.csv")
    windows = read_csv("windows.csv")

    with st.sidebar:
        st.title("NOC Console")
        for name in FILES:
            st.write(("✅ " if (OUT / name).exists() else "❌ ") + name)
        st.caption(f"handover_ref: {answers['handover_ref'] if answers else 'answers.json missing'}")
        if st.button("Reload data", width="stretch"):
            st.cache_data.clear()
            st.rerun()

    if not need(answers, "answers.json", "pipeline.answers"):
        return

    kpi_row(answers, suspects)

    tab_inc, tab_sleep, tab_map = st.tabs(["Incidents", "Sleeping suspects", "Cell map"])
    with tab_inc:
        incidents_tab(inc, windows)
    with tab_sleep:
        sleeping_tab(suspects, meta)
    with tab_map:
        if need(suspects, "sleeping_suspects.csv", "pipeline.answers") and \
           need(meta, "cell_meta.csv", "pipeline.answers"):
            cell_map_tab(suspects, meta)
