"""Shared visual palette, CSS, and Plotly chart defaults."""

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st
from hashlib import sha256


PALETTE = {
    "primary": "#4F46E5",
    "accent": "#0891B2",
    "success": "#15803D",
    "warning": "#B45309",
    "danger": "#B91C1C",
    "neutral": "#475569",
    "categorical": (
        "#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7",
        "#56B4E9", "#F0E442", "#332288", "#AA4499", "#88CCEE",
    ),
}
CATEGORY_COLORS = {
    "Eating Out": "#0072B2",
    "Education": "#E69F00",
    "Entertainment": "#009E73",
    "Groceries": "#D55E00",
    "Health & Fitness": "#CC79A7",
    "Other": "#56B4E9",
    "Rent & Bills": "#F0E442",
    "Shopping": "#332288",
    "Subscriptions": "#AA4499",
    "Takeaways": "#88CCEE",
    "Transport": "#117733",
    "Travel": "#882255",
}


def category_color(category: str) -> str:
    """Return a stable colour for a category across charts and pages."""
    if category in CATEGORY_COLORS:
        return CATEGORY_COLORS[category]
    palette = PALETTE["categorical"]
    index = int.from_bytes(sha256(category.encode("utf-8")).digest()[:4], "big")
    return palette[index % len(palette)]

pio.templates["expense_ai"] = go.layout.Template(
    layout=go.Layout(
        font={"family": "Inter, Arial, sans-serif", "color": "#0F172A"},
        colorway=list(PALETTE["categorical"]),
        margin={"l": 48, "r": 24, "t": 48, "b": 44},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="closest",
        hoverlabel={"bgcolor": "#FFFFFF", "font": {"color": "#0F172A"}},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        xaxis={"gridcolor": "#E2E8F0", "zerolinecolor": "#CBD5E1"},
        yaxis={"gridcolor": "#E2E8F0", "zerolinecolor": "#CBD5E1"},
    ),
    data={
        "bar": [go.Bar(hovertemplate="£%{y:,.2f}<extra></extra>")],
        "scatter": [go.Scatter(hovertemplate="£%{y:,.2f}<extra></extra>")],
        "pie": [go.Pie(hovertemplate="%{label}: £%{value:,.2f}<extra></extra>")],
    },
)
pio.templates.default = "expense_ai"


def inject_css() -> None:
    """Inject compact product styling while retaining visible focus states."""
    st.markdown(
        """
        <style>
        /* Keep the interface on an 8px rhythm with a calm, bounded content area. */
        [data-testid="stMainBlockContainer"] {
            max-width: 1200px;
            padding-top: 1.5rem;
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 12px;
            box-shadow: 0 2px 8px rgba(15, 23, 42, .05);
            transition: box-shadow .15s, transform .15s;
        }
        [data-testid="stVerticalBlockBorderWrapper"]:hover {
            box-shadow: 0 6px 18px rgba(15, 23, 42, .09);
            transform: translateY(-1px);
        }
        .stButton > button {
            border-radius: 8px;
            font-weight: 600;
            transition: background-color .15s, box-shadow .15s, transform .15s;
        }
        .stButton > button:hover { transform: translateY(-1px); }
        .stButton > button:active { transform: translateY(0); }
        .stButton > button:focus-visible {
            outline: 3px solid #4F46E5;
            outline-offset: 2px;
        }
        button[kind="primary"] {
            background: #4F46E5;
            border-color: #4F46E5;
        }
        [data-testid="stMetricValue"] { font-size: 1.8rem; }
        [data-testid="stMetricLabel"] { color: #475569; }
        [data-baseweb="slider"] [role="slider"] { min-width: 24px; min-height: 24px; }
        @media (prefers-reduced-motion: reduce) {
            *, *::before, *::after { transition-duration: .01ms !important; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
