"""
stock_analysis.py — Streamlit interface for Scion Finance.

HOW STREAMLIT WORKS (important to understand before reading this file):
Streamlit reruns this ENTIRE script from top to bottom every time the user
interacts with anything — clicks a button, moves a slider, types in a box.
This means:
  1. You can't store data in regular Python variables between interactions.
     Use st.session_state instead — it persists across reruns.
  2. Every widget (slider, button, text input) needs to be re-created each run.
     Streamlit handles this — it remembers widget values between reruns.
  3. Expensive operations (like fetching data from yfinance) should only run
     when the user explicitly asks (e.g. clicks a button), not on every rerun.
     We use st.session_state to cache fetched data.

LAYOUT:
  Sidebar — ticker input, fetch button, shared assumptions, model-specific inputs
  Main area — company info, FCF history (shared), then tabs for each model
"""

import streamlit as st
import pandas as pd
import numpy as np
import sys
import os

# --- Path setup so imports work when running from any directory ---
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import REVERSE_DCF_DEFAULTS, SENSITIVITY_DEFAULTS, UI_SETTINGS
from data.fetcher import fetch_company_data
from data.metrics import extract_reverse_dcf_inputs
from reporting.summary import run_reverse_dcf_analysis
from reporting.football_field import build_football_field, reverse_dcf_range
from valuation.forward_dcf import run_forward_dcf, build_forward_sensitivity
from ui.ticker_search import ticker_searchbox


# ============================================================================
# PAGE CONFIG — must be the first Streamlit command
# ============================================================================
st.set_page_config(
    page_title="Scion Finance",
    layout=UI_SETTINGS["layout"],
)

# --- Branding above sidebar navigation ---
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
# SESSION STATE — initialize persistent variables
# ============================================================================
if "company_data" not in st.session_state:
    st.session_state.company_data = None

if "company_inputs" not in st.session_state:
    st.session_state.company_inputs = None

if "reverse_dcf_result" not in st.session_state:
    st.session_state.reverse_dcf_result = None

if "forward_dcf_result" not in st.session_state:
    st.session_state.forward_dcf_result = None

if "last_ticker" not in st.session_state:
    st.session_state.last_ticker = ""


# ============================================================================
# HELPER: Format large numbers for display
# ============================================================================
def fmt_number(value, currency="", decimals=0):
    """Format a number for display. Handles None, large numbers, currencies."""
    if value is None:
        return "N/A"

    prefix = ""
    if currency.upper() == "USD":
        prefix = "$"
    elif currency.upper() == "EUR":
        prefix = "€"

    suffix_curr = f" {currency}" if currency and currency.upper() not in ("USD", "EUR") else ""

    abs_val = abs(value)
    sign = "-" if value < 0 else ""

    if abs_val >= 1e12:
        formatted = f"{sign}{prefix}{abs_val/1e12:,.1f}T{suffix_curr}"
    elif abs_val >= 1e9:
        formatted = f"{sign}{prefix}{abs_val/1e9:,.1f}B{suffix_curr}"
    elif abs_val >= 1e6:
        formatted = f"{sign}{prefix}{abs_val/1e6:,.1f}M{suffix_curr}"
    else:
        formatted = f"{sign}{prefix}{abs_val:,.{decimals}f}{suffix_curr}"

    return formatted


# ============================================================================
# SIDEBAR
# ============================================================================
with st.sidebar:

    # --- Ticker Input ---
    st.subheader("Company")
    selected_ticker = ticker_searchbox(key="main_ticker_searchbox")

    fetch_clicked = st.button("Fetch Data", use_container_width=True, type="primary")

    if fetch_clicked and selected_ticker:
        ticker = selected_ticker.strip().upper()
        with st.spinner(f"Fetching data for {ticker}..."):
            raw_data = fetch_company_data(ticker)

            if raw_data.get("error"):
                st.error(raw_data["error"])
                st.session_state.company_data = None
                st.session_state.company_inputs = None
                st.session_state.reverse_dcf_result = None
                st.session_state.forward_dcf_result = None
            else:
                inputs = extract_reverse_dcf_inputs(raw_data)
                st.session_state.company_data = raw_data
                st.session_state.company_inputs = inputs
                st.session_state.reverse_dcf_result = None
                st.session_state.forward_dcf_result = None
                st.session_state.last_ticker = ticker
                st.success(f"Loaded {inputs.get('name', ticker)}")

    st.markdown("---")

    # ---- SHARED ASSUMPTIONS (used by both models) ----
    if st.session_state.company_inputs is not None:
        st.subheader("Shared Assumptions")

        d = REVERSE_DCF_DEFAULTS
        inp = st.session_state.company_inputs

        # --- WACC ---
        if "wacc_pct_value" not in st.session_state:
            st.session_state.wacc_pct_value = d["wacc"] * 100

        wacc_pct = st.slider(
            "WACC %", min_value=4.0, max_value=20.0,
            value=st.session_state.wacc_pct_value,
            step=0.5, format="%.1f%%",
            help="Weighted Average Cost of Capital.",
            key="wacc_slider",
        )
        wacc = wacc_pct / 100

        # --- WACC Auto-Calculator ---
        with st.expander("Auto-calculate WACC"):
            st.caption(
                "WACC = (E/V × Re) + (D/V × Rd × (1-Tc)). "
                "Values are pulled from financials. You provide risk-free rate and ERP."
            )

            calc_col1, calc_col2 = st.columns(2)
            with calc_col1:
                st.markdown(f"**Market Cap (E):** {fmt_number(inp.get('market_cap'), inp.get('currency', ''))}")
                st.markdown(f"**Total Debt (D):** {fmt_number(inp.get('total_debt'), inp.get('currency', ''))}")
                fetched_beta = inp.get("beta")
                st.markdown(f"**Beta:** {f'{fetched_beta:.2f}' if fetched_beta else 'N/A'}")
            with calc_col2:
                st.markdown(f"**Interest Expense:** {fmt_number(inp.get('interest_expense'), inp.get('currency', ''))}")
                # Effective tax rate from yfinance is unreliable for non-US listings
                # (e.g. Norwegian stocks return distorted values that corrupt WACC).
                # We no longer auto-pull it — user must enter the tax rate manually below.

            st.markdown("---")
            st.markdown("**Your assumptions:**")
            ci1, ci2 = st.columns(2)
            with ci1:
                risk_free_pct = st.number_input("Risk-free rate %", 0.0, 10.0, 4.0, 0.1,
                    help="Typically the 10-year government bond yield.")
                beta_input = st.number_input("Beta", 0.0, 5.0,
                    fetched_beta if fetched_beta else 1.0, 0.05,
                    help="Override if you disagree with the fetched value.")
            with ci2:
                erp_pct = st.number_input("Equity risk premium %", 0.0, 15.0, 5.5, 0.5,
                    help="Expected return above risk-free. Typically 5-6%.")
                tax_rate_input = st.number_input("Tax rate %", 0.0, 50.0,
                    21.0, 1.0,
                    help="Statutory or effective corporate tax rate — enter manually. "
                         "Examples: US 21%, Norway 22%, Sweden 20.6%, UK 25%, Germany ~30%.")

            can_calc = inp.get("market_cap") is not None and inp.get("total_debt") is not None
            if can_calc:
                from data.metrics import calculate_wacc as calc_wacc_func

                ie = inp.get("interest_expense")
                if ie is None:
                    ie = st.number_input("Interest expense (manual)", 0.0, value=0.0,
                        step=1_000_000.0, format="%.0f")

                wacc_result = calc_wacc_func(
                    market_cap=inp["market_cap"],
                    total_debt=inp["total_debt"] or 0,
                    beta=beta_input,
                    risk_free_rate=risk_free_pct / 100,
                    equity_risk_premium=erp_pct / 100,
                    interest_expense=ie or 0,
                    tax_rate=tax_rate_input / 100,
                )

                st.markdown("---")
                calc_wacc_val = wacc_result["wacc"]
                st.markdown(f"**Cost of Equity (Re):** {wacc_result['cost_of_equity']:.2%}  \n"
                           f"*= {risk_free_pct:.1f}% + {beta_input:.2f} × {erp_pct:.1f}%*")
                st.markdown(f"**Cost of Debt (Rd):** {wacc_result['cost_of_debt_pretax']:.2%} pre-tax → "
                           f"{wacc_result['cost_of_debt_aftertax']:.2%} after-tax")
                st.markdown(f"**Weights:** Equity {wacc_result['equity_weight']:.1%} / "
                           f"Debt {wacc_result['debt_weight']:.1%}")
                st.markdown(f"### Calculated WACC: {calc_wacc_val:.2%}")

                if st.button("Use this WACC", use_container_width=True):
                    rounded = round(calc_wacc_val * 200) / 2
                    st.session_state.wacc_pct_value = rounded
                    st.rerun()
            else:
                st.warning("Market cap or total debt missing.")

        # --- Terminal growth ---
        terminal_growth_pct = st.slider(
            "Terminal growth rate %", 0.0, 5.0,
            d["terminal_growth_rate"] * 100, 0.5, format="%.1f%%",
            help="Perpetual growth after projection period. Should not exceed ~3%.",
        )
        terminal_growth = terminal_growth_pct / 100

        # --- Projection years ---
        projection_years = st.slider(
            "Projection years", 5, 20, d["projection_years"], 1,
            help="Years to project before terminal value.",
        )

        st.markdown("---")

        # ---- REVERSE DCF SPECIFIC ----
        st.subheader("Reverse DCF")
        growth_spread_pct = st.slider(
            "Football field spread %", 1.0, 10.0, 3.0, 1.0, format="%.0f%%",
            help="±  percentage points around implied growth for the valuation range.",
        )
        growth_spread = growth_spread_pct / 100

        st.markdown("---")

        # ---- FORWARD DCF SPECIFIC ----
        st.subheader("Forward DCF")

        high_growth_pct = st.slider(
            "High growth rate %",
            min_value=-10.0,
            max_value=40.0,
            value=12.0,
            step=1.0,
            format="%.0f%%",
            help="FCF growth rate during the high-growth phase (Phase 1).",
        )
        high_growth = high_growth_pct / 100

        high_growth_years = st.slider(
            "High growth years",
            min_value=1,
            max_value=10,
            value=5,
            step=1,
            help="Number of years at the high growth rate before fading.",
        )

        fade_years = st.slider(
            "Fade years",
            min_value=0,
            max_value=10,
            value=5,
            step=1,
            help="Years for growth to linearly decline from high rate to terminal rate. 0 = abrupt drop.",
        )

        st.markdown("---")


# ============================================================================
# MAIN AREA
# ============================================================================

# --- No company loaded ---
if st.session_state.company_inputs is None:
    st.title("Scion Finance — Valuation")
    st.markdown(
        """
        Enter a ticker symbol in the sidebar and click **Fetch Data** to begin.

        **Two models available:**
        - **Reverse DCF** — what FCF growth is the market pricing in?
        - **Forward DCF** — what should the stock be worth at your assumed growth?
        """
    )
    st.stop()

# --- Company loaded ---
inputs = st.session_state.company_inputs
currency = inputs.get("currency", "USD")

# ---- COMPANY HEADER (shared) ----
st.title(f"{inputs['name']} ({inputs['ticker']})")

col1, col2, col3, col4 = st.columns(4)
with col1:
    st.metric("Price", fmt_number(inputs["current_price"], currency, 2))
with col2:
    st.metric("Market Cap", fmt_number(inputs["market_cap"], currency))
with col3:
    st.metric("Net Debt", fmt_number(inputs["net_debt"], currency))
with col4:
    st.metric("Shares Outstanding", fmt_number(inputs["shares_outstanding"]))

if inputs.get("warnings"):
    for w in inputs["warnings"]:
        st.warning(w)

st.markdown("---")

# ---- FCF HISTORY (shared between both models) ----
st.subheader("Free Cash Flow History")
st.markdown(
    "Review the history below and pick the FCF to use as the starting point "
    "for both models."
)

fcf_history = inputs.get("fcf_history")

if fcf_history is not None and not fcf_history.empty:
    display_df = fcf_history.copy()
    display_df.index = display_df.index.strftime("%Y")

    # Columns that should display as percentages (growth rates, margins)
    pct_columns = {"OCF Growth", "FCF Growth", "FCF Margin %"}

    for col in display_df.columns:
        if col in pct_columns:
            # Format as percentage: 0.12 → "12.0%", NaN → "N/A"
            display_df[col] = display_df[col].apply(
                lambda x: f"{x:.1%}" if pd.notna(x) else "—"
            )
        else:
            # Format as currency number
            display_df[col] = display_df[col].apply(
                lambda x: fmt_number(x, currency) if pd.notna(x) else "N/A"
            )

    st.dataframe(display_df, use_container_width=True)

    # --- CAGR summary ---
    # Show the compound annual growth rate across the full history so the
    # user has a quick reference for what "normal" growth looks like.
    raw_fcf_history = inputs.get("fcf_history")
    if raw_fcf_history is not None and "Free Cash Flow" in raw_fcf_history.columns:
        fcf_col = raw_fcf_history["Free Cash Flow"].dropna()
        if len(fcf_col) >= 2:
            # CAGR = (ending / beginning) ^ (1/years) - 1
            # fcf_col is sorted most recent first, so .iloc[0] = newest, .iloc[-1] = oldest
            newest = fcf_col.iloc[0]
            oldest = fcf_col.iloc[-1]
            n_years = len(fcf_col) - 1

            # CAGR only makes sense when both values are positive
            if newest > 0 and oldest > 0 and n_years > 0:
                cagr = (newest / oldest) ** (1 / n_years) - 1
                st.caption(
                    f"**FCF CAGR ({n_years}-year):** {cagr:.1%} per year  \n"
                    f"*(from {fmt_number(oldest, currency)} to {fmt_number(newest, currency)})*"
                )
            elif n_years > 0:
                st.caption(
                    "FCF CAGR cannot be calculated — FCF was negative in some years. "
                    "Review the year-by-year growth rates above."
                )

    fcf_series = inputs.get("fcf_history")
    if fcf_series is not None and "Free Cash Flow" in fcf_series.columns:
        fcf_values = fcf_series["Free Cash Flow"]
        years = fcf_values.index.strftime("%Y").tolist()
        amounts = fcf_values.tolist()

        options = [f"{year}: {fmt_number(amt, currency)}" for year, amt in zip(years, amounts)]
        options.append("Custom (enter manually)")

        selected_option = st.selectbox(
            "Select FCF for both models", options, index=0,
            help="This FCF is used as the starting point for both Reverse and Forward DCF.",
        )

        if selected_option == "Custom (enter manually)":
            chosen_fcf = st.number_input(
                f"Enter FCF ({currency})",
                value=float(amounts[0]) if amounts else 0.0,
                step=1_000_000.0, format="%.0f",
            )
        else:
            selected_idx = options.index(selected_option)
            chosen_fcf = float(amounts[selected_idx])
    else:
        st.error("No FCF data available.")
        st.stop()
else:
    st.error("No cash flow data available for this company.")
    st.stop()

st.info(
    f"**Selected FCF:** {fmt_number(chosen_fcf, currency)} — "
    f"FCF per share: {fmt_number(chosen_fcf / inputs['shares_outstanding'] if inputs['shares_outstanding'] else None, currency, 2)}"
)

st.markdown("---")

# ============================================================================
# TABS — One per model
# ============================================================================
tab_reverse, tab_forward, tab_combined = st.tabs([
    "Reverse DCF", "Forward DCF", "Combined View"
])


# ---- TAB 1: REVERSE DCF ----
with tab_reverse:
    st.header("Reverse DCF")
    st.markdown("*What FCF growth rate is the market pricing into this stock?*")

    run_reverse = st.button("Run Reverse DCF", key="run_reverse", use_container_width=True, type="primary")

    if run_reverse:
        if chosen_fcf == 0:
            st.error("FCF cannot be zero.")
            st.stop()
        with st.spinner("Running Reverse DCF..."):
            result = run_reverse_dcf_analysis(
                company_inputs=inputs,
                chosen_fcf=chosen_fcf,
                wacc=wacc,
                terminal_growth_rate=terminal_growth,
                projection_years=projection_years,
                growth_spread=growth_spread,
            )
            st.session_state.reverse_dcf_result = result

    result = st.session_state.reverse_dcf_result
    if result is not None:
        if result.get("error"):
            st.error(result["error"])

        rdcf = result.get("reverse_dcf")
        if rdcf and rdcf.get("converged"):

            implied = rdcf["implied_growth_rate"]
            res_col1, res_col2, res_col3 = st.columns(3)
            with res_col1:
                st.metric("Implied Growth", f"{implied:.2%}")
            with res_col2:
                ev = rdcf["ev_breakdown"]["enterprise_value"]
                st.metric("Enterprise Value", fmt_number(ev, currency))
            with res_col3:
                tv_pct = rdcf["ev_breakdown"]["pv_terminal"] / ev if ev else 0
                st.metric("Terminal Value % of EV", f"{tv_pct:.1%}")

            st.markdown("---")

            # EV Bridge
            st.subheader("Valuation Bridge")
            b1, b2, b3, b4 = st.columns(4)
            with b1:
                st.metric("PV of Projected FCFs", fmt_number(rdcf["ev_breakdown"]["pv_projection"], currency))
            with b2:
                st.metric("PV of Terminal Value", fmt_number(rdcf["ev_breakdown"]["pv_terminal"], currency))
            with b3:
                st.metric("− Net Debt", fmt_number(result["balance_sheet_snapshot"]["net_debt"], currency))
            with b4:
                equity = ev - (result["balance_sheet_snapshot"]["net_debt"] or 0)
                st.metric("= Equity Value", fmt_number(equity, currency))

            st.markdown("---")

            # Projected FCFs
            st.subheader("Projected Free Cash Flows")
            projected = rdcf["ev_breakdown"]["projected_fcfs"]
            disc_factors = rdcf["ev_breakdown"]["discount_factors"]
            proj_df = pd.DataFrame({
                "Year": [f"Year {i+1}" for i in range(len(projected))],
                f"Projected FCF": [fmt_number(f, currency) for f in projected],
                "Discount Factor": [f"{df:.4f}" for df in disc_factors],
                f"Present Value": [fmt_number(f * df, currency) for f, df in zip(projected, disc_factors)],
            })
            st.dataframe(proj_df, use_container_width=True, hide_index=True)

            st.markdown("---")

            # Football field (Reverse only)
            ff = result.get("football_field")
            if ff:
                st.subheader("Valuation Range")
                fig = build_football_field(
                    model_ranges=[ff],
                    current_price=inputs["current_price"],
                    currency=currency,
                    title=f"{inputs['ticker']} — Reverse DCF",
                )
                st.pyplot(fig)

            st.markdown("---")

            # Sensitivity
            st.subheader("Sensitivity Analysis")
            st.markdown(
                "Implied growth rate across different WACC and price assumptions."
            )
            sens = result.get("sensitivity")
            if sens is not None:
                formatted_sens = sens.map(
                    lambda x: f"{x:.1%}" if x is not None and pd.notna(x) else "N/A"
                )
                st.dataframe(formatted_sens, use_container_width=True)

        elif rdcf and rdcf.get("error"):
            st.error(rdcf["error"])

        if result.get("warnings"):
            with st.expander("Warnings"):
                for w in result["warnings"]:
                    st.warning(w)


# ---- TAB 2: FORWARD DCF ----
with tab_forward:
    st.header("Forward DCF")
    st.markdown("*What should the stock be worth at your assumed growth rates?*")

    # Show the growth schedule
    st.markdown(
        f"**Phase 1:** {high_growth:.0%} growth for {high_growth_years} years → "
        f"**Phase 2:** fade over {fade_years} years → "
        f"**Terminal:** {terminal_growth:.1%} forever"
    )

    run_forward = st.button("Run Forward DCF", key="run_forward", use_container_width=True, type="primary")

    if run_forward:
        if chosen_fcf == 0:
            st.error("FCF cannot be zero.")
            st.stop()
        with st.spinner("Running Forward DCF..."):
            fwd_result = run_forward_dcf(
                current_fcf=chosen_fcf,
                shares_outstanding=inputs["shares_outstanding"],
                net_debt=inputs["net_debt"],
                wacc=wacc,
                terminal_growth_rate=terminal_growth,
                high_growth_rate=high_growth,
                high_growth_years=high_growth_years,
                fade_years=fade_years,
            )
            st.session_state.forward_dcf_result = fwd_result

    fwd = st.session_state.forward_dcf_result
    if fwd is not None:
        if fwd.get("error"):
            st.error(fwd["error"])
        else:
            fv = fwd["fair_value_per_share"]
            price = inputs["current_price"]

            # --- Main result ---
            fwd_col1, fwd_col2, fwd_col3 = st.columns(3)
            with fwd_col1:
                if fv and price:
                    upside = (fv - price) / price
                    delta_str = f"{upside:+.1%} vs market"
                else:
                    delta_str = None
                st.metric("Fair Value per Share", fmt_number(fv, currency, 2), delta=delta_str)
            with fwd_col2:
                st.metric("Enterprise Value", fmt_number(fwd["enterprise_value"], currency))
            with fwd_col3:
                st.metric("Terminal % of EV", f"{fwd['terminal_pct_of_ev']:.1%}")

            st.markdown("---")

            # --- EV Bridge ---
            st.subheader("Valuation Bridge")
            fwd_b1, fwd_b2, fwd_b3, fwd_b4 = st.columns(4)
            with fwd_b1:
                st.metric("PV of High Growth", fmt_number(fwd["pv_high_growth"], currency))
            with fwd_b2:
                st.metric("PV of Fade Phase", fmt_number(fwd["pv_fade"], currency))
            with fwd_b3:
                st.metric("PV of Terminal", fmt_number(fwd["pv_terminal"], currency))
            with fwd_b4:
                st.metric("− Net Debt", fmt_number(inputs["net_debt"], currency))

            st.markdown("---")

            # --- Year-by-year projection ---
            with st.expander("Year-by-Year Projection"):
                yby = fwd["year_by_year"].copy()
                yby["Growth Rate"] = yby["Growth Rate"].apply(lambda x: f"{x:.1%}")
                yby["Projected FCF"] = yby["Projected FCF"].apply(lambda x: fmt_number(x, currency))
                yby["Discount Factor"] = yby["Discount Factor"].apply(lambda x: f"{x:.4f}")
                yby["Present Value"] = yby["Present Value"].apply(lambda x: fmt_number(x, currency))
                st.dataframe(yby, use_container_width=True, hide_index=True)

            # --- Football field (Forward only) ---
            from reporting.football_field import forward_dcf_range
            try:
                fwd_ff = forward_dcf_range(
                    current_fcf=chosen_fcf,
                    shares_outstanding=inputs["shares_outstanding"],
                    net_debt=inputs["net_debt"],
                    wacc=wacc,
                    terminal_growth_rate=terminal_growth,
                    high_growth_rate=high_growth,
                    high_growth_years=high_growth_years,
                    fade_years=fade_years,
                )
                st.subheader("Valuation Range")
                fig = build_football_field(
                    model_ranges=[fwd_ff],
                    current_price=price,
                    currency=currency,
                    title=f"{inputs['ticker']} — Forward DCF",
                )
                st.pyplot(fig)
            except Exception as e:
                st.warning(f"Could not build football field: {e}")

            st.markdown("---")

            # --- Sensitivity table ---
            with st.expander("Sensitivity Analysis"):
                st.markdown("Fair value per share across WACC and growth rate assumptions.")
                try:
                    fwd_sens = build_forward_sensitivity(
                        current_fcf=chosen_fcf,
                        shares_outstanding=inputs["shares_outstanding"],
                        net_debt=inputs["net_debt"],
                        base_wacc=wacc,
                        terminal_growth_rate=terminal_growth,
                        high_growth_rate=high_growth,
                        high_growth_years=high_growth_years,
                        fade_years=fade_years,
                    )
                    formatted_fwd_sens = fwd_sens.map(
                        lambda x: fmt_number(x, currency, 0) if x is not None and pd.notna(x) else "N/A"
                    )
                    st.dataframe(formatted_fwd_sens, use_container_width=True)
                except Exception as e:
                    st.error(f"Could not build sensitivity table: {e}")

# ---- TAB 3: COMBINED VIEW ----
with tab_combined:
    st.header("Combined Valuation")
    st.markdown("*All models side by side on one football field chart.*")

    # Collect football field ranges from all models
    all_ranges = []

    rev = st.session_state.reverse_dcf_result
    if rev and rev.get("football_field"):
        all_ranges.append(rev["football_field"])

    fwd = st.session_state.forward_dcf_result
    if fwd and fwd.get("fair_value_per_share") and not fwd.get("error"):
        from reporting.football_field import forward_dcf_range as fwd_range_fn
        try:
            fwd_ff = fwd_range_fn(
                current_fcf=chosen_fcf,
                shares_outstanding=inputs["shares_outstanding"],
                net_debt=inputs["net_debt"],
                wacc=wacc,
                terminal_growth_rate=terminal_growth,
                high_growth_rate=high_growth,
                high_growth_years=high_growth_years,
                fade_years=fade_years,
            )
            all_ranges.append(fwd_ff)
        except Exception:
            pass

    if all_ranges:
        fig = build_football_field(
            model_ranges=all_ranges,
            current_price=inputs["current_price"],
            currency=currency,
            title=f"{inputs['ticker']} — Combined Valuation Summary",
        )
        st.pyplot(fig)

        # Summary table
        st.markdown("---")
        st.subheader("Summary")
        summary_data = []
        for r in all_ranges:
            summary_data.append({
                "Model": r["label"],
                "Low": fmt_number(r["low"], currency, 2),
                "Mid": fmt_number(r["mid"], currency, 2),
                "High": fmt_number(r["high"], currency, 2),
            })
        st.dataframe(pd.DataFrame(summary_data), use_container_width=True, hide_index=True)
    else:
        st.info("Run at least one model to see the combined chart. Use the Reverse DCF or Forward DCF tabs above.")