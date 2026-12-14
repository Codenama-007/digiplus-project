"""Streamlit UI. Reads outputs/ only, contains no pipeline logic."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

OUT = Path("outputs")
CSV, JSONF = OUT / "csv", OUT / "json"
T0 = pd.Timestamp("2026-12-07T00:00:00")  # UTC, matches the pipeline


def main() -> None:
    answers = json.loads((JSONF / "answers.json").read_text())
    st.title("NOC Console")
    st.caption(f"48 h feed, 5-minute intervals. handover_ref: {answers['handover_ref']}")

    for col, key in zip(st.columns(5), ["A1", "A2", "A3", "A4", "A5"]):
        col.metric(key, answers[key])

    inc = pd.read_csv(CSV / "incidents.csv")
    sleepy = pd.read_csv(CSV / "sleeping.csv")
    windows = pd.read_csv(CSV / "windows.csv", parse_dates=["start", "end"])
    timeline = pd.read_csv(CSV / "cells_timeline.csv", index_col=0)
    timeline.columns = timeline.columns.astype(int)

    tab_inc, tab_map, tab_sleep = st.tabs(["Incidents", "Cell map", "Sleeping suspects"])

    with tab_inc:
        choice = st.radio("Show", ["All", "Unplanned only", "Planned only"], horizontal=True)
        table = {"All": inc,
                 "Unplanned only": inc[~inc["planned"]],
                 "Planned only": inc[inc["planned"]]}[choice]
        st.dataframe(table[["site_id", "cell_id", "start_utc", "end_utc", "intervals", "planned"]],
                     width='stretch', hide_index=True)
        st.caption(f"{len(inc)} incidents, {int(inc['planned'].sum())} planned, "
                   f"{int((~inc['planned']).sum())} unplanned")

    with tab_map:
        site = st.selectbox("Site", ["all"] + sorted(inc["site_id"].unique()))
        view = timeline if site == "all" else timeline[timeline.index.str.startswith(site + "-")]
        # 0 = down (red), positive = up, empty = missing or decommissioned (grey).
        z = np.where(view.isna().to_numpy(), -1.0, (view.fillna(0).to_numpy() == 0).astype(float))
        fig = go.Figure(go.Heatmap(
            z=z, x=view.columns, y=view.index, zmin=-1, zmax=1,
            colorscale=[[0, "#cfcfcf"], [0.5, "#2f6f8f"], [1, "#d62728"]], showscale=False))
        for w in windows.itertuples():  # approved window, shaded
            lo = (w.start - T0).total_seconds() // 300
            hi = (w.end - T0).total_seconds() // 300
            fig.add_vrect(x0=lo, x1=hi, fillcolor="#ffcc00", opacity=0.2, line_width=0,
                          annotation_text=w.ticket, annotation_position="top left")
        fig.update_layout(height=420, margin=dict(l=0, r=0, t=20, b=0),
                          xaxis_title="interval (5 min, 0 = 2026-12-07 00:00 UTC)", yaxis_title="cell")
        st.plotly_chart(fig, width='stretch')
        st.caption("red = avail_sec 0 (down), blue = up, grey = missing row or decommissioned, "
                   "yellow = maintenance window")

    with tab_sleep:
        st.dataframe(sleepy, width='stretch', hide_index=True)
        st.caption("Flagged only when the cell is up all hour but below 5% of its day-1 baseline "
                   "for that hour, at least 2 hours in a row, outside its maintenance windows.")
