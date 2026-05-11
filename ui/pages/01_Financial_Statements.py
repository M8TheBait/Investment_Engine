"""
Financial_Statements.py — Annual financial statements viewer.

Displays balance sheet, income statement, and cash flow statement for any
publicly traded company. Uses the same fetcher.py data layer as the
valuation page — yfinance provides the raw DataFrames.

Place this file in: ui/pages/Financial_Statements.py
"""

import streamlit as st
import pandas as pd
import numpy as np
import sys
import os

# --- Path setup so imports work from any directory ---
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from data.fetcher import fetch_company_data
from ui.ticker_search import ticker_searchbox


# ============================================================================
# PAGE CONFIG
# ============================================================================
st.set_page_config(
    page_title="Financial Statements — Scion Finance",
    layout="wide",
)

# --- Branding above sidebar navigation (matches main page) ---
st.markdown("""
<style>
[data-testid="stSidebar"] > div:first-child {
    padding-top: 0rem;
}
[data-testid="stSidebarNav"] {
    padding-top: 0rem;
}
[data-testid="stSidebarNav"]::before {
    content: "Scion Finance";
    display: block;
    font-size: 1.5rem;
    font-weight: 700;
    padding: 0.75rem 1rem 0.5rem 1rem;
}
</style>
""", unsafe_allow_html=True)


# ============================================================================
# SESSION STATE
# ============================================================================
if "fs_data" not in st.session_state:
    st.session_state.fs_data = None

if "fs_ticker" not in st.session_state:
    st.session_state.fs_ticker = ""


# ============================================================================
# HELPERS
# ============================================================================

def fmt_number(value, decimals=0):
    """Format a number for table display. Returns string."""
    if pd.isna(value) or value is None:
        return "—"

    abs_val = abs(value)
    sign = "-" if value < 0 else ""

    if abs_val >= 1e12:
        return f"{sign}{abs_val / 1e12:,.1f}T"
    elif abs_val >= 1e9:
        return f"{sign}{abs_val / 1e9:,.1f}B"
    elif abs_val >= 1e6:
        return f"{sign}{abs_val / 1e6:,.1f}M"
    elif abs_val >= 1e3:
        return f"{sign}{abs_val / 1e3:,.1f}K"
    else:
        return f"{sign}{abs_val:,.{decimals}f}"


def format_statement(df: pd.DataFrame) -> pd.DataFrame:
    """
    Take a raw yfinance financial statement DataFrame and format it
    for display. Columns become fiscal years, values become readable strings.

    Row order is reversed from yfinance's default: yfinance returns income
    statements with Net Income at the top and Revenue at the bottom, which
    is backwards from standard accounting convention. We flip it so the
    statement reads top-down the way it appears in any annual report —
    Revenue → Cost of Revenue → Gross Profit → ... → Net Income.
    For balance sheet and cash flow we also reverse, for consistency.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    # Columns are Timestamps — convert to year strings
    display = df.copy()
    display.columns = [col.strftime("%Y") if hasattr(col, "strftime") else str(col)
                       for col in display.columns]

    # Format every cell
    display = display.apply(lambda col: col.map(fmt_number))

    # Clean up row index labels: "CamelCase" → "Camel Case"
    display.index = [_humanize_label(label) for label in display.index]

    # Reverse row order — see docstring above.
    display = display.iloc[::-1]

    return display


def _humanize_label(label: str) -> str:
    """
    Convert yfinance CamelCase labels to readable form.
    'OperatingCashFlow' → 'Operating Cash Flow'
    'Cash And Cash Equivalents' → 'Cash And Cash Equivalents' (already spaced)
    """
    if " " in label:
        return label  # Already human-readable

    # Insert space before each uppercase letter that follows a lowercase letter
    result = []
    for i, char in enumerate(label):
        if char.isupper() and i > 0 and label[i - 1].islower():
            result.append(" ")
        result.append(char)
    return "".join(result)


# ============================================================================
# SIDEBAR
# ============================================================================
with st.sidebar:
    st.subheader("Company")
    selected_ticker = ticker_searchbox(key="fs_ticker_searchbox")

    fetch_clicked = st.button("Fetch Statements", type="primary", use_container_width=True)

    if fetch_clicked and selected_ticker:
        ticker = selected_ticker.strip().upper()
        st.session_state.fs_ticker = ticker

        with st.spinner(f"Fetching data for {ticker}..."):
            data = fetch_company_data(ticker)

        if data.get("error"):
            st.error(data["error"])
            st.session_state.fs_data = None
        else:
            st.session_state.fs_data = data
            st.rerun()


# ============================================================================
# MAIN AREA
# ============================================================================

data = st.session_state.fs_data

# --- No data loaded ---
if data is None:
    st.title("Financial Statements")
    st.markdown("Enter a ticker symbol in the sidebar and click **Fetch Statements** to view "
                "annual income statement, balance sheet, and cash flow statement.")
    st.stop()


# --- Company header ---
name = data.get("name", data.get("ticker", ""))
ticker = data.get("ticker", "")
currency = data.get("currency", "USD")
price = data.get("current_price")
market_cap = data.get("market_cap")
sector = data.get("sector")
industry = data.get("industry")

st.title(f"{name} ({ticker})")

col1, col2, col3, col4 = st.columns(4)
with col1:
    prefix = "$" if currency == "USD" else ("€" if currency == "EUR" else "")
    st.metric("Price", f"{prefix}{price:,.2f}" if price else "N/A")
with col2:
    st.metric("Market Cap", fmt_number(market_cap) if market_cap else "N/A")
with col3:
    st.metric("Sector", sector or "N/A")
with col4:
    st.metric("Industry", industry or "N/A")

st.markdown("---")


# --- Financial statement tabs ---
tab_income, tab_balance, tab_cashflow = st.tabs([
    "Income Statement",
    "Balance Sheet",
    "Cash Flow Statement",
])

with tab_income:
    inc = data.get("income_stmt")
    if inc is not None and not inc.empty:
        st.dataframe(format_statement(inc), use_container_width=True, height=700)
    else:
        st.warning("No income statement data available for this company.")

with tab_balance:
    bs = data.get("balance_sheet")
    if bs is not None and not bs.empty:
        st.dataframe(format_statement(bs), use_container_width=True, height=700)
    else:
        st.warning("No balance sheet data available for this company.")

with tab_cashflow:
    cf = data.get("cash_flow")
    if cf is not None and not cf.empty:
        st.dataframe(format_statement(cf), use_container_width=True, height=700)
    else:
        st.warning("No cash flow statement data available for this company.")
