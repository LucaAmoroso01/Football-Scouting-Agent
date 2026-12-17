import streamlit as st


def apply_custom_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=Inter:wght@400;500;600;700&display=swap');

        html {
            font-size: 19px;
        }

        html, body, [class*="css"] {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            -webkit-font-smoothing: antialiased;
        }

        /* Scale up native Streamlit sidebar nav, widget labels, inputs, and buttons */
        section[data-testid="stSidebar"] a,
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] p,
        div[data-testid="stWidgetLabel"] p,
        div[data-baseweb="select"] *,
        div[data-baseweb="input"] input,
        button[data-testid="stBaseButton-secondary"],
        button[data-testid="stBaseButton-primary"] {
            font-size: 1.0rem !important;
        }

        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            max-width: 1440px;
        }

        /* Hide default Streamlit chrome */
        #MainMenu {visibility: hidden;}
        footer {visibility: hidden;}
        header[data-testid="stHeader"] {
            background: transparent;
        }

        /* Typography hierarchy */
        h1, h2, h3 {
            letter-spacing: -0.02em;
            color: #ECEEF2;
        }

        /* Sidebar styling (Wyscout graphite panel) */
        section[data-testid="stSidebar"] {
            background-color: #16191E;
            border-right: 1px solid #262B33;
        }
        section[data-testid="stSidebar"] .block-container {
            padding-top: 1.25rem;
        }

        /* Top workspace header */
        .ws-header {
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            border-bottom: 1px solid #262B33;
            padding-bottom: 0.85rem;
            margin-bottom: 1.25rem;
        }
        .ws-header-title {
            font-size: 1.65rem;
            font-weight: 600;
            color: #F3F4F6;
            letter-spacing: -0.02em;
            margin: 0;
        }
        .ws-header-sub {
            font-size: 0.95rem;
            color: #9CA3AF;
            margin-top: 0.25rem;
        }
        .ws-season-tag {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.84rem;
            font-weight: 500;
            color: #D1D5DB;
            background-color: #1C2026;
            border: 1px solid #2A303A;
            border-radius: 4px;
            padding: 5px 12px;
            letter-spacing: 0.02em;
        }

        /* Compact sidebar section labels */
        .ws-sidebar-section {
            font-size: 0.82rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: #9CA3AF;
            margin-top: 0.85rem;
            margin-bottom: 0.5rem;
            padding-bottom: 0.3rem;
            border-bottom: 1px solid #232830;
        }

        /* Metric strip cards */
        div[data-testid="stMetric"] {
            background-color: #1A1D22;
            border: 1px solid #262B33;
            border-radius: 6px;
            padding: 14px 18px;
        }
        div[data-testid="stMetricLabel"] {
            font-size: 0.84rem;
            font-weight: 600;
            color: #9CA3AF;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        div[data-testid="stMetricValue"] {
            font-size: 1.70rem;
            font-weight: 600;
            color: #F3F4F6;
            font-variant-numeric: tabular-nums;
        }

        /* Dataframes */
        div[data-testid="stDataFrame"] {
            border: 1px solid #262B33;
            border-radius: 6px;
            overflow: hidden;
        }

        /* Section headers inside page */
        .ws-section-title {
            font-size: 0.90rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #D1D5DB;
            margin: 0.3rem 0 0.75rem 0;
        }

        /* Player Profile Detail Card */
        .ws-profile-card {
            background-color: #1A1D22;
            border: 1px solid #262B33;
            border-radius: 6px;
            padding: 1.15rem 1.35rem;
            margin-bottom: 1rem;
        }
        .ws-profile-top {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 1rem;
            padding-bottom: 0.9rem;
            border-bottom: 1px solid #262B33;
            margin-bottom: 0.9rem;
        }
        .ws-player-name {
            font-size: 1.50rem;
            font-weight: 600;
            color: #F9FAFB;
            letter-spacing: -0.015em;
            margin: 0;
        }
        .ws-player-meta {
            font-size: 0.96rem;
            color: #9CA3AF;
            margin-top: 0.25rem;
        }
        .ws-meta-pills {
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
            margin-top: 0.65rem;
        }
        .ws-pill {
            font-size: 0.85rem;
            font-weight: 500;
            color: #E5E7EB;
            background-color: #22262E;
            border: 1px solid #2E3440;
            border-radius: 4px;
            padding: 4px 10px;
            font-variant-numeric: tabular-nums;
        }
        .ws-pill-pos {
            color: #93C5FD;
            background-color: rgba(59, 130, 246, 0.12);
            border-color: rgba(59, 130, 246, 0.28);
            font-weight: 600;
        }
        .ws-score-box {
            text-align: right;
            background-color: #14171B;
            border: 1px solid #262B33;
            border-radius: 6px;
            padding: 0.65rem 1.1rem;
            min-width: 126px;
        }
        .ws-score-label {
            font-size: 0.78rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: #9CA3AF;
        }
        .ws-score-value {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 1.95rem;
            font-weight: 600;
            color: #F9FAFB;
            line-height: 1.2;
            font-variant-numeric: tabular-nums;
        }
        .ws-score-rank {
            font-size: 0.84rem;
            color: #9CA3AF;
            font-variant-numeric: tabular-nums;
        }

        /* Custom Percentile Bars */
        .ws-pct-row {
            margin-bottom: 0.75rem;
        }
        .ws-pct-head {
            display: flex;
            justify-content: space-between;
            font-size: 0.92rem;
            margin-bottom: 0.3rem;
        }
        .ws-pct-label {
            color: #E5E7EB;
            font-weight: 500;
        }
        .ws-pct-num {
            font-family: 'IBM Plex Mono', monospace;
            font-weight: 600;
            color: #F9FAFB;
            font-variant-numeric: tabular-nums;
        }
        .ws-pct-track {
            width: 100%;
            height: 9px;
            background-color: #252A33;
            border-radius: 4px;
            overflow: hidden;
        }
        .ws-pct-fill {
            height: 100%;
            border-radius: 4px;
        }

        /* Per-90 KPI grid */
        .ws-kpi-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.65rem;
        }
        .ws-kpi-cell {
            background-color: #14171B;
            border: 1px solid #242931;
            border-radius: 5px;
            padding: 0.65rem 0.8rem;
        }
        .ws-kpi-label {
            font-size: 0.78rem;
            font-weight: 500;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #9CA3AF;
        }
        .ws-kpi-val {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 1.15rem;
            font-weight: 600;
            color: #F3F4F6;
            margin-top: 0.2rem;
            font-variant-numeric: tabular-nums;
        }

        /* Subtle notice banner */
        .ws-notice {
            background-color: rgba(217, 119, 6, 0.08);
            border-left: 3px solid #D97706;
            border-top: 1px solid rgba(217, 119, 6, 0.20);
            border-right: 1px solid rgba(217, 119, 6, 0.20);
            border-bottom: 1px solid rgba(217, 119, 6, 0.20);
            border-radius: 4px;
            padding: 0.55rem 0.85rem;
            font-size: 0.90rem;
            color: #FCD34D;
            margin-bottom: 0.5rem;
        }

        /* Provenance footer */
        .ws-provenance {
            font-size: 0.84rem;
            color: #9CA3AF;
            border-top: 1px solid #242931;
            padding-top: 0.75rem;
            margin-top: 1rem;
            font-family: 'IBM Plex Mono', monospace;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
