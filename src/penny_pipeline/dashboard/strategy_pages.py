"""Strategy performance dashboard pages — 3-strategy live monitoring."""

from __future__ import annotations

from datetime import date, timedelta

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.orm import Session

from penny_pipeline.dashboard.strategy_queries import (
    STRATEGY_COLORS,
    get_latest_strategy_snapshots,
    get_portfolio_combined_metrics,
    get_recent_strategy_trades,
    get_strategy_drawdown_series,
    get_strategy_snapshots_range,
    get_trade_summary_by_strategy,
)
from penny_pipeline.db.models import TradingStrategy

KILL_SWITCH_THRESHOLDS = {
    "daily": -3.0,
    "weekly": -5.0,
    "portfolio": -15.0,
}


def page_strategy_performance(get_session) -> None:
    st.header("Strategy Performance Overview")
    st.caption("Per-strategy P&L, Sharpe, drawdown, win rate")

    view = st.radio("Time view", ["Daily", "Weekly", "Monthly"], horizontal=True)
    days_map = {"Daily": 1, "Weekly": 7, "Monthly": 30}
    lookback_days = days_map[view]

    session: Session = get_session()
    try:
        latest = get_latest_strategy_snapshots(session)
        since = date.today() - timedelta(days=max(lookback_days * 30, 90))
        history = get_strategy_snapshots_range(session, since=since)
    finally:
        session.close()

    if latest.empty:
        st.info("No strategy snapshots recorded yet. Deploy strategies to see performance data.")
        return

    cols = st.columns(len(latest))
    for i, (_, row) in enumerate(latest.iterrows()):
        with cols[i]:
            color = STRATEGY_COLORS.get(row["strategy"], "#888")
            st.markdown(
                f"<h4 style='color:{color}'>{row['strategy']}</h4>",
                unsafe_allow_html=True,
            )
            st.metric("Cumulative P&L", f"${row['cumulative_pnl']:,.2f}")
            st.metric("Daily P&L", f"${row['daily_pnl']:,.2f}")
            sharpe_display = f"{row['sharpe_ratio']:.2f}" if row["sharpe_ratio"] else "N/A"
            st.metric("Sharpe Ratio", sharpe_display)
            st.metric("Win Rate", f"{row['win_rate']:.1f}%")
            st.metric("Max Drawdown", f"{row['max_drawdown_pct']:.2f}%")
            st.metric("Trades", row["trade_count"])

    st.divider()
    st.subheader("Cumulative P&L Over Time")
    if not history.empty:
        fig = px.line(
            history,
            x="snapshot_date",
            y="cumulative_pnl",
            color="strategy",
            color_discrete_map=STRATEGY_COLORS,
            labels={
                "cumulative_pnl": "Cumulative P&L ($)",
                "snapshot_date": "Date",
                "strategy": "Strategy",
            },
        )
        fig.update_layout(height=400, hovermode="x unified")
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Daily P&L")
    if not history.empty:
        fig = px.bar(
            history,
            x="snapshot_date",
            y="daily_pnl",
            color="strategy",
            barmode="group",
            color_discrete_map=STRATEGY_COLORS,
            labels={
                "daily_pnl": "Daily P&L ($)",
                "snapshot_date": "Date",
                "strategy": "Strategy",
            },
        )
        fig.update_layout(height=350)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Sharpe Ratio Trend")
    sharpe_data = history.dropna(subset=["sharpe_ratio"]) if not history.empty else history
    if not sharpe_data.empty:
        fig = px.line(
            sharpe_data,
            x="snapshot_date",
            y="sharpe_ratio",
            color="strategy",
            color_discrete_map=STRATEGY_COLORS,
            labels={
                "sharpe_ratio": "Sharpe Ratio",
                "snapshot_date": "Date",
                "strategy": "Strategy",
            },
        )
        fig.add_hline(y=1.0, line_dash="dash", line_color="gray", annotation_text="Target: 1.0")
        fig.update_layout(height=350, hovermode="x unified")
        st.plotly_chart(fig, use_container_width=True)


def page_portfolio_metrics(get_session) -> None:
    st.header("Portfolio-Level Metrics")
    st.caption("Combined return, risk metrics, allocation drift")

    session: Session = get_session()
    try:
        metrics = get_portfolio_combined_metrics(session)
        since = date.today() - timedelta(days=90)
        history = get_strategy_snapshots_range(session, since=since)
    finally:
        session.close()

    if not metrics:
        st.info("No portfolio data available yet.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total P&L", f"${metrics['total_pnl']:,.2f}")
    c2.metric("Today's P&L", f"${metrics['total_daily_pnl']:,.2f}")
    sharpe_str = (
        f"{metrics['weighted_sharpe']:.2f}" if metrics["weighted_sharpe"] else "N/A"
    )
    c3.metric("Portfolio Sharpe", sharpe_str)
    c4.metric("Total NAV", f"${metrics['total_nav']:,.2f}")

    c5, c6 = st.columns(2)
    c5.metric("Total Trades", metrics["total_trades"])
    c6.metric("Worst Drawdown", f"{metrics['worst_drawdown']:.2f}%")

    st.divider()
    st.subheader("Allocation Drift")
    drift_data = metrics.get("allocation_drift", [])
    if drift_data:
        import pandas as pd

        drift_df = pd.DataFrame(drift_data)
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                name="Target",
                x=drift_df["strategy"],
                y=drift_df["target"],
                marker_color="#94a3b8",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Actual",
                x=drift_df["strategy"],
                y=drift_df["actual"],
                marker_color=[
                    STRATEGY_COLORS.get(s, "#888") for s in drift_df["strategy"]
                ],
            )
        )
        fig.update_layout(
            barmode="group",
            height=350,
            yaxis_title="Allocation (%)",
            xaxis_title="Strategy",
        )
        st.plotly_chart(fig, use_container_width=True)

        for row in drift_data:
            drift_val = row["drift"]
            if abs(drift_val) > 5.0:
                st.warning(
                    f"{row['strategy']}: allocation drift of {drift_val:+.1f}pp "
                    f"(target {row['target']:.0f}% vs actual {row['actual']:.0f}%)"
                )

    st.subheader("Portfolio NAV History")
    if not history.empty:
        nav_by_date = history.groupby("snapshot_date")["cumulative_pnl"].sum().reset_index()
        nav_by_date.columns = ["snapshot_date", "portfolio_pnl"]
        fig = px.area(
            nav_by_date,
            x="snapshot_date",
            y="portfolio_pnl",
            labels={"portfolio_pnl": "Portfolio P&L ($)", "snapshot_date": "Date"},
        )
        fig.update_layout(height=350)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Strategy Contribution Breakdown")
    if not history.empty:
        latest_day = history["snapshot_date"].max()
        latest_slice = history[history["snapshot_date"] == latest_day]
        if not latest_slice.empty:
            fig = px.pie(
                latest_slice,
                values="cumulative_pnl",
                names="strategy",
                color="strategy",
                color_discrete_map=STRATEGY_COLORS,
                hole=0.4,
            )
            fig.update_layout(height=350)
            st.plotly_chart(fig, use_container_width=True)


def page_risk_monitoring(get_session) -> None:
    st.header("Risk Monitoring")
    st.caption("Drawdown vs kill-switch thresholds, correlation alerts, circuit breaker status")

    session: Session = get_session()
    try:
        latest = get_latest_strategy_snapshots(session)
        dd_series = get_strategy_drawdown_series(session, days=60)
    finally:
        session.close()

    if latest.empty:
        st.info("No strategy data for risk monitoring.")
        return

    st.subheader("Circuit Breaker Status")
    breaker_cols = st.columns(3)
    thresholds = [
        ("Daily Limit", KILL_SWITCH_THRESHOLDS["daily"]),
        ("Weekly Limit", KILL_SWITCH_THRESHOLDS["weekly"]),
        ("Portfolio Limit", KILL_SWITCH_THRESHOLDS["portfolio"]),
    ]

    worst_dd = latest["current_drawdown_pct"].min()
    for i, (label, limit) in enumerate(thresholds):
        with breaker_cols[i]:
            if worst_dd <= limit:
                st.error(f"TRIPPED: {label} ({limit}%)")
                st.metric(label, f"{worst_dd:.2f}%", delta=f"Limit: {limit}%")
            else:
                remaining = worst_dd - limit
                pct_used = min(1.0, max(0.0, 1 - abs(worst_dd) / abs(limit)))
                st.success(f"OK: {label}")
                st.progress(pct_used, text=f"{remaining:.1f}pp remaining")

    st.divider()
    st.subheader("Per-Strategy Drawdown")
    for _, row in latest.iterrows():
        color = STRATEGY_COLORS.get(row["strategy"], "#888")
        dd = row["current_drawdown_pct"]
        max_dd = row["max_drawdown_pct"]
        st.markdown(f"**{row['strategy']}**")
        c1, c2 = st.columns(2)
        c1.metric("Current DD", f"{dd:.2f}%")
        c2.metric("Max DD", f"{max_dd:.2f}%")

        for label, limit in thresholds:
            if dd <= limit:
                st.error(
                    f"{row['strategy']}: {label} ({limit}%) BREACHED — "
                    f"current: {dd:.2f}%"
                )
                break

    st.divider()
    st.subheader("Drawdown Time Series")
    if not dd_series.empty:
        fig = px.line(
            dd_series,
            x="snapshot_date",
            y="current_drawdown_pct",
            color="strategy",
            color_discrete_map=STRATEGY_COLORS,
            labels={
                "current_drawdown_pct": "Drawdown (%)",
                "snapshot_date": "Date",
                "strategy": "Strategy",
            },
        )
        for label, limit in thresholds:
            fig.add_hline(
                y=limit,
                line_dash="dash",
                line_color="red",
                annotation_text=label,
            )
        fig.update_layout(height=400, hovermode="x unified")
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No historical drawdown data available.")

    st.subheader("Correlation Alert")
    total_nav = latest["nav"].sum()
    if total_nav > 0:
        latest["weight"] = latest["nav"] / total_nav * 100
        max_weight = latest["weight"].max()
        max_strat = latest.loc[latest["weight"].idxmax(), "strategy"]
        if max_weight > 50:
            st.warning(
                f"Concentration risk: {max_strat} is {max_weight:.1f}% of portfolio NAV"
            )
        else:
            st.success("Strategy weights within acceptable bounds")

        fig = px.bar(
            latest,
            x="strategy",
            y="weight",
            color="strategy",
            color_discrete_map=STRATEGY_COLORS,
            labels={"weight": "NAV Weight (%)", "strategy": "Strategy"},
        )
        fig.update_layout(height=300, showlegend=False)
        st.plotly_chart(fig, use_container_width=True)


def page_trade_log(get_session) -> None:
    st.header("Trade Log")
    st.caption("Recent trades with strategy tag, signal score, fill quality")

    strategy_filter = st.selectbox(
        "Filter by strategy",
        ["All", "Options Premium", "Trend Following", "Mean Reversion"],
    )

    strategy_map = {
        "Options Premium": TradingStrategy.OPTIONS_PREMIUM,
        "Trend Following": TradingStrategy.TREND_FOLLOWING,
        "Mean Reversion": TradingStrategy.MEAN_REVERSION,
    }
    selected_strategy = strategy_map.get(strategy_filter)

    session: Session = get_session()
    try:
        trades_df = get_recent_strategy_trades(session, strategy=selected_strategy, limit=100)
        summary_df = get_trade_summary_by_strategy(session, days=30)
    finally:
        session.close()

    if not summary_df.empty:
        st.subheader("30-Day Trade Summary")
        sum_cols = st.columns(len(summary_df))
        for i, (_, row) in enumerate(summary_df.iterrows()):
            with sum_cols[i]:
                color = STRATEGY_COLORS.get(row["strategy"], "#888")
                st.markdown(
                    f"<h5 style='color:{color}'>{row['strategy']}</h5>",
                    unsafe_allow_html=True,
                )
                st.metric("Trades", row["trade_count"])
                st.metric("P&L", f"${row['total_pnl']:,.2f}")
                st.metric("Win Rate", f"{row['win_rate']:.1f}%")
                st.metric("Avg Slippage", f"{row['avg_slippage_bps']:.1f} bps")

    st.divider()
    st.subheader("Recent Trades")
    if trades_df.empty:
        st.info("No trades recorded yet.")
        return

    display_df = trades_df.rename(
        columns={
            "strategy": "Strategy",
            "ticker": "Ticker",
            "side": "Side",
            "quantity": "Qty",
            "signal_price": "Signal Px",
            "fill_price": "Fill Px",
            "slippage_bps": "Slippage (bps)",
            "signal_score": "Signal Score",
            "realized_pnl": "P&L",
            "commission": "Commission",
            "executed_at": "Executed",
        }
    )
    st.dataframe(
        display_df.style.format(
            {
                "Signal Px": "${:.4f}",
                "Fill Px": "${:.4f}",
                "Slippage (bps)": "{:.1f}",
                "Signal Score": "{:.1f}",
                "P&L": "${:,.2f}",
                "Commission": "${:.2f}",
            },
            na_rep="—",
        ),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("Fill Quality Analysis")
    if "slippage_bps" in trades_df.columns and not trades_df.empty:
        fig = px.histogram(
            trades_df,
            x="slippage_bps",
            color="strategy",
            color_discrete_map=STRATEGY_COLORS,
            nbins=30,
            labels={"slippage_bps": "Slippage (bps)", "strategy": "Strategy"},
        )
        fig.update_layout(height=300, barmode="overlay")
        fig.update_traces(opacity=0.7)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Signal Score vs Realized P&L")
    pnl_trades = trades_df.dropna(subset=["signal_score", "realized_pnl"])
    if not pnl_trades.empty:
        fig = px.scatter(
            pnl_trades,
            x="signal_score",
            y="realized_pnl",
            color="strategy",
            color_discrete_map=STRATEGY_COLORS,
            labels={
                "signal_score": "Signal Score",
                "realized_pnl": "Realized P&L ($)",
                "strategy": "Strategy",
            },
        )
        fig.add_hline(y=0, line_dash="dash", line_color="gray")
        fig.update_layout(height=350)
        st.plotly_chart(fig, use_container_width=True)
