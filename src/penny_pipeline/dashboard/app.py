"""Streamlit dashboard — penny stock research pipeline."""

from __future__ import annotations

import os

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# Promote Streamlit secrets to env vars so pydantic-settings picks them up.
try:
    for _k, _v in st.secrets.items():
        if _k.startswith("PENNY_") and _k not in os.environ:
            os.environ[_k] = str(_v)
except FileNotFoundError:
    pass

from penny_pipeline.config import Settings
from penny_pipeline.dashboard.queries import (
    get_latest_scores,
    get_open_positions,
    get_recent_alerts,
    get_red_flags_summary,
    get_score_history,
    get_tier_ab_entries,
    get_tier_distribution,
    get_universe_summary,
)
from penny_pipeline.dashboard.strategy_pages import (
    page_portfolio_metrics,
    page_risk_monitoring,
    page_strategy_performance,
    page_trade_log,
)
from penny_pipeline.db.session import get_session_factory

st.set_page_config(page_title="Penny Pipeline", page_icon="📊", layout="wide")


@st.cache_resource
def _session_factory():
    return get_session_factory(Settings())


def get_session():
    return _session_factory()()


def page_opportunity_report() -> None:
    st.header("Daily Opportunity Report")
    st.caption("Top-ranked stocks with 4-pillar evidence chains")

    session = get_session()
    try:
        scores_df = get_latest_scores(session)
        tier_dist = get_tier_distribution(session)
        universe = get_universe_summary(session)
    finally:
        session.close()

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Universe Size", universe.get("total", 0))
    col2.metric("Active", universe.get("ACTIVE", 0))
    col3.metric("Watchlist", universe.get("WATCHLIST", 0))
    col4.metric("Excluded", universe.get("EXCLUDED", 0))

    if scores_df.empty:
        st.info("No scores recorded yet. Run the scoring pipeline first.")
        return

    st.subheader("Tier Distribution")
    if not tier_dist.empty:
        fig = px.bar(
            tier_dist,
            x="tier",
            y="count",
            color="tier",
            color_discrete_map={"A": "#22c55e", "B": "#3b82f6", "C": "#f59e0b", "D": "#ef4444"},
        )
        fig.update_layout(showlegend=False, height=250)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Top Opportunities")
    display_df = scores_df.rename(
        columns={
            "ticker": "Ticker",
            "composite_score": "Composite",
            "confidence_tier": "Tier",
            "fundamental_score": "Fundamental",
            "technical_score": "Technical",
            "catalyst_score": "Catalyst",
            "risk_score": "Risk",
            "scored_at": "Scored At",
        }
    )
    st.dataframe(
        display_df.style.format(
            {
                "Composite": "{:.1f}",
                "Fundamental": "{:.1f}",
                "Technical": "{:.1f}",
                "Catalyst": "{:.1f}",
                "Risk": "{:.1f}",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("Pillar Breakdown")
    if not scores_df.empty:
        fig = go.Figure()
        for col_name, color in [
            ("fundamental_score", "#3b82f6"),
            ("technical_score", "#22c55e"),
            ("catalyst_score", "#f59e0b"),
            ("risk_score", "#a855f7"),
        ]:
            fig.add_trace(
                go.Bar(
                    name=col_name.replace("_score", "").title(),
                    x=scores_df["ticker"],
                    y=scores_df[col_name],
                    marker_color=color,
                )
            )
        fig.update_layout(barmode="group", height=400, yaxis_title="Score (0-100)")
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Score History")
    ticker_options = scores_df["ticker"].tolist()
    if ticker_options:
        selected = st.selectbox("Select ticker", ticker_options)
        if selected:
            session = get_session()
            try:
                history = get_score_history(session, selected)
            finally:
                session.close()
            if not history.empty:
                fig = px.line(
                    history.sort_values("scored_at"),
                    x="scored_at",
                    y=[
                        "composite_score", "fundamental_score",
                        "technical_score", "catalyst_score", "risk_score",
                    ],
                    labels={"value": "Score", "scored_at": "Date", "variable": "Pillar"},
                )
                fig.update_layout(height=350)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info(f"No history for {selected}")


def page_premarket_alerts() -> None:
    st.header("Pre-Market Alert Report")
    st.caption("New Tier A/B entries and recent alerts")

    session = get_session()
    try:
        tier_ab = get_tier_ab_entries(session, since_hours=24)
        alerts_df = get_recent_alerts(session, limit=30)
    finally:
        session.close()

    st.subheader("New Tier A/B Entries (Last 24h)")
    if tier_ab.empty:
        st.info("No new Tier A/B entries in the last 24 hours.")
    else:
        st.metric("New High-Confidence Entries", len(tier_ab))
        display_df = tier_ab.rename(
            columns={
                "ticker": "Ticker",
                "composite_score": "Composite",
                "confidence_tier": "Tier",
                "fundamental_score": "Fundamental",
                "technical_score": "Technical",
                "catalyst_score": "Catalyst",
                "risk_score": "Risk",
                "scored_at": "Scored At",
            }
        )
        st.dataframe(
            display_df.style.format(
                {
                    "Composite": "{:.1f}",
                    "Fundamental": "{:.1f}",
                    "Technical": "{:.1f}",
                    "Catalyst": "{:.1f}",
                    "Risk": "{:.1f}",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Recent Alerts")
    if alerts_df.empty:
        st.info("No recent alerts.")
    else:
        critical = alerts_df[alerts_df["severity"] == "CRITICAL"]
        warning = alerts_df[alerts_df["severity"] == "WARNING"]
        info = alerts_df[alerts_df["severity"] == "INFO"]

        c1, c2, c3 = st.columns(3)
        c1.metric("Critical", len(critical))
        c2.metric("Warning", len(warning))
        c3.metric("Info", len(info))

        st.dataframe(
            alerts_df.rename(
                columns={
                    "alert_type": "Type",
                    "severity": "Severity",
                    "ticker": "Ticker",
                    "message": "Message",
                    "acknowledged": "Ack",
                    "created_at": "Time",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )


def page_positions() -> None:
    st.header("Portfolio Position Tracker")
    st.caption("Open positions with P&L")

    session = get_session()
    try:
        positions_df = get_open_positions(session)
    finally:
        session.close()

    if positions_df.empty:
        st.info("No open positions.")
        return

    total_value = positions_df["market_value"].sum()
    total_cost = positions_df["cost_basis"].sum()
    total_pnl = positions_df["unrealized_pnl"].sum()
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Positions", len(positions_df))
    c2.metric("Market Value", f"${total_value:,.2f}")
    c3.metric("Total P&L", f"${total_pnl:,.2f}", delta=f"{total_pnl_pct:+.1f}%")
    c4.metric("Cost Basis", f"${total_cost:,.2f}")

    st.subheader("Position Details")
    display_df = positions_df.rename(
        columns={
            "ticker": "Ticker",
            "quantity": "Qty",
            "avg_entry_price": "Avg Entry",
            "current_price": "Current",
            "unrealized_pnl": "P&L ($)",
            "market_value": "Mkt Value",
            "cost_basis": "Cost Basis",
            "pnl_pct": "P&L (%)",
            "opened_at": "Opened",
        }
    )
    st.dataframe(
        display_df.style.format(
            {
                "Avg Entry": "${:.4f}",
                "Current": "${:.4f}",
                "P&L ($)": "${:,.2f}",
                "Mkt Value": "${:,.2f}",
                "Cost Basis": "${:,.2f}",
                "P&L (%)": "{:+.1f}%",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("P&L by Ticker")
    fig = px.bar(
        positions_df.sort_values("unrealized_pnl"),
        x="ticker",
        y="unrealized_pnl",
        color="unrealized_pnl",
        color_continuous_scale=["#ef4444", "#fbbf24", "#22c55e"],
        labels={"unrealized_pnl": "P&L ($)", "ticker": "Ticker"},
    )
    fig.update_layout(height=350)
    st.plotly_chart(fig, use_container_width=True)

    st.subheader("Position Allocation")
    fig = px.pie(positions_df, values="market_value", names="ticker", hole=0.4)
    fig.update_layout(height=350)
    st.plotly_chart(fig, use_container_width=True)


def page_risk_metrics() -> None:
    st.header("Risk Metrics")
    st.caption("Red flags, drawdown tracking, and portfolio risk")

    session = get_session()
    try:
        positions_df = get_open_positions(session)
        red_flags_df = get_red_flags_summary(session)
        scores_df = get_latest_scores(session)
    finally:
        session.close()

    st.subheader("Red Flags (Unresolved)")
    if red_flags_df.empty:
        st.success("No unresolved red flags.")
    else:
        critical_flags = red_flags_df[red_flags_df["severity"] == "CRITICAL"]
        high_flags = red_flags_df[red_flags_df["severity"] == "HIGH"]
        c1, c2, c3 = st.columns(3)
        c1.metric("Critical Flags", len(critical_flags))
        c2.metric("High Flags", len(high_flags))
        c3.metric("Total Flags", len(red_flags_df))

        st.dataframe(
            red_flags_df.rename(
                columns={
                    "ticker": "Ticker",
                    "flag_type": "Type",
                    "severity": "Severity",
                    "description": "Description",
                    "detected_at": "Detected",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Portfolio Exposure")
    if positions_df.empty:
        st.info("No open positions for exposure analysis.")
    else:
        total_value = positions_df["market_value"].sum()
        positions_df["weight_pct"] = (
            positions_df["market_value"] / total_value * 100 if total_value > 0 else 0
        )

        fig = px.bar(
            positions_df.sort_values("weight_pct", ascending=True),
            x="weight_pct",
            y="ticker",
            orientation="h",
            labels={"weight_pct": "Weight (%)", "ticker": "Ticker"},
        )
        fig.update_layout(height=max(250, len(positions_df) * 30))
        st.plotly_chart(fig, use_container_width=True)

        max_weight = positions_df["weight_pct"].max()
        if max_weight > 15:
            st.warning(
                f"Concentration risk: "
                f"{positions_df.loc[positions_df['weight_pct'].idxmax(), 'ticker']} "
                f"is {max_weight:.1f}% of portfolio (limit: 15%)"
            )

    st.subheader("Risk Score Distribution")
    if not scores_df.empty:
        fig = px.histogram(
            scores_df,
            x="risk_score",
            nbins=20,
            labels={"risk_score": "Risk Score (100=low risk)"},
            color_discrete_sequence=["#a855f7"],
        )
        fig.update_layout(height=300)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Drawdown Tracking")
    if positions_df.empty:
        st.info("No positions to compute drawdown.")
    else:
        total_pnl = positions_df["unrealized_pnl"].sum()
        total_cost = positions_df["cost_basis"].sum()
        drawdown_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0
        st.metric(
            "Current Drawdown",
            f"{drawdown_pct:+.2f}%",
            delta=f"${total_pnl:+,.2f}",
            delta_color="normal" if total_pnl >= 0 else "inverse",
        )

        daily_limit = -3.0
        weekly_limit = -5.0
        portfolio_limit = -15.0

        for label, limit in [
            ("Daily Limit", daily_limit),
            ("Weekly Limit", weekly_limit),
            ("Portfolio Limit", portfolio_limit),
        ]:
            if drawdown_pct <= limit:
                st.error(
                    f"CIRCUIT BREAKER: {label} ({limit}%) breached"
                    f" — current: {drawdown_pct:.2f}%"
                )
            else:
                remaining = drawdown_pct - limit
                st.progress(
                    min(1.0, max(0.0, 1 - abs(drawdown_pct) / abs(limit))),
                    text=f"{label}: {remaining:.1f}% remaining before trip",
                )


NAV_SECTIONS = {
    "— Research —": None,
    "Daily Opportunities": page_opportunity_report,
    "Pre-Market Alerts": page_premarket_alerts,
    "Positions & P&L": page_positions,
    "Risk Metrics": page_risk_metrics,
    "— Strategy Dashboard —": None,
    "Strategy Performance": lambda: page_strategy_performance(get_session),
    "Portfolio Metrics": lambda: page_portfolio_metrics(get_session),
    "Risk Monitoring": lambda: page_risk_monitoring(get_session),
    "Trade Log": lambda: page_trade_log(get_session),
}

SELECTABLE_PAGES = [k for k, v in NAV_SECTIONS.items() if v is not None]


def main() -> None:
    st.sidebar.title("Penny Pipeline")
    st.sidebar.markdown("---")
    page = st.sidebar.radio("Navigation", SELECTABLE_PAGES)

    if st.sidebar.button("Refresh Data"):
        st.rerun()

    st.sidebar.markdown("---")
    st.sidebar.caption("Penny Stock Research Pipeline v0.1")

    NAV_SECTIONS[page]()


if __name__ == "__main__":
    main()
else:
    main()
